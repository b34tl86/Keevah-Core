"""One audit line per recipient for a call's summary, a resend and a share (#71)."""
import json
from unittest.mock import ANY

from backend.models import AuditEvent, MemberRole
from backend.services import email_service
from backend.services.email_service import deliver_call_summary
from tests.conftest import make_call_log, make_member
from tests.test_email_service import H, _no_server_from_env, outbox, save_server  # noqa: F401 (fixtures)

RECIPIENT = "front-desk@acme.example.com"


def _lines(db, call_id):
    db.expire_all()
    return (db.query(AuditEvent)
            .filter(AuditEvent.target_type == "call_log", AuditEvent.target_id == str(call_id),
                    AuditEvent.action.like("call_logs.email_%"))
            .order_by(AuditEvent.id).all())


def _events(db):
    db.expire_all()
    return db.query(AuditEvent).all()


def test_a_summary_after_a_call_leaves_one_sent_line(db, tenant, super_admin, outbox):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    assert deliver_call_summary(db, tenant, call) == (True, "")
    (line,) = _lines(db, call.id)
    assert line.action == "call_logs.email_sent" and line.outcome == "success" and line.actor_id is None
    assert line.details == {"kind": "summary", "to": RECIPIENT, "intended": {"type": "org"},
                            "parts": ["details", "summary"] + (["transcript"] if tenant.email_include_transcript else []),
                            "result": "sent"}


def test_a_failed_summary_keeps_its_old_action_and_says_why(db, tenant, super_admin, monkeypatch):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "Authentication failed: 535"))
    call = make_call_log(db, tenant)
    assert deliver_call_summary(db, tenant, call) == (False, "Authentication failed: 535")
    assert [(l.action, l.outcome, l.details["result"], l.details["reason"]) for l in _lines(db, call.id)] == \
        [("call_logs.email_failed", "failure", "failed", "Authentication failed: 535")]


def test_a_resend_is_logged_against_the_person_who_pressed_it(db, tenant, super_admin, admin, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    assert admin_client.post(f"/api/call-logs/{call.id}/email", headers=H).status_code == 200
    sent = [l for l in _lines(db, call.id) if l.action == "call_logs.email_sent"]
    assert len(sent) == 1
    assert sent[0].details["kind"] == "resend" and sent[0].actor_id == admin.id
    assert any(e.action == "call_logs.email_resent" for e in _events(db))  # the existing line stays


def test_a_share_that_reaches_only_some_people_shows_each_persons_result(
        db, tenant, super_admin, admin_client, monkeypatch):
    save_server(db, super_admin)
    a = make_member(db, tenant, "a@test.com", MemberRole.staff)
    b = make_member(db, tenant, "b@test.com", MemberRole.staff)
    c = make_member(db, tenant, "c@test.com", MemberRole.staff)
    monkeypatch.setattr(email_service, "_sync_send_email",
                        lambda config, to, *a_, **k: (False, "Mailbox unavailable: 550") if to == b.email
                        else (True, "ok"))
    call = make_call_log(db, tenant)
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H,
                                 json={"user_ids": [a.id, b.id, c.id]})
    assert response.status_code == 200
    lines = _lines(db, call.id)
    assert {l.details["to"]: l.details["result"] for l in lines} == {a.email: "sent", b.email: "failed", c.email: "sent"}
    assert all(l.details["kind"] == "share" and l.details["intended"]["type"] == "member" for l in lines)
    assert {l.details["intended"]["id"] for l in lines} == {a.id, b.id, c.id}
    assert response.json()["failed"] == [{"email": b.email, "reason": ANY}]


def test_a_share_to_a_staff_directory_person_names_them(db, tenant, super_admin, admin_client, outbox):
    save_server(db, super_admin)
    tenant.staff_directory = [{"name": "Sara Ali", "extension": "201", "department": None, "email": "sara@test.com"}]
    db.commit()
    make_member(db, tenant, "boss@test.com", MemberRole.admin)  # the domain staff addresses must share
    call = make_call_log(db, tenant)
    response = admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={
        "staff": [{"key": "sara ali", "email": "sara@test.com"}], "transcript": False})
    assert response.status_code == 200, response.text
    (line,) = _lines(db, call.id)
    assert line.details["intended"] == {"type": "staff", "name": "Sara Ali"}
    assert line.details["to"] == "sara@test.com" and line.details["parts"] == ["details", "summary"]


def test_delivery_lines_never_hold_the_caller(db, tenant, super_admin, admin, admin_client, outbox):
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin)
    call = make_call_log(db, tenant, caller_name="Johann Weber", caller_id="+971501234567")
    assert deliver_call_summary(db, tenant, call)[0]
    assert admin_client.post(f"/api/call-logs/{call.id}/share", headers=H, json={"user_ids": [admin.id]}).status_code == 200
    lines = _lines(db, call.id)
    assert len(lines) == 2
    text = json.dumps([l.details for l in lines])
    assert "Johann" not in text and "501234567" not in text
