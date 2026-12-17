"""Call recording (#32), task 5: play, download and delete a recording."""
import json

import pytest
from fastapi.testclient import TestClient

from backend.config import settings
from backend.models import AuditEvent, Role
from backend.services import call_recording
from tests.conftest import authenticate, make_call_log, make_member, make_tenant

AUDIO = b"OggS" + bytes(range(256)) * 2  # 516 bytes
H = {"X-CSRF-Token": "test-csrf-token"}


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))


def _recorded(db, tenant, **overrides):
    name = call_recording.save(tenant.id, AUDIO)
    return make_call_log(db, tenant, recording_name=name, recording_seconds=5, **overrides)


def _events(db, action):
    db.expire_all()
    return [e for e in db.query(AuditEvent).filter(AuditEvent.action == action).all()]


def _person(app, db, tenant, caps, email="hear@test.com", **access):
    role = Role(tenant_id=tenant.id, name=f"R-{email}", description="", is_builtin=False,
                caps=sorted(["calls.view", *caps]))
    db.add(role)
    db.commit()
    user = make_member(db, tenant, email, role, **access)
    return authenticate(TestClient(app), user)


def test_listen_returns_the_decrypted_bytes_and_audits(admin_client, db, tenant):
    call = _recorded(db, tenant)
    resp = admin_client.get(f"/api/call-logs/{call.id}/recording")
    assert resp.status_code == 200 and resp.content == AUDIO
    assert resp.headers["content-type"] == "audio/ogg"
    assert resp.headers["accept-ranges"] == "bytes"
    assert resp.headers["cache-control"] == "no-store"
    events = _events(db, "recording.played")
    assert len(events) == 1 and events[0].target_id == str(call.id)
    assert AUDIO.decode("latin-1") not in json.dumps(events[0].details or {})


def test_without_the_listen_right_it_is_403(app, db, tenant):
    call = _recorded(db, tenant)
    client = _person(app, db, tenant, [])
    assert client.get(f"/api/call-logs/{call.id}/recording").status_code == 403
    assert client.get(f"/api/call-logs/{call.id}/recording/download").status_code == 403
    assert client.delete(f"/api/call-logs/{call.id}/recording", headers=H).status_code == 403


def test_range_slices(admin_client, db, tenant):
    call = _recorded(db, tenant)
    url = f"/api/call-logs/{call.id}/recording"
    resp = admin_client.get(url, headers={"Range": "bytes=0-99"})
    assert resp.status_code == 206 and resp.content == AUDIO[:100]
    assert resp.headers["content-range"] == f"bytes 0-99/{len(AUDIO)}"
    resp = admin_client.get(url, headers={"Range": "bytes=500-"})
    assert resp.status_code == 206 and resp.content == AUDIO[500:]
    assert resp.headers["content-range"] == f"bytes 500-{len(AUDIO) - 1}/{len(AUDIO)}"
    resp = admin_client.get(url, headers={"Range": "bytes=-16"})
    assert resp.status_code == 206 and resp.content == AUDIO[-16:]
    resp = admin_client.get(url, headers={"Range": "bytes=10-9999"})
    assert resp.status_code == 206 and resp.content == AUDIO[10:]


def test_unsatisfiable_range_is_416(admin_client, db, tenant):
    call = _recorded(db, tenant)
    url = f"/api/call-logs/{call.id}/recording"
    for bad in ("bytes=9999-", "bytes=600-700", "bytes=-0", "bytes=5-2"):
        resp = admin_client.get(url, headers={"Range": bad})
        assert resp.status_code == 416, bad
        assert resp.headers["content-range"] == f"bytes */{len(AUDIO)}"


def test_download_is_an_attachment_and_audited(admin_client, db, tenant):
    call = _recorded(db, tenant)
    resp = admin_client.get(f"/api/call-logs/{call.id}/recording/download")
    assert resp.status_code == 200 and resp.content == AUDIO
    assert resp.headers["content-disposition"] == f'attachment; filename="call-{call.id}.opus"'
    assert len(_events(db, "recording.downloaded")) == 1


def test_delete_removes_file_and_columns_and_second_is_404(admin_client, db, tenant):
    call = _recorded(db, tenant, recording_note="x")
    name = call.recording_name
    resp = admin_client.delete(f"/api/call-logs/{call.id}/recording", headers=H)
    assert resp.status_code == 204
    db.refresh(call)
    assert call.recording_name is None and call.recording_seconds is None and call.recording_note is None
    assert call_recording.read(tenant.id, name) is None
    assert len(_events(db, "recording.deleted")) == 1
    assert admin_client.delete(f"/api/call-logs/{call.id}/recording", headers=H).status_code == 404
    assert admin_client.get(f"/api/call-logs/{call.id}/recording").status_code == 404


def test_delete_needs_the_csrf_token(admin_client, db, tenant):
    call = _recorded(db, tenant)
    assert admin_client.delete(f"/api/call-logs/{call.id}/recording", headers={"X-CSRF-Token": "wrong"}).status_code == 403
    db.refresh(call)
    assert call.recording_name


def test_another_organisations_call_is_404(admin_client, db):
    other = _recorded(db, make_tenant(db, "Other", "other"))
    url = f"/api/call-logs/{other.id}/recording"
    assert admin_client.get(url).status_code == 404
    assert admin_client.get(url + "/download").status_code == 404
    assert admin_client.delete(url, headers=H).status_code == 404
    db.refresh(other)
    assert other.recording_name


def test_a_call_with_no_recording_or_a_lost_file_is_404(admin_client, db, tenant):
    plain = make_call_log(db, tenant)
    assert admin_client.get(f"/api/call-logs/{plain.id}/recording").status_code == 404
    lost = make_call_log(db, tenant, recording_name="ab" * 32)
    assert admin_client.get(f"/api/call-logs/{lost.id}/recording").status_code == 404


