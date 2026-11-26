# Reports, project 4: more ready-made reports and filters — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Six more ready-made reports (Period summary, Peak hours, Top and repeat callers, Caller history, Spam and blocked, Staff dial-out) and five more filters (caller name, company and reference; wait during transfer; time of day; a one-run list of caller numbers; and, for Period summary, totals by day, week or month). All of it rests on a new standard-form caller number on every call.

**Architecture:** A nullable `call_logs.caller_e164` column holds `phone_numbers.e164(caller_id, tenant.country_code)`. It is set when a call is saved, through `call_facts.fill_report_fields`. Old calls are filled by a batched, resumable scheduler job that builds the column's index last. Reports that group or match on it answer "Preparing caller numbers…" until the job is done. The new filters become WHERE clauses in `filters._clauses` and `report_query`, so every report and the call log agree. Each new report is one builder module that returns the same `ReportResult` the screen, print and the three exporters already render. The number list lives only in the request and the page's memory. It is never in the URL, a template, a background job or the audit log.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic 2, zoneinfo; React 19, TanStack Query, Tailwind 4, Vitest with MSW.

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md), section "Project 4", the Security model S1–S10, and "Shared names across the plans". Phase 1: [2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md).

## Global Constraints

- **Builds on Projects 0 and 1, merged.** This plan uses Project 0's `audit_filters(filters, *, known_people, known_departments) -> dict` (`backend/services/reports/audit.py`), its `scoped_filters(filters, scope, people_departments)`, its `filters.in_view(department, scope)`, its `limit_per_user`, and its hardened exporters (`neutralise`, `pdf_text`, typed Excel cells). It uses Project 1's `ReportTemplate`, its template routes (`backend/routers/report_templates.py`) and `export_response`. Projects 2 and 3 may be merged before or after this one (the design lists 4 as needing only 0). Task 7 wires the rules into them when they are merged (`test -f backend/services/reports/render.py`, `test -f backend/services/reports/schedules.py`). Before Task 1, read how merged Project 0 passes `people_departments` to the builders (expected: `ReportContext.people_departments: dict[str, str | None]`). Every new builder gets the map from that same place.
- **One place for who may run a report, on every path.** `registry.runnable(report, scope)` and `registry.check(report, filters, scope, *, queued=False)` hold the `needs`, one-organisation, `needs_number` and number-list rules. The on-screen run and download (Task 3), Project 1's template save, run and export, Project 2's request and `render_in`, and Project 3's per-recipient build (Task 7) all call them. The two caller builders also refuse a scope without `calls.view` or one organisation themselves (Task 6), so a path that forgets the check fails closed.
- SQLite, no Alembic. The new column goes on via `_ensure_column` in `backend/database.py` `run_migrations`. Its index comes from the model's `__table_args__` (fresh databases, through `create_all`), and for upgraded databases from the backfill job when it finishes. **Never** from `run_migrations` and never in the lifespan (S9).
- One normaliser: `caller_numbers.normalise(caller_id, country_code)`, which is `phone_numbers.e164`. The ingest path, the backfill, the number list, Caller history and the department summary's repeat callers all use it. Nothing else turns a caller ID into a standard number.
- Every new builder calls `scoped_filters` and then `report_query`. `report_query` applies `call_service.in_scope`, and its new `where=` argument is the only way to add a clause (S1). Only Caller history decrypts anything (summaries and action items), and only for the page's ids, through `call_detail._summaries`, which applies `in_scope` again.
- `report_query` gains a required keyword argument `zone: str`, which is `ctx.time_zone`. The time-of-day window is worked out in that zone, so it is correct across clock changes.
- **The number list is never kept.** `ReportFilters.number_list` is `Field(exclude=True)`, and a wrap `model_serializer` raises when the list is non-empty. So an empty list never appears in a dump, and any dump of a set list (a template, a schedule, a job row, a URL built from a dump) fails closed with an error, never silently widened. Code that must dump filters clears the list first (`audit_filters`, the template save). It is never in the page's URL. The audit log keeps only its count (S6). A download with a list never becomes a background job: `registry.check(..., queued=True)` refuses it with 422 `LIST_TOO_BIG_TO_QUEUE`, and even unwired, the queue's `model_dump_json` raises.
- **Caller name, company and reference are never saved in a template** (Ruling 1). Like the number list, they are for the view they are typed into.
- Reports that need caller numbers (`ReportDef.callers`) and any run with a number list need one organisation, because `caller_ref`, opt-outs and the country code are per organisation. In the all-organisations view they answer 422: `Choose one organisation for this report.` or `Choose one organisation to use a list of caller numbers.`
- A report the viewer may not run (`ReportDef.needs` not held) is left out of the catalogue, and running or downloading it answers 404 `Report not found`, as an unknown key does.
- No new tables, routes or capabilities. New audit actions are `reports.caller_history_viewed` (`{caller_ref}` only) and `reports.top_callers_viewed` (`{rows, filters: audit_filters(f, known_people=..., known_departments=...)}`, Ruling 2). Each gets a label in `frontend/src/features/audit/describe.ts`. Every other view of Caller history (download, template run and export, background download, scheduled send) adds `caller_ref` to the line that path already writes, through `registry.view_details` (Tasks 6 and 7).
- One new middleware, `backend/middleware/body_limit.py`, caps request bodies under `/api/reports` (Task 3).

### Rulings (made without the owner; the orchestrator lists them under "Decided without the owner" in the design)

1. **Text filters aren't saved in templates.** Caller name, company and reference are caller personal data. A template keeping them would show them to everyone it is shared with, copy them on clone, and outlive a caller erase or clear history (the anti-goal), with no erase able to find them in an all-organisations template. Project 1's create and patch drop them, as they drop the number list, and the save dialog says so. They stay in the page's URL, as the caller number already does in phase 1 (Known limits).
2. **Top and repeat callers is audited with its row count and filters, not a `caller_ref` per caller.** The design says "audited with a `caller_ref`". It lists many callers, found by the query, not named by the viewer; one ref per row would put up to thousands of refs in one line. A caller's own trail is Caller history, which records the `caller_ref` on every path.
- New reports carry no cards. DESIGN.md:470 allows stat tiles only on the dashboard. Figures go in tables, a total row, bars or the heatmap.
- Times are in the organisation's zone. An operator on all organisations uses the shared zone, else UTC, as phase 1 does.
- Durations read m:ss and h:mm:ss through `duration_text`. Counts are `int` cells, so Excel keeps them as numbers.
- Copy: plain words, sentence case, as in DESIGN.md. Chips read exactly as in the tables below, on the server (`filter_chips`) and the screen (`chipText`).
- Backend tests: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <tests>"`. Frontend (Node 24 at `/c/Users/nrivera/tools/node`): `cd frontend && npx vitest run <file>`; `npx tsc -b --noEmit`; `npm run lint`. Known unrelated failures: 2 agent-office permission-matrix cases on the backend, and WaitingAudio "uploads only with the rights confirmation" on Node 24.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

### Chip wording (new chips; server and screen test against this)

The full order is: Date, **Totals by** (Period summary only), Hours, **Time of day**, Departments, Person, Outcomes, Caller number, **Caller numbers**, **Caller name**, **Company**, **Reference**, Callers, Test calls, Messages, Call length, **Wait**, Needs attention, Asked for instructions, Likely spam, Mask, Organisation.

| Filter | Field(s) | Wording |
|---|---|---|
| Totals by | `period_by` | `Totals by day` · `Totals by week` · `Totals by month` (always shown on Period summary, never elsewhere) |
| Time of day | `time_from`, `time_to` | `Time of day: 09:00–12:00` · `Time of day: 22:00–06:00` |
| Caller numbers | `number_list` | `Caller numbers: list of 1` · `Caller numbers: list of 120` |
| Caller name | `caller_name` | `Caller name contains Sam` |
| Company | `caller_company` | `Company contains Globex` |
| Reference | `caller_reference` | `Reference contains INV-10` |
| Wait | `min_wait_seconds`, `max_wait_seconds` | `Wait: 0:10–1:00` · `Wait: at least 0:10` · `Wait: at most 1:00` |

### The reports (registry order after phase 1's four)

| key | Title | Description (catalogue) | Needs |
|---|---|---|---|
| `period_summary` | Period summary | Calls by day, week or month, with the change on the period before. | — |
| `peak_hours` | Peak hours | Calls by weekday and hour, on the organisation's clock. | — |
| `top_callers` | Top and repeat callers | Callers who rang more than once, most calls first. | `calls.view`, caller numbers, one organisation |
| `caller_history` | Caller history | Every call from one number. | `calls.view`, caller numbers, one organisation, a caller number |
| `spam_and_blocked` | Spam and blocked | Blocked calls and likely spam, and why. | — (the block list needs `calls.block`) |
| `staff_dial_out` | Staff dial-out | Outside calls staff made through Keeva, by person. | — |

## Review Focus

1. A caller ID that isn't a number ("anonymous", extension "201", "0"): it gets a NULL `caller_e164`, is never grouped as one "caller" in Top and repeat callers, and never matches a number list (Task 1 `test_backfill_equals_e164_every_row_idempotent`, Task 6 `test_top_callers_never_groups_unknown_numbers`).
2. A pasted list with a header row ("Phone"), blank lines, spaces, "050 123 4567" and duplicates. The page counts what it can read and says how many lines it couldn't. The server dedupes after normalising. A list where nothing is a number is refused, never read as "no filter" (Task 3 `test_a_list_of_nothing_readable_is_refused_not_widened`, Task 8 `parseNumberList` test).
3. A time window that runs past midnight (22:00–06:00), and one on the day the clocks change (Task 2 `test_time_of_day_window_across_dst`, `test_overnight_window`).
4. Period summary by week, over dates that start mid-week and run to today. The first week is cut at the first day and labelled with its own dates. The running bucket compares "by this time" (Task 4 `test_period_summary_weeks_are_cut_at_the_dates_and_compare_like_for_like`).
5. Opening Top callers, or any report with a number list, while old calls are still being read. The screen shows "Preparing caller numbers…", and a download answers 409, never an empty file (Task 3 `test_reports_needing_caller_numbers_wait_for_the_backfill`).

## Security coverage

Threat ids are from the threat model; "Project 0" items are the design's groundwork list.

| Id | What applies to Project 4 | Task | Proving test |
|---|---|---|---|
| S1 / EX-1 | Every new builder runs in the viewer's scope: `scoped_filters` + `report_query` (`in_scope`) | 6 | `test_every_new_report_stays_in_the_viewers_scope` |
| S1 / AZ-11 (dial-out) | An attempt by another department's person counts under "Other departments", and is left out of the Calls table | 5 | `test_dial_out_hides_other_department_attempts` |
| S1 / AZ-11 (spam) | Blocked calls only within `in_scope`. The block list only with `calls.block`, never the platform's entries | 5 | `test_spam_report_hides_platform_and_list_without_calls_block` |
| S1 / AZ-11 (callers) | Top callers and caller history count inside `in_scope` | 6 | `test_top_callers_counts_only_scoped_calls` |
| PDI-4 | Caller history and top callers need `calls.view` on every path: on screen, download, template save, run and export, background render and scheduled send. They are hidden and answer 404 without it; the builders refuse too. Caller history is audited with a `caller_ref` on every path | 3, 6, 7 | `test_caller_reports_need_calls_view`, `test_caller_builders_refuse_without_calls_view_or_one_organisation`, `test_shared_template_of_a_caller_report_is_404_without_calls_view`, `test_render_refused_when_requester_lost_calls_view`, `test_recipient_without_calls_view_is_skipped`, `test_caller_history_view_audited_with_caller_ref_only`, `test_caller_history_export_and_template_run_audit_caller_ref` |
| S4 (templates) | An all-organisations template of a caller report is refused; a template run's number list is normalised in one organisation and refused when nothing is readable | 7 | `test_all_organisations_template_of_a_caller_report_is_refused`, `test_template_run_number_list_is_checked` |
| S7 / PDI-2 (text filters) | Caller name, company and reference are never saved in a template, so nothing shares, clones or outlives them | 3 | `test_template_never_saves_text_filters` |
| PDI-3 | Opted-out numbers: no name, company, reference or summary in history and top callers; totals unchanged | 6 | `test_history_hides_opted_out_caller_names_totals_match` |
| PDI-9 | One `normalise` for ingest, backfill and reports; non-numbers are NULL; batched and re-runnable; a country-code change re-reads | 1, 6 | `test_backfill_equals_e164_every_row_idempotent`, `test_new_call_gets_normalised_number`, `test_country_code_change_renormalises`, `test_repeat_callers_equal_across_reports` |
| AV-3 / S9 | The backfill is a scheduler job with a commit per 500, resumable from a cursor, and the index is built at its end. Nothing runs in the lifespan or `run_migrations` | 1 | `test_caller_number_backfill_commits_per_batch_and_resumes`, `test_lifespan_does_not_backfill_caller_numbers`, `test_the_index_is_built_when_the_backfill_finishes_not_at_upgrade`, `test_a_restart_mid_batch_is_not_overwritten` |
| EX-18 / S6 | The number list is never serialised (a dump of a set list raises), saved in a template or queued as a background job | 3, 7 | `test_number_list_is_never_serialised`, `test_template_never_saves_number_list`, `test_number_list_download_never_becomes_a_background_job` |
| AV-8 / INJ-7 | List ≤ 5,000 numbers; bodies under `/api/reports` ≤ 1 MB, checked in the ASGI layer before the body is read (no length: 411); matched exactly on the indexed column, in IN chunks of ≤ 500 | 2, 3 | `test_number_list_over_cap_rejected`, `test_chunked_body_without_length_is_refused`, `test_number_list_uses_exact_chunked_in` |
| AV-8 / INJ-5 | Text filters are 2–100 characters, escaped with `_contains`, never on encrypted columns | 2 | `test_text_search_length_bounds`, `test_text_filters_match_the_call_log_and_escape_wildcards` |
| PDI-11 | Text filters give the call log's totals for the same search | 2 | `test_text_filters_match_the_call_log_and_escape_wildcards` |
| PDI-10 | The time-of-day window is DST-correct in the organisation's zone | 2 | `test_time_of_day_window_across_dst`, `test_offset_segments_split_at_the_clock_change` |
| PDI-12 | Period summary reads calls only. Periods before the retention cut-off read "Not kept", never 0 | 4 | `test_period_summary_marks_purged_periods` |
| PDI-2 / S6 / EX-12 / INJ-9 | `audit_filters` records text filters as `{field: true}` and the list as its count. No `reports.*` line holds a number or a name | 3 | `test_audit_filters_keeps_flags_and_counts_only`, `test_no_reports_audit_line_contains_number_or_name_filter` |
| S4 | Caller reports and number lists need one organisation | 3 | `test_caller_reports_and_lists_need_one_organisation` |
| S5 / EX-15 (masking) | Every number in the new reports follows "Caller numbers masked" | 6 | `test_masked_new_reports_never_show_a_full_number` |
| S5 / N1 / INJ-1/2/3 | The new reports go through Project 0's hardened exporters without error | 6 | `test_every_new_report_downloads_in_every_format` |
| S5 (enums) | `period_by` and `time_from`/`time_to` are fixed forms, never free text | 2 | `test_new_filters_refuse_bad_values` |
| INJ-4 | No raw SQL in the reports package (the time window uses `func` only) | 2 | `test_reports_package_never_imports_raw_sql` |
| AZ-11 (put_through) | Phase 1's Put through "By person" rule | — | Project 0. Staff dial-out reuses its rule |
| AV-9 | 30 runs a minute per person | — | Project 0. The new reports go through the same route |
| INJ-10 | Sheet names and bar labels | — | New table titles are fixed strings in code. Covered by Project 0's exporters and Project 5 |
| EX-10, PDI-1, PDI-14 | Export files and erasure | — | Project 2. This project writes no files |
| S2 | Background re-checks: `render_in` and each scheduled recipient re-run `registry.runnable`/`check` in the requester's or recipient's scope | 7 | `test_render_refused_when_requester_lost_calls_view`, `test_recipient_without_calls_view_is_skipped` |
| S3, S7, S8, S10 | Object lookups, new tables, mail, saved definitions | — | Not applicable: no new objects, tables or mail. `caller_e164` lives on the call row, so retention, caller erase and clear history remove it with the call |
| PDI-5b | Sorting by caller while masked | — | Project 0. Top callers has a fixed order and no sort |

