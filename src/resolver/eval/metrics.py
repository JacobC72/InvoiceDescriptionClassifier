"""Metrics for invoice-line -> product-code resolution.

Three questions, answered separately:
1. Ranking: is the right product near the top? (top-k recall, MRR, on lines that have one)
2. Deciding: if we auto-ASSIGN everything scoring >= tau, how many lines get coded
   (coverage) and how many of those codes are right (precision)?
3. Abstaining: does the system say NO_MATCH for the lines that have no code?

A prediction counts as *acceptable* if it is the labelled product or one of the labeller's
equally plausible alternatives (≈). *Strict* only accepts the labelled product.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from resolver.eval.types import Ranked
from resolver.gold.schema import GoldItem, GoldLabel


@dataclass(frozen=True)
class Case:
    item: GoldItem
    label: GoldLabel
    ranked: list[Ranked]
    pred_altered: bool | None = None  # the system's altered flag (None = not predicted)

    @property
    def is_match(self) -> bool:
        return self.label.is_match

    @property
    def gold(self) -> set[str]:
        return set(self.label.codes)

    @property
    def acceptable(self) -> set[str]:
        return set(self.label.codes) | set(self.label.alternatives)

    @property
    def top(self) -> Ranked | None:
        return self.ranked[0] if self.ranked else None

    def top_correct(self, strict: bool = False) -> bool:
        top = self.top
        return top is not None and top.code in (self.gold if strict else self.acceptable)


# ---------- 1. ranking ----------


def topk_recall(cases: Sequence[Case], k: int, strict: bool = True) -> float:
    match = [c for c in cases if c.is_match]
    if not match:
        return float("nan")
    hits = sum(
        any(r.code in (c.gold if strict else c.acceptable) for r in c.ranked[:k]) for c in match
    )
    return hits / len(match)


def mrr(cases: Sequence[Case], strict: bool = True) -> float:
    match = [c for c in cases if c.is_match]
    if not match:
        return float("nan")
    total = 0.0
    for c in match:
        ok = c.gold if strict else c.acceptable
        for rank, r in enumerate(c.ranked, start=1):
            if r.code in ok:
                total += 1 / rank
                break
    return total / len(match)


# ---------- 2. deciding: precision / coverage ----------


@dataclass(frozen=True)
class OperatingPoint:
    threshold: float
    coverage: float  # share of ALL lines auto-assigned
    precision: float  # share of assigned lines whose code is acceptable
    n_assigned: int


def assigned(case: Case, threshold: float) -> bool:
    return case.top is not None and case.top.score >= threshold


def point_at(cases: Sequence[Case], threshold: float) -> OperatingPoint:
    chosen = [c for c in cases if assigned(c, threshold)]
    correct = sum(c.is_match and c.top_correct() for c in chosen)
    return OperatingPoint(
        threshold=threshold,
        coverage=len(chosen) / len(cases) if cases else float("nan"),
        precision=correct / len(chosen) if chosen else float("nan"),
        n_assigned=len(chosen),
    )


def precision_coverage_curve(cases: Sequence[Case]) -> list[OperatingPoint]:
    """One point per distinct top score, from strictest (highest) threshold down."""
    scores = sorted({c.top.score for c in cases if c.top is not None}, reverse=True)
    return [point_at(cases, t) for t in scores]


def threshold_for_precision(cases: Sequence[Case], target: float) -> float | None:
    """Lowest threshold whose ASSIGN precision is still >= target (max coverage).

    Choose this on dev, then apply the same threshold to test.
    """
    best: OperatingPoint | None = None
    for point in precision_coverage_curve(cases):
        if point.precision >= target and (best is None or point.coverage > best.coverage):
            best = point
    return best.threshold if best else None


# ---------- 3. abstaining ----------


@dataclass(frozen=True)
class NoMatchScores:
    precision: float
    recall: float
    f1: float
    support: int


def no_match_scores(cases: Sequence[Case], threshold: float) -> NoMatchScores:
    """A line is predicted NO_MATCH when nothing scores >= threshold."""
    predicted = [not assigned(c, threshold) for c in cases]
    actual = [not c.is_match for c in cases]
    tp = sum(p and a for p, a in zip(predicted, actual, strict=True))
    fp = sum(p and not a for p, a in zip(predicted, actual, strict=True))
    fn = sum(a and not p for p, a in zip(predicted, actual, strict=True))
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    f1 = (
        2 * precision * recall / (precision + recall)
        if tp and not np.isnan(precision + recall)
        else 0.0
    )
    return NoMatchScores(precision, recall, f1, support=sum(actual))


def altered_scores(cases: Sequence[Case]) -> NoMatchScores | None:
    """Precision / recall of the altered flag (policy v2) on lines that have a code.

    Only match lines count: on a NO_MATCH line there's no base door to flag.
    None when the system doesn't predict the flag.
    """
    scored = [c for c in cases if c.is_match and c.pred_altered is not None]
    if not scored:
        return None
    tp = sum(bool(c.pred_altered) and c.label.altered for c in scored)
    fp = sum(bool(c.pred_altered) and not c.label.altered for c in scored)
    fn = sum(not c.pred_altered and c.label.altered for c in scored)
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * tp / (2 * tp + fp + fn) if tp else 0.0
    return NoMatchScores(precision, recall, f1, support=sum(c.label.altered for c in scored))


# ---------- uncertainty ----------


def bootstrap_ci[T](
    cases: Sequence[T],
    metric: Callable[[Sequence[T]], float],
    n: int = 1000,
    seed: int = 0,
    alpha: float = 0.05,
) -> tuple[float, float]:
    """Percentile bootstrap over gold items (Cases, or anything wrapping one)."""
    if not cases:
        return (float("nan"), float("nan"))
    rng = np.random.default_rng(seed)
    values = []
    for _ in range(n):
        sample = [cases[i] for i in rng.integers(0, len(cases), len(cases))]
        value = metric(sample)
        if not np.isnan(value):
            values.append(value)
    if not values:
        return (float("nan"), float("nan"))
    lo, hi = np.percentile(values, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return (float(lo), float(hi))


# ---------- summary ----------

TOP_K = (1, 3, 5, 20)


def summarise(cases: Sequence[Case], threshold: float | None, ci: bool = True) -> dict[str, object]:
    match = [c for c in cases if c.is_match]
    summary: dict[str, object] = {
        "n_items": len(cases),
        "n_match": len(match),
        "n_no_match": len(cases) - len(match),
        "n_multi_product": sum(len(c.label.codes) > 1 for c in cases),
        # Every top-k is reported both ways; the leaderboard uses acceptable throughout,
        # so top-3 can never read below top-1.
        **{
            f"top{k}_{kind}": topk_recall(cases, k, strict=kind == "strict")
            for k in TOP_K
            for kind in ("acceptable", "strict")
        },
        "mrr_acceptable": mrr(cases, strict=False),
        "mrr_strict": mrr(cases, strict=True),
        "top1_weighted_by_occurrences": _weighted_top1(match),
    }
    alt = altered_scores(cases)
    if alt is not None:
        summary |= {
            "n_altered": alt.support,
            "altered_precision": alt.precision,
            "altered_recall": alt.recall,
            "altered_f1": alt.f1,
        }
    if ci:
        summary["top1_acceptable_ci95"] = bootstrap_ci(
            cases, lambda cs: topk_recall(cs, 1, strict=False)
        )
    if threshold is not None:
        point = point_at(cases, threshold)
        nm = no_match_scores(cases, threshold)
        summary |= {
            "threshold": threshold,
            "assign_coverage": point.coverage,
            "assign_precision": point.precision,
            "n_assigned": point.n_assigned,
            "no_match_precision": nm.precision,
            "no_match_recall": nm.recall,
            "no_match_f1": nm.f1,
        }
        if ci:
            summary["assign_precision_ci95"] = bootstrap_ci(
                cases, lambda cs: point_at(cs, threshold).precision
            )
            summary["assign_coverage_ci95"] = bootstrap_ci(
                cases, lambda cs: point_at(cs, threshold).coverage
            )
    return summary


def _weighted_top1(match: Sequence[Case]) -> float:
    """Top-1 over invoice *lines* rather than unique texts (repeats count each time)."""
    total = sum(c.item.occurrences for c in match)
    if not total:
        return float("nan")
    return sum(c.item.occurrences for c in match if c.top_correct()) / total


def slice_table(
    cases: Sequence[Case], key: Callable[[Case], str], threshold: float | None
) -> dict[str, dict[str, float]]:
    groups: dict[str, list[Case]] = {}
    for c in cases:
        groups.setdefault(key(c), []).append(c)
    table: dict[str, dict[str, float]] = {}
    for name, group in sorted(groups.items()):
        row: dict[str, float] = {
            "n": len(group),
            "top1_acceptable": topk_recall(group, 1, strict=False),
            "top3_acceptable": topk_recall(group, 3, strict=False),
        }
        if threshold is not None:
            row["assign_coverage"] = point_at(group, threshold).coverage
            row["assign_precision"] = point_at(group, threshold).precision
            nm_group = [c for c in group if not c.is_match]
            if nm_group:
                row["no_match_recall"] = no_match_scores(nm_group, threshold).recall
        table[name] = row
    return table
