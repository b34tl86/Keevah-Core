"""Dashboard numbers over any dates: each organisation's own days and hours, read from the call tally."""
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

import pytest

from backend.models import CallTally, CallTallyBreakdown
from backend.services import dashboard_stats, local_time
from backend.services.dashboard_stats import (
    Period,
    PeriodError,
    build_stats,
    org_days,
    parse_period,
)
from tests.conftest import make_tenant

UTC_ZONE = ZoneInfo("UTC")


@pytest.fixture
def now(monkeypatch):
    """Pin "now" (UTC) for local_time and everything built on it."""
    def pin(*args):
        moment = datetime(*args, tzinfo=UTC)
        monkeypatch.setattr(local_time, "_now", lambda: moment)
        return moment
    return pin


def _tenant(db, name, zone="UTC"):
    tenant = make_tenant(db, name=name, subdomain=name.lower().replace(" ", "-"))
    tenant.time_zone = zone
    db.commit()
    return tenant


def _tally(db, tenant, day, hour, *, completed=0, transferred=0, voicemail=0, abandoned=0, seconds=0,
           after_hours=0):
    db.add(CallTally(tenant_id=tenant.id, local_date=day, hour=hour,
                     calls=completed + transferred + voicemail + abandoned, completed=completed,
                     transferred=transferred, voicemail=voicemail, abandoned=abandoned, seconds=seconds,
                     after_hours=after_hours))
    db.commit()


def _today():
    return Period("today", None, None)


# ------------------------------------------------------------------ periods

def test_presets_resolve_to_each_organisations_own_days():
    t = date(2026, 10, 24)
    assert org_days(Period("today", None, None), t) == (t, t)
    assert org_days(Period("yesterday", None, None), t) == (date(2026, 10, 23), date(2026, 10, 23))
    assert org_days(Period("7d", None, None), t) == (date(2026, 10, 18), t)
    assert org_days(Period("30d", None, None), t) == (date(2026, 9, 25), t)
    assert org_days(Period(None, date(2026, 10, 1), date(2026, 10, 5)), t) == (date(2026, 10, 1), date(2026, 10, 5))


def test_no_dates_means_today():
    assert parse_period(None, None, None, date(2026, 10, 24)) == Period("today", None, None)


@pytest.mark.parametrize(("range_", "date_from", "date_to", "field"), [
    ("week", None, None, "range"),
    (None, date(2026, 10, 1), None, "to"),
    (None, None, date(2026, 10, 1), "from"),
    (None, date(2026, 10, 10), date(2026, 10, 1), "to"),
    (None, date(2026, 10, 1), date(2026, 10, 25), "to"),
    (None, date(2025, 10, 22), date(2026, 10, 24), "from"),
])
def test_bad_periods_are_refused_on_the_right_field(range_, date_from, date_to, field):
    with pytest.raises(PeriodError) as caught:
        parse_period(range_, date_from, date_to, date(2026, 10, 24))
    assert caught.value.field == field and caught.value.message


def test_a_year_of_dates_is_allowed():
    period = parse_period(None, date(2025, 10, 24), date(2026, 10, 24), date(2026, 10, 24))  # 366 days
    assert (period.date_from, period.date_to) == (date(2025, 10, 24), date(2026, 10, 24))


# ------------------------------------------------------------------ numbers

def test_totals_follow_the_definitions(db, now):
    now(2026, 10, 24, 18)
    acme = _tenant(db, "Acme")
    _tally(db, acme, date(2026, 10, 24), 9, completed=2, transferred=1, voicemail=1, abandoned=1, seconds=600)
    stats = build_stats(db, [acme], _today(), UTC_ZONE)
    assert stats.totals.model_dump() == {"calls": 5, "handled": 4, "abandoned": 1, "seconds": 600,
                                          "average_seconds": 120}
    assert stats.outcomes.model_dump() == {"completed": 2, "transferred": 1, "voicemail": 1, "abandoned": 1}


def test_each_organisation_counts_its_own_today(db, now):
    now(2026, 10, 24, 22, 30)
    dubai = _tenant(db, "Dubai Co", "Asia/Dubai")  # already 25 October there
    london = _tenant(db, "London Co", "Europe/London")
    _tally(db, dubai, date(2026, 10, 25), 1, completed=1)
    _tally(db, london, date(2026, 10, 24), 23, completed=1)
    _tally(db, dubai, date(2026, 10, 24), 23, completed=1)  # Dubai's yesterday: not today
    stats = build_stats(db, [dubai, london], _today(), UTC_ZONE)
    assert stats.totals.calls == 2
    assert sum(sum(b.counts.values()) for b in stats.buckets) == stats.totals.calls
    assert stats.includes_today is True


def test_today_is_compared_with_yesterday_by_this_hour(db, now):
    now(2026, 10, 24, 9, 30)
    acme = _tenant(db, "Acme")
    _tally(db, acme, date(2026, 10, 23), 8, completed=1)
    _tally(db, acme, date(2026, 10, 23), 15, completed=1)  # later in the day than now: not compared yet
    _tally(db, acme, date(2026, 10, 24), 9, completed=1)
    stats = build_stats(db, [acme], _today(), UTC_ZONE)
    assert (stats.totals.calls, stats.previous.calls) == (1, 1)
    assert stats.change["calls"] == 0.0


