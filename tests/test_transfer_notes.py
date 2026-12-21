"""Transfer attempts on the call record, and the notes emailed after a transfer (#74): to the person the caller asked
for, or to the department's people set to get them, at their own staff-directory address."""
import uuid

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, CallLog
from backend.services import email_service
from backend.services.email_service import send_transfer_notes_job
from tests.conftest import make_call_log, make_member
from tests.test_internal_router import _ingest_payload

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
JOHN = "john@acme.example.com"
MARIA = "maria@acme.example.com"
SAM = "sam@acme.example.com"
OLD = "billing-team@acme.example.com"  # a department's address from before #74 that matches nobody


def attempt(department="billing", outcome="accepted", notes_due=True, style="warm", person=None, notes_yes=None):
    out = {"department": department, "person": person, "style": style, "outcome": outcome, "notes_due": notes_due}
    if notes_yes is not None:
        out["notes_yes"] = notes_yes
    return out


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
def staff(db, tenant):
    """Owner signs in at acme.example.com, so the default share setting allows those addresses."""
    make_member(db, tenant, "owner@acme.example.com", "owner")
    tenant.staff_directory = [
        {"name": "John Smith", "extension": "201", "department": "billing", "email": JOHN, "send_notes": "always"},
        {"name": "Maria Lopez", "extension": "202", "department": "billing", "email": MARIA, "send_notes": "ask"},
        {"name": "Sam Lee", "extension": "203", "department": "support", "email": SAM, "send_notes": "never"},
        {"name": "Dana Fox", "extension": "204", "department": None, "email": "dana@acme.example.com",
         "send_notes": "always"},
    ]
    db.commit()


def notes(outbox):
    return sorted((m["to"], m["subject"]) for m in outbox if "Call notes" in m["subject"])


def ingest(client, tenant, **overrides):
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}",
                       json=_ingest_payload(call_uuid=str(uuid.uuid4()), **overrides), headers=SECRET)


def failures(db):
    db.expire_all()
    return [e.details for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_failed"))]


def not_sent(db):
    db.expire_all()
    return [e.details for e in db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_not_sent"))]


def test_attempts_ingested_and_returned(client, db, tenant):
    attempts = [attempt("billing", "declined", notes_due=False), attempt("support", "put_through", style="cold",
                                                                          notes_due=False)]
    resp = ingest(client, tenant, transfer_attempts=attempts)
    assert resp.status_code == 201, resp.json()
    assert resp.json()["transfer_attempts"] == attempts
    assert db.get(CallLog, resp.json()["id"]).transfer_attempts == attempts


def test_the_colleagues_answer_is_kept_on_the_attempt(client, db, tenant):
    resp = ingest(client, tenant, transfer_attempts=[attempt(notes_yes=True)])
    assert resp.status_code == 201, resp.json()
    assert resp.json()["transfer_attempts"][0]["notes_yes"] is True


def test_old_payload_without_attempts_still_ingests(client, tenant, outbox):
    resp = ingest(client, tenant)
    assert resp.status_code == 201
    assert resp.json()["transfer_attempts"] == []
    assert outbox == []


def test_attempts_are_limited_and_checked(client, tenant):
    assert ingest(client, tenant, transfer_attempts=[attempt()] * 11).status_code == 422
    assert ingest(client, tenant, transfer_attempts=[attempt(outcome="sold")]).status_code == 422


def test_notes_for_a_named_person_go_to_that_person_only(client, tenant, staff, outbox):
    """The bug in #74: they went to the department's address."""
    tenant.notification_email = "owner@acme.example.com"
    resp = ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt(person="John Smith")])
    assert resp.status_code == 201
    assert notes(outbox) == [(JOHN, "Call notes: Jane Doe for John Smith")]
    (mail,) = [m for m in outbox if "Call notes" in m["subject"]]
    assert "Wanted opening hours." in mail["text"]


def test_a_person_with_no_department_gets_notes(client, tenant, staff, outbox):
    ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt(None, person="Dana Fox")])
    assert notes(outbox) == [("dana@acme.example.com", "Call notes: Jane Doe for Dana Fox")]


def test_a_person_set_to_never_gets_nothing_even_if_their_department_has_people_on_always(client, tenant, staff,
                                                                                         outbox):
    ingest(client, tenant, transfer_attempts=[attempt("support", person="Sam Lee")])
    ingest(client, tenant, transfer_attempts=[attempt("billing", person="Maria Lopez", notes_yes=False)])
    assert notes(outbox) == []


def test_ask_sends_to_the_person_only_on_their_yes(client, tenant, staff, outbox):
    ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt(person="Maria Lopez", notes_yes=True)])
    assert notes(outbox) == [(MARIA, "Call notes: Jane Doe for Maria Lopez")]


