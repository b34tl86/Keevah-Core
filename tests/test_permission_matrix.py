"""Who may call every /api route: one row per route, one answer per person.

Access comes from memberships. Until each route moves onto org_scope, the old role guard (require_role) is a shim that
resolves the person's organisation and checks their role's old equivalent: Owners and Admins pass as admins, Managers
and Staff as viewers. A change to who may call a route must edit that route's row in the same commit, so access only
ever changes where intended.

The three answers are about the guard, not the route's own result:
  ALLOW   the request got past the guard (any status but 401, 403 or 404; a 422 or 400 from the route counts)
  DENY    403, signed in but not permitted
  HIDDEN  404, the thing named is not theirs to know about
"""
import re
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from tests.conftest import authenticate, set_cookie

ALLOW, DENY, HIDDEN = "allow", "deny", "hidden"  # status not in {401, 403, 404} | 403 | 404
PEOPLE = ("super_admin", "owner", "admin", "manager", "manager_no_export", "manager_limited", "receptionist", "staff",
          "staff_limited", "outsider")


@dataclass(frozen=True)
class Row:
    method: str
    path: str  # FastAPI template, e.g. "/api/call-logs/{call_id}"
    expect: dict[str, str]  # person -> ALLOW | DENY | HIDDEN
    body: dict | list | None = None
    params: dict[str, str] | None = None  # path parameter -> World.ids key, when not its own name


EVERYONE = {"super_admin": ALLOW, "owner": ALLOW, "admin": ALLOW, "manager": ALLOW, "manager_no_export": ALLOW,
            "manager_limited": ALLOW, "receptionist": ALLOW, "staff": ALLOW,
            "staff_limited": ALLOW}  # ALL_ROLES (and /api/events/calls)
ADMINS = {"super_admin": ALLOW, "owner": ALLOW, "admin": ALLOW, "manager": DENY, "manager_no_export": DENY,
          "manager_limited": DENY, "receptionist": DENY, "staff": DENY,
          "staff_limited": DENY}  # ADMIN_ROLES: Owners and Admins
SUPER = {"super_admin": ALLOW, "owner": DENY, "admin": DENY, "manager": DENY, "manager_no_export": DENY,
         "manager_limited": DENY, "receptionist": DENY, "staff": DENY,
         "staff_limited": DENY}  # SUPER_ADMIN_ONLY
RETURNERS = {**EVERYONE, "staff_limited": HIDDEN}  # calls.mark_returned on A's billing call
# settings.view, knowledge.view and knowledge.edit: every Manager, whatever their switches
MANAGERS = {**ADMINS, "manager": ALLOW, "manager_no_export": ALLOW, "manager_limited": ALLOW}
TAKERS = {**MANAGERS, "receptionist": ALLOW}  # calls.take_over and calls.take: not Staff
# Only the person who asked (World: the manager's download, still being built: past the guard, 409).
THE_REQUESTER = {"super_admin": HIDDEN, "owner": HIDDEN, "admin": HIDDEN, "manager": ALLOW, "receptionist": DENY,
                 "staff": DENY, "staff_limited": DENY,
                 "manager_no_export": DENY, "manager_limited": HIDDEN}  # Project 1's two people
# reports.schedule: Owners, Admins, Managers (export switch on), operators
SCHEDULERS = {**MANAGERS, "manager_no_export": DENY}
OWN_SCHEDULE = {"super_admin": HIDDEN, "owner": ALLOW, "admin": HIDDEN, "manager": HIDDEN,
                "receptionist": DENY, "staff": DENY, "staff_limited": DENY,
                "manager_no_export": DENY, "manager_limited": HIDDEN}  # only its owner, else 404
SCHEDULE_CHANGE = {"every": "week", "at": "08:00", "weekday": 0, "monthday": 1, "delivery": "link",
                   "format": "pdf", "recipients": []}  # past the guard: 422, nobody chosen
# contacts.view and appointments.view: Owners, Admins and Receptionists (view only), and anyone given them
FRONT_DESK_VIEWERS = {**ADMINS, "receptionist": ALLOW}
BLOCKERS = TAKERS  # calls.block (issue #35): Owners, Admins, Managers and Receptionists; not Staff
MEETERS = TAKERS  # calls.meetings (#57): Owners, Admins, Managers and Receptionists; not Staff


def outsider(base: dict[str, str], answer: str) -> dict[str, str]:
    return {**base, "outsider": answer}


def classify(status: int) -> str:
    if status == 401:
        return "unauthenticated"
    if status == 403:
        return DENY
    if status == 404:
        return HIDDEN
    return ALLOW


NOTE = {"source_id": "note_id"}
REPORT = {"key": "report_key"}
CUSTOM_REPORT = {"key": "custom_key"}
CONFIRM = {"confirm_name": "not the name"}  # wrong on purpose: past the guard it answers 400 and erases nothing

