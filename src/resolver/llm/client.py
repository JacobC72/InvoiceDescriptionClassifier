"""Budget-guarded, cached structured-output calls to Claude.

    result = llm.structured(purpose="extract", system=..., user=..., schema=MyModel,
                            prompt_version="extract_v1")

Order of operations: disk cache -> budget check (worst case) -> API call -> record actual
spend -> check stop reason -> validate -> cache. Refusals, truncated outputs and invalid JSON
raise LLMError rather than returning half-parsed data, so callers fall back to the rule-based
path.
"""

import time
from typing import Any, Protocol, cast

import anthropic
from anthropic import transform_schema
from pydantic import BaseModel, ValidationError

from resolver.llm.budget import BudgetGuard, Usage
from resolver.llm.cache import ResponseCache, cache_key
from resolver.llm.config import LLMSettings


class LLMError(RuntimeError):
    """The model didn't return a usable structured answer."""


class MessagesAPI(Protocol):
    def create(self, **kwargs: Any) -> Any: ...


class StructuredLLM(Protocol):
    """What the judge needs: LLMClient (Claude) or OllamaClient (a local model)."""

    calls: int
    cache_hits: int
    pipeline_cost_usd: float
    api_latency_s: float
    live_api_s: float

    @property
    def model(self) -> str: ...

    def structured[T: BaseModel](
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: type[T],
        prompt_version: str,
        max_tokens: int = 1024,
        cache_tag: str = "",
    ) -> T: ...


class LLMClient:
    def __init__(
        self,
        settings: LLMSettings | None = None,
        messages_api: MessagesAPI | None = None,
    ) -> None:
        self.settings = settings or LLMSettings()
        self.cache = ResponseCache(self.settings.cache_dir / "responses.sqlite")
        self.budget = BudgetGuard(
            self.settings.cache_dir / "spend.jsonl",
            self.settings.budget_total_usd,
            self.settings.budget_per_run_usd,
        )
        self._messages = messages_api
        self.calls = 0
        self.cache_hits = 0
        # Pipeline accounting: what every answer used would cost / take *without* the disk
        # cache (live calls plus the stored figures of cache hits). Real money spent is
        # budget.run_spend; live_api_s is time actually spent waiting on the API this run.
        self.pipeline_cost_usd = 0.0
        self.api_latency_s = 0.0
        self.live_api_s = 0.0

    @property
    def messages(self) -> MessagesAPI:
        if self._messages is None:  # create lazily: tests and cache-only runs need no key
            key = self.settings.anthropic_api_key
            try:
                client = anthropic.Anthropic(
                    api_key=key.get_secret_value() if key else None,
                    timeout=self.settings.timeout_s,
                    max_retries=self.settings.max_retries,
                )
            except anthropic.AnthropicError as e:
                raise LLMError(
                    "No Anthropic credentials: set ANTHROPIC_API_KEY in the environment or .env"
                ) from e
            self._messages = cast(MessagesAPI, client.messages)
        return self._messages

    @property
    def model(self) -> str:
        return self.settings.model

    def _key(
        self,
        system: str,
        user: str,
        schema: type[BaseModel],
        prompt_version: str,
        max_tokens: int,
        cache_tag: str,
    ) -> str:
        parts = [self.settings.model, prompt_version, system, user]
        parts += [str(schema.model_json_schema()), str(max_tokens)]
        return cache_key(*parts, cache_tag) if cache_tag else cache_key(*parts)

    def is_cached(
        self,
        *,
        system: str,
        user: str,
        schema: type[BaseModel],
        prompt_version: str,
        max_tokens: int = 1024,
        cache_tag: str = "",
    ) -> bool:
        """Would structured() with these arguments be answered from the disk cache ($0)?"""
        key = self._key(system, user, schema, prompt_version, max_tokens, cache_tag)
        return self.cache.get(key) is not None

    def structured[T: BaseModel](
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: type[T],
        prompt_version: str,
        max_tokens: int = 1024,
        cache_tag: str = "",
    ) -> T:
        """cache_tag only changes the cache key, never the request: a new tag asks the same
        question again (e.g. to measure run-to-run variance) and caches that answer apart."""
        model = self.settings.model
        key = self._key(system, user, schema, prompt_version, max_tokens, cache_tag)
        if (hit := self.cache.get(key)) is not None:
            self.cache_hits += 1
            self.pipeline_cost_usd += hit.cost_usd
            self.api_latency_s += hit.latency_s
            return schema.model_validate_json(hit.value)

        # Conservative token estimate (~3 chars/token) for the worst-case budget check.
        est_input = (len(system) + len(user) + len(str(schema.model_json_schema()))) // 3
        self.budget.check(model, est_input, max_tokens)

        messages = self.messages  # outside the timer: client creation isn't API latency
        start = time.perf_counter()
        try:
            # create(), not parse(): parse() validates inside the SDK, so a truncated reply
            # raised there before its (billed) usage could be recorded. Here every billed
            # call reaches the ledger first, and validation failures become an LLMError.
            response = messages.create(
                model=model,
                max_tokens=max_tokens,
                output_config={
                    "effort": self.settings.effort,
                    "format": {"type": "json_schema", "schema": transform_schema(schema)},
                },
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
            )
        except TypeError as e:
            # SDK 1.x reports missing credentials as a TypeError at request time.
            if "authentication" not in str(e).lower():
                raise
            raise LLMError(
                "No Anthropic credentials: set ANTHROPIC_API_KEY in the environment or .env"
            ) from e
        latency = time.perf_counter() - start
        self.calls += 1
        self.live_api_s += latency
        usage = response.usage
        cost = self.budget.record(
            model,
            Usage(
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cache_read_tokens=usage.cache_read_input_tokens or 0,
                cache_write_tokens=usage.cache_creation_input_tokens or 0,
            ),
            purpose=purpose,
            request_id=getattr(response, "_request_id", None),
        )

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            raise LLMError(f"Model refused ({getattr(details, 'category', None)})")
        if response.stop_reason == "max_tokens":
            # Thinking tokens count toward max_tokens on Haiku 5.5 (adaptive thinking).
            raise LLMError(f"Output truncated at max_tokens={max_tokens}")
        # Select by type: adaptive thinking can put thinking blocks before the answer.
        text = "".join(b.text for b in response.content if getattr(b, "type", None) == "text")
        if not text:
            raise LLMError("No text output returned")
        try:
            result = schema.model_validate_json(text)
        except ValidationError as e:
            raise LLMError(f"Output failed schema validation: {e.error_count()} error(s)") from e
        self.pipeline_cost_usd += cost
        self.api_latency_s += latency
        self.cache.put(key, result.model_dump_json(), cost_usd=cost, latency_s=latency)
        return result
