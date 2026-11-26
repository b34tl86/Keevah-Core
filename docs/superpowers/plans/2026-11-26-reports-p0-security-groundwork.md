# Reports, project 0: security groundwork — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the phase 1 reports weaknesses that templates, background downloads, scheduled emails and the builder would spread: other departments' people shown to a limited member, formulas and markup in downloads, typed caller data in the audit log, email subjects that can break or add headers, no SQLite busy timeout, report runs limited only per address, and a caller-number sort that undoes masking.

**Architecture:** Small changes in place, no new tables. `scoped_filters` gains the viewer's people (from a new `ReportContext.people_departments`); a person filter with nobody left becomes the `NOBODY` sentinel, which matches no call. Put through and Call detail show people outside the viewer's departments as "Other departments". The exporters decide text against numbers by the value's type, not the column's kind, and run every text through `neutralise` (CSV) or a typed string cell (Excel) or `pdf_text` (PDF). A new `services/reports/audit.py` holds the S6 allowlist. `email_service` cleans subjects, builds the message inside its `try`, and takes attachments. A per-person limit helper in `middleware/rate_limit.py` keys report runs and downloads by user.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic, openpyxl (write-only), reportlab 4.5.1, slowapi/limits, Python `email`/`smtplib`; React 19 and Vitest for one frontend change.

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md), section "Project 0: Security groundwork", the Security model (S1, S5, S6, S9) and "Shared names across the plans". Phase 1: [2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md) and [its plan](2026-11-24-reports-phase1.md).

## Global Constraints

- Ships on its own branch as one small release (a patch: v1.17.1). No new tables, columns, routes, permissions or audit actions, so `tests/test_permission_matrix.py`, `CAP_INFO`, `role-caps.json` and `frontend/src/features/audit/describe.ts` don't change.
- SQLite, no Alembic. If a later fix needs schema: tables via models and `Base.metadata.create_all`, columns via `_ensure_column` in `backend/database.py` `run_migrations`, indexes via `CREATE INDEX IF NOT EXISTS`. Large backfills run as batched scheduler jobs, never in the lifespan (S9).
- The shared names are fixed (design, "Shared names across the plans"), and later plans import them:
  - `backend/services/reports/audit.py`: `audit_filters(filters: ReportFilters) -> dict` (this plan adds keyword-only `known_people` and `known_departments`, both defaulting to empty, so the shared call still works).
  - `backend/services/reports/exporters.py`: `neutralise(value: str) -> str` and `pdf_text(value: str) -> str`.
  - `backend/services/email_service.py`: `Attachment(filename: str, content_type: str, path: Path)` (frozen dataclass), `send_email_sync(config, to_email, subject, text_content, html_content, attachments: list[Attachment] | None = None) -> tuple[bool, str]`, `clean_subject(value: str) -> str`.
  - `backend/services/reports/filters.py`: `scoped_filters(filters, scope, people_departments: dict[str, str | None])`.
