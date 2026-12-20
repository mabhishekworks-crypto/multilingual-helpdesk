"""Ticket classification: category, urgency, confidence, explanation.

Transparent and rule-based - no model weights, so every decision can be traced
to the words that caused it.

Pipeline
  1. normalise text (NFC, lower-case, strip zero-width joiners, squeeze repeats)
  2. CRITICAL SECURITY RULES (deterministic): hacked account, ransomware,
     unauthorised access / withdrawal, stolen credentials -> security + urgent.
     Nothing below this step (or any optional LLM) can downgrade such a ticket.
  3. CATEGORY: weighted keyword evidence per category, in all five languages
     and both scripts. Specific words weigh 3, generic words 1-1.5.
  4. URGENCY: severity cues (money lost, fully blocked, whole company affected,
     explicit urgency words) on top of a per-category baseline.
  5. CONFIDENCE: high only when the winning category has strong evidence AND a
     clear margin over the runner-up. Vague or two-topic messages score low
     and are suggested for the triage queue.

Language is used as a signal, not as a switch: the keyword lists cover every
language at once (a Hinglish ticket is full of English nouns), but an
unreliable language detection caps the confidence.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from app.enums import Category, Language, Urgency

TRIAGE_THRESHOLD = 0.5   # fallback for pure-function use; the pipeline passes the live setting
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))


# ----------------------------------------------------------------- text helpers
def normalise(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").translate(_ZERO_WIDTH).lower()
    text = re.sub(r"([a-z])\1{2,}", r"\1", text)          # nahiii -> nahi
    return re.sub(r"\s+", " ", text)


def _compile(patterns: list[str]) -> re.Pattern:
    """One alternation. Latin-starting patterns get a left word boundary so
    'ill' does not match inside 'bill'. Indic patterns match as substrings
    (Indic word boundaries are unreliable because of combining vowel signs)."""
    patterns = [unicodedata.normalize("NFC", p).translate(_ZERO_WIDTH) for p in patterns]
    # Latin patterns: left word boundary. Indic patterns: never start or end in the middle
    # of a conjunct (virama), so 'बिल' (bill) does not match inside 'बिल्कुल' (absolutely)
    # and 'लॉक' (lock) does not match inside 'ब्लॉक' (block).
    def guard(p: str) -> str:
        if re.match(r"[a-z0-9(\[]", p):
            return r"(?<![a-z0-9])" + p
        if re.match(r"[\u0900-\u09FF]", p):
            return r"(?<![\u0900-\u09FF])" + p + r"(?![\u094D\u09CD])"
        return p
    parts = [guard(p) for p in patterns]
    return re.compile("|".join(f"(?:{p})" for p in parts))


@dataclass(frozen=True)
class Rule:
    name: str
    weight: float
    regex: re.Pattern

    def find(self, text: str) -> str | None:
        m = self.regex.search(text)
        return m.group(0) if m else None


def _rules(spec: list[tuple[str, float, list[str]]]) -> list[Rule]:
    return [Rule(n, w, _compile(p)) for n, w, p in spec]


# ============================================================ 1. CRITICAL SECURITY
# A hit here means: security queue + urgent, always.
CRITICAL_SECURITY = _rules([
    ("account hacked", 1, [
        r"hack(ed|er|ers|ing)?\b", r"hijack\w*", r"compromised", r"taken over", r"took over",
        r"kabza", r"hack\s*(ho|hua|hui|kar|kiya|hoye|hoyeche|korche|koreche|kore)",
        r"हैक", r"हेक", r"कब्ज़ा", r"कब्जा", r"হ্যাক", r"হ্যাকার", r"দখল",
    ]),
    ("ransomware / files locked for ransom", 1, [
        r"ransom\w*", r"files? (are |got |were |have been )?(encrypted|locked)",
        r"encrypted my files", r"file\w* lock", r"bitcoin",
        r"रैनसम\w*", r"फिरौती", r"फ़िरौती", r"फ़?ाइल[\u0900-\u097F]* (लॉक|एन्क्रिप्ट)", r"র্যানসম\w*", r"র‍্যানসম\w*", r"ফাইল[\u0980-\u09FF]* (লক|এনক্রিপ্ট)", r"মুক্তিপণ", r"মুক্তিপন",
    ]),
    ("unauthorised access or transaction", 1, [
        r"unauthori[sz]ed", r"without (my )?(permission|consent|knowledge|authori[sz]ation)",
        r"(did not|didn't|never|not|haven't|have not) (authori[sz]e|approve|initiate)\w*",
        r"(i|we) (did not|didn't|never|have not|haven't) (make|made|do|did|perform|place|log)\w* (this|that|these|those|the|any) (payment|transaction|purchase|withdrawal|login|order|change)s?",
        r"(different|another|foreign|strange|other|unknown|unfamiliar) (country|continent|location|ip|city|region|place)", r"(signed|logged|log) ?in from (another|a different|a foreign|an unknown|some|strange|unknown)", r"someone (is )?(inside|in) (my|the|our) account", r"is (inside|in) my account", r"from (a )?country (i|where i)",
        r"(onno|ono|ek ta|ekta) desh theke", r"ochena|oporichito (login|device|jon)", r"ami kori ni|ami kori nai|ami korini|kokhono jai ni|kokhono jaini",
        r"(maine|main ne|mene|maine ne) (nahi|nhi|kabhi nahi) (kiya|kiye|ki|kari)", r"dusre desh", r"anjaan|anjan (login|device|vyakti)",
        r"আমি করিনি", r"আমি করি নি", r"কখনো যাইনি", r"কখনও যাইনি", r"অন্য দেশ", r"অচেনা", r"अपरिचित", r"मैंने नहीं (किया|की)", r"दूसरे देश", r"अनजान",
        r"unknown (login|device|person|user|access|transaction|activity)",
        r"someone (else )?(logged|has logged|accessed|is using|used|got into|entered|withdrew)",
        r"suspicious (login|activity|transaction|access)",
        r"bina (ijazat|permission|pooche|puchhe|puche|mere)", r"bina meri",
        r"kisi (ne|aur ne|dusre ne).{0,40}(login|access|use|nikal|kabza)",
        r"onumoti chhara", r"onumoti charai", r"amar (jante|jonner) na", r"ke (jeno|jano) (amar|account)",
        r"(keu|kew|kono ekjon) (amar )?(account )?e? ?(dhuke|dhukeche|dhukechhe|login korechhe|login koreche|access korechhe|access koreche|bebohar korchhe|bebohar korche)",
        r"बिना (इजाज़त|इजाजत|अनुमति|मंज़ूरी|मंजूरी|पूछे|मेरी)", r"मंज़ूरी नहीं दी", r"मंजूरी नहीं दी",
        r"अनजान (लॉगिन|डिवाइस|व्यक्ति|एक्सेस)", r"किसी (ने|और ने|दूसरे ने).{0,30}(लॉगिन|एक्सेस|इस्तेमाल|निकाल)",
        r"संदिग्ध (लॉगिन|गतिविधि|लेनदेन)",
        r"অনুমতি (ছাড়া|ছাড়াই)", r"অননুমোদিত", r"আমার অজান্তে", r"অচেনা (লগইন|ডিভাইস|ব্যক্তি)",
        r"কেউ (আমার )?(অ্যাকাউন্টে )?(ঢুকে|ঢুকেছে|লগইন করেছে|ব্যবহার করছে|ব্যবহার করেছে)", r"সন্দেহজনক (লগইন|কার্যকলাপ|লেনদেন)",
    ]),
    ("stolen credentials / account stolen", 1, [
        r"stol[ae]n", r"\bsteal\w*", r"\bstole\b", r"\bchori\b", r"\bchuri\b", r"chori ho",
        r"चोरी", r"चुरा", r"চুরি", r"চুরি",
    ]),
])

# A *worry or question* about hacking ("worried someone may hack my account") is a
# security ticket but not a confirmed incident. Deliberately narrow, because a hedge
# filter that is too eager would downgrade real incidents ("how can I recover my
# hacked account?"). It only applies when:
#   * every critical hit is the hack rule (never ransomware / unauthorised / stolen),
#   * a worry word comes BEFORE the hack word in the same sentence, and
#   * no past-tense incident wording is present anywhere in the ticket.
_WORRY_BEFORE_HACK = re.compile(
    r"(worried|worry|afraid|scared|fear|might|\bmay\b|could|what if|in case|prevent|protect|avoid)"
    r"[^.!?\n]{0,60}(hack|hijack|compromis)")
_INCIDENT_WORDING = re.compile(
    r"hacked|hijacked|compromised|taken over|took over|kabza"
    r"|hack (ho gaya|ho gayi|hua|hui|hoye geche|hoyeche|kar liya|kar diya)"
    r"|হ্যাক হয়ে|হ্যাক করে|হ্যাক হচ্ছে|हैक हो|हैक कर|कब्ज़ा|কবজা|দখল")

# ================================================================== 2. CATEGORIES
# weight 3 = specific to the category; 1-1.5 = generic words shared by several categories.
BILLING = _rules([
    ("refund", 3, [r"refund\w*", r"money back", r"रिफंड", r"रिफ़ंड", r"রিফান্ড", r"ferot", r"ফেরত", r"wapas (chahiye|karo|kar do|milega)", r"पैसे वापस", r"पैसा वापस"]),
    ("invoice / receipt", 3, [r"invoice\w*", r"receipt\w*", r"\bgst\b", r"इनवॉइस", r"इनवॉयस", r"रसीद", r"ইনভয়েস", r"রসিদ", r"\bbill\b", r"\bbills\b", r"billing", r"बिल", r"বিল"]),
    ("charged / deducted", 3, [r"charg(e|ed|es|ing)\b", r"overcharg\w*", r"deduct\w*", r"debited", r"चार्ज", r"চার্জ",
                               r"(paisa|paise|paisay|pese|rupay|rupaye) (kat|kate|kata|nikal)", r"(kat|kate|kata) (gaye|gaya|gayi|gae)",
                               r"(taka|tk|tka|poisha) (kete|kata|katche|kete)", r"kete (nise|niyeche|niyese|nilo|gese|geche|gelo)", r"katche",
                               r"पैसे (कट|कटे|काट)", r"कट गए", r"कट गये", r"कटे हैं", r"টাকা (কেটে|কাটা|কাটছে)", r"কেটে (নিয়েছে|নিয়ে|গেছে|গেল)", r"কেটেছে"]),
    ("subscription / plan / renewal", 3, [r"subscri\w*", r"renew\w*", r"auto-?pay", r"premium", r"\bplan\b", r"\bplans\b", r"membership",
                                          r"सब्सक्रिप्शन", r"रिन्यू", r"रिन्यु", r"प्लान", r"সাবস্ক্রিপশন", r"রিনিউ", r"প্ল্যান", r"প্যাকেজ"]),
    ("coupon / discount / price", 3, [r"coupon\w*", r"discount\w*", r"promo\w*", r"voucher", r"offer code", r"\bpric(e|es|ing)\b", r"\bcost\b", r"\btax\b",
                                      r"डिस्काउंट", r"कूपन", r"प्रोमो", r"क़ीमत", r"कीमत", r"ডিসকাউন্ট", r"কুপন", r"প্রোমো", r"দাম"]),
    ("payment", 1.5, [r"payment\w*", r"\bpay\b", r"\bpaid\b", r"\bpaying\b", r"checkout", r"transaction", r"\bcard\b", r"\bupi\b", r"bank", r"bhugtan",
                      r"पेमेंट", r"भुगतान", r"कार्ड", r"পেমেন্ট", r"কার্ড", r"লেনদেন"]),
    ("money words", 1.5, [r"\bmoney\b", r"\bpaisa\b", r"\bpaise\b", r"\bpaisay\b", r"\bpese\b", r"\btaka\b", r"\btk\b", r"\btka\b", r"\brupee\w*", r"\brs\.?\s?\d", r"₹",
                          r"पैसे", r"पैसा", r"रुपये", r"रुपए", r"টাকা", r"পয়সা"]),
])

TECHNICAL = _rules([
    ("error / crash / bug", 3, [r"error\w*", r"crash\w*", r"exception", r"(?<!security )\bbug\b", r"(?<!सिक्योरिटी )बग", r"(?<!সিকিউরিটি )বাগ", r"glitch\w*", r"freez\w*", r"\bfroze\b", r"hang(s|ing)?\b", r"timeout", r"timed out",
                                r"\b5\d\d\b", r"[५][०-९]{2}", r"[৫][০-৯]{2}", r"\b404\b", r"blank (page|screen)", r"white screen",
                                r"एरर", r"क्रैश", r"क्रेश", r"हैंग", r"त्रुटि", r"এরর", r"ক্র্যাশ", r"ক্রাশ", r"হ্যাং", r"ত্রুটি"]),
    ("slow / loading / stuck", 3, [r"\bslow\w*", r"\blag(s|ging|gy|ged)?\b", r"loading", r"not load\w*", r"won'?t load", r"doesn'?t load", r"load (nahi|hocche|hoy|ho)", r"takes (too )?(long|forever|ages)",
                                   r"स्लो", r"धीमा", r"धीमी", r"लोड", r"लोडिंग", r"स्क्रीन पर अटक", r"अटक", r"স্লো", r"ধীর", r"লোড", r"লোডিং", r"আটকে"]),
    ("outage / service down", 3, [r"service.{0,30}(down|band|bondho|bondh|stopped|not working|unavailable|unreachable)", r"(सर्विस|सेवा|सिस्टम).{0,25}(बंद|ठप|डाउन)", r"(সার্ভিস|সেবা|সিস্টেম).{0,25}(বন্ধ|ডাউন)", r"\bdown\b", r"outage", r"unavailable", r"not reachable", r"offline", r"server", r"सर्वर", r"সার্ভার", r"\bband ho\b", r"বন্ধ হয়ে"]),
    ("upload / download / export / sync", 3, [r"upload\w*", r"download\w*", r"export\w*", r"import\w*", r"\bsync\w*", r"attachment", r"\bpdf\b",
                                              r"अपलोड", r"डाउनलोड", r"एक्सपोर्ट", r"सिंक", r"আপলোড", r"ডাউনলোড", r"এক্সপোর্ট", r"সিঙ্ক"]),
    ("notifications", 3, [r"notification\w*", r"\bpush\b", r"नोटिफिकेशन", r"নোটিফিকেশন"]),
    ("app / website / dashboard (nouns)", 2, [r"\bapp\b", r"\bapps\b", r"website", r"dashboard", r"ऐप", r"एप ", r"वेबसाइट", r"डैशबोर्ड", r"অ্যাপ", r"ওয়েবসাইট", r"ড্যাশবোর্ড"]),
    ("page / screen / generic UI words", 1, [r"\bsite\b", r"\bpage\b", r"\bscreen\b", r"\bbutton\b", r"browser", r"\bmobile\b", r"पेज", r"स्क्रीन", r"बटन", r"ब्राउज़र", r"পেজ", r"স্ক্রিন", r"বাটন", r"ব্রাউজার"]),
    ("content missing / not appearing", 2.5, [r"shows? (nothing|no data|blank|empty)", r"nothing (shows|appears|happens|loads|is showing|comes up|comes)", r"(do|does) not (appear|show|display|load)", r"doesn'?t (appear|show|display|load)", r"never (arrive|arrives|come|comes|appear|appears|showed|showing)", r"not (showing|displaying|appearing|loading)", r"keeps? (getting )?rejected", r"keeps? (sending|rejecting|rejected)", r"(page|screen|list|dashboard) (is )?(empty|blank)", r"(reports?|orders?|data|items?|records?|timesheets?) (is |are )?(missing|gone|not there)",
                                      r"कुछ (नहीं|भी नहीं) (दिख|आ)", r"दिखता ही नहीं", r"दिख (नहीं|नही)", r"नहीं दिख", r"नहीं आती", r"नहीं आता", r"खाली है", r"पूरा खाली", r"কিছুই দেখা", r"দেখা যায় না", r"দেখা যাচ্ছে না", r"দেখাচ্ছে না", r"আসে না", r"ফাঁকা", r"খালি", r"দেখা যাচ্ছে না", r"nahi dikh", r"dikhta hi nahi", r"dikh nahi", r"aata nahi", r"khali hai", r"dekha jay na", r"dekha jacche na", r"dekhacche na", r"ashe na", r"faka"]),
    ("not working (generic)", 1, [r"not working", r"doesn'?t work", r"does not work", r"stopped working", r"nahi chal", r"kaam nahi", r"chal nahi", r"kaj korche na", r"kaj kor(e|che) na", r"hocche na",
                                  r"काम नहीं", r"चल नहीं", r"কাজ করছে না", r"কাজ করে না", r"চলছে না"]),
])

ACCOUNT = _rules([
    ("login / password / reset", 3, [r"log\s?-?in\w*", r"log\s?-?out", r"sign\s?-?in", r"sign\s?-?up", r"password\w*", r"passcode", r"\breset\w*", r"locked", r"lock(ed)? out", r"username", r"credentials?",
                                     r"लॉगिन", r"लॉग इन", r"पासवर्ड", r"रीसेट", r"लॉक", r"यूज़रनेम", r"यूजरनेम", r"লগইন", r"লগ ইন", r"পাসওয়ার্ড", r"রিসেট", r"লক", r"ইউজারনেম"]),
    ("profile / personal details", 3, [r"profile", r"email (address|id)", r"change (my )?(email|name|number|phone|address)", r"update (my )?(email|name|number|phone|address)", r"spelling", r"spelled", r"(change|update|new|wrong) (mobile|phone) number",
                                       r"प्रोफ़ाइल", r"प्रोफाइल", r"প্রোফাইল", r"badalna", r"badlana", r"bodlate", r"bodlano", r"badal(ni|na|wana|vana)",
                                       r"(email|mail|number|naam|name|address).{0,25}(badal|bodl|change|update|sudhar|theek|thik|galat|wrong|vul|bhul)", r"(badal|change|update|bodl)\w*.{0,25}(email|mail|number|naam|name|address)",
                                       r"नाम (बदल|गलत|ठीक|सुधार|की स्पेलिंग|में गलती)", r"(ईमेल|नंबर|पता|एड्रेस).{0,25}(बदल|अपडेट|चेंज|गलत)", r"(बदल|अपडेट|चेंज)\w*.{0,25}(ईमेल|नंबर|पता|एड्रेस)",
                                       r"নাম (বদল|ভুল|ঠিক|পরিবর্তন|সংশোধন|বানান)", r"নামের বানান", r"(ইমেইল|ইমেল|নম্বর|ঠিকানা).{0,25}(বদল|পরিবর্তন|চেঞ্জ|আপডেট|ভুল)", r"(বদল|পরিবর্তন|চেঞ্জ|আপডেট)\w*.{0,25}(ইমেইল|ইমেল|নম্বর|ঠিকানা)"]),
    ("delete / close / merge / duplicate", 3, [r"delet\w*", r"close (my )?account", r"deactivat\w*", r"merge\w*", r"duplicate (account|profile)s?", r"two accounts", r"2 accounts", r"remove (my )?account",
                                               r"डिलीट", r"हटा", r"मर्ज", r"दो अकाउंट", r"ডিলিট", r"মুছে", r"মার্জ", r"দুটো অ্যাকাউন্ট", r"দুইটা অ্যাকাউন্ট", r"ডুপ্লিকেট"]),
    ("team / seats / permissions", 3, [r"team member\w*", r"\bseat\w*", r"colleague\w*", r"add (a )?user", r"add (more )?users", r"\buser(s)?\b", r"permission\w*", r"\brole\b", r"\badmin\b", r"invite\w*", r"workspace",
                                       r"टीम मेंबर", r"कलीग", r"यूज़र", r"यूजर", r"টিম মেম্বার", r"কলিগ", r"ইউজার"]),
    ("account closed / looping back", 2.5, [r"account (was |got |has been )?(closed|suspended|disabled|deactivated|blocked)", r"(sends?|sending|keeps? sending|took) me back to (the )?(start|home|first|sign|login)", r"back to (the )?(start|home|first) page", r"(start|first|home) page (again|every time)", r"(barbar|baar baar|bar bar) (shuru|start|pehle|shuru page)", r"(শুরুর|প্রথম) পাতায় ফিরে", r"ফিরে যাচ্ছে", r"ferot jacche", r"ferot jachhe", r"wapas aa jata", r"wapas aa jaata", r"वापस आ जाता", r"वापस आ जाती", r"शुरुआती पेज", r"शुरुआती पृष्ठ"]),
    ("verification / access", 3, [r"verif\w*", r"\bkyc\b", r"activation", r"can'?t (log|sign|access)", r"cannot (log|sign|access)", r"unable to (log|sign|access)",
                                  r"वेरिफ", r"वेरीफ", r"ভেরিফ"]),
    ("email / name (generic)", 1, [r"\bemail\b", r"\bmail\b", r"ईमेल", r"ইমেইল", r"ইমেল"]),
    ("account (generic)", 1, [r"\baccount\b", r"\baccounts\b", r"\bacc\b", r"\bamr account\b", r"अकाउंट", r"खाता", r"अकाउन्ट", r"অ্যাকাউন্ট", r"একাউন্ট"]),
])

SECURITY = _rules([
    ("phishing / scam / fraud", 4, [r"phish\w*", r"\bscam\w*", r"fraud\w*", r"fake (email|website|site|call|mail|message|sms|link|app)", r"spoof\w*", r"impersonat\w*", r"dhokha", r"jaal(i|sazi)", r"protarona", r"protarok",
                                    r"फ़िशिंग", r"फिशिंग", r"धोखा", r"धोखाधड़ी", r"फर्जी", r"फर्ज\u093cी", r"फ\u093cर्ज\u093cी", r"फ़र्ज़ी", r"नकली", r"ফিশিং", r"প্রতারণা", r"প্রতারক", r"ভুয়া", r"জাল", r"(looks?|looking|seems?) (like|similar to) (yours|ours|your|our|the (official|company|bank))", r"look-?alike", r"asking (me )?(for )?(my )?(password|pin|otp|bank details|card details)", r"আপনাদের মতো দেখতে", r"মতো দেখতে", r"পাসওয়ার্ড চাইছে", r"আপনার মতো দেখতে", r"आपके जैसा (दिख|लग)", r"आपकी तरह (दिख|लग)", r"पासवर्ड माँग", r"पासवर्ड मांग"]),
    ("unrequested OTP / password-reset codes", 4.5, [
        r"\botp\b.{0,100}(not|never|didn'?t|bina|na chaite|chai ni|chaini|ashche|aa raha|आ रहे|आ रहा|আসছে|नहीं माँग|नहीं मांग|मांगा नहीं|চাইনি|চাই নি|बार बार|bar bar|বার বার)",
        r"(not|never|didn'?t|bina|na chaite|chai ni|chaini|नहीं माँगा|नहीं मांगा|बिना माँगे|बिना मांगे|চাইনি|চাই নি|না চাইতে).{0,100}\botp\b",
        r"ओटीपी.{0,100}(नहीं|बिना|बार बार|बार-बार)", r"(नहीं|बिना).{0,100}ओटीपी", r"ওটিপি.{0,100}(না|ছাড়া|বার বার|বারবার)", r"(না|ছাড়া).{0,100}ওটিপি",
        r"one[- ]time (password|code|pin).{0,100}(not|never|didn'?t|bar bar|bina|बार|বার)", r"वन-टाइम पासवर्ड.{0,80}(बार|नहीं|बिना)", r"ওয়ান-টাইম পাসওয়ার্ড.{0,80}(বার|না|ছাড়া)"]),
    ("two-factor / authenticator", 4, [r"two[- ]?factor", r"\b2fa\b", r"\bmfa\b", r"authenticator", r"टू-?फैक्टर", r"টু-?ফ্যাক্টর", r"দুই ধাপ", r"दो चरण"]),
    ("OTP / security settings", 1.5, [r"\botp\b", r"one[- ]time", r"security (code|key|question|setting|alert|check)",
                                          r"ओटीपी", r"टू-?फैक्टर", r"টু-?ফ্যাক্টর", r"ওটিপি", r"দুই ধাপ", r"दो चरण"]),
    ("breach / leak / vulnerability", 4.5, [r"ফাঁস", r"फ़ाँस", r"सिक्योरिटी (बग|खामी|समस्या|होल)", r"সিকিউরিটি (বাগ|ত্রুটি|সমস্যা|হোল)", r"leak\w*", r"breach\w*", r"vulnerab\w*", r"exploit\w*", r"data (leak|exposed|exposure)", r"exposed", r"secu?r+i?ty (bug|hole|flaw|issue|vulnerab\w*)", r"penetration",
                                          r"लीक", r"सुरक्षा (खामी|चूक|समस्या)", r"लिक", r"লিক", r"নিরাপত্তা (ত্রুটি|ঝুঁকি|সমস্যা)", r"দুর্বলতা"]),
    ("credential request from a sender", 4.5, [r"asking (me )?(for )?(my )?(password|pin|otp|bank details|card details)", r"(password|pin|otp|bank details|card details) (chaiche|chai|chaichhe|chaiche|maange|mangche|mangchhe)", r"পাসওয়ার্ড চাইছে", r"পাসওয়ার্ড চায়", r"पासवर্ড माँग", r"पासवर्ड माँग", r"पासवर्ड मांग", r"पासवर्ड मांगा", r"password maang", r"password mang"]),
    ("suspicious / security (generic)", 1.5, [r"suspicious", r"\bsecurity\b", r"\bsecure\b", r"\bsafe(ty)?\b", r"malware", r"virus", r"spam",
                                              r"संदिग्ध", r"सुरक्षा", r"सुरक्षित", r"সন্দেহজনক", r"সুরক্ষ", r"নিরাপত্তা", r"নিরাপদ", r"surokkh\w*", r"suraksha", r"nirapott\w*", r"sandehjanak"]),
])

OTHER = _rules([
    ("thanks (strong: the point of the message)", 3, [r"thank(s| you)?,? (you )?(so much|very much|a lot|team|for (your|the|all|helping|solving|resolving|fixing|quick|prompt|great))", r"(just|only) (wanted|want|here) to (say )?thank", r"(want|wanted) to (say )?thank",
                                  r"great (job|service|support|work)", r"appreciate (your|the|all|how|it)\b", r"(really|truly|greatly|much|so much) appreciat\w*", r"grateful", r"(dhanyavad|dhonnobad|shukriya|dhanyabad) (kehna|bolna|dena|janate|jaanate|dite|bolte)", r"(bas|sudhu|shudhu|just) (dhanyavad|dhonnobad|shukriya|thanks)",
                                  r"धन्यवाद (कहना|देना|करना)", r"शुक्रिया", r"आभार", r"ধন্যবাদ (জানাতে|দিতে|জানাতে চাই)", r"কৃতজ্ঞ", r"धन्यवाद कहना"]),
    ("thanks (politeness, weak)", 1, [r"thank\w*", r"\bthx\b", r"dhanyavad", r"dhonnobad", r"dhanyabad", r"shukriya", r"धन्यवाद", r"ধন্যবাদ"]),
    ("feedback / suggestion / feature request", 3, [r"feedback", r"suggest\w*", r"feature request", r"would be (great|nice|better|helpful)", r"i think .{0,40}(would|should)", r"it would help", r"wish (you|there|it)", r"\bidea\b",
                                                    r"सुझाव", r"फीडबैक", r"सलाह", r"পরামর্শ", r"ফিডব্যাক", r"সাজেশন", r"sujhav", r"poramorsho", r"salah"]),
    ("partnership / business enquiry", 3, [r"partner\w*", r"reseller", r"collaborat\w*", r"business proposal", r"sponsor\w*", r"advertis\w*", r"career\w*", r"\bjob\b", r"hiring", r"press\b", r"media enquiry",
                                           r"साझेदारी", r"पार्टनर", r"রিসেলার", r"অংশীদার", r"পার্টনার", r"সহযোগিতা"]),
    ("how-to / information request", 1.5, [r"how (do|can|to|should) (i|we|you)\b", r"how to\b", r"guide\b", r"tutorial", r"documentation", r"\bdocs\b", r"is there a (way|video|guide)", r"what (is|are) (your|the)",
                                         r"kaise (karu|karein|kare|banau|banaye|karte|kar sakta|kar sakte)", r"kibhabe", r"kivabe", r"kemon kore", r"\bkaise\b", r"tarika", r"gaid",
                                         r"कैसे", r"तरीका", r"गाइड", r"ट्यूटोरियल", r"কীভাবে", r"কিভাবে", r"গাইড", r"টিউটোরিয়াল"]),
    ("business hours / contact info", 3, [r"business hours", r"support hours", r"opening hours", r"working hours", r"office hours", r"what time", r"timings?\b", r"weekend", r"holidays?\b", r"contact (details|number|info)", r"\bwhere (is|are) (your|the) (office|store)",
                                          r"(support|office|customer care|helpline)( ka| ke| er)? (time|samay|somoy|timing)", r"(kitne|kis) (baje|samay|time)", r"(kon|koi|ki) (somoy|time)", r"(somoy|samay|time) (kya|ki|koto)", r"kotokkhon|koto(ta)? porjonto",
                                          r"(सपोर्ट|सहायता|ऑफिस|ऑफ़िस|कस्टमर सपोर्ट)( का| के)? (समय|टाइम)", r"किस समय", r"कितने बजे", r"समय क्या", r"वीकेंड", r"छुट्टी", r"(সাপোর্ট|অফিস|কাস্টমার সাপোর্ট)(র|ের)? (সময়|টাইম)", r"কখন", r"কয়টা", r"কোন সময়", r"ছুটি", r"উইকেন্ড"]),
    ("complaint about agent / service behaviour", 3, [r"rude\w*", r"behav\w*", r"misbehav\w*", r"impolite", r"unprofessional", r"disrespect\w*", r"complain\w* (about|against)", r"agent.{0,30}(birdudhe|biruddhe|birudhe|against|khilaf|বিরুদ্ধে)", r"(birdudhe|biruddhe|birudhe|বিরুদ্ধে).{0,20}(obhijog|abhiyog|ovijog|অভিযোগ|complaint|shikayat)", r"(obhijog|abhiyog|ovijog|shikayat)", r"\bagent\b.{0,40}(rude|shout|hung|cut|disconnect)", r"hung up", r"cut (my )?call",
                                                       r"बदतमीज़", r"बदतमीज", r"बर्ताव", r"व्यवहार", r"शिकायत", r"অভদ্র", r"দুর্ব্যবহার", r"আচরণ", r"অভিযোগ", r"badtamiz", r"durbebohar"]),
])

CATEGORY_RULES: dict[str, list[Rule]] = {
    Category.BILLING.value: BILLING,
    Category.TECHNICAL.value: TECHNICAL,
    Category.ACCOUNT.value: ACCOUNT,
    Category.SECURITY.value: SECURITY,
    Category.OTHER.value: OTHER,
}

# =================================================================== 3. URGENCY CUES
URGENCY_WORDS = _compile([
    r"urgent\w*", r"\basap\b", r"immediate\w*", r"emergency", r"right now", r"critical", r"as soon as possible", r"asap",
    r"turant", r"jaldi se jaldi", r"abhi ke abhi", r"ekhoni", r"ekhuni", r"joruri", r"tatkhanik",
    r"तुरंत", r"तत्काल", r"फौरन", r"जल्दी से जल्दी", r"अभी के अभी", r"ज़रूरी", r"जरूरी", r"इमरजेंसी",
    r"জরুরি", r"জরুরী", r"এখনই", r"এক্ষুনি", r"অবিলম্বে", r"ইমার্জেন্সি"])

# whole business / many people blocked
WIDE_IMPACT = _compile([
    r"(entire|whole|all (of )?our|everyone|all users|all employees|all staff|company[- ]wide|every (user|employee))",
    r"(poori|pura|puri|sabhi|sab) (company|team|office|service|system|kaam|log|users?)", r"hamari (poori )?(company|team)", r"hamare (sabhi|sab|saare)",
    r"amader (puro|sob|shob|pura|sokol|sakol)", r"puro (company|office|team|service)",
    r"पूरी (कंपनी|टीम|सर्विस|सेवा)", r"पूरा (ऑफिस|सिस्टम|काम)", r"हमारी पूरी", r"सभी (यूज़र|यूजर|कर्मचारी|लोग)", r"सारे (यूज़र|यूजर|कर्मचारी)",
    r"পুরো (কোম্পানি|কোম্পানী|টিম|অফিস|সার্ভিস|সিস্টেম)", r"আমাদের (পুরো|সব|সবাই)", r"সবাই", r"সব (ইউজার|কর্মচারী)"])

OUTAGE = _compile([
    r"(completely|totally|entirely|fully)? ?down\b", r"outage", r"not (accessible|available|reachable|responding)", r"unavailable", r"\bband (hai|ho gaya|ho gayi|pada|pada hai)",
    r"service (band|bondho)", r"bondho (hoye|ho)", r"(सर्विस|सेवा|सिस्टम).{0,25}(बंद|ठप|डाउन)", r"(সার্ভিস|সেবা|সিস্টেম).{0,25}(বন্ধ|ডাউন)", r"बंद (है|हैं|पड़ी|पड़ा|हो गई|हो गया)", r"(band|bondho|bondh) (hai|h\b|ache|hoye)", r"বন্ধ (আছে|হয়ে|রয়েছে)", r"পুরো বন্ধ", r"সম্পূর্ণ বন্ধ", r"বন্ধ হয়ে (আছে|গেছে)", r"ডাউন", r"आउटेज", r"पूरी तरह (बंद|ठप)", r"ठप", r"बंद पड़ा", r"बंद हो गई", r"बंद हो गया", r"डाउन"])

BLOCKED = _compile([   # something fails / cannot be done
    r"cannot", r"can'?t", r"unable", r"not able", r"won'?t", r"doesn'?t", r"does not", r"not working", r"stopped", r"fail\w*", r"broken", r"error\w*", r"crash\w*", r"stuck",
    r"not (received|activated|credited|showing|visible|reflect\w*|updated|coming)", r"nahi (ho|chal|aa|mil|khul|ban|dikh|aa raha|kar)", r"nhi (ho|chal|aa|mil)", r"kaam nahi",
    r"(hocche|korche|hoy|hoyni|pachhi|parchi|parchhi|khulche|ashche|ashchhe|ashei|dekhacche) na", r"hoyni", r"hoy ni", r"ashei na", r"ashena", r"paini", r"pai ni", r"pacchi na", r"pachchi na",
    r"नहीं (हो|चल|आ|मिल|खुल|बन|दिख|कर)", r"काम नहीं", r"बंद हो", r"अटक",
    r"(হচ্ছে|করছে|হয়|পারছি|খুলছে|আসছে|পাচ্ছি|দেখাচ্ছে|চলছে) না", r"হয়নি", r"পাইনি", r"আটকে", r"কাজ করছে না", r"ব্যর্থ"])

# money lost, or wrong money movement
MONEY_RISK = _compile([
    r"twice", r"double[- ](charge|charged|payment|deduct\w*|billing|debit\w*)", r"charged double", r"2 times", r"two times", r"duplicate\w* .{0,15}(charge|payment|deduction|billing|debit)\w*", r"(charge|payment|deduction)\w* .{0,10}duplicate", r"again and again", r"multiple (times|charges|deductions)", r"still (being )?charged",
    r"do baar", r"2 baar", r"do bar", r"baar baar (paise|paisa|kat)", r"duibar", r"2 bar", r"dui bar", r"dubar", r"bar bar (taka|kete)",
    r"दो बार", r"2 बार", r"बार बार (पैसे|कट)", r"দুইবার", r"দু'বার", r"দুবার", r"২ বার", r"বার বার (টাকা|কেটে)"])

HUGE_AMOUNT = _compile([
    r"wrong amount", r"incorrect amount", r"extra (charge|money|amount)", r"excess", r"much more", r"far more", r"huge", r"lakh", r"thousands?", r"(rs\.?|₹|inr|\$|usd|rupees?|taka|tk|টাকা|रुपये|रुपए)\s?\d{1,3}(,\d{3})+", r"\d{1,3}(,\d{3})+\s?(rs|rupees?|taka|tk|inr|usd|টাকা|रुपये|रुपए)",
    r"\b\d{1,3}[ ,]\d{3}\s?(rs|rupees?|rupaye|taka|tk|inr|usd|dollars?|টাকা|रुपये|रुपए)", r"(rs\.?|₹|\$)\s?\d{1,3}[ ,]\d{3}", r"(बड़ी|बहुत ज़्यादा|बहुत ज्यादा|भारी) (रकम|राशि)", r"বড় (অঙ্কের|অংকের|অ্যামাউন্ট)", r"(large|big|huge|massive) (amount|sum)", r"(badi|bohot badi|bahut badi|boro|onek boro) (rakam|raqam|amount|ankar|ongker)", r"[০-৯]{1,3}(,[০-৯]{3})+", r"[०-९]{1,3}(,[०-९]{3})+",
    r"galat amount", r"ghalat amount", r"zyada (paise|paisa|amount|charge|kat)", r"jyada (paise|amount|kat)", r"bahut (zyada|jyada)", r"bhul amount", r"vul amount", r"onek (taka|beshi|bishi)", r"beshi (taka|kete)", r"bishi (taka|kete)",
    r"ज़्यादा (पैसे|रकम|चार्ज|राशि)", r"ज्यादा (पैसे|रकम|चार्ज|राशि)", r"गलत (रकम|राशि|अमाउंट)", r"हज़ार", r"हजार", r"लाख",
    r"অনেক (টাকা|বেশি)", r"বেশি (টাকা|কেটে)", r"ভুল (করে )?(অনেক|টাকা|অ্যামাউন্ট)", r"হাজার", r"লাখ", r"লক্ষ"])

PAID_NOT_DELIVERED = _compile([
    r"(paid|payment|charged|deducted|debited).{0,80}(not (activated|active|received|credited|reflect\w*|updated|upgraded|working|showing|confirmed)|still (free|inactive|pending|locked|basic))",
    r"(not (activated|active|upgraded)).{0,60}(paid|payment|charged|deducted)", r"activ\w* (nahi|hoyni|hoy ni|na)",
    r"(paise|paisa|payment|taka|tk|bhugtan).{0,80}(activate|activ|active|upgrade|premium|plan).{0,40}(nahi|na\b|hoyni|hoy ni|nai)",
    r"(taka|tk|payment|paise).{0,80}(kete|kat|kata|nise|niyeche|niyese).{0,80}(hoyni|hoy ni|hoyni|free|active nai|activ\w* (hoyni|nai|na))",
    r"(पैसे|भुगतान|पेमेंट).{0,80}(एक्टिव|सक्रिय|चालू|अपग्रेड).{0,40}(नहीं|न)", r"(পেমেন্ট|টাকা).{0,80}(কেটে|কাটা).{0,80}(হয়নি|হয় নি|ফ্রি|চালু হয়নি|অ্যাক্টিভ)"])

LOW_BILLING = _compile([
    r"invoice", r"receipt", r"\bgst\b", r"tax", r"coupon\w*", r"discount\w*", r"promo\w*", r"voucher", r"\bpric(e|es|ing)\b", r"copy of", r"statement", r"quote", r"offer code",
    r"इनवॉइस", r"इनवॉयस", r"रसीद", r"डिस्काउंट", r"कूपन", r"प्रोमो", r"क़ीमत", r"कीमत", r"ইনভয়েস", r"রসিদ", r"ডিসকাউন্ট", r"কুপন", r"প্রোমো", r"দাম"])

LOW_TECH = _compile([
    r"\bslow\w*", r"\blag(s|ging|gy|ged)?\b", r"notification\w*", r"cosmetic", r"minor", r"typo", r"dark mode", r"takes (too )?long",
    r"स्लो", r"धीमा", r"धीमी", r"नोटिफिकेशन", r"স্লো", r"ধীর", r"নোটিফিকেশন"])

HIGH_TECH = _compile([
    r"\b5\d\d\b", r"[५][०-९]{2}", r"[৫][০-৯]{2}", r"internal server error", r"server error", r"checkout", r"payment (page|gateway)", r"cannot (access|open|use) (the )?(dashboard|app|site|website|service)", r"data (lost|loss|missing|gone|deleted)", r"lost (all )?(my )?data",
    r"production", r"customers? (are|cannot|can't|can not)", r"not able to (work|use)", r"since (this )?morning", r"for (hours|days|\d+ (hours|days))",
    r"डेटा (गायब|खो|डिलीट)", r"ডেটা (হারিয়ে|গায়েব|মুছে)", r"ডাটা (হারিয়ে|গায়েব)", r"kaam ruk", r"kaj atke", r"কাজ আটকে", r"काम रुक"])

ACCOUNT_ACCESS = _compile([r"\block\w*", r"log\s?-?in", r"sign\s?-?in", r"password", r"passcode", r"locked", r"lock(ed)? out", r"\breset", r"username", r"\botp\b", r"verification", r"access (my|the|your|to)",
    r"लॉगिन", r"पासवर्ड", r"लॉक", r"रीसेट", r"ओटीपी", r"লগইন", r"পাসওয়ার্ড", r"লক", r"রিসেট", r"ওটিপি", r"ঢুকতে", r"dhukte", r"dhukbo"])
ACCOUNT_BLOCKED = _compile([
    r"\block\w*", r"cannot", r"can'?t", r"unable", r"not able", r"locked", r"lock(ed)? out", r"won'?t (let|work|accept)", r"not (received|coming|arriv\w*|getting|working|accepted)", r"wrong (password|username)", r"invalid", r"incorrect", r"\bfail\w*", r"forgot", r"stuck",
    r"nahi (ho|chal|aa|mil|khul|ban|kar)", r"nhi (ho|chal|aa|mil)", r"(hocche|korche|hoy|pachhi|parchi|parchhi|khulche|ashche|ashchhe|ashei) na", r"ashei na", r"vul bol\w*", r"bhul bol\w*", r"hoyni", r"galat (bata|bol|dikha)", r"\bbhul\b",
    r"नहीं (हो|चल|आ|मिल|खुल|कर)", r"लॉक", r"गलत", r"भूल", r"(হচ্ছে|করছে|হয়|পারছি|খুলছে|আসছে|পাচ্ছি) না", r"লক", r"ভুল (বলছে|দেখাচ্ছে)", r"ভুলে গেছি", r"আসছে না"])

COMPLAINT_ANY = _compile([r"complain\w*", r"shikayat", r"obhijog|abhiyog|ovijog", r"शिकायत", r"অভিযোগ", r"rude\w*", r"behav\w*", r"misbehav\w*", r"बदतमीज", r"দুর্ব্যবহার", r"অভদ্র"])
SOMETHING_WRONG = _compile([r"(some|an|any) (issue|problem)s?", r"\bissues?\b", r"(something|kuch|kichu|kono)\s?(is |ekta |kuch )?(wrong|galat|gadbad|gondogol|problem)", r"gadbad", r"gondogol|gandagol", r"गड़बड़|गडबड", r"গোলমাল|গণ্ডগোল", r"\block"])
COMPLAINT_SERIOUS = _compile([r"rude\w*", r"shout\w*", r"hung up", r"cut (my )?call", r"abus\w*", r"harass\w*", r"बदतमीज", r"गाली", r"फोन काट", r"অভদ্র", r"গালি", r"ফোন কেটে", r"দুর্ব্যবহার"])

SECURITY_HIGH = _compile([
    r"(try|trying|tried|attempt\w*) to (log|sign|get|break|access|enter)", r"chesta (korche|kortese|korchhe)", r"dhukar chesta", r"कोशिश (कर रहा|कर रहे|कर रही)", r"চেষ্টা (করছে|করেছে)",
    r"leak\w*", r"लीक", r"ফাঁস", r"লিক", r"breach\w*", r"exposed", r"phish\w*", r"\bscam\w*", r"fraud\w*", r"fake (email|website|site|call|mail|message|sms|link|app)", r"impersonat\w*", r"spoof\w*", r"फ़िशिंग", r"फिशिंग", r"फर्ज\u093cी", r"फ\u093cर्ज\u093cी", r"फर्जी",
    r"\botp\b.{0,100}(not|never|didn'?t|bina|na chaite|chai ni|chaini|ashche|aa raha|आ रहा|আসছে|नहीं मांग|मांगा नहीं|চাইনি|চাই নি)", r"(not|never|didn'?t|bina|na chaite|chai ni|chaini|नहीं माँगा|नहीं मांगा|চাইনি|চাই নি|না চাইতে).{0,100}\botp\b",
    r"ओटीपी.{0,100}(नहीं|बिना|बार बार)", r"(नहीं|बिना).{0,100}ओटीपी", r"ওটিপি.{0,100}(না|ছাড়া|বার বার)", r"না চাইতে",
    r"unknown (number|email|sender|link)", r"संदिग्ध", r"फर्जी", r"फ़र्ज़ी", r"नकली", r"धोखा", r"ফিশিং", r"প্রতারণা", r"ভুয়া", r"সন্দেহজনক", r"জাল", r"dhokha", r"protarona", r"phishing"])

SECURITY_LOW = _compile([
    r"how (do|can|to|should)", r"enable", r"turn on", r"set ?up", r"best practice", r"recommend\w*", r"tips?\b", r"more secure", r"extra security", r"kibhabe", r"kaise", r"on korbo", r"chalu",
    r"कैसे", r"चालू", r"एनेबल", r"কীভাবে", r"কিভাবে", r"চালু", r"অন করব", r"আরও সুরক্ষিত", r"আরো সুরক্ষিত", r"aro surokkhito", r"aro surokkito"])

SECURITY_REPORT = _compile([r"vulnerab\w*", r"\bbug\b", r"security (hole|flaw|issue|bug)", r"found (a|an) (issue|flaw|hole|bug)", r"able to see (other|another|someone)", r"access(ed)? (other|another|someone else'?s?) (user|account|data)",
                            r"खामी", r"ত্রুটি", r"ক্রুটি", r"onno user", r"অন্য (ইউজার|ব্যবহারকারী)", r"दूसरे (यूज़र|यूजर|उपयोगकर्ता)"])

URGENT_ORDER = [Urgency.LOW.value, Urgency.MEDIUM.value, Urgency.HIGH.value, Urgency.URGENT.value]


def _bump(level: str, steps: int = 1) -> str:
    return URGENT_ORDER[min(URGENT_ORDER.index(level) + steps, 3)]


# ================================================================== result object
@dataclass
class ClassificationResult:
    category: str
    urgency: str
    confidence: float
    category_scores: dict[str, float]
    language: str
    script: str
    critical_security: bool = False
    needs_triage: bool = False
    reasons: list[str] = field(default_factory=list)
    threshold: float = TRIAGE_THRESHOLD

    @property
    def explanation(self) -> str:
        return "; ".join(self.reasons)

    @property
    def suggested_queue(self) -> str:
        return suggest_queue(self, self.threshold)

    def as_dict(self) -> dict:
        return {"category": self.category, "urgency": self.urgency, "confidence": round(self.confidence, 2),
                "category_scores": self.category_scores, "language": self.language, "script": self.script,
                "critical_security": self.critical_security, "needs_triage": self.needs_triage,
                "suggested_queue": self.suggested_queue, "explanation": self.explanation}


SECURITY_SIGNAL_MIN = 1.5   # security score needed to count as "security-related wording"


def has_security_signal(result: ClassificationResult) -> bool:
    """True when the ticket contains any security-related wording at all (a phishing
    lure, a 2FA question, a generic 'security' or 'safe'). Used by the fail-safe: a
    low-confidence ticket with this signal goes to Security, not Triage."""
    return result.category_scores.get(Category.SECURITY.value, 0.0) >= SECURITY_SIGNAL_MIN


def suggest_queue(result: ClassificationResult, threshold: float = TRIAGE_THRESHOLD) -> str:
    """Default queue choice, mirrored by routing.route_ticket.
    1) critical security -> security, always.
    2) low confidence but security-related wording -> security (fail-safe: a specialist
       sees it; the ticket is not left to a generic triage queue).
    3) low confidence otherwise -> triage.
    4) confident -> the predicted category."""
    if result.critical_security:
        return Category.SECURITY.value
    if result.confidence < threshold:
        return Category.SECURITY.value if has_security_signal(result) else "triage"
    return result.category


# ===================================================================== classifier
def _critical_hits(text: str) -> list[tuple[str, str]]:
    hits = []
    for rule in CRITICAL_SECURITY:
        m = rule.regex.search(text)
        if m:
            hits.append((rule.name, m.group(0)))
    return hits


SECURITY_BUG = _compile([r"secu?r+i?ty (bug|hole|flaw|issue|vulnerab\w*)", r"सिक्योरिटी (बग|खामी|होल)", r"সিকিউরিটি (বাগ|ত্রুটি|হোল)"])
SUBJECT_BOOST = 0.5   # a keyword in the subject line counts 1.5x: the subject states the topic
SECURITY_SPECIFIC = 4.0  # a security-specific rule at/above this weight (leak, phishing, unrequested OTP ...)
SECURITY_PRECEDENCE = 0.5  # ... halves account/technical evidence, since those nouns (password, website, login)
                           # naturally co-occur with security reports


def _category_scores(text: str, subject: str = "") -> tuple[dict[str, float], dict[str, list[str]]]:
    scores, evidence = {}, {}
    security_bug = bool(SECURITY_BUG.search(text))
    for cat, rules in CATEGORY_RULES.items():
        total, found = 0.0, []
        topical_max = max((v for k, v in scores.items() if k != Category.OTHER.value), default=0.0)
        for rule in rules:
            if cat == Category.TECHNICAL.value and security_bug and rule.name == "error / crash / bug":
                continue                      # "security bug" is a security report, not a software bug
            if cat == Category.OTHER.value and rule.weight <= 1.5 and topical_max >= 3.0:
                continue                      # politeness / how-to wording never outvotes a real topic
            word = rule.find(text)
            if word:
                total += rule.weight
                found.append(word)
                if subject and rule.regex.search(subject):
                    total += rule.weight * SUBJECT_BOOST
        scores[cat] = round(total, 2)
        evidence[cat] = found
    sec_strong = any(r.weight >= SECURITY_SPECIFIC and r.regex.search(text) for r in SECURITY)
    if sec_strong:
        for cat in (Category.ACCOUNT.value, Category.TECHNICAL.value):
            scores[cat] = round(scores[cat] * SECURITY_PRECEDENCE, 2)
    return scores, evidence


def _confidence(scores: dict[str, float]) -> tuple[str, float]:
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    (top_cat, top), (_, second) = ranked[0], ranked[1]
    if top <= 0:
        return Category.OTHER.value, 0.15
    margin = (top - second) / top                    # 1 = no competition, 0 = tie
    strength = min(1.0, top / 3.2)                   # weak evidence cannot be confident
    return top_cat, round(max(0.05, min(0.97, margin * strength)), 3)


def _urgency(category: str, text: str, critical: bool) -> tuple[str, str]:
    if critical:
        return Urgency.URGENT.value, "critical security indicator"

    explicit = bool(URGENCY_WORDS.search(text))
    blocked = bool(BLOCKED.search(text))
    wide = bool(WIDE_IMPACT.search(text))

    if category == Category.TECHNICAL.value:
        if wide and (OUTAGE.search(text) or blocked):
            return Urgency.URGENT.value, "service unavailable for many users"
        if HIGH_TECH.search(text):
            level, why = Urgency.HIGH.value, "serious fault (server error, data, or work blocked)"
        elif LOW_TECH.search(text) and not blocked:
            level, why = Urgency.LOW.value, "minor or intermittent problem"
        elif LOW_TECH.search(text):
            level, why = Urgency.LOW.value, "slowness / minor problem"
        else:
            level, why = Urgency.MEDIUM.value, "feature not working"
    elif category == Category.BILLING.value:
        if HUGE_AMOUNT.search(text) and (blocked or MONEY_RISK.search(text) or re.search(r"wrong|galat|ghalat|vul|ভুল|गलत", text)):
            level, why = Urgency.URGENT.value, "large or wrong amount charged"
        elif MONEY_RISK.search(text) or PAID_NOT_DELIVERED.search(text):
            level, why = Urgency.HIGH.value, "customer paid or was charged more than once without getting the service"
        elif LOW_BILLING.search(text):
            level, why = Urgency.LOW.value, "billing information request"
        else:
            level, why = Urgency.MEDIUM.value, "billing problem"
    elif category == Category.SECURITY.value:
        if SECURITY_HIGH.search(text):
            level, why = Urgency.HIGH.value, "possible exposure or phishing"
        elif SECURITY_LOW.search(text) and not SECURITY_REPORT.search(text):
            level, why = Urgency.LOW.value, "security how-to question"
        else:
            level, why = Urgency.MEDIUM.value, "security report or concern"
    elif category == Category.ACCOUNT.value:
        if ACCOUNT_ACCESS.search(text) and ACCOUNT_BLOCKED.search(text):
            level, why = Urgency.MEDIUM.value, "customer cannot get into the account"
        else:
            level, why = Urgency.LOW.value, "routine account change"
    else:  # other
        if COMPLAINT_ANY.search(text) or COMPLAINT_SERIOUS.search(text):
            level, why = Urgency.MEDIUM.value, "complaint about service or agent behaviour"
        elif blocked or SOMETHING_WRONG.search(text):
            level, why = Urgency.MEDIUM.value, "something not working, details unclear"
        else:
            level, why = Urgency.LOW.value, "no problem reported"

    if explicit and level in (Urgency.LOW.value, Urgency.MEDIUM.value):
        level, why = _bump(level), why + "; customer stressed urgency"
    return level, why


def classify(subject: str, message: str, language: str = Language.UNKNOWN.value,
             script: str = "unknown", language_confidence: float = 1.0,
             threshold: float = TRIAGE_THRESHOLD) -> ClassificationResult:
    """Classify a ticket. `language`/`script` come from language_detection.

    `threshold` is the triage confidence threshold. The ticket pipeline passes the
    live value from application_settings so classification and routing agree."""
    text = normalise(f"{subject or ''}\n{message or ''}")
    reasons: list[str] = []

    scores, evidence = _category_scores(text, normalise(subject or ""))
    critical = _critical_hits(text)
    hedged = (bool(critical) and all(n == "account hacked" for n, _ in critical)
              and bool(_WORRY_BEFORE_HACK.search(text)) and not _INCIDENT_WORDING.search(text))

    # --- deterministic critical-security override --------------------------------
    if critical and not hedged:
        reasons.append("CRITICAL SECURITY RULE: " + "; ".join(f"{n} ('{w}')" for n, w in critical))
        scores[Category.SECURITY.value] = max(scores[Category.SECURITY.value], 6.0)
        return ClassificationResult(
            category=Category.SECURITY.value, urgency=Urgency.URGENT.value, confidence=0.97,
            category_scores=scores, language=language, script=script, critical_security=True,
            needs_triage=False, reasons=reasons)

    if critical and hedged:
        scores[Category.SECURITY.value] += 3.0
        reasons.append("security terms present but phrased as a worry or question: "
                       + "; ".join(f"{n} ('{w}')" for n, w in critical))

    category, confidence = _confidence(scores)
    if evidence.get(category):
        reasons.append(f"{category} evidence: {evidence[category][:6]} (score {scores[category]})")
    runner = sorted(((c, s) for c, s in scores.items() if c != category and s > 0), key=lambda kv: -kv[1])
    if runner:
        reasons.append(f"competing: {runner[0][0]} {runner[0][1]}")
    if scores[category] <= 0:
        reasons.append("no category keywords found")

    # unreliable language detection lowers trust in keyword matching
    if language == Language.UNKNOWN.value and confidence > 0.6:
        confidence = 0.6
        reasons.append("language unknown: confidence capped")
    elif language_confidence < 0.5:
        confidence = min(confidence, 0.6)

    # Not confident enough to commit to a topic: report "other" (undetermined), keep the
    # best guess in the explanation so the triage agent still gets a head start.
    if confidence < threshold and category != Category.OTHER.value:
        reasons.append(f"best guess was {category} but confidence {confidence:.2f} is below "
                       f"{threshold}: category left as other for triage")
        category = Category.OTHER.value

    urgency, why = _urgency(category, text, False)
    if hedged:
        urgency = Urgency.HIGH.value
        why = "security worry (not a confirmed incident)"
    reasons.append(f"urgency {urgency}: {why}")

    return ClassificationResult(
        category=category, urgency=urgency, confidence=confidence, category_scores=scores,
        language=language, script=script, critical_security=False,
        needs_triage=confidence < threshold, reasons=reasons, threshold=threshold)
