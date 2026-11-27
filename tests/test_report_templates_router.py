import json
import re
from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.middleware.rate_limit import LIMIT_EXCEEDED
from backend.models import AuditEvent, MemberRole, ReportTemplate, Role
from backend.services import roles
from backend.services.reports import templates
from tests.conftest import authenticate, make_call_log, make_member
from tests.report_helpers import make_template, manager_role
from tests.test_reports_router import CSRF, DAY, calls, directory  # noqa: F401  (shared fixtures, not copies)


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


def test_others_cannot_change_the_saved_caller_number(owner_client, admin_client, db):
    body = save(owner_client, filters={**DAY, "caller_number": "+971501234567"},
                shares={"roles": [roles.builtin(db, "admin").id]}).json()
    url = f"/api/reports/templates/{body['id']}"
    seen = admin_client.get(url).json()
    assert seen["filters"]["caller_number"] == "•••567" and seen["can_manage"] and not seen["is_owner"]
    assert admin_client.patch(url, headers=CSRF, json={"version": 1, "filters": {
        **seen["filters"], "range": "today"}}).status_code == 200
    db.expire_all()
    row = db.get(ReportTemplate, body["id"])
    assert (row.filters["caller_number"], row.filters["range"]) == ("+971501234567", "today")
    # Anything a non-owner sends for the number or the match is ignored, not taken
    for version, sent in ((2, {"caller_number": None}), (3, {"caller_number": "+9715", "caller_match": "starts_with"})):
        assert admin_client.patch(url, headers=CSRF, json={"version": version, "filters": {
            **DAY, "range": "today", **sent}}).status_code == 200
        db.expire_all()
        row = db.get(ReportTemplate, body["id"])
        assert row.filters["caller_number"] == "+971501234567" and row.filters.get("caller_match", "exact") == "exact"


def test_non_owner_rows_chips_and_download_hide_the_saved_number(owner_client, manager_client, db, tenant):
    for hour in (9, 11):
        make_call_log(db, tenant, caller_id="+971501234567", started_at=datetime(2026, 10, 20, hour, 0))
    tid = save(owner_client, filters={**DAY, "caller_number": "+971501234567"},
               shares={"roles": [manager_role(db)]}).json()["id"]
    url = f"/api/reports/templates/{tid}"
    run = manager_client.post(f"{url}/run", json={"sort": "caller_id", "desc": False}, headers=CSRF)
    assert run.status_code == 200
    text = json.dumps(run.json())
    assert "+971501234567" not in text and "501234567" not in text
    started = [r["started_at"] for r in run.json()["tables"][0]["rows"]]
    assert started == sorted(started, reverse=True) and len(started) == 2  # Project 0: a masked caller sort is newest first
    csv_text = manager_client.post(f"{url}/export", json={"format": "csv", "sort": "caller_id"}, headers=CSRF).text
    assert "+971501234567" not in csv_text and "501234567" not in csv_text
    assert "+971501234567" in json.dumps(owner_client.post(f"{url}/run", json={}, headers=CSRF).json())  # the owner's own


def test_get_and_clone_of_shared_template_hide_out_of_scope_people(owner_client, app, db, lead, directory):
    tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"], "departments": ["billing", "support"],
                                      "caller_number": "+971501234567"},
               shares={"roles": [manager_role(db)]}).json()["id"]
    client = authenticate(TestClient(app), lead)
    seen = client.get(f"/api/reports/templates/{tid}").json()["filters"]
    assert (seen["people"], seen["departments"], seen["caller_number"]) == (["Omar Haddad"], ["support"], "•••567")
    clone = client.post(f"/api/reports/templates/{tid}/clone", json={"name": "Mine"}, headers=CSRF).json()
    row = db.get(ReportTemplate, clone["id"])
    assert row.filters["people"] == ["Omar Haddad"] and row.filters["departments"] == ["support"]
    assert "caller_number" not in row.filters and "caller_match" not in row.filters
    only_billing = save(owner_client, name="Billing people", filters={**DAY, "people": ["Sara Ali"]},
                        shares={"roles": [manager_role(db)]}).json()["id"]
    assert client.get(f"/api/reports/templates/{only_billing}").json()["filters"]["people"] == []
    refused = client.post(f"/api/reports/templates/{only_billing}/clone", json={"name": "x"}, headers=CSRF)
    assert refused.status_code == 409 and refused.json()["detail"] == templates.NO_PEOPLE_LEFT