## Known limits (accepted)

- A department-limited member sees a dial-out only when its call is in their departments (`in_scope`). Dial-out calls usually have no department, so such members often see none.
- The index build at the end of the backfill holds SQLite's write lock while it runs: a few seconds on a million calls. Calls saved meanwhile wait up to Project 0's `busy_timeout`.
- A country-code change re-reads every organisation's calls, not just that one's. Caller reports show "Preparing…" until it is done.
- The block list's "Calls blocked, all time" is the entry's lifetime counter, not the report's dates.
- Caller history matches one number exactly. Numbers merged into the same contact aren't added.
- A report request without `Content-Length` (a chunked body) is refused with 411. The page's `fetch` always sends a length.
- Caller name, company and reference sit in the page's address while the report is open, as the caller number already does since phase 1, so they reach browser history and, on a reload, the web server's access log. They are never saved in a template (Ruling 1).
- A background download of a caller report built while a country-code change is re-reading numbers may count a caller under both forms.

---

### Task 1: The caller number column, its backfill job and the ingest hook

**Files:**
- Create: `backend/services/caller_numbers.py`
- Modify: `backend/models/call_log.py:87-96`. Add the column after `after_hours` (line 89), and its index to `__table_args__` (lines 92-96).
- Modify: `backend/database.py:208-211`. Add `_ensure_column(conn, "call_logs", "caller_e164", "VARCHAR(16)")` in the Reports block. Don't add the index here.
- Modify: `backend/services/call_facts.py:35-45`. `fill_report_fields` also sets `caller_e164`. It already runs for saved calls (`call_service.py:191`) and blocked calls (`call_blocking.py:259`).
- Modify: `backend/services/call_service.py:195`. The opt-out check reuses `log.caller_e164` in place of a second `e164(...)`.
- Modify: `backend/routers/contacts.py:176-188`. When `country_code` is among the changes, call `caller_numbers.restart(db)` before the commit.
- Modify: `backend/main.py:87-88`. After the webhooks jobs, add `scheduler.add(Job("caller_numbers", lambda: caller_numbers.run(SessionLocal), every=caller_numbers.JOB_EVERY))`.
- Modify: `tests/report_helpers.py`. Add `numbers_ready(db)`.
- Test: `tests/test_caller_numbers.py` (new)

**Interfaces:**
- Consumes: `phone_numbers.e164(text, country_code) -> str | None` (phone_numbers.py:51), `SystemSetting` (key, JSON value), `Scheduler`/`Job` (scheduler.py:44-53).
- Produces:
  - `CallLog.caller_e164: Mapped[str | None] = mapped_column(String(16))`, with the comment `# The caller's number in E.164 with the organisation's country code; null: not a phone number (or not read yet).`
  - `Index("ix_call_logs_tenant_caller_e164", "tenant_id", "caller_e164")`
  - `caller_numbers.STATE_KEY = "caller_numbers_backfill"`. The value is `{"after_id": int, "done": bool, "generation": int}`. A missing row means not started.
  - `caller_numbers.BATCH = 500`, `caller_numbers.JOB_EVERY = timedelta(minutes=1)`
  - `normalise(caller_id: str | None, country_code: str | None) -> str | None`
  - `backfill_batch(db: Session, limit: int = BATCH) -> bool`. It returns True once finished.
  - `ready(db: Session) -> bool`
  - `restart(db: Session) -> None`. It adds 1 to `generation` and sets `after_id` to 0 and `done` to False. It doesn't commit.
  - `run(session_factory, budget_seconds: float = 10.0) -> bool`. This is the scheduler job.
  - `tests/report_helpers.numbers_ready(db) -> None`. It loops `backfill_batch` until True.

- [ ] **Step 1: Write the failing tests** in `tests/test_caller_numbers.py`. `_ingest_payload` is at `tests/test_internal_router.py:29`. `bluebay` is a second organisation (conftest). The CSRF header is the one `authenticate()` sets.
  ```python
  from datetime import datetime, timedelta

  from fastapi.testclient import TestClient
  from sqlalchemy import select, text
  from sqlalchemy.orm import Session, sessionmaker

  from backend.database import Base, get_engine, run_migrations
  from backend.models import CallLog, Disposition, SystemSetting
  from backend.schemas.call_log import CallLogIngest
  from backend.services import call_service, caller_numbers
  from backend.services.call_facts import fill_report_fields
  from tests.conftest import make_call_log, make_tenant
  from tests.test_internal_router import _ingest_payload

  CSRF = {"X-CSRF-Token": "test-csrf-token"}
  INDEX = "ix_call_logs_tenant_caller_e164"

  def finish(db, limit=caller_numbers.BATCH):
      while not caller_numbers.backfill_batch(db, limit=limit):
          pass

  def indexes(engine):
      with engine.connect() as conn:
          return {r[1] for r in conn.execute(text("PRAGMA index_list(call_logs)"))}

  def test_backfill_equals_e164_every_row_idempotent(db, tenant, bluebay):
      bluebay.country_code = "44"
      db.commit()
      calls = [make_call_log(db, tenant, caller_id=n) for n in
               ("0501234567", "+971 50 123 4567", "00971501234567", "anonymous", "201", "0", "+447700900123")]
      calls.append(make_call_log(db, bluebay, caller_id="07700900123"))
      finish(db, limit=2)
      db.expire_all()
      assert [c.caller_e164 for c in calls] == ["+971501234567"] * 3 + [None, None, None] + ["+447700900123"] * 2
      assert caller_numbers.ready(db) and caller_numbers.backfill_batch(db) is True  # a re-run changes nothing
      db.expire_all()
      assert calls[0].caller_e164 == "+971501234567"

  def test_caller_number_backfill_commits_per_batch_and_resumes(tmp_path):
      eng = get_engine(f"sqlite:///{tmp_path / 'k.db'}")  # a file, so the restart really is a new connection
      Base.metadata.create_all(eng)
      with Session(eng) as first:
          tenant = make_tenant(first)
          ids = [make_call_log(first, tenant, caller_id=f"05012345{i:02}").id for i in range(5)]
          assert caller_numbers.backfill_batch(first, limit=2) is False
      eng.dispose()
      with Session(eng) as fresh:  # a restart: only what was committed carries over
          assert fresh.get(SystemSetting, caller_numbers.STATE_KEY).value["after_id"] == ids[1]
          filled = fresh.scalars(select(CallLog.id).where(CallLog.caller_e164.is_not(None))).all()
          assert sorted(filled) == ids[:2]
          assert not caller_numbers.ready(fresh)
          finish(fresh, limit=2)
          assert caller_numbers.ready(fresh)
      eng.dispose()

  def test_the_index_is_built_when_the_backfill_finishes_not_at_upgrade(engine, db, tenant):
      with engine.begin() as conn:
          conn.execute(text(f"DROP INDEX IF EXISTS {INDEX}"))
          conn.execute(text("ALTER TABLE call_logs DROP COLUMN caller_e164"))
      run_migrations(engine)
      with engine.connect() as conn:
          assert "caller_e164" in {r[1] for r in conn.execute(text("PRAGMA table_info(call_logs)"))}
      assert INDEX not in indexes(engine)
      make_call_log(db, tenant)
      finish(db)
      assert INDEX in indexes(engine)

  def test_a_restart_mid_batch_is_not_overwritten(tmp_path, monkeypatch):
      """A country-code change that commits while a batch is being worked out wins: the batch rolls back."""
      eng = get_engine(f"sqlite:///{tmp_path / 'k.db'}")
      Base.metadata.create_all(eng)
      with Session(eng) as job, Session(eng) as web:
          make_call_log(job, make_tenant(job), caller_id="0501234567")
          real = caller_numbers.normalise
          def restart_meanwhile(*args):
              caller_numbers.restart(web)
              web.commit()
              return real(*args)
          monkeypatch.setattr(caller_numbers, "normalise", restart_meanwhile)
          assert caller_numbers.backfill_batch(job) is False
          job.expire_all()
          assert job.get(SystemSetting, caller_numbers.STATE_KEY).value == {"after_id": 0, "done": False, "generation": 1}
          assert job.scalar(select(CallLog.caller_e164)) is None
      eng.dispose()

  def test_new_call_gets_normalised_number(db, tenant):
      data = CallLogIngest.model_validate(_ingest_payload(caller_id="0501234567"))
      call, _ = call_service.ingest_call(db, tenant.id, data)
      assert call.caller_e164 == "+971501234567"
      blocked = CallLog(tenant_id=tenant.id, caller_id="anonymous", disposition=Disposition.blocked,
                        started_at=datetime(2026, 11, 20, 10), transfer_attempts=[])
      fill_report_fields(blocked, tenant)  # the blocked-call path (call_blocking.screen) uses the same hook
      assert blocked.caller_e164 is None

  def test_country_code_change_renormalises(db, tenant, admin_client):
      call = make_call_log(db, tenant, caller_id="07700900123")
      finish(db)
      db.expire_all()
      assert call.caller_e164 == "+9717700900123"
      url = f"/api/tenants/{tenant.id}/caller-settings"
      body = {**admin_client.get(url).json(), "country_code": "44"}
      assert admin_client.put(url, json=body, headers=CSRF).status_code == 200
      db.expire_all()
      assert not caller_numbers.ready(db)
      finish(db)
      db.expire_all()
      assert call.caller_e164 == "+447700900123"

  def test_lifespan_does_not_backfill_caller_numbers(engine, db, tenant, tmp_path, monkeypatch):
      from backend import main
      from backend.services.scheduler import Scheduler
      call = make_call_log(db, tenant, caller_id="0501234567")
      sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")
      async def no_run() -> bool:
          return True
      monkeypatch.setattr(sched, "start", no_run)
      monkeypatch.setattr(main, "scheduler", sched)
      monkeypatch.setattr(main, "engine", engine)
      monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
      with TestClient(main.create_app()):
          pass
      db.expire_all()
      assert call.caller_e164 is None and not caller_numbers.ready(db)
      assert {j.name: j for j in sched.jobs}["caller_numbers"].every == timedelta(minutes=1)
  ```
- [ ] **Step 2: Run the tests.** `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider tests/test_caller_numbers.py"`
  Expected: FAIL at collection with `ImportError: cannot import name 'caller_numbers'`.
- [ ] **Step 3: Implement.**
  - `normalise` is `e164(caller_id, country_code)`. Its docstring says it is the one form every report groups and matches on.
  - `backfill_batch(db, limit)`:
    1. Read the state. A missing row is added as `{"after_id": 0, "done": False, "generation": 0}` and **committed before anything else**, so a `restart()` from another session updates it rather than racing to insert it. If `done`, return True. Always assign a new dict to `SystemSetting.value`, because JSON columns don't track changes made in place.
    2. Read `CallLog.id, CallLog.caller_id, Tenant.country_code`, joined on the tenant, `WHERE CallLog.id > after_id ORDER BY CallLog.id LIMIT limit`. Read only these three columns, so nothing is decrypted.
    3. **No rows:** run `next(i for i in CallLog.__table__.indexes if i.name == INDEX).create(db.connection(), checkfirst=True)`. Then save `done=True` through the conditional update in step 5, commit, and return True.
    4. **Rows:** `db.execute(update(CallLog), [{"id": i, "caller_e164": normalise(c, cc)} for ...])`.
    5. Move the cursor with a conditional update in the same transaction: `update(SystemSetting).where(SystemSetting.key == STATE_KEY, func.json_extract(SystemSetting.value, "$.generation") == generation).values(value={...})`. If its `rowcount` is 0, a `restart()` committed meanwhile. Roll back and return False. Otherwise commit and return False.
  - `ready(db)`: the state row exists and `done` is true.
  - `restart(db)`: upsert the state with `generation + 1`, `after_id` 0 and `done` False.
  - `run(session_factory, budget_seconds)`: open one session. Loop `backfill_batch` until it returns True or `time.monotonic()` passes the budget. Return the last result. It is a sync job, so the scheduler holds one default-executor thread for at most about 10 s a minute.
  - In `fill_report_fields`, add `call.caller_e164 = caller_numbers.normalise(call.caller_id, tenant.country_code)`, and extend its docstring ("the five report facts").
  - Index in the model: add `Index("ix_call_logs_tenant_caller_e164", "tenant_id", "caller_e164")` to `__table_args__`.
- [ ] **Step 4: Run the tests.** The same command with `tests/test_caller_numbers.py tests/test_call_facts.py tests/test_returning_callers.py tests/test_call_blocking.py tests/test_scheduler.py tests/test_models.py`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/caller_numbers.py backend/models/call_log.py backend/database.py backend/services/call_facts.py backend/services/call_service.py backend/routers/contacts.py backend/main.py tests/report_helpers.py tests/test_caller_numbers.py
  git commit -m "feat(reports): a standard caller number on every call, filled for old calls in batches

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: The new filters: fields, WHERE clauses and chips

**Files:**
- Modify: `backend/schemas/reports.py:23-70` (`ReportFilters`) and `:140-154` (`ReportResult.preparing`).
- Modify: `backend/services/reports/filters.py:151-197` (`_clauses`, `report_query`) and `:212-253` (`filter_chips`). Add `offset_segments`.
- Modify every `report_query(` call site to pass `zone=ctx.time_zone`: `call_detail.py:100,105`, `department_summary.py:165,182`, `messages.py:53,57`, `put_through.py:75`, and in `tests/test_report_filters.py` the `ids` helper (:44-45) and `test_only_the_columns_asked_for_are_selected` (:180), both with `zone="UTC"`.
- Test: `tests/test_report_filters.py` (extend)

