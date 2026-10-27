# People and Permissions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One login can belong to several organisations, with a role (Owner, Admin, Manager or Staff) and three switches in each. Every organisation keeps at least one Owner, and one place decides access.

**Architecture:**
- **Data.** A new `memberships` table holds one person in one organisation: role, switches, departments, on or off, and invite state. A flagged backfill moves today's `users.role` and `users.tenant_id` into it without widening anything.
- **One access check.** `backend/permissions.py` is the capability table (pure data). `backend/services/scope.py: resolve_scope` turns (person, requested organisation) into an `OrgScope` on every request. `org_scope(Cap…)` and `platform_operator` guard the routes. A deprecated `require_role` shim answers the old guards from memberships until every route has moved.
- **Which organisation.** Each request names its organisation with `tenant_id` (path or query). The dashboard keeps one active organisation per browser tab and adds it to every request. Nothing about scope is in the token or in memory.
- **Departments.** Department-limited people read calls through `department_clause`. Their dashboard numbers come from the call logs, not the hourly tally. The live calls registry filters by department.
- **People.** A members API with the grant table, the last-Owner guard and account stewards. Invites become pending memberships, and an existing account joins without a new password.

**Tech Stack:**
- Python 3.13, FastAPI 0.161, SQLAlchemy 2, SQLite (hand-written migrations);
- pytest with in-memory SQLite and fake SMTP;
- React 19, TanStack Query 5, react-router 8, vitest, MSW.

**Spec:** `docs/superpowers/specs/2026-10-27-people-and-permissions-design.md` (the design). Read it with this plan. Where this plan is silent, the design decides.

Every implementer reads the design document (`docs/superpowers/specs/2026-10-27-people-and-permissions-design.md`) alongside their task; the task text names the design section for each detail it doesn't repeat.

## Global Constraints

- **Anti-goals (from the design, verbatim):**
  - Erasing one organisation **never** deletes an account that also belongs to another organisation.
  - One organisation's admin **never** changes the sign-in details (email, password, two-step sign-in) of a person who also belongs to another organisation.
  - A department-limited person **never** sees calls, call counts or totals from other departments.
  - No permission **ever** widens silently during the migration.
    - The one deliberate widening, Staff marking messages returned, is a role definition.
    - It arrives with T4 and is named in the release notes.
  - A super admin is never made a member of an organisation.
  - A member's role never reaches the platform.
  - The access token never carries a role or an organisation.
- **The token:** "The access token never carries a role or an organisation." Session token claims stay `sub`, `ver` and `sid` (plus `jti` on the refresh token). Access is resolved from the database on every request.
- **404, not 403, out of scope:**
  - "A member naming an organisation: needs a usable membership there. Every other case answers 404 `ORG_NOT_FOUND`, so ids can't be probed. That covers: not a member, switched off, invite pending, organisation off."
  - "A member without the capability: 403. A call outside their departments: 404, like other organisations' calls."
