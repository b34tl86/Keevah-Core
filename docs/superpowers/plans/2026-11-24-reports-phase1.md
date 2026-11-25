# Reports, phase 1: ready-made reports — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A Reports page with four ready-made reports (Department summary as in the owner's mockup, Messages and missed calls, Put through, Call detail), editable filter chips, and PDF, Excel and CSV downloads, built on new per-call facts (the department every call was about, who it was put through to, the wait during transfers, after hours).

**Architecture:** Four nullable columns on `call_logs`, filled when a call is saved (Keeva notes the department during the call; the summary picks one when she didn't) and once for old calls. A `backend/services/reports/` package turns `ReportFilters` into a scoped, column-narrow query and builds a single `ReportResult` document (cards, stacked bars, heatmap, tables). The screen, the print view and the three exporters all render that same document, so they can't disagree.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic; new `openpyxl` (Excel) and `reportlab` (PDF) with embedded Noto Sans and Noto Sans Arabic; React 19, TanStack Query, Tailwind 4, hand-drawn SVG/CSS charts (no chart library).

**Spec:** [docs/superpowers/specs/2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md)

## Global Constraints

- SQLite only; columns via `_ensure_column`, indexes via `CREATE INDEX IF NOT EXISTS` in `run_migrations`; one-off fills as Session functions in the `main.py` lifespan guarded by a `SystemSetting` row.
- Reports read `call_logs` (they follow data retention), never the tally tables, and decrypt nothing except summaries and action items in Call detail.
- Every report query goes through `call_service.in_scope`, so department-limited members and organisations are scoped exactly as in the call log.
- Times in the organisation's zone; an operator on one organisation uses its zone; on all organisations the shared zone, else UTC.
- Durations read m:ss, h:mm:ss from one hour (`0:14`, `3:42`, `1:02:05`, `—` for none) on screen, in print, PDF and CSV; Excel stores numbers with a duration format.
- Downloads stop at 50,000 rows (`EXPORT_ROW_LIMIT`); PDF long tables at 5,000 (`PDF_ROW_LIMIT`), each saying so.
- Every download is audited as `reports.exported` with `{report, format, rows, filters}`.
- New permissions `reports.view` and `reports.export` (Owner, Admin, Manager); export also needs the member's "can export" switch.
- Copy: plain words, sentence case, as in DESIGN.md. Chips read exactly as in the table below, everywhere.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only; never `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

### Chip wording (server `filter_chips` and screen `chipText` both test against this)

Always shown: Date, Departments, Person, Test calls. The rest only when set. Order as listed; Organisation last.

| Filter | Wording |
|---|---|
| Date | `Date: today` · `Date: yesterday` · `Date: last 7 days` · `Date: last 30 days` · `Date: this month` · `Date: last month` · custom `Date: 18–24 Nov 2026`, `Date: 28 Oct – 3 Nov 2026`, `Date: 28 Dec 2026 – 3 Jan 2027` |
| Hours | `Business hours only` · `After hours only` |
| Departments | `Departments: all (5)` (departments the viewer can see; `Departments: all` when there are none) · `Departments: Sales, Support` (`No department` for none) |
| Person | `Person: any` · `Person: Ann Lee` · `People: Ann Lee, Bob Ray` |
| Outcomes | `Outcomes: Put through, Message taken` (Answered by Keeva, Put through, Message taken, Abandoned, Blocked) |
| Caller number | `Caller number: +971501234567` · `Caller number starts with +9715` |
| Callers | `Staff only` · `Outside callers only` |
| Test calls | `Excludes test calls` · `Includes test calls` |
| Messages | `Messages: returned` · `Messages: not returned` |
| Call length | `Call length: 1:00–5:00` · `Call length: at least 1:00` · `Call length: at most 5:00` |
| Flags | `Needs attention` · `Asked for instructions` · `Likely spam` (one chip each) |
| Mask | `Caller numbers masked` |
| Organisation (operators) | `Organisation: Acme Trading` · `Organisation: all (3)` |

## Review Focus

1. A Call detail download near 50,000 rows: summaries load in chunks of 500 ids (never one huge `IN`), and the PDF stops at 5,000 rows with its note — the file must arrive, not error (Tasks 6, 8).
2. A message left when the office is closed carries the department Keeva noted, because the department list for notes is offered at any hour (Task 3).
3. A PDF with Arabic caller names, `↑`/`↓` and masked numbers (`•••101`) prints them, via embedded Noto fonts (Task 8).
4. A department-limited manager opening a shared URL that names other departments or `none` sees only their departments plus an "Other departments" row, never another department's name (Tasks 2, 4, 5).
5. An operator choosing one Asia/Dubai organisation and "Today" gets a period starting at Dubai midnight and a header saying Asia/Dubai (Task 7).

Each has its test in the owning task.

## Known limits (accepted)

- `after_hours` on old calls follows today's opening hours; new calls keep the value saved with them. "Business hours only" includes calls whose hours are unknown.
- Blocked calls count in report totals, as in the call log; the dashboard leaves them out, so its total can be lower for the same dates.
- A takeover that puts the caller through leaves `put_through_to` empty, as the dashboard's person tally does.
- A department literally keyed `none` would collide with `NO_DEPARTMENT`.
- PDF text mixing Arabic, digits and Latin in one cell may come out in the wrong order; names and short notes are handled.
- Excel downloads are built in memory (use openpyxl's write-only mode); print shows only the rows on screen and points to Excel or CSV.
- The custom-date calendar judges "future" by the browser's day, as the dashboard does.
- An operator viewing one organisation reads its reports in that organisation's zone, while the call log shows operators UTC, so totals for the same dates can differ near midnight.

---

### Task 1: The call facts: four new columns, indexes, and a one-off fill of old calls

**Files:**
- Modify: `backend/models/call_log.py:78-82`. Add the four nullable columns after `attention_reason` (line 81), and a `__table_args__` with the three indexes so a fresh database gets them from `create_all`.
- Modify: `backend/services/call_tally.py:47-61`. Move the "reached someone" rule (line 53) into a public `reached()`.
- Modify: `backend/database.py:207`. After the last `_ensure_column`, add the columns and indexes for upgraded databases.
- Modify: `backend/main.py:67`. Call `call_facts.backfill(db)` right after `call_tally.backfill(db)`.
- Create: `backend/services/call_facts.py`
- Test: `tests/test_call_facts.py` (new)

**Interfaces:**
- Consumes: `call_tally.is_after_hours(tenant, started_at) -> bool | None` (call_tally.py:34), `SystemSetting`, `_ensure_column(conn, table, column, ddl)` (database.py:210).
- Produces:
  - `CallLog.department: Mapped[str | None] = mapped_column(String(64))`. This is the department key the call was about.
  - `CallLog.put_through_to: Mapped[str | None] = mapped_column(String(120))`
  - `CallLog.transfer_wait_seconds: Mapped[int | None]`. NULL means the caller never waited, or the call is from before this change.
  - `CallLog.after_hours: Mapped[bool | None]`. NULL means the organisation has no opening hours.
  - Indexes: `ix_call_logs_tenant_started (tenant_id, started_at)`, `ix_call_logs_tenant_department (tenant_id, department)`, `ix_call_logs_tenant_disposition (tenant_id, disposition)`.
  - `call_tally.reached(attempts: list[dict] | None) -> list[dict]`. It returns, in order, the attempts with outcome `put_through` or `accepted` that have no `dialled`.
  - `call_facts.call_department(attempts: list[dict], noted: str | None, known: set[str], summary: str | None = None) -> str | None`. The first match wins:
    1. `noted`, when it is in `known`.
    2. The department of the last attempt that reached someone.
    3. `summary`, when it is in `known`.
    4. Otherwise `None`.
  - `call_facts.call_person(attempts: list[dict]) -> str | None`. The person on the last attempt that reached someone.
  - `call_facts.fill_report_fields(call: CallLog, tenant: Tenant, *, noted_department: str | None = None, summary_department: str | None = None, wait_seconds: int | None = None) -> None`
  - `call_facts.BACKFILL_KEY = "call_report_fields_backfilled"`
  - `call_facts.backfill(db: Session) -> int`. Returns how many calls it filled, or 0 when the flag row already exists.

- [ ] **Step 1: Write the failing tests** in `tests/test_call_facts.py`. The fixtures `engine`, `db` and `tenant` come from `tests/conftest.py:127`, `:135` and `:153`. The tenant's `department_extensions` are `{"billing": "1001", "support": "1002"}`, and its zone is UTC with no opening hours. `make_call_log` is at `conftest.py:289`. `WEEKDAYS_9_TO_6` is imported from `tests/test_call_tally.py:174`. 2026-10-20 is a Tuesday, and Asia/Dubai is UTC+4.
  ```python
  from datetime import datetime

  from sqlalchemy import text

  from backend.database import run_migrations
  from backend.models import CallLog, Disposition, SystemSetting
  from backend.services import call_facts
  from backend.services.call_facts import call_department, call_person, fill_report_fields
  from backend.services.call_tally import reached
  from tests.conftest import make_call_log
  from tests.test_call_tally import WEEKDAYS_9_TO_6

  KNOWN = {"billing", "support"}
  ACCEPTED_BILLING = {"department": "billing", "person": "Ann", "style": "warm", "outcome": "accepted",
                      "notes_due": False}
  DECLINED_SUPPORT = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
  DIAL_OUT = {"department": None, "person": "Sara", "style": "cold", "outcome": "put_through", "notes_due": False,
              "dialled": "+971501234567"}

  def test_reached_keeps_only_attempts_that_reached_someone_in_order():
      bob = {"department": "support", "person": "Bob", "style": "cold", "outcome": "put_through", "notes_due": False}
      assert reached([ACCEPTED_BILLING, DECLINED_SUPPORT, DIAL_OUT, bob]) == [ACCEPTED_BILLING, bob]
      assert reached(None) == []

  def test_keevas_note_wins_then_who_was_reached_then_the_summary():
      assert call_department([ACCEPTED_BILLING], "support", KNOWN, "billing") == "support"
      assert call_department([ACCEPTED_BILLING], "marketing", KNOWN, "support") == "billing"  # unknown note ignored
      assert call_department([DECLINED_SUPPORT], None, KNOWN, "billing") == "billing"  # declined reached no one
      assert call_department([DIAL_OUT], None, KNOWN) is None  # a dial-out is never a department
      assert call_department([], None, KNOWN, "marketing") is None  # the summary's pick must be theirs
      assert call_department([], None, KNOWN) is None

  def test_the_person_is_the_last_one_reached_by_name():
      bob = {"department": "support", "person": "Bob", "style": "cold", "outcome": "put_through", "notes_due": False}
      assert call_person([ACCEPTED_BILLING, bob]) == "Bob"
      assert call_person([{**ACCEPTED_BILLING, "person": None}]) is None
      assert call_person([{**bob, "outcome": "no_answer"}]) is None
      assert call_person([DIAL_OUT]) is None

  def test_fill_report_fields_sets_all_four(db, tenant):
      tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
      call = CallLog(tenant_id=tenant.id, caller_id="+15550001111", disposition=Disposition.transferred,
                     started_at=datetime(2026, 10, 20, 16, 0), transfer_attempts=[ACCEPTED_BILLING])  # 20:00 Dubai
      fill_report_fields(call, tenant, wait_seconds=14)
      assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
          ("billing", "Ann", 14, True)
      call.started_at = datetime(2026, 10, 20, 5, 0)  # 09:00 Dubai: open
      fill_report_fields(call, tenant)
      assert call.after_hours is False and call.transfer_wait_seconds is None
      tenant.opening_hours = None
      fill_report_fields(call, tenant)
      assert call.after_hours is None  # no hours set: unknown, not "in hours"

  def test_upgrading_adds_the_columns_and_indexes(engine):
      with engine.begin() as conn:
          for name in ("ix_call_logs_tenant_started", "ix_call_logs_tenant_department",
                       "ix_call_logs_tenant_disposition"):
              conn.execute(text(f"DROP INDEX IF EXISTS {name}"))
          for column in ("department", "put_through_to", "transfer_wait_seconds", "after_hours"):
              conn.execute(text(f"ALTER TABLE call_logs DROP COLUMN {column}"))
      run_migrations(engine)
      with engine.connect() as conn:
          cols = {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
          indexes = {r[1] for r in conn.execute(text("PRAGMA index_list(call_logs)"))}
      assert {"department", "put_through_to", "transfer_wait_seconds", "after_hours"} <= cols
      assert {"ix_call_logs_tenant_started", "ix_call_logs_tenant_department",
              "ix_call_logs_tenant_disposition"} <= indexes

  def test_old_calls_are_filled_in_once(db, tenant):
      tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
      db.commit()
      put_through = make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 16, 0),
                                  disposition=Disposition.transferred, transfer_attempts=[ACCEPTED_BILLING])
      handled = make_call_log(db, tenant, started_at=datetime(2026, 10, 20, 6, 0), transfer_attempts=[])
      pre_v1 = make_call_log(db, tenant, disposition=Disposition.transferred, transferred_to_extension="1001",
                             transfer_attempts=[])  # from before attempts were recorded
      assert call_facts.backfill(db) == 3
      db.expire_all()
      assert (put_through.department, put_through.put_through_to, put_through.transfer_wait_seconds,
              put_through.after_hours) == ("billing", "Ann", None, True)
      assert (handled.department, handled.put_through_to, handled.after_hours) == (None, None, False)
      assert pre_v1.department is None  # No department, as the design says
      assert db.get(SystemSetting, "call_report_fields_backfilled") is not None
      put_through.department = None
      db.commit()
      assert call_facts.backfill(db) == 0  # a second start leaves the calls alone
      db.expire_all()
      assert put_through.department is None
  ```
- [ ] **Step 2: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_call_facts.py"`
  Expected: FAIL at collection with `ModuleNotFoundError: No module named 'backend.services.call_facts'`.
- [ ] **Step 3: Implement.**
  - Columns: give each a one-line comment in the file's style, for example `# What the call was about: Keeva's note, else who it reached, else the summary's pick; null: no department.` Add `__table_args__ = (Index("ix_call_logs_tenant_started", "tenant_id", "started_at"), ...)`, importing `Index` from `sqlalchemy`.
  - `call_tally.reached(attempts)`: the comprehension from line 53, unchanged. In `breakdown_keys`, write `hit = reached(attempts)` (R1), and use `hit` wherever the old local `reached` was used. Its behaviour doesn't change.
  - `call_department` and `call_person`: implement the precedence in the interface, using `reached(attempts)[-1]`.
  - `fill_report_fields`:
    - `department = call_department(call.transfer_attempts or [], noted_department, set(tenant.department_extensions or {}), summary_department)`
    - `put_through_to = call_person(...)`
    - `transfer_wait_seconds = wait_seconds`
    - `after_hours = call_tally.is_after_hours(tenant, call.started_at)`
  - `backfill(db)`. Follow the shape of `call_tally._backfill_v2` (call_tally.py:132-152):
    1. Return 0 when the `BACKFILL_KEY` row exists.
    2. For each `Tenant`, read only `CallLog.id`, `started_at` and `transfer_attempts`. Don't load whole ORM rows, which would decrypt the transcripts.
    3. Write `department`, `put_through_to` and `after_hours` with an ORM bulk update by primary key, `db.execute(update(CallLog), rows)`, in chunks of 1,000.
    4. Add `SystemSetting(key=BACKFILL_KEY, value={"done": True})`, commit, and return the count.
    Wait time stays NULL: old calls never measured it.
  - In `run_migrations`, after line 207:
    ```python
    for column, ddl in (("department", "VARCHAR(64)"), ("put_through_to", "VARCHAR(120)"),
                        ("transfer_wait_seconds", "INTEGER"), ("after_hours", "BOOLEAN")):
        _ensure_column(conn, "call_logs", column, ddl)
    for name, cols in (("ix_call_logs_tenant_started", "tenant_id, started_at"),
                       ("ix_call_logs_tenant_department", "tenant_id, department"),
                       ("ix_call_logs_tenant_disposition", "tenant_id, disposition")):
        conn.execute(text(f"CREATE INDEX IF NOT EXISTS {name} ON call_logs ({cols})"))
    conn.commit()
    ```
  - In `main.py`, inside `with SessionLocal() as db:`, add `call_facts.backfill(db)  # once: department, person and after-hours on calls from before Reports` after line 67.
- [ ] **Step 4: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_call_facts.py tests/test_call_tally.py tests/test_models.py tests/test_frustrated_callers.py"`
  Expected: all pass. `test_call_tally` shows that the `reached()` refactor left the dashboard's counts as they were.
- [ ] **Step 5: Commit.**
  ```
  git add backend/models/call_log.py backend/services/call_tally.py backend/services/call_facts.py backend/database.py backend/main.py tests/test_call_facts.py
  git commit -m "feat(reports): record each call's department, person put through to, wait and after-hours

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: Fill the call facts when a call is saved; the call log counts a call about a department as that department's

**Files:**
- Modify: `backend/schemas/call_log.py:91-93`. Add three optional fields to `CallLogIngest` after `attention_reason`.
- Modify: `backend/services/call_service.py:180`, `:186-200`. Leave the three new fields out of `model_dump`, and fill the facts before `call_tally.record` (line 200).
- Modify: `backend/services/call_service.py:41-54`. `department_clause` also matches `CallLog.department` (R17).
- Modify: `backend/services/call_blocking.py:258`. A blocked call gets its facts before `db.add(call)`.
- Test: `tests/test_call_facts.py`, in a "saved with each call" section; `tests/test_department_scope.py`.

**Interfaces:**
- Consumes: `call_facts.fill_report_fields` (Task 1), `call_service.ingest_call(db, tenant_id, data)`, `call_blocking.screen(db, tenant, *, caller_id, caller_name, call_uuid, live_model, now=None)`.
- Produces. The ingest payload fields below are all optional, so an older telephony service still validates. Task 3 sends them.
  - `CallLogIngest.department_noted: Annotated[str, StringConstraints(max_length=64)] | None = None`. Keeva's note.
  - `CallLogIngest.summary_department: Annotated[str, StringConstraints(max_length=64)] | None = None`. The summary's pick.
  - `CallLogIngest.transfer_wait_seconds: Annotated[int, Field(ge=0, le=86400)] | None = None`
  - `department_clause(tenant, departments)` now also matches `CallLog.department.in_(names)`. The call log, the dashboard's recount for limited members (`dashboard_stats.py:238`) and the reports (through `in_scope`) all follow it.
- Decisions:
  - `call_tally.breakdown_keys` stays "put through to". It feeds the dashboard's **Put through to staff** tab, and the tally outlives retention, so it can't be recounted with a new meaning.
  - Opted-out callers (R19): `keep_private` doesn't touch `department`, and the summary's pick still applies, because a department identifies no one.

- [ ] **Step 1: Write the failing tests.** In `tests/test_call_facts.py`:
  - The `client` fixture is at `conftest.py:244`.
  - `SECRET` and `_ingest_payload` come from `tests/test_internal_router.py:12,29`. Its default `started_at` is 2026-10-23 10:00, and it has no attempts.
  - `block` and `SPAMMER` come from `tests/test_call_blocking.py:17,20`.
  ```python
  from uuid import uuid4

  from sqlalchemy import select

  from backend.models import CallerOptOut, CallTallyBreakdown
  from backend.schemas.call_log import CallLogIngest
  from backend.services import call_blocking, call_service, caller_data
  from backend.services.phone_numbers import e164
  from tests.test_call_blocking import SPAMMER, block
  from tests.test_internal_router import SECRET, _ingest_payload

  BLOCKED_UUID = "0d1e2f3a-4b5c-4d6e-8f7a-9b0c1d2e3f4a"

  def _saved(client, db, **fields) -> CallLog:
      uuid = str(uuid4())
      resp = client.post(f"/internal/calls/ingest?tenant_id={fields.pop('tenant').id}", headers=SECRET,
                         json=_ingest_payload(call_uuid=uuid, **fields))
      assert resp.status_code == 201, resp.text
      return db.scalar(select(CallLog).where(CallLog.call_uuid == uuid))

  def test_a_saved_call_records_its_facts(client, db, tenant):
      tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
      db.commit()
      call = _saved(client, db, tenant=tenant, started_at="2026-10-20T16:00:00", disposition="transferred",
                    transferred_to_extension="1001", transfer_warm=True, transfer_attempts=[ACCEPTED_BILLING],
                    transfer_wait_seconds=14)
      assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
          ("billing", "Ann", 14, True)

  def test_keevas_note_and_the_summarys_pick_name_the_department(client, db, tenant):
      assert _saved(client, db, tenant=tenant, department_noted="support").department == "support"
      assert _saved(client, db, tenant=tenant, summary_department="support").department == "support"
      assert _saved(client, db, tenant=tenant, department_noted="billing",
                    summary_department="support").department == "billing"
      assert _saved(client, db, tenant=tenant, summary_department="marketing").department is None

  def test_an_older_telephony_service_still_saves(client, db, tenant):
      call = _saved(client, db, tenant=tenant)  # none of the new fields
      assert (call.department, call.put_through_to, call.transfer_wait_seconds, call.after_hours) == \
          (None, None, None, None)

  def test_values_that_cant_be_right_are_refused(client, tenant):
      for bad in ({"transfer_wait_seconds": -1}, {"department_noted": "x" * 65}):
          resp = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", headers=SECRET,
                             json=_ingest_payload(**bad))
          assert resp.status_code == 422

  def test_an_opted_out_caller_keeps_the_calls_department(client, db, tenant):
      number = "+15550001234"  # _ingest_payload's caller_id
      db.add(CallerOptOut(tenant_id=tenant.id,
                          number_hash=caller_data.opt_out_hash(tenant.id, e164(number, tenant.country_code))))
      db.commit()
      call = _saved(client, db, tenant=tenant, disposition="voicemail", voicemail_message="Call me back",
                    summary_department="support")
      assert (call.voicemail_message, call.caller_name, call.department) == (None, None, "support")

  def test_a_blocked_call_records_after_hours(db, tenant):
      tenant.time_zone, tenant.opening_hours = "Asia/Dubai", WEEKDAYS_9_TO_6
      block(db, tenant)
      call_blocking.screen(db, tenant, caller_id=SPAMMER, caller_name=None, call_uuid=BLOCKED_UUID,
                           live_model="test", now=datetime(2026, 10, 20, 16, 0))
      db.commit()
      call = db.scalar(select(CallLog).where(CallLog.call_uuid == BLOCKED_UUID))
      assert (call.after_hours, call.department, call.put_through_to) == (True, None, None)

  def test_the_dashboard_still_counts_departments_by_who_was_put_through(db, tenant):
      data = CallLogIngest.model_validate(_ingest_payload(disposition="voicemail", department_noted="support"))
      call, _ = call_service.ingest_call(db, tenant.id, data)
      assert call.department == "support"
      assert db.scalars(select(CallTallyBreakdown).where(CallTallyBreakdown.kind == "department")).all() == []
  ```
  In `tests/test_department_scope.py`, add the test below. It uses `calls`, `client_for`, `ids` and `_today` from that file (lines 54, 68, 72 and 50), `staff_limited_client` from `conftest.py:410` (support only), and `app` from `conftest.py:226`.
  ```python
  def test_a_message_about_their_department_is_theirs_even_if_never_offered(app, db, tenant, staff_limited_client,
                                                                             calls):
      noted = make_call_log(db, tenant, started_at=_today(), disposition=Disposition.voicemail,
                            voicemail_message="Please call me back.", department="support")
      assert ids(staff_limited_client.get("/api/call-logs")) == {calls.support, calls.tried_both, noted.id}
      assert staff_limited_client.get(f"/api/call-logs/{noted.id}").status_code == 200
      assert staff_limited_client.get("/api/metrics").json()["calls_today"] == 3
      billing_client = client_for(app, db, tenant, "b2@test.com", departments=["billing"])
      assert noted.id not in ids(billing_client.get("/api/call-logs"))
  ```
- [ ] **Step 2: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_call_facts.py tests/test_department_scope.py"`
  Expected FAILs:
  - The new payload keys get 422 (`extra_forbidden`, because `STRICT_INPUT` forbids extra keys) where the tests expect 201.
  - `CallLogIngest.model_validate` raises `ValidationError`.
  - The blocked call has `after_hours is None`.
  - The department-scope test's set has no `noted.id`.
- [ ] **Step 3: Implement.**
  - The schema fields carry the comment `# Reports (#49): left out by a telephony service older than them.`
  - `ingest_call`:
    - At line 180, add `"department_noted", "summary_department", "transfer_wait_seconds"` to the `exclude` set.
    - After `tenant = db.get(...)` (line 186), call `call_facts.fill_report_fields(log, tenant, noted_department=data.department_noted, summary_department=data.summary_department, wait_seconds=data.transfer_wait_seconds)`.
  - `department_clause`:
    - Return `or_(offered, CallLog.department.in_(names), <extension match when there is one>)`.
    - Update the docstring to "offered to, or about, any of these departments".
    - The empty set still returns `false()`.
  - `call_blocking.screen`: call `call_facts.fill_report_fields(call, tenant)` before `db.add(call)` at line 258.
- [ ] **Step 4: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_call_facts.py tests/test_department_scope.py tests/test_internal_router.py tests/test_call_tally.py tests/test_call_blocking.py tests/test_test_calls.py tests/test_caller_data.py tests/test_dashboard_stats.py tests/test_dashboard_api.py"`
  Expected: all pass. The existing department-scope tests still pass, because their calls have no `department`.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/call_log.py backend/services/call_service.py backend/services/call_blocking.py tests/test_call_facts.py tests/test_department_scope.py
  git commit -m "feat(reports): fill a call's facts when it is saved; a call about a department is that department's

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: Telephony: Keeva notes the department at any hour, the caller's wait is timed, and the summary picks a department

**Files:**
- Modify: `telephony/gemini_audio_bridge.py:172-179` and `:209-216`. `build_system_instruction` gets `note_departments` and an instruction line that doesn't depend on the routing block.
- Modify: `telephony/gemini_audio_bridge.py:453-485`. `build_tools` gets `note_departments`, which drives the `department` enum on `collect_caller_info` and `leave_voicemail_note`.
- Modify: `telephony/server.py:67-104`. Pass `note_departments` at any hour. `telephony/server.py:121-129`: pass the departments to `summarize_call`.
- Modify: `telephony/call_session.py:250-282` (state, the `_hold` property), `:684-696` and `:749-759` (note the department), and `:1407-1463` (`_finish` sends the new fields).
- Modify: `telephony/summary.py:18-39` (the schema and the prompt) and `:86-111` (`Notes.department`, `summarize_call(..., departments)`).
- Test: `tests/test_gemini_bridge.py`, `tests/test_server.py`, `tests/test_call_session.py`, `tests/test_waiting_telephony.py`, `tests/test_summary.py`.

**Interfaces:**
- Consumes: the `CallLogIngest` fields `department_noted`, `summary_department` and `transfer_wait_seconds` from Task 2. `assert_valid_ingest` (test_call_session.py:271) checks against them.
- Produces:
  - `build_tools(departments, *, ..., note_departments: Sequence[str] = ())`
  - `build_system_instruction(persona, tenant_name, departments, ..., *, ..., note_departments: Sequence[str] = ())`. These are independent of the transfer `departments`, which are `{}` when the office is closed (server.py:73).
  - `CallSession.department_noted: str | None`. The last department Keeva named that is a key of `ctx.config["department_extensions"]`. A name that isn't one is ignored.
  - `CallSession._hold`. A property over `_holding` that times each wait. The total is in `_waited: float | None`, where `None` means the caller never waited.
  - `CallSession.transfer_wait_seconds -> int | None`. A read-only property: `_waited` rounded half up, or `None`.
  - `CallSession._note_department(value: object) -> None`
  - The payload keys are sent only when they have a value, like `unanswered_questions`:
    - `department_noted`.
    - `summary_department`, only when Keeva noted none.
    - `transfer_wait_seconds`, when the caller waited.
  - `summary.Notes(summary, items, asked_for_instructions=False, department: str | None = None)` with a `.department` attribute.
  - `summary.summarize_call(generate, transcripts, collected, departments: Sequence[str] = ()) -> Notes`