**Interfaces:**
- Consumes: `call_service._contains(value) -> str` (call_service.py:59-61); `local_time.zone(name)`.
- Produces:
  - New `ReportFilters` fields:
    ```python
    TextFilter = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=100)]
    caller_name: TextFilter | None = None
    caller_company: TextFilter | None = None
    caller_reference: TextFilter | None = None
    min_wait_seconds: Seconds | None = None
    max_wait_seconds: Seconds | None = None
    TimeOfDay = Annotated[str, StringConstraints(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")]
    time_from: TimeOfDay | None = None
    time_to: TimeOfDay | None = None
    number_list: Annotated[list[Annotated[str, StringConstraints(max_length=64)]], Field(max_length=MAX_NUMBERS, exclude=True)] = []
    period_by: Literal["day", "week", "month"] = "day"
    ```
    with `MAX_NUMBERS = 5_000`. Blank text becomes None through `@field_validator("caller_name", "caller_company", "caller_reference", mode="before")`, which strips and returns None for empty. It must run before `StringConstraints(min_length=2)`; the after-validator `_blank_number_is_none` would run too late.
  - Validation messages: `The longest wait can't be shorter than the shortest.` · `Choose the end time too.` · `Choose the start time too.` · `Choose a different end time.` · `A list can have up to 5,000 numbers.`
  - `ReportResult.preparing: bool = False`
  - `report_query(scope, filters, start, end, columns, *, zone: str, where: Sequence[ColumnElement[bool]] = ()) -> Select`
  - `offset_segments(start: datetime, end: datetime, tz: ZoneInfo) -> list[tuple[datetime, datetime, int]]`, as naive UTC `[seg_start, seg_end)` pairs with the zone's UTC offset in minutes.
  - `NUMBER_CHUNK = 500`
  - `wait_text(f) -> str | None` and `time_text(f) -> str | None`: the chip words.

- [ ] **Step 1: Write the failing tests** at the end of `tests/test_report_filters.py`. The `calls` fixture and `ids()` are at lines 22-45; `report_call` is from `tests/report_helpers.py`.
  ```python
  import ast
  from pathlib import Path
  from zoneinfo import ZoneInfo
  from backend.services.call_service import CallLogFilters, list_call_logs
  from backend.services.reports.filters import NUMBER_CHUNK, offset_segments

  def ids_in(db, scope, filters, start, end, zone):
      return set(db.scalars(report_query(scope, filters, start, end, [CallLog.id], zone=zone)))

  def test_new_filters_refuse_bad_values():
      for bad in ({"caller_name": "a"}, {"caller_company": "x" * 101}, {"time_from": "24:00", "time_to": "01:00"},
                  {"time_from": "9:00", "time_to": "10:00"}, {"time_from": "09:00"}, {"time_to": "09:00"},
                  {"time_from": "09:00", "time_to": "09:00"}, {"period_by": "year"},
                  {"min_wait_seconds": 60, "max_wait_seconds": 10}, {"number_list": ["1"] * 5001}):
          with pytest.raises(ValidationError):
              ReportFilters(**bad)
      assert ReportFilters(caller_name="  ").caller_name is None

  def test_text_search_length_bounds():
      assert ReportFilters(caller_name="Sa").caller_name == "Sa"
      assert ReportFilters(caller_reference="x" * 100).caller_reference == "x" * 100

  def test_text_filters_match_the_call_log_and_escape_wildcards(db, owner, tenant):
      for name, company, ref in (("Sam 50% Ltd", "A_B", "INV-10"), ("Samuel", "AxB", "inv-1099"), ("Ann", None, None)):
          report_call(db, tenant, caller_name=name, caller_company=company, reference_number=ref)
      scope = scope_for(db, owner, tenant)
      for report, log in ((dict(caller_name="50%"), dict(caller_name="50%")), (dict(caller_company="A_B"), dict(caller_company="A_B")),
                          (dict(caller_reference="INV-10"), dict(reference_number="INV-10")), (dict(caller_name="sam"), dict(caller_name="sam"))):
          _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24), **log), 1, 1)
          assert len(ids_in(db, scope, ReportFilters(**report), START, END, "UTC")) == listed
      assert len(ids_in(db, scope, ReportFilters(caller_name="50%"), START, END, "UTC")) == 1  # % is a character
      assert len(ids_in(db, scope, ReportFilters(caller_company="A_B"), START, END, "UTC")) == 1  # _ is a character
      assert len(ids_in(db, scope, ReportFilters(caller_reference="INV-10"), START, END, "UTC")) == 2  # contains

  def test_wait_range(db, owner, tenant):
      waits = {w: report_call(db, tenant, transfer_wait_seconds=w).id for w in (5, 30, 90)}
      report_call(db, tenant)  # never waited: no wait filter matches it
      scope = scope_for(db, owner, tenant)
      assert ids_in(db, scope, ReportFilters(min_wait_seconds=10, max_wait_seconds=60), START, END, "UTC") == {waits[30]}
      assert ids_in(db, scope, ReportFilters(min_wait_seconds=30), START, END, "UTC") == {waits[30], waits[90]}

  def test_offset_segments_split_at_the_clock_change():
      london = ZoneInfo("Europe/London")  # BST ends 01:00 UTC on Sun 25 Oct 2026
      assert offset_segments(datetime(2026, 10, 23, 23), datetime(2026, 10, 27), london) == [
          (datetime(2026, 10, 23, 23), datetime(2026, 10, 25, 1), 60), (datetime(2026, 10, 25, 1), datetime(2026, 10, 27), 0)]
      assert offset_segments(datetime(2026, 11, 1), datetime(2026, 11, 8), ZoneInfo("Asia/Dubai")) == [
          (datetime(2026, 11, 1), datetime(2026, 11, 8), 240)]

  def test_time_of_day_window_across_dst(db, owner, tenant):
      at = lambda *t: report_call(db, tenant, started_at=datetime(*t)).id
      inside = {at(2026, 10, 24, 8, 30), at(2026, 10, 26, 9, 30)}  # 09:30 BST, 09:30 GMT
      at(2026, 10, 24, 9, 30), at(2026, 10, 26, 8, 30)  # 10:30 BST, 08:30 GMT: outside
      f = ReportFilters(range="custom", date_from=date(2026, 10, 24), date_to=date(2026, 10, 26), time_from="09:00", time_to="10:00")
      p = resolve_period(f, "Europe/London", date(2026, 10, 27))
      assert ids_in(db, scope_for(db, owner, tenant), f, p.start, p.end, "Europe/London") == inside

  def test_overnight_window(db, owner, tenant):
      at = lambda h, m=0: report_call(db, tenant, started_at=datetime(2026, 11, 20, h, m)).id
      inside = {at(23, 30), at(1, 30)}
      at(12), at(6)  # 06:00 is the end: not included
      f = ReportFilters(time_from="22:00", time_to="06:00")
      assert ids_in(db, scope_for(db, owner, tenant), f, START, END, "UTC") == inside

  def test_number_list_uses_exact_chunked_in(db, owner, tenant):
      numbers = [f"+97150{i:07}" for i in range(1_200)]
      query = report_query(scope_for(db, owner, tenant), ReportFilters(number_list=numbers), START, END, [CallLog.id],
                           zone="UTC")
      sql = str(query.compile(compile_kwargs={"literal_binds": True}))
      assert NUMBER_CHUNK == 500 and sql.count("caller_e164 IN") == 3  # 500 + 500 + 200: no IN holds more than 500
      assert "LIKE" not in sql.split("WHERE", 1)[1]  # exact matches on the indexed column, never a pattern

  def test_every_new_chip_in_order():
      assert chips(caller_name="Sam", caller_company="Globex", caller_reference="INV-10", min_wait_seconds=10,
                   max_wait_seconds=60, time_from="22:00", time_to="06:00", number_list=["+971501234567"]) == [
          "Date: last 7 days", "Time of day: 22:00–06:00", "Departments: all (2)", "Person: any",
          "Caller numbers: list of 1", "Caller name contains Sam", "Company contains Globex",
          "Reference contains INV-10", "Excludes test calls", "Wait: 0:10–1:00"]
      assert "Wait: at least 0:10" in chips(min_wait_seconds=10) and "Wait: at most 1:00" in chips(max_wait_seconds=60)
      assert not [c for c in chips(period_by="week") if c.startswith("Totals by")]  # Period summary adds its own

  RAW = {"text", "literal_column", "exec_driver_sql"}

  def test_reports_package_never_imports_raw_sql():
      for path in Path("backend/services/reports").rglob("*.py"):
          for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
              if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
                  assert not RAW & {a.name for a in node.names}, path
              if isinstance(node, ast.Import):  # `import sqlalchemy as sa` and then sa.text(...)
                  assert not [a for a in node.names if a.name.startswith("sqlalchemy")], path
              assert not (isinstance(node, ast.Attribute) and node.attr in RAW), (path, node.attr)
              # `text` is a common local name (exporters.py); the other two never are
              assert not (isinstance(node, ast.Name) and node.id in RAW - {"text"}), (path, node.id)
  ```
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_report_filters.py`
  Expected: FAIL with `ValidationError` on unknown fields (`extra="forbid"`) and `ImportError` for `offset_segments`.
- [ ] **Step 3: Implement.**
  - `ReportFilters`: add the fields. In `_can_be_shown`, check that both times or neither are given, that they differ, and that the waits are in order (messages in Interfaces). A `number_list` over `MAX_NUMBERS` raises `A list can have up to 5,000 numbers.` through a `field_validator(mode="before")`, so the message is the same whatever Pydantic says. The `number_list` docstring line: `# For one run only: excluded from every dump, so it is never saved, queued or logged (design S6, EX-18).`
  - `_clauses(filters)` adds, after the call-length clauses:
    - `caller_name`, `caller_company` and `caller_reference` (on `CallLog.reference_number`): `column.ilike(_contains(value), escape="\\")`. Import `_contains` from `call_service`. The call log's own search is that same function.
    - The waits: `CallLog.transfer_wait_seconds >= / <=`.
    - `number_list`: when non-empty, `or_(*(CallLog.caller_e164.in_(chunk) for chunk in chunks of NUMBER_CHUNK))`. The router (Task 3) has already normalised it.
  - `report_query` passes `zone` and `start, end` to `_time_clause(filters, start, end, tz)` when a window is set, then appends `*where`.
  - `_time_clause`:
    ```python
    minute = cast(func.strftime("%H", CallLog.started_at), Integer) * 60 + cast(func.strftime("%M", CallLog.started_at), Integer)
    lo, hi = _minutes(filters.time_from), _minutes(filters.time_to)
    parts = []
    for seg_start, seg_end, offset in offset_segments(start, end, tz):
        local = (minute + offset + 1440) % 1440
        inside = and_(local >= lo, local < hi) if lo < hi else or_(local >= lo, local < hi)  # past midnight
        parts.append(and_(CallLog.started_at >= seg_start, CallLog.started_at < seg_end, inside))
    return or_(*parts)
    ```
  - `offset_segments`: find each offset change by stepping hourly from `start` and bisecting to the minute where the offset differs.
  - `filter_chips`: insert the new chips at the places the Chip wording table gives. `wait_text` mirrors `_call_length`. The list chip is `f"Caller numbers: list of {number_text(len(filters.number_list))}"`. `period_by` is never a chip here: Period summary inserts it itself (Task 4).
  - Pass `zone=ctx.time_zone` at every call site listed under Files. Behaviour doesn't change.
