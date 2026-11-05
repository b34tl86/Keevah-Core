"""Transfer attempts on the call record, and the notes emailed to the department."""
import uuid

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, CallLog
from backend.services import email_service
from backend.services.email_service import send_department_notes_job
from tests.conftest import make_call_log
from tests.test_internal_router import _ingest_payload

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
BILLING = "billing-team@acme.example.com"
SUPPORT = "support-team@acme.example.com"


def attempt(department="billing", outcome="accepted", notes_due=True, style="warm", person=None):
    return {"department": department, "person": person, "style": style, "outcome": outcome, "notes_due": notes_due}


@pytest.fixture(autouse=True)
def _smtp_server(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(config, to, subject, text, html, timeout=12):
        sent.append({"to": to, "subject": subject, "text": text})
        return True, "Email sent successfully"

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    return sent


@pytest.fixture
def options(db, tenant):
    tenant.department_options = {
        "billing": {"transfer": "warm", "notes_email": BILLING, "send_notes": "always"},
        "support": {"transfer": "warm", "notes_email": SUPPORT, "send_notes": "ask"},
    }
    db.commit()


def ingest(client, tenant, **overrides):
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}",
                       json=_ingest_payload(call_uuid=str(uuid.uuid4()), **overrides), headers=SECRET)


def test_attempts_ingested_and_returned(client, db, tenant):
    attempts = [attempt("billing", "declined", notes_due=False), attempt("support", "put_through", style="cold",
                                                                          notes_due=False)]
    resp = ingest(client, tenant, transfer_attempts=attempts)
    assert resp.status_code == 201, resp.json()
    assert resp.json()["transfer_attempts"] == attempts
    assert db.get(CallLog, resp.json()["id"]).transfer_attempts == attempts


def test_old_payload_without_attempts_still_ingests(client, tenant, outbox):
    resp = ingest(client, tenant)
    assert resp.status_code == 201
    assert resp.json()["transfer_attempts"] == []
    assert outbox == []


def test_attempts_are_limited_and_checked(client, tenant):
    assert ingest(client, tenant, transfer_attempts=[attempt()] * 11).status_code == 422
    assert ingest(client, tenant, transfer_attempts=[attempt(outcome="sold")]).status_code == 422


def test_notes_sent_to_department_address_only(client, tenant, options, outbox):
    tenant.notification_email = "owner@acme.example.com"
    resp = ingest(client, tenant, transfer_attempts=[attempt("billing")])
    assert resp.status_code == 201
    notes = [m for m in outbox if m["subject"].startswith("Call notes")]
    assert len(notes) == 1
    assert notes[0]["to"] == BILLING
    assert notes[0]["subject"] == "Call notes: Jane Doe for billing"
    assert "Wanted opening hours." in notes[0]["text"]
    assert all(m["to"] != SUPPORT for m in outbox)


def test_notes_subject_says_the_department_with_spaces(db, engine, tenant, outbox):
    tenant.department_options = {"customer_service": {"transfer": "warm", "notes_email": BILLING, "send_notes": "always"}}
    db.commit()
    call = make_call_log(db, tenant, caller_name="Jane Doe")
    send_department_notes_job(tenant.id, call.id, "customer_service", db_engine=engine)
    (mail,) = outbox
    assert mail["subject"] == "Call notes: Jane Doe for customer service"


def test_nothing_sent_when_no_notes_are_due(client, tenant, options, outbox):
    ingest(client, tenant, transfer_attempts=[attempt("billing", "declined", notes_due=False)])
    assert outbox == []


def test_notes_not_sent_without_an_address_are_audited(db, engine, tenant, options, outbox, caplog):
    """Notes were due, but by the time they go the department has lost its address, or was renamed or removed: nothing
    is sent, and the organisation's audit log says so instead of the notes vanishing."""
    call = make_call_log(db, tenant)
    tenant.notification_email = "owner@acme.example.com"  # the summary's recipient: never stands in for a department
    tenant.department_options = {"billing": {"transfer": "warm", "notes_email": None, "send_notes": "never"}}
    db.commit()
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    send_department_notes_job(tenant.id, call.id, "gone", db_engine=engine)
    assert outbox == []
    db.expire_all()
    events = db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_failed")).all()
    assert [(e.tenant_id, e.outcome, e.target_id) for e in events] == [(tenant.id, "failure", str(call.id))] * 2
    assert [e.details for e in events] == [
        {"reason": "Notes not sent: the department has no notes address", "department": "billing"},
        {"reason": "Notes not sent: the department has no notes address", "department": "gone"}]
    assert "owner@acme.example.com" not in caplog.text and "billing" in caplog.text and str(call.id) in caplog.text


