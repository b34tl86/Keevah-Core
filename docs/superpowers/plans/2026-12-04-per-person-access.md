# Per-Person Access (Contacts #61, Appointments #60) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Admins can give an individual member Contacts or Appointments access without changing their role. Contacts gets its own permissions, separate from dial-out. Operators can switch Appointments off for an organisation.

**Architecture:** A per-member `extra_caps` list is joined into `effective_caps`. New capabilities cover contacts and the appointments view, and contacts routes are re-guarded. A once-only backfill handles custom roles. `Tenant.appointments_enabled` and a `platform_defaults` system setting are enforced in `OrgScope.require` and in the booking config. The dashboard gets matching gates, an "Extra access" fieldset and operator checkboxes.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite), React with TanStack Query, Vitest and MSW.

**Spec:** `docs/superpowers/specs/2026-12-04-per-person-access-design.md`. Read it; it is binding.

## Global Constraints
- **Capability names, verbatim:** `contacts.view`, `contacts.edit`, `contacts.delete`, `appointments.view`.
  - **Labels:** "View contacts", "Add and edit contacts", "Merge and delete contacts", "View appointments".
  - **Groups:** the three contacts capabilities go in a new CAP_GROUPS group "Contacts". "View appointments" goes in the group that holds `appointments.manage`.
- **Grantable per person:** `PERSON_GRANTABLE = (contacts.view, contacts.edit, contacts.delete, appointments.view)`. Any other name gets 422.
- **Contacts edit or delete always includes view.** Whenever `contacts.edit` or `contacts.delete` is held, in a role or as an extra, `contacts.view` is stored too.
- **Built-in roles:** Manager, Receptionist and Staff get none of the four. Owner and Admin keep `frozenset(Cap)`.
- **Who may grant:** an actor may add or remove an extra only if their own effective capabilities include it. This is the existing `can_grant` subset rule. Operators may grant all four.
- **Columns:**
  - `memberships.extra_caps JSON NOT NULL DEFAULT '[]'`
  - `tenants.appointments_enabled BOOLEAN NOT NULL DEFAULT 1`
