"""Caller data requests (issue #37): find, export and erase one caller's data; Don't record or transcribe."""
import json
import uuid
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.config import settings
from backend.database import utcnow
from backend.models import (
    Appointment,
    AuditEvent,
    CallBlockEntry,
    CallerOptOut,
    CallLog,
    Contact,
    Disposition,
    KnowledgeQuestion,
    Transcript,
    Webhook,
    WebhookDelivery,
)
from backend.permissions import Access, Cap, RoleSpec, effective_caps
from backend.services import audit_service, caller_data, system_status
from backend.services.crypto import encrypt_value
from backend.services.live_calls import registry
from tests.conftest import authenticate, make_call_log, make_member, make_tenant
from tests.test_email_service import H, _no_server_from_env, outbox  # noqa: F401 (fixtures)

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
CSRF = {"X-CSRF-Token": "test-csrf-token"}
NUMBER = "+971501234567"
MERGED = "+971509998888"  # merged into the caller's contact: the same person
OTHER = "+971551112222"
NOW = utcnow()


@pytest.fixture(autouse=True)
def _no_live_calls():
    registry.clear()
    yield
    registry.clear()


def url(tenant, action: str) -> str:
    return f"/api/tenants/{tenant.id}/caller-data/{action}"


def post(client, tenant, action, **body):
    return client.post(url(tenant, action), json=body, headers=CSRF)


def ingest(client, tenant, caller_id=NUMBER, **body):
    payload = {"call_uuid": str(uuid.uuid4()), "caller_id": caller_id, "disposition": "completed",
               "started_at": (NOW - timedelta(minutes=30)).isoformat(), "duration_seconds": 75,
               "caller_name": "Sara Khan", "ai_summary": "Asked about the boiler.",
               "transcripts": [{"speaker": "caller", "text": "My boiler is leaking.", "timestamp_ms": 0}], **body}
    response = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def dead_letter(tenant, caller_id):
    folder = system_status.FAILED_INGEST_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4()}.json.enc"
    record = {"tenant_id": tenant.id, "payload": {"caller_id": caller_id, "caller_name": "Sara Khan"}}
    path.write_text(encrypt_value(json.dumps(record)), encoding="utf-8")
    return path


@pytest.fixture
def owner_api(app, owner):
    return authenticate(TestClient(app), owner)


@pytest.fixture
def caller(client, db, tenant):
    """Sara: calls in three spellings of her number and one from a number merged into her contact, a message, a
    contact saved from a call, an audit line and a webhook delivery naming her number. And another caller."""
    spellings = ("0501234567", "+971 50 123 4567", '"Sara" <sip:971501234567@pbx>')
    ids = [ingest(client, tenant, caller_id=c) for c in spellings]
    ids.append(ingest(client, tenant, caller_id=MERGED, disposition="voicemail",
                      voicemail_message="Please ring me back about the boiler."))
    other_id = ingest(client, tenant, caller_id=OTHER, caller_name="Omar Ali")
    contact = db.scalar(select(Contact).where(Contact.number == NUMBER))
    contact.other_numbers = [MERGED]
    db.delete(db.scalar(select(Contact).where(Contact.number == MERGED)))
    hook = Webhook(tenant_id=tenant.id, url="https://crm.example/hook", events=["call.ended"], secret="whsec_x")
    db.add(hook)
    db.flush()
    db.add_all([
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id="evt_1",
                        payload={"data": {"call_id": ids[0], "caller_number": "0501234567"}}, status="pending"),
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.started", event_id="evt_2",
                        payload={"data": {"caller_number": NUMBER, "caller_name": "Sara Khan"}}, status="delivered"),
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id="evt_3",
                        payload={"data": {"call_id": other_id, "caller_number": OTHER}}, status="pending"),
    ])
    audit_service.record(db, "contact.updated", tenant_id=tenant.id,
                         details={"before": {"name": "Sara", "number": NUMBER},
                                  "after": {"name": "Sara Khan", "number": NUMBER}})
    audit_service.record(db, "contact.created", tenant_id=tenant.id, details={"name": "Omar Ali", "number": OTHER})
    db.commit()
    return {"call_ids": ids, "other_id": other_id, "contact_id": contact.id}


def _sources(body) -> dict:
    return {s["key"]: s for s in body["caller"]["sources"]}


# ------------------------------------------------------------------ search


