"""Staff recognition (issue #28): a call from a staff extension is recognised in every caller ID format the phone
system sends, the colleague greeting is the AI's opening turn (with and without the AI notice), each call records what
it received and who it matched, and the caller ID still only decides the greeting: dialling out needs the PIN."""
import asyncio
import logging

import pytest

from backend.models import CallLog
from backend.services.live_calls import registry
from telephony import gemini_audio_bridge as gab
from telephony.staff_calls import (
    AMBIGUOUS,
    BY_EXTENSION,
    BY_LAST_DIGITS,
    BY_NAME,
    BY_PREFIX,
    NOT_RECOGNISED,
    RECOGNISED,
    UNAVAILABLE,
    Rules,
    caller_digits,
    match,
    match_call,
)
from tests.test_gemini_bridge import FACTORY_CONFIG, NOTICE, _first_turn_and_audio
from tests.test_internal_router import SECRET, UUID, _ingest_payload
from tests.test_server import build_service
from tests.test_staff_calls import JOHN, SAM, DialBackend, ask_dial_out, build, dial_result, key_in
from tests.test_call_session import assert_valid_ingest, hang_up, until

H = {"X-CSRF-Token": "test-csrf-token"}
MARIA = {"name": "Maria Lopez", "extension": "204", "department": None}


# ------------------------------------------------------------------ caller ID formats


@pytest.mark.parametrize(("raw", "number"), [
    ("1023", "1023"),
    (" 1023 ", "1023"),
    ("+1023", "1023"),
    ("10-23", "1023"),
    ("10 23", "1023"),
    ("sip:1023@192.168.1.10", "1023"),
    ("SIP:1023@pbx.local:5060", "1023"),
    ("sips:1023@pbx.local", "1023"),
    ("pjsip:1023@pbx", "1023"),
    ("tel:+97142341023", "97142341023"),
    ("<sip:1023@10.0.0.5>", "1023"),
    ("<1023>", "1023"),
    ('"John Smith" <sip:1023@pbx;user=phone>', "1023"),
    ('"Desk 2" <1023>', "1023"),  # digits in the display name aren't the number
    ("John Smith <1023>", "1023"),
    ('"John Smith" 1023', "1023"),
    ("sip:1023@pbx;transport=udp", "1023"),
    ("sip:1023@pbx?X-Header=9", "1023"),
    ("PJSIP/1023-0000002a", "1023"),  # a channel name: not its counter after the dash
    ("SIP/1023-00000001", "1023"),
    ("+971 4-234 1023", "97142341023"),
    ("(04) 234 1023", "042341023"),
    ("unknown", ""),
    ("Anonymous", ""),
    ("sip:anonymous@anonymous.invalid", ""),
    ("", ""),
    (None, ""),
])
def test_every_caller_id_format_is_read_as_its_number(raw, number):
    assert caller_digits(raw) == number


@pytest.mark.parametrize("raw", ["1023", "+1023", "10-23", "sip:1023@pbx", "pjsip:1023@pbx", "<sip:1023@10.0.0.5>",
                                 '"John Smith" <1023>', "PJSIP/1023-0000002a", " 1023 "])
def test_a_staff_extension_is_recognised_in_every_format(raw):
    found = match([JOHN, MARIA], raw)
    assert (found.status, found.names, found.rule) == (RECOGNISED, ["John Smith"], BY_EXTENSION)


def test_an_extension_saved_with_spaces_or_dashes_still_matches():
    found = match([{"name": "John Smith", "extension": "10 23"}, {"name": "Ali Noor", "extension": "2-04"}], "204")
    assert found.names == ["Ali Noor"]


def test_without_settings_only_the_extension_itself_matches():
    for raw in ("91023", "+97142341023", "10234", "023"):
        assert match([JOHN], raw).status == NOT_RECOGNISED


