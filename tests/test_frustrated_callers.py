"""Issue #42: Keeva notices a frustrated or stuck caller, flags the call, and offers a person (or puts them through)."""
import asyncio
import csv
import io

import pytest
from sqlalchemy import text

from backend.database import run_migrations
from backend.models import AuditEvent, CallLog, Tenant
from backend.services.live_calls import registry
from telephony import frustration
from telephony.consult import ACCEPTED
from telephony.gemini_audio_bridge import build_system_instruction, build_tools
from tests.conftest import make_call_log
from tests.test_call_session import FakeBridge, FakeTransferer, FakeBackend, assert_valid_ingest, build, hang_up, until
from tests.test_internal_router import SECRET, UUID, _ingest_payload

H = {"X-CSRF-Token": "test-csrf-token"}


@pytest.fixture(autouse=True)
def _clear_registry():
    registry.clear()
    yield
    registry.clear()


def turns(*pairs):
    return [{"speaker": s, "text": t, "timestamp_ms": i * 1000} for i, (s, t) in enumerate(pairs)]


# ------------------------------------------------------------------ the signs Keevah sees in the transcript


@pytest.mark.parametrize("words", [
    "Can I speak to a real person please",
    "I want to talk to a human",
    "let me talk to your manager",
    "put me through to an agent",
    "Just get me a person",
    "Is there a human being there?",
    "I need a live agent",
])
def test_asking_for_a_human_is_noticed(words):
    assert frustration.asks_for_person(words)


@pytest.mark.parametrize("words", [
    "Can I speak to billing please",
    "I need someone to fix my air conditioning",
    "I'm the manager of the Dubai branch",
    "Who is the person in charge of sales?",
    "",
])
def test_ordinary_requests_are_not(words):
    assert not frustration.asks_for_person(words)


def test_the_same_request_twice_is_noticed():
    said = turns(("caller", "I need a copy of my last invoice"), ("ai", "Sure, what's the invoice number?"),
                 ("caller", "I need a copy of my last invoice!"))
    assert frustration.signal(said) == frustration.REPEATED


def test_short_answers_said_twice_are_not_a_repeat():
    said = turns(("caller", "Yes"), ("ai", "And the number?"), ("caller", "Yes"), ("caller", "that's right"),
                 ("caller", "that's right"))
    assert frustration.signal(said) is None


def test_keeva_unable_to_help_twice_is_noticed():
    once = turns(("ai", "Sorry, I don't have that information."))
    assert frustration.signal(once) is None
    twice = once + turns(("ai", "I'm afraid I don’t have those details either."))
    assert frustration.signal(twice) == frustration.COULD_NOT_HELP
    assert frustration.signal([], failed_lookups=2) == frustration.COULD_NOT_HELP


def test_a_calm_call_shows_no_sign():
    said = turns(("ai", "Acme, how can I help?"), ("caller", "What time do you open tomorrow?"),
                 ("ai", "We open at nine."), ("caller", "Great, thanks"))
    assert frustration.signal(said) is None


# ------------------------------------------------------------------ the prompt and the tool


def test_the_rule_and_tool_are_there_only_when_switched_on():
    before = build_system_instruction("Be kind.", "Acme", {"billing": "1001"})
    assert build_system_instruction("Be kind.", "Acme", {"billing": "1001"}, frustration=False) == before
    on = build_system_instruction("Be kind.", "Acme", {"billing": "1001"}, frustration=True)
    assert "flag_needs_attention" not in before and "`flag_needs_attention`" in on
    assert on.replace(frustration_rule(), "") == before

    def names(tools):
        return [d["name"] for d in tools[0]["function_declarations"]]

    assert "flag_needs_attention" not in names(build_tools({"billing": "1001"}))
    with_tool = build_tools({"billing": "1001"}, frustration=True)
    assert names(with_tool)[-1] == "end_call"  # hanging up stays the last tool
    (tool,) = [d for d in with_tool[0]["function_declarations"] if d["name"] == "flag_needs_attention"]
    assert tool["parameters"]["required"] == ["reason"]
    assert tool["parameters"]["properties"]["department"]["enum"] == ["billing"]
    (closed,) = [d for d in build_tools({}, frustration=True)[0]["function_declarations"]
                 if d["name"] == "flag_needs_attention"]
    assert "department" not in closed["parameters"]["properties"]  # no departments to name


def frustration_rule():
    from telephony.gemini_audio_bridge import FRUSTRATION_RULE
    return FRUSTRATION_RULE


def test_the_tool_validates_as_a_gemini_tool():
    from google.genai import types

    types.Tool.model_validate(build_tools({"billing": "1001"}, frustration=True)[0])


# ------------------------------------------------------------------ during the call


def switched_on(session, action="offer"):
    session.ctx.config.update(frustration_detection=True, frustration_action=action)
    return session


async def started(session):
    task = asyncio.create_task(session.run())
    await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
    return task


