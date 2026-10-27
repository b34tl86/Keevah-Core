# People and permissions: one person in several organisations, with a role in each

**Status:** chosen by the owner on 2026-10-27 (the "Pragmatic" design). It builds on v1.1.0 (`f560d61`), on the branch `feat/people-permissions`. This document records the decisions so a builder can plan without the conversation. Points the lead decided are marked *(lead's call)* and collected under "Calls the lead made" for the owner to check.

## Intent

Today each person belongs to exactly one organisation and has one of three roles: super admin, admin or viewer (`backend/models/user.py`). That stops working when:
- a bookkeeper or a group manager works for several organisations;
- a receptionist should see only her departments' calls;
- an owner wants staff to read calls without exporting them.

This project gives Keevah:

- **One login, several organisations.** A person can belong to several organisations, with a different role in each. They switch between them in the dashboard.
- **Four built-in roles per organisation:** Owner, Admin, Manager and Staff.
- **Three switches per person, in each organisation:**
  - can read transcripts;
  - can export call logs;
  - sees only the calls of chosen departments, or all of them.
- **At least one Owner in every organisation,** always.

Super admins stay platform operators. They are not members of any organisation.

## Why now

This is the foundation for the next projects. Each of them needs to know who a person is in a given organisation:
- the Operator console and the customer workspace with an organisation switcher;
- per-organisation branding;
- plans and limits;
- per-organisation security, for example two-step sign-in required for its staff;
- data requests;
- the organisation's own sign-in pages.

None of them is built here. "How this carries the later projects" says where each one plugs in.

## Goals

1. A person can be a member of any number of organisations, with one role and one set of switches in each.
2. Four roles with fixed capabilities (the matrix below), and three per-person switches.
3. Every organisation keeps at least one active Owner. No change through the API takes it from one Owner to none.
4. One place decides access: `resolve_scope` and the capability check. The ten hand-rolled "if not super admin, use my organisation" checks go.
5. Access is checked again on every request and on the live calls stream, so a change applies at once.
6. Inviting an email that already has an account adds a membership. Inviting a new person creates the account as well.
7. Every change to a person's role, switches or status is audited, with the organisation and the actor's role at the time.
8. Existing data moves across on the first start, without widening any permission. Running the migration again changes nothing.

## Non-goals

- Custom roles, or an editor for permissions.
- Billing, plans and limits.
- A per-organisation security policy. Only its seam, `_org_gate`, is built.
- "Leave organisation" as something a member does for themselves.
- Resellers, or organisations that manage other organisations.
- The later projects listed under "Why now".
- Signing in to an account with no organisation. As today, a person needs at least one usable membership to sign in.

## Anti-goals

- Erasing one organisation **never** deletes an account that also belongs to another organisation.
- One organisation's admin **never** changes the sign-in details (email, password, two-step sign-in) of a person who also belongs to another organisation.
- A department-limited person **never** sees calls, call counts or totals from other departments.
- No permission **ever** widens silently during the migration.
  - The one deliberate widening, Staff marking messages returned, is a role definition.
  - It arrives with T4 and is named in the release notes.
- A super admin is never made a member of an organisation.
- A member's role never reaches the platform.
- The access token never carries a role or an organisation.

## Decisions the owner made

1. **Several organisations per person.** One person can belong to several organisations, with a different role in each: one login and an organisation switcher. Super admins stay platform-level operators and are not members.
2. **Four built-in roles and three switches.** The roles are Owner, Admin, Manager and Staff. Each membership has these switches:
   - can read transcripts;
   - can export call logs;
   - sees only their own departments' calls (a chosen list of departments, or all).
3. **At least one Owner.** Every organisation always keeps at least one Owner.
4. **The Pragmatic design:** solid foundations, delivered in steps, no over-engineering.
5. **One organisation per browser tab.** Two tabs can show two different organisations at once.

## Calls the lead made (for the owner to check)

Each is also marked *(lead's call)* where it appears below.

1. **Staff can mark messages returned.** Viewers can't today; they only read the list. Staff are the people who ring callers back. This is the one permission that widens. It arrives with T4 and is named in the release notes.
2. **What a Manager can and can't do:**
   - can edit departments, opening hours and knowledge, and read reception settings;
   - can't manage people;
   - can't see usage, or use Setup and test calls;
   - can't change the other reception settings or the AI notice;
   - can't read the audit log.
3. **The migration mapping:**
   - in each organisation, the oldest active admin becomes Owner;
   - other admins become Admin;
   - viewers become Staff, with transcripts on and export off, as today.

   Where an organisation has no admin who could own it, no Owner is invented: the operator is told and chooses one.
4. **Calls with no department** are visible only to people who see every department. These are calls the AI handled on its own, and messages taken without a transfer attempt.
5. **Department-limited dashboards come from the call logs,** not the hourly tally. Their history therefore stops at the organisation's data retention.
6. **Existing invite links keep working** after the upgrade.

Smaller calls:

7. **Switch defaults for new people:**
   - Manager: transcripts on, export on, all departments;
   - Staff: transcripts on, export off, all departments.
8. **Owners and Admins always have every switch on.** The switches don't apply to them.
9. **Admins can manage other Admins,** as they can today. Only Owners manage Owners.
10. **A department-limited Manager can't edit departments or opening hours,** because those settings cover every department.
11. **An organisation's admins can change a person's sign-in details only if that person belongs to no other organisation.** Otherwise only the person (from My account) or a super admin can.
12. **A new organisation can have no Owner** until its first Owner accepts the invite.
13. **An organisation's audit log also shows its current members' sign-in events.**
14. **Asking for an organisation you don't belong to now answers 404.** Today such a request silently uses the member's own organisation.

## Words used here

- **Organisation:** a tenant (the `tenants` table). The API keeps the name `tenant_id`.
- **Membership:** one person in one organisation, with a role and switches.
- **Usable membership:** a membership that is:
  - switched on;
  - accepted;
  - in an active organisation;
  - on an active account.
- **Operator:** a super admin.
- **Capability:** one thing a person may do in an organisation, for example `calls.export`.
- **Department-limited:** a membership with a list of departments rather than all of them.
- **Scope:** the organisation a request is for, with what the person may do there.

## Who sees what

### Roles and capabilities

| Capability (what it covers) | Owner | Admin | Manager | Staff |
|---|:-:|:-:|:-:|:-:|
| `dashboard.view`: overview, metrics, board row, live calls, live stream, server status (when the organisation shows it) | ✓ | ✓ | ✓ | ✓ |
| `calls.view`: call list, call detail, messages | ✓ | ✓ | ✓ | ✓ |
| `calls.transcripts`: transcripts in the call detail | ✓ | ✓ | switch (on) | switch (on) |
| `calls.export`: CSV export | ✓ | ✓ | switch (on) | switch (off) |
| `calls.mark_returned`: mark a message returned, or undo it | ✓ | ✓ | ✓ | ✓ *(lead's call)* |
| `settings.view`: read reception settings and the AI notice | ✓ | ✓ | ✓ | – |
| `settings.reception`: PBX, persona, voice, receptionist name, noise reduction, call handling, notifications, the email transcript switch, retention, time zone, PBX and email tests, voice samples | ✓ | ✓ | – | – |
| `settings.departments`: departments, their options, the fallback extension | ✓ | ✓ | ✓ unless department-limited | – |
| `settings.hours`: opening hours | ✓ | ✓ | ✓ unless department-limited | – |
| `settings.ai_notice`: notice wording and Listen | ✓ | ✓ | – | – |
| `knowledge.view`: knowledge, Couldn't answer, Ask Keevah | ✓ | ✓ | ✓ | – |
| `knowledge.edit`: add, edit and remove sources; dismiss questions | ✓ | ✓ | ✓ | – |
| `members.view` | ✓ | ✓ | – | – |
| `members.manage`: subject to the grant table below | ✓ | ✓ | – | – |
| `usage.view` | ✓ | ✓ | – | – |
| `setup.run`: Setup checklist, test calls | ✓ | ✓ | – | – |
| `audit.view`: the organisation's audit log | ✓ | ✓ | – | – |

**Super admins** have every capability in every organisation. They also reach the platform routes.

**Owners and Admins** have the same capabilities today. The differences between them are:
- who manages Owners (see the grant table);
- future Owner-only capabilities, reserved now but not built: `org.security`, `org.billing`, `org.data_requests`.

**The switches** apply to Managers and Staff only *(lead's call)*:

- **Can read transcripts:** grants `calls.transcripts`. Without it, the call detail says the transcript is hidden. Summaries, caller details and messages stay visible.
- **Can export call logs:** grants `calls.export`. An export follows the department limit too.
- **Departments:**
  - None means every department. A list limits everything that shows individual calls or call numbers to those departments (see "Department scoping").
  - A department-limited membership loses `settings.departments` and `settings.hours`.
  - Names must be departments the organisation has. An empty list is refused ("Choose at least one department, or All departments").

### Who can grant and manage which role

| The actor | Owner | Admin | Manager | Staff |
|---|:-:|:-:|:-:|:-:|
| Owner | ✓ | ✓ | ✓ | ✓ |
| Admin | – | ✓ | ✓ | ✓ |
| Manager | – | – | – | – |
| Staff | – | – | – | – |
| Super admin | ✓ | ✓ | ✓ | ✓ |

The rules:
- **Granting:** you can give someone your own role or a lower one. Nobody grants above their own role.
- **Managing:** to edit someone's switches, switch them off or on, remove them, resend their invite or change their sign-in details, their role must be one you could grant.
- **Changing a role** from R1 to R2 needs both: you can manage R1 and you can grant R2.
- **Nobody changes their own** role, switches or status, or removes themselves.
- **Owners can manage other Owners.** Admins can manage other Admins *(lead's call)*.

## Data model

### Memberships (new): `backend/models/membership.py`

```python
class MemberRole(str, enum.Enum):
    owner = "owner"; admin = "admin"; manager = "manager"; staff = "staff"

class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("user_id", "tenant_id", name="uq_memberships_user_tenant"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    role: Mapped[MemberRole] = mapped_column(Enum(MemberRole, native_enum=False, length=20))
    # The switches (Manager and Staff; Owner and Admin are always full access).
    can_read_transcripts: Mapped[bool] = mapped_column(default=True)
    can_export: Mapped[bool] = mapped_column(default=False)
    departments: Mapped[list[str] | None] = mapped_column(JSON, nullable=True)  # None: every department
    is_active: Mapped[bool] = mapped_column(default=True)   # switched off in THIS organisation only
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))  # who invited
    updated_at: Mapped[datetime | None]
    # The invite. accepted_at None: invited, not yet usable.
    accepted_at: Mapped[datetime | None]
    invite_sent_at: Mapped[datetime | None]
    invite_failed: Mapped[bool] = mapped_column(default=False)
```

Membership also has:
- `user` and `tenant` relationships (`foreign_keys=[user_id]` for the user);
- an `invite_status` property: `"pending"`, `"failed"` or `None`;
- an `access` property that returns `permissions.Access`.

`create_all` creates the table for both new and existing databases.

### The account: `User` (`backend/models/user.py`)

**Stays on the account:**
- `email`, still unique across the platform: one login;
- `hashed_password`, `full_name`, `phone`;
- two-step factors;
- `session_version`, `last_login_at`;
- `is_active`. From T3 it means only "an operator switched this login off".

**New on the account:**
- `needs_password: bool`: the account was created by an invite and has no password yet;
- the `memberships` relationship (`cascade="all, delete-orphan"`, `passive_deletes=True`);
- the property `is_super_admin`.

**`User.role` becomes the platform role:**
- `UserRole` gains `member` in T2;
- in T8, `admin` and `viewer` are rewritten to `member` and leave the enum;
- the column is `native_enum=False` with no CHECK constraint, so this is a data change only.

**`User.tenant_id`:**
- still written for new users until T6, and not read after T4;
- in T8 it is set to NULL for everyone and unmapped. The column stays in existing databases: SQLite can't drop a foreign-key column.
- Nulling it also stops its `ON DELETE CASCADE` from ever deleting a shared account.

**`User.invite_sent_at` and `User.invite_failed`** move to `Membership` in T6 and are unmapped in T8.

### Migration

The new columns come in `run_migrations` (`backend/database.py`):

```python
_ensure_column(conn, "users", "needs_password", "BOOLEAN NOT NULL DEFAULT 0")
_ensure_column(conn, "audit_events", "actor_role", "VARCHAR(20)")
```

The data moves in `backend/services/membership_backfill.py`:
- `backfill(db) -> BackfillReport` is called from the lifespan in `backend/main.py`, after `call_tally.backfill`.
- It runs once, behind the `SystemSetting` flag `memberships_backfilled_v1`, in one transaction.

| Today | Becomes | Switches |
|---|---|---|
| `super_admin` | unchanged: an operator with **no membership** | – |
| `admin`: in each organisation, the oldest switched-on and accepted one; failing that, the oldest switched-on admin whose invite is still pending | **Owner** *(lead's call)* | full (forced) |
| any other `admin` | **Admin** | full (forced) |
| `viewer` | **Staff** | transcripts **on** and export **off** (as today), all departments |
| an account switched off (`users.is_active = 0`) | the same role mapping, with the membership switched off (`is_active = 0`) | as above |
| an invite not yet accepted (`invite_sent_at` set, or `invite_failed`) | `accepted_at = NULL`, the invite fields copied, and `users.needs_password = 1` | as above |

The steps:

1. `INSERT OR IGNORE INTO memberships … SELECT … FROM users WHERE tenant_id IS NOT NULL AND role IN ('admin','viewer')`. Accepted people get `accepted_at = created_at`.
2. Re-key live invite links to their organisation:

   ```sql
   UPDATE verification_codes
   SET target = CAST((SELECT tenant_id FROM users WHERE users.id = verification_codes.user_id) AS TEXT)
   WHERE purpose = 'invite' AND target IS NULL
   ```
3. In Python, promote the Owner of each organisation that has none, using the order in the table above.
4. If an organisation has no candidate, nobody is promoted. Making a viewer the Owner would widen a permission. Instead:
   - a `tenant.owner_missing` audit line is written, with that organisation's `tenant_id`;
   - a warning is logged;
   - the operator's Organisations list shows "Needs an owner" (`TenantOut.needs_owner`).
5. Write one `membership.backfilled` audit line (no organisation) with the counts, set the flag and commit.

**The Owner guarantee after migration:**
- Every organisation with someone who can run it today ends up with exactly one Owner.
- Organisations without such a person are listed for the operator to fix.
- From then on, the last-Owner guard stops any change from one active Owner to none.

**Safe to run twice:**
- The flag makes a second run do nothing.
- Each statement is also safe to repeat:
  - inserts are `INSERT OR IGNORE` on the unique `(user_id, tenant_id)`;
  - an Owner is promoted only where none exists;
  - links are re-keyed only where `target IS NULL`.
- One transaction means a crash halfway leaves nothing behind.

**Two later steps,** each behind its own flag in the same module:

- **v2** (`memberships_backfilled_v2`, T3): `UPDATE users SET is_active = 1 WHERE role IN ('admin','viewer')`.
  - These people's switch-off now lives on their membership, and their sessions were already revoked.
  - It runs only in the release that checks memberships at sign-in. A test proves that a switched-off person still can't sign in after it.
- **v3** (`memberships_cleanup_v3`, T8):
  - `users.tenant_id = NULL`;
  - `role = 'member'` for everyone who isn't a super admin;
  - the account's invite fields cleared.

## Enforcement

### The capability table: `backend/permissions.py`

This module is pure data and has no database access.

```python
class Cap(StrEnum):
    DASHBOARD_VIEW = "dashboard.view"; CALLS_VIEW = "calls.view"; CALLS_TRANSCRIPTS = "calls.transcripts"
    CALLS_EXPORT = "calls.export"; CALLS_MARK_RETURNED = "calls.mark_returned"
    SETTINGS_VIEW = "settings.view"; SETTINGS_RECEPTION = "settings.reception"
    SETTINGS_DEPARTMENTS = "settings.departments"; SETTINGS_HOURS = "settings.hours"
    SETTINGS_AI_NOTICE = "settings.ai_notice"
    KNOWLEDGE_VIEW = "knowledge.view"; KNOWLEDGE_EDIT = "knowledge.edit"
    MEMBERS_VIEW = "members.view"; MEMBERS_MANAGE = "members.manage"
    USAGE_VIEW = "usage.view"; SETUP_RUN = "setup.run"; AUDIT_VIEW = "audit.view"

@dataclass(frozen=True)
class Access:
    can_read_transcripts: bool
    can_export: bool
    departments: frozenset[str] | None

ROLE_RANK: dict[MemberRole, int]                 # staff 1, manager 2, admin 3, owner 4
ROLE_CAPS: dict[MemberRole, frozenset[Cap]]
DEFAULT_ACCESS: dict[MemberRole, Access]
FULL_ACCESS_ROLES = frozenset({MemberRole.owner, MemberRole.admin})
LEGACY_ROLE = {MemberRole.owner: "admin", MemberRole.admin: "admin",
               MemberRole.manager: "viewer", MemberRole.staff: "viewer"}
TENANT_FIELD_CAPS: dict[str, Cap | None]         # every TenantUpdate field; None = operators only

def normalise_access(role: MemberRole, access: Access) -> Access
def effective_caps(role: MemberRole, access: Access) -> frozenset[Cap]
def can_grant(actor: MemberRole | None, role: MemberRole) -> bool    # None = operator
def can_manage(actor: MemberRole | None, target: MemberRole) -> bool
```

### The scope: `backend/services/scope.py`

```python
ORG_NOT_FOUND = "Organisation not found"
CHOOSE_ORGANISATION = "Choose an organisation"
NO_ORGANISATION = "You aren't part of an organisation"

@dataclass(frozen=True)
class OrgScope:
    user: User
    tenant: Tenant | None             # None: an operator's view across every organisation
    role: MemberRole | None           # None for operators
    caps: frozenset[Cap]
    departments: frozenset[str] | None
    membership_id: int | None
    # properties: tenant_id, is_operator, actor_role ("super_admin" or the role), zone (the organisation's
    # time zone; UTC across organisations)
    def can(self, cap: Cap) -> bool
    def require(self, cap: Cap) -> None   # 403 "Insufficient permissions"

def usable_memberships(db: Session, user: User) -> list[Membership]   # by organisation name
def has_usable_membership(db: Session, user: User) -> bool
def resolve_scope(db: Session, user: User, requested_tenant_id: int | None, *,
                  allow_platform: bool = False) -> OrgScope
def me_scope(db: Session, user: User, requested_tenant_id: int | None) -> OrgScope | None  # /auth/me only
```

What `resolve_scope` answers:

- **An operator:**
  - with no organisation named: a platform scope where `allow_platform` is set, otherwise 422 `CHOOSE_ORGANISATION` (as Knowledge does today);
  - an unknown id: 404;
  - an organisation that is switched off: allowed.
- **A member naming an organisation:** needs a usable membership there. Every other case answers 404 `ORG_NOT_FOUND`, so ids can't be probed. That covers: not a member, switched off, invite pending, organisation off.
- **A member naming no organisation:**
  - exactly one usable membership: that one. This keeps today's dashboard working until T5;
  - several: 422 `CHOOSE_ORGANISATION`;
  - none: 403 `NO_ORGANISATION`.
- **The `_org_gate(db, membership)` seam:** it does nothing today. A later project's per-organisation rules go here, for example "this organisation requires two-step sign-in".
- **A member without the capability:** 403. **A call outside their departments:** 404, like other organisations' calls.

`me_scope` never raises. It falls back to the first usable membership by name and says which one it chose.

### Dependencies: `backend/dependencies.py`

```python
def org_scope(*caps: Cap, allow_platform: bool = False) -> Callable[..., OrgScope]
def platform_operator(user: User = Depends(get_current_user)) -> User
def require_role(roles: list[str]) -> Callable[..., User]   # DEPRECATED compatibility shim, T3 to T8
```

**`org_scope`** declares `tenant_id: int | None = None`:
- it binds to the path when the route has `{tenant_id}`, and to the query string otherwise; FastAPI works this out by name;
- it calls `resolve_scope`, checks each capability it was given, and sets `request.state.user_id` for per-person rate limits.

**`platform_operator`** replaces `require_role(SUPER_ADMIN_ONLY)`.

**The `require_role` shim** (from T3) puts all ~90 existing routes onto memberships at once, so each route can then move to `org_scope(Cap…)` separately:
- `super_admin` checks `user.is_super_admin`;
- for anyone else, it resolves the scope from the path or query `tenant_id`, then checks `LEGACY_ROLE[scope.role]` against the listed roles;
- `tests/test_no_legacy_guards.py` counts `require_role(` and fails if the count goes up. It reaches 0 in T8, when the shim and `ALL_ROLES`/`ADMIN_ROLES` are deleted.

**Sign-in checks (T3):**
- `authenticate_token` stops checking `user.tenant` (`dependencies.py:34`). It now requires `user.is_super_admin or has_usable_membership(db, user)`.
- `sign_in.blocked_reason` does the same; the reason `"no_organisation"` replaces `"inactive_organisation"`.

### Route mapping (T4)

| Route | Guard |
|---|---|
| `/api/metrics`, `/api/board`, `/api/dashboard`, `/api/dashboard/status`, `/api/live-calls`, `/api/events/calls` | `org_scope(Cap.DASHBOARD_VIEW, allow_platform=True)` |
| `/api/call-logs`, `/api/call-logs/messages`, `/api/call-logs/{call_id}` | `org_scope(Cap.CALLS_VIEW, allow_platform=True)` |
| `/api/call-logs/export` | `org_scope(Cap.CALLS_EXPORT, allow_platform=True)` |
| `POST` and `DELETE /api/call-logs/{call_id}/returned` | `org_scope(Cap.CALLS_MARK_RETURNED)` |
| `GET /api/tenants/{tenant_id}`, `GET …/ai-notice` | `Cap.SETTINGS_VIEW` |
| `PUT /api/tenants/{tenant_id}` | `Cap.SETTINGS_VIEW`, then per field (below) |
| `POST …/ai-notice/preview` | `Cap.SETTINGS_AI_NOTICE` |
| `POST …/test-pbx`, `POST …/test-smtp` | `Cap.SETTINGS_RECEPTION` |
| `GET /api/voices/{voice_name}/preview` | `org_scope(Cap.SETTINGS_RECEPTION, allow_platform=True)`. Operators preview voices too, and the dashboard plays the sample from a URL that names no organisation. |
| `GET …/setup`, `…/test-calls` (all three) | `Cap.SETUP_RUN` |
| `/api/knowledge` reads, and `POST /api/knowledge/ask` | `Cap.KNOWLEDGE_VIEW` |
| `/api/knowledge` writes | `Cap.KNOWLEDGE_EDIT` |
| `GET /api/usage` | `Cap.USAGE_VIEW`. No platform scope: operators get 422, as today. |
| `GET /api/audit-events` | `org_scope(Cap.AUDIT_VIEW, allow_platform=True)` |
| `/api/tenants/{tenant_id}/members…` (T6) | `Cap.MEMBERS_VIEW` / `Cap.MEMBERS_MANAGE` |
| `GET /api/voices` | signed in |
| `GET`/`POST /api/tenants`, `DELETE /api/tenants/{tenant_id}`, `…/clear-history`, `…/remove`, `/api/system/*`, `/api/users*` (T6) | `platform_operator` |

Code that goes with the hand-rolled checks:
- `CallLogFilters.tenant_id`, and the `tenant_id` parameter of `call_log_filters`. The scope now owns that parameter.
- `get_tenant_in_scope` (`backend/routers/tenants.py`).
- The `Scope` class in `backend/routers/knowledge.py`.

**Reception settings by field:** `PUT /api/tenants/{tenant_id}` checks only the fields whose value **actually changes**.
- Each changed field must map, through `TENANT_FIELD_CAPS`, to a capability the scope holds.
- A field that isn't in the map is refused (fail closed). A test checks that every `TenantUpdate` field is in it.
- The current form sends every field, so this keeps it working.
- The mapping:
  - `department_extensions`, `department_options` and `ai_fallback_extension`: `settings.departments`;
  - `opening_hours`: `settings.hours`;
  - `ai_notice_template`: `settings.ai_notice`;
  - `SUPER_ADMIN_TENANT_FIELDS`: operators only;
  - everything else: `settings.reception`.

## Which organisation a request is for

**Decision:** the `tenant_id` query parameter, or the `{tenant_id}` path where a route already has one. It is resolved on every request.

**In the dashboard:**
- each browser tab remembers its active organisation;
- the API client adds `tenant_id` to every `/api/*` and `/auth/*` request made by a member;
- operators keep choosing an organisation on each page, as today.

**Why:**
- super admins already use `tenant_id` on almost every route;
- `EventSource` and download links can't send headers, but they can carry a query parameter;
- because every request names its organisation, two tabs never collide, and every save is checked against the organisation on screen;
- the server keeps no state about it;
- the later customer workspace can move the organisation into the dashboard's own address (`/o/:tenantId/…`) without changing the API.

**Ruled out:**
- a server session, cookie or token claim: these collide across tabs, go stale, and leave writes resting on hidden state;
- an `X-Organisation` header: the query parameter would be needed anyway for the live stream and downloads.

## Department scoping

A call belongs to a department in two ways:
- the department is named in `transfer_attempts` (calls since v1.0.x);
- or the call was put through to that department's extension (older calls, mapped through the organisation's current `department_extensions`).

In `backend/services/call_service.py`:

```python
def department_clause(tenant: Tenant, departments: frozenset[str]) -> ColumnElement[bool]
    # EXISTS (json_each(call_logs.transfer_attempts) WHERE json_extract(value, '$.department') IN names)
    #   OR transferred_to_extension IN (the extensions of those names)
def scoped_query(scope: OrgScope, filters: CallLogFilters) -> Select   # organisation, departments, filters; dates in scope.zone
def get_call_log(db: Session, scope: OrgScope, call_id: int) -> CallLog   # 404 outside the scope
def compute_metrics(db: Session, scope: OrgScope, active_calls: int) -> dict
```

What a department-limited person sees:

| Where | What they get |
|---|---|
| Call list, call detail, messages, export, mark returned | only their departments' calls; any other call is 404 |
| `/api/metrics` | counts from their calls; live calls from theirs only |
| `/api/dashboard` stats | built from their calls: `build_stats(db, tenants, period, viewer_zone, *, departments=None)` in `backend/services/dashboard_stats.py` reads `CallLog` through `_call_rows()` and `_call_crumbs()`, not the tally *(lead's call: history stops at retention)* |
| Board row (`build_board(db, scope)`) | calls today, call times, last call and AI problems from their calls; `failed_emails_24h` is `None` (hidden) |
| Server status panel | hidden: `server_status_visible = False` |
| Live calls and the live stream | only calls whose current department is theirs |

How the department-limited stats are built:
- `_call_rows()` and `_call_crumbs()` read test-free calls in the period.
- They put each call in its local hour with `call_tally.local_slot` and `call_tally.is_after_hours`, and count it with `call_tally.breakdown_keys` (made public).
- They produce the same rows as the tally query, so the rest of `build_stats` is unchanged.

Calls with no department show only to people who see every department *(lead's call)*. The call logs page says so for department-limited people.

**The live calls registry** (`backend/services/live_calls.py`):
- `subscribe(tenant_id, departments)` and `active(tenant_id, departments=None)`.
- `_publish` forwards a `call_update` only when `call["department"]` is one of the subscriber's departments.
- Each subscription keeps a `seen` set:
  - `call_ended` goes only to subscribers that were sent the call;
  - a seen call that moves to another department gets a `call_ended`.

## Re-checking access, and the live calls stream

**On every request:**
- the session is checked against the database, as today;
- then `resolve_scope` reads the membership in one indexed query;
- nothing about scope is cached in memory, and the token holds no role or organisation;
- so a change of role, switches or status applies on the next request, and no sessions need revoking.

**On the live calls stream** (`backend/routers/dashboard.py`):
- `_stream_scope` resolves the scope when the stream opens, using a short-lived database session. It keeps plain values: the key `(tenant_id, departments, has DASHBOARD_VIEW)`.
- `scope_checker(app, token, requested_tenant_id, key)` replaces `session_checker`. It runs `authenticate_token` and `resolve_scope` again, and ends the stream if the key has changed. The browser then reconnects with the new scope.
- **Fix:** `sse_events` re-checks today only when a keepalive times out (`dashboard.py:137-145`), so a busy stream is never re-checked. It must re-check whenever `monotonic() - last_check >= keepalive_seconds`, after events too.

## The last-Owner guard

In `backend/services/memberships.py`:

```python
LAST_OWNER = "Every organisation needs an owner. Make someone else an owner first."

def active_owner_count(db: Session, tenant_id: int) -> int
    # Owner memberships that are switched on and accepted, on active accounts. Whether the organisation is on
    # doesn't matter.

@contextmanager
def owner_guard(db: Session, tenant_id: int) -> Iterator[None]
    # before = active_owner_count(); yield; db.flush(); after = active_owner_count()
    # if before > 0 and after == 0: raise HTTPException(409, LAST_OWNER)
```

**Where it applies:**
- demoting an Owner;
- switching an Owner's membership off;
- removing an Owner;
- an operator switching an account off, checked for each organisation that account owns.

**Two simultaneous demotions:** the "after" count runs after the flush, while the transaction holds the database's write lock, so both can't pass. This is the pattern `services/test_calls.py` uses for its hourly limit.

**New organisations:** an organisation can start with no Owner. `TenantCreate.owner` then invites the first one. The guard refuses only a change from at least one active Owner to none.

## Invites

**The invite is the pending membership.** It carries:
- the role, the three switches and the departments, all chosen at invite time;
- `created_by_id`, `invite_sent_at` and `invite_failed`;
- `accepted_at = NULL`.

**The link's token** stays in `verification_codes`:
- `purpose="invite"`, with **`target = str(tenant_id)`**, so a person can hold one live link per organisation;
- `_make_room(db, user, purpose, target=None)` and `issue_link(db, user, purpose, ttl, *, target=None)` take the target into account;
- `verify_link` loads every row for `(user_id, purpose)` and compares digests in constant time;
- the token format is unchanged, so existing links keep working *(lead's call)*. The migration re-keys them.

**Schemas** (`backend/schemas/member.py`, and `InviteAccept` in `backend/schemas/user.py`):

```python
class MemberInvite(BaseModel):    # email, full_name, role: MemberRole, can_read_transcripts: bool | None,
                                  # can_export: bool | None, departments: list[str] | None, phone,
                                  # invite: bool = True, password: str | None
class MemberUpdate(BaseModel):    # role, can_read_transcripts, can_export, departments, is_active (all optional)
class MemberAccountUpdate(BaseModel):  # full_name, email, phone, password (all optional)
class MemberOut(BaseModel):       # user_id, tenant_id, email, full_name, phone, role, can_read_transcripts,
                                  # can_export, departments, is_active, account_active, two_step_enabled,
                                  # invite_status, shared_account, created_at, last_login_at,
                                  # can_manage, can_edit_account
class InvitePreviewOut(BaseModel):  # organisation, email, needs_password
class InviteAccept(BaseModel):    # token, password: str | None
class FirstOwner(BaseModel):      # email, full_name, invite: bool = True, password: str | None  (TenantCreate.owner)
```

**Routes** (`backend/routers/members.py`, prefix `/api/tenants/{tenant_id}/members`):

| Route | Does |
|---|---|
| `GET ""` | lists members, including pending invites and switched-off people (`members.view`) |
| `POST ""` | invites or adds someone (`members.manage`, `can_grant`) |
| `GET /{user_id}` | one member (`members.view`) |
| `PUT /{user_id}` | role, switches, departments, on or off: a partial update, the house convention |
| `DELETE /{user_id}` | removes the membership |
| `POST /{user_id}/invite` | resends the invite (pending memberships only) |
| `PUT /{user_id}/account` | name, email, phone, password: account stewards only |
| `POST /{user_id}/two-step/reset` | account stewards only |

**The service** (`backend/services/memberships.py`):

```python
def add_member(db, scope, background, spec: MemberInvite) -> Membership
def update_member(db, scope, membership, changes: MemberUpdate, request) -> Membership
def remove_member(db, scope, membership, request) -> None
def resend_invite(db, scope, membership, background, request) -> Membership
def accept_invite(db, token: str, password: str | None, request) -> Membership
def account_steward(db, scope, target: User) -> bool
def withdraw_invites(db, user: User) -> None
def find_member(db, tenant_id: int, user_id: int) -> Membership   # 404
```

**How each case works:**

- **A new email:**
  - creates `User(role=member, needs_password=invite)` and the membership;
  - with `invite`, the membership is pending and the link is emailed;
  - with a password set now, it is accepted at once.
- **An email that already has an account:**
  - creates a pending membership and emails the link ("You've been added to {organisation}");
  - **never** sets or changes that account's password. Sending a password answers 409 "This person already has a Keevah account. Send an invite instead.";
  - a super admin's email answers 422;
  - an existing membership answers 409, or "Already invited; resend instead";
  - an operator may add an existing account directly, as accepted.
- **Invites can't go out:** the existing 503 applies, unless an operator adds the person directly.
- **Resend:** issues a new link for that membership, and the earlier link stops working. The one-minute wait is per person and organisation.
- **Preview** (`POST /auth/invite/preview {token}`):
  - answers `InvitePreviewOut`;
  - is rate-limited with `CODE_LIMIT`;
  - never spends the link.
- **Accept** (`POST /auth/invite/accept {token, password?}`):
  1. Finds the membership from `row.target`.
  2. Checks the account and the organisation are on. It does **not** use `blocked_reason`, which from T3 refuses a person whose only membership is pending.
  3. If `needs_password`: a strong password is required; the password is then set, `needs_password` cleared and sessions revoked, as today.
  4. If the account already has a password: a password in the request answers 422.
  5. The link is spent first, in one statement. Then `accepted_at` is set, the invite fields are cleared, and `user.invite_accepted` is audited.
- **`deliver()`** (`backend/routers/invites.py`):
  - names the organisation from `row.target`, not `user.tenant`;
  - a failed send marks `invite_failed` on the membership.
- **`withdraw_invites(db, user)`** runs when the account's email changes or the account is switched off. Every pending link stops working and shows as failed.
- **Password reset** (`backend/routers/password_reset.py`) clears `needs_password` and no longer cancels invites. Pending links then simply accept.
- **Removing a pending membership:** if the invite created the account and the account has no other membership, the account goes too.
- **New organisations:**
  - `TenantCreate.owner: FirstOwner | None = None` invites the first Owner;
  - `TenantOut.needs_owner: bool` flags an organisation with no active Owner.

**Account stewards:**
- `account_steward(db, scope, target)` is true for an operator.
- For anyone else, all of these must hold:
  - the actor has `members.manage`;
  - the actor can manage the target's role;
  - the target isn't the actor, and isn't an operator;
  - the target has **no** membership, in any state, in another organisation.
- `MemberOut.shared_account` lets the page explain why the account fields are locked, without naming the other organisations.

**`/api/users` after T6** (operators only):
- lists every account, with how many organisations each belongs to;
- creates super admins;
- edits an account;
- switches an account off everywhere (`owner_guard` for each organisation it owns);
- resets two-step sign-in.

`POST /api/users/{user_id}/invite` moves to the members routes.

## Audit

In `backend/services/audit_service.py`:

```python
def record(db, action, *, tenant_id: int | None, actor=None, actor_role: str | None = None, request=None,
           outcome="success", subject=None, target_type=None, target_id=None, details=None) -> AuditEvent
def record_in(db, scope: OrgScope, action, *, request=None, **kw) -> AuditEvent  # tenant_id, actor, actor_role from the scope
def org_view_clause(tenant_id: int) -> ColumnElement[bool]
```

**`tenant_id` must always be given.** The default from the actor (`_UNSET`) goes, so T4 fixes all ~72 call sites in one pass.
- Organisation actions use `record_in`.
- Account events pass `tenant_id=None` explicitly: sign-in, My account and password reset.

**The organisation's audit log** shows:
- its own lines (`tenant_id == T`);
- `auth.*` lines with no organisation whose `actor_id` or `subject` belongs to a **current** member of T *(lead's call)*.

Operators' events are never included.

**`AuditEvent.actor_role`** (`VARCHAR(20)`) records the actor's role at the time: `owner`, `admin`, `manager`, `staff`, `super_admin` or null. It is returned in `AuditEventOut`.

**Events.** They keep the `user.` prefix, so the audit page's category filter still works. Each carries the organisation's `tenant_id`, `target_type="user"` and the person's id:

| Event | Details |
|---|---|
| `user.invited` | email, role, access |
| `user.invite_resent`, `user.invite_failed`, `user.invite_accepted`, `user.invite_cancelled` | |
| `user.role_changed` | email, from, to |
| `user.access_changed` | email, `changes: {can_read_transcripts: [before, after], can_export: […], departments: […]}` |
| `user.deactivated`, `user.reactivated` | in that organisation |
| `user.removed` | |
| `user.updated`, `user.password_reset`, `user.two_step_reset` | the existing events, for stewards |
| `tenant.owner_missing` | written by the migration |
| `membership.backfilled` | no organisation; counts only |

## The dashboard (frontend)

### What `/auth/me` returns

`GET /auth/me?tenant_id=` (`backend/schemas/auth.py`, `backend/routers/auth.py` `me(tenant_id)`, `me_response(user, scope)`):

```ts
type MemberRole = "owner" | "admin" | "manager" | "staff";
interface MembershipSummary { tenant_id: number; tenant_name: string; role: MemberRole; time_zone: string }
interface ActiveOrganisation extends MembershipSummary { capabilities: Capability[]; departments: string[] | null }
interface Me {
  id: number; email: string; full_name: string; phone: string | null;
  is_super_admin: boolean;
  memberships: MembershipSummary[];   // usable only, by name; [] for operators
  active: ActiveOrganisation | null;  // the requested organisation if usable, else the first; null for operators
                                      // unless they name one
  time_zone: string;                  // the active organisation's; UTC otherwise
  /** @deprecated until T8 */ role: Role; tenant_id: number | null; tenant_name: string | null;
}
```

`backend/routers/account.py` keeps returning this shape for its own routes.

### Plumbing

- **`src/auth/active-org.ts`** (new):
  - holds `getActiveOrgId()`, `setActiveOrgId(id)` and `withActiveOrg(url)`;
  - stores the active organisation in `sessionStorage` (one per tab), seeded from `localStorage` (the last one used);
  - is used for members only, and cleared at sign-out.
- **`src/lib/api.ts`:** `send()` adds `tenant_id` when the store is set and the request has none. A 403 raises a "scope changed" signal through `src/lib/session.ts`.
- **Live calls and export:** `use-live-calls.ts` opens `new EventSource(withActiveOrg("/api/events/calls"))` and reconnects when the organisation changes. `exportUrl` uses `withActiveOrg`.
- **`src/lib/capabilities.ts`** (new): the `Capability` type, `can(me, cap)`, `canAny(me, caps)` and `useCan()`. Operators pass every check.
- **`src/auth/guards.tsx`:** gains `RequireCap({ cap, children }: { cap: Capability | readonly Capability[]; children?: ReactNode })`, which passes on any one of the listed capabilities. `RequireRole` stays for operator-only routes and checks `is_super_admin`.

### Navigation and pages

**Routes** (`src/router.tsx`):
- `/call-logs` needs `calls.view`; `/audit` needs `audit.view`;
- `/settings` needs any of `settings.view`, `knowledge.view`, `members.view`, `usage.view` or `setup.run`, and each child route checks its own;
- new routes: `/settings/members` (with `/settings/users` redirecting to it) and `/settings/accounts` (operators).

**Navigation:**
- `nav.ts`: `NavItem` gets `cap?`, `superOnly?` and `membersOnly?` in place of `roles`.
- `AppSidebar.tsx` filters with them.
- In `SettingsLayout.tsx`, items carry a capability, and the organisation name comes from `me.active`.

**Reception settings:**
- In `settings-form.ts`, each entry in `SECTIONS` gets a capability:
  - Departments: `settings.departments`;
  - Opening hours: `settings.hours`;
  - the AI notice: `settings.ai_notice`;
  - the rest: `settings.reception`.
- A Manager sees only Departments and Opening hours.
- `buildPayload(values, me, saved)` sends only the fields of sections the person can edit.

**Call pages:**
- Export shows only with `calls.export`; the returned buttons only with `calls.mark_returned`.
- Without `calls.transcripts`, the call detail says the transcript is hidden (`CallLogDetail.transcripts_hidden`).
- Department-limited people see a line naming their departments.

**The organisation switcher** (`src/components/layout/OrganisationSwitcher.tsx`) replaces `OrgName` in `AppShell.tsx`. It is a menu with role badges for people in more than one organisation, and plain text otherwise. `switchOrganisation(id)`:
1. calls `setActiveOrgId`;
2. removes every cached query except `me`;
3. refreshes `me`;
4. opens `/`.

**The Members page** (`src/features/members/{MembersPage,MemberDialog,AccessFields,api}.tsx`):
- **Columns:** name and email, a role badge, an access summary ("Transcripts · Export · Sales, Support"), status (Active, Invited, Invite failed, Switched off) and last sign-in.
- **Row actions:** Edit, Resend, Switch off/on and Remove. They show only when `can_manage` is true.
- **The dialog:**
  - the role list offers only the roles the actor may grant;
  - the switches show for Manager and Staff only;
  - departments are picked from the organisation's departments, with an "All departments" toggle;
  - the account fields show only when `can_edit_account` is true.
- Operators reach it per organisation through the existing organisation picker.

**Accepting an invite:** `SetPasswordPage` becomes `src/features/login/AcceptInvitePage.tsx`.
1. It calls the preview first.
2. It then shows a password form, or a "Join {organisation}" button for an existing account.
3. If the person is signed in, it refreshes `me` and offers to switch to the organisation.

**Operator pages:**
- `src/features/users/UsersPage.tsx` becomes Settings → Platform → Accounts.
- The Organisations create dialog gains "First owner".

**Keeping `me` fresh:**
- No longer cached forever: `staleTime: 60_000` with `refetchOnWindowFocus: true`.
- Refreshed when:
  - the API answers 403, or 404 `Organisation not found`;
  - the live stream fails to reconnect;
  - an invite is accepted while signed in;
  - an operator edits organisations;
  - the person switches organisation.
- If `me.active.tenant_id` differs from the stored id, the store follows the server.

## How this carries the later projects

- **Operator console and customer workspace:**
  - operators aren't members: they use `platform_operator` and the operator scope;
  - the workspace uses `memberships` and the active organisation, which can later live in the dashboard's address (`/o/:tenantId/…`) with no API change.
- **Branding:** fields on the organisation, edited under a future `settings.branding` capability. The active organisation decides what is shown.
- **Plans and limits:** fields on the organisation; `org.billing` is reserved for Owners.
- **Per-organisation security:** rules run in `_org_gate` inside `resolve_scope`, so they apply per organisation, not at sign-in. `org.security` is reserved for Owners.
- **Data requests:**
  - a person's own data belongs to the account;
  - an organisation's data comes under `org.data_requests`, reserved for Owners;
  - erasing an account must go through the last-Owner guard.
- **The organisation's own sign-in pages:** they sign in to the same single account, with an email unique across the platform, and open that organisation as the active one.

## Risks and how they're handled

| Risk | Mitigation | Step |
|---|---|---|
| A switched-off organisation must block only that membership. | The check moves from `authenticate_token` (`dependencies.py:34`) and `blocked_reason` (`sign_in.py:95`) into `resolve_scope`. Sign-in still needs one usable membership. Switching the organisation back on restores access with no data change. `invites.accept_invite` stops using `blocked_reason`. | T3 |
| Erasing an organisation would cascade through `users.tenant_id` and delete shared accounts. | `org_erasure.remove`: (1) deletes sole-member accounts explicitly (no membership elsewhere; not operators); (2) sets `users.tenant_id = NULL` for any other account; (3) lets memberships cascade. It reports `erased["users"]` (accounts deleted) and `erased["memberships"]`. `test_org_erasure` already finds every model with a `tenant_id`. | T2 |
| The two-step policy is keyed on role (`security_policy.requires_two_step`), and new Owners and Admins have `role=member`. | It becomes `requires_two_step(db, policy, user)`: an operator, or any switched-on Owner or Admin membership. Callers in `sign_in.next_step`, `auth.refresh` and `account` are updated. | T3 |
| Notifications choose super admins by role (`notifications/__init__.py:48`, `system_status.py:186`). | `super_admin` survives T8. The query moves into `backend/services/operators.py: active_operators_query()`. | T8 |
| One organisation's admin takes over a shared account. | The account steward rule, plus `MemberOut.shared_account`. | T6 |
| Two Owners demote each other at the same moment. | `owner_guard` counts after the flush, under the write lock. | T2, T6 |
| A busy live stream never re-checks access. | Re-check on a clock, after events as well as on keepalive. | T4 |
| Cached data from the previous organisation after switching. | The switcher clears every query except `me`. The API enforces either way. | T5 |
| A department is renamed. | Memberships keep the old name, which still matches older calls by name. The Members page flags unknown names. No automatic rewrite, which could widen access. | T7 |
| Tests stop authenticating once memberships are checked. | The `engine` fixture runs `create_all` only, never the migration, so `make_user` must write memberships from T2 (below). `tests/test_models.py` builds `User(` directly. The frontend's Me in `src/test/render.tsx` changes shape. | T2, T5 |

## Tests

**The matrix test comes first** (T1) and is updated in every step. It lives in `tests/test_permission_matrix.py` and is written as data:

```python
ALLOW, DENY, HIDDEN = "allow", "deny", "hidden"   # status not in {401, 403, 404} | 403 | 404
PEOPLE = ("super_admin", "owner", "admin", "manager", "staff", "staff_limited", "outsider")
# T1 (today): ("super_admin", "admin", "viewer", "outsider")

@dataclass(frozen=True)
class Row:
    method: str
    path: str                  # FastAPI template, e.g. "/api/call-logs/{call_id}"
    expect: dict[str, str]     # person -> ALLOW | DENY | HIDDEN
    body: dict | None = None

ROWS: list[Row] = [...]        # one per (method, path)
```

**The `world` fixture** (in `tests/conftest.py`) fills every path parameter with real ids:
- tenant A, with billing and support departments, and tenant B;
- a billing call (extension 1001), a support call and a voicemail;
- a knowledge note, a test call and a member.

**How the people behave:**
- `outsider` is an admin of tenant B naming tenant A.
- `staff_limited` sees only `["support"]`.
- Writes send the CSRF header. For people who are allowed, an empty body simply answers 422.

**The route check:** `test_every_api_route_is_in_the_matrix` compares `{(method, route.path)}` for every `APIRoute` under `/api/` with `ROWS`, so a new route without a row fails.

How the expected table changes:

| Step | Change |
|---|---|
| T1 | Today's behaviour. The outsider appears only on routes with ids in the path (404 today). |
| T3 | Owner, Manager, Staff and staff_limited columns are added, matching the legacy mapping. Outsider rows on query-scoped routes expect 404. |
| T4 | Managers get their capabilities. Staff may mark returned. Export is denied to Staff and allowed to Managers. staff_limited gets 404 on other departments' calls. |
| T6 | `/api/users` becomes operators only. The members routes are added. |

**Other backend tests:**

| File | Covers |
|---|---|
| `tests/test_permissions.py` | `effective_caps`, `normalise_access`, `can_grant` and `can_manage` against literal tables |
| `tests/test_membership_backfill.py` | data in the old shape; run twice; Owners chosen; Owner missing; pending invites; links re-keyed; operators untouched; v2 doesn't let a switched-off person sign in |
| `tests/test_scope.py` | every branch of `resolve_scope` and `me_scope` |
| `tests/test_department_scope.py` | list, detail, export, messages, metrics, dashboard, board, live calls, the live stream |
| `tests/test_sse_scope.py` | a busy stream is re-checked; revoking access ends the stream |
| `tests/test_members_router.py` | the grant table, peers, self, the Owner race, stewards, switch normalisation, department checks |
| `tests/test_invites.py` (extended) | existing accounts; two organisations' links side by side; an existing link from before the upgrade |
| `tests/test_org_erasure.py` (extended) | a shared account survives |
| `tests/test_audit.py` (extended) | explicit `tenant_id`, `actor_role`, members' sign-in events |
| `tests/test_no_legacy_guards.py` | the `require_role` count ratchet |

**Fixtures** (`tests/conftest.py`):
- `make_user(db, email, role, tenant)` turns `admin` into a Membership(admin) and `viewer` into a Membership(staff, transcripts on, export off).
- New `make_member(db, tenant, email, role, **access)`.
- New fixtures `owner`, `manager`, `staff`, `staff_limited` and `outsider`, each with a client.

**Frontend** (vitest and MSW), tests for:
- `RequireCap`;
- navigation filtering;
- the switcher;
- `api` adding `tenant_id` (and not for operators);
- a Manager's settings sections;
- hidden transcripts and export;
- the Members page;
- the accept page.

## Build sequence

Each task can be tested on its own. Every push to master gets a version tag and release notes.

**T1: pin today's matrix** (Victor). Deployable alone; it is tests only.
- Creates `tests/test_permission_matrix.py` and the `world` fixture.

**T2: membership data and migration** (Felix). Deployable alone; nothing visible changes.
- Creates `backend/models/membership.py` and `backend/services/membership_backfill.py`.
- Starts `backend/services/memberships.py` with `active_owner_count`, `owner_guard` and `legacy_member_role`.
- Changes `models/__init__.py` and `models/user.py` (`memberships`, `needs_password`, `is_super_admin`, `UserRole.member`).
- Changes `database.py` and `main.py`.
- Changes `routers/users.py`:
  - creating and editing a user also writes the membership (admin to admin, viewer to staff);
  - the first admin of an organisation with no Owner becomes Owner;
  - `owner_guard` applies to demotion and switching off.
- Changes `routers/invites.py` (accepting sets `accepted_at`) and `services/org_erasure.py`.
- Tests: the backfill tests, the `conftest` fixtures, and the shared-account erasure case.

**T3: one access check, the scope, and the compatibility shim** (Felix). Deployable alone; existing data behaves as before.
- Creates `backend/permissions.py` and `backend/services/scope.py`.
- Changes `dependencies.py`: `org_scope`, `platform_operator`, the `require_role` shim and `authenticate_token`.
- Changes `services/sign_in.py`, the accept check in `routers/invites.py`, and `services/security_policy.py` with its callers.
- Adds the v2 backfill step.
- Tests: `test_permissions.py`, `test_scope.py` and `test_no_legacy_guards.py`, plus the matrix's new columns.

**T4: routes onto the scope; departments, switches, audit** (Felix, Victor). Deployable alone. For people in one organisation, the only change is that Staff can mark messages returned.
- Changes `services/call_service.py`, `routers/call_logs.py` and `routers/dashboard.py`.
- Changes `services/board.py`, `services/dashboard_stats.py`, `services/call_tally.py` and `services/live_calls.py`.
- Changes `routers/knowledge.py`, `routers/usage.py`, `routers/audit.py`, `routers/tenants.py`, `routers/test_calls.py`, `services/test_calls.py` and `routers/voices.py`.
- Changes `services/local_time.py` (to `scope.zone`).
- Changes `services/audit_service.py`, `models/audit.py`, `schemas/audit.py` and `schemas/call_log.py`.
- Updates every `record(` call site.
- Tests: department scoping, the live stream, the matrix update and the audit additions.

**T5: `/auth/me` v2 and capabilities in the dashboard** (Felix for `me`, Ava for the dashboard). Deployable alone; the switcher shows only for people in more than one organisation.
- Backend: `schemas/auth.py`, `routers/auth.py` and `routers/account.py`.
- Frontend:
  - `types/api.ts`, `auth/active-org.ts`, `auth/auth.tsx`, `lib/api.ts`, `lib/session.ts` and `lib/capabilities.ts`;
  - `auth/guards.tsx` and `router.tsx`;
  - `components/layout/{nav.ts, AppSidebar.tsx, AppShell.tsx, OrganisationSwitcher.tsx}`;
  - `features/settings/{SettingsLayout.tsx, settings-form.ts, SettingsPage.tsx}`;
  - `features/call-logs/*`, `features/dashboard/use-live-calls.ts` and `test/render.tsx`.

**T6: the members API, invites v2, the grant rules, stewards and the last Owner** (Felix). Ships with T7: it narrows `/api/users` to operators, which the old Users page relies on.
- Creates `routers/members.py` and `schemas/member.py`, and fills in `services/memberships.py`.
- Changes `services/verification_codes.py`, `routers/invites.py`, `routers/users.py` and `routers/password_reset.py`.
- Changes `routers/tenants.py` and `schemas/tenant.py` (`TenantCreate.owner`, `TenantOut.needs_owner`), and `main.py`.
- Tests: the members routes, invites and the matrix rows.

**T7: the Members page, the accept page, operator accounts** (Ava). Ships with T6.
- Creates `features/members/*` and `features/login/AcceptInvitePage.tsx`.
- Turns `features/users/UsersPage.tsx` into Accounts.
- Adds the first Owner to the Organisations create dialog, plus the new routes and redirects.
- Adds tests for each.

**T8: clean-up and documentation** (Felix, Archie). Deployable alone, once R3 has started at least once.
- Runs the v3 backfill step.
- `models/user.py`: drops the `tenant_id`, `tenant` and invite field mappings. `UserRole` becomes `{super_admin, member}`.
- Deletes the `require_role` shim and `ALL_ROLES`/`ADMIN_ROLES`.
- Adds `services/operators.py`, used by `notifications` and `system_status`.
- Removes the deprecated `MeResponse` fields, and `src/lib/roles.ts` in the dashboard.
- Updates `docs/admin-and-settings.md` (§1 roles, §4 the matrix), `CHANGELOG.md` and `README.md`.

**Release groups:**

| Release | Steps | Note |
|---|---|---|
| R1 | T1–T3 | |
| R2 | T4–T5 | |
| R3 | T6–T7 | must ship together |
| R4 | T8 | |

## Constraints

- Migrations stay hand-written: `create_all` and `_ensure_column`, plus flagged backfills like `call_tally.backfill`. No Alembic.
- Tests:
  - pytest with in-memory SQLite, fake SMTP and no network;
  - vitest and MSW for the dashboard.
- House rules from DESIGN.md. Copy is British English and plain words. No new frontend dependencies.
- Nothing is pushed or merged without the owner's say-so. Implementers commit each task; the lead reviews before anything is pushed.

## Left to the builder

- The exact wording of messages, emails and page copy, in the house voice.
- The layout of the Members page, its dialog and the switcher.
- Whether the correlated `json_each` in `department_clause` needs `lateral()`. A test settles it.
- Bucketing the department-limited stats in SQL or in Python (Python is the default, reusing `call_tally`).
- Error codes alongside the plain messages, if the dashboard needs to tell 404s apart.

## Answers to the builder check (lead's calls)

A fresh builder read this document and asked seven questions. None changes what the owner gets; each is settled here so the plan doesn't guess.

1. **No second membership can exist before T6.** Nothing in R1 or R2 creates one:
   - the legacy `/api/users` create refuses an email that already exists (409, as today);
   - its update can't change `tenant_id`;
   - the operator's "add an existing account" arrives with the members API in T6.

   So from T2 to T6 every member has at most one membership. The single-membership default in `resolve_scope` keeps the legacy `/api/users` router and the old Users page working unchanged. They may keep reading `User.tenant_id`, which stays accurate because it equals the one membership's organisation. T6 and T7 ship together, after R2.
2. **Which record is authoritative between T2 and T6.**
   - From T3, **the membership is authoritative** for role, switched on or off, and invite state, because `authenticate_token`, sign-in and `resolve_scope` read it.
   - Every legacy write in `routers/users.py`, `routers/invites.py` and `routers/password_reset.py` therefore writes the membership too, in the same transaction:
     - **create:** creates the membership (`admin` becomes Admin, or Owner if the organisation has none; `viewer` becomes Staff with transcripts on and export off);
     - **role change:** mirrors to the membership, with `owner_guard`;
     - **switch off, switch on and delete** (which deactivates): mirror to `Membership.is_active`, with `owner_guard`;
     - **invite sent, resent, failed, accepted or withdrawn** (email change): mirror to the membership's invite fields and `accepted_at`.
   - Email, name, phone and password stay on the account only.
   - A test asserts that, after each legacy write, the user row and the membership agree.
3. **No degraded multi-organisation experience in R1–R2.** That follows from 1, so no feature flag is needed. The 422 "Choose an organisation" path is reachable only after T6, by which time T5 has taught the dashboard to send `tenant_id`.
4. **A call's departments are every department it was offered to.**
   - That means every `transfer_attempts[].department`, plus the department of `transferred_to_extension`.
   - A call that tried Billing and then Support is visible to Billing-limited and Support-limited people alike, and counts once in each person's totals.
   - The live feed shows the department being tried at the moment. When the call ends, it appears under every department it was offered to.
   - The list and the live view can differ only while a call is in progress.
5. **An organisation left with no Owner** is fixed by the operator.
   - From T2, the operator creating or editing an admin in an organisation with no Owner makes that admin its Owner (the same rule as create).
   - From T6, the operator promotes or invites an Owner through the members routes.
   - Until then, the Organisations list flags "Needs an owner". No other endpoint is added.
6. **A switched-off admin can still become the Owner in the migration.**
   - Order of preference: the oldest switched-on, accepted admin; then the oldest pending one; then the oldest switched-off one.
   - If it's a switched-off admin, the Owner membership is created switched off, so switching them back on restores ownership.
   - `needs_owner` means "no *active* Owner", so the flag still shows until someone is active.
7. **Reception-settings fields keep today's split exactly.**
   - `TENANT_FIELD_CAPS` maps every field in `SUPER_ADMIN_TENANT_FIELDS` to `None` (operators only).
   - Every other `TenantUpdate` field maps to the capability named in "Who sees what". Nothing an Admin can change today becomes operators-only.
   - The T1 matrix pins today's behaviour, so any accidental tightening fails a test.

Left to the builder, with their notes: the exact name and shape of the legacy-role helper; a stale department name on a membership never blocks saving its other fields (show the warning only); a password reset by an organisation's admin revokes the person's sessions everywhere (today's behaviour, and the steward rule means the account belongs to that organisation alone).
