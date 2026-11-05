"""Settings → Contacts and each person's dial-out PIN; the organisation's dial-out settings."""
import json
from datetime import datetime, timedelta

import pytest

from backend.models import AuditEvent, Contact, StaffPin
from backend.services import contacts, staff_pins
from tests.conftest import make_member

H = {"X-CSRF-Token": "test-csrf-token"}
JOHN = {"name": "John Smith", "extension": "1023", "department": None}
NOW = datetime(2026, 11, 5, 12, 0)


@pytest.fixture
def with_john(db, tenant):
    tenant.staff_directory = [JOHN, {"name": "Sam Lee", "extension": "1024", "department": None}]
    db.commit()
    return tenant


def _audit(db, prefix):
    db.expire_all()
    return [(e.action, e.details) for e in db.query(AuditEvent).order_by(AuditEvent.id) if e.action.startswith(prefix)]


# ------------------------------------------------------------------ PINs


@pytest.mark.parametrize(("pin", "problem"), [
    ("2580", None), ("135790", None), ("1357", None),
    ("123", staff_pins.BAD_FORMAT), ("1234567", staff_pins.BAD_FORMAT), ("12a4", staff_pins.BAD_FORMAT),
    ("١٢٣٤", staff_pins.BAD_FORMAT),  # Arabic-Indic digits aren't keypad digits
    ("1111", staff_pins.TOO_EASY), ("1234", staff_pins.TOO_EASY), ("654321", staff_pins.TOO_EASY),
])
def test_what_makes_a_pin(pin, problem):
    assert staff_pins.pin_problem(pin) == problem


def test_a_pin_is_set_for_someone_on_the_saved_list_and_never_shown(db, admin_client, with_john):
    url = f"/api/tenants/{with_john.id}/staff-pins"
    nobody = admin_client.put(url, json={"name": "Nobody", "pin": "2580"}, headers=H)
    assert nobody.status_code == 422 and nobody.json()["detail"][0]["loc"] == ["body", "name"]
    easy = admin_client.put(url, json={"name": "John Smith", "pin": "1234"}, headers=H)
    assert easy.status_code == 422 and easy.json()["detail"][0]["msg"] == staff_pins.TOO_EASY

    assert admin_client.put(url, json={"name": "John Smith", "pin": "2580"}, headers=H).status_code == 204
    tenant = admin_client.get(f"/api/tenants/{with_john.id}").json()
    assert tenant["staff_with_pin"] == ["John Smith"]
    assert "2580" not in json.dumps(tenant)
    row = db.query(StaffPin).one()
    assert row.pin_hash != "2580" and "2580" not in json.dumps(_audit(db, "staff."))
    assert _audit(db, "staff.") == [("staff.pin_set", {"person": "John Smith"})]

    assert admin_client.delete(f"{url}/John%20Smith", headers=H).status_code == 204
    assert admin_client.delete(f"{url}/John%20Smith", headers=H).status_code == 204  # gone already: the same
    assert admin_client.get(f"/api/tenants/{with_john.id}").json()["staff_with_pin"] == []
    assert [a for a, _ in _audit(db, "staff.")] == ["staff.pin_set", "staff.pin_removed"]


def test_renaming_or_removing_someone_removes_their_pin(db, admin_client, with_john):
    staff_pins.set_pin(db, with_john, "John Smith", "2580")
    staff_pins.set_pin(db, with_john, "Sam Lee", "9753")
    db.commit()
    body = {"staff_directory": [{**JOHN, "name": "Jon Smith"}]}
    assert admin_client.put(f"/api/tenants/{with_john.id}", json=body, headers=H).status_code == 200
    assert admin_client.get(f"/api/tenants/{with_john.id}").json()["staff_with_pin"] == []
    removed = [d["person"] for a, d in _audit(db, "staff.pin_removed")]
    assert sorted(removed) == ["John Smith", "Sam Lee"]


def test_wrong_pins_lock_after_five_in_an_hour(db, with_john):
    staff_pins.set_pin(db, with_john, "John Smith", "2580")
    db.commit()
    assert staff_pins.verify(db, with_john.id, "Sam Lee", "2580", NOW) == "no_pin"
    for _ in range(4):
        assert staff_pins.verify(db, with_john.id, "John Smith", "0000", NOW) == "wrong_pin"
    assert staff_pins.verify(db, with_john.id, "John Smith", "0000", NOW) == "locked_now"
    assert staff_pins.verify(db, with_john.id, "John Smith", "2580", NOW + timedelta(minutes=30)) == "locked"
    assert staff_pins.verify(db, with_john.id, "John Smith", "2580", NOW + timedelta(minutes=61)) == "ok"


def test_wrong_pins_an_hour_apart_dont_add_up(db, with_john):
    staff_pins.set_pin(db, with_john, "John Smith", "2580")
    db.commit()
    for _ in range(4):
        staff_pins.verify(db, with_john.id, "John Smith", "0000", NOW)
    assert staff_pins.verify(db, with_john.id, "John Smith", "0000", NOW + timedelta(minutes=61)) == "wrong_pin"


