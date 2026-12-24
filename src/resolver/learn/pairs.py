"""Build (line, right product, hard negatives) training triples from weak labels and feedback.

    uv run python -m resolver.learn.pairs     # writes data/learn/pairs.jsonl, prints counts

Sources: the backfill's ASSIGN lines up to the end of the dev period (weak labels: the
pipeline's own picks), and reviewer feedback, which outranks a weak label for the same text.
Gold labels are never read. Gold items (dev and test) are read for their text only, so that
no gold line, near-copy, or line that differs from one only by size gets into training.

The text is what the dense stage embeds: `query_text` for a line and `product_text` for a
product, neither with sizes. The output holds invoice text, so it lives under data/.
"""

import argparse
import json
import random
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
from pydantic import BaseModel
from rapidfuzz import fuzz, process

from resolver.analytics.backfill import DB_PATH
from resolver.catalogue.build import load_catalogue
from resolver.gold.sample import normalise
from resolver.gold.schema import ITEMS_PATH, GoldItem, read_jsonl, write_jsonl
from resolver.normalise.parse import parse_line
from resolver.retrieve.hybrid import product_text, query_text

ROOT = Path(__file__).resolve().parents[3]
PAIRS_PATH = ROOT / "data" / "learn" / "pairs.jsonl"
FEEDBACK_PATH = ROOT / "data" / "feedback" / "feedback.jsonl"

WEAK_LABEL_CUTOFF = date(2023, 10, 31)  # last dev-period invoice; later ones are test-period
NEAR_COPY = 90.0  # rapidfuzz ratio (0-100) to a gold text at or above which a line is dropped
RANGE_CAP = 40
N_NEGATIVES = 3
SIZE_WORDS = {"x", "mm", "cm", "m", "in", "inch", "inches", "ft"}


@dataclass(frozen=True)
class Example:
    text: str
    code: str | None  # None: the reviewer said no product fits
    source: str  # "weak" | "feedback"


class Triple(BaseModel):
    anchor: str
    positive: str
    negatives: list[str]
    code: str
    negative_codes: list[str]
    range_name: str
    source: str


def load_weak(db: Path = DB_PATH, cutoff: date = WEAK_LABEL_CUTOFF) -> list[Example]:
    con = duckdb.connect(str(db), read_only=True)
    try:
        rows = con.execute(
            "SELECT description, code FROM lines WHERE door_line AND gold_split IS NULL "
            "AND decision = 'ASSIGN' AND NOT fallback AND invoice_date <= ? ORDER BY line_no",
            [cutoff],
        ).fetchall()
    finally:
        con.close()
    return [Example(text, code, "weak") for text, code in rows]


def load_feedback(path: Path = FEEDBACK_PATH) -> list[Example]:
    if not path.exists():
        return []
    records = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()
    ]
    return [Example(r["text"], r["chosen_code"], "feedback") for r in records]


def combine(weak: Iterable[Example], feedback: Iterable[Example]) -> list[Example]:
    """One example per normalised text. The latest feedback replaces weak labels, and "none
    fits" removes the text; a text with two different weak codes is dropped as unreliable."""
    codes: dict[str, set[str | None]] = {}
    chosen: dict[str, Example] = {}
    for e in weak:
        norm = normalise(e.text)
        codes.setdefault(norm, set()).add(e.code)
        chosen.setdefault(norm, e)
    chosen = {norm: e for norm, e in chosen.items() if len(codes[norm]) == 1}
    for e in feedback:
        chosen[normalise(e.text)] = e
    return [e for e in chosen.values() if e.code is not None]


def wording(query: str) -> str:
    """A `query_text` without units or punctuation. `query_text` drops the digits but leaves
    the "mm" of "1981mm", so two lines that differ only in how the size is written would
    otherwise look different."""
    return " ".join(w for w in re.findall(r"[a-z0-9]+", query) if w not in SIZE_WORDS)


def size_free_key(text: str) -> str:
    """An invoice line's wording without sizes, units or punctuation."""
    return wording(query_text(parse_line(text)))


class GoldFilter:
    """Is a line a gold line, a near-copy of one, or the same as one once sizes are removed?"""

    def __init__(self, gold_texts: Iterable[str]) -> None:
        texts = list(gold_texts)
        self.norms = [normalise(t) for t in texts]
        self.keys = {size_free_key(t) for t in texts}

    def blocks(self, text: str) -> bool:
        if size_free_key(text) in self.keys:
            return True
        return (
            process.extractOne(
                normalise(text), self.norms, scorer=fuzz.ratio, score_cutoff=NEAR_COPY
            )
            is not None
        )


