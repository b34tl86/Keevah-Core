# Settings Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A search that finds any setting by what it's called or what it's for, and opens it: the page, the section, the field focused and highlighted for a moment. It sits at the top of the Settings menu, and Ctrl+K (⌘K on a Mac) opens it from any page.

**Architecture:** Everything runs in the dashboard; there is no server change. One list of settings (`features/settings-search/index.ts`) names each setting's label, synonyms, page, section, target (`path#id`), roles and whether it carries `?tenant_id=`. A small matcher (`search.ts`) ranks entries for a query and a role. A lazily loaded dialog (`SearchDialog.tsx`) is the combobox and listbox; two tiny eager pieces open it: the box in the Settings menu and the Ctrl+K listener in the app shell. Picking a result navigates to `path#id`. `useScrollToHash` waits for that id to appear, then scrolls to a section, or focuses and briefly highlights a field. A test renders every settings page and checks that every entry's id exists there.

**Tech Stack:** React 19, react-router 8, Radix Dialog (`@/components/ui/dialog`), Tailwind v4 tokens, vitest + Testing Library + MSW. No new dependencies.

**Spec:** `docs/superpowers/specs/2026-11-05-settings-search-design.md`

## Global Constraints

- **Matching:** case and accents are ignored (NFD, marks removed, lower case). Text is split into words on anything that isn't a letter or digit, so "2-step" is the words "2" and "step". Every word typed must be the start of some word in the label, section, page or synonyms.
- **Ranking:** 0, the whole label starts with what was typed. 1, every typed word starts a word of the label. 2, every typed word starts a word of the label, section or page. 3, a synonym was needed. Ties keep the list's own order, which is page order. At most 12 results.
- **Who sees what:** each entry lists its roles. Viewers get only My account. Admins don't get super-admin settings: the Organisation section (name, subdomain, active, server status), the phone system wiring fields, the Danger zone and the Platform pages.
- **Labels:** the words on the page, so the search and the page say the same thing. Where a label is meaningless alone ("At least", under Passwords), it is reworded from the page's words ("Shortest password"), and the page's words go into the synonyms.
- **Targets:** an id on the page. A field in a closed or repeating part (a department's row, a person's row, a day's hours) targets its section instead. Pages without parts worth jumping to (Users, Usage, Organisations) are one entry with no id.
- **Scoped pages:** Setup, Reception settings, Knowledge, Users and Usage carry `?tenant_id=` for a super admin, using the organisation in view (`?tenant_id=` on the current address, or `/organisations/:id`), as `SettingsLayout`'s `href()` does. With none in view, they land on the first organisation, and the redirect keeps the `#id`.
- **Jumping:** a section scrolls to its top, as today. A field scrolls to the middle of the screen, then is focused with `preventScroll`, so the page doesn't jump again on a phone. A disabled field is only scrolled to. The field's group gets `data-search-hit` for 2 seconds (a ring), except under `prefers-reduced-motion: reduce`.
- **Bundle:** the list, the matcher and the dialog load only when the search is first opened. Initial JS stays under the 200 KB budget (`scripts/check-build.mjs`).
- **Accessibility:** the input is a `combobox` with `aria-expanded`, `aria-controls` and `aria-activedescendant`; results are a `listbox` of `option`s. Up/Down move (wrapping), Enter opens; Home and End stay with the text, as in any search field, Esc closes and returns focus to where it was. A polite status says "3 settings found" or "No settings match ‘xyz’". Options are at least 44px tall on phones. The trigger shows its shortcut and has `aria-keyshortcuts`.
- **Layout:** works at 375px with no horizontal scroll, and in light and dark mode through the existing tokens.
- **Tests:** run in Docker (see Running tests), because this PC has no local Node.
- **Commits:** every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Branch:** `feat/settings-search`. Not pushed or merged.

## Running tests

Frontend, in a dedicated container `keevah-node-search` (the worktree mounted read-only at `/src`): `docker run -d --name keevah-node-search -v "<worktree>:/src:ro" node:22-bookworm-slim sleep infinity`, `apt-get install -y rsync`, then rsync the frontend and run `npm ci` in `/app/frontend`:

```bash
MSYS_NO_PATHCONV=1 docker exec keevah-node-search sh -c 'rsync -a --exclude node_modules /src/frontend/ /app/frontend/ && cd /app/frontend && npx vitest run <files>'
```

The full check (Task 6) adds `npx tsc -b --noEmit`, `npm run lint` (0 errors; the 12 existing warnings stay 12) and `npm run build` (bundle budget).

## Review Focus

1. **An admin searching "subdomain" or "trunk".** Nothing comes back: those are super-admin settings. Tested in Task 1.
2. **A super admin who hasn't picked an organisation picks "Ring a person for".** They land on the first organisation's Reception settings with the field focused: the redirect must keep `#call-ring_seconds`. Tested in Task 3.
3. **A renamed field id.** The index test fails, naming the entry and its page. Tested in Task 2.
4. **Picking a result while the dialog's focus return is pending.** Focus must end on the field, not back on the search box. Tested in Task 5.
5. **First load.** The list isn't in the initial bundle. Checked by the build in Task 6.

---

### Task 1: Match and rank settings

**Files:**
- Create: `frontend/src/features/settings-search/search.ts`
- Test: `frontend/src/features/settings-search/search.test.ts`

**Interfaces:**
- Produces:
  - `interface Setting { label: string; words?: readonly string[]; page: string; section?: string; path: string; id?: string; roles: readonly Role[]; scoped?: boolean }`
  - `MAX_RESULTS = 12`
  - `normalise(text: string): string`
  - `searchSettings(settings: readonly Setting[], query: string, role: Role): Setting[]`
  - `whereItLives(setting: Setting): string`: "Reception settings › Call handling", or the page alone.
  - `settingHref(setting: Setting, tenantId: number | null): string`: `path`, then `?tenant_id=` when scoped and a tenant is given, then `#id`.
  - `tenantInView(pathname: string, search: string): number | null`

- [ ] **Step 1: Write the failing tests** against a small fixture list:
  - `prefixes`: "ring" finds "Ring a person for"; "erson" finds nothing.
  - `accents and case`: "SÉCURITÉ" matches a label "Securite"; "Téléphone" matches "telephone".
  - `several words`: "smtp pass" finds "SMTP password" and not "SMTP username"; word order doesn't matter.
  - `synonyms`: "business hours" finds "Opening hours" through its words; "timezone" finds "Time zone".
  - `ranking`: label start beats a label word, which beats section or page, which beats a synonym; ties keep list order.
  - `limit`: 20 matches give 12.
  - `roles`: an admin never gets a `super_admin`-only entry; a viewer gets only entries listing `viewer`.
  - `blank`: "" and "  " give nothing.
  - `settingHref` and `whereItLives`, scoped and not, with and without an id.
  - `tenantInView`: `?tenant_id=9` → 9, `/organisations/4` → 4, `?tenant_id=abc` → null.
- [ ] **Step 2: Run them and see them fail:** `src/features/settings-search/search.test.ts` (module not found).
- [ ] **Step 3: Implement** per Global Constraints. Each entry's word lists are worked out once per call; the list is small (about 100 entries).
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit** `feat(search): find a setting by any word of its name or what it's for`.

---

### Task 2: The list of settings, kept true by a test

**Files:**
- Create: `frontend/src/features/settings-search/index.ts`
- Modify (stable ids, so fields can be targets):
  - `frontend/src/features/settings/ReceptionistSection.tsx`: `id="ai-voice"` on the voice radiogroup.
  - `frontend/src/features/system/EmailSettingsSection.tsx`: the `useId()` prefix becomes `"smtp"` (the section appears once, on Email server), and the TLS checkbox gets `id="smtp-tls"`.
  - `frontend/src/features/account/ProfileSection.tsx`: `profile-name` and `profile-phone`.
- Test: `frontend/src/features/settings-search/index.test.tsx`

**Interfaces:**
- Consumes: `Setting` (Task 1); `ADMIN_ROLES`, `SUPER_ADMIN_ONLY`, `ALL_ROLES`.
- Produces: `SETTINGS: readonly Setting[]`, in page order:
  - **Setup** (admins, scoped): the page, Required, Optional, Test call.
  - **Reception settings** (admins, scoped): the page and its nine sections. Fields:
    - Organisation (super admins only): name, subdomain, active, server status.
    - PBX connection: PBX host, AMI port, AMI username and AMI password, plus Test connection (to the section). Phone system wiring, super admins only: AI receptionist's extension, SIP password, Trunk name, Route name.
    - AI receptionist: persona, receptionist name, AI notice, Play this notice on calls, voice, noise reduction, fallback extension.
    - Call handling: its four timings.
    - Email notifications: Send call summaries to, Which calls, the transcript, Send a test email (to the section).
    - Departments, with "Warm or cold transfer" and "Send notes" pointing to the section.
    - Staff.
    - Opening hours: Time zone, Set opening hours.
    - Data retention: Keep call history for.
    - Danger zone (super admins only): Clear history, Remove organisation.
  - **Knowledge** (admins, scoped): the page, Ask Keevah, Documents, URL links, Notes, Couldn't answer.
  - **Users** and **Usage** (admins, scoped): the pages.
  - **Organisations** (super admins): the page.
  - **Email server** (super admins): the page, Connection, SMTP host, Port, SMTP username, SMTP password, From email address, TLS.
  - **AI models** (super admins): the page, API key, Models, the three models.
  - **Usage & AI cost** (super admins): the page, AI cost rates, Currency, Per minute, Per call.
  - **Sign-in security** (super admins): the page and its four sections, with their seven fields.
  - **My account** (everyone): the page, Profile, Name, Phone, Change email, Password, Two-step sign-in, Signed-in devices, Recent activity.

- [ ] **Step 1: Write the failing tests**
  - `every target exists on its page`: for each page with targets, render the page alone as a super admin with the MSW mocks its own tests use, wait until it has loaded, then check `document.getElementById(id)` for every entry with that path. A failure names the label and id.
  - `every id is on a page the list knows`: every entry's path is one of the Settings menu's pages or `/account`.
  - `the spec's words find what they should`: as a super admin, "voice", "ring", "opening hours", "transcript", "SMTP", "2-step", "password rules", "fallback", "staff", "retention", "timezone", "email server", "business hours", "transfer" and "smtp password" each give at least one result, and the first is the expected label.
  - `admins don't get super-admin settings`: as an admin, "subdomain", "trunk", "SIP", "SMTP" and "AI models" give nothing.
  - `viewers get only My account`: every viewer result for a broad query ("a", "s", "p") has the path `/account`.
- [ ] **Step 2: Run them and see them fail:** `src/features/settings-search/index.test.tsx`.
- [ ] **Step 3: Implement** the list and the three id changes. Existing tests that find these fields by label keep passing.
- [ ] **Step 4: Run them and see them pass,** together with `src/features/settings/SettingsPage.test.tsx`, `src/features/account/AccountPage.test.tsx` and `src/features/platform/PlatformPages.test.tsx`.
- [ ] **Step 5: Commit** `feat(search): every setting listed with where it lives, checked against the pages`.

---

### Task 3: Opening a setting focuses and highlights it

**Files:**
- Modify: `frontend/src/hooks/use-scroll-to-hash.ts`
- Modify: `frontend/src/features/settings/SettingsLayout.tsx` (calls the hook once for every settings page)
- Modify: `frontend/src/features/account/AccountPage.tsx` (calls the hook)
- Modify: `frontend/src/features/settings/SettingsForm.tsx`, `frontend/src/features/setup/SetupPage.tsx` (their own calls go; the layout's covers them)
- Modify: `frontend/src/features/settings/SettingsPage.tsx`, `frontend/src/features/setup/SetupPage.tsx`, `frontend/src/features/knowledge/KnowledgePage.tsx` (the first-organisation redirect keeps the `#id`)
- Modify: `frontend/src/index.css` (`[data-search-hit]`)
- Test: `frontend/src/hooks/use-scroll-to-hash.test.tsx` (new), `frontend/src/features/settings/SettingsPage.test.tsx`

**Interfaces:**
- Produces: `useScrollToHash(): void`. It no longer takes `ready`: it waits (a `MutationObserver`, given up after 10 s) for the id to appear.

- [ ] **Step 1: Write the failing tests**
  - `a section is scrolled to, not focused`.
  - `a field is focused and highlighted for two seconds`: an input inside `[data-slot=field]` is the active element, and its field group has `data-search-hit`, gone after 2 s (fake timers).
  - `an element drawn later is still found` (rendered after a delay).
  - `a disabled field is scrolled to but not focused`.
  - `a radiogroup focuses its chosen option`.
  - `no highlight under reduced motion` (`matchMedia` reports `reduce`).
  - In `SettingsPage.test.tsx`: `a super admin with no organisation picked keeps the #id`: `/settings/reception#call-ring_seconds` lands on `?tenant_id=7#call-ring_seconds` with that field focused.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement** per Global Constraints. The ring is a 2px `--ring` outline with a faint `--wayfinding` tint, fading out over its last half-second.
- [ ] **Step 4: Run them and see them pass,** with `src/features/setup/SetupPage.test.tsx` and `src/features/knowledge/KnowledgePage.test.tsx`.
- [ ] **Step 5: Commit** `feat(search): a link to a setting focuses it and highlights it for a moment`.

---

### Task 4: The search dialog

**Files:**
- Create: `frontend/src/features/settings-search/SearchDialog.tsx` (default export, for `lazy()`)
- Test: `frontend/src/features/settings-search/SearchDialog.test.tsx`

**Interfaces:**
- Consumes: `SETTINGS` (Task 2), `searchSettings`, `settingHref`, `whereItLives`, `tenantInView` (Task 1).
- Produces: `SearchDialog({ onClose, initialQuery }: { onClose: () => void; initialQuery?: string })`. It is mounted only while open.

- [ ] **Step 1: Write the failing tests** (rendered on a route, as a chosen user):
  - `results show the name and where it lives`: "ring" lists "Ring a person for" with "Reception settings › Call handling".
  - `arrow keys move and Enter opens`: Down, Down, Up, Enter navigates to the second result's address. `aria-activedescendant` follows; Down from the last wraps to the first.
  - `the count is announced`: the status reads "1 setting found", then "No settings match ‘xyzzy’", which also shows.
  - `a super admin keeps their organisation`: on `/settings/knowledge?tenant_id=9`, picking "Ring a person for" goes to `/settings/reception?tenant_id=9#call-ring_seconds`.
  - `a click opens a result`.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement**
  - `Dialog` (always open while mounted), `DialogContent` near the top of the screen (`top-[12vh]`), `sm:max-w-xl`, no close button (Esc closes), an `sr-only` `DialogTitle` "Search settings".
  - `Input` with a search icon. Under it, the listbox (up to `60vh`, scrolling, the active option kept in view) or a hint while nothing is typed.
  - Each option: the label, then the place in muted text, with ", in " between them for screen readers. `min-h-11` on phones.
  - Picking sets a flag so `onCloseAutoFocus` doesn't pull focus back to the trigger, closes, then navigates.
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit** `feat(search): a search box that lists matching settings and opens one`.

---

### Task 5: The box in the Settings menu, and Ctrl+K anywhere

**Files:**
- Create: `frontend/src/features/settings-search/SettingsSearch.tsx` (`SettingsSearchBox`, `SettingsSearchShortcut`; both `lazy()`-load the dialog)
- Modify: `frontend/src/features/settings/SettingsLayout.tsx` (the box at the top of the menu, above the phone menu and the nav)
- Modify: `frontend/src/components/layout/AppShell.tsx` (mounts `SettingsSearchShortcut`)
- Test: `frontend/src/features/settings-search/SettingsSearch.test.tsx`

**Interfaces:**
- Produces: `SettingsSearchBox()` and `SettingsSearchShortcut()`.

- [ ] **Step 1: Write the failing tests**
  - `the Settings menu's box opens the setting`: as an admin on `/settings/reception`, click "Search settings", type "ring", pick "Ring a person for". The "Ring a person for" input is focused.
  - `typing on the box starts the search`: focusing the box and typing "v" opens the dialog with "v" in the input.
  - `Ctrl+K opens the search on the dashboard`, and so does ⌘K (`metaKey`).
  - `Esc closes it and returns focus` to what had it before.
  - `a viewer sees only My account entries`: Ctrl+K, type "s", and every option's place is My account.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement**
  - **Box:** a full-width button styled as a search field: an icon, "Search settings" and the shortcut (`Ctrl K`, or `⌘K` on a Mac; hidden on phones), with `aria-keyshortcuts="Control+K Meta+K"` and `aria-haspopup="dialog"`. A printable key typed on it opens the search with that key.
  - **Shortcut:** listens on `document`, ignores the key while the search is already open, and calls `preventDefault` so the browser's own Ctrl+K doesn't run.
- [ ] **Step 4: Run them and see them pass,** with the whole `src/features/settings` folder.
- [ ] **Step 5: Commit** `feat(search): search settings from the Settings menu, or press Ctrl+K anywhere`.

---

### Task 6: Docs and the full check

**Files:**
- Modify: `CHANGELOG.md` (`## [Unreleased]` → `### Added`)
- Modify: `README.md` (where Settings is described)
- Modify: `docs/admin-and-settings.md` (where Settings is described)

- [ ] **Step 1: Write the docs** in the files' own style: what you can search for, Ctrl+K / ⌘K, and that people only find what they can open.
- [ ] **Step 2: Run the full frontend check:** `npx tsc -b --noEmit`, `npm run lint`, `npx vitest run`, `npm run build`. Expected: no type errors, 0 lint errors and still 12 warnings, all tests pass, initial JS under 200 KB.
- [ ] **Step 3: Commit** `docs(search): searching settings in the README, the admin guide and the changelog`.
