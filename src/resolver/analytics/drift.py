"""Simulated drift: a supplier's door range is missing from the catalogue, then is added.

    uv run python -m resolver.analytics.drift --dry-run   # counts and cost, no calls
    uv run python -u -m resolver.analytics.drift          # the paid run -> docs/drift_test.md

Three consecutive half-years of real lines go through the service's pipeline: full
catalogue, the range held out, full catalogue again. Each period's rates come from the
monitoring code, as the metrics page would show them. The held-out period is also compared
line by line with its full-catalogue answers, because NO_MATCH moves between periods anyway.

Only the held-out period costs money: the extraction prompt lists every range name, so none
of its answers are cached. The full-catalogue periods replay the backfill's cached answers
with a $0 budget, so the recovery is exact by construction. Paid answers are cached, so a
stopped run resumes where it left off.

Lines come from the backfill (gold lines left out, labels never read). Records go to a
temporary folder, never data/monitoring/. The report holds totals only.
"""

import argparse
import tempfile
from collections import Counter
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd

from resolver.analytics.backfill import DB_PATH, USD_PER_1K_LINES
from resolver.catalogue.build import load_catalogue
from resolver.decide.policy import Decision
from resolver.llm.client import LLMClient
from resolver.llm.config import ROOT, LLMSettings
from resolver.llm.extract import extract_is_cached
from resolver.serve.monitor import Metrics, Recorder, Trace, compute_metrics, make_record
from resolver.serve.schemas import LineResult, Versions
from resolver.serve.service import Resolver, catalogue_sha256

REPORT_PATH = ROOT / "docs" / "drift_test.md"
NOTES_MARKER = "<!-- hand-written from here: kept when the report is regenerated -->"
FAMILY = "Ely"
DEFAULT_CAP_USD = 0.20  # approved for this run, 26 Dec 2026
WORKERS = 4  # the time goes on waiting for the API, not on the CPU
MIN_QUARTER_LINES = 50


@dataclass(frozen=True)
class Period:
    label: str
    start: date
    end: date  # exclusive
    held_out: bool = False


PERIODS = (
    Period("2021 H2", date(2021, 7, 1), date(2022, 1, 1)),
    Period("2022 H1", date(2022, 1, 1), date(2022, 7, 1), held_out=True),
    Period("2022 H2", date(2022, 7, 1), date(2023, 1, 1)),
)


@dataclass(frozen=True)
class StoredLine:
    text: str
    decision: str
    code: str | None


@dataclass(frozen=True)
class Answer:
    result: LineResult
    trace: Trace
    versions: Versions


@dataclass(frozen=True)
class Paired:
    """The held-out period's lines: full-catalogue answer against held-out answer."""

    family_lines: int  # assigned to the family with the full catalogue
    family_after: dict[str, int]  # their decision with the family held out
    family_held_back: int  # REVIEW only because of the missing-range check
    wrong_pick_confidence: dict[str, int]  # assigned to another range, or held back from it
    wrong_pick_ranges: dict[str, int]
    other_lines: int
    other_changed: int  # another decision or another code
    other_held_back: int


@dataclass(frozen=True)
class DriftResult:
    metrics: list[tuple[Period, Metrics]]
    without_drift: Metrics  # the held-out period's lines with the full catalogue
    paired: Paired
    spend_usd: float


def family_ranges(catalogue: pd.DataFrame, family: str) -> list[str]:
    """Every range whose first word is the family ("Ely", "Ely 1L", "Ely Half Light")."""
    names = sorted(catalogue["range_name"].dropna().unique())
    return [n for n in names if n.split()[0].lower() == family.lower()]


def hold_out(catalogue: pd.DataFrame, ranges: Sequence[str]) -> pd.DataFrame:
    return catalogue[~catalogue["range_name"].isin(ranges)].reset_index(drop=True)


def vocabulary(catalogue: pd.DataFrame) -> tuple[str, ...]:
    return tuple(sorted(catalogue["range_name"].dropna().unique()))


def load_period(con: duckdb.DuckDBPyConnection, period: Period) -> list[StoredLine]:
    rows = con.execute(
        "SELECT description, decision, code FROM lines WHERE door_line AND gold_split IS NULL "
        "AND invoice_date >= ? AND invoice_date < ? ORDER BY line_no",
        [period.start, period.end],
    ).fetchall()
    return [StoredLine(*r) for r in rows]


def quarterly_no_match(con: duckdb.DuckDBPyConnection) -> list[float]:
    """NO_MATCH rate per quarter as backfilled: how much it moves with no drift."""
    rows = con.execute(
        "SELECT avg((decision = 'NO_MATCH')::INT) FROM lines WHERE door_line AND gold_split "
        "IS NULL GROUP BY date_trunc('quarter', invoice_date) HAVING count(*) >= ?",
        [MIN_QUARTER_LINES],
    ).fetchall()
    return sorted(float(r[0]) for r in rows)