def test_list_excludes_unshared_private_templates(owner_client, manager_client, staff_client, db):
    own_private = save(owner_client, name="Owner private").json()["id"]
    own_shared = save(owner_client, name="For managers", shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    mgr_private = save(manager_client, name="Manager private").json()["id"]
    seen = manager_client.get("/api/reports/templates").json()
    assert [t["id"] for t in seen["mine"]] == [mgr_private] and [t["id"] for t in seen["shared"]] == [own_shared]
    assert seen["share_options"] is None and seen["can_build"] is True
    owner_seen = owner_client.get("/api/reports/templates").json()
    assert {t["id"] for t in owner_seen["mine"]} == {own_private, own_shared} and owner_seen["shared"] == []
    assert staff_client.get("/api/reports/templates").status_code == 403


def test_list_offers_share_options_to_sharers_only(owner_client, app, db, tenant, directory):
    options = owner_client.get("/api/reports/templates").json()["share_options"]
    assert {"Owner", "Admin", "Manager"} <= {r["name"] for r in options["roles"]}
    labels = [d["label"] for d in options["departments"]]
    assert labels == sorted(labels, key=str.casefold)
    assert {"billing", "support"} <= {d["key"] for d in options["departments"]}
    sharer = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
    db.add(sharer)
    db.commit()
    limited = authenticate(TestClient(app), make_member(db, tenant, "sl@test.com", sharer, departments=["support"]))
    seen = limited.get("/api/reports/templates").json()["share_options"]
    assert seen["roles"] == [] and [d["key"] for d in seen["departments"]] == ["support"]


def test_an_owner_with_no_full_name_is_listed_as_a_colleague(admin_client, manager, db, tenant):
    manager.full_name = ""
    db.commit()
    make_template(db, manager, tenant, role_ids=[roles.builtin(db, "admin").id])
    shared = admin_client.get("/api/reports/templates").json()["shared"]
    assert [t["owner_name"] for t in shared] == ["A colleague"]


def test_private_template_of_colleague_is_404_on_get_run_clone(manager_client, app, db, tenant):
    tid = save(manager_client).json()["id"]
    colleague = authenticate(TestClient(app), make_member(db, tenant, "m2@test.com", MemberRole.manager))
    url = f"/api/reports/templates/{tid}"
    for resp in (colleague.get(url), colleague.post(f"{url}/run", json={}, headers=CSRF),
                 colleague.post(f"{url}/clone", json={"name": "x"}, headers=CSRF),
                 colleague.post(f"{url}/export", json={"format": "csv"}, headers=CSRF),
                 colleague.patch(url, json={"version": 1, "name": "x"}, headers=CSRF),
                 colleague.delete(url, headers=CSRF)):
        assert resp.status_code == 404 and resp.json()["detail"] == templates.TEMPLATE_NOT_FOUND


def test_private_template_is_404_to_full_sharers(manager_client, admin_client, super_admin_client, tenant):
    # can_manage's "has shares" branch: Share and every department still never reach a private template
    url = f"/api/reports/templates/{save(manager_client).json()['id']}"
    for client, query in ((admin_client, ""), (super_admin_client, f"?tenant_id={tenant.id}")):
        for resp in (client.put(f"{url}/shares{query}", json={"roles": [], "departments": ["billing"]}, headers=CSRF),
                     client.patch(f"{url}{query}", json={"version": 1, "name": "x"}, headers=CSRF),
                     client.delete(f"{url}{query}", headers=CSRF)):
            assert resp.status_code == 404 and resp.json()["detail"] == templates.TEMPLATE_NOT_FOUND


def test_template_of_another_organisation_is_404_everywhere(owner_client, outsider, db, bluebay):
    theirs = make_template(db, outsider, bluebay)
    url = f"/api/reports/templates/{theirs.id}"
    for method, path, body in (("GET", url, None), ("PATCH", url, {"version": 1, "name": "x"}),
                               ("PUT", f"{url}/shares", {"roles": []}), ("POST", f"{url}/clone", {"name": "x"}),
                               ("DELETE", url, None), ("POST", f"{url}/run", {}),
                               ("POST", f"{url}/export", {"format": "csv"})):
        assert owner_client.request(method, path, json=body, headers=CSRF).status_code == 404, (method, path)


def test_shared_template_runs_in_viewer_scope(owner_client, app, db, tenant, calls, lead):
    reader_role = Role(tenant_id=tenant.id, name="Reader", caps=["reports.view"])
    db.add(reader_role)
    db.commit()
    reader = make_member(db, tenant, "reader@test.com", reader_role)
    tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id, reader_role.id]}).json()["id"]
    rows = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/run", json={}, headers=CSRF) \
        .json()["tables"][0]["rows"]
    assert [r["caller_id"] for r in rows] == ["+15550002222"]  # support only, as the lead's own access
    columns = authenticate(TestClient(app), reader).post(f"/api/reports/templates/{tid}/run", json={},
                                                         headers=CSRF).json()["tables"][0]["columns"]
    assert "ai_summary" not in {c["key"] for c in columns}  # no calls.view: no summaries