- What the wait measures (R22): the time from the start to the stop of the waiting audio, summed over the call. That covers a warm transfer's check and a takeover ringing. After a decline or a missed takeover, it includes Keeva's return (the audio plays on until she speaks, call_session.py:943,1115). A cold transfer rings on the phone system, so Keeva measures nothing for it.

- [ ] **Step 1: Write the failing tests.**
  - In `tests/test_gemini_bridge.py`. `build_tools`, `build_system_instruction` and `types` are already imported at lines 7 and 12.
    ```python
    def test_keeva_can_name_the_department_at_any_hour():
        for transfer_to in ({"billing": "1001", "sales": "2001"}, {}):  # open; closed, so no transfers
            tools = build_tools(transfer_to, note_departments=["billing", "sales"])
            decls = {d["name"]: d for d in tools[0]["function_declarations"]}
            for name in ("collect_caller_info", "leave_voicemail_note"):
                assert decls[name]["parameters"]["properties"]["department"]["enum"] == ["billing", "sales"]
                assert "department" not in decls[name]["parameters"].get("required", [])
            types.Tool.model_validate(tools[0])
        for d in build_tools({"billing": "1001"})[0]["function_declarations"]:
            if d["name"] in ("collect_caller_info", "leave_voicemail_note"):
                assert "department" not in d["parameters"]["properties"]

    def test_keeva_is_told_to_name_the_department_only_when_there_are_departments():
        assert "include it as `department`" in build_system_instruction("x", "Acme", {}, note_departments=["billing"])
        assert "include it as `department`" not in build_system_instruction("x", "Acme", {"billing": "1001"})
    ```
  - In `tests/test_server.py`. `CONFIG` is at line 6, with departments `{"billing": "1001"}`. The pattern is `test_nobody_is_offered_by_name_after_hours`.
    ```python
    def test_keeva_can_note_a_department_when_the_office_is_closed():
        from telephony.hours import DAYS

        closed = build_service().bridge_factory({**CONFIG, "time_zone": "UTC", "opening_hours": {d: [] for d in DAYS}})
        decls = {d["name"]: d for d in closed.tools[0]["function_declarations"]}
        assert "request_warm_transfer" not in decls
        assert decls["leave_voicemail_note"]["parameters"]["properties"]["department"]["enum"] == ["billing"]
        assert "include it as `department`" in closed.system_instruction

    async def test_the_summary_is_offered_the_organisations_departments(monkeypatch):
        from telephony import server

        prompts = []

        async def generate(prompt):
            prompts.append(prompt)
            return '{"summary": "Invoice query.", "action_items": [], "department": "billing"}'

        monkeypatch.setattr(server, "gemini_generator", lambda *key: generate)
        notes = await build_service().summarizer([{"speaker": "caller", "text": "My invoice", "timestamp_ms": 0}],
                                                 {}, CONFIG)
        assert notes.department == "billing" and "departments the call was about: billing" in prompts[0]
    ```
  - In `tests/test_call_session.py`. `FakeBridge`, `build`, `hang_up`, `until` and `assert_valid_ingest` are at lines 31, 250, 267, 230 and 271. The `build` config has `department_extensions` `{"billing": "1001"}`. Add `from telephony.summary import Notes`.
    ```python
    async def test_keeva_notes_the_department_of_the_call():
        bridge = FakeBridge()
        session, reader, _ = build(bridge)
        task = asyncio.create_task(session.run())
        bridge.tool("collect_caller_info", caller_name="Ann", department="billing")
        await until(lambda: session.department_noted == "billing")
        hang_up(reader)
        payload = await asyncio.wait_for(task, 3)
        assert payload["department_noted"] == "billing" and "summary_department" not in payload
        assert_valid_ingest(payload)

    async def test_a_message_names_the_department_and_an_unknown_one_is_ignored():
        bridge = FakeBridge()
        session, _reader, _ = build(bridge)
        task = asyncio.create_task(session.run())
        bridge.tool("leave_voicemail_note", message="Call me back", department="billing")
        bridge.tool("leave_voicemail_note", message="Call me back today", department="marketing")
        bridge.tool("end_call")
        assert (await asyncio.wait_for(task, 3))["department_noted"] == "billing"

    async def test_a_call_with_no_department_or_wait_sends_neither():
        session, reader, _ = build()
        task = asyncio.create_task(session.run())
        hang_up(reader)
        payload = await asyncio.wait_for(task, 3)
        assert not {"department_noted", "summary_department", "transfer_wait_seconds"} & payload.keys()

    @pytest.mark.parametrize("noted, sent", [(None, {"summary_department": "billing"}),
                                             ("billing", {"department_noted": "billing"})])
    async def test_the_summarys_department_is_sent_only_when_keeva_noted_none(noted, sent):
        async def picking(transcripts, info, config=None):
            return Notes("Asked about an invoice.", [], department="billing")

        bridge = FakeBridge()
        bridge.transcripts = [{"speaker": "caller", "text": "It's about my invoice", "timestamp_ms": 10}]
        session, reader, _ = build(bridge, summarize=picking)
        task = asyncio.create_task(session.run())
        if noted:
            bridge.tool("collect_caller_info", department=noted)
            await until(lambda: session.department_noted == noted)
        hang_up(reader)
        payload = await asyncio.wait_for(task, 3)
        assert {k: payload[k] for k in ("department_noted", "summary_department") if k in payload} == sent
        assert_valid_ingest(payload)
    ```
  - In `tests/test_waiting_telephony.py`. `ComesBack` is at line 197. Extend the import at line 15 with `assert_valid_ingest` and `with_options` (test_call_session.py:1657).
    ```python
    async def test_the_wait_during_a_warm_transfer_is_recorded():
        bridge = ComesBack()
        session, reader, _ = build(bridge, transferer=FakeTransferer(ring_seconds=0.8, decision="declined"))
        task = asyncio.create_task(session.run())
        bridge.tool("request_warm_transfer", department="billing")
        await until(lambda: bridge.notes, timeout=3)
        await until(lambda: not session._hold)
        hang_up(reader)
        payload = await asyncio.wait_for(task, 3)
        assert payload["transfer_wait_seconds"] == 1  # rang 0.8 s, then Keeva came back: about 0.85 s
        assert_valid_ingest(payload)

    async def test_waits_add_up_across_a_transfer_and_a_missed_takeover():
        bridge = ComesBack()
        session, reader, _ = build(bridge, transferer=FakeTransferer(ring_seconds=0.8, decision="declined"))
        call = asyncio.create_task(session.run())
        bridge.tool("request_warm_transfer", department="billing")
        await until(lambda: bridge.notes, timeout=3)
        await until(lambda: not session._hold)
        session.transferer.answer = False  # the takeover rings 0.8 s and nobody answers
        assert await asyncio.wait_for(session.put_through_task("100", by="Sam", reason="taken"), 3) == "no_answer"
        hang_up(reader)
        assert (await asyncio.wait_for(call, 3))["transfer_wait_seconds"] == 2  # about 1.7 s

    async def test_an_answered_takeover_records_the_wait_until_it_was_answered():
        session, _reader, _ = build(FakeBridge(), transferer=FakeTransferer(ring_seconds=0.8, decision=ACCEPTED))
        call = asyncio.create_task(session.run())
        await until(lambda: any(t.get_name() == "silence" for t in session._tasks))
        task = session.put_through_task("100", by="Sam Lee", reason="taken")
        await asyncio.wait({task}, timeout=3)
        payload = await asyncio.wait_for(call, 3)
        assert payload["transferred_to_extension"] == "100" and payload["transfer_wait_seconds"] == 1

    @pytest.mark.parametrize("end", ["caller hangs up", "service restarts"])
    async def test_a_wait_cut_short_is_still_recorded(end):
        session, reader, _ = build(FakeBridge(), transferer=FakeTransferer(answer=None))  # rings until cancelled
        task = asyncio.create_task(session.run())
        session.bridge.tool("request_warm_transfer", department="billing")
        await until(lambda: session._hold)
        await asyncio.sleep(0.8)
        if end == "caller hangs up":
            hang_up(reader)
            payload = await asyncio.wait_for(task, 3)
        else:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 3)
            payload = session.backend.ingested[-1][1]
        assert payload["transfer_wait_seconds"] == 1

    async def test_a_cold_transfer_has_no_wait_keeva_can_measure():
        session, _reader, _ = build(FakeBridge())
        with_options(session, billing={"transfer": "cold", "send_notes": "never"})
        task = asyncio.create_task(session.run())
        session.bridge.tool("request_warm_transfer", department="billing")
        assert "transfer_wait_seconds" not in await asyncio.wait_for(task, 3)
    ```
  - In `tests/test_summary.py`. `TRANSCRIPT` and `GOOD` are at lines 8-9. Add `import json`.
    ```python
    async def test_the_summary_picks_a_department_from_the_list():
        prompts = []

        async def generate(prompt):
            prompts.append(prompt)
            return '{"summary": "Double charge.", "action_items": [], "department": "billing"}'

        notes = await summarize_call(generate, TRANSCRIPT, {}, departments=["billing", "sales"])
        assert notes.department == "billing" and "departments the call was about: billing, sales" in prompts[0]
        summary, items = notes  # still a pair
        assert (summary, items) == ("Double charge.", [])

    @pytest.mark.parametrize("departments, picked", [(["billing", "sales"], "marketing"), ([], "billing"),
                                                     (["billing"], "")])
    async def test_a_department_not_on_the_list_is_dropped(departments, picked):
        async def generate(prompt):
            return json.dumps({"summary": "x", "action_items": [], "department": picked})

        assert (await summarize_call(generate, TRANSCRIPT, {}, departments=departments)).department is None

    async def test_without_departments_the_prompt_doesnt_ask_for_one():
        prompts = []

        async def generate(prompt):
            prompts.append(prompt)
            return GOOD

        assert (await summarize_call(generate, TRANSCRIPT, {})).department is None
        assert '"department"' not in prompts[0]
    ```
- [ ] **Step 2: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_gemini_bridge.py tests/test_server.py tests/test_call_session.py tests/test_waiting_telephony.py tests/test_summary.py"`
  Expected FAILs:
  - `test_call_session.py` fails at collection with `TypeError: Notes.__new__() got an unexpected keyword argument 'department'` from `picking`. Run it again after the `Notes` change to see its other failures.
  - `TypeError: build_tools() got an unexpected keyword argument 'note_departments'`, and the same for `build_system_instruction`.
  - `KeyError: 'department'` in the closed office's tool properties.
  - `KeyError: 'transfer_wait_seconds'` in the payloads.
  - `TypeError: summarize_call() got an unexpected keyword argument 'departments'`.
- [ ] **Step 3: Implement.**
  - `build_tools`: when `note_departments` is set, add `"department": {"type": "string", "enum": sorted(note_departments), "description": "The department the call is about, if you know it"}` to the `properties` of both tools.
  - `build_system_instruction`: when `note_departments` is set, append the line below after the routing block, whatever the routing:
    ``"\n- When you know which department the call is about ({names}), include it as `department` when you call `collect_caller_info` or `leave_voicemail_note`."``
  - `server.py` `bridge_factory`: `note_departments = sorted(config.get("department_extensions") or {})`, passed to both calls at any hour. In `summarizer`: `summarize_call(generators[key], transcripts, info, departments=sorted(config.get("department_extensions") or {}))`.
  - `CallSession.__init__`: add `self.department_noted: str | None = None`. Replace line 282 with `self._holding = False`, `self._wait_since: float | None = None` and `self._waited: float | None = None`. Then add the property below. The existing writes at lines 561, 953, 996, 1107, 1115 and 1129 become timed with no change at the call sites:
    ```python
    @property
    def _hold(self) -> bool:
        return self._holding

    @_hold.setter
    def _hold(self, on: bool) -> None:
        """The caller waits while this is on (a warm transfer's check, a takeover ringing, until Keeva is back)."""
        now = time.monotonic()
        if on and not self._holding:
            self._wait_since = now
        elif not on and self._holding and self._wait_since is not None:
            self._waited = (self._waited or 0.0) + now - self._wait_since
            self._wait_since = None
        self._holding = on

    @property
    def transfer_wait_seconds(self) -> int | None:
        return None if self._waited is None else int(self._waited + 0.5)  # half up: 0.5 s is 1
    ```
  - `_note_department(value)`: `name = _clean(value, 64)`. Set `self.department_noted = name` when the name is a key of `ctx.config.get("department_extensions") or {}`. Call it from `_on_collect_info` and `_on_voicemail` with `call.args.get("department")`.
  - `_finish`:
    - First line: `self._hold = False`, which closes a wait still open.
    - After the summary: `summary_department = getattr(notes, "department", None)`. Initialise it to `None` beside `summary`, so a failed summary sends none.
    - Add the payload keys after `attention_reason`:
      - `department_noted`, when set.
      - `summary_department`, when set and `not self.department_noted`.
      - `transfer_wait_seconds`, when the property isn't `None`.
  - `summary.py`:
    - Add `"department": {"type": "string"}` to `SUMMARY_SCHEMA["properties"]`, but not to `required`.
    - Add a `{department}` slot to `PROMPT` after `asked_for_instructions`. With departments it reads `- "department": which of these departments the call was about: billing, sales. Use "" if none fits.\n`. Without departments the slot is empty.
    - `Notes` stores `department` as an attribute, the same way it stores `asked_for_instructions`, so it is still a pair.
    - `summarize_call` keeps the pick only when it is in `departments`.
- [ ] **Step 4: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_gemini_bridge.py tests/test_server.py tests/test_call_session.py tests/test_waiting_telephony.py tests/test_summary.py tests/test_caller_guardrails.py tests/test_frustrated_callers.py tests/test_live_transfer.py tests/test_staff_calls.py tests/test_opening_hours_setting.py"`
  Expected: all pass. If a wait test flakes in CI, widen it to assert a range: `payload["transfer_wait_seconds"] in (1, 2)`.
- [ ] **Step 5: Commit.**
  ```
  git add telephony/gemini_audio_bridge.py telephony/call_session.py telephony/summary.py telephony/server.py tests/test_gemini_bridge.py tests/test_server.py tests/test_call_session.py tests/test_waiting_telephony.py tests/test_summary.py
  git commit -m "feat(reports): Keeva notes the department at any hour, the caller's wait is timed, the summary picks a department

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```


### Task 4: Report schemas, filters, chips and period resolution

**Files:**
- Create: `backend/schemas/reports.py`. It holds every contract model: `ReportFilters`, `Period` (a frozen dataclass, never sent over the API), `Card`, `Series`, `BarRow`, `StackedBars`, `Heatmap`, `Column` (adds `sortable: bool = False`, R10), `Table`, `ReportResult`, `ReportRequest`, `ExportRequest`, and the catalogue models `ReportInfo`, `DepartmentOption`, `ReportCatalog` (R2; Task 7 only uses them).
- Create: `backend/services/reports/__init__.py` (docstring only)
- Create: `backend/services/reports/filters.py`. It holds the filters, the period, chips, labels and the display text helpers. There is no `text.py`.
- Create: `backend/services/reports/registry.py`. This task adds `ReportContext` and `ReportDef`, because Task 5's tests build a `ReportContext`. Task 6 adds `REPORTS`.
- Create: `tests/report_helpers.py`. Its helpers are shared by Tasks 4–6.
- Test: `tests/test_report_filters.py`
- Reuses, unchanged:
  - `backend/services/call_service.py`: `_NUMBER_LIKE` and `_NUMBER_SEPARATORS` (62-63), `in_scope` (77-85; widened by Task 2, R17)
  - `backend/services/local_time.py`: `_now`, `zone`, `start_of_day` (10-31)
  - `backend/services/returning_callers.py:29` (`STAFF_MATCHES`)
  - `backend/services/dashboard_stats.py`: `MAX_DAYS` (20) and the wording at 53-61
  - `backend/services/scope.py`: `OrgScope` (22-55) and `resolve_scope` (91)

**Interfaces:**
- Consumes:
  - The `CallLog` columns from Task 1: `department`, `put_through_to`, `transfer_wait_seconds`, `after_hours`
  - The widened `department_clause` from Task 2, through `in_scope`
- Produces, all in `filters.py` unless said otherwise:
  - `NO_DEPARTMENT = "none"` (R3) and `OTHER_DEPARTMENTS = "other"`. The label for "other" is `"Other departments"`.
  - `OUTCOME_LABELS = {"completed": "Answered by Keeva", "transferred": "Put through", "voicemail": "Message taken", "abandoned": "Abandoned", "blocked": "Blocked"}`
  - `department_label(key: str) -> str`: the backend's `departmentLabel` (`frontend/src/features/dashboard/breakdowns.ts:113`). `"none"` (`NO_DEPARTMENT`) returns `"No department"`. `"ext 1999"` is returned as given. Any other key has underscores turned into spaces and its first letter capitalised. The repo has no backend humaniser, so this is the only one (R12).
  - `department_cell(key: str | None, scope: OrgScope, ctx: ReportContext) -> str`. For a department-limited scope, a key outside `scope.departments` (or None) becomes `"Other departments"`. Otherwise None becomes `"No department"`, and any other key is `ctx.department_labels.get(key) or department_label(key)`.
  - `scoped_filters(filters: ReportFilters, scope: OrgScope) -> ReportFilters` (R17). For a limited scope, `departments` keeps only keys in `scope.departments`. If none are left, the filter is cleared, which means "all of theirs".
  - `resolve_period(filters: ReportFilters, zone: str, today: date) -> Period`
  - `report_query(scope: OrgScope, filters: ReportFilters, start: datetime, end: datetime, columns: Sequence) -> Select`
  - `filter_chips(filters: ReportFilters, period: Period, ctx: ReportContext) -> list[str]` (the R8 wording)
  - `mask_number(number: str | None) -> str | None`
  - Text helpers:
    - `number_text(n: int) -> str`
    - `percent_text(ratio: float | None) -> str`
    - `duration_text(seconds: int | None) -> str` (R9: `0:14`, `3:42`, `1:02:05`, or `—` for None)
    - `compared_with(period: Period) -> str`
    - `change_note(now: int, before: int, unit: str, against: str) -> tuple[str, int]`
  - `Period(range, first_day, last_day, start, end, prev_start, prev_end, label, to_today)`, in `schemas/reports.py`. Datetimes are naive UTC.
  - In `registry.py`:
    - `@dataclass(frozen=True) class ReportContext(organisation: str, generated_by: str, time_zone: str, today: date, department_labels: dict[str, str], departments: tuple[str, ...], organisation_count: int | None = None, for_export: bool = False)`
      - `departments`: the department keys the viewer can see, never "none". An operator on all organisations gets the union of every organisation's departments. It drives "Departments: all (N)"; when it is empty the chip is "Departments: all" with no count.
      - `organisation_count`: None for a member, which gives no Organisation chip. For an operator, it is the number of organisations.
    - `@dataclass(frozen=True) class ReportDef(key: str, title: str, description: str, build: Callable[[Session, OrgScope, ReportRequest, ReportContext], ReportResult])`
- Builders import `ReportContext` under `TYPE_CHECKING` only, so Task 6's `registry.py` can import them.

`tests/report_helpers.py` (complete):
```python
from datetime import UTC, date, datetime

from backend.models import CallLog
from backend.services import local_time
from backend.services.reports.registry import ReportContext
from backend.services.scope import OrgScope, resolve_scope
from tests.conftest import make_call_log

NOW = datetime(2026, 11, 24, 8, 0, tzinfo=UTC)  # Tuesday 24 Nov 2026, 08:00 UTC
TODAY = date(2026, 11, 24)
START, END = datetime(2026, 11, 18), datetime(2026, 11, 25)  # the default "last 7 days" in UTC
SUPPORT_DECLINED = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
SUPPORT_ACCEPTED = {**SUPPORT_DECLINED, "outcome": "accepted"}


def freeze(monkeypatch) -> None:
    monkeypatch.setattr(local_time, "_now", lambda: NOW)  # as tests/test_board.py:18


def report_call(db, tenant, **overrides) -> CallLog:
    return make_call_log(db, tenant, **{"started_at": datetime(2026, 11, 20, 10, 0), **overrides})


def scope_for(db, user, tenant=None) -> OrgScope:
    return resolve_scope(db, user, tenant.id if tenant else None, allow_platform=True)


def context(**overrides) -> ReportContext:
    return ReportContext(**{
        "organisation": "Test Corp", "generated_by": "Owner", "time_zone": "UTC", "today": TODAY,
        "department_labels": {"billing": "Billing", "support": "Support"}, "departments": ("billing", "support"),
        "organisation_count": None, "for_export": False, **overrides})
```
The fixtures `db`, `tenant` (departments billing=1001 and support=1002, time zone UTC), `owner`, `staff_limited` (support only), `super_admin` and `bluebay` are in `tests/conftest.py`, at lines 136, 154, 353, 374, 309 and 553.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_filters.py`.

  ```python
  import re
  from datetime import date, datetime, time, timedelta

  import pytest
  from pydantic import ValidationError

  from backend.models import CallLog, Disposition
  from backend.schemas.reports import ReportFilters
  from backend.services.reports.filters import (
      change_note, compared_with, department_label, duration_text, filter_chips, mask_number, number_text,
      percent_text, report_query, resolve_period, scoped_filters)
  from tests.report_helpers import (
      END, NOW, START, SUPPORT_ACCEPTED, TODAY, context, freeze, report_call, scope_for)

  NOW_UTC = NOW.replace(tzinfo=None)


  @pytest.fixture(autouse=True)
  def _frozen(monkeypatch):
      freeze(monkeypatch)


  @pytest.fixture
  def calls(db, tenant, bluebay):
      def c(**kw):
          return report_call(db, tenant, **kw)
      return {
          "a": c(department="billing", duration_seconds=30, caller_id="+971505550101", after_hours=False),
          "b": c(department="support", disposition=Disposition.transferred, duration_seconds=200,
                 caller_id="+971505550202", staff_match="recognised", put_through_to="Sam Lee", transfer_warm=True,
                 after_hours=True, transfer_attempts=[SUPPORT_ACCEPTED]),
          "c": c(disposition=Disposition.voicemail, duration_seconds=90, caller_id="+447700900123",
                 returned_at=datetime(2026, 11, 21), needs_attention=True),
          "d": c(disposition=Disposition.voicemail, duration_seconds=90, flagged=True),
          "e": c(department="billing", disposition=Disposition.abandoned, duration_seconds=5, caller_id="anonymous",
                 spam_reason="no_speech"),
          "f": c(department="billing", disposition=Disposition.blocked, duration_seconds=0),
          "t": c(department="billing", is_test=True),
          "old": c(department="billing", started_at=datetime(2026, 11, 1)),
          "x": report_call(db, bluebay),
      }


  def ids(db, scope, filters):
      return set(db.scalars(report_query(scope, filters, START, END, [CallLog.id])))


  def chips(ctx=None, **kw):
      f = ReportFilters(**kw)
      return filter_chips(f, resolve_period(f, "UTC", TODAY), ctx or context())


  # --- periods
  def test_today_in_dubai_starts_at_local_midnight_and_compares_with_the_day_before_by_this_time():
      p = resolve_period(ReportFilters(range="today"), "Asia/Dubai", TODAY)
      assert (p.first_day, p.last_day, p.to_today) == (TODAY, TODAY, True)
      assert (p.start, p.end) == (datetime(2026, 11, 23, 20), datetime(2026, 11, 24, 20))
      assert (p.prev_start, p.prev_end) == (datetime(2026, 11, 22, 20), datetime(2026, 11, 23, 8))  # 12:00 local
      assert p.label == "24 Nov 2026"


  @pytest.mark.parametrize("range_, first, last, label", [
      ("today", TODAY, TODAY, "24 Nov 2026"),
      ("yesterday", date(2026, 11, 23), date(2026, 11, 23), "23 Nov 2026"),
      ("last_7_days", date(2026, 11, 18), TODAY, "18–24 Nov 2026"),
      ("last_30_days", date(2026, 10, 26), TODAY, "26 Oct – 24 Nov 2026"),
      ("this_month", date(2026, 11, 1), TODAY, "1–24 Nov 2026"),
      ("last_month", date(2026, 10, 1), date(2026, 10, 31), "1–31 Oct 2026"),
  ])
  def test_every_quick_range(range_, first, last, label):
      p = resolve_period(ReportFilters(range=range_), "UTC", TODAY)
      n = (last - first).days + 1
      assert (p.first_day, p.last_day, p.label) == (first, last, label)
      assert (p.start, p.end) == (datetime.combine(first, time()), datetime.combine(last + timedelta(days=1), time()))
      assert p.prev_start == p.start - timedelta(days=n)
      assert p.prev_end == (p.prev_start + (NOW_UTC - p.start) if last == TODAY else p.start)


  def test_last_month_in_january_is_december_of_the_year_before():
      p = resolve_period(ReportFilters(range="last_month"), "UTC", date(2026, 1, 15))
      assert (p.first_day, p.last_day, p.label) == (date(2025, 12, 1), date(2025, 12, 31), "1–31 Dec 2025")
      assert (p.start, p.end, p.prev_start, p.prev_end) == (
          datetime(2025, 12, 1), datetime(2026, 1, 1), datetime(2025, 10, 31), datetime(2025, 12, 1))


  def test_last_month_across_the_clock_change_in_london():
      p = resolve_period(ReportFilters(range="last_month"), "Europe/London", date(2026, 4, 10))
      assert (p.start, p.end) == (datetime(2026, 3, 1, 0), datetime(2026, 3, 31, 23))


  @pytest.mark.parametrize("first, last, label", [
      (date(2026, 10, 28), date(2026, 11, 3), "28 Oct – 3 Nov 2026"),
      (date(2026, 12, 28), date(2027, 1, 3), "28 Dec 2026 – 3 Jan 2027"),  # future dates are allowed: no calls
  ])
  def test_custom_range_labels(first, last, label):
      f = ReportFilters(range="custom", date_from=first, date_to=last)
      assert resolve_period(f, "UTC", TODAY).label == label


  def test_compared_with():
      def p(range_):
          return resolve_period(ReportFilters(range=range_), "UTC", TODAY)
      assert [compared_with(p(r)) for r in ("today", "yesterday", "last_7_days", "last_month")] == [
          "the day before by this time", "the day before", "the 7 days before by this time", "the 31 days before"]


  @pytest.mark.parametrize("kwargs, message", [
      ({"range": "custom", "date_to": date(2026, 1, 3)}, "Choose the first day too."),
      ({"range": "custom", "date_from": date(2026, 1, 3)}, "Choose the last day too."),
      ({"range": "custom", "date_from": date(2026, 1, 3), "date_to": date(2026, 1, 2)},
       "The last day can't be before the first."),
      ({"range": "custom", "date_from": date(2025, 1, 1), "date_to": date(2026, 1, 2)}, "Choose at most 366 days."),
      ({"min_seconds": 120, "max_seconds": 60}, "The longest can't be shorter than the shortest."),
      ({"surprise": 1}, "Extra inputs are not permitted"),
  ])
  def test_filters_refuse_what_cant_be_shown(kwargs, message):
      with pytest.raises(ValidationError, match=re.escape(message)):
          ReportFilters(**kwargs)


  # --- the query
  @pytest.mark.parametrize("kwargs, expected", [
      ({}, "abcdef"),
      ({"include_test": True}, "abcdeft"),
      ({"departments": ["billing"]}, "aef"),
      ({"departments": ["none"]}, "cd"),
      ({"departments": ["support", "none"]}, "bcd"),
      ({"people": ["Sam Lee"]}, "b"),
      ({"outcomes": ["voicemail", "abandoned"]}, "cde"),
      ({"caller_number": "+971 50 555 0101"}, "a"),                    # exact, compacted like the call log
      ({"caller_number": "+97150555", "caller_match": "starts_with"}, "ab"),
      ({"caller_number": "+971 50", "caller_match": "starts_with"}, "ab"),
      ({"caller_number": "50555", "caller_match": "starts_with"}, ""),  # starts with, not contains
      ({"caller_number": "%", "caller_match": "starts_with"}, ""),      # LIKE wildcards are escaped
      ({"callers": "staff"}, "b"),
      ({"callers": "outside"}, "acdef"),
      ({"hours": "business"}, "acdef"),                                 # not after hours: False or unknown
      ({"hours": "after"}, "b"),
      ({"returned": "returned"}, "c"),
      ({"returned": "not_returned"}, "d"),                              # only messages can be returned
      ({"min_seconds": 60}, "bcd"),
      ({"max_seconds": 60}, "aef"),
      ({"min_seconds": 60, "max_seconds": 100}, "cd"),
      ({"needs_attention": True}, "c"),
      ({"flagged": True}, "d"),
      ({"spam": True}, "e"),
  ])
  def test_each_filter(db, owner, tenant, calls, kwargs, expected):
      assert ids(db, scope_for(db, owner, tenant), ReportFilters(**kwargs)) == {calls[n].id for n in expected}


  def test_a_department_limited_member_sees_only_their_departments(db, staff_limited, tenant, calls):
      assert ids(db, scope_for(db, staff_limited, tenant), ReportFilters()) == {calls["b"].id}


  def test_a_limited_member_asking_for_other_departments_is_narrowed_to_theirs(db, staff_limited, tenant, calls):
      scope = scope_for(db, staff_limited, tenant)
      assert scoped_filters(ReportFilters(departments=["billing", "none"]), scope).departments == []
      assert scoped_filters(ReportFilters(departments=["billing", "support"]), scope).departments == ["support"]
      for asked in (["billing", "none"], ["billing"], ["billing", "support"]):
          assert ids(db, scope, ReportFilters(departments=asked)) == {calls["b"].id}


  def test_a_members_tenant_id_filter_never_widens_their_scope(db, owner, tenant, bluebay, calls):
      assert ids(db, scope_for(db, owner, tenant), ReportFilters(tenant_id=bluebay.id)) == \
          {calls[n].id for n in "abcdef"}


  def test_super_admin_all_organisations_and_one(db, super_admin, tenant, bluebay, calls):
      assert ids(db, scope_for(db, super_admin), ReportFilters()) == {calls[n].id for n in [*"abcdef", "x"]}
      assert ids(db, scope_for(db, super_admin, bluebay), ReportFilters()) == {calls["x"].id}


  def test_only_the_columns_asked_for_are_selected(owner, db, tenant):
      sql = str(report_query(scope_for(db, owner, tenant), ReportFilters(), START, END,
                             [CallLog.id, CallLog.disposition]).compile())
      assert not {"ai_summary", "action_items", "voicemail_message", "attention_reason"} & set(re.findall(r"\w+", sql))


  # --- chips (R8)
  def test_the_default_chips():
      assert chips() == ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"]


  def test_every_chip_in_order():
      assert chips(
          context(organisation_count=3), range="custom", date_from=date(2026, 10, 28), date_to=date(2026, 11, 3),
          hours="after", departments=["billing", "none"], people=["Ann Lee", "Bob Ray"],
          outcomes=["transferred", "voicemail"], caller_number="+9715", caller_match="starts_with", callers="outside",
          include_test=True, returned="not_returned", min_seconds=60, max_seconds=300, needs_attention=True,
          flagged=True, spam=True, mask_numbers=True,
      ) == ["Date: 28 Oct – 3 Nov 2026", "After hours only", "Departments: Billing, No department",
            "People: Ann Lee, Bob Ray", "Outcomes: Put through, Message taken", "Caller number starts with +9715",
            "Outside callers only", "Includes test calls", "Messages: not returned", "Call length: 1:00–5:00",
            "Needs attention", "Asked for instructions", "Likely spam", "Caller numbers masked",
            "Organisation: all (3)"]


  @pytest.mark.parametrize("ctx, kwargs, chip", [
      (None, {"range": "today"}, "Date: today"),
      (None, {"range": "custom", "date_from": date(2026, 11, 18), "date_to": TODAY}, "Date: 18–24 Nov 2026"),
      (None, {"hours": "business"}, "Business hours only"),
      (None, {"departments": ["front_desk"]}, "Departments: Front desk"),
      (context(departments=()), {}, "Departments: all"),
      (None, {"people": ["Ann Lee"]}, "Person: Ann Lee"),
      (None, {"caller_number": "+971501234567"}, "Caller number: +971501234567"),
      (None, {"caller_number": "+971501234567", "mask_numbers": True}, "Caller number: •••567"),
      (None, {"callers": "staff"}, "Staff only"),
      (None, {"returned": "returned"}, "Messages: returned"),
      (None, {"min_seconds": 60}, "Call length: at least 1:00"),
      (None, {"max_seconds": 300}, "Call length: at most 5:00"),
      (context(organisation="Harbourline Logistics", organisation_count=4), {"tenant_id": 5},
       "Organisation: Harbourline Logistics"),
  ])
  def test_each_chip(ctx, kwargs, chip):
      assert chip in chips(ctx, **kwargs)


  # --- text
  def test_mask_number():
      assert [mask_number(n) for n in ("+971505550101", "+971 50 555 0101", "12", "anonymous", None)] == \
          ["•••101", "•••101", "•••12", "anonymous", None]


  def test_text_helpers():
      assert [duration_text(s) for s in (14, 222, 3725, 0, None)] == ["0:14", "3:42", "1:02:05", "0:00", "—"]
      assert (percent_text(0.333), percent_text(None), number_text(1234)) == ("33%", "—", "1,234")
      assert [department_label(k) for k in ("none", "ext 1999", "front_desk")] == ["No department", "ext 1999", "Front desk"]
      against = "the 7 days before"
      assert [change_note(now, before, "call", against) for now, before in ((12, 10), (3, 2), (2, 5), (4, 4), (5, 0))] == [
          ("↑ 20% on the 7 days before", 1), ("↑ 1 call on the 7 days before", 1),
          ("↓ 3 calls on the 7 days before", -1), ("Same as the 7 days before", 0),
          ("↑ 5 calls on the 7 days before", 1)]
  ```

- [ ] **Step 2: Run the tests and confirm they fail.**
  `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_filters.py"`
  Expected: FAIL at collection with `ModuleNotFoundError: No module named 'backend.schemas.reports'`.

