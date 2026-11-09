import pytest

from backend.models import MemberRole
from backend.permissions import (
    DEFAULT_ACCESS,
    LEGACY_ROLE,
    NO_DEPARTMENTS,
    ROLE_CAPS,
    TENANT_FIELD_CAPS,
    Access,
    Cap,
    can_grant,
    can_manage,
    effective_caps,
    normalise_access,
)
from backend.schemas.tenant import SUPER_ADMIN_TENANT_FIELDS, TenantUpdate

MANAGER = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED,
           Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS, Cap.KNOWLEDGE_VIEW, Cap.KNOWLEDGE_EDIT,
           Cap.CALLS_TAKE_OVER}  # sending a live call to the fallback (issue #16)
STAFF = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED}


def test_role_caps_match_the_design():
    assert ROLE_CAPS[MemberRole.owner] == ROLE_CAPS[MemberRole.admin] == frozenset(Cap)
    assert ROLE_CAPS[MemberRole.manager] == MANAGER and ROLE_CAPS[MemberRole.staff] == STAFF


def test_default_access():
    assert DEFAULT_ACCESS == {MemberRole.owner: Access(True, True, None), MemberRole.admin: Access(True, True, None),
                              MemberRole.manager: Access(True, True, None), MemberRole.staff: Access(True, False, None)}


def test_switches_take_caps_away_from_managers_and_staff_only():
    assert effective_caps(MemberRole.staff, Access(False, False, None)) == STAFF - {
        Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT}
    assert effective_caps(MemberRole.manager, Access(True, True, frozenset({"support"}))) == MANAGER - {
        Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS}
    assert effective_caps(MemberRole.owner, Access(False, False, frozenset({"support"}))) == frozenset(Cap)


def test_normalise_access():
    assert normalise_access(MemberRole.admin, Access(False, False, frozenset({"x"}))) == Access(True, True, None)
    with pytest.raises(ValueError, match=NO_DEPARTMENTS):
        normalise_access(MemberRole.staff, Access(True, False, frozenset()))


GRANTS = {None: "OAMS", MemberRole.owner: "OAMS", MemberRole.admin: "AMS", MemberRole.manager: "", MemberRole.staff: ""}


@pytest.mark.parametrize("actor", GRANTS)
def test_grant_and_manage_tables(actor):
    for role in MemberRole:
        assert can_grant(actor, role) == can_manage(actor, role) == (role.value[0].upper() in GRANTS[actor])


def test_every_tenant_update_field_has_a_capability():
    assert set(TENANT_FIELD_CAPS) == set(TenantUpdate.model_fields)
    assert {f for f, c in TENANT_FIELD_CAPS.items() if c is None} == SUPER_ADMIN_TENANT_FIELDS
    assert {f for f, c in TENANT_FIELD_CAPS.items() if c == Cap.SETTINGS_DEPARTMENTS} == {
        "department_extensions", "department_options", "ai_fallback_extension", "staff_directory",
        "allow_live_transfer"}
    assert TENANT_FIELD_CAPS["opening_hours"] == Cap.SETTINGS_HOURS
    assert TENANT_FIELD_CAPS["ai_notice_template"] == Cap.SETTINGS_AI_NOTICE
    assert TENANT_FIELD_CAPS["time_zone"] == TENANT_FIELD_CAPS["pbx_host"] == Cap.SETTINGS_RECEPTION


def test_legacy_role():
    assert LEGACY_ROLE == {MemberRole.owner: "admin", MemberRole.admin: "admin",
                           MemberRole.manager: "viewer", MemberRole.staff: "viewer"}


def test_membership_access_reads_the_stored_values(db, harbourline):
    from tests.conftest import make_member

    m = make_member(db, harbourline, "s@harbourline.test", MemberRole.staff, departments=[]).memberships[0]
    assert m.access == Access(True, False, frozenset())