- [ ] **Step 4: Run the tests.** `... tests/test_report_filters.py tests/test_report_builders.py tests/test_report_department_summary.py tests/test_reports_router.py tests/test_call_logs_router.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/reports.py backend/services/reports/filters.py backend/services/reports/call_detail.py backend/services/reports/department_summary.py backend/services/reports/messages.py backend/services/reports/put_through.py tests/test_report_filters.py
  git commit -m "feat(reports): filters for caller name, company and reference, wait, time of day and a number list

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: Running reports with the new rules: who may run them, the number list, "Preparing", and the audit

**Files:**
- Modify: `backend/services/reports/registry.py:32-37`. `ReportDef` gains `needs`, `callers` and `needs_number`. Add `Refused`, `runnable`, `check`, `waits` and `preparing`.
- Modify: `backend/schemas/reports.py`. The `number_list` serializer guard.
- Modify: `backend/routers/reports.py:92-167`, Project 0's version (`_report`, `_scoped`, `catalog`, `run_report`, `export_report`).
- Modify: `backend/services/reports/audit.py` (Project 0's `audit_filters`)
- Modify: `backend/services/caller_numbers.py`. Add `normalise_list`.
- Create: `backend/middleware/body_limit.py`. Modify: `backend/main.py` (`create_app`, beside the other `add_middleware` calls, :109-112).
- Modify: Project 1's `backend/routers/report_templates.py` (create and patch) and `backend/services/reports/templates.py` (`NOT_SAVED`).
- Test: `tests/test_reports_router.py` (extend)

**Interfaces:**
- Consumes: `caller_numbers.ready`, `caller_numbers.normalise` (Task 1); `ReportResult.preparing`, `ReportFilters.number_list` (Task 2); `audit_service.record_in`; `caller_data.caller_ref(tenant_id, number)` (caller_data.py:72).
- Produces:
  - `ReportDef(key, title, description, build, needs: Cap | None = None, callers: bool = False, needs_number: bool = False)`
  - `registry.Refused(Exception)` with `status: int` and `detail: str`. Routes turn it into `HTTPException(status, detail)`.
  - `registry.runnable(report: ReportDef, scope: OrgScope) -> bool`: `report.needs is None or scope.can(report.needs)`.
  - `registry.check(report, filters, scope, *, queued: bool = False) -> ReportFilters`. It raises `Refused`, or returns the filters with the scope's tenant id and the normalised list (Step 3).
  - `registry.waits(db, report, filters) -> bool`: `(report.callers or bool(filters.number_list)) and not caller_numbers.ready(db)`.
  - `registry.preparing(report: ReportDef, filters: ReportFilters, ctx: ReportContext) -> ReportResult`. It returns the header and chips, `tables=[]` and `preparing=True`.
  - `caller_numbers.normalise_list(numbers: Sequence[str], country_code: str) -> list[str]`. It normalises each number, drops those that aren't numbers, and dedupes in first-seen order.
  - Registry constants: `ONE_ORGANISATION = "Choose one organisation for this report."`; `ONE_ORGANISATION_LIST = "Choose one organisation to use a list of caller numbers."`; `NOTHING_READABLE = "None of these are phone numbers."`; `NEED_NUMBER = "Enter the caller's phone number."`; `PREPARING = "Caller numbers are still being prepared. Try again in a few minutes."`; `LIST_TOO_BIG_TO_QUEUE = "A download with a list of caller numbers can be up to 5,000 rows. Choose fewer dates or numbers."`
  - `body_limit.BodyLimit(app, *, prefix="/api/reports", max_bytes=1_048_576)`, a pure ASGI middleware. `BODY_TOO_BIG = "A list of caller numbers can be up to 1 MB."`; `LENGTH_REQUIRED = "Send the request with its length."`
  - `audit_filters` adds these entries: `caller_name`, `caller_company` and `caller_reference` → `True`; `number_list` → `len(list)` (only when non-empty); `min_wait_seconds`, `max_wait_seconds`, `time_from`, `time_to` and `period_by` (when not the default) → their values.

- [ ] **Step 1: Write the failing tests** at the end of `tests/test_reports_router.py`. `run`, `export`, `CSRF` and `DAY` are at lines 15-16, 52-53 and 135-137. `custom_role` is at `tests/test_roles.py:24`. `numbers_ready` is from Task 1. Task 6 registers `top_callers` and `caller_history`. Until then, these tests use a temporary `ReportDef` registered with `monkeypatch.setitem(REPORTS, ...)`, made by the fixture `caller_report` below:
  ```python
  from pydantic_core import PydanticSerializationError

  from backend.models import AuditEvent, CallLog, ReportTemplate
  from backend.permissions import Cap
  from backend.schemas.reports import ReportFilters, ReportRequest, ReportResult
  from backend.services.reports.audit import audit_filters
  from backend.services.reports.registry import REPORTS, ReportDef
  from tests.report_helpers import numbers_ready
  from tests.test_roles import custom_role

  @pytest.fixture
  def caller_report(monkeypatch):
      """A report that needs calls.view and caller numbers, until Task 6 adds the real ones."""
      def build(db, scope, req, ctx):
          return REPORTS["call_detail"].build(db, scope, req, ctx).model_copy(update={"key": "callers_test"})
      monkeypatch.setitem(REPORTS, "callers_test", ReportDef("callers_test", "T", "T", build,
                                                             needs=Cap.CALLS_VIEW, callers=True))
      return "callers_test"

  def test_number_list_is_never_serialised():
      f = ReportFilters(number_list=["0501234567"])
      assert f.number_list == ["0501234567"]
      for dump in (f.model_dump, f.model_dump_json, lambda: ReportRequest(filters=f).model_dump_json(),
                   lambda: f.model_copy(update={"range": "today"}).model_dump(mode="json")):
          with pytest.raises(PydanticSerializationError):  # fails closed: never written, never silently dropped
              dump()
      assert "number_list" not in ReportFilters().model_dump() and "number_list" not in ReportFilters().model_dump_json()

  def test_reports_needing_caller_numbers_wait_for_the_backfill(owner_client, db, calls, caller_report):
      body = run(owner_client, caller_report).json()
      assert body["preparing"] is True and body["tables"] == [] and body["chips"][0] == "Date: 20 Oct 2026"
      assert run(owner_client, "call_detail", filters={**DAY, "number_list": ["+15550001111"]}).json()["preparing"] is True
      resp = owner_client.post(f"/api/reports/{caller_report}/export", json={"filters": DAY, "format": "csv"}, headers=CSRF)
      assert (resp.status_code, resp.json()["detail"]) == (409, "Caller numbers are still being prepared. Try again in a few minutes.")
      numbers_ready(db)
      assert run(owner_client, caller_report).json()["preparing"] is False

  def test_the_number_list_matches_exactly_after_normalising(owner_client, db, tenant, calls):
      numbers_ready(db)
      filters = {**DAY, "number_list": ["Phone", "+1 555 000 1111", "+15550001111", ""]}
      assert run(owner_client, filters=filters).json()["tables"][0]["total_rows"] == 1

  def test_a_list_of_nothing_readable_is_refused_not_widened(owner_client, db, calls):
      numbers_ready(db)
      resp = run(owner_client, filters={**DAY, "number_list": ["Phone", "anonymous", "201"]})
      assert (resp.status_code, resp.json()["detail"]) == (422, "None of these are phone numbers.")

  def test_number_list_over_cap_rejected(owner_client):
      assert run(owner_client, filters={**DAY, "number_list": ["+971501234567"] * 5_001}).status_code == 422
      big = '{"filters": {"number_list": ["' + "1" * 1_048_600 + '"]}}'
      resp = owner_client.post("/api/reports/call_detail", content=big,
                               headers={**CSRF, "Content-Type": "application/json"})
      assert (resp.status_code, resp.json()["detail"]) == (413, "A list of caller numbers can be up to 1 MB.")

  def test_chunked_body_without_length_is_refused(owner_client):
      for url in ("/api/reports/call_detail", "/api/reports/call_detail/export", "/api/reports/templates"):
          chunks = iter([b'{"filters": {"number_list": ["', b"1" * 1_048_600, b'"]}}'])  # no Content-Length: chunked
          resp = owner_client.post(url, content=chunks, headers={**CSRF, "Content-Type": "application/json"})
          assert (resp.status_code, resp.json()["detail"]) == (411, "Send the request with its length."), url

  def test_caller_reports_and_lists_need_one_organisation(super_admin_client, db, calls, caller_report):
      numbers_ready(db)
      resp = run(super_admin_client, caller_report)
      assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation for this report.")
      resp = run(super_admin_client, filters={**DAY, "number_list": ["+15550001111"]})
      assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation to use a list of caller numbers.")

  def test_caller_reports_need_calls_view(app, db, tenant, calls, caller_report):
      viewer = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Report reader", Cap.REPORTS_VIEW))
      reader = authenticate(TestClient(app), viewer)
      assert caller_report not in [r["key"] for r in reader.get("/api/reports").json()["reports"]]
      assert run(reader, caller_report).status_code == 404
      assert run(reader, "call_detail").status_code == 200
      reader_role = custom_role(db, tenant, "Report downloader", Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT)
      downloader = authenticate(TestClient(app), make_member(db, tenant, "dl@test.com", reader_role))
      resp = downloader.post(f"/api/reports/{caller_report}/export", json={"filters": DAY, "format": "csv"}, headers=CSRF)
      assert (resp.status_code, resp.json()["detail"]) == (404, "Report not found")

  def test_audit_filters_keeps_flags_and_counts_only():
      f = ReportFilters(caller_name="Sam Smith", caller_company="Globex", caller_reference="INV-10",
                        number_list=["+971501234567", "+971501234568"], min_wait_seconds=10, time_from="09:00",
                        time_to="12:00", caller_number="+971501234567")
      kept = audit_filters(f)
      assert {k: kept[k] for k in ("caller_name", "caller_company", "caller_reference", "number_list")} == {
          "caller_name": True, "caller_company": True, "caller_reference": True, "number_list": 2}
      assert (kept["min_wait_seconds"], kept["time_from"], kept["time_to"]) == (10, "09:00", "12:00")
      assert "Sam" not in str(kept) and "1234567" not in str(kept)

  def test_no_reports_audit_line_contains_number_or_name_filter(owner_client, db, calls):
      numbers_ready(db)
      assert export(owner_client, "csv", caller_name="John Smith", caller_number="+15550001111",
                    number_list=["+15550001111"]).status_code == 200
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
      assert lines and not any(s in str(e.details) for e in lines for s in ("John", "Smith", "5550001111"))

  def test_template_never_saves_number_list(owner_client, db):
      """Project 1's save route: whatever the body's filters hold, the stored template has no list."""
      resp = owner_client.post("/api/reports/templates", headers=CSRF, json={
          "name": "T", "report_key": "call_detail", "filters": {"range": "today", "number_list": ["+971501234567"]}})
      assert resp.status_code == 201
      (template,) = db.scalars(select(ReportTemplate)).all()
      assert "number_list" not in template.filters and template.filters.get("range") == "today"

  TEXT = {"caller_name": "Sam Lee", "caller_company": "Globex", "caller_reference": "INV-10"}

  def test_template_never_saves_text_filters(owner_client, db):
      """Ruling 1: not on create or change, so nothing shares, clones or outlives them."""
      resp = owner_client.post("/api/reports/templates", headers=CSRF, json={
          "name": "T", "report_key": "call_detail", "filters": {"range": "today", **TEXT}})
      assert resp.status_code == 201
      tid = resp.json()["id"]
      assert owner_client.patch(f"/api/reports/templates/{tid}", headers=CSRF, json={
          "version": resp.json()["version"], "filters": {"range": "today", **TEXT}}).status_code == 200
      (template,) = db.scalars(select(ReportTemplate)).all()
      db.refresh(template)
      assert not set(TEXT) & set(template.filters) and "Sam" not in str(template.filters)
  ```
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_reports_router.py`
  Expected: FAIL. `ReportDef` doesn't take `needs`, there is no `preparing` handling, and `audit_filters` drops the new fields.
- [ ] **Step 3: Implement.**
  - **The serializer guard** on `ReportFilters`: `@model_serializer(mode="wrap")` raises `ValueError("A list of caller numbers is never saved, queued or logged.")` when `self.number_list` is non-empty, else returns `handler(self)`. Pydantic surfaces it as `PydanticSerializationError`.
  - `registry.runnable` and `registry.check`. `check` does, in order:
    1. `Refused(404, REPORT_NOT_FOUND)` unless `runnable(report, scope)`.
    2. Set the tenant id, as `_scoped` does.
    3. When `filters.number_list` is set: `Refused(422, ONE_ORGANISATION_LIST)` if `scope.tenant is None`; `Refused(422, LIST_TOO_BIG_TO_QUEUE)` if `queued`. Otherwise `normalise_list(..., scope.tenant.country_code)`. If that leaves nothing, `Refused(422, NOTHING_READABLE)`; else put the normalised list on the filters with `model_copy`.
    4. When `report.callers` is set and `scope.tenant is None`: `Refused(422, ONE_ORGANISATION)`.
    5. When `report.needs_number` is set and `normalise(filters.caller_number, scope.tenant.country_code) is None`: `Refused(422, NEED_NUMBER)`.
  - Router: `_report(key, scope)` answers 404 when the key is unknown or `not registry.runnable(report, scope)`. `catalog` lists only the reports `_report` lets through. `_checked(report, filters, scope)` calls `registry.check` and turns `Refused` into `HTTPException`; it replaces the bare `_scoped` call in `run_report` and `export_report`. `run_report` returns `registry.preparing(...)` when `registry.waits(...)`; `export_report` answers 409 `PREPARING`.
  - `BodyLimit`: for `POST`, `PUT` and `PATCH` whose path starts with the prefix, answer 413 `BODY_TOO_BIG` when `content-length` is over `max_bytes`, and 411 `LENGTH_REQUIRED` when there is none (a chunked body), before the app reads a byte. Uvicorn (h11) never passes more bytes than the declared length, so this bounds the body. The JSON reply is `{"detail": ...}`, as FastAPI's. Add it in `create_app` after `CSRFMiddleware`, so it runs first. It covers Project 1's template routes too.
  - `registry.preparing` builds the header with `report_header(f, resolve_period(f, ctx.time_zone, ctx.today), ctx)`, where `f` is `scoped_filters(...)` with the same arguments the builders use, so the chips stay in scope. Title and subtitle are the report's title and description.
  - `audit_filters`: dump `filters.model_copy(update={"number_list": []})` (the guard would raise otherwise), then add the allowlist entries in Interfaces. `number_list` is read from the attribute.
  - **Project 1's template save** (`backend/routers/report_templates.py`, create and patch): before the filters are stored, call `registry.check(REPORTS[body.report_key], filters, scope)` (Refused → its status; this also refuses a caller report in the all-organisations view and one the saver may not run), then store `filters.model_copy(update={"number_list": [], "caller_name": None, "caller_company": None, "caller_reference": None})` (Ruling 1). Put the field names in `templates.NOT_SAVED`. Task 7 adds the run and export.
- [ ] **Step 4: Run the tests.** `... tests/test_reports_router.py tests/test_report_filters.py tests/test_report_templates_router.py tests/test_permission_matrix.py tests/test_audit.py`
  Expected: all pass except the 2 known agent-office matrix cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/reports.py backend/services/reports/registry.py backend/routers/reports.py backend/routers/report_templates.py backend/services/reports/templates.py backend/services/reports/audit.py backend/services/caller_numbers.py backend/middleware/body_limit.py backend/main.py tests/test_reports_router.py
  git commit -m "feat(reports): who may run a report, one-run number lists, and Preparing caller numbers

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: Period summary and Peak hours

**Files:**
- Create: `backend/services/reports/period_summary.py`, `backend/services/reports/peak_hours.py`
- Modify: `backend/services/reports/department_summary.py:48,150-157`. Move `WEEKDAYS` and `_heatmap` to `filters.py` as `WEEKDAYS` and `weekday_hour_heatmap(slots, title="Peak hours") -> Heatmap | None`, and import them back. Behaviour doesn't change.
- Modify: `backend/services/reports/registry.py:41-49`. Register both, after `call_detail`.
- Test: `tests/test_report_more.py` (new; Tasks 4–6 share it)

