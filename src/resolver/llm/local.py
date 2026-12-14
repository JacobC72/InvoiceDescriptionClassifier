"""A local model served by Ollama, with the same structured() interface as LLMClient.

Used for the "local judge" ablation: CPU only, $0 per call, much slower. Ollama's
structured outputs (`format` = a JSON schema) constrain decoding to the schema, so the
judge's enum of candidate codes still applies.

    ollama pull qwen2.5:3b       # once; the Ollama app serves http://localhost:11434

Answers share the SQLite cache with Claude's (the model name is part of the key), and keep
their generation time so a cached re-run still reports true ms/line.
"""

import time
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from resolver.llm.cache import ResponseCache, cache_key
from resolver.llm.client import LLMError
from resolver.llm.config import LLMSettings

OLLAMA_URL = "http://localhost:11434"
DEFAULT_LOCAL_MODEL = "qwen2.5:3b"


class OllamaClient:
    def __init__(
        self,
        model: str = DEFAULT_LOCAL_MODEL,
        base_url: str = OLLAMA_URL,
        settings: LLMSettings | None = None,
        timeout_s: float = 900.0,  # CPU: a long prompt can take minutes on a laptop
        num_ctx: int = 4096,  # judge prompt + 10 candidates is ~2k tokens
        transport: httpx.BaseTransport | None = None,
        progress: bool = True,
    ) -> None:
        settings = settings or LLMSettings()
        self.progress = progress
        self._model = model
        self.cache = ResponseCache(settings.cache_dir / "responses.sqlite")
        self.http = httpx.Client(base_url=base_url, timeout=timeout_s, transport=transport)
        self.num_ctx = num_ctx
        self.calls = 0
        self.cache_hits = 0
        self.pipeline_cost_usd = 0.0  # always 0: local compute isn't metered
        self.api_latency_s = 0.0
        self.live_api_s = 0.0

    @property
    def model(self) -> str:
        return self._model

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
        del purpose  # no spend ledger for local calls
        parts = ["ollama", self._model, prompt_version, system, user]
        parts += [str(schema.model_json_schema()), str(max_tokens), cache_tag]
        key = cache_key(*parts)
        if (hit := self.cache.get(key)) is not None:
            self.cache_hits += 1
            self.api_latency_s += hit.latency_s
            return schema.model_validate_json(hit.value)

        body: dict[str, Any] = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "format": schema.model_json_schema(),
            "stream": False,
            "keep_alive": "30m",
            # Greedy decoding: the ablation compares models, not sampling luck.
            "options": {"temperature": 0, "num_predict": max_tokens, "num_ctx": self.num_ctx},
        }
        start = time.perf_counter()
        try:
            response = self.http.post("/api/chat", json=body)
            response.raise_for_status()
        except httpx.HTTPError as e:
            raise LLMError(f"Ollama request failed ({self._model}): {e}") from e
        latency = time.perf_counter() - start
        self.calls += 1
        self.live_api_s += latency
        data = response.json()
        if data.get("done_reason") == "length":
            raise LLMError(f"Output truncated at num_predict={max_tokens}")
        text = data.get("message", {}).get("content", "")
        try:
            result = schema.model_validate_json(text)
        except ValidationError as e:
            raise LLMError(f"Output failed schema validation: {e.error_count()} error(s)") from e
        self.api_latency_s += latency
        self.cache.put(key, result.model_dump_json(), cost_usd=0.0, latency_s=latency)
        if self.progress:  # long CPU runs: show how far it got (answers are already saved)
            print(
                f"  [{self._model}] {self.calls} new answers saved "
                f"({self.cache_hits} from cache), last took {latency:.0f} s",
                flush=True,
            )
        return result
