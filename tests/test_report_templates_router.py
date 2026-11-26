import json

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, ReportTemplate, Role
from backend.services import roles
from backend.services.reports import templates
from tests.conftest import authenticate, make_member
from tests.report_helpers import make_template
from tests.test_reports_router import CSRF, DAY


def save(client, query="", **body):
    return client.post(f"/api/reports/templates{query}", headers=CSRF,
                       json={"name": "Weekly calls", "report_key": "call_detail", "filters": DAY, **body})


def test_templates_path_is_not_a_report_key(owner_client, db, tenant, owner):
    resp = save(owner_client, filters={**DAY, "tenant_id": 999})
    assert resp.status_code == 201 and resp.json()["report_key"] == "call_detail"
    row = db.get(ReportTemplate, resp.json()["id"])
    assert (row.tenant_id, row.owner_user_id, row.owner_membership_id) == (tenant.id, owner.id, owner.memberships[0].id)
    assert "tenant_id" not in row.filters and resp.json()["shared_with"] == []


def test_template_name_rules(owner_client):
    for bad in ("", "   ", "x" * 81, "Weekly\r\nBcc: x", "Weekly‮"):
        assert save(owner_client, name=bad).status_code == 422, bad
    assert save(owner_client, name="  " + "ع" * 80 + " ").json()["name"] == "ع" * 80


def test_template_quota_and_size_cap(owner_client, manager_client, monkeypatch):
    monkeypatch.setattr(templates, "FILTERS_LIMIT", 200)  # today's ReportFilters can't reach 16 KB
    too_long = save(owner_client, filters={**DAY, "people": ["x" * 120] * 3})
    assert too_long.status_code == 422 and too_long.json()["detail"] == templates.FILTERS_TOO_LONG
    monkeypatch.setattr(templates, "FILTERS_LIMIT", 16 * 1024)
    monkeypatch.setattr(templates, "PERSON_LIMIT", 2)
    monkeypatch.setattr(templates, "ORGANISATION_LIMIT", 3)
    assert [save(owner_client).status_code for _ in range(3)] == [201, 201, 409]
    assert save(manager_client).status_code == 201
    full = save(manager_client)
    assert full.status_code == 409
    assert full.json()["detail"] == "This organisation has 3 templates. Delete one to save another."


def test_shares_need_share_report_templates(owner_client, manager_client, db):
    shares = {"roles": [roles.builtin(db, "manager").id], "departments": ["billing"]}
    assert save(manager_client, shares=shares).status_code == 403
    body = save(owner_client, shares=shares).json()
    assert body["shared_with"] == ["Billing", "Manager"] and body["shares"]["departments"] == ["billing"]


def test_share_refused_in_all_organisations_view(super_admin_client, db):
    refused = save(super_admin_client, shares={"departments": ["billing"]})
    assert refused.status_code == 422 and refused.json()["detail"] == templates.SHARE_ALL_ORGS
    saved = save(super_admin_client)
    assert saved.status_code == 201 and db.get(ReportTemplate, saved.json()["id"]).tenant_id is None
    put = super_admin_client.put(f"/api/reports/templates/{saved.json()['id']}/shares",
                                 json={"roles": [], "departments": []}, headers=CSRF)
    assert put.status_code == 422


def test_all_organisations_view_saves_no_caller_number(super_admin_client, db):
    # Ruling 11: no organisation's erase could reach a number saved here
    refused = save(super_admin_client, filters={**DAY, "caller_number": "+971501234567"})
    assert refused.status_code == 422 and refused.json()["detail"] == templates.CALLER_ALL_ORGS
    url = f"/api/reports/templates/{save(super_admin_client).json()['id']}"
    patched = super_admin_client.patch(url, headers=CSRF, json={"version": 1, "filters": {
        **DAY, "caller_number": "+971501234567"}})
    assert patched.status_code == 422 and patched.json()["detail"] == templates.CALLER_ALL_ORGS
    assert db.scalars(select(ReportTemplate).where(ReportTemplate.tenant_id.is_(None))).one().filters.get(
        "caller_number") is None


def test_limited_sharer_cannot_share_outside_departments(app, db, tenant):
    sharer = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
    db.add(sharer)
    db.commit()
    client = authenticate(TestClient(app), make_member(db, tenant, "sl@test.com", sharer, departments=["support"]))
    for shares in ({"departments": ["billing"]}, {"roles": [roles.builtin(db, "manager").id]}):
        resp = save(client, shares=shares)
        assert resp.status_code == 403 and resp.json()["detail"] == templates.OWN_DEPARTMENTS_ONLY
    assert save(client, shares={"departments": ["support"]}).status_code == 201


