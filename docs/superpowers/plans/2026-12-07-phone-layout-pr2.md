# Phone layout PR 2: first screen, call view and rows (#56, PR 2 of 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Below 768 px, this PR changes three things:
- The dashboard opens on what needs you.
- A call opens full screen with its actions fixed at the bottom.
- Call logs, Messages and the group dashboard's By organisation become rows, with find, a Filter sheet and swipe actions.

**Architecture:**
- Every change renders only when `useIsMobile()` is true. From 768 px the DOM stays as it is today.
- One shared `SwipeRow` component gives each phone row its swipe actions and an actions menu for keyboards and screen readers. One `useMarkReturned` hook gives every "Mark returned" its Undo toast.
- The one backend change adds `callback_number` to call-log list items, so a row can call back without opening the call.

**Tech Stack:** React 19, React Router, TanStack Query, Tailwind with the tokens in `frontend/src/index.css`, shadcn `Sheet`, `DropdownMenu` and `Popover`, sonner toasts, vitest with MSW, FastAPI and pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-phone-layout-design.md`. Read these sections:
- "The dashboard's first screen on phones";
- "Lists instead of tables";
- "A call on phones";
- "Throughout";
- builder-check decisions 12, 13, 15, 16, 19, 20 and 22.

PR 1's plan (`docs/superpowers/plans/2026-12-05-phone-shell.md`) shows the shell this builds on: `--phone-bottom`, `LiveCallsProvider` and `MessagesPage`.

## Global Constraints
- **Phone only.** Everything new renders only below 768 px (`useIsMobile()` from `@/hooks/use-mobile`). At 768 px and up, the DOM and every existing desktop test stay unchanged.
- **Colours.** Only existing tokens: `bg-sidebar`, `bg-sidebar-accent`, Board Head Black, `--wayfinding` and the `tone-*` colours. No new colours.
- **Sizes.** Every tap target is at least 44 px (`min-h-11`). The call view's action bar buttons are 48 px (`h-12`). Text inputs on phones use 16 px text (`text-base`).
- **Logical properties.** New components use `ps-`, `pe-`, `ms-`, `me-`, `start-`, `end-` and `text-start`/`text-end`, never `pl-`, `pr-`, `left-`, `right-`, `text-left` or `text-right`. Swipe direction and chevrons mirror under `dir="rtl"`.
- **Motion.** A swiped row slides back in 150 ms, and with `motion-reduce` it doesn't animate.
- **Copy, exact:**
  - Row actions: "Call back", "Mark returned". The actions menu button is named "Actions for {name}".
  - Undo toast: "Marked as returned" with the action "Undo", and on undo failure "Couldn't undo. Try again from the call's page." These are PR 1's strings, which move into the hook.
  - Call view action bar: "Call back", "Mark returned", and "Mark as waiting" once it's returned.
  - Period menu trigger: the period's own name ("Today", "Yesterday", "7 days", "30 days", or the `describePeriod` text for chosen dates), with a chevron. Menu items: "Today", "Yesterday", "7 days", "30 days", "Dates…".
  - Phone tiles' labels: "Calls", "Handled", "Avg call", "Hung up early", "Minutes".
  - Filter button: "Filter", or "Filter (N)" with N active filters. Filter sheet title: "Filter calls", with a "Show calls" button.
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - **Backend:** in container keevah-py, copied to `/pphone2`, because `/src` is read-only:
    `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/phone/ /pphone2/ && mkdir -p /pphone2/frontend/src/lib && rsync -a /src/.worktrees/phone/frontend/src/lib/role-caps.json /pphone2/frontend/src/lib/ && cd /pphone2 && python -m pytest -q -p no:cacheprovider <files>"`
  - **Frontend:** in `frontend/`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit` and `npm run lint`. If `frontend/node_modules` is missing, create a junction to `G:/Projects/Keeva/frontend/node_modules`.
  - **Phone tests** set the width the way PR 1's tests do: `window.innerWidth = 375` plus a `matchMedia` stub. Copy the helper from `frontend/src/features/live/LiveStrip.test.tsx`.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation" fails in the full vitest run, and that's accepted.
- **Initial JS budget:** `npm run build` must stay at or under 200 KB gzip (`scripts/check-build.mjs`). Phone-only components that pages import directly are fine, because the pages are lazy routes. Nothing new goes into `AppShell`'s eager imports.

## Review Focus
1. **A swipe that is really a scroll.** A mostly vertical drag on a row scrolls the list and never opens its actions, and a tap on a row still opens the call. Test in Task 2.
2. **Mark returned, then Undo after the row has gone.** Undo reaches the server with the message's own `tenant_id`, including for an operator viewing all organisations, and the lists refresh. Test in Task 2.
3. **A call with neither a callback number nor a caller ID** (withheld). There's no "Call back" in the swipe, the menu or the action bar, and a row with no actions shows no menu button. Tests in Tasks 3 and 4.
4. **An active filter the find box doesn't show.** It still counts in "Filter (N)" and still appears as a chip, and removing the chip updates the list. Test in Task 3.
5. **Opening a call from Messages, then pressing Back.** The full-screen view closes back to the page you came from (the browser's history), not to `/call-logs`. Test in Task 4.

---

### Task 1: Callback number on call-log list items

**Files:**
- Modify: `backend/schemas/call_log.py` (move `callback_number: str | None` from `CallLogDetail` up to `CallLogOut`)
- Modify: `frontend/src/types/api.ts` (`CallLog` gains `callback_number: string | null`, and `CallLogDetail` drops its own copy if it redeclares it)
- Modify: `frontend/src/test/factories.ts` or wherever `makeCallLog` lives (default `callback_number: null`)
- Test: `tests/test_call_logs.py` (or the file that already tests `GET /api/call-logs` list fields)

**Interfaces:**
- Produces: `CallLog.callback_number: string | null` on every list item, including the CSV export's model if it shares `CallLogOut`. Check that the export columns don't change.

- [ ] **Step 1: Write the failing test** `test_list_items_carry_the_callback_number`. Create a call with `callback_number="+971501234567"` and one without. `GET /api/call-logs` returns `"+971501234567"` and `None` for them.
- [ ] **Step 2: Run it and see it fail** (KeyError or assertion).
- [ ] **Step 3: Move the field**, then add it to the TS type and the factory.
- [ ] **Step 4: Run the test, `test_call_logs*.py`, the export tests, `npx tsc -b --noEmit`, and the call-logs vitest files.** All pass.
- [ ] **Step 5: Commit:** `feat(call-logs): list items carry the callback number (#56)`.

---

### Task 2: SwipeRow, the row actions menu, and useMarkReturned

**Files:**
- Create: `frontend/src/components/common/SwipeRow.tsx`
- Create: `frontend/src/features/call-logs/use-mark-returned.ts`
- Create: `frontend/src/features/call-logs/call-back.ts`
- Modify: `frontend/src/features/messages/MessagesPage.tsx` (its `onMarked` toast moves into the hook)
- Test: `frontend/src/components/common/SwipeRow.test.tsx`, `frontend/src/features/call-logs/use-mark-returned.test.tsx`, `frontend/src/features/call-logs/call-back.test.ts`

**Interfaces:**
- Produces:
  - `type RowAction = { label: string; icon: LucideIcon; href?: string; onSelect?: () => void; disabled?: boolean }`.
  - `SwipeRow({ name, actions, children, className? }: { name: string; actions: RowAction[]; children: ReactNode; className?: string })`. It renders an `li`. `children` is the row's content, which keeps its own link.
    - **The swipe.** On a touch or pen pointer, a horizontal drag toward the inline-end side (left in LTR, right in RTL) of more than 64 px, mostly horizontal (|dx| > 2·|dy|), reveals the actions as 44 px buttons on the inline-end edge.
    - **Closing it.** A drag back, a tap outside, or Escape closes it.
    - **Mouse.** A mouse drag does nothing.
    - **Taps.** A tap with less than 8 px of movement isn't a swipe, so the row's link still works.
    - **The menu.** Separately, a `DropdownMenu` trigger button (44 px, `MoreVerticalIcon`, `aria-label="Actions for {name}"`) sits at the row's inline-end and lists the same actions. An `href` action renders as an `<a>` item.
    - **No actions.** With `actions.length === 0`, there's no swipe and no menu button.
  - `callBackNumber(call: { callback_number: string | null; caller_id: string | null }): string | null`. It returns `dialable(callback_number)`, otherwise `dialable(caller_id)`, otherwise `null`. Use the existing `dialable` that `MessageRow` imports.
  - `useMarkReturned(): (call: { id: number; tenant_id: number }) => Promise<void>`. It calls `markReturned(id, true, tenant_id)` and shows the toast "Marked as returned" with "Undo", which calls `markReturned(id, false, tenant_id)`. Both paths invalidate `dashboardKeys.all` and `callLogKeys.all`. A failed mark shows `toast.error("Couldn't mark it as returned. Try again.")` and rejects. A failed undo shows `toast.error("Couldn't undo. Try again from the call's page.")`.

- [ ] **Step 1: Write the failing tests:**
  - `SwipeRow`: a horizontal pointer drag of 80 px (pointerType "touch") shows "Call back" and "Mark returned"; a drag of 80 px down and 30 px across doesn't; a mouse drag doesn't; a tap (3 px) on the child link navigates; the menu button "Actions for Ann" lists both actions; with `actions=[]` there's no menu button; under `dir="rtl"` the swipe is a drag to the right.
  - `useMarkReturned`: it marks and shows the toast; Undo sends `returned: false` with the same `tenant_id` (MSW records the body); a failed undo shows the error toast.
  - `callBackNumber`: callback first, then caller ID, `null` for withheld (`""`, `null`, "anonymous") — whatever `dialable` treats as not dialable.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement the three files.** `MessagesPage.onMarked` keeps its refocus logic and calls the hook's toast in place of its own. `MessageRow` keeps its own mutation, so the dashboard card is unchanged.
- [ ] **Step 4: Run the new tests plus `MessagesPage.test.tsx`, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): swipe rows with an actions menu, and one Mark returned with Undo (#56)`.

---

### Task 3: Call logs and Messages as rows on phones

**Files:**
- Create: `frontend/src/features/call-logs/CallLogRows.tsx`
- Create: `frontend/src/features/call-logs/FilterSheet.tsx`
- Modify: `frontend/src/features/call-logs/CallLogsPage.tsx` (on phones: rows, a find box with a Filter button, the chips; the table and `FilterBar` card only from 768 px)
- Modify: `frontend/src/features/call-logs/FilterBar.tsx` (export a `FilterFields` part that the sheet reuses, without the search box; desktop output unchanged)
- Modify: `frontend/src/features/messages/MessagesPage.tsx` (on phones, each `MessageRow` sits in a `SwipeRow`)
- Test: `frontend/src/features/call-logs/CallLogRows.test.tsx`, and add to `MessagesPage.test.tsx`

**Interfaces:**
- Consumes: `SwipeRow`, `RowAction`, `callBackNumber` and `useMarkReturned` from Task 2, and `CallLog.callback_number` from Task 1.
- Produces: `CallLogRows({ rows, zone, linkSearch, activeId, canMark }: {...})`, a `ul` of `SwipeRow`s.

**Each row** is one link to `/call-logs/{id}{linkSearch}`, with `data-call-id`, so `returnFocus` keeps working. It shows:
- **Line 1:** the time (`formatDateTime(started_at, zone)`), then the caller's name ("Unknown caller").
- **Line 2:** `callReasonLabel(intent_detected)`, cut short with an ellipsis (`truncate`).
- **Inline-end:** `DispositionBadge` and the duration (`formatDuration`). The other badges (test, flagged, spam, attention, spoken) follow the outcome pill and wrap.

**Its actions:**
- "Call back", a `tel:` href, when `callBackNumber(log)` isn't `null`.
- "Mark returned", for `disposition === "voicemail" && !returned_at && canMark`. It calls `useMarkReturned`.

**On phones, the page shows:**
- The find box, `type="search"`, `text-base`, labelled "Search calls". It's bound to the `q` filter with the same debounce.
- A "Filter" button opening `FilterSheet`, a bottom `Sheet` titled "Filter calls" that holds `FilterFields`. Its "Show calls" button closes it.
- `FilterChips`, unchanged.
- The pagination, unchanged.
- The skeleton: three 64 px row skeletons.

`activeCount` for the button counts every active filter except `q`.

**Messages on phones:** each `MessageRow` is wrapped in `SwipeRow` with "Call back" (`callBackNumber`) and "Mark returned" (with `canMark`). The visible buttons in `MessageRow` stay.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - Rows render with no `table`, showing the name, the reason and the outcome.
  - A row's link goes to the call.
  - A message call's actions menu has "Call back" (`tel:+971…` from `callback_number`) and "Mark returned", and choosing it sends the mark and shows "Marked as returned".
  - A withheld caller with no callback number has neither "Call back" nor a menu button when there's nothing to mark.
  - A super admin's row is marked with the row's own `tenant_id`.
  - "Filter (1)" with a disposition filter in the URL, which shows as a chip; removing the chip refetches without it.
  - The Filter sheet holds the disposition select and "Show calls" closes it.
  - At 1024 px, the table is still there.
  - Messages at 375 px: a row's menu has "Call back" and "Mark returned".
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Keep `CallLogTable` as it is for 768 px and up.
- [ ] **Step 4: Run `CallLogsPage.test.tsx`, `CallLogRows.test.tsx`, `MessagesPage.test.tsx`, `tsc` and `lint`.** All pass, and the desktop tests are unchanged.
- [ ] **Step 5: Commit:** `feat(phone): call logs and messages as rows, with a filter sheet and swipe actions (#56)`.

---

### Task 4: A call full screen on phones

**Files:**
- Modify: `frontend/src/features/call-logs/CallDetailSheet.tsx`
- Test: add a `describe("on phones")` block to `frontend/src/features/call-logs/CallDetailSheet.test.tsx`

**Interfaces:**
- Consumes: `callBackNumber` and `useMarkReturned` from Task 2.
- Produces: no new exports. `CallDetailRoute` and `CallDetailView` gain phone behaviour.

**On phones, the sheet:**
- **Covers the screen.** `SheetContent` uses `side="bottom"` with `h-dvh max-h-none rounded-none` and `pb-[env(safe-area-inset-bottom)]`, and covers the strip and tab bar (decision 10).
- **Closes back where you came from.** Closing calls `navigate(-1)` when the history entry came from inside the app (`location.key !== "default"`), otherwise it goes to `/call-logs`. Desktop keeps today's close.

**The order, top to bottom:**
1. The header: name, status badges, subtitle, and the existing buttons row (copy link, resend, share, block), which wraps.
2. **Message left.**
3. **AI summary**, then **Action items**. When the call wasn't only in English, a muted line under the summary reads `Spoken in {languageNames}` (the existing `spokenBadge` text).
4. **Transcript**, inside `<details>`, closed by default, with "Transcript" as its `summary` (44 px target).
5. The **Details** `dl`.
6. Appointments.

**The action bar** is fixed at the bottom of the sheet, with `border-t`, `bg-card` and safe-area padding. It has two `h-12` buttons:
- "Call back", a `tel:` link, only when `callBackNumber(call)` isn't `null`.
- For `disposition === "voicemail"` with `calls.mark_returned`: "Mark returned", or "Mark as waiting" when `returned_at` is set. Mark returned uses `useMarkReturned`. Mark as waiting calls `markReturned(id, false, tenant_id)` and invalidates as `ReturnedControl` does.

With no button to show, there's no bar. On phones, the header doesn't also show `ReturnedControl`.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - The section headings come in the order Message left, AI summary, Transcript, then details.
  - The transcript is collapsed until its summary is pressed.
  - The action bar has "Call back" with `href="tel:+971…"` and "Mark returned"; pressing it shows "Marked as returned", and after the refetch the button reads "Mark as waiting".
  - A withheld caller with no callback number on a put-through call shows no action bar.
  - Opened from `/messages` (MemoryRouter entries `["/messages", "/call-logs/5"]`), closing returns to `/messages`.
  - At 1024 px, the existing desktop tests pass untouched.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.** Keep the desktop render path byte-for-byte: branch on `useIsMobile()` at the top of `CallDetailView` and `CallDetailRoute`.
- [ ] **Step 4: Run `CallDetailSheet.test.tsx`, `tsc` and `lint`.** All pass.
- [ ] **Step 5: Commit:** `feat(phone): a call opens full screen, message first, with Call back and Mark returned at the bottom (#56)`.

---

### Task 5: The dashboard's first screen on phones

**Files:**
- Create: `frontend/src/features/dashboard/PeriodMenu.tsx`
- Create: `frontend/src/features/dashboard/HoursLine.tsx`
- Modify: `frontend/src/features/dashboard/HeadlineNumbers.tsx` (`compact` prop)
- Modify: `frontend/src/features/dashboard/ByOrganisation.tsx` (rows on phones)
- Modify: `frontend/src/features/dashboard/DashboardPage.tsx` (phone order)
- Modify: `CHANGELOG.md` (`[Unreleased]` → Added: one bullet for PR 2, in the style of PR 1's phone bullet), `README.md` (the phone line in the feature list, if PR 1 added one)
- Test: `frontend/src/features/dashboard/PeriodMenu.test.tsx`, and add a `describe("on phones")` to `DashboardPage.test.tsx`

**Interfaces:**
- Consumes: `DateRangePicker`'s `Calendar` (export it if it isn't exported already: it is, `export function Calendar`), `describePeriod`, `isPreset` and `PeriodParams` from `./period`, `OrganisationBand`'s `row`, and `StatusWord`/`DayStrip` from `@/features/board`.
- Produces:
  - `PeriodMenu({ value, onChange })`. Its trigger is a `DropdownMenu`, 44 px, labelled with the period's name and a `ChevronDownIcon`. The items are the four quick dates, as checkbox or radio items showing the current one, then "Dates…". "Dates…" opens a `Popover` (or `Dialog`) holding `<Calendar initial onDone />`, and focus returns to the trigger after it closes.
  - `HoursLine({ row })`, one 44 px button. It shows `StatusWord` inline ("Open · until 21:00", as `StatusWord` already words it) and the `DayStrip` without its scale. Pressing it toggles the full `OrganisationBand` open below it (`aria-expanded`, `aria-controls`). Rule, recorded in the PR: the spec's "scrolls to the hours section" becomes "opens it here", because on phones the band is the hours section.
  - `HeadlineNumbers({ stats, zones, compact })`. With `compact`, there are three tiles per row, in the order Calls, Handled, Avg call, then Hung up early and Minutes. Each uses the short label (as above) on one line (`truncate`), with the full label as the group's accessible name. There's no sparkline, and the change line stays.

**On phones, the dashboard (one organisation's, and the group's) runs in this order:**
1. The title, with `PeriodMenu` in place of `DateRangePicker`.
2. `HoursLine`, on one organisation's dashboard only.
3. `MessagesToReturn`, on one organisation's dashboard only.
4. The compact tiles.
5. The chart.
6. The remaining sections in today's phone order.

**By organisation on phones** shows one row per organisation: the name with its `OrgPlate`, a secondary line with calls and handled, and its status. Each row links where the desktop row links. The sort control stays above the rows.

- [ ] **Step 1: Write the failing tests (at 375 px):**
  - `PeriodMenu`: choosing "7 days" calls `onChange({range:"7d"})`; "Dates…" opens the calendar; the trigger reads the chosen dates' description.
  - On one organisation's dashboard, these come in DOM order: the period menu, the hours line, Messages to return, the "Calls" tile, then the chart.
  - The quick-dates group isn't there.
  - Pressing the hours line shows the band (`aria-expanded="true"`).
  - The group dashboard shows organisations as rows with no `table`.
  - At 1024 px, the existing dashboard tests pass untouched.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement**, and add the CHANGELOG bullet.
- [ ] **Step 4: Run `DashboardPage.test.tsx`, `sections.test.tsx`, `DateRangePicker.test.tsx`, `PeriodMenu.test.tsx`, then the full `npx vitest run`, `tsc`, `lint` and `npm run build` (≤ 200 KB).** Only the known WaitingAudio failure remains.
- [ ] **Step 5: Commit:** `feat(phone): the dashboard opens on what needs you, with one period menu and an hours line (#56)`.
