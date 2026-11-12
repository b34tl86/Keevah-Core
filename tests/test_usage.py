"""Usage per organisation (calls and minutes per month) and the AI cost estimate."""
from datetime import UTC, date, datetime

from sqlalchemy import select

from backend.models import AuditEvent, CallTally, Disposition, SystemSetting
from backend.schemas.call_log import CallLogIngest
from backend.services import (
    ai_cost,
    call_service,
    call_tally,
    local_time,
    retention,
    usage,
)
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}


def _ingest(db, tenant, started_at, seconds=60):
    data = CallLogIngest(caller_id="+15550001111", disposition=Disposition.completed, duration_seconds=seconds,
                         started_at=started_at)
    return call_service.ingest_call(db, tenant.id, data)


def _month(db, tenant, month, today=date(2026, 10, 26)):
    return next(m for m in usage.monthly(db, tenant.id, 12, today=today) if m.month == month)


def test_minutes_round_up_per_call(db, tenant):
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0), seconds=61)
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 5), seconds=0)
    row = _month(db, tenant, "2026-10")
    assert (row.calls, row.minutes) == (2, 2)


def test_test_call_not_tallied(db, tenant):
    log = make_call_log(db, tenant, is_test=True, duration_seconds=300)
    call_tally.record(db, tenant, log)
    db.commit()
    assert db.scalars(select(CallTally)).all() == []


def test_usage_survives_retention_purge(db, tenant):
    tenant.retention_days = 30
    db.commit()
    _ingest(db, tenant, datetime(2020, 6, 10, 9, 0), seconds=125)
    before = usage.monthly(db, tenant.id, 12, today=date(2020, 6, 20))
    assert retention.purge_expired(db) == {tenant.id: 1}
    assert usage.monthly(db, tenant.id, 12, today=date(2020, 6, 20)) == before
    assert before[0].minutes == 3


def test_usage_month_uses_local_date(db, tenant):
    tenant.time_zone = "America/New_York"
    db.commit()
    # 23:30 on 31 October in New York is 03:30 on 1 November in UTC.
    _ingest(db, tenant, datetime(2026, 11, 1, 3, 30), seconds=60)
    assert _month(db, tenant, "2026-10", today=date(2026, 11, 5)).calls == 1
    assert _month(db, tenant, "2026-11", today=date(2026, 11, 5)).calls == 0


def test_monthly_returns_12_months_with_zeros(db, tenant):
    tenant.created_at = datetime(2025, 1, 5)
    db.commit()
    _ingest(db, tenant, datetime(2026, 3, 10, 9, 0), seconds=60)
    rows = usage.monthly(db, tenant.id, today=date(2026, 10, 26))
    assert [r.month for r in rows] == [f"2026-{m:02d}" for m in range(10, 0, -1)] + ["2025-12", "2025-11"]
    assert {r.month: r.calls for r in rows}["2026-03"] == 1
    assert sum(r.calls for r in rows) == 1


def test_admin_sees_no_cost(admin_client, db, tenant):
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0))
    body = admin_client.get("/api/usage").json()
    assert set(body) == {"months"} and set(body["months"][0]) == {"month", "calls", "minutes", "blocked"}


def test_viewer_forbidden(viewer_client, tenant):
    assert viewer_client.get("/api/usage").status_code == 403


def test_other_org_usage_ignored_for_admin(admin_client, db, tenant):
    other = make_tenant(db, "Other", "other")
    _ingest(db, other, datetime.now(UTC).replace(tzinfo=None))
    resp = admin_client.get(f"/api/usage?tenant_id={other.id}")  # not theirs: never another organisation's numbers
    assert (resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")


def test_super_admin_must_name_an_organisation(super_admin_client, tenant):
    assert super_admin_client.get("/api/usage").status_code == 422
    assert super_admin_client.get(f"/api/usage?tenant_id={tenant.id}").status_code == 200


def test_cost_uses_rate_in_force_for_that_month(db, super_admin, tenant, monkeypatch):
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0), seconds=120)
    _ingest(db, tenant, datetime(2026, 11, 20, 9, 0), seconds=120)
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 1, tzinfo=UTC))
    ai_cost.save_rates(db, "USD", 0.10, 0.0, super_admin)
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 11, 2, tzinfo=UTC))
    rates = ai_cost.save_rates(db, "USD", 0.50, 0.0, super_admin)
    db.commit()
    assert [p.from_month for p in rates.periods] == ["2026-10", "2026-11"]
    assert usage.by_organisation(db, "2026-10")[0].estimated_cost == 0.2
    assert usage.by_organisation(db, "2026-11")[0].estimated_cost == 1.0
    assert usage.by_organisation(db, "2026-09")[0].estimated_cost is None  # before any rate


def test_rates_current_month_is_the_latest_time_zones(super_admin_client, db, super_admin, monkeypatch):
    """At 21:00 UTC on 31 October it's already 1 November in UTC+4 (and up to UTC+14): October has ended there, so a
    rate saved then starts in November and never rewrites October's estimates."""
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 5, 9, 0, tzinfo=UTC))
    ai_cost.save_rates(db, "USD", 0.10, 0.0, super_admin)
    db.commit()

    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 31, 21, 0, tzinfo=UTC))
    resp = super_admin_client.put("/api/system/ai-cost-rates", headers=H,
                                  json={"currency": "USD", "per_minute": 0.5, "per_call": 0.0})
    assert [(p["from_month"], p["per_minute"]) for p in resp.json()["periods"]] == [("2026-10", 0.1), ("2026-11", 0.5)]
    assert super_admin_client.get("/api/system/usage").json()["month"] == "2026-11"  # the page opens on it too

    # Still October everywhere at 09:59 UTC on the 31st (23:59 in UTC+14).
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 10, 31, 9, 59, tzinfo=UTC))
    assert ai_cost.current_month() == "2026-10"
    assert super_admin_client.get("/api/system/usage").json()["month"] == "2026-10"


