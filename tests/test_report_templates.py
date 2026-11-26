import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError

from backend.models import Membership, ReportTemplate, ReportTemplateShare, Tenant, User
from backend.services import roles
from tests.report_helpers import make_template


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
