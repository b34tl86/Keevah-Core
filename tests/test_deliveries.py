"""One audit line per recipient for a call's summary, a resend and a share (#71)."""
import json
from unittest.mock import ANY

from backend.models import AuditEvent, CallLog, MemberRole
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


# ---------------------------------------------------------------- transfer notes, return calls, meeting notes

def _staff_entry(name, email, department=None, send_notes="always"):
    return {"name": name, "extension": "1", "department": department, "email": email, "send_notes": send_notes}


def test_department_notes_leave_a_line_per_colleague_with_the_department_named(
        db, engine, tenant, super_admin, monkeypatch):
    save_server(db, super_admin)
    make_member(db, tenant, "boss@test.com", MemberRole.admin)  # the domain the share setting allows
    tenant.department_extensions = {"Sales": "1001"}
    tenant.staff_directory = [_staff_entry("Ann", "ann@test.com", "Sales"), _staff_entry("Bo", "bo@test.com", "Sales")]
    db.commit()
    monkeypatch.setattr(email_service, "_sync_send_email",
                        lambda config, to, *a, **k: (False, "Mailbox unavailable: 550") if to == "bo@test.com"
                        else (True, "ok"))
    call = make_call_log(db, tenant, caller_name="Johann Weber", caller_id="+971501234567")
    email_service.send_transfer_notes_job(tenant.id, call.id, [("Sales", None, False)], db_engine=engine)
    lines = _lines(db, call.id)
    assert sorted((l.details["intended"]["name"], l.details["result"]) for l in lines) == \
        [("Sales", "failed"), ("Sales", "sent")]
    assert all(l.details["kind"] == "transfer_notes" and l.details["intended"]["type"] == "department" for l in lines)
    assert all(l.details["parts"] == ["details", "summary"] + (["transcript"] if tenant.email_include_transcript else [])
               for l in lines)
    assert {l.details["to"]: l.details["result"] for l in lines} == {"ann@test.com": "sent", "bo@test.com": "failed"}
    assert "Johann" not in json.dumps([l.details for l in lines]) and "501234567" not in json.dumps(
        [l.details for l in lines])


def test_notes_for_a_named_person_name_that_person(db, engine, tenant, super_admin, outbox):
    save_server(db, super_admin)
    make_member(db, tenant, "boss@test.com", MemberRole.admin)
    tenant.staff_directory = [_staff_entry("Ann Lee", "ann@test.com", "Sales")]
    db.commit()
    call = make_call_log(db, tenant)
    email_service.send_transfer_notes_job(tenant.id, call.id, [("Sales", "Ann Lee", False)], db_engine=engine)
    (line,) = _lines(db, call.id)
    assert line.details["intended"] == {"type": "staff", "name": "Ann Lee"} and line.details["result"] == "sent"


def test_a_colleague_the_share_setting_doesnt_allow_is_not_sent_with_the_reason(
        db, engine, tenant, super_admin, outbox):
    save_server(db, super_admin)
    make_member(db, tenant, "boss@test.com", MemberRole.admin)
    tenant.staff_directory = [_staff_entry("Ann Lee", "ann@gmail.com", "Sales")]
    db.commit()
    call = make_call_log(db, tenant)
    email_service.send_transfer_notes_job(tenant.id, call.id, [("Sales", "Ann Lee", False)], db_engine=engine)
    (line,) = _lines(db, call.id)
    assert (line.action, line.outcome, line.details["result"]) == ("call_logs.email_not_sent", "skipped", "not_sent")
    assert "to" not in line.details and line.details["reason"]
    assert line.details["kind"] == "transfer_notes" and line.details["intended"] == {"type": "staff", "name": "Ann Lee"}
    assert line.details["parts"] and outbox == []


def test_a_removed_department_is_not_sent_and_names_the_department(db, engine, tenant, super_admin, outbox):
    save_server(db, super_admin)
    call = make_call_log(db, tenant)
    email_service.send_transfer_notes_job(tenant.id, call.id, [("gone", None, True)], db_engine=engine)
    (line,) = _lines(db, call.id)
    assert line.action == "call_logs.email_not_sent" and line.details["intended"] == {"type": "department",
                                                                                      "name": "gone"}


def test_no_mail_server_gives_one_failed_line_per_colleague(db, engine, tenant):
    for email in ("a@test.com", "b@test.com", "c@test.com"):
        make_member(db, tenant, email, MemberRole.staff, extension="201")
    call = make_call_log(db, tenant, return_call={"extension": "201", "outcome": "message", "confirmed": True})
    email_service.send_return_call_message_job(tenant.id, call.id, db_engine=engine)
    lines = _lines(db, call.id)
    assert [l.details["result"] for l in lines] == ["failed"] * 3
    assert all(l.details["kind"] == "return_call" and l.details["intended"]["type"] == "member"
               and l.details["parts"] == ["details", "summary"] + (["transcript"] if tenant.email_include_transcript
                                                                   else []) for l in lines)
    assert sorted(l.details["to"] for l in lines) == ["a@test.com", "b@test.com", "c@test.com"]


def test_a_return_call_message_that_goes_leaves_a_sent_line_with_the_colleague(
        db, engine, tenant, super_admin, outbox):
    save_server(db, super_admin)
    ann = make_member(db, tenant, "ann@test.com", MemberRole.staff, extension="201")
    call = make_call_log(db, tenant, return_call={"extension": "201", "outcome": "message", "confirmed": True})
    email_service.send_return_call_message_job(tenant.id, call.id, db_engine=engine)
    (line,) = _lines(db, call.id)
    assert line.details["result"] == "sent" and line.details["intended"]["id"] == ann.id


