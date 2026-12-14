"""Metric tests on hand-built cases (no invoice data needed)."""

import math
from datetime import UTC, date, datetime

import pytest

from resolver.eval.metrics import (
    Case,
    altered_scores,
    bootstrap_ci,
    mrr,
    no_match_scores,
    point_at,
    precision_coverage_curve,
    summarise,
    threshold_for_precision,
    topk_recall,
)
from resolver.eval.run import outcome
from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel, NoMatchReason, Split


def case(
    gold: list[str],
    ranked: list[tuple[str, float]],
    alternatives: list[str] | None = None,
    occurrences: int = 1,
) -> Case:
    item = GoldItem(
        id="x",
        split=Split.DEV,
        description="d",
        invoice_date=date(2023, 1, 1),
        occurrences=occurrences,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )
    label = GoldLabel(
        id="x",
        codes=gold,
        alternatives=alternatives or [],
        no_match_reason=None if gold else NoMatchReason.BESPOKE_SIZE,
        catalogue_sha256="sha",
        labelled_at=datetime.now(UTC),
    )
    return Case(item, label, [Ranked(code=c, score=s) for c, s in ranked])


CASES = [
    case(["A"], [("A", 0.9), ("B", 0.5)]),  # right, confident
    case(["A"], [("B", 0.8), ("A", 0.7)]),  # wrong top-1, right at rank 2
    case(["C"], [("D", 0.4)]),  # retrieval miss
    case([], [("E", 0.3)]),  # NO_MATCH line, low score
    case([], []),  # NO_MATCH line, nothing retrieved
]


def test_topk_recall_and_mrr_ignore_no_match_lines() -> None:
    assert topk_recall(CASES, 1) == pytest.approx(1 / 3)
    assert topk_recall(CASES, 2) == pytest.approx(2 / 3)
    assert mrr(CASES) == pytest.approx((1 + 0.5 + 0) / 3)


def test_alternatives_count_as_acceptable_but_not_strict() -> None:
    c = case(["A"], [("B", 0.9)], alternatives=["B"])
    assert topk_recall([c], 1, strict=False) == 1.0
    assert topk_recall([c], 1, strict=True) == 0.0


def test_summary_top_k_is_consistent_when_acceptable() -> None:
    # Top-1 is an ≈ alternative and the labelled code is 2nd: strict top-3 used to read
    # below acceptable top-1. Acceptable top-k can't fall as k grows.
    c = case(["A"], [("B", 0.9), ("C", 0.8)], alternatives=["B"])
    s = summarise([c], threshold=None, ci=False)
    assert s["top1_acceptable"] == s["top3_acceptable"] == s["top20_acceptable"] == 1.0
    assert s["top3_strict"] == 0.0
    assert s["mrr_acceptable"] == 1.0 and s["mrr_strict"] == 0.0


def test_point_at_threshold() -> None:
    point = point_at(CASES, 0.75)  # assigns cases 0 (right) and 1 (wrong)
    assert point.n_assigned == 2
    assert point.coverage == pytest.approx(2 / 5)
    assert point.precision == pytest.approx(0.5)


def test_assigning_a_no_match_line_is_an_error() -> None:
    point = point_at([case([], [("E", 0.99)])], 0.5)
    assert point.precision == 0.0


def test_curve_and_threshold_choice() -> None:
    curve = precision_coverage_curve(CASES)
    assert [p.threshold for p in curve] == [0.9, 0.8, 0.4, 0.3]
    # Only the strictest threshold keeps 100% precision.
    assert threshold_for_precision(CASES, 1.0) == 0.9
    assert threshold_for_precision([case([], [("E", 0.9)])], 0.98) is None


def test_no_match_scores() -> None:
    scores = no_match_scores(CASES, 0.75)
    # predicted NO_MATCH: cases 2, 3, 4; actual NO_MATCH: cases 3, 4
    assert scores.precision == pytest.approx(2 / 3)
    assert scores.recall == 1.0
    assert scores.support == 2


def test_assign_nothing_policy() -> None:
    point = point_at(CASES, math.inf)
    assert point.coverage == 0.0
    assert no_match_scores(CASES, math.inf).recall == 1.0


def test_bootstrap_ci_brackets_the_estimate() -> None:
    cases = [case(["A"], [("A", 1.0)])] * 30 + [case(["A"], [("B", 1.0)])] * 10
    lo, hi = bootstrap_ci(cases, lambda cs: topk_recall(cs, 1), n=300)
    assert lo < 0.75 < hi


@pytest.mark.parametrize(
    ("c", "expected"),
    [
        (CASES[0], "correct_assign"),
        (CASES[1], "wrong_assign"),
        (CASES[2], "held_back_retrieval_miss"),
        (CASES[3], "correct_no_match"),
        (case([], [("E", 0.99)]), "assigned_no_match_line"),
        (case(["A"], [("B", 0.5), ("A", 0.4)]), "held_back_in_top20"),
    ],
)
def test_failure_outcomes(c: Case, expected: str) -> None:
    assert outcome(c, 0.75) == expected


def test_altered_flag_scored_on_match_lines_only() -> None:
    def with_flag(gold: list[str], label_altered: bool, pred: bool) -> Case:
        c = case(gold, [("A", 0.9)])
        label = c.label.model_copy(update={"altered": label_altered})
        return Case(c.item, label, c.ranked, pred_altered=pred)

    cases = [
        with_flag(["A"], True, True),  # tp
        with_flag(["A"], False, True),  # fp
        with_flag(["A"], True, False),  # fn
        with_flag(["A"], False, False),  # tn
        with_flag([], False, True),  # NO_MATCH line: ignored
    ]
    scores = altered_scores(cases)
    assert scores is not None
    assert (scores.precision, scores.recall, scores.support) == (0.5, 0.5, 2)


def test_altered_scores_none_when_not_predicted() -> None:
    assert altered_scores([case(["A"], [("A", 0.9)])]) is None
