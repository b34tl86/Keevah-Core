# Phone shell, live strip and Messages (#56, PR 1 of 3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On phones (below 768 px), Keevah gets a bottom tab bar (Dashboard, Calls, Messages, More), a live strip with a sheet of live calls on every page, a Messages page with paging, and a More page.

**Architecture:**
- The live-calls stream moves from DashboardPage into a provider in AppShell, so the strip, the sheet and the dashboard share one connection.
- The phone pieces render only when `useIsMobile()` is true. Tablet and desktop stay as they are.
- The one backend change is `offset` on `GET /api/call-logs/messages`.

**Tech Stack:** React 19, React Router (lazy routes in `frontend/src/router.tsx`), TanStack Query, Tailwind with the tokens in `frontend/src/index.css`, shadcn `Sheet`, vitest with MSW, FastAPI and pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-phone-layout-design.md`. Read its "Design (Option B)" section and "Decisions from the builder check", items 1–11 and 20–22.

## Global Constraints
- **Phone only.** Everything new renders only below 768 px (`useIsMobile()` from `@/hooks/use-mobile`). At 768 px and up the DOM is unchanged.
- **Colours.** Only existing tokens: Sign-Panel Charcoal (`bg-sidebar`), Sign-Panel Active (`bg-sidebar-accent`), Board Head Black, the signage yellow (`--wayfinding`) and the tone colours. Check the class names in index.css. There are no new colours.
- **Sizes.**
  - Tab bar: 64 px plus `env(safe-area-inset-bottom)`.
  - Strip: 60 px.
  - Every tap target: at least 44 px.
  - Sheet action buttons: 48 px.
- **Copy, exact:**
  - "N on the line now" (singular "1 on the line now").
  - Strip button name: "N on the line now. Open live calls".
  - Announcement when the count reaches zero: "Nobody on the line".
  - Tab labels: "Dashboard", "Calls", "Messages", "More".
  - Badge: "99+" above 99.
  - Load more button: "Load more".
  - Undo toast: "Marked as returned" with the action "Undo".
- **Logical properties.** New components use `ps-`, `pe-`, `ms-`, `me-`, `start-` and `end-`, never `pl-`, `pr-`, `left-` or `right-`.
- **Motion.** The strip slides in and out over 150 ms, and doesn't slide under `motion-reduce`.
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - **Backend:** in container keevah-py, copied to `/pphone`, because `/src` is read-only:
    `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/phone/ /pphone/ && mkdir -p /pphone/frontend/src/lib && rsync -a /src/.worktrees/phone/frontend/src/lib/role-caps.json /pphone/frontend/src/lib/ && cd /pphone && python -m pytest -q -p no:cacheprovider <files>"`
  - **Frontend:** in `frontend/`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit` and `npm run lint`. If `frontend/node_modules` is missing in the worktree, create a junction to `G:/Projects/Keeva/frontend/node_modules`.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation" fails in the full vitest run, and that's accepted.

## Review Focus
1. **An operator with no active organisation.** The strip counts calls across all organisations, and "Take" on a call uses that call's `tenant_id`. Test in Task 4.
2. **The stream is reconnecting.** The strip keeps showing the last known calls and doesn't flash away. Test in Task 4.
3. **The call open in the sheet ends.** Its card goes away, and the sheet closes itself when the count reaches 0. Test in Task 4.
4. **A person without `dashboard.view`.** No stream is opened (no EventSource), and there's no strip. Test in Task 1.
5. **Messages with more than 99 to return.** The badge reads "99+", and "Load more" stops when every message is shown. Test in Task 3.

---

### Task 1: One live-calls stream for the whole app

**Files:**
- Create: `frontend/src/features/live/LiveCallsProvider.tsx`
- Modify: `frontend/src/components/layout/AppShell.tsx` (wrap `ShellContent` in the provider)
- Modify: `frontend/src/features/dashboard/DashboardPage.tsx:85` (read from the provider instead of calling `useLiveCalls`)
- Test: `frontend/src/features/live/LiveCallsProvider.test.tsx`

**Interfaces:**
- Consumes: `useLiveCalls({ onCallEnded, organisation })` from `features/dashboard/use-live-calls.ts`, and `can(user, cap)` from `@/lib/capabilities`.
- Produces:
  - `LiveCallsProvider({ children })`.
  - `useLiveCallsContext(): { enabled: boolean; status: LiveState; calls: LiveCall[] }`, where `calls` is already filtered to the active organisation for operators who have one, the same filter DashboardPage applies today.
  - `useOnCallEnded(listener: (uuid: string) => void): void`, which subscribes for the component's lifetime.

- [ ] **Step 1:** Write the failing tests:
  - `opens no stream without dashboard.view`: render the provider for a user whose caps lack `dashboard.view`. Assert that `EventSource` was never constructed (stub `global.EventSource` with a `vi.fn()`) and that `enabled === false`.
  - `shares one stream between two readers`: two consumers, and the EventSource is constructed exactly once.
  - `filters an operator's calls to the active organisation`: an operator with `active.tenant_id = 7` receives calls for tenants 7 and 9, and the context gives only tenant 7's.
  - `calls every ended listener`: two `useOnCallEnded` listeners both receive the uuid from a `call_ended` event.
