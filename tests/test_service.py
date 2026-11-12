import asyncio
import uuid

import pytest

from telephony.audiosocket import KIND_HANGUP, KIND_UUID, encode_frame
from telephony.call_session import Timing
from telephony.service import TelephonyService
from tests.test_call_session import FakeBridge, FakeTransferer

FAST = Timing(frame_interval=0.005, speech_start_timeout=0.05, drain_idle=0.03, drain_max=1.0, max_call=5.0)
CONFIG = {"tenant_id": 3, "tenant_name": "Acme", "ai_persona_prompt": "Be kind.",
          "ai_fallback_extension": "100", "department_extensions": {}}
ENV = {"agi_arg_1": "3", "agi_arg_2": "acme-pbx", "agi_callerid": "+15550009999", "agi_channel": "PJSIP/acme-00000042"}


class Backend:
    def __init__(self, config=CONFIG):
        self.config = config
        self.live, self.ingested = [], []

    async def get_config(self, tenant_id, caller=None):
        return self.config if self.config and tenant_id == self.config["tenant_id"] else None

    async def post_live(self, update):
        self.live.append(update)

    async def ingest(self, tenant_id, payload):
        self.ingested.append((tenant_id, payload))
        return True


async def no_summary(transcripts, info):
    return None, []


def make_service(backend=None, bridges=None):
    bridges = bridges if bridges is not None else []

    def bridge_factory(config):
        bridge = FakeBridge()
        bridges.append((config, bridge))
        return bridge

    return TelephonyService(backend or Backend(), bridge_factory, FakeTransferer(), no_summary, timing=FAST)


async def test_register_creates_pending_call():
    service = make_service()
    variables = await service.register(ENV)
    call_uuid = variables["CALL_UUID"]
    assert str(uuid.UUID(call_uuid)) == call_uuid
    assert variables["FALLBACK_EXT"] == "100"  # dashboard setting overrides the dialplan default
    ctx = service.pending[call_uuid]
    assert (ctx.tenant_id, ctx.caller_id, ctx.channel, ctx.trunk) == (3, "+15550009999", "PJSIP/acme-00000042", "acme-pbx")
    assert ctx.config["tenant_name"] == "Acme"


async def test_register_drops_unsafe_trunk_name():
    service = make_service()
    call_uuid = (await service.register({**ENV, "agi_arg_2": "acme,EVIL=1"}))["CALL_UUID"]
    assert service.pending[call_uuid].trunk == ""  # calls still work; transfers are refused


async def test_register_rejects_bad_tenant_argument_or_unknown_tenant():
    service = make_service()
    assert await service.register({**ENV, "agi_arg_1": "abc"}) == {}
    assert await service.register({**ENV, "agi_arg_1": "99"}) == {}
    assert service.pending == {}


async def test_audiosocket_connection_runs_registered_call_end_to_end():
    backend = Backend()
    bridges = []
    service = make_service(backend, bridges)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    audio_port = servers[1].sockets[0].getsockname()[1]
    call_uuid = (await service.register(ENV))["CALL_UUID"]

    reader, writer = await asyncio.open_connection("127.0.0.1", audio_port)
    writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes) + encode_frame(KIND_HANGUP))
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), 3) == b""  # server hangs up after the call
    writer.close()
    for s in servers:
        s.close()
        await s.wait_closed()

    (config, _bridge), = bridges
    assert config["tenant_name"] == "Acme"
    assert config["caller_number"] == "+15550009999"  # so the AI can offer it for callbacks
    ((tenant_id, payload),) = backend.ingested
    assert tenant_id == 3 and payload["call_uuid"] == call_uuid
    assert call_uuid not in service.pending


async def test_shutdown_hands_live_calls_to_the_operator_and_keeps_their_records():
    """Review I4: a deploy/restart must not drop callers or their call records."""
    backend = Backend()
    transferer = FakeTransferer()
    service = TelephonyService(backend, lambda config: FakeBridge(), transferer, no_summary, timing=FAST)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    audio_port = servers[1].sockets[0].getsockname()[1]
    call_uuid = (await service.register(ENV))["CALL_UUID"]
    reader, writer = await asyncio.open_connection("127.0.0.1", audio_port)
    writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes))
    await writer.drain()
    await asyncio.sleep(0.1)  # the call is now in progress and would never end on its own

    await asyncio.wait_for(service.shutdown(servers, grace=0.1), 3)

    assert transferer.redirects == [("PJSIP/acme-00000042", "100")]
    ((_, payload),) = backend.ingested
    assert payload["call_uuid"] == call_uuid and payload["disposition"] == "transferred"
    writer.close()


