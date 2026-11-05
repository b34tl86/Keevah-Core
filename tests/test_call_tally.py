from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from backend.models import CallTally, CallTallyBreakdown, Disposition
from backend.schemas.call_log import CallLogIngest
from backend.services import call_service, call_tally, retention
from tests.conftest import make_call_log, make_tenant


def _ingest(db, tenant, started_at, disposition=Disposition.completed, seconds=60, call_uuid=None,
            intent=None, extension=None, attempts=()):
    data = CallLogIngest(caller_id="+15550001111", disposition=disposition, duration_seconds=seconds,
                         started_at=started_at, call_uuid=call_uuid, intent_detected=intent,
                         transferred_to_extension=extension, transfer_attempts=list(attempts))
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


def test_a_call_outside_opening_hours_counts_as_after_hours(db):
    tenant = make_tenant(db)
    tenant.time_zone = "Asia/Dubai"
    tenant.opening_hours = {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]], "wed": [["09:00", "18:00"]],
                            "thu": [["09:00", "18:00"]], "fri": [["09:00", "18:00"]], "sat": [], "sun": []}
    db.commit()
    _ingest(db, tenant, datetime(2026, 10, 20, 5, 0))   # 09:00 Dubai, Tuesday: open
    _ingest(db, tenant, datetime(2026, 10, 20, 16, 0))  # 20:00 Dubai: closed
    rows = {r.hour: r for r in db.scalars(select(CallTally))}
    assert rows[9].after_hours == 0 and rows[20].after_hours == 1


def test_no_opening_hours_means_nothing_is_after_hours(db):
    tenant = make_tenant(db)
    _ingest(db, tenant, datetime(2026, 10, 20, 2, 0))
    assert db.scalars(select(CallTally)).one().after_hours == 0
    assert call_tally.is_after_hours(tenant, datetime(2026, 10, 20, 2, 0)) is None


def test_intent_and_department_are_counted_per_day(db):
    tenant = make_tenant(db)  # department_extensions {"billing": "1001", "support": "1002"}
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0), intent="billing_inquiry")
    _ingest(db, tenant, datetime(2026, 10, 20, 10, 0), intent="billing_inquiry",
            disposition=Disposition.transferred, extension="1001")
    _ingest(db, tenant, datetime(2026, 10, 20, 11, 0), intent=None,
            disposition=Disposition.transferred, extension="1999")
    rows = {(r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    assert rows == {("intent", "billing_inquiry"): 2, ("intent", "none"): 1,
                    ("department", "billing"): 1, ("department", "ext 1999"): 1}


WEEKDAYS_9_TO_6 = {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]], "wed": [["09:00", "18:00"]],
                   "thu": [["09:00", "18:00"]], "fri": [["09:00", "18:00"]], "sat": [], "sun": []}


def test_backfill_v2_fills_breakdowns_and_after_hours_once(db):
    tenant = make_tenant(db)  # department_extensions {"billing": "1001", "support": "1002"}
    tenant.time_zone = "Asia/Dubai"
    tenant.opening_hours = WEEKDAYS_9_TO_6
    db.commit()
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 5, 30), intent_detected="sales")  # 09:30, open
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 16, 30), intent_detected="billing_inquiry",
                  disposition=Disposition.transferred, transferred_to_extension="1001")  # 20:30, closed
    assert call_tally.backfill(db) == 2
    assert {r.hour: r.after_hours for r in db.scalars(select(CallTally))} == {9: 0, 20: 1}
    rows = {(r.local_date, r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    day = date(2026, 10, 20)
    assert rows == {(day, "intent", "sales"): 1, (day, "intent", "billing_inquiry"): 1,
                    (day, "department", "billing"): 1}

    assert call_tally.backfill(db) == 0  # once: nothing is counted twice
    assert {r.hour: r.after_hours for r in db.scalars(select(CallTally))} == {9: 0, 20: 1}
    assert {(r.local_date, r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))} == rows


def test_backfill_v2_adds_to_a_breakdown_already_there(db):
    # A row for the same day and reason is already there: the pass adds to it rather than stopping start-up.
    tenant = make_tenant(db)
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 30), intent_detected="sales")
    db.add(CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="intent", key="sales", calls=2))
    db.commit()
    assert call_tally.backfill(db) == 1
    rows = {(r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    assert rows == {("intent", "sales"): 3}
    assert call_tally.backfill(db) == 0
    assert db.scalars(select(CallTallyBreakdown)).one().calls == 3


def test_a_call_to_a_person_counts_under_their_department_and_them(db):
    tenant = make_tenant(db)  # 1023 is shared by John and Maria and is no department's extension
    attempt = {"department": "billing", "person": "John Smith", "style": "warm", "outcome": "accepted",
               "notes_due": False}
    _ingest(db, tenant, datetime(2026, 10, 20, 10, 0), disposition=Disposition.transferred, extension="1023",
            attempts=[attempt])
    rows = {(r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    assert rows == {("intent", "none"): 1, ("department", "billing"): 1, ("person", "John Smith"): 1}


def test_calls_without_attempts_keep_the_extension_lookup(db):
    tenant = make_tenant(db)
    declined = {"department": "support", "person": "Maria Lopez", "style": "warm", "outcome": "declined",
                "notes_due": False}
    _ingest(db, tenant, datetime(2026, 10, 20, 10, 0), disposition=Disposition.transferred, extension="1001")
    _ingest(db, tenant, datetime(2026, 10, 20, 11, 0), disposition=Disposition.transferred, extension="1002",
            attempts=[declined])  # nobody took it, so the extension decides
    rows = {(r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    assert rows == {("intent", "none"): 2, ("department", "billing"): 1, ("department", "support"): 1}
