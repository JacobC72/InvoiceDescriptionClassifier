"""Phase 5: calibrate b5 on dev and choose the decision policy's thresholds.

    uv run python -m resolver.eval.calibrate            # print only
    uv run python -m resolver.eval.calibrate --publish  # + docs/calibration.md and the figure

Replays the three cached judge_v4 runs (default, rerun1, rerun2) with a $0 budget, so it
never spends: a cache miss becomes a counted fallback, and nothing is published then.
Dev only. Only counts and rates are printed or written (no invoice text).
"""

import argparse
from collections.abc import Sequence

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from resolver.catalogue.build import load_catalogue
from resolver.decide.calibration import (
    Outcome,
    Reliability,
    Scored,
    apply,
    choose_tau_review,
    precision_lower_bound,
    reliability,
)
from resolver.decide.policy import DEFAULT_POLICY, Policy
from resolver.eval.run import ROOT, evaluate, load_gold
from resolver.gold.schema import Split
from resolver.llm.client import LLMClient
from resolver.llm.config import LLMSettings
from resolver.llm.matchers import CONFIDENCE_SCORE, LLMJudgeMatcher

RUNS = ("default", "rerun1", "rerun2")
REPORT_PATH = ROOT / "docs" / "calibration.md"
FIGURE_PATH = ROOT / "docs" / "figures" / "precision_coverage_dev.png"
TARGET_PRECISION = 0.98
REVIEW_RECALL = 0.8


def scored_run(tag: str, catalogue, dev) -> tuple[list[Scored], int]:  # type: ignore[no-untyped-def]
    llm = LLMClient(LLMSettings(budget_per_run_usd=0.0))  # replay only: a miss is refused
    matcher = LLMJudgeMatcher(catalogue, llm=llm, cache_tag="" if tag == "default" else tag)
    _, cases, _ = evaluate(matcher, dev, TARGET_PRECISION, include_test=False)
    rows = [Scored(c, matcher.retrieval_score(c.item.description)) for c in cases]
    return rows, matcher.fallbacks + matcher.base.fallbacks


def curve(rows: Sequence[Scored]) -> tuple[list[float], list[float]]:
    """Precision vs coverage when lines are assigned in order of (judge, retrieval) score."""
    ordered = sorted(rows, key=lambda r: (r.judge_score, r.retrieval_score), reverse=True)
    coverage, precision, right = [], [], 0
    for i, r in enumerate(ordered, start=1):
        right += r.case.is_match and r.case.top_correct()
        coverage.append(i / len(ordered))
        precision.append(right / i)
    return coverage, precision


def pct(x: float) -> str:
    return "n/a" if x != x else f"{100 * x:.1f}%"


def reliability_md(tables: dict[str, list[Reliability]]) -> list[str]:
    pooled: dict[str, list[int]] = {}
    for table in tables.values():
        for r in table:
            acc = pooled.setdefault(r.level, [0, 0, 0, 0])
            for j, v in enumerate((r.n, r.right, r.wrong_code, r.no_code)):
                acc[j] += v
    lines = [
        "| Judge answer | Answers (3 runs) | Right code | Wrong code | Line has no code |"
        " Precision of a pick | 95% lower bound |",
        "|---|--:|--:|--:|--:|--:|--:|",
    ]
    for level, (n, right, wrong, no_code) in pooled.items():
        if level == "NONE":
            lines.append(f"| NONE | {n} | — | — | {no_code} ({n - no_code} have a code) | — | — |")
        else:
            precision = right / n if n else float("nan")
            lines.append(
                f"| {level} | {n} | {right} | {wrong} | {no_code} | {pct(precision)}"
                f" | {pct(precision_lower_bound(right, n))} |"
            )
    return lines