async def agi(port: int, path: str, *args: str, test_token: str | None = None) -> list[str]:
    """Ask the service's FastAGI listener what Asterisk would; returns the AGI commands it sends. `test_token` is the
    channel's KEEVAH_TEST (set by a test call's Originate)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    env = [f"agi_request: agi://127.0.0.1:{port}{path}", *(f"agi_arg_{i}: {a}" for i, a in enumerate(args, 1)),
           f"agi_channel: {ENV['agi_channel']}", f"agi_callerid: {ENV['agi_callerid']}"]
    writer.write(("\n".join(env) + "\n\n").encode())
    await writer.drain()
    commands = []
    while line := await asyncio.wait_for(reader.readline(), 2):
        commands.append(line.decode().strip())
        if commands[-1] == "GET VARIABLE KEEVAH_TEST":
            writer.write(f"200 result=1 ({test_token})\n".encode() if test_token else b"200 result=0\n")
        else:
            writer.write(b"200 result=1\n")
        await writer.drain()
    writer.close()
    return commands


async def start_call(service, servers, bridges):
    """Register a call over FastAGI and open its AudioSocket, as Asterisk would. Returns (uuid, bridge, socket)."""
    agi_port, audio_port = (s.sockets[0].getsockname()[1] for s in servers)
    commands = await agi(agi_port, "/session", "3", "acme-pbx")
    call_uuid = next(c for c in commands if c.startswith("SET VARIABLE CALL_UUID")).split('"')[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", audio_port)
    writer.write(encode_frame(KIND_UUID, uuid.UUID(call_uuid).bytes))
    await writer.drain()
    for _ in range(100):
        if bridges:
            break
        await asyncio.sleep(0.01)
    return call_uuid, bridges[-1][1], (reader, writer)


async def stop(servers):
    for s in servers:
        s.close()
        await s.wait_closed()


async def test_the_dialplan_hears_when_the_ai_hung_up_on_purpose():
    bridges = []
    service = make_service(bridges=bridges)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    call_uuid, bridge, (reader, writer) = await start_call(service, servers, bridges)
    bridge.tool("end_call")
    assert await asyncio.wait_for(reader.read(), 3) == b""  # AudioSocket() returns in the dialplan
    agi_port = servers[0].sockets[0].getsockname()[1]
    assert await agi(agi_port, "/ended", call_uuid) == ['SET VARIABLE KEEVAH_END "hangup"']  # -> Hangup()
    writer.close()
    await stop(servers)


async def test_a_call_whose_audio_connection_broke_is_left_to_the_fallback():
    bridges = []
    service = make_service(bridges=bridges)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    call_uuid, _bridge, (_reader, writer) = await start_call(service, servers, bridges)
    writer.close()  # the connection ends without the AI deciding to hang up
    await asyncio.sleep(0.2)
    agi_port = servers[0].sockets[0].getsockname()[1]
    assert await agi(agi_port, "/ended", call_uuid) == []  # no KEEVAH_END: the dialplan rings the fallback
    await stop(servers)


async def test_calls_the_service_never_saw_end_are_left_to_the_fallback():
    # e.g. the service crashed and restarted mid-call: the new process knows nothing about it.
    service = make_service()
    assert await service.call_ended({"agi_arg_1": str(uuid.uuid4())}) == {}
    assert await service.call_ended({"agi_arg_1": "not-a-uuid"}) == {}
    assert await service.call_ended({}) == {}


async def test_shutdown_keeps_answering_the_dialplan_until_its_calls_have_finished():
    bridges = []
    service = make_service(bridges=bridges)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    agi_port = servers[0].sockets[0].getsockname()[1]
    call_uuid, bridge, (reader, writer) = await start_call(service, servers, bridges)
    stopping = asyncio.create_task(service.shutdown(servers, grace=1.0))
    await asyncio.sleep(0.05)
    assert await agi(agi_port, "/session", "3", "acme-pbx") == ["GET VARIABLE KEEVAH_TEST"]  # straight to the fallback
    bridge.tool("end_call")  # a call in progress finishes normally during the grace period
    assert await asyncio.wait_for(reader.read(), 3) == b""
    assert await agi(agi_port, "/ended", call_uuid) == ['SET VARIABLE KEEVAH_END "hangup"']
    await asyncio.wait_for(stopping, 3)
    writer.close()
    try:
        await asyncio.open_connection("127.0.0.1", agi_port)
    except OSError:
        pass
    else:
        raise AssertionError("FastAGI should be closed once shutdown has finished")


def test_example_dialplan_sends_the_caller_to_a_person_when_the_ai_connection_breaks():
    """A crashed telephony service made AudioSocket() fail, which ended the dialplan and hung up on the caller."""
    from pathlib import Path

    from telephony.fastagi import ENDED_PATH

    text = (Path(__file__).parent.parent / "asterisk" / "extensions.conf.example").read_text()
    lines = [line.split(";")[0].strip() for line in text.splitlines()]
    context = lines[lines.index("[from-acme]"):]
    context = context[:next(i for i, line in enumerate(context[1:], 1) if line.startswith("["))]
    steps = [line.split("=>", 1)[1].strip() for line in context if line.startswith(("exten", "same"))]
    audio = next(i for i, s in enumerate(steps) if "AudioSocket(" in s)
    assert steps[audio] == "n,TryExec(AudioSocket(${CALL_UUID},${NG_AUDIOSOCKET}))"  # returns even if it fails
    assert steps[audio + 1] == "n,AGI(${NG_FASTAGI_ENDED},${CALL_UUID})"
    assert f"NG_FASTAGI_ENDED=agi://127.0.0.1:4573{ENDED_PATH}" in lines
    assert steps[audio + 2] == 'n,GotoIf($["${KEEVAH_END}" = "hangup"]?done)'
    assert steps[audio + 3].startswith("n(fallback),") and steps[audio + 4].startswith("n,Dial(")
    assert steps[audio + 5] == "n(done),Hangup()"


async def test_unknown_call_uuid_is_dropped():
    backend = Backend()
    service = make_service(backend)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    audio_port = servers[1].sockets[0].getsockname()[1]
    reader, writer = await asyncio.open_connection("127.0.0.1", audio_port)
    writer.write(encode_frame(KIND_UUID, uuid.uuid4().bytes))
    await writer.drain()
    assert await asyncio.wait_for(reader.read(), 3) == b""
    writer.close()
    for s in servers:
        s.close()
        await s.wait_closed()
    assert backend.ingested == []


# ------------------------------------------------------------------ test calls

TEST_TOKEN = "q3Jz8x-Tn_4bYw2LkPa9sVd0eRf7GhUc1MiNo5Xy6Zt"


class ClaimingBackend(Backend):
    """The backend's answers to a test call's claims, in turn (the last one repeats): {"ok": ..., "reason": ...},
    or None when it can't be reached."""

    def __init__(self, *answers):
        super().__init__()
        self.answers, self.claims = list(answers), []

    async def claim_test_call(self, token, tenant_id, call_uuid):
        self.claims.append((token, tenant_id, call_uuid))
        return self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]