def test_no_rates_means_null_cost(super_admin_client, db, tenant):
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0))
    body = super_admin_client.get("/api/system/usage?month=2026-10").json()
    assert body["rate"] is None and body["rows"][0]["estimated_cost"] is None
    assert body["totals"] == {"calls": 1, "minutes": 1, "estimated_cost": None}


def test_rates_routes_and_audit(super_admin_client, admin_client, db):
    assert admin_client.get("/api/system/ai-cost-rates").status_code == 403
    resp = super_admin_client.put("/api/system/ai-cost-rates", headers=H,
                                  json={"currency": "USD", "per_minute": 0.1, "per_call": 0.01})
    assert resp.status_code == 200 and resp.json()["periods"][0]["per_minute"] == 0.1
    assert super_admin_client.get("/api/system/ai-cost-rates").json() == resp.json()
    assert super_admin_client.put("/api/system/ai-cost-rates", headers=H,
                                  json={"currency": "usd", "per_minute": -1, "per_call": 0}).status_code == 422
    assert db.scalars(select(AuditEvent).where(AuditEvent.action == "ai_cost_rates.changed")).all()


def test_usage_csv_formula_safe_and_audited(super_admin_client, db, tenant):
    tenant.name = "=HYPERLINK(\"x\")"
    db.commit()
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0))
    resp = super_admin_client.get("/api/system/usage?month=2026-10&format=csv")
    assert resp.headers["content-type"].startswith("text/csv")
    lines = resp.text.splitlines()
    assert lines[0] == "Organisation,Calls,Minutes,Estimated AI cost (USD)"
    assert lines[1].startswith("\"'=HYPERLINK") or lines[1].startswith("'=HYPERLINK")
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "usage.exported")).one()
    assert event.details == {"month": "2026-10"}


def test_bad_month_refused(super_admin_client):
    assert super_admin_client.get("/api/system/usage?month=2026-13").status_code == 422


def test_backfill_rounded_minutes_once(db, tenant):
    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 10), duration_seconds=61)
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 20), duration_seconds=30)
    # A slot whose calls were purged: only the tally row is left.
    db.add(CallTally(tenant_id=tenant.id, local_date=date(2020, 1, 5), hour=9, calls=2, seconds=100))
    db.commit()
    call_tally.backfill(db)
    rows = {(r.local_date, r.hour): r.rounded_minutes for r in db.scalars(select(CallTally))}
    assert rows[(date(2026, 10, 20), 9)] == 3  # 2 + 1
    assert rows[(date(2020, 1, 5), 9)] == 2  # ceil(100 / 60)
    for r in db.scalars(select(CallTally)):
        r.rounded_minutes = 99
    db.commit()
    call_tally.backfill(db)
    assert {r.rounded_minutes for r in db.scalars(select(CallTally))} == {99}
    assert db.get(SystemSetting, call_tally.BACKFILL_V3_KEY) is not None


def test_messages_board_and_metrics_exclude_test_calls(admin_client, db, tenant):
    now = datetime.now(UTC).replace(tzinfo=None)
    make_call_log(db, tenant, started_at=now, disposition=Disposition.voicemail, is_test=True)
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 0
    assert admin_client.get("/api/metrics").json()["calls_today"] == 0
    row = admin_client.get("/api/board").json()["organisations"][0]
    assert row["calls_today"] == 0 and row["last_call_at"] is None and row["call_times_today"] == []
    make_call_log(db, tenant, started_at=now, disposition=Disposition.voicemail)
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 1
    assert admin_client.get("/api/metrics").json()["calls_today"] == 1


def _months(db, tenant, today=date(2026, 10, 26)):
    return [m.month for m in usage.monthly(db, tenant.id, 12, today=today)]


def test_months_start_at_the_organisations_creation_month(db, tenant):
    tenant.created_at = datetime(2026, 9, 15, 10, 0)
    db.commit()
    assert _months(db, tenant) == ["2026-10", "2026-09"]


def test_organisation_created_this_month_shows_one_month(db, tenant):
    tenant.created_at = datetime(2026, 10, 3, 10, 0)
    db.commit()
    assert _months(db, tenant) == ["2026-10"]


def test_creation_month_is_in_the_organisations_own_time_zone(db, tenant):
    tenant.time_zone = "Asia/Dubai"
    tenant.created_at = datetime(2026, 9, 30, 22, 30)  # 02:30 on 1 October in Dubai
    db.commit()
    assert _months(db, tenant) == ["2026-10"]


def test_older_tallies_are_still_shown(db, tenant):
    tenant.created_at = datetime(2026, 9, 15, 10, 0)
    db.commit()
    _ingest(db, tenant, datetime(2026, 7, 10, 9, 0))
    months = _months(db, tenant)
    assert months == ["2026-10", "2026-09", "2026-08", "2026-07"]
    assert usage.monthly(db, tenant.id, 12, today=date(2026, 10, 26))[-1].calls == 1


def test_months_are_capped_at_the_number_asked_for(db, tenant):
    tenant.created_at = datetime(2020, 1, 1)
    db.commit()
    assert len(usage.monthly(db, tenant.id, 6, today=date(2026, 10, 26))) == 6
    assert len(_months(db, tenant)) == 12
