"""Department-limited people see only their departments' calls, everywhere a call or a call count shows: the list,
the detail, messages, export, metrics, the dashboard, the board, live calls and the live stream.

`tenant` has billing (1001) and support (1002). The calls all started today: billing (attempt billing), support (an
older call: put through to 1002, no attempts), tried_both (billing, then support) and a voicemail (no department).
"""
import asyncio
import csv
import io
from dataclasses import dataclass
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.database import utcnow
from backend.models import AuditEvent, CallLog, Disposition, MemberRole
from backend.services import call_tally
from backend.services.call_service import department_clause
from backend.services.dashboard_stats import Period, build_stats
from backend.services.live_calls import LiveCallRegistry, registry
from backend.services.local_time import zone
from tests.conftest import authenticate, make_call_log, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
UTC = zone("UTC")


def attempt(department: str, outcome: str = "put_through") -> dict:
    return {"department": department, "style": "cold", "outcome": outcome, "notes_due": False}


@dataclass
class Calls:
    billing: int
    support: int
    tried_both: int
    voicemail: int


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


def _today():
    return utcnow() - timedelta(seconds=30)


@pytest.fixture
def calls(db, tenant) -> Calls:
    now = _today()
    billing = make_call_log(db, tenant, started_at=now, disposition=Disposition.transferred,
                            transferred_to_extension="1001", transfer_attempts=[attempt("billing")])
    support = make_call_log(db, tenant, started_at=now, disposition=Disposition.transferred,
                            transferred_to_extension="1002")
    tried_both = make_call_log(db, tenant, started_at=now, disposition=Disposition.transferred,
                               transferred_to_extension="1002",
                               transfer_attempts=[attempt("billing", "no_answer"), attempt("support")])
    voicemail = make_call_log(db, tenant, started_at=now, disposition=Disposition.voicemail,
                              voicemail_message="Please call me back.")
    return Calls(billing.id, support.id, tried_both.id, voicemail.id)


def client_for(app, db, tenant, email, role=MemberRole.staff, **access) -> TestClient:
    return authenticate(TestClient(app), make_member(db, tenant, email, role, **access))


def ids(resp) -> set[int]:
    return {c["id"] for c in resp.json()["items"]}


def csv_rows(resp) -> list[dict]:
    return list(csv.DictReader(io.StringIO(resp.text)))


def last_audit(db, action) -> AuditEvent:
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


def test_the_list_shows_only_their_departments_calls(staff_limited_client, calls):
    assert ids(staff_limited_client.get("/api/call-logs")) == {calls.support, calls.tried_both}


def test_other_departments_calls_are_404(staff_limited_client, calls):
    assert staff_limited_client.get(f"/api/call-logs/{calls.billing}").status_code == 404
    assert staff_limited_client.post(f"/api/call-logs/{calls.billing}/returned", headers=H).status_code == 404


def test_calls_with_no_department_are_hidden_from_limited_people(staff_limited_client, calls):
    assert staff_limited_client.get("/api/call-logs/messages").json()["total"] == 0
    assert staff_limited_client.get(f"/api/call-logs/{calls.voicemail}").status_code == 404


def test_export_follows_the_department_limit(app, db, tenant, calls):
    limited_manager = client_for(app, db, tenant, "lm@test.com", MemberRole.manager, departments=["support"])
    assert len(csv_rows(limited_manager.get("/api/call-logs/export"))) == 2


def test_metrics_and_dashboard_count_only_their_calls(staff_limited_client, calls):
    assert staff_limited_client.get("/api/metrics").json()["calls_today"] == 2
    assert staff_limited_client.get("/api/dashboard").json()["stats"]["totals"]["calls"] == 2


def test_a_call_offered_to_two_departments_counts_once_for_each(app, db, tenant, calls):
    billing_client = client_for(app, db, tenant, "b@test.com", departments=["billing"])
    support_client = client_for(app, db, tenant, "s@test.com", departments=["support"])
    assert calls.tried_both in ids(billing_client.get("/api/call-logs")) & ids(support_client.get("/api/call-logs"))
    assert billing_client.get("/api/metrics").json()["calls_today"] == 2  # billing + tried_both


def test_board_row_hides_failed_emails_from_limited_people(staff_limited_client, calls):
    row = staff_limited_client.get("/api/board").json()["organisations"][0]
    assert (row["failed_emails_24h"], row["calls_today"]) == (None, 2)


def test_server_status_is_hidden_from_limited_people(staff_limited_client, db, tenant):
    tenant.show_server_status = True
    db.commit()
    assert staff_limited_client.get("/api/dashboard").json()["server_status_visible"] is False
    assert staff_limited_client.get("/api/dashboard/status").status_code == 403


def test_live_calls_show_only_their_departments(staff_limited_client, tenant):
    registry.upsert("u-1", tenant.id, department="support")
    registry.upsert("u-2", tenant.id, department="billing")
    registry.upsert("u-3", tenant.id)  # not with a department yet
    assert [c["call_uuid"] for c in staff_limited_client.get("/api/live-calls").json()] == ["u-1"]
    assert staff_limited_client.get("/api/metrics").json()["active_calls"] == 1


