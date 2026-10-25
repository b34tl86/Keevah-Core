# Dashboard v2 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the eight approved items to the dashboard: status pill and alert strip, sparklines in the tiles, busiest-times heatmap, what callers wanted, messages to return, transfers by department, a sortable organisation table with After hours and Messages columns, legend toggles and "updated N s ago".

**Architecture:** Two new tally facts (`after_hours` on `call_tallies`, a `call_tally_breakdowns` table for intents and departments) are written in the ingest transaction with the same atomic upsert as the tally and backfilled once; `build_stats` reads them into new `Stats` fields. Messages to return are a `returned_at` column on `call_logs` plus three small call-log endpoints. The frontend adds four sections and a header status, keeps the one `DashboardPage` composition, and moves "on the line now" into Live calls.

**Tech Stack:** FastAPI + SQLAlchemy 2 (SQLite, `insert(...).on_conflict_do_update`), pytest; React 19 + TypeScript + TanStack Query, vitest + MSW, oxlint, Tailwind tokens from `DESIGN.md`.

**Spec:** `docs/superpowers/specs/2026-10-25-dashboard-v2-design.md` (and the mockup it records: https://claude.ai/artifact/TahE9Vd9XL4R3ZrPdJWa5e).

## Global Constraints

- British spelling in all copy; plain words; a state is a dot plus a word, never colour alone.
- Series colours only from `--series-1..8`; yellow only for "now"/location; heatmap shades validated with the dataviz validator against `#ffffff` (light) and `#1c2127` (dark).
- Every chart has a table alternative and an `aria-label` sentence.
- Client staff receive only their organisation's data; scoping in the API.
- Frontend: `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` (12 warnings baseline, none new), `npm run build` initial JS < 200 KB. Backend: `.venv/bin/python -m pytest -q` green; `uvx ruff check` clean on changed files.
- Commits end with `Co-Authored-By: Claude Fable 5.1 <noreply@anthropic.com>`. Never stage `backend/main.py`'s agent_office lines or `backend/routers/agent_office.py` (another session's work).

## Review Focus

- **A transfer to an extension no longer in the department list.** `departments` must still count it, as `ext 1001`, never crash or drop it. Tested in Task 1.
- **An organisation with no opening hours.** `after_hours` is `null` in `OrgStats` and the table shows "—", not 0 or a misleading count. Tested in Tasks 2 and 6.
- **Marking a message returned from the wrong organisation.** An admin posting to another organisation's call id gets 404, not 403 (no existence leak), and nothing changes. Tested in Task 3.
- **The alert strip for client staff.** When telephony is down, the strip shows the plain state, never `127.0.0.1:4573`. Tested in Task 4.
- **Hiding every organisation in the legend.** The chart shows "Every organisation is hidden" rather than an empty axis frame, and the table alternative still lists them. Tested in Task 5.

---

### Task 1: Tally breakdowns and after-hours counts (backend)

**Files:**
- Create: `backend/models/call_tally_breakdown.py`
- Modify: `backend/models/__init__.py`, `backend/models/call_tally.py` (add `after_hours`), `backend/services/call_tally.py`, `backend/database.py` (`_ensure_column(conn, "call_tallies", "after_hours", "INTEGER NOT NULL DEFAULT 0")`), `backend/main.py` (nothing: `backfill` is already called; it gains the v2 pass)
- Test: `tests/test_call_tally.py`

**Interfaces:**
- Produces: `CallTallyBreakdown(tenant_id, local_date, kind: str, key: str, calls: int)`, unique `(tenant_id, local_date, kind, key)`. `call_tally.record(db, tenant, log)` now also upserts `after_hours` and two breakdown rows. `call_tally.department_name(tenant, extension) -> str` (name from `tenant.department_extensions` reversed, else `f"ext {extension}"`). `call_tally.is_after_hours(tenant, started_at) -> bool | None` (None when `tenant.opening_hours` is falsy; uses `telephony.hours.office_status`). `call_tally.backfill(db) -> int` runs the v1 pass (unchanged) and a v2 pass under marker `call_tally_backfilled_v2` that fills `after_hours` and breakdowns from `call_logs`.

