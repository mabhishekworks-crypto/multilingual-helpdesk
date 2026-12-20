from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class Queue(Base):
    __tablename__ = "queues"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(60))


class RoutingRule(Base):
    """One editable rule. A rule matches when ALL its non-empty conditions
    match. Rules are tried in ascending `priority`; the first enabled match wins.
    Admins edit these in the UI, so routing is data, not hardcoded."""
    __tablename__ = "routing_rules"
    __table_args__ = (
        CheckConstraint("priority >= 0", name="ck_rules_priority"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    priority: Mapped[int] = mapped_column(Integer, index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # Conditions (NULL = "don't care")
    match_category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    match_urgency: Mapped[str | None] = mapped_column(String(20), nullable=True)
    match_language: Mapped[str | None] = mapped_column(String(20), nullable=True)
    match_keyword: Mapped[str | None] = mapped_column(String(120), nullable=True)
    # Action
    target_queue_id: Mapped[int] = mapped_column(ForeignKey("queues.id"))
    target_queue: Mapped[Queue] = relationship()
