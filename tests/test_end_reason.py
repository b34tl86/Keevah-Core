"""Why each call ended: stored with the call record, shown on the call, and counted on the System page."""
from datetime import timedelta

from sqlalchemy import text

from backend.config import settings
from backend.database import run_migrations, utcnow
from tests.conftest import make_call_log

SECRET = {"X-Internal-Secret": settings.internal_api_secret}


def _payload(**overrides):
    return {"caller_id": "+15550001234", "disposition": "completed", "duration_seconds": 30,
            "started_at": "2026-10-23T10:00:00", **overrides}


def _ingest(client, tenant, **overrides):
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_payload(**overrides), headers=SECRET)


def test_the_call_record_keeps_why_the_call_ended(client, admin_client, tenant):
    resp = _ingest(client, tenant, end_reason="no_input")
    assert resp.status_code == 201
    assert admin_client.get(f"/api/call-logs/{resp.json()['id']}").json()["end_reason"] == "no_input"


def test_records_without_an_end_reason_are_still_accepted(client, admin_client, tenant):
    # Older telephony services (and records replayed from before this change) don't send one.
    resp = _ingest(client, tenant)
    assert resp.status_code == 201
    assert admin_client.get(f"/api/call-logs/{resp.json()['id']}").json()["end_reason"] is None


def test_an_overlong_end_reason_is_rejected(client, tenant):
    assert _ingest(client, tenant, end_reason="x" * 41).status_code == 422


def test_upgrading_an_existing_database_adds_the_end_reason_column(engine, tenant):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN end_reason"))  # a database from before this change
    run_migrations(engine)
    with engine.connect() as conn:
        columns = {row[1] for row in conn.execute(text("PRAGMA table_info(call_logs)"))}
    assert "end_reason" in columns


def _ai_check(super_admin_client):
    body = super_admin_client.get("/api/system/status").json()
    return next(c for c in body["checks"] if c["name"] == "ai_problems")


def test_system_page_is_ok_when_no_recent_call_lost_the_ai(super_admin_client, db, tenant):
    now = utcnow()
    make_call_log(db, tenant, end_reason="caller_hangup", started_at=now - timedelta(hours=1))
    make_call_log(db, tenant, end_reason="connect_failed", started_at=now - timedelta(hours=30))  # too old to count
    check = _ai_check(super_admin_client)
    assert check["label"] == "AI problems (24 h)"
    assert check["status"] == "ok"


def test_system_page_warns_with_the_count_of_calls_that_lost_the_ai(super_admin_client, db, tenant):
    now = utcnow()
    make_call_log(db, tenant, end_reason="connect_failed", started_at=now - timedelta(hours=2))
    make_call_log(db, tenant, end_reason="bridge_closed", started_at=now - timedelta(minutes=5))
    make_call_log(db, tenant, end_reason="end_call", started_at=now - timedelta(minutes=5))
    check = _ai_check(super_admin_client)
    assert check["status"] == "warning"
    assert "2 calls" in check["detail"]
