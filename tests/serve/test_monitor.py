"""Monitoring tests: what gets recorded, what must never be, and the metrics over it."""

import json
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.llm.client import LLMClient
from resolver.serve.app import create_app
from resolver.serve.monitor import ResolutionRecord, compute_metrics
from resolver.serve.service import Resolver
from tests.llm.test_llm import FakeMessages, settings
from tests.serve.test_app import EXACT_CODE, HIGH, LOW, MEDIUM, NOT_A_DOOR, resolve, scripted

RECORDS = "resolutions.jsonl"
FEEDBACK = "feedback.jsonl"
NOW = datetime(2026, 12, 25, 12, tzinfo=UTC)


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def serve(tmp_path: Path, catalogue: pd.DataFrame, **llm_settings: Any) -> TestClient:
    llm = LLMClient(settings(tmp_path / "llm", **llm_settings), messages_api=FakeMessages(scripted))
    return TestClient(
        create_app(Resolver(catalogue, llm=llm), tmp_path / FEEDBACK, tmp_path / RECORDS)
    )


@pytest.fixture
def client(tmp_path: Path, catalogue: pd.DataFrame) -> Iterator[TestClient]:
    with serve(tmp_path, catalogue) as c:
        yield c


def metrics(client: TestClient, query: str = "") -> dict[str, Any]:
    response = client.get(f"/v1/metrics{query}")
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def send(client: TestClient, decision: str | None, shown: str | None, chosen: str | None) -> None:
    body = {"text": "x", "decision_shown": decision, "code_shown": shown, "chosen_code": chosen}
    assert client.post("/v1/feedback", json=body).status_code == 200


# ---------- through the API ----------


def test_nothing_yet_is_no_data_not_zero(client: TestClient) -> None:
    m = metrics(client)
    assert m["lines"] == 0 and m["feedback"]["total"] == 0
    for rate in ("fallback_rate", "pipeline_cost_per_1k_usd", "latency_median_s", "latency_p95_s"):
        assert m[rate] is None
    assert m["feedback"]["assign"]["override_rate"] is None


def test_resolving_lines_changes_the_metrics(client: TestClient) -> None:
    resolve(client, HIGH, MEDIUM, LOW, EXACT_CODE, NOT_A_DOOR)
    m = metrics(client, "?days=30")
    assert m["lines"] == 5
    assert m["decisions"] == {"ASSIGN": 2, "REVIEW": 2, "NO_MATCH": 1}
    assert m["judge_confidence"] == {
        "high": 1,
        "medium": 1,
        "low": 1,
        "NONE": 2,
        "did not run": 0,
    }
    assert m["fallbacks"] == 0 and m["llm_calls"] == 10  # extraction + judge per line
    assert m["spend_usd"] > 0 and m["pipeline_cost_usd"] == pytest.approx(m["spend_usd"])
    assert 0 < m["latency_median_s"] <= m["latency_p95_s"]


def test_a_cached_line_costs_nothing_but_keeps_its_pipeline_cost(client: TestClient) -> None:
    resolve(client, HIGH)
    first = metrics(client)
    resolve(client, HIGH)
    both = metrics(client)
    assert both["llm_calls"] == 2 and both["llm_cache_hits"] == 2
    assert both["spend_usd"] == pytest.approx(first["spend_usd"])
    assert both["pipeline_cost_usd"] == pytest.approx(2 * first["pipeline_cost_usd"])


