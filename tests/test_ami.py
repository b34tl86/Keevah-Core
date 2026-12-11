import asyncio
import logging
import time
import uuid
from pathlib import Path

import pytest

from backend.services.ami_service import AmiClient, AmiError, check_ami, is_blocked_target
from telephony.warm_transfer import AsteriskTransferer


class FakeAmi:
    """Speaks enough AMI to exercise the client: banner, Login, Ping, Setvar, Redirect, Logoff."""

    def __init__(self, username="keevah", secret="ami-pass", banner="Asterisk Call Manager/7.0.3", fail=(), delays=None,
                 lists=None, errors=None):
        self.username, self.secret, self.banner, self.fail = username, secret, banner, set(fail)
        self.delays = delays or {}
        self.lists = lists or {}  # action -> its events, answered as an event list (ConfbridgeList)
        self.errors = errors or {}  # action -> the Message of its "Response: Error"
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
                elif authed and action in self.errors:
                    writer.write(f"Response: Error\r\nActionID: {aid}\r\nMessage: {self.errors[action]}\r\n\r\n".encode())
                elif authed and action in self.lists:
                    writer.write(f"Response: Success\r\nActionID: {aid}\r\nEventList: start\r\n\r\n".encode())
                    for event in self.lists[action]:
                        body = "".join(f"{k}: {v}\r\n" for k, v in event.items())
                        writer.write(f"Event: {action}Item\r\nActionID: {aid}\r\n{body}\r\n".encode())
                    writer.write(f"Event: {action}Complete\r\nActionID: {aid}\r\nEventList: Complete\r\n\r\n".encode())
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


def transferer_for(ami, tmp_path=None, client_timeout=5.0, ring_timeout=25):
    return AsteriskTransferer(
        lambda: AmiClient("127.0.0.1", ami.port, "keevah", "ami-pass", timeout=client_timeout), ring_timeout=ring_timeout,
    )


CONSULT_ID = "Zq3Jz8xTn_4bYw2LkPa9-w"  # secrets.token_urlsafe(16)


async def test_start_consult_originates_into_keevah_consult_and_reports_answer(ami, tmp_path):
    ok = await transferer_for(ami, tmp_path).start_consult("PJSIP/acme-pbx-0001", "acme-pbx", "1001", CONSULT_ID,
                                                           "John Doe")
    assert ok is True
    (originate,) = [a for a in ami.actions if a["Action"] == "Originate"]
    assert originate["Channel"] == "PJSIP/1001@acme-pbx"
    assert (originate["Context"], originate["Exten"], originate["Priority"]) == ("keevah-consult", "s", "1")
    assert originate["Timeout"] == "25000"
    assert originate["Variable"] == f"KEEVAH_CONSULT_ID={CONSULT_ID},AI_CALLER_CHANNEL=PJSIP/acme-pbx-0001"
    assert "John Doe" in originate["CallerID"]
    assert originate.get("Async", "false").lower() != "true"  # synchronous: the reply means "they answered"
    assert str(uuid.UUID(originate["ChannelId"])) == originate["ChannelId"]  # the leg's own id, to hang it up by
    assert not any(a["Action"] == "Hangup" for a in ami.actions)  # answered: their leg is the consult's to end


async def until_seen(server, action, timeout=3.0):
    deadline = time.monotonic() + timeout
    while not any(a["Action"] == action for a in server.actions):
        assert time.monotonic() < deadline, f"no {action}"
        await asyncio.sleep(0.005)


