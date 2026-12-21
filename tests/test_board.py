"""The board of organisations: the operator's first screen, one row per client with what they need to know."""
from datetime import UTC, datetime

import pytest

from backend.services import audit_service, local_time
from backend.services.live_calls import registry
from tests.conftest import make_call_log, make_tenant

# Saturday 24 October 2026, 18:00 UTC: 22:00 in Dubai (closed), 19:00 in London (open until 20:00).
NOW = datetime(2026, 10, 24, 18, 0, tzinfo=UTC)
DUBAI_WEEK = {d: [["09:00", "18:00"]] for d in ("sun", "mon", "tue", "wed", "thu")}
LONDON_DAYS = {d: [["08:00", "20:00"]] for d in ("mon", "tue", "wed", "thu", "fri", "sat")}


@pytest.fixture(autouse=True)
def _frozen(monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: NOW)
    registry.clear()
    yield
    registry.clear()


@pytest.fixture
def orgs(db, tenant):
    tenant.name, tenant.time_zone, tenant.opening_hours = "Credo Novus", "Asia/Dubai", DUBAI_WEEK
    tenant.receptionist_name, tenant.ai_voice = "Sarah", "Kore"
    london = make_tenant(db, "Wayne Trading", "wayne")
    london.time_zone, london.opening_hours = "Europe/London", LONDON_DAYS
    db.commit()
    return tenant, london


def row(board, name):
    return next(r for r in board["organisations"] if r["name"] == name)


def test_super_admins_see_every_organisation_with_its_identity_and_status(super_admin_client, orgs):
    board = super_admin_client.get("/api/board").json()
    assert [r["name"] for r in board["organisations"]] == ["Credo Novus", "Wayne Trading"]
    dubai = row(board, "Credo Novus")
    assert (dubai["receptionist_name"], dubai["ai_voice"], dubai["time_zone"]) == ("Sarah", "Kore", "Asia/Dubai")
    assert dubai["open"] is False and dubai["reopens"] == "tomorrow at 09:00"  # Sunday morning in Dubai
    assert dubai["hours_today"] == []  # Saturday is a day off there
    london = row(board, "Wayne Trading")
    assert london["open"] is True and london["hours_today"] == [["08:00", "20:00"]]


def test_an_organisations_admin_sees_only_its_own_row(admin_client, orgs):
    assert [r["name"] for r in admin_client.get("/api/board").json()["organisations"]] == ["Credo Novus"]


def test_calls_today_count_from_each_organisations_own_midnight(super_admin_client, db, orgs):
    dubai, london = orgs
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 19, 30))  # future of NOW: ignore ordering
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 17, 0))   # 21:00 Dubai, today
    make_call_log(db, dubai, started_at=datetime(2026, 10, 23, 19, 0))   # 23:00 Dubai yesterday
    make_call_log(db, london, started_at=datetime(2026, 10, 23, 23, 30))  # 00:30 London today (BST)
    board = super_admin_client.get("/api/board").json()
    assert row(board, "Credo Novus")["calls_today"] == 2
    assert row(board, "Credo Novus")["call_times_today"] == ["2026-10-24T17:00:00", "2026-10-24T19:30:00"]
    assert row(board, "Credo Novus")["last_call_at"] == "2026-10-24T19:30:00"
    assert row(board, "Wayne Trading")["calls_today"] == 1


def test_what_needs_attention_is_counted_over_the_last_24_hours(super_admin_client, db, orgs):
    dubai, _ = orgs
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 15, 0), end_reason="connect_failed")
    make_call_log(db, dubai, started_at=datetime(2026, 10, 24, 16, 0), end_reason="bridge_closed")
    make_call_log(db, dubai, started_at=datetime(2026, 10, 22, 16, 0), end_reason="connect_failed")  # too old
    event = audit_service.record(db, "call_logs.email_failed", tenant_id=dubai.id, outcome="failure")
    event.created_at = datetime(2026, 10, 24, 12, 0)
    skipped = audit_service.record(db, "call_logs.email_not_sent", tenant_id=dubai.id, outcome="skipped")
    skipped.created_at = datetime(2026, 10, 24, 12, 5)  # not sent counts with failed
    db.commit()
    registry.upsert("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", dubai.id, status="in_progress")
    dubai_row = row(super_admin_client.get("/api/board").json(), "Credo Novus")
    assert (dubai_row["ai_problems_24h"], dubai_row["failed_emails_24h"], dubai_row["live_calls"]) == (2, 2, 1)


def test_an_organisation_without_hours_is_always_open(super_admin_client, db, orgs):
    dubai, _ = orgs
    dubai.opening_hours = None
    db.commit()
    dubai_row = row(super_admin_client.get("/api/board").json(), "Credo Novus")
    assert dubai_row["open"] is True and dubai_row["hours_set"] is False and dubai_row["reopens"] is None


def test_deactivated_organisations_stay_on_the_board_marked_inactive(super_admin_client, db, orgs):
    _, london = orgs
    london.is_active = False
    db.commit()
    assert row(super_admin_client.get("/api/board").json(), "Wayne Trading")["is_active"] is False


def test_viewers_can_read_their_board_but_not_other_organisations(viewer_client, orgs):
    assert [r["name"] for r in viewer_client.get("/api/board").json()["organisations"]] == ["Credo Novus"]
