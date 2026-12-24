"""One invoice line in, one decision out: the frozen b5 pipeline under DEFAULT_POLICY.

The pipeline and policy are the ones phase 5 froze; nothing here re-scores or re-fits.
One addition: a line where the judge didn't run (an LLM failure, a spent budget, or
nothing retrieved) is never ASSIGNed. With no judge answer it is REVIEW or NO_MATCH on the
retrieval score alone, because the policy was calibrated on judge answers, and an exact
code hit scores 1.0 in retrieval.

Budget: one LLMClient for the life of the process, so the per-run cap
(RESOLVER_LLM_BUDGET_PER_RUN_USD) is per process. The project cap is read from the spend
ledger on every paid call, so it holds across restarts.
"""

import json
import threading
from pathlib import Path
from typing import cast

import pandas as pd

from resolver import __version__
from resolver.catalogue.build import CATALOGUE_VERSION, MANIFEST_PATH, load_catalogue
from resolver.decide.calibration import level_of
from resolver.decide.policy import DEFAULT_POLICY, Decision, Policy
from resolver.llm.client import LLMClient
from resolver.llm.extract import PROMPT_VERSION as EXTRACT_VERSION
from resolver.llm.matchers import LLMJudgeMatcher
from resolver.serve.schemas import Candidate, Confidence, LineResult, Versions

NO_JUDGE_SCORE = 0.0  # below every pick and below NONE: the policy can't ASSIGN it


def catalogue_sha256(manifest: Path = MANIFEST_PATH) -> str:
    with manifest.open(encoding="utf-8") as f:
        return str(json.load(f)["sha256"])


class Resolver:
    def __init__(
        self,
        catalogue: pd.DataFrame | None = None,
        llm: LLMClient | None = None,
        policy: Policy = DEFAULT_POLICY,
        catalogue_sha: str | None = None,
    ) -> None:
        catalogue = load_catalogue() if catalogue is None else catalogue
        self.matcher = LLMJudgeMatcher(catalogue, llm=llm)
        self.policy = policy
        self.titles: dict[str, str] = dict(
            zip(catalogue["code"].astype(str), catalogue["title"].astype(str), strict=True)
        )
        self.versions = Versions(
            package=__version__,
            catalogue_version=CATALOGUE_VERSION,
            catalogue_sha256=catalogue_sha or catalogue_sha256(),
            model=self.matcher.llm.model,
            extract_prompt=EXTRACT_VERSION,
            judge_prompt=self.matcher.prompt_version,
            tau_assign=policy.tau_assign,
            tau_review=policy.tau_review,
        )
        # The matcher keeps counters and per-text memos: one line at a time.
        self._lock = threading.Lock()

    def is_code(self, code: str) -> bool:
        return code in self.titles

    @property
    def run_spend_usd(self) -> float:
        return self.matcher.llm.budget.run_spend

    @property
    def run_cap_usd(self) -> float:
        return self.matcher.llm.budget.run_cap

    def resolve(self, text: str, line_id: str | None = None) -> LineResult:
        m = self.matcher
        with self._lock:
            judge_fails, extract_fails = m.fallbacks, m.base.fallbacks
            try:
                ranked = m.rank(text, k=20)
                retrieval = m.retrieval_score(text)
                altered = m.predict_altered(text)
                extraction = m.base.predict_extraction(text)
            finally:
                m.forget(text)
            judge_failed = m.fallbacks > judge_fails
            fallback = judge_failed or m.base.fallbacks > extract_fails

        judge_ran = bool(ranked) and not judge_failed
        judge_score = ranked[0].score if judge_ran else NO_JUDGE_SCORE
        decision = self.policy.decide(judge_score, retrieval)
        code = ranked[0].code if decision == Decision.ASSIGN else None
        return LineResult(
            id=line_id,
            decision=decision,
            code=code,
            title=self.titles.get(code) if code else None,
            candidates=[
                Candidate(code=r.code, score=r.score, title=self.titles.get(r.code, ""))
                for r in ranked[:3]
            ]
            if decision == Decision.REVIEW
            else [],
            judge_confidence=cast(Confidence, level_of(judge_score)) if judge_ran else None,
            altered=altered,
            fallback=fallback,
            is_door=extraction.is_door if extraction else None,
            external=extraction.external if extraction else None,
        )
