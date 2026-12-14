"""Phase 4 ablations: what each part of the b5 pipeline is worth, and how noisy it is.

    uv run python -m resolver.eval.ablations --only local_judge --limit 5   # timing check
    uv run python -m resolver.eval.ablations --only rerun1                  # paid, cached after
    uv run python -m resolver.eval.ablations --publish                      # all; free once cached

Every variant is compared with the default b5 (`judge_v4`) on the same dev lines. Paid
variants go through the usual budget guard and disk cache, so --publish replays them at $0.
Only aggregate numbers are printed or published (dev only; no invoice text).

Rows:
- rerun1 / rerun2: judge_v4 asked again with the cache bypassed (extraction is replayed),
  to measure run-to-run variance before reading anything into small gaps.
- ranges: judge_v4 plus every catalogue range name in the prompt, on a 30-line dev sample.
- local_judge: a ~3B model on the CPU (Ollama) as the judge instead of Haiku.
The altered flag (rules vs LLM extraction) is scored from the default run's cases.
"""

import argparse
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import pandas as pd

from resolver.catalogue.build import load_catalogue
from resolver.eval.metrics import Case, altered_scores
from resolver.eval.run import (
    ABLATIONS_MARKER,
    RESULTS_PATH,
    evaluate,
    fmt,
    len_unique,
    llm_summary,
    load_gold,
    rules_altered,
    uncached_ms_per_line,
)
from resolver.eval.types import Matcher
from resolver.gold.schema import GoldItem, GoldLabel, Split
from resolver.llm.judge import PROMPT_VERSION as JUDGE_VERSION
from resolver.llm.local import DEFAULT_LOCAL_MODEL, OllamaClient
from resolver.llm.matchers import CONFIDENCE_SCORE, LLMJudgeMatcher

Gold = list[tuple[GoldItem, GoldLabel]]
BASELINE = "b5_llm_judge"
PICK_SCORE = min(CONFIDENCE_SCORE.values())  # a judge pick scores >= this; NONE scores below


@dataclass(frozen=True)
class Ablation:
    row: str  # name shown in the table
    build: Callable[[pd.DataFrame], Matcher]
    sample: int | None  # dev lines to run on (None = all)
    what: str


ABLATIONS: dict[str, Ablation] = {
    "rerun1": Ablation(
        f"{BASELINE} (rerun 1)",
        lambda c: LLMJudgeMatcher(c, cache_tag="rerun1", name=f"{BASELINE}_rerun1"),
        None,
        f"`{JUDGE_VERSION}` asked again, cache bypassed",
    ),
    "rerun2": Ablation(
        f"{BASELINE} (rerun 2)",
        lambda c: LLMJudgeMatcher(c, cache_tag="rerun2", name=f"{BASELINE}_rerun2"),
        None,
        f"`{JUDGE_VERSION}` asked again, cache bypassed",
    ),
    "ranges": Ablation(
        "b5_llm_judge_v4_ranges",
        lambda c: LLMJudgeMatcher(c, prompt_version="judge_v4_ranges"),
        30,
        f"`{JUDGE_VERSION}` + all catalogue range names in the prompt",
    ),
    "local_judge": Ablation(
        f"b5_local_judge ({DEFAULT_LOCAL_MODEL})",
        lambda c: LLMJudgeMatcher(
            c, judge_llm=OllamaClient(), name=f"b5_local_judge_{DEFAULT_LOCAL_MODEL}"
        ),
        None,  # ~2 min/line on the i5-10210U laptop: an overnight run, resumable from cache
        f"judge = {DEFAULT_LOCAL_MODEL} (Q4, Ollama, CPU); Haiku extraction",
    ),
}


def sample_gold(gold: Gold, n: int | None, seed: int = 0) -> Gold:
    """A fixed random sample of n items (all if n is None), in id order."""
    if n is None or n >= len(gold):
        return list(gold)
    chosen = set(random.Random(seed).sample(sorted(item.id for item, _ in gold), n))
    return sorted((g for g in gold if g[0].id in chosen), key=lambda g: g[0].id)


def choice(case: Case) -> str:
    """The judge's answer as a code, or NONE (scores below a pick are NONE or fallbacks)."""
    top = case.top
    return top.code if top is not None and top.score >= PICK_SCORE else "NONE"


