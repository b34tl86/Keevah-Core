"""Opening a call, and reading its transcript, is in the audit log: once per person per call per five minutes (#71)."""
from datetime import timedelta

from freezegun import freeze_time
from sqlalchemy import select

from backend.database import utcnow
from backend.models import AuditEvent, MemberRole, Speaker, Transcript
from tests.conftest import authenticate, make_call_log, make_member


def _events(db, action):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def _with_words(db, call):
    db.add(Transcript(call_log_id=call.id, speaker=Speaker.caller, text="Hello", timestamp_ms=0))
    db.commit()


def test_opening_a_call_is_logged_once_in_five_minutes(admin_client, admin, db, tenant):
    call = make_call_log(db, tenant)
    with freeze_time(utcnow()) as clock:
        for _ in range(20):
            assert admin_client.get(f"/api/call-logs/{call.id}").status_code == 200
        clock.tick(timedelta(minutes=6))
        assert admin_client.get(f"/api/call-logs/{call.id}").status_code == 200
    views = _events(db, "call_logs.viewed")
    assert len(views) == 2 and {v.actor_id for v in views} == {admin.id}
    assert views[0].target_id == str(call.id) and views[0].target_type == "call_log"
    assert views[0].tenant_id == tenant.id and views[0].details == {}


def test_the_transcript_view_is_logged_for_someone_who_got_the_transcript(admin_client, db, tenant):
    call = make_call_log(db, tenant)
    _with_words(db, call)
    admin_client.get(f"/api/call-logs/{call.id}")
    admin_client.get(f"/api/call-logs/{call.id}")
    (line,) = _events(db, "call_logs.transcript_viewed")
    assert line.target_id == str(call.id) and line.details == {}


def test_a_call_with_no_transcript_logs_no_transcript_view(admin_client, db, tenant):
    call = make_call_log(db, tenant)
    admin_client.get(f"/api/call-logs/{call.id}")
    assert len(_events(db, "call_logs.viewed")) == 1 and _events(db, "call_logs.transcript_viewed") == []


def test_the_transcript_view_is_logged_only_for_someone_who_got_the_transcript(app, db, tenant):
    member = make_member(db, tenant, "no-words@test.com", MemberRole.staff, can_read_transcripts=False)
    call = make_call_log(db, tenant)
    _with_words(db, call)
    from fastapi.testclient import TestClient
    with TestClient(app) as http:
        authenticate(http, member)
        body = http.get(f"/api/call-logs/{call.id}").json()
    assert body["transcripts_hidden"] is True
    assert len(_events(db, "call_logs.viewed")) == 1
    assert _events(db, "call_logs.transcript_viewed") == []


def test_another_persons_view_is_logged_against_them(app, admin_client, admin, db, tenant):
    other = make_member(db, tenant, "other@test.com", MemberRole.admin)
    call = make_call_log(db, tenant)
    admin_client.get(f"/api/call-logs/{call.id}")
    from fastapi.testclient import TestClient
    with TestClient(app) as http:
        authenticate(http, other)
        http.get(f"/api/call-logs/{call.id}")
    assert [v.actor_id for v in _events(db, "call_logs.viewed")] == [admin.id, other.id]


def test_an_operators_view_is_logged_with_the_calls_organisation(super_admin_client, super_admin, db, tenant):
    call = make_call_log(db, tenant)
    assert super_admin_client.get(f"/api/call-logs/{call.id}").status_code == 200
    (line,) = _events(db, "call_logs.viewed")
    assert line.tenant_id == tenant.id and line.actor_id == super_admin.id


def test_an_out_of_scope_call_logs_nothing(admin_client, db, bluebay):
    call = make_call_log(db, bluebay)
    assert admin_client.get(f"/api/call-logs/{call.id}").status_code == 404
    assert _events(db, "call_logs.viewed") == []


def test_the_view_lines_say_so_in_the_persons_own_feed(admin_client, admin, db, tenant):
    from backend.services import activity
    call = make_call_log(db, tenant)
    admin_client.get(f"/api/call-logs/{call.id}")
    db.expire_all()
    assert "You opened a call" in [activity.summary(e) for e in activity.feed(db, admin)]
