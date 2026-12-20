"""Step 13: dashboard + reports. Analytics tests insert tickets directly so the
numbers do not depend on what the classifier decides."""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import Queue, Ticket, User
from app.services import analytics
from app.services import ticket_actions as actions
from app.services.auth import create_user

PW = "Test#pass123"
NOW = datetime.now(timezone.utc)
HACKED = {"name": "Asha", "email": "asha@example.com", "subject": "My account was hacked",
          "body": "Someone logged into my account and changed my password. I cannot get in."}


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'reports.db').as_posix()}")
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


_n = [0]


def add(db, *, language="english", category="billing", urgency="medium", status="open", queue="billing",
        created=NOW, first_response=None, resolved=None) -> Ticket:
    _n[0] += 1
    q = db.scalar(select(Queue).where(Queue.slug == queue))
    t = Ticket(ticket_number=f"HD-T-{_n[0]:06d}", customer_name="C", customer_email="c@example.com",
               subject="s", language=language, script="latin", language_confidence=0.9, category=category,
               urgency=urgency, classification_confidence=0.9, status=status, queue_id=q.id,
               created_at=created, updated_at=created, first_response_at=first_response, resolved_at=resolved)
    db.add(t)
    db.commit()
    return t


# ---------------------------------------------------------------- empty database
def test_empty_database_gives_zeros_and_nones_not_errors(env):
    _, factory = env
    with factory() as s:
        assert analytics.overview(s) == {"total": 0, "open": 0, "urgent_open": 0, "resolved": 0, "triage_waiting": 0}
        t = analytics.response_times(s)
        assert t["avg_first_response"] is None and t["avg_resolution"] is None and t["replied"] == 0
        c = analytics.corrections(s)
        assert c["total_corrections"] == 0 and c["fields"]["queue"]["accuracy_all"] is None
        assert all(r.pct == 0 for r in analytics.volumes(s)["language"])


def test_empty_pages_render_with_empty_states(env):
    client, _ = env
    sign_in(client)
    assert "No urgent tickets are waiting." in client.get("/dashboard").text
    page = client.get("/reports").text
    assert "No tickets yet." in page and "No corrections yet." in page


# ---------------------------------------------------------------- counts
def test_overview_counts(env):
    _, factory = env
    with factory() as s:
        add(s, urgency="urgent", queue="security")
        add(s, urgency="urgent", status="resolved", queue="security")
        add(s, status="in_progress")
        add(s, status="closed")
        add(s, queue="triage")
        add(s, queue="triage", status="resolved")
        o = analytics.overview(s)
    assert (o["total"], o["open"], o["urgent_open"], o["resolved"], o["triage_waiting"]) == (6, 3, 1, 3, 1)


def test_volumes_by_each_dimension(env):
    _, factory = env
    with factory() as s:
        add(s, language="hindi", category="account", urgency="low", queue="account")
        add(s, language="hindi", category="billing", urgency="low", queue="billing")
        add(s, language="bangla", category="billing", urgency="high", queue="billing")
        v = analytics.volumes(s)
    lang = {r.label: r.count for r in v["language"]}
    assert lang["hindi"] == 2 and lang["bangla"] == 1 and lang["english"] == 0 and sum(lang.values()) == 3
    assert {r.label: r.count for r in v["category"]}["billing"] == 2
    assert {r.label: r.count for r in v["urgency"]}["low"] == 2
    queues = {r.label: r.count for r in v["queue"]}
    assert queues["Billing"] == 2 and queues["Account"] == 1 and queues["Triage"] == 0
    assert [r.label for r in v["queue"]][0] == "Billing"                      # queue order kept
    assert round(sum(r.pct for r in v["language"])) == 100


def test_unexpected_values_still_appear(env):
    rows = analytics._rows({"klingon": 2, "english": 1}, ["english", "hindi"])
    assert [(r.label, r.count) for r in rows] == [("english", 1), ("hindi", 0), ("klingon", 2)]


# ---------------------------------------------------------------- times
def test_average_first_response_and_resolution(env):
    _, factory = env
    base = NOW - timedelta(hours=5)
    with factory() as s:
        add(s, created=base, first_response=base + timedelta(minutes=10))
        add(s, created=base, first_response=base + timedelta(minutes=30), status="resolved",
            resolved=base + timedelta(hours=2))
        add(s, created=base)                                         # open, never answered
        add(s, created=base, status="resolved", resolved=base + timedelta(hours=4))  # resolved with no reply
        t = analytics.response_times(s)
    assert t["replied"] == 2 and t["avg_first_response"] == "20m" and t["avg_first_response_seconds"] == 1200
    assert t["awaiting_reply"] == 1                                  # the resolved one is not "waiting"
    assert t["resolved_count"] == 2 and t["avg_resolution"] == "3h 00m"