- [ ] **Step 2:** Run `npx vitest run src/features/live/LiveCallsProvider.test.tsx`. It should fail because the module isn't found.
- [ ] **Step 3:** Implement the provider.
  - When `enabled` is false it doesn't call `useLiveCalls`. Split it into an inner component so the hook is never called conditionally.
  - The ended listeners are a `Set` in a ref.
  - In DashboardPage, replace its `useLiveCalls(...)` call and the `calls` filter with `useLiveCallsContext()`, and register its existing `onCallEnded` through `useOnCallEnded`.
- [ ] **Step 4:** Run the new test, then `npx vitest run src/features/dashboard`. Everything should pass.
- [ ] **Step 5:** Commit: `refactor(live): one live-calls stream for the whole app, shared by the dashboard (#56)`.

### Task 2: Paging for messages to return (backend)

**Files:**
- Modify: `backend/routers/call_logs.py:106-117` (`list_messages`)
- Modify: `frontend/src/features/dashboard/api.ts` (`messagesQuery` gains `offset`)
- Test: `tests/test_messages.py`

**Interfaces:**
- Produces:
  - `GET /api/call-logs/messages?limit=&offset=`, where `offset` is an int ≥ 0 and defaults to 0.
  - `messagesQuery(scope: { tenant_id?: number }, limit: number, offset = 0)`, with its key gaining `offset`.

- [ ] **Step 1:** Write the failing test `test_messages_page_with_offset`.
  - Make 30 voicemails a minute apart.
  - `GET ?limit=25` returns 25 items, newest first, with `total == 30`.
  - `GET ?limit=25&offset=25` returns the remaining 5 with no overlap.
  - `offset=-1` gives 422.
- [ ] **Step 2:** Run `tests/test_messages.py` with the backend command. It should fail with 25 items on the second call.
- [ ] **Step 3:** Add `offset: int = Query(0, ge=0)` and `.offset(offset)`. Keep `limit` capped at 50.
- [ ] **Step 4:** Run `tests/test_messages.py tests/test_public_api.py tests/test_department_scope.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(messages): page through messages to return with offset (#56)`.

### Task 3: Messages page, with its badge count

**Files:**
- Create: `frontend/src/features/messages/MessagesPage.tsx`
- Create: `frontend/src/features/messages/use-messages-total.ts`
- Modify: `frontend/src/router.tsx` (add `messages` under the existing `RequireCap cap="calls.view"` block at line 55)
- Test: `frontend/src/features/messages/MessagesPage.test.tsx`

**Interfaces:**
- Consumes:
  - `messagesQuery` from Task 2.
  - `markReturned(id, returned, tenantId)` from `features/call-logs/api.ts`.
  - The row look and helpers of `features/dashboard/MessagesToReturn.tsx`. Extract its row into an exported `MessageRow({ message, zone, canMark, onMarked })` there rather than copying it.
- Produces:
  - Route `/messages`.
  - `useMessagesTotal(): number | null`, which uses `messagesQuery(scope, 1)` with `refetchInterval: 60_000`. The scope is `{ tenant_id }` for operators with an active organisation, otherwise `{}`.
  - `badgeText(n: number): string`, which returns `"99+"` when n > 99.

