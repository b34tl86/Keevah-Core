"""Call-summary emails: one platform email server, each organisation's own recipient, and failures nobody can miss."""
import asyncio
from datetime import UTC, datetime
from email.message import EmailMessage

import pytest

from backend.config import settings
from backend.models import AuditEvent, CallLog, Disposition, Speaker, Tenant, Transcript
from backend.services import email_service
from backend.services.email_service import (
    NO_SERVER,
    Attachment,
    SmtpConfig,
    clean_subject,
    deliver_call_summary,
    format_call_email,
    resolve_smtp_config,
    send_call_summary_job,
    send_email_sync,
    should_send_email_for_call,
)
from backend.services.email_settings import (
    SystemEmailSettingsUpdate,
    save_email_settings,
)
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
SERVER = {"smtp_host": "smtp.example.com", "smtp_port": 587, "smtp_username": "mailer",
          "smtp_password": "s3cret-pass", "smtp_from_email": "calls@example.com", "smtp_use_tls": True}
RECIPIENT = "front-desk@acme.example.com"


@pytest.fixture(autouse=True)
def _no_server_from_env(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)  # never reach a real server named in .env


@pytest.fixture
def outbox(monkeypatch):
    """Emails that would have been sent."""
    sent = []

    def fake_send(config, to, subject, text, html, timeout=12):
        sent.append({"host": config.host, "from": config.from_email, "to": to, "subject": subject, "text": text})
        return True, "Email sent successfully"

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    return sent


def save_server(db, actor, **overrides):
    save_email_settings(db, SystemEmailSettingsUpdate(**{**SERVER, **overrides}), actor)
    db.commit()


def failures(db) -> list[AuditEvent]:
    db.expire_all()
    return db.query(AuditEvent).filter_by(action="call_logs.email_failed").all()


# ---------------------------------------------------------------- the server

def test_the_server_is_the_one_saved_on_the_system_page_else_env(db, super_admin, tenant, monkeypatch):
    assert resolve_smtp_config(db) is None
    monkeypatch.setattr(settings, "smtp_host", "smtp.from-env.test")
    assert resolve_smtp_config(db).host == "smtp.from-env.test"
    save_server(db, super_admin)
    config = resolve_smtp_config(db, tenant)
    assert (config.host, config.from_email, config.password) == ("smtp.example.com", "calls@example.com", "s3cret-pass")


def test_without_a_from_address_an_organisations_email_comes_from_its_own_no_reply(db, super_admin, tenant):
    save_server(db, super_admin, smtp_from_email=None)
    assert resolve_smtp_config(db, tenant).from_email == "no-reply@test.keevah.ai"
    assert resolve_smtp_config(db).from_email == "no-reply@keevah.ai"


# ---------------------------------------------------------------- sending summaries

def test_a_summary_goes_to_the_organisations_own_recipient(db, engine, tenant, super_admin, outbox):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    send_call_summary_job(tenant.id, call.id, db_engine=engine)
    assert [(m["to"], m["host"]) for m in outbox] == [(RECIPIENT, "smtp.example.com")]
    assert failures(db) == []


def test_without_a_recipient_nothing_is_sent_and_nothing_is_reported(db, engine, tenant, super_admin, outbox):
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    send_call_summary_job(tenant.id, call.id, db_engine=engine)
    assert outbox == [] and failures(db) == []


def test_no_server_is_recorded_in_the_organisations_audit_log(db, engine, tenant, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    db.commit()
    call = make_call_log(db, tenant)
    send_call_summary_job(tenant.id, call.id, db_engine=engine)

    (event,) = failures(db)
    assert (event.tenant_id, event.outcome, event.target_id) == (tenant.id, "failure", str(call.id))
    assert event.details == {"kind": "summary", "to": RECIPIENT, "intended": {"type": "org"},
                             "parts": ["details", "summary"] + (["transcript"] if tenant.email_include_transcript else []),
                             "result": "failed", "reason": NO_SERVER}
    items = admin_client.get("/api/audit-events?category=call_logs").json()["items"]
    assert [i["action"] for i in items] == ["call_logs.email_failed"]  # the organisation's admins can see it


def test_a_failed_send_is_recorded_and_flagged_on_the_system_page(db, engine, tenant, super_admin,
                                                                  super_admin_client, monkeypatch):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "Authentication failed: 535"))
    call = make_call_log(db, tenant)
    send_call_summary_job(tenant.id, call.id, db_engine=engine)

    (event,) = failures(db)
    assert event.details["reason"] == "Authentication failed: 535"
    check = _email_check(super_admin_client)
    assert check["status"] == "warning" and check["detail"].startswith("1 email couldn't be sent")