# ---------------------------------------------------------------- corrections
def test_routing_accuracy_all_vs_touched(env):
    client, factory = env
    with factory() as s:
        agent = s.scalar(select(User).where(User.email == "agent@example.com"))
        a, b, c, d = (add(s, queue="security") for _ in range(4))
        t = lambda x: s.get(Ticket, x.id)
        actions.reroute(s, t(a), agent, "billing", "wrong queue")           # corrected + touched
        actions.add_note(s, t(b), agent, "looked, routing was right")      # touched, not corrected
        actions.change_status(s, t(c), agent, "in_progress")               # touched, not corrected
        c_ = analytics.corrections(s)                                      # d is untouched
    assert c_["total_tickets"] == 4 and c_["tickets_touched"] == 3 and c_["tickets_corrected"] == 1
    q = c_["fields"]["queue"]
    assert q["tickets"] == 1 and q["accuracy_all"] == pytest.approx(75.0)
    assert q["accuracy_touched"] == pytest.approx(100 * (1 - 1 / 3))
    assert c_["fields"]["category"]["accuracy_touched"] == pytest.approx(100.0)
    assert c_["pairs"][0] == {"field": "queue", "predicted": "security", "corrected": "billing", "count": 1}
    assert c_["recent"][0]["agent"] == "Agnes Agent"


def test_two_corrections_on_one_ticket_count_it_once(env):
    _, factory = env
    with factory() as s:
        agent = s.scalar(select(User).where(User.email == "agent@example.com"))
        t = add(s, queue="security")
        actions.reroute(s, s.get(Ticket, t.id), agent, "billing", "one")
        actions.reroute(s, s.get(Ticket, t.id), agent, "account", "two")
        c = analytics.corrections(s)
    assert c["total_corrections"] == 2 and c["tickets_corrected"] == 1 and c["fields"]["queue"]["tickets"] == 1


# ---------------------------------------------------------------- pages and permissions
def test_dashboard_needs_login_but_not_admin(env):
    client, _ = env
    r = client.get("/dashboard")
    assert r.status_code == 303 and r.headers["location"] == "/login?next=/dashboard"
    sign_in(client, "agent")
    assert client.get("/dashboard").status_code == 200


def test_reports_are_admin_only(env):
    client, _ = env
    r = client.get("/reports")
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    sign_in(client, "agent")
    r = client.get("/reports")
    assert r.status_code == 403 and "do not have access" in r.text
    assert 'href="/reports"' not in client.get("/dashboard").text    # no menu link for agents


def test_admin_sees_the_reports_link_and_page(env):
    client, _ = env
    sign_in(client)
    assert 'href="/reports"' in client.get("/dashboard").text
    page = client.get("/reports").text
    assert "Ticket volume" in page and "Routing corrections and accuracy" in page


def test_dashboard_lists_open_urgent_tickets_only(env):
    client, factory = env
    with factory() as s:
        keep = add(s, urgency="urgent", queue="security")
        gone = add(s, urgency="urgent", queue="security", status="resolved")
        low = add(s, urgency="low")
        keep_no, gone_no, low_no = keep.ticket_number, gone.ticket_number, low.ticket_number
    sign_in(client, "agent")
    page = client.get("/dashboard").text
    assert keep_no in page and gone_no not in page and low_no not in page


def test_a_reroute_shows_up_in_the_reports_page(env):
    """Cehpoint acceptance criterion 12: routing corrections are reflected in the reports."""
    client, _ = env
    number = client.post("/api/tickets/import", json=HACKED).json()["ticket_number"]
    sign_in(client)
    assert "No corrections yet." in client.get("/reports").text
    client.post(f"/tickets/{number}/reroute", data={"queue": "billing", "reason": "wrong team"})
    page = client.get("/reports").text
    assert "No corrections yet." not in page
    assert number in page and "security" in page and "billing" in page and "Agnes" not in page
    assert "Ada Admin" in page                                          # the admin did the reroute
    assert "Most common corrections" in page


def test_reports_page_shows_a_dash_for_unavailable_averages(env):
    client, factory = env
    with factory() as s:
        add(s)
    sign_in(client)
    page = client.get("/reports").text
    assert "Average first response" in page
    assert "<dd>&mdash; <span" in page or "<dd>— <span" in page
