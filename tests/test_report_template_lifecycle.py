import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.models import AuditEvent, MemberRole, ReportTemplate, ReportTemplateShare, User, UserRole
from backend.services import caller_data, roles
from tests.conftest import authenticate, make_member
from tests.report_helpers import make_template
from tests.test_reports_router import CSRF


def put_departments(client, tenant, extensions):
    return client.put(f"/api/tenants/{tenant.id}", json={"department_extensions": extensions}, headers=CSRF)


def test_department_share_dropped_on_department_removal(owner_client, db, owner, tenant):
    t = make_template(db, owner, tenant, departments=["billing", "support"])
    assert put_departments(owner_client, tenant, {"support": "1002"}).status_code == 200
    db.expire_all()
    assert [s.department for s in db.get(ReportTemplate, t.id).shares] == ["support"]
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_shares_removed")).one()
    assert line.details == {"departments": ["billing"], "shares": 1}


def test_recreated_department_revives_no_share(owner_client, app, db, owner, tenant):
    t = make_template(db, owner, tenant, departments=["billing"])
    put_departments(owner_client, tenant, {"support": "1002"})
    put_departments(owner_client, tenant, {"billing": "1001", "support": "1002"})
    db.expire_all()
    assert db.get(ReportTemplate, t.id).shares == []
    billing = authenticate(TestClient(app), make_member(db, tenant, "b@test.com", MemberRole.manager,
                                                        departments=["billing"]))
    assert billing.get(f"/api/reports/templates/{t.id}").status_code == 404


def test_removed_member_templates_deleted_and_audited(owner_client, manager_client, app, db, tenant):
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    private = make_template(db, boss, tenant)
    shared = make_template(db, boss, tenant, role_ids=[roles.builtin(db, "manager").id])
    ids = sorted([str(private.id), str(shared.id)])
    private_id, shared_id = private.id, shared.id
    assert owner_client.delete(f"/api/tenants/{tenant.id}/members/{boss.id}", headers=CSRF).status_code < 300
    db.expire_all()
    assert db.get(ReportTemplate, private_id) is None and db.get(ReportTemplate, shared_id) is None
    assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 0
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_deleted")).all()
    assert sorted(line.target_id for line in lines) == ids
    assert {line.details["why"] for line in lines} == {"owner_removed"}
    assert manager_client.get("/api/reports/templates").json()["shared"] == []


def test_caller_erase_removes_templates_naming_the_number(db, tenant, owner):
    theirs = make_template(db, owner, tenant, filters={"caller_number": "+1 555 000 1111"})
    prefix = make_template(db, owner, tenant, filters={"caller_number": "+1555000111", "caller_match": "starts_with"})
    country = make_template(db, owner, tenant, filters={"caller_number": "+1", "caller_match": "starts_with"})
    other = make_template(db, owner, tenant, filters={"caller_number": "+15550009999"})
    caller = caller_data.find_caller(db, tenant, "+15550001111")
    assert {s["key"]: s["count"] for s in caller_data.search(caller)["sources"]}["report_templates"] == 2
    assert caller_data.erase(caller)["report_templates"] == 2
    db.commit()
    db.expire_all()
    assert db.get(ReportTemplate, theirs.id) is None and db.get(ReportTemplate, prefix.id) is None  # 10-digit prefix
    assert db.get(ReportTemplate, country.id) is not None and db.get(ReportTemplate, other.id) is not None


@pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning")
def test_permanent_account_delete_takes_its_templates_and_shares(super_admin_client, owner, db, tenant):
    boss = make_member(db, tenant, "boss@test.com", MemberRole.admin)
    private = make_template(db, boss, tenant)
    shared = make_template(db, boss, tenant, role_ids=[roles.builtin(db, "manager").id], departments=["billing"])
    kept = make_template(db, owner, tenant, role_ids=[roles.builtin(db, "manager").id])
    gone = sorted([str(private.id), str(shared.id)])
    boss_id, kept_id, owner_id = boss.id, kept.id, owner.id
    assert super_admin_client.delete(f"/api/users/{boss_id}/permanent", headers=CSRF).status_code == 204
    db.expire_all()
    assert not db.scalars(select(ReportTemplate).where(ReportTemplate.owner_user_id == boss_id)).all()
    assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 1  # only the kept template's
    assert db.get(ReportTemplate, kept_id).owner_user_id == owner_id
    lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.template_deleted")).all()
    assert sorted(line.target_id for line in lines) == gone
    assert {line.details["why"] for line in lines} == {"owner_deleted"}
    assert all("Weekly" not in str(line.details) for line in lines)