@pytest.fixture(autouse=True)
def _no_claim_retry_pause(monkeypatch):
    from telephony import service as service_module

    monkeypatch.setattr(service_module, "CLAIM_RETRY_SECONDS", 0, raising=False)


async def test_refused_claim_hangs_up(caplog):
    caplog.set_level("INFO")
    backend = ClaimingBackend({"ok": False, "reason": "This line is set up for another organisation."})
    service = make_service(backend)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    agi_port = servers[0].sockets[0].getsockname()[1]
    commands = await agi(agi_port, "/session", "3", "acme-pbx", test_token=TEST_TOKEN)
    await stop(servers)

    assert commands == ["GET VARIABLE KEEVAH_TEST", "HANGUP"]  # no CALL_UUID: the dialplan never reaches the AI
    assert service.pending == {}
    ((token, tenant_id, call_uuid),) = backend.claims
    assert (token, tenant_id) == (TEST_TOKEN, 3) and str(uuid.UUID(call_uuid)) == call_uuid
    assert "another organisation" in caplog.text and TEST_TOKEN not in caplog.text
    assert await service.register({**ENV, "keevah_test": TEST_TOKEN}) == {"_hangup": "1"}


async def test_claimed_test_call_runs_like_any_call(caplog):
    caplog.set_level("INFO")
    backend = ClaimingBackend({"ok": True, "reason": None})
    service = make_service(backend)
    variables = await service.register({**ENV, "keevah_test": TEST_TOKEN})
    assert variables["CALL_UUID"] in service.pending and variables["FALLBACK_EXT"] == "100"
    assert backend.claims == [(TEST_TOKEN, 3, variables["CALL_UUID"])]
    await service.register(ENV)  # an ordinary call claims nothing
    assert len(backend.claims) == 1
    assert TEST_TOKEN not in caplog.text


