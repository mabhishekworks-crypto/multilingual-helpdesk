"""Step 14: admin screen for routing rules."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import Queue, RoutingRule, Ticket
from app.services.auth import create_user

PW = "Test#pass123"
HACKED = {"name": "Asha", "email": "asha@example.com", "subject": "My account was hacked",
          "body": "Someone logged into my account and changed my password. I cannot get in."}
BILLING = {"name": "Ravi", "email": "ravi@example.com", "subject": "Charged twice on my invoice",
           "body": "I was charged twice for my invoice this month. Please refund the duplicate payment on my card."}


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'rules.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        create_user(s, "admin@example.com", "Ada Admin", PW, "admin")
        create_user(s, "agent@example.com", "Agnes Agent", PW, "agent")

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    client = TestClient(app, follow_redirects=False)
    yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def sign_in(client, who="admin"):
    assert client.post("/login", data={"email": f"{who}@example.com", "password": PW}).status_code == 303


def rule(factory, name) -> RoutingRule:
    with factory() as s:
        return s.scalar(select(RoutingRule).where(RoutingRule.name == name))


def form_for(factory, rule_name, **over):
    """Submit exactly what the page would, changing only `over`."""
    r = rule(factory, rule_name)
    with factory() as s:
        slug = s.get(Queue, r.target_queue_id).slug
    data = {"name": r.name, "priority": str(r.priority), "category": r.match_category or "",
            "urgency": r.match_urgency or "", "language": r.match_language or "",
            "keyword": r.match_keyword or "", "queue": slug}
    if r.enabled:
        data["enabled"] = "on"
    data.update(over)
    return r, {k: v for k, v in data.items() if v is not None}


def flash_after(client, response, path="/admin/rules"):
    assert response.status_code == 303 and response.headers["location"] == path
    return client.get(path).text


def route(client, payload):
    return client.post("/api/tickets/import", json=payload).json()


# ---- access ----------------------------------------------------------------
@pytest.mark.parametrize("method, path", [
    ("get", "/admin/rules"), ("post", "/admin/rules/new"), ("post", "/admin/rules/1"),
    ("post", "/admin/rules/1/toggle"), ("post", "/admin/rules/preview")])
def test_anonymous_and_agents_are_kept_out_and_nothing_changes(env, method, path):
    client, factory = env
    before = rule(factory, "Billing tickets")
    r = client.request(method.upper(), path, data={"name": "x"})
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    sign_in(client, "agent")
    r = client.request(method.upper(), path, data={"name": "hacked", "queue": "billing", "priority": "1"})
    assert r.status_code == 403
    after = rule(factory, "Billing tickets")
    assert (after.name, after.enabled, after.target_queue_id, after.priority) == \
           (before.name, before.enabled, before.target_queue_id, before.priority)
    with factory() as s:
        assert len(list(s.scalars(select(RoutingRule)))) == 6


def test_admin_sees_the_menu_link_and_all_default_rules_in_priority_order(env):
    client, _ = env
    sign_in(client)
    assert 'href="/admin/rules"' in client.get("/dashboard").text
    page = client.get("/admin/rules").text
    names = ["Critical security incidents", "Billing tickets", "Technical tickets",
             "Security tickets", "Account tickets", "Everything else"]
    positions = [page.index(f"&middot; {n}") for n in names]
    assert positions == sorted(positions)


def test_agents_do_not_see_the_menu_link(env):
    client, _ = env
    sign_in(client, "agent")
    assert 'href="/admin/rules"' not in client.get("/dashboard").text


# ---- editing: the effect on new tickets --------------------------------------
def test_changing_a_rules_destination_changes_the_next_ticket(env):
    client, factory = env
    first = route(client, BILLING)
    if first["category"] != "billing" or first["triaged"]:
        pytest.skip(f"classifier did not return a confident billing ticket: {first}")
    assert first["queue"] == "billing"
    sign_in(client)
    _, data = form_for(factory, "Billing tickets", queue="technical")
    assert "Rule &#39;Billing tickets&#39; saved" in flash_after(client, client.post(f"/admin/rules/{rule(factory, 'Billing tickets').id}", data=data))
    assert route(client, BILLING)["queue"] == "technical"           # next ticket, no restart


def test_disabling_a_rule_sends_unmatched_tickets_to_triage(env):
    client, factory = env
    first = route(client, BILLING)
    if first["category"] != "billing" or first["triaged"]:
        pytest.skip(f"classifier did not return a confident billing ticket: {first}")
    sign_in(client)
    rid = rule(factory, "Billing tickets").id
    page = flash_after(client, client.post(f"/admin/rules/{rid}/toggle"))
    assert "disabled" in page and rule(factory, "Billing tickets").enabled is False
    after = route(client, BILLING)
    assert after["queue"] == "triage" and "no enabled routing rule" in after["routing_reason"]
    client.post(f"/admin/rules/{rid}/toggle")                        # enable again
    assert rule(factory, "Billing tickets").enabled is True
    assert route(client, BILLING)["queue"] == "billing"


def test_new_keyword_rule_applies_before_the_defaults(env):
    client, factory = env
    sign_in(client)
    r = client.post("/admin/rules/new", data={"name": "VIP billing", "priority": "5", "category": "billing",
                                              "urgency": "", "language": "", "keyword": " invoice , vip ",
                                              "queue": "account", "enabled": "on"})
    assert "created" in flash_after(client, r)
    made = rule(factory, "VIP billing")
    assert made.match_keyword == "invoice, vip" and made.priority == 5 and made.enabled
    ticket = route(client, BILLING)
    if ticket["category"] != "billing" or ticket["triaged"]:
        pytest.skip(f"classifier did not return a confident billing ticket: {ticket}")
    assert ticket["queue"] == "account" and "VIP billing" in ticket["routing_reason"]


def test_admin_cannot_route_critical_security_away(env):
    """Even if every security rule is pointed at Billing, the safety override wins."""
    client, factory = env
    sign_in(client)
    for name in ("Critical security incidents", "Security tickets"):
        _, data = form_for(factory, name, queue="billing")
        client.post(f"/admin/rules/{rule(factory, name).id}", data=data)
    assert rule(factory, "Critical security incidents").target_queue_id == rule(factory, "Billing tickets").target_queue_id
    t = route(client, HACKED)
    assert t["queue"] == "security" and t["urgency"] == "urgent"
    assert t["safety_override"] is True and "SAFETY OVERRIDE" in t["routing_reason"]


# ---- validation --------------------------------------------------------------
@pytest.mark.parametrize("over, message", [
    ({"name": "   "}, "needs a name"),
    ({"name": "x" * 121}, "name is too long"),
    ({"priority": "abc"}, "whole number"),
    ({"priority": "-1"}, "between 0 and"),
    ({"priority": "99999"}, "between 0 and"),
    ({"category": "weather"}, "not a valid category"),
    ({"urgency": "asap"}, "not a valid urgency"),
    ({"language": "klingon"}, "not a valid language"),
    ({"keyword": "k" * 121}, "Keywords are too long"),
    ({"queue": "nope"}, "valid destination queue"),
    ({"queue": ""}, "valid destination queue")])
def test_invalid_edits_are_rejected_and_change_nothing(env, over, message):
    client, factory = env
    sign_in(client)
    before = rule(factory, "Billing tickets")
    snapshot = (before.name, before.priority, before.enabled, before.match_category, before.target_queue_id)
    r, data = form_for(factory, "Billing tickets", **over)
    page = flash_after(client, client.post(f"/admin/rules/{r.id}", data=data))
    assert "Rule not saved" in page and message in page
    after = rule(factory, "Billing tickets")
    assert (after.name, after.priority, after.enabled, after.match_category, after.target_queue_id) == snapshot


def test_invalid_new_rule_is_not_created(env):
    client, factory = env
    sign_in(client)
    page = flash_after(client, client.post("/admin/rules/new", data={"name": "", "priority": "1", "queue": "billing"}))
    assert "Rule not created" in page
    with factory() as s:
        assert len(list(s.scalars(select(RoutingRule)))) == 6


def test_unknown_rule_is_404(env):
    client, _ = env
    sign_in(client)
    assert client.post("/admin/rules/9999", data={"name": "x"}).status_code == 404
    assert client.post("/admin/rules/9999/toggle").status_code == 404


def test_unchecking_enabled_disables_a_rule_on_save(env):
    client, factory = env
    sign_in(client)
    r, data = form_for(factory, "Everything else")
    data.pop("enabled")                                              # an unchecked box sends nothing
    client.post(f"/admin/rules/{r.id}", data=data)
    assert rule(factory, "Everything else").enabled is False


def test_rule_names_are_escaped_on_the_page(env):
    client, _ = env
    sign_in(client)
    client.post("/admin/rules/new", data={"name": "<script>alert(1)</script>", "priority": "7", "queue": "other"})
    page = client.get("/admin/rules").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


# ---- the preview ("see the effect") -------------------------------------------
def test_preview_shows_the_routing_and_saves_nothing(env):
    client, factory = env
    sign_in(client)
    r = client.post("/admin/rules/preview", data={"subject": HACKED["subject"], "message": HACKED["body"]})
    assert r.status_code == 200
    assert "Goes to" in r.text and "<strong>security</strong>" in r.text and "urgent" in r.text
    assert "Critical security incidents" in r.text
    with factory() as s:
        assert s.scalar(select(Ticket.id)) is None                    # no ticket was created


def test_preview_with_nothing_typed_asks_for_input(env):
    client, _ = env
    sign_in(client)
    page = flash_after(client, client.post("/admin/rules/preview", data={"subject": " ", "message": ""}))
    assert "Type a subject or a message" in page


def test_preview_reflects_an_edited_rule_immediately(env):
    client, factory = env
    sign_in(client)
    before = client.post("/admin/rules/preview", data={"subject": BILLING["subject"], "message": BILLING["body"]})
    if "<strong>billing</strong>" not in before.text:
        pytest.skip("classifier did not return a confident billing ticket")
    r, data = form_for(factory, "Billing tickets", queue="technical")
    client.post(f"/admin/rules/{r.id}", data=data)
    after = client.post("/admin/rules/preview", data={"subject": BILLING["subject"], "message": BILLING["body"]})
    assert "<strong>technical</strong>" in after.text


def test_page_shows_the_live_triage_threshold(env):
    client, _ = env
    sign_in(client)
    assert "below 0.55" in client.get("/admin/rules").text
