"""Ablation helpers on hand-built cases (no invoice data, no LLM)."""

from datetime import UTC, date, datetime

from resolver.eval.ablations import changed_lines, choice, sample_gold
from resolver.eval.metrics import Case
from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel, Split


def item(i: int) -> GoldItem:
    return GoldItem(
        id=f"id{i:03}",
        split=Split.DEV,
        description=f"line {i}",
        invoice_date=date(2023, 1, 1),
        occurrences=1,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )


def label(i: int) -> GoldLabel:
    return GoldLabel(
        id=f"id{i:03}", codes=["A"], catalogue_sha256="sha", labelled_at=datetime.now(UTC)
    )


def case(i: int, code: str, score: float) -> Case:
    return Case(item(i), label(i), [Ranked(code=code, score=score), Ranked(code="Z", score=0.01)])


def test_sample_is_fixed_and_sized() -> None:
    gold = [(item(i), label(i)) for i in range(100)]
    first = sample_gold(gold, 30)
    assert len(first) == 30 and first == sample_gold(list(reversed(gold)), 30)
    assert sample_gold(gold, None) == gold


def test_choice_reads_none_below_a_pick() -> None:
    assert choice(case(1, "A", 0.7)) == "A"
    assert choice(case(1, "A", 0.05)) == "NONE"


def test_changed_lines_separates_choice_from_confidence() -> None:
    run1 = [case(1, "A", 0.95), case(2, "A", 0.95), case(3, "A", 0.7), case(4, "A", 0.95)]
    run2 = [case(1, "A", 0.95), case(2, "B", 0.95), case(3, "A", 0.95), case(4, "A", 0.95)]
    run3 = [case(1, "A", 0.95), case(2, "A", 0.95), case(3, "A", 0.7), case(4, "A", 0.04)]
    # line 2: another code; line 4: NONE in run 3; line 3: same pick, other confidence.
    assert changed_lines([run1, run2, run3]) == (2, 1)
