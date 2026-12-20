"""Step 9: login, sessions, roles, protected pages."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from app.database import get_db, init_db, make_engine
from app.main import DEV_SECRET, app, check_secret
from app.config import Settings
from app.models import User
from app.services.auth import (WeakPasswordError, create_user, ensure_demo_users, hash_password,
                               verify_password)

PW = "Test#pass123"


@pytest.fixture()
def env(tmp_path):
    engine = make_engine(f"sqlite:///{(tmp_path / 'auth.db').as_posix()}")
    init_db(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with factory() as s:
        create_user(s, "admin@example.com", "Ada Admin", PW, "admin")
        create_user(s, "agent@example.com", "Agnes Agent", PW, "agent")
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


def sign_in(client, email="agent@example.com", password=PW, **extra):
    return client.post("/login", data={"email": email, "password": password, **extra})


# ---- password hashing -------------------------------------------------------
def test_hash_is_not_plaintext_and_verifies():
    h = hash_password(PW)
    assert PW not in h and h.startswith("$2")
    assert verify_password(PW, h) and not verify_password("wrong-password", h)
    assert hash_password(PW) != h  # salted: same password, different hash


def test_weak_and_overlong_passwords_rejected():
    with pytest.raises(WeakPasswordError):
        hash_password("short")
    with pytest.raises(WeakPasswordError):
        hash_password("x" * 80)
    assert not verify_password("x" * 80, hash_password(PW))


def test_database_stores_only_the_hash(env):
    _, factory = env
    with factory() as s:
        for u in s.scalars(select(User)):
            assert PW not in u.password_hash


# ---- login / logout ---------------------------------------------------------
def test_login_success_opens_the_queues(env):
    client, _ = env
    r = sign_in(client)
    assert r.status_code == 303 and r.headers["location"] == "/queues"
    page = client.get("/queues")
    assert page.status_code == 200 and "Agnes Agent" in page.text


@pytest.mark.parametrize("email, password", [
    ("agent@example.com", "wrong-password"), ("nobody@example.com", PW), ("gone@example.com", PW)])
def test_bad_logins_get_the_same_generic_error(env, email, password):
    client, _ = env
    r = sign_in(client, email, password)
    assert r.status_code == 401 and "Incorrect email or password." in r.text
    assert client.get("/queues").status_code == 303  # still signed out


def test_email_is_case_insensitive(env):
    client, _ = env
    assert sign_in(client, "AGENT@Example.com").status_code == 303


def test_logout_ends_the_session(env):
    client, _ = env
    sign_in(client)
    assert client.post("/logout").status_code == 303
    assert client.get("/queues").status_code == 303


def test_deactivating_a_user_locks_out_an_open_session(env):
    client, factory = env
    sign_in(client)
    with factory() as s:
        s.scalar(select(User).where(User.email == "agent@example.com")).is_active = False
        s.commit()
    assert client.get("/queues").status_code == 303


# ---- protected pages --------------------------------------------------------
@pytest.mark.parametrize("path", ["/queues", "/queues/security", "/admin/users"])
def test_anonymous_users_are_sent_to_login(env, path):
    client, _ = env
    r = client.get(path)
    assert r.status_code == 303 and r.headers["location"] == f"/login?next={path}"


def test_login_returns_you_to_the_page_you_wanted(env):
    client, _ = env
    r = sign_in(client, next="/queues/billing")
    assert r.headers["location"] == "/queues/billing"


@pytest.mark.parametrize("target", ["https://evil.example/x", "//evil.example", "/\\evil.example", "javascript:alert(1)"])
def test_next_cannot_redirect_off_site(env, target):
    client, _ = env
    assert sign_in(client, next=target).headers["location"] == "/queues"


def test_public_pages_stay_public_and_hide_staff_info(env):
    client, _ = env
    home = client.get("/")
    assert home.status_code == 200 and "/queues/security" not in home.text
    assert client.get("/health").status_code == 200
    r = client.post("/api/tickets/import", json={"name": "A", "email": "a@example.com",
                                                 "subject": "hello", "body": "hello there"})
    assert r.status_code == 201


# ---- roles ------------------------------------------------------------------
def test_agent_cannot_open_admin_pages(env):
    client, _ = env
    sign_in(client, "agent@example.com")
    r = client.get("/admin/users")
    assert r.status_code == 403 and "do not have access" in r.text


def test_admin_can_list_staff_and_sees_the_admin_menu(env):
    client, _ = env
    sign_in(client, "admin@example.com")
    r = client.get("/admin/users")
    assert r.status_code == 200 and "agent@example.com" in r.text and "Staff accounts" in r.text


def test_agent_menu_has_no_admin_link(env):
    client, _ = env
    sign_in(client, "agent@example.com")
    assert "/admin/users" not in client.get("/queues").text


# ---- demo users + startup safety -------------------------------------------
def test_demo_users_are_created_once_and_only_in_development(env):
    _, factory = env
    with factory() as s:
        for u in s.scalars(select(User).where(User.email.in_(["admin@example.com", "agent@example.com"]))):
            s.delete(u)
        s.commit()
        made = ensure_demo_users(s, "development", {"DEMO_ADMIN_PASSWORD": "Custom#pass99"})
        assert made == ["admin@example.com", "agent@example.com"]
        admin = s.scalar(select(User).where(User.email == "admin@example.com"))
        assert verify_password("Custom#pass99", admin.password_hash)      # env override used
        assert ensure_demo_users(s, "development", {}) == []               # second run: nothing new
        with pytest.raises(RuntimeError):
            ensure_demo_users(s, "production", {})


def test_placeholder_secret_is_refused_outside_development():
    with pytest.raises(RuntimeError):
        check_secret(Settings(environment="production", secret_key=DEV_SECRET))
    check_secret(Settings(environment="production", secret_key="x" * 40))
    check_secret(Settings(environment="development", secret_key=DEV_SECRET))
