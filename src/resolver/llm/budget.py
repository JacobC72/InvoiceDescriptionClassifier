"""Spend tracking and a hard budget cap.

Every paid call is appended to a ledger (JSON Lines) with its token usage and cost. Before a
call, the guard estimates its *worst case* cost (all input + max_tokens of output) and
refuses if that could push spend past either cap. Cache hits cost nothing and never touch
the ledger.
"""

import json
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

# USD per million tokens (Anthropic first-party API, prompts <= 100K tokens).
# (input, output, cache_read, cache_write); cache_write is the 5-minute rate. Checked against
# platform.claude.com/docs/en/about-claude/pricing on 13 Dec 2026.
PRICES_PER_MTOK: dict[str, tuple[float, float, float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": (2.00, 10.00, 0.20, 2.50),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
}


class BudgetExceededError(RuntimeError):
    pass


@dataclass(frozen=True)
class Usage:
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0


def cost_usd(model: str, usage: Usage) -> float:
    if model not in PRICES_PER_MTOK:
        raise ValueError(f"No price for {model}: add it to PRICES_PER_MTOK before using it")
    p_in, p_out, p_read, p_write = PRICES_PER_MTOK[model]
    return (
        usage.input_tokens * p_in
        + usage.output_tokens * p_out
        + usage.cache_read_tokens * p_read
        + usage.cache_write_tokens * p_write
    ) / 1_000_000


class BudgetGuard:
    # Shared by every guard in the process: parallel workers use one ledger file, and a read
    # during another worker's append could see half a line.
    _ledger_lock = threading.Lock()

    def __init__(self, ledger_path: Path, total_cap_usd: float, run_cap_usd: float) -> None:
        self.ledger_path = ledger_path
        self.total_cap = total_cap_usd
        self.run_cap = run_cap_usd
        self.run_spend = 0.0

    def total_spend(self) -> float:
        if not self.ledger_path.exists():
            return 0.0
        with self._ledger_lock, self.ledger_path.open(encoding="utf-8") as f:
            return float(sum(json.loads(line)["cost_usd"] for line in f if line.strip()))

    def check(self, model: str, est_input_tokens: int, max_output_tokens: int) -> None:
        worst = cost_usd(model, Usage(est_input_tokens, max_output_tokens))
        total = self.total_spend()
        if total + worst > self.total_cap:
            raise BudgetExceededError(
                f"Total LLM spend ${total:.4f} + worst case ${worst:.4f} would exceed the "
                f"${self.total_cap:.2f} project cap (RESOLVER_LLM_BUDGET_TOTAL_USD)."
            )
        if self.run_spend + worst > self.run_cap:
            raise BudgetExceededError(
                f"This run has spent ${self.run_spend:.4f}; worst case ${worst:.4f} would "
                f"exceed the ${self.run_cap:.2f} per-run cap (RESOLVER_LLM_BUDGET_PER_RUN_USD)."
            )

    def record(self, model: str, usage: Usage, purpose: str, request_id: str | None) -> float:
        cost = cost_usd(model, usage)
        self.run_spend += cost
        self.ledger_path.parent.mkdir(parents=True, exist_ok=True)
        with self._ledger_lock, self.ledger_path.open("a", encoding="utf-8") as f:
            f.write(
                json.dumps(
                    {
                        "at": datetime.now(UTC).isoformat(),
                        "model": model,
                        "purpose": purpose,
                        "request_id": request_id,
                        "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens,
                        "cache_read_tokens": usage.cache_read_tokens,
                        "cache_write_tokens": usage.cache_write_tokens,
                        "cost_usd": cost,
                    }
                )
                + "\n"
            )
        return cost