def test_shared_template_chip_hides_out_of_scope_people(owner_client, app, db, lead, directory):
    tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]},
               shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    run = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/run", json={}, headers=CSRF)
    assert run.status_code == 200
    assert "Person: Omar Haddad" in run.json()["chips"] and "Sara Ali" not in json.dumps(run.json())


def test_a_limited_recipients_download_audit_never_names_another_departments_people(owner_client, app, db, lead,
                                                                                    directory, calls):
    tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]},
               shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    resp = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/export", json={"format": "csv"},
                                                   headers=CSRF)
    assert resp.status_code == 200 and "Sara Ali" not in resp.text
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).one()
    assert "Sara Ali" not in json.dumps(line.details) and "Omar Haddad" in json.dumps(line.details)


def test_running_with_changed_filters_needs_manage(owner_client, manager_client, db):
    tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    url = f"/api/reports/templates/{tid}/run"
    # manager holds reports.build (Task 1); that doesn't let a recipient run their own filters
    refused = manager_client.post(url, json={"filters": {"range": "today"}}, headers=CSRF)
    assert refused.status_code == 403 and refused.json()["detail"] == templates.NOT_YOURS
    assert "Date: today" in owner_client.post(url, json={"filters": {"range": "today"}}, headers=CSRF).json()["chips"]


def test_missing_department_answers_409(owner_client, db, tenant):
    tid = save(owner_client, filters={**DAY, "departments": ["billing"]}).json()["id"]
    tenant.department_extensions = {"support": "1002"}
    db.commit()
    url = f"/api/reports/templates/{tid}"
    assert owner_client.get(url).json()["problem"] == templates.MISSING_DEPARTMENT
    for resp in (owner_client.post(f"{url}/run", json={}, headers=CSRF),
                 owner_client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF)):
        assert resp.status_code == 409 and resp.json()["detail"] == templates.MISSING_DEPARTMENT


def test_unreadable_saved_filters_refuse_and_can_be_deleted(owner_client, db, owner, tenant):
    t = make_template(db, owner, tenant, filters={"range": "fortnight"})
    url = f"/api/reports/templates/{t.id}"
    body = owner_client.get(url).json()
    assert body["filters"] is None and body["problem"] == templates.UNREADABLE
    assert owner_client.post(f"{url}/run", json={}, headers=CSRF).status_code == 409
    assert owner_client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF).status_code == 409
    assert owner_client.delete(url, headers=CSRF).status_code == 204


def test_a_template_for_a_report_that_is_gone_is_unreadable_not_a_crash(owner_client, db, owner, tenant):
    gone = make_template(db, owner, tenant, report_key="retired_report")
    url = f"/api/reports/templates/{gone.id}"
    assert owner_client.get(url).json()["problem"] == templates.UNREADABLE
    for resp in (owner_client.post(f"{url}/run", json={}, headers=CSRF),
                 owner_client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF)):
        assert resp.status_code == 409 and resp.json()["detail"] == templates.UNREADABLE


def test_template_download_file_name_is_report_key_and_time(owner_client, db, calls):
    tid = save(owner_client, name='Weekly" ; filename="evil.exe').json()["id"]
    resp = owner_client.post(f"/api/reports/templates/{tid}/export", json={"format": "csv"}, headers=CSRF)
    assert re.fullmatch(r'attachment; filename="call-detail-\d{8}-\d{6}\.csv"', resp.headers["content-disposition"])
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).one()
    assert line.details["template"] == tid and line.details["report"] == "call_detail"


def test_template_runs_share_the_per_person_run_limit(owner_client):
    tid = save(owner_client).json()["id"]
    assert all(owner_client.post("/api/reports/call_detail", json={"filters": DAY}, headers=CSRF).status_code == 200
               for _ in range(30))
    assert owner_client.post(f"/api/reports/templates/{tid}/run", json={}, headers=CSRF).status_code == 429


