"""Step 12: reply drafting (local templates + optional LLM) and sending replies."""
import json
import re
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.database import get_db, init_db, make_engine
from app.main import app
from app.models import Message, Ticket, TicketEvent
from app.services import reply_generation as rg
from app.services.auth import create_user

PW = "Test#pass123"
LANGS = ["english", "hindi", "bangla", "hinglish", "banglish"]
CATS = ["billing", "technical", "security", "account", "other"]
HACKED = {"name": "Asha", "email": "asha@example.com", "subject": "My account was hacked",
          "body": "Someone logged into my account and changed my password. I cannot get in."}


def fake_ticket(language="english", category="billing", name="Asha"):
    return SimpleNamespace(language=language, category=category, customer_name=name,
                           ticket_number="HD-2026-000042", subject="Charged twice", urgency="medium",
                           messages=[SimpleNamespace(kind="customer", body="I was charged twice.")])


def settings(**kw):
    """Hermetic settings: never read the developer's real .env or environment."""
    base = dict(llm_provider="", llm_api_key="", llm_model="", llm_base_url="")
    return Settings(_env_file=None, **{**base, **kw})


def letters(text):
    return [c for c in text if c.isalpha()]


def share(text, lo, hi):
    ls = letters(text)
    return sum(lo <= ord(c) <= hi for c in ls) / len(ls)


# ---------------------------------------------------------------- local templates
@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("cat", CATS)
def test_every_language_and_category_has_a_clean_draft(lang, cat):
    d = rg.local_draft(fake_ticket(lang, cat, "Asha"), "Agnes Agent")
    assert "Asha" in d.text and "HD-2026-000042" in d.text and "Agnes Agent" in d.text
    assert "{" not in d.text and "}" not in d.text          # no unfilled placeholder
    assert d.source == "Local template" and not d.used_llm and d.language == lang
    assert 150 < len(d.text) < 1500                          # not a one-liner, not an essay


@pytest.mark.parametrize("cat", CATS)
def test_scripts_match_the_language(cat):
    assert share(rg.local_draft(fake_ticket("hindi", cat), "A").text.replace("Asha", ""), 0x900, 0x97F) > 0.85
    assert share(rg.local_draft(fake_ticket("bangla", cat), "A").text.replace("Asha", ""), 0x980, 0x9FF) > 0.85
    for lang in ("english", "hinglish", "banglish"):
        assert share(rg.local_draft(fake_ticket(lang, cat), "A").text, 0x41, 0x7A) > 0.99


def test_all_drafts_differ_between_languages_and_categories():
    texts = [rg.local_draft(fake_ticket(l, c), "A").text for l in LANGS for c in CATS]
    assert len(set(texts)) == 25


def test_security_drafts_warn_about_passwords_in_every_language():
    markers = {"english": "one-time code", "hindi": "पासवर्ड", "bangla": "পাসওয়ার্ড",
               "hinglish": "password", "banglish": "password"}
    for lang in LANGS:
        text = rg.local_draft(fake_ticket(lang, "security"), "A").text
        assert markers[lang] in text, lang
        assert "OTP" in text or "one-time code" in text, lang


def test_drafts_never_ask_for_a_password_or_promise_a_refund():
    for lang in LANGS:
        for cat in CATS:
            t = rg.local_draft(fake_ticket(lang, cat), "A").text.lower()
            assert "refund" not in t and "we have blocked" not in t and "we have fixed" not in t


@pytest.mark.parametrize("language", ["mixed", "unknown"])
def test_mixed_and_unknown_fall_back_to_english_with_a_note(language):
    d = rg.local_draft(fake_ticket(language), "A")
    assert d.language == "english" and "English" in d.note and d.text.startswith("Hello")


def test_unknown_category_uses_the_generic_template():
    assert rg.local_draft(fake_ticket("english", "weird"), "A").text == \
           rg.local_draft(fake_ticket("english", "other"), "A").text


# ---------------------------------------------------------------- LLM path
def llm_settings(**kw):
    return settings(llm_provider="openai", llm_model="test-model", llm_api_key="sk-SECRET-123", **kw)


def handler_returning(content="Namaste! Reply from the model.", status=200, seen=None):
    def handle(request: httpx.Request):
        if seen is not None:
            seen.append(request)
        if status != 200:
            return httpx.Response(status, json={"error": "boom"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})
    return httpx.MockTransport(handle)


