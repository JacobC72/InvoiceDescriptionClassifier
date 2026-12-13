"""Hybrid retrieval tests on the real (committed) catalogue, with a fake embedder."""

import numpy as np
import pandas as pd
import pytest

from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.retrieve.hybrid import HybridMatcher


class HashEmbedder:
    """Deterministic stand-in for a real model: bag-of-words hashed to 64 dims."""

    name = "hash-test"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), 64), dtype=np.float32)
        for i, t in enumerate(texts):
            for w in t.lower().split():
                out[i, hash(w) % 64] += 1
        return out / np.clip(np.linalg.norm(out, axis=1, keepdims=True), 1e-12, None)


@pytest.fixture(scope="module")
def matcher() -> HybridMatcher:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return HybridMatcher(load_catalogue())


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    return load_catalogue().set_index("code")


def test_size_gate_keeps_only_matching_sizes(
    matcher: HybridMatcher, catalogue: pd.DataFrame
) -> None:
    ranked = matcher.rank("ely oak unfinished door 686 x 1981", k=20)
    sizes = catalogue.loc[[r.code for r in ranked], ["height_mm", "width_mm"]]
    assert ((sizes["height_mm"] - 1981).abs() <= 10).all()
    assert ((sizes["width_mm"] - 686).abs() <= 10).all()


def test_named_product_ranks_first(matcher: HybridMatcher) -> None:
    assert matcher.rank("white textured mexicano 762 x 1981")[0].code == "TEXMEX5P30"


def test_fire_rating_filters_only_when_stated(
    matcher: HybridMatcher, catalogue: pd.DataFrame
) -> None:
    fire = matcher.rank("oak mexicano prefinished fd30 610 x 1981")
    assert (catalogue.loc[[r.code for r in fire], "fire_rating"] == 30).all()
    plain = matcher.rank("oak mexicano prefinished 610 x 1981")
    assert plain[0].code == "PFOMEX24"  # unstated fire -> non-fire convention wins


def test_typed_supplier_code_wins(matcher: HybridMatcher) -> None:
    assert matcher.rank("2 x texmex5p30 doors")[0].code == "TEXMEX5P30"


def test_feet_shorthand_width(matcher: HybridMatcher, catalogue: pd.DataFrame) -> None:
    ranked = matcher.rank("deanta ely u/f oak door 26")
    assert catalogue.loc[ranked[0].code, "width_mm"] == 762


def test_bespoke_size_falls_back_with_lower_scores(matcher: HybridMatcher) -> None:
    gated = matcher.rank("ely oak unfinished door 686 x 1981")[0].score
    fallback = matcher.rank("ely oak unfinished door 655 x 1820")[0].score
    assert fallback < gated


def test_dense_component_runs_with_any_embedder() -> None:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    m = HybridMatcher(load_catalogue(), HashEmbedder())
    assert m.name == "b3_hybrid"
    assert len(m.rank("vancouver oak 4 light 762 x 1981", k=5)) == 5


def test_pair_at_leaf_size_ranks_the_single_door(
    matcher: HybridMatcher, catalogue: pd.DataFrame
) -> None:
    # Policy v3: Deanta sells no pairs, so a Deanta "pair" at leaf size is two single doors.
    top = matcher.rank("deanta ely prefinished oak pair 686 x 1981", k=5)[0]
    assert catalogue.loc[top.code, "door_type"] == "single"
    assert catalogue.loc[top.code, "range_name"] == "Ely"


def test_pair_at_combined_width_ranks_the_pair_product(matcher: HybridMatcher) -> None:
    top = matcher.rank("oak coventry prefinished glazed 3l pair 1981 x 915", k=5)[0]
    assert top.code == "PFOPRSCOVGL36"


def test_bifold_line_prefers_the_bifold_product(matcher: HybridMatcher) -> None:
    top = matcher.rank("oak mexicano bifold 762 x 1981", k=5)[0]
    assert top.code == "BFOMEX30"