- [ ] **Step 3: Implement.**
  - **`schemas/reports.py`:**
    - The contract models.
    - `BarRow(label: str, values: list[int], total: int)`. `values` is a list of counts in the order of its `StackedBars.series` (segment i is `values[i]`), never a dict.
    - `ReportFilters` fields and defaults, exactly (they match the frontend's `DEFAULT_FILTERS`):
      - `range: Literal["today", "yesterday", "last_7_days", "last_30_days", "this_month", "last_month", "custom"] = "last_7_days"`
      - `date_from: date | None = None`, `date_to: date | None = None`
      - `hours: Literal["all", "business", "after"] = "all"`
      - `departments: list[str] = []`, `people: list[str] = []`
      - `outcomes: list[Disposition] = []`
      - `caller_number: str | None = None`
      - `caller_match: Literal["exact", "starts_with"] = "exact"`
      - `callers: Literal["all", "staff", "outside"] = "all"`
      - `include_test: bool = False`
      - `returned: Literal["all", "returned", "not_returned"] = "all"`
      - `min_seconds: int | None = None`, `max_seconds: int | None = None`
      - `needs_attention: bool = False`, `flagged: bool = False`, `spam: bool = False`, `mask_numbers: bool = False`
      - `tenant_id: int | None = None`
    - `ReportFilters` rules:
      - Uses `ConfigDict(extra="forbid")`. It is not strict, because JSON sends dates as strings.
      - `caller_number` is stripped and at most 64 characters. A blank value becomes None.
      - `departments` and `people` hold at most 50 strings each: departments of at most 64 characters (the column's length), people of at most 120.
      - Seconds must be ≥ 0, and `tenant_id` must be ≥ 1.
      - A `model_validator(mode="after")` raises the five messages. They use the dashboard's wording and `MAX_DAYS`. Dates are ignored unless `range == "custom"`.
    - `ReportRequest(filters: ReportFilters = ReportFilters(), page: int = 1, page_size: int = 50, sort: str | None = None, desc: bool = True)`: `page` ≥ 1, `page_size` from 1 to 200, `sort` at most 40 characters.
    - `ExportRequest(filters: ReportFilters, format: Literal["pdf", "xlsx", "csv"])`.
  - **`resolve_period`:**
    - Days back from `today`: today (0, 0), yesterday (1, 1), last_7_days (6, 0), last_30_days (29, 0).
    - `this_month` runs from the 1st to today. `last_month` runs from the previous month's 1st to the day before this month's 1st.
    - Bounds come from `start_of_day(first_day)` and `start_of_day(last_day + 1)`.
    - With `n` days, `prev_start = start_of_day(first_day - n)`.
    - `prev_end` is `start`. When `to_today`, it is `prev_start + (min(now, end) - start)`, where `now` is `_now()` as naive UTC.
    - Label forms: one day, same month, same year, and across years, as in the tests.
  - **`report_query`:** `select(*columns).where(*in_scope(scope), started_at >= start, started_at < end, *_clauses(scoped_filters(filters, scope)))`. `filters.tenant_id` is ignored, so only the scope picks organisations.
    - `departments`: `department IN (...)`, with `OR department IS NULL` when `NO_DEPARTMENT` is listed.
    - `people`: `put_through_to IN`.
    - `outcomes`: `disposition IN`.
    - Caller number: compact the value as `_caller_id_match` does. `exact` is `caller_id IN {raw, compact}`. `starts_with` is an escaped `ilike(prefix + "%")` on both forms.
    - `callers`: `staff` is `staff_match IN STAFF_MATCHES`. `outside` is `staff_match IS NULL OR NOT IN`.
    - `hours`: `business` is `after_hours IS NOT TRUE`. `after` is `IS TRUE`.
    - Test calls are left out unless `include_test`.
    - `returned` other than `"all"` adds `disposition = voicemail` and `returned_at IS [NOT] NULL`.
    - Seconds, `needs_attention`, `flagged` and `spam` (`spam_reason IS NOT NULL`) are plain clauses.
  - **`filter_chips`:**
    - Order and wording follow R8, as the tests pin them.
    - Date, Departments, Person and Test calls always appear. The others appear only when set.
    - "Departments: all (N)" uses `len(ctx.departments)`. With no departments it is "Departments: all".
    - Department labels use `department_label` through `ctx.department_labels`. `none` is "No department".
    - An exact caller number is masked when `mask_numbers` is on.
    - Organisation appears only when `ctx.organisation_count is not None`. It shows `all (N)` when `filters.tenant_id` is None, and `ctx.organisation` otherwise.
  - **`change_note`:** below 10 earlier calls it gives the plain difference, otherwise a percentage (DESIGN.md "change line").
  - **`compared_with`:** n == 1 gives "the day before", otherwise "the {n} days before". " by this time" is added when `to_today`.

- [ ] **Step 4: Run the tests and confirm they pass.** Run the same command. Expected: all pass.

- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/reports.py backend/services/reports/__init__.py backend/services/reports/filters.py backend/services/reports/registry.py tests/report_helpers.py tests/test_report_filters.py
  git commit -m "feat(reports): report filters, chips, periods and result schemas

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: Department summary report

**Files:**
- Create: `backend/services/reports/department_summary.py`
- Test: `tests/test_report_department_summary.py`
- Reuses, unchanged:
  - `backend/services/call_tally.py:28-31` (`local_slot`)
  - `backend/services/call_service.py:125-133` (`list_call_logs`; tests only)
  - `backend/database.py` (`utcnow`)

**Interfaces:**
- Consumes: everything Task 4 produces.
- Produces: `build_department_summary(db, scope, req, ctx) -> ReportResult`
  - key `"department_summary"`, title `"Department summary"`, subtitle `"Calls and outcomes by department"`
  - Cards, in order (key / label):
    - `total` / Total calls
    - `answered` / Answered by Keeva
    - `put_through` / Put through
    - `messages` / Messages taken
    - `abandoned` / Abandoned
    - `wait` / Average wait during transfer
  - `bars`: "Outcomes by department", with series completed, transferred, voicemail, abandoned and blocked, labelled by `OUTCOME_LABELS`. Each `BarRow.values` is `[completed, transferred, voicemail, abandoned, blocked]`, a list in that series order.
  - `heatmap`: "Peak hours". Rows are Mon–Sun, and columns are "HH:00" from the first to the last hour that has calls. It is None with no calls.
  - One table, key `"departments"`, title `"By department"`, with these columns (key / label / kind). None is sortable.
    - `department` / Department / text
    - `total` / Calls / int
    - `completed` / Answered by Keeva / int
    - `transferred` / Put through / int
    - `put_through_rate` / Put-through rate / percent
    - `voicemail` / Messages / int
    - `not_returned` / Not returned / int
    - `abandoned` / Abandoned / int
    - `blocked` / Blocked / int
    - `average_seconds` / Average length / duration
    - `average_wait` / Average wait / duration
    - `repeat_callers` / Repeat callers / int

    A `total` row follows, with `department` set to "Total".
  - Rows are labelled with `department_cell`. They are ordered by total descending, then by label. "No department" or "Other departments" always comes last (R17).

- [ ] **Step 1: Write the failing tests** in `tests/test_report_department_summary.py`. The fixture `two_org_person` (Owner of Harbourline) is in `tests/conftest.py:561`, and `harbourline` (Asia/Dubai) is at `:545`.

  ```python
  import time
  from datetime import date, datetime, timedelta

  import pytest
  from sqlalchemy import insert

  from backend.models import CallLog, Disposition
  from backend.models import types as model_types
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.call_service import CallLogFilters, list_call_logs
  from backend.services.reports.department_summary import build_department_summary
  from tests.report_helpers import END, START, SUPPORT_DECLINED, context, freeze, report_call, scope_for

  A, B = "+971505550101", "+971505550202"
  BILLING_ACCEPTED = {**SUPPORT_DECLINED, "department": "billing", "outcome": "accepted"}


  @pytest.fixture(autouse=True)
  def _frozen(monkeypatch):
      freeze(monkeypatch)


  @pytest.fixture
  def mixed_calls(db, tenant):
      spec = [("billing", "completed"), ("billing", "completed"), ("billing", "transferred"), ("billing", "voicemail"),
              ("billing", "abandoned"), ("support", "transferred"), ("support", "voicemail"), ("support", "blocked"),
              (None, "completed"), (None, "voicemail"), (None, "abandoned"), (None, "completed")]
      calls = [report_call(db, tenant, department=d, disposition=Disposition(o), started_at=datetime(2026, 11, 20, 9 + i % 8))
               for i, (d, o) in enumerate(spec)]
      calls += [report_call(db, tenant, department="billing", is_test=True) for _ in range(2)]
      calls.append(report_call(db, tenant, department="billing", started_at=datetime(2026, 11, 10)))  # before the dates
      return calls


  def run(db, scope, ctx=None, **filters):
      return build_department_summary(db, scope, ReportRequest(filters=ReportFilters(**filters)), ctx or context())


  def card(result, key):
      return next(c for c in result.cards if c.key == key)


  def test_totals_match_the_raw_calls(db, owner, tenant, mixed_calls):
      r = run(db, scope_for(db, owner, tenant))
      raw = [c for c in mixed_calls if not c.is_test and START <= c.started_at < END]
      table = r.tables[0]
      assert [c.key for c in r.cards] == ["total", "answered", "put_through", "messages", "abandoned", "wait"]
      assert card(r, "total").value == table.total["total"] == sum(row["total"] for row in table.rows) == len(raw) == 12
      for outcome in ("completed", "transferred", "voicemail", "abandoned", "blocked"):
          assert table.total[outcome] == sum(c.disposition.value == outcome for c in raw)
      assert [row["department"] for row in table.rows] == ["Billing", "Support", "No department"]
      assert [b.total for b in r.bars.rows] == [row["total"] for row in table.rows]
      assert [s.key for s in r.bars.series] == ["completed", "transferred", "voicemail", "abandoned", "blocked"]
      assert r.bars.rows[0].values == [2, 1, 1, 1, 0]  # Billing, in series order
      assert all(sum(b.values) == b.total for b in r.bars.rows)
      assert sum(map(sum, r.heatmap.values)) == len(raw)


  def test_total_matches_the_call_log_for_the_same_dates(db, owner, tenant, mixed_calls):
      scope = scope_for(db, owner, tenant)
      _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)), 1, 1)
      assert card(run(db, scope, include_test=True), "total").value == listed == 14


  def test_repeat_callers_count_real_numbers_only(db, owner, tenant):
      for dept, number in [("billing", A), ("billing", A), ("support", A), ("billing", B), ("support", B),
                           ("billing", "0"), ("billing", "0"), ("billing", "12345"), ("billing", "12345"),
                           ("billing", "anonymous"), ("billing", "anonymous")]:
          report_call(db, tenant, department=dept, caller_id=number)
      table = run(db, scope_for(db, owner, tenant)).tables[0]
      rows = {row["department"]: row for row in table.rows}
      assert (rows["Billing"]["repeat_callers"], rows["Support"]["repeat_callers"]) == (1, 0)
      assert table.total["repeat_callers"] == 2  # A and B over the whole period, not the sum of the rows


  def test_put_through_rate_and_warm_share(db, owner, tenant):
      for warm in (True, False):
          report_call(db, tenant, department="billing", disposition=Disposition.transferred, transfer_warm=warm)
      for _ in range(2):
          report_call(db, tenant, department="billing")
      r = run(db, scope_for(db, owner, tenant))
      assert r.tables[0].rows[0]["put_through_rate"] == 0.5
      assert (card(r, "put_through").value, card(r, "put_through").note) == (2, "50% of calls · 50% warm")
      assert (card(r, "answered").display, card(r, "answered").note) == ("2", "50% of calls")


  def test_messages_card_counts_not_returned(db, owner, tenant):
      report_call(db, tenant, disposition=Disposition.voicemail, returned_at=datetime(2026, 11, 21))
      report_call(db, tenant, disposition=Disposition.voicemail)
      assert card(run(db, scope_for(db, owner, tenant)), "messages").note == "1 not returned"


  def test_total_and_abandoned_compare_with_the_period_before_by_this_time(db, owner, tenant):
      for d in (Disposition.completed, Disposition.completed, Disposition.abandoned):
          report_call(db, tenant, disposition=d)
      for t in (datetime(2026, 11, 12, 10), datetime(2026, 11, 17, 7, 59), datetime(2026, 11, 17, 9)):
          report_call(db, tenant, disposition=Disposition.abandoned, started_at=t)  # 09:00 is later in the day than now
      r = run(db, scope_for(db, owner, tenant))
      assert (card(r, "total").note, card(r, "total").tone) == ("↑ 1 call on the 7 days before by this time", "neutral")
      assert (card(r, "abandoned").note, card(r, "abandoned").tone) == (
          "33% of calls · ↓ 1 call on the 7 days before by this time", "good")


  def test_no_department_row_only_when_needed_and_last(db, owner, tenant):
      for dept in ("support", "support", "billing", "front_desk"):
          report_call(db, tenant, department=dept)

      def labels():
          return [row["department"] for row in run(db, scope_for(db, owner, tenant)).tables[0].rows]
      assert labels() == ["Support", "Billing", "Front desk"]  # an unknown key is humanised (R12)
      for _ in range(3):
          report_call(db, tenant, department=None)
      assert labels() == ["Support", "Billing", "Front desk", "No department"]


  def test_wait_card(db, owner, tenant):
      for wait in (30, 90, None):
          report_call(db, tenant, disposition=Disposition.transferred, transfer_wait_seconds=wait)
      w = card(run(db, scope_for(db, owner, tenant)), "wait")
      assert (w.value, w.display, w.note) == (60, "1:00", "Longest 1:30")


  def test_wait_card_without_waits(db, owner, tenant):
      report_call(db, tenant)
      w = card(run(db, scope_for(db, owner, tenant)), "wait")
      assert (w.value, w.display, w.note) == (None, "—", "Not recorded for these calls")


  def test_peak_hours_in_the_organisations_zone(db, two_org_person, harbourline):
      for t in (datetime(2026, 11, 23, 5, 30), datetime(2026, 11, 23, 7, 10)):  # Mon 09:30 and 11:10 in Dubai
          report_call(db, harbourline, started_at=t)
      h = run(db, scope_for(db, two_org_person, harbourline),
              context(time_zone="Asia/Dubai", organisation="Harbourline Logistics")).heatmap
      assert h.rows == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
      assert (h.columns, h.values[0], sum(map(sum, h.values))) == (["09:00", "10:00", "11:00"], [1, 0, 1], 2)


  def test_all_organisations_use_the_contexts_zone(db, super_admin, harbourline, bluebay):
      report_call(db, harbourline, started_at=datetime(2026, 11, 23, 5, 30))
      report_call(db, bluebay, started_at=datetime(2026, 11, 23, 7, 10))
      r = run(db, scope_for(db, super_admin),
              context(organisation="All organisations", organisation_count=2))
      assert (r.heatmap.columns, r.heatmap.values[0]) == (["05:00", "06:00", "07:00"], [1, 0, 1])
      assert r.chips[-1] == "Organisation: all (2)"


  def test_no_calls_gives_zeros_and_no_heatmap(db, owner, tenant):
      r = run(db, scope_for(db, owner, tenant))
      assert (card(r, "total").value, r.heatmap, r.tables[0].rows, r.bars.rows) == (0, None, [], [])
      assert r.tables[0].total["total"] == 0


  def test_a_limited_member_sees_their_departments_and_one_other_row(db, staff_limited, owner, tenant):
      report_call(db, tenant, department="support")                                         # noted only (Task 2)
      report_call(db, tenant, department="billing", transfer_attempts=[SUPPORT_DECLINED])  # offered to support
      report_call(db, tenant, department=None, transfer_attempts=[SUPPORT_DECLINED])
      report_call(db, tenant, department="billing", transfer_attempts=[BILLING_ACCEPTED])  # not theirs
      report_call(db, tenant, department=None)                                             # not theirs
      limited = run(db, scope_for(db, staff_limited, tenant), context(departments=("support",)),
                    departments=["billing", "none"])                                       # a hand-edited URL
      table = limited.tables[0]
      assert [(row["department"], row["total"]) for row in table.rows] == [("Support", 1), ("Other departments", 2)]
      assert table.total["total"] == 3 and [b.label for b in limited.bars.rows] == ["Support", "Other departments"]
      assert "Departments: all (1)" in limited.chips and not any("Billing" in c for c in limited.chips)
      owner_rows = run(db, scope_for(db, owner, tenant)).tables[0].rows
      assert [(row["department"], row["total"]) for row in owner_rows] == [
          ("Billing", 2), ("Support", 1), ("No department", 2)]


  def test_header(db, owner, tenant):
      r = run(db, scope_for(db, owner, tenant), context(generated_by="Sam Lee"))
      assert (r.key, r.title, r.subtitle) == ("department_summary", "Department summary", "Calls and outcomes by department")
      assert (r.period_label, r.organisation, r.generated_by, r.time_zone) == ("18–24 Nov 2026", "Test Corp", "Sam Lee", "UTC")
      assert r.chips[0] == "Date: last 7 days" and r.truncated is False


  def test_never_decrypts(db, owner, tenant, mixed_calls, monkeypatch):
      seen = []
      monkeypatch.setattr(model_types, "decrypt_value", lambda token: seen.append(token) or "")  # R14
      run(db, scope_for(db, owner, tenant))
      assert seen == []


  def test_100k_calls_in_under_10_seconds(db, owner, tenant):
      outcomes = list(Disposition)
      db.execute(insert(CallLog), [
          {"tenant_id": tenant.id, "caller_id": f"+9715055{i % 5000:05d}", "disposition": outcomes[i % 5],
           "duration_seconds": i % 600, "started_at": datetime(2026, 11, 18) + timedelta(seconds=6 * i),
           "department": ("billing", "support", None)[i % 3], "transfer_wait_seconds": i % 40 or None,
           "transfer_attempts": [], "transfer_warm": False, "is_test": False}
          for i in range(100_000)])
      db.commit()
      started = time.monotonic()
      r = run(db, scope_for(db, owner, tenant))
      assert time.monotonic() - started < 10 and card(r, "total").value == 100_000
  ```

- [ ] **Step 2: Run the tests and confirm they fail.**
  `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_department_summary.py"`
  Expected: FAIL with `ModuleNotFoundError: No module named 'backend.services.reports.department_summary'`.

- [ ] **Step 3: Implement** `build_department_summary` in `department_summary.py`.
  - Set `f = scoped_filters(req.filters, scope)` and `period = resolve_period(f, ctx.time_zone, ctx.today)`.
  - Run one `report_query` over plain columns only: `department`, `disposition`, `transfer_warm`, `returned_at`, `duration_seconds`, `transfer_wait_seconds`, `started_at`, `caller_id`. Aggregate in one Python pass, keyed by `department_cell(...)`.
  - Run a second `report_query(scope, f, prev_start, prev_end, [func.count(), func.sum(case((disposition == abandoned, 1), else_=0))])`.
  - Averages leave out blocked calls. Wait figures use only non-null waits, rounded to whole seconds.
  - Repeat callers: numbers with at least 6 digits (R26) and more than one call, counted per row and over the whole period.
  - Heatmap: built with `local_slot(started_at, local_time.zone(ctx.time_zone))`.
  - Tones: `total` is always neutral. `abandoned` is `bad` when up, `good` when down and `neutral` when the same.
  - Bars: one `BarRow(label, values=[completed, transferred, voicemail, abandoned, blocked], total)` per table row, in the table's row order. `values` is a list in `series` order, never a dict.
  - Table: `page=1`, `page_size = max(len(rows), 1)`, `total_rows = len(rows)`.
  - Result: `truncated=False`, `generated_at=utcnow()`, `chips=filter_chips(f, period, ctx)`, `period_label=period.label`, and the organisation, generated_by and time_zone from `ctx`.

- [ ] **Step 4: Run the tests and confirm they pass.** Run the same command. Expected: all pass, and the 100k test finishes in under 10 s.

- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/department_summary.py tests/test_report_department_summary.py
  git commit -m "feat(reports): department summary report

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Messages, put-through and call detail reports, and the report registry

**Files:**
- Create: `backend/services/reports/messages.py`, `put_through.py`, `call_detail.py`
- Create: `backend/services/reports/exporters.py`, holding only `EXPORT_ROW_LIMIT = 50_000` and `PDF_ROW_LIMIT = 5_000` (R4). Task 8 modifies this file.
- Modify: `backend/services/reports/registry.py` (from Task 4). Add `REPORTS`.
- Test: `tests/test_report_builders.py`
- Reuses, unchanged:
  - `backend/permissions.py` (`Cap.CALLS_VIEW`: the call log's rule for summaries, `backend/routers/call_logs.py:144-146`)
  - `backend/routers/call_logs.py:42-46` (`CSV_COLUMNS`, kept in Call detail)
  - `call_tally.reached` (Task 1)

**Interfaces:**
- Consumes: everything Task 4 produces, and `OrgScope.can`.
- Produces:
  - `build_messages_and_missed(db, scope, req, ctx) -> ReportResult`
    - key `"messages_and_missed"`, title "Messages and missed calls"
    - Cards: `messages`, `not_returned`, `abandoned`
    - Table `"calls"` (key / label / kind):
      - `started_at` / Date and time / datetime
      - `caller_id` / Caller number / text
      - `caller_name` / Caller name / text
      - `department` / Department / text
      - `outcome` / Outcome / text
      - `callback_number` / Callback number / text
      - `duration_seconds` / Length / duration
      - `returned` / Returned / bool
      - `returned_at` / Returned at / datetime
  - `build_put_through(db, scope, req, ctx) -> ReportResult`
    - key `"put_through"`, title "Put through"
    - Cards: `put_through`, `warm` (note "N% of put through"), `not_answered`, `declined`
    - `bars`: "Put through by department", with series `warm` and `cold`. It only has departments with calls put through. Each `BarRow.values` is `[warm, cold]`, a list in that series order.
    - Tables `by_person` and `by_department`, each with columns `name` (Person / Department, text) and `put_through`, `warm`, `cold`, `not_answered`, `declined` (int).
    - Each table has a total row and `page_size = max(len(rows), 1)` (R11).
  - `build_call_detail(db, scope, req, ctx) -> ReportResult`
    - key `"call_detail"`, title "Call detail"
    - Table `"calls"` (key / label / kind):
      - `started_at` / Date and time / datetime
      - `caller_id` / Caller number / text
      - `caller_name` / Caller name / text
      - `caller_company` / Company / text
      - `reference_number` / Reference / text
      - `intent_detected` / Reason for calling / text
      - `disposition` / Outcome / text
      - `duration_seconds` / Length / duration
      - `department` / Department / text
      - `put_through_to` / Put through to / text
      - `transferred_to_extension` / Extension / text
      - `transfer_warm` / Warm / bool
      - `transfer_wait_seconds` / Wait / duration
      - `after_hours` / After hours / bool
      - `callback_number` / Callback number / text
      - `returned_at` / Returned / datetime
      - `is_test` / Test call / bool
      - `flagged` / Asked for instructions / bool
      - `needs_attention` / Needs attention / bool
      - `spam` / Likely spam / bool
      - `ai_summary` / Summary / text
      - `action_items` / Action items / text
    - The last two columns appear only when `scope.can(Cap.CALLS_VIEW)`.
    - `Column.sortable` is True exactly for the `SORTABLE` keys (R10).
  - In `call_detail.py`:
    - `SORTABLE: dict[str, InstrumentedAttribute]`, with the keys `started_at`, `caller_id`, `caller_name`, `caller_company`, `disposition`, `duration_seconds`, `department`, `put_through_to`, `transfer_wait_seconds`, `returned_at`
    - `SUMMARY_CHUNK = 500` (R24)
    - `page_window(req, ctx) -> tuple[int, int]`: `(1, exporters.EXPORT_ROW_LIMIT)` when `ctx.for_export`, else `(req.page, req.page_size)`
    - `over_limit(total_rows: int) -> bool`
    - Both read `exporters.EXPORT_ROW_LIMIT` when called, so a test can patch it. `exporters` does not import the builders, so there is no import loop.
  - `REPORTS: dict[str, ReportDef]`, in the order `department_summary`, `messages_and_missed`, `put_through`, `call_detail`.
  - Cell formats:
    - datetime cells are naive UTC `datetime`s
    - department and outcome cells hold labels (`department_cell`, `OUTCOME_LABELS`)
    - numbers are already masked when `mask_numbers` is on
    - percent is a ratio from 0 to 1, and duration is whole seconds
  - `truncated` (R7): on every run, not only exports, `truncated = over_limit(total_rows)` for the table in Messages and Call detail. It is always False for the other two reports.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builders.py`.

  ```python
  import dataclasses
  from datetime import date, datetime

  import pytest
  from fastapi import HTTPException
  from sqlalchemy import func, select

  from backend.models import CallLog, Disposition
  from backend.models import types as model_types
  from backend.permissions import Cap
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.call_service import CallLogFilters, list_call_logs
  from backend.services.reports import call_detail, exporters
  from backend.services.reports.call_detail import SORTABLE, build_call_detail
  from backend.services.reports.messages import build_messages_and_missed
  from backend.services.reports.put_through import build_put_through
  from backend.services.reports.registry import REPORTS
  from tests.report_helpers import SUPPORT_DECLINED, context, freeze, report_call, scope_for

  SAM_WARM = {"department": "billing", "person": "Sam Lee", "style": "warm", "outcome": "accepted", "notes_due": False}
  SAM_COLD = {**SAM_WARM, "style": "cold", "outcome": "put_through"}
  ANA_NO_ANSWER = {"department": "sales", "person": "Ana Diaz", "style": "cold", "outcome": "no_answer", "notes_due": False}
  DIAL_OUT = {"department": None, "person": "Sara", "style": "cold", "notes_due": False, "dialled": "+971501234567"}
  TAKEOVER = {"department": None, "style": "takeover", "outcome": "no_answer", "notes_due": False, "by": "Sam", "reason": "taken"}


  @pytest.fixture(autouse=True)
  def _frozen(monkeypatch):
      freeze(monkeypatch)


  def req(page=1, page_size=50, sort=None, desc=True, **filters):
      return ReportRequest(filters=ReportFilters(**filters), page=page, page_size=page_size, sort=sort, desc=desc)


  @pytest.fixture
  def messages(db, tenant):
      def at(hour, **kw):
          return report_call(db, tenant, started_at=datetime(2026, 11, 20, hour), **kw)
      return [at(10, disposition=Disposition.voicemail, department="billing", caller_id="+971505550101",
                 callback_number="+971505550222", returned_at=datetime(2026, 11, 21, 9)),
              at(11, disposition=Disposition.voicemail), at(12, disposition=Disposition.voicemail),
              at(13, disposition=Disposition.abandoned), at(14, disposition=Disposition.abandoned),
              at(15, disposition=Disposition.completed), at(16, disposition=Disposition.completed),
              at(17, disposition=Disposition.transferred)]


  @pytest.fixture
  def pt_calls(db, tenant):
      t = Disposition.transferred
      report_call(db, tenant, disposition=t, transfer_warm=True, put_through_to="Sam Lee", department="billing",
                  transfer_attempts=[SAM_WARM])
      report_call(db, tenant, disposition=t, put_through_to="Sam Lee", department="billing",
                  transfer_attempts=[ANA_NO_ANSWER, SAM_COLD])
      report_call(db, tenant, disposition=t, transfer_attempts=[{**DIAL_OUT, "outcome": "no_answer"},
                                                               {**DIAL_OUT, "outcome": "put_through"}])
      report_call(db, tenant, disposition=Disposition.voicemail, transfer_attempts=[SUPPORT_DECLINED])
      report_call(db, tenant, disposition=Disposition.voicemail, transfer_attempts=[TAKEOVER])


  @pytest.fixture
  def five(db, tenant):  # newest is 14:00; the 10:00 call has no department
      return [report_call(db, tenant, started_at=datetime(2026, 11, 20, 10 + i), duration_seconds=d,
                          caller_id="+971505550111", department="billing" if i else None,
                          ai_summary=f"Summary {i}", action_items=["Ring back"])
              for i, d in enumerate((50, 10, 40, 20, 30))]


  # --- messages and missed calls
  def test_messages_are_messages_and_hang_ups_only(db, owner, tenant, messages):
      r = build_messages_and_missed(db, scope_for(db, owner, tenant), req(), context())
      t = r.tables[0]
      assert (t.total_rows, len(t.rows), r.truncated) == (5, 5, False)
      assert [(c.key, c.value) for c in r.cards] == [("messages", 3), ("not_returned", 2), ("abandoned", 2)]
      assert [row["started_at"].hour for row in t.rows] == [14, 13, 12, 11, 10]
      assert [row["outcome"] for row in t.rows] == ["Abandoned"] * 2 + ["Message taken"] * 3
      assert [row["returned"] for row in t.rows] == [None, None, False, False, True]
      assert (t.rows[-1]["returned_at"], t.rows[-1]["department"], t.rows[0]["department"]) == (
          datetime(2026, 11, 21, 9), "Billing", "No department")


  def test_messages_outcome_filter_intersects(db, owner, tenant, messages):
      scope = scope_for(db, owner, tenant)
      assert build_messages_and_missed(db, scope, req(outcomes=["completed"]), context()).tables[0].total_rows == 0
      assert build_messages_and_missed(db, scope, req(outcomes=["voicemail", "completed"]), context()).tables[0].total_rows == 3


  def test_messages_returned_filter(db, owner, tenant, messages):
      rows = build_messages_and_missed(db, scope_for(db, owner, tenant), req(returned="returned"), context()).tables[0].rows
      assert [row["returned_at"] for row in rows] == [datetime(2026, 11, 21, 9)]


  def test_messages_mask_numbers(db, owner, tenant, messages):
      r = build_messages_and_missed(db, scope_for(db, owner, tenant), req(mask_numbers=True), context())
      assert (r.tables[0].rows[-1]["caller_id"], r.tables[0].rows[-1]["callback_number"]) == ("•••101", "•••222")
      assert "Caller numbers masked" in r.chips


  def test_messages_paged(db, owner, tenant, messages):
      t = build_messages_and_missed(db, scope_for(db, owner, tenant), req(page=2, page_size=2), context()).tables[0]
      assert ([row["started_at"].hour for row in t.rows], t.total_rows, t.page, t.page_size) == ([12, 11], 5, 2, 2)


  def test_messages_say_when_downloads_would_stop(db, owner, tenant, messages, monkeypatch):
      monkeypatch.setattr(exporters, "EXPORT_ROW_LIMIT", 4)
      scope = scope_for(db, owner, tenant)
      on_screen = build_messages_and_missed(db, scope, req(), context())
      assert (on_screen.truncated, len(on_screen.tables[0].rows)) == (True, 5)  # R7: said on screen too
      exported = build_messages_and_missed(db, scope, req(), context(for_export=True))
      assert (exported.truncated, len(exported.tables[0].rows)) == (True, 4)


  # --- put through
  def test_put_through_by_person_and_department_add_up(db, owner, tenant, pt_calls):
      r = build_put_through(db, scope_for(db, owner, tenant), req(), context())
      people, depts = r.tables

      def row(table, name):
          return next(x for x in table.rows if x["name"] == name)
      assert [x["name"] for x in people.rows] == ["Sam Lee", "No one by name", "Ana Diaz"]
      assert row(people, "Sam Lee") == {"name": "Sam Lee", "put_through": 2, "warm": 1, "cold": 1,
                                        "not_answered": 0, "declined": 0}
      assert row(people, "Ana Diaz")["not_answered"] == 1
      assert [x["name"] for x in depts.rows] == ["Billing", "Sales", "Support", "No department"]
      assert (row(depts, "Sales")["not_answered"], row(depts, "Support")["declined"]) == (1, 1)
      raw = db.scalar(select(func.count()).select_from(CallLog).where(CallLog.disposition == Disposition.transferred))
      assert people.total["put_through"] == depts.total["put_through"] == raw == 3
      assert depts.total["not_answered"] == 1  # the takeover and the dial-out tries don't count
      assert [(c.key, c.value) for c in r.cards] == [("put_through", 3), ("warm", 1), ("not_answered", 1), ("declined", 1)]
      assert r.cards[1].note == "33% of put through"
      assert [b.label for b in r.bars.rows] == ["Billing", "No department"]
      assert (people.page_size, depts.page_size, people.total_rows) == (3, 4, 3)


  def test_put_through_people_filter(db, owner, tenant, pt_calls):
      people = build_put_through(db, scope_for(db, owner, tenant), req(people=["Sam Lee"]), context()).tables[0]
      assert ([x["name"] for x in people.rows], people.total["put_through"]) == (["Sam Lee"], 2)


  # --- call detail
  def test_call_detail_pages_and_decrypts_only_the_page(db, owner, tenant, five, monkeypatch):
      seen, real = [], model_types.decrypt_value
      monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or real(t))
      t = build_call_detail(db, scope_for(db, owner, tenant), req(page=2, page_size=2), context()).tables[0]
      assert (t.total_rows, t.page, t.page_size, len(t.rows)) == (5, 2, 2, 2)
      assert [row["started_at"].hour for row in t.rows] == [12, 11]  # newest first by default
      assert len(seen) == 4  # 2 summaries and 2 action item lists
      assert (t.rows[0]["ai_summary"], t.rows[0]["action_items"]) == ("Summary 2", "Ring back")


  def test_call_detail_sorts_by_whitelisted_columns_only(db, owner, tenant, five):
      scope = scope_for(db, owner, tenant)
      t = build_call_detail(db, scope, req(sort="duration_seconds", desc=False), context()).tables[0]
      assert [row["duration_seconds"] for row in t.rows] == [10, 20, 30, 40, 50]
      assert [c.key for c in t.columns if c.sortable] == list(SORTABLE)
      with pytest.raises(HTTPException) as refused:
          build_call_detail(db, scope, req(sort="ai_summary"), context())
      assert (refused.value.status_code, refused.value.detail) == (422, "You can't sort by that column.")


  def test_call_detail_hides_summaries_without_call_log_access(db, owner, tenant, five, monkeypatch):
      seen = []
      monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or "")
      scope = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.DASHBOARD_VIEW}))
      t = build_call_detail(db, scope, req(), context()).tables[0]
      assert "ai_summary" not in [c.key for c in t.columns] and "ai_summary" not in t.rows[0] and seen == []


  def test_call_detail_export_stops_at_the_limit_and_says_so(db, owner, tenant, five, monkeypatch):
      monkeypatch.setattr(exporters, "EXPORT_ROW_LIMIT", 3)
      scope = scope_for(db, owner, tenant)
      r = build_call_detail(db, scope, req(page=2), context(for_export=True))
      assert (len(r.tables[0].rows), r.tables[0].total_rows, r.truncated) == (3, 5, True)
      assert build_call_detail(db, scope, req(), context()).truncated is True  # on screen too (R7)


  def test_call_detail_loads_summaries_in_chunks(db, owner, tenant, five, monkeypatch):
      monkeypatch.setattr(call_detail, "SUMMARY_CHUNK", 2)
      rows = build_call_detail(db, scope_for(db, owner, tenant), req(), context(for_export=True)).tables[0].rows
      assert sorted(row["ai_summary"] for row in rows) == [f"Summary {i}" for i in range(5)]


  def test_call_detail_masks_numbers_and_labels_values(db, owner, tenant, five):
      rows = build_call_detail(db, scope_for(db, owner, tenant), req(mask_numbers=True), context()).tables[0].rows
      assert {row["caller_id"] for row in rows} == {"•••111"}
      assert (rows[0]["disposition"], rows[0]["department"], rows[-1]["department"]) == (
          "Answered by Keeva", "Billing", "No department")


  def test_call_detail_total_matches_the_call_log(db, owner, tenant, five):
      report_call(db, tenant, is_test=True)
      scope = scope_for(db, owner, tenant)
      _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)), 1, 1)
      assert build_call_detail(db, scope, req(include_test=True), context()).tables[0].total_rows == listed == 6


  def test_call_detail_never_names_another_department_to_a_limited_member(db, staff_limited, tenant):
      report_call(db, tenant, department="billing", transfer_attempts=[SUPPORT_DECLINED])
      t = build_call_detail(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",))).tables[0]
      assert [row["department"] for row in t.rows] == ["Other departments"]


  def test_registry_lists_the_four_reports_in_order_and_each_builds(db, owner, tenant):
      assert list(REPORTS) == ["department_summary", "messages_and_missed", "put_through", "call_detail"]
      for key, d in REPORTS.items():
          assert d.key == key and d.title and d.description
          assert d.build(db, scope_for(db, owner, tenant), req(), context()).key == key
  ```

- [ ] **Step 2: Run the tests and confirm they fail.**
  `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_builders.py"`
  Expected: FAIL at collection with `ImportError: cannot import name 'call_detail' from 'backend.services.reports'`.

- [ ] **Step 3: Implement.**
  - **All three builders:**
    - Start from `f = scoped_filters(req.filters, scope)`.
    - Fill the header as Task 5 does: period label, `filter_chips(f, period, ctx)` and the context fields.
    - Department cells use `department_cell`.
  - **`messages.py`:**
    - Narrow `outcomes` to `(f.outcomes or all) ∩ {voicemail, abandoned}` with `model_copy`. An empty result gives zero rows without a query.
    - Cards and `total_rows` come from one `report_query` over `[func.count(), sum(voicemail), sum(voicemail and returned_at IS NULL), sum(abandoned)]`.
    - Read the page through `page_window`, ordered by `started_at desc, id desc`, using plain columns only.
    - `returned` is `returned_at is not None` for a message and None for a hang-up.
  - **`put_through.py`:**
    - One `report_query` over `disposition`, `transfer_warm`, `put_through_to`, `department`, `transfer_attempts`.
    - A transferred call counts once under `put_through_to` (or "No one by name") and once under `department_cell(call.department)`, as warm or cold.
      - This uses the same department as the summary, so "Put through" by department matches across both reports.
    - An attempt with outcome `no_answer` or `declined` counts when it has no `dialled` key and its style isn't `takeover`. It counts under its `person` when it has one, and under `department_cell(attempt["department"])`.
    - When `f.people` is set, person rows are only those people.
    - Rows are ordered by put through descending, then by name. "No department" or "Other departments" comes last in `by_department`.
  - **`call_detail.py`:**
    - A `req.sort` that isn't in `SORTABLE` raises `HTTPException(422, "You can't sort by that column.")`.
    - Order by the sort column (`started_at` by default), then `id desc`.
    - `total_rows` comes from `report_query([func.count()])`. The page of plain columns comes from `page_window`.
    - With `CALLS_VIEW`, read `select(CallLog.id, CallLog.ai_summary, CallLog.action_items).where(CallLog.id.in_(chunk))` for each chunk of `SUMMARY_CHUNK` page ids. That is the only decryption. Action items are joined with "; ".
    - `mask_number` applies to `caller_id` and `callback_number`. `spam` is `spam_reason is not None`.
    - `exporters.py` holds the two constants, each with a one-line comment.
  - **`registry.py`:**
    - `REPORTS` with the titles "Department summary", "Messages and missed calls", "Put through" and "Call detail".
    - Their descriptions:
      - "Calls and outcomes by department, with peak hours."
      - "Messages taken and calls that hung up, and whether each was returned."
      - "Calls put through, by person and by department, and the tries nobody answered."
      - "Every call, one row each."

- [ ] **Step 4: Run the tests and confirm they pass.** Run the same command, then the whole engine suite: `docker exec keevah-py sh -c "cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_filters.py tests/test_report_department_summary.py tests/test_report_builders.py tests/test_call_logs_router.py"`. Expected: all pass.

- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/messages.py backend/services/reports/put_through.py backend/services/reports/call_detail.py backend/services/reports/exporters.py backend/services/reports/registry.py tests/test_report_builders.py
  git commit -m "feat(reports): messages, put-through and call detail reports, and the report registry

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```


### Task 7: Report permissions, catalogue and the run endpoint

**Files:**
- Modify: `backend/permissions.py`: `Cap` (after `USAGE_VIEW`, line 37), `CAP_INFO` (before `Cap.USAGE_VIEW`, line 99), `_MANAGER_CAPS` (lines 152-153), `effective_caps` (line 231)
- Create: `backend/routers/reports.py`
- Modify: `backend/main.py`: add `reports` to the `from backend.routers import (...)` list (lines 15-43, between `public_api` and `roles`), and add `app.include_router(reports.router)` after `caller_data_router` (line 141)
- Modify: `tests/conftest.py:671-679` (world `ids`), `tests/test_permission_matrix.py:60` and `:265`, `tests/test_permissions.py:23-27` and `:48-50`
- Modify: `frontend/src/lib/capabilities.ts:7-34`, `frontend/src/lib/role-caps.json`, `frontend/src/lib/capabilities.test.ts:24`, `frontend/src/features/members/AccessFields.tsx:77`
- Test: `tests/test_reports_router.py` (new)
- Docs and CHANGELOG: Task 12 (R18)

**Interfaces:**
- Consumes:
  - From `backend/schemas/reports.py` (Task 4): `ReportFilters`, `ReportRequest`, `ReportResult`, `ReportInfo`, `DepartmentOption`, `ReportCatalog` (R2)
  - From `backend/services/reports/filters.py` (Task 4): `NO_DEPARTMENT` (R3) and `department_label(key: str) -> str` (R12: `"No department"` for `"none"`, an `ext <n>` key as given, otherwise like the frontend's `humanize`)
  - From `backend/services/reports/registry.py`: `ReportContext`, `ReportDef` (Task 4) and `REPORTS` (Task 6)
  - `org_scope` (`backend/dependencies.py:115`), `OrgScope` (`backend/services/scope.py:23`), `local_time.zone` and `local_time.today` (`backend/services/local_time.py:14,22`)
- Produces:
  - `Cap.REPORTS_VIEW = "reports.view"`, `Cap.REPORTS_EXPORT = "reports.export"`
  - `router = APIRouter(prefix="/api/reports", tags=["reports"])`, `VIEW = org_scope(Cap.REPORTS_VIEW, allow_platform=True)`
  - `GET /api/reports` → `ReportCatalog`; `POST /api/reports/{key}` (body `ReportRequest`) → `ReportResult`
  - Helpers that Task 8 reuses: `_report(key) -> ReportDef`, `_scoped(filters, scope) -> ReportFilters`, `_context(db, scope, *, for_export: bool) -> ReportContext`

- [ ] **Step 1: Write the failing permission tests**

In `tests/test_permissions.py`, add `Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT` to `MANAGER` (comment `# ready-made reports (#49)`), and add `"reports."` to the prefixes in `test_receptionist_has_no_settings_people_knowledge_editing_or_usage`. Then add:
```python
def test_the_export_switch_takes_report_downloads_too():
    off = effective_caps(builtin("manager"), Access(True, False, None))
    assert Cap.REPORTS_VIEW in off and Cap.REPORTS_EXPORT not in off and Cap.CALLS_EXPORT not in off
    assert Cap.REPORTS_EXPORT in effective_caps(builtin("manager"), Access(True, True, frozenset({"support"})))
```

- [ ] **Step 2: Run it and check it fails**

`docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_permissions.py"`
Expected: FAIL with `AttributeError: REPORTS_VIEW`.

- [ ] **Step 3: Add the capabilities**

- `Cap`: the two members after `USAGE_VIEW`.
- `CAP_INFO`, before `Cap.USAGE_VIEW` so they lead the "Reports" group:
  - `Cap.REPORTS_VIEW: CapInfo("Reports", "View reports", "Open the ready-made reports on calls, messages and departments.")`
  - `Cap.REPORTS_EXPORT: CapInfo("Reports", "Download reports", "Download reports as PDF, Excel or CSV.")`
- `_MANAGER_CAPS`: add both. Owner and Admin get both through `frozenset(Cap)`, and `roles.ensure_builtins` updates the built-in role rows, so no migration is needed.
- `effective_caps`: the `not access.can_export` branch removes `{Cap.CALLS_EXPORT, Cap.REPORTS_EXPORT}`.

- [ ] **Step 4: Run the permission tests, the role tests and the role-caps mirror**

`docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && mkdir -p /app/frontend/src/lib && cp /src/frontend/src/lib/role-caps.json /app/frontend/src/lib/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_permissions.py tests/test_roles.py tests/test_frontend_role_caps.py"`
Expected: `test_permissions.py` and `test_roles.py` PASS. `test_frontend_role_caps_match_the_backend` FAILS (the JSON has no `reports.*` yet). The rsync leaves out `frontend`, so the command copies that one file in.

- [ ] **Step 5: Update the frontend mirrors**

- `capabilities.ts`: add `| "reports.view" | "reports.export"` to `Capability`.
- `role-caps.json`: add `"reports.export", "reports.view"` in sorted position: after `"members.view"` for owner and admin, and after `"knowledge.view"` for manager.
- `capabilities.test.ts:24`: change `toHaveLength(27)` to `toHaveLength(29)`. In "reads the active organisation's capabilities", add:
  ```ts
  expect(can(makeMe("manager"), "reports.export")).toBe(true);
  expect(can(makeMe("receptionist"), "reports.view")).toBe(false);
  ```
- `AccessFields.tsx:77`: the hint becomes `"Download calls as a spreadsheet (CSV), and reports."` Keep the label "Can export call logs", which `MembersPage.test.tsx:90-125` asserts.

Run the Step 4 command again. Expected: PASS.
`cd frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/lib/capabilities.test.ts src/features/members src/features/roles`
Expected: PASS.

- [ ] **Step 6: Write the failing API tests**

Create `tests/test_reports_router.py`. It uses these existing fixtures: `db` (`tests/conftest.py:136`), `tenant` (`:154`, "Test Corp", departments billing 1001 and support 1002, UTC), `app` (`:227`), `super_admin_client` (`:330`), `owner_client` (`:390`, the owner's name is "Owner"), `staff_client` (`:404`), `harbourline` (`:545`, Asia/Dubai) and `bluebay` (`:553`, Europe/London).
```python
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from backend.models import Disposition, MemberRole
from backend.services import local_time
from tests.conftest import authenticate, make_call_log, make_member, make_tenant

CSRF = {"X-CSRF-Token": "test-csrf-token"}  # what authenticate() sets
DAY = {"range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20"}  # make_call_log's default day


def put_through(department):
    return [{"department": department, "style": "cold", "outcome": "put_through", "notes_due": False}]


@pytest.fixture
def calls(db, tenant):
    """A billing call and a support call, both put through, on 20 Oct 2026."""
    return [make_call_log(db, tenant, disposition=Disposition.transferred, department=d,
                          transfer_attempts=put_through(d), caller_id=number)
            for d, number in (("billing", "+15550001111"), ("support", "+15550002222"))]


@pytest.fixture
def lead(db, tenant):
    """A Manager who sees only support."""
    return make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])


@pytest.fixture
def quiet(db, tenant):
    """A Manager whose "can export" switch is off."""
    return make_member(db, tenant, "quiet@test.com", MemberRole.manager, can_export=False)


@pytest.fixture
def directory(db, tenant):
    tenant.department_extensions = {"billing": "1001", "support": "1002", "front_desk": "1003"}
    tenant.staff_directory = [{"name": "Sara Ali", "extension": "201", "department": "billing"},
                              {"name": "Omar Haddad", "extension": "202", "department": "support"},
                              {"name": "Lina Park", "extension": "203", "department": None}]
    db.commit()


def run(client, key="call_detail", filters=DAY, query=""):
    return client.post(f"/api/reports/{key}{query}", json={"filters": filters}, headers=CSRF)


def test_the_catalogue_lists_the_reports_departments_and_people(owner_client, directory):
    body = owner_client.get("/api/reports").json()
    assert [(r["key"], r["title"]) for r in body["reports"]] == [
        ("department_summary", "Department summary"), ("messages_and_missed", "Messages and missed calls"),
        ("put_through", "Put through"), ("call_detail", "Call detail")]
    assert body["departments"] == [{"key": "billing", "label": "Billing"}, {"key": "front_desk", "label": "Front desk"},
                                   {"key": "support", "label": "Support"}, {"key": "none", "label": "No department"}]
    assert body["people"] == ["Lina Park", "Omar Haddad", "Sara Ali"]
    assert body["can_export"] is True


def test_a_department_limited_manager_is_offered_only_their_departments(app, lead, directory):
    body = authenticate(TestClient(app), lead).get("/api/reports").json()
    assert body["departments"] == [{"key": "support", "label": "Support"}]  # no "none", no other department's name
    assert body["people"] == ["Omar Haddad"]


def test_without_the_export_switch_a_manager_can_view_but_not_download(app, quiet):
    assert authenticate(TestClient(app), quiet).get("/api/reports").json()["can_export"] is False


def test_a_report_names_its_organisation_author_and_time_zone(owner_client, db, tenant, calls):
    tenant.time_zone = "Asia/Dubai"
    db.commit()
    body = run(owner_client, "department_summary").json()
    assert (body["key"], body["title"]) == ("department_summary", "Department summary")
    assert (body["organisation"], body["generated_by"], body["time_zone"]) == ("Test Corp", "Owner", "Asia/Dubai")


def test_reports_label_departments_as_the_dashboard_does(owner_client, db, tenant, directory):
    make_call_log(db, tenant, department="front_desk")
    rows = run(owner_client, "department_summary").json()["tables"][0]["rows"]
    assert [row["department"] for row in rows] == ["Front desk"]


def test_a_limited_manager_never_sees_another_departments_calls(app, owner_client, lead, calls):
    lead_client = authenticate(TestClient(app), lead)
    assert [run(c).json()["tables"][0]["total_rows"] for c in (owner_client, lead_client)] == [2, 1]


def test_the_filters_cannot_name_another_organisation(owner_client, db, calls):
    other = make_tenant(db, "Other", "other")
    make_call_log(db, other)
    body = run(owner_client, filters={**DAY, "tenant_id": other.id}).json()
    assert body["organisation"] == "Test Corp" and body["tables"][0]["total_rows"] == 2


def test_an_operator_naming_no_organisation_sees_them_all(super_admin_client, db, calls):
    make_call_log(db, make_tenant(db, "Other", "other"))
    body = run(super_admin_client).json()
    assert (body["organisation"], body["time_zone"], body["tables"][0]["total_rows"]) == ("All organisations", "UTC", 3)


def test_an_operator_on_one_organisation_reads_its_day_in_its_zone(super_admin_client, db, harbourline, monkeypatch):
    monkeypatch.setattr(local_time, "_now", lambda: datetime(2026, 11, 24, 8, 0, tzinfo=UTC))
    make_call_log(db, harbourline, started_at=datetime(2026, 11, 23, 20, 30))  # 00:30 on 24 Nov in Dubai
    make_call_log(db, harbourline, started_at=datetime(2026, 11, 23, 19, 30))  # 23:30 on 23 Nov in Dubai
    body = run(super_admin_client, filters={"range": "today"}, query=f"?tenant_id={harbourline.id}").json()
    assert (body["organisation"], body["time_zone"], body["period_label"]) == \
        ("Harbourline Logistics", "Asia/Dubai", "24 Nov 2026")
    assert body["tables"][0]["total_rows"] == 1


def test_across_organisations_an_operator_reads_the_shared_zone_or_utc(super_admin_client, db, harbourline, bluebay):
    assert run(super_admin_client, "department_summary").json()["time_zone"] == "UTC"  # Dubai and London
    bluebay.time_zone = "Asia/Dubai"
    db.commit()
    assert run(super_admin_client, "department_summary").json()["time_zone"] == "Asia/Dubai"


def test_an_unknown_report_is_not_found(owner_client):
    resp = run(owner_client, "nope", filters={})
    assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")


def test_staff_cannot_open_reports(staff_client):
    assert staff_client.get("/api/reports").status_code == 403
```

Matrix:
- In `tests/conftest.py` world `ids` (line 679, after the webhook ids), add `"report_key": "department_summary",  # reports (#49)`.
- In `tests/test_permission_matrix.py`, add `REPORT = {"key": "report_key"}` after `NOTE` (line 60). After line 265, add:
  ```python
      # --- reports (#49): reports.view (Owners, Admins, Managers, operators). Past the guard: 422, no body.
      Row("GET", "/api/reports", outsider(MANAGERS, HIDDEN)),
      Row("POST", "/api/reports/{key}", outsider(MANAGERS, HIDDEN), params=REPORT),
  ```

- [ ] **Step 7: Run them and check they fail**

`docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_reports_router.py tests/test_permission_matrix.py"`
Expected: FAIL. The new tests get 404 because no route is registered. `test_every_api_route_is_in_the_matrix` fails because two rows name routes that aren't served.

- [ ] **Step 8: Implement the router**

In `backend/routers/reports.py`:
- `_tenants_in_view(db, scope) -> list[Tenant]`: `[scope.tenant]`, or every tenant by name when it is None (as `routers/dashboard.py:75-78` does).
- `_zone_name(tenants) -> str` (R6): the zone they all share (`t.time_zone or "UTC"`), else `"UTC"`. Never `scope.zone`, which is UTC for operators.
- `_department_labels(tenants) -> dict[str, str]`: `department_label(k)` for every key in every tenant's `department_extensions`, plus `NO_DEPARTMENT`.
- `_department_options(tenants, scope) -> list[DepartmentOption]`: the union of department keys, intersected with `scope.departments` when that isn't None, sorted by label. `"none"` comes last, and only when `scope.departments is None` (R17).
- `_people(tenants, scope) -> list[str]`: the unique `name`s from the tenants' `staff_directory`, sorted with `str.casefold`. A limited member gets only the people whose `department` is in `scope.departments`.
- `_report(key) -> ReportDef`: `REPORTS[key]`, or `HTTPException(404, REPORT_NOT_FOUND)` with `REPORT_NOT_FOUND = "Report not found"`.
- `_scoped(filters, scope) -> ReportFilters`: `filters.model_copy(update={"tenant_id": scope.tenant_id})`. The organisation comes from `?tenant_id=` through `org_scope`, never from the body. The frontend sends both.
- `_context(db, scope, *, for_export) -> ReportContext`:
  - `organisation`: `scope.tenant.name`, or `"All organisations"`
  - `generated_by`: `scope.user.full_name or scope.user.email`
  - `time_zone`: `_zone_name(tenants)`
  - `today`: `local_time.today(local_time.zone(that name))`
  - `department_labels`: `_department_labels(tenants)`
  - `departments`: `tuple(o.key for o in _department_options(tenants, scope) if o.key != NO_DEPARTMENT)`. An operator on all organisations gets the union of every organisation's departments.
  - `organisation_count`: `None if not scope.is_operator else len(tenants)`. `OrgScope` has no count of its own (`backend/services/scope.py`: `tenant` is None for an operator's all-organisations view), so this is the number of tenants `_tenants_in_view` returned.
  - `for_export`: `for_export`
  - Every `ReportContext` field is passed; none is left to its default.
- `GET ""` (`catalog`): returns `ReportCatalog` with reports as `ReportInfo(key, title, description)` in `REPORTS` order and `can_export=scope.can(Cap.REPORTS_EXPORT)`.
- `POST "/{key}"` (`run_report(key, body: ReportRequest, db, scope=Depends(VIEW))`): calls `_report(key).build(db, scope, body.model_copy(update={"filters": _scoped(body.filters, scope)}), _context(db, scope, for_export=False))`.

In `backend/main.py`, import `reports` and include its router.

- [ ] **Step 9: Run them and check they pass**

Run the Step 7 command. Expected: PASS, matrix included.
`cd frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx tsc -b --noEmit && npm run lint`
Expected: clean.

- [ ] **Step 10: Commit**

```bash
git add backend/permissions.py backend/routers/reports.py backend/main.py \
  tests/conftest.py tests/test_permission_matrix.py tests/test_permissions.py tests/test_reports_router.py \
  frontend/src/lib/capabilities.ts frontend/src/lib/role-caps.json frontend/src/lib/capabilities.test.ts \
  frontend/src/features/members/AccessFields.tsx
git commit -m "feat(reports): view and download permissions, report catalogue and run endpoint

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

### Task 8: Report downloads: PDF, Excel and CSV, audited

**Files:**
- Modify: `backend/services/reports/exporters.py` (Task 6 created it with `EXPORT_ROW_LIMIT` and `PDF_ROW_LIMIT`; R4)
- Create: `backend/assets/fonts/`: `NotoSans-Regular.ttf`, `NotoSans-Bold.ttf`, `NotoSansArabic-Regular.ttf`, `NotoSansArabic-Bold.ttf`, `OFL.txt`, and `SOURCES.txt` (the download URL and SHA-256 of each file)
- Modify: `requirements.txt` (append after line 28)
- Modify: `backend/routers/reports.py` (the export route), `backend/routers/audit.py:19` (`Category`)
- Modify: `frontend/src/features/audit/describe.ts:40,265`, `describe.test.ts`, `api.ts:5`, `AuditLogPage.tsx:23-30`
- Modify: `packaging/keevah.spec:20-33`, `packaging/launcher.py:792-813` (`self_check`), `packaging/third_party_notices.py` (`document`)
- Test: `tests/test_report_exporters.py` (new), `tests/test_reports_router.py`, `tests/test_permission_matrix.py`, `tests/test_release_tools.py`, `frontend/src/features/audit/describe.test.ts`
- Docs and CHANGELOG: Task 12 (R18)

**Interfaces:**
- Consumes:
  - `ReportResult`, `Card`, `StackedBars`, `Series`, `BarRow`, `Heatmap`, `Table`, `Column`, `ExportRequest`, `ReportRequest`, `ReportFilters` (Task 4)
  - `duration_text` and `mask_number` (`backend/services/reports/filters.py`, Task 4; R9)
  - `EXPORT_ROW_LIMIT = 50_000` and `PDF_ROW_LIMIT = 5_000` (`exporters.py`, Task 6)
  - `csv_safe`, `csv_lines` (`backend/services/csv_export.py:11,20`), `local_time.zone`, `limiter` (`backend/middleware/rate_limit.py:20`), `audit_service.record_in` (`backend/services/audit_service.py:55`), `PROJECT_DIR` (`backend/config.py:12`)
  - From Task 7: `_report`, `_scoped`, `_context`
- Produces (in `exporters.py`):
  - `TRUNCATED = f"This download stops at {EXPORT_ROW_LIMIT:,} rows. Narrow the filters to get the rest."`
  - `cell_text(column: Column, value, zone: ZoneInfo) -> str`
  - `heat_step(calls: int, busiest: int) -> int`
  - `visual(text: str) -> str`, `font_runs(text: str) -> list[tuple[str, str]]`, `has_glyph(font: str, ch: str) -> bool`
  - `to_csv(result) -> Iterator[str]`, `to_xlsx(result) -> bytes`, `to_pdf(result) -> bytes`
- Produces (elsewhere):
  - `POST /api/reports/{key}/export` (body `ExportRequest`) → file, scope `org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT, allow_platform=True)`, rate limit `EXPORT_LIMIT = "10/minute"`
  - The audit action `"reports.exported"` with details `{report, format, rows, filters}`, in the audit category `"reports"`

- [ ] **Step 1: Add the dependencies and fonts**

Append to `requirements.txt`:
```
# report downloads (backend/services/reports/exporters.py): Excel workbooks, PDFs, and Arabic letter shaping in PDFs
openpyxl==3.1.5
reportlab==4.5.1
arabic-reshaper==3.0.0
```
reportlab 5.x is a new major version, so this plan stays on 4.5.1. reportlab also brings in pillow and charset-normalizer.

Install them in the test container, which isn't rebuilt from `requirements.txt`:
`docker exec keevah-py pip install -q openpyxl==3.1.5 reportlab==4.5.1 arabic-reshaper==3.0.0`

Download the four hinted TTFs from `https://github.com/notofonts/notofonts.github.io/tree/main/fonts` (`NotoSans/hinted/ttf/` and `NotoSansArabic/hinted/ttf/`), and `OFL.txt` from the same families. Record each URL and `sha256sum` in `SOURCES.txt`. If Step 5's coverage test shows that Noto Sans has no `↑`/`↓`, add `NotoSansMath-Regular.ttf` (OFL, same source) as a third font in `FONTS`.

- [ ] **Step 2: Write the failing exporter tests**

Create `tests/test_report_exporters.py`. All of its fixtures are defined here.
```python
import csv
import io
import time
import unicodedata
from datetime import datetime
from zoneinfo import ZoneInfo

import arabic_reshaper
import pytest
from openpyxl import load_workbook
from pypdf import PdfReader

from backend.schemas.reports import BarRow, Card, Column, Heatmap, ReportResult, Series, StackedBars, Table
from backend.services.reports import exporters
from backend.services.reports.exporters import (TRUNCATED, cell_text, font_runs, has_glyph, heat_step, to_csv,
                                                to_pdf, to_xlsx, visual)

DUBAI = ZoneInfo("Asia/Dubai")
COLUMNS = [Column(key="department", label="Department", kind="text"), Column(key="calls", label="Calls", kind="int"),
           Column(key="rate", label="Put-through rate", kind="percent"),
           Column(key="avg", label="Average length", kind="duration"),
           Column(key="started", label="Started", kind="datetime"), Column(key="returned", label="Returned", kind="bool")]
HEADER = ["Department", "Calls", "Put-through rate", "Average length", "Started", "Returned"]
ROWS = [{"department": "Billing", "calls": 5, "rate": 0.4, "avg": 95, "started": datetime(2026, 11, 23, 5, 30),
         "returned": True},
        {"department": '=HYPERLINK("http://x")', "calls": 3, "rate": 0.5, "avg": 3725, "started": None,
         "returned": False}]
# Exactly what Task 4's filter_chips writes for the default filters (R8 wording).
CHIPS = ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"]


def table(title="Departments", rows=None) -> Table:
    rows = ROWS if rows is None else rows
    return Table(key="departments", title=title, columns=COLUMNS, rows=rows,
                 total={"department": "Total", "calls": 8, "rate": 0.4375, "avg": 1234},
                 total_rows=len(rows), page=1, page_size=max(len(rows), 1))


def sample(rows=None, truncated=False, tables=None) -> ReportResult:
    return ReportResult(
        key="department_summary", title="Department summary", subtitle="Calls and outcomes by department",
        period_label="18–24 Nov 2026", organisation="Harbourline Logistics", generated_by="Dana",
        generated_at=datetime(2026, 11, 24, 6, 0), time_zone="Asia/Dubai", chips=CHIPS,
        cards=[Card(key="total", label="Total calls", value=42, display="42", note="↑ 20% on the 7 days before",
                    tone="neutral")],
        bars=StackedBars(title="Outcomes by department",
                         series=[Series(key="completed", label="Answered by Keeva"),
                                 Series(key="transferred", label="Put through")],
                         rows=[BarRow(label="Billing", values=[3, 2], total=5)]),
        heatmap=Heatmap(title="Peak hours", rows=["Mon", "Tue"], columns=["09:00", "10:00"], values=[[1, 4], [0, 2]]),
        tables=[table(rows=rows)] if tables is None else tables, truncated=truncated)


def csv_rows(result) -> list[list[str]]:
    return list(csv.reader(io.StringIO("".join(to_csv(result)).removeprefix("﻿"))))


def pdf_text(pdf: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)


def test_cell_text_is_the_one_display_rule():
    col = {c.key: c for c in COLUMNS}
    assert [cell_text(col["avg"], s, DUBAI) for s in (14, 222, 3725)] == ["0:14", "3:42", "1:02:05"]  # R9
    assert cell_text(col["started"], "2026-11-23T05:30:00", DUBAI) == "2026-11-23 09:30"  # stored UTC, read in Dubai
    assert cell_text(col["calls"], 12345, DUBAI) == "12345"  # no separators, so spreadsheets read a number
    assert cell_text(col["rate"], 0.4375, DUBAI) == "44%"
    assert [cell_text(col["returned"], v, DUBAI) for v in (True, False, None)] == ["Yes", "No", ""]


def test_csv_is_the_main_table_as_shown_and_formula_safe():
    assert "".join(to_csv(sample())).startswith("﻿")  # so Excel reads Arabic names
    rows = csv_rows(sample())
    assert rows[0] == HEADER
    assert rows[1] == ["Billing", "5", "40%", "1:35", "2026-11-23 09:30", "Yes"]
    assert rows[2] == ["'=HYPERLINK(\"http://x\")", "3", "50%", "1:02:05", "", "No"]
    assert rows[3][:4] == ["Total", "8", "44%", "20:34"] and len(rows) == 4


def test_csv_says_when_it_stopped_at_the_limit():
    assert csv_rows(sample(truncated=True))[-1] == [TRUNCATED]


def test_xlsx_keeps_numbers_as_numbers_and_text_as_text():
    ws = load_workbook(io.BytesIO(to_xlsx(sample())))["Departments"]
    assert [c.value for c in ws[1]] == HEADER and ws.freeze_panes == "A2"
    assert (ws["B2"].value, ws["B2"].data_type) == (5, "n")
    assert (ws["C2"].value, ws["C2"].number_format) == (0.4, "0%")
    assert ws["D2"].value == pytest.approx(95 / 86400) and ws["D2"].number_format == "m:ss"
    assert ws["D3"].value == pytest.approx(3725 / 86400) and ws["D3"].number_format == "[h]:mm:ss"
    assert ws["E2"].value == datetime(2026, 11, 23, 9, 30) and ws["E2"].is_date
    assert (ws["A3"].value, ws["A3"].data_type) == ('=HYPERLINK("http://x")', "s")  # never a formula
    assert ws["A4"].value == "Total" and ws["A4"].font.b


def test_xlsx_has_one_sheet_per_table_with_valid_unique_names():
    long = "Calls put through by person: warm/cold [all]"
    wb = load_workbook(io.BytesIO(to_xlsx(sample(tables=[table(), table(), table(long)]))))
    assert wb.sheetnames == ["Departments", "Departments (2)", "Calls put through by person- wa"]  # 31 max, no []:*?/\
    assert load_workbook(io.BytesIO(to_xlsx(sample(tables=[])))).sheetnames == ["Report"]


def test_xlsx_says_when_it_stopped_at_the_limit():
    ws = load_workbook(io.BytesIO(to_xlsx(sample(truncated=True))))["Departments"]
    assert ws.cell(row=ws.max_row, column=1).value == TRUNCATED


def test_pdf_has_the_header_chips_cards_charts_and_page_numbers():
    pdf = to_pdf(sample())
    text = pdf_text(pdf)
    assert pdf[:4] == b"%PDF"
    for expected in ("Department summary", "18–24 Nov 2026", "Harbourline Logistics",
                     "Generated by Dana on 24 Nov 2026, 10:00", "Asia/Dubai", "Date: last 7 days",
                     "Excludes test calls", "Total calls", "Outcomes by department", "Answered by Keeva",
                     "Peak hours", "Billing", "1:35", "1:02:05", "Page 1 of 1"):
        assert expected in text, expected


def test_visual_shapes_arabic_and_lays_it_right_to_left():
    assert visual("Billing 2") == "Billing 2"
    assert visual("Call from أحمد") == "Call from " + arabic_reshaper.reshape("أحمد")[::-1]
    assert visual("أحمد علي") == arabic_reshaper.reshape("أحمد علي")[::-1]


def test_every_character_goes_to_a_font_that_has_it():
    text = visual("↑ 20% · ↓ 3 calls – •••101 — café أحمد الحربي")
    runs = font_runs(text)
    assert "".join(run for _, run in runs) == text
    for font, run in runs:
        assert all(has_glyph(font, ch) for ch in run if not ch.isspace()), (font, run)


def test_pdf_prints_arrows_and_arabic_names():
    text = unicodedata.normalize("NFKC", pdf_text(to_pdf(sample(rows=[{"department": "أحمد", "calls": 1}]))))
    assert "↑ 20%" in text
    assert "أحمد" in text or "أحمد"[::-1] in text  # shaped forms fold back under NFKC; laid out right to left


def test_pdf_numbers_every_page_and_survives_markup_in_data():
    rows = [{"department": f"<b>Smith & Co {i}", "calls": i} for i in range(150)]
    reader = PdfReader(io.BytesIO(to_pdf(sample(rows=rows, truncated=True))))
    n = len(reader.pages)
    assert n > 1 and f"Page {n} of {n}" in reader.pages[-1].extract_text()
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert "<b>Smith & Co 149" in text and TRUNCATED in text


def test_a_pdf_table_stops_at_the_pdf_limit_and_points_to_excel_or_csv(monkeypatch):
    monkeypatch.setattr(exporters, "PDF_ROW_LIMIT", 3)
    text = pdf_text(to_pdf(sample(rows=[{"department": f"Row {i}", "calls": i} for i in range(5)])))
    assert "Row 2" in text and "Row 3" not in text
    assert "This PDF shows the first 3 rows. Download Excel or CSV for all of them." in text


def test_a_pdf_at_the_pdf_limit_renders_within_a_request():
    rows = [{**ROWS[0], "department": f"Caller {i} for Harbourline Logistics"} for i in range(5_000)]
    started = time.monotonic()
    to_pdf(sample(rows=rows))
    assert time.monotonic() - started < 30


def test_heat_step_matches_the_dashboard():
    assert [heat_step(c, 10) for c in (0, 1, 2, 8, 10)] == [0, 1, 1, 4, 5] and heat_step(3, 0) == 0
```

- [ ] **Step 3: Run them and check they fail**

`docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_exporters.py"`
Expected: FAIL at collection with `ImportError: cannot import name 'TRUNCATED' from 'backend.services.reports.exporters'`.

- [ ] **Step 4: Implement the exporters** in `backend/services/reports/exporters.py`

- `cell_text(column, value, zone)` is the one display rule for CSV and PDF:
  - `None` gives `""`. `int` gives `str(value)`. `percent` is a 0..1 ratio, shown as `f"{round(value * 100)}%"`. `duration` uses `duration_text(value)`. `bool` gives `"Yes"` or `"No"`. `text` gives `str(value)`.
  - `datetime` is a naive UTC `datetime` or an ISO string. It is converted to `zone` and written as `%Y-%m-%d %H:%M`.
- `to_csv(result)`: `"﻿"`, then `csv_lines(labels, rows)` over `result.tables[0]` (only a header when there are no tables). Every cell is `csv_safe(cell_text(...))`. The total row follows when there is one, then `[TRUNCATED]` when `result.truncated`. The zone is `local_time.zone(result.time_zone)`.
- `to_xlsx(result)`: an openpyxl `Workbook(write_only=True)` with one sheet per table, saved to a `BytesIO` (write-only keeps a 50,000-row file light).
  - Sheet title: `_sheet_title(title, taken)` replaces `[]:*?/\` with `-`, cuts to 31 characters, and on a clash cuts further and adds ` (2)`, ` (3)`, and so on.
  - Each sheet: a bold header, a freeze at `A2`, the rows, a bold total row, and column widths of `min(longest + 2, 50)`.
  - Cells:
    - `int`: as is
    - `percent`: the ratio, with `"0%"`
    - `duration`: `seconds / 86400`, formatted `"m:ss"` under an hour and `"[h]:mm:ss"` from an hour up (R9)
    - `datetime`: a naive local `datetime`, formatted `"yyyy-mm-dd hh:mm"`
    - `bool`: `"Yes"` or `"No"`
    - `text`: set the value, then `cell.data_type = "s"`, because openpyxl otherwise stores a leading `=` as a formula
  - When truncated, `TRUNCATED` goes in column A, two rows below the first sheet's last row.
  - With no tables there is one sheet, "Report", holding the title.
- `heat_step(calls, busiest)`: a port of `heatStep` (`frontend/src/features/dashboard/breakdowns.ts:56-60`): `min(5, max(1, ceil(5 * calls / busiest - 1e-9)))`, or 0 when either value is 0 or less.
- Fonts (R25):
  - `FONTS_DIR = PROJECT_DIR / "backend" / "assets" / "fonts"`.
  - `_register()` runs once. It registers `NotoSans`, `NotoSans-Bold`, `NotoSansArabic` and `NotoSansArabic-Bold` as reportlab `TTFont`s, and calls `registerFontFamily` for each family.
  - `has_glyph(font, ch)`: `ord(ch) in pdfmetrics.getFont(font).face.charToGlyph`.
- `visual(text)`:
  - `arabic_reshaper.reshape(text)`.
  - Split the result into runs of Arabic letters (U+0600–06FF, U+0750–077F, U+FB50–FDFF, U+FE70–FEFF, with the spaces between them) and other text. Reverse the characters of each Arabic run.
  - When the first strong character is Arabic, also reverse the order of the runs. This is enough for names and short notes. It is not full bidi.
- `font_runs(text)`: consecutive characters grouped by the first font in `("NotoSans", "NotoSansArabic")` that `has_glyph`. A character neither font has goes to `NotoSans`.
- `_para(text, style)`: `visual`, then `font_runs`, each run `xml.sax.saxutils.escape`d and wrapped in `<font name=…>`, and the result passed to `Paragraph`. Every user string goes through it.
- `to_pdf(result)`:
  - Page setup: a `SimpleDocTemplate`, `landscape(A4)`, 15 mm margins, NotoSans.
  - The story, in order:
    1. The title, the subtitle and the period.
    2. A meta line: `organisation · "Generated by {generated_by} on {t.day} {t:%b %Y, %H:%M}" · time_zone`, where `t` is `generated_at` in the zone. `%-d` doesn't work on Windows, where the package runs.
    3. The chips joined with `" · "`.
    4. The cards as a one-row table of label, display and note.
    5. The stacked bars as a `reportlab.graphics.shapes.Drawing`: one horizontal bar per `BarRow`, where segment i is `row.values[i]` (series `bars.series[i]`), with segment widths of `row.values[i] / max(total)`, the colours `SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]` (`frontend/src/index.css:60-67`), and a legend row. Labels are drawn with `font_runs`.
    6. The heatmap as a `Table` with cell backgrounds `HEAT[heat_step(v, busiest)]`, where `HEAT = ["#eceee9", "#c4d9f6", "#90b7ea", "#5792de", "#286ec3", "#174c8d"]` (`index.css:32,70-75`). Text is white from step 4 up.
    7. Each table as a `LongTable(repeatRows=1)` of at most `PDF_ROW_LIMIT` rows (read from the module at call time), then the bold total row. A cut table is followed by `f"This PDF shows the first {PDF_ROW_LIMIT:,} rows. Download Excel or CSV for all of them."`.
    8. `TRUNCATED`, when `result.truncated`.
  - Table cells:
    - Text cells go through `_para`.
    - Other cells, and text cells that are one NotoSans run of 40 characters or fewer, stay plain strings, which keeps 5,000 rows fast.
    - Widths split the frame, with text columns weighted 2 and the others 1.
  - The footer comes from a `_NumberedCanvas(canvas.Canvas)` canvasmaker. `showPage()` saves each page's state. `save()` draws `"{organisation} · {title}"` on the left of every page and `"Page N of M"` on the right.

- [ ] **Step 5: Run them and check they pass**

Run the Step 3 command. Expected: PASS. If `test_every_character_goes_to_a_font_that_has_it` fails on `↑`/`↓`, add Noto Sans Math as Step 1 says, add it to `font_runs`' order, and run again.

- [ ] **Step 6: Write the failing export endpoint tests**

At the top of `tests/test_reports_router.py`, add the imports `csv`, `io`, `re`, `from openpyxl import load_workbook`, `from sqlalchemy import select` and `from backend.models import AuditEvent`. Then add these tests, which use Task 7's `calls`, `quiet`, `CSRF` and `DAY`:
```python
def export(client, fmt, **filters):
    return client.post("/api/reports/call_detail/export", json={"filters": {**DAY, **filters}, "format": fmt},
                       headers=CSRF)


def test_a_csv_download_is_the_reports_rows(owner_client, calls):
    resp = export(owner_client, "csv")
    assert resp.status_code == 200 and resp.headers["content-type"].startswith("text/csv")
    assert re.fullmatch(r'attachment; filename="call-detail-\d{8}-\d{6}\.csv"', resp.headers["content-disposition"])
    assert len(list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))) == 3  # header and two calls