# ------------------------------------------------------------------ the organisation's settings


def test_dial_out_settings_are_saved_and_checked(admin_client, tenant):
    url = f"/api/tenants/{tenant.id}"
    assert admin_client.get(url).json()["dial_out_enabled"] is False
    bad = admin_client.put(url, json={"outside_line_prefix": "9a"}, headers=H)
    assert bad.status_code == 422 and "Use up to 4 digits, or leave it empty." in bad.json()["detail"][0]["msg"]
    saved = admin_client.put(url, json={"dial_out_enabled": True, "outside_line_prefix": "9"}, headers=H).json()
    assert saved["dial_out_enabled"] is True and saved["outside_line_prefix"] == "9"


def test_a_manager_cannot_manage_pins_or_contacts(db, app, tenant, with_john):
    from fastapi.testclient import TestClient

    from tests.conftest import authenticate

    manager = make_member(db, tenant, "manager@test.com", __import__("backend.models", fromlist=["MemberRole"]).MemberRole.manager)
    client = authenticate(TestClient(app), manager)
    assert client.get(f"/api/tenants/{tenant.id}/contacts").status_code == 403
    assert client.put(f"/api/tenants/{tenant.id}/staff-pins", json={"name": "John Smith", "pin": "2580"},
                      headers=H).status_code == 403


# ------------------------------------------------------------------ contacts


def test_contacts_are_added_listed_edited_and_deleted(db, admin_client, tenant):
    url = f"/api/tenants/{tenant.id}/contacts"
    made = admin_client.post(url, json={"name": "  Ahmed   at Emaar ", "number": "050 123 4567"}, headers=H)
    assert made.status_code == 201
    contact = made.json()
    assert (contact["name"], contact["number"], contact["times_dialled"]) == ("Ahmed at Emaar", "+971501234567", 0)
    assert contact["created_by"]
    admin_client.post(url, json={"name": "bayut (sales)", "number": "+971 4 234 5678"}, headers=H)
    assert [c["name"] for c in admin_client.get(url).json()] == ["Ahmed at Emaar", "bayut (sales)"]

    edited = admin_client.put(f"{url}/{contact['id']}", json={"name": "Ahmed (Emaar)", "number": "0501234567"},
                              headers=H)
    assert edited.status_code == 200 and edited.json()["name"] == "Ahmed (Emaar)"
    assert admin_client.delete(f"{url}/{contact['id']}", headers=H).status_code == 204
    assert [a for a, _ in _audit(db, "contact.")] == ["contact.created", "contact.created", "contact.updated",
                                                       "contact.deleted"]


@pytest.mark.parametrize(("body", "field", "message"), [
    ({"name": "", "number": "050 123 4567"}, "name", contacts.NO_NAME),
    ({"name": "Ahmed; DROP", "number": "050 123 4567"}, "name", contacts.BAD_NAME),
    ({"name": "Ahmed", "number": "+44 20 7946 0958"}, "number", contacts.BAD_NUMBER),
    ({"name": "Ahmed", "number": "0900 123 456"}, "number", contacts.BAD_NUMBER),
    ({"name": "sara", "number": "050 999 9999"}, "name", "There's already a contact called Sara."),
    ({"name": "Someone", "number": "0507654321"}, "number", "050 765 4321 is already saved as Sara."),
])
def test_contact_problems_go_under_their_field(db, admin_client, tenant, body, field, message):
    db.add(Contact(tenant_id=tenant.id, name="Sara", number="+971507654321"))
    db.commit()
    response = admin_client.post(f"/api/tenants/{tenant.id}/contacts", json=body, headers=H)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert response.json()["detail"][0]["msg"] == message


def test_another_organisations_contact_is_not_found(db, admin_client, tenant):
    from tests.conftest import make_tenant

    other = make_tenant(db, "Other", "other")
    theirs = Contact(tenant_id=other.id, name="Theirs", number="+971501111111")
    db.add(theirs)
    db.commit()
    url = f"/api/tenants/{tenant.id}/contacts/{theirs.id}"
    assert admin_client.put(url, json={"name": "Mine", "number": "0501111111"}, headers=H).status_code == 404
    assert admin_client.delete(url, headers=H).status_code == 404


def test_up_to_1000_contacts(db, admin_client, tenant, monkeypatch):
    monkeypatch.setattr(contacts, "MAX_CONTACTS", 2)
    url = f"/api/tenants/{tenant.id}/contacts"
    admin_client.post(url, json={"name": "A", "number": "0501111111"}, headers=H)
    admin_client.post(url, json={"name": "B", "number": "0502222222"}, headers=H)
    full = admin_client.post(url, json={"name": "C", "number": "0503333333"}, headers=H)
    assert full.status_code == 409 and full.json()["detail"] == contacts.TOO_MANY