- New names this plan adds that later plans import (not yet in the design's "Shared names"; the orchestrator adds them there): `filters.NOBODY`, `filters.in_view(department, scope) -> bool`, and `middleware/rate_limit.py` `limit_per_user(item, name, user_id)`, keyed `(name, str(user_id))` (Project 2 uses it for download-status polling with its own name).
- S1: every builder calls `scoped_filters(req.filters, scope, ctx.people_departments)` and `report_query` (which applies `call_service.in_scope`). Never widen: a limited viewer with no directory entry for a name loses that name, and a person filter with nobody left matches no call (`NOBODY`), never every call.
- S5: a value is text when it is a `str`, whatever the column's kind; numbers stay numbers. Text in CSV goes through `neutralise`; in Excel it is a string-typed cell (`data_type = "s"`), never a formula; in a PDF paragraph through `pdf_text`. Column labels, titles, sheet names and the truncation line count as text. Ruling (the design says "neutralised in Excel and CSV"): Excel text is string-typed, not prefixed with `'`. The orchestrator records this in the design's "Decided without the owner (calls to check)" so later plans don't add prefixes. An email attachment's name is the report key and a timestamp only, and its type one of CSV, Excel or PDF; `_sync_send_email` refuses anything else.
- S6: the audit log keeps an allowlist of a report's filters. A caller number is masked (`mask_number`) when it has a digit and `True` when it has none, a free-text search is `True`, a number list is its count, people and departments are kept only when they are the organisation's names and keys (others become a count), and any filter not listed is `True`.
- S9: `PRAGMA busy_timeout = 5000` on every SQLite connection. Running a report on screen: 30 a minute per person. Downloads: 10 a minute per person. Both are keyed by user id, inside the shared 200-a-minute per-address limit (`DefaultRateLimitMiddleware`, `backend/middleware/rate_limit.py:41-60`), which stays.
- Backend tests run in Docker. Every "Run" line below that names test files means:
  `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <test files>"`
- Frontend checks use Node 24: `export PATH=/c/Users/nrivera/tools/node:$PATH; cd frontend && npx vitest run <file>`, then `npx tsc -b --noEmit` and `npm run lint`.
- Known unrelated failures: 2 agent-office cases in `tests/test_permission_matrix.py` on the backend; WaitingAudio "uploads only with the rights confirmation" on Node 24.
- Copy: plain words, sentence case, as DESIGN.md. "Other departments" and "No one by name" are the existing labels (`filters.py:26`, `put_through.py:37`); the 429 text is the existing `LIMIT_EXCEEDED` (`rate_limit.py:17`).
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only; never `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

## Review Focus

1. A staff name listed in two departments (Sara Ali in billing and in support): a support-only manager is offered her and keeps her in the people filter, as the catalogue already does; she is not silently dropped (Task 1).
2. A support lead who asks only for billing's Sara Ali (or any name not in the directory): the report shows no calls and the chip "Person: none in your departments", never every support call with "Person: any" (Task 1).
3. A billing call that tried support and went to Sam Lee: in a support lead's Call detail, "Put through to" reads "Other departments" and the extension is blank (Task 2).
4. A caller whose AI-taken name holds a line break (`"Ann\r\nBcc: …"`): the call summary email used to raise before its `try` and lose the email. It now goes, with a one-line subject and no extra header (Task 9).
5. A time stored as ISO text in a datetime column (`cell_text` accepts it today, `test_report_exporters.py:83`) stays a date in Excel after the "text by type" change, not a string (Task 3).
6. A table title with a leading or trailing apostrophe, a control character, or exactly "History": Excel opens the workbook without "repair" (Task 3).
7. A manager sorted by caller number who then turns on masking: the screen drops the sort, the download follows the screen, and nothing errors (Task 6).

Each has its test in the owning task.

## Security coverage

Threat ids from the threat model whose project letter or "existing weakness" lands in Project 0, and the S-rules this plan enforces. Threats for later projects are listed once at the end with the project that owns them.

| Id | What | Task | Proving test |
|---|---|---|---|
| AZ-5 (people part) | `scoped_filters` narrows `people`; nobody left matches no call; chips never name another department's staff | 1 | `test_scoped_filters_keeps_only_people_in_the_viewers_departments`, `test_a_limited_manager_never_sees_another_departments_people`, `test_asking_only_for_other_departments_people_shows_no_calls` |
| AZ-11 (existing weakness) | Put through "By person" and Call detail's "Put through to" name other departments' staff to a limited member | 2 | `test_put_through_limited_hides_other_department_people`, `test_call_detail_limited_hides_other_department_put_through_to` |
| N1 | Excel cell type follows the value, not the column kind; a string in a numeric column never raises | 3 | `test_xlsx_string_in_numeric_column_is_text` |
| INJ-1 | Excel headers and titles are never formulas | 3 | `test_xlsx_header_and_title_never_formulas` |
| INJ-2 | CSV headers and titles neutralised; numbers stay numbers | 3 | `test_csv_header_and_title_neutralised_and_numbers_stay_numbers`, `test_neutralise_makes_text_formula_safe_and_drops_control_characters` |
| INJ-10 | Sheet names; bar-label clipping cost | 3, 4 | `test_sheet_names_drop_control_characters_edge_quotes_and_history`, `test_a_long_bar_label_clips_quickly` |
| INJ-3 | PDF text escaped before reportlab markup | 4 | `test_pdf_text_escapes_markup_and_drops_control_characters`, `test_pdf_draws_markup_and_control_characters_as_text_everywhere` |
| PDI-2 (audit part) | `_audit_filters` becomes an allowlist; typed text in the number, people or department filter never reaches it | 5 | `test_audit_filters_is_an_allowlist`, `test_no_reports_audit_line_contains_number_or_name_filter` |
| INJ-9 | Audit details carry no typed caller data | 5 | same two tests |
| PDI-5b | Sorting by caller number refused while masked | 6 | `test_caller_sort_refused_when_masked`, `test_a_masked_download_ignores_a_caller_sort`, Vitest "drops a caller-number sort while numbers are masked" |
| AV-9 (run limit) | 30 runs a minute per person, keyed by user | 7 | `test_run_report_31st_call_429` |
| AV-4 / AV-9 weakness "limits keyed by IP" | Downloads keyed by user too | 7 | `test_downloads_are_limited_per_person` |
| AV-3 (busy_timeout part) | SQLite waits for a lock instead of failing | 8 | `test_file_database_waits_for_a_lock` |
| INJ-6 | Subject control characters stripped; message built inside `try` | 9 | `test_clean_subject_strips_control_characters`, `test_send_email_bad_subject_returns_false`, `test_a_call_summary_for_a_caller_named_with_a_line_break_is_sent` |
| INJ-6 (file names) | Download names from report key and timestamp only | — | existing `test_a_csv_download_is_the_reports_rows` (`tests/test_reports_router.py:140`) |
| EX-11 (groundwork) | `send_email_sync` takes attachments, named by report key and timestamp only, of the three download types | 9 | `test_send_email_attaches_files`, `test_send_email_refuses_a_bad_attachment_name_or_type` |
| S1 | Every builder scopes people as well as departments | 1, 2 | Task 1 and 2 tests |
| S5 | Outputs safe to open; enums already fixed (`ExportRequest.format`, `schemas/reports.py:171`) | 3, 4, 9 | Task 3, 4, 9 tests |
| S6 | Allowlist | 5 | Task 5 tests |
| S9 | `busy_timeout`; per-person limits | 7, 8 | Task 7, 8 tests |

Deliberately not covered here:
- **AV-3 (backfills in the lifespan):** `call_facts.backfill` (`main.py:69`) stays. Ruling: it is guarded by its `SystemSetting` flag and has already run on every 1.17.0 install; Project 4's caller-number backfill is the first one built as a scheduler job.
- **EX-6 and EX-7 (existing summary and notes emails without TLS and with caller data in the subject):** design decision 6 keeps those paths. This plan only cleans their subjects (Task 9).
- **AV-1, AV-2, AV-10 (synchronous rendering, 50k rows decrypted for a 5k PDF, thread pools):** Project 2's worker and row caps.
- **`mask_numbers` opt-in:** the design keeps masking the requester's choice on screen; Project 3 forces it for attachments.
- **The rest of threats this plan covers in part:**
  - **PDI-2:** the `report_templates` Finder and adding `reports.%` to caller erase's `_AUDIT_ACTIONS` (`caller_data.py:431-432`) are Project 1's (`test_caller_erase_removes_templates_and_runs_naming_the_number`). Keeping uploaded number lists only as keyed hashes is Project 4's.
  - **AZ-5:** a template runs in the runner's scope, and its caller number is masked for anyone but its owner: Project 1 (`test_shared_template_runs_in_viewer_scope`, `test_saved_tenant_id_ignored`, `test_shared_template_chip_hides_out_of_scope_people`); Project 5 for builder definitions.
  - **AZ-11:** staff dial-out, spam and blocked calls, and top callers: Project 4 (`test_dial_out_hides_other_department_attempts`, `test_spam_report_hides_platform_and_list_without_calls_block`, `test_top_callers_counts_only_scoped_calls`).
  - **AV-4:** the status poll's own per-person limit (through `limit_per_user`), job caps and dedupe: Project 2 (`test_job_status_polling_does_not_consume_default_ip_bucket`, `test_third_job_per_user_429`, `test_tenant_and_global_job_caps`, `test_identical_pending_job_deduplicated`).
  - **AV-9:** an all-organisations run over the row estimate goes to the queue: Project 2. Template caps: Project 1 (`test_template_quota_and_size_cap`).
- **PDI-6, PDI-8, AZ-1–4, AZ-6–10, AZ-12–14, EX-1–5, EX-8–10, EX-12–18, N2, N3, INJ-4, INJ-5, INJ-7, INJ-8, AV-5–8, PDI-1, PDI-3, PDI-4, PDI-5a, PDI-7, PDI-9–15:** Projects 1–5, by their letters.

## Known limits (accepted)

- A name in the staff directory counts as the viewer's when any of its entries is in their departments (as the catalogue's people list already does). Put through itself files a person by the department on the call or attempt, not by the directory.
- People and department keys go into the audit line only when they are in the organisation's directory or department list (after scoping); anything else typed there is recorded as a count. So the line can name staff and departments, never typed text.
- A limited viewer's link that sorts Call detail by "Put through to" keeps the sort in its URL; the server ignores it (newest first), as it does a masked caller-number sort.
- `clean_subject` drops format characters (Cf), so a zero-width joiner inside an emoji or a Persian name is removed from a subject.
- A hand-edited URL that sorts by caller number while masked gets the usual order (newest first), as an unknown sort already does (`call_detail.py:102-104`).

---

### Task 1: The viewer's people: `scoped_filters` narrows people, and chips never name another department's staff

**Files:**
- Modify: `backend/services/reports/filters.py:73-78` (`scoped_filters`), `:159-160` (`_clauses`' people clause), `:192-197` (`report_query`), `:216-217` and `:227-230` (`filter_chips`' docstring and person chip)
- Modify: `backend/services/reports/registry.py:16-29` (`ReportContext`)
- Modify: `backend/services/reports/call_detail.py:98`, `department_summary.py:161`, `messages.py:44`, `put_through.py:72`
- Modify: `backend/routers/reports.py:85-89` (`_people`), `:104-116` (`_context`)
- Modify: `CHANGELOG.md` (`## [Unreleased]`)
- Test: `tests/test_report_filters.py` (new test; update the calls at `:163`, `:164`, `:260`), `tests/test_reports_router.py`

**Interfaces:**
- Consumes: `OrgScope.departments` (`backend/services/scope.py`), `Tenant.staff_directory` (list of `{name, extension, department}`).
- Produces:
  - `NOBODY = "\x00"` in `filters.py`: the person filter of a limited viewer who asked for people and has none left. No stored name can equal it, and `PersonFilter` never lets a request carry it (`min_length=1` text, and it only ever goes in through `model_copy`).
  - `scoped_filters(filters: ReportFilters, scope: OrgScope, people_departments: dict[str, str | None]) -> ReportFilters`. For `scope.departments is None`, the filters unchanged, and `people_departments` is unused (so an operator's all-organisations view, where a name can sit in several organisations, needs no rule for it). Otherwise `departments` keeps only the viewer's (as today) and `people` keeps, in the order asked, only names whose `people_departments.get(name)` is in `scope.departments`. A name missing from the map is dropped. When `filters.people` was non-empty and none survives, `people` is `[NOBODY]` (through `model_copy`, which skips validation): never `[]`, which means any person.
  - `_clauses`: `people == [NOBODY]` adds `false()`. Put through's `chosen` needs no change: no person equals `NOBODY`, so it rejects every call and try.
  - `filter_chips`: `people == [NOBODY]` gives the chip `"Person: none in your departments"`.
  - `ReportContext.people_departments: dict[str, str | None] = field(default_factory=dict)`: each staff name in view to its department.
  - `routers/reports.py` `_people_departments(tenants: list[Tenant], scope: OrgScope) -> dict[str, str | None]`. For a name listed more than once, the first entry in the viewer's departments wins, else the first listed (this matters only for a limited viewer, who sees one organisation). Project 2 moves it with `_context` into `render.py`.
  - `report_query` re-applies only the department narrowing (a private `_own_departments(filters, scope)`), as today. People narrowing matters for chips and for what counts, which take `scoped_filters` output.

- [ ] **Step 1: Write the failing tests.**

  In `tests/test_report_filters.py`, change the three existing calls to pass `{}` as the third argument (`:163`, `:164`, `:260`), and add:
  ```python
  PEOPLE = {"Omar Haddad": "support", "Sara Ali": "billing", "Lina Park": None}

  def test_scoped_filters_keeps_only_people_in_the_viewers_departments(db, owner, staff_limited, tenant):
      asked = ReportFilters(people=["Sara Ali", "Omar Haddad", "Lina Park", "Nobody Listed"])
      limited, full = scope_for(db, staff_limited, tenant), scope_for(db, owner, tenant)
      assert scoped_filters(asked, limited, PEOPLE).people == ["Omar Haddad"]
      assert scoped_filters(asked, full, PEOPLE).people == asked.people  # full access: as asked
      assert scoped_filters(asked, limited, {}).people == [NOBODY]  # no directory: nobody, never everybody
      assert scoped_filters(ReportFilters(people=["Sara Ali"]), limited, PEOPLE).people == [NOBODY]
      assert scoped_filters(ReportFilters(), limited, PEOPLE).people == []  # nobody asked for: any of theirs
  ```
  (import `NOBODY` from `backend.services.reports.filters`.)
  In `tests/test_reports_router.py` (add `import json`), using the `lead`, `directory` and `calls` fixtures (`:31-50`):
  ```python
  def test_a_limited_manager_never_sees_another_departments_people(app, lead, directory, calls):
      body = run(authenticate(TestClient(app), lead), "department_summary",
                 filters={**DAY, "people": ["Sara Ali", "Omar Haddad"]}).json()
      assert "Person: Omar Haddad" in body["chips"]
      assert "Sara Ali" not in json.dumps(body, ensure_ascii=False)

  def test_a_name_listed_in_two_departments_counts_as_the_viewers(app, db, tenant, lead, directory):
      tenant.staff_directory = [*tenant.staff_directory,
                                {"name": "Sara Ali", "extension": "204", "department": "support"}]
      db.commit()
      lead_client = authenticate(TestClient(app), lead)
      assert "Sara Ali" in lead_client.get("/api/reports").json()["people"]
      chips = run(lead_client, "department_summary", filters={**DAY, "people": ["Sara Ali"]}).json()["chips"]
      assert "Person: Sara Ali" in chips

  def test_asking_only_for_other_departments_people_shows_no_calls(app, lead, directory, calls):
      lead_client = authenticate(TestClient(app), lead)
      detail = run(lead_client, "call_detail", filters={**DAY, "people": ["Sara Ali"]}).json()
      assert detail["tables"][0]["total_rows"] == 0  # not the support call, which went to no one by name
      assert "Person: none in your departments" in detail["chips"] and "Person: any" not in detail["chips"]
      put = run(lead_client, "put_through", filters={**DAY, "people": ["Sara Ali"]}).json()
      assert [t["rows"] for t in put["tables"]] == [[], []]
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_filters.py tests/test_reports_router.py`
  Expected: FAIL. `scoped_filters()` takes 2 positional arguments (and `NOBODY` can't be imported); the router test finds "Sara Ali" in the chips. Without the sentinel, `test_asking_only_for_other_departments_people_shows_no_calls` fails with `total_rows == 1` and "Person: any".
- [ ] **Step 3: Implement.**
  - `filters.py`: `NOBODY`, `scoped_filters`, the `_clauses` case and the chip as in Interfaces; `_own_departments(filters, scope)` is today's body, and `report_query` calls it in place of `scoped_filters`. Update `filter_chips`' docstring: give it `scoped_filters(...)`'s output so a limited viewer never sees another department's key or person.
  - `registry.py`: add the field after `for_export`, with `from dataclasses import dataclass, field`.
  - The four builders: `scoped_filters(req.filters, scope, ctx.people_departments)`.
  - `routers/reports.py`: add `_people_departments`. `_people(tenants, scope)` becomes the map's names with `scope.departments is None or department in scope.departments`, sorted by `str.casefold` (the catalogue keeps its output). `_context` sets `people_departments=_people_departments(tenants, scope)`.
  - `CHANGELOG.md`, under `## [Unreleased]`, add a `### Security` heading and: `- **Reports keep to each person's departments.** A department-limited member's person filter keeps only people in their departments; asking only for someone else's shows no calls.`
- [ ] **Step 4: Run the reports suites.** Run: `tests/test_report_filters.py tests/test_reports_router.py tests/test_report_builders.py tests/test_report_department_summary.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/filters.py backend/services/reports/registry.py backend/services/reports/call_detail.py backend/services/reports/department_summary.py backend/services/reports/messages.py backend/services/reports/put_through.py backend/routers/reports.py tests/test_report_filters.py tests/test_reports_router.py CHANGELOG.md
  git commit -m "fix(reports): a department-limited viewer's people filter keeps only their departments' staff

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: Put through and Call detail show people outside the viewer's departments as "Other departments"

**Files:**
- Modify: `backend/services/reports/filters.py` (`in_view`, beside `department_cell` at `:60-67`)
- Modify: `backend/services/reports/put_through.py:92-96` (`add_both`), `:105` (the `by_person` table)
- Modify: `backend/services/reports/call_detail.py:32-37` (`SORTABLE`), `:61` (`COLUMNS`), `:100-113` (the sort and the rows)
- Modify: `README.md` (`### Reports`, after the Downloads bullet, `:474`), `CHANGELOG.md`
- Test: `tests/test_report_builders.py`, `tests/test_reports_router.py`

**Interfaces:**
- Consumes: `OTHER_DEPARTMENTS_LABEL` (`filters.py:26`), `NO_ONE` (`put_through.py:37`).
- Produces:
  - `in_view(department: str | None, scope: OrgScope) -> bool` in `filters.py`: `scope.departments is None or department in scope.departments` (None is out of view for a limited scope, as `department_cell` treats it). `department_cell` keeps its output.
  - Put through: in "By person", a call or try counts under its person only when `in_view` its department (the call's `department` for a call put through, the attempt's `department` for a try). Otherwise it counts under `"Other departments"`, which sorts last. "By person" and "By department" still receive the same counts, so their totals agree.
  - Call detail: for a call whose `department` is not `in_view`, a non-empty `put_through_to` becomes `"Other departments"` and `transferred_to_extension` becomes `None`. `LIMITED_UNSORTABLE = frozenset({"put_through_to"})`: for a limited scope, a sort on it falls back to newest first and the column comes back `sortable=False` (`Column.model_copy`), since the order would give the names away.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builders.py` (`SAM_COLD` and `ANA_NO_ANSWER` at `:18-21`, `req` at `:31`; `SUPPORT_DECLINED` and `context` from `tests/report_helpers.py:12` and `:28-32`):
  ```python
  def test_put_through_limited_hides_other_department_people(db, owner, staff_limited, tenant):
      omar = {**SUPPORT_DECLINED, "person": "Omar Haddad", "outcome": "put_through"}
      report_call(db, tenant, disposition=Disposition.transferred, department="billing", put_through_to="Sam Lee",
                  transfer_attempts=[SUPPORT_DECLINED, ANA_NO_ANSWER, SAM_COLD])  # in view: offered to support
      report_call(db, tenant, disposition=Disposition.transferred, department="support",
                  put_through_to="Omar Haddad", transfer_attempts=[omar])
      r = build_put_through(db, scope_for(db, staff_limited, tenant), req(), context(departments=("support",)))
      people, depts = r.tables
      assert [row["name"] for row in people.rows] == ["Omar Haddad", "No one by name", "Other departments"]
      assert people.rows[-1] == {"name": "Other departments", "put_through": 1, "warm": 0, "cold": 1,
                                 "not_answered": 1, "declined": 0}  # Sam's call and Ana's try
      assert people.total == depts.total
      assert "Sam" not in r.model_dump_json() and "Ana" not in r.model_dump_json()
      everyone = build_put_through(db, scope_for(db, owner, tenant), req(), context()).tables[0]
      assert {"Sam Lee", "Ana Diaz", "Omar Haddad"} <= {row["name"] for row in everyone.rows}
  ```
  In `tests/test_reports_router.py`:
  ```python
  def test_call_detail_limited_hides_other_department_put_through_to(app, db, tenant, owner_client, lead, directory):
      declined = {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}
      make_call_log(db, tenant, disposition=Disposition.transferred, department="billing", put_through_to="Sam Lee",
                    transferred_to_extension="1001", transfer_attempts=[declined, *put_through("billing")])
      lead_client = authenticate(TestClient(app), lead)
      body = lead_client.post("/api/reports/call_detail", headers=CSRF,
                              json={"filters": DAY, "sort": "put_through_to"}).json()
      (row,) = body["tables"][0]["rows"]  # in view: it was offered to support
      assert (row["put_through_to"], row["transferred_to_extension"]) == ("Other departments", None)
      assert "Sam Lee" not in json.dumps(body, ensure_ascii=False)
      assert "put_through_to" not in [c["key"] for c in body["tables"][0]["columns"] if c["sortable"]]
      assert run(owner_client).json()["tables"][0]["rows"][0]["put_through_to"] == "Sam Lee"
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_builders.py::test_put_through_limited_hides_other_department_people tests/test_reports_router.py::test_call_detail_limited_hides_other_department_put_through_to`
  Expected: FAIL, the rows name "Sam Lee" and "Ana Diaz"; Call detail shows "Sam Lee" and extension "1001".
- [ ] **Step 3: Implement.**
  - `filters.py`: `in_view` as in Interfaces.
  - `build_put_through`: `add_both` files `people` under `person or NO_ONE` when `in_view(department, scope)`, else `OTHER_DEPARTMENTS_LABEL`. Build "By person" with `_table("by_person", "By person", "Person", people, (OTHER_DEPARTMENTS_LABEL,))`.
  - `build_call_detail`: the row's `put_through_to` and `transferred_to_extension` as in Interfaces; `unsortable = LIMITED_UNSORTABLE if scope.departments is not None else frozenset()`. A `req.sort` in `unsortable` takes the unknown-sort fallback, and `columns` mark those keys `sortable=False`. Task 6 adds the masked set to `unsortable`.
  - `README.md`, after the Downloads bullet: `- A department-limited member sees people outside their departments as **Other departments** in Put through and Call detail, and the person filter offers and keeps only their departments' people.`
  - `CHANGELOG.md`, under `### Security`, extend Task 1's entry with: `Put through and Call detail show anyone else as **Other departments**.`
- [ ] **Step 4: Run the builder and router suites.** Run: `tests/test_report_builders.py tests/test_reports_router.py`
  Expected: all pass, including the existing put-through tests (`:113-203`).
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/filters.py backend/services/reports/put_through.py backend/services/reports/call_detail.py tests/test_report_builders.py tests/test_reports_router.py README.md CHANGELOG.md
  git commit -m "fix(reports): Put through and Call detail show people outside a limited member's departments as Other departments

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: Spreadsheets never hold a formula: text by type, headers, titles and sheet names

**Files:**
- Modify: `backend/services/reports/exporters.py:55-67` (`cell_text`), `:71-87` (`to_csv`), `:99-108` (`_sheet_title`), `:111-133` (`_xlsx_cell`), `:136-154` (`_write_sheet`), `:157-168` (`to_xlsx`)
- Modify: `README.md`, `CHANGELOG.md`
- Test: `tests/test_report_exporters.py`

**Interfaces:**
- Consumes: `csv_safe` (`backend/services/csv_export.py:11-17`), `_NOT_XML` (`exporters.py:96`).
- Produces:
  - `neutralise(value: str) -> str`: `csv_safe(_NOT_XML.sub("", value))`. Control characters go first, so `"\x01=x"` becomes `"'=x"`.
  - `cell_text(column, value, zone) -> str`: a `str` value is returned as it is (CSV and PDF then treat it as text), except an ISO time in a `datetime` column, which keeps today's path. Nothing raises on a string in a numeric column.
  - `_is_iso_time(column: Column, value: str) -> bool`: `column.kind == "datetime"` and `datetime.fromisoformat(value)` succeeds.
  - `_xlsx_text(ws, value: str, bold: Font | None = None) -> WriteOnlyCell`: `_NOT_XML` removed, `data_type = "s"`, bold when given. Ruling: Excel text is typed as a string, not prefixed with `'`. Excel never runs a string-typed cell, and names stay readable; CSV, which has no types, gets the prefix.
  - `_xlsx_cell`: a `str` value (but an ISO time in a datetime column) goes to `_xlsx_text`, whatever the kind. Numeric kinds (`int`, `percent`, `duration`) take only `int`, `float` or `None`; any other value becomes `_xlsx_text(ws, str(value))`. A `text` column's non-string value becomes `_xlsx_text(ws, str(value))`, as today.
  - CSV: header labels, the no-table title and `TRUNCATED` go through `neutralise`. A data cell is `neutralise(cell_text(...))` when its value is a `str`, else `cell_text(...)` as it is, so `-12` stays `-12`.
  - Excel: the header row, the no-table title and the `TRUNCATED` line are `_xlsx_text` cells.
  - `_sheet_title`: removes `_NOT_XML`, then the `_SHEET_NAME_BAD` characters, cuts to 31, then strips `'` from both ends; empty gives `"Report"`. `to_xlsx` starts `taken` as `{"history"}`, since Excel reserves that name.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_exporters.py` (add `import zipfile`, and import `neutralise`):
  ```python
  EVIL = ["=1+1", "+cmd", "@SUM(A1)", "\x01x", "-2+3"]

  def formulas(xlsx: bytes) -> list[str]:
      """Sheets that hold a formula element anywhere."""
      with zipfile.ZipFile(io.BytesIO(xlsx)) as z:
          return [n for n in z.namelist() if n.startswith("xl/worksheets/") and b"<f>" in z.read(n)]

  def test_neutralise_makes_text_formula_safe_and_drops_control_characters():
      assert [neutralise(v) for v in ("=1+1", "+cmd", "@SUM(A1)", "\x01=x", "-2+3", "\t=1", "Billing", "a￾b")] \
          == ["'=1+1", "'+cmd", "'@SUM(A1)", "'=x", "'-2+3", "'\t=1", "Billing", "ab"]

  def test_xlsx_header_and_title_never_formulas():
      columns = [Column(key=f"c{i}", label=label, kind="text") for i, label in enumerate(EVIL)]
      evil = Table(key="t", title="=1+1", columns=columns, rows=[{"c0": "x"}], total_rows=1, page=1, page_size=1)
      xlsx = to_xlsx(sample(tables=[evil], truncated=True))
      ws = load_workbook(io.BytesIO(xlsx)).worksheets[0]
      assert [(c.value, c.data_type) for c in ws[1]] == \
          [("=1+1", "s"), ("+cmd", "s"), ("@SUM(A1)", "s"), ("x", "s"), ("-2+3", "s")]
      assert ws.title == "=1+1" and ws.cell(row=ws.max_row, column=1).data_type == "s"
      bare = to_xlsx(sample(tables=[]).model_copy(update={"title": "=1+1"}))
      assert load_workbook(io.BytesIO(bare)).active["A1"].data_type == "s"
      assert formulas(xlsx) == formulas(bare) == []

  def test_xlsx_string_in_numeric_column_is_text():
      row = {key: "=1+1" for key in ("department", "calls", "rate", "avg", "started", "returned")}
      result = sample(rows=[row, {"department": "Billing", "started": "2026-11-23T05:30:00"}])
      xlsx = to_xlsx(result)
      ws = load_workbook(io.BytesIO(xlsx))["Departments"]
      assert [(c.value, c.data_type) for c in ws[2]] == [("=1+1", "s")] * 6
      assert ws["E3"].value == datetime(2026, 11, 23, 9, 30) and ws["E3"].is_date  # ISO text stays a time
      assert formulas(xlsx) == []
      assert csv_rows(result)[1] == ["'=1+1"] * 6
      assert to_pdf(result)[:4] == b"%PDF"  # drawn as text, never a crash

  def test_csv_header_and_title_neutralised_and_numbers_stay_numbers():
      columns = [Column(key="name", label="=1+1", kind="text"), Column(key="change", label="\x01@x", kind="int")]
      t = Table(key="t", title="T", columns=columns, rows=[{"name": "-12", "change": -12}], total_rows=1, page=1,
                page_size=1)
      rows = csv_rows(sample(tables=[t]))
      assert rows[0] == ["'=1+1", "'@x"]
      assert rows[1] == ["'-12", "-12"]  # a caller's text is neutralised; a number stays a number
      assert csv_rows(sample(tables=[]).model_copy(update={"title": "+cmd"}))[0] == ["'+cmd"]

  def test_sheet_names_drop_control_characters_edge_quotes_and_history():
      wb = load_workbook(io.BytesIO(to_xlsx(sample(tables=[table("'Quoted'"), table("a\x01b"), table("History")]))))
      assert wb.sheetnames == ["Quoted", "ab", "History (2)"]
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_exporters.py`
  Expected: FAIL at import (`neutralise` doesn't exist). After a stub, the header cells come back with `data_type == "f"`; the numeric-column row raises `TypeError` at `value < 3600` in the duration branch of `_xlsx_cell`, and `"=1+1"` in the percent column becomes a formula cell.
- [ ] **Step 3: Implement** the Interfaces above in `exporters.py`. Docs:
  - `README.md`, after Task 2's bullet: `- Text in Excel and CSV downloads is never run as a formula.`
  - `CHANGELOG.md`, under `### Security`: `- **Downloads are safe to open.** Excel and CSV never hold a formula, in any column, header, title or sheet name, and numbers stay numbers.`
- [ ] **Step 4: Run the exporter and router suites.** Run: `tests/test_report_exporters.py tests/test_reports_router.py`
  Expected: all pass, including `test_csv_is_the_main_table_as_shown_and_formula_safe` (`:89`) and `test_xlsx_keeps_numbers_as_numbers_and_text_as_text` (`:102`), unchanged.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/exporters.py tests/test_report_exporters.py README.md CHANGELOG.md
  git commit -m "fix(reports): Excel and CSV never hold a formula, in headers, titles, sheet names or any column

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: PDF text is never markup, and a long label clips quickly

**Files:**
- Modify: `backend/services/reports/exporters.py:235-245` (`visual`), `:263-267` (`_para`), `:283-288` (`_clip`), `:377-394` (`_heatmap` labels), `:397-404` (`_pdf_cell`)
- Modify: `CHANGELOG.md`
- Test: `tests/test_report_exporters.py`

**Interfaces:**
- Consumes: `_NOT_XML` and `escape` (`exporters.py:9`, `:96`).
- Produces:
  - `pdf_text(value: str) -> str`: `escape(_NOT_XML.sub("", value))`, for text inside reportlab paragraph markup. `_para` uses it for each run in place of `escape(run)`.
  - Every literal path draws without `_NOT_XML` characters too: `visual` removes them first (it feeds `_para`, `_placed` and `_width`), and so do `_pdf_cell` and the heatmap's row and column labels.
  - `CLIP_CHARS = 200` and `_clip(text, width, size) -> str`, which never measures more than `CLIP_CHARS` characters:
    ```python
    def _clip(text: str, width: float, size: float) -> str:
        if len(text) <= CLIP_CHARS and _width(text, size) <= width:
            return text
        low, high = 0, min(len(text), CLIP_CHARS)  # the longest prefix that fits with "…"
        while low < high:
            mid = (low + high + 1) // 2
            if _width(text[:mid] + "…", size) <= width:
                low = mid
            else:
                high = mid - 1
        return text[:low] + "…"
    ```

- [ ] **Step 1: Write the failing tests** in `tests/test_report_exporters.py`. The module already has a local `pdf_text(pdf: bytes)` helper (`:76`), so call the new function as `exporters.pdf_text`.
  ```python
  MARKUP = '<b>x</b> & </para><font name="Bogus">'

  def test_pdf_text_escapes_markup_and_drops_control_characters():
      assert exporters.pdf_text('<b>x</b> & "q"\x01￾') == '&lt;b&gt;x&lt;/b&gt; &amp; "q"'

  def test_pdf_draws_markup_and_control_characters_as_text_everywhere():
      evil = MARKUP + "\x01￾"
      column = Column(key="name", label=evil, kind="text")
      t = Table(key="t", title=evil, columns=[column], rows=[{"name": evil}], total_rows=1, page=1, page_size=1)
      result = sample(tables=[t]).model_copy(update={
          "title": evil, "subtitle": evil, "organisation": evil, "generated_by": evil, "period_label": evil,
          "chips": [evil], "cards": [Card(key="c", label=evil, value=1, display="1", note=evil)],
          "bars": StackedBars(title=evil, series=[Series(key="s", label=evil)],
                              rows=[BarRow(label=evil, values=[1], total=1)]),
          "heatmap": Heatmap(title=evil, rows=[evil], columns=["09:00"], values=[[1]])})
      text = pdf_text(to_pdf(result))
      assert text.count("<b>x</b> &") >= 8  # drawn as text in the title, headings, chips, cards, labels and cells
      assert "&lt;" not in text and "&amp;" not in text  # escaped once, never shown escaped

  def test_a_long_bar_label_clips_quickly():
      started = time.monotonic()
      clipped = exporters._clip("x" * 5_000, 142, 8)
      assert time.monotonic() - started < 0.2
      assert clipped.endswith("…") and exporters._width(clipped, 8) <= 142
      assert exporters._clip("Billing", 142, 8) == "Billing"
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_exporters.py`
  Expected: FAIL. `exporters.pdf_text` doesn't exist, and `_clip` on 5,000 characters takes seconds.
- [ ] **Step 3: Implement** the Interfaces above. In `CHANGELOG.md`, add to Task 3's "Downloads are safe to open" entry: `PDF text is always drawn as text.`
- [ ] **Step 4: Run the exporter suite.** Run: `tests/test_report_exporters.py`
  Expected: all pass, including `test_pdf_numbers_every_page_and_survives_markup_in_data` (`:158`), `test_pdf_prints_arrows_and_arabic_names` (`:152`) and `test_a_pdf_at_the_pdf_limit_renders_within_a_request` (`:174`).
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/exporters.py tests/test_report_exporters.py CHANGELOG.md
  git commit -m "fix(reports): PDF text is escaped and cleaned everywhere, and long labels clip in constant time

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: The audit log keeps an allowlist of a report's filters

**Files:**
- Create: `backend/services/reports/audit.py`
- Modify: `backend/routers/reports.py:138-143` (remove `_audit_filters`), `:146-162` (`export_report`)
- Modify: `CHANGELOG.md`
- Test: `tests/test_report_audit.py` (new), `tests/test_reports_router.py`

**Interfaces:**
- Consumes: `mask_number` (`filters.py:257`), `NO_DEPARTMENT`, `scoped_filters` from Task 1, `ReportContext.people_departments` and `department_labels`.
- Produces:
  - `KEPT: frozenset[str]`, the fields kept as given: `range`, `date_from`, `date_to`, `hours`, `outcomes`, `caller_match`, `callers`, `include_test`, `returned`, `min_seconds`, `max_seconds`, `needs_attention`, `flagged`, `spam`, `mask_numbers`, `tenant_id`. Later plans add their non-caller fields here (Project 4: wait and time-of-day).
  - `COUNTED: frozenset[str] = frozenset({"number_list"})`.
  - `audit_filters(filters: ReportFilters, *, known_people: frozenset[str] = frozenset(), known_departments: frozenset[str] = frozenset()) -> dict`. It starts from `filters.model_dump(mode="json", exclude_defaults=True)`:
    - a field in `KEPT` is kept as given;
    - `caller_number` is `mask_number(...)` when it has a decimal digit, else `True` (a value with no digit, such as a name or `sip:` address, would come back from `mask_number` as typed);
    - `people` keeps, in order, only names in `known_people`, and `departments` only keys in `known_departments`; the rest become `people_unknown` / `departments_unknown`, their count (left out at 0; `NOBODY` counts as unknown). With the defaults, every entry is a count;
    - a field in `COUNTED` is `len(...)`, and any other field is `True`. So Project 4's `caller_name`, `caller_company` and `caller_reference` are recorded as `True` without a change here.
  - `export_report` records `audit_filters(scoped_filters(filters, scope, ctx.people_departments), known_people=frozenset(ctx.people_departments), known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})`: what the report used. Ruling: a limited member's out-of-scope keys and names never reach the log, and nobody's typed text does.

- [ ] **Step 1: Write the failing tests.**

  `tests/test_report_audit.py`:
  ```python
  from datetime import date

  from backend.schemas.reports import ReportFilters
  from backend.services.reports.audit import audit_filters


  class Later(ReportFilters):
      """The shape Project 4 adds: free-text searches and a number list, plus a filter nobody has listed yet."""
      caller_name: str | None = None
      caller_company: str | None = None
      caller_reference: str | None = None
      number_list: list[str] = []
      notes: str | None = None


  def test_audit_filters_is_an_allowlist():
      f = Later(range="custom", date_from=date(2026, 11, 1), date_to=date(2026, 11, 2), departments=["support"],
                people=["Omar Haddad"], outcomes=["voicemail"], caller_number="+971505550101",
                caller_match="starts_with", min_seconds=60, mask_numbers=True, tenant_id=3, caller_name="Ahmed Ali",
                caller_company="Harbourline", caller_reference="INV-1", number_list=["+15550001111"] * 3,
                notes="secret")
      known = {"known_people": frozenset({"Omar Haddad"}), "known_departments": frozenset({"support"})}
      assert audit_filters(f, **known) == {
          "range": "custom", "date_from": "2026-11-01", "date_to": "2026-11-02", "departments": ["support"],
          "people": ["Omar Haddad"], "outcomes": ["voicemail"], "caller_number": "•••101",
          "caller_match": "starts_with", "min_seconds": 60, "mask_numbers": True, "tenant_id": 3,
          "caller_name": True, "caller_company": True, "caller_reference": True, "number_list": 3, "notes": True}
      assert audit_filters(ReportFilters()) == {}
      typed = ReportFilters(people=["Omar Haddad", "Ahmed Ali"], departments=["Ahmed Ali"], caller_number="Ahmed Ali")
      assert audit_filters(typed, **known) == {"people": ["Omar Haddad"], "people_unknown": 1, "departments": [],
                                               "departments_unknown": 1, "caller_number": True}
      assert audit_filters(typed)["people_unknown"] == 2  # no known names given: only counts
  ```
  `tests/test_reports_router.py`:
  ```python
  def test_no_reports_audit_line_contains_number_or_name_filter(app, owner_client, lead, db, directory, calls):
      export(owner_client, "csv", caller_number="+15550001111")
      export(owner_client, "xlsx", caller_number="+1555000", caller_match="starts_with")
      export(owner_client, "csv", caller_number="Ahmed Ali", caller_match="starts_with", people=["Ahmed Ali"],
             departments=["Ahmed Ali"])
      export(authenticate(TestClient(app), lead), "csv", people=["Sara Ali"])
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
      assert len(lines) == 4
      for line in lines:
          details = json.dumps(line.details, ensure_ascii=False)
          assert not any(typed in details for typed in ("5550001111", "+1555000", "Ahmed", "Sara Ali"))
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_audit.py tests/test_reports_router.py`
  Expected: FAIL with `ModuleNotFoundError: No module named 'backend.services.reports.audit'`, and the router test finds "Ahmed" (the digit-less caller number and the owner's typed person) and "Sara Ali" (the lead's raw filter) in the details.
- [ ] **Step 3: Implement** `audit.py` as in Interfaces, with a module docstring naming S6. In `export_report`, build `ctx` once and pass it to `report.build`, then record the `audit_filters(...)` call above. Remove `_audit_filters` and the now-unused `mask_number` import. In `CHANGELOG.md`, under `### Security`: `- **The audit log keeps less.** A download's audit line keeps a fixed list of its filters: the caller number masked, as before; people and departments only when they are the organisation's; and anything else typed recorded only as used.`
- [ ] **Step 4: Run.** Run: `tests/test_report_audit.py tests/test_reports_router.py tests/test_audit.py`
  Expected: all pass. `test_every_download_is_audited_without_the_callers_number` (`:173`) is unchanged.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/audit.py backend/routers/reports.py tests/test_report_audit.py tests/test_reports_router.py CHANGELOG.md
  git commit -m "fix(reports): the audit log keeps an allowlist of report filters, never typed caller data

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Sorting by caller number is refused while numbers are masked

**Files:**
- Modify: `backend/services/reports/call_detail.py:102-104` (the sort), `:114-116` (the columns)
- Modify: `frontend/src/features/reports/useReportFilters.ts:64-68` (`SORTABLE`), `:157-165` (`parseReportView`), `:202` (the `view` memo)
- Modify: `README.md`, `CHANGELOG.md`
- Test: `tests/test_report_builders.py`, `tests/test_reports_router.py`, `frontend/src/features/reports/useReportFilters.test.tsx`

**Interfaces:**
- Consumes: `f.mask_numbers` (the scoped filters in `build_call_detail`), Task 2's `unsortable`.
- Produces:
  - `call_detail.MASKED_UNSORTABLE = frozenset({"caller_id"})`. While `f.mask_numbers`, it joins `unsortable`: a sort on one of them falls back to newest first (`started_at`, descending), as an unknown sort does, and those columns come back with `sortable=False`, so the screen offers no sort. Ruling: not a 422, so a shared link with `sort=caller_id` still opens when someone turns masking on.
  - Rule: `MASKED_UNSORTABLE` holds every sortable column whose value goes through `shown_number`. `callback_number` is masked too but isn't in `SORTABLE`, so it isn't listed. A comment beside `SORTABLE` in `call_detail.py` and in `useReportFilters.ts` says so, so Project 5's builder doesn't miss one.
  - Frontend: `parseReportView(params: URLSearchParams, masked = false): ReportView` drops a `caller_id` sort when `masked` (a `MASKED_UNSORTABLE` set beside `SORTABLE`, naming the server's). `useReportFilters` passes `filters.mask_numbers`, so the table, the request and the download agree.

- [ ] **Step 1: Write the failing tests.**

  `tests/test_report_builders.py`:
  ```python
  def test_caller_sort_refused_when_masked(db, owner, tenant):
      for hour, number in ((10, "+971505550333"), (11, "+971505550111"), (12, "+971505550222")):
          report_call(db, tenant, started_at=datetime(2026, 11, 20, hour), caller_id=number)
      scope = scope_for(db, owner, tenant)
      plain = build_call_detail(db, scope, req(sort="caller_id", desc=False), context()).tables[0]
      assert [row["caller_id"][-3:] for row in plain.rows] == ["111", "222", "333"]
      masked = build_call_detail(db, scope, req(sort="caller_id", desc=False, mask_numbers=True), context()).tables[0]
      assert [row["started_at"].hour for row in masked.rows] == [12, 11, 10]  # newest first, never by number
      assert "caller_id" not in [c.key for c in masked.columns if c.sortable]
  ```
  `tests/test_reports_router.py`:
  ```python
  def test_a_masked_download_ignores_a_caller_sort(owner_client, calls):
      resp = owner_client.post("/api/reports/call_detail/export", headers=CSRF, json={
          "filters": {**DAY, "mask_numbers": True}, "format": "csv", "sort": "caller_id", "desc": False})
      numbers = [row[1] for row in list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))[1:]]
      assert numbers == ["•••222", "•••111"]  # newest first; sorted by number it would be 111, 222
  ```
  `frontend/src/features/reports/useReportFilters.test.tsx`:
  ```ts
  it("drops a caller-number sort while numbers are masked", () => {
    expect(parseReportView(new URLSearchParams("sort=caller_id"), true).sort).toBeNull();
    expect(parseReportView(new URLSearchParams("sort=caller_id"), false).sort).toBe("caller_id");
    expect(parseReportView(new URLSearchParams("sort=started_at&desc=false"), true)).toEqual({ page: 1, sort: "started_at", desc: false });
  });
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_report_builders.py tests/test_reports_router.py`, then `export PATH=/c/Users/nrivera/tools/node:$PATH; cd frontend && npx vitest run src/features/reports/useReportFilters.test.tsx`
  Expected: FAIL. The masked rows come back sorted by number, and `parseReportView` keeps `caller_id`.
- [ ] **Step 3: Implement** the Interfaces above. In `useReportFilters`, the `view` memo depends on `[searchParams, filters.mask_numbers]`. Docs:
  - `README.md`, after Task 3's bullet: `- While caller numbers are masked, Call detail can't be sorted by caller number, because the order would give the numbers away.`
  - `CHANGELOG.md`, under `## [Unreleased]`, add a `### Changed` heading after `### Security`, and: `- **No sorting by caller number while numbers are masked.** The order would give the numbers away.`
- [ ] **Step 4: Run.** The same commands, then `npx tsc -b --noEmit` and `npm run lint` in `frontend/`.
  Expected: all pass. `test_a_download_follows_the_sort_on_screen` (`:155`) is unchanged, since it doesn't mask.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/call_detail.py tests/test_report_builders.py tests/test_reports_router.py frontend/src/features/reports/useReportFilters.ts frontend/src/features/reports/useReportFilters.test.tsx README.md CHANGELOG.md
  git commit -m "fix(reports): no sorting by caller number while numbers are masked, since the order gives them away

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: Report runs and downloads are limited per person, not per address

**Files:**
- Modify: `backend/middleware/rate_limit.py` (a helper after `rate_limit_handler`, `:32-37`)
- Modify: `backend/routers/reports.py:39` (limits), `:130-135` (`run_report`), `:146-149` (`export_report`'s decorator)
- Modify: `README.md`, `docs/admin-and-settings.md:510-511` (the two report rows of the permission matrix), `CHANGELOG.md`
- Test: `tests/test_reports_router.py` (replace `test_downloads_are_rate_limited`, `:192-193`)

**Interfaces:**
- Consumes: `limiter`, `LIMIT_EXCEEDED` (`rate_limit.py:17`, `:20`); the manual pattern in `backend/routers/backups.py:205-207`.
- Produces:
  - `limit_per_user(item: RateLimitItem, name: str, user_id: int) -> None` in `backend/middleware/rate_limit.py`. It counts one hit in `limiter.limiter` under the key `(name, str(user_id))`, so each name is its own bucket per person. When the limit is used up, it raises `HTTPException(429, LIMIT_EXCEEDED, headers={"Retry-After": ...})`. It does nothing while `limiter.enabled` is false. Project 2 imports it for download-status polling under its own name (for example `"report-status"`); this plan uses `"report-run"` and `"report-export"`.
  - `routers/reports.py`: `RUN_LIMIT = "30/minute"` and `EXPORT_LIMIT = "10/minute"`, each parsed once (`limits.parse`). `run_report` calls `limit_per_user(_RUN, "report-run", scope.user.id)` after `_report(key)`. `export_report` drops `@limiter.limit(EXPORT_LIMIT)` and calls `limit_per_user(_EXPORT, "report-export", scope.user.id)` after `_report(key)`. A 404 for an unknown report never uses up the limit. Ruling: downloads move to per person too, because an office behind one address would otherwise share 10 downloads a minute.

- [ ] **Step 1: Write the failing tests** in `tests/test_reports_router.py` (import `LIMIT_EXCEEDED` from `backend.middleware.rate_limit`):
  ```python
  def test_run_report_31st_call_429(app, owner_client, lead, calls):
      assert [run(owner_client).status_code for _ in range(30)] == [200] * 30
      resp = run(owner_client)
      assert (resp.status_code, resp.json()["detail"]) == (429, LIMIT_EXCEEDED)
      assert int(resp.headers["Retry-After"]) > 0
      assert run(authenticate(TestClient(app), lead)).status_code == 200  # the same address, another person

  def test_downloads_are_limited_per_person(app, owner_client, lead, calls):
      assert [export(owner_client, "csv").status_code for _ in range(11)] == [200] * 10 + [429]
      assert export(authenticate(TestClient(app), lead), "csv").status_code == 200
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_reports_router.py`
  Expected: FAIL. The 31st run returns 200, and the lead's download returns 429 because the address is shared.
- [ ] **Step 3: Implement** the Interfaces above. Docs:
  - `README.md`, after Task 6's bullet: `- Running reports is limited to 30 a minute for each person, and downloads to 10 a minute.`
  - `docs/admin-and-settings.md`: change the matrix rows to `` `reports.view`: the Reports page and running a report (follows the department limit; 30 runs a minute per person) `` and `` `reports.export`: report downloads (10 a minute per person) ``, keeping the ticks.
  - `CHANGELOG.md`, under `### Changed`: `- **Report limits are per person.** Running reports is limited to 30 a minute and downloads to 10 a minute for each person, instead of for everyone at the same address.`
- [ ] **Step 4: Run.** Run: `tests/test_reports_router.py tests/test_rate_limit.py tests/test_permission_matrix.py`
  Expected: all pass, but the 2 known agent-office cases in the matrix.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/middleware/rate_limit.py backend/routers/reports.py tests/test_reports_router.py README.md docs/admin-and-settings.md CHANGELOG.md
  git commit -m "fix(reports): limit report runs to 30 and downloads to 10 a minute per person, not per address

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 8: SQLite waits for a lock instead of failing

**Files:**
- Modify: `backend/database.py:34-40` (`_sqlite_pragmas`)
- Modify: `CHANGELOG.md`
- Test: `tests/test_models.py` (beside `test_file_database_uses_wal`, `:82-86`)

**Interfaces:**
- Produces: `BUSY_TIMEOUT_MS = 5000` in `backend/database.py`. `_sqlite_pragmas` runs `PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}` on every SQLite connection, in memory too, before the WAL line.

- [ ] **Step 1: Write the failing test** in `tests/test_models.py` (add `import threading`, `from backend import database` and `from backend.database import BUSY_TIMEOUT_MS`). Python's `sqlite3` already waits 5 s by default (`timeout=5.0`), so the test opens its connections with `timeout=0`: only the PRAGMA can make them wait.
  ```python
  def test_file_database_waits_for_a_lock(tmp_path, monkeypatch):
      real = database.create_engine
      monkeypatch.setattr(database, "create_engine", lambda url, **kw: real(  # sqlite3 itself waits 0 s
          url, **{**kw, "connect_args": {**kw.get("connect_args", {}), "timeout": 0}}))
      engine = database.get_engine(f"sqlite:///{tmp_path / 'busy.db'}")
      with engine.begin() as conn:
          assert conn.execute(text("PRAGMA busy_timeout")).scalar() == BUSY_TIMEOUT_MS == 5000
          conn.execute(text("CREATE TABLE t (x INTEGER)"))
      holder = engine.raw_connection()
      holder.cursor().execute("BEGIN IMMEDIATE")  # another writer holds the lock for 0.3 s
      threading.Timer(0.3, holder.commit).start()
      with engine.begin() as conn:  # waits for it instead of "database is locked"
          conn.execute(text("INSERT INTO t VALUES (1)"))
      holder.close()
      engine.dispose()
  ```
- [ ] **Step 2: Run it.** Run: `tests/test_models.py::test_file_database_waits_for_a_lock`
  Expected: FAIL: cannot import `BUSY_TIMEOUT_MS`. (With only the constant added, `PRAGMA busy_timeout` reads 0 and the insert raises "database is locked".)
- [ ] **Step 3: Implement** the PRAGMA as in Interfaces. In `CHANGELOG.md`, under `### Changed`: `- **The database waits for a lock.** Keevah waits up to 5 seconds for the database instead of failing at once when it is busy.`
- [ ] **Step 4: Run.** Run: `tests/test_models.py tests/test_org_erasure.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/database.py tests/test_models.py CHANGELOG.md
  git commit -m "fix: SQLite waits up to 5 seconds for a lock instead of failing at once

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: Email subjects are cleaned, a bad message fails without raising, and emails take attachments

**Files:**
- Modify: `backend/services/email_service.py:1-9` (imports), `:69-111` (`_sync_send_email`), `:114-117` (`send_email_sync`)
- Modify: `CHANGELOG.md`
- Test: `tests/test_email_service.py`

**Interfaces:**
- Consumes: nothing new.
- Produces:
  - `clean_subject(value: str) -> str`. Characters of category Cc, Cf, Cs, Zl and Zp are removed. Tab, CR, LF, `\x0b`, `\x0c`, `\x85`, U+2028 and U+2029 become a space first. Then runs of whitespace collapse to one space, and the ends are stripped.
  - `@dataclass(frozen=True) class Attachment: filename: str; content_type: str; path: Path`.
  - `ATTACHMENT_NAME = re.compile(r"[a-z0-9-]+-\d{8}-\d{6}\.(csv|xlsx|pdf)")`, matched with `fullmatch` (a `$` would let a trailing newline through), the shape of today's download names (`routers/reports.py:164`). `ATTACHMENT_TYPES = frozenset({"text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/pdf"})`.
  - `_sync_send_email(config, to_email, subject, text_content, html_content, timeout: int = 12, attachments: list[Attachment] | None = None) -> tuple[bool, str]`. It builds the whole message inside the `try`, with `msg["Subject"] = clean_subject(subject)`. An attachment whose `filename` doesn't fullmatch `ATTACHMENT_NAME`, or whose `content_type` isn't in `ATTACHMENT_TYPES`, returns `(False, "Couldn't build the email: unexpected attachment")`. Each attachment is added as `msg.add_attachment(path.read_bytes(), maintype=..., subtype=..., filename=...)`, from `content_type.split("/", 1)`. Any error while building the message returns `(False, f"Couldn't build the email: {exc}")` before any connection is opened. Which paths may be read (Project 3's temporary files) is Project 3's to check.
  - `send_email_sync(config, to_email, subject, text_content, html_content, attachments: list[Attachment] | None = None) -> tuple[bool, str]`. It passes `attachments=` only when there are some, so the existing fakes of `_sync_send_email` (`tests/conftest.py:499`, `tests/test_email_service.py:38`, `tests/test_transfer_notes.py`) keep working. Size limits and the fallback to a link are Project 3's.

- [ ] **Step 1: Write the failing tests** in `tests/test_email_service.py` (add `from email.message import EmailMessage`; import `Attachment`, `SmtpConfig`, `clean_subject`, `deliver_call_summary`, `send_email_sync` from `backend.services.email_service`):
  ```python
  CONFIG = SmtpConfig(host="smtp.test", port=587, username=None, password=None,
                      from_email="no-reply@keevah.test", use_tls=True)


  @pytest.fixture
  def smtp(monkeypatch) -> list[EmailMessage]:
      """Messages handed to the email server; nothing leaves the test."""
      sent: list[EmailMessage] = []

      class FakeSMTP:
          def __init__(self, host, port, timeout=None): pass
          def __enter__(self): return self
          def __exit__(self, *exc): return False
          def starttls(self, context=None): pass
          def login(self, username, password): pass
          def send_message(self, msg): sent.append(msg)

      monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
      return sent


  def test_clean_subject_strips_control_characters():
      assert clean_subject("Report\r\nBcc: evil@x.test") == "Report Bcc: evil@x.test"
      assert clean_subject("a\x00b‮c d") == "abc d"
      assert clean_subject("  Weekly\t calls  – Nov ") == "Weekly calls – Nov"
      assert clean_subject("تقرير المبيعات") == "تقرير المبيعات"


  def test_send_email_bad_subject_returns_false(smtp, monkeypatch):
      monkeypatch.setattr(email_service, "clean_subject", lambda s: s)  # as if a bad subject got past the cleaning
      ok, why = email_service._sync_send_email(CONFIG, "ann@x.test", "Hi\r\nBcc: evil@x.test", "t", "<p>t</p>")
      assert ok is False and why and smtp == []
      ok, _ = email_service._sync_send_email(CONFIG, "ann@x.test\r\nBcc: evil@x.test", "Hi", "t", "<p>t</p>")
      assert ok is False and smtp == []


  def test_send_email_attaches_files(smtp, tmp_path):
      path = tmp_path / "r.csv"
      path.write_bytes(b"a,b\r\n1,2\r\n")
      ok, _ = send_email_sync(CONFIG, "ann@x.test", "Calls", "text", "<p>html</p>",
                              attachments=[Attachment("call-detail-20261126-080000.csv", "text/csv", path)])
      (msg,) = smtp
      assert ok and msg.get_body(("plain",)).get_content().strip() == "text"
      (part,) = msg.iter_attachments()
      assert (part.get_filename(), part.get_content_type(), part.get_payload(decode=True)) == \
          ("call-detail-20261126-080000.csv", "text/csv", b"a,b\r\n1,2\r\n")
      ok, _ = send_email_sync(CONFIG, "ann@x.test", "Calls", "t", "<p>t</p>",
                              attachments=[Attachment("call-detail-20261126-080001.csv", "text/csv",
                                                      tmp_path / "gone.csv")])
      assert ok is False and len(smtp) == 1  # a missing file fails the send, nothing half-sent


  def test_send_email_refuses_a_bad_attachment_name_or_type(smtp, tmp_path):
      path = tmp_path / "r.csv"
      path.write_bytes(b"a\r\n")
      for attachment in (Attachment("a\r\nBcc: x.csv", "text/csv", path),
                         Attachment("call-detail-20261126-080000.csv\n", "text/csv", path),
                         Attachment("call-detail-20261126-080000.csv", "text/html", path)):
          ok, why = send_email_sync(CONFIG, "ann@x.test", "Calls", "t", "<p>t</p>", attachments=[attachment])
          assert ok is False and why
      assert smtp == []


  def test_a_call_summary_for_a_caller_named_with_a_line_break_is_sent(db, tenant, smtp, monkeypatch):
      monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: CONFIG)
      tenant.notification_email = "desk@acme.test"
      db.commit()
      call = make_call_log(db, tenant, caller_name="Ann\r\nBcc: evil@x.test")
      assert deliver_call_summary(db, tenant, call) == (True, "")
      (msg,) = smtp
      assert "\n" not in msg["Subject"] and "Ann Bcc: evil@x.test" in msg["Subject"] and msg["Bcc"] is None
  ```
- [ ] **Step 2: Run them.** Run: `tests/test_email_service.py`
  Expected: FAIL at import (`clean_subject` doesn't exist). The call summary test raises `ValueError` from `msg["Subject"]`, outside the `try`.
- [ ] **Step 3: Implement** the Interfaces above. In `CHANGELOG.md`, under `### Security`: `- **Email subjects stay on one line.** Line breaks and control characters are taken out of every email subject. A call summary for a caller whose name held a line break used to fail; it now goes.`
- [ ] **Step 4: Run the email suites.** Run: `tests/test_email_service.py tests/test_transfer_notes.py tests/test_share_call.py tests/test_invites.py tests/test_notifications.py tests/test_calendar_booking.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/email_service.py tests/test_email_service.py CHANGELOG.md
  git commit -m "fix(email): clean subjects, never raise while building a message, and accept attachments

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 10: The full check

Each task's README, admin-docs and CHANGELOG lines ship in its own commit. This task only runs everything together.

- [ ] **Step 1: Full check.**
  Run: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider"`
  Expected: all pass, but the 2 known agent-office cases in `tests/test_permission_matrix.py`.
  Run: `export PATH=/c/Users/nrivera/tools/node:$PATH; cd frontend && npx vitest run && npx tsc -b --noEmit && npm run lint`
  Expected: all pass, but the known WaitingAudio "uploads only with the rights confirmation" case.
  Nothing to commit unless a fix was needed; a fix goes in its own commit with the owning task's message style.

After the merge, the release is cut as `release: v1.17.1`, as `c52f325` did: `pyproject.toml`, `frontend/package.json` and `frontend/package-lock.json`, and the CHANGELOG heading.