def test_template_downloads_share_the_ready_made_download_limit(owner_client, calls):
    tid = save(owner_client).json()["id"]
    ready_made = [owner_client.post("/api/reports/call_detail/export", json={"filters": DAY, "format": "csv"},
                                    headers=CSRF).status_code for _ in range(10)]
    assert ready_made == [200] * 10
    limited = owner_client.post(f"/api/reports/templates/{tid}/export", json={"format": "csv"}, headers=CSRF)
    assert (limited.status_code, limited.json()["detail"]) == (429, LIMIT_EXCEEDED)


def test_a_limited_recipient_is_not_told_which_departments_it_is_shared_with(owner_client, app, db, lead):
    tid = save(owner_client, shares={"departments": ["billing", "support"]}).json()["id"]
    assert owner_client.get(f"/api/reports/templates/{tid}").json()["shared_with"] == ["Billing", "Support"]
    client = authenticate(TestClient(app), lead)
    listed = client.get("/api/reports/templates").json()["shared"]
    assert [t["shared_with"] for t in listed] == [[]]
    assert client.get(f"/api/reports/templates/{tid}").json()["shared_with"] == []


def test_a_recipient_who_may_not_manage_sees_no_share_list(owner_client, manager_client, db):
    tid = save(owner_client, shares={"roles": [manager_role(db)]}).json()["id"]
    assert manager_client.get(f"/api/reports/templates/{tid}").json()["shared_with"] == []


def test_cloning_a_template_whose_departments_are_all_out_of_reach_is_refused(owner_client, app, db, lead):
    tid = save(owner_client, filters={**DAY, "departments": ["billing"]}, shares={"departments": ["support"]}).json()["id"]
    client = authenticate(TestClient(app), lead)
    resp = client.post(f"/api/reports/templates/{tid}/clone", json={"name": "Copy"}, headers=CSRF)
    assert resp.status_code == 409 and resp.json()["detail"] == templates.OUTSIDE_DEPARTMENTS
    assert db.scalars(select(ReportTemplate).where(ReportTemplate.name == "Copy")).first() is None


def test_filters_that_are_not_an_object_are_unreadable_not_a_crash(owner_client, db, owner, tenant):
    broken = make_template(db, owner, tenant, filters=["not", "an", "object"])
    url = f"/api/reports/templates/{broken.id}"
    body = owner_client.get(url)
    assert body.status_code == 200 and body.json()["problem"] == templates.UNREADABLE
    assert owner_client.post(f"{url}/run", json={}, headers=CSRF).status_code == 409
    assert owner_client.post(f"{url}/clone", json={"name": "Copy"}, headers=CSRF).status_code == 409
    fixed = owner_client.patch(url, json={"version": 1, "filters": DAY}, headers=CSRF)
    assert fixed.status_code == 200 and fixed.json()["problem"] is None


def test_the_saved_audit_line_counts_each_role_and_department_once(owner_client, db):
    role = manager_role(db)
    save(owner_client, shares={"roles": [role, role], "departments": ["billing", "billing"]})
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_saved")).one()
    assert line.details["shares"] == {"roles": 1, "departments": 1}


def test_a_full_sharer_running_edited_filters_still_gets_the_saved_number_masked(owner_client, admin_client, db, calls):
    tid = save(owner_client, filters={**DAY, "caller_number": "+15550002222"},
               shares={"roles": [roles.builtin(db, "admin").id]}).json()["id"]
    run = admin_client.post(f"/api/reports/templates/{tid}/run", headers=CSRF,
                            json={"filters": {**DAY, "caller_number": "+15550001111"}})
    assert run.status_code == 200
    rows = run.json()["tables"][0]["rows"]
    assert [r["caller_id"] for r in rows] == ["•••222"]  # the saved number's call, not the edited one, and masked


def test_line_and_paragraph_separators_are_refused_in_a_template_name(owner_client):
    for bad in ("Weekly\u2028x", "Weekly\u2029x"):
        assert save(owner_client, name=bad).status_code == 422, repr(bad)


# --- a department-limited owner and the other departments' people (Project 3, Task 0)
def _limited_owner_template(app, db, tenant, lead, **kwargs):
    template = make_template(db, lead, tenant, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"],
                                                        "departments": ["billing", "support"]}, **kwargs)
    return authenticate(TestClient(app), lead), template, f"/api/reports/templates/{template.id}"


