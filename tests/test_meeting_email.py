"""Meetings (#57): the notes are emailed to the one person who asked, and nobody else."""
import uuid
from datetime import datetime

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, CallLog
from backend.services import email_service
from backend.services.email_service import send_meeting_notes_job
from tests.conftest import make_call_log, make_member, make_tenant, make_user

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
ASKER = "sam@test.com"


@pytest.fixture(autouse=True)
def _server(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.example.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_use_tls", True)
    monkeypatch.setattr(settings, "smtp_from_email", "calls@example.com")
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.ae")


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(config, to, subject, text, html, timeout=12, **kw):
        sent.append({"to": to, "subject": subject, "text": text, "html": html})
        return True, "Email sent successfully"

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    return sent


def person(label, joined="2026-12-08T10:00:00", left="2026-12-08T10:09:00", kind="staff"):
    return {"label": label, "kind": kind, "outcome": "joined", "joined_at": joined, "left_at": left}


def meeting(**over):
    return {"asked_by": "Sam Lee", "asked_by_user_id": None, "via": "dashboard", "asked_by_extension": None,
            "started_at": "2026-12-08T10:00:00", "ended_at": "2026-12-08T10:09:00", "end_reason": "last_left",
            "ended_by": None, "notes": True, "notes_started_at": "2026-12-08T10:00:30", "notes_ended_reason": "meeting_ended",
            "email": None, "people": [person("Caller", kind="caller"), person("Billing", "2026-12-08T10:02:00",
                                                                             "2026-12-08T10:08:00")], **over}


def make_meeting(db, tenant, **over):
    log = make_call_log(db, tenant, kind="meeting", meeting=meeting(**over), ai_summary="Agreed the new invoice date.",
                        action_items=["Send the invoice", "Call Globex"], duration_seconds=540)
    return log


def run(db, tenant, log):
    send_meeting_notes_job(tenant.id, log.id, db.get_bind())
    db.expire_all()
    return db.get(CallLog, log.id).meeting["email"]


def audits(db, action):
    db.expire_all()
    return list(db.scalars(select(AuditEvent).where(AuditEvent.action == action)))


@pytest.fixture
def admin_member(db, tenant):
    return make_member(db, tenant, "boss@test.com", "admin")


@pytest.fixture
def sam(db, tenant, admin_member):
    return make_member(db, tenant, ASKER, "staff")


def test_the_dashboard_requester_gets_the_notes(db, tenant, sam, outbox):
    log = make_meeting(db, tenant, asked_by_user_id=sam.id)
    assert run(db, tenant, log) == "sent"
    assert len(outbox) == 1
    mail = outbox[0]
    assert mail["to"] == ASKER
    for wanted in ("Agreed the new invoice date.", "Send the invoice", "Call Globex", "Billing", "10:02", "10:08",
                   "6 min", "9 min", f"https://app.keevah.ae/call-logs/{log.id}"):
        assert wanted in mail["text"], wanted
    assert f'href="https://app.keevah.ae/call-logs/{log.id}"' in mail["html"]
    sent = audits(db, "meetings.notes_sent")
    assert len(sent) == 1 and ASKER not in str(sent[0].details) and "Agreed" not in str(sent[0].details)


def test_the_phone_requester_gets_them_at_their_directory_address(db, tenant, admin_member, outbox):
    tenant.staff_directory = [{"name": "Ana Diaz", "extension": "1023", "department": None, "email": "ana@test.com"},
                              {"name": "Ben Ray", "extension": "1024", "department": None, "email": "ben@test.com"}]
    db.commit()
    log = make_meeting(db, tenant, via="phone", asked_by_extension="1023")
    assert run(db, tenant, log) == "sent"
    assert [m["to"] for m in outbox] == ["ana@test.com"]
    assert "/call-logs/" not in outbox[0]["text"]  # no account to sign in with: no link


def test_no_address_records_no_address_and_sends_nothing(db, tenant, outbox):
    log = make_meeting(db, tenant, via="phone", asked_by_extension="9999")
    assert run(db, tenant, log) == "no_address"
    assert outbox == []
    log2 = make_meeting(db, tenant, asked_by_user_id=None)
    assert run(db, tenant, log2) == "no_address"
    assert outbox == []


def test_without_tls_nothing_is_sent_and_the_row_says_so(db, tenant, sam, outbox, monkeypatch):
    monkeypatch.setattr(settings, "smtp_use_tls", False)
    log = make_meeting(db, tenant, asked_by_user_id=sam.id)
    assert run(db, tenant, log) == "no_tls"
    assert outbox == []


def test_an_address_the_staff_gate_refuses_is_not_used(db, tenant, admin_member, outbox):
    tenant.staff_directory = [{"name": "Ana Diaz", "extension": "1023", "department": None, "email": "ana@gmail.com"}]
    db.commit()
    log = make_meeting(db, tenant, via="phone", asked_by_extension="1023")
    assert run(db, tenant, log) == "not_allowed"
    assert outbox == []


def test_nobody_else_is_copied(db, tenant, sam, outbox):
    other = make_member(db, tenant, "other@test.com", "admin")
    log = make_meeting(db, tenant, asked_by_user_id=sam.id,
                       people=[person("evil@x.com", kind="outside"), person("Billing")])
    assert run(db, tenant, log) == "sent"
    assert len(outbox) == 1 and outbox[0]["to"] == ASKER and other.email not in str(outbox)


def test_a_meeting_without_notes_sends_no_email(db, tenant, sam, outbox):
    log = make_meeting(db, tenant, asked_by_user_id=sam.id, notes=False, notes_started_at=None,
                       notes_ended_reason=None)
    assert run(db, tenant, log) is None
    assert outbox == []


def test_another_tenants_user_is_never_used(db, tenant, outbox):
    other = make_tenant(db, "Other Corp", "other")
    stranger = make_member(db, other, "stranger@other.com", "admin")
    log = make_meeting(db, tenant, asked_by_user_id=stranger.id)
    assert run(db, tenant, log) == "no_address"
    assert outbox == []


def test_another_tenants_staff_entry_is_never_used(db, tenant, admin_member, outbox):
    other = make_tenant(db, "Other Corp", "other")
    other.staff_directory = [{"name": "Ana Diaz", "extension": "1023", "department": None, "email": "ana@test.com"}]
    db.commit()
    log = make_meeting(db, tenant, via="phone", asked_by_extension="1023")
    assert run(db, tenant, log) == "no_address"
    assert outbox == []


def test_a_name_or_summary_with_line_breaks_cannot_reach_a_header(db, tenant, sam, monkeypatch):
    from email.message import EmailMessage
    built = []

    class Server:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, **k): pass
        def login(self, *a): pass
        def send_message(self, msg): built.append(msg)

    monkeypatch.setattr(email_service.smtplib, "SMTP", Server)
    tenant.name = "Test\r\nBcc: evil@x.com Corp"
    log = make_meeting(db, tenant, asked_by_user_id=sam.id, asked_by="Sam\r\nBcc: evil@x.com",
                       people=[person("Eve\r\nBcc: evil@x.com")])
    log.ai_summary = "Hello\r\nBcc: evil@x.com"
    db.commit()
    assert run(db, tenant, log) == "sent"
    msg = built[0]
    assert isinstance(msg, EmailMessage)
    assert msg["Bcc"] is None and msg["Cc"] is None and msg["Reply-To"] is None
    assert "\n" not in msg["Subject"] and "\r" not in msg["Subject"]
    assert msg["To"] == ASKER


