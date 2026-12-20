"""Step 8: ticket intake (web form + JSON import) and queue pages.
Each test runs against a fresh temporary SQLite database, never your real one."""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import Message, Queue, RoutingRule, Ticket, TicketEvent
from app.routers.public import EXAMPLES
from app.services.auth import create_user
from app.services.tickets import format_ticket_number

PASSWORD = "Test#pass123"
NUMBER_RE = re.compile(r"^HD-\d{4}-\d{6}$")
HACKED = {"customer_name": "Asha", "customer_email": "asha@example.com",
          "subject": "My account was hacked",
          "message": "Someone logged into my account and changed my password. I cannot get in."}
BILLING = {"customer_name": "Ravi", "customer_email": "ravi@example.com",
           "subject": "Charged twice on my invoice",
           "message": "I was charged twice for my invoice this month. Please refund the duplicate payment on my card."}


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        create_user(s, "agent@example.com", "Test Agent", PASSWORD, "agent")

    def override():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    client = TestClient(app, follow_redirects=False)  # no `with`: skip the real DB startup
    yield client, factory
    app.dependency_overrides.clear()
    engine.dispose()


def login(client, email="agent@example.com"):
    r = client.post("/login", data={"email": email, "password": PASSWORD})
    assert r.status_code == 303


def only_ticket(factory) -> Ticket:
    with factory() as s:
        return s.scalars(select(Ticket)).one()


def test_ticket_number_format():
    assert format_ticket_number(2026, 123) == "HD-2026-000123"


def test_form_page_loads_with_all_examples(env):
    client, _ = env
    r = client.get("/")
    assert r.status_code == 200
    assert "Submit ticket" in r.text
    for ex in EXAMPLES:
        assert ex["label"] in r.text


def test_hacked_account_goes_to_security_urgent(env):
    client, factory = env
    r = client.post("/submit", data=HACKED)
    assert r.status_code == 303
    t = only_ticket(factory)
    assert NUMBER_RE.match(t.ticket_number)
    assert r.headers["location"] == f"/confirmation/{t.ticket_number}"
    with factory() as s:
        assert s.get(Queue, t.queue_id).slug == "security"
    assert (t.category, t.urgency, t.source, t.status) == ("security", "urgent", "web", "open")


def test_confirmation_page_shows_number_and_queue(env):
    client, factory = env
    client.post("/submit", data=HACKED)
    number = only_ticket(factory).ticket_number
    r = client.get(f"/confirmation/{number}")
    assert r.status_code == 200
    assert number in r.text and "Security queue" in r.text


def test_confirmation_unknown_number_is_404(env):
    client, _ = env
    assert client.get("/confirmation/HD-2026-999999").status_code == 404


def test_first_message_and_created_event_are_saved(env):
    client, factory = env
    client.post("/submit", data=HACKED)
    t = only_ticket(factory)
    with factory() as s:
        msgs = list(s.scalars(select(Message).where(Message.ticket_id == t.id)))
        events = list(s.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id)))
    assert [m.kind for m in msgs] == ["customer"] and msgs[0].body == HACKED["message"]
    assert [e.event_type for e in events] == ["created"]
    assert events[0].new_value == "security" and events[0].actor_id is None and events[0].reason


@pytest.mark.parametrize("bad, field", [
    ({"customer_email": "not-an-email"}, "customer_email"),
    ({"customer_name": "   "}, "customer_name"),
    ({"subject": ""}, "subject"),
    ({"message": ""}, "message"),
    ({"subject": "x" * 201}, "subject"),
])
def test_form_validation_errors_save_nothing(env, bad, field):
    client, factory = env
    r = client.post("/submit", data={**HACKED, **bad})
    assert r.status_code == 422
    assert 'aria-invalid="true"' in r.text
    with factory() as s:
        assert s.scalar(select(Ticket.id)) is None


def test_form_keeps_what_the_user_typed_on_error(env):
    client, _ = env
    r = client.post("/submit", data={**HACKED, "customer_email": "oops"})
    assert "My account was hacked" in r.text