- [ ] **Step 1:** Write the failing tests:
  - `lists 25 then loads more`: MSW serves `total: 30`. The first render shows 25 rows, and clicking "Load more" shows 30, after which the button is gone.
  - `marks a message returned with undo`: clicking "Mark returned" POSTs and shows the toast "Marked as returned". Clicking "Undo" sends the DELETE.
  - `badgeText`: `badgeText(5) === "5"`, `badgeText(100) === "99+"`.
  - `shows the empty state`: with 0 messages, the text "No messages to return." appears.
- [ ] **Step 2:** Run them. They should fail because the module isn't found.
- [ ] **Step 3:** Implement the page.
  - Title "Messages to return".
  - The pages are accumulated with `useInfiniteQuery`, or with a list of offsets, 25 per page.
  - Uses `toast` from sonner with an `action` for Undo.
  - It works at every width, but isn't added to the sidebar.
- [ ] **Step 4:** Run the tests, then `npx vitest run src/features/dashboard`. They should pass.
- [ ] **Step 5:** Commit: `feat(messages): a Messages page with Load more and undo (#56)`.

### Task 4: Live strip and live calls sheet

**Files:**
- Create: `frontend/src/features/live/LiveStrip.tsx`
- Create: `frontend/src/features/live/LiveCallsSheet.tsx`
- Create: `frontend/src/features/live/pick-call.ts`
- Test: `frontend/src/features/live/LiveStrip.test.tsx` and `frontend/src/features/live/pick-call.test.ts`

**Interfaces:**
- Consumes:
  - `useLiveCallsContext` from Task 1.
  - `TakeCall({ call })` and `SendToFallback({ call })` from `features/dashboard`.
  - The card content of `LiveCallDialog.tsx`. Reuse its `AttentionLine` and the status/label helpers; don't duplicate them.
- Produces:
  - `pickCall(calls: LiveCall[]): LiveCall | null`: among calls with `needs_attention`, the earliest `started_at`; otherwise the earliest `started_at` overall; `null` when there are none.
  - `LiveStrip()`, which renders nothing when `!enabled` or there are 0 calls.
  - `LiveCallsSheet({ open, onOpenChange })`.
  - `useAnnounce(count: number): string`: a throttled polite message that changes at most once every 10 s and always ends on the latest count, with "Nobody on the line" at 0.

- [ ] **Step 1:** Write the failing tests:
  - `pickCall` has three cases:
    - one waiting call among older calls → the waiting one;
    - two waiting calls → the earlier one;
    - no calls → null.
  - `strip shows the count and opens the sheet`: with 2 calls, the button is named "2 on the line now. Open live calls". Clicking it shows a dialog with 2 cards, each with "Send to fallback".
  - `strip hides at zero and the sheet closes`: re-render with 0 calls. The strip is gone and the dialog closes.
  - `keeps the calls while reconnecting`: status "reconnecting" with 1 call still shows the strip.
  - `uses each call's own organisation`: for an operator with no active organisation, the TakeCall options request for a call on tenant 9 goes to `/api/live-calls/options?tenant_id=9`. Assert with an MSW handler.
  - `useAnnounce`: with fake timers, counts 1→2→3 within 10 s announce once at the start and then "3 on the line now" at 10 s. A count of 0 announces "Nobody on the line".
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
  - **Strip:** Board Head Black, with an inset 4 px wayfinding bar on the inline-start edge, white "N on the line now", and a line in `text-board-head-ink` naming `pickCall`'s caller, reason and running time (`elapsedSince`).
  - **"Take":** rendered with the picked call's `TakeCall` only when TakeCall would render. If TakeCall needs a variant prop to render compact, add one.
  - **Sheet:** the shadcn `Sheet` with `side="bottom"`, at most 85% of the viewport height, with a close button named "Close live calls".
- [ ] **Step 4:** Run the tests. They should pass.
- [ ] **Step 5:** Commit: `feat(live): a live strip on every page and a sheet of live calls for phones (#56)`.

### Task 5: Phone tab bar, More page and the shell