def range_key(name: str) -> frozenset[str]:
    return frozenset(re.findall(r"[a-z0-9]+", name.lower()))


def same_range(a: frozenset[str], b: frozenset[str]) -> bool:
    """Equal names, or one contains the other ("Coventry" / "Deanta Coventry"): either might
    be the right product, so neither is a safe negative for the other."""
    return a <= b or b <= a


class NegativeSampler:
    """Hard negatives: exactly the right product's height and width, a different range, and
    the wording closest to the line. At most one per range, so they aren't all variants."""

    def __init__(self, catalogue: pd.DataFrame) -> None:
        self.codes = catalogue["code"].astype(str).tolist()
        self.texts = [product_text(r) for _, r in catalogue.iterrows()]
        self.names = catalogue["range_name"].astype(str).tolist()
        self.ranges = [range_key(n) for n in self.names]
        self.sizes = list(zip(catalogue["height_mm"], catalogue["width_mm"], strict=True))
        self.index = {c: i for i, c in enumerate(self.codes)}
        self.by_size: dict[tuple[int, int], list[int]] = {}
        for i, size in enumerate(self.sizes):
            self.by_size.setdefault(size, []).append(i)

    def sample(self, anchor: str, code: str, n: int = N_NEGATIVES) -> list[int]:
        p = self.index[code]
        pool = [
            i
            for i in self.by_size[self.sizes[p]]
            if self.texts[i] != self.texts[p] and not same_range(self.ranges[i], self.ranges[p])
        ]
        pool.sort(key=lambda i: (-fuzz.token_set_ratio(anchor, self.texts[i]), self.codes[i]))
        picked: list[int] = []
        for i in pool:
            if not any(same_range(self.ranges[i], self.ranges[j]) for j in picked):
                picked.append(i)
            if len(picked) == n:
                break
        return picked


def build(
    weak: list[Example],
    feedback: list[Example],
    gold_texts: Iterable[str],
    catalogue: pd.DataFrame,
    range_cap: int = RANGE_CAP,
    seed: int = 0,
) -> tuple[list[Triple], dict[str, int]]:
    """The triples, and how many examples each step left (counts only)."""
    sampler = NegativeSampler(catalogue)
    gold = GoldFilter(gold_texts)
    examples = combine(weak, feedback)
    counts = {"weak_lines": len(weak), "feedback_records": len(feedback)}
    counts["unique_texts"] = len(examples)
    examples = [e for e in examples if e.code in sampler.index and not gold.blocks(e.text)]
    counts["after_gold_filter"] = len(examples)

    # Shuffle, then put feedback first, so the cap keeps every review it can.
    random.Random(seed).shuffle(examples)
    examples.sort(key=lambda e: e.source != "feedback")
    per_range: Counter[frozenset[str]] = Counter()
    triples: list[Triple] = []
    seen: set[tuple[str, ...]] = set()
    for e in examples:
        assert e.code is not None
        p = sampler.index[e.code]
        if per_range[sampler.ranges[p]] >= range_cap:
            continue
        per_range[sampler.ranges[p]] += 1
        anchor = query_text(parse_line(e.text))
        negatives = sampler.sample(anchor, e.code)
        if not anchor or not negatives:
            continue
        negative_texts = [sampler.texts[i] for i in negatives]
        # Lines that differ only by size often give identical triples: keep one.
        key = (size_free_key(e.text), sampler.texts[p], *negative_texts)
        if key in seen:
            continue
        seen.add(key)
        triples.append(
            Triple(
                anchor=anchor,
                positive=sampler.texts[p],
                negatives=negative_texts,
                code=e.code,
                negative_codes=[sampler.codes[i] for i in negatives],
                range_name=sampler.names[p],
                source=e.source,
            )
        )
    counts["after_range_cap"] = sum(per_range.values())
    counts["examples_with_distinct_text"] = len(triples)
    for source in ("weak", "feedback"):
        counts[f"examples_{source}"] = sum(t.source == source for t in triples)
    counts["ranges"] = len({range_key(t.range_name) for t in triples})
    counts["negatives"] = sum(len(t.negatives) for t in triples)
    return triples, counts


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=PAIRS_PATH)
    args = parser.parse_args()
    gold_texts = [item.description for item in read_jsonl(ITEMS_PATH, GoldItem)]
    if not gold_texts:
        raise SystemExit(f"No gold items at {ITEMS_PATH}: can't rule out leakage, so stopping.")
    triples, counts = build(load_weak(), load_feedback(), gold_texts, load_catalogue())
    write_jsonl(args.out, triples)
    for k, v in counts.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