def test_html_in_the_summary_is_neutralised(db, tenant, sam, outbox):
    log = make_meeting(db, tenant, asked_by_user_id=sam.id,
                       people=[person("<b>Eve</b>")])
    log.ai_summary = '<script>alert(1)</script><a href="http://evil">x</a>'
    log.action_items = ["<img src=x onerror=alert(1)>"]
    db.commit()
    assert run(db, tenant, log) == "sent"
    html = outbox[0]["html"]
    for raw in ("<script>", "<a href=\"http://evil\">", "<img src=x", "<b>Eve</b>"):
        assert raw not in html
    assert "&lt;script&gt;" in html


def test_a_notes_session_that_ended_early_says_so(db, tenant, sam, outbox):
    log = make_meeting(db, tenant, asked_by_user_id=sam.id, notes_ended_reason="limit")
    run(db, tenant, log)
    assert "ended early" in outbox[0]["text"]
    log2 = make_meeting(db, tenant, asked_by_user_id=sam.id, notes_ended_reason="asked")
    outbox.clear()
    run(db, tenant, log2)
    assert "ended early" not in outbox[0]["text"]


def test_smtp_failure_is_recorded(db, tenant, sam, monkeypatch):
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "SMTP error: boom"))
    log = make_meeting(db, tenant, asked_by_user_id=sam.id)
    assert run(db, tenant, log) == "failed"
    assert len(audits(db, "call_logs.email_failed")) == 1
    assert audits(db, "meetings.notes_sent") == []


