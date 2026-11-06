"""Emailing a call to members of its organisation: members only, the parts the sender picks, encrypted only."""
from datetime import UTC, datetime

from backend.models import AuditEvent, CallLog, Disposition, MemberRole, Speaker, Tenant, Transcript
from backend.services.email_service import NO_SERVER, NO_TLS, format_call_email
from tests.conftest import make_call_log, make_member, make_tenant
from tests.test_email_service import H, _no_server_from_env, failures, outbox, save_server  # noqa: F401 (fixtures)


def share(client, call, *user_ids, **parts):
    return client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"user_ids": list(user_ids), **parts})


def test_the_recipients_are_the_calls_organisations_members_who_can_sign_in(db, tenant, admin, admin_client):
    make_member(db, tenant, "zoe@test.com", MemberRole.staff, can_read_transcripts=False)
    make_member(db, tenant, "gone@test.com", MemberRole.staff, is_active=False)
    make_member(db, tenant, "invited@test.com", MemberRole.staff, accepted=False)
    make_member(db, make_tenant(db, "Other", "other"), "outsider@other.com", MemberRole.admin)
    call = make_call_log(db, tenant)
    response = admin_client.get(f"/api/call-logs/{call.id}/recipients")
    assert response.status_code == 200
    assert [(r["email"], r["can_read_transcripts"]) for r in response.json()] == [
        ("admin@test.com", True), ("zoe@test.com", False)]


def test_a_call_goes_to_the_members_picked_one_email_each(db, tenant, super_admin, admin, admin_client, outbox):
    save_server(db, super_admin)
    ann = make_member(db, tenant, "ann@test.com", MemberRole.manager)
    call = make_call_log(db, tenant)
    response = share(admin_client, call, ann.id, admin.id)
    assert response.status_code == 200
    assert response.json() == {"sent": ["ann@test.com", "admin@test.com"], "failed": []}
    assert [m["to"] for m in outbox] == ["ann@test.com", "admin@test.com"]
    assert "Sent by Admin from Keevah" in outbox[0]["text"]
    db.expire_all()
    (event,) = db.query(AuditEvent).filter_by(action="call_logs.shared").all()
    assert (event.tenant_id, event.target_id) == (tenant.id, str(call.id))
    assert event.details == {"to": ["ann@test.com", "admin@test.com"], "parts": ["details", "summary"]}


def test_nobody_outside_the_organisation_can_be_picked(db, tenant, super_admin, admin_client, outbox):
    save_server(db, super_admin)
    outsider = make_member(db, make_tenant(db, "Other", "other"), "outsider@other.com", MemberRole.admin)
    gone = make_member(db, tenant, "gone@test.com", MemberRole.staff, is_active=False)
    call = make_call_log(db, tenant)
    for uid in (outsider.id, gone.id, super_admin.id, 999999):
        response = share(admin_client, call, uid)
        assert response.status_code == 422 and "isn't a member" in response.json()["detail"]
    # An address in the request is ignored: there is no field for one.
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H,
                                 json={"user_ids": [outsider.id], "to": "leak@evil.example"})
    assert response.status_code == 422
    assert outbox == []


def test_a_transcript_only_goes_to_members_who_may_read_one(db, tenant, super_admin, admin, admin_client, outbox):
    save_server(db, super_admin)
    zoe = make_member(db, tenant, "zoe@test.com", MemberRole.staff, can_read_transcripts=False)
    call = make_call_log(db, tenant)
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="My card number is 4111"))
    db.commit()
    response = share(admin_client, call, zoe.id, transcript=True)
    assert response.status_code == 422 and "Zoe can't read transcripts" in response.json()["detail"]
    assert outbox == []
    assert share(admin_client, call, zoe.id).status_code == 200
    assert "4111" not in outbox[-1]["text"]
    assert share(admin_client, call, admin.id, transcript=True).status_code == 200
    assert "4111" in outbox[-1]["text"]


def test_nothing_is_sent_without_encryption_or_a_server(db, tenant, super_admin, admin, admin_client, outbox):
    call = make_call_log(db, tenant)
    response = share(admin_client, call, admin.id)
    assert response.status_code == 409 and NO_SERVER in response.json()["detail"]
    save_server(db, super_admin, smtp_use_tls=False)
    response = share(admin_client, call, admin.id)
    assert response.status_code == 409 and response.json()["detail"] == NO_TLS
    save_server(db, super_admin, smtp_use_tls=False, smtp_port=465)  # TLS from the start
    assert share(admin_client, call, admin.id).status_code == 200
    assert len(outbox) == 1


