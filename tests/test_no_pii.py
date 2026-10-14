"""Guard against committing customer personal data.

Invoice exports contain customer contact details, and staff sometimes typed delivery
addresses into line descriptions. This scans every git-tracked text file (including
staged-but-uncommitted ones) for things that look like emails, UK phone numbers,
street addresses or UK postcodes.
"""

import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pkl", ".safetensors", ".pyc", ".bundle"}

PII_PATTERNS = {
    "email": re.compile(r"\b[\w.%+-]+@[\w-]+(\.[\w-]+)*\.(com|co\.uk|org|net|uk)\b", re.I),
    "uk_phone": re.compile(r"(?<![\w.])(?:\+44 ?|0)7\d{3} ?\d{3} ?\d{3}\b|\b01\d{3} ?\d{6}\b"),
    "street_address": re.compile(
        r"\b\d{1,4},? [a-z]+ (road|street|avenue|lane|close|drive|crescent|grove|terrace)\b",
        re.I,
    ),
    "uk_postcode": re.compile(r"\b[A-Z]{1,2}\d[A-Z\d]? \d[A-Z]{2}\b", re.I),
}

# Files that legitimately mention the patterns (e.g. this test's own regexes).
ALLOWLIST = {"tests/test_no_pii.py", "tests/normalise/test_pii.py"}


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "--cached"], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return [f for f in out.stdout.splitlines() if f]


def scannable_text(path: Path) -> str:
    """Return the text to scan. For notebooks, skip embedded images (base64 noise)."""
    raw = path.read_text(encoding="utf-8", errors="ignore")
    if path.suffix != ".ipynb" or not raw.strip():
        return raw
    nb = json.loads(raw)
    parts: list[str] = []
    for cell in nb.get("cells", []):
        parts.append("".join(cell.get("source", [])))
        for output in cell.get("outputs", []):
            parts.append("".join(output.get("text", [])))
            data = output.get("data", {})
            for mime in ("text/plain", "text/html"):
                parts.append("".join(data.get(mime, [])))
    return "\n".join(parts)


def test_no_pii_in_tracked_files() -> None:
    files = [
        f
        for f in tracked_files()
        if f not in ALLOWLIST
        and Path(f).suffix.lower() not in BINARY_SUFFIXES
        and (ROOT / f).is_file()
    ]
    if not files:
        pytest.skip("not a git checkout")

    findings: list[str] = []
    for rel in files:
        text = scannable_text(ROOT / rel)
        for name, pattern in PII_PATTERNS.items():
            for match in pattern.finditer(text):
                findings.append(f"{rel}: {name}: {match.group(0)!r}")

    assert not findings, "Possible personal data in tracked files:\n" + "\n".join(findings[:50])
