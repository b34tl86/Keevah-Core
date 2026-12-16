"""Issue #16: someone on the dashboard sends a call in progress to the fallback extension. Keeva says she's putting the
caller through, the extension rings while the caller holds, and the caller is connected only once someone answers;
otherwise Keeva comes back and offers to take a message."""
import asyncio
import json
import uuid
from datetime import datetime

import pytest

from backend.config import settings
from backend.models import AuditEvent
from backend.services import telephony_control
from backend.services.live_calls import registry
from telephony.consult import ACCEPTED, ConsultResult
from telephony.control import parse_command, serve_control
from telephony.fastagi import HANGUP
from telephony.service import TelephonyService
from tests.test_call_session import (
    FakeBackend,
    FakeBridge,
    FakeTransferer,
    assert_valid_ingest,
    build,
    hang_up,
    until,
)

CALL = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60"
SECRET = settings.internal_api_secret
H = {"X-CSRF-Token": "test-csrf-token"}


def command(**overrides) -> bytes:
    data = {"secret": SECRET, "action": "put_through", "call_uuid": CALL, "extension": "100", "by": "Sam Lee",
            "reason": "fallback", **overrides}
    return json.dumps(data).encode()


# ------------------------------------------------------------------ the control link


def test_a_valid_command_is_read():
    assert parse_command(command(by="  Sam   Lee "), SECRET) == (
        {"action": "put_through", "call_uuid": CALL, "extension": "100", "by": "Sam Lee", "reason": "fallback"}, None)


@pytest.mark.parametrize(("raw", "error"), [
    (command(secret="wrong-secret-0000"), "forbidden"),
    (command(secret=None), "forbidden"),
    (command(extension="100;Hangup"), "bad_request"),
    (command(call_uuid="../../etc"), "bad_request"),
    (command(reason="anything"), "bad_request"),
    (command(action="hang_up"), "bad_request"),
    (command(by=""), "bad_request"),
    (command(by="x" * 81), "bad_request"),
    (b"not json", "bad_request"),
    (b"[1, 2]", "bad_request"),
    (b"x" * 5000, "bad_request"),
])
def test_anything_else_is_refused(raw, error):
    assert parse_command(raw, SECRET) == (None, error)


def test_no_secret_configured_refuses_everything():
    assert parse_command(command(secret=""), "") == (None, "forbidden")


async def test_the_backend_reaches_a_call_through_the_control_port(monkeypatch):
    asked = []

    async def put_through(c):
        asked.append((c["call_uuid"], c["extension"], c["by"], c["reason"]))
        return "put_through"

    server = await serve_control(0, SECRET, {"put_through": put_through})
    monkeypatch.setattr(settings, "telephony_control_port", server.sockets[0].getsockname()[1])
    try:
        result = await telephony_control.put_through(CALL, "100", by="Sam Lee", reason="fallback", ring_seconds=5)
    finally:
        server.close()
        await server.wait_closed()
    assert result == "put_through" and asked == [(CALL, "100", "Sam Lee", "fallback")]


async def test_a_wrong_secret_never_reaches_a_call(monkeypatch):
    async def put_through(*args):
        raise AssertionError("must not be called")

    server = await serve_control(0, "a-different-secret-1234", {"put_through": put_through})
    monkeypatch.setattr(settings, "telephony_control_port", server.sockets[0].getsockname()[1])
    try:
        assert await telephony_control.put_through(CALL, "100", by="Sam", reason="fallback", ring_seconds=5) \
            == "forbidden"
    finally:
        server.close()
        await server.wait_closed()


async def test_the_backend_says_when_the_telephony_service_is_down(monkeypatch):
    server = await serve_control(0, SECRET, {})
    port = server.sockets[0].getsockname()[1]
    server.close()
    await server.wait_closed()
    monkeypatch.setattr(settings, "telephony_control_port", port)
    assert await telephony_control.put_through(CALL, "100", by="Sam", reason="fallback", ring_seconds=5) \
        == "unreachable"


