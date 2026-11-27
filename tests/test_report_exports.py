import dataclasses
import os
import re
import stat

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text

from backend.database import run_migrations
from backend.models import MemberRole, ReportExport, UserRole
from backend.permissions import Cap
from backend.services import identity
from backend.services.reports import epoch, exports
from tests.conftest import add_membership, make_member, make_tenant, make_user
from tests.report_helpers import make_export, scope_for


def test_upgrading_adds_the_report_epoch(engine):
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE tenants DROP COLUMN report_epoch"))
    run_migrations(engine)
    with engine.connect() as conn:
        assert "report_epoch" in {r[1] for r in conn.execute(text("PRAGMA table_info(tenants)"))}


def test_bump_increases_only_that_organisations_epoch(db, tenant):
    other = make_tenant(db, "Other", "other")
    epoch.bump(db, tenant.id)
    epoch.bump(db, tenant.id)
    db.commit()
    assert (epoch.current(db, tenant.id), epoch.current(db, other.id)) == (2, 0)


def test_exports_dir_is_private_and_per_organisation(tenant):
    folder = exports.exports_dir(tenant.id)
    assert folder == identity.data_home() / "report-exports" / str(tenant.id) and folder.is_dir()
    if os.name == "posix":
        assert stat.S_IMODE(folder.stat().st_mode) == stat.S_IMODE(folder.parent.stat().st_mode) == 0o700
        folder.rmdir()
        folder.symlink_to(identity.data_home())
        with pytest.raises(exports.ExportStorageError):
            exports.exports_dir(tenant.id)


def test_scope_fingerprint_follows_the_access_that_shapes_a_file(db, tenant):
    lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support", "billing"])
    s = scope_for(db, lead, tenant)
    fp = exports.scope_fingerprint(s)
    assert exports.scope_fingerprint(dataclasses.replace(s, departments=frozenset({"billing", "support"}))) == fp
    assert exports.scope_fingerprint(dataclasses.replace(s, role=dataclasses.replace(s.role, name="Renamed"))) == fp
    for narrower in (dataclasses.replace(s, departments=frozenset({"support"})),
                     dataclasses.replace(s, departments=None),
                     dataclasses.replace(s, caps=s.caps - {Cap.CALLS_VIEW})):
        assert exports.scope_fingerprint(narrower) != fp


def test_own_export_is_404_for_anyone_but_the_person_who_asked(db, tenant, owner, super_admin):
    bluebay = make_tenant(db, "Bluebay", "bluebay")
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    add_membership(db, manager, bluebay, MemberRole.manager)
    colleague = make_member(db, tenant, "c@test.com", MemberRole.manager)
    other_operator = make_user(db, "op2@example.com", UserRole.super_admin)
    mine, operators = make_export(db, manager, tenant), make_export(db, super_admin, tenant)
    assert exports.own_export(db, scope_for(db, manager, tenant), mine.public_id).id == mine.id
    assert exports.own_export(db, scope_for(db, super_admin, tenant), operators.public_id).id == operators.id
    for scope, public_id in ((scope_for(db, colleague, tenant), mine.public_id),
                             (scope_for(db, owner, tenant), mine.public_id),
                             (scope_for(db, manager, bluebay), mine.public_id),  # same person, other organisation
                             (scope_for(db, other_operator, tenant), operators.public_id),  # EX-16
                             (scope_for(db, manager, tenant), "x" * 22)):
        with pytest.raises(HTTPException) as e:
            exports.own_export(db, scope, public_id)
        assert (e.value.status_code, e.value.detail) == (404, "Download not found")


def test_public_ids_are_random_22_character_tokens(db, tenant, owner):
    ids = {make_export(db, owner, tenant, request_hash=str(i)).public_id for i in range(5)}
    assert len(ids) == 5 and all(re.fullmatch(r"[A-Za-z0-9_-]{22}", i) for i in ids)


def test_removing_the_membership_or_account_deletes_the_rows(db, tenant):
    manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
    staff = make_member(db, tenant, "s@test.com", MemberRole.manager)
    make_export(db, manager, tenant)
    make_export(db, staff, tenant)
    db.delete(manager.memberships[0])
    db.delete(staff)
    db.commit()
    assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
