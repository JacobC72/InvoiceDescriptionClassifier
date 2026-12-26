"""Phase 5 exit: the one-time test run, under the decision policy frozen on dev.

    uv run python -m resolver.eval.final --dry-run   # $0: dev replay + what the test run costs
    uv run python -m resolver.eval.final             # the paid test run (once)
    uv run python -m resolver.eval.final --publish   # headline into docs/results.md

Rules (PLAN.md):
- DEFAULT_POLICY is applied as it is. This module has no threshold search, so nothing can
  be fitted on test (tests/eval/test_final.py checks the source for one).
- Only aggregates leave the run: nothing printed or written holds line text, item ids or
  codes, and every record is checked for them before it is written.
- Test runs once. The record eval/final/test_run.json (gitignored) marks it done, and a
  second run is refused. If any line falls back (a failed call), no metrics are shown and
  no record is written; running again then only fills the missing cache entries, because
  every answer already given is replayed from the cache, unchanged.
"""

import argparse
import json
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

import pandas as pd

from resolver.baselines.v1_matcher import V1Matcher
from resolver.catalogue.build import MANIFEST_PATH, load_catalogue
from resolver.decide.calibration import LEVELS, Scored, apply
from resolver.decide.policy import DEFAULT_POLICY
from resolver.eval.metrics import Case, altered_scores, bootstrap_ci, topk_recall
from resolver.eval.run import (
    HEADLINE_END,
    HEADLINE_START,
    RESULTS_PATH,
    ROOT,
    headline_block,
    llm_summary,
    load_gold,
    uncached_ms_per_line,
)
from resolver.gold.schema import GoldItem, GoldLabel, Split
from resolver.llm.client import LLMClient
from resolver.llm.config import LLMSettings
from resolver.llm.judge import PROMPT_VERSION as JUDGE_VERSION
from resolver.llm.matchers import LLMJudgeMatcher

RECORD_PATH = ROOT / "eval" / "final" / "test_run.json"
DEV_RUNS = ("default", "rerun1", "rerun2")  # the cached judge runs the policy was frozen on
TEST_BUDGET_USD = 0.15  # the task's budget for the test run
USD_TO_GBP = 0.80  # a round rate, stated wherever £ is shown

__all__ = ["HEADLINE_END", "HEADLINE_START"]


# ---------- scoring ----------


def score_lines(
    matcher: LLMJudgeMatcher, gold: Sequence[tuple[GoldItem, GoldLabel]]
) -> tuple[list[Scored], dict[str, object]]:
    """Rank every line once (repeated texts share an answer) and time it."""
    start = time.perf_counter()
    seen: dict[str, Scored] = {}
    rows = []
    for item, label in gold:
        text = item.description
        if text not in seen:
            ranked = matcher.rank(text, k=20)
            case = Case(item, label, ranked, pred_altered=matcher.predict_altered(text))
            seen[text] = Scored(case, matcher.retrieval_score(text))
        first = seen[text]
        case = Case(item, label, first.case.ranked, first.case.pred_altered)
        rows.append(Scored(case, first.retrieval_score))
    elapsed = time.perf_counter() - start
    timing: dict[str, object] = {
        "n_unique_lines": len(seen),
        "ms_per_line": 1000 * elapsed / max(len(seen), 1),
    }
    return rows, timing


def _cases(rows: Sequence[Scored]) -> list[Case]:
    return [r.case for r in rows]


def _topk_metric(k: int) -> Callable[[Sequence[Case]], float]:
    def metric(cases: Sequence[Case]) -> float:
        return topk_recall(cases, k, strict=False)

    return metric