def test_search_by_number_finds_every_spelling_and_merged_numbers(owner_api, tenant, caller):
    response = post(owner_api, tenant, "search", number="050 123 4567")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["caller"]["numbers"] == ["050 123 4567", "050 999 8888"]
    found = _sources(body)
    assert found["calls"]["count"] == 4
    assert [i["title"] for i in found["calls"]["items"]].count("Message taken") == 1
    assert {t for i in found["calls"]["items"] for t in i["tags"]} >= {"Transcript", "Summary", "Message"}
    assert found["calls"]["summary"].startswith("4 calls · 4 with a transcript · 4 with a summary · 1 message")
    assert found["contacts"]["count"] == 1 and found["contacts"]["kept"] == 0
    assert found["webhook_deliveries"]["count"] == 2
    assert found["audit_lines"]["count"] == 1
    assert body["caller"]["opted_out"] is False and body["caller"]["on_call_now"] is False


def test_search_by_name_lists_the_numbers_that_gave_it(owner_api, tenant, caller):
    body = post(owner_api, tenant, "search", name="sara").json()
    assert body["caller"] is None
    numbers = {m["number"]: m for m in body["matches"]}
    assert numbers["050 123 4567"]["calls"] == 3 and "Sara Khan" in numbers["050 123 4567"]["names"]
    assert "055 111 2222" not in numbers


def test_search_needs_a_number_or_a_name(owner_api, tenant):
    assert post(owner_api, tenant, "search", number="hello").status_code == 422
    assert post(owner_api, tenant, "search", name="a").status_code == 422


def test_another_organisations_callers_are_never_found(owner_api, client, db, tenant, caller):
    other = make_tenant(db, "Other Ltd", "other")
    ingest(client, other, caller_id=NUMBER)
    body = post(owner_api, tenant, "search", number=NUMBER).json()
    assert _sources(body)["calls"]["count"] == 4
    assert post(owner_api, other, "search", number=NUMBER).status_code == 404


def test_searches_are_audited_without_the_number_or_the_name(owner_api, db, tenant, caller):
    post(owner_api, tenant, "search", number=NUMBER)
    post(owner_api, tenant, "search", name="Sara")
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "caller_data.searched")
                       .order_by(AuditEvent.id)).all()
    assert len(lines) == 2
    text = json.dumps([line.details for line in lines])
    assert "501234567" not in text and "Sara" not in text
    assert lines[0].details["caller_ref"] == caller_data.caller_ref(tenant.id, NUMBER)
    assert lines[0].details["found"]["calls"] == 4
    assert lines[0].details["request_id"].startswith("req_")


# ------------------------------------------------------------------ export


def test_export_holds_calls_transcripts_summaries_messages_and_contacts(owner_api, db, tenant, caller):
    path = dead_letter(tenant, "0501234567")
    response = post(owner_api, tenant, "export", number=NUMBER)
    assert response.status_code == 200
    assert response.headers["content-disposition"].startswith('attachment; filename="caller-data-req_')
    data = response.json()
    assert len(data["calls"]) == 4 and data["numbers"] == [NUMBER, MERGED]
    assert {c["summary"] for c in data["calls"]} == {"Asked about the boiler."}
    assert any(c["message"] == "Please ring me back about the boiler." for c in data["calls"])
    assert data["calls"][0]["transcript"] == [{"speaker": "caller", "text": "My boiler is leaking.", "at_ms": 0}]
    assert [c["name"] for c in data["contacts"]] == ["Sara Khan"]
    assert len(data["unsaved_calls"]) == 1 and path.exists()  # exporting deletes nothing
    assert "Omar" not in response.text
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "caller_data.exported"))
    assert line.details["exported"] == {"calls": 4, "appointments": 0, "contacts": 1, "outbound_calls": 0, "unsaved_calls": 1}
    assert line.details["request_id"] == data["request_id"] and "501234567" not in json.dumps(line.details)


# ------------------------------------------------------------------ erase


def _count(db, model, *where) -> int:
    return db.scalar(select(func.count()).select_from(model).where(*where))