def test_excel_and_pdf_downloads_open(owner_client, calls):
    xlsx = export(owner_client, "xlsx")
    assert xlsx.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert load_workbook(io.BytesIO(xlsx.content)).active.max_row == 3  # header and two calls; Call detail has no total row
    pdf = export(owner_client, "pdf")
    assert pdf.headers["content-type"] == "application/pdf" and pdf.content[:4] == b"%PDF"


def test_every_download_is_audited_without_the_callers_number(owner_client, db, tenant, calls):
    export(owner_client, "csv", caller_number="+15550001111")
    (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()
    assert event.details == {"report": "call_detail", "format": "csv", "rows": 1, "filters": {
        "range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20", "tenant_id": tenant.id,
        "caller_number": "•••111"}}
    listed = owner_client.get("/api/audit-events", params={"category": "reports"}).json()["items"]
    assert [e["action"] for e in listed] == ["reports.exported"]


def test_a_masked_download_never_carries_a_full_number(owner_client, calls):
    text = export(owner_client, "csv", mask_numbers=True).content.decode("utf-8-sig")
    assert "5550001111" not in text and "•••111" in text


def test_without_the_export_switch_downloads_are_refused(app, quiet, calls):
    assert export(authenticate(TestClient(app), quiet), "csv").status_code == 403


def test_downloads_are_rate_limited(owner_client, calls):
    assert [export(owner_client, "csv").status_code for _ in range(11)] == [200] * 10 + [429]
```

In the matrix, after Task 7's rows, add:
```python
    Row("POST", "/api/reports/{key}/export", outsider(MANAGERS, HIDDEN), params=REPORT),  # reports.export; 422, no body
```

In `tests/test_release_tools.py`, after the python-notices tests (line 440), add:
```python
def test_notices_name_the_report_fonts_and_their_licence():
    text = notices.font_notices()
    assert "Noto Sans Arabic" in text and "SIL OPEN FONT LICENSE Version 1.1" in text
```

- [ ] **Step 7: Run them and check they fail**

`docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_reports_router.py tests/test_permission_matrix.py tests/test_release_tools.py tests/test_audit.py"`
Expected: FAIL. The export tests get 404 or 405 (no route), the matrix row isn't served, and `font_notices` doesn't exist.

- [ ] **Step 8: Implement the route, the audit category, the notices and the audit wording**

`backend/routers/reports.py`:
- `EXPORT_LIMIT = "10/minute"`, the same as caller data's `WRITE_LIMIT`, and `EXPORT = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT, allow_platform=True)`.
- `FORMATS = {"pdf": ("application/pdf", to_pdf), "xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", to_xlsx), "csv": ("text/csv; charset=utf-8", to_csv)}`
- `_audit_filters(filters) -> dict`: `filters.model_dump(mode="json", exclude_defaults=True)`, with `caller_number` replaced by `mask_number(...)`. The audit log never holds a caller's number.
- `@router.post("/{key}/export") @limiter.limit(EXPORT_LIMIT) def export_report(key: str, body: ExportRequest, request: Request, db=Depends(get_db), scope=Depends(EXPORT)) -> Response`:
  - Compute `filters = _scoped(body.filters, scope)` once. Build the result with `ReportRequest(filters=filters)` and `_context(db, scope, for_export=True)`; the audit below uses the same `filters`, so it records the scoped `tenant_id`. The builders return up to `EXPORT_ROW_LIMIT` rows and set `truncated`.
  - Audit with `audit_service.record_in(db, scope, "reports.exported", request=request, details={"report": key, "format": body.format, "rows": n, "filters": _audit_filters(filters)})`, then `db.commit()`.
    - `n` is the number of rows in the file's first table.
    - For a PDF, `n` is capped at `PDF_ROW_LIMIT`.
  - Return the file:
    - CSV: `StreamingResponse(to_csv(result), media_type=...)`
    - PDF and Excel: `Response(content, media_type=...)`
    - Both carry `Content-Disposition: attachment; filename="{key with _ as -}-{utcnow():%Y%m%d-%H%M%S}.{format}"`.

`backend/routers/audit.py:19`: `Category = Literal["auth", "user", "call_logs", "settings", "tenant", "reports"]`.

`packaging/third_party_notices.py`:
- Add `font_notices() -> str`: one `_entry("Noto Sans and Noto Sans Arabic (SIL Open Font License 1.1)", [("OFL.txt", _read(ROOT / "backend/assets/fonts/OFL.txt"))])`.
- In `document()`, add a `"FONTS (embedded in report PDFs)"` section before the npm part.

Frontend:
- `describe.ts`:
  - In `LABELS`, add `"reports.exported": "Downloaded a report"`.
  - Add `REPORT_TITLES: Record<string, string> = { department_summary: "Department summary", messages_and_missed: "Messages and missed calls", put_through: "Put through", call_detail: "Call detail" }`.
  - Add `FORMAT_NAMES: Record<string, string> = { pdf: "PDF", xlsx: "Excel", csv: "CSV" }`.
  - Beside the `call_logs.exported` branch (line 265), add a branch for this action. It returns `` `${title} as ${format}, ${rows.toLocaleString()} ${rows === 1 ? "row" : "rows"}` ``. The fallbacks are `humanize(report)` and `format.toUpperCase()`.
- `api.ts:5`: add `| "reports"` to `AuditCategory`.
- `AuditLogPage.tsx`: add `{ value: "reports", label: "Reports" }` after "Exports".
- `describe.test.ts`, in a new `describe("report downloads", ...)`:
  ```ts
  it("summarise the report, format and rows", () => {
    expect(eventLabel("reports.exported")).toBe("Downloaded a report");
    expect(eventSummary(event("reports.exported", { report: "department_summary", format: "xlsx", rows: 12, filters: {} })))
      .toBe("Department summary as Excel, 12 rows");
    expect(eventSummary(event("reports.exported", { report: "call_detail", format: "pdf", rows: 1, filters: {} })))
      .toBe("Call detail as PDF, 1 row");
  });
  ```

- [ ] **Step 9: Run them and check they pass**

Run the Step 7 command, then the whole reports suite: `docker exec keevah-py sh -c "cd /app && python -m pytest -q -p no:cacheprovider tests/test_report_exporters.py tests/test_reports_router.py tests/test_report_filters.py tests/test_report_department_summary.py tests/test_report_builders.py"`
Expected: PASS.
`cd frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/audit && npx tsc -b --noEmit && npm run lint`
Expected: PASS and clean.

- [ ] **Step 10: Packaging**

`packaging/keevah.spec`:
- `datas += [(str(ROOT / "backend" / "assets" / "fonts"), "backend/assets/fonts")] + collect_data_files("reportlab") + collect_data_files("arabic_reshaper")`.
- Add `+ collect_submodules("reportlab.pdfbase")` to `hiddenimports`, because `_fontdata` loads its encodings and widths by name.
- openpyxl is pure Python and needs nothing.

`packaging/launcher.py` `self_check`, after the existing asserts:
- Import `from backend.services.reports import exporters`.
- Build the smallest `ReportResult`: one `Card` with the note `"↑ 1 call"`, and one one-row text `Table` whose cell is `"أحمد"`.
- Assert `exporters.to_pdf(r)[:4] == b"%PDF"` and `exporters.to_xlsx(r)[:2] == b"PK"`.

This proves the bundle holds the fonts, reportlab, arabic_reshaper and openpyxl. The release smoke test runs it through `keevah _selfcheck`. The Python notices pick up openpyxl (MIT), et-xmlfile (MIT), reportlab (BSD), pillow (MIT-CMU), charset-normalizer (MIT) and arabic-reshaper (MIT) without changes.

- [ ] **Step 11: Commit**

```bash
git add requirements.txt backend/assets/fonts backend/services/reports/exporters.py backend/routers/reports.py \
  backend/routers/audit.py tests/test_report_exporters.py tests/test_reports_router.py tests/test_permission_matrix.py \
  tests/test_release_tools.py frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts \
  frontend/src/features/audit/api.ts frontend/src/features/audit/AuditLogPage.tsx \
  packaging/keevah.spec packaging/launcher.py packaging/third_party_notices.py
git commit -m "feat(reports): PDF, Excel and CSV downloads with embedded Noto fonts, audited and capped

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```


### Task 9: Reports list, routes, URL filters and the reports API client

**Files:**
- Create: `frontend/src/features/reports/types.ts` (mirrors `backend/schemas/reports.py`, plus the constants below)
- Create: `frontend/src/features/reports/api.ts`, `useReportFilters.ts`, `ReportsPage.tsx`
- Create: `frontend/src/features/reports/test-utils.ts` (fixtures and MSW handlers for Tasks 9–11; body shown in Step 1)
- Modify: `frontend/src/lib/api.ts`: `RequestOptions.responseType` (line 18) gains `"file"`; `request()` (line 114) returns `{ blob, fileName }` for it; `api` (lines 119–134) gains `postForFile`; new export `fileNameFrom`
- Modify: `frontend/src/router.tsx` after line 90 (end of the `audit.view` block): `{ element: <RequireCap cap="reports.view" />, children: [{ path: "reports", lazy: async () => ({ Component: (await import("@/features/reports/ReportsPage")).ReportsPage }) }] }`
- Modify: `frontend/src/components/layout/nav.ts`: import `ChartColumnIcon` (lines 1–9); add `{ to: "/reports", label: "Reports", icon: ChartColumnIcon, cap: "reports.view" }` after Appointments (line 53)
- Test (new): `frontend/src/features/reports/useReportFilters.test.tsx`, `api.test.ts`, `ReportsPage.test.tsx`
- Test: `frontend/src/lib/api.test.ts` (new `describe("file downloads")`), `frontend/src/components/layout/nav.test.ts:12-16`

**Weight (R20):** every report route is lazy-loaded with the router's existing `lazy: async () => ({ Component })` pattern, and no chart library is added (bars and heatmap are divs). `npm run build` runs `scripts/check-build.mjs`, which fails a lazy chunk over 80 KB gzip; Tasks 10 and 11 run it.

**Interfaces:**
- Consumes: `"reports.view" | "reports.export"` in `Capability` and `role-caps.json` (Task 7); `GET /api/reports` → `ReportCatalog`; `POST /api/reports/{key}` → `ReportResult`; `POST /api/reports/{key}/export` → file with `Content-Disposition: attachment; filename="department-summary-20261124-100500.pdf"` (Task 8); `isIsoDate`, `parsePage` (`features/call-logs/useCallLogFilters.ts:56,96`); `MAX_DAYS` (`features/dashboard/period.ts:11`); `useUser().active?.departments` (`string[] | null`).
- Produces (`types.ts`):
  - `type ReportKey = "department_summary" | "messages_and_missed" | "put_through" | "call_detail"`; `REPORT_KEYS` in that order; `REPORT_TITLES` = Task 6's titles; `isReportKey(v): v is ReportKey` (`Object.hasOwn`)
  - `type ReportRange = "today" | "yesterday" | "last_7_days" | "last_30_days" | "this_month" | "last_month" | "custom"`; `RANGE_LABELS` = `{ today: "Today", yesterday: "Yesterday", last_7_days: "Last 7 days", last_30_days: "Last 30 days", this_month: "This month", last_month: "Last month", custom: "Custom dates" }`
  - `type ReportOutcome = "completed" | "transferred" | "voicemail" | "abandoned" | "blocked"`; `OUTCOME_LABELS` = `{ completed: "Answered by Keeva", transferred: "Put through", voicemail: "Message taken", abandoned: "Abandoned", blocked: "Blocked" }`; `NO_DEPARTMENT = "none"`
  - `interface ReportFilters { range; date_from: string | null; date_to: string | null; hours: "all" | "business" | "after"; departments: string[]; people: string[]; outcomes: ReportOutcome[]; caller_number: string | null; caller_match: "exact" | "starts_with"; callers: "all" | "staff" | "outside"; include_test: boolean; returned: "all" | "returned" | "not_returned"; min_seconds: number | null; max_seconds: number | null; needs_attention: boolean; flagged: boolean; spam: boolean; tenant_id: number | null; mask_numbers: boolean }`
  - `Card { key; label; value: number | null; display: string; note: string | null; tone: "neutral" | "good" | "bad" }`, `Series { key; label }`, `BarRow { label; values: number[]; total: number }`, `StackedBars { title; series; rows }`, `Heatmap { title; rows: string[]; columns: string[]; values: number[][] }`, `ColumnKind = "text" | "int" | "percent" | "duration" | "datetime" | "bool"`, `Column { key; label; kind; sortable: boolean }` (R10), `Table { key; title; columns; rows: Record<string, unknown>[]; total: Record<string, unknown> | null; total_rows; page; page_size }`, `ReportResult { key; title; subtitle; organisation; generated_by; generated_at: string; time_zone; period_label; chips: string[]; cards; bars: StackedBars | null; heatmap: Heatmap | null; tables: Table[]; truncated: boolean }`, `ReportRequest { filters; page; page_size; sort: string | null; desc: boolean }`, `ExportFormat = "pdf" | "xlsx" | "csv"`, `ExportRequest { filters; format }`, `ReportInfo { key; title; description }`, `DepartmentOption { key; label }`, `ReportCatalog { reports; departments: DepartmentOption[]; people: string[]; can_export: boolean }`
- Produces (`lib/api.ts`): `fileNameFrom(disposition: string | null): string | null`; `api.postForFile(path, body?, opts?: { query?: Query; timeoutMs?: number }): Promise<{ blob: Blob; fileName: string | null }>`
- Produces (`features/reports/api.ts`): `REPORT_TIMEOUT_MS = 30_000`, `EXPORT_TIMEOUT_MS = 120_000`; `reportKeys`; `catalogQuery(tenantId: number | null)` (`staleTime: 5 * 60_000`); `runReport(key, req, signal?)`; `reportQuery(key, req)` (`placeholderData: keepPreviousData`); `downloadReport(key, req: ExportRequest): Promise<string>` (the saved name)
- Produces (`useReportFilters.ts`): `REPORT_PAGE_SIZE = 50`; `DEFAULT_FILTERS`; `interface ReportView { page; sort: string | null; desc: boolean }`; `parseReportFilters(params, opts: { canFilterTenant: boolean; departments: string[] | null }): ReportFilters`; `parseReportView(params): ReportView`; `reportSearchParams(filters, view?: Partial<ReportView>): URLSearchParams`; `useReportFilters(): { filters; view; request: ReportRequest; setFilters(partial, options?: { replace?: boolean }); setPage(page); setSort(key); clearAll(); canFilterTenant }`

- [ ] **Step 1: Write the failing tests**

`test-utils.ts` (the shared fixtures; values are real builder output, R13/R15: chips are what Task 4's `filter_chips` sends for the defaults with two departments, durations use R9):
```ts
import { http, HttpResponse } from "msw";
import { vi } from "vitest";
import { server } from "@/test/msw";
import { DEFAULT_FILTERS } from "./useReportFilters";
import { OUTCOME_LABELS, REPORT_KEYS, REPORT_TITLES, type Column, type ColumnKind, type ExportRequest, type ReportCatalog,
  type ReportOutcome, type ReportRequest, type ReportResult, type Table } from "./types";

const DESCRIPTIONS = {
  department_summary: "Calls and outcomes by department, with peak hours.",
  messages_and_missed: "Messages taken and calls that hung up, and whether each was returned.",
  put_through: "Calls put through, by person and by department, and the tries nobody answered.",
  call_detail: "Every call, one row each.",
};
export const col = (key: string, label: string, kind: ColumnKind, sortable = false): Column => ({ key, label, kind, sortable });

export function makeCatalog(overrides: Partial<ReportCatalog> = {}): ReportCatalog {
  return {
    reports: REPORT_KEYS.map((key) => ({ key, title: REPORT_TITLES[key], description: DESCRIPTIONS[key] })),
    departments: [{ key: "sales", label: "Sales" }, { key: "support", label: "Support" }, { key: "none", label: "No department" }],
    people: ["Ana Kaya", "Bo Lee"],
    can_export: true,
    ...overrides,
  };
}

const dept = (department: string, total: number, completed: number, transferred: number, put_through_rate: number,
  voicemail: number, not_returned: number, abandoned: number, average_seconds: number | null, average_wait: number | null,
  repeat_callers: number) =>
  ({ department, total, completed, transferred, put_through_rate, voicemail, not_returned, abandoned, blocked: 0,
     average_seconds, average_wait, repeat_callers });

export const DEPARTMENT_TABLE: Table = {
  key: "departments", title: "By department",
  columns: [col("department", "Department", "text"), col("total", "Calls", "int"), col("completed", "Answered by Keeva", "int"),
    col("transferred", "Put through", "int"), col("put_through_rate", "Put-through rate", "percent"), col("voicemail", "Messages", "int"),
    col("not_returned", "Not returned", "int"), col("abandoned", "Abandoned", "int"), col("blocked", "Blocked", "int"),
    col("average_seconds", "Average length", "duration"), col("average_wait", "Average wait", "duration"), col("repeat_callers", "Repeat callers", "int")],
  rows: [dept("Sales", 54, 20, 25, 0.463, 5, 2, 4, 192, 21, 4), dept("Support", 60, 30, 15, 0.25, 8, 3, 7, 65, 14, 5),
    dept("No department", 6, 4, 0, 0, 1, 0, 1, null, null, 0)],
  total: dept("Total", 120, 54, 40, 0.333, 14, 5, 12, 130, 18, 9),
  total_rows: 3, page: 1, page_size: 3,
};

const SERIES: ReportOutcome[] = ["completed", "transferred", "voicemail", "abandoned", "blocked"];
export function makeReportResult(overrides: Partial<ReportResult> = {}): ReportResult {
  return {
    key: "department_summary", title: "Department summary", subtitle: "Calls and outcomes by department",
    organisation: "Acme Corp", generated_by: "Mo Manager", generated_at: "2026-11-24T10:05:00", time_zone: "Asia/Dubai",
    period_label: "18–24 Nov 2026",
    chips: ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"],
    cards: [
      { key: "total", label: "Total calls", value: 120, display: "120", note: "↑ 20% on the 7 days before by this time", tone: "neutral" },
      { key: "answered", label: "Answered by Keeva", value: 54, display: "54", note: "45% of calls", tone: "neutral" },
      { key: "put_through", label: "Put through", value: 40, display: "40", note: "33% of calls · 75% warm", tone: "neutral" },
      { key: "messages", label: "Messages taken", value: 14, display: "14", note: "5 not returned", tone: "neutral" },
      { key: "abandoned", label: "Abandoned", value: 12, display: "12", note: "10% of calls · ↑ 4 calls on the 7 days before by this time", tone: "bad" },
      { key: "wait", label: "Average wait during transfer", value: 18, display: "0:18", note: "Longest 1:05", tone: "neutral" },
    ],
    bars: { title: "Outcomes by department", series: SERIES.map((key) => ({ key, label: OUTCOME_LABELS[key] })),
      rows: [{ label: "Sales", values: [20, 25, 5, 4, 0], total: 54 }, { label: "Support", values: [30, 15, 8, 7, 0], total: 60 },
        { label: "No department", values: [4, 0, 1, 1, 0], total: 6 }] },
    heatmap: { title: "Peak hours", rows: ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], columns: ["09:00", "10:00", "11:00"],
      values: [[4, 10, 2], [1, 0, 3], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0], [0, 0, 0]] },
    tables: [DEPARTMENT_TABLE],
    truncated: false,
    ...overrides,
  };
}

type Failure = { status: number; detail?: string };
const fail = (f: Failure) => HttpResponse.json({ detail: f.detail ?? "Something went wrong." }, { status: f.status });

/** GET /api/reports. Returns each request's query. */
export function mockCatalog(catalog: ReportCatalog | Failure = makeCatalog()) {
  const asked: URLSearchParams[] = [];
  server.use(http.get("/api/reports", ({ request }) => {
    asked.push(new URL(request.url).searchParams);
    return "status" in catalog ? fail(catalog) : HttpResponse.json(catalog);
  }));
  return asked;
}

/** POST /api/reports/:key. Returns each call's key, query and body. */
export function mockReport(result: ReportResult | Failure = makeReportResult()) {
  const calls: { key: string; query: URLSearchParams; body: ReportRequest }[] = [];
  server.use(http.post("/api/reports/:key", async ({ request, params }) => {
    calls.push({ key: String(params.key), query: new URL(request.url).searchParams, body: (await request.json()) as ReportRequest });
    return "status" in result ? fail(result) : HttpResponse.json(result);
  }));
  return calls;
}

/** POST /api/reports/:key/export: "a,b\n", named when fileName is given. */
export function mockExport({ fileName, status, detail }: { fileName?: string; status?: number; detail?: string } = {}) {
  const calls: { key: string; query: URLSearchParams; body: ExportRequest }[] = [];
  server.use(http.post("/api/reports/:key/export", async ({ request, params }) => {
    calls.push({ key: String(params.key), query: new URL(request.url).searchParams, body: (await request.json()) as ExportRequest });
    if (status) return fail({ status, detail });
    const headers: Record<string, string> = { "Content-Type": "application/octet-stream" };
    if (fileName) headers["Content-Disposition"] = `attachment; filename="${fileName}"`;
    return new HttpResponse("a,b\n", { headers });
  }));
  return calls;
}

/** jsdom can't save files: records each saved name instead. */
export function stubSaving(): string[] {
  const saved: string[] = [];
  URL.createObjectURL = vi.fn(() => "blob:report");
  URL.revokeObjectURL = vi.fn();
  vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) { saved.push(this.download); });
  return saved;
}

/** The app shell's own request (as KnowledgePage.test.tsx:744 does). */
export const mockShell = () => server.use(http.get("/api/live-calls", () => HttpResponse.json([])));

export const filtersWith = (partial: Partial<typeof DEFAULT_FILTERS>) => ({ ...DEFAULT_FILTERS, ...partial });
```

`useReportFilters.test.tsx`:
```tsx
import { screen } from "@testing-library/react";
import { makeMe, renderPage } from "@/test/render";
import { DEFAULT_FILTERS, parseReportFilters, parseReportView, reportSearchParams, useReportFilters } from "./useReportFilters";

const parse = (qs: string, canFilterTenant = false, departments: string[] | null = null) =>
  parseReportFilters(new URLSearchParams(qs), { canFilterTenant, departments });

it("defaults to the last 7 days with everything else off", () => {
  expect(parse("")).toEqual(DEFAULT_FILTERS);
  expect(DEFAULT_FILTERS).toMatchObject({ range: "last_7_days", hours: "all", departments: [], returned: "all", include_test: false, tenant_id: null, mask_numbers: false });
});
it("keeps a real custom range only", () => {
  expect(parse("range=custom&date_from=2026-11-01&date_to=2026-11-10")).toMatchObject({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  expect(parse("range=custom&date_from=2026-11-10&date_to=2026-11-01")).toMatchObject({ range: "last_7_days", date_from: null, date_to: null });
  expect(parse("range=custom&date_from=2025-01-01&date_to=2026-11-10").range).toBe("last_7_days"); // over 366 days
  expect(parse("range=today&date_from=2026-11-01")).toMatchObject({ range: "today", date_from: null });
  expect(parse("range=bogus").range).toBe("last_7_days");
});
it("reads lists from repeated params, deduped, without blanks or unknown outcomes", () => {
  expect(parse("departments=sales&departments=none&departments=sales&departments=").departments).toEqual(["sales", "none"]);
  expect(parse("outcomes=voicemail&outcomes=bogus").outcomes).toEqual(["voicemail"]);
  expect(parse("people=Ana%20Kaya&people=Bo%2C%20Lee").people).toEqual(["Ana Kaya", "Bo, Lee"]);
});
it("narrows a department-limited member's departments to theirs (R17)", () => {
  expect(parse("departments=billing&departments=none&departments=support", false, ["support"]).departments).toEqual(["support"]);
  expect(parse("departments=billing", false, ["support"]).departments).toEqual([]);
});
it("keeps whole, non-negative call lengths and drops a max under the min", () => {
  expect(parse("min_seconds=30&max_seconds=10")).toMatchObject({ min_seconds: 30, max_seconds: null });
  expect(parse("min_seconds=-5").min_seconds).toBeNull();
  expect(parse("min_seconds=1.5").min_seconds).toBeNull();
});
it("reads choices and switches; a switch is only 'true'", () => {
  expect(parse("hours=after&callers=staff&caller_number=%2B9715&caller_match=starts_with&returned=not_returned"))
    .toMatchObject({ hours: "after", callers: "staff", caller_number: "+9715", caller_match: "starts_with", returned: "not_returned" });
  expect(parse("needs_attention=true&flagged=true&spam=1&include_test=true&mask_numbers=true"))
    .toMatchObject({ needs_attention: true, flagged: true, spam: false, include_test: true, mask_numbers: true });
  expect(parse(`caller_number=${"1".repeat(80)}`).caller_number).toHaveLength(64);
});
it("lets only super admins choose an organisation", () => {
  expect(parse("tenant_id=8").tenant_id).toBeNull();
  expect(parse("tenant_id=8", true).tenant_id).toBe(8);
  expect(parse("tenant_id=abc", true).tenant_id).toBeNull();
});
it("reads page, sort and direction", () => {
  expect(parseReportView(new URLSearchParams("page=3&sort=started_at&desc=false"))).toEqual({ page: 3, sort: "started_at", desc: false });
  expect(parseReportView(new URLSearchParams("sort=DROP%20TABLE"))).toEqual({ page: 1, sort: null, desc: true });
});
it("writes only what differs from the defaults, in a stable order, and reads back the same", () => {
  expect(reportSearchParams(DEFAULT_FILTERS).toString()).toBe("");
  const f = { ...DEFAULT_FILTERS, range: "custom" as const, date_from: "2026-11-01", date_to: "2026-11-10", departments: ["sales", "none"] };
  expect(reportSearchParams(f, { page: 2 }).toString())
    .toBe("range=custom&date_from=2026-11-01&date_to=2026-11-10&departments=sales&departments=none&page=2");
  expect(parse(reportSearchParams(f).toString())).toEqual(f);
});

function Probe() {
  const { setSort, setFilters, setPage, clearAll } = useReportFilters();
  return (
    <>
      <button onClick={() => setSort("started_at")}>Sort</button>
      <button onClick={() => setFilters({ hours: "after" })}>Hours</button>
      <button onClick={() => setPage(3)}>Page 3</button>
      <button onClick={clearAll}>Clear</button>
    </>
  );
}
it("a filter change goes back to page 1 and keeps the sort; sorting again flips the direction", async () => {
  const { router, user } = renderPage(<Probe />, { path: "/r?page=3" });
  await user.click(screen.getByRole("button", { name: "Sort" }));
  expect(router.state.location.search).toBe("?sort=started_at");
  await user.click(screen.getByRole("button", { name: "Sort" }));
  expect(router.state.location.search).toBe("?sort=started_at&desc=false");
  await user.click(screen.getByRole("button", { name: "Page 3" }));
  await user.click(screen.getByRole("button", { name: "Hours" }));
  expect(router.state.location.search).toBe("?hours=after&sort=started_at&desc=false");
});
it("clearing keeps a super admin's organisation", async () => {
  const { router, user } = renderPage(<Probe />, { path: "/r?hours=after&tenant_id=8", me: makeMe("super_admin") });
  await user.click(screen.getByRole("button", { name: "Clear" }));
  expect(router.state.location.search).toBe("?tenant_id=8");
});
```

`lib/api.test.ts`, new block (the file's `beforeEach` sets `csrf_token=tok-1`):
```ts
describe("file downloads", () => {
  it("fileNameFrom prefers filename*, decodes it and strips any path", () => {
    expect(fileNameFrom('attachment; filename="department-summary-20261124-100500.pdf"')).toBe("department-summary-20261124-100500.pdf");
    expect(fileNameFrom("attachment; filename*=UTF-8''Acme%20report.csv; filename=\"x.csv\"")).toBe("Acme report.csv");
    expect(fileNameFrom('attachment; filename="../../x.pdf"')).toBe("x.pdf");
    expect(fileNameFrom(null)).toBeNull();
    expect(fileNameFrom("inline")).toBeNull();
  });
  it("postForFile sends the CSRF header and returns the bytes and the name, or the API's error", async () => {
    const seen: { csrf?: string | null; body?: unknown } = {};
    let refuse = false;
    server.use(http.post("/api/r", async ({ request }) => {
      seen.csrf = request.headers.get("X-CSRF-Token");
      seen.body = await request.json();
      if (refuse) return HttpResponse.json({ detail: "Too many downloads." }, { status: 429 });
      return new HttpResponse("a,b\n", { headers: { "Content-Disposition": 'attachment; filename="r.csv"' } });
    }));
    const { blob, fileName } = await api.postForFile("/api/r", { x: 1 });
    expect([fileName, await blob.text(), seen.csrf, seen.body]).toEqual(["r.csv", "a,b\n", "tok-1", { x: 1 }]);
    refuse = true;
    await expect(api.postForFile("/api/r", { x: 1 })).rejects.toMatchObject({ status: 429, message: "Too many downloads." });
  });
});
```

`features/reports/api.test.ts`:
```ts
import { DEFAULT_FILTERS } from "./useReportFilters";
import { downloadReport, runReport } from "./api";
import { mockExport, mockReport, stubSaving } from "./test-utils";

it("runReport posts the request and names a super admin's chosen organisation in the query", async () => {
  const calls = mockReport();
  await runReport("department_summary", { filters: { ...DEFAULT_FILTERS, tenant_id: 8 }, page: 1, page_size: 50, sort: null, desc: true });
  expect(calls[0]!.query.get("tenant_id")).toBe("8");
  expect(calls[0]!.body.filters.tenant_id).toBe(8);
});
it("downloadReport saves the file under the server's name, or the report's key", async () => {
  const saved = stubSaving();
  mockExport({ fileName: "department-summary-20261124-100500.pdf" });
  expect(await downloadReport("department_summary", { filters: DEFAULT_FILTERS, format: "pdf" })).toBe("department-summary-20261124-100500.pdf");
  mockExport();
  expect(await downloadReport("call_detail", { filters: DEFAULT_FILTERS, format: "csv" })).toBe("call-detail.csv");
  expect(saved).toEqual(["department-summary-20261124-100500.pdf", "call-detail.csv"]);
});
```

`ReportsPage.test.tsx`:
```tsx
import { screen } from "@testing-library/react";
import { routes as appRoutes } from "@/router";
import { makeMe, renderRoutes } from "@/test/render";
import { ReportsPage } from "./ReportsPage";
import { mockCatalog, mockShell } from "./test-utils";

const open = () => renderRoutes([{ path: "/reports", element: <ReportsPage /> }], { path: "/reports", me: makeMe("manager") });

it("lists the four reports, each a link with its description", async () => {
  const asked = mockCatalog();
  open();
  expect(await screen.findByRole("link", { name: /Department summary.*Calls and outcomes by department/ })).toHaveAttribute("href", "/reports/department_summary");
  expect(screen.getAllByRole("link").map((a) => a.getAttribute("href")))
    .toEqual(["/reports/department_summary", "/reports/messages_and_missed", "/reports/put_through", "/reports/call_detail"]);
  expect(screen.getByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
  expect(asked[0]!.get("tenant_id")).toBe("7");
});
it("says when the list couldn't load, and tries again", async () => {
  mockCatalog({ status: 500 });
  const { user } = open();
  expect(await screen.findByText("Couldn't load the reports")).toBeInTheDocument();
  mockCatalog();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("link", { name: /Call detail/ })).toBeInTheDocument();
});
it("is reached through the app's lazy route for a manager", async () => {
  mockCatalog(); mockShell();
  renderRoutes(appRoutes, { me: makeMe("manager"), path: "/reports" });
  expect(await screen.findByRole("heading", { level: 1, name: "Reports" })).toBeInTheDocument();
});
it("is closed to someone without reports.view, and asks for nothing", async () => {
  const asked = mockCatalog(); mockShell();
  renderRoutes(appRoutes, { me: makeMe("staff"), path: "/reports" });
  expect(await screen.findByText("You don't have permission to view this page")).toBeInTheDocument();
  expect(screen.queryByRole("link", { name: "Reports" })).not.toBeInTheDocument();
  expect(asked).toEqual([]);
});
```

`nav.test.ts:12-16` become:
```ts
expect(labels(makeMe("super_admin"))).toEqual(["Group dashboard", "Call logs", "Appointments", "Reports", "Settings", "Audit log", "System health"]);
expect(labels(makeMe("owner"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
expect(labels(makeMe("admin"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings", "Audit log"]);
expect(labels(makeMe("manager"))).toEqual(["Overview", "Call logs", "Appointments", "Reports", "Settings"]);
expect(labels(makeMe("staff"))).toEqual(["Overview", "Call logs", "Appointments"]);
```

- [ ] **Step 2: Run the tests and confirm they fail**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports src/lib/api.test.ts src/components/layout/nav.test.ts`

Expected: FAIL. `./useReportFilters`, `./api`, `./ReportsPage` and `./types` can't be resolved; `fileNameFrom` and `api.postForFile` are not exported; the nav labels lack "Reports".

- [ ] **Step 3: Implement**

- **`lib/api.ts`:** `fileNameFrom` takes `filename*=UTF-8''…` (decoded; on a decode error falls back), else `filename="…"` or a bare token, keeps what follows the last `/` or `\`, and returns null when empty. `request()` with `responseType: "file"` returns `{ blob: await resp.blob(), fileName: fileNameFrom(resp.headers.get("Content-Disposition")) }`. `postForFile` = `request(path, { method: "POST", body, query, timeoutMs, responseType: "file" })`.
- **`features/reports/api.ts`:** `tenantQuery(filters)` is `{ tenant_id }` only when `filters.tenant_id` is set (otherwise `withOrganisation` adds the active organisation; the server takes the organisation from the query, Task 7 `_scoped`). `runReport` POSTs with `REPORT_TIMEOUT_MS`. `downloadReport` calls `api.postForFile` with `EXPORT_TIMEOUT_MS`, names the file `fileName ?? \`${key.replaceAll("_", "-")}.${format}\``, and saves it with a private `saveBlob` (object URL, anchor `download`, `click()`, revoke), as `CallerDataPage.tsx:195-208` does. `reportKeys.run(key, req)` = `["reports", "run", key, req]`; `reportKeys.catalog(t)` = `["reports", "catalog", t]`.
- **`useReportFilters.ts`:** shaped like `useCallLogFilters.ts`; `canFilterTenant = user.is_super_admin`; `departments = user.active?.departments ?? null`.
  - `DEFAULT_FILTERS` mirrors Task 4's `ReportFilters` defaults: `{ range: "last_7_days", date_from: null, date_to: null, hours: "all", departments: [], people: [], outcomes: [], caller_number: null, caller_match: "exact", callers: "all", include_test: false, returned: "all", min_seconds: null, max_seconds: null, needs_attention: false, flagged: false, spam: false, tenant_id: null, mask_numbers: false }`.
  - Lists are read with `getAll` and written as repeated params. Limits: departments ≤ 50 of ≤ 64 chars; people ≤ 50 of ≤ 120; caller number ≤ 64; seconds whole, 0–86,400; sort matches `/^[a-z_]{1,40}$/`.
  - A limited member's departments are intersected with theirs (and never include `"none"`); the server narrows the same way (R17).
  - Write order: `range, date_from, date_to, hours, departments, people, outcomes, caller_number, caller_match, callers, include_test, returned, min_seconds, max_seconds, needs_attention, flagged, spam, tenant_id, mask_numbers, page, sort, desc`; only values differing from `DEFAULT_FILTERS`; `desc` only when false; `page` only above 1.
  - `setSort(key)`: same key flips `desc`, a new key sets `desc: true`; both go to page 1. `setFilters` goes to page 1 and keeps the sort. `clearAll` keeps `tenant_id` only. `request` = `{ filters, page, page_size: REPORT_PAGE_SIZE, sort, desc }`.
- **`ReportsPage.tsx`:** `PageHeader` "Reports", description "Ready-made reports of your calls. Open one to change its filters, print it or download it."; a hairline card (`divide-y rounded-md border bg-card`) of `<Link>`s, each with the title, the description in muted text and a chevron. Loading: four `Skeleton` rows. Error: `ErrorState` "Couldn't load the reports" with `onRetry={refetch}`.
- **Router and nav:** as listed under Files.

- [ ] **Step 4: Run the tests again and confirm they pass**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports src/lib/api.test.ts src/components/layout/nav.test.ts && npx tsc -b --noEmit && npm run lint && git diff --exit-code master -- package.json`

Expected: PASS; no type or lint errors; no change to `package.json` (no chart library added).

- [ ] **Step 5: Commit**
```bash
git add frontend/src/features/reports/types.ts frontend/src/features/reports/api.ts frontend/src/features/reports/api.test.ts \
  frontend/src/features/reports/useReportFilters.ts frontend/src/features/reports/useReportFilters.test.tsx \
  frontend/src/features/reports/ReportsPage.tsx frontend/src/features/reports/ReportsPage.test.tsx \
  frontend/src/features/reports/test-utils.ts frontend/src/lib/api.ts frontend/src/lib/api.test.ts \
  frontend/src/router.tsx frontend/src/components/layout/nav.ts frontend/src/components/layout/nav.test.ts
git commit -F - <<'EOF'
feat: reports list, routes, URL filters and API client (#49)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
EOF
```

---

### Task 10: Report page with editable chips, cards, charts, table and downloads

**Files:**
- Create in `frontend/src/features/reports/`: `format.ts`, `chips.ts`, `cells.ts`, `FilterChips.tsx`, `ReportHeader.tsx`, `ReportCards.tsx`, `StackedBarsChart.tsx`, `HeatmapGrid.tsx`, `ReportTable.tsx`, `DownloadMenu.tsx`, `ReportPage.tsx`
- Modify: `frontend/src/router.tsx`: add `{ path: "reports/:key", lazy: async () => ({ Component: (await import("@/features/reports/ReportPage")).ReportPage }) }` beside Task 9's `reports` route, inside the same `RequireCap`
- Modify: `frontend/src/features/dashboard/DateRangePicker.tsx:104`: `function Calendar` → `export function Calendar`
- Modify: `frontend/src/features/dashboard/breakdowns.ts`: add `export const HEAT_SHADES = ["bg-heat-0", "bg-heat-1", "bg-heat-2", "bg-heat-3", "bg-heat-4", "bg-heat-5"] as const` above `heatStep` (line 56)
- Modify: `frontend/src/features/dashboard/BusiestTimes.tsx:12`: drop its own `HEAT`, import `HEAT_SHADES`
- Test (new): `format.test.ts`, `chips.test.ts`, `cells.test.ts`, `FilterChips.test.tsx`, `ReportPage.test.tsx`
- Not touched here: `features/audit/describe.ts` (`reports.exported` wording is Task 8's, R5)

**Interfaces:**
- Consumes: Task 9's exports; `SortableHead` (`features/users/table-parts.tsx:79`); `Pagination`; `PageHeader`, `EmptyState`, `ErrorState`; `SectionHead`; `heatStep`, `departmentLabel` (`breakdowns.ts:56,113`); `useTenantNames` (`features/tenants/api.ts:90`); `can(me, "reports.export")`; `PeriodParams`, `isPreset` (`dashboard/period.ts:9,44`); `parseUtc`, `formatPercent` (`lib/format.ts`).
- Produces (`format.ts`): `formatDuration(seconds: number | null | undefined): string` — `m:ss`, `h:mm:ss` from one hour, `"—"` for null (R9; same cases as Task 4's `duration_text`). `lib/format.ts formatDuration` is unchanged (the dashboard keeps "3m 07s").
- Produces (`chips.ts`):
  - `type ChipKind = "date" | "hours" | "departments" | "people" | "outcomes" | "caller_number" | "callers" | "test_calls" | "returned" | "length" | "needs_attention" | "flagged" | "spam" | "mask" | "organisation"`; `CHIP_ORDER` in that order (R8's order, which Task 4's `filter_chips` uses)
  - `CHIP_NAMES: Record<ChipKind, string>` (menu and popover names) = `{ date: "Date", hours: "Hours", departments: "Departments", people: "Person", outcomes: "Outcomes", caller_number: "Caller number", callers: "Callers", test_calls: "Test calls", returned: "Messages", length: "Call length", needs_attention: "Needs attention", flagged: "Asked for instructions", spam: "Likely spam", mask: "Mask caller numbers", organisation: "Organisation" }`
  - `interface ChipContext { departments: DepartmentOption[]; tenantNames: Map<number, string>; operator: boolean }`
  - `chipText(kind: ChipKind, filters: ReportFilters, ctx: ChipContext): string`; `activeChips(filters, ctx): { kind: ChipKind; text: string }[]`; `availableChips(filters, ctx, people: string[]): ChipKind[]`; `clearChip(kind): Partial<ReportFilters>`; `periodFilters(p: PeriodParams): Partial<ReportFilters>` (R23); `maskNumber(n: string): string`
- Produces (`cells.ts`): `formatCell(column: Column, value: unknown, zone: string): string`; `isNumeric(kind: ColumnKind): boolean`
- Produces (components): `FilterChips({ filters, catalog, onChange })`; `ReportHeader({ reportKey, result, actions? })`; `ReportCards({ cards })`; `StackedBarsChart({ bars })`; `HeatmapGrid({ heatmap })`; `ReportTable({ table, zone, sort?, desc?, onSort?, onPageChange?, busy? })` (a head sorts only when `column.sortable && onSort`, R10); `DownloadMenu({ reportKey, filters })`; `ReportPage()`
- Produces (dashboard): `HEAT_SHADES`, exported `Calendar`

**Chip wording (R8), one row per case; `chips.test.ts` pins it and Task 4 pins the same strings.** Always shown: Date, Departments, Person, Test calls (and Organisation for operators); others only when set.

| Kind | Text |
|---|---|
| date | "Date: today" … "Date: last month" (`RANGE_LABELS` lower-cased); custom "Date: 24 Nov 2026", "Date: 18–24 Nov 2026", "Date: 28 Oct – 3 Nov 2026", "Date: 28 Dec 2026 – 3 Jan 2027" (month names Jan…Sep…Dec, never Intl's "Sept") |
| hours | "Business hours only" / "After hours only" |
| departments | "Departments: all (N)", N = `catalog.departments` other than `"none"` (an operator on all organisations gets the union of every organisation's departments); when N = 0, "Departments: all" with no count; chosen "Departments: Sales, No department" (catalog label, else `departmentLabel(key)`) |
| people | "Person: any" / "Person: Ann Lee" / "People: Ann Lee, Bob Ray" |
| outcomes | "Outcomes: Put through, Message taken" (in the order chosen) |
| caller_number | "Caller number: +971501234567" ("Caller number: •••567" when masked) / "Caller number starts with +9715" |
| callers | "Staff only" / "Outside callers only" |
| test_calls | "Excludes test calls" / "Includes test calls" |
| returned | "Messages: returned" / "Messages: not returned" |
| length | "Call length: 1:00–5:00" / "Call length: at least 1:00" / "Call length: at most 5:00" |
| flags | "Needs attention", "Asked for instructions", "Likely spam" |
| mask | "Caller numbers masked" |
| organisation | "Organisation: Globex" / "Organisation: all (N)", N = organisations in `useTenantNames()` |

- [ ] **Step 1: Write the failing tests**

`format.test.ts`:
```ts
it("reads durations as m:ss, and h:mm:ss from an hour", () => {
  expect([14, 222, 3725, 0, 59.6].map(formatDuration)).toEqual(["0:14", "3:42", "1:02:05", "0:00", "1:00"]);
  expect(formatDuration(null)).toBe("—");
});
```

`chips.test.ts`:
```ts
import { DEFAULT_FILTERS } from "./useReportFilters";
import { filtersWith, makeCatalog, makeReportResult } from "./test-utils";
import { activeChips, availableChips, chipText, clearChip, periodFilters } from "./chips";

const ctx = { departments: makeCatalog().departments, tenantNames: new Map([[7, "Acme Corp"], [8, "Globex"]]), operator: false };
const text = (kind: Parameters<typeof chipText>[0], f: Partial<typeof DEFAULT_FILTERS>) => chipText(kind, filtersWith(f), ctx);

it("shows the always-on chips for the defaults, exactly as the server sends them", () => {
  expect(activeChips(DEFAULT_FILTERS, ctx).map((c) => c.text)).toEqual(makeReportResult().chips);
  expect(activeChips(DEFAULT_FILTERS, { ...ctx, operator: true }).at(-1)).toEqual({ kind: "organisation", text: "Organisation: all (2)" });
});
it("words dates as the server does", () => {
  expect(text("date", { range: "today" })).toBe("Date: today");
  expect(text("date", { range: "this_month" })).toBe("Date: this month");
  const custom = (date_from: string, date_to: string) => text("date", { range: "custom", date_from, date_to });
  expect(custom("2026-11-24", "2026-11-24")).toBe("Date: 24 Nov 2026");
  expect(custom("2026-11-18", "2026-11-24")).toBe("Date: 18–24 Nov 2026");
  expect(custom("2026-10-28", "2026-11-03")).toBe("Date: 28 Oct – 3 Nov 2026");
  expect(custom("2026-12-28", "2027-01-03")).toBe("Date: 28 Dec 2026 – 3 Jan 2027");
  expect(custom("2026-09-01", "2026-09-30")).toBe("Date: 1–30 Sep 2026");
});
it("words every other filter as the server does", () => {
  expect(text("hours", { hours: "after" })).toBe("After hours only");
  expect(text("departments", { departments: ["sales", "none"] })).toBe("Departments: Sales, No department");
  expect(text("departments", { departments: ["front_desk"] })).toBe("Departments: Front desk");
  expect(chipText("departments", DEFAULT_FILTERS, { ...ctx, departments: [] })).toBe("Departments: all");
  expect(text("people", { people: ["Ann Lee"] })).toBe("Person: Ann Lee");
  expect(text("people", { people: ["Ann Lee", "Bob Ray"] })).toBe("People: Ann Lee, Bob Ray");
  expect(text("outcomes", { outcomes: ["transferred", "voicemail"] })).toBe("Outcomes: Put through, Message taken");
  expect(text("caller_number", { caller_number: "+971501234567" })).toBe("Caller number: +971501234567");
  expect(text("caller_number", { caller_number: "+971501234567", mask_numbers: true })).toBe("Caller number: •••567");
  expect(text("caller_number", { caller_number: "+9715", caller_match: "starts_with" })).toBe("Caller number starts with +9715");
  expect(text("callers", { callers: "staff" })).toBe("Staff only");
  expect(text("callers", { callers: "outside" })).toBe("Outside callers only");
  expect(text("test_calls", { include_test: true })).toBe("Includes test calls");
  expect(text("returned", { returned: "not_returned" })).toBe("Messages: not returned");
  expect(text("length", { min_seconds: 60, max_seconds: 300 })).toBe("Call length: 1:00–5:00");
  expect(text("length", { min_seconds: 60 })).toBe("Call length: at least 1:00");
  expect(text("length", { max_seconds: 300 })).toBe("Call length: at most 5:00");
  expect(text("organisation", { tenant_id: 8 })).toBe("Organisation: Globex");
  expect(activeChips(filtersWith({ needs_attention: true, flagged: true, spam: true, mask_numbers: true }), ctx).slice(4).map((c) => c.text))
    .toEqual(["Needs attention", "Asked for instructions", "Likely spam", "Caller numbers masked"]);
});
it("offers what isn't set yet: the organisation to operators only, people only when there are some", () => {
  expect(availableChips(DEFAULT_FILTERS, ctx, ["Ana Kaya"]))
    .toEqual(["hours", "outcomes", "caller_number", "callers", "returned", "length", "needs_attention", "flagged", "spam", "mask"]);
  expect(availableChips(filtersWith({ hours: "after" }), ctx, [])).not.toContain("hours");
  expect(clearChip("caller_number")).toEqual({ caller_number: null, caller_match: "exact" });
  expect(clearChip("length")).toEqual({ min_seconds: null, max_seconds: null });
  expect(clearChip("organisation")).toEqual({ tenant_id: null, departments: [], people: [] });
});
it("takes the calendar's dates or a dashboard preset (R23)", () => {
  expect(periodFilters({ from: "2026-11-01", to: "2026-11-10" })).toEqual({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  expect(periodFilters({ range: "7d" })).toEqual({ range: "last_7_days", date_from: null, date_to: null });
  expect(periodFilters({ range: "30d" })).toEqual({ range: "last_30_days", date_from: null, date_to: null });
});
```
(Departments and people are always shown, so they are never in `availableChips`; they're edited from their chips.)

`cells.test.ts`:
```ts
import { col } from "./test-utils";
import { formatCell, isNumeric } from "./cells";

it("formats each kind of cell", () => {
  expect(formatCell(col("x", "X", "int"), 1234, "UTC")).toBe("1,234");
  expect(formatCell(col("x", "X", "percent"), 0.463, "UTC")).toBe("46%");
  expect(formatCell(col("x", "X", "duration"), 65, "UTC")).toBe("1:05");
  expect(formatCell(col("x", "X", "datetime"), "2026-11-24T10:05:00", "Asia/Dubai")).toBe("24 Nov 2026, 14:05");
  expect([true, false].map((v) => formatCell(col("x", "X", "bool"), v, "UTC"))).toEqual(["Yes", "No"]);
  expect(formatCell(col("x", "X", "int"), null, "UTC")).toBe("—");
  expect(formatCell(col("x", "X", "text"), "Sales", "UTC")).toBe("Sales");
  expect([isNumeric("percent"), isNumeric("duration"), isNumeric("text")]).toEqual([true, true, false]);
});
```

`FilterChips.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import { mockTenants } from "@/features/call-logs/test-utils";
import { makeMe, renderPage } from "@/test/render";
import { DEFAULT_FILTERS } from "./useReportFilters";
import { FilterChips } from "./FilterChips";
import { filtersWith, makeCatalog, makeReportResult } from "./test-utils";

function setup(filters = DEFAULT_FILTERS, me = makeMe("manager")) {
  const onChange = vi.fn();
  const utils = renderPage(<FilterChips filters={filters} catalog={makeCatalog()} onChange={onChange} />, { me });
  return { onChange, ...utils };
}
const chips = () => within(screen.getByRole("list", { name: "Filters" })).getAllByRole("button").map((b) => b.textContent);

it("shows the same chips as the printed report", () => {
  setup();
  expect(chips()).toEqual(makeReportResult().chips);
});
it("changes a choice straight away", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  await user.click(screen.getByRole("button", { name: "After hours only" }));
  const dialog = screen.getByRole("dialog", { name: "Change hours" });
  await user.click(within(dialog).getByRole("radio", { name: "Business hours only" }));
  expect(onChange).toHaveBeenLastCalledWith({ hours: "business" });
});
it("removes a filter and puts focus on Add filter", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  await user.click(screen.getByRole("button", { name: "After hours only" }));
  await user.click(screen.getByRole("button", { name: "Remove filter" }));
  expect(onChange).toHaveBeenLastCalledWith({ hours: "all" });
  expect(screen.getByRole("button", { name: "Add filter" })).toHaveFocus();
});
it("edits departments from the catalog's list, No department included", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Departments: all (2)" }));
  const dialog = screen.getByRole("dialog", { name: "Change departments" });
  expect(within(dialog).getAllByRole("checkbox").map((c) => c.getAttribute("aria-label"))).toEqual(["Sales", "Support", "No department"]);
  await user.click(within(dialog).getByRole("checkbox", { name: "Support" }));
  expect(onChange).toHaveBeenLastCalledWith({ departments: ["support"] });
  expect(within(dialog).queryByRole("button", { name: "Remove filter" })).not.toBeInTheDocument(); // always shown
});
it("adds a flag from the menu at once", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Likely spam" }));
  expect(onChange).toHaveBeenLastCalledWith({ spam: true });
});
it("applies a caller number with its match", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Caller number" }));
  const dialog = screen.getByRole("dialog", { name: "Change caller number" });
  await user.type(within(dialog).getByLabelText("Number"), "+9715");
  await user.click(within(dialog).getByRole("radio", { name: "Starts with" }));
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(onChange).toHaveBeenLastCalledWith({ caller_number: "+9715", caller_match: "starts_with" });
});
it("won't apply a longest call shorter than the shortest", async () => {
  const { onChange, user } = setup();
  await user.click(screen.getByRole("button", { name: "Add filter" }));
  await user.click(screen.getByRole("menuitem", { name: "Call length" }));
  const dialog = screen.getByRole("dialog", { name: "Change call length" });
  await user.type(within(dialog).getByLabelText("Shortest (seconds)"), "30");
  await user.type(within(dialog).getByLabelText("Longest (seconds)"), "10");
  await user.click(within(dialog).getByRole("button", { name: "Apply" }));
  expect(within(dialog).getByText("The longest can't be shorter than the shortest.")).toBeInTheDocument();
  expect(onChange).not.toHaveBeenCalled();
});
it("picks custom dates with the dashboard's calendar", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date(2026, 10, 24, 12));
  try {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "Date: last 7 days" }));
    await user.click(screen.getByRole("radio", { name: "Custom dates" }));
    await user.type(screen.getByLabelText("From"), "01/11/2026");
    await user.type(screen.getByLabelText("To"), "10/11/2026");
    await user.click(screen.getByRole("button", { name: "Show" }));
    expect(onChange).toHaveBeenLastCalledWith({ range: "custom", date_from: "2026-11-01", date_to: "2026-11-10" });
  } finally { vi.useRealTimers(); }
});
it("lets a super admin choose an organisation, which clears departments and people", async () => {
  mockTenants();
  const { onChange, user } = setup(DEFAULT_FILTERS, makeMe("super_admin"));
  await user.click(await screen.findByRole("button", { name: "Organisation: all (2)" }));
  await user.click(within(screen.getByRole("dialog", { name: "Change organisation" })).getByRole("radio", { name: "Globex" }));
  expect(onChange).toHaveBeenLastCalledWith({ tenant_id: 8, departments: [], people: [] });
});
```

`ReportPage.test.tsx`:
```tsx
import { screen, waitFor, within } from "@testing-library/react";
import { makeMe, renderRoutes } from "@/test/render";
import { withCaps } from "@/test/caps";
import type { Me } from "@/types/api";
import { ReportPage } from "./ReportPage";
import { DEFAULT_FILTERS } from "./useReportFilters";
import { DEPARTMENT_TABLE, col, makeCatalog, makeReportResult, mockCatalog, mockExport, mockReport, stubSaving } from "./test-utils";

