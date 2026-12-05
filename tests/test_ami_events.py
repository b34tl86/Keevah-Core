import asyncio
from dataclasses import replace
from datetime import datetime
from types import SimpleNamespace

import pytest

from backend.services.ami_events import (
    SIGN_IN_REFUSED,
    AmiConnectionLost,
    AmiEventReader,
    MalformedCdr,
    OutboundRecord,
    OutboundRules,
    check_cdr_login,
    parse_cdr,
)
from tests.ami_cdr_server import REAL_CDR

RULES = OutboundRules(country_code="971", time_zone="Asia/Dubai", strip_prefixes=("9",), extension_length=3,
                      staff_extensions=frozenset({"201"}))


def test_the_real_s_series_event_is_a_missed_outbound_call():
    assert parse_cdr(REAL_CDR, RULES) == OutboundRecord(
        pbx_call_id="1796391299.11477", extension="201", number_e164="+971501234140",
        started_at=datetime(2026, 12, 4, 13, 34, 59), answered=False)


def test_destination_with_outside_line_prefix_normalises_locally():
    assert parse_cdr({**REAL_CDR, "Destination": "90501234140"}, RULES).number_e164 == "+971501234140"
    assert parse_cdr({**REAL_CDR, "Destination": "0501234140"}, RULES).number_e164 == "+971501234140"
    assert parse_cdr({**REAL_CDR, "Destination": "00442079460958"}, RULES).number_e164 == "+442079460958"


@pytest.mark.parametrize("disposition, answered", [("ANSWERED", True), ("NO ANSWER", False), ("BUSY", False),
                                                   ("FAILED", False)])
def test_disposition_decides_answered(disposition, answered):
    assert parse_cdr({**REAL_CDR, "Disposition": disposition}, RULES).answered is answered


@pytest.mark.parametrize("changes", [
    {"UserField": "Inbound"}, {"UserField": "Internal"},
    {"Destination": "202"},                                   # internal: an extension
    {"Source": "0501234567", "UserField": ""},                 # inbound-looking, no trunk
    {"Source": "abc"}, {"Event": "Newchannel"},
])
def test_anything_else_is_ignored(changes):
    assert parse_cdr({**REAL_CDR, **changes}, RULES) is None


def test_missing_userfield_falls_back_to_the_trunk_channel():
    assert parse_cdr({**REAL_CDR, "UserField": ""}, RULES) is not None
    assert parse_cdr({**REAL_CDR, "UserField": "", "DestinationChannel": "PJSIP/202-1"}, RULES) is None


def test_userfield_and_event_names_ignore_case_and_spaces():
    assert parse_cdr({**REAL_CDR, "UserField": " outbound ", "Event": "CDR"}, RULES) is not None


@pytest.mark.parametrize("changes", [{"UniqueID": ""}, {"StartTime": "yesterday"}])
def test_a_malformed_outbound_event_raises(changes):
    with pytest.raises(MalformedCdr):
        parse_cdr({**REAL_CDR, **changes}, RULES)


def test_a_malformed_event_that_isnt_outbound_is_just_ignored():
    assert parse_cdr({**REAL_CDR, "UniqueID": "", "UserField": "Inbound"}, RULES) is None


def test_start_time_is_read_in_the_organisations_zone():
    utc = replace(RULES, time_zone=None)
    assert parse_cdr(REAL_CDR, utc).started_at == datetime(2026, 12, 4, 17, 34, 59)
    london = replace(RULES, time_zone="Europe/London")
    assert parse_cdr({**REAL_CDR, "StartTime": "2026-03-29 01:30:00"}, london).started_at  # a DST gap: no exception


def test_extension_rules():
    assert parse_cdr({**REAL_CDR, "Source": "2011"}, RULES) is None  # not the configured length, not staff
    assert parse_cdr({**REAL_CDR, "Source": "2011"}, replace(RULES, staff_extensions=frozenset({"2011"}))) is not None
    assert parse_cdr({**REAL_CDR, "Source": "2011"}, replace(RULES, extension_length=None)) is not None
    assert parse_cdr({**REAL_CDR, "Source": "0501234567"}, replace(RULES, extension_length=None)) is None