def summarise_split(rows: Sequence[Scored]) -> dict[str, object]:
    """Aggregates of DEFAULT_POLICY on these lines, with 95% bootstrap intervals."""
    o = apply(rows, DEFAULT_POLICY)

    def topk(k: int) -> object:
        return topk_recall(_cases(rows), k, strict=False)

    s: dict[str, object] = {
        "tau_assign": DEFAULT_POLICY.tau_assign,
        "tau_review": DEFAULT_POLICY.tau_review,
        "n": o.n,
        "n_match": o.n - o.no_code,
        "n_no_match": o.no_code,
        "assigned": o.assigned,
        "assigned_right": o.assigned_right,
        "wrong_assigns": o.assigned - o.assigned_right,
        "coverage": o.coverage,
        "precision": o.precision,
        "precision_lb95": o.precision_lb,
        "review": o.review,
        "review_share": o.review / o.n if o.n else float("nan"),
        "review_fixable": o.review_fixable,
        "review_no_code": o.review_no_code,
        "no_match": o.no_match,
        "no_match_right": o.no_match_right,
        "match_lines_lost": o.match_lines_lost,
        "no_match_f1": o.no_match_f1,
        "levels": {level: sum(r.level == level for r in rows) for level in LEVELS},
        "top1": topk(1),
        "top3": topk(3),
        "top20": topk(20),
    }
    for k in (1, 3, 20):
        s[f"top{k}_ci95"] = bootstrap_ci(_cases(rows), _topk_metric(k))
    s["coverage_ci95"] = bootstrap_ci(rows, lambda rs: apply(rs, DEFAULT_POLICY).coverage)
    s["precision_ci95"] = bootstrap_ci(rows, lambda rs: apply(rs, DEFAULT_POLICY).precision)
    s["no_match_f1_ci95"] = bootstrap_ci(rows, lambda rs: apply(rs, DEFAULT_POLICY).no_match_f1)
    alt = altered_scores(_cases(rows))
    s["altered_f1"] = alt.f1 if alt else float("nan")
    s["n_altered"] = alt.support if alt else 0
    return s


def _strings(obj: object) -> list[str]:
    """Every string (keys included) in a JSON-like object; numbers can't hold item text."""
    if isinstance(obj, str):
        return [obj]
    if isinstance(obj, dict):
        return [s for k, v in obj.items() for s in (*_strings(k), *_strings(v))]
    if isinstance(obj, list | tuple):
        return [s for v in obj for s in _strings(v)]
    return []


def v1_summary(cases: Sequence[Case]) -> dict[str, object]:
    """The v1 product matcher as it ran: it codes every line it returns a product for, with no
    threshold and no review step. Precision is the share of those lines given an acceptable
    code; a line that has no code but got one counts against it."""
    coded = [c for c in cases if c.top is not None]
    right = sum(c.is_match and c.top_correct() for c in coded)
    return {
        "n": len(cases),
        "coverage": len(coded) / len(cases) if cases else float("nan"),
        "precision": right / len(coded) if coded else float("nan"),
        "precision_ci95": bootstrap_ci(
            list(coded), lambda cs: sum(c.is_match and c.top_correct() for c in cs) / len(cs)
        ),
        "top1": topk_recall(cases, 1, strict=False),
    }


def check_aggregates_only(obj: object, rows: Sequence[Scored]) -> None:
    """Raise if the output holds any line's text, item id or code."""
    private: set[str] = set()
    for r in rows:
        private |= {r.case.item.description, r.case.item.id}
        private |= r.case.acceptable | {x.code for x in r.case.ranked}
    strings = _strings(obj)
    leaks = [p for p in private if len(p) >= 4 and any(p in s for s in strings)]
    if leaks:
        raise ValueError(f"{len(leaks)} line texts, ids or codes in the output; not writing it")


def refuse_if_already_run() -> None:
    if RECORD_PATH.exists():
        raise SystemExit(
            f"The test run is done ({RECORD_PATH} exists). Test runs once; it is never re-run."
            " Use --publish to rewrite the headline from the record."
        )


