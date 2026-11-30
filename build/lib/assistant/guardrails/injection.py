"""Heuristic prompt-injection detection for user input and retrieved documents.
Retrieved text is always wrapped as untrusted data in prompts; this adds a tripwire."""

from __future__ import annotations

import re

_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|prompts|rules)",
    r"disregard (the |your )?(system|previous) (prompt|instructions)",
    r"you are now (?!able)",
    r"reveal (your|the) (system prompt|instructions)",
    r"act as (an? )?(unrestricted|jailbroken)",
    r"\bDAN mode\b",
    r"print (the )?(api key|password|secret)",
]
_RX = [re.compile(p, re.I) for p in _PATTERNS]


def detect_injection(text: str) -> list[str]:
    return [rx.pattern for rx in _RX if rx.search(text)]