def _email_check(client) -> dict:
    return next(c for c in client.get("/api/system/status").json()["checks"] if c["name"] == "email")


def test_the_system_page_warns_when_recipients_are_waiting_for_a_server(db, tenant, super_admin_client):
    unused = _email_check(super_admin_client)
    assert (unused["status"], unused["detail"]) == ("not_configured", "Not in use: no organisation has a summary recipient")
    tenant.notification_email = RECIPIENT
    db.commit()
    check = _email_check(super_admin_client)
    assert check["status"] == "warning" and "no email server is set up" in check["detail"]


# ---------------------------------------------------------------- the email itself

def _call(**overrides) -> CallLog:
    log = CallLog(**{
        "caller_id": "+15551234567", "caller_name": "Bruce Wayne", "caller_company": "Wayne Enterprises",
        "reference_number": "REF-999", "intent_detected": "billing_inquiry", "disposition": Disposition.completed,
        "duration_seconds": 120, "started_at": datetime(2026, 10, 23, 14, 30), "ai_summary": "Asked about an invoice.",
        "action_items": ["Send receipt to Bruce"], "voicemail_message": None, "callback_number": "+15559876543",
        **overrides})
    log.transcripts = [Transcript(speaker=Speaker.ai, text="Hello, thank you for calling Wayne Corp."),
                       Transcript(speaker=Speaker.caller, text="Hi, I am checking on my invoice.")]
    return log


def test_the_email_has_the_call_details():
    subject, plain, html_body = format_call_email(Tenant(name="Wayne Corp", subdomain="wayne"), _call())
    assert "[Wayne Corp]" in subject and "+15551234567" in subject
    for text in ("Bruce Wayne", "REF-999", "Send receipt to Bruce"):
        assert text in plain
    assert "Wayne Enterprises" in html_body


TRANSCRIPT_LINES = ("Hello, thank you for calling Wayne Corp.", "Hi, I am checking on my invoice.")


def test_summary_omits_transcript_by_default():
    _, plain, html_body = format_call_email(Tenant(name="Wayne Corp", subdomain="wayne"), _call())
    for line in TRANSCRIPT_LINES:
        assert line not in plain and line not in html_body
    assert "TRANSCRIPT" not in plain and "Transcript" not in html_body


def test_summary_includes_transcript_when_enabled():
    tenant = Tenant(name="Wayne Corp", subdomain="wayne", email_include_transcript=True)
    _, plain, html_body = format_call_email(tenant, _call())
    for line in TRANSCRIPT_LINES:
        assert line in plain and line in html_body


def test_summary_links_to_call_when_public_url_set(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.ae")
    log = _call()
    log.id = 42
    _, plain, html_body = format_call_email(Tenant(name="Wayne Corp", subdomain="wayne"), log)
    for body in (plain, html_body):
        assert "https://app.keevah.ae/call-logs/42" in body and "View in Keevah" in body
    monkeypatch.setattr(settings, "public_base_url", "")
    _, plain, html_body = format_call_email(Tenant(name="Wayne Corp", subdomain="wayne"), log)
    assert "View in Keevah" not in plain and "View in Keevah" not in html_body


def test_existing_tenant_defaults_to_false_after_migration(tmp_path):
    from sqlalchemy import create_engine, text

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("INSERT INTO tenants (id, name) VALUES (1, 'Old Co')"))
    run_migrations(eng)
    with eng.connect() as conn:
        assert conn.execute(text("SELECT email_include_transcript FROM tenants")).scalar() == 0


def test_transcript_setting_change_audited(admin_client, tenant, db):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["email_include_transcript"] is False
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"email_include_transcript": True}, headers=H)
    assert resp.status_code == 200 and resp.json()["email_include_transcript"] is True
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="tenant.email_transcript_changed").all()
    assert event.details == {"include": True} and event.tenant_id == tenant.id
    admin_client.put(f"/api/tenants/{tenant.id}", json={"email_include_transcript": True}, headers=H)
    db.expire_all()
    assert db.query(AuditEvent).filter_by(action="tenant.email_transcript_changed").count() == 1


