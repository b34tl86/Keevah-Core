from datetime import datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.database import Base, get_engine, run_migrations
from backend.models import CallLog, Disposition, SystemSetting
from backend.schemas.call_log import CallLogIngest
from backend.services import call_service, caller_numbers
from backend.services.call_facts import fill_report_fields
from tests.conftest import make_call_log, make_tenant
from tests.report_helpers import numbers_ready
from tests.test_internal_router import _ingest_payload

CSRF = {"X-CSRF-Token": "test-csrf-token"}
INDEX = "ix_call_logs_tenant_caller_e164"


def finish(db, limit=caller_numbers.BATCH):
    while not caller_numbers.backfill_batch(db, limit=limit):
        pass


def indexes(engine):
    with engine.connect() as conn:
        return {r[1] for r in conn.execute(text("PRAGMA index_list(call_logs)"))}


def test_backfill_equals_e164_every_row_idempotent(db, tenant, bluebay):
    bluebay.country_code = "44"
    db.commit()
    calls = [make_call_log(db, tenant, caller_id=n) for n in
             ("0501234567", "+971 50 123 4567", "00971501234567", "anonymous", "201", "0", "+447700900123")]
    calls.append(make_call_log(db, bluebay, caller_id="07700900123"))
    finish(db, limit=2)
    db.expire_all()
    assert [c.caller_e164 for c in calls] == ["+971501234567"] * 3 + [None, None, None] + ["+447700900123"] * 2
    assert caller_numbers.ready(db) and caller_numbers.backfill_batch(db) is True  # a re-run changes nothing
    db.expire_all()
    assert calls[0].caller_e164 == "+971501234567"


def test_caller_number_backfill_commits_per_batch_and_resumes(tmp_path):
    eng = get_engine(f"sqlite:///{tmp_path / 'k.db'}")  # a file, so the restart really is a new connection
    Base.metadata.create_all(eng)
    with Session(eng) as first:
        tenant = make_tenant(first)
        ids = [make_call_log(first, tenant, caller_id=f"05012345{i:02}").id for i in range(5)]
        assert caller_numbers.backfill_batch(first, limit=2) is False
    eng.dispose()
    with Session(eng) as fresh:  # a restart: only what was committed carries over
        assert fresh.get(SystemSetting, caller_numbers.STATE_KEY).value["after_id"] == ids[1]
        filled = fresh.scalars(select(CallLog.id).where(CallLog.caller_e164.is_not(None))).all()
        assert sorted(filled) == ids[:2]
        assert not caller_numbers.ready(fresh)
        finish(fresh, limit=2)
        assert caller_numbers.ready(fresh)
    eng.dispose()


def test_the_index_is_built_when_the_backfill_finishes_not_at_upgrade(engine, db, tenant):
    with engine.begin() as conn:
        conn.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN caller_e164"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert "caller_e164" in {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
    assert INDEX not in indexes(engine)
    make_call_log(db, tenant)
    finish(db)
    assert INDEX in indexes(engine)


def test_a_restart_mid_batch_is_not_overwritten(tmp_path, monkeypatch):
    """A country-code change that commits while a batch is being worked out wins: the batch rolls back."""
    eng = get_engine(f"sqlite:///{tmp_path / 'k.db'}")
    Base.metadata.create_all(eng)
    with Session(eng) as job, Session(eng) as web:
        make_call_log(job, make_tenant(job), caller_id="0501234567")
        real = caller_numbers.normalise

        def restart_meanwhile(*args):
            caller_numbers.restart(web)
            web.commit()
            return real(*args)

        monkeypatch.setattr(caller_numbers, "normalise", restart_meanwhile)
        assert caller_numbers.backfill_batch(job) is False
        job.expire_all()
        assert job.get(SystemSetting, caller_numbers.STATE_KEY).value == {"after_id": 0, "done": False, "generation": 1}
        assert job.scalar(select(CallLog.caller_e164)) is None
    eng.dispose()


def test_new_call_gets_normalised_number(db, tenant):
    data = CallLogIngest.model_validate(_ingest_payload(caller_id="0501234567"))
    call, _ = call_service.ingest_call(db, tenant.id, data)
    assert call.caller_e164 == "+971501234567"
    blocked = CallLog(tenant_id=tenant.id, caller_id="anonymous", disposition=Disposition.blocked,
                      started_at=datetime(2026, 11, 20, 10), transfer_attempts=[])
    fill_report_fields(blocked, tenant)  # the blocked-call path (call_blocking.screen) uses the same hook
    assert blocked.caller_e164 is None


def test_country_code_change_renormalises(db, tenant, admin_client):
    call = make_call_log(db, tenant, caller_id="07700900123")
    finish(db)
    db.expire_all()
    assert call.caller_e164 == "+9717700900123"
    url = f"/api/tenants/{tenant.id}/caller-settings"
    body = {**admin_client.get(url).json(), "country_code": "44"}
    assert admin_client.put(url, json=body, headers=CSRF).status_code == 200
    db.expire_all()
    assert not caller_numbers.ready(db)
    finish(db)
    db.expire_all()
    assert call.caller_e164 == "+447700900123"


def test_a_settings_save_without_a_country_code_change_keeps_the_numbers(db, tenant, admin_client):
    make_call_log(db, tenant, caller_id="0501234567")
    numbers_ready(db)
    url = f"/api/tenants/{tenant.id}/caller-settings"
    body = {**admin_client.get(url).json(), "recognise_days": 14}
    assert admin_client.put(url, json=body, headers=CSRF).status_code == 200
    db.expire_all()
    assert caller_numbers.ready(db)


def test_run_stops_once_finished(engine, db, tenant):
    call = make_call_log(db, tenant, caller_id="0501234567")
    assert caller_numbers.run(sessionmaker(bind=engine)) is True
    db.expire_all()
    assert call.caller_e164 == "+971501234567" and caller_numbers.ready(db)


def test_lifespan_does_not_backfill_caller_numbers(engine, db, tenant, tmp_path, monkeypatch):
    from backend import main
    from backend.services.scheduler import Scheduler
    call = make_call_log(db, tenant, caller_id="0501234567")
    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def not_this_process() -> bool:  # no timed job, render pool or worker may start here
        return False

    monkeypatch.setattr(sched, "start", not_this_process)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
    with TestClient(main.create_app()):
        pass
    db.expire_all()
    assert call.caller_e164 is None and not caller_numbers.ready(db)
    assert {j.name: j for j in sched.jobs}["caller_numbers"].every == timedelta(minutes=1)
