"""Transcripts to the staff directory, behind an organisation switch, and "Email and share calls" given to one person.

Staff-directory people have no Keevah account. A call's transcript goes to them only while the organisation's
"Staff-directory people can be sent the transcript" switch (tenants.staff_transcripts) is on: off for everyone to
start with. Turning it on needs the sharing card's permission and being able to read transcripts. They never get a
link to the call.
"""
from fastapi.testclient import TestClient

from backend.models import AuditEvent, Speaker, Transcript
from tests.conftest import authenticate, make_call_log, make_member
from tests.test_email_service import H, _no_server_from_env, save_server  # noqa: F401 (fixtures)
from tests.test_share_call_staff import LINK_BASE, links, listed, mail, share, staff_list  # noqa: F401 (fixtures)

BOB = ("bob lee", "bob@test.com")
NOT_A_MEMBER = ("Bob Lee isn't a Keevah member, so they can't be sent a transcript. "
                "Untick Transcript, or leave them out.")
CANT_TURN_ON = "You can't read transcripts, so you can't let them be sent to the staff directory"


def _put(client, tenant, **fields):
    return client.put(f"/api/tenants/{tenant.id}", headers=H, json=fields)


def _call_with_words(db, tenant):
    call = make_call_log(db, tenant)
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="My card number is 4111"))
    db.commit()
    return call


def test_switch_is_off_by_default(db, tenant, admin_client):
    response = admin_client.get(f"/api/tenants/{tenant.id}")
    assert response.status_code == 200
    assert response.json()["staff_transcripts"] is False


def test_extra_access_can_give_email_and_share_calls(app, db, tenant, super_admin, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    make_member(db, tenant, "boss@test.com", "admin")  # test.com is a signed-in domain
    call = make_call_log(db, tenant)
    plain = authenticate(TestClient(app), make_member(db, tenant, "rae@test.com", "receptionist"))
    assert plain.get(f"/api/call-logs/{call.id}/staff-recipients").status_code == 403
    trusted = authenticate(TestClient(app), make_member(db, tenant, "tia@test.com", "receptionist",
                                                        extra_caps=["calls.resend_email"]))
    assert trusted.get(f"/api/call-logs/{call.id}/staff-recipients").status_code == 200
    response = share(trusted, call, staff=[BOB], details=True, summary=True)
    assert response.status_code == 200, response.text
    assert [m["to"] for m in mail] == ["bob@test.com"]


def test_turning_on_needs_transcripts(app, db, tenant, admin_client):
    sharer = authenticate(TestClient(app), make_member(db, tenant, "sam@test.com", "receptionist",
                                                       can_read_transcripts=False,
                                                       extra_caps=["settings.sharing"]))
    response = _put(sharer, tenant, staff_transcripts=True)
    assert response.status_code == 403
    assert response.json()["detail"] == CANT_TURN_ON
    db.refresh(tenant)
    assert tenant.staff_transcripts is False
    assert _put(admin_client, tenant, staff_transcripts=True).status_code == 200
    db.refresh(tenant)
    assert tenant.staff_transcripts is True
    assert _put(sharer, tenant, staff_transcripts=False).status_code == 200  # off needs only the card
    db.refresh(tenant)
    assert tenant.staff_transcripts is False


def test_audit_line(db, tenant, admin_client):
    assert _put(admin_client, tenant, staff_transcripts=True).status_code == 200
    assert _put(admin_client, tenant, staff_transcripts=True).status_code == 200  # no change: no line
    assert _put(admin_client, tenant, staff_transcripts=False).status_code == 200
    lines = db.query(AuditEvent).filter_by(action="tenant.staff_transcripts_changed").order_by(AuditEvent.id).all()
    assert [e.details for e in lines] == [{"include": True}, {"include": False}]
    # Not repeated in the general settings line.
    assert not any("staff_transcripts" in str(e.details) for e in
                   db.query(AuditEvent).filter_by(action="tenant.updated").all())


def test_staff_transcript_refused_when_off(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    call = _call_with_words(db, tenant)
    response = share(admin_client, call, staff=[BOB], transcript=True)
    assert response.status_code == 422
    assert response.json()["detail"] == NOT_A_MEMBER
    assert mail == []


def test_staff_transcript_sent_when_on(db, tenant, super_admin, admin, admin_client, mail, links):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    tenant.staff_transcripts = True
    db.commit()
    call = _call_with_words(db, tenant)
    response = share(admin_client, call, user_ids=[admin.id], staff=[BOB], details=True, summary=True,
                     transcript=True)
    assert response.status_code == 200, response.text
    to_bob = next(m for m in mail if m["to"] == "bob@test.com")
    assert "4111" in to_bob["text"] and "4111" in to_bob["html"]
    assert LINK_BASE not in to_bob["text"] and LINK_BASE not in to_bob["html"]  # still no link
    to_admin = next(m for m in mail if m["to"] == "admin@test.com")
    assert LINK_BASE in to_admin["text"]
    line = db.query(AuditEvent).filter_by(action="call_logs.shared").one()
    assert "transcript" in line.details["parts"]
    assert line.details["staff"] == ["bob@test.com"]


def test_member_who_cant_read_transcripts_still_refused(db, tenant, super_admin, admin_client, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    tenant.staff_transcripts = True
    db.commit()
    blind = make_member(db, tenant, "blind@test.com", "receptionist", can_read_transcripts=False)
    call = _call_with_words(db, tenant)
    response = share(admin_client, call, user_ids=[blind.id], staff=[BOB], transcript=True)
    assert response.status_code == 422
    assert "can't read transcripts" in response.json()["detail"]
    assert mail == []


def test_sender_without_transcripts_still_403(app, db, tenant, super_admin, mail):
    save_server(db, super_admin)
    staff_list(db, tenant, ("Bob Lee", "bob@test.com"))
    make_member(db, tenant, "boss@test.com", "admin")
    tenant.staff_transcripts = True
    db.commit()
    sender = authenticate(TestClient(app), make_member(db, tenant, "tia@test.com", "receptionist",
                                                       can_read_transcripts=False,
                                                       extra_caps=["calls.resend_email"]))
    call = _call_with_words(db, tenant)
    assert share(sender, call, staff=[BOB], transcript=True).status_code == 403
    assert share(sender, call, staff=[BOB], details=True).status_code == 200
    assert "4111" not in mail[-1]["text"]


def test_staff_recipients_reports_switch(db, tenant, admin_client):
    call = make_call_log(db, tenant)
    assert listed(admin_client, call)["transcripts"] is False
    tenant.staff_transcripts = True
    db.commit()
    assert listed(admin_client, call)["transcripts"] is True
