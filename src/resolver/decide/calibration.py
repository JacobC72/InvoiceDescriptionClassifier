"""Calibration evidence for the decision policy: reliability per judge answer, exact
binomial bounds, the REVIEW threshold, and what a policy does to a set of lines.

The judge gives only three confidence levels plus NONE, and on dev it is almost never
wrong when it picks, so there's no curve for isotonic or temperature scaling to learn.
The honest calibration is a reliability table with exact (Clopper-Pearson) bounds.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from resolver.decide.policy import Decision, Policy
from resolver.eval.metrics import Case
from resolver.llm.matchers import CONFIDENCE_SCORE

LEVELS = ("high", "medium", "low", "NONE")


def level_of(judge_score: float) -> str:
    """The judge's answer from its score (scores below every pick are NONE or fallbacks)."""
    for name, score in sorted(CONFIDENCE_SCORE.items(), key=lambda kv: -kv[1]):
        if judge_score >= score - 1e-9:
            return name
    return "NONE"


def _upper_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p)."""
    return sum(math.comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k, n + 1))


def precision_lower_bound(correct: int, n: int, confidence: float = 0.95) -> float:
    """One-sided exact (Clopper-Pearson) lower bound on a proportion.

    0 errors in 79 gives about 0.963: "at least 96% with 95% confidence", not 100%.
    """
    if n == 0:
        return float("nan")
    if correct == 0:
        return 0.0
    alpha = 1 - confidence
    lo, hi = 0.0, 1.0
    for _ in range(60):  # bisection: the bound is the p where P(X >= correct) = alpha
        mid = (lo + hi) / 2
        if _upper_tail(correct, n, mid) < alpha:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass(frozen=True)
class Scored:
    """One line with the two signals the policy reads."""

    case: Case
    retrieval_score: float

    @property
    def judge_score(self) -> float:
        return self.case.top.score if self.case.top is not None else 0.0

    @property
    def level(self) -> str:
        return level_of(self.judge_score)

    @property
    def fixable(self) -> bool:
        """A line with a code whose acceptable product is in the top 3 shown to a reviewer."""
        return self.case.is_match and any(
            r.code in self.case.acceptable for r in self.case.ranked[:3]
        )


@dataclass(frozen=True)
class Reliability:
    level: str
    n: int
    right: int  # picked an acceptable code
    wrong_code: int  # picked a code, the line has another
    no_code: int  # the line has no code (for a pick, a wrong assign; for NONE, correct)

    @property
    def has_code(self) -> int:
        """For NONE: lines the judge refused that do have a code."""
        return self.n - self.no_code


def reliability(rows: Sequence[Scored]) -> list[Reliability]:
    table = []
    for level in LEVELS:
        group = [r for r in rows if r.level == level]
        right = sum(r.case.is_match and r.case.top_correct() for r in group)
        no_code = sum(not r.case.is_match for r in group)
        wrong = 0 if level == "NONE" else len(group) - right - no_code
        table.append(
            Reliability(level, len(group), 0 if level == "NONE" else right, wrong, no_code)
        )
    return table


def choose_tau_review(rows: Sequence[Scored], target_recall: float = 0.8) -> float:
    """Highest retrieval threshold that sends >= target_recall of the fixable NONE lines
    (a code exists and is in the top 3) to REVIEW. NaN when there are none."""
    scores = sorted(
        (r.retrieval_score for r in rows if r.level == "NONE" and r.fixable), reverse=True
    )
    if not scores:
        return float("nan")
    return scores[math.ceil(target_recall * len(scores)) - 1]


@dataclass(frozen=True)
class Outcome:
    n: int
    assigned: int
    assigned_right: int
    review: int
    review_fixable: int  # REVIEW lines whose acceptable code is in the top 3
    review_no_code: int
    no_match: int
    no_match_right: int  # NO_MATCH on a line with no code
    match_lines_lost: int  # lines with a code that end as NO_MATCH
    fixable_none: int  # NONE lines a reviewer could fix (the REVIEW threshold's target)
    fixable_none_reviewed: int
    no_code: int  # lines with no code at all

    @property
    def coverage(self) -> float:
        return self.assigned / self.n if self.n else float("nan")

    @property
    def precision(self) -> float:
        return self.assigned_right / self.assigned if self.assigned else float("nan")

    @property
    def precision_lb(self) -> float:
        return precision_lower_bound(self.assigned_right, self.assigned)

    @property
    def no_match_f1(self) -> float:
        tp = self.no_match_right
        fp = self.match_lines_lost
        fn = self.no_code - tp
        return 2 * tp / (2 * tp + fp + fn) if tp else 0.0


def apply(rows: Sequence[Scored], policy: Policy) -> Outcome:
    decided = [(r, policy.decide(r.judge_score, r.retrieval_score)) for r in rows]
    assigned = [r for r, d in decided if d is Decision.ASSIGN]
    review = [r for r, d in decided if d is Decision.REVIEW]
    no_match = [r for r, d in decided if d is Decision.NO_MATCH]
    none_fixable = [(r, d) for r, d in decided if r.level == "NONE" and r.fixable]
    return Outcome(
        n=len(rows),
        assigned=len(assigned),
        assigned_right=sum(r.case.is_match and r.case.top_correct() for r in assigned),
        review=len(review),
        review_fixable=sum(r.fixable for r in review),
        review_no_code=sum(not r.case.is_match for r in review),
        no_match=len(no_match),
        no_match_right=sum(not r.case.is_match for r in no_match),
        match_lines_lost=sum(r.case.is_match for r in no_match),
        fixable_none=len(none_fixable),
        fixable_none_reviewed=sum(d is Decision.REVIEW for _, d in none_fixable),
        no_code=sum(not r.case.is_match for r in rows),
    )
