# Shorter Pages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Cut the Settings, Platform and System pages to roughly a third shorter by tightening the layout and moving explanations behind a "?". No information is lost, and anything that prevents a mistake stays on the page.

**Architecture:**
- **Shared pieces first, then pages.** The shared pieces are:
  - `InfoTip`, a "?" button;
  - a compact section header;
  - one shared page width;
  - a two-column field row.
- Then each page fixes its own layout problems: list rows that take two lines, oversized boxes and empty states, and a reference card at the end.
- Finally, a text pass applies the keep-or-move rules.

**Tech Stack:** React 19, Radix Popover (already bundled), Tailwind v4 (container queries already used by `FieldGroup`), vitest + Testing Library. Tests run in Docker (see Verification).

**Spec:** the user's requests on 2026-11-13: "reduce the heights of the pages without removing the description … leave important descriptions only", then "it's not just the text, even the layout itself is making it too long, check other pages as well". Five screenshots came with it. The findings below come from measuring all 36 pages at 1440×900 (`document.documentElement.scrollHeight`) and looking at full-page screenshots of the tallest.

## What makes pages long

| Cause | Where it shows (1440px height today) | Rough cost |
|---|---|---|
| **A1. Heavy card headers:** title, description, a dividing line and padding on every card | Backups 7 cards (2109), Appointments 5 (1936), Knowledge 6 (1719), Security 4 (1207) | 80–110px per card |
| **A2. Rows that take two lines:** labels repeated on every row, a second line per item | Departments: 150px per department (1567). Appointments bookable hours: 82px per weekday, about 575px in all. Staff directory: a PIN line under each person | 50–60% of the list |
| **A3. One field per row** when two short fields would fit side by side | Voice and greeting (name, voice), Backups (folder, public key, emails, schedule), Email server | 60–80px per pair |
| **A4. Oversized boxes and empty states** | Persona textarea is 12 rows (290px) for one line of text. Knowledge has three empty states in separate rows (about 90px each), plus a 240px "How Keeva uses this" card. Appointments has a 100px dashed empty box. Waiting audio's four choice cards are 66px each | 100–300px per page |
| **A5. A narrow column:** 13 pages cap content at 768px (`max-w-3xl`), while 896px fits beside the settings menu at 1440 | Every settings, platform and system form | Text wraps an extra line; pairs don't fit |
| **T1. Text said twice** | Staff directory and Departments repeat the page title in their first card; AI notice repeats its first sentence | 50–80px |
| **T2. Descriptions squeezed to a field's width** | Extension length 7 lines; Receptionist name 3; fallback extension 2 | 40–100px |
| **T3. Explanations under every option** | Voice and greeting, Phone system, Security, Backups, System health | 40–60px each |

**Targets** (1440px today → after):

| Page | Today | Target |
|---|---|---|
| Voice and greeting | 1224 | ≤ 900 |
| Appointments | 1936 | ≤ 1350 |
| Knowledge | 1719 | ≤ 1200 |
| Waiting audio | 1493 | ≤ 1100 |
| Departments | 1567 | ≤ 1050 |
| Staff directory | 1255 | ≤ 900 |
| Phone system | 1422 | ≤ 1100 |
| Security | 1207 | ≤ 950 |
| Backups | 2109 | ≤ 1500 |
| Calendar apps | 1529 | ≤ 1150 |
| System health | 1583 | ≤ 1300 |

Pages already at or under one screen (900px) only need to stay there.

## Global Constraints

- **Hover can't be the only way.**
  - Every `InfoTip` also opens on click, tap, Enter and Space, closes on Esc, and returns focus to its button.
  - Hover opens it only on a mouse (`(hover: hover) and (pointer: fine)`): 300ms after the pointer enters, closing 150ms after it leaves.
- **Nothing is lost.**
  - Moved text keeps its exact wording.
  - Only exact repeats are deleted, and each repeated sentence is still shown once.
  - Every input keeps an accessible name, including where a label is visually hidden on wide screens.
- **What stays visible:** a description stays on the page if it:
  1. warns of something that can't easily be undone and no warning already shows at that moment;
  2. states a requirement;
  3. says what to type (a format, a range, or what empty means);
  4. shows live state;
  5. is a status or error message.

  Everything else goes behind an `InfoTip`. A mixed description is split.
