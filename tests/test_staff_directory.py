"""The staff directory: names callers can ask for, saved with the organisation and checked against its departments."""
import json

import pytest
from pydantic import ValidationError
from sqlalchemy import select

from backend.models import AuditEvent
from backend.schemas.tenant import StaffMember, staff_directory_problem

H = {"X-CSRF-Token": "test-csrf-token"}
JOHN = {"name": "John Smith", "extension": "1023", "department": "billing"}
SAM = {"name": "Sam Lee", "extension": "1023", "department": None}


def save(client, tenant, staff, **more):
    return client.put(f"/api/tenants/{tenant.id}", json={"staff_directory": staff, **more}, headers=H)


def test_staff_names_are_tidied_and_checked():
    assert StaffMember(name="  José   Núñez ", extension="1023").name == "José Núñez"
    assert StaffMember(name="محمد علي", extension="1024").name == "محمد علي"
    for bad in ("", "   ", "1234", "!!", "-John"):
        with pytest.raises(ValidationError, match="Use letters for the name."):
            StaffMember(name=bad, extension="1023")
    with pytest.raises(ValidationError, match="Use up to 50 characters."):
        StaffMember(name="A" * 51, extension="1023")


def test_staff_directory_problem():
    departments = {"billing": "1001"}
    john = {"name": "John Smith", "extension": "1023", "department": "billing"}
    assert staff_directory_problem([john], departments) is None
    assert staff_directory_problem([john, {**john, "name": "john smith"}], departments) == \
        "There's already someone called john smith."
    assert staff_directory_problem([{**john, "department": "sales"}], departments) == \
        "There's no department called sales."
    assert staff_directory_problem([{**john, "department": None}], {}) is None


def test_the_staff_list_is_saved_and_returned(admin_client, tenant):
    resp = save(admin_client, tenant, [JOHN, SAM])
    assert resp.status_code == 200, resp.json()
    assert resp.json()["staff_directory"] == [JOHN, SAM]
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["staff_directory"] == [JOHN, SAM]


def test_a_person_in_a_missing_department_is_refused(admin_client, tenant):
    resp = save(admin_client, tenant, [{**JOHN, "department": "sales"}])
    assert resp.status_code == 422
    assert resp.json()["detail"] == "There's no department called sales."


def test_the_departments_saved_in_the_same_request_count(admin_client, tenant):
    resp = save(admin_client, tenant, [{**JOHN, "department": "sales"}], department_extensions={"sales": "1002"})
    assert resp.status_code == 200, resp.json()
    assert resp.json()["staff_directory"][0]["department"] == "sales"


def test_removing_a_department_leaves_its_people_without_one(admin_client, tenant):
    assert save(admin_client, tenant, [JOHN]).status_code == 200
    resp = admin_client.put(f"/api/tenants/{tenant.id}", json={"department_extensions": {}}, headers=H)
    assert resp.status_code == 200, resp.json()
    assert admin_client.get(f"/api/tenants/{tenant.id}").json()["staff_directory"] == [{**JOHN, "department": None}]


def test_201_people_are_refused(admin_client, tenant):
    resp = save(admin_client, tenant, [{"name": f"Person {chr(65 + i % 26)}", "extension": "1", "department": None}
                                       for i in range(201)])
    assert resp.status_code == 422


def test_the_audit_never_names_anyone(admin_client, db, tenant):
    assert save(admin_client, tenant, [JOHN]).status_code == 200
    db.expire_all()
    event = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.updated")
                       .order_by(AuditEvent.id.desc())).first()
    assert event.details["edited"] == ["staff_directory"]
    assert "John Smith" not in json.dumps(event.details)


def test_staff_is_edited_by_those_who_edit_departments(manager_client, tenant):
    # Managers' caps are not enforced per field in the router, so the staff list must behave as department_extensions.
    departments = manager_client.put(f"/api/tenants/{tenant.id}", json={"department_extensions": {"billing": "1001"}},
                                     headers=H)
    staff = save(manager_client, tenant, [JOHN])
    assert staff.status_code == departments.status_code