- **The last-Owner rule:** "Every organisation keeps at least one active Owner. No change through the API takes it from one Owner to none." The guard refuses only a change from at least one active Owner to none. The answer is 409 with "Every organisation needs an owner. Make someone else an owner first."
- **Copy:** British English, plain words, the house voice in `DESIGN.md`. No new frontend dependencies.
- **Examples:** no real organisation names. Use "Harbourline Logistics" or "Bluebay Clinic" in fixtures, tests and docs.
- **Migrations:** hand-written: `create_all`, `_ensure_column` and flagged backfills like `call_tally.backfill`. No Alembic.
- **Test commands** (every task's full verification step runs these):
  - **Backend**, from the worktree root. This is the main tree's venv; `pyproject.toml` puts `.` on the path, so the worktree's code is the one tested.

    ```bash
    /Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q
    uvx ruff check <the .py files you changed>
    ```

    Expected: no failures or errors (the permission matrix included); ruff prints `All checks passed!`, with no new findings.
  - **Frontend**, from `frontend/`:

    ```bash
    npx vitest run
    npx tsc -b --noEmit
    npm run lint
    npm run build
    ```

    Expected: all tests pass; no type errors; no new lint warnings; the build's own check passes (initial JS within 200 KB).
  - The worktree has no `node_modules`. Link the main tree's once: `ln -s /Users/techadmin/Documents/Project/Keevah/frontend/node_modules frontend/node_modules`. The lockfile is the same (`f560d61`), and `frontend/.gitignore` ignores the link. Never commit it.
  - Ruff's scope is always the files you changed, never whole folders.
- **No network in tests:** fake SMTP, stubbed Gemini and AMI, no crawls.
- **Live ports:** never contact ports 8000, 8002, 4573, 9092 or 5038. A live trial runs there. `tests/conftest.py` pins the telephony ports to 1 and refuses connections to these ports. Never start the app or point anything at them.
- **Never read `.env` files.** The suite sets `KEEVAH_ENV_FILE=""`.
- **CHANGELOG:** add a line under `## [Unreleased]` (Added, Changed or Removed) for each user-visible change. Each task says whether it has one.
- **Commits:**
  - Nothing is pushed or merged without the owner's say-so.
  - The implementer commits each task (small commits are fine); the reviewer then reviews that commit range. Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Never stage other people's uncommitted files (e.g. `agent-office.html`).
- **The permission matrix** (`tests/test_permission_matrix.py`, Task 1) runs in every task. A task that changes who may call a route updates that route's row in the same commit.

## Review Focus

1. **A Manager saves Reception settings with the whole form**, as the current form and every Owner's and Admin's form do. Values that come back spelt differently must not count as changes: blank or null, trimmed text, opening-hours keys in another order, department options with their defaults filled in. Otherwise a Manager's department edit fails with 403. (Task 4c, `test_manager_saves_the_whole_form_with_only_a_department_changed`.)
2. **A person in two organisations opens Keevah in a fresh tab or just after signing in.** The very first page requests already carry `tenant_id`, so nothing answers 422 "Choose an organisation". (Task 5b, "sends tenant_id on the very first page request after me arrives".)
3. **Someone is invited with an email typed in different capitals** ("Ana.Kaya@Harbourline.TEST" for an existing ana.kaya@harbourline.test). The existing account gets a pending membership. No second account is made and no "already exists" error appears. (Task 6b, `test_invite_matches_an_existing_account_whatever_the_capitals`.)
4. **A department is renamed or deleted after someone was limited to it.**
   - They keep seeing the calls recorded under the old name and nothing more. Never "all departments".
   - An empty list sees nothing.
   - Saving their other switches still works.

   (Task 4b, `test_a_stale_department_name_shows_only_calls_under_that_name` and `test_an_empty_department_list_sees_nothing`; Task 6b, `test_a_stale_department_name_never_blocks_saving_other_switches`.)
5. **An invite link is opened on a computer where someone else is signed in**, such as a shared reception PC. Accepting joins the invited account only. The signed-in person's session and memberships are untouched. The page doesn't offer them a switch to an organisation they aren't in. (Task 6a, `test_accepting_while_someone_else_is_signed_in_changes_only_the_invited_account`; Task 7b, "doesn't offer a switch when the invite is for someone else".)

## Tasks and release groups

The design's T1–T8 are split where one implementer or one reviewer couldn't hold a task. Splits also follow ownership: Felix (backend), Ava (frontend), Archie (docs), Victor (tests only).

| Release | Tasks | Note |
|---|---|---|
| R1 | 1, 2, 3a, 3b | design T1–T3 |
| R2 | 4a, 4b, 4c, 5a, 5b, 5c | design T4–T5. Staff can mark messages returned. |
| R3 | 6a, 6b, 7a, 7b | design T6–T7, **must ship together** (6b narrows `/api/users`, which the old Users page uses) |
| R4 | 8a, 8b, 8c | design T8, once R3 has started at least once |

**New files:**
- `backend/models/membership.py`, `backend/permissions.py`;
- `backend/services/{scope,memberships,membership_backfill,operators}.py`;
- `backend/routers/members.py`, `backend/schemas/member.py`;
- `frontend/src/auth/active-org.ts`, `frontend/src/lib/capabilities.ts`;
- `frontend/src/components/layout/OrganisationSwitcher.tsx`, `frontend/src/features/members/*`;
- `frontend/src/features/login/AcceptInvitePage.tsx`;
- tests named in each task.

---

### Task 1: Pin today's permission matrix (Victor, R1)

**Files:**
- Modify: `tests/conftest.py` (add `World` and the `world` fixture)
- Create: `tests/test_permission_matrix.py`

**Interfaces:**
- Consumes: today's code only.
- Produces:

```python
# tests/conftest.py
@dataclass
class World:
    tenant_a: Tenant   # "Harbourline Logistics", subdomain "harbourline", departments billing 1001 / support 1002,
                       # pbx_port 1, show_server_status True
    tenant_b: Tenant   # "Bluebay Clinic", subdomain "bluebay", pbx_port 1
    ids: dict[str, int | str]   # path values by name (below)
    people: dict[str, User]     # person -> account

@pytest.fixture
def world(db) -> World
```

- `world.ids`:
  - `"tenant_id"`: tenant A.
  - `"call_id"`: A's billing call: disposition transferred, `transferred_to_extension="1001"`, `transfer_attempts=[{"department": "billing", "style": "cold", "outcome": "put_through", "notes_due": False}]`.
  - `"support_call_id"`: a call put through to extension `"1002"` with a support attempt.
  - `"voicemail_id"`: a voicemail with no department.
  - `"source_id"`: a link source (`kind="link"`, `url="https://harbourline.test/faq"`, `status="reading"`, `is_reading=True`). Being read, it answers 409 to update or delete, so no crawl starts.
  - `"note_id"`: a note (`kind="note"`, `note_text="Parking is free after 6 pm."`, `status="ready"`).
  - `"question_id"`: a `KnowledgeQuestion`.
  - `"test_id"`: a finished `TestCall`.
  - `"user_id"`: viewer `member@harbourline.test`.
  - `"voice_name"`: `"Aoede"`.
  - `"target"`: `"asterisk"`.

  Build the rows as `tests/test_org_erasure.py: populate` builds them.
- `world.people` in this task:
  - `"super_admin"`: `operator@keevah.test`;
  - `"admin"`: `admin@harbourline.test`, admin of A;
  - `"viewer"`: `viewer@harbourline.test`, viewer of A;
  - `"outsider"`: `admin@bluebay.test`, admin of B.

```python
# tests/test_permission_matrix.py
ALLOW, DENY, HIDDEN = "allow", "deny", "hidden"   # status not in {401, 403, 404} | 403 | 404
PEOPLE = ("super_admin", "admin", "viewer", "outsider")
@dataclass(frozen=True)
class Row:
    method: str
    path: str                              # FastAPI template, e.g. "/api/call-logs/{call_id}"
    expect: dict[str, str]                 # person -> ALLOW | DENY | HIDDEN
    body: dict | None = None
    params: dict[str, str] | None = None   # path parameter -> World.ids key, when not its own name
ROWS: list[Row]                            # one per (method, path): 65 today
EVERYONE = {"super_admin": ALLOW, "admin": ALLOW, "viewer": ALLOW}    # ALL_ROLES (and /api/events/calls)
ADMINS = {"super_admin": ALLOW, "admin": ALLOW, "viewer": DENY}       # ADMIN_ROLES
SUPER = {"super_admin": ALLOW, "admin": DENY, "viewer": DENY}        # SUPER_ADMIN_ONLY
def outsider(base: dict[str, str], answer: str) -> dict[str, str]    # base plus the outsider's answer
def classify(status: int) -> str                                     # 401 -> "unauthenticated"
```

- **Request convention** (`_send`):
  - Fill path parameters from `world.ids`, using `row.params` where given.
  - Add `tenant_id=<A>` to the query of every request whose path has no `{tenant_id}`.
  - Send `X-CSRF-Token: test-csrf-token` and `json=row.body` (None: no body).
  - `TestClient` re-raises server errors, so a 500 fails the test.
- **An autouse fixture in the module** stops anything leaving the machine:
  - `backend.routers.voices.get_voice_preview` → `b"RIFF"`;
  - `backend.services.system_status.check_gemini` and `check_asterisk` → `[]`;
  - `backend.routers.tenants.check_ami` → `(False, "stub")`;
  - `backend.routers.dashboard.sse_events` → an async generator that yields `": ok\n\n"` once.
- **The expected table:**
  - Each row's base comes from its route's current guard:
    - `ALL_ROLES` → `EVERYONE`;
    - `ADMIN_ROLES`, `knowledge.get_scope` and `tenants._per_person` → `ADMINS`;
    - `SUPER_ADMIN_ONLY` → `SUPER`;
    - `/api/events/calls` → `EVERYONE`.
  - The outsider column appears only on rows with an id in the path (`{tenant_id}`, `{call_id}`, `{source_id}`, `{question_id}`, `{test_id}`, `{user_id}`):
    - HIDDEN;
    - DENY where the route is super-admin only;
    - ALLOW on `PUT /api/tenants/{tenant_id}`, `POST /api/tenants/{tenant_id}/test-calls`, `PUT /api/knowledge/notes/{source_id}` and `PUT /api/users/{user_id}`. Today those answer 422, because their organisation check runs after body validation.
  - Note routes use `params={"source_id": "note_id"}`.
  - Where today's code answers differently, today's code wins. Record the answer with a one-line comment saying why.

- [ ] **Step 1: Write the tests**

```python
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
```

Example rows (write all 65):

```python
Row("GET", "/api/call-logs", EVERYONE),
Row("GET", "/api/call-logs/export", ADMINS),
Row("GET", "/api/call-logs/{call_id}", outsider(EVERYONE, HIDDEN)),
Row("POST", "/api/call-logs/{call_id}/returned", outsider(ADMINS, HIDDEN)),
Row("DELETE", "/api/knowledge/notes/{source_id}", outsider(ADMINS, HIDDEN), params={"source_id": "note_id"}),
Row("PUT", "/api/tenants/{tenant_id}", outsider(ADMINS, ALLOW)),  # today: 422 before the organisation check
Row("DELETE", "/api/tenants/{tenant_id}", outsider(SUPER, DENY)),
Row("POST", "/api/system/checks/{target}", SUPER),
```

- [ ] **Step 2: Run them.** They pin today's behaviour, so they pass. A failure means a row is wrong, not the code.

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_permission_matrix.py`
Expected: all pass.

- [ ] **Step 3: Run the full suite and lint.**

Run: the backend commands in Global Constraints → Test commands.
Expected: no failures; `All checks passed!`

- [ ] **Step 4: Commit:** `test: pin today's permission matrix`. No CHANGELOG line (tests only).

### Task 2: Membership data and the migration (Felix, R1)

**Files:**
- Create: `backend/models/membership.py`, `backend/services/membership_backfill.py`, `backend/services/memberships.py`
- Modify:
  - `backend/models/__init__.py`, `backend/models/user.py:15-57`;
  - `backend/database.py:130-132` (after the invite columns), `backend/main.py:45-46`;
  - `backend/routers/users.py`, `backend/routers/invites.py:63-119`;
  - `backend/services/verification_codes.py:70-77` (`issue_link`) and `:148-162` (`cancel_invite`, `withdraw_invite` end with `mirror_legacy_user`), `backend/services/org_erasure.py:78-119`;
  - `backend/routers/password_reset.py:85` and `backend/services/account_service.py:113`: an invited person's password reset and own email change. They mirror through `cancel_invite`/`withdraw_invite`; check each commits the membership change with its own.
  - `backend/schemas/tenant.py:239` (`TenantOut`), `backend/routers/tenants.py`.
- Test:
  - `tests/test_membership_backfill.py`, `tests/test_memberships.py`;
  - `tests/conftest.py`, `tests/test_users_router.py`, `tests/test_org_erasure.py`, `tests/test_tenants_router.py`.

**Interfaces:**
- Consumes: nothing new. Fixtures (existing, `tests/conftest.py`): `db`, `tenant`, `super_admin`, `super_admin_client`, `admin_client`, `client`, `mail_server`. (`invites_on` stays local to `tests/test_invites.py` until Task 6a; tests elsewhere set the public address themselves.)
- Produces:

```python
# backend/models/membership.py (exported from backend.models)
class MemberRole(str, enum.Enum): owner = "owner"; admin = "admin"; manager = "manager"; staff = "staff"
class Membership(Base): ...   # table "memberships": columns exactly as design § "Data model → Memberships (new)"
    user: Mapped["User"]      # foreign_keys=[user_id]
    tenant: Mapped[Tenant]
    @property
    def invite_status(self) -> Literal["pending", "failed"] | None:
        ...  # "failed" if invite_failed, else "pending" while accepted_at is None
# backend/models/user.py
class UserRole(str, enum.Enum): super_admin; admin; viewer; member     # member is new (data change only)
User.needs_password: Mapped[bool] = mapped_column(default=False)
User.memberships: Mapped[list[Membership]]   # cascade="all, delete-orphan", passive_deletes=True, foreign_keys=[Membership.user_id]
User.is_super_admin -> bool                  # property: role == super_admin
# backend/services/memberships.py
LAST_OWNER = "Every organisation needs an owner. Make someone else an owner first."
def active_owner_count(db: Session, tenant_id: int) -> int
@contextmanager
def owner_guard(db: Session, tenant_id: int) -> Iterator[None]   # before; yield; flush; after; 409 LAST_OWNER if before > 0 == after
def legacy_member_role(db: Session, tenant_id: int, role: UserRole) -> MemberRole
def mirror_legacy_user(db: Session, user: User) -> Membership | None   # Tasks 2 to 6b only
# backend/services/membership_backfill.py
FLAG_V1 = "memberships_backfilled_v1"
@dataclass(frozen=True)
class BackfillReport:
    ran: bool; memberships: int; owners: int; owner_missing: tuple[int, ...]
def backfill(db: Session) -> BackfillReport
# backend/services/verification_codes.py
def issue_link(db: Session, user: User, purpose: str, ttl: timedelta, *, target: str | None = None) -> str
# backend/schemas/tenant.py
TenantOut.needs_owner: bool = False      # no active Owner; filled in by routers/tenants.py
# tests/conftest.py
def make_user(db, email, role, tenant=None, password=DEFAULT_PASSWORD, is_active=True) -> User
    # admin -> Membership(admin); viewer -> Membership(staff, transcripts on, export off); accepted; is_active on both
def make_member(db, tenant, email, role: MemberRole, *, password=DEFAULT_PASSWORD, is_active=True,
                accepted=True, **access) -> User      # User(role=member, tenant_id=tenant.id) + add_membership
def add_membership(db, user, tenant, role: MemberRole, *, is_active=True, accepted=True, **access) -> Membership
    # access defaults: owner/admin/manager transcripts on, export on; staff transcripts on, export off; departments None
```

**Rules the implementer can't infer:**
- **`legacy_member_role`:** admin → `owner` when `active_owner_count == 0`, else `admin`; viewer → `staff`.
- **`active_owner_count`** counts Owner memberships that are switched on and accepted, on active accounts. Whether the organisation is on doesn't matter.
- **`mirror_legacy_user`** copies a legacy account onto its single membership (`user.tenant_id`). It creates the membership if it's missing and returns None for operators.
  - **Role:**
    - viewer → staff, with transcripts on, export off and every department;
    - admin keeps an existing Owner, or else takes `legacy_member_role`. Creating or editing an admin in an organisation with no active Owner therefore makes them its Owner (design, "Answers to the builder check" 5);
    - Owners and Admins always have transcripts on, export on and every department.
  - **`is_active`** ← `user.is_active`.
  - **Invite fields:** copies `invite_sent_at` and `invite_failed`. Sets `accepted_at = utcnow()` once the account is no longer invited (`user.invite_status is None`).
- **Every legacy write mirrors:** create, role change, switch off or on, delete, invite sent, resent, failed, accepted or withdrawn. Wrap the write and the mirror in `owner_guard(db, tenant_id)` before the commit.
- **`verification_codes.cancel_invite` and `withdraw_invite`** end with `mirror_legacy_user(db, user)` (import it inside the functions). So the paths outside `routers/users.py` mirror too: a password reset by an invited person (`routers/password_reset.py:85`) leaves the membership accepted, and an email change they confirm themselves (`services/account_service.py:113`) leaves it pending and "failed". Without this, from Task 3b they'd be refused at sign-in.
- **Legacy invites issue their link** with `target=str(user.tenant_id)`, so no link made from now on lacks an organisation.
- **`backfill`** runs once, behind the `SystemSetting` flag `FLAG_V1`, in one transaction (rollback and re-raise on any error). It's called in the lifespan right after `call_tally.backfill(db)`. In order:
  1. `INSERT OR IGNORE INTO memberships … SELECT … FROM users WHERE tenant_id IS NOT NULL AND role IN ('admin','viewer')`:
     - role admin → `'admin'`, viewer → `'staff'`;
     - `can_read_transcripts=1`, `can_export` = 1 for admin and 0 for viewer, `departments` NULL;
     - `is_active = users.is_active`, `created_at = users.created_at`;
     - invite fields copied;
     - `accepted_at = created_at` unless the person is invited (`invite_sent_at` set, or `invite_failed`).

     Then `UPDATE users SET needs_password = 1` for the invited ones.
  2. Re-key live invite links with the design's `UPDATE verification_codes … WHERE purpose = 'invite' AND target IS NULL`.
  3. For each organisation with no Owner membership, promote one admin membership, preferring in order:
     - the oldest switched-on, accepted one (by `created_at`, then `id`);
     - then the oldest switched-on pending one;
     - then the oldest switched-off one, which stays switched off.
  4. An organisation with no candidate gets nobody:
     - `audit_service.record(db, "tenant.owner_missing", tenant_id=t.id, details={"name": t.name})`;
     - a `log.warning` naming the organisation and its id.
  5. Write `record(db, "membership.backfilled", tenant_id=None, details={"memberships": n, "owners": k, "owner_missing": len(missing)})`, set the flag and commit.
- **`org_erasure.remove`:**
  1. Deletes the accounts whose only membership is in this organisation (never operators).
  2. Sets `users.tenant_id = NULL` for every other account with this `tenant_id`.
  3. Lets memberships cascade.

  `erased["users"]` counts the accounts deleted, and `erased["memberships"]` the memberships.
- **`run_migrations`:** `_ensure_column(conn, "users", "needs_password", "BOOLEAN NOT NULL DEFAULT 0")`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_membership_backfill.py: users written in the old shape (User rows with role admin/viewer and
# tenant_id, no memberships). "harbourline": ada (admin, oldest), ben (admin), val (viewer); "bluebay": viewers only.
def test_people_become_members_with_their_roles(db, old_shape):
    report = backfill(db)
    assert report.ran and report.memberships == 5 and report.owners == 1
    assert roles(db, "harbourline") == {"ada@harbourline.test": ("owner", True, True, None),
                                        "ben@harbourline.test": ("admin", True, True, None),
                                        "val@harbourline.test": ("staff", True, False, None)}
def test_running_twice_changes_nothing(db, old_shape):
    backfill(db); before = snapshot(db)
    assert backfill(db) == BackfillReport(False, 0, 0, ()) and snapshot(db) == before
def test_owner_is_the_oldest_switched_on_accepted_admin(db, old_shape_pending_oldest):
    backfill(db)   # the oldest admin is still invited; the next oldest has accepted
    assert owner_of(db, harbourline) == ("ben@harbourline.test", True)
def test_owner_falls_back_to_a_pending_admin_then_a_switched_off_one(db):
    # organisation p: a pending admin and a switched-off admin; organisation t: only a switched-off admin
    backfill(db)
    assert owner_of(db, p)[0] == "pending@harbourline.test"
    assert owner_of(db, t) == ("off@harbourline.test", False) and tenant_out(db, t).needs_owner is True
def test_no_owner_is_invented_for_an_organisation_with_only_viewers(db, old_shape, caplog):
    report = backfill(db)
    assert report.owner_missing == (bluebay.id,) and owner_of(db, bluebay) is None
    assert audit(db, "tenant.owner_missing").tenant_id == bluebay.id and "Bluebay Clinic" in caplog.text
def test_pending_invites_stay_pending(db, invited_admin):
    m = membership(db, invited_admin)
    assert (m.accepted_at, m.invite_status, invited_admin.needs_password) == (None, "pending", True)
def test_live_invite_links_are_rekeyed_to_their_organisation(db, invited_admin):
    assert link_row(db, invited_admin).target == str(invited_admin.tenant_id)
def test_operators_get_no_membership(db, old_shape): assert db.query(Membership).filter_by(user_id=root.id).count() == 0
def test_switched_off_people_get_switched_off_memberships(db, old_shape): assert membership(db, off).is_active is False
def test_backfilled_line_has_counts_and_no_organisation(db, old_shape):
    e = audit(db, "membership.backfilled")
    assert e.tenant_id is None and e.details == {"memberships": 5, "owners": 1, "owner_missing": 1}
def test_a_failure_halfway_leaves_nothing_behind(db, old_shape, monkeypatch):
    monkeypatch.setattr(membership_backfill, "_promote_owners", boom)
    with pytest.raises(RuntimeError): backfill(db)
    assert db.query(Membership).count() == 0 and db.get(SystemSetting, FLAG_V1) is None
def test_migrations_add_needs_password_to_an_old_database(tmp_path):
    # as tests/test_invites.py: test_migrations_add_the_invite_columns_to_an_old_database, run twice
    assert conn.execute(text("SELECT needs_password FROM users WHERE id = 1")).one() == (0,)

# tests/test_memberships.py
def test_owner_guard_refuses_the_last_active_owner_going(db, tenant):
    m = add_owner(db, tenant)
    with pytest.raises(HTTPException) as e, owner_guard(db, tenant.id): m.role = MemberRole.admin
    assert (e.value.status_code, e.value.detail) == (409, LAST_OWNER)
def test_owner_guard_allows_it_while_another_owner_stays(db, tenant):
    m, _other = add_owner(db, tenant), add_owner(db, tenant)
    with owner_guard(db, tenant.id): m.role = MemberRole.admin
    assert active_owner_count(db, tenant.id) == 1
def test_owner_guard_allows_an_organisation_that_never_had_an_owner(db, tenant):
    staff = make_member(db, tenant, "s@test.com", MemberRole.staff).memberships[0]
    with owner_guard(db, tenant.id): staff.is_active = False   # 0 -> 0 raises nothing
    assert active_owner_count(db, tenant.id) == 0
def test_active_owner_count_ignores_pending_switched_off_and_closed_accounts(db, tenant):
    assert active_owner_count(db, tenant.id) == 1   # with one each of pending, switched-off, account-off Owners
def test_two_owners_demoting_each_other_at_once_one_is_refused(tmp_path):
    # file database, two sessions in two threads, as tests/test_invites.py's accept race
    assert sorted(outcomes) == ["ok", "refused"]

# tests/test_users_router.py (legacy writes keep the membership in step)
def test_first_admin_of_an_organisation_without_an_owner_becomes_owner(super_admin_client, db, tenant):
    assert membership_role(db, "first@test.com") == "owner" and membership_role(db, "second@test.com") == "admin"
def test_a_new_viewer_is_staff_with_transcripts_and_no_export(admin_client, db):
    assert access_of(db, "v@test.com") == ("staff", True, False, None)
@pytest.mark.parametrize("write", LEGACY_WRITES)
# create, invite, role change, off, on, delete, resend, accept, an admin's email change, a password reset by an invited
# person (POST /auth/password-reset/confirm: cancel_invite), an email change confirmed by an invited person
# (POST /auth/email/confirm: withdraw_invite). Invites need `mail_server` plus settings.public_base_url, set the way
# tests/test_invites.py: invites_on sets it (Task 6a moves that fixture to conftest).
def test_after_each_legacy_write_the_account_and_membership_agree(write, admin_client, client, mail_server, monkeypatch, db):
    u, m = write(...)
    assert (m.role in (MemberRole.owner, MemberRole.admin)) == (u.role == UserRole.admin)
    assert (m.is_active, m.invite_status) == (u.is_active, u.invite_status)
def test_demoting_the_only_owner_on_the_users_page_is_refused(super_admin_client, db, tenant):
    assert resp.status_code == 409 and resp.json()["detail"] == LAST_OWNER

# tests/test_org_erasure.py
def test_removing_an_organisation_keeps_an_account_that_also_belongs_elsewhere(super_admin_client, db, two_orgs):
    assert db.get(User, shared.id) is not None and db.get(User, sole.id) is None
    assert [m.tenant_id for m in db.get(User, shared.id).memberships] == [other.id]
    assert erased["users"] == sole_count and erased["memberships"] == membership_count
# tests/test_tenants_router.py
def test_organisations_list_flags_needs_owner(super_admin_client, db, tenant):
    assert [t["needs_owner"] for t in super_admin_client.get("/api/tenants").json()] == [True]
```

- [ ] **Step 2: Run; they fail** (`ImportError: cannot import name 'Membership'`).

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_membership_backfill.py tests/test_memberships.py`
Expected: FAIL.

- [ ] **Step 3: Implement** the model, the services, the legacy mirroring, `issue_link(target=)`, the erasure change and `needs_owner`. Update `make_user` and add `make_member` and `add_membership`.

- [ ] **Step 4: Run the new tests, the full suite and lint.**

Run: the backend commands in Global Constraints → Test commands.
Expected: no failures, the matrix included; `All checks passed!`

- [ ] **Step 5: CHANGELOG** (Changed): "Upgrade: on first start everyone moves into a membership of their organisation. Admins become Admin, and the oldest active admin of each organisation becomes its Owner. Viewers become Staff, with transcripts and without export, as today. Nobody gains a permission. An organisation with no admin who could own it gets no Owner: it's logged and recorded in the audit log (`tenant.owner_missing`)."
- [ ] **Step 6: Commit:** `feat: memberships, and the first-start move into them`.

### Task 3a: The capability table and the scope (Felix, R1)

**Files:**
- Create: `backend/permissions.py`, `backend/services/scope.py`
- Modify:
  - `backend/models/membership.py` (`access`);
  - `backend/dependencies.py` (add `org_scope` and `platform_operator`; nothing uses them yet);
  - `backend/schemas/common.py` (move `Blankable` here from `backend/routers/call_logs.py:40-45` and re-import it there);
  - `tests/conftest.py` (the shared fixtures below; `world` now takes its two organisations from `harbourline` and `bluebay`).
- Test: `tests/test_permissions.py`, `tests/test_scope.py`

**Interfaces:**
- Consumes: `Membership`, `MemberRole` and `make_member`/`add_membership` (Task 2). Fixtures: `db`, `app`, `tenant`, `super_admin`.
- Produces, in `tests/conftest.py` (defined once here; every later task uses these names):

```python
@pytest.fixture
def harbourline(db) -> Tenant      # make_tenant(db, "Harbourline Logistics", "harbourline"), time_zone "Asia/Dubai"
@pytest.fixture
def bluebay(db) -> Tenant          # make_tenant(db, "Bluebay Clinic", "bluebay"), time_zone "Europe/London"
@pytest.fixture
def two_org_person(db, harbourline, bluebay) -> User   # "dana@harbourline.test": Owner of Harbourline, Staff of Bluebay
@pytest.fixture
def two_org_client(app, two_org_person) -> TestClient  # authenticate(TestClient(app), two_org_person)
```

- Produces, in the backend:

```python
# backend/permissions.py: pure data, no database access
class Cap(StrEnum): ...        # the 17 names and values in design § "Enforcement → The capability table";
                               # the role matrix is design § "Who sees what → Roles and capabilities"
@dataclass(frozen=True)
class Access:
    can_read_transcripts: bool; can_export: bool; departments: frozenset[str] | None
ROLE_RANK: dict[MemberRole, int]               # staff 1, manager 2, admin 3, owner 4
ROLE_CAPS: dict[MemberRole, frozenset[Cap]]    # the design's matrix, switch caps included for Manager and Staff
DEFAULT_ACCESS: dict[MemberRole, Access]
FULL_ACCESS_ROLES = frozenset({MemberRole.owner, MemberRole.admin})
LEGACY_ROLE: dict[MemberRole, str]             # owner/admin -> "admin", manager/staff -> "viewer"
TENANT_FIELD_CAPS: dict[str, Cap | None]       # every TenantUpdate field; None = operators only
NO_DEPARTMENTS = "Choose at least one department, or All departments"
def normalise_access(role: MemberRole, access: Access) -> Access   # full for Owner/Admin; ValueError(NO_DEPARTMENTS) on frozenset()
def effective_caps(role: MemberRole, access: Access) -> frozenset[Cap]
def can_grant(actor: MemberRole | None, role: MemberRole) -> bool    # None = operator
def can_manage(actor: MemberRole | None, target: MemberRole) -> bool
# backend/models/membership.py
Membership.access -> Access   # stored values as they are (departments as a frozenset), never raising
# backend/services/scope.py
ORG_NOT_FOUND = "Organisation not found"
CHOOSE_ORGANISATION = "Choose an organisation"
NO_ORGANISATION = "You aren't part of an organisation"
@dataclass(frozen=True)
class OrgScope:
    user: User; tenant: Tenant | None; role: MemberRole | None; caps: frozenset[Cap]
    departments: frozenset[str] | None; membership_id: int | None
    tenant_id -> int | None; is_operator -> bool; actor_role -> str      # "super_admin" or role.value
    zone -> ZoneInfo                                                       # the organisation's; UTC across organisations
    def can(self, cap: Cap) -> bool
    def require(self, cap: Cap) -> None                                    # 403 "Insufficient permissions"
def usable_memberships(db: Session, user: User) -> list[Membership]       # by organisation name; [] for operators
def has_usable_membership(db: Session, user: User) -> bool
def resolve_scope(db: Session, user: User, requested_tenant_id: int | None, *, allow_platform: bool = False) -> OrgScope
def me_scope(db: Session, user: User, requested_tenant_id: int | None) -> OrgScope | None
def _org_gate(db: Session, membership: Membership) -> None               # does nothing yet; called for every member scope
# backend/dependencies.py
def org_scope(*caps: Cap, allow_platform: bool = False) -> Callable[..., OrgScope]
    # inner: (request, tenant_id: Annotated[int | None, Blankable] = None, user=Depends(get_current_user), db=Depends(get_db))
    # path when the route has {tenant_id}, else the query; checks every cap; sets request.state.user_id = user.id
def platform_operator(user: User = Depends(get_current_user)) -> User   # 403 "Insufficient permissions" unless an operator
```

**Rules:**
- **`effective_caps`:**
  - Owner and Admin get `ROLE_CAPS[role]` whatever the access.
  - Manager and Staff lose `calls.transcripts` without that switch and `calls.export` without theirs.
  - A department-limited Manager or Staff (departments not None) loses `settings.departments` and `settings.hours`.
- **`OrgScope.departments`** is None for operators, Owners and Admins. For others it's the membership's list. A stored empty list stays empty: they see nothing.
- **Usable membership:** switched on, accepted, its organisation on, its account on.
- **An operator's scope** has `role=None` and `caps=frozenset(Cap)`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_permissions.py
MANAGER = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED,
           Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_HOURS, Cap.KNOWLEDGE_VIEW, Cap.KNOWLEDGE_EDIT}
STAFF = {Cap.DASHBOARD_VIEW, Cap.CALLS_VIEW, Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT, Cap.CALLS_MARK_RETURNED}
def test_role_caps_match_the_design():
    assert ROLE_CAPS[MemberRole.owner] == ROLE_CAPS[MemberRole.admin] == frozenset(Cap)
    assert ROLE_CAPS[MemberRole.manager] == MANAGER and ROLE_CAPS[MemberRole.staff] == STAFF
def test_default_access():
    assert DEFAULT_ACCESS == {MemberRole.owner: Access(True, True, None), MemberRole.admin: Access(True, True, None),
                              MemberRole.manager: Access(True, True, None), MemberRole.staff: Access(True, False, None)}
def test_switches_take_caps_away_from_managers_and_staff_only():
    assert effective_caps(MemberRole.staff, Access(False, False, None)) == STAFF - {Cap.CALLS_TRANSCRIPTS, Cap.CALLS_EXPORT}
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
        "department_extensions", "department_options", "ai_fallback_extension"}
    assert TENANT_FIELD_CAPS["opening_hours"] == Cap.SETTINGS_HOURS
    assert TENANT_FIELD_CAPS["ai_notice_template"] == Cap.SETTINGS_AI_NOTICE
    assert TENANT_FIELD_CAPS["time_zone"] == TENANT_FIELD_CAPS["pbx_host"] == Cap.SETTINGS_RECEPTION
def test_legacy_role():
    assert LEGACY_ROLE == {MemberRole.owner: "admin", MemberRole.admin: "admin",
                           MemberRole.manager: "viewer", MemberRole.staff: "viewer"}

# tests/test_scope.py: harbourline ("Asia/Dubai"), bluebay ("Europe/London") and two_org_person from conftest. Local to
# this file: ana (Owner of Harbourline), limited_staff (Staff of Harbourline, ["support"]), pending_only, off_tenant,
# person(state)
def status_of(call) -> tuple[int, str]: ...   # (status, detail) of the HTTPException `call` raises
def test_operator_naming_no_organisation_gets_the_platform_scope_where_allowed(db, super_admin):
    s = resolve_scope(db, super_admin, None, allow_platform=True)
    assert (s.tenant, s.role, s.caps, s.departments, s.actor_role, s.zone.key) == (
        None, None, frozenset(Cap), None, "super_admin", "UTC")
def test_operator_elsewhere_must_choose(db, super_admin):
    assert status_of(lambda: resolve_scope(db, super_admin, None)) == (422, CHOOSE_ORGANISATION)
