"""Data retention: an organisation can have its call history deleted automatically after a set time."""
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.orm import sessionmaker

from backend.database import run_migrations
from backend.models import AuditEvent, CallLog, Transcript
from backend.models.call_log import Speaker
from backend.services import retention
from backend.services.retention import purge_expired
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
NOW = datetime(2026, 10, 24, 12, 0)


def test_history_is_kept_forever_by_default(admin_client, db, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["retention_days"] is None
    make_call_log(db, tenant, started_at=NOW - timedelta(days=3000))
    assert purge_expired(db, now=NOW) == {}
    assert db.query(CallLog).count() == 1


def test_admins_choose_a_retention_period_and_the_change_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"retention_days": 90}, headers=H)
    assert resp.status_code == 200 and resp.json()["retention_days"] == 90
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"]["retention_days"] == [None, 90]

    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"retention_days": None}, headers=H)
    assert resp.status_code == 200 and resp.json()["retention_days"] is None  # back to keeping everything


@pytest.mark.parametrize("days", [0, 6, -30, 3651, "90", 30.5])
def test_unreasonable_periods_are_refused(admin_client, tenant, days):
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"retention_days": days}, headers=H)
    assert resp.status_code == 422


def test_old_calls_and_their_transcripts_are_deleted_and_the_deletion_is_recorded(db, tenant):
    tenant.retention_days = 30
    db.commit()
    old = make_call_log(db, tenant, started_at=NOW - timedelta(days=30, minutes=1))
    db.add(Transcript(call_log_id=old.id, speaker=Speaker.caller, text="Hello", timestamp_ms=0))
    db.commit()
    recent = make_call_log(db, tenant, started_at=NOW - timedelta(days=29))

    assert purge_expired(db, now=NOW) == {tenant.id: 1}
    assert [c.id for c in db.query(CallLog)] == [recent.id]
    assert db.query(Transcript).count() == 0
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.purged").all()
    assert (event.tenant_id, event.actor_id) == (tenant.id, None)  # done by the system, shown to that org
    assert event.details == {"deleted": 1, "retention_days": 30}


def test_each_organisation_keeps_its_own_history_for_its_own_period(db, tenant):
    tenant.retention_days = 30
    forever = make_tenant(db, "Keeps everything", "forever")
    yearly = make_tenant(db, "Keeps a year", "yearly")
    yearly.retention_days = 365
    db.commit()
    for org in (tenant, forever, yearly):
        make_call_log(db, org, started_at=NOW - timedelta(days=100))

    assert purge_expired(db, now=NOW) == {tenant.id: 1}
    assert sorted(c.tenant_id for c in db.query(CallLog)) == sorted([forever.id, yearly.id])


def test_nothing_old_enough_means_nothing_deleted_and_nothing_recorded(db, tenant):
    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=NOW - timedelta(days=1))
    assert purge_expired(db, now=NOW) == {}
    assert db.query(AuditEvent).filter_by(action="call_logs.purged").count() == 0


def test_a_long_backlog_is_deleted_in_batches_and_recorded_once(db, tenant, monkeypatch):
    # Small batches keep the database free for calls finishing meanwhile.
    monkeypatch.setattr(retention, "BATCH_SIZE", 2)
    tenant.retention_days = 30
    db.commit()
    for days in range(31, 36):
        make_call_log(db, tenant, started_at=NOW - timedelta(days=days))
    deletes = []
    real_execute = db.execute
    monkeypatch.setattr(db, "execute", lambda stmt, *a, **k: (deletes.append(stmt), real_execute(stmt, *a, **k))[1])

    assert purge_expired(db, now=NOW) == {tenant.id: 5}
    assert db.query(CallLog).count() == 0
    call_log_deletes = [s for s in deletes if getattr(s, "is_delete", False) and s.table.name == "call_logs"]
    assert len(call_log_deletes) == 3  # 2 + 2 + 1
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.purged").all()
    assert event.details == {"deleted": 5, "retention_days": 30}


def test_the_hourly_job_purges_through_its_own_session(engine, tenant, db):
    tenant.retention_days = 30
    make_call_log(db, tenant, started_at=datetime.now() - timedelta(days=40))
    assert retention.purge_once(sessionmaker(bind=engine)) == {tenant.id: 1}


def test_a_kept_contact_saved_from_a_call_outlives_retention(db, tenant):
    from sqlalchemy import select

    from backend.models import Contact

    tenant.retention_days = 30
    old = NOW - timedelta(days=700)
    db.add_all([
        Contact(tenant_id=tenant.id, name="Johann", number="+971501111111", source="call", kept=True, last_called_at=old),
        Contact(tenant_id=tenant.id, name="Sara", number="+971502222222", source="call", kept=False, last_called_at=old)])
    db.commit()
    purge_expired(db, now=NOW)
    assert {c.name for c in db.scalars(select(Contact))} == {"Johann"}


def test_upgrading_an_existing_database_keeps_everything(engine, tenant):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN retention_days"))  # a database from before this change
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT retention_days FROM tenants WHERE id = :id"), {"id": tenant.id}).scalar() is None


# ---- How long records of who opened calls are kept (#71)
VIEW_ACTIONS = {"call_logs.viewed", "call_logs.transcript_viewed"}


def _line(db, tenant, action, age_days):
    db.add(AuditEvent(action=action, tenant_id=tenant.id, created_at=NOW - timedelta(days=age_days)))
    db.commit()


def _actions(db):
    return {e.action for e in db.query(AuditEvent)}


def test_old_view_lines_go_and_nothing_else_does(db, tenant):
    tenant.activity_view_days = 30
    for action in (*VIEW_ACTIONS, "recording.played", "auth.login", "call_logs.email_sent"):
        _line(db, tenant, action, 40)
    _line(db, tenant, "call_logs.viewed", 10)
    db.commit()

    purge_expired(db, now=NOW)  # no retention_days: the view purge runs on its own

    assert _actions(db) - {"audit.views_purged"} == {
        "recording.played", "auth.login", "call_logs.email_sent", "call_logs.viewed"}
    assert db.query(AuditEvent).filter_by(action="call_logs.transcript_viewed").count() == 0
    (event,) = db.query(AuditEvent).filter_by(action="audit.views_purged").all()
    assert (event.tenant_id, event.actor_id, event.details) == (tenant.id, None, {"deleted": 2, "days": 30})


def test_keep_them_keeps_every_view_line(db, tenant):
    tenant.activity_view_days = None
    _line(db, tenant, "call_logs.viewed", 4000)
    purge_expired(db, now=NOW)
    assert _actions(db) == {"call_logs.viewed"}


def test_one_organisations_period_does_not_reach_another(db, tenant):
    tenant.activity_view_days = 30
    other = make_tenant(db, subdomain="other-views")
    other.activity_view_days = None
    _line(db, other, "call_logs.viewed", 400)
    purge_expired(db, now=NOW)
    assert db.query(AuditEvent).filter_by(tenant_id=other.id).count() == 1


def test_an_upgrade_keeps_a_year_of_view_lines(engine, tenant):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN activity_view_days"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT activity_view_days FROM tenants WHERE id = :id"),
                            {"id": tenant.id}).scalar() == 365


def test_only_the_offered_periods_are_accepted(admin_client, db, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["activity_view_days"] == 365
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"activity_view_days": 45}, headers=H).status_code == 422
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"activity_view_days": 90}, headers=H)
    assert resp.status_code == 200 and resp.json()["activity_view_days"] == 90
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"]["activity_view_days"] == [365, 90]
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"activity_view_days": None}, headers=H)
    assert resp.status_code == 200 and resp.json()["activity_view_days"] is None
