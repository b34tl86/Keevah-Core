from datetime import datetime
from uuid import uuid4

from sqlalchemy import select, text

from backend.database import run_migrations
from backend.models import CallerOptOut, CallLog, CallTallyBreakdown, Disposition, SystemSetting
from backend.schemas.call_log import CallLogIngest
from backend.services import call_blocking, call_facts, call_service, caller_data
from backend.services.call_facts import call_department, call_person, fill_report_fields
from backend.services.call_tally import reached
from backend.services.phone_numbers import e164
from tests.conftest import make_call_log
from tests.test_call_blocking import SPAMMER, block
from tests.test_call_tally import WEEKDAYS_9_TO_6
from tests.test_internal_router import SECRET, _ingest_payload

KNOWN = {"billing", "support"}
ACCEPTED_BILLING = {"department": "billing", "person": "Ann", "style": "warm", "outcome": "accepted",
                    "notes_due": False}
DECLINED_SUPPORT = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
DIAL_OUT = {"department": None, "person": "Sara", "style": "cold", "outcome": "put_through", "notes_due": False,
            "dialled": "+971501234567"}


def test_reached_keeps_only_attempts_that_reached_someone_in_order():
    bob = {"department": "support", "person": "Bob", "style": "cold", "outcome": "put_through", "notes_due": False}
    assert reached([ACCEPTED_BILLING, DECLINED_SUPPORT, DIAL_OUT, bob]) == [ACCEPTED_BILLING, bob]
    assert reached(None) == []


def test_keevas_note_wins_then_who_was_reached_then_the_summary():
    assert call_department([ACCEPTED_BILLING], "support", KNOWN, "billing") == "support"
    assert call_department([ACCEPTED_BILLING], "marketing", KNOWN, "support") == "billing"  # unknown note ignored
    assert call_department([DECLINED_SUPPORT], None, KNOWN, "billing") == "billing"  # declined reached no one
    assert call_department([DIAL_OUT], None, KNOWN) is None  # a dial-out is never a department
    assert call_department([], None, KNOWN, "marketing") is None  # the summary's pick must be theirs
    assert call_department([], None, KNOWN) is None


def test_a_person_reached_with_no_department_falls_through_to_the_summary():
    nameless = {**ACCEPTED_BILLING, "department": None}
    assert call_department([nameless], None, KNOWN, "support") == "support"
    assert call_department([nameless], None, KNOWN) is None


def test_the_person_is_the_last_one_reached_by_name():
    bob = {"department": "support", "person": "Bob", "style": "cold", "outcome": "put_through", "notes_due": False}
    assert call_person([ACCEPTED_BILLING, bob]) == "Bob"
    assert call_person([{**ACCEPTED_BILLING, "person": None}]) is None
    assert call_person([{**bob, "outcome": "no_answer"}]) is None
    assert call_person([DIAL_OUT]) is None


def test_fill_report_fields_sets_all_four(db, tenant):
    tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
    call = CallLog(tenant_id=tenant.id, caller_id="+15550001111", disposition=Disposition.transferred,
                   started_at=datetime(2026, 10, 20, 16, 0), transfer_attempts=[ACCEPTED_BILLING])  # 20:00 Dubai
    fill_report_fields(call, tenant, wait_seconds=14)
    assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
        ("billing", "Ann", 14, True)
    call.started_at = datetime(2026, 10, 20, 5, 0)  # 09:00 Dubai: open
    fill_report_fields(call, tenant)
    assert call.after_hours is False and call.transfer_wait_seconds is None
    tenant.opening_hours = None
    fill_report_fields(call, tenant)
    assert call.after_hours is None  # no hours set: unknown, not "in hours"


def test_upgrading_adds_the_columns_and_indexes(engine):
    with engine.begin() as conn:
        for name in ("ix_call_logs_tenant_started", "ix_call_logs_tenant_department",
                     "ix_call_logs_tenant_disposition"):
            conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
        for column in ("department", "put_through_to", "transfer_wait_seconds", "after_hours"):
            conn.execute(text(f"ALTER TABLE call_logs DROP COLUMN {column}"))
    run_migrations(engine)
    with engine.connect() as conn:
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
        indexes = {r[1] for r in conn.execute(text("PRAGMA index_list(call_logs)"))}
    assert {"department", "put_through_to", "transfer_wait_seconds", "after_hours"} <= cols
    assert {"ix_call_logs_tenant_started", "ix_call_logs_tenant_department",
            "ix_call_logs_tenant_disposition"} <= indexes