def test_operator_naming_an_unknown_organisation(db, super_admin):
    assert status_of(lambda: resolve_scope(db, super_admin, 999)) == (404, ORG_NOT_FOUND)
def test_operator_may_open_a_switched_off_organisation(db, super_admin, off_tenant):
    assert resolve_scope(db, super_admin, off_tenant.id).tenant_id == off_tenant.id
@pytest.mark.parametrize("state", ["not_member", "switched_off", "pending", "organisation_off", "account_off"])
def test_member_naming_an_organisation_they_cannot_use_gets_404(db, state, harbourline):
    assert status_of(lambda: resolve_scope(db, person(state), harbourline.id)) == (404, ORG_NOT_FOUND)
def test_member_scope_carries_role_caps_departments_and_zone(db, harbourline):
    s = resolve_scope(db, limited_staff, harbourline.id)
    assert (s.role, s.departments, Cap.CALLS_EXPORT in s.caps, s.zone.key) == (
        MemberRole.staff, frozenset({"support"}), False, "Asia/Dubai")
def test_member_naming_none_with_one_usable_membership_gets_it(db, ana, harbourline):
    assert resolve_scope(db, ana, None).tenant_id == harbourline.id
def test_member_naming_none_with_two_must_choose(db, two_org_person):
    assert status_of(lambda: resolve_scope(db, two_org_person, None)) == (422, CHOOSE_ORGANISATION)
def test_member_with_nothing_usable_gets_403(db, pending_only):
    assert status_of(lambda: resolve_scope(db, pending_only, None)) == (403, NO_ORGANISATION)
def test_org_gate_runs_for_member_scopes(db, ana, harbourline, monkeypatch):
    monkeypatch.setattr(scope, "_org_gate", refuse_403)
    assert status_of(lambda: resolve_scope(db, ana, harbourline.id))[0] == 403
def test_require_refuses_a_missing_capability(db, limited_staff, harbourline):
    s = resolve_scope(db, limited_staff, harbourline.id)
    assert status_of(lambda: s.require(Cap.AUDIT_VIEW)) == (403, "Insufficient permissions")
def test_usable_memberships_are_ordered_by_organisation_name(db, two_org_person):
    assert [m.tenant.name for m in usable_memberships(db, two_org_person)] == ["Bluebay Clinic", "Harbourline Logistics"]
def test_me_scope_never_raises(db, super_admin, two_org_person, bluebay):
    assert me_scope(db, two_org_person, 999).tenant.name == "Bluebay Clinic"
    assert me_scope(db, super_admin, None) is None and me_scope(db, super_admin, 999) is None
    assert me_scope(db, super_admin, bluebay.id).tenant_id == bluebay.id
def test_org_scope_binds_path_or_query_and_records_the_person(db, engine, ana, harbourline):
    # a small FastAPI app: "/t/{tenant_id}" and "/q", both Depends(org_scope(Cap.CALLS_VIEW))
    assert client.get(f"/t/{harbourline.id}").json() == client.get(f"/q?tenant_id={harbourline.id}").json() == {
        "tenant_id": harbourline.id, "user_id": ana.id}
    assert client.get("/q?tenant_id=").json()["tenant_id"] == harbourline.id   # blank means none
def test_platform_operator_refuses_members(db, ana):
    assert small_app_client(ana).get("/platform").status_code == 403
```

- [ ] **Step 2: Run; they fail** (`ModuleNotFoundError: backend.permissions`).

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_permissions.py tests/test_scope.py`
Expected: FAIL.

- [ ] **Step 3: Implement** the two modules, `Membership.access`, `org_scope`, `platform_operator` and the `Blankable` move.
- [ ] **Step 4: Run them, the full suite and lint.**

Run: the backend commands in Global Constraints → Test commands.
Expected: no failures; `All checks passed!`

- [ ] **Step 5: Commit:** `feat: capability table and organisation scope`. No CHANGELOG line (nothing uses them yet).

### Task 3b: Every route and every sign-in onto memberships (Felix, R1)

**Files:**
- Modify:
  - `backend/dependencies.py:22-68` (shim, `authenticate_token`);
  - `backend/services/sign_in.py:91-106`;
  - `backend/routers/auth.py:76,97,184`, `backend/routers/password_reset.py:35-37`;
  - `backend/routers/invites.py:103` (the accept check);
  - `backend/services/security_policy.py:84-86`, `backend/routers/account.py:116,177`;
  - `backend/services/membership_backfill.py` (v2), `backend/services/memberships.py`;
  - `backend/routers/users.py` (switch off and on write the membership);
  - `tests/conftest.py` (people fixtures, `world.people`), `tests/test_permission_matrix.py`.
- Create: `tests/test_no_legacy_guards.py`
- Test: `tests/test_sign_in_rules.py`, `tests/test_membership_backfill.py`, `tests/test_scope.py`, `tests/test_users_router.py`, `tests/test_invites.py`, `tests/test_two_step_login.py`.
  - Also `tests/test_usage.py` (`test_other_org_usage_ignored_for_admin`, line 84) and `tests/test_group_dashboard_api.py` (`test_client_staff_see_only_their_own_organisation_whatever_they_ask_for`, line 41). They encode today's fall-back to the member's own organisation. Rewrite each to assert `(resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")`, as `test_naming_another_organisation_is_404` below does.

**Interfaces:**
- Consumes (Task 3a):
  - `resolve_scope(db, user, requested_tenant_id, *, allow_platform=False) -> OrgScope`;
  - `has_usable_membership(db, user) -> bool`;
  - `LEGACY_ROLE`;
  - fixtures `bluebay` and `harbourline` (the `world` tenants) from `tests/conftest.py`, plus the existing `tenant`, `admin`, `admin_client`, `viewer`, `super_admin`, `client`.
- Produces:

```python
# backend/dependencies.py
def require_role(roles: list[str]) -> Callable[..., User]
    # DEPRECATED (Tasks 3b to 8b). Operators pass iff "super_admin" in roles. Members: a super-admin-only list is
    # 403 with no scope resolved; otherwise resolve_scope(db, user, <path or query tenant_id; blank = None;
    # not a number = 422 "tenant_id must be a number">) and pass iff LEGACY_ROLE[scope.role] in roles.
    # Sets request.state.user_id.
def authenticate_token(db, token, token_type="access") -> tuple[User, UserSession, dict]
    # no longer reads user.tenant; requires user.is_super_admin or has_usable_membership(db, user)
# backend/services/sign_in.py
def blocked_reason(db: Session, user: User) -> str | None   # "inactive_account" | "no_organisation" | None
# backend/services/security_policy.py
def requires_two_step(db: Session, policy: SecurityPolicy, user: User) -> bool
    # policy on, and an operator or any switched-on Owner or Admin membership
# backend/services/membership_backfill.py
FLAG_V2 = "memberships_backfilled_v2"   # UPDATE users SET is_active = 1 WHERE role IN ('admin','viewer'); after v1
# backend/services/memberships.py
def pending_membership(db: Session, user: User, target: str | None) -> Membership | None
    # the not-yet-accepted membership a link was issued for (target = str(tenant_id)), only while it, its
    # organisation and the account are on
# tests/conftest.py
fixtures: owner, manager, staff ("owner@test.com", "manager@test.com", "staff@test.com") of `tenant`;
staff_limited ("limited@test.com", departments=["support"]); outsider ("outsider@bluebay.test", Admin of `bluebay`);
and owner_client, manager_client, staff_client, staff_limited_client, outsider_client
```

**Rules:**
- **The membership becomes authoritative for on or off.**
  - Legacy `PUT /api/users/{id}` with `is_active`, and `DELETE /api/users/{id}`, now set the person's `Membership.is_active` and never `users.is_active`. They still revoke sessions, withdraw the invite and run inside `owner_guard`.
  - `mirror_legacy_user` stops copying `is_active`.
  - The router's responses report `is_active` as `user.is_active and membership.is_active`.
  - Otherwise someone switched off in R2 by an organisation admin couldn't be switched back on from the Members page in R3.
- **Invite accept** replaces `blocked_reason` with `pending_membership(db, user, row.target)`. None answers 400 `LINK_DEAD`.
- **The matrix grows to the design's people.**
  - `PEOPLE = ("super_admin", "owner", "admin", "manager", "staff", "staff_limited", "outsider")`, with `viewer` dropped (Staff now).
  - `world.people` gains `owner@`, `manager@`, `staff@` and `limited@harbourline.test` (Staff, `["support"]`), all via `make_member`.
  - `"user_id"` stays `member@harbourline.test`, now created with `make_member(db, harbourline, "member@harbourline.test", MemberRole.staff)`. The new `staff@harbourline.test` is a separate account. `viewer@harbourline.test` goes with the `viewer` key.
  - The groups become:
    - `EVERYONE` = all six non-outsiders ALLOW;
    - `ADMINS` = super_admin, owner and admin ALLOW, with manager, staff and staff_limited DENY;
    - `SUPER` = super_admin only.
  - Every row now names the outsider:
    - HIDDEN on every organisation route, including the four Task 1 exceptions;
    - DENY on super-admin-only routes;
    - ALLOW on `/api/events/calls` until Task 4b.
- **`tests/test_no_legacy_guards.py`:** `BASELINE = 54`. It counts `require_role(` in every `backend/**/*.py` except `backend/dependencies.py`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sign_in_rules.py
def test_a_member_whose_only_organisation_is_off_cannot_sign_in(client, db, admin, tenant):
    tenant.is_active = False; db.commit()
    assert login(client, admin.email).status_code == 401
    assert last_audit(db, "auth.login_failed").details["reason"] == "no_organisation"
def test_switching_the_organisation_back_on_restores_access(client, db, admin, tenant):
    tenant.is_active = False; db.commit(); tenant.is_active = True; db.commit()
    assert login(client, admin.email).status_code == 200
def test_one_organisation_off_still_lets_them_into_the_other(client, db, tenant, bluebay):
    # ana: staff of tenant (off) and of bluebay (on)
    assert login(client, ana.email).status_code == 200
def test_someone_whose_only_membership_is_pending_cannot_sign_in(client, db, tenant):
    ana = make_member(db, tenant, "ana@test.com", MemberRole.staff, accepted=False)
    assert login(client, ana.email).status_code == 401
    assert last_audit(db, "auth.login_failed").details["reason"] == "no_organisation"
def test_an_operator_signs_in_with_no_membership(client, super_admin): assert login(...).status_code == 200
def test_an_open_session_ends_when_the_last_usable_membership_goes(admin_client, db, admin):
    membership(db, admin).is_active = False; db.commit()
    assert admin_client.get("/auth/me").status_code == 401
# tests/test_membership_backfill.py
def test_v2_switches_accounts_on_but_a_switched_off_person_still_cannot_sign_in(db, client, old_shape_off):
    backfill(db)
    assert db.get(User, off.id).is_active is True and login(client, off.email).status_code == 401
def test_v2_runs_once(db, old_shape):
    backfill(db); db.get(User, val.id).is_active = False; db.commit(); backfill(db)
    assert db.get(User, val.id).is_active is False   # an operator's switch-off after v2 stays
# tests/test_two_step_login.py
def test_two_step_is_required_of_operators_owners_and_admins_only(db, super_admin, owner, admin, manager, staff):
    policy = SecurityPolicy(require_two_step_for_admins=True)
    assert [requires_two_step(db, policy, u) for u in (super_admin, owner, admin, manager, staff)] == [
        True, True, True, False, False]
# tests/test_scope.py (over HTTP: the shim's answer)
def test_naming_another_organisation_is_404(outsider_client, tenant):
    resp = outsider_client.get(f"/api/call-logs?tenant_id={tenant.id}")
    assert (resp.status_code, resp.json()["detail"]) == (404, "Organisation not found")
# tests/test_users_router.py
def test_switching_someone_off_on_the_users_page_switches_their_membership(admin_client, client, db, viewer):
    body = admin_client.put(f"/api/users/{viewer.id}", json={"is_active": False}, headers=H).json()
    assert body["is_active"] is False and membership(db, viewer).is_active is False and viewer.is_active is True
    assert login(client, viewer.email).status_code == 401
    admin_client.put(f"/api/users/{viewer.id}", json={"is_active": True}, headers=H)
    assert login(client, viewer.email).status_code == 200
# tests/test_invites.py
def test_an_invite_for_a_switched_off_organisation_is_refused(admin_client, client, invites_on, db, tenant):
    tenant.is_active = False; db.commit()
    assert _refused(_accept(client, _token(invites_on[-1])))
# tests/test_no_legacy_guards.py
def test_require_role_count_never_goes_up():
    assert _count() <= BASELINE, "Move routes onto org_scope or platform_operator; don't add require_role"
```

Update `test_after_each_legacy_write_the_account_and_membership_agree` (Task 2): from here it asserts `m.is_active == response["is_active"]`, and `u.is_active is True`.

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_sign_in_rules.py tests/test_membership_backfill.py tests/test_permission_matrix.py`
Expected: FAIL.

- [ ] **Step 3: Implement** the shim, the sign-in checks, the accept check, the two-step policy and its callers (`sign_in.next_step`, `auth.refresh`, `account.py`), v2, and the legacy on/off change.
- [ ] **Step 4: Run the full suite and lint.**

Run: the backend commands in Global Constraints → Test commands.
Expected: no failures; `All checks passed!`

- [ ] **Step 5: CHANGELOG** (Changed):
  - "Switching an organisation off now blocks only that organisation's memberships; switching it back on restores them."
  - "Naming an organisation you don't belong to now answers 404 'Organisation not found'. It used to fall back to your own organisation."
- [ ] **Step 6: Commit:** `feat: access and sign-in read memberships`.

### Task 4a: Audit lines name their organisation and the actor's role (Felix, R2)

**Files:**
- Modify:
  - `backend/services/audit_service.py:16-50`, `backend/models/audit.py`, `backend/schemas/audit.py`;
  - `backend/database.py` (`_ensure_column(conn, "audit_events", "actor_role", "VARCHAR(20)")`);
  - `backend/routers/audit.py:23-62`;
  - every `audit_service.record(` call site (`grep -rn "audit_service.record(" backend`: 45 today) in `routers/{account,alerts,auth,call_logs,invites,knowledge,password_reset,system,tenants,usage,users}.py`, `services/{account_service,email_service,org_erasure,retention,sign_in,test_calls}.py` and `services/backup/runner.py`.
- Test:
  - `tests/test_audit.py`: its own `record` calls at lines 45 and 53 pass `tenant_id=None`;
  - `tests/test_org_erasure.py`: pass `tenant_id` explicitly at its two `record` calls, `tenant_id=org_id` at line 455 (a line by one of its own people) and `tenant_id=tenant.id` at line 570. Keep what each test checks;
  - `tests/test_no_legacy_guards.py` (`BASELINE = 53`).

**Interfaces:**
- Consumes: `OrgScope`, `resolve_scope` and `org_scope(Cap.AUDIT_VIEW, allow_platform=True)` (Task 3a). Fixtures (Task 3b): `manager`, `staff`, `outsider`; existing `admin`, `admin_client`, `super_admin`, `super_admin_client`, `client`, `tenant`.
- Produces:

```python
def record(db: Session, action: str, *, tenant_id: int | None, actor: User | None = None,
           actor_role: str | None = None, request: Request | None = None, outcome: str = "success",
           subject: str | None = None, target_type: str | None = None, target_id: object = None,
           details: dict | None = None) -> AuditEvent           # tenant_id required: _UNSET is gone
def record_in(db: Session, scope: OrgScope, action: str, *, request: Request | None = None, **kw) -> AuditEvent
    # tenant_id = scope.tenant_id, actor = scope.user, actor_role = scope.actor_role
def org_view_clause(tenant_id: int) -> ColumnElement[bool]
    # tenant_id == T, OR (tenant_id IS NULL AND action LIKE 'auth.%' AND (actor_id or subject belongs to an account
    # with any membership in T)). Operators are never members, so their account events never show.
AuditEvent.actor_role: Mapped[str | None]   # String(20): owner | admin | manager | staff | super_admin | NULL
AuditEventOut.actor_role: str | None
```

**Rules:**
- Account events pass `tenant_id=None`: sign-in in `auth.py` and `sign_in.py`, logout, lockout, `account.py`, `account_service.py` and `password_reset.py`.
- Every other call site passes the value `_UNSET` gave it today. Tasks 4b, 4c and 6b switch their routers to `record_in` as each route gets a scope.
- **`GET /api/audit-events`:**
  - A scope with an organisation filters with `org_view_clause(scope.tenant_id)`.
  - The platform scope sees every line.
  - Its own `tenant_id` parameter is now the scope's. Dates use `scope.zone`.
  - An operator naming an organisation sees what its Owners see.
  - "Operators' events are never included" means operators' own account lines. An operator's actions on the organisation (`tenant_id == T`) stay visible, as today.

- [ ] **Step 1: Write the failing tests** (in `tests/test_audit.py`)

```python
def test_record_needs_an_explicit_organisation(db):
    with pytest.raises(TypeError): audit_service.record(db, "user.updated")
def test_record_in_takes_organisation_actor_and_role_from_the_scope(db, manager, tenant):
    e = record_in(db, resolve_scope(db, manager, tenant.id), "knowledge.note_added")
    assert (e.tenant_id, e.actor_id, e.actor_role) == (tenant.id, manager.id, "manager")
def test_an_operator_scope_records_super_admin(db, super_admin, tenant):
    assert record_in(db, resolve_scope(db, super_admin, tenant.id), "tenant.updated").actor_role == "super_admin"
def test_sign_ins_carry_no_organisation(client, db, admin):   # replaces ..._with_actor_tenant_and_address
    login(client, admin.email)
    assert last_audit(db, "auth.login").tenant_id is None
def test_an_organisations_log_shows_its_current_members_sign_ins(admin_client, client, staff):
    login(client, staff.email)
    assert ("auth.login", staff.email) in actions_and_subjects(admin_client.get("/api/audit-events").json())
def test_it_never_shows_operators_or_other_organisations_people(admin_client, client, super_admin, outsider):
    login(client, super_admin.email); login(client, outsider.email)
    assert not {super_admin.email, outsider.email} & subjects(admin_client.get("/api/audit-events").json())
def test_a_former_members_sign_ins_drop_out(admin_client, client, db, staff):
    login(client, staff.email); db.delete(membership(db, staff)); db.commit()
    assert staff.email not in subjects(admin_client.get("/api/audit-events").json())
def test_actor_role_is_returned(super_admin_client, db, manager, tenant):
    record_in(db, resolve_scope(db, manager, tenant.id), "knowledge.note_added"); db.commit()
    assert super_admin_client.get(f"/api/audit-events?tenant_id={tenant.id}").json()["items"][0]["actor_role"] == "manager"
def test_migrations_add_actor_role_to_an_old_database(tmp_path):
    # an audit_events table without the column, one line in it; run_migrations twice
    assert conn.execute(text("SELECT actor_role FROM audit_events")).one() == (None,)
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_audit.py`
Expected: FAIL.