@pytest.mark.parametrize("hangup_fails", [False, True])
async def test_a_consult_given_up_while_ringing_hangs_the_colleagues_phone_up(tmp_path, caplog, hangup_fails):
    """The caller hangs up or presses 0 while the colleague's phone rings: Keevah stops waiting (the call cancels
    start_consult), and the ringing leg is hung up by the ChannelId it was originated with, so it doesn't ring on for
    nobody. Best effort: a Hangup that fails is logged, never raised."""
    server = FakeAmi(delays={"Originate": 0.5}, fail={"Hangup"} if hangup_fails else ())  # still ringing
    server.port = await server.start()
    caplog.set_level(logging.INFO, "telephony.warm_transfer")
    first = asyncio.create_task(transferer_for(server, tmp_path).start_consult("PJSIP/a-1", "acme-pbx", "1001",
                                                                                CONSULT_ID, "x"))
    await until_seen(server, "Originate")
    first.cancel()
    with pytest.raises(asyncio.CancelledError):
        await first
    await until_seen(server, "Hangup")
    (originate,) = [a for a in server.actions if a["Action"] == "Originate"]
    (hangup,) = [a for a in server.actions if a["Action"] == "Hangup"]
    assert hangup["Channel"] == originate["ChannelId"]
    deadline = time.monotonic() + 3
    while "1001" not in caplog.text:
        assert time.monotonic() < deadline
        await asyncio.sleep(0.005)
    assert ("Couldn't stop extension 1001 ringing" in caplog.text) is hangup_fails
    await server.stop()


async def test_start_consult_rings_for_the_organisations_ring_time(tmp_path):
    server = FakeAmi(delays={"Originate": 0.3})  # the colleague takes a while to pick up
    server.port = await server.start()
    transferer = transferer_for(server, tmp_path, client_timeout=0.1, ring_timeout=1)
    assert await transferer.start_consult("PJSIP/a-1", "acme-pbx", "1001", CONSULT_ID, "x") is True
    assert await transferer.start_consult("PJSIP/a-1", "acme-pbx", "1001", CONSULT_ID, "x", ring_timeout=7) is True
    assert [a["Timeout"] for a in server.actions if a["Action"] == "Originate"] == ["1000", "7000"]
    await server.stop()


async def test_start_consult_no_answer(tmp_path):
    server = FakeAmi(fail={"Originate"})  # no answer, or Asterisk refused the Originate
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).start_consult("PJSIP/a-1", "acme-pbx", "1001", CONSULT_ID, "x") \
        is False
    await server.stop()


@pytest.mark.parametrize("channel,trunk,extension,consult_id", [
    ("", "acme-pbx", "1001", CONSULT_ID), ("PJSIP/a-1,EVIL=1", "acme-pbx", "1001", CONSULT_ID),
    ("PJSIP/a-1", "acme pbx", "1001", CONSULT_ID), ("PJSIP/a-1", "acme-pbx", "10,01", CONSULT_ID),
    ("PJSIP/a-1", "acme-pbx", "1001", ""), ("PJSIP/a-1", "acme-pbx", "1001", "id,AI_CALLER_CHANNEL=PJSIP/x")])
async def test_start_consult_refuses_unsafe_or_missing_values(ami, tmp_path, channel, trunk, extension, consult_id):
    assert await transferer_for(ami, tmp_path).start_consult(channel, trunk, extension, consult_id, "x") is False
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
    assert "[keevah-consult]" in dialplan and "Bridge(${AI_CALLER_CHANNEL},x)" in dialplan  # x: hung up when the colleague hangs up first
    assert "[ai-agent-leg]" not in dialplan and "AI_WHISPER" not in dialplan  # the recorded whisper is gone
    assert "${TENANT_ID},${TENANT_TRUNK}" in dialplan  # trunk reaches the telephony service as AGI arg 2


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
    assert 'Dial(PJSIP/${EXTEN}@${TENANT_TRUNK},${IF($["${AI_TRANSFER_COLD}" = "1"]?:30)},${KEEVAH_WAIT})' in block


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


async def test_a_warm_transfer_marks_the_caller_to_hang_up_after_the_bridge(ami, tmp_path):
    """When the colleague hangs up first, Asterisk puts the caller back in [from-…] after AudioSocket(): KEEVAH_END
    makes that hang up instead of ringing the fallback extension."""
    assert await transferer_for(ami, tmp_path).end_after_bridge("PJSIP/acme-0001") is True
    setvar = next(a for a in ami.actions if a["Action"] == "Setvar")
    assert (setvar["Channel"], setvar["Variable"], setvar["Value"]) == ("PJSIP/acme-0001", "KEEVAH_END", "hangup")
    assert await transferer_for(ami, tmp_path).end_after_bridge("PJSIP/x\r\nAction: Hangup") is False