def test_a_prefix_is_taken_off_longest_first():
    rules = Rules(strip_prefixes=("9714234", "9"))
    assert match([JOHN], "91023", rules=rules).rule == BY_PREFIX
    assert match([JOHN], "+971 4 234 1023", rules=rules).names == ["John Smith"]
    assert match([JOHN], "sip:+97142341023@pbx", rules=rules).names == ["John Smith"]
    assert match([JOHN], "81023", rules=rules).status == NOT_RECOGNISED
    assert match([JOHN], "9", rules=rules).status == NOT_RECOGNISED  # nothing after the prefix


def test_a_full_number_matches_by_its_last_digits_once_the_length_is_set():
    found = match([JOHN, MARIA], "+97142341023", rules=Rules(extension_length=4))
    assert (found.status, found.names, found.rule) == (RECOGNISED, ["John Smith"], BY_LAST_DIGITS)
    assert match([JOHN, MARIA], "+97142341023", rules=Rules(extension_length=3)).status == NOT_RECOGNISED
    assert match([JOHN, MARIA], "+9714234204", rules=Rules(extension_length=3)).names == ["Maria Lopez"]
    assert match([JOHN], "023", rules=Rules(extension_length=4)).status == NOT_RECOGNISED  # shorter: exact only


def test_the_exact_extension_wins_over_the_other_rules():
    # 204 is Maria's extension; read by its last 3 digits... it is still 204 itself.
    staff = [MARIA, {"name": "Omar Ali", "extension": "1204", "department": None}]
    found = match(staff, "1204", rules=Rules(extension_length=3, strip_prefixes=("1",)))
    assert (found.names, found.rule) == (["Omar Ali"], BY_EXTENSION)


def test_the_caller_id_name_is_a_hint_only_when_allowed():
    assert match([JOHN], "+971501234567", "John Smith").status == NOT_RECOGNISED
    by_name = Rules(match_name=True)
    for name in ("John Smith", "john  smith", "JOHN SMITH 1023", "Sales: John Smith"):
        found = match([JOHN], "+971501234567", name, by_name)
        assert (found.names, found.rule) == (["John Smith"], BY_NAME), name
    assert match([JOHN], "+971501234567", "John", by_name).status == NOT_RECOGNISED
    assert match([JOHN], "+971501234567", "John Smithson", by_name).status == NOT_RECOGNISED
    # The number decides first.
    assert match([JOHN, MARIA], "204", "John Smith", by_name).names == ["Maria Lopez"]


def test_a_shared_extension_is_ambiguous():
    found = match([JOHN, SAM], "sip:1023@pbx")
    assert (found.status, found.names) == (AMBIGUOUS, ["John Smith", "Sam Lee"])


def test_a_call_without_a_staff_list_says_so_instead_of_not_recognised():
    assert match_call({"tenant_name": "Acme"}, "1023").status == UNAVAILABLE
    assert match_call({"staff_directory": None}, "1023").status == UNAVAILABLE
    assert match_call({"staff_directory": []}, "1023").status == NOT_RECOGNISED


def test_rules_come_from_the_call_settings():
    config = {"staff_directory": [JOHN], "staff_extension_length": 4, "staff_strip_prefixes": ["9", "+971-4", ""],
              "staff_match_caller_name": True}
    assert Rules.of(config) == Rules(extension_length=4, strip_prefixes=("9714", "9"), match_name=True)
    assert Rules.of({"staff_extension_length": 0}) == Rules()
    assert match_call(config, "91023").rule == BY_PREFIX


# ------------------------------------------------------------------ the greeting is the opening turn


STAFF_CONFIG = {**FACTORY_CONFIG, "staff_directory": [JOHN, SAM, MARIA], "caller_number": "204"}


@pytest.mark.parametrize("notice", ["recording", "said by the AI", "off"])
async def test_a_recognised_caller_is_always_greeted_by_first_name(notice):
    config = {**STAFF_CONFIG, "notice_played": notice == "recording"}
    if notice == "off":
        config.pop("ai_notice_text")
    bridge = build_service().bridge_factory(config)
    turn, audio = await _first_turn_and_audio(bridge)
    assert 'start with "Hi Maria"' in turn and "colleague" in turn
    if notice == "said by the AI":
        # The notice first, word for word, then straight into the colleague greeting; the caller held back meanwhile.
        assert turn.startswith("[A colleague on the staff list has just called from their extension. Say the notice "
                               "now, word for word, then greet them as a colleague, by first name")
        assert audio == []
    else:
        assert "Instead of the usual opening, greet them" in turn and "notice" not in turn
        assert len(audio) == 1


