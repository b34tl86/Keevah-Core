"""A staff member's optional email address: validated, tidied, unique in the organisation ignoring case."""
import json
import sqlite3

import pytest
from pydantic import ValidationError

from backend.models import StaffPin
from backend.schemas.tenant import StaffMember
from backend.services.backup import archive
from tests.conftest import make_tenant
from tests.test_backup import build, make_install

H = {"X-CSRF-Token": "test-csrf-token"}


def person(name, extension="1023", email=None):
    return {"name": name, "extension": extension, "department": None, "email": email}


def save(client, tenant, staff):
    return client.put(f"/api/tenants/{tenant.id}", json={"staff_directory": staff}, headers=H)


def test_an_email_is_saved_and_read_back(admin_client, tenant):
    staff = [person("Ana Diaz", email="ana@x.com"), person("Sam Lee")]
    resp = save(admin_client, tenant, staff)
    assert resp.status_code == 200, resp.json()
    saved = [{**p, "send_notes": "never"} for p in staff]
    assert resp.json()["staff_directory"] == saved
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["staff_directory"] == saved


def test_the_email_is_optional(admin_client, tenant):
    resp = save(admin_client, tenant, [{"name": "Ana Diaz", "extension": "1023", "department": None}])
    assert resp.status_code == 200, resp.json()
    assert resp.json()["staff_directory"][0]["email"] is None


def test_an_email_is_trimmed_and_its_domain_lower_cased():
    assert StaffMember(name="Ana Diaz", extension="1", email="  Ana@X.COM ").email == "Ana@x.com"
    assert StaffMember(name="Ana Diaz", extension="1", email="   ").email is None


@pytest.mark.parametrize("bad", ["ana", "ana@", "@x.com", "ana@x", "a b@x.com", "a" * 250 + "@x.com"])
def test_an_invalid_email_is_refused(admin_client, tenant, bad):
    assert save(admin_client, tenant, [person("Ana Diaz", email=bad)]).status_code == 422
    with pytest.raises(ValidationError):
        StaffMember(name="Ana Diaz", extension="1", email=bad)


def test_an_email_of_254_characters_is_allowed():
    email = "a" * 64 + "@" + "b" * 63 + "." + "c" * 63 + "." + "d" * 57 + ".com"
    assert len(email) == 254
    assert StaffMember(name="Ana Diaz", extension="1", email=email).email == email


def test_the_same_address_twice_is_refused_ignoring_case(admin_client, tenant):
    resp = save(admin_client, tenant, [person("Ana Diaz", email="Ana@x.com"), person("Ann Lee", email="ana@x.com")])
    assert resp.status_code == 422
    assert resp.json()["detail"] == "ana@x.com is already used by Ana Diaz."


def test_people_without_an_email_never_clash(admin_client, tenant):
    assert save(admin_client, tenant, [person("Ana Diaz"), person("Ann Lee")]).status_code == 200


def test_the_same_address_in_two_organisations_is_allowed(db, admin_client, super_admin_client, tenant):
    other = make_tenant(db, "Other Corp", "other")
    assert save(admin_client, tenant, [person("Ana Diaz", email="ana@x.com")]).status_code == 200
    assert save(super_admin_client, other, [person("Ana Diaz", email="ana@x.com")]).status_code == 200


def test_the_email_is_in_the_backup(db, engine, admin_client, tenant, tmp_path):
    assert save(admin_client, tenant, [person("Ana Diaz", email="ana@x.com")]).status_code == 200
    root = tmp_path / "live"
    root.mkdir()
    sources = make_install(root)
    sources.database.unlink()
    target = sqlite3.connect(sources.database)
    try:
        engine.raw_connection().driver_connection.backup(target)  # the database as the app holds it
    finally:
        target.close()
    out = tmp_path / "out"
    archive.read_verified(build(sources, tmp_path), out)
    con = sqlite3.connect(out / "database.db")
    try:
        (stored,) = con.execute("SELECT staff_directory FROM tenants").fetchone()
    finally:
        con.close()
    assert json.loads(stored)[0]["email"] == "ana@x.com"


def test_no_response_carries_a_pin_hash(db, admin_client, tenant):
    assert save(admin_client, tenant, [person("Ana Diaz", email="ana@x.com")]).status_code == 200
    assert admin_client.put(f"/api/tenants/{tenant.id}/staff-pins", json={"name": "Ana Diaz", "pin": "2580"},
                            headers=H).status_code == 204
    pin_hash = db.query(StaffPin).one().pin_hash
    for resp in (admin_client.get(f"/api/tenants/{tenant.id}"), save(admin_client, tenant, [person("Ana Diaz",
                 email="ana@x.com")]), admin_client.get("/api/tenants")):
        assert pin_hash not in resp.text and "pin_hash" not in resp.text and "2580" not in resp.text