def test_past_days_are_compared_whole(db, now):
    now(2026, 10, 24, 9, 30)
    acme = _tenant(db, "Acme")
    _tally(db, acme, date(2026, 10, 22), 15, completed=1)
    _tally(db, acme, date(2026, 10, 23), 8, abandoned=2)
    stats = build_stats(db, [acme], Period("yesterday", None, None), UTC_ZONE)
    assert (stats.totals.calls, stats.previous.calls, stats.includes_today) == (2, 1, False)
    assert stats.change["calls"] == 1.0


def test_no_previous_calls_means_no_percentage(db, now):
    now(2026, 10, 24, 18)
    acme = _tenant(db, "Acme")
    _tally(db, acme, date(2026, 10, 24), 9, completed=1)
    stats = build_stats(db, [acme], _today(), UTC_ZONE)
    assert stats.change["calls"] is None


def test_a_single_date_gives_hours_and_a_range_gives_days(db, now):
    now(2026, 10, 24, 18)
    acme = _tenant(db, "Acme")
    _tally(db, acme, date(2026, 10, 24), 9, completed=1)
    _tally(db, acme, date(2026, 10, 20), 14, completed=2)
    day = build_stats(db, [acme], _today(), UTC_ZONE)
    assert (day.granularity, len(day.buckets)) == ("hour", 24)
    assert (day.buckets[9].label, day.buckets[9].counts) == ("09", {acme.id: 1})
    week = build_stats(db, [acme], Period("7d", None, None), UTC_ZONE)
    assert (week.granularity, len(week.buckets), week.days) == ("day", 7, 7)
    assert (week.first_day, week.last_day) == (date(2026, 10, 18), date(2026, 10, 24))
    assert (week.buckets[2].label, week.buckets[2].counts) == ("2026-10-20", {acme.id: 2})


def test_organisations_without_calls_are_listed_with_zeros(db, now):
    now(2026, 10, 24, 18)
    acme, quiet = _tenant(db, "Acme"), _tenant(db, "Quiet")
    _tally(db, acme, date(2026, 10, 24), 9, completed=1)
    stats = build_stats(db, [acme, quiet], _today(), UTC_ZONE)
    by_id = {o.tenant_id: o.totals for o in stats.organisations}
    assert by_id[quiet.id].calls == 0 and by_id[quiet.id].average_seconds == 0


def test_busiest_organisation_first(db, now):
    now(2026, 10, 24, 18)
    small, big = _tenant(db, "Small"), _tenant(db, "Big")
    _tally(db, small, date(2026, 10, 24), 9, completed=1)
    _tally(db, big, date(2026, 10, 24), 10, completed=3)
    stats = build_stats(db, [small, big], _today(), UTC_ZONE)
    assert [o.tenant_id for o in stats.organisations] == [big.id, small.id]


def test_max_days_is_a_year():
    assert dashboard_stats.MAX_DAYS == 366 and dashboard_stats.PRESETS == ("today", "yesterday", "7d", "30d")


# ------------------------------------------------------------------ v2 additions

def test_buckets_carry_handled_abandoned_and_seconds(db):
    tenant = _tenant(db, "Acme")
    _tally(db, tenant, date(2026, 10, 20), 9, completed=2, abandoned=1, seconds=180)
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 19), date(2026, 10, 21)), UTC_ZONE)
    b = stats.buckets[1]
    assert (b.handled, b.abandoned, b.seconds) == (2, 1, 180)


def test_weekday_hour_grid_is_seven_by_twenty_four(db):
    tenant = _tenant(db, "Acme")
    _tally(db, tenant, date(2026, 10, 20), 10, completed=4)  # a Tuesday
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 19), date(2026, 10, 25)), UTC_ZONE)
    assert len(stats.by_weekday_hour) == 7 and all(len(r) == 24 for r in stats.by_weekday_hour)
    assert stats.by_weekday_hour[1][10] == 4


def test_a_single_date_has_no_weekday_grid(db, now):
    now(2026, 10, 25, 12)
    tenant = _tenant(db, "Acme")
    stats = build_stats(db, [tenant], _today(), UTC_ZONE)
    assert stats.by_weekday_hour == []


def test_intents_departments_after_hours_and_messages(db):
    tenant = _tenant(db, "Acme")
    db.add_all([CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="intent", key="sales", calls=2),
                CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="department", key="billing", calls=1)])
    _tally(db, tenant, date(2026, 10, 20), 9, completed=1, voicemail=2, after_hours=1)
    tenant.opening_hours = {"mon": [["09:00", "18:00"]]}
    db.commit()
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 20), date(2026, 10, 21)), UTC_ZONE)
    assert stats.intents == {"sales": 2} and stats.departments == {"billing": 1}
    org = stats.organisations[0]
    assert (org.after_hours, org.messages) == (1, 2)


def test_after_hours_is_null_without_opening_hours(db):
    tenant = _tenant(db, "Acme")
    _tally(db, tenant, date(2026, 10, 20), 9, completed=3, after_hours=0)
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 20), date(2026, 10, 21)), UTC_ZONE)
    assert stats.organisations[0].after_hours is None


def test_the_dashboard_counts_people(db):
    tenant = _tenant(db, "Acme")
    day = date(2026, 10, 20)
    db.add_all([CallTallyBreakdown(tenant_id=tenant.id, local_date=day, kind="department", key="billing", calls=1),
                CallTallyBreakdown(tenant_id=tenant.id, local_date=day, kind="person", key="John Smith", calls=1)])
    db.commit()
    stats = build_stats(db, [tenant], Period(None, day, day), UTC_ZONE)
    assert stats.people == {"John Smith": 1}
    assert stats.departments == {"billing": 1} and stats.intents == {}
