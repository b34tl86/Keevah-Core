# Find, filter and sort, and the one-line staff directory (#53, #52; PR A of 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Departments, Staff directory and Members get a live find box, filters, sortable headings, "Showing X of Y" and Clear, kept for the visit. Staff get an email field, a PIN icon and a warning icon on each one-line row.

**Architecture:**
- `useTableControls` grows into `useListControls`, which adds filters, a count, Clear and `sessionStorage` persistence. Existing callers keep working.
- A shared `ListToolbar` and `SortHeader` render the controls.
- On the two in-form lists, find, filter and sort only change which field-array rows show and in what order, by index.
- The one backend change is `email` on a staff member.

**Tech Stack:** React, react-hook-form `useFieldArray`, shadcn `DropdownMenu` and `Checkbox`, vitest with MSW, FastAPI, Pydantic and pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-people-tables-design.md`. This plan covers its #52 and #53 sections; #51 is PR B.

## Global Constraints
- **Find box.** It narrows the list as you type, with no button.
  - Matching ignores case and accents, using NFC-normalised text and `localeCompare` / `toLocaleLowerCase`.
  - Arabic text must match.
  - It matches name, extension, department and email, plus role on Members.
- **Count line,** exactly: "Showing {visible} of {total}". It shows only while the find box or a filter is in use. The button next to it reads "Clear".
- **Sorting.** The heading is a `<button>` inside a `th`, or inside the column label for in-form lists.
  - The heading carries `aria-sort`, and an arrow shows the column in use.
  - The first click sorts by that column (names A first); the next click reverses it.
  - A polite live region says "Sorted by {column}, {A to Z | Z to A}".
- **Memory.** Find text, filters and sort are kept in `sessionStorage` under `ng:list:{page}:{tenantId}`, read and written inside try/catch. They survive editing a row and coming back during the visit.
- **In-form lists** (Staff directory and Departments):
  - Find, filter and sort never reorder the form's field array, so the saved order is unchanged.
  - Adding a row clears the find box and filters first.
  - A row with a validation error always shows, even when filtered out.
- **Staff email.** Optional. It's validated as an email address, at most 254 characters, and unique within the organisation ignoring case. The error reads "{email} is already used by {name}."
- **PIN icon.** It has screen-reader text "PIN set" or "No PIN". The PIN value is never sent to the browser.
- **Warning icon.** It sits on the person's line, with the warning text from `staffWarnings` as its accessible name and tooltip.
- **Filters,** exactly as in #53:
  - **Staff:** department, PIN set or not set, has email or no email, extension warnings.
  - **Departments:** transfer cold or warm, has a notes email, has its own waiting audio.
  - **Members:** role, access (transcripts, export, all departments or some), status (active, switched off, invited).
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.superpowers/`, `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.
- **Tests:**
  - **Backend:** `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/people/ /ppeople/ && mkdir -p /ppeople/frontend/src/lib && rsync -a /src/.worktrees/people/frontend/src/lib/role-caps.json /ppeople/frontend/src/lib/ && cd /ppeople && python -m pytest -q -p no:cacheprovider <files>"`
  - **Frontend:** in `frontend/`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run vitest, `npx tsc -b --noEmit` and `npm run lint`. Junction `frontend/node_modules` to `G:/Projects/Keeva/frontend/node_modules` if it's missing.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation".
  - **Bundle budget:** CI fails a build over 200 KB gzip of initial JS. Settings pages are lazy-loaded already, so keep new code inside them.

## Review Focus
1. **Edits while filtered.** Editing a visible row while the list is filtered or sorted must change that person, not the one at the same position in the unfiltered list. Test in Task 4.
2. **A hidden row with an error.** When Save fails because of a row the filter hides, that row must show so the error can be seen. Test in Task 4.
3. **Kept state across organisations.** It's keyed per organisation, so switching organisation doesn't apply one organisation's filters to another. Test in Task 2.
4. **The same email in different case.** "Ana@x.com" and "ana@x.com" clash in one organisation, but not across organisations. Test in Task 1.
5. **Arabic search.** Searching "محمد" finds "محمد علي", and searching "ali" finds "Ali". Test in Task 2.