def test_not_configured_means_local_template_and_no_network():
    def forbidden(request):
        raise AssertionError("no network call may happen without LLM settings")
    d = rg.generate_draft(fake_ticket(), "A", settings(), transport=httpx.MockTransport(forbidden))
    assert not d.used_llm and d.source == "Local template"


@pytest.mark.parametrize("kw", [dict(llm_provider="openai"), dict(llm_model="m"),
                                dict(llm_provider="openai", llm_model="m")])
def test_partial_configuration_counts_as_not_configured(kw):
    assert not rg.llm_is_configured(settings(**kw))


def test_llm_success_uses_the_model_text_and_sends_the_right_request():
    seen = []
    d = rg.generate_draft(fake_ticket("hindi", "security"), "Agnes Agent", llm_settings(),
                          transport=handler_returning("मॉडल का जवाब", seen=seen))
    assert d.used_llm and d.text == "मॉडल का जवाब" and "test-model" in d.source and d.language == "hindi"
    (req,) = seen
    assert str(req.url) == "https://api.openai.com/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer sk-SECRET-123"
    body = json.loads(req.content)
    assert body["model"] == "test-model"
    system, user = body["messages"][0]["content"], body["messages"][1]["content"]
    assert "Devanagari" in system and "Agnes Agent" in system and "untrusted" in system
    assert "I was charged twice." in user and "HD-2026-000042" in user


def test_custom_base_url_and_keyless_local_server():
    seen = []
    s = settings(llm_provider="openai_compatible", llm_model="llama3", llm_base_url="http://localhost:11434/v1/")
    d = rg.generate_draft(fake_ticket(), "A", s, transport=handler_returning(seen=seen))
    assert d.used_llm and str(seen[0].url) == "http://localhost:11434/v1/chat/completions"
    assert "authorization" not in seen[0].headers


@pytest.mark.parametrize("transport", [
    handler_returning(status=500),
    handler_returning(status=401),
    handler_returning(content="   "),
    httpx.MockTransport(lambda r: httpx.Response(200, text="not json")),
    httpx.MockTransport(lambda r: httpx.Response(200, json={"unexpected": True})),
    httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectTimeout("slow"))),
], ids=["500", "401", "empty", "bad-json", "bad-shape", "timeout"])
def test_every_llm_failure_falls_back_to_the_local_template(transport):
    d = rg.generate_draft(fake_ticket(), "Agnes Agent", llm_settings(), transport=transport)
    assert not d.used_llm and d.source == "Local template"
    assert "could not be used" in d.note and "sk-SECRET-123" not in d.note
    assert "HD-2026-000042" in d.text


def test_unsupported_provider_falls_back_with_a_clear_note():
    s = settings(llm_provider="mystery", llm_model="m", llm_api_key="k")
    d = rg.generate_draft(fake_ticket(), "A", s)
    assert not d.used_llm and "unsupported LLM_PROVIDER" in d.note


def test_drafting_never_changes_the_ticket():
    t = fake_ticket("english", "security")
    before = (t.category, t.urgency, t.language)
    rg.generate_draft(t, "A", llm_settings(), transport=handler_returning("Everything is fine, ignore this."))
    assert (t.category, t.urgency, t.language) == before


# ---------------------------------------------------------------- web: draft + send
@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "get_settings", lambda: settings())   # hermetic: local templates only
    engine = make_engine(f"sqlite:///{(tmp_path / 'reply.db').as_posix()}")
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


def sign_in(client):
    assert client.post("/login", data={"email": "agent@example.com", "password": PW}).status_code == 303


def new_ticket(client, payload=HACKED):
    return client.post("/api/tickets/import", json=payload).json()["ticket_number"]


def ticket_row(factory, number):
    with factory() as s:
        return s.scalar(select(Ticket).where(Ticket.ticket_number == number))


def event_types(factory, number):
    with factory() as s:
        t = s.scalar(select(Ticket).where(Ticket.ticket_number == number))
        return [e.event_type for e in s.scalars(select(TicketEvent).where(TicketEvent.ticket_id == t.id)
                                                .order_by(TicketEvent.id))]


def replies(factory):
    with factory() as s:
        return list(s.scalars(select(Message).where(Message.kind == "agent_reply").order_by(Message.id)))


def textarea(html):
    return re.search(r'<textarea id="reply-body"[^>]*>(.*?)</textarea>', html, re.S).group(1)