def outcome_md(outcomes: dict[str, Outcome]) -> list[str]:
    lines = [
        "| Run | ASSIGN (coverage) | Wrong assigns | Precision, 95% lower bound | REVIEW lines |"
        " of which fixable | Fixable NONE lines reviewed | NO_MATCH lines | Lines with a code lost"
        " to NO_MATCH | NO_MATCH F1 |",
        "|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for run, o in outcomes.items():
        lines.append(
            f"| {run} | {o.assigned} ({pct(o.coverage)}) | {o.assigned - o.assigned_right}"
            f" | {pct(o.precision_lb)} | {o.review} | {o.review_fixable}"
            f" | {o.fixable_none_reviewed} of {o.fixable_none} | {o.no_match}"
            f" | {o.match_lines_lost} | {pct(o.no_match_f1)} |"
        )
    return lines


def plot(curves: dict[str, tuple[list[float], list[float]]], marks: dict[str, Outcome]) -> None:
    FIGURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=150)
    shades = {"default": "#1f5fbf", "rerun1": "#7a9fd6", "rerun2": "#b5c9e8"}
    for run, (cov, prec) in curves.items():
        ax.plot(cov, prec, color=shades[run], lw=1.6, label=f"judge run: {run}")
        o = marks[run]
        ax.plot(o.coverage, o.precision, "o", color=shades[run], ms=6)
    ax.axhline(TARGET_PRECISION, color="#888888", ls="--", lw=1)
    ax.text(0.01, TARGET_PRECISION + 0.005, "98% precision target", color="#555555", fontsize=8)
    ax.set_xlabel("Coverage (share of all dev lines assigned)")
    ax.set_ylabel("Precision of assigned lines")
    ax.set_xlim(0, 1)
    ax.set_ylim(0.5, 1.02)
    ax.set_title(
        "Precision stays ~100% through every judge pick, then falls on NONE lines", fontsize=10
    )
    ax.legend(loc="lower left", fontsize=8, frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(FIGURE_PATH)
    plt.close(fig)


def publish(
    policy: Policy,
    tables: dict[str, list[Reliability]],
    outcomes: dict[str, Outcome],
    n_fixable_default: int,
) -> None:
    covs = [o.coverage for o in outcomes.values()]
    text = [
        "# Calibration and decision policy (phase 5)",
        "",
        "_Generated by `resolver.eval.calibrate --publish`. Dev only (155 lines), b5 with"
        " `judge_v4`, three cached runs of the judge on the same extraction and candidates._",
        "",
        "## Reliability per judge answer",
        "",
        *reliability_md(tables),
        "",
        "The judge has three confidence levels plus NONE, and on dev it is almost never wrong"
        " when it picks. There is no curve for isotonic or temperature scaling to learn, so"
        " this table, with exact one-sided Clopper-Pearson bounds, is the calibration. The"
        " three runs are the same 155 lines asked three times, so pooled counts overstate the"
        " evidence; the per-run bounds below are the ones to quote.",
        "",
        "## Thresholds",
        "",
        f"- **tau_assign = {policy.tau_assign}** (the judge's *medium* or *high*). A *low* pick"
        " goes to REVIEW: it is the judge hedging, and it is where one of the two wrong picks"
        " in three runs sits. Dropping it costs under one line of coverage per run.",
        f"- **tau_review = {policy.tau_review:.4f}** on the hybrid retrieval score of the best"
        " candidate. When the judge says NONE, a line at or above it goes to REVIEW (top 3"
        " shown), below it to NO_MATCH. Chosen on the default run as the highest threshold"
        f" that sends at least {REVIEW_RECALL:.0%} of the {n_fixable_default} NONE lines a"
        " reviewer could fix (a code exists and is in the top 3) to REVIEW.",
        "",
        "## Operating point on each judge run",
        "",
        *outcome_md(outcomes),
        "",
        f"Coverage at tau_assign ranges {pct(min(covs))} to {pct(max(covs))} across the three"
        " runs. With 155 lines, one line is 0.6 points, and the judge's pick changes on 8 lines"
        " between runs, so a threshold change worth less than ~5% of lines is noise.",
        "",
        "![Precision vs coverage on dev](figures/precision_coverage_dev.png)",
        "",
        "Lines are assigned in order of judge score, then retrieval score. Dots mark"
        " tau_assign. Past them, the curve reaches the judge's NONE lines and precision falls.",
        "",
        "## Caveats",
        "",
        "- 0 errors in about 80 assigned lines shows precision is at least about 96%, not 100%."
        " The 98% target cannot be *demonstrated* on 155 lines; it needs ~150 error-free"
        " assigns for the lower bound to clear 98%.",
        "- Dev is optimistic: the judge prompt was tuned on dev, and dev labels were corrected"
        " where the model disagreed. Test runs once, with these thresholds frozen.",
        "",
    ]
    REPORT_PATH.write_text("\n".join(text), encoding="utf-8")
    print(f"Wrote {REPORT_PATH} and {FIGURE_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true")
    args = parser.parse_args()

    catalogue = load_catalogue()
    dev = [g for g in load_gold() if g[0].split == Split.DEV]
    runs: dict[str, list[Scored]] = {}
    fallbacks = 0
    for tag in RUNS:
        runs[tag], fb = scored_run(tag, catalogue, dev)
        fallbacks += fb
    if fallbacks:
        raise SystemExit(f"{fallbacks} fallbacks (cache misses?); not calibrating on them.")

    default = runs["default"]
    tau_review = choose_tau_review(default, REVIEW_RECALL)
    policy = Policy(tau_assign=CONFIDENCE_SCORE["medium"], tau_review=tau_review)
    tables = {run: reliability(rows) for run, rows in runs.items()}
    outcomes = {run: apply(rows, policy) for run, rows in runs.items()}
    n_fixable = sum(r.level == "NONE" and r.fixable for r in default)

    print(f"tau_assign={policy.tau_assign} tau_review={tau_review!r}")
    print(f"fixable NONE lines: {n_fixable}")
    if policy != DEFAULT_POLICY:
        print(f"WARNING: differs from the frozen DEFAULT_POLICY {DEFAULT_POLICY}")
    for run, o in outcomes.items():
        print(
            f"{run:8} assign={o.assigned} cov={pct(o.coverage)}"
            f" wrong={o.assigned - o.assigned_right} prec_lb={pct(o.precision_lb)}"
            f" review={o.review} (fixable {o.review_fixable},"
            f" no code {o.review_no_code}) no_match={o.no_match} lost={o.match_lines_lost}"
            f" nm_f1={pct(o.no_match_f1)}"
        )
    if args.publish:
        plot({run: curve(rows) for run, rows in runs.items()}, outcomes)
        publish(policy, tables, outcomes, n_fixable)


if __name__ == "__main__":
    main()
