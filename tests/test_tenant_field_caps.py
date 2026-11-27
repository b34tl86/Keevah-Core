"""Reception settings by field: PUT /api/tenants/{id} checks only the fields whose value actually changes, each against
its capability (permissions.TENANT_FIELD_CAPS). Managers edit departments and hours; reception fields and the AI notice
are Owners' and Admins'; name, status and phone wiring are operators'."""
from fastapi.testclient import TestClient

from backend.models import MemberRole
from backend.permissions import TENANT_FIELD_CAPS
from backend.routers.tenants import OPERATOR_ONLY_FIELDS
from backend.schemas.tenant import SUPER_ADMIN_TENANT_FIELDS, TenantUpdate
from tests.conftest import authenticate, make_member

H = {"X-CSRF-Token": "test-csrf-token"}
DEPARTMENTS = {"billing": "1001", "support": "1002", "sales": "1003"}
# What the form sends: everything a member's form shows (no operator fields, no passwords, the notice on its own card).
FORM_FIELDS = set(TenantUpdate.model_fields) - SUPER_ADMIN_TENANT_FIELDS - {"ami_password", "ai_notice_template"}


def url(tenant) -> str:
    return f"/api/tenants/{tenant.id}"


def test_a_manager_reads_settings_and_saves_departments(manager_client, tenant):
    assert manager_client.get(url(tenant)).status_code == 200
    resp = manager_client.put(url(tenant), json={"department_extensions": DEPARTMENTS}, headers=H)
    assert resp.status_code == 200 and resp.json()["department_extensions"] == DEPARTMENTS


def test_a_manager_cannot_change_reception_fields_or_the_notice(manager_client, tenant):
    for body in ({"pbx_host": "10.0.0.9"}, {"ai_notice_template": "Hello from {organisation}."}):
        resp = manager_client.put(url(tenant), json=body, headers=H)
        assert (resp.status_code, resp.json()["detail"]) == (403, "Insufficient permissions")


def test_only_operators_change_operator_fields(owner_client, super_admin_client, tenant):
    resp = owner_client.put(url(tenant), json={"name": "Harbourline Logistics"}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (403, OPERATOR_ONLY_FIELDS)
    assert super_admin_client.put(url(tenant), json={"name": "Harbourline Logistics"}, headers=H).status_code == 200


def test_unchanged_values_need_no_capability(manager_client, owner_client, tenant):
    assert manager_client.put(url(tenant), json={"pbx_host": tenant.pbx_host}, headers=H).status_code == 200
    assert owner_client.put(url(tenant), json={"name": tenant.name}, headers=H).status_code == 200


def test_a_field_missing_from_the_map_is_refused(owner_client, tenant, monkeypatch):
    monkeypatch.delitem(TENANT_FIELD_CAPS, "ring_seconds")
    assert owner_client.put(url(tenant), json={"ring_seconds": 40}, headers=H).status_code == 403


def test_a_department_limited_manager_edits_neither_departments_nor_hours(app, db, tenant):
    limited = authenticate(TestClient(app), make_member(db, tenant, "lm@test.com", MemberRole.manager,
                                                        departments=["support"]))
    assert limited.put(url(tenant), json={"department_extensions": {"billing": "1001"}}, headers=H).status_code == 403
    assert limited.put(url(tenant), json={"opening_hours": {"mon": [["09:00", "17:00"]]}}, headers=H).status_code == 403


def test_staff_cannot_read_settings(staff_client, tenant):
    assert staff_client.get(url(tenant)).status_code == 403


def test_manager_saves_the_whole_form_with_only_a_department_changed(manager_client, owner_client, db, tenant):
    """Review Focus 1: values that come back spelt differently aren't changes (blank or null, untrimmed text,
    opening-hours days in another order, department options with their defaults filled in)."""
    tenant.opening_hours = {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]]}
    tenant.department_options = {"billing": {"transfer": "cold"}}  # saved before the defaults existed
    db.commit()
    body = {k: v for k, v in owner_client.get(url(tenant)).json().items() if k in FORM_FIELDS}
    body |= {"receptionist_name": "", "notification_email": "",
             "ai_persona_prompt": f"  {tenant.ai_persona_prompt}  ",
             "opening_hours": {"tue": [["09:00", "18:00"]], "mon": [["09:00", "18:00"]]},
             "department_options": {"billing": {"transfer": "cold", "notes_email": None, "send_notes": "never"}},
             "department_extensions": DEPARTMENTS}
    resp = manager_client.put(url(tenant), json=body, headers=H)
    assert resp.status_code == 200, resp.json()
    assert resp.json()["department_extensions"] == DEPARTMENTS


def test_the_ai_notice_preview_needs_the_notice_capability(manager_client, tenant):
    assert manager_client.post(f"{url(tenant)}/ai-notice/preview", headers=H).status_code == 403


def test_setup_and_connection_tests_need_their_capabilities(manager_client, tenant):
    assert manager_client.get(f"{url(tenant)}/setup").status_code == 403
    assert manager_client.post(f"{url(tenant)}/test-pbx", headers=H).status_code == 403
    assert manager_client.get(f"{url(tenant)}/test-calls").status_code == 403


def test_platform_routes_refuse_members(owner_client):
    assert owner_client.get("/api/system/status").status_code == 403
    assert owner_client.get("/api/tenants").status_code == 403


def test_platform_routes_answer_404_for_an_unknown_organisation(super_admin_client):
    resp = super_admin_client.delete("/api/tenants/9999", headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")


def test_attachment_domains_need_full_access_as_well_as_the_email_summaries_permission(app, db, tenant):
    """T19 as amended: only Owners and Admins (and operators) set the allowed domains, whatever a custom role holds."""
    from backend.permissions import Cap
    from backend.services import roles
    from tests.test_roles import custom_role
    assert TENANT_FIELD_CAPS["report_attachment_domains"] == TENANT_FIELD_CAPS["notification_email"]  # the first gate
    with_cap = make_member(db, tenant, "lead@test.com", MemberRole.staff)
    roles.assign(with_cap.memberships[0], custom_role(db, tenant, "Desk lead", Cap.SETTINGS_VIEW, Cap.SETTINGS_RECEPTION))
    without = make_member(db, tenant, "view@test.com", MemberRole.staff)
    roles.assign(without.memberships[0], custom_role(db, tenant, "Viewer", Cap.SETTINGS_VIEW))
    db.commit()
    ok = authenticate(TestClient(app), with_cap)
    r = ok.put(url(tenant), json={"report_attachment_domains": ["gmail.com"]}, headers=H)
    assert (r.status_code, r.json()["detail"]) == (403, "Only an Owner or Admin can change the allowed email domains.")
    assert ok.put(url(tenant), json={"notification_email": "desk@test.com"}, headers=H).status_code == 200
    no = authenticate(TestClient(app), without)
    assert no.put(url(tenant), json={"report_attachment_domains": ["gmail.com"]}, headers=H).status_code == 403
