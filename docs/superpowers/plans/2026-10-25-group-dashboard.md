# Group Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One dashboard covering a chosen date or date range.
- The super admin sees every organisation, plus server status.
- Client staff see only their own organisation, and server status only when their organisation's switch is on.
- The numbers come from an hourly tally that survives data retention.

**Architecture:**
- A new `call_tallies` table is written whenever a call record is saved, and backfilled once from existing calls. Every number on the dashboard reads it.
- `GET /api/dashboard` returns the stats for one scope: the group, or one organisation.
- `GET /api/dashboard/status` returns the server-status panel. It is platform-wide for super admins, and scoped to the organisation with no technical detail for client staff.
- The React `DashboardPage` becomes one page for both scopes. It is built from small section components, and the old board page is retired.

**Tech Stack:** FastAPI, SQLAlchemy 2 and SQLite on the backend (pytest). React 19, TypeScript, TanStack Query and Tailwind v4 on the frontend (Vitest, Testing Library, MSW). Charts are hand-built SVG. The popover comes from the `radix-ui` package already installed.

**Spec:** `docs/superpowers/specs/2026-10-25-group-dashboard-design.md`

## Global Constraints

- **Who sees what:**
  - Super admin: the group view (title "Group dashboard") and platform-wide server status.
  - Client admins and viewers: their own organisation only, with no "By organisation" table.
  - Server status for client staff only when `tenants.show_server_status` is true. That is one switch per organisation, off by default, and only super admins may change it.
- **Client staff never receive** another organisation's data. They never see the database, disk, unsaved records or folder checks, nor addresses, ports or model names. The API enforces this.
- **Status words:** "Working", "Something to look at", "Not working", "Not set up". These map to the `ok`, `warning`, `error` and `not_configured` values of `system_status.Check.status`.
- **Definitions:**
  - Handled = `completed` + `transferred` + `voicemail`.
  - Hung up early = `abandoned`.
  - Minutes = sum of `duration_seconds` / 60.
  - Average call = mean `duration_seconds`.
- **Outcome labels:** completed is "Answered and done", transferred is "Put through to staff", voicemail is "Message taken", abandoned is "Hung up early".
- **Dates and hours** are each organisation's own (local calendar day, local hour). Quick choices are kept in the address as words: `range=today|yesterday|7d|30d`. Chosen dates use `from=YYYY-MM-DD&to=YYYY-MM-DD`. The default is today. Future dates are refused. The longest range is 366 days.
- **Comparison:** against the same number of days just before. When the dates include today, the previous period's last day stops at the same local hour.
- **Chart:**
  - calls per hour for a single date, calls per day for a range;
  - stacked by organisation in the group view;
  - more than 7 organisations fold the smallest into "Other";
  - the "now" marker appears only in the one-organisation view.
- **Series colours, in fixed order** (light / dark):
  - `#2a78d6/#3987e5`
  - `#eb6834/#d95926`
  - `#1baf7a/#199e70`
  - `#eda100/#c98500`
  - `#e87ba4/#d55181`
  - `#008300/#008300`
  - `#6250d6/#9085e9`
  - `#e34948/#e66767`

  An organisation keeps its colour.
- **Server status** refreshes every 60 s. The Asterisk check runs at most once a minute, with the result cached on the server. Gemini is never called by the dashboard.
- **Design:** follow `DESIGN.md`, which this plan updates to allow headline tiles and charts on the dashboard. Use British spelling and plain words, show a state as a dot plus a word, and keep yellow only for "now".
- **Bundle:** initial JS stays under the 200 KB budget (`npm run build` checks it). No chart or date-picker library.
- **Tests:**
  - backend: `.venv/bin/python -m pytest -q`;
  - frontend: `cd frontend && npx vitest run`, `npx tsc -b --noEmit` and `npm run lint`.

  Every commit ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

- **Organisations in different time zones on different "today"s.** For example, at 22:30 UTC Dubai is already tomorrow. Each organisation counts its own today, and the chart buckets add up to the headline total. Tested in Task 2.
- **Calls deleted by retention, and calls from before deployment.** Numbers stay the same after `purge_expired`, and backfilled history matches the stored calls. Tested in Task 1.
- **Client staff passing another organisation's `tenant_id`.** They still get only their own organisation, and the status endpoint refuses them unless their own switch is on. Tested in Tasks 3 and 4.
- **No calls at all, or no calls in the previous period.** The numbers are zeros, and the comparison has no percentage (`None`), so the page shows no "∞%" and no error. Tested in Task 2 (API) and Task 6 (copy).
- **Bad dates in the address**, such as `to` before `from`, future dates, more than 366 days, or garbage. The API answers 422 on the right field, and the page falls back to Today instead of breaking. Tested in Tasks 2 and 5.