def test_the_email_shows_the_time_in_the_organisations_time_zone():
    tenant = Tenant(name="Wayne Corp", subdomain="wayne", time_zone="Europe/London")
    _, plain, html_body = format_call_email(tenant, _call())  # 14:30 UTC is 15:30 in London (summer time)
    assert "Started: 23 Oct 2026, 15:30 BST" in plain and "23 Oct 2026, 15:30 BST" in html_body
    _, plain, _ = format_call_email(tenant, _call(started_at=datetime(2026, 10, 23, 14, 30, tzinfo=UTC)))
    assert "15:30 BST" in plain


def test_action_required_skips_plain_completed_calls():
    plain = CallLog(disposition=Disposition.completed, voicemail_message=None, action_items=[])
    voicemail = CallLog(disposition=Disposition.voicemail, voicemail_message="Call back", action_items=[])
    actions = CallLog(disposition=Disposition.completed, voicemail_message=None, action_items=["Follow up"])
    assert should_send_email_for_call("all", plain) is True
    assert should_send_email_for_call("action_required", plain) is False
    assert should_send_email_for_call("action_required", voicemail) is True
    assert should_send_email_for_call("action_required", actions) is True


# ---------------------------------------------------------------- System page: the server

def test_super_admins_set_the_server_and_the_password_never_comes_back(super_admin_client, db):
    resp = super_admin_client.put("/api/system/email-settings", json=SERVER, headers=H)
    assert resp.status_code == 200
    body = resp.json()
    assert body["smtp_host"] == "smtp.example.com" and body["has_smtp_password"] is True
    assert "smtp_password" not in body and "notification_email" not in body
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="settings.email_settings_updated").all()
    assert "s3cret-pass" not in str(event.details)

    keep = super_admin_client.put("/api/system/email-settings", json={**SERVER, "smtp_password": None}, headers=H)
    assert keep.json()["has_smtp_password"] is True  # no password sent: keep the saved one
    removed = super_admin_client.put("/api/system/email-settings", json={**SERVER, "smtp_password": ""}, headers=H)
    assert removed.json()["has_smtp_password"] is False


@pytest.mark.parametrize("body", [
    {**SERVER, "notification_email": "everyone@platform.test"},  # no shared recipient for all organisations
    {**SERVER, "smtp_host": "smtp example com"},
    {**SERVER, "smtp_port": 70000},
    {**SERVER, "smtp_from_email": "not-an-email"},
])
def test_bad_server_settings_are_refused(super_admin_client, body):
    assert super_admin_client.put("/api/system/email-settings", json=body, headers=H).status_code == 422


def test_only_super_admins_manage_the_server(admin_client):
    assert admin_client.get("/api/system/email-settings").status_code == 403
    assert admin_client.put("/api/system/email-settings", json=SERVER, headers=H).status_code == 403
    assert admin_client.post("/api/system/test-smtp", headers=H).status_code == 403


def test_the_system_test_email_goes_to_the_super_admin_who_asked(super_admin_client, super_admin, db, outbox):
    no_server = super_admin_client.post("/api/system/test-smtp", headers=H).json()
    assert no_server == {"ok": False, "detail": NO_SERVER}
    super_admin_client.put("/api/system/email-settings", json=SERVER, headers=H)
    resp = super_admin_client.post("/api/system/test-smtp", headers=H).json()
    assert resp == {"ok": True, "detail": f"Test email sent to {super_admin.email}"}
    assert [m["to"] for m in outbox] == [super_admin.email]
    db.expire_all()
    assert db.query(AuditEvent).filter_by(action="settings.smtp_tested").count() == 2


# ---------------------------------------------------------------- Reception settings: the recipient

def test_admins_choose_their_organisations_recipient_and_when_to_email(admin_client, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}",
                            json={"notification_email": RECIPIENT, "email_trigger": "action_required"}, headers=H)
    assert resp.status_code == 200
    assert (resp.json()["notification_email"], resp.json()["email_trigger"]) == (RECIPIENT, "action_required")
    cleared = admin_client.put(f"/api/tenants/{tenant.id}", json={"notification_email": ""}, headers=H)
    assert cleared.json()["notification_email"] is None


@pytest.mark.parametrize("field", ["smtp_host", "smtp_port", "smtp_username", "smtp_password", "smtp_from_email"])
def test_organisations_no_longer_set_their_own_server(admin_client, tenant, field):
    value = 587 if field == "smtp_port" else "smtp.example.com"
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={field: value}, headers=H).status_code == 422


