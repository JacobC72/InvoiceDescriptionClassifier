"""Remove personal data from invoice text before it leaves the machine (LLM API calls).

Staff sometimes typed delivery addresses and contact details into line descriptions.
Replace them with typed placeholders so the rest of the line stays usable.
"""

import re

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("[EMAIL]", re.compile(r"\b[\w.%+-]+@[\w-]+(?:\.[\w-]+)+\b")),
    ("[PHONE]", re.compile(r"(?<![\w.])(?:\+44\s?|0)(?:7\d{3}|1\d{3}|2\d)\s?\d{3}\s?\d{3,4}\b")),
    ("[POSTCODE]", re.compile(r"\b[a-z]{1,2}\d[a-z\d]?\s*\d[a-z]{2}\b", re.I)),
    (
        "[ADDRESS]",
        re.compile(
            r"\b\d{1,4}[a-z]?,?\s+(?:[a-z]+\s+){1,3}(?:road|rd|street|st|avenue|ave|lane|ln|"
            r"close|drive|dr|crescent|grove|terrace|way|gardens|place|court|mews|row)\b",
            re.I,
        ),
    ),
]


def scrub(text: str) -> tuple[str, list[str]]:
    """Return the scrubbed text and the placeholder types that were applied."""
    found: list[str] = []
    for placeholder, pattern in _PATTERNS:
        text, n = pattern.subn(placeholder, text)
        if n:
            found.append(placeholder)
    return text, found
