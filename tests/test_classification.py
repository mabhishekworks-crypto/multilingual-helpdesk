"""Tests for app/services/classification.py.

The CASES below were written AFTER the rules and are not rows of the dev or eval
datasets. They are still written by the same author as the rules, so they show the
classifier behaves as designed, not how it performs on real customers.
"""
import json
from pathlib import Path

import pytest

from app.enums import Category, Urgency
from app.services.classification import TRIAGE_THRESHOLD, classify, suggest_queue
from app.services.language_detection import detect_language

ROOT = Path(__file__).resolve().parent.parent


def run(subject: str, message: str = ""):
    det = detect_language(f"{subject}\n{message}")
    return classify(subject, message, det.language, det.script, det.confidence)


# ------------------------------------------------------------ critical security
CRITICAL = [
    ("Help!!", "Someone hacked my account and changed my email. I cannot log in."),                    # English
    ("Urgent", "Our files are encrypted and there is a ransom note asking for bitcoin"),               # English ransomware
    ("Mera account hack ho gaya", "kisi ne mera password badal diya, mujhe login nahi karne de raha"),  # Hinglish
    ("Amar account hack hoyeche", "keu amar password change kore diyeche"),                            # Banglish
    ("मेरा अकाउंट हैक हो गया", "किसी ने मेरे अकाउंट से पैसे निकाल लिए हैं"),                              # Hindi
    ("আমার অ্যাকাউন্ট হ্যাক হয়েছে", "কেউ আমার পাসওয়ার্ড বদলে দিয়েছে"),                                  # Bangla
    ("Credit card stolen", "my card details were stolen and used on your platform"),
    ("Recover hacked account", "how can I get back my account? it was hacked yesterday"),              # question form, still an incident
    ("हमारी फ़ाइलें लॉक", "रैनसमवेयर ने हमारी सारी फ़ाइलें एन्क्रिप्ट कर दीं"),
]


@pytest.mark.parametrize("subject,message", CRITICAL)
def test_critical_security_is_urgent_and_routed_to_security(subject, message):
    r = run(subject, message)
    assert r.critical_security
    assert (r.category, r.urgency) == ("security", "urgent")
    assert suggest_queue(r) == "security"


def test_critical_security_never_goes_to_triage_even_if_language_unknown():
    r = classify("hacked", "my account was hacked", language="unknown", script="unknown", language_confidence=0.0)
    assert r.urgency == "urgent" and suggest_queue(r) == "security"


def test_worry_about_hacking_is_security_but_not_forced_urgent():
    r = run("Security worry", "I am worried someone may hack my account, how can I protect it?")
    assert r.category == "security" and not r.critical_security and r.urgency != "urgent"


# ------------------------------------------------------ category / urgency table
CASES = [
    ("Refund please", "I cancelled my subscription last week but the refund has not arrived", "billing", None),
    ("Charged twice", "My card was charged twice for the same order", "billing", "high"),
    ("Invoice copy", "Please send a copy of my invoice for March", "billing", "low"),
    ("Paisa kat gaya", "mere account se do baar paise kat gaye, refund chahiye", "billing", "high"),
    ("Taka kete nise", "ami payment kori ni kintu taka kete nise, refund dite hobe", "billing", None),
    ("App crash", "the app keeps crashing every time I open the camera feature", "technical", "medium"),
    ("Site very slow", "pages take forever to load since yesterday", "technical", "low"),
    ("Sab down hai", "hamari poori company ke liye server down hai, koi kaam nahi kar pa raha", "technical", "urgent"),
    ("Upload nahi ho raha", "file upload karte time error aa raha hai", "technical", None),
    ("Login problem", "I forgot my password and the reset link is not working", "account", "medium"),
    ("Change phone number", "I want to update the mobile number linked to my profile", "account", "low"),
    ("Account locked", "my account is locked and I cannot sign in", "account", "medium"),
    ("Thank you", "Thank you so much for solving my problem so quickly, great support!", "other", "low"),
    ("Feature idea", "It would be great if you added a dark mode to the dashboard", "other", "low"),
    ("Partnership", "We run a software agency and would like to discuss a reseller partnership", "other", "low"),
    ("Phishing", "I received a fake email that looks like it is from your company asking for my password", "security", "high"),
    ("बिल्कुल बंद", "मेरी ऐप बिल्कुल नहीं खुल रही और एरर आ रहा है", "technical", None),
]


