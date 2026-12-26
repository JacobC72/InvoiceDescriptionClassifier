"""The decision policy: ASSIGN a code, send the top 3 to REVIEW, or say NO_MATCH.

Two signals, because on dev they fail in different places (docs/calibration.md):
- the judge's answer (a pick at high / medium / low confidence, or NONE), which is
  almost never wrong when it picks, so it decides ASSIGN;
- the hybrid retrieval score of the best candidate, which is all there is to tell a
  line the judge refused but a person could code (the right product in the top 3)
  from a line with no product at all, so it decides REVIEW vs NO_MATCH on NONE.

    pick >= tau_assign                 -> ASSIGN
    any other pick                     -> REVIEW
    NONE, retrieval >= tau_review      -> REVIEW
    NONE, retrieval <  tau_review      -> NO_MATCH

The service then holds back an ASSIGN whose line names a range the catalogue doesn't have
(resolver.decide.missing_range).
"""

from dataclasses import dataclass
from enum import StrEnum

from resolver.llm.matchers import CONFIDENCE_SCORE

# v1: the thresholds below; what the test run and docs/calibration.md measured.
# v2: v1 plus the missing-range check, in the service (26 Dec 2026).
POLICY_VERSION = "policy_v2"

PICK_SCORE = min(CONFIDENCE_SCORE.values())  # a judge pick scores >= this; NONE below


class Decision(StrEnum):
    ASSIGN = "ASSIGN"
    REVIEW = "REVIEW"
    NO_MATCH = "NO_MATCH"


@dataclass(frozen=True)
class Policy:
    tau_assign: float  # on the judge score (CONFIDENCE_SCORE scale)
    tau_review: float  # on the hybrid retrieval score of the best candidate

    def decide(self, judge_score: float, retrieval_score: float) -> Decision:
        if judge_score >= self.tau_assign:
            return Decision.ASSIGN
        if judge_score >= PICK_SCORE or retrieval_score >= self.tau_review:
            return Decision.REVIEW
        return Decision.NO_MATCH


# Frozen on dev, 15 Dec 2026 (PLAN.md Decisions; evidence in docs/calibration.md).
# tau_assign: medium or high. tau_review: chosen by `resolver.eval.calibrate` on the default
# judge run (>= 80% of the NONE lines a reviewer could fix go to REVIEW), copied exactly.
DEFAULT_POLICY = Policy(tau_assign=CONFIDENCE_SCORE["medium"], tau_review=0.03279569892473118)
