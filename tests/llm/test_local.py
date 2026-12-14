"""OllamaClient tests against a mock HTTP transport: no Ollama, no model, no network."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from resolver.llm.client import LLMError
from resolver.llm.config import LLMSettings
from resolver.llm.local import OllamaClient


class Echo(BaseModel):
    answer: str


def client(tmp_path: Path, handler: Any) -> tuple[OllamaClient, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def record(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        response: httpx.Response = handler(request)
        return response

    settings = LLMSettings(_env_file=None, cache_dir=tmp_path)  # type: ignore[call-arg]
    return OllamaClient(settings=settings, transport=httpx.MockTransport(record)), sent


def ok(content: str, done_reason: str = "stop") -> Any:
    return lambda request: httpx.Response(
        200, json={"message": {"role": "assistant", "content": content}, "done_reason": done_reason}
    )


def call(llm: OllamaClient, tag: str = "") -> Echo:
    return llm.structured(
        purpose="judge",
        system="sys",
        user="u",
        schema=Echo,
        prompt_version="v1",
        max_tokens=64,
        cache_tag=tag,
    )


def test_request_shape_and_cache(tmp_path: Path) -> None:
    llm, sent = client(tmp_path, ok('{"answer": "ok"}'))
    assert call(llm).answer == "ok"
    assert call(llm).answer == "ok"
    assert len(sent) == 1 and llm.cache_hits == 1
    body = sent[0]
    assert body["format"]["properties"]["answer"]["type"] == "string"  # schema-constrained
    assert body["options"]["temperature"] == 0 and body["options"]["num_predict"] == 64
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert llm.pipeline_cost_usd == 0.0 and llm.api_latency_s > 0


def test_cache_tag_asks_again(tmp_path: Path) -> None:
    llm, sent = client(tmp_path, ok('{"answer": "ok"}'))
    call(llm)
    call(llm, tag="rerun1")
    assert len(sent) == 2


@pytest.mark.parametrize(
    ("handler", "match"),
    [
        (ok('{"answer": "o', done_reason="length"), "truncated"),
        (ok('{"wrong": 1}'), "schema validation"),
        (lambda request: httpx.Response(404, json={"error": "model not found"}), "Ollama"),
    ],
)
def test_failures_are_llm_errors_and_not_cached(tmp_path: Path, handler: Any, match: str) -> None:
    llm, _ = client(tmp_path, handler)
    with pytest.raises(LLMError, match=match):
        call(llm)
    assert len(llm.cache) == 0


def test_unreachable_server_is_an_llm_error(tmp_path: Path) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    llm, _ = client(tmp_path, refuse)
    with pytest.raises(LLMError, match="Ollama"):
        call(llm)
