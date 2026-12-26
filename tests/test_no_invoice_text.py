"""Guard against committing real invoice lines.

Searches every text file in the repo (tracked, or new and not ignored) for whole invoice
descriptions, ignoring case and spacing. Lines under 4 words or 15 characters are skipped:
they are too generic to mean anything. The invoice data is private, so the scan only runs
where the data is, and skips in CI. Failures give the file and line number, never the text,
because some lines are from the test period.
"""

import re
import subprocess
from pathlib import Path

import pytest

from resolver.gold.sample import INVOICE_DIR, normalise
from tests.test_no_pii import BINARY_SUFFIXES

ROOT = Path(__file__).resolve().parents[1]
INVOICES = INVOICE_DIR / "final_labeled.csv"

# Public supplier data: some staff typed the supplier's own product name, word for word.
SUPPLIER_DATA = {
    "catalogue/catalogue_v1.csv",
    "legacy/product_matcher/data/deanta_products_raw.csv",
    "legacy/product_matcher/data/lpd_products_raw.csv",
    "legacy/product_matcher/data/lpd_products_raw_old.csv",
    "legacy/product_matcher/data/other_deanta.csv",
    "legacy/product_matcher/data/other_lpd.csv",
    "legacy/product_matcher/data/xljoinery_doors_clean.csv",
    "legacy/product_matcher/data/xljoinery_products_raw.csv",
}
# A few invoice lines are nothing but a size, or a fire rating and a size.
ONLY_A_SIZE = re.compile(r"(fd\d0 )?\d+ x \d+( x \d+)?")
# file -> how many distinct lines may match, with the reason.
ALLOWED = {
    # An invented example (range + finish + size) that staff also happened to type. Editing
    # the prompt would invalidate every cached LLM answer.
    "src/resolver/llm/prompts/extract_v2.md": 1,
}


def searchable(description: str) -> str | None:
    """The normalised line, or None if it is too short or generic to look for."""
    line = normalise(description)
    if len(line) < 15 or len(line.split()) < 4 or ONLY_A_SIZE.fullmatch(line):
        return None
    return line


def collapse(raw: str) -> tuple[str, list[int]]:
    """Lower-cased text with whitespace collapsed, and the source line of each character."""
    chars: list[str] = []
    rows: list[int] = []
    for row, line in enumerate(raw.splitlines(), start=1):
        text = normalise(line)
        if text:
            chars.append(text + " ")
            rows.extend([row] * (len(text) + 1))
    return "".join(chars), rows


def find_lines(raw: str, targets: list[str]) -> list[int]:
    """The source line number of each target found (first occurrence)."""
    text, rows = collapse(raw)
    # A line can only be here if its first 8 characters are: much faster than searching.
    starts = {text[i : i + 8] for i in range(len(text) - 7)}
    return sorted(rows[at] for t in targets if t[:8] in starts and (at := text.find(t)) != -1)


def readable(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix == ".ipynb":  # JSON strings: undo the escapes that would split a line
        raw = raw.replace("\\n", "  ").replace('\\"', '"')
    return raw


def test_finder_ignores_case_and_spacing_and_reports_the_row() -> None:
    target = searchable("Zorvan  Prefinished OAK\n686 x 1981")
    assert target == "zorvan prefinished oak 686 x 1981"
    raw = "first\n\nx = 'ZORVAN prefinished\n   oak 686 x 1981'\n"
    assert find_lines(raw, [target]) == [3]
    assert find_lines("zorvan oak 686 x 1981", [target]) == []


def test_finder_skips_short_lines_and_bare_sizes() -> None:
    for text in ("delivery", "ely oak 686", "1981 x 762 x 35", "FD30 762 x 1981"):
        assert searchable(text) is None
    assert searchable("zorvan fd30 762 x 1981")


def test_no_invoice_lines_in_the_repo() -> None:
    if not INVOICES.exists():
        pytest.skip("the private invoice data isn't here")
    import pandas as pd

    descriptions = pd.read_csv(INVOICES, usecols=["Description"])["Description"]
    targets = sorted({t for d in descriptions if (t := searchable(str(d)))})
    assert len(targets) > 1000  # the data loaded as expected

    listed = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    )
    findings: list[str] = []
    for rel in listed.stdout.splitlines():
        path = ROOT / rel
        if rel in SUPPLIER_DATA or path.suffix.lower() in BINARY_SUFFIXES or not path.is_file():
            continue
        rows = find_lines(readable(path), targets)
        if len(rows) > ALLOWED.get(rel, 0):
            findings.append(f"{rel}: lines {rows}")
    assert not findings, "Real invoice lines in committed files:\n" + "\n".join(findings)
