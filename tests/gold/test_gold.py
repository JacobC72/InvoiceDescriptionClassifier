from datetime import UTC, datetime
from pathlib import Path

import pytest

from resolver.gold.recheck import recheck_reasons
from resolver.gold.sample import allocate, bucket, item_id
from resolver.gold.schema import (
    POLICY_V2_DATE,
    POLICY_V3_DATE,
    GoldItem,
    GoldLabel,
    NoMatchReason,
    Split,
    append_jsonl,
    latest_labels,
)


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


def test_old_label_records_default_to_not_altered() -> None:
    old = {"id": "a", "codes": ["X"], "catalogue_sha256": "s", "labelled_at": "2026-10-14T00:00Z"}
    assert GoldLabel.model_validate(old).altered is False


def _item(text: str) -> GoldItem:
    return GoldItem(
        id="i",
        split=Split.DEV,
        description=text,
        invoice_date=datetime(2023, 1, 1).date(),
        occurrences=1,
        v1_category="Internal Door",
        v1_bucket="ge90",
    )


def _label(when: datetime, **kw: object) -> GoldLabel:
    return GoldLabel.model_validate({"id": "i", "catalogue_sha256": "s", "labelled_at": when, **kw})


BEFORE = datetime(2026, 11, 27, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "label_kw", "queued"),
    [
        ("ely oak 686 x 1981 cut down to 686 x 1850", {"codes": ["X"]}, True),
        ("ely oak 686 x 1981 cut down to 686 x 1850", {"codes": ["X"], "altered": True}, False),
        ("hardwood back door 838 x 1981", {"no_match_reason": "not_in_catalogue"}, True),
        ("hardwood back door 838 x 1981", {"no_match_reason": "not_a_door"}, False),
        ("made to measure door 700 x 1500", {"no_match_reason": "bespoke_size"}, True),
        ("unknown range 726 x 1981", {"no_match_reason": "not_in_catalogue"}, True),
        ("ely oak 686 x 1981", {"codes": ["X"]}, False),
        ("internal door 762 x 1981", {"no_match_reason": "too_vague"}, False),
    ],
)
def test_recheck_queue(text: str, label_kw: dict[str, object], queued: bool) -> None:
    assert bool(recheck_reasons(_item(text), _label(BEFORE, **label_kw))) is queued


def test_recheck_queue_clears_once_relabelled_under_v2() -> None:
    item = _item("ely oak 686 x 1981 cut down to 686 x 1850")
    assert not recheck_reasons(item, _label(POLICY_V2_DATE, codes=["X"]))


def test_recheck_queue_v3_pairs() -> None:
    item = _item("oak pair 686 x 1981")
    after_v2 = datetime(2026, 12, 13, 17, 0, tzinfo=UTC)  # re-labelled under v2 only
    assert recheck_reasons(item, _label(after_v2, codes=["X"]))
    assert not recheck_reasons(item, _label(POLICY_V3_DATE, codes=["X"]))
