"""The portfolio demo (demo/) shows recorded service output, and nothing else."""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from resolver.catalogue.build import load_catalogue
from resolver.serve.schemas import LineResult

DEMO = Path(__file__).resolve().parents[1] / "demo"


@pytest.fixture(scope="module")
def recorded() -> dict[str, Any]:
    text = (DEMO / "answers.js").read_text("utf-8")
    data: dict[str, Any] = json.loads(text.removeprefix("const DEMO = ").rstrip().rstrip(";"))
    return data


def test_every_example_line_has_a_recorded_answer(recorded: dict[str, Any]) -> None:
    invoices = json.loads((DEMO / "invoices.json").read_text("utf-8"))
    added = {"answer", "miss", "expect_titles"}
    stripped = [
        {**i, "lines": [{k: v for k, v in x.items() if k not in added} for x in i["lines"]]}
        for i in recorded["invoices"]
    ]
    assert stripped == invoices, "invoices.json changed: run scripts/record_demo.py again"


def test_answers_are_service_answers_and_mistakes_are_marked(recorded: dict[str, Any]) -> None:
    catalogue = load_catalogue()
    titles = dict(zip(catalogue["code"], catalogue["title"], strict=True))
    seen = set()
    misses = 0
    for line in (x for i in recorded["invoices"] for x in i["lines"]):
        a = LineResult.model_validate({**line["answer"], "id": None, "fallback": False})
        seen.add(str(a.decision.value))
        misses += line["miss"]
        shown = {a.code: a.title} if a.code else {c.code: c.title for c in a.candidates}
        assert all(titles[code] == title for code, title in shown.items())
        right = bool(set(shown) & set(line["expect"])) or not (a.code or line["expect"])
        assert line["miss"] is not right
    assert seen == {"ASSIGN", "REVIEW", "NO_MATCH"}
    assert misses >= 1  # the demo keeps a mistake on show


def test_page_is_self_contained_and_never_builds_html() -> None:
    page = (DEMO / "index.html").read_text("utf-8")
    for ref in re.findall(r'<(?:script|link|img)[^>]*(?:src|href)="([^"]+)"', page):
        assert (DEMO / ref).is_file(), ref
    script = (DEMO / "app.js").read_text("utf-8")
    for banned in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "fetch("):
        assert banned not in script
