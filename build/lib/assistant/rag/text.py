from __future__ import annotations

import re

STOPWORDS = set(
    """a an and are as at be by can do does for from has have how i in is it its of on or our
that the their there this to was we what when where which who why will with you your me my any all
should must per vs""".split()
)
_TOKEN = re.compile(r"[a-z0-9]+(?:[-/][a-z0-9]+)*")


def tokenize(text: str) -> list[str]:
    toks = _TOKEN.findall(text.lower())
    out = []
    for t in toks:
        if t in STOPWORDS:
            continue
        if len(t) > 4 and t.endswith("ies"):
            t = t[:-3] + "y"
        elif len(t) > 3 and t.endswith("s") and not t.endswith("ss"):
            t = t[:-1]
        out.append(t)
    return out