- **Page width:** `PAGE_COLUMN = "max-w-4xl min-w-0"` (896px), in one module, replaces every `max-w-3xl` page wrapper. Exception: `DangerZone.tsx:53` is a card and stays as it is.
- **Phones:** below 640px, everything stacks into one column as it does today. Two-column rows and one-line list rows apply from `sm`/`@md` upwards only.
- **Out of scope:** pop-up windows and sheets, the dashboard (including `/organisations/:id`), Welcome, Call logs and the Setup checklist's steps.
- **Copy:** UK English and sentence case, with no new wording except accessible names ("More about …") and column headers that copy existing labels.

## Review Focus

- **Touch and keyboard:** tap and Enter open a "?", Esc closes it and focus returns. Test in Task 1.
- **Screen readers:** inputs keep the descriptions that moved, and Departments and Staff rows keep a per-row label for each input when the column headers show only once. Tests in Tasks 1 and 4.
- **Phone width:** at 390px, one-line rows fall back to stacked rows, with no sideways scroll. Checked in Task 7's screenshots, with a test in Task 4.
- **A department or staff member with a long name:** at 1440px the name cell truncates with a `title`, and doesn't push the delete button off the row. Test in Task 4.
- **Unsaved-changes and save bar:** the Backups and Appointments Save/Cancel still sit after the fields they save, so moving sections doesn't separate them. Checked in Task 5's existing tests.

---

### Task 1: `InfoTip`

**Files:** create `frontend/src/components/common/InfoTip.tsx` and `InfoTip.test.tsx`.

**Interfaces:**
- Produces: `InfoTip(props: { label: string; id?: string; children: ReactNode; className?: string }): JSX.Element`.
  - The button is named `More about ${label}`, with icon `CircleHelpIcon` size-3.5.
  - The button is 24px; on `pointer: coarse` an `after:` area widens it to 44px.
  - `PopoverContent side="top" align="start" collisionPadding={16}`, class `max-w-[min(20rem,calc(100vw-2rem))] text-sm`.
  - With `id`, an always-rendered `<span id={id} className="sr-only">{children}</span>`.

- [ ] **Step 1: Write the failing tests:**
  - `"opens on click and closes on Escape, returning focus"`
  - `"opens from the keyboard"` (Tab, then Enter)
  - `"keeps the text as an accessible description while closed"` (`<input aria-describedby="x">` `toHaveAccessibleDescription("Used when the AI is unavailable.")`)
  - `"does not open on hover for touch"` (`matchMedia` false, hover plus 400ms: no dialog)
  - `"opens on hover after 300ms for a mouse"` (fake timers: none at 299ms, a dialog at 300ms)
- [ ] **Step 2: Run the tests and check they fail.** Command: `npx vitest run src/components/common/InfoTip.test.tsx`. Expected: FAIL (import not found).
- [ ] **Step 3: Implement** with a controlled `Popover`. Pointer handlers go on the trigger and the content, and the hover timers are gated on the media query.
- [ ] **Step 4: Run the tests and check they pass.** Expected: 5 passed.
- [ ] **Step 5: Commit**: `feat: InfoTip, a description behind a ? that opens on hover, tap or keyboard`.

### Task 2: Compact section header, page width and field rows

**Files:**
- Create: `frontend/src/components/common/layout.ts`, exporting `PAGE_COLUMN`.
- Create: `frontend/src/components/common/FieldRow.tsx`.
- Create: `frontend/src/features/settings/page-label.ts`.
- Modify: `frontend/src/features/settings/SettingsSection.tsx`, `frontend/src/components/common/Section.tsx`, `frontend/src/features/settings/SettingsForm.tsx:229-256`, and the 13 `max-w-3xl` page wrappers listed by `rg -n "max-w-3xl" frontend/src --glob '!*.test.*'` except `DangerZone.tsx`.
- Test: `frontend/src/features/settings/SettingsSection.test.tsx` (create).

**Interfaces:**
- Produces:
  - **`Section` and `SettingsSection`:** both take `{ id, title, description?, info?, action?, children, className }`.
    - The header is one row: the `h2` title, then the `info` `InfoTip`, then the `action` pushed right.
    - The visible `description` sits under it.
    - The header loses `border-b` and its bottom padding. The card's gap and padding (`--card-spacing` 16px) stay as they are.
  - **`PageLabel = createContext<string | null>(null)`:** `SettingsForm` provides `page.label`.
  - **Lead mode:** a section whose `title` equals the `PageLabel`, on a page with more than one section, renders with no header and no description, as `role="region" aria-label={title}`. Its `info` shows as an `InfoTip` at the card's top right (`absolute top-3 right-3`; the card becomes `relative`).
  - **`FieldRow({ children, className })`:** `grid gap-4 @md/field-group:grid-cols-2` (falling back to `sm:grid-cols-2` outside a `FieldGroup`). Each child is a `Field`.