def test_notes_skipped_when_switched_to_never_before_send(db, engine, tenant, options, outbox):
    call = make_call_log(db, tenant)
    tenant.department_options = {"billing": {"transfer": "warm", "notes_email": BILLING, "send_notes": "never"}}
    db.commit()
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    assert outbox == []
    assert db.scalars(select(AuditEvent)).all() == []  # the organisation's own choice, not a failure


def test_notes_from_a_setup_test_call_say_so_in_the_subject(db, engine, tenant, options, outbox):
    call = make_call_log(db, tenant, caller_name="Jane Doe", is_test=True)
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    (mail,) = outbox
    assert mail["subject"] == "[Test call] Call notes: Jane Doe for billing"


@pytest.mark.parametrize("include", [False, True])
def test_notes_respect_transcript_setting(db, engine, tenant, options, outbox, include):
    from backend.models import Speaker, Transcript

    tenant.email_include_transcript = include
    call = make_call_log(db, tenant)
    call.transcripts = [Transcript(speaker=Speaker.caller, text="My boiler has exploded", timestamp_ms=0)]
    db.commit()
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    (mail,) = outbox
    assert ("My boiler has exploded" in mail["text"]) is include


def test_notes_failure_audited(db, engine, tenant, options, monkeypatch, caplog):
    # A refused recipient's error names the address: it goes in the audit entry, never in the logs.
    refused = f"SMTP error: {{'{BILLING}': (550, b'refused')}}"
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, refused))
    call = make_call_log(db, tenant)
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    db.expire_all()
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_failed")).all()
    assert event.tenant_id == tenant.id and event.outcome == "failure" and event.target_id == str(call.id)
    assert event.details["to"] == BILLING and event.details["department"] == "billing"
    assert "refused" in event.details["reason"]
    (record,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert "billing" in record.getMessage() and str(call.id) in record.getMessage()
    assert BILLING not in caplog.text


def test_notes_with_no_email_server_audited(db, engine, tenant, options, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)
    call = make_call_log(db, tenant)
    send_department_notes_job(tenant.id, call.id, "billing", db_engine=engine)
    db.expire_all()
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_failed")).all()
    assert event.details["reason"] == email_service.NO_SERVER


def test_one_email_per_department_due(client, tenant, options, outbox):
    attempts = [attempt("billing"), attempt("support", "declined"), attempt("billing", "accepted")]
    ingest(client, tenant, transfer_attempts=attempts)
    notes = sorted(m["to"] for m in outbox if m["subject"].startswith("Call notes"))
    assert notes == [BILLING, SUPPORT]


def test_a_replayed_call_sends_no_second_notes_email(client, tenant, options, outbox):
    payload = _ingest_payload(call_uuid=str(uuid.uuid4()), transfer_attempts=[attempt("billing")])
    url = f"/internal/calls/ingest?tenant_id={tenant.id}"
    client.post(url, json=payload, headers=SECRET)
    client.post(url, json=payload, headers=SECRET)
    assert len([m for m in outbox if m["subject"].startswith("Call notes")]) == 1


def test_notes_for_a_person_name_them(client, tenant, options, outbox):
    resp = ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt("billing", person="John Smith")])
    assert resp.status_code == 201, resp.json()
    assert resp.json()["transfer_attempts"][0]["person"] == "John Smith"
    (mail,) = [m for m in outbox if m["subject"].startswith("Call notes")]
    assert mail["to"] == BILLING
    assert mail["subject"] == "Call notes: Jane Doe for John Smith"


def test_two_people_on_one_call_get_one_email_each(client, tenant, options, outbox):
    ingest(client, tenant, caller_name="Jane Doe",
           transfer_attempts=[attempt("billing", person="John Smith"), attempt("billing", person="Maria Lopez"),
                              attempt("billing", person="John Smith")])
    notes = [m for m in outbox if m["subject"].startswith("Call notes")]
    assert sorted(m["subject"] for m in notes) == ["Call notes: Jane Doe for John Smith",
                                                   "Call notes: Jane Doe for Maria Lopez"]
    assert all(m["to"] == BILLING for m in notes)


def test_a_person_without_a_department_sends_no_notes(client, tenant, options, outbox, monkeypatch):
    started = []
    monkeypatch.setattr("backend.routers.internal.send_department_notes_job", lambda *a, **k: started.append((a, k)))
    resp = ingest(client, tenant, transfer_attempts=[attempt(None, person="Sam")])
    assert resp.status_code == 201, resp.json()
    assert started == []
    assert [m for m in outbox if m["subject"].startswith("Call notes")] == []
