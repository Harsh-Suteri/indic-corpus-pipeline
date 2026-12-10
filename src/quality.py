"""Quality filters.

The brief asks us to be deliberate about "text that is legitimate but unusual,
such as short proverbs, poems, or tables of numbers", so each filter below says
what it protects as well as what it removes.

Order is cheapest-first, and the first filter to fire wins, so the ledger
reason is always the cheapest true explanation.
"""

from __future__ import annotations

import re

MIN_TOKENS = 5            # not MIN_CHARS: Devanagari words are short, and a
MIN_CHARS = 20            # Hinglish chat turn is a legitimate short document
MAX_SYMBOL_RATIO = 0.45   # non-letter, non-digit, non-space share
MAX_DIGIT_RATIO = 0.55    # raised deliberately: tables of numbers are data
MAX_REPEAT_RATIO = 0.55   # share of tokens taken by the single most common one
MIN_UNIQUE_TOKENS = 4

_TOKEN = re.compile(r"[A-Za-z\u0900-\u097F]+")
_LETTER = re.compile(r"[^\W\d_]", re.UNICODE)
_DIGIT = re.compile(r"\d")

# Mojibake and encoding damage. U+FFFD is the decoder giving up; the Ã/â
# sequences are UTF-8 read as Latin-1, which is the usual way Devanagari dies.
GARBLED_RE = re.compile(r"\ufffd|Ã[\u0080-\u00bf]|â€|Â[\u0080-\u00bf]")

# Residual markup that survived the source's own extraction.
MARKUP_RE = re.compile(
    r"</?[a-zA-Z][^>]{0,40}>"          # html tags
    r"|\{\{[^}]{0,80}\}\}"             # wiki templates
    r"|\[\[[^\]]{0,80}\]\]"            # wiki links
    r"|&[a-z]{2,8};"                   # html entities
    r"|https?://\S+"                   # bare urls
)
MAX_MARKUP_HITS = 2

# Navigation/boilerplate lines, in both scripts.
BOILERPLATE_RE = re.compile(
    r"(?:all rights reserved|click here|read more|subscribe now|cookie policy"
    r"|\u0905\u0917\u0932\u093e \u092a\u0922\u093c\u0947\u0902"       # "read next"
    r"|\u092f\u0939\u093e\u0901 \u0915\u094d\u0932\u093f\u0915 \u0915\u0930\u0947\u0902)",  # "click here"
    re.IGNORECASE,
)


def check(text: str) -> tuple[bool, str, dict]:
    """Return (keep, reason, evidence). reason is '' when kept."""
    n = len(text)
    if n < MIN_CHARS:
        return False, "too_short_chars", {"chars": n}

    tokens = _TOKEN.findall(text)
    if len(tokens) < MIN_TOKENS:
        return False, "too_few_tokens", {"tokens": len(tokens)}

    lower = [t.casefold() for t in tokens]
    uniq = len(set(lower))
    if uniq < MIN_UNIQUE_TOKENS:
        return False, "too_few_unique_tokens", {"unique": uniq}

    if GARBLED_RE.search(text):
        return False, "garbled_encoding", {"hit": GARBLED_RE.search(text).group(0)[:12]}

    markup_hits = len(MARKUP_RE.findall(text))
    if markup_hits > MAX_MARKUP_HITS:
        return False, "markup", {"markup_hits": markup_hits}

    if BOILERPLATE_RE.search(text):
        return False, "boilerplate", {"hit": BOILERPLATE_RE.search(text).group(0)[:24]}

    letters = len(_LETTER.findall(text))
    digits = len(_DIGIT.findall(text))
    spaces = text.count(" ")
    symbols = n - letters - digits - spaces
    sym_ratio = symbols / n
    if sym_ratio > MAX_SYMBOL_RATIO:
        return False, "symbol_heavy", {"symbol_ratio": round(sym_ratio, 3)}

    dig_ratio = digits / n
    if dig_ratio > MAX_DIGIT_RATIO:
        return False, "digit_heavy", {"digit_ratio": round(dig_ratio, 3)}

    top = max(lower.count(t) for t in set(lower)) if len(lower) <= 400 else _top_fast(lower)
    rep_ratio = top / len(lower)
    if rep_ratio > MAX_REPEAT_RATIO:
        return False, "repetitive", {"repeat_ratio": round(rep_ratio, 3)}

    return True, "", {"tokens": len(tokens), "unique": uniq}


def _top_fast(tokens: list[str]) -> int:
    counts: dict[str, int] = {}
    for t in tokens:
        counts[t] = counts.get(t, 0) + 1
    return max(counts.values())