def test_the_dialplan_hangs_up_a_caller_marked_with_keevah_end():
    """The caller comes back here after a bridged colleague hangs up: KEEVAH_END=hangup must reach Hangup()."""
    dialplan = (Path(__file__).parent.parent / "asterisk" / "extensions.conf.example").read_text()
    route = dialplan.split("[from-acme]", 1)[1].split("\n\n", 1)[0]
    ended = route.index("AGI(${NG_FASTAGI_ENDED}")
    check = route.index('GotoIf($["${KEEVAH_END}" = "hangup"]?done)')
    assert ended < check < route.index("n(fallback)")


# ------------------------------------------------------------------ waiting audio on transfers (issue #30)


def _setvars(server):
    return [(a["Variable"], a["Value"]) for a in server.actions if a["Action"] == "Setvar"]


async def test_cold_transfer_sets_the_waiting_audio_class_before_the_redirect(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).cold_transfer("PJSIP/a-1", "1001", moh="keevah-3-sales-1a2b3c4d")
    assert [a["Action"] for a in ami.actions if a["Action"] in ("Setvar", "Redirect")][-1] == "Redirect"
    assert ("AI_MOH_CLASS", "keevah-3-sales-1a2b3c4d") in _setvars(ami)


async def test_dialling_out_sets_ringing(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).cold_transfer("PJSIP/a-1", "0501234567", moh="")
    assert ("AI_MOH_CLASS", "") in _setvars(ami)


async def test_fallback_redirect_sets_the_waiting_audio_class_before_the_redirect(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("PJSIP/a-1", "100", moh="keevah-3")
    assert [a["Action"] for a in ami.actions if a["Action"] in ("Setvar", "Redirect")] == ["Setvar", "Redirect"]
    assert _setvars(ami) == [("AI_MOH_CLASS", "keevah-3")]


async def test_without_a_class_the_dialplans_own_is_left_alone(ami, tmp_path):
    assert await transferer_for(ami, tmp_path).redirect("PJSIP/a-1", "100", moh=None)
    assert await transferer_for(ami, tmp_path).cold_transfer("PJSIP/a-1", "1001")
    assert all(variable != "AI_MOH_CLASS" for variable, _ in _setvars(ami))


@pytest.mark.parametrize("moh", ["default", "keevah-1,AI_TRANSFER_COLD=1", "keevah-1\r\nAction: Originate", "KEEVAH-1"])
async def test_a_class_that_isnt_keevahs_is_never_set(ami, tmp_path, moh):
    assert await transferer_for(ami, tmp_path).redirect("PJSIP/a-1", "100", moh=moh)
    assert all(variable != "AI_MOH_CLASS" for variable, _ in _setvars(ami))


async def test_a_class_that_cant_be_set_still_transfers(tmp_path):
    server = FakeAmi(fail={"Setvar"})
    server.port = await server.start()
    assert await transferer_for(server, tmp_path).redirect("PJSIP/a-1", "100", moh="keevah-3") is True
    assert await transferer_for(server, tmp_path).cold_transfer("PJSIP/a-1", "1001", moh="keevah-3") is True
    await server.stop()


def test_example_dialplan_plays_the_waiting_audio_class_or_rings():
    dialplan = (Path(__file__).parent.parent / "asterisk" / "extensions.conf.example").read_text()
    wait = '${IF($["${AI_MOH_CLASS}" = ""]?r:m(${AI_MOH_CLASS}))}'
    transfer = dialplan.split("\n[ai-transfer]\n")[1].split("\n[")[0]
    assert f"Set(KEEVAH_WAIT={wait})" in transfer
    route = dialplan.split("[from-acme]", 1)[1].split("\n\n", 1)[0]
    assert "Set(AI_MOH_CLASS=default)" in route  # a dialplan set up by hand: Asterisk's own music on hold
    assert f"Dial(PJSIP/${{FALLBACK_EXT}}@${{TENANT_TRUNK}},30,{wait})" in route
