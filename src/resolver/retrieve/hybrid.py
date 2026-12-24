"""Hybrid candidate retrieval: exact code -> size/fire gate -> fused lexical + dense +
attribute ranking.

1. Exact supplier code typed on the line -> that product, ranked first.
2. Gate on the parsed size (±10 mm) and on fire rating *only if stated*. Unstated
   attributes never filter. If the gate empties (bespoke size, product not in catalogue),
   fall back to the whole catalogue and halve the scores, so later stages can see it.
3. Rank the gated candidates three ways and fuse with reciprocal-rank fusion (RRF),
   or with learned weights if a `LinearFusion` is given:
   - BM25 over the product text (range, colour, finish ... no sizes)
   - cosine similarity of CPU embeddings (handles paraphrase the lexicon misses)
   - attribute agreement with what the line *does* state, plus weak trade-convention
     priors for what it doesn't (not fire rated, solid, single door)
"""

import re

import numpy as np
import pandas as pd
from rapidfuzz import fuzz

from resolver.baselines.bm25 import BM25, tokenize
from resolver.eval.types import Ranked
from resolver.normalise.parse import ParsedLine, parse_line
from resolver.retrieve.embeddings import Embedder, cached_embeddings
from resolver.retrieve.fusion import LinearFusion, rrf, softmax

SIZE_TOLERANCE_MM = 10
SUPPLIER_WORDS = {"lpd": "LPD", "deanta": "Deanta", "xl": "XL Joinery"}


def product_text(row: pd.Series) -> str:
    """Searchable text for a product, without its size (size is handled by the gate)."""
    parts = [
        row["supplier"], row["title"], row["range_name"], row["material"], row["colour"],
        row["finish"], row["glazing"], row["glass_type"], row["door_type"],
        f"fd{row['fire_rating']} fire door" if row["fire_rating"] else "",
    ]  # fmt: skip
    return " ".join(str(p) for p in parts if isinstance(p, str) and p).lower()


def query_text(parsed: ParsedLine) -> str:
    """The line without numbers and sizes: what's left describes the product."""
    text = re.sub(r"\d[\d,\.'\"x ]*", " ", parsed.text)
    return re.sub(r"\s+", " ", text).strip()


def attribute_score(p: dict[str, object], q: ParsedLine) -> float:
    s = 0.0
    if q.finish:
        s += 2 if p["finish"] == q.finish else (-2 if p["finish"] else 0)
    if q.glazing:
        s += 2 if p["glazing"] == q.glazing else -2
    elif p["glazing"] == "solid":
        s += 0.5  # convention: staff write "glazed" when it is
    if q.fire_rating is None and p["fire_rating"] == 0:
        s += 0.5  # convention: fire doors are called out
    if q.door_type:
        # Policy v3: a pair / bi-fold line is that supplier's set product if one exists,
        # otherwise two single doors (Deanta sells no sets). So a single door isn't ruled
        # out; only a different set type is. The size gate does most of the separating:
        # pairs are listed at combined width, leaf-size lines gate onto singles.
        if p["door_type"] == q.door_type:
            s += 2
        elif p["door_type"] != "single":
            s -= 2
    elif p["door_type"] == "single":
        s += 0.5
    colour = str(p["colour"] or "")
    if q.colours:
        s += 1.5 if any(c in colour or colour in c for c in q.colours if colour) else -1
    elif not colour:
        s += 0.5  # convention: a coloured variant (blonde, grey ...) would be named
    if q.materials:
        s += 1.5 if p["material"] in q.materials else (-1 if p["material"] else 0)
    size = q.sizes.size
    if size and size.thickness_mm and p["thickness_mm"] == size.thickness_mm:
        s += 1
    for word, supplier in SUPPLIER_WORDS.items():
        if re.search(rf"\b{word}\b", q.text):
            s += 2 if p["supplier"] == supplier else -2
    # Hints from LLM extraction (absent in the rules-only path).
    if q.range_hint:
        rng = str(p["range_name"] or "").lower()
        hint = q.range_hint.lower()
        if rng and fuzz.token_set_ratio(hint, rng) >= 90:
            s += 3
    if q.supplier_hint and not any(re.search(rf"\b{w}\b", q.text) for w in SUPPLIER_WORDS):
        s += 2 if p["supplier"] == q.supplier_hint else -2
    return s