def changed_lines(runs: Sequence[Sequence[Case]]) -> tuple[int, int]:
    """(lines whose choice differs in any run, lines with the same choice but another
    confidence), matched by item id."""
    by_id = [{c.item.id: c for c in run} for run in runs]
    common = set.intersection(*(set(r) for r in by_id))
    choice_changed = conf_changed = 0
    for item_id in common:
        cases = [r[item_id] for r in by_id]
        if len({choice(c) for c in cases}) > 1:
            choice_changed += 1
        elif len({round(c.top.score, 3) if c.top else None for c in cases}) > 1:
            conf_changed += 1
    return choice_changed, conf_changed


@dataclass
class Row:
    name: str
    what: str
    n: int
    report: dict[str, object]
    cases: list[Case]
    ms_per_line: float
    usd_per_1k: float
    fallbacks: int


def run_one(name: str, matcher: Matcher, what: str, gold: Gold, target: float) -> Row:
    report, cases, _ = evaluate(matcher, gold, target, include_test=False)
    llm = llm_summary(matcher, len_unique(report))
    ms = float(report["ms_per_line"])  # type: ignore[arg-type]
    usd = 0.0
    fallbacks = 0
    if llm:
        ms = uncached_ms_per_line(report, llm)
        usd = float(llm["usd_per_1k_lines"])  # type: ignore[arg-type]
        fallbacks = int(llm["fallbacks"] or 0) + int(llm["extract_fallbacks"] or 0)  # type: ignore[call-overload]
        print(
            f"  {name}: api_calls={llm['api_calls']} cache_hits={llm['cache_hits']} "
            f"run_spend=${float(llm['run_spend_usd']):.4f} fallbacks={fallbacks}"  # type: ignore[arg-type]
        )
        if llm["last_error"]:
            print(f"  WARNING: fallbacks, last error: {llm['last_error']}")
    return Row(name, what, len(cases), report, cases, ms, usd, fallbacks)


def table_row(row: Row, baseline: Sequence[Case] | None) -> str:
    d = row.report["dev"]
    assert isinstance(d, dict)
    changed = "—"
    if baseline is not None:
        n_choice, n_conf = changed_lines([baseline, row.cases])
        changed = f"{n_choice} / {n_conf}"
    return (
        f"| `{row.name}` | {row.what} | {row.n} | {fmt(d['top1_acceptable'])}"
        f" | {fmt(d.get('assign_coverage'))} | {fmt(d.get('no_match_f1'))} | {changed}"
        f" | {row.fallbacks} | {row.ms_per_line:,.0f} | {row.usd_per_1k:.3f} |"
    )


def altered_table(cases: Sequence[Case]) -> list[str]:
    rules = [
        Case(c.item, c.label, c.ranked, pred_altered=rules_altered(c.item.description))
        for c in cases
    ]
    lines = [
        "| Altered flag | Precision | Recall | F1 | Altered lines |",
        "|---|--:|--:|--:|--:|",
    ]
    for name, scored in (
        ("rule-based (regex on sizes and wording)", rules),
        ("LLM extraction (b4/b5)", cases),
    ):
        s = altered_scores(scored)
        if s is not None:
            lines.append(
                f"| {name} | {fmt(s.precision)} | {fmt(s.recall)} | {fmt(s.f1)} | {s.support} |"
            )
    disagree = sum(
        r.pred_altered != c.pred_altered for r, c in zip(rules, cases, strict=True) if c.is_match
    )
    lines.append("")
    lines.append(f"The two flags disagree on {disagree} match lines.")
    return lines