async def test_claim_unreachable_twice_hangs_up(caplog):
    """A test call whose line can't be confirmed must not reach a receptionist: its route might be another
    organisation's."""
    caplog.set_level("INFO")
    backend = ClaimingBackend(None)
    service = make_service(backend)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    agi_port = servers[0].sockets[0].getsockname()[1]
    commands = await agi(agi_port, "/session", "3", "acme-pbx", test_token=TEST_TOKEN)
    await stop(servers)

    assert commands == ["GET VARIABLE KEEVAH_TEST", "HANGUP"]
    assert service.pending == {}  # no session registered
    (first, second) = backend.claims
    assert first == second and first[:2] == (TEST_TOKEN, 3)  # asked again for the same call
    assert "couldn't confirm" in caplog.text.lower() and TEST_TOKEN not in caplog.text


async def test_claim_that_fails_once_then_succeeds_is_a_normal_test_call(caplog):
    caplog.set_level("INFO")
    backend = ClaimingBackend(None, {"ok": True, "reason": None})
    service = make_service(backend)
    variables = await service.register({**ENV, "keevah_test": TEST_TOKEN})
    assert variables["CALL_UUID"] in service.pending and variables["FALLBACK_EXT"] == "100"
    assert backend.claims == [(TEST_TOKEN, 3, variables["CALL_UUID"])] * 2
    assert TEST_TOKEN not in caplog.text


async def test_a_call_without_a_token_claims_nothing():
    backend = ClaimingBackend(None)  # would hang up a test call
    service = make_service(backend)
    servers = await service.start("127.0.0.1", 0, "127.0.0.1", 0)
    agi_port = servers[0].sockets[0].getsockname()[1]
    commands = await agi(agi_port, "/session", "3", "acme-pbx")
    await stop(servers)
    assert commands[0] == "GET VARIABLE KEEVAH_TEST" and commands[1].startswith("SET VARIABLE CALL_UUID")
    assert backend.claims == [] and len(service.pending) == 1


class DownBackend(ClaimingBackend):
    """The backend can't be reached at all: no config, no claim."""

    def __init__(self):
        super().__init__(None)
        self.config_asked = 0

    async def get_config(self, tenant_id, caller=None):  # None: no config
        self.config_asked += 1


async def test_test_call_never_falls_back_before_its_line_is_confirmed():
    """The dialplan's fallback rings the fallback extension of whichever organisation's route ran: an unconfirmed
    test call must be hung up instead. Ordinary calls keep their fallback."""
    token_env = {**ENV, "keevah_test": TEST_TOKEN}
    down = DownBackend()
    assert await make_service(down).register(token_env) == {"_hangup": "1"}  # the claim comes before the config
    assert len(down.claims) == 2 and down.config_asked == 0
    assert await make_service(DownBackend()).register(ENV) == {}  # ordinary call: the fallback, as before

    service = make_service(ClaimingBackend({"ok": True, "reason": None}))
    assert await service.register({**token_env, "agi_arg_1": "abc"}) == {"_hangup": "1"}
    assert await service.register({**ENV, "agi_arg_1": "abc"}) == {}
    service._stopping = True
    assert await service.register(token_env) == {"_hangup": "1"}
    assert await service.register(ENV) == {}

    # A confirmed test call whose config can't be fetched goes to its own organisation's fallback, like any call.
    confirmed = ClaimingBackend({"ok": True, "reason": None})
    confirmed.config = None
    assert await make_service(confirmed).register(token_env) == {}
    assert len(confirmed.claims) == 1
