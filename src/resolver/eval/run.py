"""Score matching systems against the gold set.

    uv run python -m resolver.eval.run                       # all baselines, dev only
    uv run python -m resolver.eval.run --system b1_v1_matcher --publish
    uv run python -m resolver.eval.run --system all --with-llm --publish   # + b4/b5 (paid)
    uv run python -m resolver.eval.run --include-test        # the final, one-time test run

Protocol: the ASSIGN threshold is chosen on **dev** (lowest threshold keeping precision >=
--target) and the same threshold is applied to test. Test is only scored with
--include-test, which is meant to be run once per system at the end.

Each run writes eval/runs/<timestamp>_<system>/ (gitignored: the failure table contains
invoice text). --publish regenerates docs/results.md from aggregate metrics only.
"""

import argparse
import csv
import json
import math
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from resolver.baselines.bm25 import BM25Matcher
from resolver.baselines.exact_code import ExactCodeMatcher
from resolver.baselines.v1_matcher import V1Matcher
from resolver.catalogue.build import MANIFEST_PATH, load_catalogue
from resolver.eval.metrics import (
    Case,
    assigned,
    slice_table,
    summarise,
    threshold_for_precision,
)
from resolver.eval.types import Matcher, Ranked
from resolver.gold.schema import (
    ITEMS_PATH,
    LABELS_PATH,
    GoldItem,
    GoldLabel,
    Split,
    latest_labels,
    read_jsonl,
)
from resolver.llm.judge import PROMPT_VERSION as JUDGE_VERSION
from resolver.llm.matchers import LLMExtractMatcher, LLMJudgeMatcher
from resolver.normalise.dimensions import parse_sizes
from resolver.normalise.parse import normalise_text
from resolver.retrieve.embeddings import FastEmbedder
from resolver.retrieve.hybrid import HybridMatcher
from resolver.retrieve.promoted import promoted_matcher

ROOT = Path(__file__).resolve().parents[3]
RUNS_DIR = ROOT / "eval" / "runs"
RESULTS_PATH = ROOT / "docs" / "results.md"
# Everything from this line on in results.md is written by resolver.eval.ablations.
ABLATIONS_MARKER = "<!-- ablations: written by resolver.eval.ablations -->"
# The test headline sits between these, under the title; written by resolver.eval.final.
HEADLINE_START = "<!-- headline: written by resolver.eval.final -->"
HEADLINE_END = "<!-- /headline -->"
# Hand-written summary under the headline: no command writes it, and all of them keep it.
NOTES_START = "<!-- notes: hand-written, kept when this file is regenerated -->"
NOTES_END = "<!-- /notes -->"


def _block(text: str, start: str, end: str) -> str:
    if start not in text or end not in text:
        return ""
    return text[text.index(start) : text.index(end) + len(end)]


def headline_block(text: str) -> str:
    """The headline block in results.md text, markers included ('' if there is none)."""
    return _block(text, HEADLINE_START, HEADLINE_END)


def notes_block(text: str) -> str:
    """The hand-written block in results.md text, markers included ('' if there is none)."""
    return _block(text, NOTES_START, NOTES_END)


SYSTEMS: dict[str, Callable[[pd.DataFrame], Matcher]] = {
    "b0_exact_code": ExactCodeMatcher,
    "b1_v1_matcher": V1Matcher,
    "b2_bm25": BM25Matcher,
    "b3_hybrid_no_dense": HybridMatcher,
    "b3_hybrid": lambda catalogue: HybridMatcher(catalogue, FastEmbedder()),
}
# Paid (API) systems: never part of "all"; run explicitly, budget-guarded and cached.
LLM_SYSTEMS: dict[str, Callable[[pd.DataFrame], Matcher]] = {
    "b4_llm_extract": LLMExtractMatcher,
    "b5_llm_judge": LLMJudgeMatcher,
    # Frozen earlier judge prompt, kept on the leaderboard for comparison (cached: free).
    "b5_llm_judge_v2": lambda catalogue: LLMJudgeMatcher(catalogue, prompt_version="judge_v2"),
}

