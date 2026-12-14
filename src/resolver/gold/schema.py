"""Gold-set records: the items to label and the labels themselves.

Both live in eval/gold/ as JSON Lines and are gitignored (they contain invoice text).
"""

import json
from collections.abc import Iterable, Iterator
from datetime import UTC, date, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

GOLD_DIR = Path(__file__).resolve().parents[3] / "eval" / "gold"
ITEMS_PATH = GOLD_DIR / "items.jsonl"
LABELS_PATH = GOLD_DIR / "labels.jsonl"


class Split(StrEnum):
    DEV = "dev"  # older invoices: tune prompts, thresholds, few-shot examples here
    TEST = "test"  # newest invoices: touched once, at the end


class Candidate(BaseModel):
    code: str
    source: str  # "v1" (size-blocked fuzzy matcher) or "search" (fuzzy over all titles)
    score: float


class GoldItem(BaseModel):
    id: str  # stable hash of (invoice id, description); no raw invoice id stored
    split: Split
    description: str
    invoice_date: date
    quantity: float | None = None
    line_amount: float | None = None
    occurrences: int = Field(1, description="Lines in this split with the same normalised text")
    v1_category: str  # the v1 router's label ("Internal Door" or "Other")
    v1_bucket: str  # stratum: no_size_match / lt60 / 60_90 / ge90
    seen_in_dev: bool = False  # test only: identical text also appears in dev
    candidates: list[Candidate] = []


# Labelling policy v2 took effect here: labels written earlier may predate the altered flag
# and the external / missing-size rules, so they're candidates for the re-check queue.
POLICY_V2_DATE = datetime(2026, 12, 13, tzinfo=UTC)
# Policy v3 (pairs / bi-folds: set code if the supplier sells one, else the single door).
POLICY_V3_DATE = datetime(2026, 12, 13, 17, 41, tzinfo=UTC)
# Label audit v1 (resolver.gold.recheck.audit_reasons): rule-based checks for the label-error
# types found on dev. Labels saved after this date have been looked at, so they're not flagged.
AUDIT_V1_DATE = datetime(2026, 12, 14, tzinfo=UTC)


class NoMatchReason(StrEnum):
    # Made to measure with no identifiable stock door. (An identified door that was cut
    # down is NOT this: it gets the base code + altered=True.)
    BESPOKE_SIZE = "bespoke_size"
    # Real product the supplier sells (incl. a size the range comes in) but catalogue v1 lacks.
    NOT_IN_CATALOGUE = "not_in_catalogue"
    TOO_VAGUE = "too_vague"  # can't tell which product even as a human; typo'd sizes
    NOT_A_DOOR = "not_a_door"  # frame, lining, service, and external doors (out of scope)


class Confidence(StrEnum):
    SURE = "sure"
    UNSURE = "unsure"


class GoldLabel(BaseModel):
    id: str
    codes: list[str] = []  # empty => NO_MATCH; >1 => line covers several products
    # Other codes that fit the text equally well (e.g. range sold by two suppliers).
    # The ideal system sends such lines to REVIEW rather than auto-assigning.
    alternatives: list[str] = []
    no_match_reason: NoMatchReason | None = None
    # The stock door in `codes` was cut down / re-sized / re-lipped (policy v2).
    altered: bool = False
    confidence: Confidence = Confidence.SURE
    notes: str = ""
    catalogue_sha256: str
    labelled_at: datetime

    @property
    def is_match(self) -> bool:
        return bool(self.codes)


def read_jsonl[M: BaseModel](path: Path, model: type[M]) -> Iterator[M]:
    if not path.exists():
        return
    with path.open(encoding="utf-8") as f:
        for line in f:
            if line.strip():
                yield model.model_validate_json(line)


def write_jsonl(path: Path, records: Iterable[BaseModel]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for record in records:
            f.write(record.model_dump_json() + "\n")


def append_jsonl(path: Path, record: BaseModel) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(record.model_dump_json() + "\n")


def latest_labels(path: Path = LABELS_PATH) -> dict[str, GoldLabel]:
    """labels.jsonl is append-only; the last label written for an id wins."""
    return {label.id: label for label in read_jsonl(path, GoldLabel)}


def dump_json(obj: object) -> str:
    return json.dumps(obj, indent=2, default=str)