@pytest.mark.filterwarnings("error::sqlalchemy.exc.SAWarning")
def test_permanent_account_delete_takes_an_operators_all_organisation_templates(super_admin_client, owner, db, tenant):
    other = User(email="op2@example.com", hashed_password="x", full_name="Op Two", role=UserRole.super_admin)
    db.add(other)
    db.commit()
    mine_id = make_template(db, other, None).id
    kept = make_template(db, owner, tenant)
    other_id, kept_id = other.id, kept.id
    assert super_admin_client.delete(f"/api/users/{other_id}/permanent", headers=CSRF).status_code == 204
    db.expire_all()
    assert db.get(ReportTemplate, mine_id) is None and db.get(ReportTemplate, kept_id) is not None


def test_caller_erase_removes_templates_typed_in_local_form(db, tenant, owner):
    """The organisation's numbers are +971; a template may name the same caller as 0501234567 (I1)."""
    exact = make_template(db, owner, tenant, filters={"caller_number": "0501234567"})
    local = make_template(db, owner, tenant, filters={"caller_number": "050123", "caller_match": "starts_with"})
    national = make_template(db, owner, tenant, filters={"caller_number": "501234", "caller_match": "starts_with"})
    long_form = make_template(db, owner, tenant, filters={"caller_number": "0097150123",
                                                          "caller_match": "starts_with"})
    short = make_template(db, owner, tenant, filters={"caller_number": "05012", "caller_match": "starts_with"})
    other = make_template(db, owner, tenant, filters={"caller_number": "050999", "caller_match": "starts_with"})
    caller = caller_data.find_caller(db, tenant, "+971501234567")
    assert caller_data.erase(caller)["report_templates"] == 4
    db.commit()
    db.expire_all()
    for gone in (exact, local, national, long_form):
        assert db.get(ReportTemplate, gone.id) is None
    assert db.get(ReportTemplate, short.id) is not None and db.get(ReportTemplate, other.id) is not None


def test_caller_erase_does_not_depend_on_how_many_templates_there_are(db, tenant, owner, monkeypatch):
    from backend.services.reports import templates
    monkeypatch.setattr(templates, "MAX_TEMPLATES", 1)
    make_template(db, owner, tenant, filters={"caller_number": "+15550009999"})
    mine = make_template(db, owner, tenant, filters={"caller_number": "+15550001111"})
    caller = caller_data.find_caller(db, tenant, "+15550001111")
    assert caller_data.erase(caller)["report_templates"] == 1
    db.commit()
    db.expire_all()
    assert db.get(ReportTemplate, mine.id) is None


def test_a_00_prefix_counts_only_the_digits_after_the_00(db, tenant, owner):
    """"009715" means "every UAE number starting 5": it doesn't name the caller (the 00 isn't a digit of the number)."""
    broad = make_template(db, owner, tenant, filters={"caller_number": "009715", "caller_match": "starts_with"})
    still_broad = make_template(db, owner, tenant, filters={"caller_number": "0097150", "caller_match": "starts_with"})
    named = make_template(db, owner, tenant, filters={"caller_number": "00971501234", "caller_match": "starts_with"})
    kept = [broad.id, still_broad.id]
    gone = named.id
    caller = caller_data.find_caller(db, tenant, "+971501234567")
    assert caller_data.erase(caller)["report_templates"] == 1
    db.commit()
    db.expire_all()
    assert db.get(ReportTemplate, gone) is None
    assert all(db.get(ReportTemplate, i) is not None for i in kept)