# ------------------------------------------------------------------ the call


async def test_answered_the_caller_is_put_through_and_recorded():
    bridge, backend = FakeBridge(), FakeBackend()
    transferer = FakeTransferer(decision=ACCEPTED)
    session, reader, _ = build(bridge, transferer=transferer, backend=backend)
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))

    task = session.put_through_task("100", by="Sam Lee", reason="fallback")
    await asyncio.wait({task}, timeout=3)
    result = "put_through" if task.cancelled() and session.transferred_to == "100" else task.result()
    payload = await asyncio.wait_for(call, 3)

    assert result == "put_through"
    assert any("putting them through" in n for n in bridge.notes)
    assert transferer.consult_calls[0][2] == "100" and transferer.leg_results == ["accept"]
    assert payload["disposition"] == "transferred" and payload["transferred_to_extension"] == "100"
    assert payload["end_reason"] == "taken_over"
    attempt = dict(payload["transfer_attempts"][0])
    assert datetime.fromisoformat(attempt.pop("at")).tzinfo is not None  # for "… at 10:42" in the call log
    assert attempt == {"department": None, "style": "takeover", "outcome": "put_through", "notes_due": False,
                       "by": "Sam Lee", "reason": "fallback"}
    assert any(u.get("status") == "transferring" for u in backend.live)
    assert_valid_ingest(payload)


async def test_unanswered_keeva_comes_back_and_offers_a_message():
    bridge = FakeBridge()
    transferer = FakeTransferer(answer=False)
    session, reader, _ = build(bridge, transferer=transferer)
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))

    task = session.put_through_task("100", by="Sam Lee", reason="fallback")
    await asyncio.wait({task}, timeout=3)
    result = "put_through" if task.cancelled() and session.transferred_to == "100" else task.result()
    assert result == "no_answer"
    assert any("nobody answered" in n for n in bridge.notes)
    assert not session.taking_over and not session._hold  # the call carries on as before
    hang_up(reader)
    payload = await asyncio.wait_for(call, 3)
    assert payload["transferred_to_extension"] is None and payload["disposition"] != "transferred"
    assert payload["transfer_attempts"][-1]["outcome"] == "no_answer"
    assert payload["transfer_attempts"][-1]["by"] == "Sam Lee"
    assert_valid_ingest(payload)


async def test_refused_while_keeva_is_already_putting_the_caller_through():
    session, reader, _ = build(FakeBridge(), transferer=FakeTransferer(answer=None))
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    first = session.put_through_task("100", by="Sam", reason="fallback")
    await until(lambda: session.taking_over)
    assert await session.put_through_on_request("100", by="Alex", reason="fallback") == "busy"
    session._transferring = False
    hang_up(reader)
    await asyncio.wait_for(call, 3)
    await asyncio.wait({first}, timeout=2)
    assert first.done()


async def test_keeva_cant_move_or_end_the_call_while_it_rings():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, transferer=FakeTransferer(answer=None))
    call = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    taking = session.put_through_task("100", by="Sam", reason="fallback")
    await until(lambda: session.taking_over)
    bridge.tool("end_call")
    await until(lambda: bridge.tool_results)
    assert bridge.tool_results[-1][1]["done"] is False
    hang_up(reader)
    await asyncio.wait_for(call, 3)
    await asyncio.wait({taking}, timeout=2)


async def test_a_line_without_a_trunk_cant_do_it():
    session, reader, _ = build(FakeBridge())
    session.ctx.trunk = ""
    assert await session.put_through_on_request("100", by="Sam", reason="fallback") == "unavailable"


# ------------------------------------------------------------------ the service


