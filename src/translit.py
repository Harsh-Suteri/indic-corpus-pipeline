"""Rough Devanagari to Latin transliteration.

Only used by the contamination check, to answer the question the brief raises:
"Consider whether a Devanagari eval item could appear in training written in
Latin script." A Hindi sentence copied into a Hinglish source is the same
sentence, and an exact- or near-match on the Devanagari string will never find
it.

This is not a transliteration library and does not try to be. It is a lossy
canonical form: strip the matras to their vowel letters, drop the schwa, and
compare. Both sides of a comparison go through the same function, so a crude
mapping still lines up two spellings of the same sentence far better than
comparing scripts that share no characters at all.
"""

from __future__ import annotations

import re

CONSONANTS = {
    "\u0915": "k", "\u0916": "kh", "\u0917": "g", "\u0918": "gh", "\u0919": "n",
    "\u091a": "ch", "\u091b": "chh", "\u091c": "j", "\u091d": "jh", "\u091e": "n",
    "\u091f": "t", "\u0920": "th", "\u0921": "d", "\u0922": "dh", "\u0923": "n",
    "\u0924": "t", "\u0925": "th", "\u0926": "d", "\u0927": "dh", "\u0928": "n",
    "\u092a": "p", "\u092b": "ph", "\u092c": "b", "\u092d": "bh", "\u092e": "m",
    "\u092f": "y", "\u0930": "r", "\u0932": "l", "\u0935": "v",
    "\u0936": "sh", "\u0937": "sh", "\u0938": "s", "\u0939": "h",
    "\u0958": "k", "\u0959": "kh", "\u095a": "g", "\u095b": "z", "\u095c": "d",
    "\u095d": "dh", "\u095e": "f", "\u095f": "y",
}
VOWELS = {
    "\u0905": "a", "\u0906": "aa", "\u0907": "i", "\u0908": "ee",
    "\u0909": "u", "\u090a": "oo", "\u090f": "e", "\u0910": "ai",
    "\u0913": "o", "\u0914": "au", "\u090b": "ri",
}
MATRAS = {
    "\u093e": "aa", "\u093f": "i", "\u0940": "ee", "\u0941": "u", "\u0942": "oo",
    "\u0947": "e", "\u0948": "ai", "\u094b": "o", "\u094c": "au", "\u0943": "ri",
}
# Virama (kills the inherent vowel), nukta, candrabindu, anusvara handled below.
VIRAMA = "\u094d"
NASALS = {"\u0902": "n", "\u0901": "n", "\u0903": "h"}
DIGITS = {chr(0x0966 + i): str(i) for i in range(10)}

_WS = re.compile(r"\s+")
_DOUBLE_VOWEL = re.compile(r"(?:aa|ee|oo|ii|uu)")
_VOWEL_FOLD = {"aa": "a", "ee": "i", "oo": "u", "ii": "i", "uu": "u"}


def canonical(latin: str) -> str:
    """Coarse canonical form, applied to BOTH sides of every comparison.

    Devanagari carries vowel length that romanized Hinglish writes
    inconsistently ("naam" / "naaam" / "nam"), and the inherent vowel leaves a
    trailing schwa that no one romanizes ("naama"). Folding long vowels to
    short and dropping a word-final schwa makes two spellings of the same word
    converge. It also merges genuinely different words - that is the trade, and
    it is the right way round: the contamination check needs recall, and every
    candidate it produces is verified afterwards.
    """
    words = []
    for w in latin.split():
        w = _DOUBLE_VOWEL.sub(lambda m: _VOWEL_FOLD[m.group(0)], w)
        if len(w) > 2 and w.endswith("a") and w[-2] not in "aeiou":
            w = w[:-1]
        words.append(w)
    return " ".join(words)


def to_latin(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch in CONSONANTS:
            out.append(CONSONANTS[ch])
            nxt = text[i + 1] if i + 1 < n else ""
            if nxt in MATRAS:
                out.append(MATRAS[nxt])
                i += 2
                continue
            if nxt == VIRAMA:
                i += 2
                continue
            out.append("a")  # inherent vowel
            i += 1
            continue
        if ch in VOWELS:
            out.append(VOWELS[ch]); i += 1; continue
        if ch in MATRAS:
            out.append(MATRAS[ch]); i += 1; continue
        if ch in NASALS:
            out.append(NASALS[ch]); i += 1; continue
        if ch in DIGITS:
            out.append(DIGITS[ch]); i += 1; continue
        if ch == "\u093c":  # nukta, already folded into the consonant above
            i += 1; continue
        out.append(ch); i += 1
    return canonical(_WS.sub(" ", "".join(out)).strip().casefold())