def test_fallback_lines_are_counted(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    with serve(tmp_path, catalogue, total=0.0) as client:
        resolve(client, HIGH, EXACT_CODE)
        m = metrics(client)
    assert m["fallback_rate"] == 1.0 and m["judge_confidence"]["did not run"] == 2
    assert m["spend_usd"] == 0 and m["llm_calls"] == 0


def test_override_rate_from_feedback(client: TestClient) -> None:
    send(client, "ASSIGN", "PFOMEX24", "PFOMEX24")  # confirmed
    send(client, "ASSIGN", "PFOMEX24", "PFOMEX24")
    send(client, "ASSIGN", "PFOMEX24", "TEXMEX5P30")  # changed
    send(client, "ASSIGN", "PFOMEX24", None)  # none fits
    send(client, "ASSIGN", None, "PFOMEX24")  # an older record: shown code unknown
    send(client, "REVIEW", None, "PFOMEX24")
    send(client, "NO_MATCH", None, None)
    send(client, None, None, None)
    f = metrics(client)["feedback"]
    assert f["total"] == 8
    assert f["assign"] == {
        "reviewed": 4,
        "confirmed": 2,
        "changed_code": 1,
        "none_fits": 1,
        "unknown": 1,
        "override_rate": 0.5,
    }
    assert f["review"] == {"reviewed": 1, "code_chosen": 1, "none_fits": 0}
    assert f["no_match"] == {"reviewed": 1, "code_chosen": 0, "none_fits": 1}


def test_no_invoice_text_in_records_metrics_or_logs(
    tmp_path: Path, catalogue: pd.DataFrame, caplog: pytest.LogCaptureFixture
) -> None:
    # Markers in the line and in the caller's line id, plus a code typed in the line; once
    # with the LLM answering and once with it refusing.
    caplog.set_level(logging.DEBUG)
    text, line_id = f"{HIGH} zqxmarkertext PFOMEX24", "zqxmarkerid"
    for budget in (1.0, 0.0):
        folder = tmp_path / str(budget)
        with serve(folder, catalogue, total=budget) as client:
            body = {"lines": [{"id": line_id, "text": text}]}
            assert client.post("/v1/resolve", json=body).json()["results"][0]["id"] == line_id
            client.post(
                "/v1/feedback", json={"text": text, "line_id": line_id, "chosen_code": None}
            )
            shown = client.get("/v1/metrics").text
        stored = (folder / RECORDS).read_text(encoding="utf-8")
        assert len(stored.splitlines()) == 1 and json.loads(shown)["feedback"]["total"] == 1
        for output in (stored, shown, caplog.text):
            # The whole size, not "610": those digits can turn up in a latency.
            for typed in ("zqxmarker", "mexicano", "pfomex24", "610 x 1981"):
                assert typed not in output.lower()


def test_record_fields_are_the_reviewed_list() -> None:
    # Adding a field means checking that it can't hold anything a caller typed.
    assert set(ResolutionRecord.model_fields) == {
        "at",
        "resolution_id",
        "decision",
        "judge_confidence",
        "retrieval_score",
        "altered",
        "fallback",
        "is_door",
        "external",
        "versions",
        "latency_s",
        "llm_calls",
        "llm_cache_hits",
        "spend_usd",
        "pipeline_cost_usd",
    }


def test_a_failed_write_never_fails_the_request(
    tmp_path: Path, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    (tmp_path / RECORDS).mkdir()  # opening a directory for append raises OSError
    (line,) = resolve(client, HIGH)
    assert line["decision"] == "ASSIGN"
    assert "monitoring record not written" in caplog.text


def test_direct_resolve_writes_no_record(
    tmp_path: Path, client: TestClient, catalogue: pd.DataFrame
) -> None:
    llm = LLMClient(settings(tmp_path / "llm2"), messages_api=FakeMessages(scripted))
    Resolver(catalogue, llm=llm).resolve(HIGH)  # what the backfill calls
    assert not (tmp_path / RECORDS).exists()


@pytest.mark.parametrize("days", ["0", "-1", "x"])
def test_bad_period_is_422(client: TestClient, days: str) -> None:
    assert client.get(f"/v1/metrics?days={days}").status_code == 422


def test_metrics_page_is_served(client: TestClient) -> None:
    page = client.get("/metrics")
    assert page.status_code == 200 and "/static/metrics.js" in page.text
    assert "/v1/metrics" in client.get("/static/metrics.js").text
    assert "code_shown: result.code" in client.get("/static/app.js").text


# ---------- from files ----------


def write_feedback(path: Path, *ages_days: float) -> None:
    rows = [
        {"at": (NOW - timedelta(days=d)).isoformat(), "text": "x", "chosen_code": None}
        for d in ages_days
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def test_period_filters_old_rows(tmp_path: Path) -> None:
    path = tmp_path / FEEDBACK
    write_feedback(path, 1, 8, 40)
    totals = [
        compute_metrics(tmp_path / RECORDS, path, days, now=NOW).feedback.total
        for days in (7, 30, None)
    ]
    assert totals == [1, 2, 3]


def test_cut_off_rows_are_skipped_and_counted(tmp_path: Path) -> None:
    path = tmp_path / FEEDBACK
    write_feedback(path, 1)
    with path.open("a", encoding="utf-8") as f:
        f.write('{"at": "2026-12-2\n[]\n')
    m = compute_metrics(tmp_path / RECORDS, path, now=NOW)
    assert m.feedback.total == 1 and m.unreadable == 2