- [ ] **Step 1: Write the failing tests** in `SettingsSection.test.tsx`:
  - `"header is one row: title, ?, action"`: with `info` and `action={<Button>Upload</Button>}` there's a heading, a `More about <title>` button and an `Upload` button, and the card header has no `border-b` class.
  - `"a section titled like its page drops its header"`: inside `PageLabel` "Staff directory", there's no heading "Staff directory", a region named "Staff directory" exists, and the description text is not in the document.
  - `"? beside a checkbox label doesn't tick it"`.
- [ ] **Step 2: Run the tests and check they fail.** Command: `npx vitest run src/features/settings/SettingsSection.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above. Then replace each `max-w-3xl` page wrapper with `PAGE_COLUMN`.
- [ ] **Step 4: Run the tests and check they pass.** Command: `npx vitest run src/features src/components`. Expected: PASS. A test that looked for a lead section's heading switches to the region's name.
- [ ] **Step 5: Commit**: `feat: compact section headers, one page width, two-column field rows`.

### Task 3: Fields: reading width, pairs, a growing persona box

**Files:**
- Modify: `frontend/src/components/ui/field.tsx:44`: `FieldGroup` goes from `gap-5` to `gap-4`.
- At each line below, move `max-w-*` from `<Field>` onto its input or select, and give the `FieldDescription` `max-w-[65ch]`:
  - `features/settings/ReceptionistSection.tsx:52,92,182`
  - `StaffRecognitionSection.tsx:56,79`
  - `CallHandlingSection.tsx:118`
  - `HoursSection.tsx:23`
  - `RetentionSection.tsx:22`
  - `NotificationsSection.tsx:63`
  - `features/contacts/CallerSettingsCard.tsx:122,157`
  - `features/caller-data/CallerDataPage.tsx:83,353`
- **Pairs in a `FieldRow`:**
  - Voice and greeting: "Receptionist name" with "Receptionist voice".
  - Backups: "Folder on this server" with the Test connection row, and "Email addresses" with "Only when a backup fails".
  - Email server: host with port, and username with password.
  - Calendar apps: client ID with client secret.
- **Persona box:** `ReceptionistSection.tsx` textarea goes from `rows={12}` to `rows={5}`, with `field-sizing: content` (`[field-sizing:content]`) and `max-h-[24rem]`, so it grows with the text up to about 16 lines.
- Test: `frontend/src/features/settings/SettingsPage.test.tsx`.

- [ ] **Step 1: Write the failing test:** `"voice and greeting: name and voice share a row"`. `getByLabelText("Receptionist name").closest("[data-slot=field-row]")` contains `getByLabelText(/Receptionist voice/)`. `FieldRow` sets `data-slot="field-row"`.
- [ ] **Step 2: Run it and check it fails.** Command: `npx vitest run src/features/settings/SettingsPage.test.tsx -t "share a row"`. Expected: FAIL.
- [ ] **Step 3: Make the changes** listed above.
- [ ] **Step 4: Run the tests.** Command: `npx vitest run src/features/settings src/features/platform src/features/contacts src/features/caller-data`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: fields pair up, descriptions run to reading width, the persona box grows with its text`.

### Task 4: Lists on one line per item

**Files:**
- Modify: `frontend/src/features/settings/DepartmentsSection.tsx` (rows, around lines 214–420).
- Modify: `frontend/src/features/appointments/` (the bookable-hours editor; find it with `rg -l "Not bookable" frontend/src/features/appointments`).
- Modify: `frontend/src/features/settings/StaffSection.tsx` and `StaffPinDialog.tsx:48`.
- Test: the existing `*.test.tsx` beside each file.

**Interfaces:**
- **Departments, from `md` up:** one row per department, laid out as `grid-cols-[minmax(0,1.4fr)_6rem_auto_minmax(0,1.4fr)_auto_auto]`: name, extension, transfer (Cold/Warm), notes email, send notes, delete.
  - The column headers show once above the list (the existing label texts).
  - Each row keeps its own labels as `sr-only` from `md` up, in the same way as `StaffSection.tsx:32` `FIELD_LABEL`.
  - "Add a notes email first." becomes the `title` and `aria-describedby` of the disabled send-notes control, as one line under the row only when that row's email is empty.
  - Below `md`, rows stack as they do today.
- **Bookable hours:** one row per weekday: day name, then its ranges or "Not bookable", then "Add hours" on the same line. Each added range sits inline, wrapping only when there are more than two.
- **Staff directory:** "Dial-out PIN: No PIN [Set PIN]" moves into the row as a last cell from `md` up.

