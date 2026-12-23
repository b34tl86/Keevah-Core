"""Tests for after-hours department transfers (#82)."""
from datetime import datetime, timezone

import pytest

from backend.config import settings
from telephony.call_session import CallContext, CallSession, Timing
from telephony.gemini_audio_bridge import ToolCall
from telephony.hours import available_departments, department_is_available, office_note

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
OFFICE_HOURS = {"mon": [["09:00", "17:00"]]}
AFTER_HOURS_NOW = datetime(2026, 12, 21, 22, 0, tzinfo=timezone.utc)  # Monday 22:00 UTC (closed)
OPEN_HOURS_NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)  # Monday 12:00 UTC (open)


def test_department_availability_modes():
    opts = {
        "security": {"hours_mode": "always", "after_hours_reasons": "gate, emergency"},
        "maintenance": {"hours_mode": "custom", "opening_hours": {"mon": [["18:00", "23:00"]]}},
        "sales": {"hours_mode": "office"},
    }
    depts = {"security": "400", "maintenance": "401", "sales": "300"}

    # After office hours (22:00): security (24/7) and maintenance (18:00-23:00) are available; sales is closed.
    avail_after = available_departments(depts, opts, OFFICE_HOURS, "UTC", AFTER_HOURS_NOW)
    assert avail_after == {"security": "400", "maintenance": "401"}
    assert department_is_available("sales", opts, OFFICE_HOURS, "UTC", AFTER_HOURS_NOW) is False

    # During office hours (12:00): security (24/7) and sales (office) are available; maintenance (18:00-23:00) is closed.
    avail_open = available_departments(depts, opts, OFFICE_HOURS, "UTC", OPEN_HOURS_NOW)
    assert avail_open == {"security": "400", "sales": "300"}


def test_office_note_mentions_only_available_after_hours_departments():
    opts = {"security": {"hours_mode": "always", "after_hours_reasons": "gate, delivery, emergency"}}
    note = office_note(
        OFFICE_HOURS,
        "UTC",
        AFTER_HOURS_NOW,
        after_hours_departments={"security": "400"},
        department_options=opts,
    )
    assert "security (for gate, delivery, emergency)" in note
    assert "sales" not in note

    plain = office_note(OFFICE_HOURS, "UTC", AFTER_HOURS_NOW)
    assert "Nobody can take a transferred call" in plain


def _make_session(config_overrides: dict | None = None):
    class FakeBridge:
        def __init__(self):
            self.tool_results = []
            self.transcripts = []

        async def send_tool_result(self, call, result):
            self.tool_results.append((call.name, result))

        async def send_audio(self, data):
            pass

        async def recv_audio(self):
            return None

        async def notify(self, msg):
            pass

    class FakeConsults:
        pass

    config = {
        "tenant_name": "INKAS",
        "opening_hours": OFFICE_HOURS,
        "time_zone": "UTC",
        "department_extensions": {"security": "400", "sales": "300"},
        "department_options": {
            "security": {"transfer": "cold", "hours_mode": "always", "after_hours_reasons": "gate, emergency"},
            "sales": {"transfer": "cold", "hours_mode": "office"},
        },
        "ai_fallback_extension": "100",
        "press_zero_enabled": True,
        "after_hours_press_zero_department": "security",
    }
    if config_overrides:
        config.update(config_overrides)

    ctx = CallContext(
        call_uuid="uuid-82",
        channel="SIP/test",
        caller_id="+971500000001",
        caller_name="Test",
        started_at=AFTER_HOURS_NOW,
        tenant_id=1,
        trunk="trunk-1",
        config=config,
    )

    class FakeTransferer:
        def __init__(self):
            self.redirected = []

        async def redirect(self, channel, ext, moh=None):
            self.redirected.append(ext)
            return True

        async def cold_transfer(self, channel, ext, moh=None):
            self.redirected.append(ext)
            return True

    class FakeBackend:
        async def post_live(self, *a, **kw):
            pass

        async def record_live(self, *a, **kw):
            pass

        async def finish_call(self, *a, **kw):
            pass

    async def fake_summarize(*a, **kw):
        return None

    bridge = FakeBridge()
    transferer = FakeTransferer()
    session = CallSession(
        ctx,
        bridge,
        None,
        None,
        FakeBackend(),
        None,
        fake_summarize,
        timing=Timing(),
        consults=FakeConsults(),
    )
    session.transferer = transferer
    return session, bridge, transferer


@pytest.mark.asyncio
async def test_after_hours_transfer_blocked_for_closed_dept_and_allowed_for_24_7(monkeypatch):
    monkeypatch.setattr("telephony.hours._now", lambda: AFTER_HOURS_NOW)
    session, bridge, transferer = _make_session()

    # Closed department is refused in code before ringing
    ended = await session._on_transfer(ToolCall("c1", "transfer_call", {"department": "sales"}))
    assert ended is False
    assert transferer.redirected == []
    assert "closed right now" in bridge.tool_results[-1][1]["reason"]

    # 24/7 department succeeds and records after_hours=True
    ended = await session._on_transfer(ToolCall("c2", "transfer_call", {"department": "security"}))
    assert ended is True
    assert transferer.redirected == ["400"]
    assert session.transfer_attempts[-1]["after_hours"] is True


def test_press_zero_after_hours_uses_configured_department(monkeypatch):
    monkeypatch.setattr("telephony.hours._now", lambda: AFTER_HOURS_NOW)
    session, _, _ = _make_session()
    assert session._press_zero_extension() == "400"

    # During open hours, press 0 uses the normal fallback extension
    monkeypatch.setattr("telephony.hours._now", lambda: OPEN_HOURS_NOW)
    assert session._press_zero_extension() == "100"


def test_api_saves_and_validates_after_hours_options(admin_client, tenant):
    resp = admin_client.put(
        f"/api/tenants/{tenant.id}",
        headers=H,
        json={
            "department_extensions": {"billing": "1001", "security": "400"},
            "department_options": {
                "security": {
                    "transfer": "warm",
                    "ring": "department",
                    "hours_mode": "always",
                    "after_hours_reasons": "gate, emergency",
                    "backup_number": "+971501234567",
                }
            },
            "after_hours_press_zero_department": "security",
        },
    )
    assert resp.status_code == 200, resp.json()
    body = resp.json()
    assert body["after_hours_press_zero_department"] == "security"
    assert body["department_options"]["security"]["hours_mode"] == "always"
    assert body["department_options"]["security"]["after_hours_reasons"] == "gate, emergency"

    # Custom hours without periods is rejected
    bad = admin_client.put(
        f"/api/tenants/{tenant.id}",
        headers=H,
        json={
            "department_extensions": {"billing": "1001", "security": "400"},
            "department_options": {"security": {"transfer": "warm", "ring": "department", "hours_mode": "custom"}},
        },
    )
    assert bad.status_code == 422


def test_call_log_keeps_an_after_hours_transfer_attempt():
    """Telephony marks a transfer made while the office was closed; the call log must accept and keep it (#82)."""
    from backend.schemas.call_log import TransferAttempt

    closed = TransferAttempt.model_validate(
        {"department": "security", "style": "cold", "outcome": "put_through", "after_hours": True})
    assert closed.model_dump()["after_hours"] is True
    open_ = TransferAttempt.model_validate({"department": "sales", "style": "warm", "outcome": "accepted"})
    assert "after_hours" not in open_.model_dump()