def test_a_limited_owners_get_names_no_other_departments_person(app, db, tenant, lead, directory):
    client, _, url = _limited_owner_template(app, db, tenant, lead)
    seen = client.get(url).json()["filters"]
    assert (seen["people"], seen["departments"]) == (["Omar Haddad"], ["support"])
    only_billing = make_template(db, lead, tenant, filters={**DAY, "people": ["Sara Ali"]}, name="Billing")
    assert client.get(f"/api/reports/templates/{only_billing.id}").json()["filters"]["people"] == []


def test_a_limited_owners_patch_keeps_what_they_cannot_see(app, db, tenant, lead, directory):
    client, template, url = _limited_owner_template(app, db, tenant, lead)
    db.autoflush = False
    empty = client.patch(url, headers=CSRF, json={"version": 1, "filters": {**DAY, "people": [], "departments": []}})
    assert empty.status_code == 200
    db.expire_all()
    row = db.get(ReportTemplate, template.id)
    assert (row.filters["people"], row.filters["departments"]) == (["Sara Ali"], ["support", "billing"])  # never widened, never only theirs-unseen
    changed = client.patch(url, headers=CSRF, json={"version": 2, "filters": {
        **DAY, "people": ["Omar Haddad"], "departments": ["support"]}})
    assert changed.status_code == 200 and changed.json()["filters"]["people"] == ["Omar Haddad"]
    db.expire_all()
    row = db.get(ReportTemplate, template.id)
    assert set(row.filters["people"]) == {"Omar Haddad", "Sara Ali"}
    assert set(row.filters["departments"]) == {"support", "billing"}
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_changed")).all()[-1]
    assert line.details["changed"] == ["filters"]


def _sharer(app, db, tenant):
    role = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
    db.add(role)
    db.commit()
    member = make_member(db, tenant, "sl2@test.com", role, departments=["support"])
    return authenticate(TestClient(app), member), member


def test_a_limited_owners_share_keeps_what_already_exists_outside_their_departments(app, db, tenant):
    client, member = _sharer(app, db, tenant)
    template = make_template(db, member, tenant, role_ids=[manager_role(db)], departments=["billing", "support"])
    url = f"/api/reports/templates/{template.id}/shares"
    resp = client.put(url, headers=CSRF, json={"roles": [], "departments": []})  # sends only what it could choose
    assert resp.status_code == 200
    assert resp.json()["shares"] == {"roles": [], "departments": []} and resp.json()["has_other_shares"] is True
    assert resp.json()["shared_with"] == []  # what they can't choose is neither named nor keyed to them
    db.expire_all()
    assert {(s.role_id, s.department) for s in db.get(ReportTemplate, template.id).shares} == {
        (manager_role(db), None), (None, "billing")}  # support was theirs to drop; the rest stays
    audit = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_shared")).one()
    assert audit.details == {"roles": [manager_role(db)], "departments": ["billing"]}  # the result, not what was sent
    again = client.put(url, headers=CSRF, json={"roles": [manager_role(db)], "departments": ["billing", "support"]})
    assert again.status_code == 200 and again.json()["shares"]["departments"] == ["support"]


def test_a_limited_owner_adding_an_out_of_department_share_is_still_refused(app, db, tenant):
    client, member = _sharer(app, db, tenant)
    template = make_template(db, member, tenant, departments=["support"])
    url = f"/api/reports/templates/{template.id}/shares"
    for body in ({"roles": [], "departments": ["support", "billing"]}, {"roles": [manager_role(db)], "departments": []}):
        resp = client.put(url, headers=CSRF, json=body)
        assert resp.status_code == 403 and resp.json()["detail"] == templates.OWN_DEPARTMENTS_ONLY


def test_a_limited_owner_sees_only_the_shares_they_can_choose_and_is_told_of_the_rest(app, db, tenant):
    client, member = _sharer(app, db, tenant)
    template = make_template(db, member, tenant, role_ids=[manager_role(db)], departments=["billing", "support"])
    body = client.get(f"/api/reports/templates/{template.id}").json()
    assert (body["shares"], body["shared_with"], body["has_other_shares"]) == (
        {"roles": [], "departments": ["support"]}, ["Support"], True)
    listed = client.get("/api/reports/templates").json()["mine"]
    assert [t["shared_with"] for t in listed] == [["Support"]]
    mine_only = make_template(db, member, tenant, departments=["support"], name="Mine only")
    assert client.get(f"/api/reports/templates/{mine_only.id}").json()["has_other_shares"] is False


