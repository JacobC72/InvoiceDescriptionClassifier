"""Batch backfill: one DuckDB row per historical invoice line.

    uv run python -m resolver.analytics.backfill --dry-run     # counts and cost, no calls
    uv run python -m resolver.analytics.backfill --cap 1.20    # the paid run

Every line gets its v1 category (a weak label: mostly keyword-rule output), invoice date,
quantity and amount. Door lines (the gold sampler's population: v1 "Internal Door", or
"Other" with a door size) also go through `Resolver.resolve`, the service's frozen
pipeline and policy, and store the decision, the assigned code with its catalogue
attributes, the flags, the versions, and the LLM extraction's is_door / external (a
second opinion on the category).

Resumable: non-door rows are written once; a door line is resolved only if it has no row
yet or its row is a fallback (e.g. the run's budget ran out), so raising the cap and
re-running fills in just those. Identical texts are resolved once per run, and the LLM
disk cache makes repeats across runs free.

Gold lines (same normalised text as a gold dev or test item) are marked in `gold_split`,
get family columns only (no LLM: decided 24 Dec 2026, they'd be wasted calls), and every
analysis leaves them out. Labels are never read.

The database holds invoice text, so it lives under data/ (gitignored).
"""

import argparse
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from resolver.catalogue.build import load_catalogue
from resolver.gold.sample import door_line_mask, load_lines, normalise
from resolver.gold.schema import ITEMS_PATH, GoldItem, Split, read_jsonl
from resolver.llm.client import LLMClient
from resolver.llm.config import LLMSettings
from resolver.llm.extract import extract_is_cached
from resolver.serve.schemas import LineResult
from resolver.serve.service import Resolver

ROOT = Path(__file__).resolve().parents[3]
DB_PATH = ROOT / "data" / "backfill.duckdb"
USD_PER_1K_LINES = 0.569  # b5 on test (phase 5 record): extraction + judge per unique line
DEFAULT_CAP_USD = 1.20  # approved for this run, 24 Dec 2026

