"""The interface every matching system implements, so the harness can score any of them."""

from typing import Protocol

from pydantic import BaseModel


class Ranked(BaseModel):
    code: str
    score: float  # higher = more confident; scale is system-specific


class Matcher(Protocol):
    name: str

    def rank(self, text: str, k: int = 20) -> list[Ranked]:
        """Best-first candidates for one invoice line. Empty list = 'no candidate'."""
        ...


# Optional on a matcher: `predict_altered(text) -> bool`, the policy-v2 altered flag.
# Matchers without it are scored with the rule-based flag (resolver.eval.run.rules_altered).