def test_erase_deletes_the_caller_everywhere_and_keeps_the_dashboard_counts(owner_api, db, tenant, caller):
    letter, others_letter = dead_letter(tenant, NUMBER), dead_letter(tenant, OTHER)
    stats_before = owner_api.get("/api/dashboard", params={"range": "7d"}).json()["stats"]

    response = post(owner_api, tenant, "erase", number="0501234567", confirm="+971 50 123 4567")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["erased"] == {"calls": 4, "contacts": 1, "webhook_deliveries": 2, "unsaved_calls": 1, "outbound_calls": 0,
                              "audit_lines": 1, "appointments": 0, "report_templates": 0,
                              "report_downloads": 0}
    db.expire_all()
    assert _count(db, CallLog, CallLog.id.in_(caller["call_ids"])) == 0
    assert _count(db, Transcript, Transcript.call_log_id.in_(caller["call_ids"])) == 0
    assert _count(db, Contact, Contact.id == caller["contact_id"]) == 0
    assert not letter.exists() and others_letter.exists()
    # The other caller is untouched.
    assert db.get(CallLog, caller["other_id"]) is not None
    assert _count(db, Contact, Contact.number == OTHER) == 1
    assert _count(db, WebhookDelivery) == 1
    # Dashboard counts come from the anonymous tally: the same after the erase.
    assert owner_api.get("/api/dashboard", params={"range": "7d"}).json()["stats"] == stats_before
    # The earlier audit line keeps what happened, with the number blanked; one about someone else is untouched.
    updated = db.scalar(select(AuditEvent).where(AuditEvent.action == "contact.updated"))
    assert updated.details == {"before": {"name": "(erased)", "number": "(erased)"},
                               "after": {"name": "(erased)", "number": "(erased)"}}
    created = db.scalar(select(AuditEvent).where(AuditEvent.action == "contact.created"))
    assert created.details == {"name": "Omar Ali", "number": OTHER}
    line = db.scalar(select(AuditEvent).where(AuditEvent.action == "caller_data.erased"))
    assert "501234567" not in json.dumps(line.details) and "Sara" not in json.dumps(line.details)
    assert line.actor_id is not None and line.details["erased"]["calls"] == 4
    # Searching again finds nothing left to erase.
    found = _sources(post(owner_api, tenant, "search", number=NUMBER).json())
    assert all(s["count"] == 0 for s in found.values())


def test_contacts_staff_added_are_kept_and_shown(owner_api, db, tenant):
    db.add(Contact(tenant_id=tenant.id, name="Sara Khan", number=NUMBER, source="admin"))
    db.add(CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="0501234567", label="050 123 4567"))
    db.commit()
    found = _sources(post(owner_api, tenant, "search", number=NUMBER).json())
    assert found["contacts"]["kept"] == 1 and found["contacts"]["items"][0]["kept"]
    assert found["block_list"]["count"] == 1 and found["block_list"]["kept"] == 1
    body = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER).json()
    assert body["erased"]["contacts"] == 0 and body["kept"] == {"contacts": 1, "block_list": 1}
    assert _count(db, Contact) == 1 and _count(db, CallBlockEntry) == 1


def test_erasing_a_caller_leaves_a_kept_contact_saved_from_a_call(owner_api, db, tenant):
    kept = Contact(tenant_id=tenant.id, name="Johann", number=NUMBER, source="call", kept=True, company="Globex",
                   email="j@example.com", job_title="Buyer", notes="Likes calls early", say_as="yo-han")
    db.add(kept)
    db.commit()
    found = _sources(post(owner_api, tenant, "search", number=NUMBER).json())
    assert found["contacts"]["kept"] == 1
    body = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER).json()
    assert body["erased"]["contacts"] == 0 and _count(db, Contact) == 1
    db.refresh(kept)
    assert (kept.company, kept.email, kept.say_as) == ("Globex", "j@example.com", "yo-han")  # the kept one is whole
    kept.kept = False
    db.commit()
    body = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER).json()
    # The unkept one goes with all its details (the row holds them, so no row means none left).
    assert body["erased"]["contacts"] == 1 and _count(db, Contact) == 0


