import pytest
from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from backend.models import Membership, MemberRole, ReportTemplate, ReportTemplateShare, Role, Tenant, User, UserRole
from backend.schemas.reports import ReportFilters
from backend.services import roles
from backend.services.reports.templates import (
    MISSING_DEPARTMENT, MissingDepartment, OutsideDepartments, Unreadable, can_manage, template_request, visible_template,
    visible_templates)
from tests.conftest import make_member, make_tenant, make_user
from tests.report_helpers import make_template, manager_role, scope_for
from tests.test_reports_router import directory  # noqa: F401  (shared fixture, not a copy)


def test_a_share_names_a_role_or_a_department_never_both(db, tenant, owner):
    t = make_template(db, owner, tenant)
    for bad in (ReportTemplateShare(template_id=t.id), ReportTemplateShare(
            template_id=t.id, role_id=roles.builtin(db, "manager").id, department="billing")):
        db.add(bad)
        with pytest.raises(IntegrityError):
            db.commit()
        db.rollback()


def test_templates_go_with_their_owner_and_organisation(db, tenant, owner, manager, super_admin):
    by_membership = make_template(db, manager, tenant, departments=["billing"])
    by_owner = make_template(db, owner, tenant)
    by_operator = make_template(db, super_admin, None)
    ids = (by_membership.id, by_owner.id, by_operator.id)  # read before the rows go
    db.execute(delete(Membership).where(Membership.id == manager.memberships[0].id))
    db.execute(delete(User).where(User.id == super_admin.id))
    db.commit(); db.expire_all()
    assert db.get(ReportTemplate, ids[0]) is None and db.get(ReportTemplate, ids[2]) is None
    assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 0
    db.execute(delete(Tenant).where(Tenant.id == tenant.id)); db.commit(); db.expire_all()  # Core, as org_erasure
    assert db.get(ReportTemplate, ids[1]) is None


def scope(db, user, tenant=None): return scope_for(db, user, tenant)
def hidden(db, user, tenant, template):
    with pytest.raises(HTTPException) as e:
        visible_template(db, scope(db, user, tenant), template.id)
    return e.value.status_code == 404

def test_a_private_template_is_its_owners_alone(db, tenant, owner, manager, super_admin):
    mine = make_template(db, manager, tenant)
    assert visible_template(db, scope(db, manager, tenant), mine.id) is mine
    assert hidden(db, owner, tenant, mine) and hidden(db, super_admin, tenant, mine)  # not even full access

def test_builtin_role_share_does_not_cross_orgs(db, tenant, owner, manager, staff):
    other = make_tenant(db, "Other Ltd", "other")
    elsewhere = make_member(db, other, "manager@other.test", MemberRole.manager)
    shared = make_template(db, owner, tenant, role_ids=[manager_role(db)])
    assert visible_template(db, scope(db, manager, tenant), shared.id) is shared
    assert hidden(db, staff, tenant, shared) and hidden(db, elsewhere, other, shared)

def test_recycled_role_id_does_not_inherit_share(db, tenant, owner):
    desk = Role(tenant_id=tenant.id, name="Desk", caps=["reports.view"]); db.add(desk); db.commit()
    shared, old_id = make_template(db, owner, tenant, role_ids=[desk.id]), desk.id
    db.delete(desk); db.commit(); db.expire_all()
    assert db.scalars(select(ReportTemplateShare)).all() == []
    again = Role(tenant_id=tenant.id, name="Desk 2", caps=["reports.view"]); db.add(again); db.commit()
    assert again.id == old_id  # SQLite hands the id out again
    assert hidden(db, make_member(db, tenant, "desk@test.com", again), tenant, shared)

def test_a_department_share_reaches_that_department_and_everyone_who_sees_all(db, tenant, owner, manager, lead, billing_lead):
    shared = make_template(db, owner, tenant, departments=["support"])
    assert visible_template(db, scope(db, lead, tenant), shared.id) is shared
    assert visible_template(db, scope(db, manager, tenant), shared.id) is shared
    assert hidden(db, billing_lead, tenant, shared)

def test_operator_platform_template_not_listed_for_members(db, tenant, super_admin, owner):
    platform = make_template(db, super_admin, None)
    other_operator = make_user(db, "op2@keevah.test", UserRole.super_admin)
    assert visible_template(db, scope(db, super_admin), platform.id) is platform
    assert hidden(db, other_operator, None, platform)  # S3: by user id, not by the missing membership
    assert hidden(db, owner, tenant, platform) and hidden(db, super_admin, tenant, platform)
    assert platform not in visible_templates(db, scope(db, owner, tenant))

def test_an_operator_on_one_organisation_sees_its_shared_templates_but_not_private_ones(db, tenant, owner, super_admin):
    private = make_template(db, owner, tenant, name="Private")
    shared = make_template(db, owner, tenant, role_ids=[manager_role(db)], name="Shared")
    assert hidden(db, super_admin, tenant, private)
    assert visible_templates(db, scope(db, super_admin, tenant)) == [shared]

