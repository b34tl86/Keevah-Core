import pytest

from backend.models import MemberRole
from backend.permissions import (
    BUILTIN_ROLES,
    CAP_GROUPS,
    CAP_INFO,
    NO_DEPARTMENTS,
    PERSON_GRANTABLE,
    ROLE_CAPS,
    TENANT_FIELD_CAPS,
    Access,
    Cap,
    RoleSpec,
    can_grant,
    can_manage,
    default_access,
    effective_caps,
    legacy_role,
    normalise_access,
    with_implied,
)
from backend.schemas.tenant import SUPER_ADMIN_TENANT_FIELDS, TenantUpdate

MANAGER = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED,
           Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF, Cap.SETTINGS_HOURS, Cap.KNOWLEDGE_VIEW, Cap.KNOWLEDGE_EDIT,
           Cap.CALLS_TAKE_OVER,  # sending a live call to the fallback (issue #16)
           Cap.CALLS_TAKE,  # and taking it to their own phone (issue #17)
           Cap.CALLS_BLOCK,  # blocking spam callers (issue #35)
           Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE,  # meetings (#57)
           Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT,  # ready-made reports (#49)
           Cap.REPORTS_BUILD,  # saved report templates
           Cap.REPORTS_SCHEDULE,  # scheduled report emails (#49)
           Cap.GUIDE_VIEW, Cap.GUIDE_ASK}  # About Keevah and Ask for help
STAFF = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED,
         Cap.GUIDE_VIEW, Cap.GUIDE_ASK}
RECEPTIONIST = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_MARK_RETURNED,
                Cap.CALLS_TAKE_OVER, Cap.CALLS_TAKE, Cap.CALLS_BLOCK, Cap.CONTACTS_VIEW, Cap.APPOINTMENTS_VIEW, Cap.CALLS_MEETINGS,
                Cap.GUIDE_VIEW, Cap.GUIDE_ASK}


def builtin(key: str) -> RoleSpec:
    return RoleSpec(id=None, key=key, name=BUILTIN_ROLES[key].name, caps=ROLE_CAPS[key])


def custom(*caps: Cap) -> RoleSpec:
    return RoleSpec(id=99, key=None, name="Front desk", caps=frozenset(caps))


def test_role_caps_match_the_design():
    assert list(ROLE_CAPS) == ["owner", "admin", "manager", "receptionist", "staff"]
    assert ROLE_CAPS["owner"] == ROLE_CAPS["admin"] == frozenset(Cap)
    assert ROLE_CAPS["manager"] == MANAGER and ROLE_CAPS["staff"] == STAFF
    assert ROLE_CAPS["receptionist"] == RECEPTIONIST


def test_receptionist_has_no_settings_people_knowledge_editing_or_usage():
    for cap in ROLE_CAPS["receptionist"]:
        assert not cap.value.startswith(("settings.", "members.", "roles.", "usage.", "knowledge.", "audit.",
                                         "reports."))


def test_every_capability_is_explained_in_a_known_group():
    assert set(CAP_INFO) == set(Cap)
    assert all(info.group in CAP_GROUPS and info.label and info.explanation for info in CAP_INFO.values())


def test_default_access():
    assert {k: default_access(builtin(k)) for k in BUILTIN_ROLES} == {
        "owner": Access(True, True, None), "admin": Access(True, True, None), "manager": Access(True, True, None),
        "receptionist": Access(True, False, None), "staff": Access(True, False, None)}
    assert default_access(custom(Cap.CALLS_VIEW)) == Access(True, True, None)


def test_switches_take_caps_away_from_everyone_but_owners_and_admins():
    assert effective_caps(builtin("staff"), Access(False, False, None)) == STAFF - {
        Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT}
    assert effective_caps(builtin("manager"), Access(True, True, frozenset({"support"}))) == MANAGER - {
        Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF, Cap.SETTINGS_HOURS}
    assert effective_caps(builtin("owner"), Access(False, False, frozenset({"support"}))) == frozenset(Cap)
    assert effective_caps(custom(Cap.CALLS_EXPORT, Cap.CALLS_VIEW), Access(True, False, None)) == {Cap.CALLS_VIEW}