def test_a_callers_export_has_every_detail_of_their_contact_and_say_as_of_their_calls(owner_api, db, tenant, caller):
    contact = db.get(Contact, caller["contact_id"])
    contact.kept, contact.company, contact.email, contact.job_title = True, "Globex", "j@example.com", "Buyer"
    contact.notes, contact.say_as = "Likes calls early", "yo-han"
    contact.other_numbers = [MERGED, "+971501112222"]
    contact.number_labels = {"+971501112222": "office"}
    db.commit()
    body = post(owner_api, tenant, "export", number=NUMBER).json()
    contact = body["contacts"][0]
    assert (contact["company"], contact["email"], contact["job_title"], contact["notes"], contact["say_as"],
            contact["kept"]) == ("Globex", "j@example.com", "Buyer", "Likes calls early", "yo-han", True)
    assert contact["other_numbers"] == [{"number": MERGED, "label": "Other"},
                                        {"number": "+971501112222", "label": "Office"}]
    assert body["calls"] and all("caller_say_as" in c for c in body["calls"])
    # The name search also finds a contact by how its name is said, or by its company.
    for term in ("yo-han", "Globex"):
        matches = post(owner_api, tenant, "search", name=term).json()["matches"]
        assert "050 123 4567" in {m["number"] for m in matches}, term


def _appointment(db,tenant, number, name, key, call_uuid=None):
    appt = Appointment(tenant_id=tenant.id, provider="google", type_id="service", type_name="Boiler service",
                       start_at=NOW + timedelta(days=2), end_at=NOW + timedelta(days=2, hours=1), time_zone="Asia/Dubai",
                       caller_name=name, caller_number=number, caller_email="sara@example.com", booking_key=key,
                       call_uuid=call_uuid)
    db.add(appt)
    db.flush()
    audit_service.record(db, "appointment.booked", tenant_id=tenant.id, target_type="appointment",
                         target_id=appt.id, details={"appointment_id": appt.id, "type": "Boiler service",
                                                     "caller_name": name, "call_uuid": call_uuid})
    db.commit()
    return appt


def test_appointments_are_found_exported_and_erased(owner_api, db, tenant):
    mine = _appointment(db, tenant, "+971 50 123 4567", "Sara Khan", "k1").id
    others = _appointment(db, tenant, OTHER, "Omar Ali", "k2").id
    found = _sources(post(owner_api, tenant, "search", number=NUMBER).json())["appointments"]
    assert found["count"] == 1 and found["items"][0]["title"] == "Boiler service"
    assert "stay in your organisation's calendar" in found["summary"]
    exported = post(owner_api, tenant, "export", number=NUMBER).json()["appointments"]
    assert [(a["caller_name"], a["caller_email"]) for a in exported] == [("Sara Khan", "sara@example.com")]

    body = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER).json()

    assert body["erased"]["appointments"] == 1 and body["erased"]["audit_lines"] == 1
    db.expire_all()
    assert db.get(Appointment, mine) is None and db.get(Appointment, others) is not None
    lines = {e.target_id: e.details for e in db.scalars(select(AuditEvent).where(
        AuditEvent.action == "appointment.booked"))}
    assert lines[str(mine)]["caller_name"] == "(erased)" and lines[str(mine)]["type"] == "Boiler service"
    assert lines[str(others)]["caller_name"] == "Omar Ali"


def test_erase_needs_the_number_typed_again(owner_api, db, tenant, caller):
    response = post(owner_api, tenant, "erase", number=NUMBER, confirm="0501234568")
    assert response.status_code == 422
    assert _count(db, CallLog, CallLog.id.in_(caller["call_ids"])) == 4


def test_erase_waits_while_the_caller_is_on_a_call(owner_api, db, tenant, caller):
    registry.upsert(str(uuid.uuid4()), tenant.id, status="in_progress", caller_id="0501234567")
    response = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER)
    assert response.status_code == 409
    assert _count(db, CallLog, CallLog.id.in_(caller["call_ids"])) == 4


# ------------------------------------------------------------------ Don't record or transcribe this number


