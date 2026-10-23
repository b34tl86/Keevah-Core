import asyncio
import struct
from pathlib import Path

import pytest

from backend.services.ami_service import AmiClient, AmiError, check_ami, is_blocked_target
from telephony.warm_transfer import AsteriskTransferer


class FakeAmi:
    """Speaks enough AMI to exercise the client: banner, Login, Ping, Setvar, Redirect, Logoff."""

    def __init__(self, username="nextgen", secret="ami-pass", banner="Asterisk Call Manager/7.0.3", fail=()):
        self.username, self.secret, self.banner, self.fail = username, secret, banner, set(fail)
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
    ok, detail = await check_ami("127.0.0.1", ami.port, "nextgen", "ami-pass", allow_loopback=True)
    assert ok is True and "authenticated" in detail.lower()
    assert [a["Action"] for a in ami.actions] == ["Login", "Ping", "Logoff"]


async def test_check_ami_bad_credentials(ami):
    ok, detail = await check_ami("127.0.0.1", ami.port, "nextgen", "wrong", allow_loopback=True)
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
    async with AmiClient("127.0.0.1", ami.port, "nextgen", "ami-pass") as client:
        with pytest.raises(AmiError):
            await client.action("Setvar", Channel="PJSIP/x", Variable="A", Value="v\r\nAction: Originate")
    assert not any(a.get("Action") == "Originate" for a in ami.actions)


def transferer_for(ami, tmp_path, synthesize=None):
    async def default_synth(text):
        return b"\x10\x00" * 7200  # 0.3 s at 24 kHz

    return AsteriskTransferer(
        lambda: AmiClient("127.0.0.1", ami.port, "nextgen", "ami-pass"),
        synthesize or default_synth, Path(tmp_path),
    )


async def test_redirect_sets_whisper_then_redirects_to_transfer_context(ami, tmp_path):
    transferer = transferer_for(ami, tmp_path)
    assert await transferer.redirect("PJSIP/acme-0001", "1001", "/sounds/ai-whisper/abc") is True
    setvar, redirect = [a for a in ami.actions if a["Action"] in ("Setvar", "Redirect")]
    assert (setvar["Channel"], setvar["Variable"], setvar["Value"]) == ("PJSIP/acme-0001", "AI_WHISPER", "/sounds/ai-whisper/abc")
    assert (redirect["Channel"], redirect["Context"], redirect["Exten"], redirect["Priority"]) == ("PJSIP/acme-0001", "ai-transfer", "1001", "1")


async def test_redirect_failure_returns_false(tmp_path):
    server = FakeAmi(fail={"Redirect"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).redirect("PJSIP/acme-0001", "1001", None) is False
    await server.stop()


async def test_redirect_without_channel_is_refused(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("", "1001", None) is False


async def test_prepare_whisper_writes_8khz_sln(tmp_path, ami):
    path = await transferer_for(ami, tmp_path).prepare_whisper("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "Call from John")
    sln = Path(path + ".sln")
    assert sln.parent == Path(tmp_path)
    size = sln.stat().st_size
    assert abs(size - 4800) <= 4  # 0.3 s at 8 kHz, 16-bit
    assert struct.unpack("<h", sln.read_bytes()[100:102])[0] != 0


async def test_prepare_whisper_without_audio_returns_none(tmp_path, ami):
    async def silent(text):
        return b""

    assert await transferer_for(ami, tmp_path, silent).prepare_whisper("4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "x") is None