- [ ] **Step 1: Write the failing tests** in `tests/test_call_tally.py`:

```python
def test_a_call_outside_opening_hours_counts_as_after_hours(db):
    tenant = make_tenant(db)
    tenant.time_zone = "Asia/Dubai"
    tenant.opening_hours = {"mon": [["09:00", "18:00"]], "tue": [["09:00", "18:00"]], "wed": [["09:00", "18:00"]],
                            "thu": [["09:00", "18:00"]], "fri": [["09:00", "18:00"]], "sat": [], "sun": []}
    db.commit()
    _ingest(db, tenant, datetime(2026, 10, 20, 5, 0))   # 09:00 Dubai, Tuesday: open
    _ingest(db, tenant, datetime(2026, 10, 20, 16, 0))  # 20:00 Dubai: closed
    rows = {r.hour: r for r in db.scalars(select(CallTally))}
    assert rows[9].after_hours == 0 and rows[20].after_hours == 1

def test_no_opening_hours_means_nothing_is_after_hours(db):
    tenant = make_tenant(db)
    _ingest(db, tenant, datetime(2026, 10, 20, 2, 0))
    assert db.scalars(select(CallTally)).one().after_hours == 0
    assert call_tally.is_after_hours(tenant, datetime(2026, 10, 20, 2, 0)) is None

def test_intent_and_department_are_counted_per_day(db):
    tenant = make_tenant(db)  # department_extensions {"billing": "1001", "support": "1002"}
    _ingest(db, tenant, datetime(2026, 10, 20, 9, 0), intent="billing_inquiry")
    _ingest(db, tenant, datetime(2026, 10, 20, 10, 0), intent="billing_inquiry",
            disposition=Disposition.transferred, extension="1001")
    _ingest(db, tenant, datetime(2026, 10, 20, 11, 0), intent=None,
            disposition=Disposition.transferred, extension="1999")
    rows = {(r.kind, r.key): r.calls for r in db.scalars(select(CallTallyBreakdown))}
    assert rows == {("intent", "billing_inquiry"): 2, ("intent", "none"): 1,
                    ("department", "billing"): 1, ("department", "ext 1999"): 1}

def test_backfill_v2_fills_breakdowns_and_after_hours_once(db):
    tenant = make_tenant(db)
    make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 9, 30), intent_detected="sales")
    assert call_tally.backfill(db) == 1
    assert {r.key for r in db.scalars(select(CallTallyBreakdown)) if r.kind == "intent"} == {"sales"}
    assert call_tally.backfill(db) == 0
```

`_ingest` gains keyword arguments `intent=None`, `extension=None` passed through to `CallLogIngest(intent_detected=..., transferred_to_extension=...)`. Keep the two existing "saved at once" tests; they must still pass with the extra upserts.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_call_tally.py -q`. Expected: the four new tests fail (`AttributeError: after_hours`, `ImportError: CallTallyBreakdown`).

- [ ] **Step 3: Implement.** Model, column, `_ensure_column`, `is_after_hours` (returns `None` without hours; otherwise `not office_status(tenant.opening_hours, tenant.time_zone, started_at.replace(tzinfo=UTC)).open`), `department_name`, `record` (three upserts in one function; `after_hours` added as 0 or 1), and the v2 backfill (group rows in Python per tenant as the v1 pass does; one marker write).

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_call_tally.py tests/test_dashboard_stats.py tests/test_group_dashboard_api.py -q`. Expected: all pass. Then `uvx ruff check backend/services/call_tally.py backend/models/call_tally_breakdown.py tests/test_call_tally.py`. Expected: "All checks passed!".

- [ ] **Step 5: Commit** `feat: tally after-hours calls and intent/department breakdowns`.

---

### Task 2: Stats additions (backend)

**Files:**
- Modify: `backend/services/dashboard_stats.py`, `backend/routers/dashboard.py` (no signature change; `build_stats` already receives tenants)
- Test: `tests/test_dashboard_stats.py`