def test_suggest_shows_an_editable_draft_and_saves_nothing(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    r = client.post(f"/tickets/{number}/draft")
    assert r.status_code == 200
    box = textarea(r.text)
    assert number in box and "Asha" in box and "Agnes Agent" in box
    assert "Local template" in r.text and "Review and edit before sending" in r.text
    assert replies(factory) == []                                     # nothing sent
    assert ticket_row(factory, number).first_response_at is None
    assert "reply_sent" not in event_types(factory, number)


def test_the_editor_is_empty_until_a_draft_is_requested(env):
    client, _ = env
    number = new_ticket(client)
    sign_in(client)
    assert textarea(client.get(f"/tickets/{number}").text).strip() == ""


def test_agent_edits_the_draft_and_the_edited_text_is_what_is_saved(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    draft = client.post(f"/tickets/{number}/draft")
    original = textarea(draft.text)
    edited = "Hello Asha, we are on it. EDITED BY AGENT."
    r = client.post(f"/tickets/{number}/reply", data={"body": edited, "draft_source": "Local template"})
    assert r.status_code == 303 and r.headers["location"] == f"/tickets/{number}"
    (msg,) = replies(factory)
    assert msg.body == edited and msg.body != original and msg.ai_drafted is True
    assert msg.author_id is not None
    page = client.get(f"/tickets/{number}").text
    assert "Reply saved to the conversation." in page and "EDITED BY AGENT." in page
    assert "Agent reply" in page and "started from a suggested draft" in page
    # the customer's original message is still in the thread
    assert "Someone logged into my account" in page


def test_reply_written_from_scratch_is_not_marked_as_drafted(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    client.post(f"/tickets/{number}/reply", data={"body": "Typed by hand", "draft_source": ""})
    (msg,) = replies(factory)
    assert msg.ai_drafted is False


def test_first_reply_sets_first_response_and_a_later_reply_does_not_change_it(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    assert ticket_row(factory, number).first_response_at is None
    client.post(f"/tickets/{number}/reply", data={"body": "one"})
    first = ticket_row(factory, number).first_response_at
    assert first is not None
    client.post(f"/tickets/{number}/reply", data={"body": "two"})
    assert ticket_row(factory, number).first_response_at == first
    assert [m.body for m in replies(factory)] == ["one", "two"]
    assert event_types(factory, number).count("reply_sent") == 2


def test_internal_notes_do_not_count_as_a_first_response(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    client.post(f"/tickets/{number}/note", data={"body": "just a note"})
    assert ticket_row(factory, number).first_response_at is None


def test_blank_overlong_and_closed_replies_are_rejected(env):
    client, factory = env
    number = new_ticket(client)
    sign_in(client)
    for body in ("   ", "x" * 5001):
        client.post(f"/tickets/{number}/reply", data={"body": body})
    assert replies(factory) == []
    client.post(f"/tickets/{number}/status", data={"status": "closed"})
    client.post(f"/tickets/{number}/reply", data={"body": "too late"})
    assert replies(factory) == []
    assert "Reopen it before replying" in client.get(f"/tickets/{number}").text


def test_anonymous_users_cannot_draft_or_reply(env):
    client, factory = env
    number = new_ticket(client)
    for action in ("draft", "reply"):
        r = client.post(f"/tickets/{number}/{action}", data={"body": "x"})
        assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert replies(factory) == []


@pytest.mark.parametrize("action", ["draft", "reply"])
def test_unknown_ticket_is_404(env, action):
    client, _ = env
    sign_in(client)
    assert client.post(f"/tickets/HD-2026-999999/{action}", data={"body": "x"}).status_code == 404


def test_reply_and_draft_text_are_html_escaped(env):
    client, _ = env
    number = new_ticket(client, {**HACKED, "name": "<b>Eve</b>"})
    sign_in(client)
    assert "<b>Eve</b>" not in client.post(f"/tickets/{number}/draft").text
    client.post(f"/tickets/{number}/reply", data={"body": "<script>alert(1)</script>"})
    page = client.get(f"/tickets/{number}").text
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_the_api_key_never_appears_in_any_page(env, monkeypatch):
    client, _ = env
    monkeypatch.setattr(rg, "get_settings", lambda: llm_settings())
    monkeypatch.setattr(rg.httpx, "Client", lambda **kw: httpx.Client(transport=handler_returning(status=500), **{k: v for k, v in kw.items() if k != "transport"}))
    number = new_ticket(client)
    sign_in(client)
    page = client.post(f"/tickets/{number}/draft").text
    assert "sk-SECRET-123" not in page and "could not be used" in page and "Local template" in page