def test_a_put_with_an_extra_out_of_reach_share_next_to_kept_ones_is_still_refused(app, db, tenant):
    client, member = _sharer(app, db, tenant)
    other = Role(tenant_id=tenant.id, name="Other", caps=["reports.view"])
    db.add(other)
    db.commit()
    template = make_template(db, member, tenant, role_ids=[manager_role(db)], departments=["billing"])
    url = f"/api/reports/templates/{template.id}/shares"
    for body in ({"roles": [manager_role(db), other.id], "departments": ["billing"]},
                 {"roles": [manager_role(db)], "departments": ["billing", "front_desk"]}):
        resp = client.put(url, headers=CSRF, json=body)
        assert resp.status_code == 403 and resp.json()["detail"] == templates.OWN_DEPARTMENTS_ONLY


def test_the_share_limit_counts_the_kept_shares(app, db, tenant, monkeypatch):
    client, member = _sharer(app, db, tenant)
    template = make_template(db, member, tenant, role_ids=[manager_role(db)], departments=["billing"])
    monkeypatch.setattr(templates, "SHARE_LIMIT", 2)
    resp = client.put(f"/api/reports/templates/{template.id}/shares", headers=CSRF,
                      json={"roles": [], "departments": ["support"]})
    assert resp.status_code == 422 and resp.json()["detail"] == templates.TOO_MANY_SHARES.format(limit=2)


def test_a_limited_owner_cannot_add_people_or_departments_outside_their_access(app, db, tenant, lead, directory):
    template = make_template(db, lead, tenant, filters={**DAY, "people": ["Omar Haddad"], "departments": ["support"]})
    client, url = authenticate(TestClient(app), lead), f"/api/reports/templates/{template.id}"
    resp = client.patch(url, headers=CSRF, json={"version": 1, "filters": {
        **DAY, "people": ["Omar Haddad", "Sara Ali", "Lina Park"], "departments": ["support", "billing", "none"]}})
    assert resp.status_code == 200
    db.expire_all()
    row = db.get(ReportTemplate, template.id)
    assert (row.filters["people"], row.filters["departments"]) == (["Omar Haddad"], ["support"])


def test_a_full_access_owners_patch_is_taken_as_sent(owner_client, db, tenant, owner, directory):
    template = make_template(db, owner, tenant, filters={**DAY, "people": ["Sara Ali"], "departments": ["billing"]})
    resp = owner_client.patch(f"/api/reports/templates/{template.id}", headers=CSRF, json={"version": 1, "filters": {
        **DAY, "people": ["Omar Haddad", "Lina Park"], "departments": ["support", "none"]}})
    assert resp.status_code == 200
    db.expire_all()
    row = db.get(ReportTemplate, template.id)
    assert (row.filters["people"], row.filters["departments"]) == (["Omar Haddad", "Lina Park"], ["support", "none"])


def test_a_limited_owner_whose_template_names_only_another_departments_person_runs_empty(app, db, tenant, lead,
                                                                                         directory, calls):
    template = make_template(db, lead, tenant, filters={**DAY, "people": ["Sara Ali"]})
    client, url = authenticate(TestClient(app), lead), f"/api/reports/templates/{template.id}"
    run = client.post(f"{url}/run", json={}, headers=CSRF)
    assert run.status_code == 200 and run.json()["tables"][0]["total_rows"] == 0  # fails closed, as for a recipient
    assert "Person: none in your departments" in run.json()["chips"] and "Sara Ali" not in json.dumps(run.json())
    csv_text = client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF).text
    assert "+15550002222" not in csv_text and "+15550001111" not in csv_text


# --- a date-only override: what an email link's period needs, for anyone who can open the template
def _dates(first, last=None):
    return {"range": "custom", "date_from": first, "date_to": last or first}


def test_a_recipient_runs_with_only_the_dates_changed(owner_client, manager_client, db, calls):
    tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    url = f"/api/reports/templates/{tid}/run"
    other = manager_client.post(url, json={"dates": _dates("2026-10-19")}, headers=CSRF)
    assert other.status_code == 200
    saved = manager_client.post(url, json={}, headers=CSRF).json()
    assert other.json()["period_label"] != saved["period_label"]
    assert saved["period_label"].startswith("20 Oct")  # the saved period is untouched