- [ ] **Step 3: Implement**, fixing every call site. Run `grep -rn "audit_service.record(" backend` and check each has `tenant_id=`.
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Changed): "Audit log: each line shows the role the person had at the time, and an organisation's log also shows its current members' sign-ins."
- [ ] **Step 6: Commit:** `feat: audit lines carry their organisation and the actor's role`.

### Task 4b: Calls and the dashboard follow the scope, the switches and departments (Felix, R2)

**Files:**
- Modify:
  - `backend/services/call_service.py:15-115`, `backend/routers/call_logs.py`, `backend/schemas/call_log.py:110-117`;
  - `backend/routers/dashboard.py`, `backend/services/board.py:21-89`, `backend/services/dashboard_stats.py:168`;
  - `backend/services/call_tally.py:47` (`breakdown_keys`, made public), `backend/services/live_calls.py`.
- Create: `tests/test_department_scope.py`, `tests/test_sse_scope.py`
- Test: `tests/test_permission_matrix.py`, `tests/test_call_logs_router.py`, `tests/test_dashboard_api.py`, `tests/test_no_legacy_guards.py` (`BASELINE = 42`)

**Interfaces:**
- Consumes:
  - `org_scope`, `OrgScope` (`tenant`, `tenant_id`, `departments`, `zone`, `can`, `is_operator`) and `resolve_scope` (Task 3a);
  - `record_in` (Task 4a);
  - fixtures (Task 3b): `staff`, `staff_limited`, `staff_client`, `staff_limited_client`, `manager_client`; existing `tenant`, `super_admin_client`, `client`, `app`, `db`. Limited clients the tests need beyond these (`billing_client`, `support_client`, `sales_client`, `empty_client`, `limited_manager_client`, `no_transcripts_client`) are built in `tests/test_department_scope.py` with `make_member` and `authenticate`.
- Produces:

```python
# backend/services/call_service.py
@dataclass
class CallLogFilters: q; caller_id; caller_name; caller_company; reference_number; disposition; date_from; date_to
    # tenant_id removed: the scope owns that parameter
def department_clause(tenant: Tenant, departments: frozenset[str]) -> ColumnElement[bool]
    # EXISTS (json_each(call_logs.transfer_attempts) WHERE json_extract(value, '$.department') IN names)
    #   OR transferred_to_extension IN (tenant.department_extensions[n] for n in names if present)
def scoped_query(scope: OrgScope, filters: CallLogFilters) -> Select   # organisation, departments, filters; dates in scope.zone
def list_call_logs(db: Session, scope: OrgScope, filters: CallLogFilters, page: int, page_size: int) -> tuple[list[CallLog], int]
def get_call_log(db: Session, scope: OrgScope, call_id: int) -> CallLog     # 404 "Call log not found" outside the scope
def compute_metrics(db: Session, scope: OrgScope, active_calls: int) -> dict
# backend/schemas/call_log.py
CallLogDetail.transcripts_hidden: bool = False   # True: transcripts == [] because the scope lacks calls.transcripts
# backend/services/call_tally.py
def breakdown_keys(tenant: Tenant, intent: str | None, extension: str | None) -> list[tuple[str, str]]
# backend/services/dashboard_stats.py
def build_stats(db, tenants, period, viewer_zone, *, departments: frozenset[str] | None = None) -> Stats
    # departments set: rows from CallLog through _call_rows() and _call_crumbs() (test-free calls, local_slot,
    # is_after_hours, breakdown_keys), shaped like the tally query's rows, so the rest is unchanged
# backend/services/board.py
def build_board(db: Session, scope: OrgScope) -> Board   # BoardRow.failed_emails_24h: int | None (None: hidden)
# backend/services/live_calls.py
LiveCallRegistry.subscribe(tenant_id: int | None, departments: frozenset[str] | None = None) -> Subscription
LiveCallRegistry.active(tenant_id: int | None, departments: frozenset[str] | None = None) -> list[dict]
Subscription.departments: frozenset[str] | None; Subscription.seen: set[str]
# backend/routers/dashboard.py
StreamKey = tuple[int | None, frozenset[str] | None, bool]   # (tenant_id, departments, has dashboard.view)
async def sse_events(reg, tenant_id, is_disconnected, keepalive_seconds=15.0, still_authorized=None, *,
                     departments: frozenset[str] | None = None) -> AsyncIterator[str]
def scope_checker(app, token: str | None, requested_tenant_id: int | None, key: StreamKey) -> Callable[[], Awaitable[bool]]
    # replaces session_checker: authenticate_token + resolve_scope again; False when either fails or the key differs
```

**Routes:**

| Route | Guard |
|---|---|
| `/api/metrics`, `/api/board`, `/api/dashboard`, `/api/dashboard/status`, `/api/live-calls` | `org_scope(Cap.DASHBOARD_VIEW, allow_platform=True)` |
| `/api/events/calls` | `_stream_scope`: `resolve_scope` plus `dashboard.view`, on a function-scoped DB session. It keeps only the `StreamKey`. |
| `/api/call-logs`, `/messages`, `/{call_id}` | `org_scope(Cap.CALLS_VIEW, allow_platform=True)` |
| `/api/call-logs/export` | `org_scope(Cap.CALLS_EXPORT, allow_platform=True)` |
| `POST`/`DELETE /api/call-logs/{call_id}/returned` | `org_scope(Cap.CALLS_MARK_RETURNED)`, with no platform scope. An operator names the call's organisation. |

**Rules:**
- **A call's departments** are every `transfer_attempts[].department` plus the department of `transferred_to_extension`. A call with none shows only to people who see every department.
- **`sse_events`** re-checks whenever `monotonic() - last_check >= keepalive_seconds`, after an event as well as on the keepalive (today: only on the keepalive, `dashboard.py:137-145`). `call_events` keeps calling the module-level `sse_events`.
- **`_publish`**, for a subscriber with departments:
  - it forwards `call_update` only when `call.get("department")` is one of them, and adds the call to `seen`;
  - a seen call whose department moves away gets `call_ended` and leaves `seen`;
  - `call_ended` goes only to subscribers that saw the call.
- **Department-limited people:**
  - `server_status_visible` is False for them, and `/api/dashboard/status` answers them with today's 403.
  - `/api/dashboard` builds their stats with `departments=scope.departments`.
  - Their board row counts their calls, with `failed_emails_24h=None`.
- **Audit lines** in `call_logs.py` use `record_in`.
- **Matrix changes:**
  - returned: manager, staff ALLOW; staff_limited HIDDEN (billing call);
  - export: manager ALLOW, staff and staff_limited DENY;
  - `GET /api/call-logs/{call_id}`: staff_limited HIDDEN;
  - `/api/dashboard/status`: staff_limited DENY;
  - `/api/events/calls`: outsider HIDDEN.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_department_scope.py: `tenant` (billing 1001, support 1002), calls started today:
# billing (attempt billing), support (extension 1002, no attempts: an older call), tried_both (billing then support),
# voicemail (no department)
def ids(resp): return {c["id"] for c in resp.json()["items"]}
def test_the_list_shows_only_their_departments_calls(staff_limited_client, calls):
    assert ids(staff_limited_client.get("/api/call-logs")) == {calls.support, calls.tried_both}
def test_other_departments_calls_are_404(staff_limited_client, calls):
    assert staff_limited_client.get(f"/api/call-logs/{calls.billing}").status_code == 404
    assert staff_limited_client.post(f"/api/call-logs/{calls.billing}/returned", headers=H).status_code == 404
def test_calls_with_no_department_are_hidden_from_limited_people(staff_limited_client, calls):
    assert staff_limited_client.get("/api/call-logs/messages").json()["total"] == 0
    assert staff_limited_client.get(f"/api/call-logs/{calls.voicemail}").status_code == 404
def test_export_follows_the_department_limit(db, client, tenant, calls):
    # a Manager limited to ["support"] with export on
    assert len(csv_rows(limited_manager_client.get("/api/call-logs/export"))) == 2
def test_metrics_and_dashboard_count_only_their_calls(staff_limited_client, calls):
    assert staff_limited_client.get("/api/metrics").json()["calls_today"] == 2
    assert staff_limited_client.get("/api/dashboard").json()["stats"]["totals"]["calls"] == 2
def test_a_call_offered_to_two_departments_counts_once_for_each(db, client, tenant, calls):
    assert calls.tried_both in ids(billing_client.get("/api/call-logs")) & ids(support_client.get("/api/call-logs"))
    assert billing_client.get("/api/metrics").json()["calls_today"] == 2   # billing + tried_both
def test_board_row_hides_failed_emails_from_limited_people(staff_limited_client, calls):
    row = staff_limited_client.get("/api/board").json()["organisations"][0]
    assert (row["failed_emails_24h"], row["calls_today"]) == (None, 2)
def test_server_status_is_hidden_from_limited_people(staff_limited_client, db, tenant):
    tenant.show_server_status = True; db.commit()
    assert staff_limited_client.get("/api/dashboard").json()["server_status_visible"] is False
    assert staff_limited_client.get("/api/dashboard/status").status_code == 403
def test_live_calls_show_only_their_departments(staff_limited_client, tenant):
    registry.upsert("u-1", tenant.id, department="support"); registry.upsert("u-2", tenant.id, department="billing")
    assert [c["call_uuid"] for c in staff_limited_client.get("/api/live-calls").json()] == ["u-1"]
def test_limited_stats_match_the_tally_when_every_call_has_a_department(db, tenant):
    # every call has a department and was counted with call_tally.record
    assert build_stats(db, [tenant], p, utc, departments=frozenset({"billing", "support"})) == build_stats(db, [tenant], p, utc)
def test_a_stale_department_name_shows_only_calls_under_that_name(db, client, tenant):   # Review Focus 4
    # Staff limited to ["sales"], which the organisation no longer has; one older call attempted "sales"
    assert ids(sales_client.get("/api/call-logs")) == {sales_call.id}
def test_an_empty_department_list_sees_nothing(db, client, tenant, calls):   # Review Focus 4: never "all"
    assert ids(empty_client.get("/api/call-logs")) == set() and empty_client.get("/api/metrics").json()["calls_today"] == 0
def test_department_clause_matches_attempts_and_extensions(db, tenant, calls):
    q = select(CallLog.id).where(department_clause(tenant, frozenset({"support"})))
    assert set(db.scalars(q)) == {calls.support, calls.tried_both}
def test_transcripts_hidden_without_the_switch(db, client, tenant, calls):
    body = no_transcripts_client.get(f"/api/call-logs/{calls.support}").json()
    assert (body["transcripts"], body["transcripts_hidden"], body["ai_summary"]) == ([], True, "Asked about an invoice.")
def test_staff_can_mark_messages_returned(staff_client, db, calls):
    assert staff_client.post(f"/api/call-logs/{calls.voicemail}/returned", headers=H).status_code == 204
    assert last_audit(db, "call_logs.message_returned").actor_role == "staff"
def test_managers_export_and_staff_cannot(manager_client, staff_client):
    assert (manager_client.get("/api/call-logs/export").status_code, staff_client.get("/api/call-logs/export").status_code) == (200, 403)
def test_an_operator_names_the_calls_organisation_to_mark_it_returned(super_admin_client, tenant, calls):
    assert super_admin_client.post(f"/api/call-logs/{calls.voicemail}/returned", headers=H).status_code == 422
    assert super_admin_client.post(f"/api/call-logs/{calls.voicemail}/returned?tenant_id={tenant.id}", headers=H).status_code == 204
async def test_a_limited_subscriber_gets_only_its_departments_updates():
    sub = reg.subscribe(1, frozenset({"support"}))
    reg.upsert("u-1", 1, department="support"); reg.upsert("u-2", 1, department="billing"); await asyncio.sleep(0)
    assert [e["call"]["call_uuid"] for e in drained(sub)] == ["u-1"]
async def test_a_call_moving_to_another_department_ends_for_a_limited_subscriber():
    # "u-1" in support, then moved to billing
    assert [e["type"] for e in drained(sub)] == ["call_update", "call_ended"]
async def test_call_ended_goes_only_to_subscribers_that_saw_the_call():
    billing = reg.subscribe(1, frozenset({"billing"}))
    reg.upsert("u-1", 1, department="support"); reg.end("u-1"); await asyncio.sleep(0)
    assert drained(billing) == []

# tests/test_sse_scope.py
async def test_a_busy_stream_is_rechecked():
    # an update every 0.01 s, keepalive 0.05 s: still_authorized is called within 0.2 s although no keepalive fires
    assert checks >= 1
async def test_revoking_access_ends_the_stream(app, db, staff):
    check = scope_checker(app, token_for(staff), None, (staff_tenant_id, None, True))
    assert await check() is True
    membership(db, staff).is_active = False; db.commit()
    assert await check() is False
async def test_a_changed_department_list_ends_the_stream(app, db, staff_limited):
    check = scope_checker(app, token_for(staff_limited), None, (tid, frozenset({"support"}), True))
    membership(db, staff_limited).departments = ["billing"]; db.commit()
    assert await check() is False
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_department_scope.py tests/test_sse_scope.py`
Expected: FAIL.

- [ ] **Step 3: Implement.** Write `department_clause` first, and let `test_department_clause_matches_attempts_and_extensions` settle whether the correlated `json_each` needs `lateral()`. Update the existing call-log and dashboard tests that pass `tenant_id` into `CallLogFilters`.
- [ ] **Step 4: Run the full suite and lint.**

Run: the backend commands in Global Constraints → Test commands.
Expected: no failures; `All checks passed!`

- [ ] **Step 5: CHANGELOG** (Changed): "Staff can now mark messages returned, and undo it. Viewers, who became Staff, could only read the list. This is the one permission that widens in this release."
- [ ] **Step 6: Commit:** `feat: calls and the dashboard follow each person's scope, switches and departments`.

### Task 4c: Settings, knowledge, usage, setup, voices and the platform onto the scope (Felix, R2)

**Files:**
- Modify:
  - `backend/routers/tenants.py` (remove `get_tenant_in_scope`, lines 64-69), `backend/routers/test_calls.py`, `backend/services/test_calls.py:147-182`;
  - `backend/routers/knowledge.py:73-94` (remove `Scope` and `get_scope`), `backend/routers/usage.py`, `backend/routers/voices.py`;
  - `backend/routers/system.py`, `backend/routers/alerts.py`.
- Create: `tests/test_tenant_field_caps.py`
- Test: `tests/test_permission_matrix.py`, `tests/test_knowledge_api.py`, `tests/test_test_calls.py`, `tests/test_voices.py`, `tests/test_no_legacy_guards.py` (`BASELINE = 7`: only `routers/users.py` is left)

**Interfaces:**
- Consumes: `org_scope`, `platform_operator`, `OrgScope` and `TENANT_FIELD_CAPS` (Task 3a); `record_in` and `record` (Task 4a). Fixtures (Task 3b): `owner_client`, `manager_client`, `staff_client`; existing `tenant`, `super_admin_client`, `db`, `client`.
- Produces:

```python
# backend/routers/tenants.py
OPERATOR_ONLY_FIELDS = "Only a super-admin can change name, subdomain, status, server status or phone wiring"
def changed_fields(tenant: Tenant, changes: dict) -> set[str]
    # fields whose normalised value differs from the stored one: "" and None are equal for nullable text,
    # text is compared trimmed, opening_hours and department_options compare as normalised dicts, and
    # ami_password counts whenever it's present and non-empty
# backend/services/test_calls.py
def start(db: Session, scope: OrgScope, target: str, *, request: Request | None = None) -> TestCall
    # the local-number rule now reads scope.is_operator
```

**Routes:**

| Route | Guard |
|---|---|
| `GET /api/tenants/{tenant_id}`, `GET …/ai-notice` | `org_scope(Cap.SETTINGS_VIEW)` |
| `PUT /api/tenants/{tenant_id}` | `org_scope(Cap.SETTINGS_VIEW)`, then each changed field |
| `POST …/ai-notice/preview` | `org_scope(Cap.SETTINGS_AI_NOTICE)` (the per-person rate limit reads `request.state.user_id`) |
| `POST …/test-pbx`, `POST …/test-smtp` | `org_scope(Cap.SETTINGS_RECEPTION)` |
| `GET /api/voices/{voice_name}/preview` | `org_scope(Cap.SETTINGS_RECEPTION, allow_platform=True)`: the dashboard's `new Audio(url)` names no organisation for operators |
| `GET …/setup`, the three `…/test-calls` routes | `org_scope(Cap.SETUP_RUN)` |
| `/api/knowledge` reads, `POST /api/knowledge/ask` | `org_scope(Cap.KNOWLEDGE_VIEW)` |
| `/api/knowledge` writes | `org_scope(Cap.KNOWLEDGE_EDIT)` |
| `GET /api/usage` | `org_scope(Cap.USAGE_VIEW)` (operators naming none get 422 `CHOOSE_ORGANISATION`, as today) |
| `GET /api/voices` | `get_current_user` |
| `GET`/`POST /api/tenants`, `DELETE /api/tenants/{tenant_id}`, `…/clear-history`, `…/remove`, `/api/system/*` (in `system.py`, `alerts.py` and `usage.py`) | `platform_operator` (an unknown id answers 404 `ORG_NOT_FOUND`) |

**`PUT /api/tenants/{tenant_id}`** checks only `changed_fields`:
- a field mapped to None → 403 `OPERATOR_ONLY_FIELDS` unless an operator;
- a field missing from the map → 403 "Insufficient permissions" (fail closed);
- otherwise `scope.require(cap)`.

**Audit:** organisation routes use `record_in`. Platform routes use `record(…, actor_role="super_admin")`.

**Matrix changes:**
- Manager ALLOW on the settings view and PUT rows and on every knowledge row. Manager DENY on the AI-notice preview, test-pbx, test-smtp, voice preview, setup, test calls and usage.
- Staff and staff_limited DENY on all of these.
- `GET /api/voices`: everyone, the outsider included, ALLOW.

- [ ] **Step 1: Write the failing tests** (in `tests/test_tenant_field_caps.py` unless named)