def test_who_may_manage_a_template(db, tenant, owner, manager):
    private = make_template(db, manager, tenant)
    shared = make_template(db, manager, tenant, role_ids=[manager_role(db)])
    colleague = make_member(db, tenant, "m2@test.com", MemberRole.manager)
    sharer = Role(tenant_id=tenant.id, name="Support lead", caps=["reports.view", "reports.build", "reports.share"])
    db.add(sharer); db.commit()
    limited_sharer = make_member(db, tenant, "sl@test.com", sharer, departments=["support"])
    assert can_manage(scope(db, manager, tenant), private) and can_manage(scope(db, manager, tenant), shared)
    assert can_manage(scope(db, owner, tenant), shared) and not can_manage(scope(db, owner, tenant), private)
    assert not can_manage(scope(db, colleague, tenant), shared)        # a recipient runs and clones only
    assert not can_manage(scope(db, limited_sharer, tenant), shared)   # shares, but doesn't see every department

def test_template_with_missing_department_refuses_not_widens(db, tenant, owner):
    t = make_template(db, owner, tenant, filters={"departments": ["sales"]})
    with pytest.raises(MissingDepartment) as e:
        template_request(db, scope(db, owner, tenant), t, 1, None, True)
    assert e.value.detail == MISSING_DEPARTMENT
    t.filters = {"departments": ["support", "none"]}; db.commit()
    assert template_request(db, scope(db, owner, tenant), t, 1, None, True).filters.departments == ["support", "none"]

def test_a_template_about_departments_the_viewer_cant_see_refuses(db, tenant, owner, lead):
    t = make_template(db, owner, tenant, filters={"departments": ["billing"]}, role_ids=[manager_role(db)])
    with pytest.raises(OutsideDepartments):
        template_request(db, scope(db, lead, tenant), t, 1, None, True)
    t.filters = {"departments": ["billing", "support"]}; db.commit()
    template_request(db, scope(db, lead, tenant), t, 1, None, True)  # one of theirs: the builder narrows it

def test_saved_tenant_id_ignored(db, tenant, owner):
    other = make_tenant(db, "Other Ltd", "other")
    t = make_template(db, owner, tenant, filters={"tenant_id": other.id, "range": "today"})
    req = template_request(db, scope(db, owner, tenant), t, 2, "duration_seconds", False, page_size=100)
    assert (req.filters.tenant_id, req.filters.range, req.page, req.page_size, req.sort, req.desc) == \
        (tenant.id, "today", 2, 100, "duration_seconds", False)

def test_others_get_the_saved_caller_number_masked(db, tenant, owner, manager):
    t = make_template(db, owner, tenant, filters={"caller_number": "+971501234567"}, role_ids=[manager_role(db)])
    assert template_request(db, scope(db, owner, tenant), t, 1, None, True).filters.mask_numbers is False
    assert template_request(db, scope(db, manager, tenant), t, 1, None, True).filters.mask_numbers is True
    # Ruling 8: a non-owner's edited filters keep the saved number and match, whatever they hold
    edited = ReportFilters(range="today", caller_number="+9715", caller_match="starts_with")
    req = template_request(db, scope(db, manager, tenant), t, 1, None, True, edited=edited)
    assert (req.filters.caller_number, req.filters.caller_match, req.filters.range) == ("+971501234567", "exact", "today")

def test_unreadable_filters_raise_unreadable(db, tenant, owner):
    t = make_template(db, owner, tenant, filters={"range": "fortnight"})
    with pytest.raises(Unreadable):
        template_request(db, scope(db, owner, tenant), t, 1, None, True)

def test_a_report_that_no_longer_exists_is_unreadable(db, tenant, owner):
    t = make_template(db, owner, tenant, report_key="gone_report")
    with pytest.raises(Unreadable):
        template_request(db, scope(db, owner, tenant), t, 1, None, True)


def _preview_and_saved(db, tenant, lead, edited):
    from backend.services.reports.render import people_departments
    from backend.services.reports.templates import apply_edit

    t = make_template(db, lead, tenant, filters={"people": ["Sara Ali"], "departments": ["billing"]})
    me = scope(db, lead, tenant)
    saved = apply_edit(me, t, edited, people_departments([tenant], me))
    return saved, template_request(db, me, t, 1, None, True, edited=edited).filters


def test_a_limited_owners_run_preview_is_what_save_stores_for_departments(db, tenant, lead, directory):
    for edited in (ReportFilters(), ReportFilters(departments=["support", "front_desk"])):
        saved, preview = _preview_and_saved(db, tenant, lead, edited)
        # [] never widens, a new out-of-access department is dropped, and they never hold only departments they can't see
        assert saved.departments == preview.departments == ["support", "billing"]


def test_a_limited_owners_run_preview_is_what_save_stores_for_people(db, tenant, lead, directory):
    saved, preview = _preview_and_saved(db, tenant, lead, ReportFilters(people=["Omar Haddad", "Lina Park"]))
    assert saved.people == preview.people == ["Omar Haddad", "Sara Ali"]  # the new out-of-access Lina Park is dropped
    # people [] keeps Sara Ali saved; the owner sees "any person", so their own run is everyone in their departments
    saved, preview = _preview_and_saved(db, tenant, lead, ReportFilters())
    assert saved.people == ["Sara Ali"] and preview.people == []