def test_the_organisation_test_email_goes_to_its_saved_recipient(admin_client, super_admin, tenant, db, outbox):
    save_server(db, super_admin)
    no_recipient = admin_client.post(f"/api/tenants/{tenant.id}/test-smtp", headers=H).json()
    assert no_recipient["ok"] is False and "Add a recipient" in no_recipient["detail"]
    tenant.notification_email = RECIPIENT
    db.commit()
    resp = admin_client.post(f"/api/tenants/{tenant.id}/test-smtp", headers=H).json()
    assert resp == {"ok": True, "detail": f"Test email sent to {RECIPIENT}"}
    assert outbox[0]["to"] == RECIPIENT and "[Test Corp]" in outbox[0]["subject"]


def test_the_organisation_test_email_explains_a_missing_server(tenant, db):
    tenant.notification_email = RECIPIENT
    assert asyncio.run(email_service.test_smtp_connection(tenant, db)) == (False, NO_SERVER)


# ---------------------------------------------------------------- resending a summary from the call's page

H = {"X-CSRF-Token": "test-csrf-token"}


def test_a_summary_can_be_sent_again_whatever_the_trigger(db, tenant, super_admin, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    tenant.email_trigger = "action_required"  # a plain completed call wasn't emailed after it ended
    save_server(db, super_admin)
    call = make_call_log(db, tenant, disposition=Disposition.completed, action_items=[])
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 200 and response.json() == {"to": RECIPIENT}
    assert [m["to"] for m in outbox] == [RECIPIENT]
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.email_resent").all()
    assert (event.tenant_id, event.target_id, event.details) == (tenant.id, str(call.id), {"to": RECIPIENT})


def test_resending_says_why_it_couldnt(db, tenant, super_admin, admin_client, outbox, monkeypatch):
    call = make_call_log(db, tenant)
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 409 and "no address for call summaries" in response.json()["detail"]

    tenant.notification_email = RECIPIENT
    db.commit()
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 409 and NO_SERVER in response.json()["detail"]

    save_server(db, super_admin)
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "Authentication failed: 535"))
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 502 and "Authentication failed: 535" in response.json()["detail"]
    assert len(failures(db)) == 2  # no server, then the refused sign-in; no recipient isn't a failure to report
    assert db.query(AuditEvent).filter_by(action="call_logs.email_resent").count() == 0


def _notes_meeting(db, tenant, notes=True):
    meeting = {"asked_by": "Sam Lee", "via": "dashboard", "notes": notes, "email": None, "people": []}
    return make_call_log(db, tenant, kind="meeting", meeting=meeting, ai_summary="Agreed the new invoice date.",
                         action_items=["Send the invoice"])


def test_the_manual_summary_of_a_meeting_with_notes_needs_tls(db, tenant, super_admin, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    tenant.email_include_transcript = True
    save_server(db, super_admin, smtp_use_tls=False)
    call = _notes_meeting(db, tenant)
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 409 and response.json()["detail"] == email_service.NO_TLS
    assert outbox == []
    assert db.query(AuditEvent).filter_by(action="call_logs.email_resent").count() == 0

    save_server(db, super_admin, smtp_use_tls=True)
    response = admin_client.post(f"/api/call-logs/{call.id}/email", headers=H)
    assert response.status_code == 200
    assert [m["to"] for m in outbox] == [RECIPIENT] and "Agreed the new invoice date." in outbox[0]["text"]


def test_the_manual_summary_without_notes_or_of_a_call_still_goes_over_plain_smtp(
        db, tenant, super_admin, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin, smtp_use_tls=False)
    for call in (_notes_meeting(db, tenant, notes=False), make_call_log(db, tenant)):
        assert admin_client.post(f"/api/call-logs/{call.id}/email", headers=H).status_code == 200
    assert len(outbox) == 2


def test_resending_stays_inside_the_organisation(db, tenant, super_admin, admin_client, super_admin_client, outbox):
    other = make_tenant(db, "Other", "other")
    other.notification_email = "other@example.com"
    save_server(db, super_admin)
    foreign = make_call_log(db, other)
    assert admin_client.post(f"/api/call-logs/{foreign.id}/email", headers=H).status_code == 404
    assert admin_client.post("/api/call-logs/999999/email", headers=H).status_code == 404
    assert outbox == []
    assert super_admin_client.post(f"/api/call-logs/{foreign.id}/email", headers=H).status_code == 200
    assert [m["to"] for m in outbox] == ["other@example.com"]


def test_viewers_and_managers_cant_resend(db, tenant, viewer_client, manager_client, outbox):
    call = make_call_log(db, tenant)
    assert viewer_client.post(f"/api/call-logs/{call.id}/email", headers=H).status_code == 403
    assert manager_client.post(f"/api/call-logs/{call.id}/email", headers=H).status_code == 403


# ---------------------------------------------------------------- building the message

CONFIG = SmtpConfig(host="smtp.test", port=587, username=None, password=None,
                    from_email="no-reply@keevah.test", use_tls=True)


@pytest.fixture
def smtp(monkeypatch) -> list[EmailMessage]:
    """Messages handed to the email server; nothing leaves the test."""
    sent: list[EmailMessage] = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None): pass
        def __enter__(self): return self
        def __exit__(self, *exc): return False
        def starttls(self, context=None): pass
        def login(self, username, password): pass
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
    return sent