def test_the_export_switch_takes_report_downloads_too():
    off = effective_caps(builtin("manager"), Access(True, False, None))
    assert Cap.REPORTS_VIEW in off and Cap.REPORTS_EXPORT not in off and Cap.CALLS_EXPORT not in off
    assert Cap.REPORTS_EXPORT in effective_caps(builtin("manager"), Access(True, True, frozenset({"support"})))


def test_normalise_access():
    assert normalise_access(builtin("admin"), Access(False, False, frozenset({"x"}))) == Access(True, True, None)
    with pytest.raises(ValueError, match=NO_DEPARTMENTS):
        normalise_access(builtin("staff"), Access(True, False, frozenset()))


# Built-ins: who gives which. O A M R S; None is an operator.
GRANTS = {None: "OAMRS", "owner": "OAMRS", "admin": "AMRS", "manager": "", "receptionist": "", "staff": ""}


@pytest.mark.parametrize("actor", GRANTS)
def test_grant_and_manage_by_subset(actor):
    spec = None if actor is None else builtin(actor)
    caps = frozenset(Cap) if spec is None else spec.caps
    holds_members = spec is None or Cap.MEMBERS_INVITE in caps
    for key in BUILTIN_ROLES:
        expected = key[0].upper() in GRANTS[actor]
        # Managers and below could give some roles by subset, but they hold no members capability: the routes stop them.
        if holds_members:
            assert can_grant(spec, caps, builtin(key)) == can_manage(spec, caps, builtin(key)) == expected


def test_nobody_gives_a_capability_they_dont_hold():
    lead = custom(Cap.CALLS_VIEW, Cap.MEMBERS_INVITE)
    assert can_grant(lead, lead.caps, custom(Cap.CALLS_VIEW))
    assert not can_grant(lead, lead.caps, custom(Cap.CALLS_VIEW, Cap.CALLS_EXPORT))
    assert not can_grant(lead, lead.caps, builtin("staff"))
    # Switches count: a lead whose transcripts switch is off can't give transcripts.
    reader = custom(Cap.CALLS_TRANSCRIPTS, Cap.MEMBERS_INVITE)
    assert not can_grant(reader, reader.caps - {Cap.CALLS_TRANSCRIPTS}, custom(Cap.CALLS_TRANSCRIPTS))


def test_only_owners_make_owners():
    admin = builtin("admin")
    assert not can_grant(admin, admin.caps, builtin("owner"))
    assert can_grant(builtin("owner"), frozenset(Cap), builtin("owner"))
    assert can_grant(None, frozenset(Cap), builtin("owner"))


def test_every_tenant_update_field_has_a_capability():
    assert set(TENANT_FIELD_CAPS) == set(TenantUpdate.model_fields)
    assert {f for f, c in TENANT_FIELD_CAPS.items() if c is None} == SUPER_ADMIN_TENANT_FIELDS
    assert {f for f, c in TENANT_FIELD_CAPS.items() if c == Cap.SETTINGS_DEPARTMENTS} == {
        "department_extensions", "department_options", "ai_fallback_extension",
        "allow_live_transfer", "press_zero_enabled", "after_hours_press_zero_department", "staff_extension_length", "staff_strip_prefixes",
        "staff_match_caller_name", "stop_department_notes"}
    assert TENANT_FIELD_CAPS["staff_directory"] == (Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF)  # either will do
    assert TENANT_FIELD_CAPS["opening_hours"] == Cap.SETTINGS_HOURS
    assert TENANT_FIELD_CAPS["ai_notice_template"] == Cap.SETTINGS_AI_NOTICE
    assert TENANT_FIELD_CAPS["time_zone"] == TENANT_FIELD_CAPS["pbx_host"] == Cap.SETTINGS_RECEPTION


def test_legacy_role():
    assert {k: legacy_role(builtin(k)) for k in BUILTIN_ROLES} == {
        "owner": "admin", "admin": "admin", "manager": "viewer", "receptionist": "viewer", "staff": "viewer"}
    assert legacy_role(custom(*Cap)) == "viewer"


def test_membership_access_reads_the_stored_values(db, harbourline):
    from tests.conftest import make_member

    m = make_member(db, harbourline, "s@harbourline.test", MemberRole.staff, departments=[]).memberships[0]
    assert m.access == Access(True, False, frozenset())


