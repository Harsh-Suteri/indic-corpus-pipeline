"""Language labelling: hi | hi-Latn | en | other.

The brief says not to trust labels that came with the source, so nothing here
reads source metadata - the decision is made from the characters.

Signal 1: script. Devanagari letters against Latin letters. Devanagari is
decisive, because the brief puts "Devanagari text with English words mixed in"
under `hi`.

Signal 2 (Latin script only): Hinglish and English share an alphabet, so script
cannot separate them. Hindi function words can - but naively they cannot, and
this is the trap. A first version of this module used a flat list that included
`the` (Hindi "the", were), `to`, `me` and `hi`. Those are four of the most
common words in *English*, so "The quick brown fox jumps over the lazy dog"
scored two hits and was labelled Hinglish.

So the markers are split in two:

* STRONG - forms with no common English homograph. `hai`, `nahi`, `kya`,
  `mera`, `kiya`, `chahiye`, `yaar`. At least one must be present.
* WEAK - the postpositions `ka/ki/ke/ko/se/mein` and friends. These carry most
  of the signal in real Hinglish but are homographs or near-homographs in
  English, so they only count once a strong marker has established the
  language.

An English stop-word count is used as a counterweight: a document that is
mostly English stop words is English even if it mentions a Hindi word.
"""

from __future__ import annotations

import re

DEVANAGARI_MIN_RATIO = 0.15   # of letters, to call a document Devanagari Hindi
STRONG_MIN_HITS = 1           # at least one unambiguous Hindi form
SCORE_MIN_RATIO = 0.05        # (strong + weak) / tokens
EN_DOMINANCE = 3.0            # english stopwords this many x the hindi score => en

_DEV = re.compile(r"[\u0900-\u097F]")
_LAT = re.compile(r"[A-Za-z]")
_TOKEN = re.compile(r"[A-Za-z\u0900-\u097F]+")

# No common English homograph. Presence of one of these is real evidence.
STRONG = frozenset(
    """
    hai hain nahi nahin kya kyun kyu kaise kahan kaun kitna kitne
    mera meri mere tera teri tumhara aapka hamara unka iska uska
    mujhe tujhe tumhe aapko hume unhe isko usko yeh wah woh
    karna karke kiya kiye karenge karunga karungi chahiye milega
    thoda zyada bahut accha acha theek thik sahi galat
    yaar bhai matlab kyunki lekin magar phir abhi tumhe apna apni
    hoga hogi hona hue hui raha rahi rahe raha
    """.split()
)

# Carry signal in real Hinglish but collide with English. Counted only in
# support of a strong hit.
WEAK = frozenset("ka ki ke ko se mein aur ya hi to bhi tha thi bas ab kal aaj".split())

EN_STOP = frozenset(
    """
    the of and a to in is was that it for on with as by at from this be are
    an or have has had but not they you he she we his her their our its
    will would can could should been were there which when what who
    """.split()
)


def detect(text: str) -> tuple[str, dict]:
    """Return (label, evidence). Evidence goes in the ledger when a doc is dropped."""
    dev = len(_DEV.findall(text))
    lat = len(_LAT.findall(text))
    letters = dev + lat

    if letters == 0:
        return "other", {"reason": "no letters"}

    dev_ratio = dev / letters
    if dev_ratio >= DEVANAGARI_MIN_RATIO:
        return "hi", {"dev_ratio": round(dev_ratio, 4)}

    tokens = [t.casefold() for t in _TOKEN.findall(text)]
    if not tokens:
        return "other", {"reason": "no tokens"}

    strong = sum(1 for t in tokens if t in STRONG)
    weak = sum(1 for t in tokens if t in WEAK)
    en = sum(1 for t in tokens if t in EN_STOP)
    score = strong + weak
    ratio = score / len(tokens)

    ev = {
        "strong": strong, "weak": weak, "en_stop": en,
        "score_ratio": round(ratio, 4), "dev_ratio": round(dev_ratio, 4),
    }

    if strong >= STRONG_MIN_HITS and ratio >= SCORE_MIN_RATIO and en < EN_DOMINANCE * score:
        return "hi-Latn", ev
    if lat > 0:
        return "en", ev
    return "other", ev
