"""Step 10: the agent's ticket detail page."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import Ticket
from app.services.auth import create_user

PW = "Test#pass123"
HACKED = {"customer_name": "Asha", "customer_email": "asha@example.com", "subject": "My account was hacked",
          "message": "Someone logged into my account and changed my password. I cannot get in."}


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'detail.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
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


def make_ticket(client, payload=HACKED) -> str:
    return client.post("/api/tickets/import", json=payload).json()["ticket_number"]


def sign_in(client):
    assert client.post("/login", data={"email": "agent@example.com", "password": PW}).status_code == 303


def test_anonymous_visitors_are_sent_to_login(env):
    client, _ = env
    number = make_ticket(client)
    r = client.get(f"/tickets/{number}")
    assert r.status_code == 303 and r.headers["location"] == f"/login?next=/tickets/{number}"


def test_unknown_ticket_is_404(env):
    client, _ = env
    sign_in(client)
    assert client.get("/tickets/HD-2026-999999").status_code == 404


def test_detail_page_shows_the_whole_picture(env):
    client, _ = env
    number = make_ticket(client)
    sign_in(client)
    r = client.get(f"/tickets/{number}")
    assert r.status_code == 200
    t = r.text
    assert number in t and "My account was hacked" in t
    assert "Someone logged into my account" in t                 # the conversation
    assert "Asha" in t and "asha@example.com" in t               # customer
    assert "CRITICAL SECURITY RULE" in t                         # classifier explanation
    assert "urgent" in t and "Security" in t
    assert "left" in t and "Open for" in t                       # SLA panel
    assert "created" in t and "System" in t                      # audit history row


def test_overdue_ticket_is_flagged(env):
    from datetime import datetime, timedelta, timezone
    client, factory = env
    number = make_ticket(client)
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        t.created_at = datetime.now(timezone.utc) - timedelta(hours=3)   # urgent target is 1 hour
        s.commit()
    sign_in(client)
    assert "Overdue by" in client.get(f"/tickets/{number}").text


def test_customer_text_is_escaped_and_line_breaks_kept(env):
    client, _ = env
    number = make_ticket(client, {**HACKED, "message": "<img src=x onerror=alert(1)> hacked account\nsecond line"})
    sign_in(client)
    page = client.get(f"/tickets/{number}").text
    assert "<img src=x" not in page and "&lt;img src=x" in page
    assert "hacked account\nsecond line" in page


def test_queue_table_links_to_the_ticket(env):
    client, _ = env
    number = make_ticket(client)
    sign_in(client)
    assert f'href="/tickets/{number}"' in client.get("/queues/security").text


def test_hindi_and_bangla_tickets_render(env):
    client, _ = env
    number = make_ticket(client, {"name": "Ria", "email": "ria@example.com",
                                  "subject": "আমার অ্যাকাউন্ট হ্যাক হয়ে গেছে",
                                  "body": "কেউ আমার অ্যাকাউন্টে ঢুকে পাসওয়ার্ড বদলে দিয়েছে।"})
    sign_in(client)
    page = client.get(f"/tickets/{number}").text
    assert "আমার অ্যাকাউন্ট হ্যাক হয়ে গেছে" in page and "bangla" in page