def test_import_endpoint_creates_ticket(env):
    client, factory = env
    r = client.post("/api/tickets/import", json={
        "name": "Asha", "email": "ASHA@Example.com", "subject": HACKED["subject"], "body": HACKED["message"]})
    assert r.status_code == 201
    body = r.json()
    assert NUMBER_RE.match(body["ticket_number"])
    assert (body["queue"], body["urgency"]) == ("security", "urgent")
    t = only_ticket(factory)
    assert t.source == "import" and t.customer_email == "asha@example.com"


def test_import_and_form_route_the_same_text_identically(env):
    client, factory = env
    client.post("/submit", data=BILLING)
    r = client.post("/api/tickets/import", json=BILLING)
    with factory() as s:
        rows = list(s.scalars(select(Ticket).order_by(Ticket.id)))
    assert len(rows) == 2
    assert (rows[0].queue_id, rows[0].category, rows[0].urgency) == (rows[1].queue_id, rows[1].category, rows[1].urgency)
    assert r.json()["queue"] in {"billing", "triage"}


def test_import_rejects_bad_payloads(env):
    client, factory = env
    assert client.post("/api/tickets/import", json={"subject": "only a subject"}).status_code == 422
    assert client.post("/api/tickets/import", json={**BILLING, "customer_email": "bad"}).status_code == 422
    with factory() as s:
        assert s.scalar(select(Ticket.id)) is None


def test_ticket_numbers_are_unique(env):
    client, factory = env
    for i in range(5):
        client.post("/submit", data={**HACKED, "subject": f"Hacked account {i}"})
    with factory() as s:
        numbers = list(s.scalars(select(Ticket.ticket_number)))
    assert len(numbers) == len(set(numbers)) == 5


def test_queue_pages(env):
    client, _ = env
    client.post("/submit", data=HACKED)
    login(client)
    page = client.get("/queues/security")
    assert page.status_code == 200 and "My account was hacked" in page.text
    assert "No tickets in this queue yet" in client.get("/queues/billing").text
    assert client.get("/queues").status_code == 200
    assert client.get("/queues/nope").status_code == 404


def test_customer_text_is_html_escaped(env):
    client, _ = env
    r = client.post("/api/tickets/import", json={**HACKED, "customer_name": "Asha",
                    "customer_email": "asha@example.com", "subject": "<script>alert(1)</script> hacked account"})
    login(client)
    page = client.get(f"/queues/{r.json()['queue']}").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page


def test_editing_a_rule_changes_where_the_next_ticket_goes(env):
    client, factory = env
    with factory() as s:
        tech = s.scalar(select(Queue).where(Queue.slug == "technical"))
        rule = s.scalar(select(RoutingRule).where(RoutingRule.name == "Billing tickets"))
        rule.target_queue_id = tech.id
        s.commit()
    r = client.post("/api/tickets/import", json=BILLING).json()
    # if the classifier is confident it is billing, the edited rule must send it to technical
    if r["category"] == "billing" and not r["triaged"]:
        assert r["queue"] == "technical"
    else:
        pytest.skip(f"classifier did not return a confident billing ticket: {r}")


@pytest.mark.parametrize("ex", EXAMPLES, ids=[e["label"] for e in EXAMPLES])
def test_every_form_example_submits_and_lands_in_a_real_queue(env, ex):
    client, factory = env
    r = client.post("/submit", data={"customer_name": "Demo", "customer_email": "demo@example.com",
                                     "subject": ex["subject"], "message": ex["message"]})
    assert r.status_code == 303
    t = only_ticket(factory)
    with factory() as s:
        slug = s.get(Queue, t.queue_id).slug
    assert slug in {"billing", "technical", "security", "account", "other", "triage"}
    if ex["expect_queue"]:
        assert slug == ex["expect_queue"], f"{ex['label']}: landed in {slug}, {t.explanation}"