const me = makeMe("manager");
const routes = [{ path: "/reports/:key", element: <ReportPage /> }, { path: "/reports", element: <p>All reports</p> }];
const open = (path = "/reports/department_summary", who: Me = me) => renderRoutes(routes, { path, me: who });
const CALLS = { key: "calls", title: "Calls",
  columns: [col("started_at", "Date and time", "datetime", true), col("caller_id", "Caller number", "text", true), col("reference_number", "Reference", "text")],
  rows: [{ started_at: "2026-11-20T10:00:00", caller_id: "+971505550101", reference_number: "R-1" }],
  total: null, total_rows: 1, page: 1, page_size: 50 };
const callDetail = (table: Partial<typeof CALLS> = {}) =>
  makeReportResult({ key: "call_detail", title: "Call detail", cards: [], bars: null, heatmap: null, tables: [{ ...CALLS, ...table }] });

beforeEach(() => { mockCatalog(); });

it("shows the report as in the mockup: header, chips, six cards, outcomes, peak hours and the department table", async () => {
  mockReport();
  open();
  expect(await screen.findByRole("heading", { level: 1, name: "Department summary" })).toBeInTheDocument();
  expect(screen.getByText("Calls and outcomes by department · 18–24 Nov 2026")).toBeInTheDocument();
  expect(screen.getByText("Acme Corp · Generated by Mo Manager on 24 Nov 2026, 14:05 · Time zone Asia/Dubai")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Date: last 7 days" })).toBeInTheDocument();
  const cards = within(screen.getByRole("list", { name: "Headline numbers" })).getAllByRole("listitem");
  expect(cards).toHaveLength(6);
  expect(cards[0]).toHaveTextContent("Total calls120↑ 20% on the 7 days before by this time");
  expect(within(cards[4]!).getByText("10% of calls · ↑ 4 calls on the 7 days before by this time")).toHaveClass("text-tone-danger-fg");
  expect(screen.getByRole("heading", { name: "Outcomes by department" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Peak hours" })).toBeInTheDocument();
  const rows = within(screen.getByRole("table", { name: "By department" })).getAllByRole("row");
  expect(rows).toHaveLength(5); // head, 3 departments, total
  expect(within(rows[4]!).getByRole("rowheader")).toHaveTextContent("Total");
  expect(within(rows[4]!).getAllByRole("cell").map((c) => c.textContent)).toEqual(["120", "54", "40", "33%", "14", "5", "12", "0", "2:10", "0:18", "9"]);
  expect(within(rows[3]!).getAllByRole("cell").at(-3)!.textContent).toBe("—"); // No department's average length
  expect(screen.queryByRole("navigation", { name: "Pagination" })).not.toBeInTheDocument();
});
it("sends the URL's filters and the organisation", async () => {
  const calls = mockReport();
  open("/reports/department_summary?range=custom&date_from=2026-11-01&date_to=2026-11-10&departments=sales&departments=none&outcomes=voicemail");
  await screen.findByRole("table", { name: "By department" });
  expect(calls.at(-1)!.key).toBe("department_summary");
  expect(calls.at(-1)!.query.get("tenant_id")).toBe("7");
  expect(calls.at(-1)!.body).toMatchObject({ page: 1, page_size: 50, sort: null, desc: true,
    filters: { range: "custom", date_from: "2026-11-01", date_to: "2026-11-10", departments: ["sales", "none"], outcomes: ["voicemail"] } });
});
it("a department-limited member asking for other departments gets theirs (R17)", async () => {
  const calls = mockReport();
  mockCatalog(makeCatalog({ departments: [{ key: "support", label: "Support" }] }));
  const limited = makeMe("manager");
  limited.active = { ...limited.active!, departments: ["support"] };
  open("/reports/department_summary?departments=billing&departments=none", limited);
  expect(await screen.findByRole("button", { name: "Departments: all (1)" })).toBeInTheDocument();
  expect(calls.at(-1)!.body.filters.departments).toEqual([]);
});
it("a changed chip goes into the URL and runs the report again", async () => {
  const calls = mockReport();
  const { router, user } = open();
  await user.click(await screen.findByRole("button", { name: "Date: last 7 days" }));
  await user.click(screen.getByRole("radio", { name: "Yesterday" }));
  await waitFor(() => expect(router.state.location.search).toBe("?range=yesterday"));
  await waitFor(() => expect(calls.at(-1)!.body.filters.range).toBe("yesterday"));
});
it("offers no download without reports.export", async () => {
  mockReport();
  open(undefined, withCaps(me, { remove: ["reports.export"] }));
  await screen.findByRole("table", { name: "By department" });
  expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
});
it("offers no download when the member's export switch is off", async () => {
  mockReport();
  mockCatalog(makeCatalog({ can_export: false }));
  open();
  await screen.findByRole("table", { name: "By department" });
  expect(screen.queryByRole("button", { name: "Download" })).not.toBeInTheDocument();
});
it("downloads a PDF under the server's file name and says so", async () => {
  mockReport();
  const saved = stubSaving();
  const exports = mockExport({ fileName: "department-summary-20261124-100500.pdf" });
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: "Download" }));
  expect(screen.getAllByRole("menuitem").map((m) => m.textContent)).toEqual(["PDF", "Excel", "CSV"]);
  await user.click(screen.getByRole("menuitem", { name: "PDF" }));
  expect(await screen.findByText("Downloaded department-summary-20261124-100500.pdf")).toBeInTheDocument();
  expect(exports[0]!.body).toEqual({ filters: DEFAULT_FILTERS, format: "pdf" });
  expect(exports[0]!.query.get("tenant_id")).toBe("7");
  expect(saved).toEqual(["department-summary-20261124-100500.pdf"]);
});
it("a failed download says why in a toast", async () => {
  mockReport();
  mockExport({ status: 429, detail: "Too many downloads. Try again in a minute." });
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: "Download" }));
  await user.click(screen.getByRole("menuitem", { name: "CSV" }));
  expect(await screen.findByText("Too many downloads. Try again in a minute.")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Download" })).toBeEnabled();
});
it("says when the report couldn't load, and tries again", async () => {
  mockReport({ status: 500 });
  const { user } = open();
  expect(await screen.findByText("Couldn't load this report")).toBeInTheDocument();
  mockReport();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("table", { name: "By department" })).toBeInTheDocument();
});
it("says when no calls match, with a way to clear the filters", async () => {
  mockReport(makeReportResult({ heatmap: null, tables: [{ ...DEPARTMENT_TABLE, rows: [], total: null, total_rows: 0 }] }));
  const { router, user } = open("/reports/department_summary?hours=after");
  expect(await screen.findByText("No calls match these filters")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Clear filters" }));
  await waitFor(() => expect(router.state.location.search).toBe(""));
});
it("an unknown report says so and asks for nothing", async () => {
  const calls = mockReport();
  open("/reports/nope");
  expect(await screen.findByText("There's no report called that")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "All reports" })).toHaveAttribute("href", "/reports");
  expect(calls).toEqual([]);
});
it("sorts on the server, only from the heads the server marks sortable (R10)", async () => {
  const calls = mockReport(callDetail());
  const { router, user } = open("/reports/call_detail");
  const table = await screen.findByRole("table", { name: "Calls" });
  expect(within(table).getAllByRole("button").map((b) => b.textContent)).toEqual(["Date and time", "Caller number"]);
  expect(within(screen.getByRole("columnheader", { name: "Reference" })).queryByRole("button")).not.toBeInTheDocument();
  await user.click(within(table).getByRole("button", { name: "Date and time" }));
  await waitFor(() => expect(router.state.location.search).toBe("?sort=started_at"));
  expect(screen.getByRole("columnheader", { name: "Date and time" })).toHaveAttribute("aria-sort", "descending");
  await user.click(within(table).getByRole("button", { name: "Date and time" }));
  await waitFor(() => expect(calls.at(-1)!.body).toMatchObject({ sort: "started_at", desc: false }));
});
it("pages a long table", async () => {
  const calls = mockReport(callDetail({ total_rows: 120 }));
  const { router, user } = open("/reports/call_detail");
  expect(await screen.findByText("1–50")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Next" }));
  await waitFor(() => expect(calls.at(-1)!.body.page).toBe(2));
  expect(router.state.location.search).toBe("?page=2");
});
it("says on screen when downloads would stop at 50,000 rows (R7)", async () => {
  mockReport(makeReportResult({ truncated: true }));
  open();
  expect(await screen.findByText("Downloads stop at 50,000 rows. Narrow the dates or filters to get every row.")).toBeInTheDocument();
});
```

- [ ] **Step 2: Run the tests and confirm they fail**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports`

Expected: FAIL. `./format`, `./chips`, `./cells`, `./FilterChips` and `./ReportPage` can't be resolved; Task 9's tests still pass.

- [ ] **Step 3: Implement**

- **`format.ts`:** `formatDuration` rounds to whole seconds; `h ? \`${h}:${mm}:${ss}\` : \`${m}:${ss}\``.
- **`chips.ts`:** the wording table above. `activeChips` walks `CHIP_ORDER`, keeping always-shown kinds and set ones; `chipText` maps one kind. With no departments chosen, `chipText("departments", …)` counts `ctx.departments` without `"none"`: N > 0 gives "Departments: all (N)", N = 0 gives "Departments: all". The custom date label (pinned by tests) uses a fixed `MONTHS` array and:
  ```ts
  if (from === to) return `${d1} ${M1} ${y1}`;
  if (y1 === y2 && M1 === M2) return `${d1}–${d2} ${M2} ${y2}`;
  if (y1 === y2) return `${d1} ${M1} – ${d2} ${M2} ${y2}`;
  return `${d1} ${M1} ${y1} – ${d2} ${M2} ${y2}`;
  ```
  `maskNumber` keeps the last 3 digits after `•••` (as Task 4's `mask_number`). `availableChips` = kinds in `CHIP_ORDER` that aren't always shown and aren't set, without `organisation` for members and `people` when the list is empty. `periodFilters` maps `{from,to}` to a custom range and a dashboard preset (`today`, `yesterday`, `7d`, `30d`) to `today`, `yesterday`, `last_7_days`, `last_30_days`.
- **`cells.ts`:** int via `Number.toLocaleString("en-GB")`; percent via `formatPercent`; duration via `./format`; datetime via `Intl.DateTimeFormat("en-GB", { timeZone: zone, day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" })` on `parseUtc(value)`; bool "Yes"/"No"; null/undefined "—".
- **`FilterChips.tsx`:** `<ul aria-label="Filters" className="flex flex-wrap gap-2">` of chips, then an "Add filter" `DropdownMenu` (`ListFilterPlusIcon`) listing `availableChips` by `CHIP_NAMES`. Context: `catalog.departments`, `useTenantNames()`, `useUser().is_super_admin`.
  - Each chip is a `Popover` whose trigger is a 28px rounded-full hairline button showing `chipText` (its accessible name). `PopoverContent` has `aria-label={\`Change ${CHIP_NAMES[kind].toLowerCase()}\`}` and `max-w-[calc(100vw-2rem)]`.
  - Editors: **date**, native radios of `RANGE_LABELS`; "Custom dates" reveals `Calendar` (`initial` from the filters), whose `onDone` goes through `periodFilters`; a preset sends `{ range, date_from: null, date_to: null }`. **hours, callers, returned, organisation**: radios applying at once (organisation: "All organisations" then tenant names, sending `{ tenant_id, departments: [], people: [] }`). **departments, people, outcomes**: `Checkbox` lists (each with `aria-label`) applying at once; departments list `catalog.departments` as given (Task 7 already adds "No department" only for viewers who see every department). **test_calls**: one checkbox "Include test calls". **caller_number** and **length**: a `<form>` with an Apply submit; caller has "Number" (maxLength 64) and Exact / Starts with radios; length has "Shortest (seconds)" and "Longest (seconds)" and refuses max < min with the message under the fields. **needs_attention, flagged, spam, mask**: added from the menu straight away (`{ [field]: true }`); their popover holds only "Remove filter".
  - A kind picked from the menu that needs input becomes a pending chip (text `CHIP_NAMES[kind]`) with its popover open; it goes if the popover closes unchanged.
  - Every chip that isn't always shown ends with a ghost "Remove filter" sending `clearChip(kind)`, then focuses "Add filter" through a ref.
- **`ReportHeader.tsx`:** `PageHeader` with `result?.title ?? REPORT_TITLES[reportKey]`, `back={{ to: "/reports", label: "Reports" }}`, description `\`${subtitle} · ${period_label}\``, a meta line `\`${organisation} · Generated by ${generated_by} on ${Intl en-GB { dateStyle: "medium", timeStyle: "short", timeZone: time_zone }} · Time zone ${time_zone}\``, and `actions`.
- **`ReportCards.tsx`:** `<ul aria-label="Headline numbers" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">`, each item like the dashboard Tile (`HeadlineNumbers.tsx:133`) without the sparkline; `display` exactly as sent; the note `text-tone-success-fg` (good), `text-tone-danger-fg` (bad) or `text-muted-foreground`.
- **`StackedBarsChart.tsx`:** `SectionHead` (`bars.title`), a wrapping `<ul aria-label="Legend">`, then per row a grid `grid-cols-[minmax(0,7rem)_minmax(0,1fr)_3rem] sm:grid-cols-[9.5rem_minmax(0,1fr)_4.5rem]`: label, a track whose segment i is `row.values[i]` (series `bars.series[i]`; `values` is a list in series order) and `row.values[i] / maxTotal` wide, coloured `var(--series-${(i % 8) + 1})` and titled `\`${row.label}, ${series.label}: ${n}\``, then the total. The visual is `role="img"` with `aria-label={bars.title}`.
- **`HeatmapGrid.tsx`:** `SectionHead`; the sentence "Busiest: Mon at 10:00, 10 calls." (first cell on a tie); a grid `role="img" aria-label={heatmap.title}` with `gridTemplateColumns: \`2.25rem repeat(${columns.length}, minmax(0, 1fr))\``, cells `HEAT_SHADES[heatStep(v, max)]` titled `\`${row} ${col}: ${n} calls\``, and a key as in `BusiestTimes.tsx`. All zeros or no columns: "No calls in these dates." and no grid.
- **`ReportTable.tsx`:** `SectionHead`, a box `overflow-x-auto rounded-md border bg-card [contain:inline-size]` with `Table aria-label={table.title}`; first-column cells `<th scope="row">`; numeric columns right-aligned; the total in `TableFooter`; `SortableHead` where `column.sortable && onSort` (`aria-sort` from `sort`/`desc`), plain `TableHead scope="col"` otherwise; `Pagination` when `total_rows > page_size`.
- **`DownloadMenu.tsx`:** outline "Download" (`DownloadIcon`) opening PDF / Excel / CSV; `useMutation({ mutationFn: (format) => downloadReport(reportKey, { filters, format }), meta: { handlesErrors: true } })`; pending shows `Spinner` + "Preparing…" disabled; `toast.success(\`Downloaded ${name}\`)` / `toast.error(errorMessage(e))`.
- **`ReportPage.tsx`:** `useParams().key`; not `isReportKey` → `EmptyState` "There's no report called that" with an "All reports" link, no queries. Else `useReportFilters()`, `useQuery(catalogQuery(filters.tenant_id))`, `useQuery(reportQuery(key, request))`. Actions: `DownloadMenu` only when `can(user, "reports.export") && catalog.data?.can_export`. Then `FilterChips` (`onChange={setFilters}`), the `Alert` when `result.truncated`, then: loading (6 card + 2 block skeletons); error (`ErrorState` "Couldn't load this report", retry); empty when every table has `total_rows === 0` (`EmptyState` "No calls match these filters" + "Clear filters" → `clearAll`); else cards, bars, heatmap, tables (`tables[0]` gets `onSort={setSort}` and `onPageChange={setPage}`), `aria-busy` and dimmed while `isPlaceholderData`.
- **Supporting edits:** router, `Calendar` export, `HEAT_SHADES`, BusiestTimes, as under Files.

- [ ] **Step 4: Run the tests again and confirm they pass**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports src/features/dashboard && npx tsc -b --noEmit && npm run lint && npm run build`

Expected: PASS, including the dashboard tests (BusiestTimes now uses `HEAT_SHADES`, DateRangePicker unchanged in behaviour). No type or lint errors. `check-build.mjs` prints the `ReportPage` chunk under the 80 KB lazy budget and the initial JS unchanged.

- [ ] **Step 5: Commit**
```bash
git add frontend/src/features/reports frontend/src/router.tsx \
  frontend/src/features/dashboard/DateRangePicker.tsx frontend/src/features/dashboard/breakdowns.ts frontend/src/features/dashboard/BusiestTimes.tsx
git commit -F - <<'EOF'
feat: report page with editable filter chips, charts, table and downloads (#49)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
EOF
```

---

### Task 11: Print view, chart tables for screen readers, keyboard and themes

**Files:**
- Create: `frontend/src/features/reports/print.ts`
- Modify: `frontend/src/index.css`: an `@media print` block after line 380 (end of file)
- Modify: `frontend/src/components/layout/AppShell.tsx`: `<header>` (line 70) gains `print:hidden`; `<main>` (line 79) gains `print:p-0`
- Modify: `frontend/src/features/reports/ReportPage.tsx` (Print button, `usePrintLightTheme()`, `print:hidden` on the chips and actions, `break-inside-avoid` on sections), `ReportHeader.tsx` (print-only chips line), `StackedBarsChart.tsx` and `HeatmapGrid.tsx` ("Show as a table" + a table that is `sr-only` until shown, as `BusiestTimes.tsx:37-55,112-152`), `ReportTable.tsx` (print-only note when only one page is on screen)
- Test (new): `print.test.ts`, `StackedBarsChart.test.tsx`, `HeatmapGrid.test.tsx`, `tokens.test.ts`
- Test: `FilterChips.test.tsx` and `ReportPage.test.tsx` (new cases)

**Interfaces:**
- Consumes: Task 10's components; `makeReportResult`, `DEPARTMENT_TABLE`, `col`, `mockCatalog`, `mockReport` (`test-utils.ts`); `HEAT_SHADES`, `heatStep`; the `dark` class on `<html>` (`theme/theme.ts:25`).
- Produces: `usePrintLightTheme(): void`; `seriesColor(index: number): string` from `StackedBarsChart.tsx` (`var(--series-${(index % 8) + 1})`).

- [ ] **Step 1: Write the failing tests**

`print.test.ts`:
```ts
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { renderHook } from "@testing-library/react";
import { usePrintLightTheme } from "./print";

const html = document.documentElement;
it("prints in the light theme and puts the dark one back after", () => {
  html.classList.add("dark");
  const { unmount } = renderHook(() => usePrintLightTheme());
  window.dispatchEvent(new Event("beforeprint"));
  expect(html.classList.contains("dark")).toBe(false);
  window.dispatchEvent(new Event("afterprint"));
  expect(html.classList.contains("dark")).toBe(true);
  unmount();
  html.classList.remove("dark");
});
it("leaves a light page light", () => {
  renderHook(() => usePrintLightTheme());
  window.dispatchEvent(new Event("beforeprint"));
  window.dispatchEvent(new Event("afterprint"));
  expect(html.classList.contains("dark")).toBe(false);
});
it("the print stylesheet sets the page, hides the shell and keeps colours", () => {
  const css = readFileSync(resolve(__dirname, "../../index.css"), "utf8");
  const print = css.slice(css.indexOf("@media print"));
  expect(print).toMatch(/@page\s*\{[^}]*size:\s*A4 landscape/);
  expect(print).toMatch(/\[data-slot="sidebar"\][^{]*\{[^}]*display:\s*none/);
  expect(print).toMatch(/print-color-adjust:\s*exact/);
  expect(print).toMatch(/\[data-slot="table-container"\][^{]*\{[^}]*overflow:\s*visible/);
});
```

`StackedBarsChart.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import { renderPage } from "@/test/render";
import { StackedBarsChart, seriesColor } from "./StackedBarsChart";
import { makeReportResult } from "./test-utils";

it("draws the outcomes and gives the same numbers as a table", async () => {
  const { user } = renderPage(<StackedBarsChart bars={makeReportResult().bars!} />);
  expect(screen.getByRole("img", { name: "Outcomes by department" })).toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "Legend" })).getAllByRole("listitem").map((li) => li.textContent))
    .toEqual(["Answered by Keeva", "Put through", "Message taken", "Abandoned", "Blocked"]);
  const table = screen.getByRole("table", { name: "Outcomes by department" });
  expect(table).toHaveClass("sr-only");
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent))
    .toEqual(["Department", "Answered by Keeva", "Put through", "Message taken", "Abandoned", "Blocked", "Total"]);
  const sales = within(table).getByRole("rowheader", { name: "Sales" }).closest("tr")!;
  expect(within(sales).getAllByRole("cell").map((c) => c.textContent)).toEqual(["20", "25", "5", "4", "0", "54"]);
  await user.click(screen.getByRole("button", { name: "Show as a table" }));
  expect(screen.getByRole("button", { name: "Hide the table" })).toHaveAttribute("aria-expanded", "true");
  expect(table).not.toHaveClass("sr-only");
});
it("colours each series from the validated series tokens", () => {
  expect([seriesColor(0), seriesColor(7), seriesColor(8)]).toEqual(["var(--series-1)", "var(--series-8)", "var(--series-1)"]);
});
```

`HeatmapGrid.test.tsx`:
```tsx
import { screen, within } from "@testing-library/react";
import { renderPage } from "@/test/render";
import { HeatmapGrid } from "./HeatmapGrid";
import { makeReportResult } from "./test-utils";