def answer_texts(
    texts: Sequence[str], make_resolver: Callable[[], Resolver], workers: int = 1
) -> tuple[dict[str, Answer], float]:
    """Resolve each text once; also the money spent. Every worker has its own resolver, so
    its own share of the cap."""

    def work(shard: Sequence[str]) -> tuple[dict[str, Answer], float]:
        resolver = make_resolver()
        done: dict[str, Answer] = {}
        for text in shard:
            result, trace = resolver.resolve_traced(text)
            done[text] = Answer(result, trace, resolver.versions)
            if result.fallback:  # the budget or the API: more lines would only fail too
                break
        return done, resolver.run_spend_usd

    unique = list(dict.fromkeys(texts))
    with ThreadPoolExecutor(workers) as pool:
        parts = list(pool.map(work, [unique[i::workers] for i in range(workers)]))
    answers = {t: a for part, _ in parts for t, a in part.items()}
    spend = sum(s for _, s in parts)
    failed = sum(a.result.fallback for a in answers.values())
    if failed or len(answers) < len(unique):
        raise RuntimeError(
            f"incomplete: {len(answers) - failed} of {len(unique)} texts answered by the LLM, "
            f"${spend:.4f} spent. No report written; finished answers are cached."
        )
    return answers, spend


def monitor(lines: Sequence[StoredLine], answers: dict[str, Answer]) -> Metrics:
    """What the metrics page would show for these lines (one record per line)."""
    with tempfile.TemporaryDirectory() as folder:
        recorder = Recorder(Path(folder) / "resolutions.jsonl")
        for line in lines:
            a = answers[line.text]
            recorder.write(make_record(a.result, a.trace, a.versions))
        metrics = compute_metrics(recorder.path, Path(folder) / "no_feedback.jsonl")
    if metrics.lines != len(lines):
        raise RuntimeError(f"{metrics.lines} records for {len(lines)} lines")
    return metrics


def compare(
    lines: Sequence[StoredLine],
    full: dict[str, Answer],
    held: dict[str, Answer],
    range_of: dict[str, str],
    ranges: Sequence[str],
) -> Paired:
    after: Counter[str] = Counter()
    confidence: Counter[str] = Counter()
    wrong_ranges: Counter[str] = Counter()
    family = changed = held_back = other_held_back = 0
    for line in lines:
        a, b = full[line.text].result, held[line.text].result
        if a.code is not None and range_of.get(a.code) in ranges:
            family += 1
            after[b.decision.value] += 1
            held_back += b.missing_range
            pick = b.candidates[0].code if b.missing_range else b.code
            if pick is not None:  # its range isn't in the catalogue, so any code is wrong
                confidence[str(b.judge_confidence)] += 1
                wrong_ranges[range_of.get(pick, "no range name")] += 1
        else:
            other_held_back += b.missing_range
            changed += (a.decision, a.code) != (b.decision, b.code)
    return Paired(
        family_lines=family,
        family_after={d.value: after[d.value] for d in Decision},
        family_held_back=held_back,
        wrong_pick_confidence=dict(confidence.most_common()),
        wrong_pick_ranges=dict(wrong_ranges.most_common()),
        other_lines=len(lines) - family,
        other_changed=changed,
        other_held_back=other_held_back,
    )


def simulate(
    con: duckdb.DuckDBPyConnection,
    catalogue: pd.DataFrame,
    ranges: Sequence[str],
    replay_llm: Callable[[], LLMClient],
    paid_llm: Callable[[], LLMClient],
    periods: Sequence[Period] = PERIODS,
    workers: int = 1,
) -> DriftResult:
    """replay_llm: a $0 client for the full catalogue. paid_llm: one worker's client."""
    lines = {p: load_period(con, p) for p in periods}
    full, _ = answer_texts(
        [x.text for group in lines.values() for x in group],
        lambda: Resolver(catalogue, llm=replay_llm()),
    )
    differ = sum(
        (full[x.text].result.decision.value, full[x.text].result.code) != (x.decision, x.code)
        for group in lines.values()
        for x in group
        if not full[x.text].result.missing_range  # a check the backfill's rows predate
    )
    if differ:
        raise RuntimeError(f"{differ} replayed answers differ from the backfill's")

    (drifted,) = [p for p in periods if p.held_out]
    reduced = hold_out(catalogue, ranges)
    sha = f"{catalogue_sha256()}-minus-{len(ranges)}-ranges"
    held, spend = answer_texts(
        [x.text for x in lines[drifted]],
        lambda: Resolver(reduced, llm=paid_llm(), catalogue_sha=sha),
        workers,
    )
    named = catalogue.dropna(subset=["range_name"])
    range_of = dict(zip(named["code"].astype(str), named["range_name"].astype(str), strict=True))
    return DriftResult(
        metrics=[(p, monitor(lines[p], held if p.held_out else full)) for p in periods],
        without_drift=monitor(lines[drifted], full),
        paired=compare(lines[drifted], full, held, range_of, ranges),
        spend_usd=spend,
    )