def test_new_report_permissions_are_explained():
    assert (CAP_INFO[Cap.REPORTS_BUILD].group, CAP_INFO[Cap.REPORTS_BUILD].label) == ("Reports", "Build and save reports")
    assert (CAP_INFO[Cap.REPORTS_SHARE].group, CAP_INFO[Cap.REPORTS_SHARE].label) == ("Reports", "Share report templates")
    assert Cap.REPORTS_SHARE not in ROLE_CAPS["manager"]
    quiet = effective_caps(builtin("manager"), Access(True, False, None))  # "can export" off
    assert Cap.REPORTS_BUILD in quiet and Cap.REPORTS_EXPORT not in quiet


def test_can_export_off_removes_schedule():
    manager = builtin("manager")
    off = effective_caps(manager, Access(True, False, None))
    assert Cap.REPORTS_SCHEDULE not in off and Cap.REPORTS_EXPORT not in off and Cap.REPORTS_VIEW in off
    assert Cap.REPORTS_SCHEDULE in effective_caps(manager, Access(True, True, None))
    assert Cap.REPORTS_SCHEDULE in effective_caps(builtin("admin"), Access(True, False, None))  # full access
    assert Cap.REPORTS_SCHEDULE not in ROLE_CAPS["staff"] | ROLE_CAPS["receptionist"]


def test_contacts_and_appointments_view_are_explained():
    assert [(CAP_INFO[c].group, CAP_INFO[c].label) for c in (
        Cap.CONTACTS_VIEW, Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE, Cap.APPOINTMENTS_VIEW)] == [
        ("Contacts", "View contacts"), ("Contacts", "Add and edit contacts"), ("Contacts", "Merge and delete contacts"),
        (CAP_INFO[Cap.APPOINTMENTS_MANAGE].group, "View appointments")]
    assert (Cap.CONTACTS_VIEW, Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE, Cap.APPOINTMENTS_VIEW) == (
        "contacts.view", "contacts.edit", "contacts.delete", "appointments.view")


def test_person_grantable_is_the_extras_and_no_limited_built_in_has_them():
    assert PERSON_GRANTABLE == (Cap.CONTACTS_VIEW, Cap.CONTACTS_EDIT, Cap.CONTACTS_DELETE, Cap.APPOINTMENTS_VIEW,
                                Cap.APPOINTMENTS_MANAGE, Cap.BRANDING_MANAGE, Cap.SETTINGS_STAFF, Cap.SETTINGS_SHARING, Cap.GUIDE_VIEW,
                                Cap.GUIDE_ASK, Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE, Cap.CALLS_RESEND_EMAIL)
    # Every built-in role holds the two help permissions, Managers already edit staff, and Managers and Receptionists
    # start meetings (only Managers add outside numbers)
    help_caps = {Cap.GUIDE_VIEW, Cap.GUIDE_ASK}
    assert ROLE_CAPS["manager"] & set(PERSON_GRANTABLE) == help_caps | {
        Cap.SETTINGS_STAFF, Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE}
    assert ROLE_CAPS["receptionist"] & set(PERSON_GRANTABLE) == help_caps | {Cap.CALLS_MEETINGS, Cap.CONTACTS_VIEW,
                                                                                        Cap.APPOINTMENTS_VIEW}
    assert ROLE_CAPS["staff"] & set(PERSON_GRANTABLE) == help_caps


def test_receptionist_can_view_contacts_but_not_change_them():
    assert Cap.CONTACTS_VIEW in ROLE_CAPS["receptionist"]
    assert Cap.CONTACTS_EDIT not in ROLE_CAPS["receptionist"]
    assert Cap.CONTACTS_DELETE not in ROLE_CAPS["receptionist"]
    assert Cap.CONTACTS_VIEW not in ROLE_CAPS["staff"]


def test_receptionist_sees_the_bookings_but_cannot_change_how_booking_works():
    assert Cap.APPOINTMENTS_VIEW in ROLE_CAPS["receptionist"]
    assert Cap.APPOINTMENTS_MANAGE not in ROLE_CAPS["receptionist"]
    assert Cap.APPOINTMENTS_VIEW not in ROLE_CAPS["staff"]


