"""Matchers that add LLM stages on top of hybrid retrieval.

    b4_llm_extract: rule parse + LLM extraction (merged) -> hybrid retrieval
    b5_llm_judge:   b4 -> LLM judge over the top 10 (choose one, or NONE)

Both degrade gracefully: if the LLM fails, refuses, is unreachable or the budget is spent,
they return the rules-only ranking and count the fallback, so a run never dies halfway.
"""

import anthropic
import pandas as pd

from resolver.eval.types import Ranked
from resolver.llm.budget import BudgetExceededError
from resolver.llm.client import LLMClient, LLMError, StructuredLLM
from resolver.llm.extract import DoorExtraction, extract, merge
from resolver.llm.judge import NONE, judge
from resolver.llm.judge import PROMPT_VERSION as JUDGE_VERSION
from resolver.normalise.parse import parse_line
from resolver.retrieve.embeddings import Embedder
from resolver.retrieve.fusion import LinearFusion
from resolver.retrieve.hybrid import HybridMatcher

LLM_FAILURES = (LLMError, BudgetExceededError, anthropic.APIError)

# Judge confidence -> score on a 0-1 scale (thresholds are fitted on dev in phase 5).
CONFIDENCE_SCORE = {"high": 0.95, "medium": 0.7, "low": 0.4}
NONE_SCORE = 0.05


class LLMExtractMatcher:
    name = "b4_llm_extract"

    def __init__(
        self,
        catalogue: pd.DataFrame,
        llm: LLMClient | None = None,
        embedder: Embedder | None = None,
        fusion: LinearFusion | None = None,
    ) -> None:
        self.hybrid = HybridMatcher(catalogue, embedder, fusion)
        self.llm = llm or LLMClient()
        self.vocabulary = tuple(sorted(catalogue["range_name"].dropna().unique()))
        self.fallbacks = 0
        self.last_error: str | None = None
        self._altered: dict[str, bool] = {}
        self._extraction: dict[str, DoorExtraction | None] = {}

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        parsed = parse_line(text)
        extraction: DoorExtraction | None = None
        try:
            extraction = extract(self.llm, text, self.vocabulary)
            parsed = merge(parsed, extraction)
        except LLM_FAILURES as e:
            self.fallbacks += 1
            self.last_error = f"{type(e).__name__}: {e}"
        self._altered[text] = parsed.sizes.altered
        self._extraction[text] = extraction
        return self.hybrid.rank_parsed(parsed, k)

    def predict_extraction(self, text: str) -> DoorExtraction | None:
        """The LLM extraction from the last rank() of this text; None if it fell back."""
        if text not in self._extraction:
            self.rank(text, k=1)
        return self._extraction[text]

    def predict_altered(self, text: str) -> bool:
        """Altered flag from the merged (rules + LLM) parse of the last rank() of this text."""
        if text not in self._altered:
            self.rank(text, k=1)
        return self._altered[text]

    def forget(self, text: str) -> None:
        """Drop what rank() remembered about this text (a long-running service would
        otherwise keep every line it has seen)."""
        self._altered.pop(text, None)
        self._extraction.pop(text, None)


class LLMJudgeMatcher:
    name = "b5_llm_judge"

    def __init__(
        self,
        catalogue: pd.DataFrame,
        llm: LLMClient | None = None,
        top_n: int = 10,
        prompt_version: str = JUDGE_VERSION,
        judge_llm: StructuredLLM | None = None,
        cache_tag: str = "",
        name: str | None = None,
    ) -> None:
        """judge_llm: a different model for the judge only (e.g. a local one); extraction
        stays on `llm`. cache_tag: ask the judge again instead of replaying its cached
        answers (run-to-run variance)."""
        if prompt_version != JUDGE_VERSION:
            self.name = f"b5_llm_{prompt_version}"  # a frozen earlier prompt, for comparison
        if name:
            self.name = name
        self.prompt_version = prompt_version
        self.llm = llm or LLMClient()
        self.judge_llm: StructuredLLM = judge_llm or self.llm
        self.cache_tag = cache_tag
        self.base = LLMExtractMatcher(catalogue, self.llm)
        self.catalogue = catalogue.set_index("code", drop=False)
        self.top_n = top_n
        self.fallbacks = 0
        self.last_error: str | None = None
        self._retrieval: dict[str, float] = {}

    def predict_altered(self, text: str) -> bool:
        return self.base.predict_altered(text)

    def retrieval_score(self, text: str) -> float:
        """Hybrid retrieval score of the best candidate before the judge re-scores it: the
        decision policy's REVIEW signal when the judge says NONE (0 if nothing retrieved)."""
        if text not in self._retrieval:
            self.rank(text)
        return self._retrieval[text]

    def forget(self, text: str) -> None:
        self._retrieval.pop(text, None)
        self.base.forget(text)

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        ranked = self.base.rank(text, k)
        self._retrieval[text] = ranked[0].score if ranked else 0.0
        if not ranked:
            return ranked
        shortlist = ranked[: self.top_n]
        try:
            decision = judge(
                self.judge_llm,
                text,
                self.catalogue.loc[[r.code for r in shortlist]],
                self.prompt_version,
                ranges=self.base.vocabulary,
                cache_tag=self.cache_tag,
            )
        except LLM_FAILURES as e:
            self.fallbacks += 1
            self.last_error = f"{type(e).__name__}: {e}"
            return ranked
        # Re-score so thresholds act on the judge's confidence; keep the rest as a tail
        # (still useful for REVIEW suggestions and top-k metrics).
        n = len(ranked)
        tail = [Ranked(code=r.code, score=0.01 * (1 - i / n)) for i, r in enumerate(ranked)]
        if decision.choice == NONE:
            return [Ranked(code=r.code, score=min(r.score, NONE_SCORE)) for r in tail]
        chosen = Ranked(code=decision.choice, score=CONFIDENCE_SCORE[decision.confidence])
        return [chosen, *[r for r in tail if r.code != decision.choice][: k - 1]]
