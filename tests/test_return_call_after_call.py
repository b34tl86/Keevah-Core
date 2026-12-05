"""Return calls (#58): the colleague's email, caller data requests and the Call logs filter."""
import uuid
from datetime import datetime

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, OutboundCall
from backend.services import email_service
from backend.services.email_service import RETURN_CALL_SUBJECT, SmtpConfig
from tests.conftest import make_member

SECRET = {"X-Internal-Secret": settings.internal_api_secret}
H = {"X-CSRF-Token": "test-csrf-token"}
NUMBER = "+971501234567"
MESSAGE = {"extension": "201", "confirmed": True, "outcome": "message"}


def ingest(client, tenant, **body):
    payload = {"call_uuid": str(uuid.uuid4()), "caller_id": NUMBER, "disposition": "voicemail",
               "started_at": "2026-12-04T10:00:00", "duration_seconds": 30, "voicemail_message": "Ring me.", **body}
    response = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)
    assert response.status_code == 201, response.text
    return response.json()


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(config, to, subject, *args, **kwargs):
        sent.append({"to": to, "subject": subject})
        return True, ""

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: SmtpConfig(
        host="smtp.example.com", port=587, username="u", password="p", from_email="calls@example.com", use_tls=True))
    return sent


def return_mails(outbox):
    return [m for m in outbox if m["subject"] == RETURN_CALL_SUBJECT]


@pytest.fixture
def members(db, tenant):
    make_member(db, tenant, "a@example.com", "staff", extension="201")
    make_member(db, tenant, "b@example.com", "staff", extension="201")
    make_member(db, tenant, "c@example.com", "staff", extension="202")
    make_member(db, tenant, "d@example.com", "staff", extension="201", is_active=False)
    make_member(db, tenant, "e@example.com", "staff", extension="201", accepted=False)


def test_a_message_for_the_colleague_emails_members_with_that_extension(client, tenant, members, outbox):
    ingest(client, tenant, return_call=MESSAGE)
    assert sorted(m["to"] for m in return_mails(outbox)) == ["a@example.com", "b@example.com"]


@pytest.mark.parametrize("record", [{"extension": "201", "outcome": "put_through"},
                                    {"extension": "201", "outcome": "declined"},
                                    {"extension": "201"}, None])
def test_no_email_unless_a_message_was_taken(client, tenant, members, outbox, record):
    ingest(client, tenant, return_call=record)
    assert not return_mails(outbox)


def test_no_member_with_the_extension_sends_nothing_extra(client, tenant, members, outbox):
    ingest(client, tenant, return_call={**MESSAGE, "extension": "299"})
    assert not return_mails(outbox)


def test_no_email_server_is_recorded_as_a_failure(client, db, tenant, members, monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)
    ingest(client, tenant, return_call=MESSAGE)
    failed = {e.details.get("to") for e in db.scalars(select(AuditEvent).where(
        AuditEvent.action == "call_logs.email_failed")) if e.details.get("reason") == email_service.NO_SERVER}
    assert {"a@example.com", "b@example.com"} <= failed


def test_caller_data_export_lists_and_erase_deletes_outbound_calls(owner_client, db, tenant):
    for number in (NUMBER, "+971551112222"):
        db.add(OutboundCall(tenant_id=tenant.id, extension="201", number_e164=number,
                            started_at=datetime(2026, 12, 4, 8), answered=False, pbx_call_id=number))
    db.commit()
    base = f"/api/tenants/{tenant.id}/caller-data"
    found = owner_client.post(f"{base}/search", json={"number": NUMBER}, headers=H).json()
    source = next(s for s in found["caller"]["sources"] if s["key"] == "outbound_calls")
    assert source["count"] == 1 and source["label"] == "Missed calls your team made to this number"
    exported = owner_client.post(f"{base}/export", json={"number": NUMBER}, headers=H).json()["outbound_calls"]
    assert [(e["extension"], e["number"], e["answered"]) for e in exported] == [("201", NUMBER, False)]
    assert owner_client.post(f"{base}/erase", json={"number": NUMBER, "confirm": NUMBER},
                             headers=H).status_code == 200
    assert [o.number_e164 for o in db.scalars(select(OutboundCall))] == ["+971551112222"]


def test_return_calls_filter(owner_client, client, tenant):
    ingest(client, tenant, return_call=MESSAGE)
    ingest(client, tenant)
    body = owner_client.get(f"/api/call-logs?tenant_id={tenant.id}&return_calls=true").json()
    assert body["total"] == 1 and body["items"][0]["return_call"]["extension"] == "201"
    assert owner_client.get(f"/api/call-logs?tenant_id={tenant.id}").json()["total"] == 2


def test_a_test_calls_email_to_the_colleague_says_so_in_the_subject(db, engine, tenant, members, outbox):
    from tests.conftest import make_call_log
    log = make_call_log(db, tenant, return_call=MESSAGE, is_test=True)
    email_service.send_return_call_message_job(tenant.id, log.id, engine)
    assert sorted(m["subject"] for m in outbox) == [f"[Test call] {RETURN_CALL_SUBJECT}"] * 2