def test_share_recipient_cannot_edit_delete_or_reshare(admin_client, owner_client, manager_client, db):
    body = save(admin_client, filters={**DAY, "caller_number": "+15550001111"},
                shares={"roles": [roles.builtin(db, "manager").id]}).json()
    url = f"/api/reports/templates/{body['id']}"
    assert manager_client.patch(url, json={"version": 1, "name": "Mine"}, headers=CSRF).status_code == 403
    assert manager_client.put(f"{url}/shares", json={"roles": []}, headers=CSRF).status_code == 403
    assert manager_client.delete(url, headers=CSRF).status_code == 403
    clone = manager_client.post(f"{url}/clone", json={"name": "My copy"}, headers=CSRF).json()
    assert clone["is_owner"] and clone["shared_with"] == [] and clone["filters"].get("caller_number") is None
    # Share report templates and every department: another full-access person may change and delete it
    assert owner_client.patch(url, json={"version": 1, "name": "Renamed"}, headers=CSRF).status_code == 200
    assert owner_client.delete(url, headers=CSRF).status_code == 204


def test_edit_bumps_version_and_refuses_a_stale_one(owner_client):
    url = f"/api/reports/templates/{save(owner_client).json()['id']}"
    assert owner_client.patch(url, json={"version": 1, "desc": False}, headers=CSRF).json()["version"] == 2
    stale = owner_client.patch(url, json={"version": 1, "name": "Late"}, headers=CSRF)
    assert stale.status_code == 409 and stale.json()["detail"] == templates.STALE


def test_template_audit_lines_hold_no_name_or_number(owner_client, admin_client, db):
    body = save(owner_client, name="Calls from John Smith +971501234567",
                filters={**DAY, "caller_number": "+971501234567"}, shares={"departments": ["billing"]}).json()
    url = f"/api/reports/templates/{body['id']}"
    assert owner_client.patch(url, json={"version": 1, "name": "John again"}, headers=CSRF).status_code == 200
    assert owner_client.put(f"{url}/shares", json={"roles": [], "departments": ["billing", "support"]},
                            headers=CSRF).status_code == 200
    assert owner_client.post(f"{url}/clone", json={"name": "John copy"}, headers=CSRF).status_code == 201
    assert admin_client.post(f"{url}/clone", json={"name": "John copy too"}, headers=CSRF).status_code == 201
    assert owner_client.delete(url, headers=CSRF).status_code == 204
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.template_%"))).all()
    assert {line.action for line in lines} == {"reports.template_saved", "reports.template_changed",
                                               "reports.template_shared", "reports.template_cloned",
                                               "reports.template_deleted"}
    assert sum(line.action == "reports.template_cloned" for line in lines) == 2
    text = json.dumps([line.details for line in lines])
    assert "John" not in text and "+971501234567" not in text and "501234567" not in text


def test_a_twenty_first_share_is_refused(owner_client, db, tenant):
    tenant.department_extensions = {**tenant.department_extensions, **{f"dept{i}": "100" for i in range(21)}}
    db.commit()
    url = f"/api/reports/templates/{save(owner_client).json()['id']}"
    twenty = [f"dept{i}" for i in range(20)]
    assert owner_client.put(f"{url}/shares", json={"departments": twenty}, headers=CSRF).status_code == 200
    over = owner_client.put(f"{url}/shares", json={"departments": [*twenty, "dept20"]}, headers=CSRF)
    assert over.status_code == 422 and over.json()["detail"] == templates.TOO_MANY_SHARES.format(limit=20)


def test_an_unknown_department_names_itself(owner_client):
    url = f"/api/reports/templates/{save(owner_client).json()['id']}"
    refused = [save(owner_client, shares={"departments": ["nowhere"]}),
               owner_client.put(f"{url}/shares", json={"departments": ["none"]}, headers=CSRF)]
    assert [r.status_code for r in refused] == [422, 422]
    assert [r.json()["detail"] for r in refused] == ["There's no department called nowhere.",
                                                     "There's no department called none."]


