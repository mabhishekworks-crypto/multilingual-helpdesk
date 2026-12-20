"""Routing engine tests. Each test gets its own fresh SQLite file seeded with the default
queues, rules and settings, so tests never share state."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import init_db, make_engine
from app.models import Queue, RoutingRule
from app.services.app_settings import get_float, set_setting
from app.services.pipeline import analyse_ticket
from app.services.routing import rule_matches

BILLING = ("Refund please", "I cancelled my subscription last week but the refund has not arrived")
CRASH = ("App crash", "the app keeps crashing every time I open the camera feature")
RESET = ("Password reset", "I forgot my password and the reset link is not working")
THANKS = ("Thank you", "Thank you so much for solving my problem so quickly, great support!")
VAGUE = ("help", "help")
HACK = ("Help!!", "Someone hacked my account and changed my email. I cannot log in.")


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path}/test.db")
    init_db(engine)
    with Session(engine) as session:
        yield session


def queue_id(db, slug):
    return db.scalar(select(Queue.id).where(Queue.slug == slug))


def rule(db, name):
    return db.scalar(select(RoutingRule).where(RoutingRule.name == name))


def add_rule(db, name, priority, target, **conds):
    r = RoutingRule(name=name, priority=priority, target_queue_id=queue_id(db, target), **conds)
    db.add(r)
    db.commit()
    return r


# ------------------------------------------------------------ default behaviour
@pytest.mark.parametrize("ticket,queue", [
    (BILLING, "billing"), (CRASH, "technical"), (RESET, "account"), (THANKS, "other"),
    (("Mera account hack ho gaya", "kisi ne mera password badal diya"), "security"),
    (("मेरा अकाउंट हैक हो गया", "किसी ने मेरे अकाउंट से पैसे निकाल लिए हैं"), "security"),
    (("আমার অ্যাকাউন্ট হ্যাক হয়েছে", "কেউ আমার পাসওয়ার্ড বদলে দিয়েছে"), "security"),
])
def test_default_rules_route_each_category(db, ticket, queue):
    a = analyse_ticket(db, *ticket)
    assert a.routing.queue_slug == queue
    assert a.routing.queue_id == queue_id(db, queue)
    assert a.routing.reason


def test_critical_security_is_urgent_and_never_triaged(db):
    a = analyse_ticket(db, *HACK)
    assert a.classification.urgency == "urgent"
    assert a.routing.queue_slug == "security" and not a.routing.triaged


def test_low_confidence_goes_to_triage(db):
    a = analyse_ticket(db, *VAGUE)
    assert a.routing.queue_slug == "triage" and a.routing.triaged
    assert "threshold" in a.routing.reason


# ------------------------------------------------------------ live threshold
def test_changing_the_threshold_changes_routing_of_new_tickets(db):
    conf = analyse_ticket(db, *RESET).classification.confidence      # a middling-confidence ticket
    assert 0 < conf < 0.97
    set_setting(db, "triage_confidence_threshold", conf + 0.01)
    db.commit()
    assert analyse_ticket(db, *RESET).routing.queue_slug == "triage"
    set_setting(db, "triage_confidence_threshold", conf - 0.01)
    db.commit()
    assert analyse_ticket(db, *RESET).routing.queue_slug == "account"


def test_critical_security_ignores_even_a_huge_threshold(db):
    set_setting(db, "triage_confidence_threshold", 0.99)
    db.commit()
    assert analyse_ticket(db, *HACK).routing.queue_slug == "security"


def test_garbled_threshold_setting_falls_back_instead_of_crashing(db):
    set_setting(db, "triage_confidence_threshold", "not-a-number")
    db.commit()
    assert get_float(db, "triage_confidence_threshold", 0.5) == 0.5
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "billing"


# ------------------------------------------------------------ editable rules
def test_custom_rule_with_lower_priority_number_wins(db):
    add_rule(db, "VIP customers", 5, "account", match_keyword="vip")
    a = analyse_ticket(db, "Refund please VIP", BILLING[1])
    assert a.routing.queue_slug == "account"
    assert a.routing.rule_name == "VIP customers" and "VIP customers" in a.routing.reason
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "billing"      # no keyword -> default rule


def test_rule_edit_applies_to_the_next_ticket_without_restart(db):
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "billing"
    rule(db, "Billing tickets").target_queue_id = queue_id(db, "other")
    db.commit()
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "other"


def test_disabled_rule_is_skipped_and_unmatched_tickets_go_to_triage(db):
    rule(db, "Billing tickets").enabled = False
    db.commit()
    a = analyse_ticket(db, *BILLING)
    assert a.routing.queue_slug == "triage" and a.routing.triaged
    assert "no enabled routing rule" in a.routing.reason


def test_language_condition(db):
    add_rule(db, "Bangla billing", 1, "account", match_category="billing", match_language="bangla")
    bn = analyse_ticket(db, "অটো-রিনিউ বন্ধ করুন", "দয়া করে আমার সাবস্ক্রিপশনের অটোমেটিক রিনিউ বন্ধ করে দিন। টাকা কাটাতে চাই না।")
    assert bn.routing.queue_slug == "account" and bn.routing.rule_name == "Bangla billing"
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "billing"      # English billing unaffected


def test_all_conditions_must_match():
    class R:  # minimal stand-in for a RoutingRule row
        match_category, match_urgency, match_language, match_keyword = "billing", "urgent", None, None
    assert rule_matches(R, category="billing", urgency="urgent", language="english", text="x")
    assert not rule_matches(R, category="billing", urgency="low", language="english", text="x")
    assert not rule_matches(R, category="technical", urgency="urgent", language="english", text="x")


def test_keyword_is_case_insensitive_and_accepts_a_comma_list():
    class R:
        match_category = match_urgency = match_language = None
        match_keyword = "Enterprise, VIP"
    assert rule_matches(R, category="x", urgency="x", language="x", text="we are an enterprise client")
    assert rule_matches(R, category="x", urgency="x", language="x", text="vip request")
    assert not rule_matches(R, category="x", urgency="x", language="x", text="ordinary request")


# ------------------------------------------------------------ safety override
def test_safety_override_when_admin_misroutes_critical_security(db):
    rule(db, "Critical security incidents").target_queue_id = queue_id(db, "other")
    rule(db, "Security tickets").enabled = False
    db.commit()
    a = analyse_ticket(db, *HACK)
    assert a.routing.queue_slug == "security" and a.routing.safety_override
    assert "SAFETY OVERRIDE" in a.routing.reason and "other" in a.routing.reason


def test_safety_override_when_every_rule_is_disabled(db):
    for r in db.scalars(select(RoutingRule)):
        r.enabled = False
    db.commit()
    a = analyse_ticket(db, *HACK)
    assert a.routing.queue_slug == "security" and a.routing.safety_override
    assert analyse_ticket(db, *BILLING).routing.queue_slug == "triage"      # non-critical: nothing to match


def test_non_critical_security_is_not_force_routed(db):
    rule(db, "Security tickets").enabled = False
    db.commit()
    a = analyse_ticket(db, "Phishing", "I received a fake email that looks like it is from your company asking for my password")
    assert not a.classification.critical_security
    assert a.routing.queue_slug == "triage"


# ------------------------------------------------------------ read-only
def test_routing_has_no_side_effects(db):
    before = [(r.id, r.name, r.enabled, r.priority) for r in db.scalars(select(RoutingRule).order_by(RoutingRule.id))]
    for t in (BILLING, HACK, VAGUE):
        analyse_ticket(db, *t)
    assert not db.new and not db.dirty
    after = [(r.id, r.name, r.enabled, r.priority) for r in db.scalars(select(RoutingRule).order_by(RoutingRule.id))]
    assert before == after