def test_an_opted_out_number_keeps_only_the_time_and_outcome(owner_api, client, db, tenant):
    response = owner_api.put(url(tenant, "opt-out"), json={"number": "050 123 4567", "opted_out": True}, headers=CSRF)
    assert response.status_code == 200 and response.json()["opted_out"] is True
    assert _count(db, CallerOptOut) == 1
    stored = db.scalar(select(CallerOptOut))
    assert "501234567" not in stored.number_hash

    call_id = ingest(client, tenant, unanswered_questions=["Do you open on Sunday?"], caller_company="Globex",
                     disposition="voicemail", voicemail_message="Ring me back.")
    call = db.get(CallLog, call_id)
    assert (call.caller_name, call.caller_company, call.ai_summary, call.voicemail_message) == (None,) * 4
    assert call.disposition == Disposition.voicemail and call.duration_seconds == 75
    assert _count(db, Transcript, Transcript.call_log_id == call_id) == 0
    assert _count(db, Contact) == 0  # never saved as a contact
    assert _count(db, KnowledgeQuestion) == 0
    # Another number is transcribed as usual.
    other = ingest(client, tenant, caller_id=OTHER)
    assert db.get(CallLog, other).ai_summary == "Asked about the boiler."

    response = owner_api.put(url(tenant, "opt-out"), json={"number": NUMBER, "opted_out": False}, headers=CSRF)
    assert response.json()["opted_out"] is False and _count(db, CallerOptOut) == 0
    actions = db.scalars(select(AuditEvent.action).where(AuditEvent.action.like("caller_data.opt_out%"))).all()
    assert actions == ["caller_data.opt_out_added", "caller_data.opt_out_removed"]


def test_erase_can_opt_the_number_out_too(owner_api, client, db, tenant, caller):
    body = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER, opt_out=True).json()
    assert body["opted_out"] is True
    assert caller_data.is_opted_out(db, tenant.id, NUMBER) and caller_data.is_opted_out(db, tenant.id, MERGED)
    call_id = ingest(client, tenant, caller_id="0509998888")
    assert db.get(CallLog, call_id).ai_summary is None


# ------------------------------------------------------------------ who may


def test_department_limited_people_never_get_it():
    role = RoleSpec(id=None, key=None, name="Privacy desk", caps=frozenset({Cap.CALLER_DATA, Cap.CALLS_VIEW}))
    assert Cap.CALLER_DATA in effective_caps(role, Access(True, True, None))
    assert Cap.CALLER_DATA not in effective_caps(role, Access(True, True, frozenset({"support"})))


def test_managers_and_staff_are_refused(app, db, tenant):
    from backend.models import MemberRole

    for role in (MemberRole.manager, MemberRole.staff):
        person = make_member(db, tenant, f"{role.value}-x@test.com", role)
        client = authenticate(TestClient(app), person)
        assert post(client, tenant, "search", number=NUMBER).status_code == 403


def test_a_number_from_another_country_is_found_by_its_international_form(db, tenant):
    make_call_log(db, tenant, caller_id="+15550001111")
    make_call_log(db, tenant, caller_id="+15550001112")
    found = caller_data.find_caller(db, tenant, "+1 555 000 1111")
    assert [c.caller_id for c in found.calls] == ["+15550001111"]
    assert caller_data.find_caller(db, tenant, "1234") is None  # an extension, not a caller


def test_erasing_a_caller_leaves_nothing_of_them_in_delivery_and_view_lines(owner_api, db, tenant, super_admin,
                                                                           monkeypatch, outbox):
    """Delivery and view lines never held the caller, so the erase has nothing to blank there (#71)."""
    from backend.models import MemberRole
    from backend.services import email_service
    from tests.test_email_service import save_server

    tenant.notification_email = "front-desk@acme.example.com"
    save_server(db, super_admin)
    colleague = make_member(db, tenant, "colleague@test.com", MemberRole.staff)
    call = make_call_log(db, tenant, caller_name="Johann Weber", caller_id=NUMBER)
    call_id = call.id
    assert email_service.deliver_call_summary(db, tenant, call)[0]
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "Mailbox unavailable: 550"))
    shared = owner_api.post(f"/api/call-logs/{call_id}/share", headers=CSRF,
                            json={"user_ids": [colleague.id]})
    assert shared.status_code == 502  # nobody reached
    assert owner_api.get(f"/api/call-logs/{call_id}").status_code == 200
    assert owner_api.get(f"/api/call-logs/{call_id}").status_code == 200

    response = post(owner_api, tenant, "erase", number=NUMBER, confirm=NUMBER)

    assert response.status_code == 200, response.text
    db.expire_all()
    lines = [e for e in db.scalars(select(AuditEvent)) if e.action.startswith("call_logs.")
             and e.target_id == str(call_id)]
    actions = {e.action for e in lines}
    assert {"call_logs.email_sent", "call_logs.email_failed", "call_logs.viewed"} <= actions
    written = json.dumps([e.details for e in lines])
    assert "501234567" not in written and "Johann" not in written and "Weber" not in written
