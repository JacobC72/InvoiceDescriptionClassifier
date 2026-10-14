"""Budget-guarded, cached structured-output calls to Claude.

    result = llm.structured(purpose="extract", system=..., user=..., schema=MyModel,
                            prompt_version="extract_v1")

Order of operations: disk cache -> budget check (worst case) -> API call -> validate ->
record actual spend -> cache. Refusals and truncated outputs raise rather than returning
half-parsed data, so callers fall back to the rule-based path.
"""

from typing import Any, Protocol, cast

import anthropic
from pydantic import BaseModel

from resolver.llm.budget import BudgetGuard, Usage
from resolver.llm.cache import ResponseCache, cache_key
from resolver.llm.config import LLMSettings


class LLMError(RuntimeError):
    """The model didn't return a usable structured answer."""


class MessagesAPI(Protocol):
    def parse(self, **kwargs: Any) -> Any: ...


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

    def structured[T: BaseModel](
        self,
        *,
        purpose: str,
        system: str,
        user: str,
        schema: type[T],
        prompt_version: str,
        max_tokens: int = 1024,
    ) -> T:
        model = self.settings.model
        key = cache_key(
            model, prompt_version, system, user, str(schema.model_json_schema()), str(max_tokens)
        )
        if (hit := self.cache.get(key)) is not None:
            self.cache_hits += 1
            return schema.model_validate_json(hit)

        # Conservative token estimate (~3 chars/token) for the worst-case budget check.
        est_input = (len(system) + len(user) + len(str(schema.model_json_schema()))) // 3
        self.budget.check(model, est_input, max_tokens)

        try:
            response = self.messages.parse(
                model=model,
                max_tokens=max_tokens,
                output_config={"effort": self.settings.effort},
                system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                messages=[{"role": "user", "content": user}],
                output_format=schema,
            )
        except TypeError as e:
            # SDK 1.x reports missing credentials as a TypeError at request time.
            if "authentication" not in str(e).lower():
                raise
            raise LLMError(
                "No Anthropic credentials: set ANTHROPIC_API_KEY in the environment or .env"
            ) from e
        self.calls += 1
        usage = response.usage
        self.budget.record(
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
            raise LLMError(f"Output truncated at max_tokens={max_tokens}")
        parsed = response.parsed_output
        if parsed is None:
            raise LLMError("No parsed output returned")
        result = schema.model_validate(parsed)
        self.cache.put(key, result.model_dump_json())
        return result