async def test_a_colleague_in_any_format_gets_the_greeting():
    config = {**STAFF_CONFIG, "caller_number": '"Maria" <sip:9204@pbx>', "staff_strip_prefixes": ["9"],
              "notice_played": True}
    turn, _ = await _first_turn_and_audio(build_service().bridge_factory(config))
    assert 'start with "Hi Maria"' in turn
    bridge = build_service().bridge_factory(config)
    assert "extension 204, which belongs to Maria Lopez" in bridge.system_instruction


async def test_a_shared_extension_opens_by_asking_which_of_them_it_is():
    turn, _ = await _first_turn_and_audio(
        build_service().bridge_factory({**STAFF_CONFIG, "caller_number": "1023", "notice_played": True}))
    assert "ask which of them it is: John Smith or Sam Lee" in turn


async def test_an_outside_caller_opens_as_before():
    for notice_played, expected in ((True, gab.GREETING_PROMPT), (False, gab.NOTICE_GREETING_PROMPT)):
        bridge = build_service().bridge_factory(
            {**STAFF_CONFIG, "caller_number": "+971501234567", "notice_played": notice_played})
        assert (await _first_turn_and_audio(bridge))[0] == expected
    assert gab.opening_turn([]) == gab.GREETING_PROMPT
    assert gab.opening_turn(None, says_notice=True) == gab.NOTICE_GREETING_PROMPT
    assert NOTICE  # the AI notice FACTORY_CONFIG carries


# ------------------------------------------------------------------ what each call records


async def test_registering_a_call_works_out_and_logs_the_match(caplog):
    from tests.test_service import CONFIG, ENV, Backend, make_service

    caplog.set_level(logging.DEBUG, logger="telephony.service")
    service = make_service(Backend({**CONFIG, "staff_directory": [JOHN], "staff_strip_prefixes": ["9"]}))
    env = {**ENV, "agi_callerid": "91023", "agi_calleridname": "John Smith"}
    ctx = service.pending[(await service.register(env))["CALL_UUID"]]
    assert (ctx.caller_name, ctx.staff_match.names, ctx.staff_match.rule) == ("John Smith", ["John Smith"], BY_PREFIX)
    assert "caller ID '91023', name 'John Smith' (digits '91023'): recognised as John Smith (prefix)" in caplog.text


async def test_a_call_without_a_staff_list_is_logged_as_a_warning(caplog):
    from tests.test_service import CONFIG, ENV, Backend, make_service

    service = make_service(Backend(CONFIG))  # no staff_directory at all
    ctx = service.pending[(await service.register({**ENV, "agi_callerid": "1023"}))["CALL_UUID"]]
    assert ctx.staff_match.status == UNAVAILABLE
    assert "came without a staff list" in caplog.text


async def test_the_call_record_and_live_card_say_who_it_matched():
    backend = DialBackend()
    session, reader, bridge, _ = build(caller_id="sip:91023@pbx", backend=backend, staff_strip_prefixes=["9"])
    session.ctx.caller_name = "John Smith"
    task = asyncio.create_task(session.run())
    await until(lambda: backend.live)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    expected = {"caller_id_name": "John Smith", "staff_match": RECOGNISED, "staff_match_names": ["John Smith"],
                "staff_match_rule": BY_PREFIX}
    assert {k: payload[k] for k in expected} == expected and payload["caller_id"] == "sip:91023@pbx"
    assert_valid_ingest(payload)
    assert {k: backend.live[0][k] for k in expected} == expected


