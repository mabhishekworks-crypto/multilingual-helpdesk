"""Step 11: agent actions (notes, status, reroute, corrections, assignment).
Each test runs against its own temporary SQLite database."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import AgentCorrection, Message, Ticket, TicketEvent, User
from app.services import ticket_actions as actions
from app.services.auth import create_user

PW = "Test#pass123"
HACKED = {"name": "Asha", "email": "asha@example.com", "subject": "My account was hacked",
          "body": "Someone logged into my account and changed my password. I cannot get in."}


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'actions.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        create_user(s, "agent@example.com", "Agnes Agent", PW, "agent")
        create_user(s, "second@example.com", "Sam Second", PW, "agent")
        gone = create_user(s, "gone@example.com", "Former Agent", PW, "agent")
        gone.is_active = False
        s.commit()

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


def sign_in(client, email="agent@example.com"):
    assert client.post("/login", data={"email": email, "password": PW}).status_code == 303


def new_ticket(client) -> str:
    return client.post("/api/tickets/import", json=HACKED).json()["ticket_number"]


def get_ticket(factory, number) -> Ticket:
    with factory() as s:
        return s.scalar(select(Ticket).where(Ticket.ticket_number == number))


def events(factory, number, event_type=None):
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        q = select(TicketEvent).where(TicketEvent.ticket_id == t.id).order_by(TicketEvent.id)
        rows = list(s.scalars(q))
    return [e for e in rows if event_type is None or e.event_type == event_type]


def corrections(factory, number):
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        return list(s.scalars(select(AgentCorrection).where(AgentCorrection.ticket_id == t.id)
                              .order_by(AgentCorrection.id)))


def post(client, number, action, **data):
    r = client.post(f"/tickets/{number}/{action}", data=data)
    assert r.status_code == 303 and r.headers["location"] == f"/tickets/{number}"
    return client.get(f"/tickets/{number}").text   # flash shows on the next page view


def user_id(factory, email):
    with factory() as s:
        return s.scalar(select(User).where(User.email == email)).id


# ---- access control ---------------------------------------------------------
@pytest.mark.parametrize("action, data", [
    ("note", {"body": "x"}), ("status", {"status": "resolved"}),
    ("reroute", {"queue": "billing", "reason": "r"}), ("category", {"category": "billing"}),
    ("urgency", {"urgency": "low"}), ("assign", {"assignee": ""})])
def test_anonymous_users_cannot_act_and_nothing_changes(env, action, data):
    client, factory = env
    number = new_ticket(client)
    before = get_ticket(factory, number)
    r = client.post(f"/tickets/{number}/{action}", data=data)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    after = get_ticket(factory, number)
    assert (after.status, after.queue_id, after.category, after.urgency) == \
           (before.status, before.queue_id, before.category, before.urgency)
    assert len(events(factory, number)) == 1


@pytest.mark.parametrize("action", ["note", "status", "reroute", "category", "urgency", "assign"])
def test_actions_on_unknown_ticket_are_404(env, action):
    client, _ = env
    sign_in(client)
    assert client.post(f"/tickets/HD-2026-999999/{action}", data={}).status_code == 404


# ---- internal notes ---------------------------------------------------------
def test_note_is_saved_shown_and_flagged_internal(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    page = post(client, number, "note", body="Called the customer, waiting for ID.")
    assert "Internal note added." in page and "Called the customer, waiting for ID." in page
    assert "Internal note" in page and "Agnes Agent" in page
    with factory() as s:
        notes = list(s.scalars(select(Message).where(Message.kind == "internal_note")))
    assert len(notes) == 1 and notes[0].author_id == user_id(factory, "agent@example.com")


def test_note_is_never_shown_on_the_public_confirmation_page(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "note", body="SECRET-INTERNAL-TEXT")
    anon = TestClient(app, follow_redirects=False)
    assert "SECRET-INTERNAL-TEXT" not in anon.get(f"/confirmation/{number}").text


def test_blank_and_overlong_notes_are_rejected(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    assert "The note is required." in post(client, number, "note", body="   ")
    assert "too long" in post(client, number, "note", body="x" * 5001)
    with factory() as s:
        assert s.scalar(select(Message.id).where(Message.kind == "internal_note")) is None


def test_note_text_is_html_escaped(env):
    client, _ = env
    number = new_ticket(client)
    sign_in(client)
    page = post(client, number, "note", body="<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


# ---- status -----------------------------------------------------------------
def test_status_change_is_saved_and_audited(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    page = post(client, number, "status", status="in_progress", reason="Looking into it")
    assert "Status updated." in page
    assert get_ticket(factory, number).status == "in_progress"
    (e,) = events(factory, number, "status_changed")
    assert (e.field, e.old_value, e.new_value, e.reason) == ("status", "open", "in_progress", "Looking into it")
    assert e.actor_id == user_id(factory, "agent@example.com")
    assert "status changed" in page and "Agnes Agent" in page   # visible in the History table


def test_resolving_stops_the_sla_clock_and_reopening_restarts_it(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    page = post(client, number, "status", status="resolved")
    assert get_ticket(factory, number).resolved_at is not None
    assert "within SLA" in page and "Time to resolve" in page
    page = post(client, number, "status", status="open")
    assert get_ticket(factory, number).resolved_at is None
    assert "Open for" in page and "left" in page


def test_closing_also_stops_the_clock(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "status", status="closed")
    assert get_ticket(factory, number).resolved_at is not None


@pytest.mark.parametrize("bad", ["", "done", "RESOLVED", "open"])
def test_invalid_or_unchanged_status_is_rejected(env, bad):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    page = post(client, number, "status", status=bad)
    assert "Status updated." not in page
    assert get_ticket(factory, number).status == "open"
    assert events(factory, number, "status_changed") == []


# ---- reroute ----------------------------------------------------------------
def test_reroute_moves_the_ticket_and_records_history_and_correction(env):
    client, factory = env
    number = new_ticket(client)            # lands in security
    sign_in(client)
    page = post(client, number, "reroute", queue="billing", reason="Customer is really asking about a refund")
    assert "Ticket rerouted." in page
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        assert t.queue.slug == "billing"
    (e,) = events(factory, number, "rerouted")
    assert (e.field, e.old_value, e.new_value) == ("queue", "security", "billing")
    assert e.reason == "Customer is really asking about a refund"
    assert e.actor_id == user_id(factory, "agent@example.com")
    (c,) = corrections(factory, number)
    assert (c.field, c.predicted_value, c.corrected_value) == ("queue", "security", "billing")
    assert c.agent_id == user_id(factory, "agent@example.com")
    assert "rerouted" in page and "security" in page and "billing" in page   # in History
    assert number in client.get("/queues/billing").text
    assert number not in client.get("/queues/security").text


def test_reroute_requires_a_reason_and_a_different_valid_queue(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    assert "A reason for the reroute is required." in post(client, number, "reroute", queue="billing", reason="  ")
    assert "Choose a valid queue." in post(client, number, "reroute", queue="nope", reason="x")
    assert "already in the Security queue" in post(client, number, "reroute", queue="security", reason="x")
    assert get_ticket(factory, number).status == "open"
    assert events(factory, number, "rerouted") == [] and corrections(factory, number) == []
    with factory() as s:
        assert s.scalar(select(Ticket).where(Ticket.ticket_number == number)).queue.slug == "security"


def test_second_reroute_keeps_the_original_system_prediction(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "reroute", queue="billing", reason="first fix")
    post(client, number, "reroute", queue="account", reason="second fix")
    first, second = corrections(factory, number)
    assert (first.predicted_value, first.corrected_value) == ("security", "billing")
    assert (second.predicted_value, second.corrected_value) == ("security", "account")
    assert len(events(factory, number, "rerouted")) == 2


# ---- category / urgency -----------------------------------------------------
def test_category_correction_is_audited_and_does_not_move_the_ticket(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "category", category="account", reason="not a security issue")
    t = get_ticket(factory, number)
    assert t.category == "account"
    with factory() as s:
        assert s.scalar(select(Ticket).where(Ticket.ticket_number == number)).queue.slug == "security"
    (e,) = events(factory, number, "category_changed")
    assert (e.old_value, e.new_value, e.reason) == ("security", "account", "not a security issue")
    (c,) = corrections(factory, number)
    assert (c.field, c.predicted_value, c.corrected_value) == ("category", "security", "account")


def test_urgency_correction_changes_the_sla_target(env):
    client, factory = env
    number = new_ticket(client)            # urgent -> 1 h target
    sign_in(client)
    assert "1 h for urgent" in client.get(f"/tickets/{number}").text
    page = post(client, number, "urgency", urgency="low")
    assert "Urgency corrected." in page and "72 h for low" in page
    (e,) = events(factory, number, "urgency_changed")
    assert (e.old_value, e.new_value) == ("urgent", "low")
    (c,) = corrections(factory, number)
    assert (c.field, c.predicted_value, c.corrected_value) == ("urgency", "urgent", "low")


@pytest.mark.parametrize("action, field, bad", [
    ("category", "category", "billingg"), ("category", "category", ""), ("category", "category", "security"),
    ("urgency", "urgency", "critical"), ("urgency", "urgency", ""), ("urgency", "urgency", "urgent")])
def test_invalid_or_unchanged_corrections_are_rejected(env, action, field, bad):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, action, **{field: bad})
    t = get_ticket(factory, number)
    assert (t.category, t.urgency) == ("security", "urgent")
    assert corrections(factory, number) == []
    assert len(events(factory, number)) == 1


# ---- assignment -------------------------------------------------------------
def test_assign_and_unassign(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    sam = user_id(factory, "second@example.com")
    page = post(client, number, "assign", assignee=str(sam))
    assert "Assignment updated." in page and "Sam Second" in page
    assert get_ticket(factory, number).assigned_to_id == sam
    (e,) = events(factory, number, "assigned")
    assert (e.old_value, e.new_value) == (None, "Sam Second")
    post(client, number, "assign", assignee="")
    assert get_ticket(factory, number).assigned_to_id is None
    assert [(x.old_value, x.new_value) for x in events(factory, number, "assigned")][-1] == ("Sam Second", None)


@pytest.mark.parametrize("who", ["gone@example.com", "999999", "abc"])
def test_cannot_assign_to_inactive_or_unknown_users(env, who):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    value = str(user_id(factory, who)) if "@" in who else who
    assert "Choose an active staff member." in post(client, number, "assign", assignee=value)
    assert get_ticket(factory, number).assigned_to_id is None


def test_assigning_to_the_same_person_is_rejected(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "assign", assignee="")     # already unassigned
    assert events(factory, number, "assigned") == []


# ---- the page and the audit trail as a whole --------------------------------
def test_detail_page_shows_every_action_form(env):
    client, _ = env
    number = new_ticket(client)
    sign_in(client)
    page = client.get(f"/tickets/{number}").text
    for action in ("note", "status", "reroute", "category", "urgency", "assign"):
        assert f'action="/tickets/{number}/{action}"' in page


def test_flash_message_shows_once(env):
    client, _ = env
    number = new_ticket(client)
    sign_in(client)
    assert "Internal note added." in post(client, number, "note", body="hello")
    assert "Internal note added." not in client.get(f"/tickets/{number}").text


def test_full_journey_leaves_a_complete_ordered_audit_trail(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    post(client, number, "assign", assignee=str(user_id(factory, "agent@example.com")))
    post(client, number, "status", status="in_progress")
    post(client, number, "reroute", queue="account", reason="login help, not an attack")
    post(client, number, "status", status="resolved", reason="password reset sent")
    kinds = [e.event_type for e in events(factory, number)]
    assert kinds == ["created", "assigned", "status_changed", "rerouted", "status_changed"]
    assert all(e.actor_id for e in events(factory, number)[1:])


# ---- service layer directly -------------------------------------------------
def test_a_failed_action_changes_nothing_in_the_service_layer(env):
    client, factory = env
    number = new_ticket(client)
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        u = s.scalar(select(User).where(User.email == "agent@example.com"))
        with pytest.raises(actions.ActionError):
            actions.reroute(s, t, u, "billing", "")
        with pytest.raises(actions.ActionError):
            actions.change_status(s, t, u, "bogus")
        assert t.status == "open" and t.queue.slug == "security"
    assert len(events(factory, number)) == 1