def test_a_dialled_number_is_saved_once_and_counted(db, tenant):
    assert contacts.record_dialled(db, tenant.id, "+971501234567", "Ahmed at Emaar", "John Smith", NOW) == "Ahmed at Emaar"
    assert contacts.record_dialled(db, tenant.id, "+971501234567", "Someone else", "Sam Lee", NOW) == "Ahmed at Emaar"
    contact = db.query(Contact).one()
    assert (contact.times_dialled, contact.last_dialled_by, contact.created_by) == (2, "Sam Lee", "John Smith")
    # No name, or a name another number has: told apart by the number.
    assert contacts.record_dialled(db, tenant.id, "+97142345678", None, "John Smith", NOW) == "04 234 5678"
    assert contacts.record_dialled(db, tenant.id, "+971559876543", "ahmed at emaar", "John Smith", NOW) == \
        "ahmed at emaar (055 987 6543)"


# ------------------------------------------------------------------ the telephony service's side


from backend.config import settings  # noqa: E402

SECRET = {"X-Internal-Secret": settings.internal_api_secret}


@pytest.fixture
def dialling(db, with_john):
    with_john.dial_out_enabled, with_john.outside_line_prefix = True, "9"
    staff_pins.set_pin(db, with_john, "John Smith", "2580")
    db.add(Contact(tenant_id=with_john.id, name="Bayut", number="+97142345678"))
    db.commit()
    return with_john


def _dial(client, tenant, **body):
    payload = {"tenant_id": tenant.id, "call_uuid": "c-1", "staff": "John Smith", "pin": "2580",
               "number": "050 123 4567", "name": "Ahmed at Emaar", **body}
    return client.post("/internal/dial-out", json=payload, headers=SECRET).json()


def test_the_config_carries_dial_out_only_when_on(client, db, dialling):
    config = client.get(f"/internal/config/{dialling.id}", headers=SECRET).json()
    assert config["dial_out_enabled"] is True and config["outside_line_prefix"] == "9"
    assert config["contacts"] == [{"name": "Bayut", "number": "+97142345678"}]
    assert "2580" not in json.dumps(config) and "pin" not in json.dumps(config).lower()
    dialling.dial_out_enabled = False
    db.commit()
    assert client.get(f"/internal/config/{dialling.id}", headers=SECRET).json()["contacts"] == []


def test_a_right_pin_dials_and_saves_the_number(client, db, dialling):
    result = _dial(client, dialling)
    assert result == {"ok": True, "reason": None, "dial": "90501234567", "number": "+971501234567",
                      "contact": "Ahmed at Emaar"}
    assert db.query(Contact).filter_by(number="+971501234567").one().last_dialled_by == "John Smith"
    assert _audit(db, "call.dialled_out")[0][1]["number"] == "+971501234567"
    # A saved contact, dialled by its number.
    assert _dial(client, dialling, number="+97142345678", name=None)["contact"] == "Bayut"


@pytest.mark.parametrize(("body", "reason"), [
    ({"pin": "0000"}, "wrong_pin"),
    ({"staff": "Sam Lee"}, "no_pin"),
    ({"staff": "Not On The List"}, "no_pin"),
    ({"number": "+44 20 7946 0958"}, "bad_number"),
    ({"number": "0900 123 456"}, "bad_number"),
])
def test_nothing_is_dialled_without_a_right_pin_and_a_uae_number(client, db, dialling, body, reason):
    result = _dial(client, dialling, **body)
    assert result["ok"] is False and result["reason"] == reason and result["dial"] is None
    assert db.query(Contact).filter_by(number="+971501234567").count() == 0
    assert _audit(db, "call.dialled_out") == []


def test_dial_out_off_refuses_everything(client, db, dialling):
    dialling.dial_out_enabled = False
    db.commit()
    assert _dial(client, dialling)["reason"] == "off"


def test_the_fifth_wrong_pin_locks_and_is_audited_once(client, db, dialling):
    for _ in range(4):
        assert _dial(client, dialling, pin="0000")["reason"] == "wrong_pin"
    assert _dial(client, dialling, pin="0000")["reason"] == "locked"
    assert _dial(client, dialling)["reason"] == "locked"  # even with the right PIN, for an hour
    assert [a for a, _ in _audit(db, "staff.pin_locked")] == ["staff.pin_locked"]
    assert len(_audit(db, "staff.pin_failed")) == 5
    assert "0000" not in json.dumps(_audit(db, "staff."))


def test_a_dial_out_on_a_call_record_isnt_counted_as_put_through(db, tenant):
    from backend.services.call_tally import _breakdown_keys

    attempts = [{"department": None, "person": "John Smith", "dialled": "+971501234567", "contact": "Ahmed",
                 "style": "cold", "outcome": "put_through", "notes_due": False}]
    assert _breakdown_keys(tenant, "other", None, attempts) == [("intent", "other")]