def test_a_recipient_changing_anything_else_is_still_refused(owner_client, manager_client, db):
    tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    url = f"/api/reports/templates/{tid}/run"
    for change in ({"people": ["Sara Ali"]}, {"departments": ["support"]}):
        refused = manager_client.post(url, json={"filters": {**DAY, **change}}, headers=CSRF)
        assert refused.status_code == 403 and refused.json()["detail"] == templates.NOT_YOURS
    # a date override can't carry anything else
    assert manager_client.post(url, json={"dates": {**_dates("2026-10-19"), "people": ["Sara Ali"]}},
                               headers=CSRF).status_code == 422


def test_a_bad_date_override_is_refused(owner_client, manager_client, db):
    tid = save(owner_client, shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    url = f"/api/reports/templates/{tid}/run"
    for dates in ({"range": "custom"}, _dates("2026-10-20", "2026-10-01"), {"range": "forever"}):
        assert manager_client.post(url, json={"dates": dates}, headers=CSRF).status_code == 422, dates


def test_a_date_override_never_widens_the_people_or_departments(owner_client, app, db, lead, directory):
    tid = save(owner_client, filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]},
               shares={"roles": [roles.builtin(db, "manager").id]}).json()["id"]
    run = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{tid}/run",
                                                   json={"dates": _dates("2026-10-19", "2026-10-21")}, headers=CSRF)
    assert run.status_code == 200
    assert "Person: Omar Haddad" in run.json()["chips"] and "Sara Ali" not in json.dumps(run.json())
    assert run.json()["period_label"] == "19–21 Oct 2026"


def test_a_date_override_to_someone_who_cannot_open_the_template_is_404(manager_client, owner_client):
    tid = save(owner_client).json()["id"]  # private
    assert manager_client.post(f"/api/reports/templates/{tid}/run", json={"dates": _dates("2026-10-19")},
                               headers=CSRF).status_code == 404


def test_filters_and_dates_together_are_refused(owner_client):
    tid = save(owner_client).json()["id"]
    both = owner_client.post(f"/api/reports/templates/{tid}/run", headers=CSRF,
                             json={"filters": {"range": "today"}, "dates": _dates("2026-10-19")})
    assert both.status_code == 422


# --- Project 4, Task 7: who may run a report holds on the template path too
def _reader(app, db, tenant, *caps):
    from backend.permissions import Cap
    from tests.test_roles import custom_role

    role = custom_role(db, tenant, "Report reader", Cap.REPORTS_VIEW, *caps)
    return role, authenticate(TestClient(app), make_member(db, tenant, "reader@test.com", role))


def test_shared_template_of_a_caller_report_is_404_without_calls_view(app, db, tenant, owner, calls):
    from backend.permissions import Cap

    role, reader = _reader(app, db, tenant, Cap.REPORTS_EXPORT, Cap.REPORTS_BUILD)
    t = make_template(db, owner, tenant, report_key="top_callers", role_ids=[role.id])
    url = f"/api/reports/templates/{t.id}"
    assert reader.post(f"{url}/run", json={}, headers=CSRF).status_code == 404
    assert reader.post(f"{url}/export", json={"format": "csv"}, headers=CSRF).status_code == 404
    # F8: hidden everywhere, not only refused on run and download
    assert reader.get(url).status_code == 404
    assert reader.post(f"{url}/clone", json={"name": "Mine"}, headers=CSRF).status_code == 404
    assert t.id not in [s["id"] for s in reader.get("/api/reports/templates").json()["shared"]]
    # a template of a report they can run, shared the same way, still shows
    plain = make_template(db, owner, tenant, report_key="call_detail", role_ids=[role.id], name="Plain")
    assert [s["id"] for s in reader.get("/api/reports/templates").json()["shared"]] == [plain.id]


def test_an_owner_who_lost_calls_view_sees_their_template_with_a_problem(app, db, tenant, calls):
    from backend.permissions import Cap
    from tests.test_roles import custom_role

    role = custom_role(db, tenant, "Builder", Cap.REPORTS_VIEW, Cap.REPORTS_BUILD, Cap.REPORTS_EXPORT)
    builder = make_member(db, tenant, "builder@test.com", role)
    client = authenticate(TestClient(app), builder)
    t = make_template(db, builder, tenant, report_key="top_callers", filters=DAY)
    url = f"/api/reports/templates/{t.id}"
    opened = client.get(url)
    assert opened.status_code == 200 and opened.json()["problem"] == templates.NEEDS_CALL_LOGS
    assert templates.NEEDS_CALL_LOGS == "You need View call logs to run this report."
    assert [s["id"] for s in client.get("/api/reports/templates").json()["mine"]] == [t.id]
    assert client.post(f"{url}/run", json={}, headers=CSRF).status_code == 404
    assert client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF).status_code == 404
    assert client.post(f"{url}/clone", json={"name": "Copy"}, headers=CSRF).status_code == 404


