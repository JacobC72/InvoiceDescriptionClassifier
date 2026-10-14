"""Show LLM spend so far against the budget caps.

uv run python -m resolver.llm.spend
"""

import json
from collections import defaultdict

from resolver.llm.config import LLMSettings


def main() -> None:
    settings = LLMSettings()
    ledger = settings.cache_dir / "spend.jsonl"
    rows = []
    if ledger.exists():
        rows = [
            json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line
        ]
    by_key: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0, 0.0, 0, 0])
    for r in rows:
        agg = by_key[(r["model"], r["purpose"])]
        agg[0] += 1
        agg[1] += r["cost_usd"]
        agg[2] += r["input_tokens"]
        agg[3] += r["output_tokens"]
    total = sum(r["cost_usd"] for r in rows)
    print(f"{'model':20} {'purpose':10} {'calls':>6} {'in tok':>9} {'out tok':>8} {'USD':>9}")
    for (model, purpose), (calls, cost, tin, tout) in sorted(by_key.items()):
        print(f"{model:20} {purpose:10} {int(calls):6d} {int(tin):9d} {int(tout):8d} {cost:9.4f}")
    print(
        f"\nTotal ${total:.4f} of ${settings.budget_total_usd:.2f} cap "
        f"(${settings.budget_total_usd - total:.4f} left). Per-run cap "
        f"${settings.budget_per_run_usd:.2f}."
    )


if __name__ == "__main__":
    main()
