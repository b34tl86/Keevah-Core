"""Return calls (#58), storage: the settings, the ingest field, the 72-hour cleanup and the upgrade."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from backend.config import settings
from backend.database import run_migrations
from backend.models import AuditEvent, CallerOptOut, CallLog, OutboundCall
from backend.services import caller_data, return_calls

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
NUMBER = "+971501234567"
RETURN_CALL = {"extension": "201", "confirmed": True, "outcome": "message"}


def _ingest(client, tenant, expect=201, **body):
    payload = {"call_uuid": None, "caller_id": NUMBER, "disposition": "completed",
               "started_at": "2026-12-04T10:00:00", "duration_seconds": 60, **body}
    response = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)
    assert response.status_code == expect, response.text
    return response


def test_settings_default_off_with_a_48_hour_window(owner_client, tenant):
    body = owner_client.get(f"/api/tenants/{tenant.id}").json()
    assert body["return_calls_enabled"] is False and body["return_calls_window_hours"] == 48


@pytest.mark.parametrize("hours", [0, 12, 36, 96, "48"])
def test_the_window_is_24_48_or_72(owner_client, tenant, hours):
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_window_hours": hours}, headers=H).status_code == 422


def test_changing_the_window_is_audited_as_tenant_updated(owner_client, db, tenant):
    assert owner_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_window_hours": 72}, headers=H).status_code == 200
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated")).all()[-1]
    assert event.details["changes"]["return_calls_window_hours"] == [48, 72]


def test_managers_cannot_change_return_calls(manager_client, tenant):
    assert manager_client.put(f"/api/tenants/{tenant.id}", json={"return_calls_window_hours": 24}, headers=H).status_code == 403


def test_ingest_keeps_return_call_and_marks_the_call(client, db, tenant):
    _ingest(client, tenant, return_call=RETURN_CALL)
    call = db.scalars(select(CallLog)).one()
    assert call.return_call == RETURN_CALL
    assert call.return_call_matched is True


def test_a_call_without_return_call_is_unmarked(client, db, tenant):
    _ingest(client, tenant)
    call = db.scalars(select(CallLog)).one()
    assert call.return_call is None and call.return_call_matched is False


def test_an_opted_out_caller_keeps_return_call(client, db, tenant):
    number = caller_data.e164(NUMBER, tenant.country_code)
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, number)))
    db.commit()
    _ingest(client, tenant, return_call=RETURN_CALL)
    call = db.scalars(select(CallLog)).one()
    assert call.ai_summary is None  # the call is private...
    assert call.return_call == RETURN_CALL and call.return_call_matched is True  # ...yet this is kept


@pytest.mark.parametrize("bad", [{"extension": "20a"}, {"extension": "201", "outcome": "rang"},
                                 {"extension": "201", "name": "Sam"}])
def test_ingest_refuses_odd_return_call(client, tenant, bad):
    assert _ingest(client, tenant, expect=422, return_call=bad)


def test_cleanup_deletes_rows_older_than_72_hours(db, tenant):
    now = datetime(2026, 12, 4, 12, 0)
    for i, ago in enumerate((71, 73)):
        db.add(OutboundCall(tenant_id=tenant.id, extension="201", number_e164=NUMBER,
                            started_at=now - timedelta(hours=ago), answered=False, pbx_call_id=f"1.{i}"))
    db.commit()
    assert return_calls.purge_old(db, now) == 1
    assert [c.pbx_call_id for c in db.scalars(select(OutboundCall))] == ["1.0"]


def test_the_cleanup_job_runs_hourly(db):
    (job,) = return_calls.jobs(lambda: db)
    assert job.name == "return_call_cleanup" and job.every == timedelta(hours=1)


def test_the_same_pbx_call_is_stored_once(db, tenant):
    for _ in range(2):
        db.add(OutboundCall(tenant_id=tenant.id, extension="201", number_e164=NUMBER,
                            started_at=datetime(2026, 12, 4, 12, 0), answered=False, pbx_call_id="1.0"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_upgrading_adds_the_columns(engine, tenant):
    with engine.begin() as conn:
        conn.execute(text("DROP INDEX ix_call_logs_return_call_matched"))
        conn.execute(text("ALTER TABLE tenants DROP COLUMN return_calls_enabled"))
        conn.execute(text("ALTER TABLE tenants DROP COLUMN return_calls_window_hours"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN return_call"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN return_call_matched"))
    run_migrations(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT return_calls_enabled, return_calls_window_hours FROM tenants WHERE id = :id"),
                           {"id": tenant.id}).one()
        assert tuple(row) == (0, 48)
        assert {"return_call", "return_call_matched"} <= {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
        assert conn.execute(text("SELECT 1 FROM sqlite_master WHERE type = 'index' "
                                 "AND name = 'ix_call_logs_return_call_matched'")).first()