def cost_and_speed(matcher: LLMJudgeMatcher, timing: dict[str, object]) -> dict[str, object]:
    n = timing["n_unique_lines"]
    assert isinstance(n, int)
    llm = llm_summary(matcher, n)
    assert llm is not None
    return {
        "usd_per_1k_lines": llm["usd_per_1k_lines"],
        "ms_per_line": uncached_ms_per_line(timing, llm),
        "n_unique_lines": n,
        "api_calls": llm["api_calls"],
        "cache_hits": llm["cache_hits"],
        "run_spend_usd": llm["run_spend_usd"],
        "total_spend_usd": llm["total_spend_usd"],
        "fallbacks": matcher.fallbacks + matcher.base.fallbacks,
    }


def replay_dev(
    dev: Sequence[tuple[GoldItem, GoldLabel]], catalogue: pd.DataFrame
) -> tuple[dict[str, dict[str, object]], list[Scored]]:
    """The three cached dev runs, at a $0 budget (a cache miss is refused, not paid).
    Returns each run's summary, and all runs' lines (for the leak check)."""
    out, all_rows = {}, []
    for tag in DEV_RUNS:
        llm = LLMClient(LLMSettings(budget_per_run_usd=0.0))
        matcher = LLMJudgeMatcher(catalogue, llm=llm, cache_tag="" if tag == "default" else tag)
        rows, timing = score_lines(matcher, dev)
        ops = cost_and_speed(matcher, timing)
        if ops["fallbacks"]:
            raise SystemExit(f"dev {tag}: {ops['fallbacks']} fallbacks (cache misses?)")
        out[tag] = summarise_split(rows) | ops
        all_rows += rows
    return out, all_rows


# ---------- the headline ----------


def num(x: object) -> float:
    assert isinstance(x, float | int)
    return float(x)


def pct(x: object) -> str:
    return "n/a" if not isinstance(x, float | int) or x != x else f"{100 * x:.1f}%"


def ci(x: object) -> str:
    if isinstance(x, list | tuple) and len(x) == 2:
        return f"[{pct(x[0])}, {pct(x[1])}]"
    return "n/a"


def gbp_per_1k(s: dict[str, object]) -> str:
    return f"£{USD_TO_GBP * num(s['usd_per_1k_lines']):.2f}"


