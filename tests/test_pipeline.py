"""Unit tests for the parts where being wrong is expensive.

Run: python -m pytest tests/ -q
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import dedup  # noqa: E402
import langid  # noqa: E402
import pii  # noqa: E402
import quality  # noqa: E402
import translit  # noqa: E402
from normalize import normalize_for_compare, normalize_for_text  # noqa: E402

HI = "मेरा नाम हर्ष है और मैं एक इंजीनियर हूँ जो दिल्ली में काम करता है"
HINGLISH = "bhai mujhe lagta hai ki yeh plan theek hai lekin thoda risky bhi hai"
ENGLISH = "The quick brown fox jumps over the lazy dog and then runs away home"


# ----------------------------- normalization ------------------------------ #

def test_nfc_folds_precomposed_and_decomposed_nukta():
    """U+0929 and U+0928+U+093C are the same letter. If they hash differently,
    dedup silently misses duplicates."""
    precomposed = "\u0929" + "ाम"
    decomposed = "\u0928\u093c" + "ाम"
    assert precomposed != decomposed
    assert normalize_for_compare(precomposed) == normalize_for_compare(decomposed)


def test_invisible_characters_removed():
    assert normalize_for_text("नाम\u200bहै") == "नामहै"
    assert "\ufeff" not in normalize_for_text("\ufeffनाम है")


def test_danda_and_full_stop_compare_equal():
    assert normalize_for_compare("यह सही है।") == normalize_for_compare("यह सही है.")


def test_zwj_kept_in_text_but_ignored_in_comparison():
    with_zwnj = "क\u200cष"
    assert "\u200c" in normalize_for_text(with_zwnj)
    assert "\u200c" not in normalize_for_compare(with_zwnj)


# ------------------------------ language id ------------------------------- #

@pytest.mark.parametrize("text,expected", [
    (HI, "hi"),
    ("यह एक test sentence है जिसमें English words भी हैं", "hi"),
    (HINGLISH, "hi-Latn"),
    ("yaar kal milte hain phir baat karenge thoda kaam hai", "hi-Latn"),
    (ENGLISH, "en"),
    ("Please find attached the quarterly report as discussed in our meeting", "en"),
    ("1234 5678 9012 3456", "other"),
])
def test_language_labels(text, expected):
    assert langid.detect(text)[0] == expected


def test_english_with_hindi_homographs_is_not_hinglish():
    """The bug this guards: `the`, `to`, `me` and `hi` are Hindi words in Latin
    script AND the most common words in English. A flat marker list labelled
    plain English prose as Hinglish."""
    assert langid.detect("I went to the market to buy fruit for me and my family")[0] == "en"


# --------------------------------- PII ------------------------------------ #

def _valid_aadhaar() -> str:
    base = "23456789012"
    for d in "0123456789":
        if pii.verhoeff_ok(base + d):
            return base + d
    raise AssertionError("no valid check digit")


def test_email_and_pan_redacted():
    out, counts = pii.redact("write to a.b+c@example.co.in or quote PAN ABCDE1234F")
    assert "<EMAIL>" in out and "<PAN>" in out
    assert counts["EMAIL"] == 1 and counts["PAN"] == 1
    assert "example.co.in" not in out


def test_indian_mobile_redacted_with_and_without_prefix():
    for raw in ["call 9876543210", "call +91 98765-43210", "call 09876543210"]:
        out, counts = pii.redact(raw)
        assert counts["PHONE"] == 1, raw
        assert "<PHONE>" in out


def test_valid_aadhaar_redacted():
    a = _valid_aadhaar()
    out, counts = pii.redact(f"aadhaar {a[:4]} {a[4:8]} {a[8:]}")
    assert counts["AADHAAR"] == 1
    assert "<AADHAAR>" in out


@pytest.mark.parametrize("text", [
    "The population in 2011 was 1210193422 people",
    "भारत की स्वतंत्रता 1947 में हुई और संविधान 1950 में लागू हुआ",
    "pin code 201301 and the score was 356 for 4 wickets",
    "invalid checksum 1111 1111 1111 is not an aadhaar number",
    "ISBN 9780143031","order 1234567890123456 reference",
])
def test_non_pii_numbers_survive(text):
    """The half of the requirement that is easy to fail: numbers that are not
    PII must survive. The Verhoeff check is what makes this possible."""
    out, counts = pii.redact(text)
    assert sum(counts.values()) == 0, (text, out, counts)
    assert out == text


def test_verhoeff_rejects_most_random_12_digit_numbers():
    bad = sum(0 if pii.verhoeff_ok(f"{n:012d}") else 1 for n in range(0, 10000))
    assert bad > 8500   # ~90% rejected, i.e. one in ten passes by chance


# ------------------------------- quality ---------------------------------- #

def test_short_but_legitimate_text_survives():
    """A proverb is a legitimate short document. MIN_CHARS is deliberately low
    and token-based, not a word count tuned to Wikipedia paragraphs."""
    keep, reason, _ = quality.check("अब पछताए होत क्या जब चिड़िया चुग गई खेत")
    assert keep, reason


def test_number_table_survives():
    keep, reason, _ = quality.check(
        "साल 2019 में 45 और 2020 में 67 तथा 2021 में 89 मामले दर्ज हुए")
    assert keep, reason


@pytest.mark.parametrize("text,reason", [
    ("<div class='x'>यह</div> <span>एक</span> <p>परीक्षण</p> है यहाँ", "markup"),
    ("Ã¤Ã¶Ã¼ à¤¹à¤¿ garbled text here for testing purposes", "garbled_encoding"),
    ("click here to read more about this offer right now", "boilerplate"),
    ("हाँ हाँ हाँ हाँ हाँ हाँ हाँ हाँ हाँ हाँ", "too_few_unique_tokens"),
])
def test_quality_drops(text, reason):
    keep, got, _ = quality.check(text)
    assert not keep and got == reason, (got, text)


# --------------------------------- dedup ---------------------------------- #

def test_exact_duplicate_detected_after_normalization():
    a = normalize_for_compare(HI)
    b = normalize_for_compare(HI.replace("।", ".") + " ")
    assert dedup.exact_key(a) == dedup.exact_key(b)


def test_near_duplicate_detected_on_short_text():
    """Short documents were the bug: word 5-grams over a 16-word sentence drop
    to ~0.45 Jaccard when one word is inserted, so two obvious duplicates both
    survived."""
    idx = dedup.NearDupIndex()
    assert idx.add("a", normalize_for_compare(HINGLISH))[0] is None
    dup, sim = idx.add("b", normalize_for_compare(HINGLISH.replace("yeh", "ye")))
    assert dup == "a" and sim >= dedup.JACCARD_THRESHOLD


def test_distinct_documents_are_not_near_duplicates():
    idx = dedup.NearDupIndex()
    idx.add("a", normalize_for_compare(HINGLISH))
    dup, _ = idx.add("b", normalize_for_compare(
        "aaj mausam bahut accha hai to chalo bahar ghoomne chalte hain yaar"))
    assert dup is None


def test_signature_is_deterministic_across_processes():
    """Python's hash() is salted per process, so a MinHash built on it would
    produce different output on every run. This asserts we did not use it."""
    code = (
        "import sys; sys.path.insert(0, r'%s');"
        "import dedup; from normalize import normalize_for_compare as nc;"
        "print(dedup.signature(nc(%r))[:6])" % (str(ROOT / "src"), HINGLISH)
    )
    runs = {
        subprocess.run([sys.executable, "-c", code], capture_output=True,
                       stdin=subprocess.DEVNULL, text=True,
                       check=True).stdout.strip()
        for _ in range(2)
    }
    assert len(runs) == 1


def test_duplicate_does_not_become_the_representative():
    """A dropped duplicate must not enter the index, or a chain of small edits
    would walk the corpus away from the original."""
    idx = dedup.NearDupIndex()
    idx.add("a", normalize_for_compare(HINGLISH))
    idx.add("b", normalize_for_compare(HINGLISH.replace("yeh", "ye")))
    assert idx.signature_of("b") is None


# ----------------------------- transliteration ---------------------------- #

def test_devanagari_and_romanized_converge():
    assert translit.to_latin("मेरा नाम हर्ष है") == translit.canonical("mera naam harsh hai")


def test_transliteration_separates_different_sentences():
    assert translit.to_latin("मुझे क्रिकेट पसंद है") != translit.canonical("mera naam harsh hai")


# ------------------------- contamination end-to-end ----------------------- #

def test_contamination_detects_a_planted_cross_script_leak():
    """The check the brief specifically asks about: a Devanagari eval item that
    appears in the training corpus written in Latin script."""
    sys.path.insert(0, str(ROOT / "src"))
    import pipeline

    # At least CROSS_SCRIPT_MIN_TOKENS long: the check refuses to judge short
    # text, because a dozen common Hindi words overlap by chance constantly.
    sentence_dev = ("भारत एक विशाल देश है जहाँ अनेक भाषाएँ बोली जाती हैं और "
                    "हर राज्य की अपनी संस्कृति तथा परंपरा बहुत पुरानी है")
    sentence_lat = ("bharat ek vishal desh hai jahan anek bhashayen boli jati hain aur "
                    "har rajya ki apni sanskriti tatha parampara bahut purani hai")

    eval_rows = [{"id": "e1", "text": sentence_dev, "lang": "hi", "source": "s"}]
    head = normalize_for_compare(sentence_lat)[:pipeline.CROSS_SCRIPT_CHARS]
    # train_translit holds frozen token sets, built once per document, so the
    # 200-eval x N-train comparison does no string work.
    train_translit = {"t1": frozenset(head.split())}
    idx = dedup.NearDupIndex()
    idx.add("t1", head)

    found = pipeline.check_contamination(eval_rows, {}, train_translit, idx, {"t1"})
    assert len(found) == 1
    assert found[0]["train_ids"] == ["t1"]
    assert "cross_script" in found[0]["method"]


def test_boilerplate_eval_item_is_not_treated_as_contamination():
    """Hindi Wikipedia has tens of thousands of village stubs from one
    template. A stub in the hold-out matches all of them, and an earlier run of
    this pipeline deleted 6,717 training documents because of a single such
    item. Over MAX_TRAIN_MATCHES the eval item is the problem, not the corpus."""
    import pipeline
    assert pipeline.MAX_TRAIN_MATCHES < 6717
    rows = [{"eval_id": "e1", "train_ids": [f"t{i}" for i in range(500)],
             "method": ["cross_script"]},
            {"eval_id": "e2", "train_ids": ["t9"], "method": ["near_duplicate"]}]
    templated = [r for r in rows if len(r["train_ids"]) > pipeline.MAX_TRAIN_MATCHES]
    leaks = [r for r in rows if len(r["train_ids"]) <= pipeline.MAX_TRAIN_MATCHES]
    assert [r["eval_id"] for r in templated] == ["e1"]
    assert [r["eval_id"] for r in leaks] == ["e2"]


def test_cross_script_ignores_mere_vocabulary_overlap():
    """The bug the symmetric measure fixes: a long document that happens to
    contain a short document's words is not a copy of it. A one-sided
    |probe & train| / |probe| measure said it was."""
    import pipeline

    short_eval = "mujhe yeh plan theek lagta hai lekin thoda risky bhi hai yaar bhai"
    long_train = (short_eval + " " + " ".join(
        f"extra{i} alag shabd yahan" for i in range(40)))

    eval_rows = [{"id": "e1", "text": short_eval, "lang": "hi-Latn", "source": "s"}]
    head = normalize_for_compare(long_train)[:pipeline.CROSS_SCRIPT_CHARS]
    train = {"t1": frozenset(head.split())}
    idx = dedup.NearDupIndex()
    idx.add("t1", head)

    found = pipeline.check_contamination(eval_rows, {}, train, idx, {"t1"})
    assert found == [], found
