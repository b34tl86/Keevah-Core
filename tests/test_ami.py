import asyncio
import struct
from pathlib import Path

import pytest

from backend.services.ami_service import AmiClient, AmiError, check_ami, is_blocked_target
from telephony.warm_transfer import AsteriskTransferer


class FakeAmi:
    """Speaks enough AMI to exercise the client: banner, Login, Ping, Setvar, Redirect, Logoff."""

    def __init__(self, username="keevah", secret="ami-pass", banner="Asterisk Call Manager/7.0.3", fail=(), delays=None):
        self.username, self.secret, self.banner, self.fail = username, secret, banner, set(fail)
        self.delays = delays or {}
        self.actions: list[dict] = []
        self.server = None

    async def start(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def stop(self):
        self.server.close()
        await self.server.wait_closed()

    async def _handle(self, reader, writer):
        writer.write(f"{self.banner}\r\n".encode())
        authed = False
        try:
            while True:
                msg = {}
                while (line := (await reader.readline()).decode().rstrip("\r\n")):
                    key, _, value = line.partition(": ")
                    msg[key] = value
                if not msg:
                    break
                self.actions.append(msg)
                action, aid = msg.get("Action"), msg.get("ActionID", "")
                await asyncio.sleep(self.delays.get(action, 0))  # e.g. a synchronous Originate ringing
                # An unsolicited event first: the client must skip it.
                writer.write(b"Event: FullyBooted\r\nPrivilege: system,all\r\n\r\n")
                if action == "Login":
                    authed = msg.get("Username") == self.username and msg.get("Secret") == self.secret
                    status = "Success" if authed else "Error"
                    writer.write(f"Response: {status}\r\nActionID: {aid}\r\nMessage: x\r\n\r\n".encode())
                elif action == "Logoff":
                    writer.write(f"Response: Goodbye\r\nActionID: {aid}\r\n\r\n".encode())
                    await writer.drain()
                    break
                elif not authed or action in self.fail:
                    writer.write(f"Response: Error\r\nActionID: {aid}\r\nMessage: Failed\r\n\r\n".encode())
                else:
                    writer.write(f"Response: Success\r\nActionID: {aid}\r\nPing: Pong\r\n\r\n".encode())
                await writer.drain()
        finally:
            writer.close()


@pytest.fixture
async def ami():
    server = FakeAmi()
    port = await server.start()
    server.port = port
    yield server
    await server.stop()


async def test_check_ami_success(ami):
    ok, detail = await check_ami("127.0.0.1", ami.port, "keevah", "ami-pass", allow_loopback=True)
    assert ok is True and "authenticated" in detail.lower()
    assert [a["Action"] for a in ami.actions] == ["Login", "Ping", "Logoff"]


async def test_check_ami_bad_credentials(ami):
    ok, detail = await check_ami("127.0.0.1", ami.port, "keevah", "wrong", allow_loopback=True)
    assert ok is False and detail == "Authentication failed"


async def test_check_ami_connection_refused():
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    ok, detail = await check_ami("127.0.0.1", port, "u", "p", allow_loopback=True, timeout=1)
    assert ok is False and "connect" in detail.lower()


async def test_check_ami_rejects_non_ami_services_without_echoing_them():
    server = FakeAmi(banner="HTTP/1.1 400 Bad Request secret-internal-banner")
    port = await server.start()
    ok, detail = await check_ami("127.0.0.1", port, "u", "p", allow_loopback=True, timeout=1)
    await server.stop()
    assert ok is False and "not an asterisk" in detail.lower()
    assert "secret-internal-banner" not in detail


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "169.254.169.254", "0.0.0.0"])
def test_blocked_targets(host):
    assert is_blocked_target(host) is True


@pytest.mark.parametrize("host", ["10.0.0.5", "192.168.1.20", "172.16.4.4"])
def test_private_lan_pbx_allowed(host):
    assert is_blocked_target(host) is False


async def test_check_ami_refuses_blocked_target():
    ok, detail = await check_ami("127.0.0.1", 5038, "u", "p")
    assert ok is False and "not allowed" in detail.lower()


async def test_action_refuses_header_injection(ami):
    async with AmiClient("127.0.0.1", ami.port, "keevah", "ami-pass") as client:
        with pytest.raises(AmiError):
            await client.action("Setvar", Channel="PJSIP/x", Variable="A", Value="v\r\nAction: Originate")
    assert not any(a.get("Action") == "Originate" for a in ami.actions)


