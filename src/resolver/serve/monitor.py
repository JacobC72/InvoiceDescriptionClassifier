"""Monitoring: one structured record per line the service resolves, and metrics over them.

Records go to data/monitoring/resolutions.jsonl (gitignored). A record never holds anything a
caller typed: no invoice text, no line id (the caller sets it), no product codes (one may
have been typed in the line) and no error messages. `resolution_id` is random.

Metrics are recomputed from the record and feedback files on every request, so they survive
restarts. A rate with nothing behind it is null, never 0: "0% overridden" would read as "no
mistakes" when nobody has checked.
"""

import json
import logging
import math
import statistics
import threading
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, Field, ValidationError

from resolver.decide.policy import Decision
from resolver.llm.config import ROOT
from resolver.serve.schemas import Confidence, LineResult, Versions

MONITOR_PATH = ROOT / "data" / "monitoring" / "resolutions.jsonl"
DID_NOT_RUN = "did not run"
CONFIDENCE_LEVELS = ("high", "medium", "low", "NONE", DID_NOT_RUN)

log = logging.getLogger(__name__)


class Trace(BaseModel):
    """What resolving one line took. The two costs differ when the disk cache answers."""

    retrieval_score: float
    latency_s: float = Field(description="Processing time, without waiting for other lines.")
    llm_calls: int
    llm_cache_hits: int
    spend_usd: float = Field(description="Money actually paid for this line.")
    pipeline_cost_usd: float = Field(description="What its answers cost without the cache.")


class ResolutionRecord(Trace):
    at: AwareDatetime
    resolution_id: str
    decision: Decision
    judge_confidence: Confidence | None
    altered: bool
    fallback: bool
    is_door: bool | None
    external: bool | None
    versions: Versions


def make_record(result: LineResult, trace: Trace, versions: Versions) -> ResolutionRecord:
    """Fields are named one by one, so a new LineResult field can't leak in unnoticed."""
    return ResolutionRecord(
        at=datetime.now(UTC),
        resolution_id=uuid4().hex,
        decision=result.decision,
        judge_confidence=result.judge_confidence,
        altered=result.altered,
        fallback=result.fallback,
        is_door=result.is_door,
        external=result.external,
        versions=versions,
        **trace.model_dump(),
    )


class Recorder:
    def __init__(self, path: Path = MONITOR_PATH) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, record: ResolutionRecord) -> None:
        """Append a record. A failure is logged and swallowed: monitoring must not cost the
        caller an answer (which may already have been paid for)."""
        try:
            with self._lock:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(record.model_dump_json() + "\n")
        except OSError as e:
            log.warning("monitoring record not written: %s", type(e).__name__)


# ---------- metrics ----------


class AssignFeedback(BaseModel):
    reviewed: int = Field(description="Reviewed ASSIGN lines whose shown code is known.")
    confirmed: int
    changed_code: int
    none_fits: int
    unknown: int = Field(description="Feedback without code_shown: can't be judged.")
    override_rate: float | None = Field(description="(changed_code + none_fits) / reviewed.")


class OtherFeedback(BaseModel):
    reviewed: int
    code_chosen: int
    none_fits: int


class FeedbackMetrics(BaseModel):
    total: int
    assign: AssignFeedback
    review: OtherFeedback
    no_match: OtherFeedback


class Metrics(BaseModel):
    days: int | None = Field(description="Window length; null = all time.")
    lines: int
    decisions: dict[str, int]
    judge_confidence: dict[str, int]
    fallbacks: int
    fallback_rate: float | None
    llm_calls: int
    llm_cache_hits: int
    spend_usd: float
    pipeline_cost_usd: float
    pipeline_cost_per_1k_usd: float | None
    latency_median_s: float | None
    latency_p95_s: float | None
    feedback: FeedbackMetrics
    unreadable: int = Field(description="Lines skipped in the two files (e.g. cut-off writes).")


class _FeedbackRow(BaseModel):
    """The parts of a feedback record that metrics use; the invoice text isn't one."""

    at: AwareDatetime
    chosen_code: str | None
    decision_shown: Decision | None = None
    code_shown: str | None = None


def _rows(path: Path) -> Iterator[Any]:
    """Parsed JSON per line; None for a line that isn't JSON."""
    if not path.exists():
        return
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.strip():
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    yield None


def _load[T: BaseModel](path: Path, model: type[T]) -> tuple[list[T], int]:
    good: list[T] = []
    bad = 0
    for row in _rows(path):
        try:
            good.append(model.model_validate(row))
        except ValidationError:
            bad += 1
    return good, bad


def _rate(part: int, whole: int) -> float | None:
    return part / whole if whole else None


def _feedback_metrics(rows: list[_FeedbackRow]) -> FeedbackMetrics:
    def shown(decision: Decision) -> list[_FeedbackRow]:
        return [r for r in rows if r.decision_shown == decision]

    def other(decision: Decision) -> OtherFeedback:
        group = shown(decision)
        none_fits = sum(r.chosen_code is None for r in group)
        return OtherFeedback(
            reviewed=len(group), code_chosen=len(group) - none_fits, none_fits=none_fits
        )

    assigned = shown(Decision.ASSIGN)
    known = [r for r in assigned if r.code_shown is not None]
    confirmed = sum(r.chosen_code == r.code_shown for r in known)
    none_fits = sum(r.chosen_code is None for r in known)
    return FeedbackMetrics(
        total=len(rows),
        assign=AssignFeedback(
            reviewed=len(known),
            confirmed=confirmed,
            changed_code=len(known) - confirmed - none_fits,
            none_fits=none_fits,
            unknown=len(assigned) - len(known),
            override_rate=_rate(len(known) - confirmed, len(known)),
        ),
        review=other(Decision.REVIEW),
        no_match=other(Decision.NO_MATCH),
    )


def compute_metrics(
    records_path: Path,
    feedback_path: Path,
    days: int | None = None,
    now: datetime | None = None,
) -> Metrics:
    records, bad_records = _load(records_path, ResolutionRecord)
    feedback, bad_feedback = _load(feedback_path, _FeedbackRow)
    if days is not None:
        since = (now or datetime.now(UTC)) - timedelta(days=days)
        records = [r for r in records if r.at >= since]
        feedback = [r for r in feedback if r.at >= since]

    n = len(records)
    decisions = Counter(r.decision for r in records)
    confidence = Counter(r.judge_confidence or DID_NOT_RUN for r in records)
    fallbacks = sum(r.fallback for r in records)
    cost = sum(r.pipeline_cost_usd for r in records)
    latency = sorted(r.latency_s for r in records)
    return Metrics(
        days=days,
        lines=n,
        decisions={d.value: decisions[d] for d in Decision},
        judge_confidence={level: confidence[level] for level in CONFIDENCE_LEVELS},
        fallbacks=fallbacks,
        fallback_rate=_rate(fallbacks, n),
        llm_calls=sum(r.llm_calls for r in records),
        llm_cache_hits=sum(r.llm_cache_hits for r in records),
        spend_usd=sum(r.spend_usd for r in records),
        pipeline_cost_usd=cost,
        pipeline_cost_per_1k_usd=1000 * cost / n if n else None,
        latency_median_s=statistics.median(latency) if n else None,
        latency_p95_s=latency[math.ceil(0.95 * n) - 1] if n else None,  # nearest rank
        feedback=_feedback_metrics(feedback),
        unreadable=bad_records + bad_feedback,
    )