```python
def url(tenant): return f"/api/tenants/{tenant.id}"
def test_a_manager_reads_settings_and_saves_departments(manager_client, tenant):
    assert manager_client.get(url(tenant)).status_code == 200
    depts = {"billing": "1001", "support": "1002", "sales": "1003"}
    assert manager_client.put(url(tenant), json={"department_extensions": depts}, headers=H).status_code == 200
def test_a_manager_cannot_change_reception_fields_or_the_notice(manager_client, tenant):
    for body in ({"pbx_host": "10.0.0.9"}, {"ai_notice_template": "Hello from {organisation}."}):
        assert manager_client.put(url(tenant), json=body, headers=H).json()["detail"] == "Insufficient permissions"
def test_only_operators_change_operator_fields(owner_client, tenant):
    resp = owner_client.put(url(tenant), json={"name": "Harbourline Logistics"}, headers=H)
    assert (resp.status_code, resp.json()["detail"]) == (403, OPERATOR_ONLY_FIELDS)
def test_unchanged_values_need_no_capability(manager_client, tenant):
    assert manager_client.put(url(tenant), json={"pbx_host": tenant.pbx_host}, headers=H).status_code == 200
def test_a_field_missing_from_the_map_is_refused(owner_client, tenant, monkeypatch):
    monkeypatch.delitem(TENANT_FIELD_CAPS, "ring_seconds")
    assert owner_client.put(url(tenant), json={"ring_seconds": 40}, headers=H).status_code == 403
def test_a_department_limited_manager_edits_neither_departments_nor_hours(db, client, tenant):
    # a Manager limited to ["support"]
    assert put(limited, {"department_extensions": {"billing": "1001"}}).status_code == 403
    assert put(limited, {"opening_hours": {"mon": [["09:00", "17:00"]]}}).status_code == 403
def test_staff_cannot_read_settings(staff_client, tenant): assert staff_client.get(url(tenant)).status_code == 403
def test_manager_saves_the_whole_form_with_only_a_department_changed(manager_client, owner_client, db, tenant):  # Review Focus 1
    tenant.opening_hours = {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]]}; db.commit()
    body = {k: v for k, v in owner_client.get(url(tenant)).json().items() if k in FORM_FIELDS}
    # FORM_FIELDS = TenantUpdate fields - SUPER_ADMIN_TENANT_FIELDS - {"ami_password", "ai_notice_template"}
    body |= {"receptionist_name": "", "notification_email": "", "opening_hours": {"tue": [["09:00", "18:00"]],
             "mon": [["09:00", "18:00"]]}, "department_extensions": {"billing": "1001", "support": "1002", "sales": "1003"}}
    assert manager_client.put(url(tenant), json=body, headers=H).status_code == 200
# tests/test_knowledge_api.py
def test_managers_read_and_edit_knowledge_and_staff_cannot(manager_client, staff_client):
    assert manager_client.get("/api/knowledge").status_code == 200 and staff_client.get("/api/knowledge").status_code == 403
# tests/test_voices.py
def test_an_operator_hears_voice_samples_without_naming_an_organisation(super_admin_client, stub_preview):
    assert super_admin_client.get("/api/voices/Aoede/preview").status_code == 200
def test_a_manager_cannot_hear_voice_samples(manager_client, stub_preview):
    assert manager_client.get("/api/voices/Aoede/preview").status_code == 403
def test_platform_routes_refuse_members(owner_client):
    assert owner_client.get("/api/system/status").status_code == 403
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_tenant_field_caps.py tests/test_permission_matrix.py`
Expected: FAIL.

- [ ] **Step 3: Implement.** The knowledge helpers that took `scope: Scope` now take `(db, scope: OrgScope)`.
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5:** No CHANGELOG line: nothing changes for anyone who exists today.
- [ ] **Step 6: Commit:** `feat: settings, knowledge, usage and setup follow capabilities`.

### Task 5a: `/auth/me` lists organisations and the active one's capabilities (Felix, R2)

**Files:**
- Modify:
  - `backend/schemas/auth.py:45-53`, `backend/routers/auth.py:226-242`, `backend/routers/account.py` (every `me_response` caller);
  - `backend/services/local_time.py:15-30` (remove `zone_name` and `user_zone`; nothing else reads them after this task).
- Test: `tests/test_auth_router.py`, `tests/test_account_profile.py`

**Interfaces:**
- Consumes: `me_scope`, `usable_memberships`, `OrgScope`, `Cap`, `effective_caps` and `DEFAULT_ACCESS` (Task 3a). Fixtures: `two_org_client`, `bluebay` (Task 3a); `staff_client`, `staff_limited_client` (Task 3b); existing `tenant`, `super_admin_client`, `client`, `db`.
- Produces:

```python
class MembershipSummary(BaseModel): tenant_id: int; tenant_name: str; role: MemberRole; time_zone: str
class ActiveOrganisation(BaseModel):
    tenant_id: int; tenant_name: str; role: MemberRole | None   # None: an operator who named an organisation
    time_zone: str; capabilities: list[str]                      # sorted Cap values
    departments: list[str] | None                                # sorted; None: every department
class MeResponse(BaseModel):
    id: int; email: str; full_name: str; phone: str | None
    is_super_admin: bool
    memberships: list[MembershipSummary]    # usable only, by name; [] for operators
    active: ActiveOrganisation | None       # the requested organisation if usable, else the first; None for operators naming none
    time_zone: str                          # the active organisation's; "UTC" otherwise
    role: str; tenant_id: int | None; tenant_name: str | None   # DEPRECATED until Task 8b: "super_admin" or
                                                                # LEGACY_ROLE[active.role]; active's id and name
def me_response(db: Session, user: User, scope: OrgScope | None) -> MeResponse
@router.get("/auth/me") def me(tenant_id: int | None = None, user=Depends(get_current_user), db=Depends(get_db)) -> MeResponse
```

`account.py`'s routes answer `me_response(db, user, me_scope(db, user, tenant_id))`, reading `tenant_id` from their query.

- [ ] **Step 1: Write the failing tests**

```python
def test_me_for_an_operator(super_admin_client):
    body = super_admin_client.get("/auth/me").json()
    assert (body["is_super_admin"], body["memberships"], body["active"], body["time_zone"], body["role"]) == (
        True, [], None, "UTC", "super_admin")
def test_me_for_a_member_of_one_organisation(staff_client, tenant):
    body = staff_client.get("/auth/me").json()
    assert body["memberships"] == [{"tenant_id": tenant.id, "tenant_name": "Test Corp", "role": "staff", "time_zone": "UTC"}]
    staff_caps = effective_caps(MemberRole.staff, DEFAULT_ACCESS[MemberRole.staff])   # export off
    assert body["active"]["capabilities"] == sorted(c.value for c in staff_caps) and body["active"]["departments"] is None
    assert (body["role"], body["tenant_id"], body["tenant_name"]) == ("viewer", tenant.id, "Test Corp")
def test_me_names_the_requested_organisation(two_org_client, bluebay):   # Owner of Harbourline, Staff of Bluebay ("Europe/London")
    body = two_org_client.get(f"/auth/me?tenant_id={bluebay.id}").json()
    assert (body["active"]["tenant_id"], body["active"]["role"], body["time_zone"]) == (bluebay.id, "staff", "Europe/London")
    assert [m["tenant_name"] for m in body["memberships"]] == ["Bluebay Clinic", "Harbourline Logistics"]
def test_me_falls_back_to_the_first_usable_organisation(two_org_client, tenant):   # `tenant`: one she isn't in
    resp = two_org_client.get(f"/auth/me?tenant_id={tenant.id}")
    assert resp.status_code == 200 and resp.json()["active"]["tenant_name"] == "Bluebay Clinic"
def test_me_lists_only_usable_memberships(db, client, tenant):
    # ana: staff of `tenant`; pending in one more, switched off in another, member of a switched-off one
    assert [m["tenant_id"] for m in authenticate(client, ana).get("/auth/me").json()["memberships"]] == [tenant.id]
def test_an_operator_naming_an_organisation_gets_every_capability(super_admin_client, tenant):
    active = super_admin_client.get(f"/auth/me?tenant_id={tenant.id}").json()["active"]
    assert (active["role"], len(active["capabilities"])) == (None, 17)
def test_a_department_limited_member_sees_their_departments(staff_limited_client):
    assert staff_limited_client.get("/auth/me").json()["active"]["departments"] == ["support"]
def test_profile_update_answers_the_same_shape(staff_client):
    assert {"memberships", "active", "is_super_admin"} <= set(staff_client.put("/auth/profile", json={...}, headers=H).json())
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_auth_router.py tests/test_account_profile.py`
Expected: FAIL.

- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Changed): "API: `/auth/me` adds `is_super_admin`, `memberships` and `active` (the organisation in use, with its capabilities and departments). It takes `?tenant_id=`. `role`, `tenant_id` and `tenant_name` are deprecated and will be removed."
- [ ] **Step 6: Commit:** `feat: /auth/me lists organisations and the active one's capabilities`.

### Task 5b: The dashboard names its organisation on every request (Ava, R2)

**Files:**
- Create:
  - `frontend/src/auth/active-org.ts`, `frontend/src/lib/capabilities.ts` (each with a `.test.ts`);
  - `frontend/src/lib/role-caps.json`: the role → capability table the test helpers use, equal to `backend.permissions.ROLE_CAPS`;
  - `tests/test_frontend_role_caps.py`: the backend test that keeps that JSON equal to `ROLE_CAPS`.
- Modify:
  - `frontend/tsconfig.app.json` (`"resolveJsonModule": true`);
  - `frontend/src/types/api.ts:4-21` (`Me`), `frontend/src/auth/auth.tsx`, `frontend/src/lib/api.ts:60-97`, `frontend/src/lib/session.ts`;
  - `frontend/src/auth/guards.tsx` (add `RequireCap`), `frontend/src/features/dashboard/use-live-calls.ts:59-90`;
  - `frontend/src/features/call-logs/api.ts:27-32`, `frontend/src/features/call-logs/CallDetailSheet.tsx:316`, `frontend/src/features/dashboard/MessagesToReturn.tsx:53`;
  - `frontend/src/features/settings/voices.ts:59`, `frontend/src/test/render.tsx:13-25`.
- Test: `frontend/src/lib/api.test.ts`, `frontend/src/auth/guards.test.tsx`, `frontend/src/features/dashboard/use-live-calls.test.ts`, `frontend/src/auth/auth.test.tsx` (new), `tests/test_frontend_role_caps.py`

**Interfaces:**
- Consumes:
  - the `/auth/me` shape from Task 5a;
  - the API answers 403 for a missing capability and 404 `"Organisation not found"` for an organisation out of scope;
  - `backend.permissions.ROLE_CAPS` (Task 3a), for the JSON and its test.
- Produces:

```ts
// src/types/api.ts
export type MemberRole = "owner" | "admin" | "manager" | "staff";
export interface MembershipSummary { tenant_id: number; tenant_name: string; role: MemberRole; time_zone: string }
export interface ActiveOrganisation extends Omit<MembershipSummary, "role"> {
  role: MemberRole | null; capabilities: Capability[]; departments: string[] | null }
export interface Me {
  id: number; email: string; full_name: string; phone: string | null; is_super_admin: boolean;
  memberships: MembershipSummary[]; active: ActiveOrganisation | null; time_zone: string;
  /** @deprecated until Task 8a */ role: Role; /** @deprecated */ tenant_id: number | null; /** @deprecated */ tenant_name: string | null }
// src/lib/capabilities.ts
export type Capability = "dashboard.view" | "calls.view" | "calls.transcripts" | "calls.export" | "calls.mark_returned"
  | "settings.view" | "settings.reception" | "settings.departments" | "settings.hours" | "settings.ai_notice"
  | "knowledge.view" | "knowledge.edit" | "members.view" | "members.manage" | "usage.view" | "setup.run" | "audit.view";
export function can(me: Me, cap: Capability): boolean;                 // operators: always true
export function canAny(me: Me, caps: readonly Capability[]): boolean;
export function useCan(): (cap: Capability | readonly Capability[]) => boolean;   // a list passes on any one
// src/auth/active-org.ts
export const ACTIVE_ORG_KEY = "keevah:active-org";
export function getActiveOrgId(): number | null;   // sessionStorage (this tab), seeded from localStorage (last used)
export function setActiveOrgId(id: number | null): void;   // writes both; null clears both (sign-out)
export function withActiveOrg(url: string): string;       // appends tenant_id when stored and the URL has none
// src/lib/session.ts
export function onScopeChanged(listener: () => void): () => void;
export function scopeChanged(): void;
// src/auth/guards.tsx
export function RequireCap({ cap, children }: { cap: Capability | readonly Capability[]; children?: ReactNode });
// src/features/call-logs/api.ts
export const markReturned = (id: number, returned: boolean, tenantId: number): Promise<void>;  // tenant_id = the call's
// src/test/render.tsx
// src/lib/role-caps.json: {"owner": [...17 values], "admin": [...], "manager": [...10], "staff": [...5]}, each list
// sorted; exactly backend.permissions.ROLE_CAPS. Imported only by src/test/render.tsx (never by app code, so no bundle cost).
export function makeMe(role?: MemberRole | "super_admin" | "viewer", overrides?: Partial<Me>): Me;
  // "viewer" means Staff until Task 8a. Members get one membership in tenant 7 under today's makeTenant name, so the
  // 91 existing makeMe( calls keep passing. Capabilities come from role-caps.json with the design's default switches
  // (Staff: no calls.export). New tests pass Harbourline Logistics / Bluebay Clinic memberships as overrides.
```

**Rules:**
- **`send()`** adds `tenant_id` when all of these hold:
  - an organisation is stored;
  - the path starts with `/api/` or `/auth/`;
  - neither `opts.query.tenant_id` nor the path's own query names one.
- **A 403, or a 404 with detail `"Organisation not found"`,** calls `scopeChanged()` and then throws as today.
- **`AuthProvider`:**
  - The `me` query uses `staleTime: 60_000` and `refetchOnWindowFocus: true`.
  - While rendering, not in an effect: for a member whose `active.tenant_id` differs from the store, call `setActiveOrgId(active.tenant_id)` (the store follows the server). Operators never write the store.
  - `onScopeChanged` invalidates `["me"]`.
  - `signOut` calls `setActiveOrgId(null)`.
- **Live calls:**
  - `use-live-calls` opens `new EventSource(withActiveOrg("/api/events/calls"))`.
  - It reconnects when `user.active?.tenant_id` changes.
  - It invalidates `["me"]` when a reconnect fails.
- **URLs:**
  - `exportUrl` and the voice preview URL go through `withActiveOrg`.
  - `markReturned` callers pass `call.tenant_id` or `message.tenant_id`.

- [ ] **Step 1: Write the failing tests**

```ts
// active-org.test.ts
it("keeps one organisation per tab, seeded from the last one used", () => {
  localStorage.setItem(ACTIVE_ORG_KEY, "9");
  expect(getActiveOrgId()).toBe(9);
  setActiveOrgId(7);
  sessionStorage.setItem(ACTIVE_ORG_KEY, "7"); localStorage.setItem(ACTIVE_ORG_KEY, "9");   // another tab chose 9
  expect(getActiveOrgId()).toBe(7);
});
it("adds tenant_id to a URL that has none", () => {
  setActiveOrgId(7);
  expect(withActiveOrg("/api/events/calls")).toBe("/api/events/calls?tenant_id=7");
  expect(withActiveOrg("/api/call-logs/export?q=x")).toBe("/api/call-logs/export?q=x&tenant_id=7");
  expect(withActiveOrg("/api/x?tenant_id=3")).toBe("/api/x?tenant_id=3");
});
it("forgets both at sign-out", () => { setActiveOrgId(7); setActiveOrgId(null); expect(getActiveOrgId()).toBeNull(); });
// api.test.ts
it("adds the active organisation to /api and /auth requests", async () => {
  setActiveOrgId(7); await api.get("/api/metrics"); await api.put("/auth/profile", {});
  expect(seen).toEqual(["7", "7"]);
});
it("leaves a request that names its organisation alone", async () => {
  setActiveOrgId(7); await api.get("/api/usage", { tenant_id: 3 }); expect(seen).toEqual(["3"]);
});
it("adds nothing when no organisation is stored", async () => { await api.get("/api/metrics"); expect(seen).toEqual([null]); });
it("signals a scope change on 403 and on 404 Organisation not found", async () => {
  // /api/a answers 403; /api/b answers 404 {"detail": "Organisation not found"}; /api/c answers 404 "Call log not found"
  await Promise.allSettled([api.get("/api/a"), api.get("/api/b"), api.get("/api/c")]);
  expect(signals).toBe(2);
});
// capabilities.test.ts
it("lets operators do everything", () => expect(can(makeMe("super_admin"), "audit.view")).toBe(true));
it("reads the active organisation's capabilities", () => {
  expect(can(makeMe("staff"), "calls.export")).toBe(false);
  expect(canAny(makeMe("manager"), ["members.view", "settings.view"])).toBe(true);
});
// guards.test.tsx
it("RequireCap shows the 403 page without any listed capability", async () => {
  renderRoutes(capRoutes, { path: "/audit", me: makeMe("manager") });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
});
it("RequireCap passes on any one of them", async () => {
  renderRoutes(capRoutes, { path: "/settings", me: makeMe("manager") });   // route cap ["members.view", "settings.view"]
  expect(await screen.findByText("Settings")).toBeInTheDocument();
});
// auth.test.tsx
it("refreshes me after a 403", async () => {
  // a page whose query answers 403; MSW counts GET /auth/me
  await waitFor(() => expect(meCalls).toBe(1));
});
it("follows the server when me names another organisation", async () => {
  setActiveOrgId(7);   // me arrives with active.tenant_id 9
  await waitFor(() => expect(getActiveOrgId()).toBe(9));
});
it("sends tenant_id on the very first page request after me arrives", async () => {   // Review Focus 2
  // store empty; me has two memberships, active 9; the page queries /api/metrics on mount
  await waitFor(() => expect(metricsTenant).toBe("9"));
});
// use-live-calls.test.ts
it("opens the stream for the active organisation and reconnects when it changes", () => {
  expect(urls).toEqual(["/api/events/calls?tenant_id=7", "/api/events/calls?tenant_id=9"]);
});
// call-logs api
it("marks a message returned in the call's own organisation", async () => {
  await markReturned(101, true, 12); expect(seenTenant).toBe("12");
});
// src/test/render.tsx's makeMe, against role-caps.json
it("gives Staff the role's capabilities with export switched off", () => {
  expect(makeMe("staff").active?.capabilities).toEqual(roleCaps.staff.filter((c) => c !== "calls.export"));
  expect(makeMe("owner").active?.capabilities).toHaveLength(17);
});
```

```python
# tests/test_frontend_role_caps.py (backend; keeps the dashboard's test table honest)
def test_frontend_role_caps_match_the_backend():
    data = json.loads(Path("frontend/src/lib/role-caps.json").read_text())
    assert data == {role.value: sorted(c.value for c in caps) for role, caps in ROLE_CAPS.items()}
```

- [ ] **Step 2: Run; they fail.**