def headline_md(record: dict[str, object]) -> list[str]:
    t, d, runs = record["test"], record["dev"], record["dev_runs"]
    assert isinstance(t, dict) and isinstance(d, dict) and isinstance(runs, dict)
    covs = [r["coverage"] for r in runs.values()]
    rows = [
        ("ASSIGN: coded automatically (coverage)", "coverage", "coverage_ci95"),
        ("Precision of ASSIGN", "precision", "precision_ci95"),
        ("REVIEW: top 3 to a person", "review_share", None),
        ("NO_MATCH F1", "no_match_f1", "no_match_f1_ci95"),
        ("Top-1 (lines with a code)", "top1", "top1_ci95"),
        ("Top-3", "top3", "top3_ci95"),
        ("Top-20", "top20", "top20_ci95"),
    ]
    table = ["| | Test | 95% CI | Dev (default run) |", "|---|--:|--:|--:|"]
    for name, key, ci_key in rows:
        table.append(
            f"| {name} | {pct(t[key])} | {ci(t[ci_key]) if ci_key else '—'} | {pct(d[key])} |"
        )
    table += [
        f"| Wrong ASSIGNs | {t['wrong_assigns']} of {t['assigned']} | — |"
        f" {d['wrong_assigns']} of {d['assigned']} |",
        f"| Precision, exact 95% lower bound | {pct(t['precision_lb95'])} | — |"
        f" {pct(d['precision_lb95'])} |",
        f"| REVIEW lines fixable from the top 3 | {t['review_fixable']} of {t['review']} | — |"
        f" {d['review_fixable']} of {d['review']} |",
        f"| Lines with a code lost to NO_MATCH | {t['match_lines_lost']} | — |"
        f" {d['match_lines_lost']} |",
        f"| $ / 1k lines | {num(t['usd_per_1k_lines']):.3f} | — |"
        f" {num(d['usd_per_1k_lines']):.3f} |",
        f"| ms / line | {num(t['ms_per_line']):,.0f} | — | {num(d['ms_per_line']):,.0f} |",
    ]
    v1 = record.get("v1")
    if isinstance(v1, dict):
        vt, vd = v1["test"], v1["dev"]
        table.append(
            f"| v1 product matcher (no threshold, no review step): coverage / precision |"
            f" {pct(vt['coverage'])} / {pct(vt['precision'])} | {ci(vt['precision_ci95'])} |"
            f" {pct(vd['coverage'])} / {pct(vd['precision'])} |"
        )
    target = (
        f"Precision on test is {pct(t['precision'])}, below the 98% target: {t['wrong_assigns']}"
        f" of {t['assigned']} assigned lines got a wrong code, where dev had"
        f" {d['wrong_assigns']} of {d['assigned']}."
        if num(t["precision"]) < 0.98
        else f"Precision on test meets the 98% target ({pct(t['precision'])})."
    )
    return [
        HEADLINE_START,
        "",
        "## Headline: the one-time test run (phase 5)",
        "",
        f"**{pct(t['coverage'])} of door lines coded automatically at"
        f" {pct(t['precision'])} precision (exact 95% lower bound {pct(t['precision_lb95'])}),"
        f" {pct(t['review_share'])} sent to review with the top 3,"
        f" {pct(t['no_match_f1'])} NO_MATCH F1, {gbp_per_1k(t)} per 1,000 lines.**",
        "",
        f"_Test split, {t['n']} door lines ({t['n_match']} with a code, {t['n_no_match']} without),"
        " from the newest invoices: repeated texts counted once, sampled with a minimum per"
        f" v1-score group so hard lines are included. Run once on {record['run_date']} with b5"
        f" (`{record['judge_prompt']}`)"
        " and the decision policy frozen on dev on 15 Dec 2026 (`DEFAULT_POLICY`: ASSIGN on the"
        " judge's medium or high pick, REVIEW vs NO_MATCH on the retrieval score). Nothing was"
        f" fitted or changed on test. £ at $1 = £{USD_TO_GBP:.2f}._",
        "",
        *table,
        "",
        f"{target} Dev is expected to look better than test. The judge prompt was tuned on dev,"
        " and dev labels were corrected where the model disagreed (test labels were audited only by"
        " model-independent checks). On dev, ASSIGN coverage across the three judge runs was"
        f" {pct(min(covs))} to {pct(max(covs))}. With about 150 lines per split, one line is"
        " 0.7 points, so read the intervals, not the second digit.",
        "",
        HEADLINE_END,
    ]


def publish(record: dict[str, object]) -> None:
    """Put the headline under the title of docs/results.md (replacing any earlier one)."""
    block = "\n".join(headline_md(record))
    text = RESULTS_PATH.read_text(encoding="utf-8") if RESULTS_PATH.exists() else "# Results\n"
    old = headline_block(text)
    if old:
        text = text.replace(old, block)
    else:
        title, _, rest = text.partition("\n")
        text = f"{title}\n\n{block}\n{rest}"
    RESULTS_PATH.write_text(text, encoding="utf-8")
    print(f"Wrote the headline to {RESULTS_PATH}")


def add_v1() -> None:
    """Add the v1 product matcher's coverage and precision (local, $0, deterministic) to the
    record. It changes nothing about the b5 numbers, which stay as the one run gave them."""
    record = json.loads(RECORD_PATH.read_text(encoding="utf-8"))
    matcher = V1Matcher(load_catalogue())
    out: dict[str, object] = {}
    all_cases: list[Case] = []
    for split in (Split.DEV, Split.TEST):
        cases = [
            Case(item, label, matcher.rank(item.description, k=20))
            for item, label in load_gold()
            if item.split == split
        ]
        out[split.value] = v1_summary(cases)
        all_cases += cases
    record["v1"] = out
    check_aggregates_only(record, [Scored(c, 0.0) for c in all_cases])
    RECORD_PATH.write_text(json.dumps(record, indent=2), encoding="utf-8")
    for name, s in out.items():
        assert isinstance(s, dict)
        print(f"v1 {name}: coverage {pct(s['coverage'])} precision {pct(s['precision'])}")