---

### Task 1: The hourly call tally

**Files:**
- Create: `backend/models/call_tally.py`, `backend/services/call_tally.py`, `tests/test_call_tally.py`
- Modify: `backend/models/__init__.py` (export `CallTally`), `backend/services/call_service.py` (`ingest_call`), `backend/main.py` (`lifespan`: backfill after `run_migrations`)

**Interfaces:**
- Produces:
  - Model `CallTally`, table `call_tallies`:
    - `id`
    - `tenant_id` (FK `tenants.id`, `ondelete="CASCADE"`, indexed)
    - `local_date: date`
    - `hour: int` (0–23, local)
    - `calls`, `completed`, `transferred`, `voicemail`, `abandoned`, `seconds: int` (all default 0)
    - `UniqueConstraint("tenant_id", "local_date", "hour")`
  - `call_tally.local_slot(started_at: datetime, tz: ZoneInfo) -> tuple[date, int]`: the naive-UTC `started_at` converted to the local date and hour.
  - `call_tally.record(db: Session, tenant: Tenant, log: CallLog) -> None`: adds one call to its slot in the tenant's zone (`local_time.zone(tenant.time_zone)`). It does not commit; the caller commits with the call.
  - `call_tally.backfill(db: Session) -> int`: runs once. If the `SystemSetting` key `"call_tally_backfilled"` is missing, it tallies every stored call and sets the key, returning the number of calls counted. Otherwise it returns 0. It commits.

