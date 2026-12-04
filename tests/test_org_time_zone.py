"""The dashboard works in the organisation's own time zone: "today", date filters and the times people see."""
from datetime import UTC, date, datetime

import pytest

from backend.services import audit_service, local_time
from tests.conftest import make_call_log

# 21:30 UTC on 24 October is already 01:30 on the 25th in Dubai.
NOW = datetime(2026, 10, 24, 21, 30, tzinfo=UTC)


@pytest.fixture
def dubai(db, tenant):
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    return tenant


@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: NOW)


def test_me_tells_the_dashboard_which_time_zone_to_show(admin_client, super_admin_client, dubai):
    assert admin_client.get("/auth/me").json()["time_zone"] == "Asia/Dubai"
    assert super_admin_client.get("/auth/me").json()["time_zone"] == "UTC"  # every organisation, no zone of their own


def test_me_for_an_operator_is_the_organisation_in_view_else_their_own_zone(super_admin_client, db, super_admin, dubai):
    assert super_admin_client.get(f"/auth/me?tenant_id={dubai.id}").json()["time_zone"] == "Asia/Dubai"
    super_admin.time_zone = "Europe/London"
    db.commit()
    assert super_admin_client.get("/auth/me").json()["time_zone"] == "Europe/London"
    assert super_admin_client.get(f"/auth/me?tenant_id={dubai.id}").json()["time_zone"] == "Asia/Dubai"


def test_calls_today_start_at_the_organisations_midnight(admin_client, db, dubai):
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 20, 30))  # 00:30 on the 25th in Dubai: today
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 19, 30))  # 23:30 on the 24th in Dubai: yesterday
    assert admin_client.get("/api/metrics").json()["calls_today"] == 1


def test_super_admins_across_organisations_count_today_in_utc_until_they_set_a_zone(super_admin_client, db, dubai):
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 20, 30))
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 19, 30))
    assert super_admin_client.get("/api/metrics").json()["calls_today"] == 2


def test_super_admins_looking_at_one_organisation_count_today_on_its_clock(super_admin_client, db, dubai):
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 20, 30))
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 19, 30))
    assert super_admin_client.get(f"/api/metrics?tenant_id={dubai.id}").json()["calls_today"] == 1


def test_call_log_dates_are_the_organisations_calendar_days(admin_client, super_admin_client, db, dubai):
    make_call_log(db, dubai, started_at=datetime(2026, 10, 15, 21, 0))  # 01:00 on 16 October in Dubai
    assert admin_client.get("/api/call-logs?date_from=2026-10-16&date_to=2026-10-16").json()["total"] == 1
    assert admin_client.get("/api/call-logs?date_to=2026-10-15").json()["total"] == 0
    assert super_admin_client.get("/api/call-logs?date_from=2026-10-15&date_to=2026-10-15").json()["total"] == 1  # UTC
    day = "date_from=2026-10-16&date_to=2026-10-16"
    assert super_admin_client.get(f"/api/call-logs?{day}").json()["total"] == 0
    assert super_admin_client.get(f"/api/call-logs?{day}&tenant_id={dubai.id}").json()["total"] == 1  # Dubai's day


def test_an_operators_own_zone_sets_the_day_across_organisations(super_admin_client, db, super_admin, dubai):
    make_call_log(db, dubai, started_at=datetime(2026, 10, 15, 21, 0))  # 01:00 on 16 October in Dubai
    super_admin.time_zone = "Asia/Dubai"
    db.commit()
    assert super_admin_client.get("/api/call-logs?date_from=2026-10-16&date_to=2026-10-16").json()["total"] == 1
    assert super_admin_client.get("/api/call-logs?date_from=2026-10-15&date_to=2026-10-15").json()["total"] == 0


def test_audit_log_dates_are_the_organisations_calendar_days(admin_client, db, dubai, admin):
    event = audit_service.record(db, "settings.updated", actor=admin, tenant_id=dubai.id)
    event.created_at = datetime(2026, 10, 15, 21, 0)  # 01:00 on 16 October in Dubai
    db.commit()
    page = admin_client.get("/api/audit-events?action=settings.updated&date_from=2026-10-16&date_to=2026-10-16")
    assert page.json()["total"] == 1


@pytest.mark.parametrize("day", ["0001-01-01", "9999-12-31"])
def test_dates_at_the_ends_of_the_calendar_do_not_break_the_filter(admin_client, dubai, day):
    assert admin_client.get(f"/api/call-logs?date_from={day}&date_to={day}").status_code == 200


def test_an_unknown_zone_falls_back_to_utc():
    assert local_time.start_of_day(date(2026, 10, 16), local_time.zone("Mars/Olympus")) == datetime(2026, 10, 16)
