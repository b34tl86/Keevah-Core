"""Call recording (#32), task 4: recordings are stored encrypted and linked to the call log."""
import base64
import struct
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import CallerOptOut, CallLog
from backend.schemas.call_log import CallLogDetail
from backend.services import call_recording, caller_data
from backend.services.phone_numbers import e164
from tests.test_internal_router import SECRET, _ingest_payload


@pytest.fixture(autouse=True)
def _own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path / "recordings"))


def _ogg(seconds: int = 5) -> bytes:
    """A made-up Ogg page whose granule position says `seconds` of 48 kHz audio."""
    return b"OggS" + b"\x00\x04" + struct.pack("<q", seconds * 48000) + b"\x00" * 40


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def _ingest(client, tenant, **fields):
    uuid = str(uuid4())
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                       json=_ingest_payload(call_uuid=uuid, **fields))
    assert resp.status_code == 201, resp.text
    return resp, uuid


def _saved(client, db, tenant, **fields) -> CallLog:
    _, uuid = _ingest(client, tenant, **fields)
    return db.scalar(select(CallLog).where(CallLog.call_uuid == uuid))


def test_save_then_read_round_trips_and_is_not_stored_plain(tenant):
    opus = _ogg()
    name = call_recording.save(tenant.id, opus)
    assert len(name) == 64
    assert call_recording.read(tenant.id, name) == opus
    stored = call_recording.path(tenant.id, name).read_bytes()
    assert b"OggS" not in stored
    assert not list(call_recording.folder(tenant.id).glob("*.part"))
    assert call_recording.used_bytes(tenant.id) == len(stored) == call_recording.used_bytes()


def test_delete_removes_the_file_and_tolerates_a_missing_one(tenant):
    name = call_recording.save(tenant.id, _ogg())
    call_recording.delete(tenant.id, name)
    call_recording.delete(tenant.id, name)
    assert call_recording.read(tenant.id, name) is None
    assert call_recording.used_bytes(tenant.id) == 0


@pytest.mark.parametrize("bad", ["../x", "abc", "A" * 64, "g" * 64, "", "0" * 63 + "/"])
def test_path_refuses_names_that_are_not_ours(tenant, bad):
    with pytest.raises(ValueError):
        call_recording.path(tenant.id, bad)


def test_a_recording_is_stored_and_linked(client, db, tenant):
    call = _saved(client, db, tenant, recording=_b64(_ogg(5)))
    assert call.recording_name and call.recording_seconds == 5 and call.recording_note is None
    assert call_recording.read(tenant.id, call.recording_name) == _ogg(5)
    assert call_recording.block(call) == {"state": "recorded", "seconds": 5, "reason": None}
    assert CallLogDetail.model_validate(call).recording is None  # filled by the router, not the model


def test_the_detail_endpoint_shows_the_recording(admin_client, client, db, tenant):
    call = _saved(client, db, tenant, recording=_b64(_ogg(5)), recording_note="too long")
    body = admin_client.get(f"/api/call-logs/{call.id}").json()
    assert body["recording"] == {"state": "recorded", "seconds": 5, "reason": "too long"}
    assert "recording_name" not in body


def test_a_note_without_a_recording_says_why(client, db, tenant):
    call = _saved(client, db, tenant, recording_note="encoder failed")
    assert call.recording_name is None
    assert call_recording.block(call) == {"state": "not_recorded", "seconds": None, "reason": "encoder failed"}
    assert not call_recording.folder(tenant.id).exists() or not list(call_recording.folder(tenant.id).iterdir())


def test_a_call_without_either_has_no_recording_block(client, db, tenant):
    assert call_recording.block(_saved(client, db, tenant)) is None


def test_an_opted_out_caller_is_never_recorded(client, db, tenant):
    db.add(CallerOptOut(tenant_id=tenant.id,
                        number_hash=caller_data.opt_out_hash(tenant.id, e164("+15550001234", tenant.country_code))))
    db.commit()
    call = _saved(client, db, tenant, recording=_b64(_ogg()), recording_note="too long")
    assert (call.recording_name, call.recording_seconds, call.recording_note) == (None, None, None)
    assert call_recording.block(call) is None
    assert call_recording.used_bytes() == 0


