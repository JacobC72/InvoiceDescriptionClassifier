"""Run the demo's example invoices through the service and save its answers.

    uv run python scripts/record_demo.py

Reads demo/invoices.json and writes demo/answers.js, which the page replays. `expect` in the
input is every code a person would accept (empty: no catalogue code is right). It was written
before the answers were recorded, and it lets the page say where the service was wrong.
Answers are cached, so a re-run is free. Stops without writing if any answer is a fallback.
"""

import json
import sys
from pathlib import Path
from typing import Any

from resolver.decide.policy import Decision
from resolver.serve.schemas import LineResult
from resolver.serve.service import Resolver

DEMO = Path(__file__).resolve().parents[1] / "demo"
PREFIX = "const DEMO = "


def is_miss(result: LineResult, expect: list[str]) -> bool:
    """A wrong code, or a right code that the answer doesn't offer."""
    if result.decision == Decision.ASSIGN:
        return result.code not in expect
    offered = {c.code for c in result.candidates}
    return bool(expect) and not offered & set(expect)


def main() -> None:
    invoices: list[dict[str, Any]] = json.loads((DEMO / "invoices.json").read_text("utf-8"))
    resolver = Resolver()
    unknown = [
        c for i in invoices for x in i["lines"] for c in x["expect"] if not resolver.is_code(c)
    ]
    if unknown:
        sys.exit(f"not in the catalogue: {unknown}")
    for invoice in invoices:
        for line in invoice["lines"]:
            result = resolver.resolve(line["text"])
            if result.fallback:
                sys.exit(f"fallback answer (budget or API?), nothing written: {line['text']}")
            line["answer"] = result.model_dump(mode="json", exclude={"id", "fallback"})
            line["miss"] = is_miss(result, line["expect"])
            line["expect_titles"] = [resolver.titles[c] for c in line["expect"]]
            print(f"{result.decision:9} {'MISS' if line['miss'] else '    '} {line['text']}")
            print(f"{'':15}{result.code or [c.code for c in result.candidates]}")
    v = resolver.versions
    data = {
        "model": v.model,
        "catalogue": v.catalogue_version,
        "policy": v.policy,
        "invoices": invoices,
    }
    body = json.dumps(data, indent=1, ensure_ascii=False)
    (DEMO / "answers.js").write_text(f"{PREFIX}{body};\n", encoding="utf-8", newline="\n")
    print(f"spend ${resolver.run_spend_usd:.4f}")


if __name__ == "__main__":
    main()