const heatmap = makeReportResult().heatmap!;
it("shades each hour against the busiest, names it, and has a table", () => {
  renderPage(<HeatmapGrid heatmap={heatmap} />);
  expect(screen.getByText("Busiest: Mon at 10:00, 10 calls.")).toBeInTheDocument();
  expect(screen.getByTitle("Mon 10:00: 10 calls")).toHaveClass("bg-heat-5");
  expect(screen.getByTitle("Mon 09:00: 4 calls")).toHaveClass("bg-heat-2");
  expect(screen.getByTitle("Mon 11:00: 2 calls")).toHaveClass("bg-heat-1");
  expect(screen.getByTitle("Sun 09:00: 0 calls")).toHaveClass("bg-heat-0");
  const table = screen.getByRole("table", { name: "Peak hours" });
  expect(within(table).getAllByRole("columnheader").map((h) => h.textContent)).toEqual(["Day", "09:00", "10:00", "11:00"]);
  const monday = within(table).getByRole("rowheader", { name: "Mon" }).closest("tr")!;
  expect(within(monday).getAllByRole("cell").map((c) => c.textContent)).toEqual(["4", "10", "2"]);
});
it("says so when there are no calls, with no grid or table", () => {
  renderPage(<HeatmapGrid heatmap={{ ...heatmap, values: heatmap.values.map((row) => row.map(() => 0)) }} />);
  expect(screen.getByText("No calls in these dates.")).toBeInTheDocument();
  expect(screen.queryByRole("img")).not.toBeInTheDocument();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});