def _ingest(client, tenant, **over):
    body = {"call_uuid": str(uuid.uuid4()), "caller_id": "+971501234567", "disposition": "completed",
            "started_at": "2026-12-08T10:00:00", "duration_seconds": 540, "kind": "meeting",
            "meeting": {k: v for k, v in meeting().items() if k != "email"}, **over}
    return client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=body, headers=SECRET)


def test_ingest_queues_the_email_for_a_meeting_with_notes(client, db, tenant, sam, outbox):
    body = {k: v for k, v in meeting(asked_by_user_id=sam.id).items() if k != "email"}
    assert _ingest(client, tenant, meeting=body).status_code == 201
    db.expire_all()
    assert db.scalars(select(CallLog)).one().meeting["email"] == "sent"
    assert [m["to"] for m in outbox] == [ASKER]


def test_a_failing_job_does_not_fail_the_ingest(client, db, tenant, sam, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("smtp exploded")

    monkeypatch.setattr(email_service, "resolve_smtp_config", boom)
    body = {k: v for k, v in meeting(asked_by_user_id=sam.id).items() if k != "email"}
    assert _ingest(client, tenant, meeting=body).status_code == 201
    assert db.scalars(select(CallLog)).one() is not None


def test_a_client_cannot_supply_the_recipient_through_ingest(client, tenant, outbox):
    for extra in ({"requested_by_email": "evil@x.com"}, {"email": "evil@x.com"}, {"recipient": "evil@x.com"}):
        body = {k: v for k, v in meeting().items() if k != "email"}
        r = _ingest(client, tenant, meeting={**body, **extra})
        assert r.status_code == 422, extra
    assert outbox == []


def phone(extension="1055"):
    return {"via": "phone", "asked_by_extension": extension}


def test_a_member_who_phones_gets_the_notes_at_their_account_email(db, tenant, admin_member, outbox):
    make_member(db, tenant, ASKER, "staff", extension="1055")
    log = make_meeting(db, tenant, **phone())
    assert run(db, tenant, log) == "sent"
    assert [m["to"] for m in outbox] == [ASKER]
    assert f"/call-logs/{log.id}" in outbox[0]["text"]


def test_another_tenants_member_with_the_same_extension_is_never_used(db, tenant, admin_member, outbox):
    other = make_tenant(db, "Other Corp", "other")
    make_member(db, other, "stranger@other.com", "staff", extension="1055")
    log = make_meeting(db, tenant, **phone())
    assert run(db, tenant, log) == "no_address"
    assert outbox == []


def test_two_members_with_the_same_extension_fall_through(db, tenant, admin_member, outbox):
    make_member(db, tenant, "a@test.com", "staff", extension="1055")
    make_member(db, tenant, "b@test.com", "staff", extension="1055")
    log = make_meeting(db, tenant, **phone())
    assert run(db, tenant, log) == "no_address"
    assert outbox == []


def test_two_members_fall_through_to_the_staff_list(db, tenant, admin_member, outbox):
    make_member(db, tenant, "a@test.com", "staff", extension="1055")
    make_member(db, tenant, "b@test.com", "staff", extension="1055")
    tenant.staff_directory = [{"name": "Ana", "extension": "1055", "department": None, "email": "ana@test.com"}]
    db.commit()
    assert run(db, tenant, make_meeting(db, tenant, **phone())) == "sent"
    assert [m["to"] for m in outbox] == ["ana@test.com"]


@pytest.mark.parametrize("kind", ["membership_off", "not_accepted", "user_off"])
def test_an_inactive_member_is_not_used(db, tenant, admin_member, outbox, kind):
    make_member(db, tenant, ASKER, "staff", extension="1055", is_active=kind != "membership_off",
                accepted=kind != "not_accepted")
    if kind == "user_off":
        from backend.models import User
        db.query(User).filter_by(email=ASKER).update({"is_active": False})
        db.commit()
    assert run(db, tenant, make_meeting(db, tenant, **phone())) == "no_address"
    assert outbox == []


def test_a_member_who_is_also_on_the_staff_list_gets_the_member_path(db, tenant, admin_member, outbox):
    make_member(db, tenant, ASKER, "staff", extension="1055")
    tenant.staff_directory = [{"name": "Sam", "extension": "1055", "department": None, "email": ASKER}]
    db.commit()
    assert run(db, tenant, make_meeting(db, tenant, **phone())) == "sent"
    assert [m["to"] for m in outbox] == [ASKER]


# ------------------------------------------------------------------ final review (I1, S1, S11, S12)


def test_a_meeting_with_notes_never_goes_out_in_the_organisations_call_summary(db, tenant, sam, outbox):
    tenant.notification_email = "inbox@test.com"
    tenant.email_include_transcript = True
    db.commit()
    with_notes = make_meeting(db, tenant, asked_by_user_id=sam.id)
    email_service.send_call_summary_job(tenant.id, with_notes.id, db.get_bind())
    assert outbox == []  # only to the person who asked, only over an encrypted connection
    without_notes = make_meeting(db, tenant, notes=False, notes_started_at=None, notes_ended_reason=None)
    email_service.send_call_summary_job(tenant.id, without_notes.id, db.get_bind())
    plain_call = make_call_log(db, tenant)
    email_service.send_call_summary_job(tenant.id, plain_call.id, db.get_bind())
    assert [m["to"] for m in outbox] == ["inbox@test.com", "inbox@test.com"]  # as before #57's notes


def test_ingest_of_a_meeting_with_notes_sends_only_the_notes(client, db, tenant, sam, outbox):
    tenant.notification_email = "inbox@test.com"
    tenant.email_include_transcript = True
    db.commit()
    body = {k: v for k, v in meeting(asked_by_user_id=sam.id).items() if k != "email"}
    assert _ingest(client, tenant, meeting=body).status_code == 201
    assert [m["to"] for m in outbox] == [ASKER]


def test_an_opted_out_callers_meeting_sends_no_notes_and_keeps_no_name(client, db, tenant, sam, outbox):
    from backend.models import CallerOptOut
    from backend.services import caller_data

    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, "+971501234567")))
    db.commit()
    body = {k: v for k, v in meeting(asked_by_user_id=sam.id).items() if k != "email"}
    body["people"] = [person("John Doe", kind="caller"), person("Billing")]
    assert _ingest(client, tenant, meeting=body).status_code == 201
    db.expire_all()
    row = db.scalars(select(CallLog)).one()
    assert outbox == [] and row.meeting["email"] is None
    assert "John Doe" not in str(row.meeting)
    assert [p["label"] for p in row.meeting["people"]] == ["Caller", "Billing"]


def test_a_staff_entry_without_a_name_is_not_allowed_rather_than_a_crash(db, tenant, admin_member, outbox):
    tenant.staff_directory = [{"extension": "1023", "department": None, "email": "ana@gmail.com"}]
    db.commit()
    log = make_meeting(db, tenant, via="phone", asked_by_extension="1023")
    assert run(db, tenant, log) == "not_allowed"
    assert outbox == []


def test_a_failed_meeting_email_never_logs_the_address(db, tenant, sam, monkeypatch, caplog):
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "SMTP error: boom"))
    log = make_meeting(db, tenant, asked_by_user_id=sam.id)
    assert run(db, tenant, log) == "failed"
    assert ASKER not in caplog.text
    assert "not sent" in caplog.text