- [ ] **Step 1: Write the failing tests** in `tests/test_call_tally.py`. Use `make_tenant`, plus `make_call_log` from `tests/conftest.py` for backfill.
  - `test_a_saved_call_is_counted_in_its_local_hour`:
    - tenant `time_zone="Asia/Dubai"`;
    - ingest through `call_service.ingest_call` a call with `started_at=datetime(2026,10,24,20,30)` (UTC), `disposition=completed`, `duration_seconds=95`;
    - assert one `CallTally` row with `local_date == date(2026,10,25)`, `hour == 0`, `calls == 1`, `completed == 1`, `seconds == 95`.
  - `test_calls_in_the_same_hour_add_up`: two calls, `abandoned` and `voicemail`, in the same local hour. The row has `calls == 2`, `abandoned == 1`, `voicemail == 1`.
  - `test_resending_the_same_call_uuid_is_not_counted_twice`: `ingest_call` twice with the same `call_uuid` gives `calls == 1`.
  - `test_the_tally_survives_data_retention`: tenant `retention_days=30`, a call 40 days old counted via `backfill`. `retention.purge_expired(db)` removes the call, but the tally row still has `calls == 1`.
  - `test_backfill_counts_existing_calls_once`: three stored calls. `backfill(db) == 3`, a second `backfill(db) == 0`, and the totals are unchanged.
  - `test_deleting_an_organisation_deletes_its_tally`: `db.delete(tenant)`, commit, and the `CallTally` count is 0.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q tests/test_call_tally.py`. Expected: it fails (import error: no `CallTally`).

- [ ] **Step 3: Implement** the model and the service. Call `call_tally.record(db, tenant, log)` in `ingest_call` before its `db.commit()`. Load the tenant with `db.get(Tenant, tenant_id)`.
  - In `backfill`, group in Python (SQLite has no time-zone functions). Read `(tenant_id, started_at, disposition, duration_seconds)` per tenant, convert each with `local_slot`, accumulate in a dict, then `db.add_all`.
  - In `main.lifespan`, after `run_migrations(engine)`: `with SessionLocal() as db: call_tally.backfill(db)`.

- [ ] **Step 4: Run** `.venv/bin/python -m pytest -q tests/test_call_tally.py`, then the full suite. Expected: all pass.

- [ ] **Step 5: Commit** with the message `feat: hourly call tally that survives data retention`.

---

### Task 2: Dashboard stats (periods, totals, comparison, chart buckets)

**Files:**
- Create: `backend/services/dashboard_stats.py`, `tests/test_dashboard_stats.py`

**Interfaces:**
- Consumes: `CallTally` (Task 1), `local_time.zone`, `local_time.today`, `local_time._now`.
- Produces, all in `backend/services/dashboard_stats.py`:
  - `PRESETS = ("today", "yesterday", "7d", "30d")`, `MAX_DAYS = 366`.
  - `class PeriodError(ValueError)`, with attributes `field: str` (`"range"`, `"from"` or `"to"`) and `message: str`.
  - `@dataclass(frozen=True) class Period`, with `preset: str | None`, `date_from: date | None`, `date_to: date | None`.
  - `parse_period(range_: str | None, date_from: date | None, date_to: date | None, today: date) -> Period`.
    - It raises `PeriodError` for:
      - an unknown preset;
      - only one of from/to given;
      - `to < from`;
      - `to > today`, where `today` is the latest today of any organisation in view;
      - more than `MAX_DAYS` days.
    - No arguments means today.
  - `org_days(period: Period, org_today: date) -> tuple[date, date]` gives that organisation's own first and last day. The presets resolve as: today is (t, t), yesterday is (t-1, t-1), 7d is (t-6, t), 30d is (t-29, t). Explicit dates are returned as given.
  - Pydantic models:
    - `Totals`: `calls`, `handled`, `abandoned`, `seconds`, `average_seconds: int`.
    - `Outcomes`: `completed`, `transferred`, `voicemail`, `abandoned: int`.
    - `Bucket`: `index: int`, `label: str` (`"09"` for an hour, ISO date for a day), `counts: dict[int, int]` (tenant id to calls).
    - `OrgStats`: `tenant_id: int`, `totals: Totals`.
    - `Stats`:
      - `granularity: Literal["hour", "day"]`
      - `first_day`, `last_day: date` (the viewer's)
      - `days: int`
      - `includes_today: bool`
      - `totals`, `previous: Totals`
      - `change: dict[str, float | None]` (keys `calls`, `handled`, `abandoned`, `seconds`, `average_seconds`; the ratio −1…∞ as `(now - before) / before`, `None` when before is 0)
      - `outcomes: Outcomes`
      - `buckets: list[Bucket]`
      - `organisations: list[OrgStats]` (busiest first, every tenant included even with 0)
  - `build_stats(db: Session, tenants: list[Tenant], period: Period, viewer_zone: ZoneInfo) -> Stats`.
    - Buckets: hourly when the period is one day (index = local hour 0–23), otherwise daily (index = day number within each organisation's own period, so every organisation's day 0 is its own first day). Labels use the viewer's dates.
    - Previous period: the same number of days immediately before each organisation's first day. When `includes_today`, that period's last day only counts hours ≤ the organisation's current local hour.

- [ ] **Step 1: Write the failing tests** in `tests/test_dashboard_stats.py`. Insert `CallTally` rows directly, and pin "now" by monkeypatching `local_time._now`.
  - `test_presets_resolve_to_each_organisations_own_days`: `org_days(Period("7d", None, None), date(2026,10,24)) == (date(2026,10,18), date(2026,10,24))`, and the same for today, yesterday and 30d.
  - `test_bad_periods_are_refused_on_the_right_field` (parametrised):
    - `("week", None, None)` gives `field == "range"`;
    - from without to gives `"to"`;
    - to before from gives `"to"`;
    - a future to gives `"to"`;
    - 367 days gives `"from"`.
  - `test_totals_follow_the_definitions`: rows with completed 2, transferred 1, voicemail 1, abandoned 1, seconds 600 give `calls 5`, `handled 4`, `abandoned 1`, `seconds 600`, `average_seconds 120`; `outcomes` matches.
  - `test_each_organisation_counts_its_own_today`:
    - now is `2026-10-24 22:30 UTC`;
    - Dubai tenant (already 25 Oct) with a tally on 25 Oct hour 1;
    - London tenant (24 Oct) with a tally on 24 Oct hour 23;
    - `range=today` gives `totals.calls == 2`, and `sum(sum(b.counts.values()) for b in buckets) == totals.calls`.
  - `test_today_is_compared_with_yesterday_by_this_hour`:
    - now is 09:30 local;
    - yesterday has calls at hours 8 and 15;
    - today has a call at hour 9;
    - `previous.calls == 1` (hour 8 only), `totals.calls == 1`, `change["calls"] == 0.0`.
  - `test_no_previous_calls_means_no_percentage`: `change["calls"] is None` when the previous period has none.
  - `test_a_single_date_gives_hours_and_a_range_gives_days`: `granularity == "hour"` with 24 buckets, and for 7d `"day"` with 7 buckets.
  - `test_organisations_without_calls_are_listed_with_zeros`, `test_busiest_organisation_first`.

- [ ] **Step 2: Run** `.venv/bin/python -m pytest -q tests/test_dashboard_stats.py`. Expected: it fails (module missing).

- [ ] **Step 3: Implement** `backend/services/dashboard_stats.py`. Do one query per period: `SELECT tenant_id, local_date, hour, sums… FROM call_tallies WHERE tenant_id IN (…) AND local_date BETWEEN min_first AND max_last GROUP BY tenant_id, local_date, hour`. Then apply each organisation's own window and the previous-period hour cut in Python. The range is at most 366 days × 24 hours × the number of organisations, which is cheap.

- [ ] **Step 4: Run** the test file and the full suite. Expected: all pass.

- [ ] **Step 5: Commit** with the message `feat: dashboard stats over any dates, each organisation's own days`.