Run: `cd frontend && npx vitest run src/auth src/lib src/features/dashboard/use-live-calls.test.ts`, then `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_frontend_role_caps.py`
Expected: FAIL (the JSON doesn't exist yet).

- [ ] **Step 3: Implement.** Existing tests calling `makeMe("admin")` or `makeMe("viewer")` keep working through the aliases.
- [ ] **Step 4: Run everything.**

Run: the frontend commands in Global Constraints → Test commands, plus the backend commands there (this task adds a backend test).
Expected: all tests pass; no type errors; no new lint warnings; the build's check passes (initial JS within 200 KB); pytest has no failures.

- [ ] **Step 5:** No CHANGELOG line (plumbing only).
- [ ] **Step 6: Commit:** `feat: the dashboard names its organisation on every request`.

### Task 5c: Menus, pages and buttons follow capabilities; the organisation switcher (Ava, R2)

**Files:**
- Create:
  - `frontend/src/components/layout/OrganisationSwitcher.tsx` (and `.test.tsx`);
  - `frontend/src/features/call-logs/copy.ts` (`TRANSCRIPT_HIDDEN`, `departmentsLine`);
  - `frontend/src/components/common/badges.test.tsx`.
- Modify:
  - `frontend/src/components/common/badges.tsx:42` (`RoleBadge` learns the member roles and "operator");
  - `frontend/src/components/layout/{nav.ts,AppSidebar.tsx,AppShell.tsx:56-99}`, `frontend/src/router.tsx`, `frontend/src/auth/guards.tsx` (`RequireRole`);
  - `frontend/src/features/settings/{SettingsLayout.tsx,settings-form.ts,SettingsForm.tsx,SettingsPage.tsx,ReceptionistSection.tsx}`;
  - `frontend/src/features/call-logs/{CallLogsPage.tsx:136,CallDetailSheet.tsx:331}`;
  - `frontend/src/features/dashboard/{DashboardPage.tsx:120,186,271,RecentCalls.tsx:55}`, `frontend/src/features/board/api.ts:23`;
  - `frontend/src/features/tenants/TenantsPage.tsx`, `frontend/src/types/api.ts` (`Tenant.needs_owner`, `CallLogDetail.transcripts_hidden`).
- Test: `nav.test.ts`, `settings-form.test.ts`, `SettingsPage.test.tsx`, `CallLogsPage.test.tsx`, `CallDetailSheet.test.tsx`, `TenantsPage.test.tsx`, `guards.test.tsx`, `badges.test.tsx`

**Interfaces:**
- Consumes (Task 5b): `can`, `canAny`, `useCan`, `RequireCap`, `setActiveOrgId`, `Me.active` and `Me.memberships`. From the backend: `TenantOut.needs_owner` (Task 2), `CallLogDetail.transcripts_hidden` and `BoardRow.failed_emails_24h: number | null` (Task 4b).
- Produces:

```ts
// nav.ts
export interface NavItem { to: string; label: string; icon: LucideIcon; cap?: Capability | readonly Capability[];
  superOnly?: boolean; membersOnly?: boolean; end?: boolean }          // `roles` is gone
export const SETTINGS_CAPS: readonly Capability[] = ["settings.view", "knowledge.view", "members.view", "usage.view", "setup.run"];
export function navItemVisible(item: NavItem, me: Me): boolean;
// settings-form.ts
export const SECTIONS: readonly { id: SectionId; label: string; cap: Capability }[];
  // departments: settings.departments; hours: settings.hours; every other: settings.reception
export function visibleSections(me: Me): typeof SECTIONS[number][];
export function buildPayload(values: SettingsValues, me: Me, saved: Tenant): TenantUpdate;
  // only the fields of sections `me` can edit; ai_notice_template only with settings.ai_notice; operator fields for operators
// OrganisationSwitcher.tsx
export function OrganisationSwitcher(): JSX.Element;   // replaces OrgName in AppShell
export function useSwitchOrganisation(): (tenantId: number) => Promise<void>;
  // setActiveOrgId; removeQueries for every key but ["me"]; refetch me; navigate("/")
// guards.tsx
export function RequireRole({ children }: { children?: ReactNode });   // operators only (is_super_admin); `roles` prop removed
// components/common/badges.tsx
export function RoleBadge({ role }: { role: Role | MemberRole | "operator" });
  // "Owner", "Admin", "Manager", "Staff", "Operator"; the legacy Role values keep their labels until Task 8a
// features/call-logs/copy.ts (CallLogsPage and CallDetailSheet import from here)
export const TRANSCRIPT_HIDDEN = "Transcripts are hidden for you. Ask an admin if you need them.";
export function departmentsLine(departments: string[]): string;
  // ["billing", "support"] -> "You see calls for Billing and Support only. Calls with no department aren't shown."
```

**Rules:**
- **Routes:**
  - `/call-logs` needs `calls.view`.
  - `/audit` needs `audit.view`.
  - `/settings` needs any of `SETTINGS_CAPS`.
  - Its children need their own capability: setup `setup.run`, reception `settings.view`, knowledge `knowledge.view`, users `members.view` (until Task 7a) and usage `usage.view`.
  - Platform pages stay on `RequireRole`.
- **The AI notice** is a field in "AI receptionist", not a section. It shows only with `settings.ai_notice`.
- **Buttons:**
  - Export shows with `calls.export`, and the returned buttons with `calls.mark_returned`.
  - The setup banner shows with `setup.run`.
  - `SettingsLayout` takes its organisation name from `me.active`.
- **The switcher** is a menu with role badges for people with more than one membership, and plain text otherwise. Operators keep today's in-context organisation name.
- **The Organisations list** shows a "Needs an owner" chip where `needs_owner` is true. Creating, editing or switching off an organisation also invalidates `["me"]` (design, "Keeping me fresh").
- **Two fields sit in a card whose capability differs from theirs:**
  - The fallback extension (`settings.departments`) moves from "AI receptionist" to the Departments card, so a Manager can edit it.
  - The time zone (`settings.reception`) stays in the Opening hours card, but without `settings.reception` it's read-only and left out of the payload.

- [ ] **Step 1: Write the failing tests**

```ts
// nav.test.ts
const labels = (me: Me) => NAV_GROUPS.flatMap((g) => g.items).filter((i) => navItemVisible(i, me)).map((i) => i.label);
it("shows each person what their capabilities allow", () => {
  expect(labels(makeMe("super_admin"))).toEqual(["Group dashboard", "Call logs", "Settings", "Audit log", "System health"]);
  expect(labels(makeMe("owner"))).toEqual(["Overview", "Call logs", "Settings", "Audit log"]);
  expect(labels(makeMe("manager"))).toEqual(["Overview", "Call logs", "Settings"]);
  expect(labels(makeMe("staff"))).toEqual(["Overview", "Call logs"]);
});
// OrganisationSwitcher.test.tsx: me = makeMe("owner", { memberships, active }) with Harbourline Logistics (7),
// plus Bluebay Clinic (11, Staff) in the second test
it("is plain text for someone in one organisation", async () => {
  expect(await screen.findByText("Harbourline Logistics")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Harbourline Logistics/ })).toBeNull();
});
it("switches organisation, clears cached pages and opens the overview", async () => {
  await user.click(screen.getByRole("button", { name: /Harbourline Logistics/ }));
  await user.click(screen.getByRole("menuitem", { name: /Bluebay Clinic/ }));
  expect(sessionStorage.getItem(ACTIVE_ORG_KEY)).toBe("11");
  expect(queryClient.getQueryCache().findAll({ queryKey: ["call-logs"] })).toHaveLength(0);
  await waitFor(() => expect(meTenant).toBe("11"));
  expect(router.state.location.pathname).toBe("/");
});
// settings-form.test.ts
it("gives a Manager only Departments and Opening hours", () =>
  expect(visibleSections(makeMe("manager")).map((s) => s.id)).toEqual(["departments", "hours"]));
it("sends only what the person can edit", () =>
  expect(Object.keys(buildPayload(values, makeMe("manager"), tenant)).sort()).toEqual(
    ["ai_fallback_extension", "department_extensions", "department_options", "opening_hours"]));
it("sends the notice only with settings.ai_notice", () => {
  const changed = { ...values, ai_notice_template: "Hello from {organisation}." };
  expect(buildPayload(changed, makeMe("owner"), tenant).ai_notice_template).toBe("Hello from {organisation}.");
  expect("ai_notice_template" in buildPayload(changed, makeMe("manager"), tenant)).toBe(false);
});
// SettingsPage.test.tsx
it("shows a Manager the Departments and Opening hours cards only", async () => {
  expect(await screen.findByRole("heading", { name: "Departments" })).toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "PBX connection" })).toBeNull();
  expect(screen.getByLabelText("Time zone")).toBeDisabled();
});
// call logs
it("hides Export without calls.export", async () => {
  renderCallLogs(makeMe("staff")); await screen.findByText("Alice Wong");
  expect(screen.queryByRole("link", { name: /Export/ })).toBeNull();
});
it("hides the returned buttons without calls.mark_returned", async () => {
  // a voicemail, me with mark_returned removed from active.capabilities
  expect(screen.queryByRole("button", { name: /returned/i })).toBeNull();
});
it("says the transcript is hidden", async () => expect(await screen.findByText(TRANSCRIPT_HIDDEN)).toBeInTheDocument());
it("names a department-limited person's departments", () =>
  expect(departmentsLine(["billing", "support"])).toBe("You see calls for Billing and Support only. Calls with no department aren't shown."));
// TenantsPage.test.tsx
it("flags an organisation that needs an owner", async () => expect(await screen.findByText("Needs an owner")).toBeInTheDocument());
// guards.test.tsx
it("RequireRole lets operators through only", async () => {
  renderRoutes(operatorRoutes, { path: "/settings/organisations", me: makeMe("owner") });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
});
// badges.test.tsx
it("labels member roles and operators", () => {
  render(<>{(["owner", "admin", "manager", "staff", "operator"] as const).map((r) => <RoleBadge key={r} role={r} />)}</>);
  for (const label of ["Owner", "Admin", "Manager", "Staff", "Operator"]) expect(screen.getByText(label)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run; they fail.**

Run: `cd frontend && npx vitest run src/components src/features/settings src/features/call-logs src/features/tenants src/auth`
Expected: FAIL.

- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run everything**: the frontend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Added and Changed):
  - "Organisation switcher in the header, for people in more than one organisation."
  - "Menus, pages and buttons follow what each person may do in the organisation they're using."
  - "The Organisations list marks organisations that need an owner."
- [ ] **Step 6: Commit:** `feat: the dashboard follows capabilities, with an organisation switcher`.

### Task 6a: Invites are pending memberships; existing accounts join (Felix, R3)

**Files:**
- Create: `backend/schemas/member.py` (`InvitePreviewOut` only; Task 6b adds the rest)
- Modify:
  - `backend/services/verification_codes.py:46-102,143-162`, `backend/services/memberships.py`;
  - `backend/routers/invites.py`, `backend/schemas/user.py:64-69` (`InviteAccept`), `backend/services/security_mail.py:41-47`;
  - `backend/routers/users.py` (legacy create and resend use the membership; email change and switch-off withdraw);
  - `backend/services/account_service.py:108-113`, `backend/routers/password_reset.py:83-86`;
  - `tests/conftest.py`: `invites_on` moves here from `tests/test_invites.py:41`, unchanged, so Task 6b's test modules can use it.
- Test:
  - `tests/test_invites.py`, `tests/test_password_reset.py`;
  - `tests/test_users_router.py`: `test_after_each_legacy_write_the_account_and_membership_agree` compares invite state only through the membership from here: `m.invite_status == response["invite_status"]`. `User.invite_*` is no longer written.

**Interfaces:**
- Consumes:
  - `Membership`, `owner_guard`, `mirror_legacy_user` (Task 2);
  - `pending_membership(db, user, target)` (Task 3b): `accept_invite` calls it to find the membership and keeps it;
  - `record` (Task 4a);
  - fixtures: `harbourline`, `bluebay` (Task 3a); `admin`, `admin_client` (existing); `mail_server`.
- Produces:

```python
# backend/services/verification_codes.py
def _make_room(db: Session, user: User, purpose: str, target: str | None = None) -> datetime   # per (person, purpose, target)
def issue_link(db: Session, user: User, purpose: str, ttl: timedelta, *, target: str | None = None) -> str
def verify_link(db: Session, token: str, purpose: str) -> tuple[User, VerificationCode]
    # every row for (user_id, purpose), each compared with compare_digest; the token format is unchanged
def discard_link(db: Session, user: User, purpose: str, target: str) -> None
# backend/routers/invites.py
def send(db: Session, background: BackgroundTasks, membership: Membership) -> None   # raises Cooldown
def deliver(db_engine: Engine, token: str) -> None   # names the organisation from row.target; a failure marks that membership
POST /auth/invite/preview  {token} -> InvitePreviewOut   # CODE_LIMIT; never spends; 400 LINK_DEAD
POST /auth/invite/accept   {token, password?} -> 204     # CODE_LIMIT
# backend/services/memberships.py
PASSWORD_NOT_NEEDED = "You already have a password. Leave this blank to join."
def accept_invite(db: Session, token: str, password: str | None, request: Request) -> Membership
def withdraw_invites(db: Session, user: User) -> None    # every pending link stops working; those memberships show "failed"
# backend/services/verification_codes.py: cancel_invite and withdraw_invite are deleted; their callers
# (routers/users.py, services/account_service.py) call memberships.withdraw_invites, and password_reset.py calls neither
# tests/conftest.py
@pytest.fixture
def invites_on(mail_server, monkeypatch) -> list[dict]   # moved from tests/test_invites.py, unchanged
# backend/schemas/user.py
class InviteAccept(BaseModel): token: str  # 1..200; password: Password | None = None
# backend/schemas/member.py
class InvitePreviewOut(BaseModel): organisation: str; email: str; needs_password: bool
# backend/services/security_mail.py
def send_invite(config, to: str, link: str, organisation: str, *, joining: bool = False) -> bool
    # joining: subject and opening "You've been added to {organisation}"
```

**Rules:**
- **Invite state now lives only on the membership.** `User.invite_sent_at` and `User.invite_failed` are no longer written. The legacy `UserOut.invite_status` reads the person's membership. `mirror_legacy_user` stops copying invite fields.
- **Two deletions and one keep:**
  - Delete `verification_codes.cancel_invite` and `verification_codes.withdraw_invite`: they write `User.invite_*`, which nothing reads after this task, and `memberships.withdraw_invites` replaces them. Their callers in `routers/users.py` and `services/account_service.py` call `withdraw_invites`; `routers/password_reset.py` calls neither.
  - Keep `memberships.pending_membership` (Task 3b). `accept_invite` calls it with `row.target` to find the membership, then adds the password rules below.
- **`accept_invite`** follows design § "Invites → How each case works → Accept", steps 1–5:
  - A dead link, a membership that isn't pending, or an account, membership or organisation that's off: 400 `LINK_DEAD`.
  - `needs_password` without a strong password: 422 on `password`.
  - An account that already has a password, sent a password: 422 `PASSWORD_NOT_NEEDED`, and the link stays live.
  - The link is spent first, in one statement. Then `accepted_at` is set, the invite fields are cleared, and `user.invite_accepted` is audited with the membership's `tenant_id`.
  - It never reads the request's session.
- **Password reset** clears `needs_password` and no longer cancels invites.

- [ ] **Step 1: Write the failing tests** (in `tests/test_invites.py` unless named)

```python
def test_two_organisations_links_work_side_by_side(db, client, invites_on, harbourline, bluebay):
    t_h, t_b = invite(ana, harbourline), invite(ana, bluebay)
    assert _accept(client, t_b).status_code == 204 and _accept(client, t_h, password=None).status_code == 204
def test_resending_replaces_only_that_organisations_link(db, client, invites_on, monkeypatch):
    old_h, t_b = invite(ana, harbourline), invite(ana, bluebay); _later(monkeypatch, timedelta(minutes=2))
    resend(ana, harbourline)
    assert _refused(_accept(client, old_h)) and _accept(client, t_b).status_code == 204
def test_the_one_minute_wait_is_per_person_and_organisation(db, invites_on):
    send(db, bg, m_harbourline); send(db, bg, m_bluebay)   # no Cooldown
    with pytest.raises(Cooldown): send(db, bg, m_harbourline)
def test_a_link_from_before_the_upgrade_still_accepts(db, client, invites_on):
    # a row with target NULL, then backfill() re-keys it
    assert _accept(client, old_token).status_code == 204
def test_preview_names_the_organisation_and_never_spends_the_link(client, invite_token):
    assert client.post("/auth/invite/preview", json={"token": invite_token}, headers=csrf_headers(client)).json() == {
        "organisation": "Test Corp", "email": "new@test.com", "needs_password": True}
    assert _accept(client, invite_token).status_code == 204
def test_preview_refuses_a_dead_link(client): assert preview(client, "1.nope").json()["detail"] == LINK_DEAD
def test_an_existing_account_joins_without_a_password(db, client, existing_invite):
    assert _accept(client, existing_invite.token, password=None).status_code == 204
    assert membership(db, existing_invite).accepted_at is not None and password_unchanged(db, existing_invite)
def test_an_existing_account_sending_a_password_is_refused(client, existing_invite):
    resp = _accept(client, existing_invite.token)
    assert resp.status_code == 422 and PASSWORD_NOT_NEEDED in resp.text
    assert _accept(client, existing_invite.token, password=None).status_code == 204
def test_a_new_account_needs_a_strong_password(client, invite_token):
    assert _accept(client, invite_token, password=None).status_code == 422
@pytest.mark.parametrize("off", ["account", "membership", "organisation"])
def test_accepting_refuses_anything_switched_off(off, db, client, invite_token):
    switch_off(db, off)
    assert _refused(_accept(client, invite_token))
def test_a_failed_send_marks_that_membership_and_audits_that_organisation(db, client, invites_on, monkeypatch):
    assert (m.invite_status, last_audit(db, "user.invite_failed").tenant_id) == ("failed", m.tenant_id)
def test_an_email_change_withdraws_every_pending_link(db, client, two_pending):
    change_email(two_pending.user, "ana.new@harbourline.test")
    assert [m.invite_status for m in two_pending.memberships] == ["failed", "failed"]
    assert all(_refused(_accept(client, t)) for t in two_pending.tokens)
def test_switching_an_account_off_withdraws_every_pending_link(db, two_pending):
    withdraw_invites(db, two_pending.user)   # what the operator's switch-off calls
    assert db.query(VerificationCode).filter_by(user_id=two_pending.user.id, purpose=INVITE).count() == 0
def test_verify_link_checks_every_row(db, two_pending):
    with pytest.raises(CodeError): verify_link(db, f"{ana.id}.wrong", INVITE)
def test_accepting_while_someone_else_is_signed_in_changes_only_the_invited_account(admin_client, db, admin, existing_invite):  # Review Focus 5
    assert _accept(admin_client, existing_invite.token, password=None).status_code == 204
    assert membership(db, existing_invite).accepted_at is not None
    assert len(admin.memberships) == 1 and admin_client.get("/auth/me").json()["email"] == admin.email
# tests/test_password_reset.py
def test_password_reset_clears_needs_password_and_leaves_invites_live(client, invites_on, db, invited):
    reset_password(client, invited.email, NEW_PASSWORD)
    assert db.get(User, invited.id).needs_password is False
    assert _accept(client, invited.token, password=None).status_code == 204   # the link now just joins
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_invites.py tests/test_password_reset.py`
Expected: FAIL.

- [ ] **Step 3: Implement.** Update the existing invite tests that read `User.invite_*` to read the membership.
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Changed): "Invites: someone who already has a Keevah account gets 'You've been added to {organisation}' and joins without choosing a new password. Each organisation's invite link works on its own, and links sent before the upgrade still work."
- [ ] **Step 6: Commit:** `feat: invites are pending memberships, and existing accounts join`.

### Task 6b: The members API, the grant rules, stewards and the last Owner (Felix, R3)

**Files:**
- Create: `backend/routers/members.py`, `tests/test_members_router.py`
- Modify:
  - `backend/schemas/member.py`, `backend/services/memberships.py`;
  - `backend/routers/users.py` and `backend/schemas/user.py` (operators only);
  - `backend/routers/tenants.py` and `backend/schemas/tenant.py` (`TenantCreate.owner`), `backend/main.py:82-97`;
  - `tests/conftest.py` (the fixtures below).
- Test:
  - `tests/test_members_router.py`, `tests/test_users_router.py`, `tests/test_tenants_router.py`, `tests/test_permission_matrix.py`, `tests/test_no_legacy_guards.py` (`BASELINE = 0`);
  - seven files that call `/api/users` as a member: `tests/test_invites.py`, `tests/test_sign_in_rules.py`, `tests/test_audit.py`, `tests/test_account_profile.py`, `tests/test_two_step_account.py`, `tests/test_security_notices.py` and `tests/test_account.py`. Their member-facing calls (an Admin inviting, editing, switching off or resetting someone) move to `/api/tenants/{id}/members…`; operator calls stay on `/api/users`. Keep each test's assertion.

**Interfaces:**
- Consumes:
  - `org_scope`, `platform_operator`, `OrgScope`, `can_grant`, `can_manage`, `normalise_access`, `DEFAULT_ACCESS` and `NO_DEPARTMENTS` (Task 3a);
  - `owner_guard` and `LAST_OWNER` (Task 2);
  - `send`, `withdraw_invites` and `invites.UNAVAILABLE`/`WAIT`/`SWITCHED_OFF` (Task 6a);
  - `record_in` (Task 4a);
  - fixtures: `bluebay` (Task 3a); `owner`, `staff`, `outsider`, `owner_client`, `manager_client`, `staff_client` (Task 3b); `invites_on` (Task 6a, now in conftest); existing `tenant`, `admin_client`, `super_admin`, `super_admin_client`, `no_mail_server`, `db`.
- Produces, in `tests/conftest.py`:

```python
@pytest.fixture
def clients(...) -> dict[str, TestClient]   # "super_admin", "owner", "admin", "manager", "staff" -> their clients
@pytest.fixture
def other_admin(db, tenant) -> User         # a second Admin of `tenant`
@pytest.fixture
def shared_staff(db, tenant, bluebay) -> User   # Staff of `tenant` and of `bluebay`
@pytest.fixture
def pending(db, tenant) -> User             # invited Staff of `tenant`, not yet accepted
@pytest.fixture
def switched_off(db, tenant) -> User        # Staff of `tenant` whose membership is switched off
```

- Produces, in the backend:

```python
# backend/routers/members.py, prefix "/api/tenants/{tenant_id}/members"
GET    ""                         -> list[MemberOut]          org_scope(Cap.MEMBERS_VIEW)
POST   ""                         -> MemberOut, 201           org_scope(Cap.MEMBERS_MANAGE)
GET    "/{user_id}"               -> MemberOut                org_scope(Cap.MEMBERS_VIEW)
PUT    "/{user_id}"               -> MemberOut                org_scope(Cap.MEMBERS_MANAGE)   # partial (exclude_unset)
DELETE "/{user_id}"               -> 204                      org_scope(Cap.MEMBERS_MANAGE)
POST   "/{user_id}/invite"        -> MemberOut, 202           org_scope(Cap.MEMBERS_MANAGE)
PUT    "/{user_id}/account"       -> MemberOut                org_scope(Cap.MEMBERS_MANAGE) + account_steward
POST   "/{user_id}/two-step/reset"-> 204                      org_scope(Cap.MEMBERS_MANAGE) + account_steward
# backend/schemas/member.py
class MemberInvite(BaseModel): email: LowerEmail; full_name: Name; role: MemberRole; can_read_transcripts: bool | None = None
    can_export: bool | None = None; departments: list[str] | None = None; phone: Phone = None; invite: bool = True
    password: Password | None = None          # 422 "Leave the password out when sending an invite" with invite
class MemberUpdate(BaseModel): role; can_read_transcripts; can_export; departments; is_active   # all optional; departments null = every department
class MemberAccountUpdate(BaseModel): full_name; email: LowerEmail; phone; password              # all optional
class MemberOut(BaseModel): user_id; tenant_id; email; full_name; phone; role; can_read_transcripts; can_export
    departments: list[str] | None; is_active; account_active; two_step_enabled
    invite_status: Literal["pending", "failed"] | None; shared_account; created_at; last_login_at; can_manage; can_edit_account
class FirstOwner(BaseModel): email: LowerEmail; full_name: Name; invite: bool = True; password: Password | None = None
TenantCreate.owner: FirstOwner | None = None
# backend/services/memberships.py
def add_member(db, scope, background, spec: MemberInvite) -> Membership
def update_member(db, scope, membership, changes: MemberUpdate, request) -> Membership
def remove_member(db, scope, membership, request) -> None
def resend_invite(db, scope, membership, background, request) -> Membership
def account_steward(db, scope, target: User) -> bool
def find_member(db, tenant_id: int, user_id: int) -> Membership        # 404 MEMBER_NOT_FOUND
def member_out(db, scope, membership) -> MemberOut
CANNOT_GRANT = "You can't give someone a role above your own."                 # 403
CANNOT_MANAGE = "You can't change people with this role."                      # 403
SELF_CHANGE = "You can't change your own role, access or status."             # 400
EXISTING_ACCOUNT = "This person already has a Keevah account. Send an invite instead."   # 409
ALREADY_MEMBER = "This person is already a member."                            # 409
ALREADY_INVITED = "Already invited; resend instead"                            # 409
OPERATOR_EMAIL = "This address belongs to a Keevah operator."                  # 422
UNKNOWN_DEPARTMENT = "There's no department called {name}."                    # 422
STEWARDS_ONLY = "This person also uses Keevah elsewhere, so only they can change their sign-in details."  # 403
MEMBER_NOT_FOUND = "Member not found"                                          # 404
# backend/routers/users.py: platform_operator on every route; POST /api/users/{user_id}/invite is gone
class AccountOut(BaseModel): id; email; full_name; phone; is_super_admin; is_active; two_step_enabled; created_at
    last_login_at; organisations: int
class OperatorCreate(BaseModel): email: LowerEmail; full_name: Name; password: Password; phone: Phone = None   # super admins only
class AccountUpdate(BaseModel): full_name; email; phone; password; is_active     # all optional
GET "" -> list[AccountOut]; POST "" -> AccountOut 201; GET/PUT/DELETE "/{user_id}"; POST "/{user_id}/two-step/reset"
```

**Rules:**
- **The grant table:**
  - A role change R1 → R2 needs `can_manage(actor, R1)` and `can_grant(actor, R2)`.
  - Switches, departments, on/off, remove and resend need `can_manage(actor, current role)`.
  - Nobody acts on themselves.
  - `normalise_access` runs after the role.
  - Departments are checked against `tenant.department_extensions` only when `departments` is in the request.
  - Each change runs in `owner_guard`.
- **Audit:** every change is audited with `record_in`. Design § "Audit → Events" gives the actions and details: `user.role_changed {email, from, to}`, `user.access_changed {email, changes}`, `user.deactivated`/`user.reactivated`, `user.removed`, and `user.invite_cancelled` for a pending one.
- **`add_member`:**
  - A new email creates `User(role=member, needs_password=invite)`. With `invite: false` and no password: 422 on `password`, "Enter a password, or send an invite instead".
  - An existing account:
    - an operator's email → `OPERATOR_EMAIL`;
    - an existing membership → `ALREADY_MEMBER`, or `ALREADY_INVITED` while it's pending;
    - a password, or `invite: false` from a non-operator → `EXISTING_ACCOUNT`;
    - an operator with `invite: false` adds it accepted.
  - Invites unavailable → 503 `invites.UNAVAILABLE`, unless an operator adds directly.
- **Removing a pending membership** deletes the account too when `user.needs_password` is set and it has no other membership.
- **New accounts** no longer get `users.tenant_id`. Nothing reads it after Task 4c, and Task 8b clears it.
- **Account stewards** follow the four conditions in design § "Invites → Account stewards". `PUT …/account` and the two-step reset keep today's `user.updated`, `user.password_reset` and `user.two_step_reset` events, mail and session revocation.
- **`/api/users`** switches an account off everywhere: `users.is_active = False`, `owner_guard` for each organisation it owns, `withdraw_invites`.
- **`create_tenant`** with `owner` calls `add_member` with role Owner, through `resolve_scope(db, user, tenant.id)`.
- **Dead code:** delete `mirror_legacy_user` and `legacy_member_role` (no caller is left).
- **Matrix:**
  - Every `/api/users*` row becomes `SUPER`, outsider DENY.
  - The `POST /api/users/{user_id}/invite` row goes.
  - Add the 8 members rows: super_admin, owner and admin ALLOW; manager, staff and staff_limited DENY; outsider HIDDEN.

- [ ] **Step 1: Write the failing tests** (in `tests/test_members_router.py` unless named)

```python
def members(t): return f"/api/tenants/{t.id}/members"
@pytest.mark.parametrize(("actor", "role", "status"), [("owner", "owner", 201), ("admin", "owner", 403),
    ("admin", "admin", 201), ("manager", "staff", 403), ("staff", "staff", 403), ("super_admin", "owner", 201)])
def test_the_grant_table(actor, role, status, clients, tenant, invites_on):
    assert clients[actor].post(members(tenant), json=invitee(role), headers=H).status_code == status
def test_admins_manage_other_admins_but_not_owners(admin_client, tenant, owner, other_admin):
    assert admin_client.put(f"{members(tenant)}/{owner.id}", json={"is_active": False}, headers=H).json()["detail"] == CANNOT_MANAGE
    assert admin_client.put(f"{members(tenant)}/{other_admin.id}", json={"is_active": False}, headers=H).status_code == 200
def test_a_role_change_needs_both_manage_and_grant(admin_client, tenant, staff):
    assert admin_client.put(f"{members(tenant)}/{staff.id}", json={"role": "owner"}, headers=H).json()["detail"] == CANNOT_GRANT
def test_nobody_changes_themselves(owner_client, tenant, owner):
    assert owner_client.put(f"{members(tenant)}/{owner.id}", json={"role": "admin"}, headers=H).status_code == 400
    assert owner_client.delete(f"{members(tenant)}/{owner.id}", headers=H).json()["detail"] == SELF_CHANGE
@pytest.mark.parametrize("change", [{"role": "admin"}, {"is_active": False}, "remove"])
def test_the_last_owner_cannot_go(change, super_admin_client, tenant, owner):
    # `owner` is the only Owner: PUT the change to their membership, or DELETE it for "remove"
    resp = apply(super_admin_client, f"{members(tenant)}/{owner.id}", change)
    assert (resp.status_code, resp.json()["detail"]) == (409, LAST_OWNER)
def test_two_owners_demoting_each_other_at_once_one_is_refused(tmp_path):
    # file database; two threads, each update_member(...) demoting the other Owner
    assert sorted(outcomes) == [200, 409]
def test_owner_and_admin_switches_are_always_full(owner_client, tenant, staff):
    body = owner_client.put(f"{members(tenant)}/{staff.id}", json={"role": "admin", "can_export": False, "departments": ["support"]}, headers=H).json()
    assert (body["can_export"], body["departments"]) == (True, None)
def test_new_people_get_their_roles_default_switches(owner_client, tenant, invites_on):
    assert switches(post(invitee("staff"))) == (True, False, None) and switches(post(invitee("manager"))) == (True, True, None)
def test_departments_must_be_the_organisations(owner_client, tenant, staff):
    assert put(staff, {"departments": ["sales"]}).json()["detail"] == "There's no department called sales."
    assert put(staff, {"departments": []}).json()["detail"] == NO_DEPARTMENTS
def test_inviting_an_existing_account_adds_a_pending_membership(owner_client, db, tenant, invites_on, outsider):
    body = owner_client.post(members(tenant), json=invitee("staff", email=outsider.email), headers=H).json()
    assert (body["user_id"], body["invite_status"]) == (outsider.id, "pending")
    assert invites_on[-1]["subject"].startswith("You've been added to Test Corp") and password_unchanged(db, outsider)
def test_existing_account_errors(owner_client, tenant, invites_on, outsider, super_admin, staff):
    assert post(invitee("staff", email=outsider.email, invite=False, password="N3w!Passw0rd-x")).json()["detail"] == EXISTING_ACCOUNT
    assert post(invitee("staff", email=super_admin.email)).json()["detail"] == OPERATOR_EMAIL
    assert post(invitee("staff", email=staff.email)).json()["detail"] == ALREADY_MEMBER
def test_an_operator_adds_an_existing_account_directly(super_admin_client, tenant, outsider, no_mail_server):
    assert post_as(super_admin_client, invitee("staff", email=outsider.email, invite=False)).json()["invite_status"] is None
def test_removing_a_pending_invite_deletes_the_account_it_created_unless_it_belongs_elsewhere(owner_client, db, tenant, invites_on, outsider):
    new = post(invitee("staff", email="new@harbourline.test")).json(); joined = post(invitee("staff", email=outsider.email)).json()
    owner_client.delete(f"{members(tenant)}/{new['user_id']}", headers=H); owner_client.delete(f"{members(tenant)}/{joined['user_id']}", headers=H)
    assert db.get(User, new["user_id"]) is None and db.get(User, outsider.id) is not None
    assert last_audit(db, "user.invite_cancelled").tenant_id == tenant.id
def test_account_stewards(owner_client, super_admin_client, tenant, staff, shared_staff):
    assert get_member(owner_client, staff)["can_edit_account"] is True
    assert get_member(owner_client, shared_staff)["shared_account"] is True and get_member(owner_client, shared_staff)["can_edit_account"] is False
    assert owner_client.put(f"{members(tenant)}/{shared_staff.id}/account", json={"full_name": "X"}, headers=H).json()["detail"] == STEWARDS_ONLY
    assert super_admin_client.put(f"{members(tenant)}/{shared_staff.id}/account", json={"full_name": "X"}, headers=H).status_code == 200
def test_member_out_never_names_other_organisations(owner_client, tenant, shared_staff):
    assert "Bluebay" not in owner_client.get(members(tenant)).text
def test_changes_are_audited_with_organisation_and_actor_role(owner_client, db, tenant, staff):
    put(staff, {"role": "manager"})
    e = last_audit(db, "user.role_changed")
    assert (e.tenant_id, e.actor_role, e.details) == (tenant.id, "owner", {"email": staff.email, "from": "staff", "to": "manager"})
def test_the_list_includes_pending_and_switched_off_people(owner_client, tenant, pending, switched_off):
    rows = {m["email"]: m for m in owner_client.get(members(tenant)).json()}
    assert rows[pending.email]["invite_status"] == "pending" and rows[switched_off.email]["is_active"] is False
def test_invite_matches_an_existing_account_whatever_the_capitals(owner_client, db, tenant, bluebay, invites_on):   # Review Focus 3
    ana = make_member(db, bluebay, "ana.kaya@harbourline.test", MemberRole.staff); users_before = db.query(User).count()
    body = owner_client.post(members(tenant), json=invitee("staff", email="Ana.Kaya@Harbourline.TEST"), headers=H).json()
    assert body["user_id"] == ana.id and db.query(User).count() == users_before
def test_a_stale_department_name_never_blocks_saving_other_switches(owner_client, db, tenant, staff):   # Review Focus 4
    membership(db, staff).departments = ["sales"]; db.commit()
    body = put(staff, {"can_export": True}).json()
    assert (body["can_export"], body["departments"]) == (True, ["sales"])
# tests/test_users_router.py (rewritten for operators)
def test_the_users_api_is_for_operators_only(owner_client): assert owner_client.get("/api/users").status_code == 403
def test_an_operator_lists_accounts_with_their_organisation_count(super_admin_client, shared_staff):
    assert by_email(super_admin_client.get("/api/users").json())[shared_staff.email]["organisations"] == 2
def test_switching_an_account_off_everywhere_respects_each_organisations_last_owner(super_admin_client, owner):
    assert super_admin_client.delete(f"/api/users/{owner.id}", headers=H).status_code == 409
# tests/test_tenants_router.py
def test_a_new_organisation_invites_its_first_owner(super_admin_client, db, invites_on):
    t = super_admin_client.post("/api/tenants", json={**NEW_TENANT, "owner": {"email": "ana@bluebay.test", "full_name": "Ana Kaya"}}, headers=H).json()
    assert (t["needs_owner"], owner_membership(db, t["id"]).invite_status) == (True, "pending")
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_members_router.py tests/test_users_router.py tests/test_permission_matrix.py`
Expected: FAIL.

- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG:**
  - Added: "One login in several organisations, with a role in each (Owner, Admin, Manager, Staff) and switches for transcripts, export and departments. The members API lives under `/api/tenants/{id}/members`. Every organisation keeps at least one Owner. A new organisation can name its first Owner."
  - Changed: "`/api/users` is now for operators only: accounts across the platform."
- [ ] **Step 6: Commit:** `feat: members API with roles, switches, stewards and the last-owner rule`.

### Task 7a: The Members page (Ava, R3)

**Files:**
- Create: `frontend/src/features/members/{MembersPage.tsx,MemberDialog.tsx,AccessFields.tsx,api.ts,MembersPage.test.tsx,api.test.ts}`
- Modify: `frontend/src/router.tsx` (`/settings/members`; `/settings/users` → `<LegacyRedirect to="/settings/members" />`), `frontend/src/features/settings/SettingsLayout.tsx` (a "Members" item with `members.view`), `frontend/src/types/api.ts`
- Test: as created.

**Interfaces:**
- Consumes:
  - the members routes, `MemberOut`, `MemberInvite`, `MemberUpdate` and `MemberAccountUpdate` (Task 6b), and its 4xx messages;
  - `useCan`, `RequireCap` and `Me` (Task 5b);
  - `humanize` from `src/lib/format.ts`.
- Produces:

```ts
// src/types/api.ts
export interface Member { user_id: number; tenant_id: number; email: string; full_name: string; phone: string | null;
  role: MemberRole; can_read_transcripts: boolean; can_export: boolean; departments: string[] | null; is_active: boolean;
  account_active: boolean; two_step_enabled: boolean; invite_status: "pending" | "failed" | null; shared_account: boolean;
  created_at: string; last_login_at: string | null; can_manage: boolean; can_edit_account: boolean }
export interface MemberInvite { email: string; full_name: string; role: MemberRole; can_read_transcripts?: boolean;
  can_export?: boolean; departments?: string[] | null; phone?: string | null; invite: boolean; password?: string }
export interface MemberUpdate { role?: MemberRole; can_read_transcripts?: boolean; can_export?: boolean;
  departments?: string[] | null; is_active?: boolean }
export interface MemberAccountUpdate { full_name?: string; email?: string; phone?: string | null; password?: string }
// src/features/members/api.ts
export const memberKeys: { all: (tenantId: number) => readonly ["members", number] };
export const membersQuery: (tenantId: number) => UseQueryOptions<Member[]>;
export const membersApi: {
  invite: (tenantId: number, body: MemberInvite) => Promise<Member>;
  update: (tenantId: number, userId: number, body: MemberUpdate) => Promise<Member>;
  remove: (tenantId: number, userId: number) => Promise<void>;
  resend: (tenantId: number, userId: number) => Promise<Member>;
  updateAccount: (tenantId: number, userId: number, body: MemberAccountUpdate) => Promise<Member>;
  resetTwoStep: (tenantId: number, userId: number) => Promise<void>;
};
export function grantableRoles(me: Me): MemberRole[];   // operator/Owner: all four; Admin: admin, manager, staff; else []
export function accessSummary(m: Pick<Member, "role" | "can_read_transcripts" | "can_export" | "departments">): string;
export function memberStatus(m: Member): "Active" | "Invited" | "Invite failed" | "Switched off";
```

**Rules:**
- **The organisation:** `me.active.tenant_id` for members, or `?tenant_id=` for operators, through the existing organisation picker.
- **The dialog:**
  - Row actions (Edit, Resend, Switch off/on, Remove) show only when `can_manage` is true.
  - The switches show for Manager and Staff only.
  - Departments are chosen from the organisation's, with an "All departments" toggle.
  - An empty choice shows `NO_DEPARTMENTS` before saving.
  - A stored name the organisation no longer has shows "No longer a department: Sales", and saving the other fields still works.
  - The account fields show only with `can_edit_account`. When `shared_account` is true, the backend's `STEWARDS_ONLY` sentence explains why they're locked.

- [ ] **Step 1: Write the failing tests**

```ts
// api.test.ts
it("summarises access", () => {
  expect(accessSummary({ role: "staff", can_read_transcripts: true, can_export: true, departments: ["sales", "support"] }))
    .toBe("Transcripts · Export · Sales, Support");
  expect(accessSummary({ role: "staff", can_read_transcripts: true, can_export: false, departments: null })).toBe("Transcripts · All departments");
  expect(accessSummary({ role: "owner", can_read_transcripts: true, can_export: true, departments: null })).toBe("Full access");
});
it("offers only the roles the actor may grant", () => {
  expect(grantableRoles(makeMe("admin"))).toEqual(["admin", "manager", "staff"]);
  expect(grantableRoles(makeMe("owner"))).toEqual(["owner", "admin", "manager", "staff"]);
  expect(grantableRoles(makeMe("manager"))).toEqual([]);
});
// MembersPage.test.tsx
it("lists members with role, access, status and last sign-in", async () => {
  const row = within(await screen.findByRole("row", { name: /Ana Kaya/ }));
  expect(row.getByText("Staff")).toBeInTheDocument(); expect(row.getByText("Transcripts · Sales, Support")).toBeInTheDocument();
  for (const s of ["Invited", "Invite failed", "Switched off"]) expect(screen.getByText(s)).toBeInTheDocument();
});
it("shows row actions only when can_manage", async () => {
  expect(within(await screen.findByRole("row", { name: /Owner Person/ })).queryByRole("button", { name: /Edit/ })).toBeNull();
});
it("shows the switches for Manager and Staff only", async () => {
  await user.selectOptions(screen.getByLabelText("Role"), "admin");
  expect(screen.queryByLabelText("Can export call logs")).toBeNull();
});
it("refuses an empty department choice", async () =>
  expect(await screen.findByText("Choose at least one department, or All departments")).toBeInTheDocument());
it("flags a department the organisation no longer has, and still saves the other switches", async () => {
  expect(await screen.findByText("No longer a department: Sales")).toBeInTheDocument();
  await user.click(screen.getByLabelText("Can export call logs")); await user.click(screen.getByRole("button", { name: "Save" }));
  expect(putBody).toEqual({ can_export: true });
});
it("shows account fields only when can_edit_account, and explains a shared account", async () => {
  // shared_account true, can_edit_account false (the backend's STEWARDS_ONLY sentence comes from MSW)
  expect(screen.queryByLabelText("Email")).toBeNull(); expect(screen.getByText(/only they can change their sign-in details/)).toBeInTheDocument();
});
it("redirects /settings/users to /settings/members", async () => {
  const { router } = renderRoutes(routes, { path: "/settings/users", me: makeMe("owner") });
  await waitFor(() => expect(router.state.location.pathname).toBe("/settings/members"));
});
it("lets an operator manage an organisation's members from the picker", async () => {
  renderRoutes(routes, { path: "/settings/members?tenant_id=7", me: makeMe("super_admin") });
  await waitFor(() => expect(listTenant).toBe("7"));   // GET /api/tenants/7/members
});
```

- [ ] **Step 2: Run; they fail.**

Run: `cd frontend && npx vitest run src/features/members`
Expected: FAIL.

- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run everything**: the frontend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Added): "Settings → Members replaces Users. Invite people with a role and their access (transcripts, export, departments), change their role or access, switch them off, or remove them."
- [ ] **Step 6: Commit:** `feat: the Members page`.

### Task 7b: Accepting an invite, operator accounts and the first Owner (Ava, R3)

**Files:**
- Create: `frontend/src/features/login/AcceptInvitePage.tsx` (and `.test.tsx`)
- Delete: `frontend/src/features/login/SetPasswordPage.tsx` (and its test)
- Modify:
  - `frontend/src/features/login/api.ts:36`, `frontend/src/router.tsx` (`/set-password` → `AcceptInvitePage`; `/settings/accounts` under `RequireRole`);
  - `frontend/src/features/users/{UsersPage.tsx,UserDialog.tsx,api.ts}` → Accounts, `frontend/src/features/settings/SettingsLayout.tsx` (Platform → "Accounts");
  - `frontend/src/features/tenants/{NewTenantDialog.tsx,api.ts,tenant-form.ts}`, `frontend/src/types/api.ts` (`Account`, `TenantCreate.owner`).
- Test: `AcceptInvitePage.test.tsx`, `UsersPage.test.tsx`, `TenantsPage.test.tsx`

**Interfaces:**
- Consumes:
  - `POST /auth/invite/preview` → `{organisation, email, needs_password}` and `POST /auth/invite/accept {token, password?}` (Task 6a);
  - `/api/users` with `AccountOut`, `OperatorCreate` and `AccountUpdate` (Task 6b), and `TenantCreate.owner: {email, full_name, invite, password?}` (Task 6b);
  - `useSwitchOrganisation` (Task 5c).
- Produces:

```ts
// src/features/login/api.ts
signInApi.previewInvite: (token: string) => Promise<{ organisation: string; email: string; needs_password: boolean }>;
signInApi.acceptInvite: (body: { token: string; password?: string }) => Promise<void>;
// src/types/api.ts
export interface Account { id: number; email: string; full_name: string; phone: string | null; is_super_admin: boolean;
  is_active: boolean; two_step_enabled: boolean; created_at: string; last_login_at: string | null; organisations: number }
```

**Rules:**
- **The accept page:**
  1. It keeps `SetPasswordPage`'s token handling (read from `#token=`, then the hash is replaced).
  2. It calls the preview.
  3. It then shows a password form (`needs_password`), or a "Join {organisation}" button.
- **After joining:**
  - Signed in as the invited email: invalidate `["me"]` and offer "Switch to {organisation}".
  - Signed in as someone else: show "This invite is for {email}." and offer no switch.
  - Not signed in: go to `/login`.
- **Accounts** lists every account with its number of organisations. It creates super admins, edits an account, and switches an account off everywhere after a confirm ("They'll be signed out of every organisation.").
- **The create-organisation dialog** gains "First owner": email, full name and "Email an invite" (on by default).

- [ ] **Step 1: Write the failing tests**

```ts
it("previews, then asks a new person for a password", async () => {
  expect(await screen.findByRole("heading", { name: /Harbourline Logistics/ })).toBeInTheDocument();
  expect(screen.getByLabelText("New password")).toBeInTheDocument();
});
it("lets an existing account join without a password", async () => {
  await user.click(await screen.findByRole("button", { name: "Join Harbourline Logistics" }));
  expect(acceptBody).toEqual({ token: "5.abc" });
});
it("says when the link is dead", async () =>
  expect(await screen.findByText("This link has expired or was already used.")).toBeInTheDocument());
it("offers the invited person a switch to the organisation", async () =>
  expect(await screen.findByRole("button", { name: "Switch to Harbourline Logistics" })).toBeInTheDocument());
it("doesn't offer a switch when the invite is for someone else", async () => {   // Review Focus 5
  expect(await screen.findByText("This invite is for ana@harbourline.test.")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Switch to/ })).toBeNull();
});
// UsersPage.test.tsx (Accounts)
it("lists every account with its number of organisations", async () => {
  expect(within(await screen.findByRole("row", { name: /ana@harbourline.test/ })).getByText("2")).toBeInTheDocument();
});
it("switches an account off everywhere after a warning", async () => {
  // Switch off on ana's row, then confirm
  expect(screen.getByText("They'll be signed out of every organisation.")).toBeInTheDocument();
  await waitFor(() => expect(deleted).toEqual(["/api/users/5"]));
});
// TenantsPage.test.tsx
it("creates an organisation with its first owner invited", async () =>
  expect(createBody.owner).toEqual({ email: "ana@bluebay.test", full_name: "Ana Kaya", invite: true }));
```

- [ ] **Step 2: Run; they fail.**

Run: `cd frontend && npx vitest run src/features/login src/features/users src/features/tenants`
Expected: FAIL.

- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run everything**: the frontend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Added):
  - "Accepting an invite shows the organisation first. Someone who already has an account just joins."
  - "Settings → Platform → Accounts lists every login and how many organisations it belongs to."
  - "New organisations can invite their first owner."