async def test_keeva_flags_the_call_and_is_told_to_offer_a_person():
    bridge, backend = FakeBridge(), FakeBackend()
    session, reader, _ = build(bridge, backend=backend)
    task = await started(switched_on(session))
    bridge.tool("flag_needs_attention", reason="Asked for a person")
    await until(lambda: bridge.tool_results)
    name, result = bridge.tool_results[-1]
    assert name == "flag_needs_attention" and result["flagged"] is True
    assert "offer to put the caller through to a person" in result["guidance"]
    assert "put_through set to true" in result["guidance"] and "Urgent:" in result["guidance"]
    assert any(u.get("needs_attention") is True and u.get("attention_reason") == "Asked for a person"
               for u in backend.live)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert payload["needs_attention"] is True and payload["attention_reason"] == "Asked for a person"
    assert_valid_ingest(payload)


async def test_a_yes_puts_them_through_to_the_department_that_fits():
    bridge = FakeBridge()
    transferer = FakeTransferer(decision=ACCEPTED)
    session, reader, _ = build(bridge, transferer=transferer)
    task = await started(switched_on(session))
    bridge.tool("flag_needs_attention", reason="Unhappy with a bill", put_through=True, department="billing")
    payload = await asyncio.wait_for(task, 3)
    assert transferer.consult_calls[0][2] == "1001"
    assert payload["transferred_to_extension"] == "1001"
    assert payload["transfer_attempts"][0]["department"] == "billing"
    assert payload["needs_attention"] is True
    assert_valid_ingest(payload)


async def test_put_through_automatically_rings_the_fallback_when_no_department_fits():
    bridge = FakeBridge()
    transferer = FakeTransferer(decision=ACCEPTED)
    session, reader, _ = build(bridge, transferer=transferer)
    session.ctx.config["receptionist_name"] = "Sarah"
    task = await started(switched_on(session, "transfer"))
    bridge.tool("flag_needs_attention", reason="Repeated the same request")
    payload = await asyncio.wait_for(task, 3)
    assert bridge.tool_results[0][1]["transferring"] is True  # Keeva says she's putting them through
    assert transferer.consult_calls[0][2] == "100"
    assert payload["transferred_to_extension"] == "100"
    attempt = payload["transfer_attempts"][0]
    assert (attempt["style"], attempt["reason"], attempt["by"]) == ("takeover", "fallback", "Sarah")
    assert_valid_ingest(payload)


async def test_nobody_answering_means_an_urgent_message():
    bridge = FakeBridge()
    session, reader, _ = build(bridge, transferer=FakeTransferer(answer=False))
    task = await started(switched_on(session, "transfer"))
    bridge.tool("flag_needs_attention", reason="Upset")
    await until(lambda: any("urgent message" in n for n in bridge.notes))
    bridge.tool("flag_needs_attention", reason="Still upset", put_through=True)  # the fallback is rung only once
    await until(lambda: len(bridge.tool_results) == 2)
    assert bridge.tool_results[-1][1]["transferring"] is False
    assert "urgent message" in bridge.tool_results[-1][1]["instructions"]
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert payload["attention_reason"] == "Upset"  # the first reason stays
    assert len(payload["transfer_attempts"]) == 1


async def test_after_hours_keeva_takes_an_urgent_message_instead():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    session.ctx.config["opening_hours"] = {"mon": []}  # hours set, but never open
    task = await started(switched_on(session, "transfer"))
    bridge.tool("flag_needs_attention", reason="Asked for a person")
    await until(lambda: bridge.tool_results)
    assert bridge.tool_results[-1][1]["transferring"] is False
    assert "urgent message" in bridge.tool_results[-1][1]["instructions"]
    hang_up(reader)
    await asyncio.wait_for(task, 3)


async def test_keevah_notices_a_caller_asking_for_a_human_and_tells_keeva():
    bridge, backend = FakeBridge(), FakeBackend()
    session, reader, _ = build(bridge, backend=backend)
    task = await started(switched_on(session))
    bridge.transcripts += turns(("ai", "Acme, how can I help?"), ("caller", "I want to talk to a real person"))
    await until(lambda: any("frustrated or stuck" in n for n in bridge.notes))
    assert any(u.get("attention_reason") == frustration.ASKED_FOR_PERSON for u in backend.live)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert payload["attention_reason"] == frustration.ASKED_FOR_PERSON
    assert sum("frustrated or stuck" in n for n in bridge.notes) == 1


async def test_switched_off_nothing_is_watched_or_flagged():
    bridge = FakeBridge()
    session, reader, _ = build(bridge)
    session.ctx.config["frustration_detection"] = False
    task = await started(session)
    bridge.transcripts += turns(("caller", "I want to talk to a real person"))
    await asyncio.sleep(0.3)
    assert not any(t.get_name() == "frustration" for t in session._tasks)
    hang_up(reader)
    payload = await asyncio.wait_for(task, 3)
    assert "needs_attention" not in payload  # left out, so an older backend still accepts the record


