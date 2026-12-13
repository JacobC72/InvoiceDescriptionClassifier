"""LLM layer tests with a fake Messages API: no network, no spend."""

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pandas as pd
import pytest
from pydantic import BaseModel, ValidationError

from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.eval.run import LLM_SYSTEMS, SYSTEMS
from resolver.llm.budget import BudgetExceededError, Usage, cost_usd
from resolver.llm.client import LLMClient, LLMError
from resolver.llm.config import LLMSettings
from resolver.llm.extract import DoorExtraction, merge
from resolver.llm.extract import system_prompt as extract_prompt
from resolver.llm.judge import decision_schema
from resolver.llm.judge import system_prompt as judge_prompt
from resolver.llm.matchers import LLMJudgeMatcher
from resolver.normalise.dimensions import Size
from resolver.normalise.parse import parse_line


class FakeMessages:
    """Stands in for client.messages; returns whatever `respond(schema, kwargs)` builds."""

    def __init__(self, respond: Any, stop_reason: str = "end_turn") -> None:
        self.respond = respond
        self.stop_reason = stop_reason
        self.calls: list[dict[str, Any]] = []

    def parse(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        return SimpleNamespace(
            parsed_output=self.respond(kwargs["output_format"], kwargs),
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
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    assert call(llm).answer == "ok"
    spent = llm.budget.total_spend()
    assert call(llm).answer == "ok"
    assert len(fake.calls) == 1
    assert llm.cache_hits == 1
    assert llm.budget.total_spend() == spent > 0


def test_cache_key_changes_with_input(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    call(llm, "a")
    call(llm, "b")
    assert len(fake.calls) == 2


def test_budget_blocks_before_calling(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    llm = LLMClient(settings(tmp_path, total=0.0000001), messages_api=fake)
    with pytest.raises(BudgetExceededError):
        call(llm)
    assert fake.calls == []


def test_per_run_cap(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    llm = LLMClient(settings(tmp_path, per_run=0.00015), messages_api=fake)
    call(llm, "first")  # ~$0.00015 actual
    with pytest.raises(BudgetExceededError, match="per-run"):
        call(llm, "second")


def test_spend_persists_across_clients(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    call(LLMClient(settings(tmp_path), messages_api=fake), "x")
    assert LLMClient(settings(tmp_path), messages_api=fake).budget.total_spend() > 0


def test_refusal_raises_and_is_still_billed(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: None, stop_reason="refusal")
    llm = LLMClient(settings(tmp_path), messages_api=fake)
    with pytest.raises(LLMError, match="refused"):
        call(llm)
    assert llm.budget.total_spend() > 0
    assert len(llm.cache) == 0  # failures are not cached


def test_truncation_raises(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: None, stop_reason="max_tokens")
    with pytest.raises(LLMError, match="truncated"):
        call(LLMClient(settings(tmp_path), messages_api=fake))


def test_request_shape(tmp_path: Path) -> None:
    fake = FakeMessages(lambda schema, kw: schema(answer="ok"))
    call(LLMClient(settings(tmp_path), messages_api=fake))
    sent = fake.calls[0]
    assert sent["model"] == "claude-haiku-5-5"
    assert sent["output_config"] == {"effort": "low"}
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
    def respond(schema: type[BaseModel], kw: dict[str, Any]) -> BaseModel:
        if "choice" in schema.model_fields:
            first_code = kw["messages"][0]["content"].split("Candidates:\n")[1].split(":")[0]
            return schema(choice=judge_choice or first_code, confidence="high", reason="test")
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
    llm = LLMClient(settings(tmp_path, total=0.0), messages_api=FakeMessages(lambda s, k: None))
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


def test_paid_systems_are_never_in_the_default_run() -> None:
    assert not set(LLM_SYSTEMS) & set(SYSTEMS)


def test_missing_credentials_become_a_clear_llm_error(tmp_path: Path) -> None:
    class NoAuth:
        def parse(self, **kwargs: Any) -> Any:
            raise TypeError('"Could not resolve authentication method. Expected one of api_key"')

    llm = LLMClient(settings(tmp_path), messages_api=NoAuth())
    with pytest.raises(LLMError, match="ANTHROPIC_API_KEY"):
        call(llm)
    assert llm.budget.total_spend() == 0