# What the learning loop last promoted (today's b3 without dense if nothing was). Not part of
# "all": its numbers change with each promotion, and the published rows must stay comparable.
PROMOTED_SYSTEMS: dict[str, Callable[[pd.DataFrame], Matcher]] = {"b3_promoted": promoted_matcher}


def rules_altered(text: str) -> bool:
    """Rule-based altered flag: a stock door's size, then cut-down / altered wording."""
    return parse_sizes(normalise_text(text)).altered


def load_gold(
    items_path: Path = ITEMS_PATH, labels_path: Path = LABELS_PATH
) -> list[tuple[GoldItem, GoldLabel]]:
    labels = latest_labels(labels_path)
    items = read_jsonl(items_path, GoldItem)
    return [(item, labels[item.id]) for item in items if item.id in labels]


def outcome(case: Case, threshold: float) -> str:
    in_top20 = any(r.code in case.acceptable for r in case.ranked[:20])
    is_assigned = assigned(case, threshold)
    if not case.is_match:
        return "assigned_no_match_line" if is_assigned else "correct_no_match"
    if is_assigned:
        return "correct_assign" if case.top_correct() else "wrong_assign"
    return (
        "held_back_correct_top1"
        if case.top_correct()
        else ("held_back_in_top20" if in_top20 else "held_back_retrieval_miss")
    )


def write_failures(path: Path, cases: list[Case], threshold: float) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "id",
                "split",
                "outcome",
                "description",
                "gold",
                "alternatives",
                "no_match_reason",
                "confidence",
                "v1_bucket",
                "top1",
                "top1_score",
                "top5",
            ]
        )
        for c in cases:
            writer.writerow(
                [
                    c.item.id,
                    c.item.split,
                    outcome(c, threshold),
                    c.item.description,
                    "|".join(c.label.codes),
                    "|".join(c.label.alternatives),
                    c.label.no_match_reason or "",
                    c.label.confidence,
                    c.item.v1_bucket,
                    c.top.code if c.top else "",
                    f"{c.top.score:.3f}" if c.top else "",
                    " | ".join(f"{r.code}:{r.score:.1f}" for r in c.ranked[:5]),
                ]
            )


def evaluate(
    matcher: Matcher,
    gold: list[tuple[GoldItem, GoldLabel]],
    target: float,
    include_test: bool,
) -> tuple[dict[str, object], list[Case], float]:
    start = time.perf_counter()
    predict_altered: Callable[[str], bool] = getattr(matcher, "predict_altered", rules_altered)
    cache: dict[str, tuple[list[Ranked], bool]] = {}
    cases = []
    for item, label in gold:
        if not include_test and item.split == Split.TEST:
            continue
        if item.description not in cache:
            ranked = matcher.rank(item.description, k=20)
            cache[item.description] = (ranked, predict_altered(item.description))
        ranked, altered = cache[item.description]
        cases.append(Case(item, label, ranked, pred_altered=altered))
    elapsed = time.perf_counter() - start

    dev = [c for c in cases if c.item.split == Split.DEV]
    test = [c for c in cases if c.item.split == Split.TEST]
    threshold = threshold_for_precision(dev, target)
    # No threshold reaches the target -> the only safe policy is to assign nothing.
    effective = threshold if threshold is not None else math.inf
    report: dict[str, object] = {
        "system": matcher.name,
        "target_precision": target,
        "threshold_from_dev": threshold,
        "reaches_target_on_dev": threshold is not None,
        "n_unique_lines": len(cache),
        "ms_per_line": 1000 * elapsed / max(len(cache), 1),
        "dev": summarise(dev, effective),
        "dev_slices": {
            "v1_bucket": slice_table(dev, lambda c: c.item.v1_bucket, effective),
            "confidence": slice_table(dev, lambda c: c.label.confidence, effective),
            "v1_category": slice_table(dev, lambda c: c.item.v1_category, effective),
            "gold_outcome": slice_table(
                dev,
                lambda c: (
                    ("match_altered" if c.label.altered else "match")
                    if c.is_match
                    else str(c.label.no_match_reason)
                ),
                effective,
            ),
        },
    }
    if include_test:
        report["test"] = summarise(test, effective)
        report["test_slices"] = {
            "seen_in_dev": slice_table(test, lambda c: str(c.item.seen_in_dev), effective)
        }
    return report, cases, effective


