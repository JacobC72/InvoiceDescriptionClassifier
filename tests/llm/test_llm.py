"""LLM layer tests with a fake Messages API: no network, no spend."""

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from pydantic import BaseModel, ValidationError

from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.eval import run
from resolver.eval.run import LLM_SYSTEMS, SYSTEMS, uncached_ms_per_line
from resolver.llm.budget import BudgetExceededError, Usage, cost_usd
from resolver.llm.cache import CachedResponse, ResponseCache
from resolver.llm.client import LLMClient, LLMError
from resolver.llm.config import LLMSettings
from resolver.llm.extract import DoorExtraction, merge
from resolver.llm.extract import system_prompt as extract_prompt
from resolver.llm.judge import decision_schema, decision_schema_v2, full_system_prompt
from resolver.llm.judge import system_prompt as judge_prompt
from resolver.llm.matchers import LLMJudgeMatcher
from resolver.normalise.dimensions import Size
from resolver.normalise.parse import parse_line


class FakeMessages:
    """Stands in for client.messages.

    `respond(fields, kwargs)` gets the property names of the requested JSON schema and returns
    a model, a dict, raw text, or None (no text block). A thinking block always comes first,
    as with Haiku 5.5's adaptive thinking.
    """

    def __init__(self, respond: Any, stop_reason: str = "end_turn") -> None:
        self.respond = respond
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        fields = set(kwargs["output_config"]["format"]["schema"]["properties"])
        answer = self.respond(fields, kwargs)
        if isinstance(answer, BaseModel):
            answer = answer.model_dump_json()
        elif isinstance(answer, dict):
            answer = json.dumps(answer)
        content = [SimpleNamespace(type="thinking", thinking="", signature="sig")]
        if answer is not None:
            content.append(SimpleNamespace(type="text", text=answer))
        return SimpleNamespace(
            content=content,
            usage=SimpleNamespace(
                input_tokens=1000,
                output_tokens=100,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=None,
            ),
            stop_reason=self.stop_reason,
            stop_details=None,
            _request_id="req_test",
        )


class Echo(BaseModel):
    answer: str


def settings(tmp_path: Path, total: float = 4.0, per_run: float = 1.0) -> LLMSettings:
    return LLMSettings(
        _env_file=None,  # type: ignore[call-arg]
        cache_dir=tmp_path,
        budget_total_usd=total,
        budget_per_run_usd=per_run,
    )


def call(llm: LLMClient, user: str = "hello") -> Echo:
    return llm.structured(
        purpose="test", system="sys", user=user, schema=Echo, prompt_version="v1", max_tokens=50
    )


def test_cost_uses_haiku_prices() -> None:
    assert cost_usd("claude-haiku-5-5", Usage(1_000_000, 1_000_000)) == pytest.approx(0.60)
    with pytest.raises(ValueError, match="No price"):
        cost_usd("some-unpriced-model", Usage(1, 1))


def test_cache_hit_costs_nothing(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    assert call(llm).answer == "ok"
    spent = llm.budget.total_spend()
    assert call(llm).answer == "ok"
    assert len(fake.calls) == 1
    assert llm.cache_hits == 1
    assert llm.budget.total_spend() == spent > 0


def test_cache_hit_replays_pipeline_cost_and_latency(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    first = LLMClient(settings(tmp_path), messages_api=fake)
    call(first)
    assert first.pipeline_cost_usd > 0
    assert first.pipeline_cost_usd == pytest.approx(first.budget.run_spend)
    assert first.api_latency_s == first.live_api_s > 0

    rerun = LLMClient(settings(tmp_path), messages_api=fake)  # new run, same disk cache
    call(rerun)
    assert rerun.budget.run_spend == 0 and rerun.live_api_s == 0  # nothing paid or awaited
    assert rerun.pipeline_cost_usd == pytest.approx(first.pipeline_cost_usd)
    assert rerun.api_latency_s == pytest.approx(first.api_latency_s)


def test_cache_migrates_a_pre_cost_database(tmp_path: Path) -> None:
    db = tmp_path / "responses.sqlite"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE responses (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO responses VALUES ('k', 'v')")
    conn.close()
    hit = ResponseCache(db).get("k")
    assert hit == CachedResponse("v", 0.0, 0.0)


def test_cache_works_from_other_threads(tmp_path: Path) -> None:
    # The HTTP service answers on a thread pool, not the thread that opened the cache.
    cache = ResponseCache(tmp_path / "c.sqlite")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda i: cache.put(f"k{i}", "v"), range(20)))
        hits = list(pool.map(lambda i: cache.get(f"k{i}"), range(20)))
    assert len(cache) == 20 and all(h is not None for h in hits)


class SlowToLook(sqlite3.Connection):
    """Pauses after reading the column list, so that workers overlap there every time."""

    def execute(self, sql: str, *args: Any) -> Any:
        result = super().execute(sql, *args)
        if not sql.startswith("PRAGMA table_info"):
            return result
        rows = result.fetchall()
        time.sleep(0.05)
        return rows


def test_a_new_cache_can_be_opened_by_several_workers_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sqlite3, "connect", partial(sqlite3.connect, factory=SlowToLook))
    with ThreadPoolExecutor(max_workers=3) as pool:
        sizes = pool.map(lambda _: len(ResponseCache(tmp_path / "c.sqlite")), range(3))
        assert list(sizes) == [0, 0, 0]