def test_rules_are_built_from_a_tenant():
    tenant = SimpleNamespace(country_code="971", time_zone="Asia/Dubai", outside_line_prefix="9",
                             staff_strip_prefixes=["00", "9", ""], staff_extension_length=3,
                             staff_directory=[{"name": "A", "extension": " 201 "}, {"name": "B"}, "junk"])
    assert OutboundRules.of(tenant) == replace(RULES, strip_prefixes=("00", "9"))


async def test_reader_logs_in_once_with_cdr_events_and_reads_them(cdr_ami):
    async with AmiEventReader("127.0.0.1", cdr_ami.port, "keevah", "s3cret") as reader:
        cdr_ami.push(REAL_CDR)
        event = await asyncio.wait_for(reader.next_event(), 2)
    assert event["UniqueID"] == "1796391299.11477"
    assert [(login["Action"], login["Events"]) for login in cdr_ami.logins] == [("Login", "cdr")]
    assert cdr_ami.actions[-1]["Action"] == "Logoff"


async def test_reader_pings_and_two_missed_pongs_mean_dropped(cdr_ami):
    cdr_ami.answer_pings = False
    async with AmiEventReader("127.0.0.1", cdr_ami.port, "keevah", "s3cret", ping_every=0.05) as reader:
        with pytest.raises(AmiConnectionLost):
            await asyncio.wait_for(reader.next_event(), 2)
    assert cdr_ami.pings >= 2 and len(cdr_ami.logins) == 1


async def test_reader_answered_pings_keep_the_connection(cdr_ami):
    async with AmiEventReader("127.0.0.1", cdr_ami.port, "keevah", "s3cret", ping_every=0.05) as reader:
        task = asyncio.create_task(reader.next_event())
        await asyncio.sleep(0.3)
        assert not task.done()
        cdr_ami.push(REAL_CDR)
        event = await asyncio.wait_for(task, 2)
    assert event["Event"] == "Cdr" and cdr_ami.pings >= 2


async def test_reader_eof_is_connection_lost(cdr_ami):
    async with AmiEventReader("127.0.0.1", cdr_ami.port, "keevah", "s3cret") as reader:
        cdr_ami.drop()
        with pytest.raises(AmiConnectionLost):
            await asyncio.wait_for(reader.next_event(), 2)


async def test_check_cdr_login_refused_uses_the_sign_in_message(cdr_ami):
    cdr_ami.refuse = True
    assert await check_cdr_login("127.0.0.1", cdr_ami.port, "keevah", "bad", allow_loopback=True) == (
        False, SIGN_IN_REFUSED)
    assert len(cdr_ami.logins) == 1  # refused once, never retried


async def test_check_cdr_login_success_logs_off(cdr_ami):
    assert await check_cdr_login("127.0.0.1", cdr_ami.port, "keevah", "s3cret", allow_loopback=True) == (
        True, "Connected and authenticated")
    assert [a["Action"] for a in cdr_ami.actions] == ["Login", "Logoff"]
    assert cdr_ami.logins[0]["Events"] == "cdr"


async def test_check_cdr_login_refuses_blocked_targets():
    assert (await check_cdr_login("127.0.0.1", 5038, "u", "p"))[1] == "This address is not allowed for PBX connections"


async def test_check_cdr_login_reports_a_closed_port():
    probe = await asyncio.start_server(lambda r, w: None, "127.0.0.1", 0)
    port = probe.sockets[0].getsockname()[1]
    probe.close()
    await probe.wait_closed()
    ok, detail = await check_cdr_login("127.0.0.1", port, "u", "p", allow_loopback=True, timeout=1)
    assert ok is False and "connect" in detail.lower()


async def test_reader_busy_consumer_is_not_a_missed_pong(cdr_ami):
    async with AmiEventReader("127.0.0.1", cdr_ami.port, "keevah", "s3cret", ping_every=0.05) as reader:
        cdr_ami.push(REAL_CDR)
        await reader.next_event()
        await asyncio.sleep(0.4)  # the caller is busy (a locked database) and reads nothing for many ping periods
        cdr_ami.push({**REAL_CDR, "UniqueID": "2.0"})
        assert (await asyncio.wait_for(reader.next_event(), 2))["UniqueID"] == "2.0"
