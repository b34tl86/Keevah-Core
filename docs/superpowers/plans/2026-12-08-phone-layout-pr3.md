# Phone layout PR 3: the other tables, settings, add to home screen (#56, PR 3 of 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Below 768 px, this PR changes four things:
- Members, Contacts, Appointments, Audit log and Organisations become one-line rows with an actions menu, a find box and a Filter sheet.
- `/settings` becomes a grouped list of pages, and each page has a back link to it.
- Keevah can be added to the home screen.
- A by-hand Playwright script checks every route at 360 px.

**Architecture:**
- Every change renders only when `useIsMobile()` is true. From 768 px the DOM stays as it is today.
- The rows reuse PR 2's `SwipeRow` (menu only, no swipe, on these tables) plus one shared `RowBody` layout. Pages with a search box and selects get one shared `PhoneListBar` (find box, Filter button, chips, Filter sheet). `ListToolbar` (Members, Departments, Staff) opens the same sheet on phones.
- The manifest and icons are static files in `frontend/public`, which `backend/spa.py` already serves. The only backend change is the manifest's media type.

**Tech Stack:** React 19, React Router, TanStack Query, Tailwind with the tokens in `frontend/src/index.css`, shadcn `Sheet`, `DropdownMenu` and `Select`, vitest with MSW, FastAPI and pytest, Playwright for Python (by hand only).

**Spec:** `docs/superpowers/specs/2026-12-05-phone-layout-design.md`. Read these sections:
- "Lists instead of tables";
- "Settings on phones";
- "Throughout";
- builder-check decisions 13, 14, 17, 18, 19 and 22.

The earlier plans show what exists: `docs/superpowers/plans/2026-12-05-phone-shell.md` (`--phone-bottom`, the tab bar, More) and `docs/superpowers/plans/2026-12-07-phone-layout-pr2.md` (`SwipeRow`, `CallLogRows`, `FilterSheet`).

## Global Constraints
- **Phone only.** Everything new renders only below 768 px (`useIsMobile()` from `@/hooks/use-mobile`). At 768 px and up, the DOM and every existing desktop test stay unchanged.
  - A phone-only class on an existing desktop element goes in under `isMobile`, never as a `max-md:` variant, so desktop markup stays byte-identical.
