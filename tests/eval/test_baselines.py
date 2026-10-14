import pandas as pd
import pytest

from resolver.baselines.bm25 import BM25, BM25Matcher, tokenize
from resolver.baselines.exact_code import ExactCodeMatcher
from resolver.baselines.v1_matcher import V1Matcher
from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def test_bm25_prefers_rarer_matching_terms() -> None:
    index = BM25([["oak", "door"], ["oak", "mexicano"], ["white", "door"]])
    scores = index.scores(["mexicano", "oak"])
    assert scores.index(max(scores)) == 1
    assert index.scores(["unknownword"]) == [0.0, 0.0, 0.0]


def test_tokenize() -> None:
    assert tokenize("Pre-Finished Oak 1981 x 762") == ["pre", "finished", "oak", "1981", "x", "762"]


def test_exact_code_finds_typed_supplier_code(catalogue: pd.DataFrame) -> None:
    matcher = ExactCodeMatcher(catalogue)
    assert [r.code for r in matcher.rank("white mexicano texmex5p30 x2")] == ["TEXMEX5P30"]
    assert matcher.rank("ely oak 686 x 1981") == []


def test_bm25_matcher_ranks_named_product_highly(catalogue: pd.DataFrame) -> None:
    ranked = BM25Matcher(catalogue).rank("white textured mexicano 1981 x 762 x 35", k=10)
    assert "TEXMEX5P30" in [r.code for r in ranked]


def test_v1_matcher_blocks_on_size(catalogue: pd.DataFrame) -> None:
    ranked = V1Matcher(catalogue).rank("ely oak unfinished door 686 x 1981", k=5)
    widths = catalogue.set_index("code").loc[[r.code for r in ranked], "width_mm"]
    assert ranked and (widths == 686).all()


def test_v1_matcher_never_abstains_without_a_size(catalogue: pd.DataFrame) -> None:
    """Documents a v1 weakness: with no size to block on, it still returns a 'match'
    ('delivery' -> a Dover door at ~46/100). Only its score can signal NO_MATCH."""
    ranked = V1Matcher(catalogue).rank("delivery", k=3)
    assert ranked
    assert ranked[0].score < 60
