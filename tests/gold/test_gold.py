from datetime import UTC, datetime
from pathlib import Path

import pytest

from resolver.gold.sample import allocate, bucket, item_id
from resolver.gold.schema import GoldLabel, NoMatchReason, append_jsonl, latest_labels


def test_allocate_respects_floor_total_and_availability() -> None:
    counts = {"no_size_match": 128, "lt60": 337, "60_90": 540, "ge90": 525}
    alloc = allocate(counts, n=250, floor=30)
    assert sum(alloc.values()) == 250
    assert all(alloc[k] >= 30 for k in counts)
    assert all(alloc[k] <= counts[k] for k in counts)


def test_allocate_takes_everything_from_tiny_strata() -> None:
    alloc = allocate({"a": 5, "b": 1000}, n=100, floor=30)
    assert alloc == {"a": 5, "b": 95}


@pytest.mark.parametrize(
    ("score", "expected"),
    [(None, "no_size_match"), (12.0, "lt60"), (75.0, "60_90"), (95.0, "ge90")],
)
def test_bucket(score: float | None, expected: str) -> None:
    assert bucket(score) == expected


def test_item_id_is_stable_and_opaque() -> None:
    first = item_id("80362f86-70c3", "ely oak 686 x 1981")
    assert first == item_id("80362f86-70c3", "ely oak 686 x 1981")
    assert "80362f86" not in first
    assert len(first) == 12


def test_latest_label_wins(tmp_path: Path) -> None:
    path = tmp_path / "labels.jsonl"
    now = datetime.now(UTC)
    append_jsonl(path, GoldLabel(id="a", codes=["OLD"], catalogue_sha256="x", labelled_at=now))
    append_jsonl(
        path,
        GoldLabel(
            id="b",
            no_match_reason=NoMatchReason.TOO_VAGUE,
            catalogue_sha256="x",
            labelled_at=now,
        ),
    )
    append_jsonl(path, GoldLabel(id="a", codes=["NEW"], catalogue_sha256="x", labelled_at=now))
    labels = latest_labels(path)
    assert labels["a"].codes == ["NEW"]
    assert not labels["b"].is_match
