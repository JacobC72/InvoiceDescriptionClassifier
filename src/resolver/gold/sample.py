"""Draw the gold set to label.

    uv run python -m resolver.gold.sample

Population: every invoice line the v1 labels call "Internal Door", plus "Other" lines
that carry a door-sized dimension. v1's keyword rules sent FD30 fire doors to "Other",
so restricting to "Internal Door" would silently drop them.

Split by invoice date (dev = older 75%, test = newest 25%) to measure generalisation
to later invoices. Within each split, identical normalised descriptions are labelled
once. Sampling is stratified by the v1 matcher's score so the hard cases (no size match,
low scores) are well represented, not just the easy high-score lines.
"""

import argparse
import hashlib
import math
import re
from pathlib import Path
from typing import cast

import pandas as pd
from rapidfuzz import fuzz, process

from legacy.product_matcher.src.description_parsing import parse_attributes
from resolver.baselines.v1_matcher import to_v1_frame, v1_top_k
from resolver.catalogue.build import load_catalogue
from resolver.gold.schema import ITEMS_PATH, Candidate, GoldItem, Split, write_jsonl

INVOICE_DIR = Path(__file__).resolve().parents[3] / "legacy" / "classifier" / "data" / "raw"
BUCKETS = ["no_size_match", "lt60", "60_90", "ge90"]


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", str(text).lower()).strip()


def has_door_size(text: str) -> bool:
    attrs = parse_attributes(str(text))
    height, width = attrs["height"], attrs["width"]
    return (
        height is not None and 1900 <= height <= 2140 and width is not None and 400 <= width <= 1600
    )


def item_id(invoice_id: str, description: str) -> str:
    return hashlib.sha1(f"{invoice_id}|{description}".encode()).hexdigest()[:12]


def bucket(top_score: float | None) -> str:
    if top_score is None:
        return "no_size_match"
    if top_score < 60:
        return "lt60"
    if top_score < 90:
        return "60_90"
    return "ge90"


def allocate(counts: dict[str, int], n: int, floor: int) -> dict[str, int]:
    """Split n across strata proportionally, but give each stratum at least `floor`
    (or all of it, if smaller). Hard strata are rare, so a pure proportional sample
    would barely test them."""
    alloc = {k: min(c, floor) for k, c in counts.items()}
    remaining = n - sum(alloc.values())
    spare = {k: counts[k] - alloc[k] for k in counts}
    total_spare = sum(spare.values())
    if remaining > 0 and total_spare > 0:
        for k in counts:
            alloc[k] += min(spare[k], math.floor(remaining * spare[k] / total_spare))
        # hand out rounding leftovers to the largest strata
        leftover = n - sum(alloc.values())
        for k in sorted(counts, key=lambda k: counts[k] - alloc[k], reverse=True):
            if leftover <= 0:
                break
            if alloc[k] < counts[k]:
                alloc[k] += 1
                leftover -= 1
    return alloc


def load_lines() -> pd.DataFrame:
    """Every historical invoice line, with its invoice date (`date`) and the row number of
    final_labeled.csv (`line_no`, unique; InvoiceID + Description repeats on a few lines)."""
    lines = pd.read_csv(INVOICE_DIR / "final_labeled.csv").rename(columns={"Unnamed: 0": "line_no"})
    dates = pd.read_csv(
        INVOICE_DIR / "raw_customer_invoices.csv", usecols=["InvoiceID", "InvoiceDate"]
    ).drop_duplicates("InvoiceID")
    lines = lines.merge(dates, on="InvoiceID", how="left")
    lines["date"] = pd.to_datetime(lines["InvoiceDate"], format="%m/%d/%Y")  # US-style export
    return lines


def door_line_mask(lines: pd.DataFrame) -> "pd.Series[bool]":
    """The door population: v1 "Internal Door", or "Other" with a door-sized dimension."""
    door_sized = lines["Description"].map(has_door_size).astype(bool)
    return (lines["Category"] == "Internal Door") | ((lines["Category"] == "Other") & door_sized)


def load_population() -> pd.DataFrame:
    lines = load_lines()
    population = lines[door_line_mask(lines)].copy()
    population["norm"] = population["Description"].map(normalise)
    return population


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", type=int, default=250)
    parser.add_argument("--test", type=int, default=250)
    parser.add_argument("--floor", type=int, default=30, help="minimum per v1-score stratum")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--out", type=Path, default=ITEMS_PATH)
    args = parser.parse_args()

    catalogue = load_catalogue()
    v1_frame = to_v1_frame(catalogue)
    titles = catalogue["official_description"].str.lower().tolist()
    codes = catalogue["code"].tolist()

    population = load_population()
    # pandas-stubs types Series.quantile as float; on a datetime column it is a Timestamp.
    cutoff = cast(pd.Timestamp, population["date"].quantile(0.75))
    population["split"] = (population["date"] > cutoff).map({False: Split.DEV, True: Split.TEST})
    print(f"Population: {len(population)} lines; split cutoff {cutoff.date()}")

    # One row per (split, normalised text): keep the earliest line, count repeats.
    population = population.sort_values("date")
    occurrences = population.groupby(["split", "norm"]).size().rename("occurrences")
    unique = population.drop_duplicates(["split", "norm"]).join(occurrences, on=["split", "norm"])
    dev_texts = set(unique.loc[unique["split"] == Split.DEV, "norm"])

    print(f"Running the v1 matcher over {len(unique)} unique lines for stratification...")
    v1_results = {norm: v1_top_k(norm, v1_frame) for norm in unique["norm"].unique()}
    unique["v1_bucket"] = unique["norm"].map(lambda n: bucket(v1_results[n].top_score))

    items: list[GoldItem] = []
    for split, n in ((Split.DEV, args.dev), (Split.TEST, args.test)):
        part = unique[unique["split"] == split]
        counts = part["v1_bucket"].value_counts().to_dict()
        alloc = allocate({b: counts.get(b, 0) for b in BUCKETS}, n, args.floor)
        print(f"{split}: available {counts} -> sampling {alloc}")
        for b, k in alloc.items():
            chosen = part[part["v1_bucket"] == b].sample(k, random_state=args.seed)
            for row in chosen.to_dict("records"):
                v1 = v1_results[row["norm"]]
                candidates = [
                    Candidate(code=c, source="v1", score=s)
                    for c, s in zip(v1.codes, v1.scores, strict=True)
                ]
                seen = {c.code for c in candidates}
                for _, score, idx in process.extract(
                    row["norm"], titles, scorer=fuzz.token_set_ratio, limit=8
                ):
                    if codes[idx] not in seen and len(candidates) < 10:
                        candidates.append(Candidate(code=codes[idx], source="search", score=score))
                        seen.add(codes[idx])
                items.append(
                    GoldItem(
                        id=item_id(str(row["InvoiceID"]), str(row["Description"])),
                        split=split,
                        description=str(row["Description"]),
                        invoice_date=row["date"].date(),
                        quantity=row["Quantity"],
                        line_amount=row["LineAmount"],
                        occurrences=int(row["occurrences"]),
                        v1_category=str(row["Category"]),
                        v1_bucket=b,
                        seen_in_dev=split == Split.TEST and row["norm"] in dev_texts,
                        candidates=candidates,
                    )
                )

    # Labelling order: shuffled, so fatigue doesn't correlate with split or stratum.
    order = pd.Series(range(len(items))).sample(frac=1, random_state=args.seed).tolist()
    write_jsonl(args.out, [items[i] for i in order])
    print(f"Wrote {len(items)} items to {args.out}")


if __name__ == "__main__":
    main()
