"""Language detection tests.

NOTE: these are developer-written examples used to pin down behaviour. They are
NOT the accuracy evaluation. Accuracy is measured later on the held-out
dataset, which must never be used to tune the word lists.
"""
import pytest

from app.services.language_detection import detect_language, detect_script

CASES = [
    # --- the five examples from the brief ---
    ("मेरा अकाउंट लॉगिन नहीं हो रहा है", "hindi", "devanagari"),
    ("Mera account login nahi ho raha hai", "hinglish", "latin"),
    ("আমার অ্যাকাউন্টে লগইন হচ্ছে না", "bangla", "bengali"),
    ("Amar account e login hocche na", "banglish", "latin"),
    ("I cannot log into my account.", "english", "latin"),
    # --- more English ---
    ("My credit card was charged twice for the same invoice", "english", "latin"),
    ("Ransomware has encrypted all our files and we cannot open them", "english", "latin"),
    ("Kindly do the needful and reset my password", "english", "latin"),
    # --- more Hinglish (note the English nouns) ---
    ("Mujhe refund chahiye, payment do baar kat gaya", "hinglish", "latin"),
    ("Mere account se paise kat gaye hain, kripya wapas karein", "hinglish", "latin"),
    ("Mera payment fail ho gaya but order confirm nahi hua", "hinglish", "latin"),
    ("app crash ho raha hai bahut slow chal raha hai", "hinglish", "latin"),
    ("nahiii khul raha website, kya karu", "hinglish", "latin"),
    # --- more Banglish ---
    ("Apnar service ta kharap, amar taka ferot dorkar", "banglish", "latin"),
    ("Ami password bhule gechi, ki korbo?", "banglish", "latin"),
    ("Amar taka kete nilo kintu service pai nai", "banglish", "latin"),
    ("amar account hack hoyeche, keu login korche", "banglish", "latin"),
    # --- more native-script ---
    ("আমার টাকা কেটে নিয়েছে কিন্তু সার্ভিস পাচ্ছি না", "bangla", "bengali"),
    ("मेरे खाते से पैसे कट गए हैं और रिफंड चाहिए", "hindi", "devanagari"),
    # --- mixed script: Indic grammar with English words ---
    ("मेरा account hack हो गया है", "mixed", "mixed"),
    # --- mixed languages ---
    ("mera account login nahi ho raha hai, amar account e login hocche na", "mixed", "latin"),
    ("मेरा অ্যাকাউন্ট", "mixed", "mixed"),
    # --- too little evidence: must NOT pretend ---
    ("login", "unknown", "latin"),
    ("refund", "unknown", "latin"),
    ("ok thanks", "unknown", "latin"),
    ("", "unknown", "unknown"),
    ("12345 !!!", "unknown", "unknown"),
    ("😀😀", "unknown", "unknown"),
]


@pytest.mark.parametrize("text,language,script", CASES)
def test_language_and_script(text, language, script):
    r = detect_language(text)
    assert (r.language, r.script) == (language, script), f"{text!r} -> {r.as_dict()}"


@pytest.mark.parametrize("text,language,script", CASES)
def test_confidence_is_valid_and_explained(text, language, script):
    r = detect_language(text)
    assert 0.0 <= r.confidence <= 1.0
    assert r.reasons, "every result must explain itself"


def test_confident_cases_have_high_confidence():
    for text in ("Mera account login nahi ho raha hai", "Amar account e login hocche na",
                 "I cannot log into my account.", "मेरा अकाउंट लॉगिन नहीं हो रहा है"):
        assert detect_language(text).confidence >= 0.8, text


def test_unknown_has_lower_confidence_than_clear_cases():
    assert detect_language("refund").confidence < detect_language("Mera payment nahi hua").confidence


def test_latin_is_not_assumed_to_be_english():
    assert detect_language("Mera account login nahi ho raha hai").language != "english"
    assert detect_language("Amar account e login hocche na").language != "english"


def test_english_nouns_alone_do_not_make_a_message_english():
    # account/login/payment are loanwords used in every language
    r = detect_language("account login payment")
    assert r.language in ("unknown", "english") and r.confidence < 0.6


def test_script_shares():
    script, shares = detect_script("मेरा account")
    assert script == "mixed" and 0.3 < shares["devanagari"] < 0.7


def test_marathi_is_not_silently_called_hindi():
    assert detect_language("माझा अकाउंट लॉगिन होत नाही, मला मदत हवी आहे").language == "unknown"