def test_meeting_notes_sent_and_not_sent_are_both_logged(db, tenant, super_admin, outbox):
    from tests.test_meeting_email import make_meeting
    sam = make_member(db, tenant, "sam@test.com", MemberRole.staff)
    save_server(db, super_admin)
    sent_call = make_meeting(db, tenant, asked_by_user_id=sam.id)
    email_service.send_meeting_notes_job(tenant.id, sent_call.id, db.get_bind())
    (line,) = _lines(db, sent_call.id)
    assert (line.action, line.details["kind"], line.details["parts"], line.details["to"]) == \
        ("call_logs.email_sent", "meeting_notes", ["notes"], "sam@test.com")
    assert line.details["intended"]["id"] == sam.id
    assert any(e.action == "meetings.notes_sent" for e in _events(db))  # the existing line stays
    save_server(db, super_admin, smtp_use_tls=False)
    plain_call = make_meeting(db, tenant, asked_by_user_id=sam.id)
    email_service.send_meeting_notes_job(tenant.id, plain_call.id, db.get_bind())
    (line,) = _lines(db, plain_call.id)
    assert (line.action, line.outcome, line.details["reason"]) == ("call_logs.email_not_sent", "skipped", "no_tls")
    assert line.details["to"] == "sam@test.com" and line.details["kind"] == "meeting_notes"
    assert db.get(CallLog, plain_call.id).meeting["email"] == "no_tls"


def test_meeting_notes_with_nobody_to_send_to_are_not_sent_with_the_reason(db, tenant, super_admin, outbox):
    from tests.test_meeting_email import make_meeting
    save_server(db, super_admin)
    tenant.staff_directory = [{"name": "Ana Diaz", "extension": "1023", "department": None, "email": "ana@gmail.com"}]
    db.commit()
    make_member(db, tenant, "boss@test.com", MemberRole.admin)
    nobody = make_meeting(db, tenant, via="phone", asked_by_extension="9999")
    refused = make_meeting(db, tenant, via="phone", asked_by_extension="1023")
    for call in (nobody, refused):
        email_service.send_meeting_notes_job(tenant.id, call.id, db.get_bind())
    (a,) = _lines(db, nobody.id)
    (b,) = _lines(db, refused.id)
    assert (a.action, a.details["reason"], "to" in a.details) == ("call_logs.email_not_sent", "no_address", False)
    assert "intended" not in a.details  # nobody was matched, so no name is guessed
    assert (b.details["reason"], b.details["intended"]) == ("not_allowed", {"type": "staff", "name": "Ana Diaz"})
    assert outbox == []


def test_meeting_notes_that_fail_leave_a_failed_line(db, tenant, super_admin, monkeypatch):
    from tests.test_meeting_email import make_meeting
    sam = make_member(db, tenant, "sam@test.com", MemberRole.staff)
    save_server(db, super_admin)
    monkeypatch.setattr(email_service, "_sync_send_email", lambda *a, **k: (False, "SMTP error: boom"))
    call = make_meeting(db, tenant, asked_by_user_id=sam.id)
    email_service.send_meeting_notes_job(tenant.id, call.id, db.get_bind())
    (line,) = _lines(db, call.id)
    assert (line.action, line.details["kind"], line.details["parts"]) == ("call_logs.email_failed", "meeting_notes",
                                                                         ["notes"])


def test_an_opted_out_callers_meeting_writes_no_delivery_line(db, tenant, super_admin, outbox):
    from backend.models import CallerOptOut
    from backend.services import caller_data
    from tests.test_meeting_email import make_meeting
    sam = make_member(db, tenant, "sam@test.com", MemberRole.staff)
    save_server(db, super_admin)
    db.add(CallerOptOut(tenant_id=tenant.id, number_hash=caller_data.opt_out_hash(tenant.id, "+971501234567")))
    db.commit()
    call = make_meeting(db, tenant, asked_by_user_id=sam.id)
    call.caller_e164 = "+971501234567"
    db.commit()
    email_service.send_meeting_notes_job(tenant.id, call.id, db.get_bind())
    assert _lines(db, call.id) == [] and outbox == []


def test_a_meeting_notes_over_an_unencrypted_server_via_the_summary_job_is_not_sent(db, tenant, super_admin, outbox):
    from tests.test_meeting_email import make_meeting
    tenant.notification_email = RECIPIENT
    save_server(db, super_admin, smtp_use_tls=False)
    call = make_meeting(db, tenant)
    sent, why = deliver_call_summary(db, tenant, call)
    assert not sent and why == email_service.NO_TLS
    (line,) = _lines(db, call.id)
    assert (line.action, line.details["reason"], line.details["intended"], line.details["kind"]) == \
        ("call_logs.email_not_sent", "no_tls", {"type": "org"}, "summary")


def test_no_summary_address_writes_no_line(db, tenant, super_admin, outbox):
    save_server(db, super_admin)
    tenant.notification_email = None
    call = make_call_log(db, tenant)
    assert deliver_call_summary(db, tenant, call) == (False, email_service.NO_RECIPIENT)
    assert _lines(db, call.id) == []


def test_not_sent_counts_with_failed_on_the_system_page(db, tenant):
    from backend.services import audit_service, system_status
    audit_service.record(db, "call_logs.email_failed", tenant_id=tenant.id, outcome="failure")
    audit_service.record(db, "call_logs.email_not_sent", tenant_id=tenant.id, outcome="skipped")
    audit_service.record(db, "call_logs.email_sent", tenant_id=tenant.id, outcome="success")
    db.commit()
    assert "2 emails" in system_status.check_email(db, tenant).detail
    assert "2 emails" in system_status.check_email(db).detail