**Interfaces:**
- Consumes: `report_query(..., zone=)`, `scoped_filters`, `resolve_period`, `compared_with`, `change_note`, `report_header`, `local_slot` (call_tally.py:28), `Tenant.retention_days`.
- Produces:
  - `build_period_summary(db, scope, req, ctx) -> ReportResult`, with key `period_summary` and subtitle `Calls by day` / `Calls by week` / `Calls by month`.
    - Table `periods`, titled `By day` / `By week` / `By month`. Columns: `period` "Period" text, `total` "Calls", `completed` "Answered by Keeva", `transferred` "Put through", `voicemail` "Messages", `abandoned` "Abandoned", `blocked` "Blocked" (ints), `average_seconds` "Average length" duration, `change` "Change" text.
    - Total row `{"period": "Total", ...}` over the kept periods.
    - Bars `Outcomes by day|week|month`, with phase 1's five outcome series, for kept periods only.
    - Chips: `Totals by {period_by}` inserted at index 1.
  - `NOT_KEPT = "Not kept"`
  - `buckets(first: date, last: date, by: str) -> list[tuple[date, date]]`: calendar days, ISO weeks (Mon–Sun) or months, cut to `[first, last]`.
  - `bucket_label(first, last, by) -> str`: a day is `_day(first)` ("24 Nov 2026"); a week is `_period_label(first, last)` ("18–22 Nov 2026"); a month is `"Nov 2026"`, or `_period_label` when cut.
  - `retention_cutoff(db, scope) -> datetime | None`: now minus `retention_days` for the scope's organisation, as naive UTC. For all organisations, the latest such cut-off of any of them. None when no retention is set. "Now" is `local_time._now()`, as `resolve_period` reads it, so tests can freeze it. Not `utcnow()`.
  - `build_peak_hours(db, scope, req, ctx) -> ReportResult`, with key `peak_hours` and subtitle `Calls by weekday and hour`. Heatmap `Peak hours` (as the department summary's). Table `hours`, titled `By hour`. Columns: `hour` "Hour" text ("09:00"), `mon`…`sun` labelled "Mon"…"Sun" (ints), `total` "Calls". One row per hour from the first to the last with calls, and a total row `{"hour": "Total", ...}`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_more.py`:
  ```python
  from datetime import date, datetime

  import pytest

  from backend.models import Disposition
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.reports.registry import REPORTS
  from tests.report_helpers import NOW, context, freeze, numbers_ready, report_call, scope_for

  @pytest.fixture(autouse=True)
  def _frozen(monkeypatch):
      freeze(monkeypatch)  # Tue 24 Nov 2026, 08:00 UTC

  def run(db, scope, key, ctx=None, page=1, **filters):
      return REPORTS[key].build(db, scope, ReportRequest(filters=ReportFilters(**filters), page=page), ctx or context())

  def rows(result, i=0):
      return {r[next(iter(r))]: r for r in result.tables[i].rows}

  def test_period_summary_by_day_counts_outcomes_and_compares_with_the_day_before(db, owner, tenant):
      for day, outcome in ((19, Disposition.completed), (20, Disposition.completed), (20, Disposition.voicemail), (17, Disposition.completed)):
          report_call(db, tenant, started_at=datetime(2026, 11, day, 10), disposition=outcome)
      result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom",
                   date_from=date(2026, 11, 19), date_to=date(2026, 11, 20))
      by = rows(result)
      assert [r["period"] for r in result.tables[0].rows] == ["19 Nov 2026", "20 Nov 2026"]
      assert (by["20 Nov 2026"]["total"], by["20 Nov 2026"]["voicemail"]) == (2, 1)
      assert by["19 Nov 2026"]["change"] == "↑ 1 call on the day before"  # the 18th had none; the 17th isn't read
      assert by["20 Nov 2026"]["change"] == "↑ 1 call on the day before"
      assert result.tables[0].total["total"] == 3 and result.chips[1] == "Totals by day"

  def test_period_summary_weeks_are_cut_at_the_dates_and_compare_like_for_like(db, owner, tenant):
      report_call(db, tenant, started_at=datetime(2026, 11, 11, 10))  # before any span read
      report_call(db, tenant, started_at=datetime(2026, 11, 16, 10))  # in 13–17 Nov, the 5 days before 18–22 Nov
      report_call(db, tenant, started_at=datetime(2026, 11, 18, 10))
      report_call(db, tenant, started_at=datetime(2026, 11, 24, 7))  # today, before 08:00
      result = run(db, scope_for(db, owner, tenant), "period_summary", range="custom", date_from=date(2026, 11, 18),
                   date_to=date(2026, 11, 24), period_by="week")
      assert [r["period"] for r in result.tables[0].rows] == ["18–22 Nov 2026", "23–24 Nov 2026"]
      assert result.tables[0].rows[0]["change"] == "Same as the 5 days before"  # 1 call against 1 (the 16th)
      # 23–24 Nov runs to today: compared with 21 Nov 00:00 – 22 Nov 08:00, which had none.
      assert result.tables[0].rows[1]["change"] == "↑ 1 call on the 2 days before by this time"
      assert result.subtitle == "Calls by week" and result.tables[0].title == "By week"

  def test_period_summary_marks_purged_periods(db, owner, tenant):
      tenant.retention_days = 3  # cut-off: 21 Nov 08:00 UTC
      db.commit()
      report_call(db, tenant, started_at=datetime(2026, 11, 22, 10))
      result = run(db, scope_for(db, owner, tenant), "period_summary")  # last 7 days, by day
      by = rows(result)
      assert all(by[d]["total"] is None and by[d]["change"] == "Not kept"
                 for d in ("18 Nov 2026", "19 Nov 2026", "20 Nov 2026", "21 Nov 2026"))  # 21st starts before the cut-off
      assert by["22 Nov 2026"]["total"] == 1 and by["22 Nov 2026"]["change"] is None  # compared with a day not kept
      assert (by["23 Nov 2026"]["total"], by["23 Nov 2026"]["change"]) == (0, "↓ 1 call on the day before")  # a real 0
      assert result.tables[0].total["total"] == 1

  def test_peak_hours_counts_by_local_weekday_and_hour(db, owner, tenant):
      report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 30))  # Fri 10:30 in Dubai
      report_call(db, tenant, started_at=datetime(2026, 11, 20, 6, 45))
      report_call(db, tenant, started_at=datetime(2026, 11, 23, 5, 0))  # Mon 09:00 in Dubai
      result = run(db, scope_for(db, owner, tenant), "peak_hours", ctx=context(time_zone="Asia/Dubai"))
      by = rows(result)
      assert list(by) == ["09:00", "10:00"] and (by["10:00"]["fri"], by["09:00"]["mon"]) == (2, 1)
      assert result.tables[0].total == {"hour": "Total", "mon": 1, "tue": 0, "wed": 0, "thu": 0, "fri": 2, "sat": 0,
                                        "sun": 0, "total": 3}
      assert result.heatmap.columns == ["09:00", "10:00"] and result.heatmap.values[4] == [0, 2]
  ```
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_report_more.py`
  Expected: FAIL with `KeyError: 'period_summary'`.
- [ ] **Step 3: Implement.**
  - **Period summary:**
    1. Get `f` and `period` as every builder does.
    2. Make each bucket's own period with `resolve_period(f.model_copy(update={"range": "custom", "date_from": b0, "date_to": b1}), ctx.time_zone, ctx.today)`. This gives its UTC bounds, its comparison span and `compared_with` text.
    3. Run **one** query of `CallLog.started_at, CallLog.disposition, CallLog.duration_seconds` over `[first bucket's prev_start, period.end)`, sorted by `started_at`. Count each bucket from the list, and each comparison span with `bisect` on the sorted times.
    4. A bucket whose `start` is before `retention_cutoff` gets `None` counts and `change = NOT_KEPT`. A kept bucket whose `prev_start` is before the cut-off gets `change = None`.
    5. Averages leave out blocked calls, as `_Tally.average_seconds` does.
    6. `req.page` doesn't apply: there are at most 366 rows.
  - **Peak hours:** one query of `started_at`, counted with `local_slot(..., local_time.zone(ctx.time_zone))`. The heatmap comes from `weekday_hour_heatmap`.
  - Register both after `call_detail` in `REPORTS`, with the titles and descriptions from the reports table. Add the two keys to the expected order in `test_registry_lists_the_four_reports_in_order_and_each_builds` (`tests/test_report_builders.py:289`) and `test_the_catalogue_lists_the_reports_departments_and_people` (`tests/test_reports_router.py:56`).
- [ ] **Step 4: Run the tests.** `... tests/test_report_more.py tests/test_report_builders.py tests/test_report_department_summary.py tests/test_reports_router.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/period_summary.py backend/services/reports/peak_hours.py backend/services/reports/department_summary.py backend/services/reports/filters.py backend/services/reports/registry.py tests/test_report_more.py tests/test_report_builders.py tests/test_reports_router.py
  git commit -m "feat(reports): Period summary and Peak hours

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: Spam and blocked, and Staff dial-out

**Files:**
- Create: `backend/services/reports/spam.py`, `backend/services/reports/dial_out.py`
- Modify: `backend/services/reports/filters.py`. Add `person_cell`, built on Project 0's `in_view(department, scope)`.
- Modify: `backend/services/reports/registry.py`
- Test: `tests/test_report_more.py` (extend); `tests/test_report_builders.py:289` and `tests/test_reports_router.py:56` (the two order tests)

**Interfaces:**
- Consumes: `report_query(..., zone=, where=)`, `call_detail.page_window`/`over_limit` (call_detail.py:76-83), `shown_number`, `mask_number`, `OUTCOME_LABELS`, `CallBlockEntry` (models/call_block.py), `Cap.CALLS_BLOCK`, the `people_departments` map (Global Constraints).
- Produces:
  - `person_cell(name: str | None, department: str | None, scope: OrgScope) -> str`. When `not in_view(department, scope)` (Project 0's rule), it returns `OTHER_DEPARTMENTS_LABEL`. Otherwise it returns the name, or `"No one by name"` for None.
  - `build_spam_and_blocked(db, scope, req, ctx)`, key `spam_and_blocked`, subtitle `Blocked calls and likely spam`. Calls: `where=[or_(CallLog.disposition == Disposition.blocked, CallLog.spam_reason.is_not(None))]`. Tables, in order:
    1. `calls` "Calls", paged with `page_window`, newest first. Columns: `started_at` "Date and time", `caller_id` "Caller number" (`shown_number`), `caller_id_name` "Caller ID name", `outcome` "Outcome", `reason` "Why".
    2. `reasons` "By reason". Columns: `reason` "Why", `calls` "Calls". Total row; rows in `REASONS` order.
    3. `block_list` "Block list", only when `scope.tenant is not None and scope.can(Cap.CALLS_BLOCK)`. Rows are `CallBlockEntry.tenant_id == scope.tenant.id, list == "block"`, ordered by `blocked_calls` desc. Columns: `label` "Number" (`mask_number` when masked), `kind` "Matches" ("This number" / "Numbers starting with"), `source` "Added" ("By hand" / "From a call" / "Automatically, as likely spam"), `blocked_calls` "Calls blocked, all time", `last_blocked_at` "Last blocked".
  - `REASONS: dict[str, str]`, in order:
    - `blocked_hang_up` → "Blocked: hung up"
    - `blocked_message` → "Blocked: played a message"
    - `blocked_fallback` → "Blocked: sent to the fallback"
    - `blocked` → "Blocked"
    - `no_speech` → "Likely spam: said nothing"
    - `short_repeat` → "Likely spam: very short calls, again and again"
    - `many_calls` → "Likely spam: many calls in a short time"

    A call's key is its `end_reason` when it is blocked (any other end reason is `blocked`), else its `spam_reason`.
  - `build_staff_dial_out(db, scope, req, ctx)`, key `staff_dial_out`, subtitle `Outside calls staff made through Keeva`. Calls: `where=[dialled_out]`, where `dialled_out` is an `exists` over `func.json_each(CallLog.transfer_attempts)` with `$.dialled` not null (`func` only, no `literal_column`). The calls are queried with `every = f.model_copy(update={"people": [], "departments": []})`, as `put_through.py:74` does, so `_clauses` doesn't apply `put_through_to IN people` and drop calls. The `people` and `departments` filters then pick attempts, not calls, as `put_through.chosen` does (put_through.py:86-90). A person's department comes from `ctx.people_departments`. Tables:
    1. `by_person` "By person". Columns: `name` "Person", `put_through` "Put through", `not_answered` "Not answered", `total` "Tries". Total row. Names come from `person_cell`; "Other departments" goes last.
    2. `calls` "Calls", newest first, sliced to the page in Python. Columns: `started_at` "Date and time", `person` "Person", `dialled` "Number dialled" (masked when `mask_numbers`), `contact` "Saved as", `outcome` "Outcome" ("Put through" / "Not answered"). Attempts whose person is "Other departments" are **left out** of this table.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_more.py`:
  ```python
  from backend.models import CallBlockEntry, MemberRole
  from backend.permissions import Cap
  from tests.conftest import make_member
  from tests.test_roles import custom_role

  SARA_OUT = {"department": None, "person": "Sara Ali", "style": "cold", "outcome": "put_through", "notes_due": False,
              "dialled": "+971501234567", "contact": "Acme Supplies"}
  OMAR_OUT = {**SARA_OUT, "person": "Omar Haddad", "outcome": "no_answer", "dialled": "+971509999888", "contact": None}
  STAFF = context(people_departments={"Sara Ali": "billing", "Omar Haddad": "support"})  # what the router passes

  def test_spam_report_lists_blocked_and_spam_with_reasons(db, owner, tenant):
      report_call(db, tenant, disposition=Disposition.blocked, end_reason="blocked_message", caller_id="+971505550101")
      report_call(db, tenant, spam_reason="no_speech")
      report_call(db, tenant)  # neither: not listed
      result = run(db, scope_for(db, owner, tenant), "spam_and_blocked", mask_numbers=True)
      assert result.tables[0].total_rows == 2 and {r["caller_id"] for r in result.tables[0].rows} >= {"•••101"}
      assert [(r["reason"], r["calls"]) for r in result.tables[1].rows] == [
          ("Blocked: played a message", 1), ("Likely spam: said nothing", 1)]

  def test_spam_report_hides_platform_and_list_without_calls_block(db, owner, tenant, bluebay):
      db.add_all([CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971505550101", label="+971 50 555 0101"),
                  CallBlockEntry(tenant_id=tenant.id, list="allow", kind="number", value="971505550202", label="allowed"),
                  CallBlockEntry(tenant_id=None, list="block", kind="prefix", value="1900", label="platform"),
                  CallBlockEntry(tenant_id=bluebay.id, list="block", kind="number", value="447700900123", label="theirs")])
      db.commit()
      report_call(db, tenant, disposition=Disposition.blocked, end_reason="blocked_hang_up")
      listed = run(db, scope_for(db, owner, tenant), "spam_and_blocked").tables
      assert [t.key for t in listed] == ["calls", "reasons", "block_list"]
      assert [r["label"] for r in listed[2].rows] == ["+971 50 555 0101"]  # no allow entry, platform or other org
      reader = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW))
      assert [t.key for t in run(db, scope_for(db, reader, tenant), "spam_and_blocked").tables] == ["calls", "reasons"]

  def test_dial_out_counts_tries_by_person(db, owner, tenant):
      report_call(db, tenant, transfer_attempts=[SARA_OUT])
      report_call(db, tenant, transfer_attempts=[OMAR_OUT, {**OMAR_OUT, "outcome": "put_through"}])
      report_call(db, tenant, transfer_attempts=[])  # no dial-out: not read
      result = run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF)
      assert {r["name"]: (r["put_through"], r["not_answered"], r["total"]) for r in result.tables[0].rows} == {
          "Sara Ali": (1, 0, 1), "Omar Haddad": (1, 1, 2)}
      assert len(result.tables[1].rows) == 3
      assert run(db, scope_for(db, owner, tenant), "staff_dial_out", ctx=STAFF,
                 people=["Sara Ali"]).tables[0].total["total"] == 1

  def test_dial_out_hides_other_department_attempts(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing"])
      report_call(db, tenant, department="billing", transfer_attempts=[SARA_OUT, OMAR_OUT])
      result = run(db, scope_for(db, lead, tenant), "staff_dial_out", ctx=STAFF)
      assert [r["name"] for r in result.tables[0].rows] == ["Sara Ali", "Other departments"]
      assert [r["person"] for r in result.tables[1].rows] == ["Sara Ali"]  # Omar's try isn't listed
      assert "+971509999888" not in str(result.model_dump()) and "Omar" not in str(result.model_dump())
  ```
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_report_more.py`
  Expected: FAIL with `KeyError: 'spam_and_blocked'`.
- [ ] **Step 3: Implement** the two builders and `person_cell` as in Interfaces. Downloads follow `page_window` and `over_limit` for the Calls tables, as `call_detail` does. Register both after `top_callers` and `caller_history` (Task 6 adds those). Use the catalogue order from the reports table now and leave the gap. Add the two keys to the expected order in both order tests (`tests/test_report_builders.py:289`, `tests/test_reports_router.py:56`).
- [ ] **Step 4: Run the tests.** `... tests/test_report_more.py tests/test_report_builders.py tests/test_reports_router.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/spam.py backend/services/reports/dial_out.py backend/services/reports/filters.py backend/services/reports/registry.py tests/test_report_more.py tests/test_report_builders.py tests/test_reports_router.py
  git commit -m "feat(reports): Spam and blocked, and Staff dial-out, each within the viewer's access

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Top and repeat callers, Caller history, and one repeat-caller count everywhere

**Files:**
- Create: `backend/services/reports/callers.py` (both builders)
- Modify: `backend/services/caller_data.py:572-578`. Add `opted_out_numbers` beside `is_opted_out`.
- Modify: `backend/services/reports/department_summary.py:49,117-118,165-176`. Count repeat callers on `caller_e164`, or on `normalise(caller_id, country_code)` while the backfill isn't done. Remove `REPEAT_DIGITS` and `_real_number`.
- Modify: `backend/services/reports/registry.py`. Register both with `needs=Cap.CALLS_VIEW, callers=True`; `caller_history` also gets `needs_number=True`. Add `view_details` and `audit_view`.
- Modify: `backend/routers/reports.py`. After a successful on-screen run, call `audit_view`; the download's `reports.exported` line (Project 1's `export_response`) adds `view_details`.
- Test: `tests/test_report_more.py`, `tests/test_reports_router.py` (extend). Delete the `caller_report` stand-in from Task 3 and point its tests at `top_callers`.

**Interfaces:**
- Consumes: `call_detail._summaries(db, scope, ids)` (call_detail.py:86-93), `caller_data.caller_ref`, `caller_data.opt_out_hash` (caller_data.py:78), `caller_numbers.normalise`/`ready`, `ReportDef` flags (Task 3).
- Produces:
  - `caller_data.opted_out_numbers(db, tenant_id: int, numbers: Iterable[str]) -> set[str]`: one `CallerOptOut.number_hash IN (...)` query per 500 numbers.
  - Both caller builders start with `require_callers(scope)`, which raises `registry.Refused(404, REPORT_NOT_FOUND)` unless `scope.can(Cap.CALLS_VIEW)` and `scope.tenant is not None`. A path that skips `registry.check` fails closed instead of decrypting summaries or reading `scope.tenant.country_code` of None.
  - `build_top_callers(db, scope, req, ctx)`, key `top_callers`, subtitle `Callers who rang more than once`.
    - SQL: `report_query(..., [CallLog.caller_e164, func.count(), func.min(started_at), func.max(started_at), sum(case(transferred)), sum(case(voicemail))], where=[CallLog.caller_e164.is_not(None)])`, `GROUP BY caller_e164 HAVING count(*) >= 2 ORDER BY count desc, max(started_at) desc, caller_e164`, with `page_window`. `total_rows` is the count of those groups.
    - Names: a second query for the page's numbers only, `IN` chunks of 500, newest call first. The first non-empty `caller_name` and `caller_company` per number win. Opted-out numbers get None.
    - Table `callers` "Callers". Columns: `number` "Caller number" (`shown_number`), `caller_name` "Caller name", `caller_company` "Company", `calls` "Calls", `put_through` "Put through", `messages` "Messages", `first_call` "First call", `last_call` "Last call". Not sortable.
  - `build_caller_history(db, scope, req, ctx)`, key `caller_history`, subtitle `Every call from one number`.
    - `number = normalise(f.caller_number, scope.tenant.country_code)`. When it is None, return the header with an empty `calls` table (`total_rows=0`) and run no query: `caller_e164 == None` would be `IS NULL` and list every call with no number. Otherwise run `report_query` with `f.model_copy(update={"caller_number": None})` and `where=[CallLog.caller_e164 == number]`, so the raw `caller_id` clause doesn't drop "050…" forms. The chips use `f` as asked.
    - Table `calls` "Calls", newest first, paged with `page_window`. Columns: `started_at` "Date and time", `outcome` "Outcome", `department` "Department" (`department_cell`), `duration_seconds` "Length", `caller_name` "Caller name", `caller_company` "Company", `reference_number` "Reference", `intent_detected` "Reason for calling", `put_through_to` "Put through to", `ai_summary` "Summary", `action_items` "Action items".
    - Summaries come through `_summaries` for the page's ids. For an opted-out number, name, company, reference, summary and action items are None on every row; `total_rows` is unchanged.
  - `registry.view_details(report, filters, scope) -> dict`: for `caller_history`, `{"caller_ref": caller_ref(scope.tenant.id, normalise(filters.caller_number, scope.tenant.country_code))}`; for every other report, `{}`. Every line that records a view or download of a report merges it in: `reports.exported` (in Project 1's `export_response`, so the template export gets it too), and Task 7's Project 2 and 3 lines.
  - `registry.audit_view(db, scope, report, filters, result, request, ctx) -> None`, the on-screen view line (`run_report` here, Project 1's template run in Task 7):
    - `caller_history` → `record_in(db, scope, "reports.caller_history_viewed", request=request, details=view_details(...))`
    - `top_callers` → `"reports.top_callers_viewed"`, `details={"rows": result.tables[0].total_rows, "filters": audit_filters(filters, known_people=frozenset(ctx.people_departments), known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})}`, as `export_report` records filters (Ruling 2)
    - any other report: nothing.

    It commits when it writes. `run_report` gains `request: Request`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_report_more.py`:
  ```python
  from backend.services import caller_data
  from backend.services.reports.department_summary import build_department_summary
  from backend.services.reports.registry import Refused

  A, A_LOCAL, B, C = "+971501234567", "0501234567", "+971509876543", "+447700900123"

  def test_top_callers_groups_forms_of_one_number_and_lists_repeat_callers_only(db, owner, tenant):
      for n in (A, A_LOCAL, A, B, B, C):
          report_call(db, tenant, caller_id=n, caller_name="Sam" if n == A_LOCAL else None)
      numbers_ready(db)
      result = run(db, scope_for(db, owner, tenant), "top_callers")
      assert [(r["number"], r["calls"], r["caller_name"]) for r in result.tables[0].rows] == [(A, 3, "Sam"), (B, 2, None)]
      assert result.tables[0].total_rows == 2

  def test_top_callers_never_groups_unknown_numbers(db, owner, tenant):
      for n in ("anonymous", "anonymous", "201", "201", "0"):
          report_call(db, tenant, caller_id=n)
      numbers_ready(db)
      assert run(db, scope_for(db, owner, tenant), "top_callers").tables[0].total_rows == 0

  def test_repeat_callers_equal_across_reports(db, owner, tenant):
      for n in (A, A_LOCAL, B, "+971 50 987 6543", C, "anonymous", "anonymous"):
          report_call(db, tenant, caller_id=n)
      scope = scope_for(db, owner, tenant)
      before = build_department_summary(db, scope, ReportRequest(), context()).tables[0].total["repeat_callers"]
      numbers_ready(db)
      after = build_department_summary(db, scope, ReportRequest(), context()).tables[0].total["repeat_callers"]
      assert before == after == run(db, scope, "top_callers").tables[0].total_rows == 2

  def test_top_callers_counts_only_scoped_calls(db, tenant, bluebay):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, caller_id=A, department="support")
      report_call(db, tenant, caller_id=A, department="billing")  # not theirs
      report_call(db, bluebay, caller_id=A)
      report_call(db, bluebay, caller_id=A)  # another organisation's
      numbers_ready(db)
      assert run(db, scope_for(db, lead, tenant), "top_callers").tables[0].total_rows == 0

  def test_history_hides_opted_out_caller_names_totals_match(db, owner, tenant):
      for when in (10, 11):
          report_call(db, tenant, caller_id=A_LOCAL, started_at=datetime(2026, 11, 20, when), caller_name="Sam Lee")
      numbers_ready(db)
      scope = scope_for(db, owner, tenant)
      shown = run(db, scope, "caller_history", caller_number=A)
      assert shown.tables[0].total_rows == 2 and shown.tables[0].rows[0]["caller_name"] == "Sam Lee"
      assert shown.tables[0].rows[0]["ai_summary"] == "Asked about an invoice."
      caller_data.set_opt_out(caller_data.find_caller(db, tenant, A), True, "owner@test.com")
      db.commit()
      hidden = run(db, scope, "caller_history", caller_number=A)
      assert hidden.tables[0].total_rows == 2
      assert all(r[k] is None for r in hidden.tables[0].rows
                 for k in ("caller_name", "caller_company", "reference_number", "ai_summary", "action_items"))
      assert all(r["caller_name"] is None for r in run(db, scope, "top_callers").tables[0].rows)

  def test_caller_builders_refuse_without_calls_view_or_one_organisation(db, tenant, super_admin):
      reader = make_member(db, tenant, "reader@test.com", custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW))
      for key in ("top_callers", "caller_history"):
          for scope in (scope_for(db, reader, tenant), scope_for(db, super_admin)):  # no calls.view; all organisations
              with pytest.raises(Refused):
                  run(db, scope, key, caller_number=A)

  def test_caller_history_without_a_number_lists_nothing(db, owner, tenant):
      report_call(db, tenant, caller_id="anonymous")  # a NULL caller_e164: must not match "no number"
      numbers_ready(db)
      assert run(db, scope_for(db, owner, tenant), "caller_history").tables[0].total_rows == 0

  def test_every_new_report_stays_in_the_viewers_scope(db, tenant, bluebay):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      for t, dept in ((tenant, "support"), (tenant, "billing"), (bluebay, "support")):
          for _ in range(2):
              report_call(db, t, caller_id=A, department=dept, disposition=Disposition.blocked, end_reason="blocked_hang_up",
                          transfer_attempts=[{**SARA_OUT, "department": dept}])
      numbers_ready(db)
      scope = scope_for(db, lead, tenant)
      counted = {"period_summary": lambda r: r.tables[0].total["total"], "peak_hours": lambda r: r.tables[0].total["total"],
                 "top_callers": lambda r: r.tables[0].rows[0]["calls"], "caller_history": lambda r: r.tables[0].total_rows,
                 "spam_and_blocked": lambda r: r.tables[0].total_rows, "staff_dial_out": lambda r: r.tables[0].total["total"]}
      for key, count in counted.items():
          result = run(db, scope, key, caller_number=A)
          assert count(result) == 2, key  # their own two calls, never billing's or Bluebay's
          assert "Billing" not in str(result.model_dump()), key

  def test_masked_new_reports_never_show_a_full_number(db, owner, tenant):
      report_call(db, tenant, caller_id=A, disposition=Disposition.blocked, end_reason="blocked_hang_up", transfer_attempts=[SARA_OUT])
      report_call(db, tenant, caller_id=A, spam_reason="no_speech")
      db.add(CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="971501234567", label=A))
      db.commit()
      numbers_ready(db)
      for key in ("top_callers", "caller_history", "spam_and_blocked", "staff_dial_out"):
          dumped = str(run(db, scope_for(db, owner, tenant), key, caller_number=A, mask_numbers=True).model_dump())
          assert "1234567" not in dumped, key
  ```
  In `tests/test_reports_router.py` (add `from backend.services import caller_data` and `from backend.middleware.rate_limit import limiter`):
  ```python
  NEW_REPORTS = ("period_summary", "peak_hours", "top_callers", "caller_history", "spam_and_blocked", "staff_dial_out")

  def test_every_new_report_downloads_in_every_format(owner_client, db, tenant):
      make_call_log(db, tenant, caller_id="+971501234567", caller_name="=1+1", disposition=Disposition.blocked,
                    end_reason="blocked_hang_up", transfer_attempts=[{"department": None, "person": "=cmd", "style": "cold",
                    "outcome": "put_through", "notes_due": False, "dialled": "+971501234567", "contact": "<b>x</b>"}])
      make_call_log(db, tenant, caller_id="0501234567")
      numbers_ready(db)
      for key in NEW_REPORTS:
          limiter.reset()  # 4 downloads per report; Project 0 allows 10 a minute per person
          for fmt in ("csv", "xlsx", "pdf"):
              resp = owner_client.post(f"/api/reports/{key}/export", headers=CSRF, json={
                  "filters": {**DAY, "caller_number": "+971501234567"}, "format": fmt})
              assert resp.status_code == 200, (key, fmt)
          xlsx = load_workbook(io.BytesIO(owner_client.post(f"/api/reports/{key}/export", headers=CSRF, json={
              "filters": {**DAY, "caller_number": "+971501234567"}, "format": "xlsx"}).content))
          assert not [c for ws in xlsx for row in ws.iter_rows() for c in row if c.data_type == "f"], key

  def test_caller_history_view_audited_with_caller_ref_only(owner_client, db, tenant, calls):
      numbers_ready(db)
      assert run(owner_client, "caller_history", filters={**DAY, "caller_number": "+1 555 000 1111"}).status_code == 200
      (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.caller_history_viewed")).all()
      assert event.details == {"caller_ref": caller_data.caller_ref(tenant.id, "+15550001111")}
      resp = run(owner_client, "caller_history", filters=DAY)
      assert (resp.status_code, resp.json()["detail"]) == (422, "Enter the caller's phone number.")
      run(owner_client, "top_callers")
      (top,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
      assert set(top.details) == {"rows", "filters"} and "5550001111" not in str(top.details)  # Ruling 2

  def test_caller_history_export_and_template_run_audit_caller_ref(owner_client, db, tenant, calls):
      numbers_ready(db)
      ref = caller_data.caller_ref(tenant.id, "+15550001111")
      assert export(owner_client, "csv", caller_number="+1 555 000 1111").status_code == 200  # helper: call_detail
      resp = owner_client.post("/api/reports/caller_history/export", headers=CSRF, json={
          "filters": {**DAY, "caller_number": "+1 555 000 1111"}, "format": "csv"})
      assert resp.status_code == 200
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()
      history = [e for e in lines if e.details["report"] == "caller_history"]
      assert history[0].details["caller_ref"] == ref and "5550001111" not in str(history[0].details)
      assert all("caller_ref" not in e.details for e in lines if e.details["report"] != "caller_history")
  ```
  Also update `test_the_catalogue_lists_the_reports_departments_and_people` (test_reports_router.py:56-60) and `test_registry_lists_the_four_reports_in_order_and_each_builds` (test_report_builders.py:289) to the full order: department_summary, messages_and_missed, put_through, call_detail, period_summary, peak_hours, top_callers, caller_history, spam_and_blocked, staff_dial_out. `caller_history` needs a `caller_number` there to build.
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_report_more.py tests/test_reports_router.py`
  Expected: FAIL with `KeyError: 'top_callers'`.
- [ ] **Step 3: Implement** as in Interfaces.
  - **Department summary:** select `CallLog.tenant_id, CallLog.caller_e164` alongside `caller_id`. With `ready = caller_numbers.ready(db)`, the number is `caller_e164 if ready else normalise(caller_id, codes[tenant_id])`, where `codes` is `{t.id: t.country_code}` for the scope's organisations. `_Tally.add` already ignores a None number.
  - Register `top_callers` and `caller_history` with the titles and descriptions from the reports table, at their places in the order.
- [ ] **Step 4: Run the tests.** `... tests/test_report_more.py tests/test_reports_router.py tests/test_report_builders.py tests/test_report_department_summary.py tests/test_report_exporters.py tests/test_caller_data.py tests/test_permission_matrix.py`
  Expected: all pass except the 2 known agent-office matrix cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/callers.py backend/services/caller_data.py backend/services/reports/department_summary.py backend/services/reports/registry.py backend/routers/reports.py tests/test_report_more.py tests/test_reports_router.py tests/test_report_builders.py
  git commit -m "feat(reports): Top and repeat callers and Caller history, audited and hiding opted-out callers

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: The same rules on the template, background and scheduled paths

These paths build a report without going through `/api/reports/{key}`. Steps 1–3 apply always (Project 1 is merged). Steps 4–5 apply to each of Projects 2 and 3 that is merged when this runs. **If one isn't merged yet, its part moves to that project's plan:** the orchestrator adds the matching step there before it runs (whichever merges second wires it). Until then the serializer guard keeps a number list out of a queue, and the builders' `require_callers` keeps a caller report from building for someone without `calls.view`.

**Files:**
- Modify: `backend/routers/report_templates.py` (Project 1's `POST /{template_id}/run` and `/export`)
- Modify, when Project 2 is merged: its export request path (where it builds `request_json = pinned.model_dump_json()` and audits `reports.export_requested`) and `render.render_in`
- Modify, when Project 3 is merged: `recipient_for` (skip reasons) and its `reports.schedule_sent` line
- Test: `tests/test_report_templates_router.py` (extend); Project 2's `tests/test_report_render.py` and Project 3's recipient tests, when merged

**Interfaces:**
- Consumes: `registry.runnable`, `check`, `waits`, `preparing`, `view_details`, `audit_view`, `Refused` (Tasks 3 and 6); Project 1's `template_request`, `make_template`; Project 2's `AccessChanged`; Project 3's skip reasons.
- Produces: skip reason `no_calls_view` in Project 3 (audited on its `reports.schedule_skipped` line like the others).

- [ ] **Step 1: Write the failing tests** in `tests/test_report_templates_router.py` (imports as in Task 3's router tests, plus `caller_data` and `make_template`; the Project 2 tests also need `dataclasses`, `func`, `ReportExport`, `exports`, `render` and `registry.LIST_TOO_BIG_TO_QUEUE`):
  ```python
  def test_shared_template_of_a_caller_report_is_404_without_calls_view(app, db, tenant, owner, calls):
      role = custom_role(db, tenant, "Report reader", Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT)
      reader = authenticate(TestClient(app), make_member(db, tenant, "reader@test.com", role))
      t = make_template(db, owner, tenant, report_key="top_callers", role_ids=[role.id])
      url = f"/api/reports/templates/{t.id}"
      assert reader.post(f"{url}/run", json={}, headers=CSRF).status_code == 404
      assert reader.post(f"{url}/export", json={"format": "csv"}, headers=CSRF).status_code == 404

  def test_all_organisations_template_of_a_caller_report_is_refused(super_admin_client):
      resp = super_admin_client.post("/api/reports/templates", headers=CSRF, json={
          "name": "T", "report_key": "top_callers", "filters": DAY})
      assert (resp.status_code, resp.json()["detail"]) == (422, "Choose one organisation for this report.")

  def test_template_run_number_list_is_checked(owner_client, db, tenant, owner, calls):
      numbers_ready(db)
      url = f"/api/reports/templates/{make_template(db, owner, tenant, filters=DAY).id}/run"
      listed = owner_client.post(url, headers=CSRF, json={"filters": {**DAY, "number_list": ["Phone", "+1 555 000 1111"]}})
      assert listed.status_code == 200 and listed.json()["tables"][0]["total_rows"] == 1  # normalised
      resp = owner_client.post(url, headers=CSRF, json={"filters": {**DAY, "number_list": ["Phone", "anonymous"]}})
      assert (resp.status_code, resp.json()["detail"]) == (422, "None of these are phone numbers.")

  def test_template_run_of_caller_history_audits_caller_ref(owner_client, db, tenant, owner, calls):
      numbers_ready(db)
      t = make_template(db, owner, tenant, report_key="caller_history", filters={**DAY, "caller_number": "+15550001111"})
      assert owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF).status_code == 200
      (event,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.caller_history_viewed")).all()
      assert event.details == {"caller_ref": caller_data.caller_ref(tenant.id, "+15550001111")}
      assert owner_client.post(f"/api/reports/templates/{t.id}/export", json={"format": "csv"}, headers=CSRF).status_code == 200
      exported = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.exported")).all()[-1]
      assert exported.details["caller_ref"] == event.details["caller_ref"] and "5550001111" not in str(exported.details)
  ```
  When Project 2 is merged, in `tests/test_report_render.py` (its `spec_of` helper):
  ```python
  def test_render_refused_when_requester_lost_calls_view(db, tenant, owner, tmp_path):
      spec = dataclasses.replace(spec_of(owner, tenant), report_key="top_callers")
      owner.memberships[0].role_id = custom_role(db, tenant, "Reader", Cap.REPORTS_VIEW).id  # lost calls.view
      db.commit()
      with pytest.raises(render.AccessChanged):
          render.render_in(db, spec, tmp_path / "f.csv")

  def test_number_list_download_never_becomes_a_background_job(owner_client, db, calls, monkeypatch):
      numbers_ready(db)
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
      resp = owner_client.post("/api/reports/call_detail/export", headers=CSRF, json={
          "filters": {**DAY, "number_list": ["+15550001111"]}, "format": "csv"})
      assert (resp.status_code, resp.json()["detail"]) == (422, LIST_TOO_BIG_TO_QUEUE)
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
  ```
  When Project 3 is merged, beside its `recipient_for` tests: `test_recipient_without_calls_view_is_skipped`. A `top_callers` schedule with a recipient whose role has `reports.view` only; after a run, `skipped_line(org, mid)` has `details["reason"] == "no_calls_view"`, and no mail went to them. Also extend its sent-line test: a `caller_history` schedule's `reports.schedule_sent` line holds `caller_ref` and no number.
- [ ] **Step 2: Run the tests.** `... python -m pytest -q -p no:cacheprovider tests/test_report_templates_router.py` (plus Project 2's and 3's files when merged).
  Expected: FAIL. The template run builds `top_callers` for the reader (or `require_callers` raises a 500), the list isn't normalised, and no `caller_ref` line is written.
- [ ] **Step 3: Implement Project 1's run and export.** After `visible_template`, `report = REPORTS[template.report_key]`; 404 `REPORT_NOT_FOUND` unless `registry.runnable(report, scope)`. Take `body.filters.number_list` aside before `template_request` (which may dump filters), build the request, then put the list back with `model_copy` and pass the filters through `registry.check` (Refused → its status). Then:
  - run: `registry.preparing(...)` when `registry.waits(...)`; else build, then `registry.audit_view(...)`;
  - export: 409 `PREPARING` when `registry.waits(...)`; else `export_response(...)`, whose `reports.exported` line already merges `view_details` (Task 6).
- [ ] **Step 4: Project 2, when merged.**
  - Request path: call `registry.check(report, filters, scope, queued=True)` once the count says the download will be queued (the list → 422 `LIST_TOO_BIG_TO_QUEUE`). Merge `registry.view_details(...)` into `reports.export_requested`.
  - `render_in`: after `load_scope`, `if not registry.runnable(report, scope): raise AccessChanged()`, then `registry.check(...)` on the loaded filters, turning `Refused` into `AccessChanged`.
- [ ] **Step 5: Project 3, when merged.** In `recipient_for`, after the `no_reports_view` check: `if not registry.runnable(REPORTS[plan.report_key], rscope): return "no_calls_view"`; then `registry.check(...)` on the request's filters, any `Refused` also `no_calls_view`. Merge `registry.view_details(...)` into each `reports.schedule_sent` line. Add `no_calls_view` to its list of skip reasons, and wherever Project 3 words its skip reasons on screen (`describe.ts`), as "Can't view call logs".
- [ ] **Step 6: Run the tests.** Step 2's files, plus `tests/test_reports_router.py tests/test_permission_matrix.py`.
  Expected: all pass except the 2 known agent-office matrix cases.
- [ ] **Step 7: Commit.**
  ```
  git add backend/routers/report_templates.py tests/test_report_templates_router.py
  # plus, for Steps 4-5 when they ran: backend/services/reports/exports.py backend/services/reports/render.py tests/test_report_render.py backend/services/reports/schedules.py frontend/src/features/audit/describe.ts and Project 3's recipient test file
  git commit -m "feat(reports): caller reports and number lists follow the same rules in templates, downloads and schedules

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
  Add Project 2's and 3's changed modules and test files to the `git add` when Steps 4–5 applied.

### Task 8: The screen's report keys, filters, chips and number-list reading

**Files:**
- Modify: `frontend/src/features/reports/types.ts:4-15` (keys and titles), `:44-67` (`ReportFilters`), `:123-139` (`ReportResult.preparing`)
- Modify: `frontend/src/features/reports/useReportFilters.ts:13-56` (`DEFAULT_FILTERS`, `FILTER_ORDER`) and `:108-155` (`parseReportFilters`)
- Modify: `frontend/src/features/reports/chips.ts` (kinds, order, names, `isSet`, `chipText`, `CLEARED`, and `ChipContext.reportKey`)
- Create: `frontend/src/features/reports/numberList.ts`, `frontend/src/features/reports/numberList.test.ts`
- Modify: `frontend/src/features/reports/test-utils.ts:8-13` (`DESCRIPTIONS` for the six new keys)
- Modify: `frontend/src/features/reports/FilterChips.tsx:50` (a required `reportKey` prop into `ChipContext`) and `frontend/src/features/reports/ReportPage.tsx` (passes `reportKey={reportKey}`)
- Test: `chips.test.ts`, `useReportFilters.test.tsx` (extend)

**Interfaces:**
- Consumes: the server's field names, chip wording and report keys (Tasks 2–6).
- Produces:
  - `ReportKey` gains `"period_summary" | "peak_hours" | "top_callers" | "caller_history" | "spam_and_blocked" | "staff_dial_out"`. `REPORT_KEYS` follows the server's order and `REPORT_TITLES` uses the titles in the reports table.
  - `ReportFilters` gains `caller_name`, `caller_company`, `caller_reference: string | null`; `min_wait_seconds`, `max_wait_seconds: number | null`; `time_from`, `time_to: string | null`; `number_list: string[]`; `period_by: "day" | "week" | "month"`. `ReportResult.preparing: boolean`.
  - `DEFAULT_FILTERS` holds `number_list: []` and `period_by: "day"`. `FILTER_ORDER` gets every new field **except** `number_list`, so a list never reaches the URL.
  - `FILTER_ORDER` places the new fields like this:
    - `time_from` and `time_to` after `hours`;
    - `caller_name`, `caller_company` and `caller_reference` after `caller_match`;
    - `min_wait_seconds` and `max_wait_seconds` after `max_seconds`;
    - `period_by` after `mask_numbers`.
  - `ChipKind` gains `"period_by" | "time_of_day" | "number_list" | "caller_name" | "caller_company" | "caller_reference" | "wait"`, in the order of the Chip wording table. `ChipContext.reportKey: ReportKey`. `period_by` is always shown, and only when `reportKey === "period_summary"`; it isn't offered by Add filter anywhere else. `RADIO_KINDS` (FilterChips.tsx:32) gains `period_by`.
  - `CHIP_NAMES` for the new kinds: `period_by` "Totals by", `time_of_day` "Time of day", `number_list` "Caller numbers", `caller_name` "Caller name", `caller_company` "Company", `caller_reference` "Reference", `wait` "Wait during transfer".
  - `parseNumberList(text: string): { numbers: string[]; unreadable: number; tooMany: boolean }`. It splits on newlines, commas, semicolons and tabs, and trims. A token is a number when it holds only digits (`\p{Nd}`), spaces, `+ ( ) . -` and at least 7 digits. Exact duplicates are dropped, and each other non-empty token counts as unreadable. `tooMany` is more than 5,000 numbers.
  - `readNumberFile(file: File): Promise<string>`. It rejects with `Error("Choose a file of up to 1 MB.")` over 1,048,576 bytes; otherwise it returns `file.text()`.
  - `MAX_NUMBERS = 5_000`, `MAX_FILE_BYTES = 1_048_576`

- [ ] **Step 1: Write the failing tests.**
  `numberList.test.ts`:
  ```ts
  import { parseNumberList, readNumberFile } from "./numberList";

  it("reads numbers one per line, or separated by commas, and counts what it can't", () => {
    expect(parseNumberList("Phone\n+971 50 123 4567\n\n0501234567, 0501234567;04 234 5678\nanonymous\n201"))
      .toEqual({ numbers: ["+971 50 123 4567", "0501234567", "04 234 5678"], unreadable: 3, tooMany: false });
    expect(parseNumberList(Array.from({ length: 5001 }, (_, i) => `05012${String(i).padStart(5, "0")}`).join("\n")).tooMany).toBe(true);
  });
  it("refuses a file over 1 MB before reading it", async () => {
    await expect(readNumberFile(new File(["x".repeat(1_048_577)], "n.csv"))).rejects.toThrow("Choose a file of up to 1 MB.");
    await expect(readNumberFile(new File(["0501234567"], "n.csv"))).resolves.toBe("0501234567");
  });
  ```
  `chips.test.ts` (append; `ctx` gains `reportKey: "call_detail"`):
  ```ts
  it("words the new filters as the server does, in its order", () => {
    const f = filtersWith({ caller_name: "Sam", caller_company: "Globex", caller_reference: "INV-10", min_wait_seconds: 10,
      max_wait_seconds: 60, time_from: "22:00", time_to: "06:00", number_list: ["+971501234567"] });
    expect(activeChips(f, ctx).map((c) => c.text)).toEqual(["Date: last 7 days", "Time of day: 22:00–06:00",
      "Departments: all (2)", "Person: any", "Caller numbers: list of 1", "Caller name contains Sam", "Company contains Globex",
      "Reference contains INV-10", "Excludes test calls", "Wait: 0:10–1:00"]);
    expect(text("wait", { min_wait_seconds: 10 })).toBe("Wait: at least 0:10");
    expect(text("wait", { max_wait_seconds: 60 })).toBe("Wait: at most 1:00");
    expect(clearChip("time_of_day")).toEqual({ time_from: null, time_to: null });
    expect(clearChip("number_list")).toEqual({ number_list: [] });
  });
  it("shows Totals by only on Period summary", () => {
    const summary = { ...ctx, reportKey: "period_summary" as const };
    expect(activeChips(filtersWith({ period_by: "week" }), summary)[1]).toEqual({ kind: "period_by", text: "Totals by week" });
    expect(activeChips(filtersWith({ period_by: "week" }), ctx).map((c) => c.kind)).not.toContain("period_by");
    expect(availableChips(DEFAULT_FILTERS, ctx)).not.toContain("period_by");
  });
  ```
  `useReportFilters.test.tsx` (append):
  ```ts
  it("keeps the new filters in the URL, but never a number list", () => {
    const f = { ...DEFAULT_FILTERS, caller_name: "Sam", time_from: "09:00", time_to: "12:00", min_wait_seconds: 10,
      period_by: "month" as const, number_list: ["+971501234567"] };
    const params = reportSearchParams(f);
    expect(params.toString()).toBe("time_from=09%3A00&time_to=12%3A00&caller_name=Sam&min_wait_seconds=10&period_by=month");
    expect(params.has("number_list")).toBe(false);
    const back = parseReportFilters(params, { canFilterTenant: false, departments: null });
    expect(back).toEqual({ ...f, number_list: [] });
  });
  it("drops new filters a hand-edited URL gets wrong", () => {
    const parse = (q: string) => parseReportFilters(new URLSearchParams(q), { canFilterTenant: false, departments: null });
    expect(parse("caller_name=a&time_from=09:00&period_by=year&min_wait_seconds=60&max_wait_seconds=10"))
      .toMatchObject({ caller_name: null, time_from: null, time_to: null, period_by: "day", min_wait_seconds: 60, max_wait_seconds: null });
    expect(parse("time_from=09:00&time_to=09:00")).toMatchObject({ time_from: null, time_to: null });
  });
  ```
  The new chip kinds also change the existing "offers only what isn't set yet" test (chips.test.ts). Its expected list becomes `["hours", "time_of_day", "outcomes", "caller_number", "number_list", "caller_name", "caller_company", "caller_reference", "callers", "returned", "length", "wait", "needs_attention", "flagged", "spam", "mask"]`.
- [ ] **Step 2: Run the tests.** `cd frontend && npx vitest run src/features/reports/numberList.test.ts src/features/reports/chips.test.ts src/features/reports/useReportFilters.test.tsx`
  Expected: FAIL (missing module `./numberList`; type errors on the new fields).
- [ ] **Step 3: Implement** as in Interfaces.
  - `parseReportFilters`:
    - Text filters: trim them, and keep them only at 2–100 characters.
    - Waits: use `seconds()`, and drop a longest under the shortest, as the call length does.
    - Times: each must match `^([01]\d|2[0-3]):[0-5]\d$`. Keep both or neither, and drop equal times.
    - `period_by`: `oneOf(...)`.
    - `number_list` is always `[]`.
  - `chipText` words follow the Chip wording table exactly. Pass `reportKey` everywhere `ChipContext` is built (FilterChips, Task 9).
- [ ] **Step 4: Run the tests.** The same files, plus `npx tsc -b --noEmit`. The type check fails only where Task 9 passes `reportKey`. Add `reportKey` there now (`FilterChips.tsx:50`) from a new required prop, and pass it from `ReportPage.tsx` (`reportKey={reportKey}`). Then `npx vitest run src/features/reports src/features/audit`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/types.ts frontend/src/features/reports/useReportFilters.ts frontend/src/features/reports/useReportFilters.test.tsx frontend/src/features/reports/chips.ts frontend/src/features/reports/chips.test.ts frontend/src/features/reports/numberList.ts frontend/src/features/reports/numberList.test.ts frontend/src/features/reports/test-utils.ts frontend/src/features/reports/FilterChips.tsx frontend/src/features/reports/ReportPage.tsx
  git commit -m "feat(reports): the screen knows the new reports, filters and chips

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: The screen's new editors, the number list, "Preparing" and Caller history's start

Read DESIGN.md "Segmented choice" (:325-329), "Inputs / Fields" (:320-323) and the Do/Don't lists (:459-477) first.

**Files:**
- Modify: `frontend/src/features/reports/FilterChips.tsx`:
  - `Editor` switch (:184-269): new cases.
  - `LengthEditor` (:416-457): becomes `RangeEditor`, used for call length and wait.
- Modify: `frontend/src/features/reports/ReportPage.tsx:48-176` (`Report`)
- Modify: `frontend/src/features/audit/describe.ts:42` (labels) and `:272` (summaries)
- Modify: Project 1's Save as template dialog (find it with `grep -rln "Save as template" frontend/src/features/reports`)
- Test: `FilterChips.test.tsx`, `ReportPage.test.tsx`, `frontend/src/features/audit/describe.test.ts` (extend)

**Interfaces:**
- Consumes: Task 8's types, `parseNumberList`, `readNumberFile`, and `ChipContext.reportKey`; the existing `Choices`, `FieldError`, `Input`, `Label`, `Textarea` (`components/ui/textarea.tsx`) and `Button`.
- Produces:
  - `TextEditor({ kind, filters, onApply })` for `caller_name`, `caller_company` and `caller_reference`. Its label is `Contains`; the error is `Enter 2 to 100 characters.`
  - `RangeEditor({ min, max, labels, filters, onApply })`:
    - Call length uses "Shortest (seconds)" and "Longest (seconds)", with the messages as today.
    - Wait uses "Shortest wait (seconds)" and "Longest wait (seconds)". The messages are `Enter a shortest or a longest wait.` and `The longest wait can't be shorter than the shortest.`
  - `TimeOfDayEditor`. Two `<Input type="time">` fields, "From" and "To". A caption: `In the organisation's time zone. An end before the start runs past midnight.` Errors: `Choose a start and an end time.` · `Choose a different end time.`
  - `NumberListEditor`:
    - A `Textarea` labelled `Paste numbers, one per line`.
    - A file input labelled `Or choose a file (CSV or text, up to 1 MB)`, accepting `.csv,.txt,text/csv,text/plain`.
    - A live status line: `120 numbers` or `120 numbers. 3 lines couldn't be read.`
    - Errors: `Paste or choose at least one number.` · `A list can have up to 5,000 numbers.` · the file error.
    - Apply sends `{ number_list }`.
  - `PeriodByEditor`: `Choices` legend "Totals by", options Day · Week · Month, applied straight away as the Hours editor is.
  - `Report`:
    - Holds `const [numberList, setNumberList] = useState<string[]>([])`. The filters given to the request, `FilterChips` and `DownloadMenu` are `{ ...filters, number_list: numberList }`.
    - `onChange` sends `number_list` to `setNumberList` and everything else to `setFilters`. The list is never written to the URL, and is gone when the page or report changes, because `Report` remounts on its key.
    - `Clear filters` clears the list too.
  - **Preparing:** when `result.preparing`, the body is an `EmptyState` with icon `LoaderIcon` (`aria-hidden`), title `Preparing caller numbers…` and description `Keevah is reading the caller numbers on older calls. This report appears once that's done.` The report query sets `refetchInterval: (q) => q.state.data?.preparing ? 15_000 : false`. Print and Download stay hidden while preparing.
  - **Caller history without a number:** the report isn't requested (`enabled: false`). The body is a `CallerHistoryStart` form: a label `Caller number`, an `Input` (`inputMode="tel"`, maxLength 64), and a submit `Show calls` that sets `caller_number` (`caller_match: "exact"`). An empty submit shows `Enter the caller's phone number.`
  - Per-report empty titles in `EMPTY_TITLES: Partial<Record<ReportKey, string>>`:
    - `top_callers`: "No caller rang more than once in these dates"
    - `spam_and_blocked`: "No blocked calls or likely spam in these dates"
    - `staff_dial_out`: "Nobody dialled out in these dates"
    - `caller_history`: "No calls from this number in these dates"

    Every other report keeps "No calls match these filters".
  - The Save as template dialog shows `Caller number lists and caller name, company and reference searches aren't saved with a template.` when `number_list.length > 0` or any of the three text filters is set (Ruling 1).
  - `describe.ts`:
    - Labels: `"reports.caller_history_viewed": "Viewed a caller's history"`, `"reports.top_callers_viewed": "Viewed top and repeat callers"`.
    - Summaries: `Caller {ref.slice(0, 8)}`, as `describeCallerData` writes it (:461), and `{rows} callers`.

- [ ] **Step 1: Write the failing tests.**
  `FilterChips.test.tsx`. The `setup` helper (:8-12) gains a `reportKey` argument, default `"call_detail"`.
  ```tsx
  it("takes a pasted list, says what it read, and applies only the numbers", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "Add filter" }));
    await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
    const dialog = screen.getByRole("dialog", { name: "Change caller numbers" });
    await user.type(within(dialog).getByLabelText("Paste numbers, one per line"), "Phone\n0501234567\n0501234568");
    expect(within(dialog).getByRole("status")).toHaveTextContent("2 numbers. 1 line couldn't be read.");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenLastCalledWith({ number_list: ["0501234567", "0501234568"] });
  });
  it("checks the time of day and the wait before applying", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "Add filter" }));
    await user.click(screen.getByRole("menuitem", { name: "Time of day" }));
    const dialog = screen.getByRole("dialog", { name: "Change time of day" });
    await user.type(within(dialog).getByLabelText("From"), "09:00");
    await user.type(within(dialog).getByLabelText("To"), "09:00");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(within(dialog).getByText("Choose a different end time.")).toBeInTheDocument();
    await user.clear(within(dialog).getByLabelText("To"));
    await user.type(within(dialog).getByLabelText("To"), "06:00");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenLastCalledWith({ time_from: "09:00", time_to: "06:00" });
  });
  it("searches a caller name of 2 to 100 characters", async () => {
    const { onChange, user } = setup();
    await user.click(screen.getByRole("button", { name: "Add filter" }));
    await user.click(screen.getByRole("menuitem", { name: "Caller name" }));
    const dialog = screen.getByRole("dialog", { name: "Change caller name" });
    await user.type(within(dialog).getByLabelText("Contains"), "S");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(within(dialog).getByText("Enter 2 to 100 characters.")).toBeInTheDocument();
    await user.type(within(dialog).getByLabelText("Contains"), "am");
    await user.click(within(dialog).getByRole("button", { name: "Apply" }));
    expect(onChange).toHaveBeenLastCalledWith({ caller_name: "Sam" });
  });
  ```
  `ReportPage.test.tsx`. `mockReport(result)` (test-utils.ts:84) returns the calls it saw, and `open` returns `renderRoutes`' `{ user, router }` (test/render.tsx:209).
  ```tsx
  it("sends a pasted number list with the report, never in the address", async () => {
    const calls = mockReport();
    const { user, router } = open("/reports/call_detail");
    await user.click(await screen.findByRole("button", { name: "Add filter" }));
    await user.click(screen.getByRole("menuitem", { name: "Caller numbers" }));
    await user.type(screen.getByLabelText("Paste numbers, one per line"), "0501234567");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(calls.at(-1)!.body.filters.number_list).toEqual(["0501234567"]));
    expect(router.state.location.search).not.toContain("0501234567");
    expect(screen.getByRole("button", { name: "Caller numbers: list of 1" })).toBeInTheDocument();
  });
  it("says caller numbers are being prepared, and hides the downloads", async () => {
    mockReport(makeReportResult({ key: "top_callers", title: "Top and repeat callers", cards: [], tables: [], preparing: true }));
    open("/reports/top_callers");
    expect(await screen.findByRole("heading", { name: "Preparing caller numbers…" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /download/i })).not.toBeInTheDocument();
  });
  it("asks whose calls before running Caller history", async () => {
    const calls = mockReport();
    const { user } = open("/reports/caller_history");
    await user.click(await screen.findByRole("button", { name: "Show calls" }));
    expect(screen.getByText("Enter the caller's phone number.")).toBeInTheDocument();
    expect(calls).toHaveLength(0);
    await user.type(screen.getByLabelText("Caller number"), "0501234567");
    await user.click(screen.getByRole("button", { name: "Show calls" }));
    await waitFor(() => expect(calls.at(-1)!.body.filters).toMatchObject({ caller_number: "0501234567", caller_match: "exact" }));
  });
  ```
  `describe.test.ts`:
  ```ts
  it("describes the caller report views without a number", () => {
    expect(eventLabel("reports.caller_history_viewed")).toBe("Viewed a caller's history");
    expect(eventSummary(event("reports.caller_history_viewed", { caller_ref: "abcdef1234567890" }))).toBe("Caller abcdef12");
    expect(eventSummary(event("reports.top_callers_viewed", { rows: 12, filters: {} }))).toBe("12 callers");
  });
  ```
- [ ] **Step 2: Run the tests.** `cd frontend && npx vitest run src/features/reports src/features/audit`
  Expected: FAIL (no editors, no preparing state, no start form).
- [ ] **Step 3: Implement** as in Interfaces.
  - Errors sit inline under their field with `aria-describedby`, and no toasts (DESIGN.md:410).
  - The status line is `role="status"`.
  - The file input is a native `<input type="file">` behind a visible `Label`. Reading a file fills the textarea, so the person sees and can edit what was read.
- [ ] **Step 4: Run the checks.** `npx vitest run src/features/reports src/features/audit`, `npx tsc -b --noEmit`, `npm run lint`.
  Expected: all pass (apart from the known WaitingAudio case on Node 24).
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/FilterChips.tsx frontend/src/features/reports/FilterChips.test.tsx frontend/src/features/reports/ReportPage.tsx frontend/src/features/reports/ReportPage.test.tsx frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts <Project 1's Save as template dialog file>
  git commit -m "feat(reports): editors for the new filters, a one-run number list, and Preparing caller numbers

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 10: Documentation

**Files:**
- Modify: `README.md:463-479` (the Reports section)
- Modify: `docs/admin-and-settings.md:57` (feature table row) and the Reports architecture notes near the `backend/services/reports/` entries
- Modify: `CHANGELOG.md:7` (`## [Unreleased]`)

- [ ] **Step 1: Write the docs.**
  - README Reports section: say "ten ready-made reports" and list the six new ones in one line each. Use the descriptions from the reports table. Caller history and Top and repeat callers need **View call logs**, on screen, in downloads, templates and scheduled emails. Every view or download of Caller history is recorded in the audit log by a reference to the caller, never the number.
    - Add the filters: caller name, company and reference (contains, 2–100 characters, not saved in templates); wait during transfer; time of day in the organisation's zone; a list of caller numbers, pasted or from a file of up to 1 MB and 5,000 numbers, used for that one view only, never saved in the address, a template or the audit log (which keeps its count).
    - Say that after upgrading, reports that group callers show "Preparing caller numbers…" while older calls are read in the background.
    - Add the known limits: dial-out for department-limited members, and the block list's all-time counts.
  - admin-and-settings.md:
    - Update the Reports row in the feature table to the ten reports.
    - Add a short "Caller numbers" note under the reports architecture text: `call_logs.caller_e164`, `services/caller_numbers.py`, the `caller_numbers` job every minute, its `caller_numbers_backfill` state, the index built at the end, and that a country-code change restarts it.
    - Under permissions, say that the two caller reports need `calls.view` as well as `reports.view`, and that the block list in Spam and blocked needs `calls.block`.
  - CHANGELOG `[Unreleased]` → `### Added`: one bullet for the six reports and one for the filters. `### Changed`: "Repeat callers in the Department summary now count every form of a number as one caller (+971…, 0…)."
- [ ] **Step 2: Check.** `git diff --stat` shows only these three files, and the wording matches the chip and report tables in this plan.
- [ ] **Step 3: Commit.**
  ```
  git add README.md docs/admin-and-settings.md CHANGELOG.md
  git commit -m "docs: more ready-made reports and filters

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