def test_transcript_rule_applies_to_listening_and_downloading(app, db, tenant):
    call = _recorded(db, tenant)
    caps = ["recordings.listen", "recordings.download", "recordings.delete", "calls.transcripts"]
    reader = _person(app, db, tenant, caps, "reader@test.com")
    assert reader.get(f"/api/call-logs/{call.id}/recording").status_code == 200
    blind = _person(app, db, tenant, caps, "blind@test.com", can_read_transcripts=False)
    assert blind.get(f"/api/call-logs/{call.id}/recording").status_code == 403
    assert blind.get(f"/api/call-logs/{call.id}/recording/download").status_code == 403


def test_another_department_s_call_is_404(app, db, tenant):
    call = _recorded(db, tenant, transfer_attempts=[{"department": "billing", "style": "cold",
                                                     "outcome": "put_through", "notes_due": False}])
    caps = ["recordings.listen", "calls.transcripts"]
    limited = _person(app, db, tenant, caps, "limited@test.com", departments=["support"])
    assert limited.get(f"/api/call-logs/{call.id}/recording").status_code == 404


def test_first_range_request_past_byte_zero_is_audited_once_per_window(app, db, tenant, admin_client):
    call = _recorded(db, tenant)
    url = f"/api/call-logs/{call.id}/recording"
    assert admin_client.get(url, headers={"Range": "bytes=1-"}).status_code == 206
    assert len(_events(db, "recording.played")) == 1
    assert admin_client.get(url, headers={"Range": "bytes=100-"}).status_code == 206
    assert admin_client.get(url).status_code == 200
    assert len(_events(db, "recording.played")) == 1
    other = _person(app, db, tenant, ["recordings.listen", "calls.transcripts"], "second@test.com")
    assert other.get(url, headers={"Range": "bytes=5-"}).status_code == 206
    assert len(_events(db, "recording.played")) == 2


def test_an_old_listen_does_not_hide_a_new_one(admin_client, db, tenant):
    from datetime import timedelta

    from backend.database import utcnow
    call = _recorded(db, tenant)
    url = f"/api/call-logs/{call.id}/recording"
    admin_client.get(url)
    for e in _events(db, "recording.played"):
        db.execute(AuditEvent.__table__.update().where(AuditEvent.id == e.id).values(
            created_at=utcnow() - timedelta(minutes=11)))
    db.commit()
    admin_client.get(url)
    assert len(_events(db, "recording.played")) == 2


def test_an_unsatisfiable_range_is_not_audited(admin_client, db, tenant):
    call = _recorded(db, tenant)
    assert admin_client.get(f"/api/call-logs/{call.id}/recording", headers={"Range": "bytes=9999-"}).status_code == 416
    assert _events(db, "recording.played") == []


def test_every_download_is_audited(admin_client, db, tenant):
    call = _recorded(db, tenant)
    for _ in range(2):
        admin_client.get(f"/api/call-logs/{call.id}/recording/download")
    assert len(_events(db, "recording.downloaded")) == 2


@pytest.mark.parametrize("header", ["garbage", "bytes=0-1,5-9", "items=0-5", "bytes=-"])
def test_headers_we_dont_understand_get_the_whole_body(admin_client, db, tenant, header):
    call = _recorded(db, tenant)
    resp = admin_client.get(f"/api/call-logs/{call.id}/recording", headers={"Range": header})
    assert resp.status_code == 200 and resp.content == AUDIO


def test_suffix_longer_than_the_file_is_the_whole_file(admin_client, db, tenant):
    call = _recorded(db, tenant)
    resp = admin_client.get(f"/api/call-logs/{call.id}/recording", headers={"Range": "bytes=-99999"})
    assert resp.status_code == 206 and resp.content == AUDIO
    assert resp.headers["content-range"] == f"bytes 0-{len(AUDIO) - 1}/{len(AUDIO)}"


def test_delete_needs_no_transcript_right(app, db, tenant):
    call = _recorded(db, tenant)
    person = _person(app, db, tenant, ["recordings.delete"], "deleter@test.com", can_read_transcripts=False)
    assert person.delete(f"/api/call-logs/{call.id}/recording", headers=H).status_code == 204


def test_no_transcript_right_is_403_whether_or_not_it_was_recorded(app, db, tenant):
    plain = make_call_log(db, tenant)
    recorded = _recorded(db, tenant)
    person = _person(app, db, tenant, ["recordings.listen", "recordings.download"], "blind2@test.com",
                     can_read_transcripts=False)
    for call in (plain, recorded):
        assert person.get(f"/api/call-logs/{call.id}/recording").status_code == 403
        assert person.get(f"/api/call-logs/{call.id}/recording/download").status_code == 403


def test_a_missing_call_without_the_right_is_the_same_403(app, db, tenant):
    person = _person(app, db, tenant, [], "nocap@test.com")
    assert person.get("/api/call-logs/999999/recording").status_code == 403
    assert person.delete("/api/call-logs/999999/recording", headers=H).status_code == 403


def test_a_file_that_wont_go_still_clears_the_row_and_answers_204_and_is_logged(admin_client, db, tenant,
                                                                                 monkeypatch, caplog):
    import pathlib

    call = _recorded(db, tenant)

    def boom(*_a, **_k):
        raise OSError("disk")
    monkeypatch.setattr(pathlib.Path, "unlink", boom)
    with caplog.at_level("WARNING"):
        assert admin_client.delete(f"/api/call-logs/{call.id}/recording", headers=H).status_code == 204
    db.refresh(call)
    assert call.recording_name is None
    assert any("Couldn't delete a call recording" in r.getMessage() for r in caplog.records)