---

### Task 1: Staff email (backend)

**Files:**
- Modify:
  - `backend/schemas/tenant.py`: `StaffMember.email: EmailStr | None = None`, at most 254 characters; `StaffEntry.email: str | None = None`; and `staff_directory_problem` checks email uniqueness, ignoring case.
  - `backend/routers/tenants.py`, where `_people` normalises staff: lower-case the domain and trim the address.
- Test: `tests/test_staff_email.py`.

**Interfaces:**
- Produces: `email` on each staff member in the tenant API, both in and out.

- [ ] **Step 1:** Write the failing tests:
  - save and read back an email;
  - an invalid address gives 422;
  - two people with "Ana@x.com" and "ana@x.com" give 422 "ana@x.com is already used by {name}." (match the exact copy from the Global Constraints);
  - the same address in two organisations is allowed;
  - the email appears in the organisation backup and export (staff are stored in `tenants.staff_directory` JSON, so assert it round-trips through the existing backup test helper);
  - no response anywhere contains a PIN hash.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `tests/test_staff_email.py`, plus the existing staff and tenant tests (`grep -l staff_directory tests/`). They should pass.
- [ ] **Step 5:** Commit: `feat(staff): an optional email address for each person, unique in the organisation (#52)`.

### Task 2: `useListControls`, `ListToolbar` and `SortHeader`

**Files:**
- Create:
  - `frontend/src/hooks/use-list-controls.ts`;
  - `frontend/src/components/common/ListToolbar.tsx`;
  - `frontend/src/components/common/SortHeader.tsx`.
- Modify: `frontend/src/hooks/use-table-controls.ts`, which becomes a thin wrapper over `useListControls` with no filters and no storage, so UsersPage, TenantsPage, ContactsPage and ByOrganisation stay unchanged.
- Test: `frontend/src/hooks/use-list-controls.test.ts` and `frontend/src/components/common/ListToolbar.test.tsx`.