def test_uncached_latency_swaps_live_wait_for_stored_wait() -> None:
    report: dict[str, object] = {"n_unique_lines": 10, "ms_per_line": 50.0}  # 500 ms wall
    llm_report: dict[str, object] = {"live_api_s": 0.3, "api_latency_s": 2.0}
    # 500 ms - 300 ms live API = 200 ms local, + 2000 ms stored API time = 220 ms/line
    assert uncached_ms_per_line(report, llm_report) == pytest.approx(220.0)


def test_publish_has_cost_column(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    out = tmp_path / "results.md"
    monkeypatch.setattr(run, "RESULTS_PATH", out)
    dev = {"top1_acceptable": 0.8, "top3_acceptable": 0.9, "top20_acceptable": 0.95}
    run.publish(
        [
            {"system": "b3_hybrid_no_dense", "dev": dev, "ms_per_line": 28.0},
            {"system": "b5_llm_judge", "dev": dev, "ms_per_line": 900.0, "usd_per_1k_lines": 0.4},
        ],
        n_labelled=1,
        n_items=1,
    )
    text = out.read_text(encoding="utf-8")
    assert "$ / 1k lines" in text
    assert "| 28.00 | 0.000 |" in text and "| 900.00 | 0.400 |" in text


def test_cache_key_changes_with_input(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    call(llm, "a")
    call(llm, "b")
    assert len(fake.calls) == 2


def test_cache_tag_asks_again_without_touching_the_untagged_answer(tmp_path: Path) -> None:
    answers = iter(["first", "second", "third"])
    fake = FakeMessages(lambda fields, kw: Echo(answer=next(answers)))
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    assert call(llm).answer == "first"
    tagged = llm.structured(
        purpose="test",
        system="sys",
        user="hello",
        schema=Echo,
        prompt_version="v1",
        max_tokens=50,
        cache_tag="rerun1",
    )
    assert tagged.answer == "second"  # a new call, not the cached answer
    assert fake.calls[0] == fake.calls[1]  # same request: the tag only changes the cache key
    assert call(llm).answer == "first"  # the untagged answer is untouched
    assert len(fake.calls) == 2


def test_publish_keeps_the_ablations_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "results.md"
    out.write_text(f"# old\n\n{run.ABLATIONS_MARKER}\n\n## Ablations\nkeep me\n", encoding="utf-8")
    monkeypatch.setattr(run, "RESULTS_PATH", out)
    dev = {"top1_acceptable": 0.8, "top3_acceptable": 0.9, "top20_acceptable": 0.95, "n_match": 96}
    run.publish([{"system": "b5_llm_judge", "dev": dev, "ms_per_line": 1.0}], 1, 1)
    text = out.read_text(encoding="utf-8")
    assert "# old" not in text and "keep me" in text
    assert "With 96 match lines, one line is about 1.0 points" in text


def test_budget_blocks_before_calling(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    llm = LLMClient(settings(tmp_path, total=0.0000001), messages_api=fake)
    with pytest.raises(BudgetExceededError):
        call(llm)
    assert fake.calls == []


def test_per_run_cap(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    llm = LLMClient(settings(tmp_path, per_run=0.00015), messages_api=fake)
    call(llm, "first")  # ~$0.00015 actual
    with pytest.raises(BudgetExceededError, match="per-run"):
        call(llm, "second")


def test_spend_persists_across_clients(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    call(LLMClient(settings(tmp_path), messages_api=fake), "x")
    assert LLMClient(settings(tmp_path), messages_api=fake).budget.total_spend() > 0


def test_refusal_raises_and_is_still_billed(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: None, stop_reason="refusal")
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    with pytest.raises(LLMError, match="refused"):
        call(llm)
    assert llm.budget.total_spend() > 0
    assert len(llm.cache) == 0  # failures are not cached


def test_truncation_raises_and_is_still_billed(tmp_path: Path) -> None:
    # Haiku 5.5's thinking counts toward max_tokens, so the JSON can stop mid-string.
    fake = FakeMessages(lambda fields, kw: '{"answer": "o', stop_reason="max_tokens")
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    with pytest.raises(LLMError, match="truncated"):
        call(llm)
    assert llm.budget.total_spend() > 0


def test_invalid_json_is_an_llm_error_and_still_billed(tmp_path: Path) -> None:
    # The first paid run crashed here: the SDK's parse() raised a pydantic error before
    # usage was recorded. It must become an LLMError (a counted fallback) after billing.
    fake = FakeMessages(lambda fields, kw: '{"answer": "o')
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    with pytest.raises(LLMError, match="schema validation"):
        call(llm)
    assert llm.budget.total_spend() > 0
    assert len(llm.cache) == 0


def test_answer_is_read_after_thinking_blocks(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    assert call(LLMClient(settings(tmp_path), messages_api=fake)).answer == "ok"


def test_request_shape(tmp_path: Path) -> None:
    fake = FakeMessages(lambda fields, kw: Echo(answer="ok"))
    call(LLMClient(settings(tmp_path), messages_api=fake))
    sent = fake.calls[0]
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"]["effort"] == "low"
    assert sent["output_config"]["format"]["type"] == "json_schema"
    assert sent["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert sent["system"][0]["cache_control"] == {"type": "ephemeral"}


def extraction(**overrides: Any) -> DoorExtraction:
    base: dict[str, Any] = dict.fromkeys(DoorExtraction.model_fields)
    base |= {
        "is_door": True,
        "external": False,
        "bespoke": False,
        "made_to_measure": False,
        "multi_product": False,
        "range_in_vocabulary": True,
    }
    return DoorExtraction(**(base | overrides))


def test_merge_rules_win_on_size_llm_fills_gaps() -> None:
    parsed = parse_line("mexicano 686 x 1981", vocabulary=["mexicano"])
    merged = merge(
        parsed,
        extraction(width_mm=999, height_mm=2222, finish="prefinished", range_name="Mexicano"),
    )
    assert merged.sizes.size == Size(1981, 686)  # rules kept
    assert merged.finish == "prefinished"  # filled by LLM
    assert merged.range_hint == "Mexicano"


def test_merge_uses_llm_size_when_rules_found_none() -> None:
    parsed = parse_line("mexicano two foot six by six six", vocabulary=["mexicano"])
    merged = merge(parsed, extraction(width_mm=762, height_mm=1981))
    assert merged.sizes.size == Size(1981, 762)


def test_merge_never_overrides_a_stated_attribute() -> None:
    parsed = parse_line("ely unfinished fd30 686 x 1981", vocabulary=["unfinished"])
    merged = merge(parsed, extraction(finish="prefinished", fire_rating=60))
    assert (merged.finish, merged.fire_rating) == ("unfinished", 30)


def test_merge_llm_can_mark_a_line_altered() -> None:
    parsed = parse_line("ely oak door prefinished 610 x 1981 shortened 100mm", vocabulary=["ely"])
    assert not parsed.sizes.altered  # regex misses "shortened"
    merged = merge(parsed, extraction(bespoke=True))
    assert merged.sizes.altered and merged.sizes.size == Size(1981, 610)


def test_merge_llm_made_to_measure_is_not_altered() -> None:
    parsed = parse_line("oak door 700 x 1500 to order", vocabulary=["oak"])
    merged = merge(parsed, extraction(bespoke=True, made_to_measure=True))
    assert merged.sizes.bespoke and not merged.sizes.altered


def test_prompts_follow_policy_v2() -> None:
    assert "before** the alteration" in judge_prompt()
    assert "made_to_measure" in extract_prompt(("Ely",))


def test_frozen_judge_prompts_still_load_with_their_own_schema() -> None:
    # Comparison rows replay cached answers: the prompt file and field order must not drift.
    for version in ("judge_v2", "judge_v4"):
        assert "before** the alteration" in judge_prompt(version)
    assert next(iter(decision_schema_v2(("A1",)).model_fields)) == "choice"
    assert next(iter(decision_schema(("A1",)).model_fields)) == "reason"  # reason first from v4


def test_range_list_prompt_is_filled_and_v4_is_unchanged() -> None:
    filled = full_system_prompt("judge_v4_ranges", ("Ely", "Mexicano"))
    assert "Catalogue ranges (all suppliers): Ely, Mexicano" in filled
    assert "{range_vocabulary}" not in filled
    with pytest.raises(ValueError, match="range names"):
        full_system_prompt("judge_v4_ranges")
    # judge_v4 has no slot, so passing ranges can't change its prompt (or its cache keys).
    assert full_system_prompt("judge_v4", ("Ely",)) == judge_prompt("judge_v4")


def test_judge_schema_only_allows_candidates_or_none() -> None:
    schema = decision_schema(("A1", "B2"))
    assert schema(choice="NONE", confidence="low", reason="r")
    with pytest.raises(ValidationError):
        schema(choice="INVENTED", confidence="high", reason="r")


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def fake_door_llm(tmp_path: Path, judge_choice: str | None) -> tuple[LLMClient, FakeMessages]:
    def respond(fields: set[str], kw: dict[str, Any]) -> BaseModel | dict[str, str]:
        if "choice" in fields:
            first_code = kw["messages"][0]["content"].split("Candidates:\n")[1].split(":")[0]
            return {"choice": judge_choice or first_code, "confidence": "high", "reason": "test"}
        return extraction(range_name="Mexicano")

    fake = FakeMessages(respond)
    return LLMClient(settings(tmp_path), messages_api=fake), fake


def test_judge_matcher_puts_choice_first(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    llm, _ = fake_door_llm(tmp_path, "PFOMEX24")
    ranked = LLMJudgeMatcher(catalogue, llm).rank("oak mexicano prefinished 610 x 1981")
    assert ranked[0].code == "PFOMEX24"
    assert ranked[0].score == 0.95


def test_judge_none_pushes_scores_below_threshold(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    llm, _ = fake_door_llm(tmp_path, "NONE")
    ranked = LLMJudgeMatcher(catalogue, llm).rank("oak mexicano prefinished 610 x 1981")
    assert ranked and max(r.score for r in ranked) <= 0.05


def test_pii_is_scrubbed_before_sending(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    llm, fake = fake_door_llm(tmp_path, None)
    LLMJudgeMatcher(catalogue, llm).rank("12 example st: ely oak 686 x 1981")
    assert all("example st" not in c["messages"][0]["content"] for c in fake.calls)
    assert any("[ADDRESS]" in c["messages"][0]["content"] for c in fake.calls)


def test_matcher_falls_back_when_llm_unavailable(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    llm = LLMClient(settings(tmp_path, total=0.0), messages_api=FakeMessages(lambda f, k: None))
    matcher = LLMJudgeMatcher(catalogue, llm)
    ranked = matcher.rank("white textured mexicano 762 x 1981")
    assert ranked[0].code == "TEXMEX5P30"  # rules-only result still returned
    assert matcher.fallbacks == 1 and matcher.base.fallbacks == 1
    assert matcher.last_error and "BudgetExceededError" in matcher.last_error


def test_judge_matcher_predicts_altered_from_merged_parse(
    tmp_path: Path, catalogue: pd.DataFrame
) -> None:
    llm, _ = fake_door_llm(tmp_path, None)
    matcher = LLMJudgeMatcher(catalogue, llm)
    assert matcher.predict_altered("ely oak door prefinished 610 x 1981 cut down to 560 x 1981")
    assert not matcher.predict_altered("ely oak door prefinished 610 x 1981")


def test_separate_judge_llm_gets_the_judge_calls(tmp_path: Path, catalogue: pd.DataFrame) -> None:
    llm, fake = fake_door_llm(tmp_path, None)
    judge_llm, judge_fake = fake_door_llm(tmp_path / "judge", "PFOMEX24")
    matcher = LLMJudgeMatcher(catalogue, llm, judge_llm=judge_llm, name="b5_other_judge")
    assert matcher.rank("oak mexicano prefinished 610 x 1981")[0].code == "PFOMEX24"
    assert all("choice" not in json.dumps(c["output_config"]) for c in fake.calls)
    assert len(judge_fake.calls) == 1 and matcher.name == "b5_other_judge"
    summary = run.llm_summary(matcher, 1)
    assert summary is not None and summary["api_calls"] == 2


def test_paid_systems_are_never_in_the_default_run() -> None:
    assert not set(LLM_SYSTEMS) & set(SYSTEMS)


def test_missing_credentials_become_a_clear_llm_error(tmp_path: Path) -> None:
    class NoAuth:
        def create(self, **kwargs: Any) -> Any:
            raise TypeError('"Could not resolve authentication method. Expected one of api_key"')

    llm = LLMClient(settings(tmp_path), messages_api=NoAuth())
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        call(llm)
    assert llm.budget.total_spend() == 0
