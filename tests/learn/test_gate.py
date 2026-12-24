"""Promotion-gate tests: made-up ranks, no torch, no gold data."""

from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from resolver.eval.types import Ranked
from resolver.learn.gate import (
    NO_HIT,
    Ranks,
    add_to_record,
    changes,
    check_incumbent,
    check_slot,
    decide,
    load_record,
    rank_of,
    sign_test,
)
from resolver.retrieve.embeddings import weights_hash

B4 = [1] * 10


def test_sign_test_matches_the_examples_in_the_design() -> None:
    assert sign_test(5, 0) == pytest.approx(1 / 32)
    assert sign_test(7, 1) == pytest.approx(9 / 256)
    assert sign_test(4, 0) > 0.05 and sign_test(6, 1) > 0.05
    assert sign_test(0, 0) == 1 and sign_test(0, 5) == 1


def test_changes_counts_lines_entering_and_leaving_the_top_k() -> None:
    assert changes([1, 2, 6, NO_HIT], [2, 1, 5, NO_HIT], 1) == (1, 1)
    assert changes([1, 2, 6, NO_HIT], [2, 1, 5, NO_HIT], 5) == (1, 0)


def test_promotes_only_a_significant_gain() -> None:
    old = Ranks(rules=[2] * 5 + [1] * 5, b4=B4)
    assert decide(old, Ranks(rules=[1] * 10, b4=B4)).promote
    four = decide(old, Ranks(rules=[2] + [1] * 9, b4=B4))
    assert not four.promote and [r[:4] for r in four.reasons] == ["FAIL", "pass", "pass"]
    assert not decide(old, old).promote


def test_rejects_a_gain_that_starves_the_judge() -> None:
    old = Ranks(rules=[2] * 5 + [1] * 5, b4=[1] * 8 + [8, 8])
    better = [1] * 10

    def reasons(b4: list[int]) -> list[str]:
        return [r[:4] for r in decide(old, Ranks(better, b4)).reasons]

    assert reasons([1] * 8 + [8, 11]) == ["pass", "pass", "pass"]  # one top-10 line may go
    assert reasons([1] * 8 + [11, 11]) == ["pass", "FAIL", "pass"]
    assert reasons([1] * 7 + [6, 8, 8]) == ["pass", "pass", "FAIL"]


def test_rank_of_accepts_an_alternative() -> None:
    ranked = [Ranked(code=c, score=1.0) for c in "ABC"]
    label = SimpleNamespace(codes=["C"], alternatives=["B"])
    assert rank_of(ranked, label) == 2  # type: ignore[arg-type]
    assert rank_of(ranked[:1], label) == NO_HIT  # type: ignore[arg-type]


def test_a_changed_incumbent_stops_the_gate() -> None:
    good = Ranks(rules=[1] * 83 + [2] * 13, b4=[1] * 91 + [6] * 3 + [NO_HIT] * 2)
    check_incumbent(good)
    with pytest.raises(SystemExit):
        check_incumbent(Ranks(rules=[1] * 96, b4=good.b4))


def test_the_record_allows_four_configurations(tmp_path: Path) -> None:
    path = tmp_path / "gate.json"
    verdict = decide(Ranks(B4, B4), Ranks(B4, B4))
    for i in range(4):
        check_slot(load_record(path), f"m{i}")
        add_to_record(path, f"model {i}", f"m{i}", verdict)
    add_to_record(path, "again", "m0", verdict)  # the same model again takes no new slot
    record = load_record(path)
    assert len(record) == 4
    check_slot(record, "m0")
    with pytest.raises(SystemExit):
        check_slot(record, "m4")


def test_weights_hash_follows_the_weights() -> None:
    def state(x: float) -> dict[str, SimpleNamespace]:
        return {"w": SimpleNamespace(numpy=lambda: np.array([x]))}

    assert weights_hash(state(1.0)) == weights_hash(state(1.0)) != weights_hash(state(2.0))