def test_a_non_owner_edit_keeps_the_saved_caller_number(admin_client, owner_client, db):
    body = save(admin_client, filters={**DAY, "caller_number": "+15550001111", "caller_match": "starts_with"},
                shares={"roles": [roles.builtin(db, "manager").id]}).json()
    url = f"/api/reports/templates/{body['id']}"
    edited = owner_client.patch(url, headers=CSRF, json={"version": 1, "filters": {
        **DAY, "caller_number": "+19998887777", "hours": "business"}})
    assert edited.status_code == 200
    stored = db.get(ReportTemplate, body["id"]).filters
    assert stored["caller_number"] == "+15550001111" and stored["caller_match"] == "starts_with"
    assert stored["hours"] == "business"


def test_an_owner_without_build_cannot_change_or_clone_but_can_delete(app, db, tenant):
    role = Role(tenant_id=tenant.id, name="Viewer plus", caps=["reports.view", "reports.share"])
    db.add(role)
    db.commit()
    person = make_member(db, tenant, "vp@test.com", role)
    client = authenticate(TestClient(app), person)
    url = f"/api/reports/templates/{make_template(db, person, tenant).id}"
    assert client.patch(url, json={"version": 1, "name": "x"}, headers=CSRF).status_code == 403
    assert client.put(f"{url}/shares", json={"departments": ["billing"]}, headers=CSRF).status_code == 403
    assert client.post(f"{url}/clone", json={"name": "x"}, headers=CSRF).status_code == 403
    assert client.delete(url, headers=CSRF).status_code == 204


def test_audit_lines_log_the_real_organisation_not_the_one_the_body_names(owner_client, db, tenant):
    url = f"/api/reports/templates/{save(owner_client, filters={**DAY, 'tenant_id': 999}).json()['id']}"
    changed = owner_client.patch(url, headers=CSRF, json={"version": 1, "filters": {**DAY, "tenant_id": 999}})
    assert changed.status_code == 200
    lines = db.scalars(select(AuditEvent).where(
        AuditEvent.action.in_(["reports.template_saved", "reports.template_changed"]))).all()
    assert len(lines) == 2
    assert [line.details["filters"]["tenant_id"] for line in lines] == [tenant.id, tenant.id]


def test_two_changes_with_the_same_version_do_not_both_win(owner_client, db, monkeypatch):
    from sqlalchemy import update

    from backend.routers import report_templates as router

    row_id = save(owner_client).json()["id"]
    url = f"/api/reports/templates/{row_id}"
    real = router.report_context

    def someone_else_saves_first(*args, **kwargs):  # after this request read version 1, before it writes
        db.execute(update(ReportTemplate).where(ReportTemplate.id == row_id).values(version=2, name="Theirs"))
        db.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(router, "report_context", someone_else_saves_first)
    late = owner_client.patch(url, json={"version": 1, "name": "Mine"}, headers=CSRF)
    assert late.status_code == 409 and late.json()["detail"] == templates.STALE
    db.expire_all()
    row = db.get(ReportTemplate, row_id)
    assert (row.name, row.version) == ("Theirs", 2)


def test_two_share_changes_from_the_same_version_do_not_both_win(owner_client, db, monkeypatch):
    from sqlalchemy import update

    from backend.routers import report_templates as router

    row_id = save(owner_client).json()["id"]
    real = router.templates.set_shares

    def someone_else_saves_first(*args, **kwargs):
        db.execute(update(ReportTemplate).where(ReportTemplate.id == row_id).values(version=2))
        db.commit()
        return real(*args, **kwargs)

    monkeypatch.setattr(router.templates, "set_shares", someone_else_saves_first)
    late = owner_client.put(f"/api/reports/templates/{row_id}/shares", json={"departments": ["billing"]},
                            headers=CSRF)
    assert late.status_code == 409 and late.json()["detail"] == templates.STALE


def test_cloning_an_unreadable_template_is_refused(owner_client, db, tenant, owner):
    broken = make_template(db, owner, tenant, filters={"range": "not a range"})
    resp = owner_client.post(f"/api/reports/templates/{broken.id}/clone", json={"name": "Copy"}, headers=CSRF)
    assert resp.status_code == 409 and resp.json()["detail"] == templates.UNREADABLE


def test_cloning_for_someone_who_sees_none_of_the_people_is_refused(app, db, tenant, owner, lead):
    named = make_template(db, owner, tenant, filters={"people": ["Zed Nobody"]}, departments=["support"])
    client = authenticate(TestClient(app), lead)
    resp = client.post(f"/api/reports/templates/{named.id}/clone", json={"name": "Copy"}, headers=CSRF)
    assert resp.status_code == 409 and resp.json()["detail"] == templates.NO_PEOPLE_LEFT
