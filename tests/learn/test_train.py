"""Training-run tests: the split, the held-out score, resume checks. Synthetic text, no torch."""

import json
from pathlib import Path

import numpy as np
import pytest

from resolver.learn.pairs import Triple, wording
from resolver.learn.train import (
    best_checkpoint,
    config_for,
    held_out_scores,
    load_history,
    split,
)


def triple(anchor: str, positive: str = "right") -> Triple:
    return Triple(
        anchor=anchor,
        positive=positive,
        negatives=["wrong"],
        code="C",
        negative_codes=["N"],
        range_name="R",
        source="weak",
    )


def test_split_never_puts_a_wording_on_both_sides() -> None:
    triples = [triple(f"door {i}{unit}") for i in "abcdefghijklmnopqrst" for unit in ("", " mm")]
    train, held = split(triples)
    assert len(train) + len(held) == 40 and 6 <= len(held) <= 7
    assert not {wording(t.anchor) for t in train} & {wording(t.anchor) for t in held}
    assert split(triples) == (train, held)


def test_held_out_scores_rank_the_right_product_among_its_size() -> None:
    vectors = {
        "line one": [1.0, 0.0],
        "line two": [0.0, 1.0],
        "right": [1.0, 0.0],
        "other": [0.0, 1.0],
    }
    held = [triple("line one"), triple("line two")]
    pools = [["other", "right"], ["other", "right"]]
    scores = held_out_scores(held, pools, lambda ts: np.array([vectors[t] for t in ts]))
    assert scores == {"mrr": 0.75, "top1": 0.5}  # ranks 1 and 2


def test_a_model_that_scores_everything_equally_gets_no_credit() -> None:
    held = [triple("line")]
    scores = held_out_scores(held, [["a", "b", "right"]], lambda ts: np.ones((len(ts), 2)))
    assert scores["top1"] == 0 and scores["mrr"] == pytest.approx(1 / 3)


def test_best_checkpoint_skips_untuned_and_prefers_fewer_epochs() -> None:
    histories = {
        "a": [{"epoch": 0, "mrr": 0.9}, {"epoch": 1, "mrr": 0.5}, {"epoch": 2, "mrr": 0.7}],
        "b": [{"epoch": 0, "mrr": 0.9}, {"epoch": 1, "mrr": 0.7}, {"epoch": 2, "mrr": 0.6}],
    }
    assert best_checkpoint(histories) == ("b", 1)


def test_resume_refuses_a_run_with_other_settings(tmp_path: Path) -> None:
    config = config_for([("a", "b", "c")], 16, 2e-5, 0)
    assert load_history(tmp_path, config) == []
    epochs = [{"epoch": 0, "mrr": 0.1}]
    (tmp_path / "history.json").write_text(json.dumps({"config": config, "epochs": epochs}))
    assert load_history(tmp_path, config) == epochs
    with pytest.raises(SystemExit):
        load_history(tmp_path, config_for([("a", "b", "other")], 16, 2e-5, 0))