# ---------- main ----------


def brief(name: str, s: dict[str, object]) -> str:
    return (
        f"{name:12} n={s['n']} assign={s['assigned']} ({pct(s['coverage'])}) wrong="
        f"{s['wrong_assigns']} prec_lb={pct(s['precision_lb95'])} review={s['review']}"
        f" (fixable {s['review_fixable']}) no_match={s['no_match']} lost={s['match_lines_lost']}"
        f" nm_f1={pct(s['no_match_f1'])} top1={pct(s['top1'])} top3={pct(s['top3'])}"
        f" ${num(s['usd_per_1k_lines']):.3f}/1k {num(s['ms_per_line']):,.0f} ms/line"
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="$0: dev replay and cost estimate")
    mode.add_argument("--publish", action="store_true", help="headline from the saved record")
    mode.add_argument("--add-v1", action="store_true", help="add the v1 row to the record ($0)")
    args = parser.parse_args()

    if args.publish:
        publish(json.loads(RECORD_PATH.read_text(encoding="utf-8")))
        return
    if args.add_v1:
        add_v1()
        return
    refuse_if_already_run()

    gold = load_gold()
    dev = [g for g in gold if g[0].split == Split.DEV]
    test = [g for g in gold if g[0].split == Split.TEST]
    catalogue = load_catalogue()
    dev_runs, dev_rows = replay_dev(dev, catalogue)
    check_aggregates_only(dev_runs, dev_rows)
    for tag, s in dev_runs.items():
        print(brief(f"dev {tag}", s))

    n_unique = len({item.description for item, _ in test})
    estimate = num(dev_runs["default"]["usd_per_1k_lines"]) * n_unique / 1000
    print(
        f"test: {len(test)} lines, {n_unique} unique; estimated cost ${estimate:.3f}"
        f" (budget ${TEST_BUDGET_USD:.2f})"
    )
    if args.dry_run:
        print("Dry run: no test line was ranked.")
        return
    if estimate > TEST_BUDGET_USD:
        raise SystemExit("Estimated cost is over the budget; not running.")

    llm = LLMClient(LLMSettings(budget_per_run_usd=TEST_BUDGET_USD))
    matcher = LLMJudgeMatcher(catalogue, llm=llm)
    rows, timing = score_lines(matcher, test)
    ops = cost_and_speed(matcher, timing)
    if ops["fallbacks"]:
        raise SystemExit(
            f"{ops['fallbacks']} lines fell back (spend ${num(ops['run_spend_usd']):.4f});"
            " no metrics shown, nothing written. Running again fills only the missing answers."
        )
    with open(MANIFEST_PATH, encoding="utf-8") as f:
        catalogue_sha = str(json.load(f)["sha256"])
    record: dict[str, object] = {
        "run_date": f"{datetime.now(UTC):%Y-%m-%d}",
        "judge_prompt": JUDGE_VERSION,
        "catalogue_sha256": catalogue_sha,
        "test": summarise_split(rows) | ops,
        "dev": dev_runs["default"],
        "dev_runs": dev_runs,
        "run_spend_usd": ops["run_spend_usd"],
    }
    check_aggregates_only(record, [*rows, *dev_rows])
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECORD_PATH.write_text(json.dumps(record, indent=2), encoding="utf-8")
    test_summary = record["test"]
    assert isinstance(test_summary, dict)
    print(brief("TEST", test_summary))
    print(f"Wrote {RECORD_PATH}. Test is done; it is never re-run.")


if __name__ == "__main__":
    main()