def llm_summary(matcher: Matcher, n_lines: int) -> dict[str, object] | None:
    """Spend, cache and fallback counts for LLM-backed matchers (None otherwise).

    usd_per_1k_lines is the pipeline cost (live calls + the stored cost of cache hits), so it
    is the same on a cold run and a cached re-run, and b5 counts the extractions it shares
    with b4.
    """
    llm = getattr(matcher, "llm", None)
    if llm is None:
        return None
    base = getattr(matcher, "base", None)
    # A separate judge model (e.g. local) adds its own calls and time; its cost is 0.
    judge_llm = getattr(matcher, "judge_llm", llm)
    clients = [llm] if judge_llm is llm else [llm, judge_llm]
    pipeline_cost = sum(c.pipeline_cost_usd for c in clients)
    return {
        "model": " + ".join(c.model for c in clients),
        "api_calls": sum(c.calls for c in clients),
        "cache_hits": sum(c.cache_hits for c in clients),
        "run_spend_usd": llm.budget.run_spend,
        "total_spend_usd": llm.budget.total_spend(),
        "pipeline_cost_usd": pipeline_cost,
        "usd_per_1k_lines": 1000 * pipeline_cost / max(n_lines, 1),
        "api_latency_s": sum(c.api_latency_s for c in clients),
        "live_api_s": sum(c.live_api_s for c in clients),
        "fallbacks": getattr(matcher, "fallbacks", 0),
        "extract_fallbacks": getattr(base, "fallbacks", None),
        "last_error": getattr(matcher, "last_error", None) or getattr(base, "last_error", None),
    }


def len_unique(report: dict[str, object]) -> int:
    n = report["n_unique_lines"]
    assert isinstance(n, int)
    return n


def uncached_ms_per_line(report: dict[str, object], llm_report: dict[str, object]) -> float:
    """Latency as if nothing were cached: local work + the API time each answer originally took.

    Wall-clock time of a cached re-run is near zero, and b5's shared extractions are cache
    hits after b4 has run, so the measured time alone would flatter both.
    """
    n = len_unique(report)
    ms = report["ms_per_line"]
    live, replayed = llm_report["live_api_s"], llm_report["api_latency_s"]
    assert isinstance(ms, float) and isinstance(live, float) and isinstance(replayed, float)
    local_ms = ms * n - 1000 * live
    return (local_ms + 1000 * replayed) / max(n, 1)


def log_to_mlflow(report: dict[str, object], run_dir: Path, catalogue_sha: str) -> None:
    import mlflow  # optional: uv sync --group tracking

    # Local SQLite backend (MLflow no longer supports a plain ./mlruns folder store).
    mlflow.set_tracking_uri(f"sqlite:///{(ROOT / 'mlflow.db').as_posix()}")
    experiment = "resolver-eval"
    if mlflow.get_experiment_by_name(experiment) is None:
        mlflow.create_experiment(experiment, artifact_location=(ROOT / "mlartifacts").as_uri())
    mlflow.set_experiment(experiment)
    with mlflow.start_run(run_name=str(report["system"])):
        mlflow.log_params(
            {
                "system": report["system"],
                "target_precision": report["target_precision"],
                "catalogue_sha256": catalogue_sha[:12],
            }
        )
        for split in ("dev", "test"):
            block = report.get(split)
            if isinstance(block, dict):
                for k, v in block.items():
                    if isinstance(v, int | float) and v == v:  # skip NaN
                        mlflow.log_metric(f"{split}_{k}", float(v))
        mlflow.log_artifacts(str(run_dir))


