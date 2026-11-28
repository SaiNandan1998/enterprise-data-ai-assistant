from __future__ import annotations

import re

PATTERNS = {
    "EMAIL": re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b"),
    "PHONE": re.compile(r"(?:\+?\d{1,2}[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}\b"),
    "SSN": re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
    "CARD": re.compile(r"\b(?:\d[ -]?){13,16}\b"),
}


def mask_pii(text: str) -> tuple[str, list[str]]:
    """Replace PII with typed placeholders. Returns (masked_text, kinds_found)."""
    found = []
    for kind, pat in PATTERNS.items():
        if pat.search(text):
            found.append(kind)
            text = pat.sub(f"[{kind} REDACTED]", text)
    return text, found