def test_all_organisations_template_of_a_caller_report_is_refused(super_admin_client):
    resp = super_admin_client.post("/api/reports/templates", headers=CSRF, json={
        "name": "T", "report_key": "top_callers", "filters": DAY})
    assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation for this report.")


def test_template_run_number_list_is_checked(owner_client, db, tenant, owner, calls):
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    url = f"/api/reports/templates/{make_template(db, owner, tenant, filters=DAY).id}/run"
    listed = owner_client.post(url, headers=CSRF,
                               json={"filters": {**DAY, "number_list": ["Phone", "+1 555 000 1111"]}})
    assert listed.status_code == 200 and listed.json()["tables"][0]["total_rows"] == 1  # normalised
    resp = owner_client.post(url, headers=CSRF, json={"filters": {**DAY, "number_list": ["Phone", "anonymous"]}})
    assert (resp.status_code, resp.json()["detail"]) == (422, "None of these are phone numbers.")


def test_template_run_of_caller_history_audits_caller_ref(owner_client, db, tenant, owner, calls):
    from backend.services import caller_data
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    t = make_template(db, owner, tenant, report_key="caller_history", filters={**DAY, "caller_number": "+15550001111"})
    assert owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).status_code == 200
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.caller_history_viewed")).all()
    assert event.details == {"caller_ref": caller_data.caller_ref(tenant.id, "+15550001111")}
    exported = owner_client.post(f"/api/reports/templates/{t.id}/export", json={"format": "csv"}, headers=CSRF)
    assert exported.status_code == 200
    exported = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()[-1]
    assert exported.details["caller_ref"] == event.details["caller_ref"] and "5550001111" not in str(exported.details)


def test_template_run_of_top_callers_audits_its_view(owner_client, db, tenant, owner, calls):
    from tests.report_helpers import numbers_ready

    numbers_ready(db)
    t = make_template(db, owner, tenant, report_key="top_callers", filters=DAY)
    assert owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).status_code == 200
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
    assert event.details["rows"] == 0  # two callers, once each: no repeat caller


def test_a_caller_template_waits_while_numbers_are_prepared(owner_client, db, tenant, owner, calls):
    from backend.services.reports.registry import PREPARING

    t = make_template(db, owner, tenant, report_key="top_callers", filters=DAY)  # numbers not filled in yet
    url = f"/api/reports/templates/{t.id}"
    shown = owner_client.post(f"{url}/run", json={}, headers=CSRF)
    assert shown.status_code == 200 and shown.json()["preparing"] is True and shown.json()["tables"] == []
    assert not db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
    resp = owner_client.post(f"{url}/export", json={"format": "csv"}, headers=CSRF)
    assert (resp.status_code, resp.json()["detail"]) == (409, PREPARING)
    # the date-only override still reaches the same rules
    dated = owner_client.post(f"{url}/run", headers=CSRF, json={"dates": _dates("2026-10-19")})
    assert dated.status_code == 200 and dated.json()["preparing"] is True


def test_a_caller_history_template_is_never_copied(owner_client, admin_client, manager_client, db):
    """Final review I1: its caller number isn't copied, so the copy could never run."""
    body = save(admin_client, report_key="caller_history", filters={**DAY, "caller_number": "+15550001111"},
                shares={"roles": [roles.builtin(db, "manager").id]}).json()
    before = db.scalars(select(ReportTemplate)).all()
    for client in (admin_client, manager_client):  # the owner too: one rule
        resp = client.post(f"/api/reports/templates/{body['id']}/clone", json={"name": "My copy"}, headers=CSRF)
        assert (resp.status_code, resp.json()["detail"]) == (422, templates.CALLER_HISTORY_NOT_COPIED)
    assert len(db.scalars(select(ReportTemplate)).all()) == len(before)
    assert "copied" in templates.CALLER_HISTORY_NOT_COPIED
