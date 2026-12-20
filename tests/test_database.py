import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.models import (AgentCorrection, AppSetting, Message, Queue, RoutingRule,
                        Ticket, TicketEvent)
from app.seed import seed_defaults


def _ticket(db, number="HD-000001", **overrides):
    queue = db.scalar(select(Queue).where(Queue.slug == "technical"))
    data = dict(ticket_number=number, customer_name="Asha", customer_email="asha@example.com",
                subject="Login problem", language="english", script="latin",
                language_confidence=0.9, category="account", urgency="medium",
                classification_confidence=0.8, queue_id=queue.id)
    data.update(overrides)
    t = Ticket(**data)
    db.add(t)
    db.commit()
    return t


def test_all_required_tables_exist(db):
    names = set(inspect(db.get_bind()).get_table_names())
    assert {"users", "tickets", "messages", "queues", "routing_rules", "ticket_events",
            "agent_corrections", "application_settings"} <= names


def test_seed_loads_queues_rules_settings(db):
    slugs = {q.slug for q in db.scalars(select(Queue))}
    assert slugs == {"billing", "technical", "security", "account", "other", "triage"}
    assert len(db.scalars(select(RoutingRule)).all()) == 6
    keys = {s.key for s in db.scalars(select(AppSetting))}
    assert "triage_confidence_threshold" in keys and "sla_urgent_hours" in keys


def test_seed_is_idempotent(db):
    seed_defaults(db)
    seed_defaults(db)
    assert len(db.scalars(select(Queue)).all()) == 6
    assert len(db.scalars(select(RoutingRule)).all()) == 6


def test_ticket_with_thread_event_and_correction(db):
    t = _ticket(db)
    db.add_all([
        Message(ticket_id=t.id, kind="customer", body="I cannot log in"),
        Message(ticket_id=t.id, kind="internal_note", body="checking logs"),
        TicketEvent(ticket_id=t.id, event_type="created"),
        AgentCorrection(ticket_id=t.id, field="queue", predicted_value="technical",
                        corrected_value="account"),
    ])
    db.commit()
    db.refresh(t)
    assert [m.kind for m in t.messages] == ["customer", "internal_note"]
    assert len(t.events) == 1 and len(t.corrections) == 1
    assert t.queue.slug == "technical"


def test_ticket_number_must_be_unique(db):
    _ticket(db, "HD-000001")
    with pytest.raises(IntegrityError):
        _ticket(db, "HD-000001")


def test_invalid_status_is_rejected(db):
    with pytest.raises(IntegrityError):
        _ticket(db, status="banana")


def test_foreign_keys_are_enforced(db):
    with pytest.raises(IntegrityError):
        _ticket(db, queue_id=9999)