**Interfaces:**
- Consumes: Task 1's models.
- Produces, on `Stats`: `by_weekday_hour: list[list[int]]` (7 lists of 24, Monday first; `[]` when `granularity == "hour"`), `intents: dict[str, int]`, `departments: dict[str, int]`. On `Bucket`: `handled: int`, `abandoned: int`, `seconds: int`. On `OrgStats`: `after_hours: int | None`, `messages: int`.

- [ ] **Step 1: Write the failing tests** (use the file's existing helpers for tenants, tally rows and `Period`):

```python
def test_buckets_carry_handled_abandoned_and_seconds(db, tenant):
    _tally(db, tenant, calls=3, completed=2, abandoned=1, seconds=180, day=date(2026, 10, 20), hour=9)
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 19), date(2026, 10, 21)), UTC_ZONE)
    b = stats.buckets[1]
    assert (b.handled, b.abandoned, b.seconds) == (2, 1, 180)

def test_weekday_hour_grid_is_seven_by_twenty_four(db, tenant):
    _tally(db, tenant, calls=4, day=date(2026, 10, 20), hour=10)  # a Tuesday
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 19), date(2026, 10, 25)), UTC_ZONE)
    assert len(stats.by_weekday_hour) == 7 and all(len(r) == 24 for r in stats.by_weekday_hour)
    assert stats.by_weekday_hour[1][10] == 4

def test_a_single_date_has_no_weekday_grid(db, tenant):
    stats = build_stats(db, [tenant], Period("today", None, None), UTC_ZONE)
    assert stats.by_weekday_hour == []

def test_intents_departments_after_hours_and_messages(db, tenant):
    db.add_all([CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="intent", key="sales", calls=2),
                CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="department", key="billing", calls=1)])
    _tally(db, tenant, calls=3, voicemail=2, after_hours=1, day=date(2026, 10, 20), hour=9)
    tenant.opening_hours = {"mon": [["09:00", "18:00"]]}
    db.commit()
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 20), date(2026, 10, 21)), UTC_ZONE)
    assert stats.intents == {"sales": 2} and stats.departments == {"billing": 1}
    org = stats.organisations[0]
    assert (org.after_hours, org.messages) == (1, 2)

def test_after_hours_is_null_without_opening_hours(db, tenant):
    _tally(db, tenant, calls=3, after_hours=0, day=date(2026, 10, 20), hour=9)
    stats = build_stats(db, [tenant], Period(None, date(2026, 10, 20), date(2026, 10, 21)), UTC_ZONE)
    assert stats.organisations[0].after_hours is None
```

Breakdowns and the previous period: `intents`/`departments` cover the current period only, summed over the organisations in view. The grid uses current-period rows only.

- [ ] **Step 2: Run** the file. Expected: the five new tests fail on missing fields.

- [ ] **Step 3: Implement**: extend `_Sums` with `after_hours`; `Bucket` gets the three sums; a second grouped query over `CallTallyBreakdown` for the current windows (`kind, key, sum(calls)`), filtered per organisation window in Python like the tally rows; the grid as `[[0]*24 for _ in range(7)]` filled by `row.local_date.weekday()`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest tests/test_dashboard_stats.py tests/test_group_dashboard_api.py -q` and `uvx ruff check backend/services/dashboard_stats.py tests/test_dashboard_stats.py`. Expected: pass, clean.

- [ ] **Step 5: Commit** `feat: dashboard stats: per-bucket sums, weekday grid, intents, departments, after hours`.

---

### Task 3: Messages to return (backend)

**Files:**
- Modify: `backend/models/call_log.py` (`returned_at: Mapped[datetime | None]`), `backend/database.py` (`_ensure_column(conn, "call_logs", "returned_at", "DATETIME")`), `backend/schemas/call_log.py` (`returned_at` on `CallLogOut`; new `MessageOut`, `MessagePage`), `backend/routers/call_logs.py`
- Test: `tests/test_messages.py` (new)

**Interfaces:**
- Produces: `GET /api/call-logs/messages?tenant_id=&limit=` → `{"items": [MessageOut], "total": int}` where `MessageOut = {id, tenant_id, caller_id, caller_name, caller_company, callback_number, voicemail_message, started_at}`; unreturned voicemails in the viewer's scope (super admin: `tenant_id` or all), newest first, `limit` default 5 max 50, `total` = all unreturned in scope. `POST /api/call-logs/{id}/returned` → 204 and sets `returned_at = utcnow()`; `DELETE` the same clears it. Both `ADMIN_ROLES`, scoped (404 when the call is outside the scope), audited `call_logs.message_returned` / `call_logs.message_unreturned` with `target_type="call_log"`. A call that isn't a voicemail → 409 "This call didn't leave a message".
- The route `/messages` must be declared before `/{call_id}`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_admin_lists_their_unreturned_messages_newest_first(admin_client, db, tenant):
    old = make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 10, 20, 9, 0),
                        voicemail_message="Call me back", callback_number="+15550002222")
    new = make_call_log(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 10, 21, 9, 0))
    make_call_log(db, tenant, disposition=Disposition.completed)
    body = admin_client.get("/api/call-logs/messages").json()
    assert [m["id"] for m in body["items"]] == [new.id, old.id] and body["total"] == 2
    assert body["items"][1]["callback_number"] == "+15550002222"

def test_marking_returned_hides_it_and_is_audited(admin_client, db, tenant):
    log = make_call_log(db, tenant, disposition=Disposition.voicemail)
    assert admin_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 204
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 0
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "call_logs.message_returned")) is not None
    assert admin_client.delete(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 204
    assert admin_client.get("/api/call-logs/messages").json()["total"] == 1

def test_another_organisations_message_is_not_found(admin_client, db):
    other = make_tenant(db, name="Other Co", subdomain="other")
    log = make_call_log(db, other, disposition=Disposition.voicemail)
    assert admin_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 404

def test_viewers_can_list_but_not_mark(viewer_client, db, tenant):
    log = make_call_log(db, tenant, disposition=Disposition.voicemail)
    assert viewer_client.get("/api/call-logs/messages").status_code == 200
    assert viewer_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 403

def test_a_call_without_a_message_cannot_be_returned(admin_client, db, tenant):
    log = make_call_log(db, tenant, disposition=Disposition.completed)
    assert admin_client.post(f"/api/call-logs/{log.id}/returned", headers=H).status_code == 409
```

`H = {"X-CSRF-Token": "test-csrf-token"}` as in `tests/test_dashboard_status.py`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/test_messages.py -q`. Expected: 404s and attribute errors.

- [ ] **Step 3: Implement**, reusing `scoped_query(user, CallLogFilters(...))` for the list and a `db.get(CallLog, id)` + scope check for the two writes.

- [ ] **Step 4: Run** the full backend suite and `uvx ruff check` on the changed files. Expected: green, clean.

- [ ] **Step 5: Commit** `feat: messages to return: list unreturned voicemails, mark returned`.

---

### Task 4: Frontend data layer, header status, alert strip, tiles with sparklines (frontend UI)

**Files:**
- Modify: `frontend/src/features/dashboard/api.ts` (types for Task 2's fields; `messagesQuery(scope, limit)`, `markReturned(id, returned: boolean)`), `frontend/src/features/dashboard/HeadlineNumbers.tsx`, `frontend/src/features/dashboard/LiveCalls.tsx` (first line "N on the line now · M wrapping up"), `frontend/src/features/dashboard/DashboardPage.tsx`
- Create: `frontend/src/features/dashboard/Sparkline.tsx`, `frontend/src/features/dashboard/StatusPill.tsx`, `frontend/src/features/dashboard/AlertStrip.tsx`, `frontend/src/features/dashboard/UpdatedAgo.tsx`
- Test: `frontend/src/features/dashboard/sections.test.tsx`, `frontend/src/features/dashboard/DashboardPage.test.tsx`

**Interfaces:**
- Consumes: `StatusPanel` (existing), `Stats` with Task 2's fields.
- Produces: `Sparkline({ values: number[], label: string })` (an `aria-hidden` SVG 96×28 when `values.length >= 2`, else null). `StatusPill({ panel: StatusPanel })` → `<a href="#server-status">` with the dot and one of: "Calls are being answered", `${n} thing(s) to look at`, "Calls aren't being answered". `AlertStrip({ panel, detailed })` renders `role="alert"` only when the telephony item is `error`; detail text is `item.detail` when `detailed`, else the plain state word; "Open System health →" only when `detailed`. `UpdatedAgo({ at: number | undefined })` → "updated N s ago" / "updated N min ago" using `useNow()`. `HeadlineNumbers({ stats })` — the `live` prop is removed; five tiles, each with a sparkline from `stats.buckets` (calls, handled, abandoned, seconds→minutes, average per bucket). `LiveCalls` gains `liveCount: number`.

- [ ] **Step 1: Write the failing tests**:
  - sections: `the status pill says what is wrong in plain words` (panel with telephony ok + one warning → text "1 thing to look at", href "#server-status"); `the alert strip appears only when calls aren't being answered` (ok → no alert; error → `role="alert"` containing "Calls aren't being answered"; `detailed={false}` with detail "Not reachable on 127.0.0.1:4573" → the alert does not contain "127.0.0.1"); `tiles carry a sparkline when there are several buckets` (two buckets → 5 `svg[aria-hidden]` inside the tiles; one bucket → none); `the headline numbers no longer include on the line now` (no group named "On the line now").
  - DashboardPage: `the live calls card leads with the count` (stream with two calls → the Live calls region contains "2 on the line now"); `the description says when it was updated` (region/description text matches /updated \d+ s ago/).

- [ ] **Step 2: Run** both files. Expected: the new tests fail.

- [ ] **Step 3: Implement.** Sparkline: polyline in `stroke-muted-foreground`, end dot in `fill-foreground`, no axes. StatusPill colours from tone tokens (`bg-tone-success-bg text-tone-success-fg`, warning, danger). AlertStrip: `bg-tone-danger-bg text-tone-danger-fg`, placed by `DashboardPage` above the header (full width of `main`). Page: pass `dashboard.dataUpdatedAt` to `UpdatedAgo` in the description; `liveCount` into `LiveCalls`.

- [ ] **Step 4: Run** `npx vitest run src/features/dashboard`, `npx tsc -b --noEmit`, `npm run lint`. Expected: pass; 12 warnings.

- [ ] **Step 5: Commit** `feat: dashboard header status, alert strip, tile sparklines, live count in Live calls`.

---

### Task 5: Legend toggles, busiest times, what callers wanted, by department (frontend UI)

**Files:**
- Modify: `frontend/src/features/dashboard/CallsChart.tsx`, `frontend/src/index.css` (six heat tokens `--heat-0..5`, light and dark)
- Create: `frontend/src/features/dashboard/BusiestTimes.tsx`, `frontend/src/features/dashboard/RankedBars.tsx` (shared by the two lists), `frontend/src/features/dashboard/WhatCallersWanted.tsx`, `frontend/src/features/dashboard/ByDepartment.tsx`
- Test: `frontend/src/features/dashboard/sections.test.tsx`

**Interfaces:**
- Produces: `BusiestTimes({ grid: number[][], zoneNote: string })` — a `role="img"` grid with `aria-label` sentence, a one-line reading above it (`busiestSentence(grid)` exported: "Busiest: Tuesdays and Thursdays, 10:00–12:00." using the top cells; "No calls in these dates." when all zero), a legend "None … N+ calls an hour", and a "Show as a table" toggle. `RankedBars({ title, id, items: {key, label, count}[], total, note? })` — bars in `bg-muted-foreground/70`, count and percentage. `WhatCallersWanted({ intents })` maps keys via `INTENT_LABELS = { billing_inquiry: "Billing question", support_request: "Support", sales: "Sales", general: "General enquiry", other: "Something else", none: "No reason recorded" }`. `ByDepartment({ departments })`. `CallsChart` gains legend buttons (`aria-pressed`) that toggle a `hidden: Set<number>`; hidden organisations keep their colour slot; when every series is hidden the plot area says "Every organisation is hidden" and the table still lists all.

- [ ] **Step 1: Write the failing tests**: `the legend hides and shows an organisation` (click "Wayne Trading" → its rects gone, `aria-pressed="false"`; totals row in the table unchanged); `hiding every organisation says so` ; `busiest times reads the grid in a sentence` (grid with Tuesday 10 and 11 highest → text matches /Tuesdays, 10:00–12:00/; `role="img"` present); `what callers wanted labels intents and ranks them` (`{sales: 2, billing_inquiry: 5, none: 1}` → first row "Billing question", "No reason recorded" present, percentages sum sensibly); `transfers by department` (`{"billing": 3, "ext 1999": 1}` → both rows).

- [ ] **Step 2: Run** the file. Expected: new tests fail.

- [ ] **Step 3: Implement.** Validate the heat ramp with `node <dataviz skill>/scripts/validate_palette.js` is not applicable to a sequential ramp; instead check each step's contrast against the surface ≥ 3:1 for steps 3–5 and record the values in the commit message. Heatmap cells are `div`s in a CSS grid (`grid-cols-[2.25rem_repeat(24,minmax(0,1fr))]`), 18px tall (14px below `md`).

- [ ] **Step 4: Run** `npx vitest run src/features/dashboard`, `npx tsc -b --noEmit`, `npm run lint`. Expected: pass.

- [ ] **Step 5: Commit** `feat: chart legend toggles, busiest times, what callers wanted, transfers by department`.

---

### Task 6: Messages to return, sortable organisation table, composition, docs (frontend UI)

**Files:**
- Create: `frontend/src/features/dashboard/MessagesToReturn.tsx`
- Modify: `frontend/src/features/dashboard/ByOrganisation.tsx`, `frontend/src/features/dashboard/DashboardPage.tsx`, `frontend/src/features/call-logs/CallDetailSheet.tsx` ("Returned ✓ · Undo" / "Mark as returned" for voicemails, admins), `DESIGN.md` (Dashboard entry: sparkline, status pill, alert strip, heatmap), `README.md` (dashboard section), `CHANGELOG.md`, `docs/admin-and-settings.md`
- Test: `frontend/src/features/dashboard/sections.test.tsx`, `frontend/src/features/dashboard/DashboardPage.test.tsx`

**Interfaces:**
- Consumes: Task 3's endpoints via Task 4's `messagesQuery`/`markReturned`; `SortableHead` from `features/users/table-parts.tsx`; `useTableControls` from `hooks/use-table-controls.ts`.
- Produces: `MessagesToReturn({ scope, zone, canMark })`; `ByOrganisation({ stats, board })` sortable on Calls (default, desc), Handled, Hung up, Minutes, Avg call, After hours, Messages; After hours shows "—" when `after_hours === null`. Page layout per the spec's Layout section, both scopes.

- [ ] **Step 1: Write the failing tests**: sections: `the organisation table sorts by a column` (click "Messages" header twice → order flips, `aria-sort` follows); `after hours shows a dash without opening hours`; DashboardPage: `an admin sees messages to return and can mark one returned` (MSW `/api/call-logs/messages` with two items; click "Mark as returned" on the first → POST seen, list refetched); `a viewer sees the messages without the button`; `the group view has no messages section`; `sections come in the approved order` (compare document positions: tiles < chart < by organisation < busiest times < how calls ended < server status).

- [ ] **Step 2: Run** both files. Expected: new tests fail.

- [ ] **Step 3: Implement** the component, the table, the composition (grid rows as in the spec), the detail-sheet control, then the docs.

- [ ] **Step 4: Run** `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint`, `npm run build` (initial JS < 200 KB; if over, lazy-load `BusiestTimes` and `MessagesToReturn`). Backend suite once more. Expected: all green.

- [ ] **Step 5: Commit** `feat: messages to return, sortable organisation table, dashboard v2 layout and docs`.