# Every row names the outsider, an Admin of Bluebay who names Harbourline (tenant_id in the path, or in the query on
# every other route): 404 wherever the guard resolves an organisation, 403 where only an operator may go.
ROWS: list[Row] = [
    # --- call logs
    Row("GET", "/api/call-logs", outsider(EVERYONE, HIDDEN)),
    # calls.export: staff's switch is off; manager_no_export has it switched off too, manager_limited has it on
    Row("GET", "/api/call-logs/export", outsider({**ADMINS, "manager": ALLOW, "manager_limited": ALLOW}, HIDDEN)),
    Row("GET", "/api/call-logs/messages", outsider(EVERYONE, HIDDEN)),
    Row("GET", "/api/call-logs/hung-up", outsider(EVERYONE, HIDDEN)),  # as messages: the call log's read right
    Row("GET", "/api/call-logs/{call_id}", outsider({**EVERYONE, "staff_limited": HIDDEN}, HIDDEN)),  # a billing call
    # calls.mark_returned, Staff included. Past the guard: 409, the billing call is not a message; staff_limited
    # (support only) doesn't see the billing call at all.
    Row("POST", "/api/call-logs/{call_id}/returned", outsider(RETURNERS, HIDDEN)),
    Row("DELETE", "/api/call-logs/{call_id}/returned", outsider(RETURNERS, HIDDEN)),  # as above
    Row("POST", "/api/call-logs/{call_id}/email", outsider(ADMINS, HIDDEN)),  # past the guard: 409, no recipient
    Row("GET", "/api/call-logs/{call_id}/recipients", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/call-logs/{call_id}/staff-recipients", outsider(ADMINS, HIDDEN)),
    # Recordings (#32): Owners and Admins. The three rows expect 404 for them because the matrix call has no recording;
    # the allowed path is covered in tests/test_recordings_api.py.
    Row("GET", "/api/call-logs/{call_id}/recording", outsider({**ADMINS, **{p: HIDDEN for p in ADMINS if ADMINS[p] == ALLOW}}, HIDDEN)),
    Row("GET", "/api/call-logs/{call_id}/recording/download",
        outsider({**ADMINS, **{p: HIDDEN for p in ADMINS if ADMINS[p] == ALLOW}}, HIDDEN)),
    Row("DELETE", "/api/call-logs/{call_id}/recording",
        outsider({**ADMINS, **{p: HIDDEN for p in ADMINS if ADMINS[p] == ALLOW}}, HIDDEN)),
    Row("POST", "/api/call-logs/{call_id}/share", outsider(ADMINS, HIDDEN), body={"user_ids": [999999]}),  # past the guard: 422, not a member
    # --- dashboard
    Row("GET", "/api/dashboard", outsider(EVERYONE, HIDDEN)),
    # never for limited people
    Row("GET", "/api/dashboard/status", outsider({**EVERYONE, "staff_limited": DENY, "manager_limited": DENY}, HIDDEN)),
    Row("GET", "/api/metrics", outsider(EVERYONE, HIDDEN)),
    Row("GET", "/api/board", outsider(EVERYONE, HIDDEN)),
    Row("GET", "/api/live-calls", outsider(EVERYONE, HIDDEN)),
    # Owners, admins, managers and receptionists send a live call to the fallback; staff can't (issue #16).
    # a department-limited manager sees only live calls of their departments (registry.active); this call has none: 404
    Row("POST", "/api/live-calls/{call_uuid}/transfer-fallback", outsider({**TAKERS, "manager_limited": HIDDEN}, HIDDEN)),
    # And take it to their own phone (issue #17). Past the guard: 409, nobody here has an extension.
    Row("POST", "/api/live-calls/{call_uuid}/take", outsider({**TAKERS, "manager_limited": HIDDEN}, HIDDEN)),  # as above
    Row("GET", "/api/live-calls/options", outsider(EVERYONE, HIDDEN)),
    # Meetings (#57): calls.meetings. Past the guard: 409, meetings are off for Harbourline. A department-limited manager
    # sees only the calls of their departments; this one has none: 404.
    Row("GET", "/api/live-calls/meeting-choices", outsider(MEETERS, HIDDEN)),
    Row("POST", "/api/live-calls/{call_uuid}/meeting/people", outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN),
        body={"kind": "staff", "name": "Nobody"}),
    Row("DELETE", "/api/live-calls/{call_uuid}/meeting/people/{person_id}", outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN),
        params={"person_id": "person_id"}),
    Row("POST", "/api/live-calls/{call_uuid}/meeting/leave", outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN)),
    Row("POST", "/api/live-calls/{call_uuid}/meeting/end", outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN)),
    Row("POST", "/api/live-calls/{call_uuid}/meeting/notes", outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN),
        body={"on": True}),
    Row("GET", "/api/live-calls/context", outsider(EVERYONE, HIDDEN)),
    Row("POST", "/api/live-calls/{call_uuid}/send-on", outsider({**TAKERS, "manager_limited": HIDDEN}, HIDDEN), body={"extension": "305"}),  # as the fallback; a body, so it gets past validation
    Row("GET", "/api/events/calls", outsider(EVERYONE, HIDDEN)),
    # --- audit, usage, voices
    Row("GET", "/api/audit-events", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/audit-events/export", outsider(ADMINS, HIDDEN)),  # audit.view, as the list
    Row("GET", "/api/audit-events/people/{user_id}", outsider(ADMINS, HIDDEN)),  # a member of A: found
    Row("GET", "/api/call-logs/{call_id}/deliveries", outsider({**EVERYONE, "staff_limited": HIDDEN}, HIDDEN)),  # as the call itself
    Row("GET", "/api/usage", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/voices", outsider(EVERYONE, ALLOW)),  # signed in: the catalogue names no organisation
    Row("GET", "/api/voices/{voice_name}/preview", outsider(ADMINS, HIDDEN)),
    # --- About Keevah and Ask for help (#62): guide.view and guide.ask, which every built-in role holds
    Row("GET", "/api/guide/sections", outsider(EVERYONE, HIDDEN)),
    Row("GET", "/api/guide/sections/{anchor}", outsider(EVERYONE, HIDDEN)),
    Row("POST", "/api/guide/ask", outsider(EVERYONE, HIDDEN)),  # past the guard: 422, no body
    # --- knowledge
    Row("GET", "/api/knowledge", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/knowledge/ask", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/knowledge/documents", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/knowledge/links", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/knowledge/links/{source_id}/update", outsider(MANAGERS, HIDDEN)),  # past the guard: 409, the link is being read
    Row("POST", "/api/knowledge/notes", outsider(MANAGERS, HIDDEN)),
    Row("PUT", "/api/knowledge/notes/{source_id}", outsider(MANAGERS, HIDDEN), params=NOTE),  # the guard now answers before the body is read
    Row("DELETE", "/api/knowledge/notes/{source_id}", outsider(MANAGERS, HIDDEN), params=NOTE),
    Row("POST", "/api/knowledge/questions/{question_id}/dismiss", outsider(MANAGERS, HIDDEN)),
    Row("DELETE", "/api/knowledge/sources/{source_id}", outsider(MANAGERS, HIDDEN)),  # past the guard: 409, the link is being read
    Row("GET", "/api/knowledge/sources/{source_id}/pages", outsider(MANAGERS, HIDDEN)),
    Row("GET", "/api/knowledge/sources/{source_id}/pages/{page_id}/text", outsider(MANAGERS, HIDDEN)),  # View text
    # --- organisations
    Row("GET", "/api/tenants", outsider(SUPER, DENY)),
    Row("POST", "/api/tenants", outsider(SUPER, DENY)),
    # settings.view, settings.staff or settings.sharing (none of the people here has either of the last two alone:
    # tests/test_staff_access.py and tests/test_staff_share_mode.py cover them); a PUT then checks each changed field.
    Row("GET", "/api/tenants/{tenant_id}", outsider(MANAGERS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}", outsider(MANAGERS, HIDDEN)),
    Row("DELETE", "/api/tenants/{tenant_id}", outsider(SUPER, DENY)),
    Row("GET", "/api/tenants/{tenant_id}/ai-notice", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/ai-notice/preview", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/clear-history", outsider(SUPER, DENY), body=CONFIRM),  # past the guard: 422, wrong name
    Row("POST", "/api/tenants/{tenant_id}/remove", outsider(SUPER, DENY), body=CONFIRM),  # past the guard: 409, still switched on
    Row("GET", "/api/tenants/{tenant_id}/setup", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-pbx", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/return-calls", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/return-calls/reconnect", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-smtp", outsider(ADMINS, HIDDEN)),
    # settings.view and settings.departments, as the staff list it tests: past the guard, 422 (no caller_id)
    # a department limit removes settings.departments, which the test needs
    Row("POST", "/api/tenants/{tenant_id}/staff-recognition/test", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    # Uploading departments needs settings.departments, so a department-limited manager is out. The POSTs are past
    # the guard: 422, no file
    Row("POST", "/api/tenants/{tenant_id}/imports/departments/preview", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/imports/departments/apply", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/departments/template", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/departments/current", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/imports/staff/preview", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/imports/staff/apply", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/staff/template", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/staff/current", outsider({**MANAGERS, "manager_limited": DENY}, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/imports/members/preview", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/imports/members/apply", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/members/template", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/imports/members/current", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/test-calls", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-calls", outsider(ADMINS, HIDDEN)),  # the guard now answers before the body is read
    Row("GET", "/api/tenants/{tenant_id}/test-calls/{test_id}", outsider(ADMINS, HIDDEN)),
    # --- waiting audio (issue #27): seeing the uploads needs settings.view; uploading, deleting, playing and the test
    # call need settings.reception (Owners, Admins and operators). Receptionists and managers have neither.
    Row("GET", "/api/tenants/{tenant_id}/waiting-audio", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/waiting-audio/files", outsider(ADMINS, HIDDEN)),  # past the guard: 422
    Row("DELETE", "/api/tenants/{tenant_id}/waiting-audio/files/{file_id}", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/waiting-audio/files/{file_id}/audio", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/waiting-audio/tracks/{track}/audio", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/waiting-audio/message-preview", outsider(ADMINS, HIDDEN)),  # 422, no body
    Row("POST", "/api/tenants/{tenant_id}/waiting-audio/test-call", outsider(ADMINS, HIDDEN)),  # 422, no body
    Row("GET", "/api/tenants/{tenant_id}/waiting-audio/test-call/{test_id}", outsider(ADMINS, HIDDEN),
        params={"test_id": "waiting_test_id"}),
    # --- branding (#22): branding.manage (Owners, Admins, operators); past the guard: 422, no body or no file. The logo
    # itself is served to anyone using the organisation (Harbourline has one); the outsider is sent to their own, which has none.
    Row("GET", "/api/tenants/{tenant_id}/branding", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/branding", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/branding/logo/{variant}", outsider(ADMINS, HIDDEN)),
    Row("DELETE", "/api/tenants/{tenant_id}/branding/logo/{variant}", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/branding/logo/{variant}", outsider(EVERYONE, HIDDEN)),
    # Uploaded fonts: branding.manage, as above (past the guard: 422, no file; removing Harbourline's 400 answers 200).
    Row("PUT", "/api/tenants/{tenant_id}/branding/font/{slot}", outsider(ADMINS, HIDDEN)),
    Row("DELETE", "/api/tenants/{tenant_id}/branding/font/{slot}", outsider(ADMINS, HIDDEN)),
    # The font itself: anyone using the organisation named in the path (Harbourline has one); the outsider gets 404.
    Row("GET", "/api/branding/font/{tenant_id}/{name}", outsider(EVERYONE, HIDDEN), params={"name": "font_name"}),
    # --- people
    Row("GET", "/api/users", outsider(SUPER, DENY)),
    Row("POST", "/api/users", outsider(SUPER, DENY)),
    Row("GET", "/api/users/{user_id}", outsider(SUPER, DENY)),
    Row("PUT", "/api/users/{user_id}", outsider(SUPER, DENY)),  # accounts across the platform: operators only
    Row("DELETE", "/api/users/{user_id}", outsider(SUPER, DENY)),
    Row("DELETE", "/api/users/{user_id}/permanent", outsider(SUPER, DENY)),  # deleted for good; 409 on a last Owner
    Row("POST", "/api/users/{user_id}/two-step/reset", outsider(SUPER, DENY)),
    # --- members of an organisation: members.view, members.invite and members.change_role (Owners, Admins and
    # operators)
    Row("GET", "/api/tenants/{tenant_id}/members", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/members", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no body
    Row("GET", "/api/tenants/{tenant_id}/members/{user_id}", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/members/{user_id}", outsider(ADMINS, HIDDEN)),  # past the guard: 422
    Row("DELETE", "/api/tenants/{tenant_id}/members/{user_id}", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/members/{user_id}/invite", outsider(ADMINS, HIDDEN)),  # 409: joined
    Row("PUT", "/api/tenants/{tenant_id}/members/{user_id}/account", outsider(ADMINS, HIDDEN)),  # 422, no body
    Row("POST", "/api/tenants/{tenant_id}/members/{user_id}/two-step/reset", outsider(ADMINS, HIDDEN)),
    # --- roles and permissions (issue #17): reading needs members.view, changing roles.manage
    Row("GET", "/api/permissions", outsider(EVERYONE, ALLOW)),  # signed in: the same list for everyone
    Row("GET", "/api/roles", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/roles", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no body
    Row("PATCH", "/api/roles/{role_id}", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no body
    Row("DELETE", "/api/roles/{role_id}", outsider(ADMINS, HIDDEN)),  # a role nobody has
    Row("POST", "/api/roles/{role_id}/duplicate", outsider(ADMINS, HIDDEN)),
    # --- system
    Row("GET", "/api/system/status", outsider(SUPER, DENY)),
    Row("POST", "/api/system/checks/{target}", outsider(SUPER, DENY)),
    Row("GET", "/api/system/ai-models", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/ai-models", outsider(SUPER, DENY)),
    Row("GET", "/api/system/gemini-key", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/gemini-key", outsider(SUPER, DENY)),
    Row("GET", "/api/system/help-key", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/help-key", outsider(SUPER, DENY)),
    Row("DELETE", "/api/system/help-key", outsider(SUPER, DENY)),
    Row("GET", "/api/system/ai-cost-rates", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/ai-cost-rates", outsider(SUPER, DENY)),
    Row("GET", "/api/system/security-policy", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/security-policy", outsider(SUPER, DENY)),
    Row("GET", "/api/system/email-settings", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/email-settings", outsider(SUPER, DENY)),
    Row("POST", "/api/system/test-smtp", outsider(SUPER, DENY)),
    Row("GET", "/api/system/backups", outsider(SUPER, DENY)),
    Row("POST", "/api/system/backups/run", outsider(SUPER, DENY)),  # past the guard: 409, backups are off in tests
    Row("GET", "/api/system/backups/list", outsider(SUPER, DENY)),
    Row("GET", "/api/system/backups/preflight", outsider(SUPER, DENY)),
    # Past the guard each answers 400: an id isn't a backup's name.
    Row("GET", "/api/system/backups/archives/{name}/download", outsider(SUPER, DENY), params={"name": "tenant_id"}),
    Row("PUT", "/api/system/backups/archives/{name}/keep", outsider(SUPER, DENY), params={"name": "tenant_id"}),
    Row("DELETE", "/api/system/backups/archives/{name}/keep", outsider(SUPER, DENY), params={"name": "tenant_id"}),
    Row("GET", "/api/system/backups/settings", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/backups/settings", outsider(SUPER, DENY)),  # past the guard: 422, no body
    Row("POST", "/api/system/backups/test-location", outsider(SUPER, DENY)),  # past the guard: 422, no body
    Row("POST", "/api/system/backups/create-folder", outsider(SUPER, DENY)),  # past the guard: 422, no body
    Row("POST", "/api/system/backups/copy", outsider(SUPER, DENY)),  # past the guard: 409, no earlier location
    Row("GET", "/api/system/backups/restore", outsider(SUPER, DENY)),
    Row("DELETE", "/api/system/backups/restore", outsider(SUPER, DENY)),
    Row("POST", "/api/system/backups/restore", outsider(SUPER, DENY)),  # past the guard: 422, no password
    Row("POST", "/api/system/backups/restore/uploads", outsider(SUPER, DENY)),  # past the guard: 422, no size
    Row("PUT", "/api/system/backups/restore/uploads/{upload_id}", outsider(SUPER, DENY),
        params={"upload_id": "tenant_id"}),  # past the guard: 422, no offset
    Row("POST", "/api/system/backups/restore/check", outsider(SUPER, DENY)),  # past the guard: 422, no key
    Row("GET", "/api/system/updates", outsider(SUPER, DENY)),
    Row("POST", "/api/system/updates/check", outsider(SUPER, DENY)),  # past the guard: 409, no updater in tests
    Row("POST", "/api/system/updates", outsider(SUPER, DENY), body={"current_password": "x"}),  # past the guard: 409
    Row("DELETE", "/api/system/updates/scheduled", outsider(SUPER, DENY)),
    Row("GET", "/api/system/updates/backup-plan", outsider(SUPER, DENY)),
    Row("POST", "/api/system/updates/continue", outsider(SUPER, DENY)),  # past the guard: 409, nothing waiting
    Row("DELETE", "/api/system/updates/preparing", outsider(SUPER, DENY)),
    Row("GET", "/api/system/updates/versions", outsider(SUPER, DENY)),
    Row("POST", "/api/system/updates/rollback", outsider(SUPER, DENY)),  # past the guard: 422, no body
    Row("PUT", "/api/system/updates/auto-rollback", outsider(SUPER, DENY)),  # past the guard: 422, no body
    Row("PUT", "/api/system/updates/github-token", outsider(SUPER, DENY), body={"token": "x"}),  # past the guard: 422
    Row("DELETE", "/api/system/updates/github-token", outsider(SUPER, DENY)),
    # --- contacts and dial-out PINs
    Row("GET", "/api/tenants/{tenant_id}/contacts", outsider(FRONT_DESK_VIEWERS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/contacts/export", outsider(FRONT_DESK_VIEWERS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/contacts/import", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no file
    Row("POST", "/api/tenants/{tenant_id}/contacts", outsider(ADMINS, HIDDEN), body={"name": "Sara", "number": "050 765 4321"}),
    Row("GET", "/api/tenants/{tenant_id}/name-sounds", outsider(FRONT_DESK_VIEWERS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/name-sounds", outsider(ADMINS, HIDDEN), body=[]),
    Row("POST", "/api/tenants/{tenant_id}/contacts/say", outsider(ADMINS, HIDDEN), body={"say_as": "4"}),  # 422 past the guard
    Row("POST", "/api/tenants/{tenant_id}/contacts/keep", outsider(ADMINS, HIDDEN), body={"ids": [0], "kept": True}),
    Row("PUT", "/api/tenants/{tenant_id}/contacts/{contact_id}", outsider(ADMINS, HIDDEN), body={"name": "Ahmed", "number": "050 123 4567"}),
    Row("DELETE", "/api/tenants/{tenant_id}/contacts/{contact_id}", outsider(ADMINS, HIDDEN)),
    # Returning callers (issue #41): past the guard, no suggestion is waiting (409) and no such contact to merge (422).
    Row("POST", "/api/tenants/{tenant_id}/contacts/{contact_id}/suggestion", outsider(ADMINS, HIDDEN), body={"accept": True}),
    Row("POST", "/api/tenants/{tenant_id}/contacts/{contact_id}/merge", outsider(ADMINS, HIDDEN), body={"other_id": 0}),
    Row("GET", "/api/tenants/{tenant_id}/caller-settings", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/caller-settings", outsider(ADMINS, HIDDEN),
        body={"recognise_callers": True, "recognise_days": 0, "save_caller_contacts": True, "country_code": "971"}),
    Row("PUT", "/api/tenants/{tenant_id}/staff-pins", outsider(ADMINS, HIDDEN), body={"name": "Nobody", "pin": "2580"}),  # past the guard: 422, no such person
    Row("DELETE", "/api/tenants/{tenant_id}/staff-pins/{name}", outsider(ADMINS, HIDDEN)),
    # --- appointment booking (issue #39): appointments.manage is Owners and Admins only; viewing is appointments.view
    Row("GET", "/api/system/calendar-apps", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/calendar-apps", outsider(SUPER, DENY), body={}),
    Row("GET", "/api/system/platform-defaults", outsider(SUPER, DENY)),
    Row("PUT", "/api/system/platform-defaults", outsider(SUPER, DENY), body={"appointments_enabled": True}),
    Row("GET", "/api/tenants/{tenant_id}/calendars", outsider(ADMINS, HIDDEN)),
    # Past the guard: 400, no calendar app is set up on this server.
    Row("POST", "/api/tenants/{tenant_id}/calendars/connect", outsider(ADMINS, HIDDEN), body={"provider": "google"}),
    Row("DELETE", "/api/tenants/{tenant_id}/calendars/{calendar_id}", outsider(ADMINS, HIDDEN)),
    # Any signed-in person: the state names the organisation and must be theirs. Past the guard: 400, no such state.
    Row("POST", "/api/calendars/oauth/finish", {**EVERYONE, "outsider": ALLOW}, body={"state": "not a state"}),
    Row("GET", "/api/tenants/{tenant_id}/appointment-settings", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/appointment-settings", outsider(ADMINS, HIDDEN), body={}),
    Row("GET", "/api/appointments", outsider(FRONT_DESK_VIEWERS, HIDDEN)),  # appointments.view: Owners, Admins and Receptionists; others if given it
    Row("GET", "/api/system/incidents", outsider(SUPER, DENY)),
    Row("POST", "/api/system/alerts/test", outsider(SUPER, DENY)),
    Row("GET", "/api/system/usage", outsider(SUPER, DENY)),
    # --- spam and robocall blocking (issue #35): the lists need calls.block (not Staff); what a blocked caller gets
    # needs settings.reception; the platform's blocklist is for operators.
    Row("GET", "/api/tenants/{tenant_id}/call-blocking", outsider(BLOCKERS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/call-blocking/entries", outsider(BLOCKERS, HIDDEN),
        body={"number": "+234 801 234 5678"}),
    Row("DELETE", "/api/tenants/{tenant_id}/call-blocking/entries/{entry_id}", outsider(BLOCKERS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/call-blocking/settings", outsider(ADMINS, HIDDEN)),  # past the guard: 422
    Row("POST", "/api/call-logs/{call_id}/block", outsider(BLOCKERS, HIDDEN)),  # the billing call's caller
    Row("GET", "/api/system/call-blocking", outsider(SUPER, DENY)),
    Row("POST", "/api/system/call-blocking/entries", outsider(SUPER, DENY), body={"number": "+234 801"}),
    Row("DELETE", "/api/system/call-blocking/entries/{entry_id}", outsider(SUPER, DENY),
        params={"entry_id": "platform_entry_id"}),
    # --- webhooks and API tokens (#40): integrations.manage (Owners, Admins and operators)
    Row("GET", "/api/tenants/{tenant_id}/webhooks", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/webhooks", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no body
    Row("PATCH", "/api/tenants/{tenant_id}/webhooks/{webhook_id}", outsider(ADMINS, HIDDEN)),  # 422, no body
    Row("DELETE", "/api/tenants/{tenant_id}/webhooks/{webhook_id}", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/webhooks/{webhook_id}/secret", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/webhooks/{webhook_id}/test", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/webhooks/{webhook_id}/deliveries", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/webhooks/{webhook_id}/deliveries/{delivery_id}/resend",
        outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/api-tokens", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/api-tokens", outsider(ADMINS, HIDDEN)),  # past the guard: 422, no body
    Row("DELETE", "/api/tenants/{tenant_id}/api-tokens/{token_id}", outsider(ADMINS, HIDDEN)),
    # --- caller data requests (#37): callers.data_requests (Owners, Admins and operators; never department-limited).
    # No body: past the guard each answers 422, and nothing is searched, exported or erased.
    Row("POST", "/api/tenants/{tenant_id}/caller-data/search", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/caller-data/export", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/caller-data/erase", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}/caller-data/opt-out", outsider(ADMINS, HIDDEN)),
    # --- reports (#49): reports.view (Owners, Admins, Managers, operators). Past the guard: 422, no body.
    Row("GET", "/api/reports", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/reports/{key}", outsider(MANAGERS, HIDDEN), params=REPORT),
    # reports.export; 422, no body. manager_no_export has the "can export" switch off.
    Row("POST", "/api/reports/{key}/export", outsider({**MANAGERS, "manager_no_export": DENY}, HIDDEN), params=REPORT),
    # The custom report by its key (report_def): the same rules, and a 422 with no body (no definition)
    Row("POST", "/api/reports/{key}", outsider(MANAGERS, HIDDEN), params=CUSTOM_REPORT),
    Row("POST", "/api/reports/{key}/export", outsider({**MANAGERS, "manager_no_export": DENY}, HIDDEN),
        params=CUSTOM_REPORT),
    Row("GET", "/api/reports/exports", outsider(MANAGERS, HIDDEN)),  # reports.view: one's own downloads
    Row("GET", "/api/reports/exports/{export_id}/download", outsider(THE_REQUESTER, HIDDEN)),
    # --- report templates (#49 project 1): reports.build saves; changing needs the owner, or reports.share with every
    # department; a role share lets every Manager see Harbourline's admin's template.
    Row("POST", "/api/reports/templates", outsider(MANAGERS, HIDDEN)),  # past the guard: 422, no body
    Row("GET", "/api/reports/templates", outsider(MANAGERS, HIDDEN)),
    Row("GET", "/api/reports/templates/{template_id}", outsider(MANAGERS, HIDDEN)),
    Row("POST", "/api/reports/templates/{template_id}/run", outsider(MANAGERS, HIDDEN), body={}),
    Row("POST", "/api/reports/templates/{template_id}/export", outsider({**MANAGERS, "manager_no_export": DENY}, HIDDEN),
        body={"format": "csv"}),  # reports.export
    Row("PATCH", "/api/reports/templates/{template_id}", outsider(ADMINS, HIDDEN), body={"version": 1, "name": "Renamed"}),
    Row("PUT", "/api/reports/templates/{template_id}/shares", outsider(ADMINS, HIDDEN), body={"roles": [], "departments": []}),
    Row("POST", "/api/reports/templates/{template_id}/clone", outsider(MANAGERS, HIDDEN), body={"name": "Copy"}),
    Row("DELETE", "/api/reports/templates/{template_id}", outsider(ADMINS, HIDDEN)),
    # --- scheduled report emails (project 3): reports.view and reports.schedule, one organisation; a schedule is
    # reached only through its owner, so anyone else gets 404. Past the guard: 422 (no template, or nobody chosen).
    Row("GET", "/api/report-schedules", outsider(SCHEDULERS, HIDDEN)),
    Row("POST", "/api/report-schedules", outsider(SCHEDULERS, HIDDEN)),
    Row("GET", "/api/report-schedules/recipients", outsider(SCHEDULERS, HIDDEN)),
    Row("PUT", "/api/report-schedules/{schedule_id}", outsider(OWN_SCHEDULE, HIDDEN), body=SCHEDULE_CHANGE),
    Row("POST", "/api/report-schedules/{schedule_id}/pause", outsider(OWN_SCHEDULE, HIDDEN)),
    Row("POST", "/api/report-schedules/{schedule_id}/resume", outsider(OWN_SCHEDULE, HIDDEN)),
    Row("POST", "/api/report-schedules/{schedule_id}/send-now", outsider(OWN_SCHEDULE, HIDDEN)),
    Row("DELETE", "/api/report-schedules/{schedule_id}", outsider(OWN_SCHEDULE, HIDDEN)),
]

# The public API (/api/v1) answers API tokens only, never a session: nobody's cookies get past its guard, whatever
# their role (test_token_routes_refuse_every_session). tests/test_public_api.py checks the tokens themselves.
TOKEN_ROUTES = {
    ("GET", "/api/v1/calls"),
    ("GET", "/api/v1/calls/{call_id}"),
    ("GET", "/api/v1/messages"),
    ("POST", "/api/v1/messages/{call_id}/returned"),
}


def _row_id(row: Row) -> str:
    return f"{row.method} {row.path}"


def _case_id(value) -> str:
    return _row_id(value) if isinstance(value, Row) else value  # called once for the row, once for the person


@pytest.fixture(autouse=True)
def _nothing_leaves_the_machine(monkeypatch):
    async def fake_preview(*args, **kwargs):
        return b"RIFF"

    async def no_checks(*args, **kwargs):
        return []

    async def ami_stub(*args, **kwargs):
        return False, "stub"

    async def one_comment(*args, **kwargs):
        yield ": ok\n\n"

    monkeypatch.setattr("backend.routers.voices.get_voice_preview", fake_preview)
    monkeypatch.setattr("backend.services.system_status.check_gemini", no_checks)
    monkeypatch.setattr("backend.services.system_status.check_asterisk", no_checks)
    monkeypatch.setattr("backend.routers.tenants.check_ami", ami_stub)
    monkeypatch.setattr("backend.routers.dashboard.sse_events", one_comment)

    async def no_answer(*args, **kwargs):
        return "no_answer"  # the telephony service, which isn't running here

    monkeypatch.setattr("backend.services.telephony_control.put_through", no_answer)

    import httpx

    # Google and Microsoft: disconnecting a calendar revokes its token there.
    monkeypatch.setattr("backend.services.calendar.providers.transport",
                        httpx.MockTransport(lambda request: httpx.Response(200, json={})))


@pytest.fixture(autouse=True)
def _a_connected_calendar(world, db):
    """Harbourline has a Google calendar connected (issue #39)."""
    from backend.models import CalendarConnection
    from backend.services.crypto import encrypt_value

    conn = CalendarConnection(tenant_id=world.tenant_a.id, provider="google", owner_kind="organisation",
                              account="desk@harbourline.test", refresh_token_enc=encrypt_value("refresh"))
    db.add(conn)
    db.commit()
    world.ids["calendar_id"] = conn.id


@pytest.fixture(autouse=True)
def _a_call_in_progress(world, db):
    """Harbourline has a call in progress, and lets staff send live calls to the fallback."""
    from backend.services.live_calls import registry

    world.tenant_a.allow_live_transfer = True
    db.commit()
    registry.upsert(world.ids["call_uuid"], world.tenant_a.id, caller_id="+971501234567", status="in_progress")
    yield
    registry.clear()


@pytest.fixture(autouse=True)
def _a_shared_template(world, db):
    """Harbourline's admin has a template shared with the Manager role."""
    from tests.report_helpers import make_template, manager_role

    template = make_template(db, world.people["admin"], world.tenant_a, role_ids=[manager_role(db)])
    world.ids["template_id"] = template.id
    from tests.schedule_helpers import make_schedule

    owner = world.people["owner"]  # the one person who may reach this schedule
    world.ids["schedule_id"] = make_schedule(db, template, owner, [owner]).id


@pytest.fixture(autouse=True)
def _a_guide_section(world):
    """A section of the manuals, for the reading view's route (a name it doesn't know is 404 for everyone)."""
    from backend.services import guide_corpus

    world.ids["anchor"] = guide_corpus.load()[0].anchor


@pytest.fixture(autouse=True)
def _branding_on_with_a_logo(world, db):
    """Harbourline has branding allowed and a light logo, and an uploaded font in its 400 slot."""
    import hashlib

    from backend.models import BrandFont, BrandLogo

    world.tenant_a.branding_allowed = True
    db.add(BrandLogo(tenant_id=world.tenant_a.id, variant="light", content_type="image/png", data=b"png"))
    digest = hashlib.sha256(b"wOF2").hexdigest()
    db.add(BrandFont(tenant_id=world.tenant_a.id, slot="400", data=b"wOF2", sha256=digest, weight_min=400, weight_max=400,
                     filename="Brand.woff2"))
    db.commit()
    world.ids["variant"] = "light"
    world.ids["slot"] = "400"
    world.ids["font_name"] = f"400.{digest[:16]}.woff2"


def _send(client, row: Row, world) -> int:
    values = {name: world.ids[(row.params or {}).get(name, name)] for name in re.findall(r"{(\w+)}", row.path)}
    query = {} if "{tenant_id}" in row.path else {"tenant_id": world.ids["tenant_id"]}
    response = client.request(
        row.method, row.path.format(**values), params=query,
        headers={"X-CSRF-Token": "test-csrf-token"}, json=row.body,
    )
    return response.status_code


@pytest.mark.parametrize(("row", "person"), [(r, p) for r in ROWS for p in r.expect], ids=_case_id)
def test_matrix(app, world, row, person):
    client = authenticate(TestClient(app), world.people[person])
    assert classify(_send(client, row, world)) == row.expect[person]


def test_every_api_route_is_in_the_matrix(app):
    # FastAPI 0.161 nests included routers, so app.routes has no APIRoute for /api; the schema lists them all
    served = {(m.upper(), p) for p, ops in app.openapi()["paths"].items() if p.startswith("/api/") for m in ops}
    assert served == {(r.method, r.path) for r in ROWS} | TOKEN_ROUTES
    assert all(path.startswith("/api/v1/") for _method, path in TOKEN_ROUTES)
    assert not any(r.path.startswith("/api/v1/") for r in ROWS)


@pytest.mark.parametrize("route", sorted(TOKEN_ROUTES), ids=lambda r: f"{r[0]} {r[1]}")
@pytest.mark.parametrize("person", PEOPLE)
def test_token_routes_refuse_every_session(app, world, route, person):
    """A dashboard session is no way into the public API, with or without the CSRF header (which it doesn't check)."""
    method, path = route
    client = authenticate(TestClient(app), world.people[person])
    url = path.format(call_id=world.ids["voicemail_id"])
    assert client.request(method, url).status_code == 401
    assert client.request(method, url, headers={"X-CSRF-Token": "test-csrf-token"}).status_code == 401


def test_every_row_names_everyone():
    assert all(set(r.expect) == set(PEOPLE) for r in ROWS)


@pytest.mark.parametrize("row", ROWS, ids=_row_id)
def test_every_row_refuses_a_signed_out_request(app, world, row):
    client = TestClient(app)
    set_cookie(client, "csrf_token", "test-csrf-token")
    assert classify(_send(client, row, world)) == "unauthenticated"
