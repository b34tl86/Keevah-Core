"""GET /api/dashboard: the group for the super admin, one organisation for everyone else."""
from datetime import UTC, date, datetime

import pytest

from backend.models import CallTally
from backend.services import local_time
from backend.services.live_calls import registry
from tests.conftest import make_tenant


@pytest.fixture(autouse=True)
def _pinned_now_and_no_live_calls(monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 24, 18, tzinfo=UTC))
    registry.clear()
    yield
    registry.clear()


def _tally(db, tenant, calls, day=date(2026, 10, 24), hour=9):
    db.add(CallTally(tenant_id=tenant.id, local_date=day, hour=hour, calls=calls, completed=calls,
                     transferred=0, voicemail=0, abandoned=0, seconds=60 * calls))
    db.commit()


@pytest.fixture
def other(db):
    return make_tenant(db, name="Other Co", subdomain="other")


def test_the_super_admin_sees_every_organisation(super_admin_client, db, tenant, other):
    _tally(db, tenant, 2)
    _tally(db, other, 3)
    body = super_admin_client.get("/api/dashboard").json()
    assert len(body["stats"]["organisations"]) == 2 and body["stats"]["totals"]["calls"] == 5
    assert {row["id"] for row in body["board"]} == {tenant.id, other.id}
    assert body["server_status_visible"] is True and body["live_calls"] == 0


def test_client_staff_see_only_their_own_organisation_whatever_they_ask_for(admin_client, db, tenant, other):
    _tally(db, tenant, 2)
    _tally(db, other, 3)
    resp = admin_client.get(f"/api/dashboard?tenant_id={other.id}")  # another organisation: as if it didn't exist
    assert (resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")
    body = admin_client.get("/api/dashboard").json()  # naming none: their own
    assert [o["tenant_id"] for o in body["stats"]["organisations"]] == [tenant.id]
    assert body["stats"]["totals"]["calls"] == 2
    assert [row["id"] for row in body["board"]] == [tenant.id]
    assert body["server_status_visible"] is False


def test_viewers_get_their_organisation_too(viewer_client, db, tenant):
    _tally(db, tenant, 1)
    assert viewer_client.get("/api/dashboard?range=7d").json()["stats"]["days"] == 7


def test_bad_dates_are_a_422_on_the_field(super_admin_client, tenant):
    resp = super_admin_client.get("/api/dashboard?from=2026-10-10&to=2026-10-01")
    assert resp.status_code == 422 and resp.json()["detail"][0]["loc"] == ["query", "to"]
    assert super_admin_client.get("/api/dashboard?range=week").json()["detail"][0]["loc"] == ["query", "range"]


def test_a_super_admin_can_open_one_organisation(super_admin_client, db, tenant, other):
    _tally(db, tenant, 2)
    _tally(db, other, 3)
    body = super_admin_client.get(f"/api/dashboard?tenant_id={other.id}").json()
    assert [o["tenant_id"] for o in body["stats"]["organisations"]] == [other.id]
    assert [row["id"] for row in body["board"]] == [other.id]


def test_an_unknown_organisation_is_404(super_admin_client, tenant):
    assert super_admin_client.get("/api/dashboard?tenant_id=999").status_code == 404


def test_chosen_dates_are_used(super_admin_client, db, tenant):
    _tally(db, tenant, 4, day=date(2026, 10, 20))
    body = super_admin_client.get("/api/dashboard?from=2026-10-19&to=2026-10-21").json()
    assert body["stats"]["totals"]["calls"] == 4 and body["stats"]["granularity"] == "day"


def test_one_organisation_reads_on_its_own_dates_for_the_super_admin(super_admin_client, db, tenant, monkeypatch):
    # 22:30 UTC on 24 October is already 02:30 on 25 October in Dubai.
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 24, 22, 30, tzinfo=UTC))
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    _tally(db, tenant, 3, day=date(2026, 10, 25), hour=1)
    stats = super_admin_client.get(f"/api/dashboard?tenant_id={tenant.id}&range=7d").json()["stats"]
    assert (stats["first_day"], stats["last_day"]) == ("2026-10-19", "2026-10-25")
    assert stats["buckets"][-1]["label"] == "2026-10-25"
    assert stats["buckets"][-1]["counts"] == {str(tenant.id): 3}


def test_a_group_on_one_time_zone_reads_on_that_zone_s_dates(super_admin_client, db, tenant, other, monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 24, 22, 30, tzinfo=UTC))
    tenant.time_zone = other.time_zone = "Asia/Dubai"
    db.commit()
    stats = super_admin_client.get("/api/dashboard?range=today").json()["stats"]
    assert stats["first_day"] == "2026-10-25"
