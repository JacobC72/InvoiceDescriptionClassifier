"""Learned-fusion tests: synthetic signals and lines, no torch, no gold data."""

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from resolver.catalogue.build import load_catalogue
from resolver.learn.fusion import Case, compare, fit, folds, rank_of_right, source_texts
from resolver.learn.pairs import Example, Triple, wording
from resolver.normalise.parse import parse_line
from resolver.retrieve.fusion import LinearFusion, features, rrf
from resolver.retrieve.hybrid import HybridMatcher, query_text


def triple(anchor: str, code: str = "C") -> Triple:
    return Triple(
        anchor=anchor,
        positive="right",
        negatives=["wrong"],
        code=code,
        negative_codes=["N"],
        range_name="R",
        source="weak",
    )


def cases(n: int, seed: int = 0) -> list[Case]:
    """The embedding points at the right product; the other two signals are noise."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n):
        right = int(rng.integers(10))
        cosine = rng.uniform(0, 0.5, 10)
        cosine[right] += 0.4
        attributes = rng.integers(0, 3, 10).astype(float)
        out.append(Case(rng.uniform(0, 9, 10), attributes, cosine, right))
    return out


def test_folds_cover_everything_once_and_never_share_a_wording() -> None:
    triples = [triple(f"door {i}{unit}") for i in "abcdefghijkl" for unit in ("", " mm")]
    parts = folds(triples)
    assert sorted(t.anchor for p in parts for t in p) == sorted(t.anchor for t in triples)
    words = [{wording(t.anchor) for t in p} for p in parts]
    assert sum(len(w) for w in words) == len(set().union(*words)) == 12


def test_fit_finds_the_signal_that_matters() -> None:
    lexical, attributes, cosine = fit(cases(200))
    assert cosine > 5 and abs(lexical) < 1 and abs(attributes) < 1


def test_fit_is_at_the_optimum() -> None:
    data = cases(50)
    w = fit(data, l2=1.0)
    gradient = w.copy()
    for c in data:
        p = np.exp(c.x @ w - np.logaddexp.reduce(c.x @ w))
        gradient += p @ c.x - c.x[c.right]
    assert np.abs(gradient).max() < 1e-6


def test_compare_scores_every_line_once_per_method() -> None:
    result = compare([cases(40, seed) for seed in range(3)])
    assert set(result) == {"RRF, no dense", "RRF + dense", "learned"}
    assert result["learned"]["top1"] > result["RRF, no dense"]["top1"]


def test_ties_count_against() -> None:
    assert rank_of_right(np.ones(4), 0) == 4


def test_source_texts_finds_the_line_with_the_same_code() -> None:
    lines = ["oak door 1981 x 762", "oak door 1981 x 686"]
    anchor = query_text(parse_line(lines[1]))
    examples = [Example(lines[0], "A", "weak"), Example(lines[1], "B", "weak")]
    assert source_texts([triple(anchor, "B")], examples) == [lines[1]]


def test_features_handle_a_line_with_no_word_match() -> None:
    x = features(np.zeros(2), np.array([1.0, 2.0]), np.array([0.1, 0.2]))
    assert np.isfinite(x).all() and (x[:, 0] == 0).all()


def test_rrf_shares_places_between_ties() -> None:
    assert rrf(np.array([2.0, 1.0, 1.0])) == pytest.approx([1 / 60, 1 / 61.5, 1 / 61.5])


def test_weights_round_trip_and_name_follows_them(tmp_path: Path) -> None:
    fusion = LinearFusion(1.0, 0.5, 8.0, embedder="fake")
    fusion.save(tmp_path / "f.json")
    assert LinearFusion.load(tmp_path / "f.json") == fusion
    assert fusion.name != LinearFusion(1.0, 0.5, 8.1, embedder="fake").name


class FakeEmbedder:
    """Every text gets the same vector except the target product and the query."""

    name = "fake-fusion-test"

    def __init__(self, target: str) -> None:
        self.target = target

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.array([[1.0, 0.0] if t == self.target else [0.0, 1.0] for t in texts])


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    return load_catalogue()


def test_matcher_uses_the_weights_and_refuses_another_embedder(
    catalogue: pd.DataFrame, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "resolver.retrieve.hybrid.cached_embeddings", lambda e, texts: e.embed(texts)
    )
    line = "oak door 1981 x 762"
    query = query_text(parse_line(line))
    embedder = FakeEmbedder(target=query)
    plain = HybridMatcher(catalogue)
    attributes_only = LinearFusion(0.0, 1.0, 0.0, embedder=embedder.name)
    ranked = HybridMatcher(catalogue, embedder, attributes_only).rank(line)
    idx, _ = plain.candidates(parse_line(line))
    _, attrs = plain.signals(parse_line(line), idx)
    codes = catalogue["code"].astype(str).to_numpy()[idx]
    assert ranked[0].code == codes[int(np.argmax(attrs))]
    assert [r.score for r in ranked] == sorted((r.score for r in ranked), reverse=True)
    with pytest.raises(ValueError, match="another embedder"):
        HybridMatcher(catalogue, embedder, LinearFusion(0, 1, 0, embedder="someone else"))
    with pytest.raises(ValueError, match="another embedder"):
        HybridMatcher(catalogue, fusion=attributes_only)