- [ ] **Step 1: Write the failing tests:**
  - `DepartmentsSection`: `"departments show column headers once and keep a label on every input"`. `getAllByText("Notes email", { selector: "[data-column-head]" })` has length 1, and each of the 3 rows' email inputs has the accessible name `Notes email`.
  - `DepartmentsSection`: `"a long department name doesn't push delete off the row"`. With the name `"x".repeat(60)`, the delete button for that row is still in the document and the name input has `title` set to the name. (jsdom can't measure layout, so this is a structure check; the screenshot in Task 7 confirms the layout.)
  - Appointments: `"each weekday is one row with its Add hours button"`. `within(getByRole("row", { name: /Monday/ }))` (or the day's `group`) contains both "Not bookable" and the "Add hours" button.
- [ ] **Step 2: Run the tests and check they fail.** Command: `npx vitest run src/features/settings/DepartmentsSection src/features/appointments`. Expected: FAIL.
- [ ] **Step 3: Implement** the Interfaces above.
- [ ] **Step 4: Run the tests.** Command: `npx vitest run src/features/settings src/features/appointments`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: departments, bookable hours and staff take one line each`.

### Task 5: Boxes, empty states and reference cards

**Files:**
- Modify: `frontend/src/features/knowledge/*` (the Documents, URL links, Notes and Couldn't answer sections, and "How Keeva uses this").
- Modify: `frontend/src/features/appointments/AppointmentsSettingsPage.tsx` (the Calendars empty box).
- Modify: `frontend/src/features/settings/waiting-audio/WaitingAudioSection.tsx` (the "What callers hear" choices).
- Modify: `frontend/src/features/platform/BackupsPage.tsx` (the "Back up now", "Backups" and "Restore" cards).

**Decisions:**
- **Knowledge:**
  - "Upload a document", "Add a note" and the URL field with its button move into each section's header `action`.
  - "No documents yet." and the other empty states become one muted line in the card body, with no separate row or centred block.
  - "How Keeva uses this" becomes the page title's `InfoTip` (`PageHeader` `info`), with the list as it is.
- **Appointments, Calendars:** the dashed "No calendars connected yet." box goes. Its sentence sits directly under the existing "Calendar connections aren't set up…" line.
- **Waiting audio:** the four choices go in a `sm:grid-cols-2` grid. Each card keeps its title, one-line description and Play button, with padding `py-2.5`.
- **Backups:** "Back up now" and "Backups" become one card titled "Backups", with Back up now as its header `action` and the list as its body. "Restore" stays its own card, because it's a warning.

- [ ] **Step 1: Write the failing tests:**
  - Knowledge: `"actions sit in each section's header"`. `within(getByRole("region", { name: "Documents" }))` has the "Upload a document" button inside the element with `data-slot="card-header"`.
  - Knowledge: `"how Keeva uses this sits behind the page title's ?"`. A button named `More about Knowledge` exists, and there's no region named "How Keeva uses this".
  - Backups: `"back up now is the backups card's action"`. The "Back up now" button is inside the region named "Backups", and there's no region named "Back up now".
- [ ] **Step 2: Run the tests and check they fail.** Command: `npx vitest run src/features/knowledge src/features/platform/Backups`. Expected: FAIL.
- [ ] **Step 3: Apply the decisions.** `PageHeader` gains `info?: ReactNode`, rendered as `InfoTip label={title}` after the `h1`.
- [ ] **Step 4: Run the tests.** Command: `npx vitest run src/features/knowledge src/features/platform src/features/appointments src/features/settings`. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: actions in section headers, one-line empty states, fewer cards`.

### Task 6: Text pass

**Files:** every page file in scope under `frontend/src/features/{settings,appointments,knowledge,contacts,call-blocking,integrations,caller-data,platform,system,account}/`, excluding dialogs and sheets.

**Field pattern:** `<FieldDescription id="X">t</FieldDescription>` becomes `<InfoTip label="<field label>" id="X">t</InfoTip>` in a `flex items-center gap-1` row beside `<FieldLabel>`, never inside the label. Section descriptions that aren't kept move to `info`.

**Decisions for the five screenshot pages** (they set the standard for the rest):

| Where | Text starts | Decision |
|---|---|---|
| `ReceptionistSection.tsx:25` | "Who the receptionist is…" | `info` |
| `:30` | "Company name, greeting, tone…" | keep (what to type) |
| `:65` | "The receptionist introduces itself…" | split: keep "Leave empty for no name."; the rest goes into an `InfoTip` |
| `:104`, `:131`, `:175`, `:192`, `:217` | fallback, live transfer, frustrated callers, what then, noise reduction | `InfoTip` |
| `:282` | the voice line | keep (live state) |
| `ReceptionistSection.tsx:148` | "Every call opens with this recorded notice…" | keep (the one copy) |
| `NoticeField.tsx:77` | "Every call opens with this, before the receptionist speaks. It must say…" | delete the first sentence (a repeat); keep the requirement |
| `NoticeField.tsx:97`, `:254` | placeholders hint, Listen caption | keep |
| `NoticeField.tsx:138` | "Recommended, and on by default…compliance decision…" | `InfoTip` (the amber warning shows whenever it's off) |
| `WaitingAudioSection.tsx:42`, `:209` | section description, "Optional. A short message…" | `info`, `InfoTip` |
| `WaitingAudioSection.tsx:334` | "From 15 to 300 seconds…" | keep |
| `DepartmentsSection.tsx:161`, `:170` | section description, Cold/Warm and naming paragraphs | lead mode drops the first; the paragraphs become lead `info` |
| `StaffSection.tsx:85`, `:93,97` | section description, two intro paragraphs | lead mode drops the first; the paragraphs become lead `info` |
| `StaffRecognitionSection.tsx:53` | the long section description | `info` |
| `StaffRecognitionSection.tsx:70,93,112` | length, prefixes, caller-name help | split: format and range stay visible; the rest goes into an `InfoTip` |

**Always kept on the other pages:**
- PBX host, port and secret format hints;
- the dial-out cost line;
- retention's deletion consequence;
- the waiting-audio rights line;
- the Backups folder ownership and NAS requirement, and restore and rollback warnings;
- Security ranges ("3 to 50.") — these move onto the unit's line, as in "wrong passwords · 3 to 50", without changing their wording;
- Privacy erase and export warnings;
- webhook https and private-target requirements;
- the Calendar apps `PUBLIC_BASE_URL` requirement.

- [ ] **Step 1: Write the failing test** in `SettingsPage.test.tsx`: `"voice and greeting: explanations sit behind ?, the name hint stays"`. "Leave empty for no name." is visible, the button `More about Reduce background noise on callers' audio` exists, and the noise checkbox `toHaveAccessibleDescription(/Steady sounds like air conditioning/)`.
- [ ] **Step 2: Run it and check it fails.**
- [ ] **Step 3: Apply the table and the rules,** one commit per area: settings forms; appointments, knowledge, contacts and integrations; platform and system. List each decision in the commit body as `file:line keep|info|split|delete-repeat`.
- [ ] **Step 4: Run the tests.** Command: `npx vitest run`. Expected: PASS. A test asserting that moved text is *visible* opens the `InfoTip` first and checks the same thing.
- [ ] **Step 5: Commit** (per area, as in Step 3).

### Task 7: Measure, check a phone, changelog

**Files:** modify `CHANGELOG.md`. Screenshots aren't committed.

- [ ] **Step 1: Measure.** Re-run the measuring script (Playwright in `keevah-py` with the demo seed, `/tmp/layout.py`) on this branch at 1440×900.
  - **Expected:** every page in the Targets table meets its target, and no page in scope is taller than before. Any miss gets one more pass on its largest remaining cause.
- [ ] **Step 2: Check phone widths.** Run at 390×844 with `wait_until="networkidle"` plus 1500ms; the first run left many pages blank at that width.
  - **Expected:** no page in scope scrolls sideways (`scrollWidth <= 390`).
  - View the Departments, Appointments, Staff and Backups screenshots: rows stack, and the popovers stay on screen.
- [ ] **Step 3: Update the CHANGELOG.** Add to `[Unreleased]` → Changed: "**Shorter pages.** Settings, Platform and System pages are about a third shorter: lighter section headers, short fields side by side, departments, staff and bookable hours on one line each, and explanations behind a ? beside each setting (hover, tap or keyboard). Warnings, requirements and what to type stay on the page."
- [ ] **Step 4: Run the full checks** (Verification). Expected: everything passes, with 0 lint errors.
- [ ] **Step 5: Commit**: `docs: changelog for shorter pages`.

## Verification

- **Frontend:**
  ```
  docker exec keevah-node sh -c 'rsync -a --delete --exclude node_modules --exclude dist /src/frontend/ /app/frontend/ && cd /app/frontend && npx tsc -b --noEmit && npm run lint; npx vitest run; npm run build'
  ```
  - **Baseline:** 73 files and 1175 tests, 12 lint warnings and 0 errors, initial JS 188.9 KB of 200 KB.
  - **Expected:** initial JS grows by under 1.5 KB.
- **Heights:** Task 7, against the Targets table.
- **No backend changes.**