**Files:**
- Create: `frontend/src/components/layout/PhoneTabBar.tsx`
- Create: `frontend/src/components/layout/MorePage.tsx`
- Modify: `frontend/src/components/layout/nav.ts` (add `phoneTabs(me)` and `moreItems(me)`)
- Modify: `frontend/src/components/layout/AppShell.tsx`. On phones:
  - hide `SidebarTrigger`, `HeaderClock` and `ThemeMenu`;
  - render `<LiveStrip/>` and `<PhoneTabBar/>` fixed at the bottom;
  - add bottom padding to `main` equal to the tab bar, plus the strip while it shows.
- Modify: `frontend/src/components/layout/HeaderMenus.tsx`. On phones, `UserMenu` gains the clock as its first line and the three theme choices (Light, Dark, System) as menu items.
- Modify: `frontend/src/router.tsx` (route `/more`, with no capability needed)
- Modify: `frontend/src/components/layout/AppSidebar.tsx`, only if needed so it never mounts its mobile sheet on phones.
- Test: `frontend/src/components/layout/PhoneTabBar.test.tsx` and `frontend/src/components/layout/nav.test.ts`

**Interfaces:**
- Consumes: `NAV_GROUPS`, `navItemVisible`, `useMessagesTotal` and `badgeText` (Task 3), and `LiveStrip` (Task 4).
- Produces:
  - `phoneTabs(me: Me): Array<{ to: string; label: "Dashboard" | "Calls" | "Messages" | "More"; end?: boolean }>`:
    - Dashboard shows when the `/` item for this person is visible;
    - Calls and Messages show with `calls.view`;
    - More is always there.
  - `moreItems(me: Me): Array<{ label: string; items: NavItem[] }>`: the visible `NAV_GROUPS` items minus `/` and `/call-logs`, in their groups, plus a final group with My account (`/account`).

- [ ] **Step 1:** Write the failing tests:
  - `nav.test.ts`:
    - an owner gets all four tabs;
    - a member without `calls.view` gets Dashboard and More;
    - `moreItems` for an owner contains Appointments, Reports, Settings and Audit log, plus My account, and not Call logs;
    - an operator's contains System health.
  - `PhoneTabBar.test.tsx`:
    - at 375 px wide (mock `matchMedia` and `innerWidth`), a `nav` named "Main" has the current tab with `aria-current="page"`;
    - the Messages badge reads "99+" when the total is 120;
    - at 1024 px the tab bar isn't rendered.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
  - The current tab gets `bg-sidebar-accent`, white semibold text, and `shadow-[inset_0_3px_0_var(--wayfinding)]`.
  - The tabs share the width with grid columns equal to the number of tabs.
  - The More page is the title "More" plus grouped links styled like the Settings rail on the ground, each row 52 px.
- [ ] **Step 4:** Run the new tests, then the full `npx vitest run`, `npx tsc -b --noEmit` and `npm run lint`. Everything should pass except the known WaitingAudio test.
- [ ] **Step 5:** Commit: `feat(phone): bottom tab bar, More page and a phone header (#56)`.

### Task 6: Dashboard hides its Live card on phones; docs

**Files:**
- Modify: `frontend/src/features/dashboard/DashboardPage.tsx` (don't render the `LiveCalls` section when `useIsMobile()`)
- Modify: `DESIGN.md` (a new "Phones" section under Layout: the breakpoint, the tab bar, the live strip and sheet, and the stacking order "tab bar, then a page's fixed bar, then the strip")
- Modify: `CHANGELOG.md` (`[Unreleased]` → Added: "**Phones get a tab bar and a live strip.**", one paragraph in plain words)
- Modify: `docs/admin-and-settings.md` or the user guide page that describes the dashboard. Find it with grep for "Live calls". Add one paragraph on phones.
- Test: `frontend/src/features/dashboard/DashboardPage.test.tsx`

- [ ] **Step 1:** Write the failing test `phones show no Live calls card`: at 375 px the heading "Live calls" is absent, and at 1280 px it's present.
- [ ] **Step 2:** Run it. It should fail.
- [ ] **Step 3:** Implement it and write the docs.
- [ ] **Step 4:** Run the full frontend checks from the Global Constraints, then the backend run of `tests/test_messages.py tests/test_permission_matrix.py`. The matrix needs no new rows, because the route and its capability are unchanged.
- [ ] **Step 5:** Commit: `feat(phone): the dashboard leaves live calls to the strip on phones; docs (#56)`.