ATTRIBUTES = (
    "supplier",
    "range_name",
    "material",
    "colour",
    "finish",
    "glazing",
    "fire_rating",
    "door_type",
    "height_mm",
    "width_mm",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS lines (
    line_no INTEGER PRIMARY KEY,   -- row number in final_labeled.csv
    invoice_id VARCHAR,
    invoice_date DATE,
    description VARCHAR,
    quantity DOUBLE,
    line_amount DOUBLE,
    v1_category VARCHAR,           -- weak label (unverified keyword rules)
    door_line BOOLEAN,             -- in the door population, so resolved
    gold_split VARCHAR,            -- 'dev' / 'test' if its text is a gold item: exclude
    decision VARCHAR,              -- ASSIGN / REVIEW / NO_MATCH (door lines only)
    code VARCHAR,                  -- ASSIGN only
    title VARCHAR,
    review_codes VARCHAR,          -- REVIEW only: top 3, comma-separated
    judge_confidence VARCHAR,
    altered BOOLEAN,
    fallback BOOLEAN,
    is_door BOOLEAN,               -- LLM extraction; null on fallback
    external BOOLEAN,              -- LLM extraction; null on fallback
    supplier VARCHAR,              -- catalogue attributes of the assigned code
    range_name VARCHAR,
    material VARCHAR,
    colour VARCHAR,
    finish VARCHAR,
    glazing VARCHAR,
    fire_rating INTEGER,
    door_type VARCHAR,
    height_mm INTEGER,
    width_mm INTEGER,
    package VARCHAR,
    catalogue_sha256 VARCHAR,
    model VARCHAR,
    extract_prompt VARCHAR,
    judge_prompt VARCHAR,
    resolved_at TIMESTAMP
)
"""
BASE_COLUMNS = (
    "line_no",
    "invoice_id",
    "invoice_date",
    "description",
    "quantity",
    "line_amount",
    "v1_category",
    "door_line",
    "gold_split",
)


def gold_splits(path: Path = ITEMS_PATH) -> dict[str, str]:
    """Normalised gold item text -> split (test wins if a text is in both). Items only:
    the labels file is never opened."""
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for item in read_jsonl(path, GoldItem):
        norm = normalise(item.description)
        if out.get(norm) != Split.TEST:
            out[norm] = str(item.split)
    return out


def prepare(lines: pd.DataFrame, gold: Mapping[str, str]) -> pd.DataFrame:
    """The base columns of every line (load_lines() shape in, BASE_COLUMNS out)."""
    return pd.DataFrame(
        {
            "line_no": lines["line_no"].astype(int),
            "invoice_id": lines["InvoiceID"].astype(str),
            "invoice_date": pd.to_datetime(lines["date"]).dt.date,
            "description": lines["Description"].astype(str),
            "quantity": lines["Quantity"].astype(float),
            "line_amount": lines["LineAmount"].astype(float),
            "v1_category": lines["Category"].astype(str),
            "door_line": door_line_mask(lines).to_numpy(),
            "gold_split": [gold.get(normalise(t)) for t in lines["Description"]],
        }
    )


def connect(path: Path) -> duckdb.DuckDBPyConnection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    con.execute(SCHEMA)
    return con


def done_lines(con: duckdb.DuckDBPyConnection) -> dict[int, bool | None]:
    """line_no -> fallback flag of every stored row (None for non-door rows)."""
    return {int(n): f for n, f in con.execute("SELECT line_no, fallback FROM lines").fetchall()}


def to_do(base: pd.DataFrame, done: Mapping[int, bool | None]) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(rows to insert without resolving, door rows to resolve). Gold lines are never
    resolved: every analysis leaves them out, so their LLM calls would be wasted."""
    stored = base["line_no"].map(lambda n: n in done)
    retry = base["line_no"].map(lambda n: done.get(n) is True)
    resolvable = base["door_line"] & base["gold_split"].isna()
    family_only = base[~resolvable & ~stored]
    door = base[resolvable & (~stored | retry)]
    return family_only, door


def result_columns(
    result: LineResult, resolver: Resolver, catalogue: pd.DataFrame, at: datetime
) -> dict[str, Any]:
    attrs: dict[str, Any] = dict.fromkeys(ATTRIBUTES)
    if result.code is not None:
        row = catalogue.loc[result.code]
        attrs = {a: (None if pd.isna(row[a]) else row[a]) for a in ATTRIBUTES}
    v = resolver.versions
    return {
        "decision": str(result.decision),
        "code": result.code,
        "title": result.title,
        "review_codes": ",".join(c.code for c in result.candidates) or None,
        "judge_confidence": result.judge_confidence,
        "altered": result.altered,
        "fallback": result.fallback,
        "is_door": result.is_door,
        "external": result.external,
        **attrs,
        "package": v.package,
        "catalogue_sha256": v.catalogue_sha256,
        "model": v.model,
        "extract_prompt": v.extract_prompt,
        "judge_prompt": v.judge_prompt,
        "resolved_at": at,
    }


def upsert(con: duckdb.DuckDBPyConnection, rows: pd.DataFrame) -> None:
    if rows.empty:
        return
    con.register("incoming", rows)
    try:
        cols = ", ".join(rows.columns)
        con.execute(f"INSERT OR REPLACE INTO lines ({cols}) SELECT {cols} FROM incoming")
    finally:
        con.unregister("incoming")


@dataclass
class Stats:
    family_only_written: int = 0
    door_lines_resolved: int = 0
    texts_resolved: int = 0
    fallback_lines: int = 0
    spend_usd: float = 0.0


def backfill(
    base: pd.DataFrame,
    con: duckdb.DuckDBPyConnection,
    resolver: Resolver,
    catalogue: pd.DataFrame,
    log: Callable[[str], None] = print,
    every: int = 50,
) -> Stats:
    stats = Stats()
    family_only, door = to_do(base, done_lines(con))
    upsert(con, family_only.reset_index(drop=True))
    stats.family_only_written = len(family_only)
    by_code = catalogue.set_index("code", drop=False)

    groups = list(door.groupby("description", sort=False))
    log(
        f"{len(family_only)} family-only rows written (non-door and gold); resolving "
        f"{len(door)} door lines ({len(groups)} texts)"
    )
    start = time.perf_counter()
    for i, (text, rows) in enumerate(groups, 1):
        result = resolver.resolve(str(text))
        extra = result_columns(result, resolver, by_code, datetime.now(UTC).replace(tzinfo=None))
        upsert(con, rows.reset_index(drop=True).assign(**extra))
        stats.texts_resolved += 1
        stats.door_lines_resolved += len(rows)
        stats.fallback_lines += len(rows) if result.fallback else 0
        if i % every == 0 or i == len(groups):
            log(
                f"  {i}/{len(groups)} texts, {stats.fallback_lines} fallback lines, "
                f"${resolver.run_spend_usd:.3f} spent, {time.perf_counter() - start:.0f} s"
            )
    stats.spend_usd = resolver.run_spend_usd
    return stats


def estimate(
    base: pd.DataFrame, con: duckdb.DuckDBPyConnection, llm: LLMClient, vocabulary: tuple[str, ...]
) -> dict[str, Any]:
    _, door = to_do(base, done_lines(con))
    all_door = base[base["door_line"]]
    norms = all_door["description"].map(normalise)
    texts = door["description"].drop_duplicates()
    uncached = sum(not extract_is_cached(llm, t, vocabulary) for t in texts)
    return {
        "lines": len(base),
        "door_lines": len(all_door),
        "door_unique_texts": int(norms.nunique()),
        "door_unique_not_gold": int(norms[all_door["gold_split"].isna()].nunique()),
        "door_lines_to_resolve": len(door),
        "texts_to_resolve": len(texts),
        "texts_uncached": uncached,
        "estimate_usd": round(uncached * USD_PER_1K_LINES / 1000, 3),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--db", type=Path, default=DB_PATH)
    parser.add_argument("--cap", type=float, default=DEFAULT_CAP_USD, help="per-run LLM cap, $")
    parser.add_argument("--dry-run", action="store_true", help="counts and cost only")
    args = parser.parse_args()

    base = prepare(load_lines(), gold_splits())
    catalogue = load_catalogue()
    llm = LLMClient(LLMSettings(budget_per_run_usd=args.cap))
    con = connect(args.db)
    try:
        if args.dry_run:
            vocabulary = tuple(sorted(catalogue["range_name"].dropna().unique()))
            for k, v in estimate(base, con, llm, vocabulary).items():
                print(f"{k}: {v}")
            return
        resolver = Resolver(catalogue, llm=llm)
        stats = backfill(base, con, resolver, catalogue)
        print(stats)
        print(
            f"LLM calls {llm.calls}, cache hits {llm.cache_hits}; project total "
            f"${llm.budget.total_spend():.3f} of ${llm.settings.budget_total_usd:.2f}"
        )
    finally:
        con.close()


if __name__ == "__main__":
    main()
