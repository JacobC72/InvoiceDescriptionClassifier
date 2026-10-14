"""Baseline B2: BM25 keyword search over the catalogue.

A strong, cheap lexical baseline with no domain rules: no size parsing, no abbreviation
expansion, no attribute logic. Anything later stages add has to beat this.
"""

import math
import re
from collections import Counter

import pandas as pd

from resolver.eval.types import Ranked


def tokenize(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("-", " "))


def product_document(row: pd.Series) -> str:
    """Searchable text for one catalogue variant: name, size and attributes."""
    fire = f"fd{row['fire_rating']} fire" if row["fire_rating"] else ""
    parts = [
        row["official_description"],
        row["supplier"],
        row["range_name"],
        row["material"],
        row["colour"],
        row["finish"],
        row["glazing"],
        row["glass_type"],
        row["door_type"],
        fire,
    ]
    return " ".join(str(p) for p in parts if isinstance(p, str) and p)


class BM25:
    def __init__(self, documents: list[list[str]], k1: float = 1.2, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [Counter(d) for d in documents]
        self.lengths = [len(d) for d in documents]
        self.avg_len = sum(self.lengths) / len(documents)
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(d.keys())
        n = len(documents)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        terms = [t for t in set(query) if t in self.idf]
        out = []
        for doc, length in zip(self.docs, self.lengths, strict=True):
            norm = self.k1 * (1 - self.b + self.b * length / self.avg_len)
            s = 0.0
            for t in terms:
                tf = doc.get(t, 0)
                if tf:
                    s += self.idf[t] * tf * (self.k1 + 1) / (tf + norm)
            out.append(s)
        return out


class BM25Matcher:
    name = "b2_bm25"

    def __init__(self, catalogue: pd.DataFrame) -> None:
        self.codes = catalogue["code"].tolist()
        self.index = BM25([tokenize(product_document(r)) for _, r in catalogue.iterrows()])

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        scores = self.index.scores(tokenize(text))
        best = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)[:k]
        return [Ranked(code=self.codes[i], score=scores[i]) for i in best if scores[i] > 0]