def test_a_refused_send_is_explained_and_recorded(db, tenant, super_admin, admin, admin_client, monkeypatch):
    from backend.services import email_service

    save_server(db, super_admin)
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "Mailbox unavailable: 550"))
    call = make_call_log(db, tenant)
    response = share(admin_client, call, admin.id)
    assert response.status_code == 502 and "Mailbox unavailable: 550" in response.json()["detail"]
    assert len(failures(db)) == 1
    assert db.query(AuditEvent).filter_by(action="call_logs.shared").count() == 0


def test_at_least_one_part_must_be_picked(db, tenant, super_admin, admin, admin_client, outbox):
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    assert share(admin_client, call, admin.id, details=False, summary=False, transcript=False).status_code == 422
    assert share(admin_client, call).status_code == 422  # nobody picked
    assert outbox == []


def test_sharing_stays_inside_the_organisation(db, tenant, super_admin, admin_client, super_admin_client, outbox):
    save_server(db, super_admin)
    other = make_tenant(db, "Other", "other")
    them = make_member(db, other, "them@other.com", MemberRole.admin)
    foreign = make_call_log(db, other)
    assert admin_client.get(f"/api/call-logs/{foreign.id}/recipients").status_code == 404
    assert share(admin_client, foreign, them.id).status_code == 404
    assert outbox == []
    assert super_admin_client.get(f"/api/call-logs/{foreign.id}/recipients").json()[0]["email"] == "them@other.com"
    assert share(super_admin_client, foreign, them.id).status_code == 200
    assert [m["to"] for m in outbox] == ["them@other.com"]


def test_viewers_and_managers_cant_share(db, tenant, admin, viewer_client, manager_client, outbox):
    call = make_call_log(db, tenant)
    for client in (viewer_client, manager_client):
        assert client.get(f"/api/call-logs/{call.id}/recipients").status_code == 403
        assert share(client, call, admin.id).status_code == 403


# ---------------------------------------------------------------- what the email holds

def _call() -> tuple[Tenant, CallLog]:
    tenant = Tenant(name="Acme", subdomain="acme", email_include_transcript=True, time_zone="UTC")
    log = CallLog(id=7, caller_id="+15551234567", caller_name="Jane Roe", caller_company="Roe Ltd",
                  reference_number="REF-9", callback_number="+15559876543", intent_detected="billing",
                  disposition=Disposition.voicemail, duration_seconds=42, ai_summary="Wants a refund.",
                  action_items=["Call back"], voicemail_message="Please ring me", is_test=False,
                  started_at=datetime(2026, 11, 6, 9, 30, tzinfo=UTC).replace(tzinfo=None))
    log.transcripts = [Transcript(speaker=Speaker.caller, text="Hello there")]
    return tenant, log


def test_each_part_can_be_left_out():
    tenant, log = _call()
    subject, text, html = format_call_email(tenant, log, details=False, summary=True, transcript=False)
    for leaked in ("+15551234567", "Jane Roe", "Roe Ltd", "REF-9", "+15559876543", "Hello there"):
        assert leaked not in subject and leaked not in text and leaked not in html
    assert "Wants a refund." in text and "Wants a refund." in html
    assert subject == "[Acme] Call on 06 Nov 2026, 09:30 UTC - Voicemail recorded"

    subject, text, html = format_call_email(tenant, log, details=True, summary=False, transcript=False)
    for left_out in ("Wants a refund.", "Call back", "Please ring me", "billing"):
        assert left_out not in text and left_out not in html
    assert "Jane Roe" in text and "+15551234567" in subject

    _, text, html = format_call_email(tenant, log, details=False, summary=False, transcript=True)
    assert "Hello there" in text and "Hello there" in html and "Wants a refund." not in text


def test_the_summary_email_is_unchanged_by_default():
    tenant, log = _call()
    subject, text, _ = format_call_email(tenant, log)
    assert "Jane Roe" in text and "Wants a refund." in text and "Hello there" in text  # the organisation's setting
    assert "Sent automatically by Keevah" not in text and "Sent by" not in text
