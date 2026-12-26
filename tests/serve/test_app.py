"""HTTP service tests: real catalogue and retrieval, a scripted fake LLM, no paid calls."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from resolver import __version__
from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.decide.policy import DEFAULT_POLICY, POLICY_VERSION
from resolver.llm.client import LLMClient
from resolver.llm.judge import PROMPT_VERSION as JUDGE_VERSION
from resolver.serve.app import create_app
from resolver.serve.schemas import MAX_LINES
from resolver.serve.service import Resolver, catalogue_sha256
from tests.llm.test_llm import FakeMessages, extraction, settings

# Judge answer per line (matched on the line text in the judge's prompt). "first" picks the
# top retrieval candidate. Retrieval scores on the real catalogue: door lines ~0.028 (below
# tau_review), an exact code 1.0, "delivery charge" ~0.003.
HIGH = "oak mexicano prefinished 610 x 1981"
MEDIUM = "ely oak door prefinished 610 x 1981"
LOW = "white textured mexicano 762 x 1981"
EXACT_CODE = "PFOMEX24"
NOT_A_DOOR = "delivery charge"
ALTERED = "ely oak door prefinished 610 x 1981 cut down to 560 x 1981"
SCRIPT = {
    ALTERED: ("first", "high"),  # longest first: it contains MEDIUM
    HIGH: ("first", "high"),
    MEDIUM: ("first", "medium"),
    LOW: ("first", "low"),
    EXACT_CODE: ("NONE", "low"),
    NOT_A_DOOR: ("NONE", "high"),
}


def scripted(fields: set[str], kw: dict[str, Any]) -> Any:
    content = kw["messages"][0]["content"]
    if "choice" not in fields:
        return extraction()  # adds nothing: the rule parse decides retrieval
    line, candidates = content.split("Candidates:\n")
    first = candidates.split(":")[0]
    for text, (choice, confidence) in SCRIPT.items():
        if text in line:
            return {
                "choice": first if choice == "first" else choice,
                "confidence": confidence,
                "reason": "test",
            }
    raise AssertionError("line not in the script")


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def make_client(resolver: Resolver, tmp_path: Path) -> Iterator[TestClient]:
    app = create_app(
        resolver,
        feedback_path=tmp_path / "feedback.jsonl",
        monitor_path=tmp_path / "monitoring" / "resolutions.jsonl",
    )
    with TestClient(app) as client:  # `with` runs the startup (lifespan) hook
        yield client


@pytest.fixture
def resolver(tmp_path: Path, catalogue: pd.DataFrame) -> Resolver:
    llm = LLMClient(settings(tmp_path / "llm"), messages_api=FakeMessages(scripted))
    return Resolver(catalogue, llm=llm)


@pytest.fixture
def client(resolver: Resolver, tmp_path: Path) -> Iterator[TestClient]:
    yield from make_client(resolver, tmp_path)


@pytest.fixture
def broke_client(tmp_path: Path, catalogue: pd.DataFrame) -> Iterator[TestClient]:
    """Project budget spent: every LLM call is refused before it is made."""
    llm = LLMClient(settings(tmp_path / "llm", total=0.0), messages_api=FakeMessages(scripted))
    yield from make_client(Resolver(catalogue, llm=llm), tmp_path)


def resolve(client: TestClient, *texts: str) -> list[dict[str, Any]]:
    response = client.post(
        "/v1/resolve", json={"lines": [{"id": f"L{i}", "text": t} for i, t in enumerate(texts)]}
    )
    assert response.status_code == 200, response.text
    results: list[dict[str, Any]] = response.json()["results"]
    return results


def test_high_and_medium_picks_are_assigned(client: TestClient) -> None:
    high, medium = resolve(client, HIGH, MEDIUM)
    assert high["decision"] == "ASSIGN" and high["code"] == "PFOMEX24"
    assert high["judge_confidence"] == "high" and high["candidates"] == []
    assert medium["decision"] == "ASSIGN" and medium["judge_confidence"] == "medium"
    assert not high["fallback"] and not medium["fallback"]
    assert [high["id"], medium["id"]] == ["L0", "L1"]
    assert high["title"] and "Mexicano" in high["title"]
    assert high["is_door"] is True and high["external"] is False  # the extraction's view


def test_low_pick_goes_to_review_with_the_pick_first(client: TestClient) -> None:
    (low,) = resolve(client, LOW)
    assert low["decision"] == "REVIEW" and low["code"] is None
    assert low["judge_confidence"] == "low"
    assert len(low["candidates"]) == 3
    assert low["candidates"][0]["code"] == "TEXMEX5P30"
    assert all(c["title"] for c in low["candidates"])


def test_none_goes_to_review_or_no_match_on_retrieval(client: TestClient) -> None:
    exact, junk = resolve(client, EXACT_CODE, NOT_A_DOOR)
    assert exact["decision"] == "REVIEW" and exact["judge_confidence"] == "NONE"
    assert junk["decision"] == "NO_MATCH" and junk["judge_confidence"] == "NONE"
    assert junk["code"] is None and junk["candidates"] == []


def test_altered_flag_is_returned(client: TestClient) -> None:
    altered, plain = resolve(client, ALTERED, MEDIUM)
    assert altered["altered"] and not plain["altered"]


@pytest.mark.parametrize(
    ("named", "in_catalogue", "held_back"),
    [
        ("Rio", False, True),  # a range we don't have
        ("Mexicno", False, False),  # a misspelling of the assigned range
        ("Rio", True, False),  # the extraction says it is in the catalogue
        (None, False, False),  # no range named
    ],
)
def test_a_missing_range_is_reviewed_not_assigned(
    tmp_path: Path,
    catalogue: pd.DataFrame,
    named: str | None,
    in_catalogue: bool,
    held_back: bool,
) -> None:
    def respond(fields: set[str], kw: dict[str, Any]) -> Any:
        if "choice" not in fields:
            return extraction(range_name=named, range_in_vocabulary=in_catalogue)
        first = kw["messages"][0]["content"].split("Candidates:\n")[1].split(":")[0]
        return {"choice": first, "confidence": "high", "reason": "test"}

    llm = LLMClient(settings(tmp_path / "llm"), messages_api=FakeMessages(respond))
    result = Resolver(catalogue, llm=llm).resolve(HIGH)
    assert result.missing_range is held_back and result.judge_confidence == "high"
    if held_back:
        assert result.decision == "REVIEW" and result.code is None and result.title is None
        assert len(result.candidates) == 3  # the pick first, for the reviewer
    else:
        assert result.decision == "ASSIGN" and result.code


def test_spent_budget_gives_rules_only_answers_never_assign(broke_client: TestClient) -> None:
    exact, door = resolve(broke_client, EXACT_CODE, HIGH)
    for r in (exact, door):
        assert r["fallback"] and r["judge_confidence"] is None and r["decision"] != "ASSIGN"
        assert r["is_door"] is None and r["external"] is None
    # No judge: retrieval alone decides. An exact code (1.0) is worth a look, a door line
    # (~0.028, below tau_review) is not.
    assert exact["decision"] == "REVIEW" and exact["candidates"][0]["code"] == "PFOMEX24"
    assert door["decision"] == "NO_MATCH"


def test_every_response_carries_the_versions(client: TestClient) -> None:
    expected = {
        "package": __version__,
        "catalogue_version": "v1",
        "catalogue_sha256": catalogue_sha256(),
        "model": "claude-haiku-5-5",
        "extract_prompt": "extract_v2",
        "judge_prompt": JUDGE_VERSION,
        "policy": POLICY_VERSION,
        "tau_assign": DEFAULT_POLICY.tau_assign,
        "tau_review": DEFAULT_POLICY.tau_review,
    }
    body = client.post("/v1/resolve", json={"lines": [{"text": HIGH}]}).json()
    assert body["versions"] == expected
    health = client.get("/healthz").json()
    assert health["status"] == "ok" and health["versions"] == expected
    assert health["llm_run_cap_usd"] == 1.0


def test_service_forgets_lines_after_answering(client: TestClient, resolver: Resolver) -> None:
    resolve(client, HIGH, LOW, NOT_A_DOOR)
    assert not resolver.matcher._retrieval and not resolver.matcher.base._altered
    assert not resolver.matcher.base._extraction


def test_feedback_is_appended_with_versions(client: TestClient, tmp_path: Path) -> None:
    ok = client.post(
        "/v1/feedback",
        json={
            "text": LOW,
            "chosen_code": "TEXMEX5P30",
            "line_id": "L7",
            "decision_shown": "REVIEW",
        },
    )
    none_fits = client.post("/v1/feedback", json={"text": NOT_A_DOOR, "chosen_code": None})
    assert ok.status_code == none_fits.status_code == 200
    assert ok.json() == {"stored": True}
    records = [json.loads(x) for x in (tmp_path / "feedback.jsonl").read_text().splitlines()]
    assert [r["chosen_code"] for r in records] == ["TEXMEX5P30", None]
    assert records[0]["decision_shown"] == "REVIEW" and records[0]["line_id"] == "L7"
    assert records[0]["versions"]["judge_prompt"] == JUDGE_VERSION and records[0]["at"]


def test_feedback_rejects_a_code_not_in_the_catalogue(client: TestClient, tmp_path: Path) -> None:
    response = client.post("/v1/feedback", json={"text": LOW, "chosen_code": "INVENTED1"})
    assert response.status_code == 422
    assert not (tmp_path / "feedback.jsonl").exists()


@pytest.mark.parametrize(
    "body",
    [
        {"lines": []},
        {"lines": [{"text": ""}]},
        {"lines": [{"text": HIGH}] * (MAX_LINES + 1)},
        {"text": HIGH},
    ],
)
def test_bad_requests_are_422(client: TestClient, body: dict[str, Any]) -> None:
    assert client.post("/v1/resolve", json=body).status_code == 422


# ---------- the reviewer page ----------


def test_page_and_its_assets_are_served(client: TestClient) -> None:
    page = client.get("/")
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    assert "/static/app.js" in page.text and "/static/style.css" in page.text
    js = client.get("/static/app.js")
    css = client.get("/static/style.css")
    assert js.status_code == css.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert css.headers["content-type"].startswith("text/css")


def test_page_script_calls_the_real_endpoints(client: TestClient) -> None:
    js = client.get("/static/app.js").text
    for path in ("/v1/resolve", "/v1/feedback", "/healthz"):
        assert path in js
    assert f"MAX_LINES = {MAX_LINES};" in js  # the page's limit matches the API's


def test_page_never_parses_invoice_text_as_html(client: TestClient) -> None:
    # A line holding markup must stay text: the scripts build nodes with textContent only.
    for script in ("app.js", "metrics.js"):
        js = client.get(f"/static/{script}").text
        for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
            assert sink not in js