# ------------------------------------------------------------------ the setting


def test_it_is_on_and_offers_a_person_by_default(admin_client, tenant):
    body = admin_client.get(f"/api/tenants/{tenant.id}").json()
    assert body["frustration_detection"] is True and body["frustration_action"] == "offer"


def test_admins_can_change_it_and_the_change_is_audited(admin_client, db, tenant):
    resp = admin_client.put(f"/api/tenants/{tenant.id}",
                            json={"frustration_detection": True, "frustration_action": "transfer"}, headers=H)
    assert resp.status_code == 200 and resp.json()["frustration_action"] == "transfer"
    (event,) = db.query(AuditEvent).filter_by(action="tenant.updated").all()
    assert event.details["changes"] == {"frustration_action": ["offer", "transfer"]}
    assert admin_client.put(f"/api/tenants/{tenant.id}", json={"frustration_action": "hang_up"},
                            headers=H).status_code == 422


def test_the_telephony_service_is_told_the_setting(client, db, tenant):
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert (body["frustration_detection"], body["frustration_action"]) == (True, "offer")
    tenant.frustration_detection, tenant.frustration_action = False, "transfer"
    db.commit()
    body = client.get(f"/internal/config/{tenant.id}", headers=SECRET).json()
    assert (body["frustration_detection"], body["frustration_action"]) == (False, "transfer")


def test_upgrading_an_existing_database_adds_it_switched_on(engine, tenant):
    with engine.begin() as conn:
        for column in ("frustration_detection", "frustration_action"):
            conn.execute(text(f"ALTER TABLE tenants DROP COLUMN {column}"))
        conn.execute(text("DROP INDEX IF EXISTS ix_call_logs_needs_attention"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN needs_attention"))
        conn.execute(text("ALTER TABLE call_logs DROP COLUMN attention_reason"))
    run_migrations(engine)
    with engine.connect() as conn:
        row = conn.execute(text("SELECT frustration_detection, frustration_action FROM tenants WHERE id = :id"),
                           {"id": tenant.id}).one()
        assert tuple(row) == (1, "offer")
        cols = {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)")).fetchall()}
        assert {"needs_attention", "attention_reason"} <= cols


# ------------------------------------------------------------------ live card, call log


def test_the_live_card_shows_needs_attention(client, tenant):
    resp = client.post("/internal/calls/live", headers=SECRET, json={
        "call_uuid": UUID, "tenant_id": tenant.id, "status": "in_progress", "needs_attention": True,
        "attention_reason": "Asked for a person"})
    assert resp.status_code == 202
    (call,) = registry.active(tenant.id)
    assert call["needs_attention"] is True and call["attention_reason"] == "Asked for a person"
    client.post("/internal/calls/live", headers=SECRET, json={"call_uuid": UUID, "tenant_id": tenant.id,
                                                              "status": "transferring"})
    assert registry.active(tenant.id)[0]["needs_attention"] is True  # stays until the call ends


def test_ingest_stores_the_flag_and_the_reason_encrypted(client, db, tenant):
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                       json=_ingest_payload(needs_attention=True, attention_reason="Unhappy about a late refund"))
    assert resp.status_code == 201 and resp.json()["needs_attention"] is True
    log = db.query(CallLog).one()
    assert log.needs_attention and log.attention_reason == "Unhappy about a late refund"
    raw = db.connection().exec_driver_sql("SELECT attention_reason FROM call_logs").scalar()
    assert "refund" not in raw


def test_an_ordinary_call_does_not_need_attention(client, db, tenant):
    client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=_ingest_payload(), headers=SECRET)
    log = db.query(CallLog).one()
    assert not log.needs_attention and log.attention_reason is None


def test_call_logs_show_and_filter_calls_that_needed_attention(admin_client, db, tenant):
    make_call_log(db, tenant, caller_name="Calm")
    upset = make_call_log(db, tenant, caller_name="Upset", needs_attention=True, attention_reason="Asked for a person")

    every = admin_client.get("/api/call-logs").json()["items"]
    assert {i["caller_name"]: i["needs_attention"] for i in every} == {"Calm": False, "Upset": True}
    only = admin_client.get("/api/call-logs", params={"needs_attention": "true"}).json()
    assert [i["id"] for i in only["items"]] == [upset.id] and only["total"] == 1
    assert admin_client.get("/api/call-logs", params={"needs_attention": ""}).json()["total"] == 2
    assert admin_client.get(f"/api/call-logs/{upset.id}").json()["attention_reason"] == "Asked for a person"

    rows = list(csv.DictReader(io.StringIO(admin_client.get("/api/call-logs/export").text)))
    assert sorted(row["needs_attention"] for row in rows) == ["", "yes"]


def test_a_tenant_row_reads_back(db, tenant):
    assert db.get(Tenant, tenant.id).frustration_detection is True