def publish(
    baseline: Row, rows: list[tuple[Row, Row | None]], variance: tuple[int, int] | None
) -> None:
    header = [
        "| System | What changes | Lines | Top-1 | Coverage @98% | NO_MATCH F1 | "
        "Changed vs b5 (choice / confidence) | Fallbacks | ms/line | $ / 1k lines |",
        "|---|---|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    body = [table_row(baseline, None)]
    for row, sample_base in rows:
        if sample_base is not None:
            body.append(table_row(sample_base, None))
        reference = (sample_base or baseline).cases
        body.append(table_row(row, reference))
    lines = [
        ABLATIONS_MARKER,
        "",
        "## Ablations (phase 4)",
        "",
        "_Generated by `resolver.eval.ablations --publish`. Dev only; each variant is compared"
        " with the default b5 on the same lines._",
        "",
        *header,
        *body,
        "",
        "Coverage and NO_MATCH F1 use a threshold fitted on the rows' own lines, so on a",
        '30-line sample they are only a rough guide. "Changed vs b5" counts lines where the',
        "judge picked another code (or NONE instead of a code, or the reverse), then lines with",
        "the same pick at another confidence.",
        "",
    ]
    if variance is not None:
        n_choice, n_conf = variance
        lines += [
            "### Run-to-run variance",
            "",
            f"Across 3 runs of `{JUDGE_VERSION}` on {baseline.n} dev lines (same extraction,"
            f" same candidates), the judge's pick changed on **{n_choice}** lines and only its"
            f" confidence on {n_conf} more. A gap between two systems smaller than this is"
            " noise.",
            "",
        ]
    lines += ["### Altered flag: rules vs LLM", "", *altered_table(baseline.cases), ""]
    text = RESULTS_PATH.read_text(encoding="utf-8")
    if ABLATIONS_MARKER in text:
        text = text[: text.index(ABLATIONS_MARKER)].rstrip("\n") + "\n"
    RESULTS_PATH.write_text(text + "\n" + "\n".join(lines), encoding="utf-8")
    print(f"Wrote ablations to {RESULTS_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", choices=list(ABLATIONS), action="append")
    parser.add_argument("--limit", type=int, help="run on the first N lines only (timing)")
    parser.add_argument("--target", type=float, default=0.98)
    parser.add_argument("--publish", action="store_true")
    parser.add_argument(
        "--skip",
        choices=list(ABLATIONS),
        action="append",
        default=[],
        help="leave an ablation out (e.g. local_judge before its long run has been cached)",
    )
    args = parser.parse_args()
    if args.publish and (args.only or args.limit):
        parser.error("--publish runs every ablation on its full line set (use --skip)")

    catalogue = load_catalogue()
    dev = [g for g in load_gold() if g[0].split == Split.DEV]
    baseline = run_one(BASELINE, LLMJudgeMatcher(catalogue), "default (judge_v4)", dev, args.target)
    base_dev = baseline.report["dev"]
    assert isinstance(base_dev, dict)
    print(f"baseline {BASELINE}: n={baseline.n} top1={fmt(base_dev['top1_acceptable'])}")

    rows: list[tuple[Row, Row | None]] = []
    for key in [k for k in args.only or list(ABLATIONS) if k not in args.skip]:
        ab = ABLATIONS[key]
        gold = sample_gold(dev, ab.sample)
        if args.limit:
            gold = gold[: args.limit]
        sample_base = None
        if ab.sample is not None or args.limit:
            sample_base = run_one(
                f"{BASELINE} (same {len(gold)} lines)",
                LLMJudgeMatcher(catalogue),
                "default, on this sample",
                gold,
                args.target,
            )
        row = run_one(ab.row, ab.build(catalogue), ab.what, gold, args.target)
        reference = (sample_base or baseline).cases
        n_choice, n_conf = changed_lines([reference, row.cases])
        d = row.report["dev"]
        assert isinstance(d, dict)
        print(
            f"{key:12} n={row.n:3} top1={fmt(d['top1_acceptable'])} "
            f"coverage={fmt(d.get('assign_coverage'))} changed={n_choice}/{n_conf} "
            f"ms/line={row.ms_per_line:,.0f} $/1k={row.usd_per_1k:.3f}"
        )
        rows.append((row, sample_base))

    reruns = [r.cases for r, _ in rows if r.name.startswith(f"{BASELINE} (rerun")]
    variance = changed_lines([baseline.cases, *reruns]) if len(reruns) == 2 else None
    if variance is not None:
        print(f"variance over 3 runs: choice changed {variance[0]}, confidence only {variance[1]}")
    if args.publish:
        publish(baseline, rows, variance)


if __name__ == "__main__":
    main()