- **Platform defaults:** `SystemSetting` key `"platform_defaults"`, value `{"appointments_enabled": true}` by default. Served by `GET` and `PUT /api/system/platform-defaults`, for operators only. A change is audited as `platform.defaults_updated`.
- **Refusal message, verbatim:** "Appointments isn't turned on for this organisation." It comes with HTTP 403. It applies to every route needing `appointments.view` or `appointments.manage` when the organisation's switch is off, for operators too.
- **Audit:** an extras change goes on the existing `user.access_changed` line as `details.changes.extra_caps: [old_sorted_list, new_sorted_list]`.
- **Upgrade backfill flag:** `SystemSetting` key `"contacts_caps_backfilled_v1"`.
- **Tests:** follow `tests/test_permission_matrix.py`. Every route whose capability changes has its row updated in the same commit.
- **Containers and test directories:** no local Python. Backend tests run in the `keevah-py` container, with `/src` mapping to `G:/Projects/Keeva` (read-only). Each task uses its own test directory.
- **Commits:** stage explicit files only, and never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`. End each commit with the implementer's own `Co-Authored-By` line.

## Review Focus
1. **A department-limited Manager given `contacts.edit`:** they must be able to edit contacts but not set staff PINs or caller settings, and nothing department-scoped may widen. Test this in Task 2.
2. **An admin removing an extra they don't hold,** for example an admin of a custom role without `appointments.view`: they must be refused, and the extra must stay. Test this in Task 1.
3. **The organisation switch is turned off while a member has the Appointments page open:** the next API call returns 403 with the exact message, and booking on a live call is refused through `_setup`. Test this in Task 3.
4. **A member whose role is changed to Admin:** their extras are stored empty, and switching them back to a limited role doesn't revive stale extras. Test this in Task 1.
5. **An operator creating an organisation while the platform default is off:** the new organisation has `appointments_enabled` false unless the request says otherwise. Test this in Task 3.

---

### Task 1: Backend — per-person extra permissions

**Files:**
- `backend/permissions.py`: the new Caps, CAP_INFO, CAP_GROUPS "Contacts", `PERSON_GRANTABLE`, `Access.extra_caps`, `effective_caps`, and a helper `with_implied(caps) -> frozenset[Cap]` that adds `contacts.view` when edit or delete is held.
- `backend/models/membership.py`: the column and the `access` property.
- `backend/database.py`: the `_ensure_column` call.
- `backend/schemas/member.py`: `MemberInvite`, `MemberUpdate` and `MemberOut` get `extra_caps`.
- `backend/services/memberships.py`: validate, apply the subset rule, normalise, store, audit, and fill `member_out`.
- `frontend/src/lib/role-caps.json`: no change is expected here because built-ins don't change, but run the role-caps test.
- **Tests:** a new `tests/test_member_extras.py`, plus `tests/test_permissions.py`, which must be updated for the new Caps, groups and `effective_caps`.

**Interfaces produced:**
- `Access(can_read_transcripts, can_export, departments, extra_caps=frozenset())`.
- `effective_caps(role, access)`, which unions `extra_caps`.
- `PERSON_GRANTABLE`.
- `with_implied`.
- `MemberOut.extra_caps: list[str]`, sorted.
- `PUT /api/members/{user_id}` accepts `extra_caps`.

- [ ] **Step 1: Write failing tests:**
  - `test_extra_caps_join_effective_caps`
  - `test_extra_outside_grantable_is_422` (`calls.export` → 422)
  - `test_edit_implies_view`: `["contacts.edit"]` is stored as `["contacts.edit","contacts.view"]`.
  - `test_actor_cannot_grant_what_they_lack`: a custom admin-like role without `appointments.view` gets 403 both when adding it and when removing it.
  - `test_full_access_role_stores_no_extras`
  - `test_role_change_to_admin_clears_extras`
  - `test_extras_change_is_audited`, with `details.changes.extra_caps == [[], ["contacts.view"]]`.
  - `test_operator_can_grant_all_four`
  - `test_change_applies_on_next_request`: `/auth/me` capabilities include the extra right after the PUT.
- [ ] **Step 2: Run** the tests in `/pacc1` and expect failures:
  ```
  MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/access/ /pacc1/ && mkdir -p /pacc1/frontend/src/lib && rsync -a /src/.worktrees/access/frontend/src/lib/role-caps.json /pacc1/frontend/src/lib/ && cd /pacc1 && python -m pytest -q -p no:cacheprovider <tests>"
  ```
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and `tests/test_permissions.py tests/test_memberships.py tests/test_roles.py tests/test_scope.py tests/test_frontend_role_caps.py`. Expect them to pass.
- [ ] **Step 5: Commit** as `feat(members): give one person extra access without changing their role (#60, #61)`.

### Task 2: Backend — contacts permissions

**Consumes:** Task 1's Caps and `with_implied`.

**Files:**
- `backend/routers/contacts.py`: guards per the spec table.
- `backend/services/roles.py`: when a role is saved, its caps pass through `with_implied`.
- New `backend/services/contacts_caps_backfill.py` with `backfill(db) -> None`, called from `backend/main.py` after `role_service.backfill(db)`.
- **Tests:** `tests/test_permission_matrix.py` (the contacts rows), `tests/test_contacts_and_pins.py`, and a new `tests/test_contacts_caps_backfill.py`.

- [ ] **Step 1: Write failing tests:**
  - `test_contacts_view_only_can_list_not_edit`: GET 200; POST, PUT and DELETE 403.
  - `test_contacts_edit_can_add_edit_answer_suggestion_not_delete_or_merge`
  - `test_contacts_delete_can_merge_and_delete`
  - `test_contacts_caps_do_not_open_pins_or_caller_settings`: PUT `/staff-pins` and PUT `/caller-settings` are 403 for a Manager with all three contacts extras. GET `/caller-settings` is 403 too, since it stays under `dial_out.manage`.
  - `test_dial_out_manage_alone_no_longer_opens_contacts`: a custom role with only `dial_out.manage`, created after the backfill, gets 403 on GET contacts.
  - `test_backfill_grants_contacts_to_custom_roles_with_dial_out`
  - `test_backfill_runs_once`: the flag is set, and a second run changes nothing.
  - `test_role_save_adds_view_when_edit`
  - Update the matrix rows so ADMINS still pass and the outsider gets HIDDEN, and add a row for a contacts-extra persona if the matrix supports extras. Otherwise cover it in `test_contacts_and_pins.py`.
- [ ] **Step 2: Run** the tests in `/pacc2` and expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the matrix, roles and contacts tests. Expect them to pass.
- [ ] **Step 5: Commit** as `feat(contacts): their own permissions, apart from dialling out (#61)`.

### Task 3: Backend — Appointments view and the organisation switch

**Consumes:** Task 1's `appointments.view`.

**Files:**
- `backend/models/tenant.py`, `backend/database.py`.
- `backend/schemas/tenant.py`: `TenantUpdate`, `TenantOut`, `TenantCreate` (an optional `appointments_enabled: bool | None`), and `SUPER_ADMIN_TENANT_FIELDS`.
- `backend/permissions.py` (`TENANT_FIELD_CAPS`).
- `backend/routers/tenants.py`: when creating an organisation, apply the platform default.
- New `backend/services/platform_defaults.py` with:
  - `KEY = "platform_defaults"`
  - `class PlatformDefaults(BaseModel): appointments_enabled: bool = True`
  - `get(db) -> PlatformDefaults`
  - `save(db, value, actor) -> PlatformDefaults`
- `backend/routers/system.py`: `GET` and `PUT /api/system/platform-defaults` for operators, audited as `platform.defaults_updated` with `changes`.
- `backend/services/scope.py`: `OrgScope.require` refuses the two appointment caps with the verbatim 403 when `tenant.appointments_enabled` is false. Members' scope caps drop both caps in that case.
- `backend/routers/appointments.py`: the list route needs `appointments.view`.
- `backend/services/calendar/booking.py`: `telephony_config` returns None and `_setup` raises `BookingProblem("off", …)` when the switch is off.
- `backend/schemas/auth.py` and `backend/routers/auth.py`: `ActiveOrganisation.appointments_enabled: bool`.
- **Tests:** a new `tests/test_appointments_switch.py`, the appointment rows in `tests/test_permission_matrix.py`, and `tests/test_calendar_booking.py`.

- [ ] **Step 1: Write failing tests:**
  - `test_list_needs_appointments_view`: a Manager with `calls.view` gets 403, and with the extra gets 200.
  - `test_switch_off_refuses_with_message`: list, calendars and settings return 403 with the exact message, for an admin and for an operator.
  - `test_switch_off_no_booking_config`: the internal call config has `booking` None.
  - `test_switch_off_mid_call_refuses_book`: an internal book request after the switch is turned off is refused, as `_setup` refuses.
  - `test_switch_off_keeps_bookings_and_calendars`: they are still there and come back after turning the switch on.
  - `test_only_operators_change_switch`: an org admin's PUT tenant with `appointments_enabled` gets 403.
  - `test_switch_change_audited`
  - `test_platform_default_applies_to_new_org`: with the default false, a new organisation is false; with an explicit true in the request, it is true.
  - `test_platform_defaults_operator_only_and_audited`
  - `test_me_reports_appointments_enabled`
- [ ] **Step 2: Run** the tests in `/pacc3` and expect failures.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the new tests and the appointments, booking, matrix, tenants and auth tests. Then run the **full backend suite** once, about 16 minutes. Expect them all to pass.
- [ ] **Step 5: Commit** as `feat(appointments): a view permission and an on/off switch per organisation (#60)`.

### Task 4: Dashboard and docs

**Consumes:** the API shapes above. It can run in parallel with Tasks 1–3, because it touches only frontend and docs files and uses MSW handlers.

**Files:**
- `frontend/src/lib/capabilities.ts`, `frontend/src/types/api.ts`: `Member.extra_caps`, `MemberUpdate.extra_caps`, `ActiveOrganisation.appointments_enabled`, `Tenant.appointments_enabled` and `PlatformDefaults`.
- `features/members/AccessFields.tsx`, `MemberDialog.tsx`, `api.ts` (`effectiveCaps`, `accessSummary`) and `WhatTheyCanDo.tsx`.
- `features/contacts/ContactsPage.tsx` and `CallerSettingsCard` placement.
- `router.tsx`, `components/layout/nav.ts`, `features/settings/SettingsLayout.tsx`, `features/settings-search/index.ts` and `CallHandlingSection.tsx` links.
- `features/appointments/*`: the nav, `CallAppointments` gating and `call-logs/CallDetailSheet.tsx`.
- `features/settings/OrganisationSection.tsx` and `settings-form.ts`: an operator-only checkbox, "Appointments for this organisation".
- `features/platform/CalendarAppsPage.tsx`: the checkbox "New organisations get Appointments", using a new `platformDefaults` query and save in `features/appointments/api.ts`.
- `features/audit/describe.ts`: labels for `user.access_changed`, `platform.defaults_updated`, and the field labels `extra_caps` and `appointments_enabled`.
- **Docs:** `README.md` features, `CHANGELOG.md` [Unreleased] (Added and Changed; under Changed, say "Contacts now has its own permissions; Managers no longer see Appointments unless given View appointments"), and `docs/admin-and-settings.md` (the Contacts, Appointments and Members sections).
- **Tests:** next to each changed component.

- [ ] **Step 1: Write failing tests:**
  - **Extra access fieldset:**
    - it shows for Manager and is hidden for Admin;
    - it lists only capabilities the viewer holds;
    - ticking "Add and edit" also ticks "View";
    - it sends `extra_caps` only when changed.
  - **Member list:** the summary shows "Contacts: edit".
  - **Contacts page:**
    - with `contacts.view` only, no Add, Edit, Merge or Delete, and no suggestions buttons;
    - with `contacts.edit`, Add and Edit but not Delete or Merge;
    - no caller settings card without `dial_out.manage`.
  - **Navigation:** the Settings nav shows for a contacts-only member, and the Contacts route opens for them.
  - **Appointments:**
    - the nav is hidden without `appointments.view`;
    - the nav is hidden when `active.appointments_enabled` is false, even for an operator;
    - `CallAppointments` is not rendered without the capability.
  - **Operator checkboxes:** the organisation checkbox shows for operators only and sends `appointments_enabled`; the Calendar apps page saves the platform default.
  - **Audit:** `describe.test.ts` labels the new actions.
- [ ] **Step 2: Run** the tests with `npx vitest run <files>` (Node 24 at `/c/Users/nrivera/tools/node`) and expect failures.
- [ ] **Step 3: Implement,** following DESIGN.md (WCAG 2.2 AA).
- [ ] **Step 4: Run** `npx tsc -b --noEmit`, `npm run lint` and the full `npx vitest run`. Expect everything to pass except the known WaitingAudio Node 24 failure.
- [ ] **Step 5: Commit** as `feat(dashboard): extra access per person, contacts and appointments permissions, appointments switch; docs (#60, #61)`.