---

### Task 3: `GET /api/dashboard`

**Files:**
- Modify: `backend/routers/dashboard.py`
- Create: `tests/test_dashboard_api.py`

**Interfaces:**
- Consumes: `parse_period`, `build_stats`, `Stats`, `PeriodError` (Task 2); `build_board(db, user) -> Board` (`backend/services/board.py`); `registry.active(scope)`; `local_time.user_zone`.
- Produces:
  - `GET /api/dashboard?range=&from=&to=&tenant_id=`, open to `ALL_ROLES`. The response model is `DashboardOut`:
    - `stats: Stats`
    - `board: list[BoardRow]` (the old board rows for the organisations in scope: open or closed, hours, last call, problems, and the rest)
    - `live_calls: int`
    - `server_status_visible: bool`
  - Scope: a super admin with no `tenant_id` gets every organisation; with `tenant_id`, that one, or 404 if unknown. Anyone else always gets their own organisation, and `tenant_id` is ignored.
  - `server_status_visible` is true for super admins; for others it equals `tenant.show_server_status`. Until Task 4 adds that column, use `getattr(tenant, "show_server_status", False)`; Task 4 replaces it with the attribute.
  - A `PeriodError` becomes 422 with `detail=[{"loc": ["query", e.field], "msg": e.message, "type": "value_error"}]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_dashboard_api.py`, using the `super_admin_client`, `admin_client` and `viewer_client` fixtures:
  - `test_the_super_admin_sees_every_organisation`: two tenants with tallies give `len(stats.organisations) == 2` and `server_status_visible is True`.
  - `test_client_staff_see_only_their_own_organisation_whatever_they_ask_for`: `admin_client.get("/api/dashboard?tenant_id=<other>")` returns only the admin's tenant, with the other tenant's calls absent from `stats.totals`.
  - `test_bad_dates_are_a_422_on_the_field`: `?from=2026-10-10&to=2026-10-01` returns 422 with `detail[0]["loc"] == ["query", "to"]`.
  - `test_a_super_admin_can_open_one_organisation`, and `test_an_unknown_organisation_is_404`.

- [ ] **Step 2: Run** the file. Expected: it fails (404 route).

- [ ] **Step 3: Implement** the route in `backend/routers/dashboard.py`. Use `date | None` query params named `from` and `to` (via `Query(alias="from")`). The "latest today" for `parse_period` is `max(local_time.today(local_time.zone(t.time_zone)) for t in tenants)`.

- [ ] **Step 4: Run** the file and the full suite. Expected: all pass.

- [ ] **Step 5: Commit** with the message `feat: GET /api/dashboard for the group or one organisation`.

---

### Task 4: Server status for the dashboard, and the per-organisation switch

**Files:**
- Modify:
  - `backend/models/tenant.py` (`show_server_status: Mapped[bool] = mapped_column(Boolean, default=False)`)
  - `backend/database.py` (`_ensure_column(conn, "tenants", "show_server_status", "BOOLEAN NOT NULL DEFAULT 0")`)
  - `backend/schemas/tenant.py` (`TenantUpdate.show_server_status: bool | None = None`, `TenantOut.show_server_status: bool`, add to `SUPER_ADMIN_TENANT_FIELDS`)
  - `backend/routers/tenants.py` (the 403 message names server status too)
  - `backend/services/system_status.py`
  - `backend/routers/dashboard.py`
