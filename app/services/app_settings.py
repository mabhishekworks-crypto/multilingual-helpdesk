"""Typed access to the application_settings key/value table."""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.models import AppSetting


def get_setting(session: Session, key: str, default: str | None = None) -> str | None:
    row = session.get(AppSetting, key)
    return row.value if row is not None else default


def get_float(session: Session, key: str, default: float) -> float:
    """Numeric setting; a missing or garbled value falls back to the default
    so a bad admin edit can never crash ticket intake."""
    raw = get_setting(session, key)
    try:
        return float(raw) if raw is not None else default
    except (TypeError, ValueError):
        return default


def set_setting(session: Session, key: str, value: object) -> None:
    row = session.get(AppSetting, key)
    if row is None:
        session.add(AppSetting(key=key, value=str(value)))
    else:
        row.value = str(value)
    session.flush()