- [ ] **Step 6: Commit:** `feat: invite acceptance, operator accounts and the first owner`.

### Task 8a: The dashboard drops the legacy role fields (Ava, R4)

**Files:**
- Delete: `frontend/src/lib/roles.ts`
- Modify:
  - `frontend/src/types/api.ts` (`Me` loses `role`, `tenant_id` and `tenant_name`; `Role` goes), `frontend/src/test/render.tsx` (`makeMe` loses the `"viewer"` alias);
  - every reader of them. `grep -rn "lib/roles\|\.role\b\|tenant_name\|user\.tenant_id\|me\.tenant_id" frontend/src` lists them: settings, setup, usage, knowledge, dashboard, audit, account, call logs, header and users;
  - `frontend/src/components/common/badges.tsx` (`RoleBadge` drops the legacy `Role` values; `UsersPage`, `ProfileSection` and `HeaderMenus` pass a member role or "operator");
  - the 10 tests that call `makeMe("viewer")` (`grep -rn 'makeMe("viewer")' frontend/src`).
- Test: the existing suites; `frontend/src/components/common/badges.test.tsx` (from Task 5c, extended)

**Interfaces:**
- Consumes: `Me.is_super_admin`, `Me.active` and `Me.memberships` (Task 5b); `RoleBadge` with the member and operator labels (Task 5c).
- Produces: `RoleBadge({ role }: { role: MemberRole | "operator" })`, with the legacy values gone.

