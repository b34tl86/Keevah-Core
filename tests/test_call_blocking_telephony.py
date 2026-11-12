"""Spam blocking in the telephony service (issue #35): a blocked caller is decided before the AI answers."""
import asyncio
import uuid

import httpx

from telephony.audio import FRAME_BYTES
from telephony.audiosocket import KIND_AUDIO, KIND_HANGUP, KIND_UUID, encode_frame, read_frame
from telephony.backend_client import BackendClient
from telephony.fastagi import HANGUP
from tests.test_service import ENV, Backend, make_service


class Screening(Backend):
    def __init__(self, answer):
        super().__init__()
        self.answer, self.asked = answer, []

    async def screen_call(self, tenant_id, call_uuid, caller_id, caller_name):
        self.asked.append((tenant_id, caller_id))
        return self.answer


async def test_a_blocked_caller_is_hung_up_on_before_the_ai():
    backend = Screening({"blocked": True, "action": "hang_up"})
    service = make_service(backend)
    assert await service.register(ENV) == {HANGUP: "1"}
    assert backend.asked == [(3, "+15550009999")] and service.pending == {}


async def test_a_blocked_caller_can_be_sent_to_the_fallback_extension():
    service = make_service(Screening({"blocked": True, "action": "fallback", "fallback_extension": "200"}))
    assert await service.register(ENV) == {"FALLBACK_EXT": "200"}  # no CALL_UUID: the dialplan rings the fallback
    assert service.pending == {}


async def test_callers_who_arent_blocked_and_failed_screening_go_ahead():
    for answer in ({"blocked": False}, None):
        service = make_service(Screening(answer))
        variables = await service.register(ENV)
        assert "CALL_UUID" in variables
        assert "blocked_message" not in service.pending[variables["CALL_UUID"]].config


async def test_a_test_call_is_never_screened():
    from tests.test_service import ClaimingBackend

    class Both(ClaimingBackend):
        async def screen_call(self, *args):
            raise AssertionError("a test call was screened")

    service = make_service(Both({"ok": True, "reason": None}))
    assert "CALL_UUID" in await service.register({**ENV, "keevah_test": "t" * 32})


async def test_a_blocked_caller_hears_the_message_then_the_call_hangs_up(tmp_path, monkeypatch):
    from telephony import notice

    key = "ab" * 32
    monkeypatch.setattr(notice, "load", lambda k, folder: bytes(FRAME_BYTES * 3) if k == key else None)
    backend = Screening({"blocked": True, "action": "message", "message_key": key})
    bridges = []
    service = make_service(backend, bridges)
    service.notice_dir = tmp_path
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    try:
        call_uuid = (await service.register(ENV))["CALL_UUID"]
        reader, writer = await asyncio.open_connection("127.0.0.1", servers[1].sockets[0].getsockname()[1])
        writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes))
        await writer.drain()
        frames = []
        while (frame := await asyncio.wait_for(read_frame(reader), 3)) is not None:
            frames.append(frame)
        writer.write(encode_frame(KIND_HANGUP))
        writer.close()
    finally:
        for s in servers:
            s.close()
            await s.wait_closed()
    assert [kind for kind, _ in frames] == [KIND_AUDIO] * 3
    assert bridges == [] and backend.ingested == []  # never the AI, and the backend logged the call already
    assert await service.call_ended({"agi_arg_1": call_uuid}) == {"KEEVAH_END": "hangup"}


async def test_the_backend_client_screens_and_lets_calls_through_when_it_cant():
    def answer(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/calls/screen"
        return httpx.Response(200, json={"blocked": True, "action": "hang_up"})

    client = BackendClient("http://backend", "s", http=httpx.AsyncClient(
        base_url="http://backend", transport=httpx.MockTransport(answer)))
    assert await client.screen_call(3, "u" * 36, "+1555", "") == {"blocked": True, "action": "hang_up"}

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = BackendClient("http://backend", "s", http=httpx.AsyncClient(
        base_url="http://backend", transport=httpx.MockTransport(down)))
    assert await client.screen_call(3, "u" * 36, "+1555", "") is None
