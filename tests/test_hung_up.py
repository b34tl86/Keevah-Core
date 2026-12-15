"""The reception view (#64, phase 3): callers who hung up in the last hour, and marking one as handled."""
from datetime import timedelta

from backend.database import utcnow
from backend.models import AuditEvent, Disposition
from tests.conftest import make_call_log, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}


def _hung_up(db, tenant, minutes_ago=5, **extra):
    return make_call_log(db, tenant, disposition=Disposition.abandoned,
                         started_at=utcnow() - timedelta(minutes=minutes_ago), duration_seconds=8, **extra)


def test_lists_the_last_hours_hung_up_calls_newest_first(admin_client, db, tenant):
    older = _hung_up(db, tenant, minutes_ago=40, caller_id="+971501111111")
    newer = _hung_up(db, tenant, minutes_ago=3, caller_id="+971502222222")
    rows = admin_client.get("/api/call-logs/hung-up").json()
    assert [r["id"] for r in rows] == [newer.id, older.id]
    assert rows[0]["caller_id"] == "+971502222222" and rows[0]["duration_seconds"] == 8


def test_leaves_out_what_nobody_needs_to_ring_back(admin_client, db, tenant):
    _hung_up(db, tenant, minutes_ago=90)  # an hour ago and more
    _hung_up(db, tenant, returned_at=utcnow())  # already handled
    _hung_up(db, tenant, spam_reason="no_speech")  # likely spam
    _hung_up(db, tenant, is_test=True)
    make_call_log(db, tenant, disposition=Disposition.completed, started_at=utcnow())
    make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=utcnow())
    assert admin_client.get("/api/call-logs/hung-up").json() == []


def test_another_organisations_calls_are_not_listed(admin_client, db):
    _hung_up(db, make_tenant(db, name="Other Co", subdomain="other"))
    assert admin_client.get("/api/call-logs/hung-up").json() == []


def test_handling_one_takes_it_off_the_list_and_is_audited(admin_client, db, tenant):
    call = _hung_up(db, tenant)
    assert admin_client.post(f"/api/call-logs/{call.id}/returned", headers=H).status_code == 204
    assert admin_client.get("/api/call-logs/hung-up").json() == []
    assert db.query(AuditEvent).filter_by(action="call_logs.message_returned").count() == 1
    # Undone, it is back.
    assert admin_client.delete(f"/api/call-logs/{call.id}/returned", headers=H).status_code == 204
    assert len(admin_client.get("/api/call-logs/hung-up").json()) == 1


def test_a_hung_up_call_does_not_show_among_the_messages(admin_client, db, tenant):
    _hung_up(db, tenant)
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 0


def test_staff_can_see_and_handle_them(viewer_client, db, tenant):
    call = _hung_up(db, tenant)
    assert len(viewer_client.get("/api/call-logs/hung-up").json()) == 1
    assert viewer_client.post(f"/api/call-logs/{call.id}/returned", headers=H).status_code == 204