**Rules:**
- `isSuper(user.role)` → `user.is_super_admin`.
- `user.tenant_id` → `user.active?.tenant_id ?? null`.
- `tenant_name` → `user.active?.tenant_name`.
- My account and the header show the active organisation's role, or "Operator".

- [ ] **Step 1: Write the failing test and remove the fields from `Me`.** Then `npx tsc -b --noEmit` lists every reader.

```ts
// badges.test.tsx
it("no longer takes the legacy roles", () => {
  // @ts-expect-error: "viewer" and "super_admin" are gone
  render(<RoleBadge role="viewer" />);
});
```

- [ ] **Step 2: Run; tsc fails.**

Run: `cd frontend && npx tsc -b --noEmit`
Expected: type errors in the readers, and the unused `@ts-expect-error` until `RoleBadge` is narrowed.

- [ ] **Step 3: Implement**, replacing each reader. Rename every `makeMe("viewer")` to `makeMe("staff")` (10 uses) and drop the alias from `makeMe`.
- [ ] **Step 4: Run everything**: the frontend commands in Global Constraints → Test commands, plus `grep -rn "lib/roles" frontend/src`. Expected: no matches.
- [ ] **Step 5:** No CHANGELOG line (Task 8b records the API removal).
- [ ] **Step 6: Commit:** `refactor: the dashboard reads memberships, not the legacy role`.

### Task 8b: Backend clean-up (Felix, R4)

**Files:**
- Create: `backend/services/operators.py`
- Modify:
  - `backend/services/membership_backfill.py` (v3), `backend/models/user.py`, `backend/dependencies.py:57-68`;
  - `backend/services/notifications/__init__.py:48`, `backend/services/system_status.py:186`;
  - `backend/schemas/auth.py`, `backend/routers/auth.py`, `backend/services/org_erasure.py` (drop step 2), `backend/services/bootstrap.py:16`;
  - `tests/conftest.py` and every test that names `UserRole.admin`, `UserRole.viewer` or `user.tenant_id` (`grep -rn "UserRole\.admin\|UserRole\.viewer\|user\.tenant_id" tests`: 23 references in 14 files today).
- Test: `tests/test_membership_backfill.py`, `tests/test_no_legacy_guards.py`, `tests/test_auth_router.py`, `tests/test_org_erasure.py`, `tests/test_notifications.py`

**Interfaces:**
- Consumes: everything above; nothing reads the legacy fields any more (Task 8a for the dashboard). Fixtures: `staff_client`, `owner` (Task 3b); existing `super_admin`, `db`.
- Produces:

```python
FLAG_V3 = "memberships_cleanup_v3"   # users.tenant_id = NULL; role = 'member' where role != 'super_admin';
                                     # invite_sent_at = NULL, invite_failed = 0 (raw SQL: the columns stay in old databases)
class UserRole(str, enum.Enum): super_admin = "super_admin"; member = "member"
# User loses the tenant_id, tenant, invite_sent_at, invite_failed and invite_status mappings
def active_operators_query() -> Select[tuple[User]]   # backend/services/operators.py: active super admins
MeResponse: id, email, full_name, phone, is_super_admin, memberships, active, time_zone   # deprecated fields removed
# backend/dependencies.py: require_role, ALL_ROLES, ADMIN_ROLES and SUPER_ADMIN_ONLY deleted
# tests/conftest.py
def make_user(db, email, role: UserRole | MemberRole, tenant=None, password=DEFAULT_PASSWORD, is_active=True) -> User
    # UserRole.super_admin: an operator; a MemberRole: User(role=member) plus that membership in `tenant`
```

**Rule:** existing tests change mechanically: `UserRole.admin` → `MemberRole.admin`, and `UserRole.viewer` → `MemberRole.staff`.

- [ ] **Step 1: Write the failing tests**

```python
def test_v3_clears_the_legacy_columns(tmp_path):
    # an old-shape file database: users.tenant_id set, role admin, invite fields set; run_migrations + backfill
    assert rows == [(None, "member", None, 0)] and operator_row == (None, "super_admin")
def test_v3_runs_once(tmp_path):
    # after v3, write role 'admin' back into one row by SQL, then backfill again
    assert row_role == "admin"   # the flag stops a second run
def test_erasing_an_organisation_never_reaches_accounts_in_an_old_database(tmp_path):
    # the old users.tenant_id foreign key (ON DELETE CASCADE) is still there, but v3 emptied it
    assert shared_account_still_there and erased["users"] == 1
def test_operators_query_finds_active_super_admins(db, super_admin, owner):
    assert db.scalars(active_operators_query()).all() == [super_admin]
def test_me_has_no_legacy_fields(staff_client):
    assert set(staff_client.get("/auth/me").json()) == {"id", "email", "full_name", "phone", "is_super_admin",
                                                        "memberships", "active", "time_zone"}
def test_the_legacy_guard_is_gone():
    assert not hasattr(dependencies, "require_role") and _count() == 0
def test_user_role_has_two_values(): assert {r.value for r in UserRole} == {"super_admin", "member"}
```

- [ ] **Step 2: Run; they fail.**

Run: `/Users/techadmin/Documents/Project/Keevah/.venv/bin/python -m pytest -q tests/test_membership_backfill.py tests/test_no_legacy_guards.py tests/test_auth_router.py`
Expected: FAIL.

- [ ] **Step 3: Implement**, then update the tests mechanically.
- [ ] **Step 4: Run the full suite and lint**: the backend commands in Global Constraints → Test commands.
- [ ] **Step 5: CHANGELOG** (Removed): "`/auth/me` no longer returns `role`, `tenant_id` or `tenant_name`: use `is_super_admin`, `memberships` and `active`. Accounts no longer carry an organisation, and roles live on memberships only."
- [ ] **Step 6: Commit:** `refactor: remove the legacy role, organisation and guard`.

### Task 8c: Documentation (Archie, R4)

**Files:** `docs/admin-and-settings.md` (§1, §4, §5), `README.md`, `CHANGELOG.md`

- [ ] **Step 1:** In `docs/admin-and-settings.md`:
  - §1: the four roles, the three switches and operators.
  - §4 (permission matrix): replace the table with the design's capability table and grant table. Check each cell against `backend/permissions.py: ROLE_CAPS` and `tests/test_permission_matrix.py: ROWS`.
  - §5: a new round, "People and permissions".
- [ ] **Step 2:** In `README.md`:
  - people in several organisations, and the organisation switcher;
  - the upgrade: the first start moves everyone into memberships, and an organisation listed as "Needs an owner" needs an operator to invite or promote one.
- [ ] **Step 3:** In `CHANGELOG.md`, tidy the `[Unreleased]` lines from Tasks 2–8b into one coherent entry. Name the Staff "mark returned" widening.
- [ ] **Step 4:** Check every claim against the code (routes, messages, defaults) and fix the docs where they differ.
- [ ] **Step 5: Commit:** `docs: people and permissions`.