def test_old_calls_are_filled_in_once(db, tenant):
    tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
    db.commit()
    put_through = make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 16, 0),
                                disposition=Disposition.transferred, transfer_attempts=[ACCEPTED_BILLING])
    handled = make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 6, 0), transfer_attempts=[])
    pre_v1 = make_call_log(db, tenant, disposition=Disposition.transferred, transferred_to_extension="1001",
                           transfer_attempts=[])  # from before attempts were recorded
    assert call_facts.backfill(db) == 3
    db.expire_all()
    assert (put_through.department, put_through.put_through_to, put_through.transfer_wait_seconds,
            put_through.after_hours) == ("billing", "Ann", None, True)
    assert (handled.department, handled.put_through_to, handled.after_hours) == (None, None, False)
    assert pre_v1.department is None  # No department, as the design says
    assert db.get(SystemSetting, "call_report_fields_backfilled") is not None
    put_through.department = None
    db.commit()
    assert call_facts.backfill(db) == 0  # a second start leaves the calls alone
    db.expire_all()
    assert put_through.department is None


# ------------------------------------------------------------------ saved with each call

BLOCKED_UUID = "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a"


def _saved(client, db, **fields) -> CallLog:
    uuid = str(uuid4())
    resp = client.post(f"/internal/calls/ingest?tenant_id={fields.pop('tenant').id}", headers=SECRET,
                       json=_ingest_payload(call_uuid=uuid, **fields))
    assert resp.status_code == 201, resp.text
    return db.scalar(select(CallLog).where(CallLog.call_uuid == uuid))


def test_a_saved_call_records_its_facts(client, db, tenant):
    tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
    db.commit()
    call = _saved(client, db, tenant=tenant, started_at="2026-10-20T16:00:00", disposition="transferred",
                  transferred_to_extension="1001", transfer_warm=True, transfer_attempts=[ACCEPTED_BILLING],
                  transfer_wait_seconds=14)
    assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
        ("billing", "Ann", 14, True)


def test_keevas_note_and_the_summarys_pick_name_the_department(client, db, tenant):
    assert _saved(client, db, tenant=tenant, department_noted="support").department == "support"
    assert _saved(client, db, tenant=tenant, summary_department="support").department == "support"
    assert _saved(client, db, tenant=tenant, department_noted="billing",
                  summary_department="support").department == "billing"
    assert _saved(client, db, tenant=tenant, summary_department="marketing").department is None


def test_an_older_telephony_service_still_saves(client, db, tenant):
    call = _saved(client, db, tenant=tenant)  # none of the new fields
    assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
        (None, None, None, None)


def test_values_that_cant_be_right_are_refused(client, tenant):
    for bad in ({"transfer_wait_seconds": -1}, {"department_noted": "x" * 65}):
        resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                           json=_ingest_payload(**bad))
        assert resp.status_code == 422


def test_an_opted_out_caller_keeps_the_calls_department(client, db, tenant):
    number = "+15550001234"  # _ingest_payload's caller_id
    db.add(CallerOptOut(tenant_id=tenant.id,
                        number_hash=caller_data.opt_out_hash(tenant.id, e164(number, tenant.country_code))))
    db.commit()
    call = _saved(client, db, tenant=tenant, disposition="voicemail", voicemail_message="Call me back",
                  summary_department="support")
    assert (call.voicemail_message, call.caller_name, call.department) == (None, None, "support")


def test_a_blocked_call_records_after_hours(db, tenant):
    tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
    block(db, tenant)
    call_blocking.screen(db, tenant, caller_id=SPAMMER, caller_name=None, call_uuid=BLOCKED_UUID,
                         live_model="test", now=datetime(2026, 10, 20, 16, 0))
    db.commit()
    call = db.scalar(select(CallLog).where(CallLog.call_uuid == BLOCKED_UUID))
    assert (call.after_hours, call.department, call.put_through_to) == (True, None, None)


def test_the_dashboard_still_counts_departments_by_who_was_put_through(db, tenant):
    data = CallLogIngest.model_validate(_ingest_payload(disposition="voicemail", department_noted="support"))
    call, _ = call_service.ingest_call(db, tenant.id, data)
    assert call.department == "support"
    assert db.scalars(select(CallTallyBreakdown).where(CallTallyBreakdown.kind == "department")).all() == []
