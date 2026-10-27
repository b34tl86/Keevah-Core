"""Who may call every /api route today: one row per route, one answer per person.

This pins the three fixed roles (super admin, admin, viewer) before they are replaced by memberships. A later change
to who may call a route must edit that route's row in the same commit, so access only ever changes where intended.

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
PEOPLE = ("super_admin", "admin", "viewer", "outsider")


@dataclass(frozen=True)
class Row:
    method: str
    path: str  # FastAPI template, e.g. "/api/call-logs/{call_id}"
    expect: dict[str, str]  # person -> ALLOW | DENY | HIDDEN
    body: dict | None = None
    params: dict[str, str] | None = None  # path parameter -> World.ids key, when not its own name


EVERYONE = {"super_admin": ALLOW, "admin": ALLOW, "viewer": ALLOW}  # ALL_ROLES (and /api/events/calls)
ADMINS = {"super_admin": ALLOW, "admin": ALLOW, "viewer": DENY}  # ADMIN_ROLES
SUPER = {"super_admin": ALLOW, "admin": DENY, "viewer": DENY}  # SUPER_ADMIN_ONLY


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
CONFIRM = {"confirm_name": "not the name"}  # wrong on purpose: past the guard it answers 400 and erases nothing

ROWS: list[Row] = [
    # --- call logs
    Row("GET", "/api/call-logs", EVERYONE),
    Row("GET", "/api/call-logs/export", ADMINS),
    Row("GET", "/api/call-logs/messages", EVERYONE),
    Row("GET", "/api/call-logs/{call_id}", outsider(EVERYONE, HIDDEN)),
    Row("POST", "/api/call-logs/{call_id}/returned", outsider(ADMINS, HIDDEN)),  # past the guard: 409, the billing call is not a message
    Row("DELETE", "/api/call-logs/{call_id}/returned", outsider(ADMINS, HIDDEN)),  # past the guard: 409, as above
    # --- dashboard
    Row("GET", "/api/dashboard", EVERYONE),
    Row("GET", "/api/dashboard/status", EVERYONE),
    Row("GET", "/api/metrics", EVERYONE),
    Row("GET", "/api/board", EVERYONE),
    Row("GET", "/api/live-calls", EVERYONE),
    Row("GET", "/api/events/calls", EVERYONE),
    # --- audit, usage, voices
    Row("GET", "/api/audit-events", ADMINS),
    Row("GET", "/api/usage", ADMINS),
    Row("GET", "/api/voices", EVERYONE),
    Row("GET", "/api/voices/{voice_name}/preview", ADMINS),
    # --- knowledge
    Row("GET", "/api/knowledge", ADMINS),
    Row("POST", "/api/knowledge/ask", ADMINS),
    Row("POST", "/api/knowledge/documents", ADMINS),
    Row("POST", "/api/knowledge/links", ADMINS),
    Row("POST", "/api/knowledge/links/{source_id}/update", outsider(ADMINS, HIDDEN)),  # past the guard: 409, the link is being read
    Row("POST", "/api/knowledge/notes", ADMINS),
    Row("PUT", "/api/knowledge/notes/{source_id}", outsider(ADMINS, ALLOW), params=NOTE),  # today: 422 before the organisation check
    Row("DELETE", "/api/knowledge/notes/{source_id}", outsider(ADMINS, HIDDEN), params=NOTE),
    Row("POST", "/api/knowledge/questions/{question_id}/dismiss", outsider(ADMINS, HIDDEN)),
    Row("DELETE", "/api/knowledge/sources/{source_id}", outsider(ADMINS, HIDDEN)),  # past the guard: 409, the link is being read
    Row("GET", "/api/knowledge/sources/{source_id}/pages", outsider(ADMINS, HIDDEN)),
    # --- organisations
    Row("GET", "/api/tenants", SUPER),
    Row("POST", "/api/tenants", SUPER),
    Row("GET", "/api/tenants/{tenant_id}", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/tenants/{tenant_id}", outsider(ADMINS, ALLOW)),  # today: 422 before the organisation check
    Row("DELETE", "/api/tenants/{tenant_id}", outsider(SUPER, DENY)),
    Row("GET", "/api/tenants/{tenant_id}/ai-notice", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/ai-notice/preview", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/clear-history", outsider(SUPER, DENY), body=CONFIRM),  # past the guard: 422, wrong name
    Row("POST", "/api/tenants/{tenant_id}/remove", outsider(SUPER, DENY), body=CONFIRM),  # past the guard: 409, still switched on
    Row("GET", "/api/tenants/{tenant_id}/setup", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-pbx", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-smtp", outsider(ADMINS, HIDDEN)),
    Row("GET", "/api/tenants/{tenant_id}/test-calls", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/tenants/{tenant_id}/test-calls", outsider(ADMINS, ALLOW)),  # today: 422 before the organisation check
    Row("GET", "/api/tenants/{tenant_id}/test-calls/{test_id}", outsider(ADMINS, HIDDEN)),
    # --- people
    Row("GET", "/api/users", ADMINS),
    Row("POST", "/api/users", ADMINS),
    Row("GET", "/api/users/{user_id}", outsider(ADMINS, HIDDEN)),
    Row("PUT", "/api/users/{user_id}", outsider(ADMINS, ALLOW)),  # today: 422 before the organisation check
    Row("DELETE", "/api/users/{user_id}", outsider(ADMINS, HIDDEN)),
    Row("POST", "/api/users/{user_id}/invite", outsider(ADMINS, HIDDEN)),  # past the guard: 409, the member has already joined
    Row("POST", "/api/users/{user_id}/two-step/reset", outsider(ADMINS, HIDDEN)),
    # --- system
    Row("GET", "/api/system/status", SUPER),
    Row("POST", "/api/system/checks/{target}", SUPER),
    Row("GET", "/api/system/ai-models", SUPER),
    Row("PUT", "/api/system/ai-models", SUPER),
    Row("GET", "/api/system/ai-cost-rates", SUPER),
    Row("PUT", "/api/system/ai-cost-rates", SUPER),
    Row("GET", "/api/system/security-policy", SUPER),
    Row("PUT", "/api/system/security-policy", SUPER),
    Row("GET", "/api/system/email-settings", SUPER),
    Row("PUT", "/api/system/email-settings", SUPER),
    Row("POST", "/api/system/test-smtp", SUPER),
    Row("GET", "/api/system/backups", SUPER),
    Row("POST", "/api/system/backups/run", SUPER),  # past the guard: 409, backups are off in tests
    Row("GET", "/api/system/incidents", SUPER),
    Row("POST", "/api/system/alerts/test", SUPER),
    Row("GET", "/api/system/usage", SUPER),
]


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
    assert served == {(r.method, r.path) for r in ROWS}


def test_every_row_names_everyone_but_the_outsider():
    assert all(set(r.expect) >= set(PEOPLE) - {"outsider"} for r in ROWS)


@pytest.mark.parametrize("row", ROWS, ids=_row_id)
def test_every_row_refuses_a_signed_out_request(app, world, row):
    client = TestClient(app)
    set_cookie(client, "csrf_token", "test-csrf-token")
    assert classify(_send(client, row, world)) == "unauthenticated"