async def test_an_outside_call_records_not_recognised():
    backend = DialBackend()
    session, reader, _, _ = build(caller_id="+971501234567", backend=backend)
    task = asyncio.create_task(session.run())
    await until(lambda: backend.live)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert (payload["staff_match"], payload["staff_match_names"], payload["caller_id_name"]) == \
        (NOT_RECOGNISED, None, None)


# ------------------------------------------------------------------ the caller ID never gives permissions


@pytest.mark.parametrize(("caller_id", "config"), [
    ("sip:91023@pbx", {"staff_strip_prefixes": ["9"]}),
    ("+97142341023", {"staff_extension_length": 4}),
])
async def test_a_colleague_recognised_by_any_rule_still_needs_the_pin(caller_id, config):
    backend = DialBackend()
    session, reader, bridge, transferer = build(caller_id=caller_id, backend=backend, **config)
    task = asyncio.create_task(session.run())
    ask_dial_out(bridge, number="050 123 4567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    assert "key in their dial-out PIN" in dial_result(bridge)["instructions"]
    key_in(reader, "1111#")  # wrong
    await until(lambda: any("wasn't right" in n for n in bridge.notes))
    assert transferer.cold_calls == []  # nothing dialled on the caller ID alone
    key_in(reader, "2222#")
    await until(lambda: any("wrong again" in n for n in bridge.notes))
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert [r["pin"] for r in backend.requests] == ["1111", "2222"] and transferer.cold_calls == []
    assert all(r["staff"] == "John Smith" for r in backend.requests)


async def test_a_caller_recognised_only_by_name_still_needs_the_pin():
    backend = DialBackend()
    session, reader, bridge, transferer = build(caller_id="+971501234567", backend=backend,
                                                staff_match_caller_name=True)
    session.ctx.caller_name = "John Smith"
    task = asyncio.create_task(session.run())
    ask_dial_out(bridge, number="050 123 4567")
    await until(lambda: any(n == "dial_out" for n, _ in bridge.tool_results))
    key_in(reader, "1111#")
    await until(lambda: any("wasn't right" in n for n in bridge.notes))
    assert backend.requests[0]["pin"] == "1111" and transferer.cold_calls == []
    hang_up(reader)
    await asyncio.wait_for(task, 3)
    assert transferer.cold_calls == []


# ------------------------------------------------------------------ backend: settings, call log, live card


def test_the_call_settings_carry_the_rules_and_skip_an_unreadable_person(client, db, tenant, caplog):
    tenant.staff_directory = [JOHN, {"name": "Broken"}]
    tenant.staff_extension_length, tenant.staff_strip_prefixes, tenant.staff_match_caller_name = 4, ["9"], True
    db.commit()
    config = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert config["staff_directory"] == [{**JOHN, "send_notes": "never"}]
    assert (config["staff_extension_length"], config["staff_strip_prefixes"], config["staff_match_caller_name"]) == \
        (4, ["9"], True)
    assert "staff list entry" in caplog.text


def test_the_call_log_keeps_what_was_received_and_who_it_matched(client, db, tenant, viewer_client):
    fields = {"caller_id": "sip:91023@pbx", "caller_id_name": "John Smith", "staff_match": "recognised",
              "staff_match_names": ["John Smith"], "staff_match_rule": "prefix"}
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(**fields), headers=SECRET)
    assert resp.status_code == 201
    log = db.get(CallLog, resp.json()["id"])
    assert (log.staff_match, log.staff_match_names, log.staff_match_rule, log.caller_id_name) == \
        ("recognised", ["John Smith"], "prefix", "John Smith")
    detail = viewer_client.get(f"/api/call-logs/{log.id}").json()
    assert {k: detail[k] for k in fields} == fields


def test_an_older_record_without_the_fields_is_still_accepted(client, tenant):
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    assert resp.status_code == 201 and resp.json()["id"]


def test_the_call_log_refuses_an_unknown_match(client, tenant):
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}",
                       json=_ingest_payload(staff_match="maybe"), headers=SECRET)
    assert resp.status_code == 422