def test_a_recording_still_arrives_when_recording_was_switched_off_mid_call(client, db, tenant):
    tenant.call_recording_enabled = False
    db.commit()
    call = _saved(client, db, tenant, recording=_b64(_ogg(3)))
    assert call_recording.read(tenant.id, call.recording_name) == _ogg(3)


def test_a_recording_over_the_cap_is_dropped_but_the_call_is_saved(client, db, tenant, monkeypatch):
    monkeypatch.setattr(call_recording, "MAX_BYTES", 1000)
    call = _saved(client, db, tenant, recording=_b64(b"x" * 1001))
    assert call.id and call.recording_name is None
    assert call.recording_note == call_recording.TOO_BIG_NOTE
    assert call_recording.used_bytes() == 0


def test_the_cap_is_60_mb():
    assert call_recording.MAX_BYTES == 60 * 1024 * 1024


def test_invalid_base64_drops_the_recording_but_saves_the_call(client, db, tenant):
    call = _saved(client, db, tenant, recording="!!!not base64!!!")
    assert call.id and call.recording_name is None
    assert call.recording_note == call_recording.BAD_DATA_NOTE
    assert call_recording.used_bytes() == 0


def test_an_empty_recording_is_not_stored(client, db, tenant):
    call = _saved(client, db, tenant, recording="")
    assert call.recording_name is None and call.recording_note == call_recording.BAD_DATA_NOTE


def test_a_replayed_ingest_stores_nothing_twice(client, db, tenant):
    uuid = str(uuid4())
    payload = _ingest_payload(call_uuid=uuid, recording=_b64(_ogg()))
    url = f"/internal/calls/ingest?tenant_id={tenant.id}"
    assert client.post(url, headers=SECRET, json=payload).status_code == 201
    assert client.post(url, headers=SECRET, json=payload).status_code == 200
    assert len(list(call_recording.folder(tenant.id).iterdir())) == 1


def test_the_telephony_client_gives_a_recording_ingest_time_to_upload():
    import asyncio

    import httpx

    from telephony.backend_client import RECORDING_INGEST_TIMEOUT, BackendClient

    seen = []

    def handler(request):
        seen.append(request.extensions["timeout"])
        return httpx.Response(201)

    async def run():
        http = httpx.AsyncClient(base_url="http://x", transport=httpx.MockTransport(handler), timeout=httpx.Timeout(5.0))
        client = BackendClient("http://x", "s", http=http)
        assert await client.ingest(1, {"caller_id": "1"})
        assert await client.ingest(1, {"caller_id": "1", "recording": "AAAA"})

    asyncio.run(run())
    assert seen[0]["write"] == 5.0
    assert seen[1]["write"] == RECORDING_INGEST_TIMEOUT.write >= 60


def test_an_absurd_granule_falls_back_to_the_calls_duration(client, db, tenant):
    huge = b"OggS" + b"\x00\x04" + struct.pack("<q", 2**62) + b"\x00" * 40
    call = _saved(client, db, tenant, recording=_b64(huge), duration_seconds=42)
    assert call.recording_seconds == 42
    assert call_recording.seconds_of(huge[:10], 7) == 7


def test_a_failure_before_the_commit_leaves_no_file_behind(client, tenant, monkeypatch):
    from backend.services import call_service

    def boom(*args, **kwargs):
        raise RuntimeError("tally broke")

    monkeypatch.setattr(call_service.call_tally, "record", boom)
    from fastapi.testclient import TestClient
    resp = TestClient(client.app, raise_server_exceptions=False).post(
        f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
        json=_ingest_payload(recording=_b64(_ogg())))
    assert resp.status_code == 500
    assert call_recording.used_bytes() == 0


def test_save_removes_its_part_file_when_the_write_fails(tenant, monkeypatch):
    monkeypatch.setattr(call_recording, "encrypt_bytes", lambda data: data)
    real = call_recording.Path.replace

    def fail(self, target):
        raise OSError("disk full")

    monkeypatch.setattr(call_recording.Path, "replace", fail)
    with pytest.raises(OSError):
        call_recording.save(tenant.id, _ogg())
    monkeypatch.setattr(call_recording.Path, "replace", real)
    assert list(call_recording.folder(tenant.id).iterdir()) == []


def test_an_overlong_note_is_cut_to_120_characters(client, db, tenant):
    call = _saved(client, db, tenant, recording_note="n" * 300)
    assert call.recording_note == "n" * 120
