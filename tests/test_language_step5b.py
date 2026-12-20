"""Step 5b: fixes chosen from DEV errors only (never from the held-out eval set)."""
import pytest
from app.services.language_detection import (
    BANGLA_MARKERS, HINDI_MARKERS, detect_language,
)

# --- Indic marker words must really be Devanagari / Bengali (guards against a
#     file saved in the wrong encoding, which looks like "αñ╣" in a console).
def test_hindi_markers_are_devanagari():
    assert "है" in HINDI_MARKERS and "नहीं" in HINDI_MARKERS
    assert all(any("\u0900" <= c <= "\u097F" for c in w) for w in HINDI_MARKERS)

def test_bangla_markers_are_bengali():
    assert "আমার" in BANGLA_MARKERS and "হচ্ছে" in BANGLA_MARKERS
    assert all(any("\u0980" <= c <= "\u09FF" for c in w) for w in BANGLA_MARKERS)

# --- mixed script => mixed language
@pytest.mark.parametrize("text", [
    "मेरा account hack हो गया है। Please help me urgently.",
    "আমার account hack হয়েছে। Please help me urgently.",
    "मेरा अकाउंट लॉगिन नहीं हो रहा। I was charged twice.",
])
def test_mixed_script_gives_mixed_language(text):
    r = detect_language(text)
    assert r.script == "mixed"
    assert r.language == "mixed"

def test_mixed_script_reason_names_indic_language():
    r = detect_language("मेरा अकाउंट hack हो गया है। Please help me.")
    assert "hindi" in r.explanation

# --- pure-script and Latin behaviour must be unchanged
def test_pure_hindi_still_hindi():
    r = detect_language("मेरा अकाउंट लॉगिन नहीं हो रहा है")
    assert (r.language, r.script) == ("hindi", "devanagari")

def test_pure_bangla_still_bangla():
    r = detect_language("আমার অ্যাকাউন্টে লগইন হচ্ছে না")
    assert (r.language, r.script) == ("bangla", "bengali")

def test_hinglish_still_hinglish():
    assert detect_language("Mera account login nahi ho raha hai").language == "hinglish"

def test_english_still_english():
    assert detect_language("I cannot log into my account.").language == "english"

# --- Banglish words found in dev errors
def test_kichu_kaj_korche_is_banglish():
    r = detect_language("kichu kaj korche na")
    assert (r.language, r.script) == ("banglish", "latin")
    assert r.confidence >= 0.5

def test_new_banglish_words_do_not_make_hindi_banglish():
    assert detect_language("Mera account login nahi ho raha hai").language == "hinglish"

# --- DEV-0409 style: a Hinglish paragraph followed by a Banglish paragraph
def test_hinglish_plus_banglish_paragraphs_are_mixed():
    text = ("Mera account login nahi ho raha\n"
            "Mera account login nahi ho raha hai. Baar baar username ya password galat bata raha hai "
            "jabki mujhe yakeen hai maine sahi daala hai.\n"
            "Amar account e login hocche na. Bar bar username ba password vul bolche obosho ami sure "
            "thikthak likhechi.")
    r = detect_language(text)
    assert (r.language, r.script) == ("mixed", "latin")

def test_single_language_paragraphs_not_pulled_to_mixed():
    assert detect_language("Amar account e login hocche na. Password vul bolche, ami thikthak likhechi.").language == "banglish"
    assert detect_language("Mera account login nahi ho raha hai. Password galat bata raha hai, mujhe yakeen hai.").language == "hinglish"
