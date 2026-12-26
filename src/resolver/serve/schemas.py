"""Request and response bodies of the HTTP service."""

from typing import Literal

from pydantic import BaseModel, Field

from resolver.decide.policy import Decision

MAX_LINES = 100  # per /v1/resolve request; a line can take a few seconds (two LLM calls)
MAX_TEXT = 1000  # characters per invoice line

Confidence = Literal["high", "medium", "low", "NONE"]


class Versions(BaseModel):
    """Everything that decides an answer, so any response can be traced to its setup."""

    package: str
    catalogue_version: str
    catalogue_sha256: str
    model: str
    extract_prompt: str
    judge_prompt: str
    policy: str = "policy_v1"  # records written before this field existed are v1
    tau_assign: float
    tau_review: float


class Line(BaseModel):
    id: str | None = Field(default=None, max_length=200, description="Echoed back unchanged.")
    text: str = Field(min_length=1, max_length=MAX_TEXT, description="The invoice line.")


class ResolveRequest(BaseModel):
    lines: list[Line] = Field(min_length=1, max_length=MAX_LINES)


class Candidate(BaseModel):
    code: str
    score: float
    title: str


class LineResult(BaseModel):
    id: str | None
    decision: Decision
    code: str | None = Field(description="The assigned code; set only for ASSIGN.")
    title: str | None = Field(description="The assigned product's catalogue title.")
    candidates: list[Candidate] = Field(description="The top 3 for a reviewer; REVIEW only.")
    judge_confidence: Confidence | None = Field(
        description="The judge's answer; null if the judge didn't run (fallback, or nothing "
        "retrieved)."
    )
    altered: bool
    fallback: bool = Field(description="An LLM stage failed, so part of the answer is rules-only.")
    missing_range: bool = Field(
        default=False,
        description="The judge picked a code (first candidate), but the line names a range the "
        "catalogue doesn't have: held back from ASSIGN to REVIEW.",
    )
    is_door: bool | None = Field(
        default=None,
        description="The LLM extraction's view: the line sells a door. Null on "
        "extraction fallback.",
    )
    external: bool | None = Field(
        default=None,
        description="The LLM extraction's view: an external door. Null on extraction fallback.",
    )


class ResolveResponse(BaseModel):
    versions: Versions
    results: list[LineResult]


class Feedback(BaseModel):
    """A reviewer's answer for a line: a catalogue code, or null for "no product fits"."""

    text: str = Field(min_length=1, max_length=MAX_TEXT)
    chosen_code: str | None
    line_id: str | None = Field(default=None, max_length=200)
    decision_shown: Decision | None = None
    code_shown: str | None = Field(
        default=None,
        max_length=100,
        description="The code shown for an ASSIGN line. Without it, a confirmed code and a "
        "changed one look the same.",
    )
    reviewer: str | None = Field(default=None, max_length=100)


class FeedbackAck(BaseModel):
    stored: bool


class Health(BaseModel):
    status: Literal["ok"]
    versions: Versions
    llm_run_spend_usd: float
    llm_run_cap_usd: float
