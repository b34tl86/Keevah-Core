from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from backend.models import CallTally, Disposition
from backend.schemas.call_log import CallLogIngest
from backend.services import call_service, call_tally, retention
from tests.conftest import make_call_log, make_tenant


def _ingest(db, tenant, started_at, disposition=Disposition.completed, seconds=60, call_uuid=None):
    data = CallLogIngest(caller_id="+15550001111", disposition=disposition, duration_seconds=seconds,
                         started_at=started_at, call_uuid=call_uuid)
    return call_service.ingest_call(db, tenant.id, data)


def _totals(db):
    return db.execute(select(func.coalesce(func.sum(CallTally.calls), 0))).scalar_one()


def test_a_saved_call_is_counted_in_its_local_hour(db):
    tenant = make_tenant(db)
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    _ingest(db, tenant, datetime(2026, 10, 24, 20, 30), seconds=95)
    row = db.scalars(select(CallTally)).one()
    assert (row.local_date, row.hour) == (date(2026, 10, 25), 0)
    assert (row.calls, row.completed, row.seconds) == (1, 1, 95)


def test_calls_in_the_same_hour_add_up(db):
    tenant = make_tenant(db)
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 5), Disposition.abandoned)
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 50), Disposition.voicemail)
    row = db.scalars(select(CallTally)).one()
    assert (row.calls, row.abandoned, row.voicemail) == (2, 1, 1)


def test_resending_the_same_call_uuid_is_not_counted_twice(db):
    tenant = make_tenant(db)
    uuid = "6f1c2a3e-1b2c-4d5e-8f90-123456789abc"
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 5), call_uuid=uuid)
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 5), call_uuid=uuid)
    assert db.scalars(select(CallTally)).one().calls == 1


def test_the_tally_survives_data_retention(db):
    tenant = make_tenant(db)
    tenant.retention_days = 30
    db.commit()
    make_call_log(db, tenant, started_at=datetime.now() - timedelta(days=40))
    assert call_tally.backfill(db) == 1
    retention.purge_expired(db)
    assert db.scalar(select(func.count()).select_from(CallTally.__table__)) == 1
    assert db.scalars(select(CallTally)).one().calls == 1


def test_backfill_counts_existing_calls_once(db):
    tenant = make_tenant(db)
    for hour in (9, 9, 14):
        make_call_log(db, tenant, started_at=datetime(2026, 10, 20, hour, 10))
    assert call_tally.backfill(db) == 3
    assert call_tally.backfill(db) == 0
    assert _totals(db) == 3


def test_deleting_an_organisation_deletes_its_tally(db):
    tenant = make_tenant(db)
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 5))
    db.delete(tenant)
    db.commit()
    assert db.scalar(select(func.count()).select_from(CallTally.__table__)) == 0


def _saved_at_once(tmp_path, already_counted: int):
    """Two calls in the same hour, each saved by its own session while the other is still saving: the way
    two ingests overlap in the server's thread pool. Returns the hour's count and any error."""
    import threading
    import time

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from backend.database import Base
    from backend.models import CallLog, Tenant

    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    started = datetime(2026, 10, 20, 9, 5)
    with sessions() as setup:
        tenant_id = make_tenant(setup).id
        if already_counted:
            setup.add(CallTally(tenant_id=tenant_id, local_date=date(2026, 10, 20), hour=9, calls=already_counted,
                                completed=already_counted, transferred=0, voicemail=0, abandoned=0, seconds=0))
            setup.commit()

    def call() -> CallLog:
        return CallLog(tenant_id=tenant_id, caller_id="+15550001111", disposition=Disposition.completed,
                       duration_seconds=60, started_at=started)

    first, second = sessions(), sessions()
    call_tally.record(first, first.get(Tenant, tenant_id), call())  # the first call, counted, not yet committed
    errors: list[Exception] = []

    def save_second():
        try:
            call_tally.record(second, second.get(Tenant, tenant_id), call())
            second.commit()
        except Exception as e:  # noqa: BLE001 - reported by the test
            errors.append(e)

    thread = threading.Thread(target=save_second)
    thread.start()
    time.sleep(0.3)  # the second save reaches the database while the first is still open
    try:
        first.commit()
    except Exception as e:  # noqa: BLE001 - reported by the test
        errors.append(e)
    thread.join(15)
    with sessions() as check:
        calls = check.scalars(select(CallTally)).one().calls
    first.close()
    second.close()
    engine.dispose()
    return calls, errors


def test_two_calls_saved_at_once_in_a_new_hour_both_count(tmp_path):
    calls, errors = _saved_at_once(tmp_path, already_counted=0)
    assert errors == []
    assert calls == 2


def test_two_calls_saved_at_once_in_a_counted_hour_both_count(tmp_path):
    calls, errors = _saved_at_once(tmp_path, already_counted=5)
    assert errors == []
    assert calls == 7
