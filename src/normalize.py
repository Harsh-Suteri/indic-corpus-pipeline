"""Text normalization, Devanagari-aware.

The goal is stated in the brief: things that are the same must compare as the
same. For Devanagari that means more than ASCII casefolding:

* Unicode form. Devanagari nukta letters have two encodings - precomposed
  (U+0929 ) and base+nukta (U+0928 U+093C). NFC folds them together. Without
  this, two copies of the same sentence hash differently and dedup misses them.
* Invisible characters. ZWSP/BOM/LRM carry no meaning in this corpus and are
  removed outright. ZWJ/ZWNJ (U+200D/U+200C) are different: in Devanagari they
  control conjunct formation and are visible to a reader. We remove them anyway
  for the *comparison* key but keep them in the stored text - see
  normalize_for_text vs normalize_for_compare below.
* Punctuation. The danda (U+0964) and a full stop are used interchangeably by
  web sources; curly quotes and the many dash variants likewise.
* Whitespace. Any run of whitespace becomes one space; the text is one line.
"""

from __future__ import annotations

import re
import unicodedata

# Removed from both stored text and the comparison key: no reader sees these.
INVISIBLE = dict.fromkeys(
    [
        0x200B,  # zero width space
        0x200E,  # left-to-right mark
        0x200F,  # right-to-left mark
        0xFEFF,  # byte order mark
        0x00AD,  # soft hyphen
        0x2060,  # word joiner
    ]
)

# Removed from the comparison key only: meaningful in Devanagari rendering.
JOINERS = dict.fromkeys([0x200C, 0x200D])

PUNCT_MAP = {
    0x2018: "'", 0x2019: "'", 0x201C: '"', 0x201D: '"',
    0x2013: "-", 0x2014: "-", 0x2212: "-",
    0x00A0: " ", 0x2009: " ", 0x202F: " ",
}

_WS = re.compile(r"\s+")
_DANDA = re.compile(r"[\u0964\u0965]")


def normalize_for_text(raw: str) -> str:
    """What we store in the corpus. Lossless as far as a reader is concerned."""
    s = unicodedata.normalize("NFC", raw)
    s = s.translate(INVISIBLE)
    s = s.translate(PUNCT_MAP)
    s = _WS.sub(" ", s)
    return s.strip()


def normalize_for_compare(text: str) -> str:
    """The key used for hashing, dedup and contamination checks.

    Lossy on purpose: case, joiners and sentence-final punctuation are all
    noise when the question is 'are these two documents the same text'.
    """
    s = unicodedata.normalize("NFC", text)
    s = s.translate(INVISIBLE)
    s = s.translate(JOINERS)
    s = s.translate(PUNCT_MAP)
    s = _DANDA.sub(".", s)
    s = s.casefold()
    s = _WS.sub(" ", s)
    return s.strip()
