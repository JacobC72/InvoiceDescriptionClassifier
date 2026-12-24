"""Training-pair tests: synthetic lines, the real catalogue, no torch."""

import json
import random
from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from resolver.analytics.backfill import connect
from resolver.catalogue.build import CATALOGUE_PATH, load_catalogue
from resolver.learn.pairs import (
    Example,
    build,
    combine,
    load_feedback,
    load_weak,
    range_key,
    same_range,
)
from resolver.learn.train import batches, rows
from resolver.normalise.parse import parse_line
from resolver.retrieve.hybrid import query_text

CODE = "PFOMEX24"  # a 610 wide Mexicano
LINE = "oak mexicano prefinished door 1981 x 610"
UNRELATED = "zzz qqq unrelated gold wording"


@pytest.fixture(scope="module")
def catalogue() -> pd.DataFrame:
    if not CATALOGUE_PATH.exists():
        pytest.skip("catalogue not built")
    return load_catalogue()


def weak(text: str, code: str = CODE) -> Example:
    return Example(text, code, "weak")


def test_negatives_share_the_size_and_differ_in_range(catalogue: pd.DataFrame) -> None:
    sample = catalogue.sample(40, random_state=0)
    examples = [weak(f"{r['title']} line {i}", r["code"]) for i, r in sample.iterrows()]
    triples, counts = build(examples, [], [UNRELATED], catalogue)
    assert len(triples) > 20 and counts["negatives"] >= len(triples)
    by_code = catalogue.set_index("code")
    for t in triples:
        p = by_code.loc[t.code]
        assert 1 <= len(t.negatives) <= 3 and t.positive not in t.negatives
        for code in t.negative_codes:
            n = by_code.loc[code]
            assert (n["height_mm"], n["width_mm"]) == (p["height_mm"], p["width_mm"])
            assert not same_range(range_key(str(n["range_name"])), range_key(str(p["range_name"])))


def test_no_gold_line_or_copy_of_one_becomes_a_pair(catalogue: pd.DataFrame) -> None:
    kept = "internal door mexicano oak for the upstairs landing 1981 x 610"
    copies = [
        LINE.upper(),  # the gold line itself, once normalised
        LINE + " x",  # a near-copy
        LINE.replace("1981 x 610", "2040mm x 826mm x 40mm"),  # the same but for the size
    ]
    triples, counts = build([weak(t) for t in [*copies, kept]], [], [LINE], catalogue)
    assert counts["unique_texts"] == 4 and counts["after_gold_filter"] == 1
    assert [t.anchor for t in triples] == [query_text(parse_line(kept))]


def test_feedback_outranks_weak_labels() -> None:
    lines = [weak("a", "W1"), weak("b", "W2"), weak("c", "W3"), weak("d", "W4"), weak("D", "W5")]
    feedback = [
        Example("A", "OLD", "feedback"),
        Example("a", "NEW", "feedback"),  # the latest review of a text wins
        Example("b", None, "feedback"),  # none fits: the weak label goes too
    ]
    result = {e.text: (e.code, e.source) for e in combine(lines, feedback)}
    # "d" has two weak codes, so it is dropped.
    assert result == {"a": ("NEW", "feedback"), "c": ("W3", "weak")}


def test_range_cap_keeps_feedback_first(catalogue: pd.DataFrame) -> None:
    words = ["alpha", "bravo", "delta", "gamma", "kappa", "omega"]
    lines = [weak(f"mexicano {w}") for w in words]
    feedback = [Example("mexicano reviewed", CODE, "feedback")]
    triples, counts = build(lines, feedback, [UNRELATED], catalogue, range_cap=3)
    assert counts["after_range_cap"] == 3 == len(triples)
    assert counts["examples_feedback"] == 1 and counts["examples_weak"] == 2


def test_lines_differing_only_by_size_give_one_triple(catalogue: pd.DataFrame) -> None:
    lines = [weak("mexicano door 1981 x 610"), weak("mexicano door 1981mm x 610mm")]
    triples, counts = build(lines, [], [UNRELATED], catalogue)
    assert counts["after_range_cap"] == 2 and len(triples) == 1


def test_load_weak_takes_only_early_non_gold_assigned_lines(tmp_path: Path) -> None:
    path = tmp_path / "b.duckdb"
    con: duckdb.DuckDBPyConnection = connect(path)
    early, late = date(2023, 10, 31), date(2023, 11, 1)
    records = [
        ("keep", early, None, "ASSIGN", CODE, False),
        ("test period", late, None, "ASSIGN", CODE, False),
        ("test gold", early, "test", "ASSIGN", CODE, False),
        ("dev gold", early, "dev", "ASSIGN", CODE, False),
        ("review", early, None, "REVIEW", None, False),
        ("fallback", early, None, "ASSIGN", CODE, True),
    ]
    for i, r in enumerate(records):
        con.execute(
            "INSERT INTO lines (line_no, door_line, description, invoice_date, gold_split, "
            "decision, code, fallback) VALUES (?, true, ?, ?, ?, ?, ?, ?)",
            [i, *r],
        )
    con.close()
    assert load_weak(path) == [weak("keep")]


def test_load_feedback(tmp_path: Path) -> None:
    path = tmp_path / "feedback.jsonl"
    assert load_feedback(path) == []
    path.write_text(json.dumps({"text": "a", "chosen_code": None, "reviewer": None}) + "\n")
    assert load_feedback(path) == [Example("a", None, "feedback")]


def test_batches_never_repeat_a_text(catalogue: pd.DataFrame) -> None:
    sample = catalogue.sample(60, random_state=1)
    examples = [weak(f"{r['title']} line {i}", r["code"]) for i, r in sample.iterrows()]
    data = rows(build(examples, [], [UNRELATED], catalogue)[0])
    plan = batches(data, 8, random.Random(0))
    assert sum(map(len, plan)) >= 0.9 * len(data)
    for batch in plan:
        texts = [t for row in batch for t in row]
        assert 2 <= len(batch) <= 8 and len(texts) == len(set(texts))