def fmt(value: object, pct: bool = True) -> str:
    if isinstance(value, float):
        if value != value:
            return "n/a"
        return f"{100 * value:.1f}%" if pct else f"{value:.2f}"
    if isinstance(value, tuple | list) and len(value) == 2:
        return f"[{fmt(value[0])}, {fmt(value[1])}]"
    return "n/a" if value is None else str(value)


def publish(reports: list[dict[str, object]], n_labelled: int, n_items: int) -> None:
    """Rewrite docs/results.md's leaderboard; the headline, notes and ablations are kept."""
    old = RESULTS_PATH.read_text(encoding="utf-8") if RESULTS_PATH.exists() else ""
    headline, notes = headline_block(old), notes_block(old)
    lines = [
        "# Results",
        "",
        *([headline, ""] if headline else []),
        *([notes, ""] if notes else []),
        "## Leaderboard (dev)",
        "",
        f"_Generated by `resolver.eval.run --publish` on {datetime.now(UTC):%Y-%m-%d}. "
        f"Gold labels: **{n_labelled} of {n_items}** sampled items labelled; small sample, "
        "so read the confidence intervals._",
        "",
        "Dev split. ASSIGN threshold chosen on dev for ≥98% precision. "
        "Top-k counts a hit if the labelled product **or** a labeller's ≈ alternative is "
        "in the first k (acceptable), for every k.",
        "",
        "| System | Top-1 | 95% CI | Top-3 | Top-20 | Coverage @98% | "
        "Precision | NO_MATCH F1 | Altered F1 | ms/line | $ / 1k lines |",
        "|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    n_match = 0
    for r in reports:
        d = r["dev"]
        assert isinstance(d, dict)
        n_match = int(d.get("n_match", 0))
        lines.append(
            f"| `{r['system']}` | {fmt(d['top1_acceptable'])}"
            f" | {fmt(d.get('top1_acceptable_ci95'))}"
            f" | {fmt(d['top3_acceptable'])} | {fmt(d['top20_acceptable'])}"
            f" | {fmt(d.get('assign_coverage'))}"
            f" | {fmt(d.get('assign_precision'))} | {fmt(d.get('no_match_f1'))}"
            f" | {fmt(d.get('altered_f1'))} | {fmt(r['ms_per_line'], pct=False)}"
            f" | {float(r.get('usd_per_1k_lines', 0.0)):.3f} |"  # type: ignore[arg-type]
        )
    per_line = f"about {100 / n_match:.1f} points" if n_match else "a few points"
    lines += [
        "",
        "Until 14 Dec 2026 top-3 and top-20 were strict (labelled product only) while top-1",
        "was acceptable, so top-3 could read below top-1. Strict values are still in each",
        "run's metrics.json (`top{k}_strict`).",
        "",
        "Coverage = share of all dev lines coded automatically. 0% coverage means the system",
        "never reaches 98% precision on dev at any threshold, so the safe policy assigns nothing",
        "and every line goes to REVIEW / NO_MATCH. In that case NO_MATCH F1 is just the score of",
        "answering NO_MATCH for every line, so equal values there don't mean equal abstention.",
        "Calibrated thresholds (phase 5) are what make coverage and NO_MATCH F1 comparable.",
        "",
        "Altered F1 = the altered flag (a stock door cut down or re-sized; labelling policy v2)",
        "on lines that have a code. B0-B3 share the rule-based flag; LLM systems add their own.",
        "",
        "Cost and latency are per unique dev line, as if nothing were cached: each cached answer",
        "carries the cost and API time of the call that produced it. So b5 includes the",
        "extraction calls it shares with b4. LLM rows use Claude Haiku 5.5 at list prices",
        "(first-party API) and calls made one at a time; B0-B3 run locally at no API cost.",
        "",
        f"`b5_llm_judge` uses the current judge prompt (`{JUDGE_VERSION}`). Rows named",
        "`b5_llm_judge_vN` are other judge prompts on the same extraction, kept for",
        f"comparison. With {n_match} match lines, one line is {per_line} of top-1, and the",
        "judge's answers vary between runs (see Ablations), so treat one-line differences",
        "as noise.",
        "",
    ]
    text = "\n".join(lines)
    if ABLATIONS_MARKER in old:
        text += "\n" + old[old.index(ABLATIONS_MARKER) :]
    RESULTS_PATH.write_text(text, encoding="utf-8")
    print(f"Wrote {RESULTS_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--system", choices=[*SYSTEMS, *LLM_SYSTEMS, *PROMOTED_SYSTEMS, "all"], default="all"
    )
    parser.add_argument("--target", type=float, default=0.98)
    parser.add_argument("--include-test", action="store_true")
    parser.add_argument("--publish", action="store_true")
    parser.add_argument("--mlflow", action="store_true")
    parser.add_argument(
        "--with-llm",
        action="store_true",
        help="with --system all, also run the paid LLM systems (free once cached; budget-guarded)",
    )
    args = parser.parse_args()

    gold = load_gold()
    n_items = sum(1 for _ in read_jsonl(ITEMS_PATH, GoldItem))
    if not gold:
        raise SystemExit(f"No labelled items yet ({LABELS_PATH}).")
    catalogue_sha = str(json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["sha256"])
    catalogue = load_catalogue()
    # What matters is whether labelled codes still exist, not whether attributes changed.
    known = set(catalogue["code"])
    missing = {c for _, label in gold for c in label.codes + label.alternatives} - known
    if missing:
        examples = sorted(missing)[:5]
        print(f"WARNING: {len(missing)} labelled codes are not in the catalogue: {examples}")

    if args.system == "all":
        names = list(SYSTEMS) + (list(LLM_SYSTEMS) if args.with_llm else [])
    else:
        names = [args.system]
    reports = []
    for name in names:
        matcher = {**SYSTEMS, **LLM_SYSTEMS, **PROMOTED_SYSTEMS}[name](catalogue)
        report, cases, effective = evaluate(matcher, gold, args.target, args.include_test)
        report["n_labelled"] = len(gold)
        report["catalogue_sha256"] = catalogue_sha
        llm_report = llm_summary(matcher, len_unique(report))
        if llm_report:
            report["llm"] = llm_report
            report["usd_per_1k_lines"] = llm_report["usd_per_1k_lines"]
            report["ms_per_line"] = uncached_ms_per_line(report, llm_report)
            print(f"  LLM: {llm_report}")
            if llm_report["last_error"]:
                print(
                    "  WARNING: some lines fell back to rules-only, so these numbers are NOT "
                    f"a clean LLM result. Last error: {llm_report['last_error']}"
                )
        run_dir = RUNS_DIR / f"{datetime.now(UTC):%Y%m%dT%H%M%S}_{name}"
        run_dir.mkdir(parents=True, exist_ok=True)
        (run_dir / "metrics.json").write_text(json.dumps(report, indent=2, default=str))
        write_failures(run_dir / "failures.csv", cases, effective)
        if args.mlflow:
            log_to_mlflow(report, run_dir, catalogue_sha)
        reports.append(report)
        d = report["dev"]
        assert isinstance(d, dict)
        print(
            f"{name:16} dev n={d['n_items']:3}  top1={fmt(d['top1_acceptable'])}  "
            f"top3={fmt(d['top3_acceptable'])}  top20={fmt(d['top20_acceptable'])}  "
            f"coverage@{args.target:.0%}={fmt(d.get('assign_coverage'))}  "
            f"nm_f1={fmt(d.get('no_match_f1'))}  -> {run_dir.name}"
        )
    if args.publish:
        publish(reports, len(gold), n_items)


if __name__ == "__main__":
    main()