**Interfaces:**
- Produces:
  - `useListControls<T, K extends string, F extends string>({ rows, searchText, sorters, initialSort, filters, storageKey })`:
    - `filters: Record<F, { label: string; options: Array<{ value: string; label: string; test: (row: T) => boolean }> }>`;
    - returns `{ query, setQuery, sort, toggleSort, ariaSort, active, setFilter(f: F, values: string[]), clear(), visible: T[], visibleIndexes: number[], total: number, filtering: boolean, sortAnnouncement: string }`.
  - Filter logic: options within one filter are combined with OR; separate filters are combined with AND.
  - `ListToolbar({ controls, searchLabel, filters })`: the find box, a "Filter" menu with checkbox groups (a sheet on phones isn't needed in PR A), the count line and Clear.
  - `SortHeader({ label, sortKey, controls })`.

- [ ] **Step 1:** Write the failing tests:
  - find ignores case and accents, and matches Arabic ("محمد" finds "محمد علي");
  - two options in one filter match either, and two filters must both match;
  - `visibleIndexes` maps back to the original rows;
  - the count line shows "Showing 2 of 5" only while filtering, and Clear resets everything;
  - the state is saved under the storage key and restored, and a different tenant's key doesn't apply;
  - `sessionStorage` throwing doesn't break the list;
  - `sortAnnouncement` reads "Sorted by Name, Z to A" after two clicks;
  - `SortHeader` has `aria-sort`;
  - the existing `useTableControls` tests still pass unchanged.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the new tests, plus `npx vitest run src/features/users src/features/tenants src/features/contacts src/features/dashboard`. They should pass.
- [ ] **Step 5:** Commit: `feat(lists): find, filters, sort and a kept view for long lists (#53)`.

### Task 3: Members with find, filter and sort

**Files:**
- Modify: `frontend/src/features/members/MembersPage.tsx`.
- Test: `frontend/src/features/members/MembersPage.test.tsx`.

**Interfaces:**
- Consumes: Task 2.
- Uses the storage key `members`, sort keys `name`, `email`, `role` and `status`, and the filters `role`, `access` and `status` from the Global Constraints.
- The existing default order (role, then name) is the initial sort.

- [ ] **Step 1:** Write the failing tests:
  - typing a role name finds those members;
  - the "Invited" status filter shows only invited people;
  - sorting by email reverses on the second click;
  - after "Switch off" on a filtered member, the find box and filters are still applied.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run `src/features/members`. It should pass.
- [ ] **Step 5:** Commit: `feat(members): find, filter and sort members (#53)`.

### Task 4: Staff directory, one line per person

**Files:**
- Modify:
  - `frontend/src/features/settings/StaffSection.tsx`;
  - `frontend/src/features/settings/settings-form.ts` (the staff row gains `email`, with the zod email check and the same uniqueness rule as the backend);
  - the tenant API type `StaffEntry`.
- Test: `frontend/src/features/settings/StaffSection.test.tsx`, or extend the existing settings tests.

**Interfaces:**
- Consumes:
  - Task 1's `email`;
  - Task 2's controls, with storage key `staff`, sort keys `name`, `extension`, `department` and `email`, and the filters `department`, `pin`, `email` and `warning`;
  - the existing `staffWarnings`, keyed by row.
- Rows render in `visibleIndexes` order. Each row keeps its real field-array index, so `staff.${index}.name` stays correct.

- [ ] **Step 1:** Write the failing tests:
  - with a filter showing only the third person, typing in the visible name field changes `staff.2.name`;
  - Save with a hidden invalid row shows that row and focuses its error;
  - "Add person" clears the find box and filters, then focuses the new row;
  - the PIN icon text reads "PIN set" or "No PIN";
  - a row with a shared extension has a warning icon whose name is the warning text;
  - the email field validates an address and its uniqueness;
  - the saved order sent to the API is unchanged after sorting by name.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
  - **Wide screens:** the one-line row is a grid. Name, extension, department, email, the PIN icon, the warning icon and remove sit on one line from 1024 px.
  - **Narrow screens:** the row wraps cleanly below that.
  - Keep the existing warnings box at the bottom as well, as the summary.
- [ ] **Step 4:** Run `src/features/settings`, then the full vitest, tsc and lint.
- [ ] **Step 5:** Commit: `feat(staff): one line per person with email, PIN and warning icons, and find, filter and sort (#52, #53)`.

### Task 5: Departments with find, filter and sort; docs

**Files:**
- Modify:
  - `frontend/src/features/settings/DepartmentsSection.tsx`;
  - `docs/admin-and-settings.md` (find, filter and sort, plus the staff email and PIN icon);
  - `CHANGELOG.md` (`[Unreleased]` → Added: "**Find, filter and sort long lists.**" and "**Staff can have an email address.**").
- Test: extend the departments section tests.

**Interfaces:**
- Consumes: Task 2, with storage key `departments`, sort keys `name`, `extension` and `transfer`, and the filters `transfer`, `notes_email` and `waiting_audio`.
- "Has its own waiting audio" comes from the organisation's waiting-audio settings for departments. Find where they're loaded with grep for `waiting_audio` in the settings.
- The in-form rules (no reorder, a cleared view on add, error rows always shown) are the same as Task 4's.

- [ ] **Step 1:** Write the failing tests:
  - the "Warm" filter shows only warm departments;
  - editing a filtered department edits the right one;
  - "Add department" clears the view;
  - "has its own waiting audio" uses the waiting-audio data.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement, and write the docs.
- [ ] **Step 4:** Run the full frontend checks, plus the backend `tests/test_staff_email.py tests/test_permission_matrix.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(departments): find, filter and sort departments; docs (#53)`.
