"""Messages to return: unreturned voicemails, newest first, and marking one returned."""
from datetime import datetime, timedelta

from sqlalchemy import select

from backend.models import AuditEvent, Disposition
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}


def test_admin_lists_their_unreturned_messages_newest_first(admin_client, db, tenant):
    old = make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 10, 20, 9, 0),
                        voicemail_message="Call me back", callback_number="+15550002222")
    new = make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 10, 21, 9, 0))
    make_call_log(db, tenant, disposition=Disposition.completed)
    body = admin_client.get("/api/call-logs/messages").json()
    assert [m["id"] for m in body["items"]] == [new.id, old.id] and body["total"] == 2
    assert body["items"][1]["callback_number"] == "+15550002222"


def test_messages_page_with_offset(admin_client, db, tenant):
    start = datetime(2026, 10, 20, 9, 0)
    made = [make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=start + timedelta(minutes=i))
            for i in range(30)]
    newest_first = [m.id for m in reversed(made)]
    first = admin_client.get("/api/call-logs/messages?limit=25").json()
    assert [m["id"] for m in first["items"]] == newest_first[:25] and first["total"] == 30
    second = admin_client.get("/api/call-logs/messages?limit=25&offset=25").json()
    assert [m["id"] for m in second["items"]] == newest_first[25:] and second["total"] == 30
    assert admin_client.get("/api/call-logs/messages?offset=-1").status_code == 422


def test_marking_returned_hides_it_and_is_audited(admin_client, db, tenant):
    log = make_call_log(db, tenant, disposition=Disposition.voicemail)
    assert admin_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 204
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 0
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "call_logs.message_returned")) is not None
    assert admin_client.delete(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 204
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 1
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "call_logs.message_unreturned")) is not None


def test_another_organisations_message_is_not_found(admin_client, db):
    other = make_tenant(db, name="Other Co", subdomain="other")
    waiting = make_call_log(db, other, disposition=Disposition.voicemail)
    returned_at = datetime(2026, 10, 21, 9, 0)
    returned = make_call_log(db, other, disposition=Disposition.voicemail, returned_at=returned_at)
    assert admin_client.post(f"/api/call-logs/{waiting.id}/returned", headers=H).status_code == 404
    assert admin_client.delete(f"/api/call-logs/{returned.id}/returned", headers=H).status_code == 404
    # Nothing changes, and nothing is audited.
    db.expire_all()
    assert waiting.returned_at is None
    assert returned.returned_at == returned_at
    assert db.scalar(select(AuditEvent).where(AuditEvent.action.in_(
        ["call_logs.message_returned", "call_logs.message_unreturned"]))) is None


def test_staff_can_list_and_mark(viewer_client, db, tenant):
    """Viewers became Staff, who ring callers back: they mark messages returned (the one deliberate widening)."""
    log = make_call_log(db, tenant, disposition=Disposition.voicemail)
    assert viewer_client.get("/api/call-logs/messages").status_code == 200
    assert viewer_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 204


def test_a_call_without_a_message_cannot_be_returned(admin_client, db, tenant):
    log = make_call_log(db, tenant, disposition=Disposition.completed)
    assert admin_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 409