def test_meeting_caps_by_role():
    for key in ("owner", "admin", "manager", "receptionist"):
        assert Cap.CALLS_MEETINGS in ROLE_CAPS[key], key
    assert Cap.CALLS_MEETINGS not in ROLE_CAPS["staff"]
    for key in ("owner", "admin", "manager"):
        assert Cap.CALLS_MEETINGS_OUTSIDE in ROLE_CAPS[key], key
    for key in ("receptionist", "staff"):
        assert Cap.CALLS_MEETINGS_OUTSIDE not in ROLE_CAPS[key], key
    assert (Cap.CALLS_MEETINGS, Cap.CALLS_MEETINGS_OUTSIDE) == ("calls.meetings", "calls.meetings_outside")
    assert (CAP_INFO[Cap.CALLS_MEETINGS].group, CAP_INFO[Cap.CALLS_MEETINGS].label) == ("Live calls", "Start meetings")
    assert CAP_INFO[Cap.CALLS_MEETINGS_OUTSIDE].label == "Add outside numbers to meetings"


def test_recording_caps_by_role():
    values = {"RECORDINGS_LISTEN": "recordings.listen", "RECORDINGS_DOWNLOAD": "recordings.download",
              "RECORDINGS_DELETE": "recordings.delete", "RECORDINGS_MANAGE": "recordings.manage"}
    caps = {name: getattr(Cap, name) for name in values}
    assert {n: str(c) for n, c in caps.items()} == values
    assert [(CAP_INFO[caps[n]].group, CAP_INFO[caps[n]].label) for n in values] == [
        ("Call logs", "Listen to recordings"), ("Call logs", "Download recordings"),
        ("Call logs", "Delete recordings"), ("Reception", "Manage recording settings")]
    assert all(CAP_INFO[c].explanation for c in caps.values())
    for key in ("owner", "admin"):
        assert set(caps.values()) <= ROLE_CAPS[key], key
    for key in ("manager", "receptionist", "staff"):
        assert not set(caps.values()) & ROLE_CAPS[key], key
    # Listening implies nothing: download and delete are their own permissions.
    assert with_implied({Cap.RECORDINGS_LISTEN}) == {Cap.RECORDINGS_LISTEN}
    assert with_implied({Cap.RECORDINGS_DOWNLOAD}) == {Cap.RECORDINGS_DOWNLOAD}
    assert with_implied({Cap.RECORDINGS_DELETE}) == {Cap.RECORDINGS_DELETE}


def test_meetings_outside_implies_meetings():
    assert with_implied({Cap.CALLS_MEETINGS_OUTSIDE}) >= {Cap.CALLS_MEETINGS}
    assert with_implied({Cap.CALLS_MEETINGS}) == {Cap.CALLS_MEETINGS}


def test_with_implied_adds_contacts_view_to_edit_or_delete():
    assert with_implied({Cap.CONTACTS_EDIT}) == {Cap.CONTACTS_EDIT, Cap.CONTACTS_VIEW}
    assert with_implied({Cap.CONTACTS_DELETE}) == {Cap.CONTACTS_DELETE, Cap.CONTACTS_VIEW}
    assert with_implied({Cap.APPOINTMENTS_VIEW}) == {Cap.APPOINTMENTS_VIEW}
    assert with_implied(()) == frozenset()


def test_extras_join_effective_caps_and_switches_never_take_them():
    extras = frozenset({Cap.CONTACTS_EDIT, Cap.CONTACTS_VIEW, Cap.APPOINTMENTS_VIEW})
    caps = effective_caps(builtin("staff"), Access(False, False, frozenset({"support"}), extras))
    assert caps == (STAFF - {Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT}) | extras
    assert Access(True, True, None).extra_caps == frozenset()
    # Full access: normalised with no extras, and already holds everything.
    assert normalise_access(builtin("admin"), Access(True, True, None, extras)) == Access(True, True, None)
    assert normalise_access(builtin("staff"), Access(True, False, None, frozenset({Cap.CONTACTS_DELETE}))) == Access(
        True, False, None, frozenset({Cap.CONTACTS_DELETE, Cap.CONTACTS_VIEW}))
