"""Language and script detection - transparent, rule-based, no external models.

Two stages:
  1. SCRIPT: count letters per Unicode block (Devanagari / Bengali / Latin).
     This is exact and cheap, and settles Hindi-in-Devanagari and
     Bangla-in-Bengali-script almost immediately.
  2. LANGUAGE (Latin script only): Latin text is NOT automatically English.
     We score three small vocabularies - romanised Hindi, romanised Bangla,
     English function words - and compare the scores.

Key design idea: English *nouns* (account, login, payment, refund) appear in
every romanised message, so they are NOT used as evidence. Only English
function words (the, my, cannot, was ...) count as English evidence. The
Hindi/Bangla lists are likewise function words, verb forms and pronouns.

When evidence is thin the result is "unknown" (or "mixed" when two languages
compete) rather than a confident guess.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from app.enums import Language, Script

MIN_CONFIDENCE = 0.5          # below this the language is reported as "unknown"
MAX_LATIN_CONFIDENCE = 0.97   # a word list is never "certain"

# ---------------------------------------------------------------- vocabularies
# strong = distinctive (weight 2); weak = also seen elsewhere (weight 1).
# Words shared by Hindi and Bangla (ki, na, bhai, ek, nai) are deliberately absent.
HI_STRONG = set("""
mera meri mere mujhe mujhko mujhse hamara hamari humara humari aapka aapki aapke apka apki apke
nahi nahin nhi raha rahi rahe hai hain hoon tha thi hua hui hue gaya gayi gaye
kyun kyu kyon kaise kab kahan kya chahiye chahie kripya abhi bahut bohot bahot
paise paisa wapas vapas kiya kiye karo karna karke karein karen kijiye dijiye diya liya
sakta sakti sakte theek thik jaldi lekin magar aur bhi toh isliye kyunki kyuki mein hoga hogi
yeh woh kuch sabhi tum hum wala wali wale dena dene lena kal aaj
""".split())
HI_WEAK = set("ho kar ka ko ke se par pe hona mil mila sab".split())

BN_STRONG = set("""
amar amader amake ami amra apnar apnader apni tomar tomake tumi tomra
hocche hochche hoyeche hoyechhe hoyni hobe hoy hok korbo korbe korben korchi korchhi korlam korsi
korte korun korechi kore kora korle dilam diyechi diyeche dite dao
pari parchi parchhi parchina parbo parlam pacchi pachchi paini pelam
jacche jachche gechi gelo geche gelam kono keno kothay kokhon kemon kintu tai
ache achhe nei eta ota ei oi shob taka dorkar lagche lagbe lagse bhul
khulche khulbe khulte dekhte dekhchi dekhacche dekhachhe bolun bolte bolchi chai chaichi
theke jonno jonyo sathe abar ekhon ekhono tobu tahole jodi
kichu kaj korche
bolche vul obosho likhechi thikthak
""".split())
BN_WEAK = set("ar pai ni".split())
# Typical Bangla present-continuous / perfect endings, for spelling variants
# we have not listed (hocche / hochche / korchhi ...). Weight 1.5.
BN_SUFFIXES = ("cche", "chhe", "cchi", "chhi", "yeche", "yechhe", "rchi", "rchhi")

EN_WORDS = set("""
the is are was were be been am i my mine we our you your it its this that these those
can cannot can't cant not don't dont doesn't doesnt didn't didnt won't wont have has had
will would could should of in on for with from and but if when after before why how what
into about
""".split())

# Devanagari / Bengali markers used only to sanity-check an Indic-script result.
HINDI_MARKERS = {"है", "हैं", "नहीं", "मेरा", "मेरी", "मेरे", "का", "की", "के", "को", "से",
                 "में", "पर", "और", "रहा", "रही", "रहे", "हो", "कर", "गया", "गई", "था", "थी"}
MARATHI_MARKERS = {"आहे", "आहेत", "नाही", "माझा", "माझी", "माझे", "मला", "आणि", "करू", "झाले"}
BANGLA_MARKERS = {"আমার", "আপনার", "হচ্ছে", "হয়েছে", "করতে", "পারছি", "পাচ্ছি", "না", "আছে",
                  "এই", "টাকা", "আমি", "আপনি", "থেকে", "জন্য", "কিন্তু"}


# ---------------------------------------------------------------------- result
@dataclass
class LanguageResult:
    language: str
    script: str
    confidence: float
    scores: dict[str, float] = field(default_factory=dict)
    reasons: list[str] = field(default_factory=list)

    @property
    def explanation(self) -> str:
        return "; ".join(self.reasons)

    def as_dict(self) -> dict:
        return {"language": self.language, "script": self.script,
                "confidence": round(self.confidence, 2), "scores": self.scores,
                "explanation": self.explanation}


# ------------------------------------------------------------------ script step
def _char_script(ch: str) -> str | None:
    cp = ord(ch)
    if cp in (0x0964, 0x0965):                       # danda: shared punctuation
        return None
    if 0x0966 <= cp <= 0x096F or 0x09E6 <= cp <= 0x09EF:   # Indic digits
        return None
    if 0x0900 <= cp <= 0x097F:
        return "devanagari"
    if 0x0980 <= cp <= 0x09FF:
        return "bengali"
    if ch.isalpha():
        return "latin" if cp < 0x250 else "other"
    return None   # digits, punctuation, emoji, spaces


def _script_counts(text: str) -> Counter:
    return Counter(s for s in map(_char_script, text) if s)


def detect_script(text: str) -> tuple[str, dict[str, float]]:
    """Return (script, share_of_letters_per_script). 'mixed' if no script has >= 80%."""
    counts = _script_counts(unicodedata.normalize("NFC", text or ""))
    total = sum(counts.values())
    if total == 0:
        return Script.UNKNOWN.value, {}
    shares = {k: v / total for k, v in counts.items()}
    top, top_share = max(shares.items(), key=lambda kv: kv[1])
    if top == "other":
        return Script.UNKNOWN.value, shares
    if top_share >= 0.8:
        return top, shares
    return Script.MIXED.value, shares


# -------------------------------------------------------------- language step
def _words(text: str, pattern: str) -> list[str]:
    return re.findall(pattern, text)


def _score(tokens: list[str], strong: set, weak: set, suffixes: tuple = ()) -> tuple[float, list[str]]:
    """Weighted vocabulary hits. A word counts at most twice (stops spam like 'nahi nahi nahi')."""
    score, hits = 0.0, []
    for word, n in Counter(tokens).items():
        n = min(n, 2)
        if word in strong:
            score += 2 * n
        elif word in weak:
            score += 1 * n
        elif suffixes and len(word) >= 6 and word.endswith(suffixes):
            score += 1.5 * n
        else:
            continue
        hits.append(word)
    return score, hits


def _indic_script_result(text: str, script: str, shares: dict[str, float]) -> LanguageResult:
    if script == Script.DEVANAGARI.value:
        words = set(_words(text, r"[\u0900-\u097F]+"))
        hindi, marathi = len(words & HINDI_MARKERS), len(words & MARATHI_MARKERS)
        n_chars = len(_words(text, r"[\u0900-\u097F]"))
        if marathi > hindi:
            return LanguageResult(Language.UNKNOWN.value, script, 0.4,
                                  reasons=["Devanagari script but Marathi markers dominate; "
                                           "only Hindi is supported"])
        lang, markers = Language.HINDI.value, hindi
    else:
        words = set(_words(text, r"[\u0980-\u09FF]+"))
        markers = len(words & BANGLA_MARKERS)
        n_chars = len(_words(text, r"[\u0980-\u09FF]"))
        lang = Language.BANGLA.value
    conf = 0.6 if n_chars < 5 else 0.85
    if markers:
        conf += 0.1
    name = "Devanagari" if script == Script.DEVANAGARI.value else "Bengali"
    return LanguageResult(lang, script, min(conf, 0.98), reasons=[
        f"{name} script ({shares.get(script, 0):.0%} of letters)",
        f"{markers} language marker word(s) found" if markers else "no marker words (short or neutral text)"])


def _latin_result(text: str, script: str) -> LanguageResult:
    tokens = [re.sub(r"(.)\1{2,}", r"\1", t) for t in _words(text.lower(), r"[a-z']+")]  # nahiii -> nahi
    hi, hi_w = _score(tokens, HI_STRONG, HI_WEAK)
    bn, bn_w = _score(tokens, BN_STRONG, BN_WEAK, BN_SUFFIXES)
    en, en_w = _score(tokens, EN_WORDS, set())
    scores = {"hindi_romanised": hi, "bangla_romanised": bn, "english": en}
    best, total_indic = max(hi, bn), hi + bn
    n = len(tokens)

    def result(lang: str, conf: float, *reasons: str) -> LanguageResult:
        conf = round(min(conf, MAX_LATIN_CONFIDENCE), 3)
        if n <= 1:
            conf = min(conf, 0.45)          # one word is never enough evidence
        if conf < MIN_CONFIDENCE and lang != Language.MIXED.value:
            reasons = (*reasons, f"confidence below {MIN_CONFIDENCE}: reported as unknown")
            lang = Language.UNKNOWN.value
        return LanguageResult(lang, script, conf, scores, list(reasons))

    # 1) Hindi and Bangla evidence both strong and comparable -> mixed
    if hi >= 2 and bn >= 2 and min(hi, bn) / max(hi, bn) >= 0.4:
        return result(Language.MIXED.value, 0.55,
                      f"Hindi markers {hi_w} and Bangla markers {bn_w} both present")

    # 2) Romanised Indic language (English function words are common in Hinglish/Banglish,
    #    so Indic wins whenever it has >= 2 points and at least half the English score)
    if best >= 2 and best >= 0.5 * en:
        lang = Language.HINGLISH if hi >= bn else Language.BANGLISH
        words = hi_w if hi >= bn else bn_w
        share = best / total_indic
        conf = 0.40 + 0.58 * share * min(1.0, best / 4)
        return result(lang.value, conf, f"Latin script with {lang.value} markers: {words}")

    # 3) English
    if en > 0:
        conf = 0.40 + 0.58 * min(1.0, en / 4) * (en / (en + total_indic))
        return result(Language.ENGLISH.value, conf, f"English function words: {en_w}",
                      *([f"weak Indic hints ignored: {hi_w + bn_w}"] if total_indic else []))

    # 4) No function words from any list
    if total_indic == 0 and n >= 3:
        return result(Language.ENGLISH.value, 0.55,
                      "no Hindi/Bangla markers found; defaulting to English (low confidence)")
    return result(Language.UNKNOWN.value, 0.3, "too little evidence to decide")


def detect_language(text: str) -> LanguageResult:
    text = unicodedata.normalize("NFC", text or "")
    script, shares = detect_script(text)
    if script == Script.UNKNOWN.value:
        return LanguageResult(Language.UNKNOWN.value, script, 0.0, reasons=["no recognisable letters"])

    dev, ben, lat = (shares.get(k, 0.0) for k in ("devanagari", "bengali", "latin"))
    if shares.get("other", 0.0) >= 0.5:
        return LanguageResult(Language.UNKNOWN.value, Script.UNKNOWN.value, 0.0,
                              reasons=["mostly unsupported scripts"])

    # Devanagari and Bengali together: cannot pick one language
    if dev > 0 and ben > 0 and min(dev, ben) / (dev + ben) >= 0.2:
        return LanguageResult(Language.MIXED.value, Script.MIXED.value, 0.6, shares,
                              ["Devanagari and Bengali scripts both present"])

    if script in (Script.DEVANAGARI.value, Script.BENGALI.value):
        return _indic_script_result(text, script, shares)

    if script == Script.MIXED.value:
        # No single script holds 80% of the letters, so the writer switched
        # between scripts (e.g. Hindi sentence + English sentence). Report
        # "mixed" rather than guessing one language; the reasons still record
        # which Indic language the Indic part looks like.
        indic = dev + ben
        reasons = [f"no single script reaches 80% of letters (Indic {indic:.0%}, Latin {lat:.0%})"]
        if indic >= 0.5:
            dominant = Script.DEVANAGARI.value if dev >= ben else Script.BENGALI.value
            base = _indic_script_result(text, dominant, shares)
            reasons.append(f"Indic part looks like {base.language}")
        return LanguageResult(Language.MIXED.value, Script.MIXED.value, 0.65, shares, reasons)

    return _latin_result(text, Script.LATIN.value)