```

`tokens.test.ts`:
```ts
import { readdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

it("colours the reports only with theme tokens, so light and dark both hold AA", () => {
  for (const file of readdirSync(__dirname).filter((f) => f.endsWith(".tsx") && !f.endsWith(".test.tsx"))) {
    expect(readFileSync(resolve(__dirname, file), "utf8"), file).not.toMatch(/#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(/);
  }
});
```

`FilterChips.test.tsx` (keyboard; reuses its `setup` and `filtersWith`):
```tsx
it("opens a chip from the keyboard, arrows change the choice, and Escape puts focus back", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  const chip = screen.getByRole("button", { name: "After hours only" });
  chip.focus();
  await user.keyboard("{Enter}");
  const dialog = screen.getByRole("dialog", { name: "Change hours" });
  expect(dialog).toContainElement(document.activeElement as HTMLElement);
  await user.keyboard("{ArrowUp}");
  expect(onChange).toHaveBeenLastCalledWith({ hours: "business" });
  await user.keyboard("{Escape}");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(chip).toHaveFocus();
});
it("removing a filter by keyboard leaves focus on Add filter", async () => {
  const { onChange, user } = setup(filtersWith({ hours: "after" }));
  screen.getByRole("button", { name: "After hours only" }).focus();
  await user.keyboard("{Enter}");
  within(screen.getByRole("dialog", { name: "Change hours" })).getByRole("button", { name: "Remove filter" }).focus();
  await user.keyboard("{Enter}");
  expect(onChange).toHaveBeenLastCalledWith({ hours: "all" });
  expect(screen.getByRole("button", { name: "Add filter" })).toHaveFocus();
});
```
(The hours radios are, in order, All hours / Business hours only / After hours only, with After checked, so ArrowUp lands on Business.)

`ReportPage.test.tsx` (print; reuses its `open`, `callDetail`):
```tsx
it("prints from a Print button, with the server's chips as one line, as the PDF has them", async () => {
  mockReport();
  const print = vi.spyOn(window, "print").mockImplementation(() => {});
  const { user } = open();
  await user.click(await screen.findByRole("button", { name: "Print" }));
  expect(print).toHaveBeenCalledOnce();
  expect(screen.getByText("Date: last 7 days · Departments: all (2) · Person: any · Excludes test calls")).toHaveClass("hidden", "print:block");
  expect(screen.getByRole("list", { name: "Filters" }).parentElement).toHaveClass("print:hidden");
});
it("a paged table says in print where to get every row", async () => {
  mockReport(callDetail({ total_rows: 120 }));
  open("/reports/call_detail");
  expect(await screen.findByText("This print shows rows 1–1 of 120. Download Excel or CSV for every row.")).toHaveClass("hidden", "print:block");
});
```
(`callDetail` has one row on page 1 of 120; the note counts the rows actually shown.)

- [ ] **Step 2: Run the tests and confirm they fail**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports`

Expected: FAIL. `./print` can't be resolved; `index.css` has no `@media print`; neither chart has a table or "Show as a table"; `seriesColor` isn't exported; there's no "Print" button, print chips line or print note. The two keyboard cases may already pass from Task 10 (they guard it).

- [ ] **Step 3: Implement**

- **`print.ts`:** a `useEffect` adding `beforeprint` (remember whether `<html>` had `dark`, remove it) and `afterprint` (add it back only if it was there) on `window`, removing both on cleanup.
- **`index.css`:** at the end, `@media print { @page { size: A4 landscape; margin: 12mm } [data-slot="sidebar"], [data-sonner-toaster] { display: none !important } * { -webkit-print-color-adjust: exact; print-color-adjust: exact } [data-slot="table-container"] { overflow: visible !important } body { background: #fff } }`. A4 landscape matches Task 8's `to_pdf`.
- **`AppShell.tsx`:** the two classes under Files.
- **`ReportPage.tsx`:** `usePrintLightTheme()`; an outline "Print" (`PrinterIcon`) before `DownloadMenu`, calling `window.print()`, shown whenever the report has loaded; `print:hidden` on the actions and on the FilterChips wrapper; `break-inside-avoid` on each section.
- **`ReportHeader.tsx`:** `<p className="hidden print:block">{result.chips.join(" · ")}</p>` — the server's wording (R8).
- **Charts:** follow `BusiestTimes.tsx`: a `showTable` state; a ghost "Show as a table" / "Hide the table" button in the `SectionHead` with `aria-expanded`; a `Table` with `aria-label={title}`, `cn("text-sm", !showTable && "sr-only")`, `scope="col"` heads and `<th scope="row">` labels. Bars: Department, the series labels, Total. Heatmap: Day, then the columns (not rendered when all zeros).
- **`ReportTable.tsx`:** when `rows.length < total_rows`: `<p className="hidden print:block">This print shows rows {first}–{first + rows.length - 1} of {total_rows}. Download Excel or CSV for every row.</p>`, `first = (page - 1) * page_size + 1`. (The PDF stops at 5,000 rows, R24, so it is not offered here.)
- **Keyboard:** Radix Popover returns focus to the trigger on Escape; native radios move with arrows; "Remove filter" focuses "Add filter" (Task 10's ref).

- [ ] **Step 4: Run the tests again and confirm they pass**

`cd /g/Projects/Keeva/frontend && PATH=/c/Users/nrivera/tools/node:$PATH npx vitest run src/features/reports src/test/contrast.test.ts src/components/layout && npx tsc -b --noEmit && npm run lint && npm run build`

Expected: PASS. `contrast.test.ts` still passes (it finds the theme blocks with `indexOf`, before the print block). No type or lint errors; the report chunks stay under the 80 KB lazy budget.

- [ ] **Step 5: Commit**
```bash
git add frontend/src/features/reports frontend/src/index.css frontend/src/components/layout/AppShell.tsx
git commit -F - <<'EOF'
feat: report print view, chart tables for screen readers and keyboard chips (#49)

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
EOF
```

---


### Task 12: Docs and changelog

**Files:**
- Modify: `README.md` — the Roles table (line ~410, add two rows), a new `### Reports` section after `### The dashboard` (line ~445), and the feature summary on line 3 (add "reports" beside the call log).
- Modify: `docs/admin-and-settings.md` — §2 Settings inventory (a Reports row), §4 Permission matrix (rows for `reports.view` and `reports.export`, after `calls.export`), and the `calls.view` scope note about calls *about* a department (R17).
- Modify: `CHANGELOG.md` — `## [Unreleased]` → `### Added` and `### Changed`.
- Modify: `DESIGN.md` — one line under the dashboard/ranked-lists section: reports reuse the heat tokens and ranked-bar style; chips are the filter pattern for reports.

**Interfaces:** Consumes the names from Tasks 1–11 only; produces no code.

- [ ] **Step 1: README.**
  - Roles table rows: `| Reports: view the ready-made reports | ✓ | ✓ | ✓ | | |` and `| Download reports (PDF, Excel, CSV) | ✓ | ✓ | switch (on) | | |`.
  - `### Reports` section, plain words, covering: the four reports and what each answers; the chips and that they read the same on screen, in print and in the PDF; downloads and the 50,000 / 5,000-row limits; durations as m:ss; time zones; department-limited members and the **Other departments** row; that calls from before this version show **No department** unless they were put through, and have no wait time; that every download is in the audit log.
- [ ] **Step 2: admin docs.** Inventory row: `| Reports | Department summary, Messages and missed calls, Put through, Call detail; filters as chips; PDF, Excel and CSV downloads, audited | Per organisation (operators: one or all) | Added |`. Matrix rows: `` `reports.view`: the Reports page and running a report (follows the department limit) `` ✓ ✓ ✓ – – and `` `reports.export`: report downloads `` ✓ ✓ switch (on) – –. In the department-limit note: a limited member's calls are those offered to **or about** their departments.
- [ ] **Step 3: CHANGELOG** under `## [Unreleased]`:
  ```markdown
  ### Added
  - **Reports.** A new Reports page with four ready-made reports: **Department summary** (headline numbers, outcomes by department, peak hours and a department table with totals), **Messages and missed calls**, **Put through** (by person and department, warm or cold, and attempts nobody answered) and **Call detail**. Filters show as chips you can change, and read the same on screen, in print and in the PDF. Download as PDF, Excel or CSV; every download is recorded in the audit log. Two new permissions, **View reports** and **Download reports**, for Owners, Admins and Managers.

  ### Changed
  - **Every call records the department it was about.** Keeva notes the department when she handles a call herself or takes a message, at any hour, not only when she puts it through; when she doesn't, the summary after the call picks one. Calls also record who they were put through to, how long the caller waited during a transfer, and whether they came in after hours. Older calls get a department from their transfers where they have one.
  - **Department-limited members see calls about their departments.** A call counts as theirs when it was about one of their departments, as well as when it was offered to one.
  ```
- [ ] **Step 4: DESIGN.md** line as in Files.
- [ ] **Step 5: Check the docs build nothing broken.** Run: `git diff --stat` — Expected: only the four files above.
- [ ] **Step 6: Commit.**
  ```bash
  git add README.md docs/admin-and-settings.md CHANGELOG.md DESIGN.md
  git commit -m "docs: reports, department on every call, and the new permissions

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
