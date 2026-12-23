"""Tests for landline & shared-number caller recognition (#80)."""
from datetime import datetime, timezone

from backend.config import settings
from backend.models import CallLog, Contact, Disposition
from backend.services import phone_numbers, returning_callers
from telephony.gemini_audio_bridge import _returning_lines, build_tools

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}


def test_line_type_classification():
    assert phone_numbers.line_type("+971501234567", "971") == "mobile"
    assert phone_numbers.line_type("0501234567", "971") == "mobile"
    assert phone_numbers.line_type("+97142345678", "971") == "landline"
    assert phone_numbers.line_type("04 234 5678", "971") == "landline"
    assert phone_numbers.line_type("+442079460000", "971") == "international"
    assert phone_numbers.line_type("anonymous", "971") == "withheld"
    assert phone_numbers.line_type(None, "971") == "withheld"


def test_landline_never_sends_name_or_open_message_before_confirmation(db, tenant):
    contact = Contact(
        tenant_id=tenant.id,
        name="Tariq Al Mansoori",
        number="+97142345678",
        source="call",
        shared_number=True,
        company="Gulf Logistics",
    )
    db.add(contact)
    db.add(
        CallLog(
            tenant_id=tenant.id,
            caller_id="+97142345678",
            caller_name="Tariq Al Mansoori",
            disposition=Disposition.voicemail,
            duration_seconds=45,
            started_at=datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc).replace(tzinfo=None),
        )
    )
    db.commit()

    ctx = returning_callers.context(db, tenant, "+97142345678")
    assert ctx == {"line_type": "landline", "shared": True}
    assert "name" not in ctx
    assert "open_message" not in ctx

    prompt_lines = _returning_lines(ctx)
    assert "Tariq" not in prompt_lines
    assert "confirm_shared_caller" in prompt_lines

    tools = build_tools({"sales": "300"}, shared_caller=True)
    names = [d["name"] for d in tools[0]["function_declarations"]]
    assert "confirm_shared_caller" in names


def test_confirm_shared_caller_endpoint_matches_only_confirmed_name(client, db, tenant):
    contact = Contact(
        tenant_id=tenant.id,
        name="Tariq Al Mansoori",
        number="+97142345678",
        source="call",
        shared_number=True,
        shared_names=[{"name": "Tariq Al Mansoori", "last_called_at": "2026-12-22T09:00:00"}],
        company="Gulf Logistics",
    )
    db.add(contact)
    db.commit()

    # Different person on the same landline: no match, no leak
    miss = client.post(
        "/internal/caller-context",
        headers=SECRET,
        json={"tenant_id": tenant.id, "caller_id": "+97142345678", "given_name": "Nadia"},
    )
    assert miss.status_code == 200
    assert miss.json() == {"matched": False}

    # Matching name confirms identity and returns context
    hit = client.post(
        "/internal/caller-context",
        headers=SECRET,
        json={"tenant_id": tenant.id, "caller_id": "+97142345678", "given_name": "Tariq Al Mansoori"},
    )
    assert hit.status_code == 200
    assert hit.json()["matched"] is True
    assert hit.json()["name"] == "Tariq Al Mansoori"
    assert hit.json()["company"] == "Gulf Logistics"


def test_shared_landline_records_shared_names_without_rename_suggestion(db, tenant):
    call1 = CallLog(
        tenant_id=tenant.id,
        caller_id="+97142345678",
        caller_name="Tariq",
        disposition=Disposition.completed,
        duration_seconds=30,
        started_at=datetime(2026, 12, 22, 9, 0, tzinfo=timezone.utc).replace(tzinfo=None),
    )
    returning_callers.after_call(db, tenant, call1)
    db.flush()

    contact = db.query(Contact).filter_by(tenant_id=tenant.id, number="+97142345678").one()
    assert contact.shared_number is True
    assert [e["name"] for e in contact.shared_names] == ["Tariq"]

    call2 = CallLog(
        tenant_id=tenant.id,
        caller_id="+97142345678",
        caller_name="Nadia",
        disposition=Disposition.completed,
        duration_seconds=30,
        started_at=datetime(2026, 12, 22, 10, 0, tzinfo=timezone.utc).replace(tzinfo=None),
    )
    returning_callers.after_call(db, tenant, call2)
    db.flush()

    db.refresh(contact)
    assert contact.suggested_name is None
    assert {e["name"] for e in contact.shared_names} == {"Tariq", "Nadia"}


def test_caller_settings_saves_recognise_landline_callers(admin_client, tenant):
    resp = admin_client.put(
        f"/api/tenants/{tenant.id}/caller-settings",
        headers=H,
        json={
            "recognise_callers": True,
            "recognise_landline_callers": True,
            "recognise_days": 30,
            "save_caller_contacts": True,
            "country_code": "971",
        },
    )
    assert resp.status_code == 200, resp.json()
    assert resp.json()["recognise_landline_callers"] is True
