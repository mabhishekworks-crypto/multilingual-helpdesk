from datetime import datetime

from sqlalchemy import (Boolean, CheckConstraint, DateTime, Float, ForeignKey,
                        Index, String, Text)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.enums import Category, Channel, Language, MessageKind, Script, Status, Urgency
from app.models.queue import Queue
from app.models.user import User
from app.timeutils import utcnow


def _in(column: str, enum_cls) -> str:
    return f"{column} IN ({', '.join(repr(m.value) for m in enum_cls)})"


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (
        CheckConstraint(_in("status", Status), name="ck_tickets_status"),
        CheckConstraint(_in("category", Category), name="ck_tickets_category"),
        CheckConstraint(_in("urgency", Urgency), name="ck_tickets_urgency"),
        CheckConstraint(_in("language", Language), name="ck_tickets_language"),
        CheckConstraint(_in("script", Script), name="ck_tickets_script"),
        CheckConstraint(_in("source", Channel), name="ck_tickets_source"),
        Index("ix_tickets_queue_status", "queue_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_number: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(120))
    customer_email: Mapped[str] = mapped_column(String(254), index=True)
    subject: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(10), default=Channel.WEB.value)

    # --- Classification output (what the system predicted) ---
    language: Mapped[str] = mapped_column(String(10), index=True)
    script: Mapped[str] = mapped_column(String(12))
    language_confidence: Mapped[float] = mapped_column(Float)
    category: Mapped[str] = mapped_column(String(12), index=True)
    urgency: Mapped[str] = mapped_column(String(10), index=True)
    classification_confidence: Mapped[float] = mapped_column(Float)
    explanation: Mapped[str] = mapped_column(Text, default="")

    # --- Workflow ---
    status: Mapped[str] = mapped_column(String(12), default=Status.OPEN.value, index=True)
    queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"))
    assigned_to_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    queue: Mapped[Queue] = relationship()
    assigned_to: Mapped[User | None] = relationship()
    messages: Mapped[list["Message"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="Message.id")
    events: Mapped[list["TicketEvent"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan", order_by="TicketEvent.id")
    corrections: Mapped[list["AgentCorrection"]] = relationship(
        back_populates="ticket", cascade="all, delete-orphan")


class Message(Base):
    """Conversation thread entries: customer messages, agent replies and
    internal notes (notes are never shown to the customer)."""
    __tablename__ = "messages"
    __table_args__ = (
        CheckConstraint(_in("kind", MessageKind), name="ck_messages_kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    kind: Mapped[str] = mapped_column(String(15))
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    body: Mapped[str] = mapped_column(Text)
    ai_drafted: Mapped[bool] = mapped_column(Boolean, default=False)  # reply began as an AI draft
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="messages")
    author: Mapped[User | None] = relationship()


class TicketEvent(Base):
    """Audit trail: every change to queue/category/urgency/status."""
    __tablename__ = "ticket_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    event_type: Mapped[str] = mapped_column(String(30))   # e.g. "created", "rerouted", "status_changed"
    field: Mapped[str | None] = mapped_column(String(30), nullable=True)
    old_value: Mapped[str | None] = mapped_column(String(120), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)  # NULL = system
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="events")
    actor: Mapped[User | None] = relationship()


class AgentCorrection(Base):
    """Recorded when an agent overrides a system prediction. Feeds the
    routing-accuracy report."""
    __tablename__ = "agent_corrections"
    __table_args__ = (
        CheckConstraint("field IN ('queue', 'category', 'urgency')", name="ck_corrections_field"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    field: Mapped[str] = mapped_column(String(10))
    predicted_value: Mapped[str] = mapped_column(String(60))
    corrected_value: Mapped[str] = mapped_column(String(60))
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    ticket: Mapped[Ticket] = relationship(back_populates="corrections")