def test_the_live_card_gets_the_match(client, tenant):
    registry.clear()
    resp = client.post("/internal/calls/live", headers=SECRET, json={
        "call_uuid": UUID, "tenant_id": tenant.id, "caller_id": "1023", "status": "answered",
        "caller_id_name": "John Smith", "staff_match": "recognised", "staff_match_names": ["John Smith"],
        "staff_match_rule": "extension"})
    assert resp.status_code == 202
    (call,) = registry.active(tenant.id)
    assert (call["staff_match"], call["staff_match_names"], call["caller_id_name"]) == \
        ("recognised", ["John Smith"], "John Smith")
    registry.clear()


def test_a_manager_saves_the_recognition_settings(manager_client, tenant):
    resp = manager_client.put(f"/api/tenants/{tenant.id}", headers=H, json={
        "staff_extension_length": 4, "staff_strip_prefixes": ["9", "9714234", "9"], "staff_match_caller_name": True})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert (body["staff_extension_length"], body["staff_strip_prefixes"], body["staff_match_caller_name"]) == \
        (4, ["9", "9714234"], True)
    cleared = manager_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"staff_extension_length": None})
    assert cleared.status_code == 200 and cleared.json()["staff_extension_length"] is None


@pytest.mark.parametrize("body", [
    {"staff_extension_length": 1}, {"staff_extension_length": 11}, {"staff_strip_prefixes": ["+9"]},
    {"staff_strip_prefixes": [""]}, {"staff_strip_prefixes": [str(n) for n in range(11)]},
])
def test_bad_recognition_settings_are_refused(owner_client, tenant, body):
    assert owner_client.put(f"/api/tenants/{tenant.id}", headers=H, json=body).status_code == 422


def test_staff_cannot_change_the_recognition_settings(staff_client, tenant):
    resp = staff_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"staff_match_caller_name": True})
    assert resp.status_code == 403


# ------------------------------------------------------------------ Test recognition


def _test(client, tenant, **body):
    return client.post(f"/api/tenants/{tenant.id}/staff-recognition/test", headers=H, json=body)


def test_test_recognition_uses_the_saved_list_and_settings(manager_client, db, tenant):
    tenant.staff_directory = [{**JOHN, "department": None}]
    tenant.staff_strip_prefixes = ["9"]
    db.commit()
    resp = _test(manager_client, tenant, caller_id="sip:91023@pbx")
    assert resp.status_code == 200
    assert resp.json() == {"status": "recognised", "names": ["John Smith"], "rule": "prefix", "digits": "91023"}
    assert _test(manager_client, tenant, caller_id="+971501234567").json() == \
        {"status": "not_recognised", "names": [], "rule": None, "digits": "971501234567"}


def test_test_recognition_uses_the_form_as_it_is(manager_client, db, tenant):
    tenant.staff_directory = [{**JOHN, "department": None}]
    tenant.staff_extension_length = 4
    db.commit()
    unsaved = [{"name": "John Smith", "extension": "1023", "department": None},
               {"name": "Sam Lee", "extension": "1023", "department": None}]
    resp = _test(manager_client, tenant, caller_id="+97142341023", staff_directory=unsaved)
    assert resp.json()["status"] == "ambiguous" and resp.json()["names"] == ["John Smith", "Sam Lee"]
    # The length cleared on the form (null): exact only, whatever is saved.
    resp = _test(manager_client, tenant, caller_id="+97142341023", staff_extension_length=None)
    assert resp.json()["status"] == "not_recognised"
    resp = _test(manager_client, tenant, caller_id="0501234567", caller_name="John Smith", staff_match_caller_name=True)
    assert resp.json()["rule"] == "name"


def test_test_recognition_saves_nothing(manager_client, db, tenant):
    _test(manager_client, tenant, caller_id="1023", staff_strip_prefixes=["9"], staff_extension_length=4)
    db.refresh(tenant)
    assert tenant.staff_strip_prefixes == [] and tenant.staff_extension_length is None


def test_test_recognition_is_for_people_who_edit_the_staff_list(staff_client, tenant):
    assert _test(staff_client, tenant, caller_id="1023").status_code == 403