def transferer_for(ami, tmp_path, synthesize=None, client_timeout=5.0, ring_timeout=25):
    async def default_synth(text, voice=None, model=None):
        return b"\x10\x00" * 7200  # 0.3 s at 24 kHz

    return AsteriskTransferer(
        lambda: AmiClient("127.0.0.1", ami.port, "keevah", "ami-pass", timeout=client_timeout),
        synthesize or default_synth, Path(tmp_path), ring_timeout=ring_timeout,
    )


async def test_connect_agent_originates_agent_leg_and_reports_answer(ami, tmp_path):
    answered = []
    ok = await transferer_for(ami, tmp_path).connect_agent(
        "PJSIP/acme-pbx-0001", "acme-pbx", "1001", "/sounds/ai-whisper/abc", "John Doe", lambda: answered.append(True))
    assert ok is True and answered == [True]
    (originate,) = [a for a in ami.actions if a["Action"] == "Originate"]
    assert originate["Channel"] == "PJSIP/1001@acme-pbx"
    assert (originate["Context"], originate["Exten"], originate["Priority"]) == ("ai-agent-leg", "s", "1")
    assert originate["Timeout"] == "25000"
    assert originate["Variable"] == "AI_WHISPER=/sounds/ai-whisper/abc,AI_CALLER_CHANNEL=PJSIP/acme-pbx-0001"
    assert "John Doe" in originate["CallerID"]
    assert originate.get("Async", "false").lower() != "true"  # synchronous: the reply means "agent answered"


async def test_connect_agent_waits_longer_than_the_normal_ami_timeout(tmp_path):
    server = FakeAmi(delays={"Originate": 0.3})  # agent takes a while to pick up
    server.port = await server.start()
    transferer = transferer_for(server, tmp_path, client_timeout=0.1, ring_timeout=1)
    assert await transferer.connect_agent("PJSIP/a-1", "acme-pbx", "1001", None, "x", lambda: None) is True
    await server.stop()


async def test_connect_agent_no_answer(tmp_path):
    server = FakeAmi(fail={"Originate"})
    server.port = await server.start()
    answered = []
    ok = await transferer_for(server, tmp_path).connect_agent("PJSIP/a-1", "acme-pbx", "1001", None, "x", lambda: answered.append(1))
    assert ok is False and answered == []
    await server.stop()


@pytest.mark.parametrize("channel,trunk", [("", "acme-pbx"), ("PJSIP/a-1,EVIL=1", "acme-pbx"), ("PJSIP/a-1", "acme pbx")])
async def test_connect_agent_refuses_unsafe_or_missing_values(ami, tmp_path, channel, trunk):
    assert await transferer_for(ami, tmp_path).connect_agent(channel, trunk, "1001", None, "x", lambda: None) is False
    assert not any(a["Action"] == "Originate" for a in ami.actions)