async def test_the_service_finds_the_call_and_a_direct_leg_skips_the_question():
    service = TelephonyService(None, None, None, None)
    assert await service.put_through(CALL, "100", "Sam", "fallback") == "not_found"

    consult = service.open_consult(CALL, {}, ask_notes=False, settings={}, direct=True)
    bridged = []
    consult.on_bridge = bridged.append
    started = await service.consult_started({"agi_arg_1": consult.consult_id})
    audio = started["KEEVAH_CONSULT_UUID"]
    assert str(uuid.UUID(audio)) == audio and audio in service._direct_audio
    assert await service.consult_result({"agi_arg_1": consult.consult_id}) == {"KEEVAH_CONSULT_RESULT": "accept"}
    assert bridged == [ConsultResult(ACCEPTED)]
    assert await service.consult_started({"agi_arg_1": consult.consult_id}) == {HANGUP: "1"}  # single use


# ------------------------------------------------------------------ the dashboard


LIVE = "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f61"


@pytest.fixture
def live_call(db, tenant):
    tenant.allow_live_transfer = True
    tenant.ai_fallback_extension = "100"
    db.commit()
    registry.clear()
    registry.upsert(LIVE, tenant.id, caller_id="+971501234567", status="in_progress")
    yield
    registry.clear()


@pytest.fixture
def telephony(monkeypatch):
    calls = []
    answer = {"result": "put_through"}

    async def put_through(call_uuid, extension, *, by, reason, ring_seconds):
        calls.append((call_uuid, extension, by, reason))
        return answer["result"]

    monkeypatch.setattr(telephony_control, "put_through", put_through)
    return calls, answer


def test_an_admin_sends_a_live_call_to_the_fallback(admin_client, db, tenant, live_call, telephony):
    calls, _ = telephony
    resp = admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H)
    assert resp.status_code == 200 and resp.json() == {"result": "put_through", "extension": "100"}
    assert calls[0][:2] == (LIVE, "100") and calls[0][3] == "fallback"
    event = db.query(AuditEvent).filter_by(action="live_call.transferred_to_fallback").one()
    assert event.outcome == "success" and event.details["extension"] == "100"


def test_nobody_answered_is_a_result_not_an_error(admin_client, live_call, telephony):
    _, answer = telephony
    answer["result"] = "no_answer"
    resp = admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H)
    assert resp.status_code == 200 and resp.json()["result"] == "no_answer"
    assert "taken_by" not in registry.active(None)[0]  # someone can try again


def test_off_for_the_organisation(admin_client, db, tenant, live_call, telephony):
    tenant.allow_live_transfer = False
    db.commit()
    resp = admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H)
    assert resp.status_code == 409 and "off for this organisation" in resp.json()["detail"]
    assert telephony[0] == []


def test_no_fallback_extension(admin_client, db, tenant, live_call, telephony):
    tenant.ai_fallback_extension = ""
    db.commit()
    assert admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H).status_code == 409


def test_one_person_at_a_time(admin_client, live_call, telephony):
    registry.claim(LIVE, "Alex Kim")
    resp = admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H)
    assert resp.status_code == 409 and resp.json()["detail"] == "Alex Kim is already putting this call through."
    assert telephony[0] == []


def test_an_ended_call(admin_client, live_call, telephony):
    resp = admin_client.post("/api/live-calls/4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f62/transfer-fallback", headers=H)
    assert resp.status_code == 404


@pytest.mark.parametrize(("result", "code"), [("busy", 409), ("ended", 404), ("unreachable", 503), ("timeout", 502)])
def test_telephony_answers_in_plain_words(admin_client, live_call, telephony, result, code):
    _, answer = telephony
    answer["result"] = result
    resp = admin_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H)
    assert resp.status_code == code and resp.json()["detail"]
    assert "taken_by" not in (registry.active(None) or [{}])[0]


def test_staff_cant(viewer_client, live_call, telephony):
    assert viewer_client.post(f"/api/live-calls/{LIVE}/transfer-fallback", headers=H).status_code == 403


def test_the_setting_is_saved_and_off_by_default(admin_client, tenant):
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["allow_live_transfer"] is False
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"allow_live_transfer": True}, headers=H)
    assert resp.status_code == 200 and resp.json()["allow_live_transfer"] is True
