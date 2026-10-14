"""Baseline B1: the v1 ProductMatcher, run unchanged against the v2 catalogue.

The v1 matcher expects its own column names, so `to_v1_frame` maps the canonical
catalogue onto them. The scoring logic itself is imported from legacy/ untouched.
"""

import re
from dataclasses import dataclass

import pandas as pd

from legacy.product_matcher.src.match import find_hierarchical_match
from resolver.eval.types import Ranked

# Same stop words v1 used to build "Model_Keywords" from a product title.
_V1_STOP_WORDS = {
    "door",
    "internal",
    "external",
    "pre",
    "finished",
    "primed",
    "unfinished",
    "white",
    "mm",
    "inch",
    "glazed",
    "unglazed",
}


def _v1_keywords(title: str) -> str:
    tokens = re.findall(r"\w+", title.lower())
    return " ".join(t for t in tokens if t not in _V1_STOP_WORDS and not t.isdigit())


def to_v1_frame(catalogue: pd.DataFrame) -> pd.DataFrame:
    finish = (catalogue["colour"].fillna("") + " " + catalogue["finish"].fillna("")).str.strip()
    frame = pd.DataFrame(
        {
            "code": catalogue["code"],
            "Parent_Product_Page": catalogue["title"],
            "Height_int": catalogue["height_mm"].astype(float),
            "Width_int": catalogue["width_mm"].astype(float),
            "Fire_Rating_Inf": catalogue["fire_rating"].astype(int),
            "Glazing_Type": catalogue["glazing"],
            "Finish": finish.replace("", "unknown"),
            "Model_Keywords": catalogue["title"].map(_v1_keywords),
        }
    )
    return frame.reset_index(drop=True)


@dataclass(frozen=True)
class V1Result:
    codes: list[str]  # best first
    scores: list[float]
    note: str  # "Match Found", "No Dim Match", "No Fire Match"

    @property
    def top_score(self) -> float | None:
        return self.scores[0] if self.scores else None


class V1Matcher:
    """B1 behind the common Matcher interface. Scores are v1's 0-100 heuristic."""

    name = "b1_v1_matcher"

    def __init__(self, catalogue: pd.DataFrame) -> None:
        self.frame = to_v1_frame(catalogue)

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        result = v1_top_k(text, self.frame, k)
        return [Ranked(code=c, score=s) for c, s in zip(result.codes, result.scores, strict=True)]


def v1_top_k(text: str, v1_frame: pd.DataFrame, k: int = 5) -> V1Result:
    _, _, payload, candidates = find_hierarchical_match(text, v1_frame)
    if candidates.empty:
        return V1Result([], [], str(payload))
    ranked = candidates.sort_values("final_score", ascending=False).head(k)
    return V1Result(
        codes=ranked["code"].tolist(),
        scores=[float(s) for s in ranked["final_score"]],
        note="Match Found",
    )
