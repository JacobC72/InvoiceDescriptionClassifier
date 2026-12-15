"""Phase 5 decision policy and calibration helpers (synthetic cases only)."""

import math
from datetime import UTC, date, datetime

import pytest

from resolver.decide.calibration import (
    Scored,
    apply,
    choose_tau_review,
    level_of,
    precision_lower_bound,
    reliability,
)
from resolver.decide.policy import DEFAULT_POLICY, Decision, Policy
from resolver.eval.metrics import Case
from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel, NoMatchReason, Split

POLICY = Policy(tau_assign=0.7, tau_review=0.03)


def scored(i: int, gold: str | None, ranked: list[tuple[str, float]], retrieval: float) -> Scored:
    item = GoldItem(
        id=f"id{i}",
        split=Split.DEV,
        description=f"line {i}",
        invoice_date=date(2023, 1, 1),
        occurrences=1,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )
    label = GoldLabel(
        id=f"id{i}",
        codes=[gold] if gold else [],
        no_match_reason=None if gold else NoMatchReason.NOT_IN_CATALOGUE,
        catalogue_sha256="sha",
        labelled_at=datetime.now(UTC),
    )
    return Scored(Case(item, label, [Ranked(code=c, score=s) for c, s in ranked]), retrieval)


def test_policy_branches() -> None:
    assert POLICY.decide(0.95, 0.0) is Decision.ASSIGN
    assert POLICY.decide(0.7, 0.0) is Decision.ASSIGN
    assert POLICY.decide(0.4, 0.0) is Decision.REVIEW  # a low pick is never assigned
    assert POLICY.decide(0.05, 0.031) is Decision.REVIEW  # NONE, retrieval confident
    assert POLICY.decide(0.05, 0.029) is Decision.NO_MATCH


def test_default_policy_is_frozen() -> None:
    assert DEFAULT_POLICY.tau_assign == 0.7
    assert not math.isnan(DEFAULT_POLICY.tau_review)


def test_levels() -> None:
    assert [level_of(s) for s in (0.95, 0.7, 0.4, 0.05, 0.0)] == [
        "high", "medium", "low", "NONE", "NONE",
    ]  # fmt: skip


def test_lower_bound_matches_closed_forms() -> None:
    # all correct: p^n = alpha
    assert precision_lower_bound(79, 79) == pytest.approx(0.05 ** (1 / 79), abs=1e-6)
    # 1 of 2: 1 - (1 - p)^2 = alpha
    assert precision_lower_bound(1, 2) == pytest.approx(1 - math.sqrt(0.95), abs=1e-6)
    assert precision_lower_bound(0, 5) == 0.0
    assert math.isnan(precision_lower_bound(0, 0))


def test_reliability_counts() -> None:
    rows = [
        scored(1, "A", [("A", 0.95)], 0.03),  # high, right
        scored(2, "A", [("B", 0.7)], 0.03),  # medium, wrong code
        scored(3, None, [("B", 0.7)], 0.03),  # medium, line has no code
        scored(4, None, [("B", 0.05)], 0.01),  # NONE, no code
        scored(5, "A", [("B", 0.05)], 0.01),  # NONE, has a code
    ]
    table = {r.level: r for r in reliability(rows)}
    assert (table["high"].n, table["high"].right) == (1, 1)
    assert (table["medium"].right, table["medium"].wrong_code, table["medium"].no_code) == (0, 1, 1)
    assert (table["NONE"].n, table["NONE"].no_code, table["NONE"].has_code) == (2, 1, 1)


def test_tau_review_reaches_target_recall() -> None:
    # five fixable NONE lines (gold in the top 3), one unfixable, one with no code
    rows = [scored(i, "A", [("Z", 0.05), ("A", 0.04)], s) for i, s in enumerate((5, 4, 3, 2, 1))]
    rows += [scored(9, "A", [("X", 0.05), ("Y", 0.04), ("W", 0.03), ("A", 0.02)], 9.0)]
    rows += [scored(10, None, [("X", 0.05)], 8.0)]
    assert choose_tau_review(rows, 0.8) == 2  # 4 of 5 at or above it
    assert math.isnan(choose_tau_review(rows[5:], 0.8))


def test_apply_outcome() -> None:
    rows = [
        scored(1, "A", [("A", 0.95)], 0.0),  # ASSIGN, right
        scored(2, "A", [("A", 0.4), ("B", 0.01)], 0.0),  # low pick -> REVIEW, fixable
        scored(3, "A", [("Z", 0.05), ("A", 0.04)], 0.05),  # NONE, high retrieval -> REVIEW
        scored(4, None, [("Z", 0.05)], 0.05),  # NONE, no code, high retrieval -> REVIEW
        scored(5, None, [("Z", 0.05)], 0.01),  # NO_MATCH, right
        scored(6, "A", [("Z", 0.05)], 0.01),  # NO_MATCH, a line with a code is lost
    ]
    o = apply(rows, POLICY)
    assert (o.assigned, o.assigned_right, o.coverage) == (1, 1, 1 / 6)
    assert (o.review, o.review_fixable, o.review_no_code) == (3, 2, 1)
    assert (o.no_match, o.no_match_right, o.match_lines_lost) == (2, 1, 1)
    assert (o.fixable_none, o.fixable_none_reviewed) == (1, 1)
    # NO_MATCH: tp 1, fp 1 (line 6), fn 1 (line 4 went to review) -> F1 0.5
    assert o.no_match_f1 == pytest.approx(0.5)
