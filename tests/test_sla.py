"""SLA maths. compute_sla() is pure, so every case is a fixed set of timestamps."""
from datetime import datetime, timedelta, timezone

import pytest

from app.services.sla import as_utc, compute_sla, format_duration

T0 = datetime(2026, 12, 19, 10, 0, tzinfo=timezone.utc)


def sla(urgency="urgent", hours=1, status="open", minutes_later=0, **kw):
    return compute_sla(created_at=T0, urgency=urgency, status=status, target_hours=hours,
                       now=T0 + timedelta(minutes=minutes_later), **kw)


def test_fresh_urgent_ticket_has_most_of_its_hour_left():
    r = sla(minutes_later=10)
    assert (r.state, r.label, r.overdue) == ("ok", "50m left", False)
    assert r.due_at == T0 + timedelta(hours=1) and r.age == timedelta(minutes=10)


def test_warning_when_a_quarter_or_less_remains():
    assert sla(minutes_later=45).state == "warning"        # exactly 15m of 60m left
    assert sla(minutes_later=44).state == "ok"


def test_overdue_after_the_deadline():
    r = sla(minutes_later=90)
    assert (r.state, r.label, r.overdue) == ("overdue", "Overdue by 30m", True)


def test_exactly_at_the_deadline_is_not_yet_overdue():
    assert sla(minutes_later=60).overdue is False


@pytest.mark.parametrize("urgency, hours", [("urgent", 1), ("high", 4), ("medium", 24), ("low", 72)])
def test_default_targets_from_the_brief(urgency, hours):
    r = sla(urgency=urgency, hours=hours)
    assert r.due_at == T0 + timedelta(hours=hours)


def test_target_is_configurable():
    r = sla(hours=2, minutes_later=90)
    assert r.state == "warning" and r.label == "30m left"


def test_multi_day_duration_label():
    assert sla("low", 72, minutes_later=60).label == "2d 23h left"


def test_resolved_within_sla_stops_the_clock():
    r = sla(status="resolved", minutes_later=500, resolved_at=T0 + timedelta(minutes=40))
    assert (r.state, r.stopped, r.overdue) == ("met", True, False)
    assert r.label == "Resolved in 40m (within SLA)" and r.age == timedelta(minutes=40)


def test_resolved_late_is_a_breach():
    r = sla(status="closed", resolved_at=T0 + timedelta(hours=2))
    assert (r.state, r.overdue) == ("breached", True)
    assert r.label == "Resolved in 2h 00m (missed SLA by 1h 00m)"


def test_resolved_without_timestamp_falls_back_to_updated_at():
    r = sla(status="resolved", minutes_later=500, updated_at=T0 + timedelta(minutes=20))
    assert r.state == "met" and r.age == timedelta(minutes=20)


def test_naive_database_datetimes_are_treated_as_utc():
    naive = datetime(2026, 12, 19, 10, 0)
    r = compute_sla(created_at=naive, urgency="urgent", status="open", target_hours=1,
                    now=T0 + timedelta(minutes=30))
    assert r.label == "30m left"
    assert as_utc(naive) == T0


def test_other_timezones_are_converted():
    ist = timezone(timedelta(hours=5, minutes=30))
    created = datetime(2026, 12, 19, 15, 30, tzinfo=ist)   # == 10:00 UTC
    r = compute_sla(created_at=created, urgency="urgent", status="open", target_hours=1,
                    now=T0 + timedelta(minutes=30))
    assert r.label == "30m left"


def test_clock_skew_never_gives_negative_age():
    assert sla(minutes_later=-5).age == timedelta(0)


def test_non_positive_target_is_rejected():
    with pytest.raises(ValueError):
        sla(hours=0)


@pytest.mark.parametrize("delta, text", [
    (timedelta(seconds=30), "under 1m"), (timedelta(minutes=45), "45m"),
    (timedelta(hours=2, minutes=5), "2h 05m"), (timedelta(days=1, hours=3, minutes=40), "1d 3h"),
    (timedelta(minutes=-90), "1h 30m")])
def test_format_duration(delta, text):
    assert format_duration(delta) == text