def test_a_department_transfer_goes_to_its_people_on_always(client, tenant, staff, outbox):
    ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt("billing", notes_yes=False)])
    assert notes(outbox) == [(JOHN, "Call notes: Jane Doe for billing")]


def test_a_yes_from_whoever_answered_also_sends_to_the_people_on_ask(client, tenant, staff, outbox):
    ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=[attempt("billing", notes_yes=True)])
    assert notes(outbox) == [(JOHN, "Call notes: Jane Doe for billing"), (MARIA, "Call notes: Jane Doe for billing")]


def test_nobody_gets_the_same_notes_twice(client, tenant, staff, outbox):
    attempts = [attempt("billing", "declined", notes_yes=False), attempt(person="John Smith"),
                attempt("billing", notes_yes=True), attempt(person="John Smith")]
    ingest(client, tenant, caller_name="Jane Doe", transfer_attempts=attempts)
    assert notes(outbox) == [(JOHN, "Call notes: Jane Doe for billing"), (MARIA, "Call notes: Jane Doe for billing")]


def test_a_replayed_call_sends_no_second_notes_email(client, tenant, staff, outbox):
    payload = _ingest_payload(call_uuid=str(uuid.uuid4()), transfer_attempts=[attempt(person="John Smith")])
    url = f"/internal/calls/ingest?tenant_id={tenant.id}"
    client.post(url, json=payload, headers=SECRET)
    client.post(url, json=payload, headers=SECRET)
    assert len(notes(outbox)) == 1


def test_nothing_sent_when_no_notes_are_due(client, tenant, staff, outbox):
    ingest(client, tenant, transfer_attempts=[attempt("billing", "declined", notes_due=False)])
    assert outbox == []


def test_the_subject_says_the_department_with_spaces(db, engine, tenant, outbox):
    make_member(db, tenant, "owner@acme.example.com", "owner")
    tenant.department_extensions = {"customer_service": "1001"}
    tenant.staff_directory = [{"name": "Ana", "extension": "1", "department": "customer_service",
                               "email": "ana@acme.example.com", "send_notes": "always"}]
    db.commit()
    call = make_call_log(db, tenant, caller_name="Jane Doe")
    send_transfer_notes_job(tenant.id, call.id, [("customer_service", None, False)], db_engine=engine)
    assert notes(outbox) == [("ana@acme.example.com", "Call notes: Jane Doe for customer service")]


def test_settings_are_read_when_the_notes_go(db, engine, tenant, staff, outbox):
    """Switched to Never since the call: nothing, and no failure (the organisation's choice)."""
    call = make_call_log(db, tenant)
    tenant.staff_directory = [{**p, "send_notes": "never"} for p in tenant.staff_directory]
    db.commit()
    send_transfer_notes_job(tenant.id, call.id, [(None, "John Smith", False), ("billing", None, True)],
                            db_engine=engine)
    assert outbox == [] and failures(db) == []


def test_a_person_without_an_address_is_audited(db, engine, tenant, staff, outbox, caplog):
    call = make_call_log(db, tenant)
    tenant.staff_directory = [{**p, "email": None} if p["name"] == "John Smith" else p
                              for p in tenant.staff_directory]
    db.commit()
    send_transfer_notes_job(tenant.id, call.id, [("billing", "John Smith", False)], db_engine=engine)
    assert outbox == []
    assert not_sent(db) == [{"kind": "transfer_notes", "parts": ["details", "summary"], "result": "not_sent",
                             "intended": {"type": "staff", "name": "John Smith"},
                             "reason": "Notes not sent: the person has no email address in the staff directory",
                             "department": "billing", "person": "John Smith"}]


def test_a_removed_department_is_audited(db, engine, tenant, staff, outbox):
    call = make_call_log(db, tenant)
    send_transfer_notes_job(tenant.id, call.id, [("gone", None, True)], db_engine=engine)
    assert outbox == []
    assert not_sent(db) == [{"kind": "transfer_notes", "parts": ["details", "summary"], "result": "not_sent",
                             "intended": {"type": "department", "name": "gone"},
                             "reason": "Notes not sent: the department no longer exists", "department": "gone"}]