def _pct(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "no data"


def _row(name: str, catalogue: str, m: Metrics) -> str:
    rates = [f"{m.decisions[d.value]} ({_pct(m.decisions[d.value], m.lines)})" for d in Decision]
    return f"| {name} | {catalogue} | {m.lines} | {' | '.join(rates)} |"


def report(result: DriftResult, family: str, ranges: Sequence[str], quarters: list[float]) -> str:
    p = result.paired
    drifted, held = next((q, m) for q, m in result.metrics if q.held_out)
    header = " | ".join(d.value for d in Decision)
    rows = [
        _row(period.label, f"without {family}" if period.held_out else "full", m)
        for period, m in result.metrics
    ]
    without_check = dict(p.family_after)  # held-back lines would have been assigned
    without_check[Decision.ASSIGN.value] += p.family_held_back
    without_check[Decision.REVIEW.value] -= p.family_held_back
    after = [
        f"| {k} | {without_check[k]} ({_pct(without_check[k], p.family_lines)}) "
        f"| {n} ({_pct(n, p.family_lines)}) |"
        for k, n in p.family_after.items()
    ]
    wrong = without_check[Decision.ASSIGN.value]
    levels = ", ".join(f"{k} {n}" for k, n in p.wrong_pick_confidence.items()) or "none"
    landed = ", ".join(f"{k} {n}" for k, n in p.wrong_pick_ranges.items()) or "none"
    return f"""# Simulated drift test

Written by `uv run python -m resolver.analytics.drift`. Totals only, no invoice text.

The {len(ranges)} {family} ranges are held out of the catalogue for {drifted.label}, then added
back. Lines are backfilled door lines, gold lines left out.

## What monitoring would show

| Period | Catalogue | Lines | {header} |
|---|---|---|---|---|---|
{chr(10).join(rows)}

With no drift, NO_MATCH per quarter runs from {100 * quarters[0]:.0f}% to {100 * quarters[-1]:.0f}%
(quarters with at least {MIN_QUARTER_LINES} lines).

## The same {drifted.label} lines, with and without {family}

| | Catalogue | Lines | {header} |
|---|---|---|---|---|---|
{_row(drifted.label, "full", result.without_drift)}
{_row(drifted.label, f"without {family}", held)}

{p.family_lines} of these lines are assigned to {family} with the full catalogue. Without it:

| Decision | Without the missing-range check | With it (the service now) |
|---|---|---|
{chr(10).join(after)}

- For {wrong} lines the judge picks another range's code: wrong wherever {family} was right. Judge
  confidence: {levels}. Ranges picked: {landed}.
- The missing-range check (`resolver.decide.missing_range`) sends {p.family_held_back} of the
  {wrong} to REVIEW, and {p.other_held_back} of the other lines.
- Of the other {p.other_lines} lines, {p.other_changed} ({_pct(p.other_changed, p.other_lines)})
  changed decision or code. Judge run-to-run noise is about 5% of lines.

## Limits
- The recovery is exact by construction: the full-catalogue periods replay saved answers.
- "{family} lines" are the pipeline's own assignments, not hand labels.
- One range, one half-year, one run.
"""


def write_report(text: str, path: Path = REPORT_PATH) -> None:
    """Replace the generated part; keep the hand-written notes below the marker."""
    notes = ""
    if path.exists():
        _, marker, rest = path.read_text(encoding="utf-8").partition(NOTES_MARKER)
        notes = f"\n{marker}{rest}" if marker else ""
    path.write_text(text + notes, encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--cap", type=float, default=DEFAULT_CAP_USD, help="LLM cap in all, $")
    parser.add_argument("--dry-run", action="store_true", help="counts and cost only")
    args = parser.parse_args()

    catalogue = load_catalogue()
    ranges = family_ranges(catalogue, FAMILY)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        if args.dry_run:
            llm = LLMClient(LLMSettings(budget_per_run_usd=0))
            names = vocabulary(hold_out(catalogue, ranges))
            for period in PERIODS:
                texts = {x.text for x in load_period(con, period)}
                print(f"{period.label}: {len(texts)} texts, held out: {period.held_out}")
                if period.held_out:
                    todo = sum(not extract_is_cached(llm, t, names) for t in texts)
                    print(f"  uncached {todo}, about ${todo * USD_PER_1K_LINES / 1000:.3f}")
            return
        result = simulate(
            con,
            catalogue,
            ranges,
            replay_llm=lambda: LLMClient(LLMSettings(budget_per_run_usd=0)),
            paid_llm=lambda: LLMClient(LLMSettings(budget_per_run_usd=args.cap / WORKERS)),
            workers=WORKERS,
        )
        text = report(result, FAMILY, ranges, quarterly_no_match(con))
    finally:
        con.close()
    write_report(text)
    print(text)
    print(f"Spent ${result.spend_usd:.4f} this run")


if __name__ == "__main__":
    main()