async def test_blind_redirect_goes_to_fallback_context(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("PJSIP/acme-0001", "100") is True
    (redirect,) = [a for a in ami.actions if a["Action"] == "Redirect"]
    assert (redirect["Channel"], redirect["Context"], redirect["Exten"], redirect["Priority"]) == ("PJSIP/acme-0001", "ai-transfer", "100", "1")


async def test_redirect_failure_returns_false(tmp_path):
    server = FakeAmi(fail={"Redirect"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).redirect("PJSIP/acme-0001", "1001") is False
    await server.stop()


async def test_redirect_without_channel_is_refused(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("", "1001") is False


def test_example_manager_conf_grants_what_transfers_need():
    """Originate needs the 'originate' class and Redirect needs 'call'; without them every transfer fails."""
    conf = (Path(__file__).parent.parent / "asterisk" / "manager.conf.example").read_text()
    write = next(line for line in conf.splitlines() if line.strip().startswith("write"))
    classes = {c.strip() for c in write.split("=", 1)[1].split(";")[0].split(",")}
    assert {"call", "originate"} <= classes


def test_example_dialplan_matches_single_digit_extensions():
    """Review I6: `_X.` needs 2+ characters, so operator extension "0" would hang the caller up."""
    dialplan = (Path(__file__).parent.parent / "asterisk" / "extensions.conf.example").read_text()
    assert "_X." not in dialplan
    assert "[ai-agent-leg]" in dialplan and "Bridge(${AI_CALLER_CHANNEL})" in dialplan
    assert "${TENANT_ID},${TENANT_TRUNK}" in dialplan  # trunk reaches the telephony service as AGI arg 2


async def test_prepare_whisper_writes_8khz_sln(tmp_path, ami):
    path = await transferer_for(ami, tmp_path).prepare_whisper("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "Call from John")
    sln = Path(path + ".sln")
    assert sln.parent == Path(tmp_path)
    size = sln.stat().st_size
    assert abs(size - 4800) <= 4  # 0.3 s at 8 kHz, 16-bit
    assert struct.unpack("<h", sln.read_bytes()[100:102])[0] != 0


async def test_prepare_whisper_speaks_in_the_given_voice(tmp_path, ami):
    voices = []

    async def synth(text, voice=None, model=None):
        voices.append(voice)
        return b"\x10\x00" * 2400

    await transferer_for(ami, tmp_path, synth).prepare_whisper(
        "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "Call from John", voice="Kore")
    assert voices == ["Kore"]


async def test_prepare_whisper_without_audio_returns_none(tmp_path, ami):
    async def silent(text, voice=None, model=None):
        return b""

    assert await transferer_for(ami, tmp_path, silent).prepare_whisper("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "x") is None


async def test_cold_transfer_sets_the_cold_variable_then_redirects_to_ai_transfer(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).cold_transfer("PJSIP/acme-0001", "1001") is True
    actions = [a for a in ami.actions if a["Action"] in ("Setvar", "Redirect")]
    assert [a["Action"] for a in actions] == ["Setvar", "Redirect"]
    setvar, redirect = actions
    assert (setvar["Channel"], setvar["Variable"], setvar["Value"]) == ("PJSIP/acme-0001", "AI_TRANSFER_COLD", "1")
    assert (redirect["Channel"], redirect["Context"], redirect["Exten"], redirect["Priority"]) == (
        "PJSIP/acme-0001", "ai-transfer", "1001", "1")


async def test_cold_transfer_still_redirects_when_setvar_fails(tmp_path):
    server = FakeAmi(fail={"Setvar"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).cold_transfer("PJSIP/a-1", "1001") is True
    assert [a["Action"] for a in server.actions if a["Action"] in ("Setvar", "Redirect")] == ["Setvar", "Redirect"]
    await server.stop()


async def test_fallback_redirect_does_not_set_the_cold_variable(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("PJSIP/acme-0001", "100") is True
    assert not any(a["Action"] == "Setvar" for a in ami.actions)


async def test_cold_transfer_failure_or_unsafe_values_return_false(tmp_path, ami):
    assert await transferer_for(ami, tmp_path).cold_transfer("", "1001") is False
    assert await transferer_for(ami, tmp_path).cold_transfer("PJSIP/a-1", "10,01") is False
    assert not any(a["Action"] in ("Redirect", "Setvar") for a in ami.actions)
    server = FakeAmi(fail={"Redirect"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).cold_transfer("PJSIP/a-1", "1001") is False
    await server.stop()


def test_example_dialplan_dials_cold_transfers_without_a_time_limit():
    dialplan = (Path(__file__).parent.parent / "asterisk" / "extensions.conf.example").read_text()
    assert "[ai-transfer-cold]" not in dialplan
    block = dialplan.split("\n[ai-transfer]\n")[1].split("\n[")[0]
    assert 'Dial(PJSIP/${EXTEN}@${TENANT_TRUNK},${IF($["${AI_TRANSFER_COLD}" = "1"]?:30)},m)' in block


async def test_cold_transfer_clears_the_cold_variable_when_the_redirect_fails(tmp_path):
    """Left set, a later press 0 or fallback redirect of the same channel would ring with no time limit."""
    server = FakeAmi(fail={"Redirect"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).cold_transfer("PJSIP/a-1", "1001") is False
    setvars = [(a["Channel"], a["Variable"], a["Value"]) for a in server.actions if a["Action"] == "Setvar"]
    assert setvars == [("PJSIP/a-1", "AI_TRANSFER_COLD", "1"), ("PJSIP/a-1", "AI_TRANSFER_COLD", "")]
    await server.stop()

    # Nothing was set, so there is nothing to clear.
    server = FakeAmi(fail={"Setvar", "Redirect"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).cold_transfer("PJSIP/a-1", "1001") is False
    assert [a["Value"] for a in server.actions if a["Action"] == "Setvar"] == ["1"]
    await server.stop()