def test_clean_subject_strips_control_characters():
    assert clean_subject("Report\r\nBcc: evil@x.test") == "Report Bcc: evil@x.test"
    assert clean_subject("a\x00b\u202ec d") == "abc d"
    assert clean_subject("  Weekly\t calls  \u2013 Nov ") == "Weekly calls \u2013 Nov"
    assert clean_subject("تقرير المبيعات") == "تقرير المبيعات"


def test_send_email_bad_subject_returns_false(smtp, monkeypatch):
    monkeypatch.setattr(email_service, "clean_subject", lambda s: s)  # as if a bad subject got past the cleaning
    ok, why = email_service._sync_send_email(CONFIG, "ann@x.test", "Hi\r\nBcc: evil@x.test", "t", "<p>t</p>")
    assert ok is False and why and smtp == []
    ok, _ = email_service._sync_send_email(CONFIG, "ann@x.test\r\nBcc: evil@x.test", "Hi", "t", "<p>t</p>")
    assert ok is False and smtp == []


def test_send_email_attaches_files(smtp, tmp_path):
    path = tmp_path / "r.csv"
    path.write_bytes(b"a,b\r\n1,2\r\n")
    ok, _ = send_email_sync(CONFIG, "ann@x.test", "Calls", "text", "<p>html</p>",
                            attachments=[Attachment("call-detail-20261126-080000.csv", "text/csv", path)])
    (msg,) = smtp
    assert ok and msg.get_body(("plain",)).get_content().strip() == "text"
    (part,) = msg.iter_attachments()
    assert (part.get_filename(), part.get_content_type(), part.get_payload(decode=True)) == \
        ("call-detail-20261126-080000.csv", "text/csv", b"a,b\r\n1,2\r\n")
    ok, _ = send_email_sync(CONFIG, "ann@x.test", "Calls", "t", "<p>t</p>",
                            attachments=[Attachment("call-detail-20261126-080001.csv", "text/csv",
                                                    tmp_path / "gone.csv")])
    assert ok is False and len(smtp) == 1  # a missing file fails the send, nothing half-sent


def test_send_email_refuses_a_bad_attachment_name_or_type(smtp, tmp_path):
    path = tmp_path / "r.csv"
    path.write_bytes(b"a\r\n")
    for attachment in (Attachment("a\r\nBcc: x.csv", "text/csv", path),
                       Attachment("call-detail-20261126-080000.csv\n", "text/csv", path),
                       Attachment("call-detail-20261126-080000.csv", "text/html", path)):
        ok, why = send_email_sync(CONFIG, "ann@x.test", "Calls", "t", "<p>t</p>", attachments=[attachment])
        assert ok is False and why
    assert smtp == []


def test_a_call_summary_for_a_caller_named_with_a_line_break_is_sent(db, tenant, smtp, monkeypatch):
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: CONFIG)
    tenant.notification_email = "desk@acme.test"
    db.commit()
    call = make_call_log(db, tenant, caller_name="Ann\r\nBcc: evil@x.test")
    assert deliver_call_summary(db, tenant, call) == (True, "")
    (msg,) = smtp
    assert "\n" not in msg["Subject"] and "Ann Bcc: evil@x.test" in msg["Subject"] and msg["Bcc"] is None


@pytest.mark.parametrize("port,tls,encrypted", [(587, True, True), (587, False, False), (465, False, True), (25, False, False)])
def test_the_server_settings_say_whether_mail_is_encrypted(super_admin_client, port, tls, encrypted):
    body = {**SERVER, "smtp_port": port, "smtp_use_tls": tls}
    put = super_admin_client.put("/api/system/email-settings", json=body, headers=H)
    assert put.json()["encrypted"] is encrypted
    assert super_admin_client.get("/api/system/email-settings").json()["encrypted"] is encrypted
    # read-only: it can't be set
    assert super_admin_client.put("/api/system/email-settings", json={**body, "encrypted": True}, headers=H).status_code == 422
