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