class HybridMatcher:
    def __init__(
        self,
        catalogue: pd.DataFrame,
        embedder: Embedder | None = None,
        fusion: LinearFusion | None = None,
    ) -> None:
        if fusion and (embedder is None or embedder.name != fusion.embedder):
            raise ValueError("the fusion weights were fitted for another embedder")
        self.fusion = fusion
        self.name = "b3_hybrid" if embedder else "b3_hybrid_no_dense"
        self.catalogue = catalogue.reset_index(drop=True)
        self.records: list[dict[str, object]] = [
            {str(k): (None if isinstance(v, float) and np.isnan(v) else v) for k, v in r.items()}
            for r in self.catalogue.to_dict("records")
        ]
        texts = [product_text(r) for _, r in self.catalogue.iterrows()]
        self.bm25 = BM25([tokenize(t) for t in texts])
        self.embedder = embedder
        self.vectors = cached_embeddings(embedder, texts) if embedder else None
        self.heights = self.catalogue["height_mm"].to_numpy()
        self.widths = self.catalogue["width_mm"].to_numpy()
        self.fire = self.catalogue["fire_rating"].to_numpy()
        codes = self.catalogue["code"].astype(str).tolist()
        sources = self.catalogue["code_source"].tolist()
        self.code_index = {
            re.sub(r"[^a-z0-9]", "", code.lower()): i
            for i, (code, source) in enumerate(zip(codes, sources, strict=True))
            if source == "supplier"
        }

    def candidates(self, parsed: ParsedLine) -> tuple[np.ndarray, bool]:
        """Indices passing the size/fire gate, and whether the gate held."""
        mask = np.ones(len(self.catalogue), dtype=bool)
        size = parsed.sizes.size
        if size:
            mask &= np.abs(self.heights - size.height_mm) <= SIZE_TOLERANCE_MM
            mask &= np.abs(self.widths - size.width_mm) <= SIZE_TOLERANCE_MM
        elif parsed.sizes.width_only_mm:
            mask &= np.abs(self.widths - parsed.sizes.width_only_mm) <= SIZE_TOLERANCE_MM
        if parsed.fire_rating and (mask & (self.fire == parsed.fire_rating)).any():
            mask &= self.fire == parsed.fire_rating
        if not mask.any():
            return np.arange(len(self.catalogue)), False
        return np.flatnonzero(mask), True

    def signals(self, parsed: ParsedLine, idx: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """BM25 and attribute scores of these products for the line."""
        lexical = np.array(self.bm25.scores(tokenize(query_text(parsed))))[idx]
        return lexical, np.array([attribute_score(self.records[i], parsed) for i in idx])

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        return self.rank_parsed(parse_line(text), k)

    def rank_parsed(self, parsed: ParsedLine, k: int = 20) -> list[Ranked]:
        exact = [
            self.code_index[key]
            for key in (re.sub(r"[^a-z0-9]", "", t) for t in parsed.code_tokens)
            if key in self.code_index
        ]
        idx, gated = self.candidates(parsed)
        query = query_text(parsed)

        lexical, attrs = self.signals(parsed, idx)
        if self.vectors is not None and self.embedder is not None and query:
            cosine = self.vectors[idx] @ self.embedder.embed([query])[0]
            if self.fusion:
                fused = softmax(self.fusion.scores(lexical, attrs, cosine))
            else:
                fused = rrf(lexical, attrs, cosine)
        else:
            fused = rrf(lexical, attrs)
        if not gated:
            fused *= 0.5  # size didn't match anything: weaker evidence

        order = np.argsort(-fused, kind="stable")[:k]
        ranked = [
            Ranked(code=str(self.catalogue.at[idx[o], "code"]), score=float(fused[o]))
            for o in order
        ]
        if exact:
            hit_codes = {str(self.catalogue.at[i, "code"]) for i in exact}
            ranked = [Ranked(code=c, score=1.0) for c in hit_codes] + [
                r for r in ranked if r.code not in hit_codes
            ]
        return ranked[:k]