- Create: `backend/services/dashboard_status.py`, `tests/test_dashboard_status.py`

**Interfaces:**
- Consumes: `system_status.Check`, `check_telephony`, `check_asterisk`, `local_checks`.
- Produces:
  - `system_status.check_ai_problems(db, tenant_id: int | None = None)` and `system_status.check_email(db, tenant: Tenant | None = None)`. With an organisation, these count only its own calls and failed sends, and "not set up" means its own `notification_email` is empty. Without one, behaviour is unchanged.
  - `dashboard_status.StatusItem` (pydantic): `name`, `label`, `status` (`Check.status` values), `detail: str | None`.
  - `dashboard_status.StatusPanel`: `checked_at: datetime`, `items: list[StatusItem]`.
  - `async dashboard_status.platform_status(db) -> StatusPanel`: every `local_checks` item, plus the cached Asterisk check, with details.
  - `async dashboard_status.organisation_status(db, tenant) -> StatusPanel`: `telephony` and `asterisk_ami` (detail `None`), plus `ai_problems` and `email` scoped to the tenant (detail rewritten without addresses, model names or other organisations).
  - `dashboard_status._asterisk_cached()`: reuses the last result for 60 s (module-level timestamp and value; tests reset it).
  - `GET /api/dashboard/status?tenant_id=` returns `StatusPanel`:
    - super admin: platform-wide (`tenant_id` ignored);
    - client staff with their organisation's switch on: `organisation_status` for their own organisation;
    - otherwise: 403 "Server status isn't shown for your organisation".

- [ ] **Step 1: Write the failing tests** in `tests/test_dashboard_status.py`:
  - `test_the_super_admin_sees_every_check_with_details`: names include `database`, `disk`, `telephony`, `asterisk_ami`, `ai_problems`, `email`, `failed_ingest`, `whisper_dir`.
  - `test_client_staff_need_the_switch`: 403 when off. After `PUT /api/tenants/{id}` with `{"show_server_status": true}` by the super admin, 200 with names exactly `{"telephony", "asterisk_ami", "ai_problems", "email"}`, and every `detail` is `None` or contains no `127.0.0.1`, `:`, port or model name.
  - `test_client_staff_only_see_their_own_problems`: an AI-problem call in another tenant leaves the admin's `ai_problems` status `ok`.
  - `test_admins_cannot_turn_the_switch_on`: `admin_client.put(... {"show_server_status": true})` returns 403.
  - `test_the_asterisk_check_runs_at_most_once_a_minute`: monkeypatch `system_status.check_asterisk` with a counter; two `platform_status` calls make 1 call.
  - `test_the_dashboard_says_whether_the_panel_is_shown`: `GET /api/dashboard` gives `server_status_visible` false for an admin, then true after the switch.

- [ ] **Step 2: Run** the file. Expected: it fails.

