"""PII redaction for Indian identifiers.

Requirement from the brief: phone numbers, emails, Aadhaar and PAN become
<PHONE>, <EMAIL>, <AADHAAR>, <PAN> - and "numbers that are not PII must
survive". That second half is the hard half, and it is what most of this file
is about. Hindi Wikipedia is full of years, populations, census counts, pin
codes and cricket scores. A greedy digit regex would shred the corpus.

How each pattern earns the right to fire:

EMAIL    Unambiguous, so it runs first - emails contain digits and would
         otherwise be partly eaten by the number rules.
PAN      Unambiguous shape: 5 letters, 4 digits, 1 letter, and nothing that
         looks like that occurs by accident in prose.
AADHAAR  12 digits is NOT enough evidence on its own. Aadhaar carries a
         Verhoeff check digit, so we validate it: a random 12-digit number
         passes with probability 1/10. This is the difference between
         redacting an Aadhaar number and redacting a population figure.
PHONE    10 digits starting 6-9 (the Indian mobile range), optionally with a
         +91/0 prefix and separators. Landlines with STD codes are not
         targeted; that is a stated limitation, not an oversight.

Everything runs on the normalized text, and the replacements are plain strings,
so the output is deterministic.
"""

from __future__ import annotations

import re

# Verhoeff tables.
_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]


def verhoeff_ok(digits: str) -> bool:
    """True when `digits` carries a valid Verhoeff check digit."""
    c = 0
    for i, ch in enumerate(reversed(digits)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
# 12 digits, optionally in 4-4-4 groups. Validated by Verhoeff before firing.
AADHAAR_RE = re.compile(r"(?<![\d-])(\d{4})[ \-]?(\d{4})[ \-]?(\d{4})(?![\d-])")
# Indian mobile: optional +91 / 0091 / 91 / 0 prefix, then 6-9 followed by 9 digits.
PHONE_RE = re.compile(
    r"(?<![\d])(?:(?:\+?91|0091)[ \-]?|0)?([6-9]\d{4})[ \-]?(\d{5})(?![\d])"
)

# Other identifier families that share the Indian-mobile shape. These are not
# in scope for redaction (the brief names phone, email, Aadhaar, PAN), and
# eating them is precisely the "numbers that are not PII must survive" failure.
# Found by a test: "ISBN 9780143031" is ten digits beginning with 9.
NEGATIVE_CONTEXT = re.compile(
    r"(?:isbn|issn|imei|a/c|acct|account|invoice|order|receipt|ref(?:erence)?"
    r"|gstin|gst|ifsc|udyam|cin|din|roll|seat|pnr|awb|tracking)"
    r"[^A-Za-z0-9]{0,4}$",
    re.IGNORECASE,
)
NEGATIVE_LOOKBACK = 16

COUNTER_KEYS = ("EMAIL", "PAN", "AADHAAR", "PHONE")


def _aadhaar_sub(m: re.Match[str]) -> str:
    digits = m.group(1) + m.group(2) + m.group(3)
    return "<AADHAAR>" if verhoeff_ok(digits) else m.group(0)


def _phone_sub(m: re.Match[str]) -> str:
    """Redact unless the digits are introduced as some other identifier."""
    start = max(0, m.start() - NEGATIVE_LOOKBACK)
    if NEGATIVE_CONTEXT.search(m.string[start:m.start()]):
        return m.group(0)
    return "<PHONE>"


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Return (redacted_text, counts_per_type). Order of the passes matters."""
    counts = dict.fromkeys(COUNTER_KEYS, 0)

    text, n = EMAIL_RE.subn("<EMAIL>", text)
    counts["EMAIL"] = n

    text, n = PAN_RE.subn("<PAN>", text)
    counts["PAN"] = n

    before = text
    text = AADHAAR_RE.sub(_aadhaar_sub, text)
    counts["AADHAAR"] = text.count("<AADHAAR>") - before.count("<AADHAAR>")

    before_phone = text.count("<PHONE>")
    text = PHONE_RE.sub(_phone_sub, text)
    counts["PHONE"] = text.count("<PHONE>") - before_phone

    return text, counts