@pytest.mark.parametrize("subject,message,category,urgency", CASES)
def test_category_and_urgency(subject, message, category, urgency):
    r = run(subject, message)
    assert r.category == category, r.explanation
    if urgency:
        assert r.urgency == urgency, r.explanation
    assert suggest_queue(r) == category          # confident enough to skip triage


# ---------------------------------------------------------- confidence / triage
@pytest.mark.parametrize("subject,message", [
    ("help", "help"), ("???", "???"), ("Hello", "hello?"), ("Problem", "problem"),
    ("Account payment", "my account and payment both have some issue"),
    ("kichu kaj korche na", ""),
])
def test_vague_tickets_go_to_triage(subject, message):
    r = run(subject, message)
    assert r.confidence < TRIAGE_THRESHOLD
    assert suggest_queue(r) == "triage"
    assert r.category == "other"                  # undetermined; best guess kept in the explanation


def test_short_ui_complaint_with_weak_evidence_goes_to_triage_known_limitation():
    r = run("Block feature", "the block button on the contact page is not visible")
    assert suggest_queue(r) == "triage"


def test_confident_ticket_has_high_confidence_and_explanation():
    r = run("Refund", "I want a refund for the duplicate invoice charge")
    assert r.confidence >= 0.8 and "billing evidence" in r.explanation


def test_result_values_are_valid_enums_and_confidence_in_range():
    valid_c, valid_u = {c.value for c in Category}, {u.value for u in Urgency}
    for subject, message, *_ in CASES + [(s, m) for s, m in CRITICAL]:
        r = run(subject, message)
        assert r.category in valid_c and r.urgency in valid_u and 0.0 <= r.confidence <= 1.0


def test_as_dict_has_required_fields():
    d = run("Refund", "refund please, I was charged twice").as_dict()
    for key in ("category", "urgency", "confidence", "explanation", "language", "script", "suggested_queue"):
        assert key in d


# ------------------------------------------- Indic substring false-positive guard
def test_hindi_word_inside_longer_word_is_not_a_keyword():
    # बिल (bill) must not match inside बिल्कुल (absolutely); लॉक (lock) not inside ब्लॉक (block);
    # लिक (leak) not inside क्लिक (click).
    assert run("बिल्कुल", "बिल्कुल ठीक है").category != "billing"
    assert run("ब्लॉक", "ब्लॉक हो गया").category != "account"
    assert run("क्लिक", "मैंने लिंक पर क्लिक किया").category != "security"


def test_nukta_spellings_match():
    # ज़ typed precomposed and decomposed must both work (patterns and text are NFC-normalised)
    assert run("फर्ज़ी ईमेल", "यह फर्ज़ी ईमेल है").category == "security"


# ------------------------------------------------------- dev-set regression guard
def test_dev_set_regression_floor():
    """Not an accuracy claim: the rules were tuned on dev. This only catches regressions."""
    path = ROOT / "data" / "tickets_dev.jsonl"
    if not path.exists():
        pytest.skip("dev dataset not present")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    wrong, missed_critical = 0, 0
    for r in rows:
        res = run(r["subject"], r["message"])
        wrong += res.category != r["category"]
        if r["category"] == "security" and r["urgency"] == "urgent":
            missed_critical += not (res.category == "security" and res.urgency == "urgent" and suggest_queue(res) == "security")
    assert missed_critical == 0
    assert wrong / len(rows) <= 0.05
