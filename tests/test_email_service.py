from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from backend.config import settings
from backend.models import CallLog, Disposition, Speaker, Tenant, Transcript
from backend.services.crypto import encrypt_value
from backend.services.email_service import (
    SmtpConfig,
    format_call_email,
    resolve_smtp_config,
    send_call_summary_job,
    should_send_email_for_call,
    test_smtp_connection,
)


def test_resolve_smtp_config_tenant_override(db):
    tenant = Tenant(
        name="Acme",
        subdomain="acme",
        pbx_host="10.0.0.1",
        ami_username="ami",
        ami_password_enc="dummy",
        ai_persona_prompt="Hi",
        ai_fallback_extension="0",
        notification_email="alerts@acme.com",
        smtp_host="smtp.tenant.com",
        smtp_port=465,
        smtp_username="user@tenant.com",
        smtp_password_enc=encrypt_value("tenant-secret"),
        smtp_from_email="noreply@acme.com",
        smtp_use_tls=True,
    )
    config = resolve_smtp_config(tenant)
    assert config is not None
    assert config.host == "smtp.tenant.com"
    assert config.port == 465
    assert config.username == "user@tenant.com"
    assert config.password == "tenant-secret"
    assert config.from_email == "noreply@acme.com"
    assert config.use_tls is True


def test_resolve_smtp_config_global_fallback(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", "smtp.global.com")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_username", "global-user")
    monkeypatch.setattr(settings, "smtp_password", "global-pass")
    monkeypatch.setattr(settings, "smtp_from_email", "system@keevah.ai")
    monkeypatch.setattr(settings, "smtp_use_tls", True)

    tenant = Tenant(
        name="Acme",
        subdomain="acme",
        pbx_host="10.0.0.1",
        ami_username="ami",
        ami_password_enc="dummy",
        ai_persona_prompt="Hi",
        ai_fallback_extension="0",
        notification_email="alerts@acme.com",
        smtp_host=None,
    )
    config = resolve_smtp_config(tenant)
    assert config is not None
    assert config.host == "smtp.global.com"
    assert config.port == 587
    assert config.username == "global-user"
    assert config.password == "global-pass"
    assert config.from_email == "system@keevah.ai"


def test_resolve_smtp_config_none(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)
    tenant = Tenant(
        name="Acme",
        subdomain="acme",
        pbx_host="10.0.0.1",
        ami_username="ami",
        ami_password_enc="dummy",
        ai_persona_prompt="Hi",
        ai_fallback_extension="0",
        smtp_host=None,
    )
    assert resolve_smtp_config(tenant) is None


def test_format_call_email():
    tenant = Tenant(name="Wayne Corp", subdomain="wayne")
    log = CallLog(
        caller_id="+15551234567",
        caller_name="Bruce Wayne",
        caller_company="Wayne Enterprises",
        reference_number="REF-999",
        intent_detected="billing_inquiry",
        disposition=Disposition.completed,
        duration_seconds=120,
        started_at=datetime(2026, 10, 23, 14, 30, 0, tzinfo=timezone.utc),
        ai_summary="Caller inquired about invoice status and confirmed payment.",
        action_items=["Send receipt to Bruce"],
        voicemail_message=None,
        callback_number="+15559876543",
    )
    log.transcripts = [
        Transcript(speaker=Speaker.ai, text="Hello, thank you for calling Wayne Corp."),
        Transcript(speaker=Speaker.caller, text="Hi, I am checking on my invoice."),
    ]

    subject, plain, html_body = format_call_email(tenant, log)
    assert "[Wayne Corp]" in subject
    assert "+15551234567" in subject
    assert "Bruce Wayne" in plain
    assert "REF-999" in plain
    assert "Send receipt to Bruce" in plain
    assert "Hello, thank you for calling" in plain

    assert "Wayne Enterprises" in html_body
    assert "Send receipt to Bruce" in html_body
    assert "Hello, thank you for calling Wayne Corp." in html_body


def test_should_send_email_for_call():
    normal_call = CallLog(
        disposition=Disposition.completed,
        voicemail_message=None,
        action_items=[],
    )
    voicemail_call = CallLog(
        disposition=Disposition.voicemail,
        voicemail_message="Please call back",
        action_items=[],
    )
    action_call = CallLog(
        disposition=Disposition.completed,
        voicemail_message=None,
        action_items=["Follow up on Tuesday"],
    )

    # "all" trigger sends for everything
    assert should_send_email_for_call("all", normal_call) is True
    assert should_send_email_for_call("all", voicemail_call) is True

    # "action_required" skips simple completed calls without actions
    assert should_send_email_for_call("action_required", normal_call) is False
    assert should_send_email_for_call("action_required", voicemail_call) is True
    assert should_send_email_for_call("action_required", action_call) is True


@pytest.mark.asyncio
async def test_test_smtp_connection_no_config(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)
    tenant = Tenant(name="Acme", subdomain="acme", smtp_host=None)
    ok, msg = await test_smtp_connection(tenant)
    assert ok is False
    assert "No SMTP server configured" in msg


@pytest.mark.asyncio
async def test_test_smtp_connection_with_mock():
    tenant = Tenant(
        name="Acme",
        subdomain="acme",
        notification_email="test@example.com",
        smtp_host="smtp.example.com",
        smtp_port=587,
    )
    with patch("backend.services.email_service._sync_send_email") as mock_send:
        mock_send.return_value = (True, "Email sent successfully")
        ok, msg = await test_smtp_connection(tenant)
        assert ok is True
        assert "Email sent successfully" in msg
        mock_send.assert_called_once()

