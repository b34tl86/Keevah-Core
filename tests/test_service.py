import asyncio
import uuid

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

    async def get_config(self, tenant_id):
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