def test_who_calls_can_be_emailed_to_is_respected(db, engine, tenant, staff, outbox):
    """A person the share setting doesn't allow gets nothing, and the audit log says who; the others still get theirs."""
    call = make_call_log(db, tenant, caller_name="Jane Doe")
    tenant.staff_directory = [{**p, "email": "john@gmail.com"} if p["name"] == "John Smith" else p
                              for p in tenant.staff_directory]
    db.commit()
    send_transfer_notes_job(tenant.id, call.id, [("billing", None, True)], db_engine=engine)
    assert notes(outbox) == [(MARIA, "Call notes: Jane Doe for billing")]
    (failure,) = not_sent(db)
    assert failure["person"] == "John Smith" and "who calls can be emailed to" in failure["reason"]
    assert failure["intended"] == {"type": "department", "name": "billing"} and "to" not in failure
    tenant.staff_share_mode = "off"
    db.commit()
    outbox.clear()
    send_transfer_notes_job(tenant.id, call.id, [("billing", None, True)], db_engine=engine)
    assert outbox == []


def test_a_member_on_the_staff_directory_still_gets_their_notes(db, engine, tenant, staff, outbox):
    make_member(db, tenant, JOHN, "staff")
    call = make_call_log(db, tenant, caller_name="Jane Doe")
    send_transfer_notes_job(tenant.id, call.id, [(None, "John Smith", False)], db_engine=engine)
    assert notes(outbox) == [(JOHN, "Call notes: Jane Doe for John Smith")]


def test_an_unsorted_department_address_keeps_getting_notes(db, engine, tenant, staff, outbox):
    """No notes are lost during the update: a department address from before #74 that matches nobody still gets the
    department's calls, and a named person's in it whose own Send notes is Never."""
    tenant.department_options = {"support": {"transfer": "warm", "notes_email": OLD, "send_notes": "always"}}
    db.commit()
    call = make_call_log(db, tenant, caller_name="Jane Doe")
    send_transfer_notes_job(tenant.id, call.id, [("support", None, False), ("support", "Sam Lee", False)],
                            db_engine=engine)
    assert notes(outbox) == [(OLD, "Call notes: Jane Doe for support")]  # once, not twice


def test_an_unsorted_ask_address_needs_the_yes(db, engine, tenant, staff, outbox):
    tenant.department_options = {"support": {"transfer": "warm", "notes_email": OLD, "send_notes": "ask"}}
    db.commit()
    call = make_call_log(db, tenant)
    send_transfer_notes_job(tenant.id, call.id, [("support", None, False)], db_engine=engine)
    assert outbox == []
    send_transfer_notes_job(tenant.id, call.id, [("support", None, True)], db_engine=engine)
    assert [m["to"] for m in outbox] == [OLD]


def test_notes_from_a_setup_test_call_say_so_in_the_subject(db, engine, tenant, staff, outbox):
    call = make_call_log(db, tenant, caller_name="Jane Doe", is_test=True)
    send_transfer_notes_job(tenant.id, call.id, [(None, "John Smith", False)], db_engine=engine)
    assert notes(outbox) == [(JOHN, "[Test call] Call notes: Jane Doe for John Smith")]


@pytest.mark.parametrize("include", [False, True])
def test_notes_respect_transcript_setting(db, engine, tenant, staff, outbox, include):
    from backend.models import Speaker, Transcript

    tenant.email_include_transcript = include
    call = make_call_log(db, tenant)
    call.transcripts = [Transcript(speaker=Speaker.caller, text="My boiler has exploded", timestamp_ms=0)]
    db.commit()
    send_transfer_notes_job(tenant.id, call.id, [(None, "John Smith", False)], db_engine=engine)
    (mail,) = outbox
    assert ("My boiler has exploded" in mail["text"]) is include


def test_notes_failure_audited_without_the_address_in_the_logs(db, engine, tenant, staff, monkeypatch, caplog):
    refused = f"SMTP error: {{'{JOHN}': (550, b'refused')}}"
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, refused))
    call = make_call_log(db, tenant)
    send_transfer_notes_job(tenant.id, call.id, [("billing", "John Smith", False)], db_engine=engine)
    (event,) = failures(db)
    assert event["to"] == JOHN and "refused" in event["reason"]
    (record,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert str(call.id) in record.getMessage()
    assert JOHN not in caplog.text


def test_notes_with_no_email_server_audited(db, engine, tenant, staff, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)
    call = make_call_log(db, tenant)
    send_transfer_notes_job(tenant.id, call.id, [(None, "John Smith", False)], db_engine=engine)
    (event,) = failures(db)
    assert event["reason"] == email_service.NO_SERVER


def test_a_dial_out_never_sends_notes(client, tenant, staff, outbox, monkeypatch):
    started = []
    monkeypatch.setattr("backend.routers.internal.send_transfer_notes_job", lambda *a, **k: started.append(a))
    resp = ingest(client, tenant, transfer_attempts=[
        {"department": None, "person": "John Smith", "style": "cold", "outcome": "put_through", "notes_due": True,
         "dialled": "+971501234567"}])
    assert resp.status_code == 201, resp.json()
    assert started == []