- [ ] **Step 3: Implement** the column, migration, schemas, scoped checks, service, route, and the `server_status_visible` attribute read (replacing Task 3's `getattr`).

- [ ] **Step 4: Run** the file and the full suite. The existing `test_system.py` must stay green (unscoped behaviour unchanged).

- [ ] **Step 5: Commit** with the message `feat: dashboard server status, platform-wide or per organisation with a switch`.

---

### Task 5: Frontend data layer, periods in the address, and the date picker

**Files:**
- Modify:
  - `frontend/src/features/dashboard/api.ts` (types plus queries)
  - `frontend/src/types/api.ts` (`Tenant.show_server_status: boolean`; `TenantUpdate.show_server_status?: boolean`)
  - `frontend/src/index.css` (`--series-1` … `--series-8`, light and dark, from Global Constraints)
- Create:
  - `frontend/src/components/ui/popover.tsx` (shadcn wrapper over `Popover` from `radix-ui`: `Popover`, `PopoverTrigger`, `PopoverContent`)
  - `frontend/src/features/dashboard/period.ts`, `frontend/src/features/dashboard/period.test.ts`
  - `frontend/src/features/dashboard/DateRangePicker.tsx`, `frontend/src/features/dashboard/DateRangePicker.test.tsx`

**Interfaces:**
- Consumes: the API shapes from Tasks 3 and 4.
- Produces:
  - `api.ts`:
    - TS mirrors: `Totals`, `Outcomes`, `Bucket` (`counts: Record<string, number>`), `OrgStats`, `Stats`, `DashboardData { stats; board: BoardRow[]; live_calls; server_status_visible }`, `StatusItem`, `StatusPanel`.
    - `dashboardKeys = { all: ["dashboard"] as const }`.
    - `dashboardQuery(period: PeriodParams, tenantId?: number | null)`, with refetch every 60 s.
    - `dashboardStatusQuery(enabled: boolean)`, with refetch every 60 s.
  - `period.ts`:
    - `type Preset = "today" | "yesterday" | "7d" | "30d"`.
    - `type PeriodParams = { range: Preset } | { from: string; to: string }`.
    - `readPeriod(params: URLSearchParams): PeriodParams` returns `{ range: "today" }` for anything invalid or missing.
    - `usePeriod(): [PeriodParams, (p: PeriodParams) => void]` keeps other search params, such as `tenant_id`.
    - `describePeriod(p: PeriodParams, today: Date): string` gives, for example, "Today", "Last 7 days", "1 Oct – 24 Oct 2026", "22 Oct 2026".
  - `DateRangePicker({ value, onChange }: { value: PeriodParams; onChange: (p: PeriodParams) => void })`:
    - quick buttons Today, Yesterday, 7 days, 30 days;
    - a date button showing `describePeriod`, which opens a popover with:
      - shortcuts This month, Last month, A single date;
      - a two-month calendar (weeks start Monday, future days disabled; first click is the start, second the end, the same day twice is a single date);
      - typed From/To fields (`dd/mm/yyyy`), with plain error text for invalid or future dates;
      - a "Show" button.

- [ ] **Step 1: Write the failing tests:**
  - `period.test.ts`:
    - `readPeriod(new URLSearchParams("range=7d"))` gives `{range:"7d"}`;
    - `"from=2026-10-01&to=2026-10-24"` gives the dates;
    - `"from=2026-10-24&to=2026-10-01"`, `"range=week"` and `""` give `{range:"today"}`;
    - `describePeriod` matches the examples above.
  - `DateRangePicker.test.tsx`:
    - clicking "7 days" calls `onChange({range:"7d"})`;
    - opening the calendar, clicking 1 then 24 October, then Show calls `onChange({from:"2026-10-01", to:"2026-10-24"})` (with fake timers at 24 Oct 2026);
    - a future day is `disabled`;
    - typing `31/02/2026` shows "Enter a real date." and Show sends nothing.

- [ ] **Step 2: Run** `cd frontend && npx vitest run src/features/dashboard/period.test.ts src/features/dashboard/DateRangePicker.test.tsx`. Expected: it fails.

- [ ] **Step 3: Implement** the files.

- [ ] **Step 4: Run** the tests, then `npx tsc -b --noEmit`. Expected: they pass.
  - Also validate the series colours in both themes with the dataviz validator:
    - `node <dataviz skill>/scripts/validate_palette.js "<the 8 light hexes>" --mode light`
    - the same with the dark hexes and `--mode dark`
  - Expected: no FAIL. If a dark pair fails, re-step it from the palette's dark column, then re-run.

- [ ] **Step 5: Commit** with the message `feat: dashboard periods in the address and a date range picker`.

---

### Task 6: Dashboard sections

**Files:**
- Create in `frontend/src/features/dashboard/`:
  - `HeadlineNumbers.tsx`, `CallsChart.tsx`, `CallOutcomes.tsx`, `ByOrganisation.tsx`, `ServerStatusPanel.tsx`
  - `sections.test.tsx`
- Move from `features/board/BoardPage.tsx` into `ServerStatusPanel.tsx`: `issuesFrom` and the Needs-attention list, renamed `ThingsToLookAt`.

**Interfaces:**
- Consumes: the types from Task 5; `IdentityPlate`, `LocalClock`, `StatusWord`, `LastCall`, `DayStrip` from `features/board/`.
- Produces:
  - `HeadlineNumbers({ stats, live }: { stats: Stats; live: number })`. Six tiles: "Calls received", "Handled by the receptionist" (with "N% of calls"), "Hung up early", "Minutes on the phone" (plus "N h M min" when 60 or more), "Average call" (m:ss), "On the line now".
    - Change line: "↑ 18% on the 24 days before" or "↓ 5% on …".
    - With `includes_today`: "on yesterday by this time" for a single day, otherwise "on the N days before by this time".
    - Nothing when `change` is `null`.
  - `CallsChart({ stats, organisations, single }: { stats: Stats; organisations: { id: number; name: string }[]; single: boolean })`:
    - stacked SVG bars;
    - series colour = `var(--series-k)` by the organisation's position in `organisations` sorted by id, so a colour stays with its organisation;
    - more than 7 organisations: the smallest by period calls fold into "Other" (`var(--series-8)`);
    - a legend when 2 or more series;
    - a tooltip on hover and keyboard focus showing each organisation's count and the total;
    - a "now" marker only when `single && stats.includes_today && stats.granularity === "hour"`;
    - an `sr-only` table of every bucket.
  - `CallOutcomes({ outcomes }: { outcomes: Outcomes })`: four rows with the outcome labels, bars and counts.
  - `ByOrganisation({ stats, board }: { stats: Stats; board: BoardRow[] })`:
    - a board-style table, busiest first;
    - columns: Organisation (`IdentityPlate` linking to `/organisations/:id` with the warning dot and deactivated marker), Status (`StatusWord`), Local time, Calls, Handled, Hung up, Minutes (with bar), Avg call, Live, Last call;
    - plus a `DayStrip` row cell when `stats.granularity === "hour"`.
  - `ServerStatusPanel({ panel, board, detailed }: { panel: StatusPanel; board?: BoardRow[]; detailed: boolean })`:
    - overall line:
      - "Calls are being answered" when `telephony` is `ok`, otherwise "Calls aren't being answered";
      - plus "· N things to look at" when any item is a warning or error;
      - plus "· checked Ns ago".
    - one cell per item: a dot plus "Working" / "Something to look at" / "Not working" / "Not set up", with the label, and the detail only when `detailed`;
    - when `detailed`, `ThingsToLookAt` (from `issuesFrom(board, items)`) and an "Open System health" link.

- [ ] **Step 1: Write the failing tests** in `sections.test.tsx`:
  - `HeadlineNumbers`:
    - with `change.calls = 0.18`, 24 days and not today shows "↑ 18% on the 24 days before";
    - with `change.calls = null` there is no "%" in that tile;
    - 693 minutes shows "693" and "11 h 33 min".
  - `CallsChart`:
    - two organisations render 2 legend entries and an sr-only table whose total row equals `stats.totals.calls`;
    - 9 organisations render 8 legend entries including "Other";
    - no "now" marker (`queryByText("now")`) when `single` is false.
  - `ServerStatusPanel`:
    - `telephony` error shows "Calls aren't being answered" and "Not working";
    - `detailed=false` hides details and has no "System health" link.
  - `ByOrganisation`: rows are ordered by calls, descending, and link to `/organisations/<id>`.

- [ ] **Step 2: Run** `npx vitest run src/features/dashboard/sections.test.tsx`. Expected: it fails.

- [ ] **Step 3: Implement** the components following `DESIGN.md`:
  - charcoal table heads;
  - tabular figures;
  - tiles are cards with a hairline border, no shadows;
  - the yellow "now" marker only.

- [ ] **Step 4: Run** the tests, `npx tsc -b --noEmit` and `npm run lint` (no new warnings). Expected: they pass.

- [ ] **Step 5: Commit** with the message `feat: dashboard sections: headline numbers, chart, outcomes, organisations, server status`.

---

### Task 7: One dashboard page for both scopes

**Files:**
- Modify:
  - `frontend/src/features/dashboard/DashboardPage.tsx` (becomes the composition)
  - `frontend/src/features/home/HomePage.tsx` (always `DashboardPage`)
  - `frontend/src/features/dashboard/DashboardPage.test.tsx`
- Create, extracted unchanged except for the props noted:
  - `frontend/src/features/dashboard/LiveCalls.tsx`: `LiveCalls` plus its row components, with a new prop `organisationNames?: Map<number, string>`. Each row shows the organisation name when it's given (group view).
  - `frontend/src/features/dashboard/RecentCalls.tsx`
  - `frontend/src/features/dashboard/OrganisationBand.tsx`
- Delete: `frontend/src/features/board/BoardPage.tsx`, `frontend/src/features/board/BoardPage.test.tsx`. Port their still-relevant cases ("empty: no organisations yet, link to add one") into `DashboardPage.test.tsx`.

**Interfaces:**
- Consumes: Tasks 5 and 6; `useLiveCalls`; `useUser`; `isSuper`.
- Produces: `DashboardPage()`.
  - Scope: a super admin on `/` is the group view; on `/organisations/:tenantId` it is that organisation. Anyone else sees their own organisation.
  - Layout, top to bottom:
    1. `PageHeader`. Title "Group dashboard" or the organisation's name. Description: "N organisations · {describePeriod}" or "{describePeriod}". Actions: `DateRangePicker`, and for super admins in the group view, the "New organisation" button linking to `/settings/organisations`.
    2. The identity band (one-organisation view): `OrganisationBand` without its figures sentence, since the headline numbers replace it.
    3. `ServerStatusPanel`, when `data.server_status_visible`, with `detailed={isSuper}`.
    4. `HeadlineNumbers`.
    5. `CallsChart` and `LiveCalls`, side by side on wide screens and stacked on narrow ones.
    6. `ByOrganisation` (group only) and `CallOutcomes`.
    7. `RecentCalls` (one organisation only).
  - Live: the group view passes `organisationNames` from `data.board`. The one-organisation view filters the stream by `tenant_id`, as now. When a call ends, invalidate `dashboardKeys.all`.
  - Empty states: no organisations gives "No organisations yet" with an "Add an organisation" link (super admin). No calls gives zeros, and the chart says "No calls in these dates."

- [ ] **Step 1: Write the failing tests** in `DashboardPage.test.tsx` (MSW for `/api/dashboard`, `/api/dashboard/status`, `/api/live-calls`, `/api/call-logs`):
  - `the super admin sees the group dashboard with server status and the organisation table`: heading "Group dashboard", region "Server status", and table "By organisation".
  - `client staff see their organisation without the table or server status`: heading is the organisation name; no "By organisation" and no "Server status" (with `server_status_visible: false`).
  - `client staff see server status when it is switched on`: plain words only, no "System health" link.
  - `choosing 7 days puts it in the address and asks the API for it`: after the click, `router.state.location.search` contains `range=7d`, and the MSW handler saw `range=7d`.
  - `a bad address falls back to today`: path `/?from=x&to=y` requests `range=today`.
  - The ported board cases: no organisations, and a row link to `/organisations/7`.

- [ ] **Step 2: Run** the file. Expected: it fails.

- [ ] **Step 3: Implement** the extraction (move the code, then update imports and existing tests), the composition, the `HomePage` change, and delete `BoardPage`. Keep `features/board/` for `parts.tsx`, `DayStrip.tsx`, `RollingValue.tsx` and `api.ts`, which the Settings picker and Call logs still use.

- [ ] **Step 4: Run** `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` and `npm run build`. Expected: all pass, and initial JS is under 200 KB.

- [ ] **Step 5: Commit** with the message `feat: one dashboard page for the group and each organisation`.

---

### Task 8: The switch in Settings, docs, and an end-to-end check

**Files:**
- Modify:
  - `frontend/src/features/settings/settings-form.ts` (`show_server_status` in values, defaults and the PUT body; super admins only, like `is_active`)
  - `frontend/src/features/settings/OrganisationSection.tsx`. A checkbox "Show server status on this organisation's dashboard", with the hint "Its admins and viewers see whether calls are being answered and their own problems, never other organisations' or the server's details." Super admins only.
  - `frontend/src/features/settings/SettingsPage.test.tsx`
  - `DESIGN.md`: a "Dashboard" component entry that sanctions headline tiles (hairline card, label, figure, change line) and SVG charts with the series tokens; remove the old "figures in a sentence, not stat tiles" restriction for the dashboard only.
  - `README.md` (Roles table row; what the dashboard shows), `CHANGELOG.md`, `docs/admin-and-settings.md` (inventory row and permission row for the switch).

- [ ] **Step 1: Write the failing test** in `SettingsPage.test.tsx`, named `the super admin can show server status on an organisation's dashboard`. Tick the checkbox, save, and the PUT body has `show_server_status: true`. An admin doesn't see the checkbox.

- [ ] **Step 2: Run** it. Expected: it fails.

- [ ] **Step 3: Implement** the form field and checkbox, then the docs.

- [ ] **Step 4: Verify:**
  - Run the full backend suite, then `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` and `npm run build`.
  - Rebuild `frontend/dist`.
  - With the running app at http://127.0.0.1:8000, signed in as the super admin, check by eye:
    - the group dashboard loads;
    - choosing 7 days changes the address;
    - the live call from `python -m scripts.mic_call --tenant 1` appears with its organisation name.

- [ ] **Step 5: Commit** with the message `feat: per-organisation server status switch; docs for the group dashboard`.