def test_limited_stats_match_the_tally_when_every_call_has_a_department(db, tenant):
    now = _today()
    for i, (department, disposition) in enumerate([("billing", Disposition.transferred),
                                                   ("support", Disposition.transferred),
                                                   ("support", Disposition.voicemail)]):
        log = make_call_log(db, tenant, started_at=now - timedelta(minutes=i), disposition=disposition,
                            duration_seconds=30 + i, transfer_attempts=[attempt(department)],
                            intent_detected=f"intent-{i}")
        call_tally.record(db, tenant, log)
    db.commit()
    period = Period("today", None, None)
    limited = build_stats(db, [tenant], period, UTC, departments=frozenset({"billing", "support"}))
    assert limited == build_stats(db, [tenant], period, UTC)
    assert limited.totals.calls == 3 and limited.departments == {"billing": 1, "support": 2}


def test_a_stale_department_name_shows_only_calls_under_that_name(app, db, tenant, calls):  # Review Focus 4
    """Limited to "sales", which the organisation no longer has: they see the older call recorded under it, never
    every department."""
    sales_call = make_call_log(db, tenant, started_at=_today(), disposition=Disposition.transferred,
                               transfer_attempts=[attempt("sales")])
    sales_client = client_for(app, db, tenant, "sales@test.com", departments=["sales"])
    assert ids(sales_client.get("/api/call-logs")) == {sales_call.id}
    assert sales_client.get("/api/metrics").json()["calls_today"] == 1


def test_an_empty_department_list_sees_nothing(app, db, tenant, calls):  # Review Focus 4: never "all"
    empty_client = client_for(app, db, tenant, "empty@test.com", departments=[])
    assert ids(empty_client.get("/api/call-logs")) == set()
    assert empty_client.get("/api/metrics").json()["calls_today"] == 0
    assert empty_client.get("/api/dashboard").json()["stats"]["totals"]["calls"] == 0


def test_department_clause_matches_attempts_and_extensions(db, tenant, calls):
    q = select(CallLog.id).where(department_clause(tenant, frozenset({"support"})))
    assert set(db.scalars(q)) == {calls.support, calls.tried_both}
    assert set(db.scalars(select(CallLog.id).where(department_clause(tenant, frozenset())))) == set()


def test_transcripts_hidden_without_the_switch(app, db, tenant, calls):
    no_transcripts_client = client_for(app, db, tenant, "nt@test.com", can_read_transcripts=False)
    body = no_transcripts_client.get(f"/api/call-logs/{calls.support}").json()
    assert (body["transcripts"], body["transcripts_hidden"], body["ai_summary"]) == ([], True, "Asked about an invoice.")


def test_staff_can_mark_messages_returned(staff_client, db, calls):
    assert staff_client.post(f"/api/call-logs/{calls.voicemail}/returned", headers=H).status_code == 204
    assert last_audit(db, "call_logs.message_returned").actor_role == "staff"


def test_managers_export_and_staff_cannot(manager_client, staff_client):
    assert (manager_client.get("/api/call-logs/export").status_code,
            staff_client.get("/api/call-logs/export").status_code) == (200, 403)


def test_an_operator_names_the_calls_organisation_to_mark_it_returned(super_admin_client, tenant, calls):
    assert super_admin_client.post(f"/api/call-logs/{calls.voicemail}/returned", headers=H).status_code == 422
    url = f"/api/call-logs/{calls.voicemail}/returned?tenant_id={tenant.id}"
    assert super_admin_client.post(url, headers=H).status_code == 204


def drained(sub) -> list[dict]:
    out = []
    while not sub.queue.empty():
        out.append(sub.queue.get_nowait())
    return out


async def test_a_limited_subscriber_gets_only_its_departments_updates():
    reg = LiveCallRegistry()
    sub = reg.subscribe(1, frozenset({"support"}))
    reg.upsert("u-1", 1, department="support")
    reg.upsert("u-2", 1, department="billing")
    await asyncio.sleep(0)
    assert [e["call"]["call_uuid"] for e in drained(sub)] == ["u-1"]


async def test_a_call_moving_to_another_department_ends_for_a_limited_subscriber():
    reg = LiveCallRegistry()
    sub = reg.subscribe(1, frozenset({"support"}))
    reg.upsert("u-1", 1, department="support")
    reg.upsert("u-1", 1, department="billing")
    reg.upsert("u-1", 1, status="transferring")  # still with billing: nothing more
    await asyncio.sleep(0)
    assert [e["type"] for e in drained(sub)] == ["call_update", "call_ended"]


async def test_call_ended_goes_only_to_subscribers_that_saw_the_call():
    reg = LiveCallRegistry()
    billing = reg.subscribe(1, frozenset({"billing"}))
    support = reg.subscribe(1, frozenset({"support"}))
    everyone = reg.subscribe(1)
    reg.upsert("u-1", 1, department="support")
    reg.end("u-1")
    await asyncio.sleep(0)
    assert drained(billing) == []
    assert [e["type"] for e in drained(support)] == ["call_update", "call_ended"]
    assert [e["type"] for e in drained(everyone)] == ["call_update", "call_ended"]


def test_a_message_about_their_department_is_theirs_even_if_never_offered(app, db, tenant, staff_limited_client,
                                                                           calls):
    noted = make_call_log(db, tenant, started_at=_today(), disposition=Disposition.voicemail,
                          voicemail_message="Please call me back.", department="support")
    assert ids(staff_limited_client.get("/api/call-logs")) == {calls.support, calls.tried_both, noted.id}
    assert staff_limited_client.get(f"/api/call-logs/{noted.id}").status_code == 200
    assert staff_limited_client.get("/api/metrics").json()["calls_today"] == 3
    billing_client = client_for(app, db, tenant, "b2@test.com", departments=["billing"])
    assert noted.id not in ids(billing_client.get("/api/call-logs"))