- **Colours.** Only existing tokens: `bg-sidebar`, `bg-sidebar-accent`, Board Head Black, `--wayfinding` and the `tone-*` colours. No new colours. The icon artwork is the exception: it keeps `favicon.svg`'s own colours.
- **Sizes.** Every tap target is at least 44 px (`min-h-11` or `size-11`). A row is at least 64 px (`min-h-16`), and a settings list row is 52 px, like More. Text inputs on phones use 16 px text (`text-base`). `Input`, `NativeSelect` and `Textarea` already do this below `md`.
- **Logical properties.** New components use `ps-`, `pe-`, `ms-`, `me-`, `start-`, `end-` and `text-start`/`text-end`, never `pl-`, `pr-`, `left-`, `right-`, `text-left` or `text-right`. Chevrons get `rtl:rotate-180`.
- **No sideways scrolling at 360 px.** Row text uses `min-w-0` with `truncate`, and names use `dir="auto"`.
- **Copy, exact:**
  - Actions menu button: "Actions for {name}" (from `SwipeRow`).
  - Filter button: "Filter", or "Filter (N)" with N active filters. Chips: "{label}: {value}", removed by "Remove filter: {label}", plus "Clear all" (from `FilterChips`).
  - Filter sheet titles and buttons:
    - Members: "Filter members" / "Show members".
    - Departments: "Filter departments" / "Show departments".
    - Staff: "Filter staff" / "Show staff".
    - Contacts: "Filter contacts" / "Show contacts".
    - Audit log: "Filter events" / "Show events".
    - Organisations: "Filter organisations" / "Show organisations".
  - Sort row: "Sort by", then the column names the desktop headers use.
  - Settings back link: "Settings". The settings list's title: "Settings".
  - Organisations row action: "Show details".
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - **Backend:** in container keevah-py, copied to `/pphone3`, because `/src` is read-only:
    `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/phone3/ /pphone3/ && mkdir -p /pphone3/frontend/src/lib && rsync -a /src/.worktrees/phone3/frontend/src/lib/role-caps.json /pphone3/frontend/src/lib/ && cd /pphone3 && python -m pytest -q -p no:cacheprovider <files>"`
  - **Frontend:** in `G:/Projects/Keeva/.worktrees/phone3/frontend`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit` and `npm run lint`. If `frontend/node_modules` is missing, create a junction to `G:/Projects/Keeva/frontend/node_modules`.
  - **Phone tests** use `setWidth(375)` and `resetWidth()` from `@/test/width` (Task 1).
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation" fails in the full vitest run, and that's accepted.
- **Initial JS budget:** `npm run build` must stay at or under 200 KB gzip (`scripts/check-build.mjs`). Every new component is imported only by lazy route pages. Nothing new goes into `AppShell`'s eager imports.

## Review Focus
1. **A menu action that opens a dialog** (Edit member, Edit or Merge contact, Remove's confirm). The dialog gets focus, and closing it returns focus to that row's "Actions for …" button, not to `body`. Tests in Tasks 1 and 3.
2. **A super admin on a phone moving between the settings list and a page.** `/settings?tenant_id=7` shows the list for organisation 7, not Voice and greeting. Each page's back link returns to it with `?tenant_id=7`. Test in Task 6.
3. **Leaving a settings page with unsaved changes through the back link.** "Discard unsaved changes?" appears, and "Keep editing" stays on the page with the changes. Test in Task 6.
4. **A contact with a name a later caller suggested.** "Use it" and "Keep {name}" stay visible on the phone row. Test in Task 4.
5. **Long unbroken text at 360 px:** an email with no break points, a 70-character organisation name and a long department. Rows truncate rather than widen the page. jsdom can't measure this, so the 360 px check's seed data carries these values (Task 8).

---

### Task 1: Shared phone list parts

**Files:**
- Modify: `frontend/src/components/common/SwipeRow.tsx`
- Create: `frontend/src/components/common/RowBody.tsx`
- Create: `frontend/src/components/common/PhoneFilters.tsx`
- Create: `frontend/src/components/common/RemovableChips.tsx` (extracted from `FilterChips`'s markup, byte for byte)
- Create: `frontend/src/components/common/SortBar.tsx`
- Create: `frontend/src/test/width.ts`
- Modify: `frontend/src/features/call-logs/FilterChips.tsx` (derives its chips, then renders `RemovableChips`)
- Modify: `frontend/src/features/call-logs/FilterSheet.tsx` (renders through `PhoneFilterSheet`)
- Test: add to `frontend/src/components/common/SwipeRow.test.tsx`. Create `frontend/src/components/common/PhoneFilters.test.tsx`.

**Interfaces:**
- Produces:
  - `RowAction` gains three optional fields:
    - `to?: string`, rendered as a router `Link`;
    - `destructive?: boolean`, which becomes `variant="destructive"` on the menu item;
    - `dialog?: boolean`.
  - `onSelect` becomes `onSelect?: (trigger: HTMLElement | null) => void`. It receives the row's menu button, whether chosen from the menu or the swipe. With `dialog: true`, the menu's `onCloseAutoFocus` is prevented (the hand-off pattern in `MembersPage`'s `RowActions`), so the dialog keeps focus.
  - `SwipeRow` gains `swipe?: boolean` (default `true`). With `false`, a touch drag does nothing, and the menu button still lists every action.
  - `RowBody({ primary, secondary, tertiary, end, to, current }: { primary: ReactNode; secondary?: ReactNode; tertiary?: ReactNode; end?: ReactNode; to?: string; current?: boolean })`.
    - It's `flex min-h-16 items-center gap-3 ps-4 pe-1 py-2`.
    - Each line is `block truncate`. `primary` is `font-medium`, and the other lines are `text-sm text-muted-foreground`.
    - `end` sits in `flex shrink-0 flex-col items-end gap-1 max-w-[45%]`.
    - With `to`, it's a `Link` with `CallLogRows`' focus ring. Otherwise it's a `div`.
  - `RemovableChips({ chips, onRemove, onClearAll, onEmptied })`, where `chips: Array<{ key: string; label: string; value: string }>`. It renders what `FilterChips` renders today. `FilterChips` keeps its props and output.
  - `PhoneFilterSheet({ open, onOpenChange, title, doneLabel, children })`. This is `FilterSheet`'s markup, with the description "The list updates as you choose." `FilterSheet` becomes `<PhoneFilterSheet title="Filter calls" doneLabel="Show calls">`.
  - `FilterButton({ count, onClick })`: outline, `min-h-11`, `FilterIcon`, "Filter" or "Filter (N)".
  - `PhoneListBar({ search, chips, onRemove, onClearAll, title, doneLabel, children })`. It renders:
    - `search` (a `SearchInput`) and a `FilterButton` with `count = chips.length`, in one row;
    - `RemovableChips` under them;
    - a `PhoneFilterSheet` holding `children` (the page's existing `FilterSelect`s).
    - When the last chip goes, focus moves to the Filter button.
  - `SortBar<K extends string>({ controls, columns }: { controls: { ariaSort(k: K): "ascending" | "descending" | "none"; toggleSort(k: K): void }; columns: ReadonlyArray<readonly [K, string]> })`. It renders "Sort by" plus one `SortHeader inForm` per column, with `role="row"` as in `StaffSection`.
  - `setWidth(width: number): void` and `resetWidth(): void` in `@/test/width`. This is `CallLogRows.test.tsx`'s `phone()` helper and its `afterEach`, moved so other tests can import them.

- [ ] **Step 1: Write the failing tests:**
  - `SwipeRow`:
    - with `swipe={false}`, an 80 px touch drag shows no action buttons, and "Actions for Ann" still lists them;
    - a `to: "/call-logs?caller_id=1"` action is a link with that `href` (render inside a `MemoryRouter`);
    - a `destructive` item has `data-variant="destructive"`;
    - `onSelect` is called with the "Actions for Ann" button element;
    - with `dialog: true` and an `onSelect` that focuses an outside button, that button still has focus after the menu closes.
  - `PhoneFilters.test.tsx`:
    - `PhoneListBar` with two chips shows "Filter (2)";
    - pressing it opens a dialog named by the title, and the done button closes it;
    - removing the last chip calls `onRemove` and focuses the Filter button.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Move `CallLogRows.test.tsx`'s `phone()` helper to `@/test/width`, and import it there.
- [ ] **Step 4: Run the new tests, plus `SwipeRow.test.tsx`, `CallLogRows.test.tsx`, `CallLogsPage.test.tsx`, `MessagesPage.test.tsx`, `tsc` and `lint`.** All pass, and the call-logs tests are unchanged.
- [ ] **Step 5: Commit:** `feat(phone): shared row, filter sheet, chips and sort parts for phone lists (#56)`.

---

### Task 2: ListToolbar's filters in a sheet on phones (Members, Departments, Staff)

**Files:**
- Modify: `frontend/src/components/common/ListToolbar.tsx`
- Modify: `frontend/src/features/members/MembersPage.tsx`, `frontend/src/features/settings/DepartmentsSection.tsx` and `frontend/src/features/settings/StaffSection.tsx` (pass `noun`)
- Test: add a `describe("on phones")` to `frontend/src/components/common/ListToolbar.test.tsx`

**Interfaces:**
- Consumes: `PhoneFilterSheet`, `FilterButton` and `RemovableChips` from Task 1.
- Produces: `ListToolbar` gains `noun: string` ("members", "departments", "staff"). On phones:
  - the Filter button opens `PhoneFilterSheet` titled `Filter {noun}`, with `Show {noun}`, holding the same fieldsets of checkboxes as the popover;
  - under the toolbar, a chip per ticked option: label = the filter's label, value = the option's label. Removing a chip unticks that option, and "Clear all" calls `controls.clear`.
  - At 768 px and up, it's the popover as today.

Departments and Staff keep their editable rows (decided below, see the report). Their buttons already reach 44 px through `pointer-coarse:after:-inset-2.5`. This task is their only phone change.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - with `role: ["Owner"]` active, the button reads "Filter (1)" and the chip "Role: Owner" shows;
  - "Remove filter: Role" calls `setFilter("role", [])`;
  - pressing Filter opens a dialog "Filter members" with the "Owner" checkbox checked;
  - at 1024 px there's no dialog, and the popover opens as before.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `ListToolbar.test.tsx`, `MembersPage.test.tsx`, `SettingsPage.test.tsx`, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): list filters open in a sheet with removable chips on phones (#56)`.

---

### Task 3: Members as rows

**Files:**
- Create: `frontend/src/features/members/MemberRows.tsx`
- Modify: `frontend/src/features/members/MembersPage.tsx` (on phones: `SortBar` and `MemberRows` in place of the `Table`)
- Test: add a `describe("on phones")` to `frontend/src/features/members/MembersPage.test.tsx`

**Interfaces:**
- Consumes: `SwipeRow` (with `swipe={false}`), `RowBody` and `SortBar` from Task 1.
- Produces: `MemberRows({ rows, meId, onEdit, onResend, onSwitchOff, onSwitchOn, onRemove })`. The handlers are the ones `RowActions` gets today, and each takes `(member, trigger)`.

**Each row** (`SwipeRow name={member.full_name}`):
- `primary`: the name, plus "(you)".
- `secondary`: the email.
- `tertiary`: `accessSummary(member)`, which phones show under the name today.
- `end`: `RoleBadge` above `StateWord`.

**Its actions, with the same conditions as `RowActions`:**
- "Edit" (`can_manage`, `dialog`);
- "Resend invite";
- "Switch off" (`dialog`) or "Switch on";
- "Remove" (`destructive`, `dialog`).

A member with none has no menu button. The sort row has Name, Email, Role and Status.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - no `table`, and a row shows the name, email, role and status;
  - an owner's menu for an active member lists Edit, Switch off and Remove;
  - an invited member's menu has "Resend invite";
  - your own row has no menu button when `can_manage` and `can_resend` are false;
  - "Edit" opens the member dialog, and closing it with Escape returns focus to "Actions for {name}";
  - "Remove" asks, and confirming sends the DELETE;
  - "Sort by" → "Name" sorts A to Z;
  - at 1024 px, the table is there.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `MembersPage.test.tsx`, `tsc` and `lint`.** All pass, and the desktop tests are unchanged.
- [ ] **Step 5: Commit:** `feat(phone): members as rows with an actions menu (#56)`.

---

### Task 4: Contacts as rows

**Files:**
- Create: `frontend/src/features/contacts/ContactRows.tsx`
- Modify: `frontend/src/features/contacts/ContactsPage.tsx`. On phones:
  - `PhoneListBar` replaces the search and select row. It holds the existing source `FilterSelect`, with a chip "From: {label}" while the source isn't "all".
  - Then `SortBar` (Name, Last call, Calls), then `ContactRows`.
- Test: add a `describe("on phones")` to `frontend/src/features/contacts/ContactsPage.test.tsx`

**Interfaces:**
- Consumes: Task 1's parts. Export `Suggestion` and `times` from `ContactsPage.tsx` for the rows, or move them beside `ContactRows`.
- Produces: `ContactRows({ rows, canEdit, canMerge, canDelete, callsHref, onEdit, onMerge, onDelete, suggestion })`.

**Each row** (`swipe={false}`):
- `primary`: the name (`dir="auto"`).
- `secondary`: `formatUaeNational(number)` and the source label.
- `tertiary`: today's phone history line ("Called 3 times, last on …").
- Under the body: `Suggestion` when `suggested_name && canEdit`.

**Its actions, with today's conditions:**
- "Edit" (`dialog`);
- "Merge…" (`dialog`);
- "See their calls" (`to: callsHref(contact)`);
- "Delete" (`destructive`, `dialog`).

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - rows with no `table`;
  - the menu lists Edit, Merge…, See their calls (its `href` is `/call-logs?caller_id=…`) and Delete;
  - a contact with `suggested_name` shows "Use it", and pressing it sends the answer;
  - choosing "From a call" in the Filter sheet shows the chip, and removing it shows every contact again;
  - at 1024 px, the table is there.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `ContactsPage.test.tsx`, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): contacts as rows with a filter sheet (#56)`.

---

### Task 5: Organisations, Audit log and Appointments as rows

**Files:**
- Create: `frontend/src/features/tenants/TenantRows.tsx`
- Create: `frontend/src/features/audit/AuditRows.tsx`
- Modify: `frontend/src/features/tenants/TenantsPage.tsx`, `frontend/src/features/audit/AuditLogPage.tsx` and `frontend/src/features/appointments/AppointmentsPage.tsx`
- Test: add a `describe("on phones")` to `TenantsPage.test.tsx`, `AuditLogPage.test.tsx` and `AppointmentsPage.test.tsx`

**Interfaces:**
- Consumes: Task 1's parts.
- Produces: `TenantRows({ rows, activeId, onShow })` and `AuditRows({ items, superActor, tenantNames })`.

**Organisations on phones:**
- `PhoneListBar` holds the status `FilterSelect`, with the chip "Status: Active" or "Status: Deactivated".
- `SortBar` has Organisation and Created.
- **Each row:**
  - It's a `RowBody to={/settings/receptionist?tenant_id={id}}`: the same target as today's Configure link. It's named by the organisation.
  - `primary`: the name.
  - `secondary`: the subdomain (`font-mono`).
  - `end`: `ActiveBadge`, plus "Needs an owner".
  - Its one action is "Show details". It calls `selectTenant(id)` and scrolls the inspector into view, which needs a ref on the inspector's wrapper.

**Audit log on phones:**
- `PhoneListBar`: the "Search by email" box, and the type and outcome `FilterSelect`s, with chips "Type: …" and "Outcome: …". Removing a chip resets that filter and the page, as `onFilter` does.
- **Each row** has no actions, so it's a plain `li`:
  - `primary`: `eventLabel(action)`;
  - `secondary`: the summary;
  - `tertiary`: `formatDateTime(created_at)` · who, plus · organisation for an operator;
  - `end`: the outcome `ToneBadge`.
- The pagination is unchanged.

**Appointments on phones:**
- The `when` tabs and the operator's organisation select stay as they are, because there's no search to pair a sheet with.
- The existing `ul md:hidden` card list is replaced by `useIsMobile()` branching: rows on phones, the table only from 768 px.
- **Each row** is a `RowBody`:
  - `to` is the call when there's a `call_id`, and the row is named "View call, {when}";
  - `primary`: `formatWhen`;
  - `secondary`: `type_name`;
  - `tertiary`: the caller · `PhoneNumber`;
  - `end`: `StatusBadge`.
- Check `AppointmentsPage.test.tsx` for queries of the old phone list first, and keep the desktop ones passing.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - Organisations: rows with no `table`, each linking to `/settings/receptionist?tenant_id={id}`; "Show details" sets `?tenant_id=` and the inspector shows that organisation; the status chip filters.
  - Audit: rows with no `table`; choosing outcome "Failed" in the sheet refetches with that outcome and shows "Outcome: Failed"; removing the chip refetches without it.
  - Appointments: rows with no `table`; a row with a call links to `/call-logs/{id}`; one without a call has no link.
  - At 1024 px, each page's table is there.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the three page tests, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): organisations, audit log and appointments as rows (#56)`.

---

### Task 6: Settings on phones

**Files:**
- Modify: `frontend/src/features/settings/SettingsLayout.tsx`
- Modify: `frontend/src/features/settings/SettingsForm.tsx` (`SaveBar`'s buttons are `min-h-11` on phones)
- Modify: `docs/admin-and-settings.md` (the "Search settings sits at the top of the Settings menu (above the page menu on phones)" paragraph: on phones, Settings is a list of pages with the search at the top, and each page has a back link)
- Test: add a `describe("on phones")` to `frontend/src/features/settings/SettingsPages.test.tsx`, and a `describe("on phones: keyboards and the save bar")` to `SettingsPage.test.tsx`

**Interfaces:**
- Consumes: `useIsMobile`, and the file's own `useGroups`, `itemVisible`, `OrganisationPicker` and `href` logic.
- Produces:
  - `settingsPages(me: Me): Array<{ path: string; label: string }>`, exported. It returns every visible item of `useGroups(me)` except `/account`. Make `useGroups`' body a plain function so this can share it.
  - `SettingsPhoneList()`, in the same file (it's a lazy route):
    - the title "Settings" (`useDocumentTitle("Settings")`);
    - `SettingsSearchBox`;
    - for a super admin, `OrganisationPicker`;
    - then one section per group: an `h2` with the group label, and a `ul` of 52 px `Link` rows (label and a `ChevronRightIcon` with `rtl:rotate-180`), as on `MorePage`. Names only.
  - `SettingsHome` on phones:
    - When `settingsPages(me).length <= 1`, it redirects exactly as today.
    - Otherwise it renders `SettingsPhoneList`. That includes `?tenant_id=` for a super admin, which scopes the list's links instead of redirecting.
    - From 768 px, it redirects exactly as today.
  - `SettingsLayout` on phones:
    - no `aside` (no search, no jump select);
    - on every path but `/settings`, a back link "Settings" (`ChevronLeftIcon` with `rtl:rotate-180`, `min-h-11`) to `/settings`, plus `?tenant_id={tenantId}` for a super admin with one;
    - then the `Outlet`.
    - From 768 px, the layout is untouched. Between 768 and 1023 px, the jump select stays.

The save bar keeps `bottom-[var(--phone-bottom,0px)]` (decided below, see the report). The unsaved-changes guard needs no change, because the back link is a router `Link` that `useBlocker` sees.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - An owner at `/settings` sees "Settings", the "Search settings" button, and the group headings Receptionist, Routing and Access, with links "Opening hours" and "Members". There's no "Settings page" select and no `navigation` named "Settings".
  - `settingsPages(withCaps(makeMe("viewer"), { add: ["settings.staff"] }))` has exactly one page, `/settings/staff`. Adjust the base role until that holds. That person at `/settings` lands on the Staff directory.
  - A super admin at `/settings?tenant_id=7` sees the list, and "Opening hours" links to `/settings/hours?tenant_id=7`. On `/settings/hours?tenant_id=7`, the back link "Settings" links to `/settings?tenant_id=7`.
  - On `/settings/departments`, after typing in "Fallback extension", pressing "Settings" opens "Discard unsaved changes?". "Keep editing" leaves the page and the typed value as they were.
  - At 1024 px, `/settings` still redirects to the first page, and the "Settings" navigation is there.
  - `SettingsPage.test.tsx` at 375 px:
    - "Fallback extension" and the department and staff "Extension" fields have `inputmode="numeric"`;
    - their "Email" fields have `inputmode="email"`.
    - These pin today's attributes. If one is missing, add it to the field.
    - With unsaved changes, "Save changes" and "Discard" have `min-h-11`, and don't at 1024 px.
- [ ] **Step 2: Run them and see them fail.** The inputmode pins may already pass.
- [ ] **Step 3: Implement**, and update `docs/admin-and-settings.md`.
- [ ] **Step 4: Run `SettingsPages.test.tsx`, `SettingsPage.test.tsx`, `SettingsSearch.test.tsx`, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): settings as a list of pages with a back link, and 44 px save buttons (#56)`.

---

### Task 7: Add to home screen

**Files:**
- Create: `frontend/public/manifest.webmanifest`
- Create: `frontend/public/icon-192.png`, `frontend/public/icon-512.png`, `frontend/public/icon-maskable-512.png` and `frontend/public/apple-touch-icon.png` (180 × 180)
- Create: `frontend/scripts/icon-maskable.svg`, the maskable source, with a comment holding the commands below
- Modify: `frontend/index.html`
- Modify: `backend/spa.py` (the manifest's media type)
- Modify: `tests/conftest.py` (`spa_build` writes a `manifest.webmanifest`)
- Test: `tests/test_spa.py`. Create `frontend/src/test/manifest.test.ts`.

**Interfaces:**
- Produces:
  - **The manifest:**
    - `name` and `short_name` "Keevah";
    - `start_url` and `scope` "/";
    - `display` "standalone";
    - `theme_color` and `background_color` "#262b33";
    - `icons`: `/icon-192.png` (192x192, "any"), `/icon-512.png` (512x512, "any") and `/icon-maskable-512.png` (512x512, "maskable"), each with type `image/png`.
  - **`index.html` gains:**
    - `<link rel="manifest" href="/manifest.webmanifest">`;
    - `<meta name="theme-color" content="#262b33">`;
    - `<link rel="apple-touch-icon" href="/apple-touch-icon.png">`;
    - `<meta name="apple-mobile-web-app-title" content="Keevah">`;
    - `viewport-fit=cover` added to the viewport meta, so the `env(safe-area-inset-*)` that PRs 1 and 2 use isn't 0 on iPhones.
  - **The icons:**
    - The "any" icons are `favicon.svg` rendered at size.
    - `icon-maskable.svg` is the favicon's glyph on a full-bleed square of the favicon's `#4f46e5`, with no rounded corners. The glyph is scaled to sit inside the central 80 % safe zone.
    - `apple-touch-icon.png` is the maskable art at 180 px.
    - Generate them once:
      `docker run --rm -v "G:\Projects\Keeva\.worktrees\phone3\frontend:/f" debian:bookworm-slim sh -c "apt-get update -qq && apt-get install -y -qq librsvg2-bin && rsvg-convert -w 192 -h 192 /f/public/favicon.svg -o /f/public/icon-192.png && rsvg-convert -w 512 -h 512 /f/public/favicon.svg -o /f/public/icon-512.png && rsvg-convert -w 512 -h 512 /f/scripts/icon-maskable.svg -o /f/public/icon-maskable-512.png && rsvg-convert -w 180 -h 180 /f/scripts/icon-maskable.svg -o /f/public/apple-touch-icon.png"`
  - **`backend/spa.py`:** `MEDIA_TYPES = {".webmanifest": "application/manifest+json"}`, passed as `media_type` for root files. The CSP needs nothing new: `default-src 'self'` covers `manifest-src`, and `img-src 'self'` covers the icons.

- [ ] **Step 1: Write the failing tests:**
  - `test_web_app_manifest_is_served_as_a_manifest`: `GET /manifest.webmanifest` gives 200, `content-type` starting `application/manifest+json`, and `cache-control: no-cache`, signed out.
  - `manifest.test.ts`, reading the files with `node:fs` as `contrast.test.ts` does:
    - the manifest's fields equal the values above;
    - each icon file exists;
    - its PNG width and height, read from the IHDR bytes 16–23, match `sizes`;
    - `apple-touch-icon.png` is 180 × 180;
    - `index.html` contains the four tags and `viewport-fit=cover`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Write the SVG, run the docker command, and edit `index.html` and `spa.py`.
- [ ] **Step 4: Run `tests/test_spa.py tests/test_security_middleware.py`, then `manifest.test.ts` and `npm run build`.** `dist/` holds the manifest and icons, and the check passes (no inline script, ≤ 200 KB).
- [ ] **Step 5: Commit:** `feat(phone): Keevah can be added to the home screen (#56)`.

---

### Task 8: The 360 px check, its fixes, and the docs

**Files:**
- Create: `scripts/phone_check.py`
- Modify: whatever components the check finds too wide (expected: none or a few one-line class fixes)
- Modify: `DESIGN.md` ("### Phones": list rows, the Filter sheet and chips, the settings list, add to home screen)
- Modify: `README.md` (a short "On a phone" paragraph in the dashboard feature section: the tab bar and live strip, rows with find and filter, a call full screen, settings as a list, and how to add Keevah to the home screen on iPhone and Android)
- Modify: `CHANGELOG.md` (`[Unreleased]` → Added: one bullet in the style of PR 2's, ending "(#56)")

**Interfaces:**
- Produces: `python -m scripts.phone_check [--base URL] [--out DIR]`. It's run by hand, never in CI. It exits 1 when any route overflows.
  - **The run:**
    - With no `--base`, it sets `DATABASE_URL=sqlite:////tmp/phone-check.db` before importing anything from `backend`. It creates the tables as `scripts/seed_db.py` does, seeds, and starts `uvicorn backend.main:app` on port 8765 in a subprocess. That serves the built `frontend/dist`.
    - For each persona, it signs in at `/login` ("Work email", "Password", "Sign in") in a Chromium context at 360 × 780 (`is_mobile=True`, `has_touch=True`, `device_scale_factor=2`).
  - **Personas:**
    - "member", an Owner of the long-named organisation;
    - "operator", a super admin.
  - **Seed:**
    - Reuse `make_tenant`, `make_user`, `make_member` and `make_call_log` from `tests/conftest.py`.
    - For `Contact` and `Appointment`, copy the constructions in `tests/conftest.py:636` and `tests/test_org_erasure.py:204`, including the calendar connection.
    - **The data:**
      - a 70-character organisation name;
      - a 60-character email with no break points;
      - a member with a 40-character name;
      - three departments, one named "Customer Relations and After-Sales Support";
      - two staff;
      - three calls, including a message with a 120-character reason;
      - a contact with a suggested name;
      - an appointment with a long type name.
    - The sign-ins produce the audit events.
  - **Routes:**
    - the fixed list `/`, `/call-logs`, `/call-logs/{seeded message id}`, `/messages`, `/more`, `/settings`, `/account`;
    - plus every `a[href^="/"]` found on `/more` and `/settings`, without the hash, deduplicated.
  - **Each route:**
    - `goto`, then `wait_for_load_state("networkidle")`.
    - Record `document.documentElement.scrollWidth`.
    - When it's over 360, list up to five elements whose `getBoundingClientRect().right > 360.5`, as tag, class and the first 40 characters of text.
    - Save a full-page screenshot to `logs/phone-check/{persona}/{slug}.png` (`logs/` is gitignored).
  - **The report:** a table of persona, route, width and OK/TOO WIDE, then the offenders.
  - **The run, in the module docstring:**
    1. Run `npm run build` in `frontend` with Node 24.
    2. `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/phone3/ /pphone3/ && mkdir -p /pphone3/frontend/src/lib /pphone3/frontend/dist && rsync -a /src/.worktrees/phone3/frontend/src/lib/role-caps.json /pphone3/frontend/src/lib/ && rsync -a --delete /src/.worktrees/phone3/frontend/dist/ /pphone3/frontend/dist/ && cd /pphone3 && pip install -q playwright==1.49.1 && python -m playwright install --with-deps chromium && python -m scripts.phone_check"`
    3. `docker cp keevah-py:/pphone3/logs/phone-check G:/Projects/Keeva/.worktrees/phone3/logs/` to look at the screenshots.

- [ ] **Step 1: Write the script.** It's a by-hand tool, so its test is running it.
- [ ] **Step 2: Run it** with the command above. Expected: a row per route for both personas. Any TOO WIDE row is a finding.
- [ ] **Step 3: Fix each finding** in the component that owns the offending element, with the smallest phone-only change (Global Constraints). Re-run until every row is OK. Run the test file of each component you touched.
  - Tables not in decision 13 (Roles, Webhooks, API tokens, Blocked numbers, Accounts, Backups and the like) stay tables. They're only fixed here if they overflow.
- [ ] **Step 4: By hand on a real phone**, using the spec's Verification list for what this PR adds:
  - add to the home screen on iPhone and Android, and the icon and name are right;
  - the settings list and back link;
  - a member's row menu with VoiceOver/TalkBack;
  - `dir="rtl"` on a list page (chevrons and the sheet);
  - large text and dark mode on a row list.
  Note what you checked in the PR description.
- [ ] **Step 5: Write the docs**: the DESIGN.md Phones additions, the README paragraph and the CHANGELOG bullet.
- [ ] **Step 6: Run the full `npx vitest run`, `tsc`, `lint` and `npm run build` (≤ 200 KB), then the backend `tests/test_spa.py`.** Only the known WaitingAudio failure remains.
- [ ] **Step 7: Commit:** `feat(phone): a by-hand 360 px check for every route, its fixes, and the docs (#56)`.
