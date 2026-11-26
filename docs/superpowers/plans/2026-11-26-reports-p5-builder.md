# Reports, Project 5: Build your own report — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A **Custom** report kind. A person picks columns from a fixed field catalogue (up to 30, ordered, relabelled), one group-by with subtotals and a total, the sort, a layout (table, grouped summary, chart and table), the page and the date and duration formats. It runs on screen, in print and in all three downloads, saved as a Project 1 template.

**Architecture:** A declarative catalogue (`fields.py`, `FIELDS`) and a strict enum-only schema (`CustomDefinition`) go in through the existing report routes, as `ReportRequest.definition` with `report_key = "custom"`. `build_custom` turns the definition into SQLAlchemy expressions only. It groups in the database with one integer group key per call: a `CASE` built from the viewer's own visible values, so "Other departments", "Unknown" and "Other callers" are groups in SQL, and subtotals add up to an independently counted total. The result is the same `ReportResult` document every report returns, with three additions: group blocks on a table, a line chart, and page and format settings. So the screen, print and the three exporters render it like any other report. Saved definitions live in a new `report_templates.definition` column, and run through Project 1's `template_request` and Project 2's `render_to_file` unchanged in shape.

**Tech Stack:** FastAPI, SQLAlchemy expression API on SQLite, Pydantic v2, openpyxl, reportlab; React 19, TanStack Query, Tailwind 4, hand-drawn SVG (no chart or drag-and-drop library).

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md) (Project 5, the Security model S1–S10, and "Shared names across the plans"). Phase 1: [2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md).

## Global Constraints

- **Builds on Projects 0, 1, 2 and 4, merged.** Before Task 1, check these exist on the branch you start from, and stop and ask if any is missing:
  - Project 0: `audit_filters`, `neutralise`, `pdf_text`, `scoped_filters(filters, scope, people_departments)`, `ReportContext.people_departments`, `filters.in_view(department, scope)`, and `call_detail.MASKED_UNSORTABLE`/`LIMITED_UNSORTABLE`.
  - Project 1:
    - `ReportTemplate`, `visible_template`, `can_manage`, `template_request` (raising `Unreadable`, `MissingDepartment` or `OutsideDepartments`), and `Cap.REPORTS_BUILD`;
    - `backend/schemas/report_templates.py`, with `TemplateCreate`, `TemplateOut` and the PATCH body;
    - `backend/routers/report_templates.py`, with `/api/reports/templates`, `/{id}/run`, `/{id}/export` and `/{id}/clone`;
    - `export_response(...)` in `backend/routers/reports.py`;
    - `frontend/src/features/reports/ReportBody.tsx` and `TemplatePage.tsx`.
  - Project 2: `report_context`, `RenderSpec`, `render_to_file`/`render_in`, `RenderPool`, `exports.BACKGROUND_FROM`, `ReportExport`, and the streaming contract: `ReportDef.stream`/`.count`, `ReportContext.row_cap`/`.streamed`, `call_detail.row_cap(ctx)`, `page_window` (`(1, 0)` when streamed), `render.count_rows`, `exporters.write_csv`/`write_xlsx(result, out, chunks, row_cap)` and `exporters.truncated_note(cap)`.
  - Project 4: `CallLog.caller_e164`, `caller_numbers.ready`, `ReportDef.callers`, `registry.preparing`, `ReportResult.preparing`, `registry.waits`, `registry.PREPARING` and `registry.ONE_ORGANISATION`, and the `reports.top_callers_viewed` audit action.
  - Project 3 is not needed. If it merged first, its `components/common/Segmented.tsx` is reused (Task 7), and Task 4 Step 4 wires its dispatcher.

  Line numbers in this plan are from master at v1.17.0 (`dcfa9fc`). Those projects move them, so find each by its function name.
- SQLite, no Alembic. Add no new table. The one new column, `report_templates.definition`, goes in through `_ensure_column` in `run_migrations` (`backend/database.py:49`, helper at `:221`).
- **No raw SQL in `backend/services/reports/`.** Nothing there imports `text` or `literal_column` from `sqlalchemy` (INJ-4). Every builder query goes through `report_query` (`filters.py:192`), so `in_scope` and `scoped_filters` always apply (S1).
- **Everything a definition names is an enum or a catalogue key** (S5, N3). Field keys come from `FIELDS`. Group-bys, layouts, charts, orientation, paper, date formats and duration formats are `Literal`s. Each format maps to one fixed Python rule and one fixed Excel `number_format`. The only free text is a column's label.
- **A label is a person's text.** It never goes into the audit log, a file name or a sheet name. In CSV and Excel it goes through `neutralise`, and in the PDF through `pdf_text`/`_para`.
- **Limits** (constants in `backend/services/reports/fields.py` unless named otherwise):
  - `MAX_COLUMNS = 30` and `MAX_LABEL = 60`.
  - `ENCRYPTED_ROW_LIMIT = 5_000`: a report with summaries or action items stops at 5,000 rows.
  - `TOP_CALLERS = 1_000` (in `custom.py`), plus "Other callers".
  - `HOUR_GROUP_DAYS = 31`: grouping by hour works for 31 days at most.
  - `BAR_GROUPS = 30` (in `custom.py`): the bar chart draws the first 30 groups.
  - `DEFINITION_BYTES = 16_384`, the same limit as Project 1's filters.
- **Masking happens when a value is shown, never when it is grouped.** Groups are keyed on `caller_e164`, and their labels go through `shown_number`. Caller groups are ordered by calls, then by first call, then by first call's id, never by number (PDI-5a, PDI-5b). A sort on a `maskable` field while `mask_numbers` is on is not a 422: as Project 0 rules for Call detail, it falls back to newest first and those columns come back `sortable=False`. That check runs in `build_custom`, after the final `scoped_filters`, so masking forced by Project 1 (`template_request`) or Project 3 (`RenderSpec.mask_forced`) through `model_copy` is covered too.
- **Other departments' calls follow Project 0's `in_view` rule.** `department_clause` brings calls of other departments into a limited scope (through transfer attempts and extensions). For a call whose `department` is not `in_view`, `put_through_to` shows "Other departments" and `transferred_to_extension` is None, in rows, group keys and sort keys alike.
- **Grouping by caller is Project 4's Top and repeat callers report** (PDI-4). It needs `calls.view` and one organisation (`scope.tenant` set), and a run is audited as `reports.top_callers_viewed`.
- **Field access is checked in the scope the report is built in.** A field whose `cap` the viewer lacks is dropped from their output, never refused, so a shared template still runs for them (S1). Decrypting re-applies `in_scope`, as `call_detail._summaries` does (`call_detail.py:86-94`).
- No summary cards in a custom report: DESIGN.md allows stat tiles only on the dashboard.
- **Running or downloading a custom definition needs only what a ready-made report needs** (`reports.view`, plus `reports.export` to download), with one exception: grouping by caller also needs `calls.view` and one organisation, as Project 4's caller reports do. `reports.build` gates the builder screen and saving. See Ruling 1.
- **Refusals that depend on the viewer are domain exceptions, never `HTTPException`,** because `build_custom` also runs in Project 2's worker and Project 3's dispatcher. `custom.CustomRefused(Exception)` carries `.detail`; its subclasses are `NoVisibleColumns` and `CallerGroupRefused`. `custom.refusal(scope, definition) -> CustomRefused | None` checks both without a query, and `build_custom` raises what it returns. The ad-hoc routes answer 422 with `.detail`, the template routes 409, Project 2's worker fails the job with `.detail`, and Project 3 skips and audits that recipient.
- Tests:
  - Backend, through Docker: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <tests>"`.
  - Frontend, from Git Bash with Node 24 put on PATH first: `export PATH=/c/Users/nrivera/tools/node:$PATH && cd frontend && npx vitest run <file>`, then `npx tsc -b --noEmit` and `npm run lint`. Every frontend command below assumes that PATH and `frontend/` as the working directory.
  - Known unrelated failures: 2 agent-office cases in the permission matrix on the backend, and WaitingAudio "uploads only with the rights confirmation" on Node 24.
- No new `/api` route, Cap or audit action (a caller-grouped run reuses Project 4's `reports.top_callers_viewed`). Custom runs on `POST /api/reports/{key}` and `POST /api/reports/{key}/export`. Their matrix rows (`tests/test_permission_matrix.py:268-270`) use `params=REPORT`, so Task 4 adds two rows for the literal `/api/reports/custom` and `/api/reports/custom/export`, which exercise `report_def("custom")` and its 422 under every role. `describe.ts` gains one title.
- Copy: plain words, sentence case, as DESIGN.md says. The exact strings are in the table below.
- Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

### Copy (server and screen test against these)

| Where | Text |
|---|---|
| Group labels | `No department` (`NO_DEPARTMENT_LABEL`), `Other departments` (`OTHER_DEPARTMENTS_LABEL`), `Unknown` (no person, no caller number), `Other callers` |
| Group-by names (summary column, subtitle) | Hour, Day, Week, Month, Department, Person, Caller, Outcome |
| Subtitle | `Every call, one row each` (no group-by); `Calls by department` (`Calls by ` + lower-cased group name) |
| Week label | `Week of 23 Nov 2026` (the Monday, in the chosen date format) |
| Subtotal / total row | `Subtotal: 1 call` · `Subtotal: 120 calls` · `Total: 1,234 calls` |
| Continued group (screen) | `Sales (continued)` |
| Bar chart title | `Calls by department`; with more than 30 groups `Calls by caller, first 30` |
| 422s | `There's no column called that.` · `Each column can be added once.` · `A column name can't hold line breaks or control characters.` · `Choose what to group by for a summary or a chart.` · `A line chart needs grouping by hour, day, week or month.` · `Sort by one of the report's columns.` · `Group by hour works for up to 31 days. Choose fewer days or group by day.` · `Only a custom report takes columns.` · `Choose the report's columns.` · `None of this report's columns are open to you.` (`NoVisibleColumns`) · `Grouping by caller needs access to call logs.` (`CallerGroupRefused`, no `calls.view`) · Project 4's `ONE_ORGANISATION` (`CallerGroupRefused`, all organisations) · `This report is too large to save.` |
| 409s | `This report uses a column that's no longer offered. Edit it to choose another.` (`STALE_DEFINITION`, a stored definition, Project 1's 409 for `Unreadable`) · a `CustomRefused` detail on a template run or download · Project 4's `PREPARING` on a download grouped by caller before the backfill; a run returns Project 4's `preparing` result, which the screen shows as "Preparing caller numbers…" |
| Download note on screen | `Downloads of this report stop at 5,000 rows because it includes summaries. Narrow the dates or filters to get every row.` |

## Review Focus

1. **A saved custom report that no longer fits its viewer.** A catalogue column was removed in an upgrade, or the viewer lost `calls.view`. The first is refused with its message and the schedule pauses. The second drops the column and still runs. Neither may give a 500 or an empty page (Tasks 3, 4: `test_stale_definition_refuses_not_drops`, `test_builder_drops_summary_without_calls_view`).
2. **Dates on a clock change and far from UTC.** Grouping by hour on 25 Oct 2026 in Europe/London gives one "01:00" group holding both 01:00 hours. Grouping by day in Asia/Dubai puts a 21:00 UTC call on the next local day (Task 2: `test_hour_groups_merge_the_repeated_hour_when_clocks_go_back`, `test_day_groups_follow_the_organisations_zone`).
3. **A grouped table split across pages on screen.** A group that runs onto the next page shows "(continued)" there, and its subtotal only where it ends. The totals still match the call log (Task 3: `test_table_layout_groups_carry_across_pages`).
4. **Columns with nothing in them, and labels in other scripts.** A Wait column on old calls (all NULL) shows "—" in rows, subtotals and total, never 0. A 60-character Arabic or emoji label prints in the PDF and survives Excel (Tasks 3, 5: `test_empty_numbers_stay_empty_in_subtotals`, `test_pdf_prints_long_arabic_and_emoji_labels`).
5. **The builder by keyboard and at 390px.** Moving a column keeps focus on the button pressed and announces the new place. The last column can't be removed. Nothing scrolls sideways at phone width (Tasks 7, 8: `ColumnPicker.test.tsx`, Task 8 Step 6).

## Security coverage

Every threat-model id for project E (and those shared with it), and every S-rule. "—" in the Task column means another project owns it, for the reason given.

| Id | What must hold | Task | Test |
|---|---|---|---|
| S1 | Built in the viewer's access; fields needing a capability dropped | 2, 3, 4 | `test_builder_runs_in_viewer_scope`, `test_builder_drops_summary_without_calls_view`, `test_shared_custom_template_runs_in_viewer_scope` |
| S2 | Access re-checked at every run and download | — | Projects 1 and 2: custom goes through the same `template_request` and `render_to_file`, which re-resolve the scope; nothing custom-specific is cached. `test_shared_custom_template_runs_in_viewer_scope` shows a run uses the runner's scope. |
| S3 | One lookup, 404 for what isn't yours | 4 | `test_private_custom_template_of_colleague_is_404` (get, run, export, PATCH, clone; and another organisation's id) |
| S4 | Nothing shared or scheduled across all organisations | — | Project 1/2's rules apply as they are: a custom report is a template like any other. |
| S5 | Enums only, catalogue only, safe outputs, file names from key and time | 1, 4, 5 | `test_builder_rejects_free_text_formats`, `test_unknown_field_is_refused`, `test_builder_label_formula_escaped`, `test_group_heading_markup_is_escaped_in_the_pdf`, `test_custom_download_is_named_by_key_and_time` |
| S6 | Audit keeps an allowlist, never what was typed | 4 | `test_audit_never_records_custom_labels` (save, PATCH, clone, immediate and background download), `test_caller_group_run_is_audited` |
| S7 | Nothing outlives erasure | — | No new table. `definition` is a column on Project 1's `report_templates` (FK CASCADE), which `tests/test_org_erasure.py` already finds. A definition can't hold caller data: `test_definition_cannot_carry_filters_or_tenant`. |
| S8 | Mail encrypted, to members, no caller data | — | Project 3. Nothing in a definition reaches an email except the template name. |
| S9 | Background work can't slow calls | 3, 4 | `test_grouping_is_one_grouped_query`, `test_encrypted_columns_cap_downloads_at_5000`, `test_render_to_file_builds_a_custom_report`, `test_large_custom_export_goes_to_the_worker` |
| S10 | Saved things fail closed | 4 | `test_stale_definition_refuses_not_drops`, `test_saved_masked_sort_falls_back_not_500`; the schedule pause is `test_stale_custom_template_pauses_its_schedule` when Project 3 is merged (Task 4 Step 4), else handed to Project 3 |
| AZ-2 / AZ-13 | Another organisation's or colleague's private template id | 4 | `test_private_custom_template_of_colleague_is_404` |
| PDI-4 | Caller reports need `calls.view` and one organisation, and are audited | 3, 4 | `test_caller_group_needs_calls_view_and_one_org`, `test_caller_group_run_is_audited` |
| AZ-5 | Saved filters and definition run in the runner's scope | 4 | `test_shared_custom_template_runs_in_viewer_scope` |
| AZ-10 | Field caps; decryption re-applies `in_scope`; department and person groups by S1; Project 0's `in_view` for people and extensions | 2, 3 | `test_builder_drops_summary_without_calls_view`, `test_builder_decrypts_only_scoped_calls`, `test_builder_group_by_department_limited_shows_other`, `test_builder_group_by_person_limited_shows_other`, `test_other_departments_calls_hide_person_and_extension`. Its transcript test becomes `test_transcripts_are_not_in_the_catalogue`; per-recipient building is Project 3's. |
| EX-1 | New builders call `scoped_filters` and `in_scope` | 3 | `test_builder_runs_in_viewer_scope` (per recipient: Project 3) |
| EX-15 | Each field's cap, every number field masked, labels escaped | 1, 3, 5 | `test_builder_drops_summary_without_calls_view`, `test_builder_masks_all_number_fields`, `test_builder_label_formula_escaped` |
| INJ-1 | Excel headers, titles and group labels never formulas | 5 | `test_builder_label_formula_escaped` (Project 0 fixed the path; this proves labels and headings use it) |
| INJ-2 | CSV headers neutralised, numbers stay numbers | 5 | `test_builder_label_formula_escaped` (asserts subtotal cells stay unprefixed numbers) |
| INJ-3 | PDF markup escaped | 5 | `test_group_heading_markup_is_escaped_in_the_pdf` |
| INJ-4 | Builder keys from a fixed catalogue; no raw SQL | 1, 2 | `test_unknown_field_is_refused`, `test_reports_never_import_raw_sql` |
| INJ-8 | Stored JSON re-validated; it can't carry a tenant | 1, 4 | `test_definition_cannot_carry_filters_or_tenant`, `test_stale_definition_refuses_not_drops` |
| INJ-9 | Audit details | 4 | `test_audit_never_records_custom_labels` |
| INJ-10 | Sheet names and bar-label cost | 3, 5 | `test_bar_chart_stops_at_30_groups`, `test_sheet_names_never_come_from_labels` |
| N1 | An Excel string in a numeric column stays text | 5 | `test_builder_label_formula_escaped` (the workbook has no `"f"` cell, heading rows included) |
| N3 | Formats are enums mapped to fixed pairs | 1, 5 | `test_builder_rejects_free_text_formats`, `test_formats_map_to_fixed_pairs` |
| AV-1 | Rendering never in the web process | 4 | `test_large_custom_export_goes_to_the_worker` (a `ReportExport`, never built inline; the decision counts matching calls), `test_render_to_file_builds_a_custom_report` |
| AV-7 | Grouping in SQL, top 1,000 callers, 30 columns, unknown keys refused | 1, 2 | `test_unknown_field_is_refused`, `test_too_many_columns_are_refused`, `test_caller_groups_keep_the_top_and_other`, `test_every_encrypted_column_is_flagged`, `test_grouping_is_one_grouped_query` |
| AV-9 | Run rate limit | — | Project 0's 30-a-minute per-person limit is on `POST /api/reports/{key}`, the route custom uses. Project 1 caps templates. |
| PDI-5a | Masked caller groups never merge; no full number anywhere | 2, 5 | `test_masked_group_by_caller_keeps_same_suffix_callers_apart`, `test_masked_output_has_no_full_number_anywhere` |
| PDI-5b | Masked sort leaks order | 2, 3, 4 | `test_masked_sort_falls_back_to_newest_first`, `test_saved_masked_sort_falls_back_not_500`, `test_caller_groups_order_by_calls_not_number` |
| PDI-11 | Totals match the call log; subtotals add up, null groups included | 2 | `test_group_subtotals_sum_to_total_and_the_call_log` |

31 rows, covering 10 S-rules and 22 threat ids (AZ-2 and AZ-13 share a row). 27 are proved by tests in this plan; S2, S4, S8 and AV-9 are owned by other projects, for the reason given.

## Known limits (accepted)

- While a background download of a grouped summary is being prepared, its row count shows the matching calls (Project 2's default `count_rows`); once ready it shows the rows written.
- Table-layout downloads read rows in `OFFSET` chunks of 1,000. A mix of sort directions rules out a single row-value keyset. At the 100,000-row cap that costs about 5M row visits, inside a worker.
- Charts appear on screen, in print and in the PDF. Excel and CSV carry the tables only.
- A subtotal describes every matching call even when a download stops at its row cap, so totals keep matching the call log. The truncation line says the rows stop.
- Departments and people order alphabetically, outcomes in the app's fixed order, dates by time, and callers by calls. Groups are never ordered by their size.
- Grouping by caller waits for Project 4's caller-number backfill.
- A column label is whatever its author typed, and everyone the template is shared with sees it. It is neutralised in every output.
- The catalogue has 22 fields and each can be chosen once, so today a report has at most 22 columns. `MAX_COLUMNS = 30` is the ceiling for fields added later.
- `fields.ENCRYPTED_ROW_LIMIT` and `fields.DEFINITION_BYTES` are read at call time, never copied at import, so tests can lower them.

---

### Task 1: The field catalogue and the custom definition schema

**Files:**
- Create: `backend/services/reports/fields.py`
- Create: `backend/schemas/report_builder.py`
- Modify: `backend/schemas/reports.py`:
  - add `definition` to `ReportRequest` (`:157-164`) and `ExportRequest` (`:167-173`), plus one `model_validator` on each;
  - add `GroupBlock` and `LineChart`, and `Table.groups` (`:129-137`);
  - add `ReportResult.line`, `.page`, `.formats` and `.download_limit` (`:140-154`).
- Test: `tests/test_report_builder_schema.py` (new)

**Interfaces:**
- Consumes: `Cap` (`backend/permissions.py`), `CallLog` and `models/types.py` `EncryptedText`/`EncryptedJSON`, `FIRST_DAY` (`schemas/reports.py:15`) and `dashboard_stats.MAX_DAYS` (imported at `schemas/reports.py:12`).
- Produces (`fields.py`):
  ```python
  Kind = Literal["text", "int", "percent", "duration", "datetime", "bool"]   # Column.kind's values
  Display = Literal["plain", "outcome", "department", "person", "number"]
  @dataclass(frozen=True)
  class Field:
      key: str
      label: str
      kind: Kind
      source: str                      # the CallLog attribute it reads
      display: Display = "plain"
      sortable: bool = True
      aggregate: Literal["sum", "count_true"] | None = None
      encrypted: bool = False
      maskable: bool = False
      cap: Cap | None = None
      def expression(self) -> ColumnElement: ...   # getattr(CallLog, source); "spam" is spam_reason.is_not(None)
  FIELDS: dict[str, Field]             # in the order below
  def allowed(field: Field, scope: OrgScope) -> bool   # field.cap is None or scope.can(field.cap)
  MAX_COLUMNS = 30; MAX_LABEL = 60; ENCRYPTED_ROW_LIMIT = 5_000; HOUR_GROUP_DAYS = 31; DEFINITION_BYTES = 16_384
  ```
  `FIELDS`, as `key "Label" kind [flags]`. Every field is sortable unless marked otherwise.
  - `started_at` "Date and time" datetime
  - `caller_id` "Caller number" text, display number, maskable
  - `caller_name` "Caller name" text
  - `caller_company` "Company" text
  - `reference_number` "Reference" text
  - `intent_detected` "Reason for calling" text
  - `disposition` "Outcome" text, display outcome
  - `duration_seconds` "Length" duration, sum
  - `department` "Department" text, display department
  - `put_through_to` "Put through to" text, display person
  - `transferred_to_extension` "Extension" text
  - `transfer_warm` "Warm" bool, count_true
  - `transfer_wait_seconds` "Wait" duration, sum
  - `after_hours` "After hours" bool, count_true
  - `callback_number` "Callback number" text, display number, maskable
  - `returned_at` "Returned" datetime
  - `is_test` "Test call" bool, count_true
  - `flagged` "Asked for instructions" bool, count_true
  - `needs_attention` "Needs attention" bool, count_true
  - `spam` "Likely spam" bool, count_true, source `spam_reason`
  - `ai_summary` "Summary" text, encrypted, not sortable, cap `CALLS_VIEW`
  - `action_items` "Action items" text, encrypted, not sortable, cap `CALLS_VIEW`

  These are phase 1's Call detail columns (`call_detail.py:40-62`) and nothing more. Transcripts, voicemail messages, security flags and attention reasons stay out.
- Produces (`schemas/report_builder.py`):
  ```python
  GroupBy = Literal["none", "hour", "day", "week", "month", "department", "person", "caller", "outcome"]
  DATE_GROUPS = ("hour", "day", "week", "month")
  Layout = Literal["table", "summary", "chart_and_table"]
  ChartStyle = Literal["bars", "line"]
  Orientation = Literal["portrait", "landscape"]
  Paper = Literal["a4", "letter"]
  DateFormat = Literal["d mmm yyyy", "dd/mm/yyyy", "yyyy-mm-dd"]
  DurationFormat = Literal["m:ss", "h:mm:ss", "seconds"]
  class ColumnChoice(BaseModel):     # extra="forbid"
      field: str                     # a FIELDS key
      label: str | None = None       # stripped, ≤ MAX_LABEL, no Cc/Cf/Zl/Zp characters; "" -> None (the field's own label)
  class CustomDefinition(BaseModel): # extra="forbid"
      version: Literal[1] = 1
      columns: list[ColumnChoice]    # 1..MAX_COLUMNS, each field once
      group_by: GroupBy = "none"
      sort: str | None = None        # one of columns' fields, sortable
      desc: bool = True
      layout: Layout = "table"
      chart: ChartStyle = "bars"
      orientation: Orientation = "landscape"
      paper: Paper = "a4"
      date_format: DateFormat = "d mmm yyyy"
      duration_format: DurationFormat = "m:ss"
      def has_encrypted(self) -> bool
  class PageSetup(BaseModel): orientation: Orientation = "landscape"; paper: Paper = "a4"
  class Formats(BaseModel): date: DateFormat; duration: DurationFormat
  def check_request(filters: ReportFilters, definition: CustomDefinition, sort: str | None) -> None   # raises ValueError
  ```
  `"m:ss"` is the app's existing rule: m:ss, then h:mm:ss from an hour (`duration_text`). `"h:mm:ss"` always shows hours (`0:03:42`). `"seconds"` is a whole number.
- Produces (`schemas/reports.py`):
  - `ReportRequest.definition: CustomDefinition | None = None` and `ExportRequest.definition: CustomDefinition | None = None`. Each model's `model_validator(mode="after")` calls `check_request(self.filters, self.definition, self.sort)` when `definition` is set.
  - `class GroupBlock(BaseModel): label: str; start: int; count: int; continued: bool = False; subtotal: dict[str, Any] | None = None`
  - `Table.groups: list[GroupBlock] = []`
  - `class LinePoint(BaseModel): label: str; value: int` and `class LineChart(BaseModel): title: str; points: list[LinePoint]`
  - `ReportResult.line: LineChart | None = None`, `.page: PageSetup = PageSetup()`, `.formats: Formats | None = None` (None: phase 1's formats, unchanged) and `.download_limit: int | None = None`.
  - Import direction: `schemas/reports.py` imports `schemas/report_builder.py`, which imports `services/reports/fields.py`. Every module in this plan that names `ReportFilters`, `OrgScope` or `ReportContext` only in annotations (`report_builder.py`'s `check_request`, `fields.allowed`, `custom.py`) starts with `from __future__ import annotations` and imports them under `if TYPE_CHECKING:` only, as `call_detail.py:26-28` does. So `report_builder.py` never imports `schemas/reports.py` at run time, and `custom.py` never imports `registry` (which imports `custom`).

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builder_schema.py`:
  ```python
  import pytest
  from pydantic import ValidationError

  from backend.models import CallLog
  from backend.models.types import EncryptedJSON, EncryptedText
  from backend.permissions import Cap
  from backend.schemas.report_builder import CustomDefinition
  from backend.schemas.reports import ExportRequest, ReportFilters, ReportRequest
  from backend.services.reports.fields import FIELDS

  def cols(*keys):
      return [{"field": k} for k in keys]

  def defn(**kw):
      return CustomDefinition.model_validate({"columns": cols("started_at", "duration_seconds"), **kw})

  def test_every_encrypted_column_is_flagged():
      for f in FIELDS.values():
          kind = type(CallLog.__table__.c[f.source].type)
          assert (kind in (EncryptedText, EncryptedJSON)) == f.encrypted, f.key
          if f.encrypted:
              assert f.cap == Cap.CALLS_VIEW and not f.sortable and f.aggregate is None

  def test_transcripts_are_not_in_the_catalogue():
      assert not {"transcript", "transcripts", "voicemail_message", "security_flags",
                  "attention_reason"} & {f.source for f in FIELDS.values()}
      assert len(FIELDS) == 22

  def test_unknown_field_is_refused():
      with pytest.raises(ValidationError, match="There's no column called that."):
          CustomDefinition.model_validate({"columns": cols("started_at", "ai_summary) --")})
      with pytest.raises(ValidationError):
          CustomDefinition.model_validate({"columns": cols("started_at"), "group_by": "caller_id"})

  def test_too_many_columns_are_refused():
      keys = list(FIELDS)
      with pytest.raises(ValidationError):
          CustomDefinition.model_validate({"columns": []})
      with pytest.raises(ValidationError, match="Each column can be added once."):
          CustomDefinition.model_validate({"columns": cols("started_at", "started_at")})
      many = [{"field": keys[i % len(keys)], "label": f"c{i}"} for i in range(31)]
      with pytest.raises(ValidationError):
          CustomDefinition.model_validate({"columns": many})

  def test_labels_are_short_plain_text():
      ok = CustomDefinition.model_validate({"columns": [{"field": "caller_name", "label": "  Who  "},
                                                        {"field": "started_at", "label": ""}]})
      assert [c.label for c in ok.columns] == ["Who", None]
      for bad in ("a" * 61, "Line\nbreak", "tab\tbed", "zero​width", "line sep", "para sep"):
          with pytest.raises(ValidationError):
              CustomDefinition.model_validate({"columns": [{"field": "caller_name", "label": bad}]})

  def test_builder_rejects_free_text_formats():
      for field, value in (("date_format", "{0.__class__}"), ("date_format", '%Y;@"'), ("duration_format", "[h]"),
                           ("orientation", "sideways"), ("paper", "A4"), ("layout", "cards"), ("chart", "pie")):
          with pytest.raises(ValidationError):
              defn(**{field: value})

  def test_layouts_need_what_they_draw():
      with pytest.raises(ValidationError, match="Choose what to group by for a summary or a chart."):
          defn(layout="summary")
      with pytest.raises(ValidationError, match="Choose what to group by for a summary or a chart."):
          defn(layout="chart_and_table")
      with pytest.raises(ValidationError, match="A line chart needs grouping by hour, day, week or month."):
          defn(layout="chart_and_table", group_by="department", chart="line")
      assert defn(layout="chart_and_table", group_by="day", chart="line").chart == "line"

  def test_sort_is_one_of_the_columns_and_sortable():
      with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
          defn(sort="caller_name")  # not chosen
      with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
          CustomDefinition.model_validate({"columns": cols("started_at", "ai_summary"), "sort": "ai_summary"})
      with pytest.raises(ValidationError, match="Sort by one of the report's columns."):
          ReportRequest(filters=ReportFilters(), sort="caller_name", definition=defn())  # a header click, too

  def test_a_masked_sort_is_not_a_validation_error():
      # Project 0: not a 422. build_custom falls back to newest first (Task 3: test_masked_sort_falls_back_to_newest_first)
      d = CustomDefinition.model_validate({"columns": cols("caller_id", "started_at"), "sort": "caller_id"})
      assert ReportRequest(filters=ReportFilters(mask_numbers=True), definition=d).definition.sort == "caller_id"
      ExportRequest(filters=ReportFilters(mask_numbers=True), format="csv", sort="caller_id", definition=d)

  def test_hour_groups_are_limited_to_31_days():
      d = defn(group_by="hour")
      month = {"range": "custom", "date_from": "2026-10-01", "date_to": "2026-10-31"}
      ReportRequest(filters=ReportFilters(**month), definition=d)  # 31 days: fine
      with pytest.raises(ValidationError, match="Group by hour works for up to 31 days."):
          ReportRequest(filters=ReportFilters(**{**month, "date_to": "2026-11-01"}), definition=d)

  def test_definition_cannot_carry_filters_or_tenant():
      for extra in ({"tenant_id": 2}, {"filters": {}}, {"caller_number": "+971501234567"}, {"sql": "1"}):
          with pytest.raises(ValidationError):
              CustomDefinition.model_validate({"columns": cols("started_at"), **extra})
  ```
- [ ] **Step 2: Run the tests.** Use the Docker command with `tests/test_report_builder_schema.py`.
  Expected: FAIL at collection with `ModuleNotFoundError: No module named 'backend.schemas.report_builder'`.
- [ ] **Step 3: Implement.**
  - `fields.py` as in the interface. `Field.expression()` returns `CallLog.spam_reason.is_not(None)` for `spam`, and `getattr(CallLog, self.source)` otherwise.
  - In `report_builder.py`, validators on `ColumnChoice` and `CustomDefinition`:
    - `field` must be in `FIELDS`, else "There's no column called that.".
    - A label with any `unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp")` is refused (U+2028 and U+2029 break lines too).
    - `columns` has `Field(min_length=1, max_length=MAX_COLUMNS)`, and each field appears once.
    - A summary or chart layout needs a group-by, and a line chart needs a date group.
    - `sort` must name a chosen column whose field is sortable.
  - `check_request` (it never looks at `mask_numbers`: a masked sort falls back in `build_custom`, Task 3):
    1. The effective sort is `sort or definition.sort`. It must be a chosen, sortable column.
    2. When `group_by == "hour"` and `filters.range == "custom"`, `(date_to - date_from).days + 1` must be at most `HOUR_GROUP_DAYS`. Every preset range is 31 days or fewer.
  - `has_encrypted()` is `any(FIELDS[c.field].encrypted for c in columns)`.
  - `schemas/reports.py`: add the models and fields from the interface. The phase 1 tests stay green, because every new field has a default.
- [ ] **Step 4: Run the tests.** Use the Docker command with `tests/test_report_builder_schema.py tests/test_report_filters.py tests/test_report_builders.py`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/fields.py backend/schemas/report_builder.py backend/schemas/reports.py tests/test_report_builder_schema.py
  git commit -m "feat(reports): field catalogue and custom report definition, enums only

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: Grouping in the database, and no raw SQL in reports

**Files:**
- Create: `backend/services/reports/custom.py` (this task adds the grouping part)
- Create: `tests/test_reports_no_raw_sql.py`
- Test: `tests/test_report_builder_grouping.py` (new)

**Interfaces:**
- Consumes:
  - `report_query(scope, filters, start, end, columns) -> Select` (`filters.py:192`);
  - `department_cell`, `NO_DEPARTMENT_LABEL`, `OTHER_DEPARTMENTS_LABEL`, `OUTCOME_LABELS` and `shown_number` (`filters.py:27-32,62,266`);
  - `local_time.zone` and `local_time.start_of_day` (`local_time.py:14,26`);
  - `Period` (`schemas/reports.py:73`);
  - `caller_numbers.ready(db)` (Project 4);
  - `ReportContext.people_departments: dict[str, str | None]` (Project 0), each staff name in view to its department.
- Produces (`custom.py`):
  ```python
  TOP_CALLERS = 1_000
  UNKNOWN = "Unknown"; OTHER_CALLERS = "Other callers"
  GROUP_NAMES = {"hour": "Hour", "day": "Day", "week": "Week", "month": "Month", "department": "Department",
                 "person": "Person", "caller": "Caller", "outcome": "Outcome"}
  class CallerNumbersNotReady(Exception): ...
  @dataclass(frozen=True)
  class Bucket: start: datetime; end: datetime; label: str        # naive UTC [start, end)
  @dataclass(frozen=True)
  class Group: index: int; label: str                             # label as shown (masked for a masked caller)
  @dataclass(frozen=True)
  class GroupPlan: key: ColumnElement[int]; groups: list[Group]; keep_empty: bool
  def local_buckets(period: Period, zone: str, unit: str, date_format: DateFormat) -> list[Bucket]
  def date_text(d: date, date_format: DateFormat) -> str          # "24 Nov 2026" / "24/11/2026" / "2026-11-24"
  def group_plan(db, scope, filters, period, ctx, definition) -> GroupPlan
  def visible_person(name: str, scope: OrgScope, people_departments: dict[str, str | None]) -> bool
  def in_view_clause(scope: OrgScope) -> ColumnElement[bool]   # SQL form of Project 0's in_view(CallLog.department, scope)
  def group_totals(db, scope, filters, period, plan, aggregates) -> dict[int, dict[str, Any]]   # index -> {"calls", <field>...}
  def overall_total(db, scope, filters, period, aggregates) -> dict[str, Any]
  def aggregates(fields: list[Field]) -> list[tuple[str, ColumnElement]]   # (key, SUM(...) or SUM(CASE ... 1 ELSE 0))
  ```
  `filters` is always the output of `scoped_filters(..., ctx.people_departments)`.

- [ ] **Step 1: Write the failing tests.**

  `tests/test_reports_no_raw_sql.py`:
  ```python
  import ast
  from pathlib import Path

  BANNED = {"text", "literal_column"}
  ROOT = Path(__file__).resolve().parents[1] / "backend" / "services" / "reports"

  def test_reports_never_import_raw_sql():
      found = []
      for path in sorted(ROOT.rglob("*.py")):
          tree = ast.parse(path.read_text(encoding="utf-8"))
          for node in ast.walk(tree):
              if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
                  found += [(path.name, a.name) for a in node.names if a.name in BANNED or a.name == "*"]
              if isinstance(node, ast.Attribute) and node.attr in BANNED and isinstance(node.value, ast.Name) \
                      and node.value.id in {"sqlalchemy", "sa", "expression", "sql"}:
                  found.append((path.name, node.attr))
      assert found == []
      assert (ROOT / "custom.py").exists()  # the check covers the builder
  ```
  `tests/test_report_builder_grouping.py`. It uses `tests/report_helpers.py` (`freeze`, `report_call`, `scope_for`, `context`) and tests `group_plan`, `group_totals` and `overall_total` directly, so this task needs nothing from Task 3.
  ```python
  from datetime import date, datetime

  import pytest
  from sqlalchemy import event

  from backend.models import MemberRole
  from backend.schemas.report_builder import CustomDefinition
  from backend.schemas.reports import ReportFilters
  from backend.services import caller_numbers
  from backend.services.call_service import CallLogFilters, list_call_logs
  from backend.services.reports import custom
  from backend.services.reports.fields import FIELDS
  from backend.services.reports.filters import resolve_period, scoped_filters
  from tests.conftest import make_member
  from tests.report_helpers import context, freeze, report_call, scope_for

  @pytest.fixture(autouse=True)
  def _frozen(monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(caller_numbers, "ready", lambda db: True)

  COLS = ("duration_seconds", "transfer_wait_seconds", "flagged")

  def groups(db, scope, group_by, ctx=None, cols=COLS, **filters):
      """[(label, totals)] in group order, empty groups dropped unless the plan keeps them; and the overall total."""
      ctx = ctx or context()
      d = CustomDefinition(columns=[{"field": c} for c in cols], group_by=group_by, layout="summary",
                           date_format="yyyy-mm-dd")
      f = scoped_filters(ReportFilters(**filters), scope, ctx.people_departments)
      period = resolve_period(f, ctx.time_zone, ctx.today)
      plan = custom.group_plan(db, scope, f, period, ctx, d)
      aggs = custom.aggregates([FIELDS[c] for c in cols])
      totals = custom.group_totals(db, scope, f, period, plan, aggs)
      empty = {"calls": 0, **{k: None for k, _ in aggs}}
      out = [(g.label, totals.get(g.index, empty)) for g in plan.groups if plan.keep_empty or g.index in totals]
      return out, custom.overall_total(db, scope, f, period, aggs)

  def summary(db, scope, group_by, ctx=None, cols=COLS, **filters):
      out, total = groups(db, scope, group_by, ctx, cols, **filters)
      return dict(out), total

  def test_group_subtotals_sum_to_total_and_the_call_log(db, owner, tenant):
      for dep, person, secs in (("billing", "Sam Lee", 60), (None, None, 30), ("support", "Ana Diaz", 90),
                                ("billing", None, 15)):
          report_call(db, tenant, department=dep, put_through_to=person, duration_seconds=secs)
      report_call(db, tenant, is_test=True)  # 90 s, no department, no person; the call log lists test calls too
      scope = scope_for(db, owner, tenant)
      _, listed = list_call_logs(db, scope, CallLogFilters(date_from=date(2026, 11, 18), date_to=date(2026, 11, 24)),
                                 1, 1)
      for by in ("department", "person", "outcome", "day", "caller"):
          rows, total = summary(db, scope, by, include_test=True)
          assert sum(r["calls"] for r in rows.values()) == total["calls"] == listed == 5, by
          assert sum(r["duration_seconds"] or 0 for r in rows.values()) == total["duration_seconds"] == 285
      rows, total = summary(db, scope, "department")  # the default leaves test calls out
      assert total["calls"] == 4 and rows["No department"]["calls"] == 1 and rows["Billing"]["calls"] == 2
      rows, _ = summary(db, scope, "person")
      assert rows["Unknown"]["calls"] == 2

  def test_empty_numbers_stay_empty_in_subtotals(db, owner, tenant):
      report_call(db, tenant, department="billing")  # transfer_wait_seconds is NULL
      rows, total = summary(db, scope_for(db, owner, tenant), "department")
      assert rows["Billing"]["transfer_wait_seconds"] is None and total["transfer_wait_seconds"] is None
      assert rows["Billing"]["flagged"] == 0  # a count of Yes is a real 0

  def test_builder_group_by_department_limited_shows_other(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, department="support")
      report_call(db, tenant, department="billing", transfer_attempts=[
          {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])
      rows, total = summary(db, scope_for(db, lead, tenant), "department", ctx=context(departments=("support",)))
      assert list(rows) == ["Support", "Other departments"] and total["calls"] == 2

  def test_builder_group_by_person_limited_shows_other(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      ppl = {"Omar Haddad": "support", "Sara Ali": "billing"}
      for person in ("Omar Haddad", "Sara Ali", None):
          report_call(db, tenant, department="support", put_through_to=person)
      report_call(db, tenant, department="billing", put_through_to="Omar Haddad", transfer_attempts=[
          {"department": "support", "style": "warm", "outcome": "declined", "notes_due": False}])  # not in view
      ctx = context(departments=("support",), people_departments=ppl)
      rows, total = summary(db, scope_for(db, lead, tenant), "person", ctx=ctx)
      assert list(rows) == ["Omar Haddad", "Unknown", "Other departments"]
      assert rows["Omar Haddad"]["calls"] == 1 and rows["Other departments"]["calls"] == 2 and total["calls"] == 4
      # Rows, sorting and the billing call's extension: Task 3, test_other_departments_calls_hide_person_and_extension

  def test_masked_group_by_caller_keeps_same_suffix_callers_apart(db, owner, tenant):
      for number, n in (("+971505550101", 2), ("+971509990101", 1)):
          for _ in range(n):
              report_call(db, tenant, caller_id=number, caller_e164=number)
      out, _ = groups(db, scope_for(db, owner, tenant), "caller", mask_numbers=True)
      assert [(label, t["calls"]) for label, t in out] == [("•••101", 2), ("•••101", 1)]

  def test_caller_groups_order_by_calls_not_number(db, owner, tenant):
      for number, hour in (("+15550000009", 9), ("+15550000001", 10), ("+15550000001", 11)):
          report_call(db, tenant, caller_e164=number, started_at=datetime(2026, 11, 20, hour))
      report_call(db, tenant, caller_e164="+15550000005", started_at=datetime(2026, 11, 20, 8))
      rows, _ = summary(db, scope_for(db, owner, tenant), "caller")
      assert list(rows) == ["+15550000001", "+15550000005", "+15550000009"]  # 2 calls; then first call 08:00 before 09:00

  def test_caller_groups_keep_the_top_and_other(db, owner, tenant, monkeypatch):
      monkeypatch.setattr(custom, "TOP_CALLERS", 2)
      for number, n in (("+15550000001", 3), ("+15550000002", 2), ("+15550000003", 1), ("+15550000004", 1)):
          for _ in range(n):
              report_call(db, tenant, caller_e164=number)
      report_call(db, tenant, caller_e164=None, caller_id="anonymous")
      rows, total = summary(db, scope_for(db, owner, tenant), "caller")
      assert [(k, r["calls"]) for k, r in rows.items()] == [
          ("+15550000001", 3), ("+15550000002", 2), ("Unknown", 1), ("Other callers", 2)]
      assert total["calls"] == 8

  def test_caller_grouping_waits_for_caller_numbers(db, owner, tenant, monkeypatch):
      monkeypatch.setattr(caller_numbers, "ready", lambda db: False)
      with pytest.raises(custom.CallerNumbersNotReady):
          summary(db, scope_for(db, owner, tenant), "caller")

  def test_hour_groups_merge_the_repeated_hour_when_clocks_go_back(db, owner, tenant):
      for utc in (datetime(2026, 10, 25, 0, 30), datetime(2026, 10, 25, 1, 30)):  # 01:30 BST, then 01:30 GMT
          report_call(db, tenant, started_at=utc)
      day = {"range": "custom", "date_from": "2026-10-25", "date_to": "2026-10-25"}
      rows, total = summary(db, scope_for(db, owner, tenant), "hour", ctx=context(time_zone="Europe/London"), **day)
      assert len(rows) == 24 and rows["2026-10-25 01:00"]["calls"] == 2 and total["calls"] == 2
      assert rows["2026-10-25 00:00"]["calls"] == 0  # a date group keeps its empty buckets

  def test_day_groups_follow_the_organisations_zone(db, owner, tenant):
      report_call(db, tenant, started_at=datetime(2026, 11, 20, 21, 0))  # 01:00 on the 21st in Dubai
      rows, _ = summary(db, scope_for(db, owner, tenant), "day", ctx=context(time_zone="Asia/Dubai"))
      assert rows["2026-11-21"]["calls"] == 1 and rows["2026-11-20"]["calls"] == 0
      rows, _ = summary(db, scope_for(db, owner, tenant), "week", ctx=context(time_zone="Asia/Dubai"))
      assert list(rows)[0] == "Week of 2026-11-16"  # the Monday, though the 7 days start on the 18th

  def test_grouping_is_one_grouped_query(db, owner, tenant):
      report_call(db, tenant, department="billing")
      seen = []
      listen = lambda conn, cur, statement, *a: seen.append(statement)  # noqa: E731
      event.listen(db.get_bind(), "before_cursor_execute", listen)
      try:
          summary(db, scope_for(db, owner, tenant), "department")
      finally:
          event.remove(db.get_bind(), "before_cursor_execute", listen)
      grouped = [s for s in seen if "GROUP BY" in s]
      assert len(grouped) == 1 and "CASE" in grouped[0]  # subtotals in SQL, keyed by the group index
      assert len(seen) <= 3  # the values, the subtotals, the independent total
  ```
- [ ] **Step 2: Run the tests.** Use the Docker command with `tests/test_reports_no_raw_sql.py tests/test_report_builder_grouping.py`.
  Expected: `test_reports_never_import_raw_sql` fails at its last assert (`custom.py` is missing), and the grouping tests fail at import. Any other `found` entry from a Project 1–4 file is a real finding. Rewrite that query with the expression API. Don't add an exemption.
- [ ] **Step 3: Implement the grouping in `custom.py`.** These are the algorithms the signatures leave open:
  ```python
  def local_buckets(period, zone, unit, date_format):
      tz = local_time.zone(zone)
      if unit == "hour":
          # Local whole hours, in UTC: walk the period in 15-minute steps (every zone's offset is a multiple of 15)
          # and start a bucket wherever the local clock reads :00. Label "<date_text> HH:00".
      else:
          # Local day starts via local_time.start_of_day: every day ("day"), every Monday ("week", the first bucket
          # labelled by the Monday on or before period.first_day), every 1st ("month", label "Nov 2026" /
          # "11/2026" / "2026-11"). The first bucket starts at period.start and the last ends at period.end.
      return buckets  # contiguous, in time order

  def group_plan(db, scope, f, period, ctx, d):
      if d.group_by in DATE_GROUPS:
          buckets = local_buckets(period, ctx.time_zone, d.group_by, d.date_format)
          labels = list(dict.fromkeys(b.label for b in buckets))   # the repeated hour when clocks go back is one group
          at = {label: i for i, label in enumerate(labels)}
          key = case(*((CallLog.started_at < b.end, at[b.label]) for b in buckets), else_=len(labels) - 1)
          return GroupPlan(key, [Group(i, l) for i, l in enumerate(labels)], keep_empty=True)
      if d.group_by == "outcome":
          order = [x for x in Disposition]   # OUTCOME_LABELS' order
          return GroupPlan(case({x: i for i, x in enumerate(order)}, value=CallLog.disposition),
                           [Group(i, OUTCOME_LABELS[x.value]) for i, x in enumerate(order)], keep_empty=False)
      raw = {"department": CallLog.department, "person": CallLog.put_through_to, "caller": CallLog.caller_e164}[d.group_by]
      if d.group_by == "caller":
          if not caller_numbers.ready(db):
              raise CallerNumbersNotReady
          q = report_query(scope, f, period.start, period.end, [raw]).where(raw.is_not(None)) \
              .group_by(raw).order_by(func.count().desc(), func.min(CallLog.started_at), func.min(CallLog.id)) \
          .limit(TOP_CALLERS)
          named = list(db.scalars(q))                 # by calls, then first call, then its id: never by number
          shown = [shown_number(v, f) for v in named]
          null_label, other_label = UNKNOWN, OTHER_CALLERS
      else:
          person = d.group_by == "person"
          q = report_query(scope, f, period.start, period.end, [raw]).where(raw.is_not(None))
          if person:
              q = q.where(in_view_clause(scope))   # Project 0: a person counts by name only on a call in view
          values = db.scalars(q.distinct())
          if person:
              label_of = lambda v: v                                            # noqa: E731
              visible = lambda v: visible_person(v, scope, ctx.people_departments)  # noqa: E731
          else:
              label_of = lambda v: department_cell(v, scope, ctx)               # noqa: E731
              visible = lambda v: scope.departments is None or v in scope.departments  # noqa: E731
          named = sorted((v for v in values if visible(v)), key=lambda v: (label_of(v).casefold(), v))
          shown = [label_of(v) for v in named]
          null_label = NO_DEPARTMENT_LABEL if d.group_by == "department" else UNKNOWN
          other_label = OTHER_DEPARTMENTS_LABEL
      n = len(named)
      null_index = n + 1 if (d.group_by == "department" and scope.departments is not None) else n
      # department_cell's rule: a limited viewer sees calls about no department as "Other departments" too.
      named_key = case({v: i for i, v in enumerate(named)}, value=raw, else_=n + 1)
      if d.group_by == "person" and scope.departments is not None:
          # A call outside the viewer's departments shows any person as Other departments (Project 0's in_view).
          key = case((raw.is_(None), null_index), (~in_view_clause(scope), n + 1), else_=named_key)
      else:
          key = case((raw.is_(None), null_index), else_=named_key)
      groups = [*(Group(i, s) for i, s in enumerate(shown)), Group(n, null_label), Group(n + 1, other_label)]
      return GroupPlan(key, groups, keep_empty=False)
  ```
  - `visible_person(name, scope, people)` is `scope.departments is None or people.get(name) in scope.departments`. A name not in the directory is not visible to a limited viewer.
  - `in_view_clause(scope)` is `true()` when `scope.departments is None`, else `CallLog.department.in_(sorted(scope.departments))`. A NULL department is out of view, as Project 0's `in_view` has it.
  - `aggregates(fields)`:
    - a `sum` field gives `func.sum(expr)`;
    - a `count_true` field gives `func.sum(case((expr.is_(True), 1), else_=0))`;
    - for `spam`, the expression is already boolean.

    A SUM over only NULLs stays None.
  - `group_totals` runs one query. Label the key once, `g = plan.key.label("g")`, and run `report_query(scope, f, start, end, [g, func.count(), *aggregate expressions]).group_by(g)`, so the `CASE` is rendered once and GROUP BY names the label (SQLite would treat two renderings with their own bind parameters as different expressions). It returns `{index: {"calls": n, key: value…}}`.
  - `overall_total` runs the same query without the group key. It is a separate count, so `test_group_subtotals_sum_to_total_and_the_call_log` checks a real equality.
- [ ] **Step 4: Run the tests.** Use the Docker command with `tests/test_reports_no_raw_sql.py tests/test_report_builder_grouping.py`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/custom.py tests/test_reports_no_raw_sql.py tests/test_report_builder_grouping.py
  git commit -m "feat(reports): group custom reports in the database, in the viewer's access

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: `build_custom`: columns, layouts, decryption and caps

**Files:**
- Modify: `backend/services/reports/custom.py`: add `build_custom` and its row reading
- Modify: `backend/services/reports/call_detail.py:86-94`: rename `_summaries` to `summaries` (public) and update its one caller (`:117`)
- Modify: `backend/services/reports/registry.py:32-49`: add `CUSTOM` and `report_def`
- Test: `tests/test_report_builder.py` (new)

**Interfaces:**
- Consumes: Tasks 1–2; `summaries(db, scope, ids)` (`call_detail.py`); `report_header`, `scoped_filters`, `resolve_period`, `department_cell`, `shown_number`, `OUTCOME_LABELS`, `in_view` (`filters.py`); `MASKED_UNSORTABLE`/`LIMITED_UNSORTABLE` (Project 0, `call_detail.py`); Project 2's `page_window`, `row_cap(ctx)`, `ctx.streamed`, `CHUNK` and `ReportDef.stream`.
- Produces:
  - `build_custom(db: Session, scope: OrgScope, req: ReportRequest, ctx: ReportContext) -> ReportResult`. It raises `CustomRefused("Choose the report's columns.")` when `req.definition is None` (the routes check it first), and whatever `refusal(scope, req.definition)` returns. It never raises `HTTPException`.
  - `class CustomRefused(Exception)` with `.detail`; `class NoVisibleColumns(CustomRefused)` ("None of this report's columns are open to you."); `class CallerGroupRefused(CustomRefused)` (`CALLER_GROUP_NEEDS = "Grouping by caller needs access to call logs."` without `calls.view`, Project 4's `ONE_ORGANISATION` when `scope.tenant is None`). Callers look it up as `custom.refusal(...)`, through the module, so tests can patch it.
  - `refusal(scope, d) -> CustomRefused | None`: `CallerGroupRefused` when `d.group_by == "caller"` and (`not scope.can(Cap.CALLS_VIEW)` or `scope.tenant is None`); `NoVisibleColumns` when the layout is `table` and no chosen field is `allowed` (a summary always has Calls); else None. No query.
  - `stream_custom(db, scope, req, ctx) -> Iterator[list[Line]]`, registered as `CUSTOM.stream`. Each item is a plain `(kind, value)` tuple, `("heading" | "row" | "subtotal", dict | str)`, the shape Task 5 names `Line`. The table layout reads display rows in report order, `call_detail.CHUNK` at a time (`OFFSET`), with `db.commit()` after each read as Project 2's streams do, and yields each chunk with a `heading` where a group starts and its `subtotal` where it ends (from `group_totals`). It stops after the cap below. The summary layouts yield their summary rows as one chunk.
  - `custom_row_cap(definition: CustomDefinition) -> int | None`. `ENCRYPTED_ROW_LIMIT` when `has_encrypted()`, else None. The cap of a download is `min(call_detail.row_cap(ctx), custom_row_cap(d) or row_cap(ctx))`.
  - `registry.CUSTOM = ReportDef("custom", "Custom report", "Your own columns, grouping and layout.", build_custom, stream=stream_custom)`. No `count`: Project 2's default `count_rows` counts the matching calls, `count(*)` over `report_query`, whatever the layout, so a summary over many calls is also built in the worker (AV-1). Project 4's `callers` and `needs` stay unset: whether a custom report waits or needs `calls.view` depends on its definition (`refusal`, Task 4's `registry.waits`). It is **not** in `REPORTS`, so the catalogue and `test_registry_lists_…` are unchanged.
  - When `ctx.streamed`, `build_custom` returns the head only: the table's `columns`, `rows=[]`, `groups=[]`, `total`, `total_rows` and `truncated`.
  - `build_custom` raises `CallerNumbersNotReady` when it is reached with a caller group before the backfill. That is a guard for paths that skip the router's check (`render_to_file`, schedules). Project 2's worker treats it as a failed job, and Project 3's dispatcher as a failed run.
  - `registry.report_def(key: str) -> ReportDef | None` returns `REPORTS.get(key)`, or `CUSTOM` for `"custom"`.
  - Result shape:
    - `key="custom"`, `title="Custom report"`, and the subtitle from the copy table.
    - `page=PageSetup(orientation, paper)` and `formats=Formats(date=…, duration=…)`.
    - `download_limit=custom_row_cap(…)`.
    - No `cards`.
    - Layout `table`: `tables=[Table(key="calls", title="Calls", columns=…, rows=…, groups=…, total=…)]`.
    - Layout `summary` and `chart_and_table`: `tables=[Table(key="summary", title="Summary", columns=[group, calls, *aggregated])]`, all groups on one page.
    - `chart_and_table` with `bars`: `bars=StackedBars(title, series=[Series(key="calls", label="Calls")], rows=[BarRow(label, [n], n)])` for the first `BAR_GROUPS` groups. With `line`: `line=LineChart(title, points=[…every group…])`.
  - Columns: `Column(key=field.key, label=choice.label or field.label, kind=field.kind, sortable=field.sortable)`. In the summary table: `Column("group", GROUP_NAMES[by], "text")`, `Column("calls", "Calls", "int")`, then each chosen field with an aggregate, labelled as the person labelled it. Bool counts use kind `int`.
  - Cells: `display` decides each value:
    - `outcome`: `OUTCOME_LABELS`;
    - `department`: `department_cell`;
    - `person`: `UNKNOWN` for None; the name only when `in_view(call.department, scope)` and `visible_person(...)` are both true; else `OTHER_DEPARTMENTS_LABEL`;
    - `transferred_to_extension`: None for a call that isn't `in_view` (Project 0), read as `case((in_view_clause(scope), CallLog.transferred_to_extension), else_=None)`;
    - `number`: `shown_number`;
    - `action_items` are joined with "; " as in Call detail.
  - Sorting:
    - Rows order by `plan.key` (when grouped), then the sort, then `CallLog.id.desc()`.
    - The sort is `req.sort or definition.sort`, in the direction of `req.desc` when `req.sort` is set, else `definition.desc`. With neither, rows are newest first (`started_at` desc), as in Call detail.
    - After the final `scoped_filters`, a sort on a `maskable` field while `f.mask_numbers` is on falls back to `started_at` descending, and every maskable column comes back `sortable=False` (`Column.model_copy`), as Project 0 rules for Call detail. Not a 422.
    - Sorting by `department` or `put_through_to` orders by that field's own group key (`group_plan` with that group-by), never by the raw name. So "Other departments" rows sort together, last. Sorting by `transferred_to_extension` orders by the nulled expression above.
  - Groups in the table layout come from `group_totals` and the page window. The `GroupBlock` algorithm:
    ```python
    # counts: [(index, calls)] in group order, non-empty only; P[g]: rows before group g.
    # Page window [o, o + size). For each group g overlapping it:
    #   start = max(P[g], o) - o; count = min(P[g] + calls, o + size) - max(P[g], o)
    #   continued = P[g] < o; subtotal = {"calls": calls, ...} when P[g] + calls <= o + size, else None
    # The subtotal row's text goes in the first column without an aggregate: "Subtotal: 120 calls"; the total's
    # likewise "Total: 1,234 calls". When every column is aggregated, no cell carries the words.
    ```

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builder.py`. The `_frozen` fixture is as in Task 2, plus `five` copied from `tests/test_report_builders.py:60-66`.
  ```python
  import dataclasses
  from datetime import datetime

  import pytest
  from sqlalchemy import event

  from backend.models import MemberRole
  from backend.models import types as model_types
  from backend.permissions import Cap
  from backend.schemas.report_builder import CustomDefinition
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services import caller_numbers
  from backend.services.reports import call_detail, fields
  from backend.services.reports.custom import (CallerGroupRefused, NoVisibleColumns, build_custom, custom_row_cap,
                                               stream_custom)
  from backend.services.reports.fields import FIELDS
  from tests.conftest import make_member
  from tests.report_helpers import context, freeze, report_call, scope_for

  def run(db, scope, cols, ctx=None, page=1, page_size=50, **kw):
      filters = kw.pop("filters", {})
      d = CustomDefinition(columns=[c if isinstance(c, dict) else {"field": c} for c in cols], **kw)
      return build_custom(db, scope, ReportRequest(filters=ReportFilters(**filters), definition=d, page=page,
                                                   page_size=page_size), ctx or context())

  def test_builder_runs_in_viewer_scope(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, department="support", caller_name="Mine")
      report_call(db, tenant, department="billing", caller_name="Theirs")
      r = run(db, scope_for(db, lead, tenant), ["caller_name"], filters={"departments": ["billing"]},
              ctx=context(departments=("support",)))
      assert [row["caller_name"] for row in r.tables[0].rows] == ["Mine"]  # billing in the filter can't widen it
      assert "Theirs" not in r.model_dump_json() and "illing" not in " ".join(r.chips)

  def test_builder_drops_summary_without_calls_view(db, owner, tenant, five, monkeypatch):
      seen = []
      monkeypatch.setattr(model_types, "decrypt_value", lambda t: seen.append(t) or "")
      scope = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
      r = run(db, scope, ["started_at", {"field": "ai_summary", "label": "Notes"}])
      assert [c.key for c in r.tables[0].columns] == ["started_at"] and seen == []
      assert r.download_limit is None  # nothing encrypted left in this viewer's output
      with pytest.raises(NoVisibleColumns, match="None of this report's columns are open to you."):
          run(db, scope, ["ai_summary", "action_items"])  # a domain exception: the worker and dispatcher catch it

  def test_builder_decrypts_only_scoped_calls(db, tenant, monkeypatch):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      for i in range(2):
          report_call(db, tenant, department="support", ai_summary=f"Mine {i}")
      report_call(db, tenant, department="billing", ai_summary="Theirs")
      decrypted, reads = [], []
      real = model_types.decrypt_value
      monkeypatch.setattr(model_types, "decrypt_value", lambda t: decrypted.append(t) or real(t))
      listen = lambda conn, cur, s, *a: "ai_summary" in s and reads.append(s)  # noqa: E731
      event.listen(db.get_bind(), "before_cursor_execute", listen)
      try:
          r = run(db, scope_for(db, lead, tenant), ["started_at", "ai_summary"], ctx=context(departments=("support",)))
      finally:
          event.remove(db.get_bind(), "before_cursor_execute", listen)
      assert sorted(row["ai_summary"] for row in r.tables[0].rows) == ["Mine 0", "Mine 1"]
      assert reads and all("call_logs.tenant_id =" in s and ("json_each" in s or "call_logs.department IN" in s)
                           for s in reads)  # the department clause, never by id alone
      assert "Theirs" not in [real(t) for t in decrypted]  # no out-of-scope summary is ever decrypted

  def test_other_departments_calls_hide_person_and_extension(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, department="billing", put_through_to="Omar Haddad", transferred_to_extension="2417",
                  transfer_attempts=[{"department": "support", "style": "warm", "outcome": "declined",
                                      "notes_due": False}])
      report_call(db, tenant, department="support", put_through_to="Omar Haddad", transferred_to_extension="1100")
      ctx = context(departments=("support",), people_departments={"Omar Haddad": "support"})
      scope = scope_for(db, lead, tenant)
      cols = ["started_at", "put_through_to", "transferred_to_extension"]
      for kw in ({}, {"group_by": "person"}, {"group_by": "person", "layout": "summary"},
                 {"group_by": "department", "layout": "chart_and_table"}):
          for sort in (None, "put_through_to", "transferred_to_extension"):
              for desc in (True, False):
                  r = run(db, scope, cols, ctx=ctx, sort=sort, desc=desc, **kw)
                  assert "2417" not in r.model_dump_json(), (kw, sort, desc)
                  if kw.get("layout", "table") == "table":
                      rows = r.tables[0].rows
                      assert sum(row["put_through_to"] == "Omar Haddad" for row in rows) == 1
                      assert {row["put_through_to"] for row in rows} == {"Omar Haddad", "Other departments"}
      by_ext = run(db, scope, cols, ctx=ctx, sort="transferred_to_extension", desc=False).tables[0].rows
      assert [row["transferred_to_extension"] for row in by_ext] == [None, "1100"]  # sorted on the nulled value

  def test_masked_sort_falls_back_to_newest_first(db, owner, tenant):
      for number, hour in (("+15550000009", 9), ("+15550000001", 10)):
          report_call(db, tenant, caller_id=number, started_at=datetime(2026, 11, 20, hour))
      t = run(db, scope_for(db, owner, tenant), ["caller_id", "callback_number", "started_at"], sort="caller_id",
              desc=False, filters={"mask_numbers": True}).tables[0]
      assert [row["started_at"].hour for row in t.rows] == [10, 9]  # newest first, not by number; not a 422
      assert {c.key: c.sortable for c in t.columns}["caller_id"] is False
      assert {c.key: c.sortable for c in t.columns}["callback_number"] is False

  def test_caller_group_needs_calls_view_and_one_org(db, owner, tenant, super_admin):
      report_call(db, tenant, caller_e164="+15550000001")
      narrow = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
      with pytest.raises(CallerGroupRefused, match="Grouping by caller needs access to call logs."):
          run(db, narrow, ["started_at"], group_by="caller", layout="summary")
      with pytest.raises(CallerGroupRefused):
          run(db, scope_for(db, super_admin), ["started_at"], group_by="caller", layout="summary")  # all organisations
      assert run(db, scope_for(db, owner, tenant), ["started_at"], group_by="caller", layout="summary").tables

  def test_builder_masks_all_number_fields(db, owner, tenant):
      report_call(db, tenant, caller_id="+971505550101", callback_number="+971505550222",
                  caller_e164="+971505550101")
      r = run(db, scope_for(db, owner, tenant), ["caller_id", "callback_number", "started_at"],
              filters={"mask_numbers": True}, group_by="caller")
      dumped = r.model_dump_json()
      assert "5550101" not in dumped and "5550222" not in dumped
      assert r.tables[0].groups[0].label == "•••101"
      assert {f.key for f in FIELDS.values() if f.maskable} == {"caller_id", "callback_number"}

  def test_table_layout_groups_carry_across_pages(db, owner, tenant):
      for dep, n in (("billing", 3), ("support", 2)):
          for _ in range(n):
              report_call(db, tenant, department=dep, duration_seconds=10)
      scope = scope_for(db, owner, tenant)
      t = run(db, scope, ["started_at", "duration_seconds"], group_by="department", page=1, page_size=2).tables[0]
      assert [(g.label, g.start, g.count, g.continued, g.subtotal) for g in t.groups] == [
          ("Billing", 0, 2, False, None)]
      t = run(db, scope, ["started_at", "duration_seconds"], group_by="department", page=2, page_size=2).tables[0]
      assert [(g.label, g.count, g.continued) for g in t.groups] == [("Billing", 1, True), ("Support", 1, False)]
      assert t.groups[0].subtotal == {"calls": 3, "duration_seconds": 30, "started_at": "Subtotal: 3 calls"}
      assert t.groups[1].subtotal is None and t.total["started_at"] == "Total: 5 calls"
      assert t.total_rows == 5

  def test_summary_and_chart_layouts(db, owner, tenant):
      for d in ("billing", "billing", "support"):
          report_call(db, tenant, department=d, duration_seconds=60)
      scope = scope_for(db, owner, tenant)
      r = run(db, scope, [{"field": "duration_seconds", "label": "Talk time"}, "caller_name"], group_by="department",
              layout="chart_and_table")
      t = r.tables[0]
      assert [c.label for c in t.columns] == ["Department", "Calls", "Talk time"]  # text columns have no summary
      assert [(row["group"], row["calls"], row["duration_seconds"]) for row in t.rows] == [
          ("Billing", 2, 120), ("Support", 1, 60)]
      assert r.bars.title == "Calls by department" and [b.total for b in r.bars.rows] == [2, 1]
      assert r.cards == [] and r.subtitle == "Calls by department"
      r = run(db, scope, ["started_at"], group_by="day", layout="chart_and_table", chart="line")
      assert len(r.line.points) == 7 and sum(p.value for p in r.line.points) == 3  # empty days kept as 0

  def test_bar_chart_stops_at_30_groups(db, owner, tenant, monkeypatch):
      monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
      for i in range(31):
          report_call(db, tenant, caller_e164=f"+1555000{i:04}")
      r = run(db, scope_for(db, owner, tenant), ["started_at"], group_by="caller", layout="chart_and_table")
      assert len(r.bars.rows) == 30 and r.bars.title == "Calls by caller, first 30"
      assert len(r.tables[0].rows) == 31

  def test_encrypted_columns_cap_downloads_at_5000(db, owner, tenant, five, monkeypatch):
      monkeypatch.setattr(fields, "ENCRYPTED_ROW_LIMIT", 3)
      r = run(db, scope_for(db, owner, tenant), ["started_at", "ai_summary"], ctx=context(for_export=True))
      assert (len(r.tables[0].rows), r.tables[0].total_rows, r.truncated, r.download_limit) == (3, 5, True, 3)
      assert custom_row_cap(CustomDefinition(columns=[{"field": "started_at"}])) is None
      streamed = context(for_export=True, streamed=True)
      req = ReportRequest(definition=CustomDefinition(columns=[{"field": "started_at"}, {"field": "ai_summary"}]))
      head = build_custom(db, scope_for(db, owner, tenant), req, streamed)
      assert head.tables[0].rows == [] and head.truncated
      lines = [x for chunk in stream_custom(db, scope_for(db, owner, tenant), req, streamed) for x in chunk]
      assert [kind for kind, _ in lines] == ["row"] * 3  # the stream stops at the same cap

  def test_stream_carries_group_headings_and_subtotals(db, owner, tenant, monkeypatch):
      monkeypatch.setattr(call_detail, "CHUNK", 2)
      for dep, n in (("billing", 3), ("support", 2)):
          for _ in range(n):
              report_call(db, tenant, department=dep, duration_seconds=10)
      req = ReportRequest(definition=CustomDefinition(columns=[{"field": "started_at"}, {"field": "duration_seconds"}],
                                                      group_by="department"))
      chunks = list(stream_custom(db, scope_for(db, owner, tenant), req, context(for_export=True, streamed=True)))
      kinds = [kind for chunk in chunks for kind, _ in chunk]
      assert kinds == ["heading", "row", "row", "row", "subtotal", "heading", "row", "row", "subtotal"]
      assert len(chunks) == 3  # 2 + 2 + 1 rows, each chunk its own read

  def test_page_and_formats_travel_with_the_result(db, owner, tenant):
      r = run(db, scope_for(db, owner, tenant), ["started_at"], orientation="portrait", paper="letter",
              date_format="dd/mm/yyyy", duration_format="seconds")
      assert (r.page.orientation, r.page.paper, r.formats.date, r.formats.duration) == (
          "portrait", "letter", "dd/mm/yyyy", "seconds")
  ```
- [ ] **Step 2: Run the tests.** Use the Docker command with `tests/test_report_builder.py`.
  Expected: FAIL at import: `build_custom` doesn't exist yet.
- [ ] **Step 3: Implement**, following the interface.
  - `build_custom`:
    1. Raise `refusal(scope, req.definition)` if it returns one.
    2. `f = scoped_filters(req.filters, scope, ctx.people_departments)`, then `period = resolve_period(f, ctx.time_zone, ctx.today)`.
    3. Keep only the chosen columns whose field is `allowed`, then apply the masked and limited sort fallbacks against `f`.
    4. Build the layout.
    5. Finish with `report_header(f, period, ctx)`.
  - Paging follows Project 2's `page_window(req, ctx)`: the screen reads one page; a non-streamed download reads `(1, cap)`; a streamed one reads no rows and leaves them to `stream_custom`. `cap = min(call_detail.row_cap(ctx), custom_row_cap(d) or call_detail.row_cap(ctx))` and `truncated = total_rows > cap`. The table layout's `total_rows` is the overall call count.
  - Encrypted columns are filled per chunk with `call_detail.summaries(db, scope, ids)`, which re-applies `in_scope`.
- [ ] **Step 4: Run the tests.** Use the Docker command with `tests/test_report_builder.py tests/test_report_builder_grouping.py tests/test_report_builders.py`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/custom.py backend/services/reports/call_detail.py backend/services/reports/registry.py tests/test_report_builder.py
  git commit -m "feat(reports): build custom reports: columns, groups with subtotals, summary and chart layouts

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: Running, saving, auditing and downloading a custom report

**Files:**
- Modify: `backend/routers/reports.py`:
  - `_report` (`:92-96`) uses `report_def`;
  - `run_report` (`:130-135`) and `export_response` (Project 1's extraction of `export_report`, `:146-167`) check `definition` against the key;
  - Project 4's `registry.waits` also waits for a caller group;
  - `catalog` (`:119-127`) adds `fields`.
- Modify: `backend/schemas/reports.py:187-191`: `class FieldInfo(BaseModel): key; label; kind; sortable; aggregate; encrypted` and `ReportCatalog.fields: list[FieldInfo]`
- Modify: `backend/services/reports/audit.py` (Project 0): add `audit_definition`
- Modify: `backend/models/report_template.py` (Project 1): add `definition: Mapped[dict | None] = mapped_column(JSON)`
- Modify: `backend/database.py`: in `run_migrations`, `_ensure_column(conn, "report_templates", "definition", "JSON")`
- Modify, all Project 1 code:
  - `backend/schemas/report_templates.py`: `TemplateCreate` (its `report_key` check uses `report_def`), `TemplateChange` and `TemplateOut` get `definition`, and `problem` can be `STALE_DEFINITION`;
  - `backend/services/reports/templates.py`: `template_request`, and add `StaleDefinition` and `STALE_DEFINITION`;
  - `backend/routers/report_templates.py`: create, change and clone store `definition`; run and export use `report_def(template.report_key)` in place of `REPORTS[...]`; `Unreadable` becomes 409 with `STALE_DEFINITION` when it is a `StaleDefinition`; the saved and changed audit details;
  - `tests/report_helpers.py`: `make_template(..., definition=None)`.
- Modify, Project 2 code:
  - `backend/services/reports/render.py` (`render_in`): look up the builder with `report_def`; parse `request_json` with `ReportRequest.model_validate_json`, so `definition` round-trips; and lower the row cap to `custom_row_cap(definition)` when it is smaller, for both `ctx.row_cap` and the writer's `row_cap`, so the truncation line names it. This covers every caller of `render_to_file` (routes, worker, Project 3).
  - `backend/services/reports/exports.py`: `request_export` adds `"definition": audit_definition(...)` to `reports.export_requested` when the request has one; the ready email's title and `ExportOut.title` use `report_def(key).title`; the worker fails a job that raises `CustomRefused` with its `.detail` (reason `"refused"`), no retry.
  - Every other `REPORTS[...]` lookup (Step 3, "Every lookup").
- Modify: `tests/test_permission_matrix.py`: two rows after `:270`.
- Modify, only if Project 3 is merged (`backend/services/reports/schedules.py` exists): Step 4.
- Test: `tests/test_report_builder_routes.py` (new)

**Interfaces:**
- Consumes:
  - Tasks 1–3;
  - Project 1: `visible_template`, `template_request`, `Unreadable`, `make_template`, `roles.builtin(db, "manager")` (as Project 1's tests use it), and the routes `POST /api/reports/templates`, `PATCH /{id}` (`TemplateChange`, with `version`), `POST /{id}/clone` (`{name}`), `POST /{id}/run` and `POST /{id}/export`;
  - `audit_filters` (Project 0);
  - `render_to_file` and `RenderSpec` (Project 2);
  - `registry.waits` and `PREPARING` (Project 4).
- Produces:
  - `audit_definition(definition: CustomDefinition) -> dict`. It returns `{"columns": [field keys in order], "group_by", "layout", "chart"}` and never a label (S6). It is recorded as `details["definition"]`:
    - by `export_response` whenever the request carries a definition, which covers the ad-hoc and template downloads;
    - by Project 2's `request_export` on `reports.export_requested`;
    - on `reports.template_saved` and `reports.template_cloned` for a custom template;
    - on `reports.template_changed` when `"definition"` is in `changed`;
    - on `reports.top_callers_viewed` (Project 4's action), which a run grouped by caller records as `{rows, filters: audit_filters(f), definition: audit_definition(d)}`, from `run_report` and the template run, unless the result is `preparing`. `rows` is the summary's group count, or the table's `total_rows`.
  - `templates.StaleDefinition(Unreadable)` and `templates.STALE_DEFINITION = "This report uses a column that's no longer offered. Edit it to choose another."`. Because it is an `Unreadable`, every existing catch handles it: run and export give 409 and `TemplateOut.problem` is set. Where Project 1 turns `Unreadable` into copy, a `StaleDefinition` gives `STALE_DEFINITION`.
  - `template_request(...)` returns a `ReportRequest` with `definition=CustomDefinition.model_validate(template.definition)` for a custom template. A `ValidationError` from that, or from building the final `ReportRequest(...)` (a saved sort or a saved range the definition no longer fits), raises `StaleDefinition`, never a 500. Ready-made templates are unchanged.
  - The template routes answer 409 with `.detail` for a `CustomRefused` from `custom.refusal(scope, request.definition)`, checked before building or queuing.
  - Template bodies:
    - `TemplateCreate.definition: CustomDefinition | None = None`, with a validator that requires `definition` exactly when `report_key == "custom"`, else "Only a custom report takes columns." or "Choose the report's columns.". It also runs `check_request(filters, definition, sort)` against the filters being saved;
    - `TemplateChange.definition: CustomDefinition | None = None`, refused on a ready-made template. The PATCH route runs `check_request` against the merged result (stored filters and sort, overlaid by the change) and answers 422 with its message;
    - both refuse `len(json.dumps(definition.model_dump(mode="json")))` over `fields.DEFINITION_BYTES` with "This report is too large to save.".

    Store `definition.model_dump(mode="json")`. A definition change bumps `version` as any change does (S10: Project 3 pauses a schedule another person's edit touched). Clone copies `definition` as it is.
  - Ruling 1 stands for ad-hoc definitions: they need no `reports.build` (see the ruling for why).
  - `registry.waits(db, report, filters, definition=None)` (Project 4's, gaining an optional `definition`) is also true when `definition is not None and definition.group_by == "caller"`. So a run returns Project 4's `registry.preparing(...)` result and a download answers 409 `PREPARING`.
  - `catalog` returns `fields=[FieldInfo(...) for f in FIELDS.values() if allowed(f, scope)]`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builder_routes.py`. Imports: `CSRF`, `DAY`, `calls` and `lead` from `tests/test_reports_router.py:16-35`; `make_template` and `scope_for` from `tests/report_helpers.py`; `roles` from `backend.services`.
  ```python
  DEF = {"columns": [{"field": "started_at"}, {"field": "caller_name", "label": "=HYPERLINK(\"x\")"}],
         "group_by": "department", "layout": "summary"}
  TABLE = {**DEF, "group_by": "none", "layout": "table"}

  def run(client, body):
      return client.post("/api/reports/custom", json=body, headers=CSRF)

  def save(client, definition=DEF, name="Mine"):
      return client.post("/api/reports/templates", json={"name": name, "report_key": "custom", "filters": DAY,
                                                         "definition": definition}, headers=CSRF)

  def test_custom_runs_through_the_report_route(owner_client, calls):
      r = run(owner_client, {"filters": DAY, "definition": DEF})
      assert r.status_code == 200 and r.json()["key"] == "custom"
      assert run(owner_client, {"filters": DAY}).json()["detail"] == "Choose the report's columns."
      r = owner_client.post("/api/reports/call_detail", json={"filters": DAY, "definition": DEF}, headers=CSRF)
      assert r.status_code == 422 and "Only a custom report takes columns." in r.text
      assert "custom" not in [x["key"] for x in owner_client.get("/api/reports").json()["reports"]]

  def test_catalog_offers_only_the_fields_the_viewer_may_use(db, owner, tenant, owner_client):
      from backend.routers.reports import catalog
      narrow = dataclasses.replace(scope_for(db, owner, tenant), caps=frozenset({Cap.REPORTS_VIEW}))
      keys = [f.key for f in catalog(db=db, scope=narrow).fields]
      assert "ai_summary" not in keys and "action_items" not in keys and len(keys) == 20
      assert len(owner_client.get("/api/reports").json()["fields"]) == 22

  def test_shared_custom_template_runs_in_viewer_scope(app, db, owner, tenant, lead, calls):
      t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=TABLE,
                        role_ids=[roles.builtin(db, "manager").id])
      body = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{t.id}/run", json={},
                                                      headers=CSRF).json()
      assert body["tables"][0]["total_rows"] == 1  # the support call only: the lead's access, not the owner's
      assert "illing" not in json.dumps(body["tables"])

  def test_private_custom_template_of_colleague_is_404(app, db, owner, tenant, lead):
      other = make_tenant(db, "Other Corp", "other")
      other_owner = make_member(db, other, "boss@other.com", MemberRole.owner)
      c = authenticate(TestClient(app), lead)
      for t in (make_template(db, owner, tenant, report_key="custom", definition=DEF),        # a colleague's (AZ-13)
                make_template(db, other_owner, other, report_key="custom", definition=DEF)):  # another organisation's
          u = f"/api/reports/templates/{t.id}"
          assert c.get(u).status_code == 404
          assert c.post(f"{u}/run", json={}, headers=CSRF).status_code == 404
          assert c.post(f"{u}/export", json={"format": "csv"}, headers=CSRF).status_code == 404
          assert c.patch(u, json={"version": 1, "definition": TABLE}, headers=CSRF).status_code == 404
          assert c.post(f"{u}/clone", json={"name": "Mine now"}, headers=CSRF).status_code == 404

  def test_sharee_cannot_change_a_definition(app, db, owner, tenant, lead):
      t = make_template(db, owner, tenant, report_key="custom", definition=DEF,
                        role_ids=[roles.builtin(db, "manager").id])
      r = authenticate(TestClient(app), lead).patch(f"/api/reports/templates/{t.id}",
                                                    json={"version": t.version, "definition": TABLE}, headers=CSRF)
      assert r.status_code == 403 and db.get(ReportTemplate, t.id).definition["layout"] == "summary"

  def test_saved_masked_sort_falls_back_not_500(app, db, owner, tenant, lead, calls, tmp_path):
      sorted_def = {**TABLE, "columns": [{"field": "caller_id"}, {"field": "started_at"}], "sort": "caller_id"}
      t = make_template(db, owner, tenant, report_key="custom", definition=sorted_def,
                        filters={**DAY, "caller_number": "+15550000001"}, role_ids=[roles.builtin(db, "manager").id])
      r = authenticate(TestClient(app), lead).post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
      assert r.status_code == 200  # Project 1 forced masking for a non-owner
      assert {c["key"]: c["sortable"] for c in r.json()["tables"][0]["columns"]}["caller_id"] is False
      req = ReportRequest(filters=ReportFilters(**DAY), definition=CustomDefinition.model_validate(sorted_def))
      spec = RenderSpec(tenant_id=tenant.id, user_id=owner.id, membership_id=owner.memberships[0].id,
                        report_key="custom", template_id=t.id, request_json=req.model_dump_json(), fmt="csv",
                        row_cap=100_000, epoch=tenant.report_epoch, mask_forced=True)
      assert render_to_file(spec, tmp_path / "m.csv").rows == 2  # Project 3's forced masking: no ValidationError

  def test_caller_group_run_is_audited(owner_client, db, calls, monkeypatch):
      monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
      d = {**DEF, "group_by": "caller", "columns": [{"field": "started_at", "label": "Secret"}]}
      assert run(owner_client, {"filters": DAY, "definition": d}).status_code == 200
      (line,) = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.top_callers_viewed")).all()
      assert set(line.details) == {"rows", "filters", "definition"} and "Secret" not in json.dumps(line.details)

  def test_caller_group_refusals_over_http(super_admin_client, owner_client, db, owner, tenant, calls, monkeypatch):
      monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
      by_caller = {**DEF, "group_by": "caller"}
      r = run(super_admin_client, {"filters": DAY, "definition": by_caller})  # all organisations
      assert (r.status_code, r.json()["detail"]) == (422, ONE_ORGANISATION)
      t = make_template(db, owner, tenant, report_key="custom", filters=DAY, definition=by_caller)
      monkeypatch.setattr(custom, "refusal", lambda scope, d: custom.CallerGroupRefused(custom.CALLER_GROUP_NEEDS))
      r = owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
      assert (r.status_code, r.json()["detail"]) == (409, custom.CALLER_GROUP_NEEDS)  # a template answers 409

  def test_stale_definition_refuses_not_drops(owner_client, db, owner, tenant, calls):
      t = make_template(db, owner, tenant, report_key="custom", filters=DAY,
                        definition={**DEF, "columns": [{"field": "removed_in_an_upgrade"}]})
      r = owner_client.post(f"/api/reports/templates/{t.id}/run", json={}, headers=CSRF)
      assert (r.status_code, r.json()["detail"]) == (409, STALE_DEFINITION)
      assert owner_client.get(f"/api/reports/templates/{t.id}").json()["problem"] == STALE_DEFINITION

  def test_editing_a_definition_bumps_the_version_and_clone_keeps_it(owner_client, db):
      saved = save(owner_client).json()
      edited = {**DEF, "layout": "chart_and_table"}
      r = owner_client.patch(f"/api/reports/templates/{saved['id']}", json={"version": saved["version"],
                                                                            "definition": edited}, headers=CSRF)
      assert r.status_code == 200 and r.json()["version"] == saved["version"] + 1
      clone = owner_client.post(f"/api/reports/templates/{saved['id']}/clone", json={"name": "Copy"}, headers=CSRF)
      assert db.get(ReportTemplate, clone.json()["id"]).definition["layout"] == "chart_and_table"
      ready = owner_client.post("/api/reports/templates", json={"name": "R", "report_key": "call_detail"},
                                headers=CSRF).json()
      r = owner_client.patch(f"/api/reports/templates/{ready['id']}", json={"version": ready["version"],
                                                                            "definition": DEF}, headers=CSRF)
      assert r.status_code == 422 and "Only a custom report takes columns." in r.text

  def test_definition_size_and_kind_are_checked_on_save(owner_client, monkeypatch):
      assert save(owner_client, None).status_code == 422  # custom without a definition
      monkeypatch.setattr(fields, "DEFINITION_BYTES", 200)  # read at call time
      big = {**DEF, "columns": [{"field": k, "label": "ب" * 60} for k in ("started_at", "caller_name")]}
      r = save(owner_client, big)
      assert r.status_code == 422 and "This report is too large to save." in r.text

  def test_audit_never_records_custom_labels(owner_client, db, calls, monkeypatch):
      label = "Secret label 42"
      d = {**TABLE, "columns": [{"field": "caller_name", "label": label}]}
      saved = save(owner_client, d).json()
      tid = saved["id"]
      d2 = {**d, "columns": [{"field": "caller_name", "label": label + " too"}]}
      owner_client.patch(f"/api/reports/templates/{tid}", json={"version": saved["version"], "definition": d2},
                         headers=CSRF)
      owner_client.post(f"/api/reports/templates/{tid}/clone", json={"name": "Copy"}, headers=CSRF)
      owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "csv", "definition": d},
                        headers=CSRF)
      owner_client.post(f"/api/reports/templates/{tid}/export", json={"format": "csv"}, headers=CSRF)
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)  # the same download, queued for the worker
      owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "xlsx", "definition": d},
                        headers=CSRF)
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action.like("reports.%"))).all()
      with_definition = {"reports.template_saved", "reports.template_changed", "reports.template_cloned",
                         "reports.exported", "reports.export_requested"}
      assert {e.action for e in lines} >= with_definition
      assert all(label not in json.dumps(e.details) for e in lines)
      for e in lines:
          if e.action in with_definition:
              assert e.details["definition"] == audit_definition(CustomDefinition.model_validate(d)), e.action

  def test_custom_download_is_named_by_key_and_time(owner_client, calls):
      r = owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "xlsx", "definition": DEF},
                            headers=CSRF)
      assert re.fullmatch(r'attachment; filename="custom-\d{8}-\d{6}\.xlsx"', r.headers["content-disposition"])

  def test_caller_grouping_before_the_backfill_says_so(owner_client, calls, monkeypatch):
      monkeypatch.setattr(caller_numbers, "ready", lambda db: False)
      body = {"filters": DAY, "definition": {**DEF, "group_by": "caller"}}
      r = run(owner_client, body)
      assert r.status_code == 200 and r.json()["preparing"] is True and r.json()["tables"] == []
      r = owner_client.post("/api/reports/custom/export", json={**body, "format": "csv"}, headers=CSRF)
      assert (r.status_code, r.json()["detail"]) == (409, PREPARING)

  def test_render_to_file_builds_a_custom_report(db, owner, tenant, calls, tmp_path, monkeypatch):
      req = ReportRequest(filters=ReportFilters(**DAY), definition=CustomDefinition.model_validate(DEF))
      spec = RenderSpec(tenant_id=tenant.id, user_id=owner.id, membership_id=owner.memberships[0].id,
                        report_key="custom", template_id=None, request_json=req.model_dump_json(), fmt="csv",
                        row_cap=100_000, epoch=tenant.report_epoch, mask_forced=False)
      outcome = render_to_file(spec, tmp_path / "out.csv")
      lines = (tmp_path / "out.csv").read_text(encoding="utf-8-sig").splitlines()
      assert outcome.rows == 2 and lines[0] == "Department,Calls"
      with_summary = {**TABLE, "columns": [{"field": "started_at"}, {"field": "ai_summary"}]}
      req = ReportRequest(filters=ReportFilters(**DAY), definition=CustomDefinition.model_validate(with_summary))
      monkeypatch.setattr(fields, "ENCRYPTED_ROW_LIMIT", 1)  # 5,000 in production; the note names whichever applies
      render_to_file(dataclasses.replace(spec, request_json=req.model_dump_json()), tmp_path / "one.csv")
      assert (tmp_path / "one.csv").read_text(encoding="utf-8-sig").splitlines()[-1] == truncated_note(1)

  def test_large_custom_export_goes_to_the_worker(owner_client, db, calls, monkeypatch):
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 2)  # counted as the 2 matching calls (count(*)), not groups
      built = []
      monkeypatch.setattr(registry, "CUSTOM", dataclasses.replace(  # report_def reads CUSTOM at call time
          registry.CUSTOM, build=lambda *a, **k: built.append(a) or pytest.fail("built inline")))
      r = owner_client.post("/api/reports/custom/export", json={"filters": DAY, "format": "csv",
                                                                "definition": {**DEF, "group_by": "outcome"}},
                            headers=CSRF)
      assert r.status_code == 202 and built == []
      assert r.json()["title"] == "Custom report"  # report_def's title, as the ready email reads it
      job = db.scalars(select(ReportExport)).one()
      assert job.report_key == "custom" and json.loads(job.request_json)["definition"]["group_by"] == "outcome"
      # The ready email's title: build it the way Project 2's own ready-email test does, and assert "Custom report".

  def test_upgrading_adds_the_definition_column(engine):
      with engine.begin() as conn:
          conn.execute(text("ALTER TABLE report_templates DROP COLUMN definition"))
      run_migrations(engine)
      with engine.connect() as conn:
          assert "definition" in {r[1] for r in conn.execute(text("PRAGMA table_info(report_templates)"))}
  ```
  Further imports: `make_tenant`, `make_member` and `authenticate` from `tests.conftest`; `MemberRole`, `AuditEvent`, `ReportExport` and `ReportTemplate` from `backend.models`; `custom`, `exports`, `fields` and `registry` from `backend.services.reports`; `audit_definition` from `backend.services.reports.audit`; `STALE_DEFINITION` from `backend.services.reports.templates`; `RenderSpec` and `render_to_file` from `backend.services.reports.render`; `truncated_note` from `backend.services.reports.exporters`; `ONE_ORGANISATION` and `PREPARING` from `backend.routers.reports`; `caller_numbers` from `backend.services`; plus `dataclasses`, `json`, `re`, `select`, `text`, `TestClient`, `run_migrations`, `CustomDefinition`, `ReportFilters` and `ReportRequest`.
  Build `RenderSpec` with the fields Project 2 defines, which the shared names list. If its membership accessor differs from `owner.memberships[0]`, use the one Project 2's own tests use.

  Add two rows to `tests/test_permission_matrix.py`, after the `{key}/export` row, so `report_def("custom")` and its 422 (no body) are exercised under every role:
  ```python
  Row("POST", "/api/reports/custom", outsider(MANAGERS, HIDDEN)),         # report_def("custom"); 422, no body
  Row("POST", "/api/reports/custom/export", outsider({**MANAGERS, "manager_no_export": DENY}, HIDDEN)),  # reports.export; 422, no body
  ```
- [ ] **Step 2: Run the tests.** Use the Docker command with `tests/test_report_builder_routes.py tests/test_permission_matrix.py`.
  Expected: FAIL. `POST /api/reports/custom` answers 404 with "Report not found".
- [ ] **Step 3: Implement.**
  - **Every lookup.** Run `grep -rn "REPORTS\[\|REPORTS.get" backend`. Replace every hit outside `registry.py` with `report_def(...)`: at least Project 1's `report_title`, Project 1's template run and export, Project 2's `render_in`, `count_rows` and ready-email title in `exports.py`, and Project 3's dispatcher if it is merged. A miss raises `KeyError` on `"custom"`. Add each file the grep finds to Step 6's commit.
  - **Router.** `_report(key)` uses `report_def(key)`, so a key it doesn't know still gives `REPORT_NOT_FOUND`. In `run_report` and `export_report`, before building:
    1. If `key == "custom"` and `body.definition is None`, answer 422 "Choose the report's columns.".
    2. If `key != "custom"` and `body.definition` is set, answer 422 "Only a custom report takes columns.".
    3. If `custom.refusal(scope, body.definition)` returns one, answer 422 with its `.detail`.
    4. Pass `definition` through into the `ReportRequest`.

    Then `registry.waits(db, report, filters, body.definition)` as in the interface. After a caller-grouped run that isn't `preparing`, audit `reports.top_callers_viewed` as in the interface. In `export_response`, add `"definition": audit_definition(report_request.definition)` when it is set. The file name stays Project 2's `render.file_name(key, utcnow(), fmt)`. The background decision is Project 2's unchanged: `count_rows` is `count(*)` of the matching calls, since `CUSTOM` registers no `count`.
  - **Model and migration.** Add the model column, then the `_ensure_column` line after the `report_templates` table exists in `run_migrations`. Create_all makes it on fresh databases, so `_ensure_column` only acts on upgrades.
  - **Templates.** Make the schema and service changes from the interface. In `report_templates.py`, the template run and export check `custom.refusal` (409), `registry.waits` gets the request's definition, a caller-grouped run is audited, and clone copies `definition` and records it. Project 1's `make_template` gains `definition: dict | None = None`.
  - **Render and exports.** As in Files: `render_in` parses with `model_validate_json` and lowers the row cap to `custom_row_cap(definition)`; `exports.py` records `definition` on `export_requested` and fails a `CustomRefused` job with its detail.
- [ ] **Step 4: Project 3, only if it is merged** (`backend/services/reports/schedules.py` exists). Otherwise skip this step, and the orchestrator hands the same three rules to Project 3's plan.
  - `prepare_run` already pauses on any `Unreadable` from the owner's `template_request` with Project 3's pause reason `unreadable`, so a `StaleDefinition` pauses with no change; only check that it does.
  - `recipient_for` returns the skip reason `no_access` when `custom.refusal(rscope, request.definition)` refuses that recipient, so it is audited as `reports.schedule_skipped` and the run goes on.
  - Tests in `tests/test_report_schedule_dispatch.py`: `test_stale_custom_template_pauses_its_schedule`, `test_custom_refusal_skips_the_recipient` (a recipient without `calls.view`, a template grouped by caller), and `test_masked_sort_template_dispatches` (a template sorted by `caller_id`, sent as an attachment with `mask_forced`: the run is `sent`, not paused, and the file is ordered newest first).
- [ ] **Step 5: Run the tests.** Use the Docker command with `tests/test_report_builder_routes.py tests/test_reports_router.py tests/test_permission_matrix.py tests/test_org_erasure.py` plus Project 1's, Project 2's and Project 4's router tests (`tests/test_report_templates*.py tests/test_report_exports*.py tests/test_report_downloads.py tests/test_report_render.py tests/test_report_callers*.py`, as they are named on the branch), and Project 3's if Step 4 ran.
  Expected: all pass, apart from the 2 known agent-office matrix cases.
- [ ] **Step 6: Commit.** Add every file Step 3's grep and Step 4 touched.
  ```bash
  git add backend/routers/reports.py backend/routers/report_templates.py backend/schemas/reports.py backend/schemas/report_templates.py backend/services/reports/audit.py backend/services/reports/templates.py backend/services/reports/render.py backend/services/reports/exports.py backend/models/report_template.py backend/database.py tests/report_helpers.py tests/test_report_builder_routes.py tests/test_permission_matrix.py
  git commit -m "feat(reports): run, save, audit and download custom reports through templates and background downloads

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: Exporters: groups, subtotals, page setup, formats and the line chart

**Files:**
- Modify: `backend/services/reports/exporters.py`. Find each function by name, since Projects 0 and 2 reshape the file:
  - `cell_text` (`:55-67`) takes `formats`;
  - add `table_lines`;
  - `to_csv` (`:71-87`), `_xlsx_cell` and `_write_sheet` (`:111-154`), `_table` (`:460-487`) and Project 2's `write_csv`/`write_xlsx` walk `table_lines`;
  - every truncation line is `truncated_note(cap)` (Project 2): the streamed writers' `row_cap`, and `result.download_limit or EXPORT_ROW_LIMIT` on the immediate path. No file says a fixed number;
  - `_pdf` (`:525-548`) takes the page size from `result.page` and draws `result.line`.
- Test: `tests/test_report_builder_exports.py` (new)

**Interfaces:**
- Consumes: `neutralise`, `pdf_text` (Project 0), `GroupBlock`, `LineChart`, `PageSetup`, `Formats` (Task 1).
- Produces:
  ```python
  DATE_FORMATS: dict[DateFormat, tuple[Callable[[date], str], str]] = {   # (python rule, Excel number_format)
      "d mmm yyyy": (lambda d: f"{d.day} {d:%b %Y}", "d mmm yyyy"),
      "dd/mm/yyyy": (lambda d: f"{d:%d/%m/%Y}", "dd/mm/yyyy"),
      "yyyy-mm-dd": (lambda d: f"{d:%Y-%m-%d}", "yyyy-mm-dd"),
  }  # a datetime adds " HH:MM" and " hh:mm"
  DURATION_FORMATS: dict[DurationFormat, tuple[Callable[[int], str], Callable[[int], str]]]  # (text rule, Excel format by value)
  #   "m:ss": (duration_text, "m:ss" under an hour else "[h]:mm:ss")  — today's behaviour
  #   "h:mm:ss": (always h:mm:ss, "[h]:mm:ss"); "seconds": (str(int), "0", and the value stays whole seconds)
  PAPER = {"a4": A4, "letter": LETTER}
  Line = tuple[Literal["heading", "row", "subtotal", "total"], dict | str]
  def cell_text(column: Column, value, zone: ZoneInfo, formats: Formats | None = None) -> str
  def table_lines(table: ReportTable, chunks: Iterable[list[dict | Line]] | None = None) -> Iterator[Line]
  #   Without chunks, from the table itself. No groups: ("row", r)… then ("total", t). With groups: per block
  #   ("heading", label), its rows, ("subtotal", s) when set; rows outside any block (none in practice) as rows;
  #   then the total.
  #   With chunks (a streamed file, where table.rows is []): each item as it comes, a plain dict being ("row", item),
  #   so Project 2's Call detail and Messages streams pass through unchanged; then the total.
  ```
  `write_csv` and `write_xlsx` call `table_lines(result.tables[0], chunks)`, so a streamed custom table keeps its headings and subtotals.
  The renderers:
  - **CSV:** a heading is one cell, `neutralise(label)`. Subtotal and total rows use `cell_text`, and their text cells go through `neutralise`.
  - **Excel:** a heading is one bold text cell (`data_type="s"`). Subtotal and total rows are bold. Sheet titles stay the fixed `table.title` ("Calls", "Summary").
  - **PDF:** a heading row is `("SPAN", (0, r), (-1, r))`, bold, through `_para`/`pdf_text`. A subtotal row is bold with `LINEABOVE` 0.5. `pagesize = PAPER[paper]`, wrapped in `landscape(...)` when landscape. `result.line` is drawn as a reportlab `Drawing` with a `PolyLine` in `SERIES[0]`: axis ticks on a 1-2-5 step, as `chartScale`, and at most 12 x labels, evenly picked.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_builder_exports.py`. Helpers: `csv_rows` and `pdf_text` from `tests/test_report_exporters.py:72-77` (import them), and `load_workbook`. `write_csv` and `truncated_note` come from `exporters` (Project 2).
  ```python
  EVIL = ['=1+1', '+cmd', '@SUM(A1)', '-2+3', '\x01x']
  COLS = [Column(key="caller_name", label="=HYPERLINK(\"http://x\")", kind="text"),
          Column(key="duration_seconds", label="+Length", kind="duration"),
          Column(key="flagged", label="@Flags", kind="int")]

  def grouped(label='=WEBSERVICE("https://x/?"&C2)', page=PageSetup(), formats=None) -> ReportResult:
      t = Table(key="calls", title="Calls", columns=COLS, total_rows=2, page=1, page_size=2,
                rows=[{"caller_name": e, "duration_seconds": 61, "flagged": 1} for e in EVIL[:2]],
                groups=[GroupBlock(label=label, start=0, count=2, subtotal={
                    "caller_name": "Subtotal: 2 calls", "duration_seconds": 122, "flagged": 2})],
                total={"caller_name": "Total: 2 calls", "duration_seconds": 122, "flagged": 2})
      return sample(tables=[t]).model_copy(update={"key": "custom", "cards": [], "bars": None, "heatmap": None,
                                                    "page": page, "formats": formats})

  def test_builder_label_formula_escaped():
      rows = csv_rows(grouped())
      assert rows[0] == ["'=HYPERLINK(\"http://x\")", "'+Length", "'@Flags"]
      assert rows[1] == ['\'=WEBSERVICE("https://x/?"&C2)'] and rows[2][0] == "'=1+1"
      assert rows[4] == ["Subtotal: 2 calls", "2:02", "2"]  # numbers are not prefixed
      ws = load_workbook(io.BytesIO(to_xlsx(grouped()))).worksheets[0]
      cells = [c for row in ws.iter_rows() for c in row if c.value is not None]
      assert all(c.data_type != "f" for c in cells)
      assert ws["A2"].value == '=WEBSERVICE("https://x/?"&C2)' and ws["A2"].data_type == "s"
      assert isinstance(ws["C5"].value, int)  # the subtotal count stays a number

  def test_group_heading_markup_is_escaped_in_the_pdf():
      text = pdf_text(to_pdf(grouped(label='<a href="//evil">x</a><font size=40>')))
      assert '<a href="//evil">x</a><font size=40>' in text

  def test_pdf_prints_long_arabic_and_emoji_labels():
      label = "مكالمات العملاء الجدد " * 2 + "📞"
      to_pdf(grouped(label=label[:60]))  # draws without raising

  def test_pdf_page_size_and_orientation():
      for page, size in ((PageSetup(), landscape(A4)), (PageSetup(orientation="portrait", paper="letter"), LETTER)):
          box = PdfReader(io.BytesIO(to_pdf(grouped(page=page)))).pages[0].mediabox
          assert (round(float(box.width)), round(float(box.height))) == tuple(round(x) for x in size)

  def test_formats_map_to_fixed_pairs():
      zone = ZoneInfo("UTC")
      at = datetime(2026, 11, 24, 9, 5)
      col = Column(key="t", label="T", kind="datetime")
      dur = Column(key="d", label="D", kind="duration")
      assert [cell_text(col, at, zone, Formats(date=f, duration="m:ss")) for f in DATE_FORMATS] == [
          "24 Nov 2026 09:05", "24/11/2026 09:05", "2026-11-24 09:05"]
      assert [cell_text(dur, 222, zone, Formats(date="yyyy-mm-dd", duration=f)) for f in DURATION_FORMATS] == [
          "3:42", "0:03:42", "222"]
      assert cell_text(col, at, zone) == "2026-11-24 09:05"  # a ready-made report's downloads are unchanged
      wb = load_workbook(io.BytesIO(to_xlsx(grouped(formats=Formats(date="dd/mm/yyyy", duration="seconds")))))
      assert wb.worksheets[0]["B3"].value == 61 and wb.worksheets[0]["B3"].number_format == "0"
      allowed = {fmt for _, fmt in DATE_FORMATS.values()} | {"m:ss", "[h]:mm:ss", "0", "General"}
      assert {c.number_format for row in wb.worksheets[0].iter_rows() for c in row} <= \
          allowed | {f"{fmt} hh:mm" for _, fmt in DATE_FORMATS.values()}

  def test_a_streamed_grouped_table_keeps_headings_and_subtotals():
      result = grouped()
      head = result.model_copy(update={"tables": [result.tables[0].model_copy(update={"rows": [], "groups": []})]})
      t = result.tables[0]
      chunks = [[("heading", t.groups[0].label), t.rows[0]], [t.rows[1], ("subtotal", t.groups[0].subtotal)]]
      out = io.StringIO()
      write_csv(head, out, chunks, row_cap=5_000)
      assert [r[0] for r in csv.reader(io.StringIO(out.getvalue()))][1:] == [
          '\'=WEBSERVICE("https://x/?"&C2)', "'=1+1", "'+cmd", "Subtotal: 2 calls", "Total: 2 calls"]
      truncated = head.model_copy(update={"truncated": True})
      out = io.StringIO()
      write_csv(truncated, out, chunks, row_cap=5_000)
      assert out.getvalue().splitlines()[-1] == truncated_note(5_000) and "5,000" in truncated_note(5_000)

  def test_sheet_names_never_come_from_labels():
      assert load_workbook(io.BytesIO(to_xlsx(grouped()))).sheetnames == ["Calls"]

  def test_masked_output_has_no_full_number_anywhere(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(caller_numbers, "ready", lambda db: True)
      report_call(db, tenant, caller_id="+971505550101", callback_number="+971505550222", caller_e164="+971505550101")
      for layout in ("table", "chart_and_table"):
          d = CustomDefinition(columns=[{"field": "caller_id"}, {"field": "callback_number"}, {"field": "started_at"}],
                               group_by="caller", layout=layout)
          r = build_custom(db, scope_for(db, owner, tenant), ReportRequest(
              filters=ReportFilters(mask_numbers=True), definition=d), context(for_export=True))
          xlsx = to_xlsx(r)
          with zipfile.ZipFile(io.BytesIO(xlsx)) as z:
              xml = "".join(z.read(n).decode("utf-8", "replace") for n in z.namelist())
          for out in ("".join(to_csv(r)), xml, pdf_text(to_pdf(r)), r.model_dump_json()):
              assert "5550101" not in out and "5550222" not in out, layout
  ```
- [ ] **Step 2: Run the tests.** Use the Docker command with `tests/test_report_builder_exports.py`.
  Expected: FAIL with `ImportError` on `DATE_FORMATS`, or on a missing `formats` argument.
- [ ] **Step 3: Implement** as in the interface. `_layout` (`:417-457`) measures heading and subtotal texts like any other cell. A heading spans the row, so it is left out of the column widths.
- [ ] **Step 4: Run the tests.** Use the Docker command with `tests/test_report_builder_exports.py tests/test_report_exporters.py`.
  Expected: all pass. Phase 1's exporter tests show that ready-made reports didn't change.
- [ ] **Step 5: Commit.**
  ```bash
  git add backend/services/reports/exporters.py tests/test_report_builder_exports.py
  git commit -m "feat(reports): grouped tables, page setup, formats and line chart in PDF, Excel and CSV

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Screen: types, formats, grouped tables, the line chart and print page

**Files:**
- Modify: `frontend/src/features/reports/types.ts`:
  - `Table` (`:112-121`), `ReportResult` (`:123-139`), `ReportRequest` (`:141-147`), `ExportRequest` (`:151-157`) and `ReportCatalog` (`:170-175`);
  - add the builder types and `CUSTOM_TITLE = "Custom report"`.
- Modify: `frontend/src/features/reports/cells.ts:24-42`: `formatCell(column, value, zone, formats?)`
- Modify: `frontend/src/features/reports/print.ts:5`: `printPage(page?)`; keep `PRINT_PAGE = printPage()`
- Modify: `frontend/src/features/reports/ReportTable.tsx:78-85`: group blocks
- Create: `frontend/src/features/reports/LineChart.tsx`
- Modify: `frontend/src/features/reports/ReportBody.tsx` (Project 1's extraction of `ReportPage.tsx:63-118`; keep its props `{ reportKey, query, view, onSort, onPageChange, onClear, canDownload }`, with `reportKey: ReportKey | "custom"`). It draws `result.line` beside or in place of the bars, the download note, and `<style>{printPage(result.page)}</style>`. The `PRINT_PAGE` style tags in `ReportPage.tsx:123` and Project 1's `TemplatePage.tsx` move into it.
- Modify: `frontend/src/features/reports/api.ts:11-42`: `runReport` and `reportKeys.run` take `ReportKey | "custom"`
- Modify: `frontend/src/features/audit/describe.ts:272-277`: `d.report === "custom"` reads `CUSTOM_TITLE`
- Modify: `frontend/src/features/reports/test-utils.ts`. `ReportCatalog.fields` and the new `ReportResult` fields are required, so `makeCatalog` gets `fields: makeFields()` and `makeReportResult` gets `page: { orientation: "landscape", paper: "a4" }`, `line: null`, `formats: null` and `download_limit: null` (and `makeTable`, if present, `groups: []`). Add `makeFields(): FieldInfo[]` (the 22 catalogue fields, as `FIELDS` lists them) and `FIELDS_WITHOUT_SUMMARIES` (the same minus `ai_summary` and `action_items`, 20).
- Test: `cells.test.ts`, `print.test.ts`, `ReportTable.test.tsx` (new), `LineChart.test.tsx` (new), `features/audit/describe.test.ts` (add one case)

**Interfaces:**
- Consumes: the Task 1 schema shapes; `chartScale(max)` (`features/dashboard/scale.ts:10`); `seriesColor` (`format.ts:15`); `SectionHead`.
- Produces (`types.ts`):
  ```ts
  export type GroupBy = "none" | "hour" | "day" | "week" | "month" | "department" | "person" | "caller" | "outcome";
  export type Layout = "table" | "summary" | "chart_and_table";
  export type DateFormat = "d mmm yyyy" | "dd/mm/yyyy" | "yyyy-mm-dd";
  export type DurationFormat = "m:ss" | "h:mm:ss" | "seconds";
  export interface ColumnChoice { field: string; label: string | null }
  export interface CustomDefinition { version: 1; columns: ColumnChoice[]; group_by: GroupBy; sort: string | null; desc: boolean;
    layout: Layout; chart: "bars" | "line"; orientation: "portrait" | "landscape"; paper: "a4" | "letter";
    date_format: DateFormat; duration_format: DurationFormat }
  export interface FieldInfo { key: string; label: string; kind: ColumnKind; sortable: boolean; aggregate: "sum" | "count_true" | null; encrypted: boolean }
  export interface GroupBlock { label: string; start: number; count: number; continued: boolean; subtotal: Record<string, unknown> | null }
  export interface LineChart { title: string; points: { label: string; value: number }[] }
  export interface PageSetup { orientation: "portrait" | "landscape"; paper: "a4" | "letter" }
  export interface Formats { date: DateFormat; duration: DurationFormat }
  // Table.groups: GroupBlock[]; ReportResult.line: LineChart | null; .page: PageSetup; .formats: Formats | null;
  // .download_limit: number | null; ReportRequest.definition?: CustomDefinition; ExportRequest.definition?: …;
  // ReportCatalog.fields: FieldInfo[]
  export const MAX_COLUMNS = 30; export const MAX_LABEL = 60;
  export const DEFAULT_DEFINITION: CustomDefinition  // columns: Date and time, Caller name, Outcome, Length; the rest the server defaults
  ```
- Produces (components):
  - `formatCell(column, value, zone, formats?: Formats | null)`. With `formats`, it follows the server's `DATE_FORMATS`/`DURATION_FORMATS` exactly. Without, it is unchanged.
  - `printPage(page?: PageSetup): string`, for example `"@media print { @page { size: Letter portrait; margin: 12mm } }"`.
  - `ReportTable` renders one `<TableBody aria-label={label}>` per block. Each block has a heading row `<th scope="rowgroup" colSpan={n}>`, reading `{label} (continued)` when continued, then the rows, then a bold subtotal row when one is set.
  - `LineChart({ chart, groupName })` is a hand-drawn SVG, `role="img"` with `aria-label={chart.title}`, ticks from `chartScale`, and the line in `seriesColor(0)`. It has "Show as a table", as `StackedBarsChart` does, and a pointer tooltip on the nearest point. The table is the keyboard route.
  - `ReportBody`: Project 1's props, unchanged, with `reportKey` widened.

- [ ] **Step 1: Write the failing tests.**
  ```ts
  // cells.test.ts
  it("follows a custom report's formats, and leaves ready-made reports alone", () => {
    const at = col("t", "T", "datetime"), d = col("d", "D", "duration");
    const f = (date: DateFormat, duration: DurationFormat) => ({ date, duration });
    expect(formatCell(at, "2026-11-24T09:05:00", "UTC", f("dd/mm/yyyy", "m:ss"))).toBe("24/11/2026 09:05");
    expect(formatCell(at, "2026-11-24T09:05:00", "UTC", f("d mmm yyyy", "m:ss"))).toBe("24 Nov 2026 09:05");
    expect(formatCell(d, 222, "UTC", f("yyyy-mm-dd", "h:mm:ss"))).toBe("0:03:42");
    expect(formatCell(d, 222, "UTC", f("yyyy-mm-dd", "seconds"))).toBe("222");
    expect(formatCell(at, "2026-11-24T09:05:00", "UTC")).toBe("24 Nov 2026, 09:05");
  });
  // print.test.ts
  it("prints on the report's paper", () => {
    expect(printPage({ orientation: "portrait", paper: "letter" })).toBe("@media print { @page { size: Letter portrait; margin: 12mm } }");
    expect(PRINT_PAGE).toBe("@media print { @page { size: A4 landscape; margin: 12mm } }");
  });
  // ReportTable.test.tsx
  it("shows each group as its own row group, with its subtotal where it ends", () => {
    render(<ReportTable table={{ ...CALLS, rows: [r1, r2, r3], total_rows: 5, groups: [
      { label: "Billing", start: 0, count: 1, continued: true, subtotal: { started_at: "Subtotal: 3 calls", duration_seconds: 30 } },
      { label: "Support", start: 1, count: 2, continued: false, subtotal: null }] }} zone="UTC" />);
    const groups = screen.getAllByRole("rowgroup").slice(1); // after the head
    expect(within(groups[0]!).getByRole("rowheader", { name: "Billing (continued)" })).toHaveAttribute("scope", "rowgroup");
    expect(within(groups[0]!).getAllByRole("row").at(-1)).toHaveTextContent("Subtotal: 3 calls0:30");
    expect(within(groups[1]!).queryByText(/Subtotal/)).toBeNull();
  });
  // LineChart.test.tsx
  it("draws a picture with a name, and gives the numbers as a table", async () => {
    render(<LineChart groupName="Day" chart={{ title: "Calls by day", points: [{ label: "18 Nov 2026", value: 3 }, { label: "19 Nov 2026", value: 0 }] }} />);
    expect(screen.getByRole("img", { name: "Calls by day" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show as a table" }));
    expect(screen.getAllByRole("row").map((r) => r.textContent)).toEqual(["DayCalls", "18 Nov 20263", "19 Nov 20260"]);
  });
  // describe.test.ts
  it("names a custom report's download", () => {
    expect(eventSummary(event("reports.exported", { report: "custom", format: "pdf", rows: 12 }))).toBe("Custom report as PDF, 12 rows");
  });
  ```
  In the LineChart table, the first head is the `groupName` prop ("Day" for a day chart). `ReportBody` passes it from the summary table's first column label.
- [ ] **Step 2: Run the tests.** `export PATH=/c/Users/nrivera/tools/node:$PATH && cd frontend && npx vitest run src/features/reports src/features/audit`
  Expected: FAIL. `printPage`, `LineChart` and the `formats` argument are missing.
- [ ] **Step 3: Implement** as in the interface. When `result.download_limit` is set and a table has more rows than it, `ReportBody` shows the copy table's download note in place of the general download-limit alert.
- [ ] **Step 4: Run the checks.** `npx vitest run src/features/reports src/features/audit && npx tsc -b --noEmit && npm run lint`
  Expected: all pass. Phase 1's `ReportPage.test.tsx` still passes, because the body extraction changed no output.
- [ ] **Step 5: Commit.**
  ```bash
  git add frontend/src/features/reports/types.ts frontend/src/features/reports/cells.ts frontend/src/features/reports/cells.test.ts frontend/src/features/reports/print.ts frontend/src/features/reports/print.test.ts frontend/src/features/reports/ReportTable.tsx frontend/src/features/reports/ReportTable.test.tsx frontend/src/features/reports/LineChart.tsx frontend/src/features/reports/LineChart.test.tsx frontend/src/features/reports/ReportBody.tsx frontend/src/features/reports/ReportPage.tsx frontend/src/features/reports/TemplatePage.tsx frontend/src/features/reports/api.ts frontend/src/features/reports/test-utils.ts frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts
  git commit -m "feat(reports): grouped tables, line chart, page setup and formats on screen and in print

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: The builder form: column picker, grouping, layout, page and formats

**Files:**
- `frontend/src/components/common/Segmented.tsx`. If Project 3 merged first, import it from there. Otherwise create it exactly as Project 3's plan specifies, so the two branches agree: move it from `features/platform/BackupsPage.tsx:833-882` unchanged, add an optional `disabled?: boolean` per choice (50% opacity, `aria-disabled`, not selectable), and have BackupsPage import it. Add `Segmented.test.tsx` with Project 3's cases. Leave `DepartmentsSection.tsx:464`'s own copy alone.
- Create: `frontend/src/features/reports/builder/ColumnPicker.tsx`, `BuilderForm.tsx`, `definition.ts`
- Test: `frontend/src/features/reports/builder/ColumnPicker.test.tsx`, `BuilderForm.test.tsx`, `definition.test.ts`

**Interfaces:**
- Consumes: Task 6's types, `FieldInfo[]` from the catalogue, `NativeSelect`, `Input`, `Button`, `Field` (`components/ui`).
- Produces:
  - `definition.ts`. Pure functions, mirroring the server's validators so the form never sends what the server refuses:
    - `moveColumn(d, index, by: -1 | 1)`, `removeColumn(d, index)`, `addColumn(d, field)` and `setLabel(d, index, label)`;
    - `setGroupBy(d, g)`: choosing "none" moves `summary`/`chart_and_table` back to `table`, and a non-date group moves `line` to `bars`;
    - `definitionProblems(d): string[]`, using the server's messages.
  - `ColumnPicker({ fields, value, onChange })`:
    - An ordered list (`<ol aria-label="Columns">`). Each row has the field's name, a label `Input` (`maxLength={60}`, accessible name `Name for {field}`, placeholder the field's label), and three buttons: `Move {name} up`, `Move {name} down` and `Remove {name}`. Up is disabled on the first row, down on the last, and remove on the only row.
    - An "Add a column" `NativeSelect` offers fields not yet chosen. It is disabled at 30 columns, with "You've chosen 30 columns, the most a report can have." beneath.
    - A polite live region announces "Caller name moved to 3 of 8".
    - After a move, focus stays on the button that was pressed, now in its new row. After a remove, focus goes to the next row's Remove, or to the previous row's when there is no next one.
    - A label longer than 60 can't be typed. A label holding a control character shows "A column name can't hold line breaks or control characters." inline (`aria-invalid`, `aria-describedby`).
  - `BuilderForm({ fields, value, onChange })`. Plain hairline sections, each with a `SectionHead`:
    - **Columns**: `ColumnPicker`.
    - **Group and sort**:
      - "Group by" `NativeSelect`: No grouping · Date: by hour · Date: by day · Date: by week · Date: by month · Department · Person · Caller number · Outcome. Caller number is offered only with `useCan("calls.view")`; the server refuses it otherwise (`CallerGroupRefused`), and an all-organisations operator gets Project 4's message in the preview.
      - "Sort by" `NativeSelect`: the chosen sortable columns, by their names.
      - Segmented "Order": Largest or latest first · Smallest or earliest first.
    - **Layout**:
      - Segmented "Layout": Table · Grouped summary · Chart and table. The last two are disabled with "Choose what to group by first." while group-by is none.
      - Segmented "Chart", only for chart and table: Bars · Line. Line is disabled with "A line chart needs grouping by date." unless the group is a date.
    - **Page**: Segmented "Orientation" (Portrait · Landscape) and Segmented "Paper" (A4 · Letter).
    - **Formats**: Segmented "Dates" (24 Nov 2026 · 24/11/2026 · 2026-11-24) and Segmented "Lengths" (m:ss · h:mm:ss · Seconds).

    Every choice is a native radio or select with a visible label or legend. There are no toasts.

- [ ] **Step 1: Write the failing tests.**
  ```ts
  // definition.test.ts
  it("keeps a definition the server would accept", () => {
    const d = { ...DEFAULT_DEFINITION, group_by: "day" as const, layout: "chart_and_table" as const, chart: "line" as const };
    expect(setGroupBy(d, "department")).toMatchObject({ layout: "chart_and_table", chart: "bars" });
    expect(setGroupBy(d, "none")).toMatchObject({ layout: "table" });
    expect(moveColumn(DEFAULT_DEFINITION, 0, -1)).toBe(DEFAULT_DEFINITION); // nothing above the first
    expect(removeColumn({ ...DEFAULT_DEFINITION, columns: [{ field: "started_at", label: null }] }, 0).columns).toHaveLength(1);
    expect(definitionProblems({ ...DEFAULT_DEFINITION, columns: [{ field: "caller_name", label: "a\nb" }] }))
      .toEqual(["A column name can't hold line breaks or control characters."]);
  });
  // ColumnPicker.test.tsx
  it("moves a column by keyboard, keeps focus on the button and says where it went", async () => {
    const user = userEvent.setup();
    const { onChange, rerender } = renderPicker(DEFAULT_DEFINITION); // Date and time, Caller name, Outcome, Length
    await user.tab(); // …to "Move Caller name down"
    screen.getByRole("button", { name: "Move Caller name down" }).focus();
    await user.keyboard("{Enter}");
    rerender(onChange.mock.lastCall![0]);
    expect(within(screen.getByRole("list", { name: "Columns" })).getAllByRole("listitem")[2]).toHaveTextContent("Caller name");
    expect(screen.getByRole("button", { name: "Move Caller name down" })).toHaveFocus();
    expect(screen.getByRole("status")).toHaveTextContent("Caller name moved to 3 of 4");
    expect(screen.getByRole("button", { name: "Move Date and time up" })).toBeDisabled();
  });
  it("names each column's label field and caps it at 60 characters", async () => {
    renderPicker(DEFAULT_DEFINITION);
    const input = screen.getByRole("textbox", { name: "Name for Caller name" });
    await userEvent.type(input, "x".repeat(70));
    expect((input as HTMLInputElement).value).toHaveLength(60);
  });
  it("offers only fields not yet chosen, and stops at 30", () => {
    renderPicker({ ...DEFAULT_DEFINITION, columns: Array.from({ length: 30 }, (_, i) => ({ field: `f${i}`, label: null })) });
    expect(screen.getByRole("combobox", { name: "Add a column" })).toBeDisabled();
    expect(screen.getByText("You've chosen 30 columns, the most a report can have.")).toBeInTheDocument();
  });
  it("won't remove the last column", () => {
    renderPicker({ ...DEFAULT_DEFINITION, columns: [{ field: "started_at", label: null }] });
    expect(screen.getByRole("button", { name: "Remove Date and time" })).toBeDisabled();
  });
  // BuilderForm.test.tsx
  it("gives every choice a name and turns off what needs a group", () => {
    renderForm(DEFAULT_DEFINITION);
    for (const name of ["Layout", "Orientation", "Paper", "Dates", "Lengths", "Order"]) {
      expect(screen.getByRole("radiogroup", { name })).toBeInTheDocument();
    }
    expect(screen.getByRole("radio", { name: "Grouped summary" })).toBeDisabled();
    expect(screen.getByText("Choose what to group by first.")).toBeInTheDocument();
    expect(screen.getByRole("combobox", { name: "Group by" })).toHaveValue("none");
  });
  it("offers only the columns the viewer may use", () => {
    renderForm(DEFAULT_DEFINITION, { fields: FIELDS_WITHOUT_SUMMARIES });
    expect(screen.queryByRole("option", { name: "Summary" })).toBeNull();
  });
  ```
  `renderPicker` and `renderForm` live in the test files. They render with a `vi.fn()` `onChange` and `makeFields()` from `test-utils.ts` (Task 6: the 22 catalogue fields; `FIELDS_WITHOUT_SUMMARIES` has 20).
- [ ] **Step 2: Run the tests.** `npx vitest run src/features/reports/builder`
  Expected: FAIL, because the modules don't exist.
- [ ] **Step 3: Implement** as in the interface. Below 640px each column row wraps: name and label on one line, the three buttons on the next, using `flex-wrap`, with no fixed widths. Segmented's 44px phone targets come with the shared component.
- [ ] **Step 4: Run the checks.** `npx vitest run src/features/reports/builder src/components/common src/features/platform && npx tsc -b --noEmit && npm run lint`
  Expected: all pass. The Backups tests show the moved `Segmented` behaves the same.
- [ ] **Step 5: Commit.** If Project 3 had already created `Segmented`, drop the Segmented and BackupsPage paths from the first line.
  ```bash
  git add frontend/src/components/common/Segmented.tsx frontend/src/components/common/Segmented.test.tsx frontend/src/features/platform/BackupsPage.tsx
  git add frontend/src/features/reports/builder/ColumnPicker.tsx frontend/src/features/reports/builder/ColumnPicker.test.tsx frontend/src/features/reports/builder/BuilderForm.tsx frontend/src/features/reports/builder/BuilderForm.test.tsx frontend/src/features/reports/builder/definition.ts frontend/src/features/reports/builder/definition.test.ts frontend/src/features/reports/test-utils.ts
  git commit -m "feat(reports): the report builder's form: columns, grouping, layout, page and formats

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 8: The builder page: preview, save, edit, and where it opens

**Files:**
- Create: `frontend/src/features/reports/builder/BuilderPage.tsx`, with its test `BuilderPage.test.tsx`
- Modify: `frontend/src/router.tsx:92-96`: inside the `reports.view` guard, add a nested `<RequireCap cap="reports.build" />` with `reports/new` and `reports/t/:id/edit`, both lazy `BuilderPage`
- Modify: `frontend/src/features/reports/ReportsPage.tsx`: a "New report" outline button in `PageHeader` actions, shown with `useCan("reports.build")`, linking to `/reports/new`
- Modify: `frontend/src/features/reports/TemplatePage.tsx` (Project 1). For a custom template whose `TemplateOut.can_manage` is true, add an "Edit" outline button linking to `/reports/t/{id}/edit`. When `problem` is `STALE_DEFINITION`, the button stays and the problem line is shown, so the owner can fix it.
- Test: `ReportsPage.test.tsx` (add a case), and `TemplatePage.test.tsx` (add a case)

**Interfaces:**
- Consumes:
  - Tasks 6–7;
  - `catalogQuery` (`api.ts`) for `fields`;
  - `runReport("custom", …)`;
  - `useReportFilters` (`useReportFilters.ts`) and `FilterChips`;
  - Project 1's frontend template API (its Task 7): create (`POST /api/reports/templates`), change (`PATCH /api/reports/templates/{id}` with `version`), get, and its query keys. Add `definition` to their body types.
- Produces: `BuilderPage()`.
  - The header is `PageHeader`: title "New report", or the template's name when editing, with back to Reports.
  - Under the header sit the filter chips (the same `FilterChips`, the filters in the URL as on any report).
  - Below that, a two-column grid from 1024px (`lg:grid-cols-[minmax(0,24rem)_minmax(0,1fr)]`): `BuilderForm` on the left, the preview on the right. Below 1024px they stack, form first.
  - The preview runs `runReport("custom", { filters, definition, page, page_size: 50, sort: null, desc })` through TanStack Query. It waits 400 ms after the last change, keeps previous data and shows `aria-busy`. It renders through `ReportBody`, under a `SectionHead` "Preview". It doesn't run while `definitionProblems` is non-empty, and lists the problems instead. A result with `preparing: true` (Project 4) shows "Preparing caller numbers…" in the preview, as Project 4's report page does. Errors use `ErrorState`.
  - Save, as a primary button in the header actions:
    - **New:** a dialog with Name (1–80 characters, the Project 1 rule), then Project 1's create with `report_key: "custom"`, `filters` and `definition`, then navigate to `/reports/t/{id}`.
    - **Edit:** Project 1's update with `definition` and `filters`, then navigate back.

    Server 422s show inline above the Save button with `role="alert"`, and there are no toasts for errors. While saving, the button is disabled and shows a spinner.
  - Cancel is a ghost button back to where the person came from.

- [ ] **Step 1: Add the test helpers** to `frontend/src/features/reports/test-utils.ts`, beside `mockReport`, each an msw `server.use` handler in the same style:
  - `mockCustomRun(result = makeReportResult({ key: "custom" })): ReportRequest[]`: handles `POST /api/reports/custom`, pushes each parsed body onto the returned array, answers `result`.
  - `mockCreateTemplate(idOrStatus: number, detail?: string): Record<string, unknown>[]`: handles `POST /api/reports/templates`, records each body; a status of 400 or more answers `{ detail }` with it, else 201 with a `TemplateOut` of that id.
  - `mockTemplate(overrides: Partial<TemplateOut>)`: handles `GET /api/reports/templates/{overrides.id}`, answering a `TemplateOut` with `can_manage: true`, `version: 1` and the overrides.
  - `mockUpdateTemplate(id: number): Record<string, unknown>[]`: handles `PATCH /api/reports/templates/{id}`, records each body, answers the template with `version + 1`.
  - `open(path: string)`: `renderRoutes` at `path` as a manager with `reports.build`, with `mockCatalog()` and the app's report routes, plus a stub route `/reports/t/:id` rendering `<p>Template {id}</p>`, so a navigation there is visible.
- [ ] **Step 2: Write the failing tests** in `BuilderPage.test.tsx`, using those helpers, `makeMe`, `withCaps` and `DEFAULT_FILTERS` as `ReportPage.test.tsx:1-20` does:
  ```ts
  it("previews the definition as it changes, waiting for a pause", async () => {
    const runs = mockCustomRun(); // records request bodies, answers makeReportResult({ key: "custom", ... })
    open("/reports/new");
    expect(await screen.findByRole("heading", { level: 1, name: "New report" })).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Group by" }), "department");
    await waitFor(() => expect(runs.at(-1)!.definition.group_by).toBe("department"));
    expect(runs.at(-1)!.filters).toEqual(DEFAULT_FILTERS);
    expect(screen.getByRole("heading", { name: "Preview" })).toBeInTheDocument();
  });
  it("saves a new report as a custom template and opens it", async () => {
    const created = mockCreateTemplate(41);
    open("/reports/new");
    await userEvent.click(await screen.findByRole("button", { name: "Save report" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "Weekly by department");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(created.at(-1)).toMatchObject({ name: "Weekly by department", report_key: "custom" }));
    expect(await screen.findByText("Template 41")).toBeInTheDocument(); // the /reports/t/:id stub route
  });
  it("edits a saved custom report and keeps its definition", async () => {
    mockTemplate({ id: 7, report_key: "custom", definition: { ...DEFAULT_DEFINITION, layout: "table", group_by: "day" } });
    const updated = mockUpdateTemplate(7);
    open("/reports/t/7/edit");
    expect(await screen.findByRole("combobox", { name: "Group by" })).toHaveValue("day");
    await userEvent.click(screen.getByRole("radio", { name: "Portrait" }));
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(updated.at(-1)!.definition).toMatchObject({ orientation: "portrait", group_by: "day" }));
  });
  it("shows the server's refusal inline, never as a toast", async () => {
    mockCreateTemplate(422, "This report is too large to save.");
    open("/reports/new");
    await userEvent.click(await screen.findByRole("button", { name: "Save report" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Name" }), "x");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("This report is too large to save.");
  });
  ```
  `ReportsPage.test.tsx`: "New report" shows for a manager (`makeMe("manager")` with `reports.build`), and is absent for `withCaps(makeMe("manager"), { remove: ["reports.build"] })`. `TemplatePage.test.tsx`: "Edit" appears for a custom template with `can_manage: true`, and not for a ready-made template or with `can_manage: false`.
- [ ] **Step 3: Run the tests.** `npx vitest run src/features/reports`
  Expected: FAIL. `BuilderPage` and the routes are missing.
- [ ] **Step 4: Implement** as in the interface. The `RequireCap cap="reports.build"` guard sits inside the existing `reports.view` element, so anyone without either capability is turned away by the same guard as today.
- [ ] **Step 5: Run the checks.** `npx vitest run src/features/reports && npx tsc -b --noEmit && npm run lint`
  Expected: all pass.
- [ ] **Step 6: Check it in a browser at 390px.**
  1. Run the app (the `run` skill, or `npm run dev` with the backend container up).
  2. Sign in as a manager and open `/reports/new`.
  3. In devtools set the viewport to 390×844.
  4. In the console, `document.documentElement.scrollWidth` must equal `innerWidth`.
  5. Tab through the page. Each control is reached once, in reading order, and the focus ring is visible. The Segmented choices are one tab stop each and move with the arrow keys.
  6. Group by caller with "Mask caller numbers" on: the preview shows `•••` numbers only.
  7. Print the preview: it prints on the chosen paper and orientation.
- [ ] **Step 7: Commit.**
  ```bash
  git add frontend/src/features/reports/builder/BuilderPage.tsx frontend/src/features/reports/builder/BuilderPage.test.tsx frontend/src/router.tsx frontend/src/features/reports/ReportsPage.tsx frontend/src/features/reports/ReportsPage.test.tsx
  git add frontend/src/features/reports/TemplatePage.tsx frontend/src/features/reports/TemplatePage.test.tsx frontend/src/features/reports/api.ts frontend/src/features/reports/test-utils.ts
  git commit -m "feat(reports): build your own report: live preview, save as a template, edit

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: Docs and changelog

**Files:**
- Modify: `README.md`: the `### Reports` section, to add building your own report
- Modify: `docs/admin-and-settings.md`: the Reports inventory row, and the `reports.build` row of the permission matrix (who can use the builder)
- Modify: `CHANGELOG.md`: `## [Unreleased]` → `### Added`
- Modify: `DESIGN.md`: one line under Dashboard → Charts. Report line charts use the same axis rule and "Show as a table"; grouped tables use one row group per group, with a subtotal row.

**Interfaces:** It consumes only the names from Tasks 1–8, and produces no code.

- [ ] **Step 1: README.** Under `### Reports`, write a "Build your own report" paragraph in plain words covering:
  - **New report**, and Edit on your own custom reports;
  - up to 30 columns, in any order and with your own names;
  - grouping by date (hour, day, week, month), department, person, caller number or outcome, with subtotals and a total that match the call log;
  - the three layouts, bars or a line, portrait or landscape, A4 or Letter, and the date and length formats;
  - summaries and action items only for people who can read call logs, and downloads stopping at 5,000 rows with them;
  - department-limited people seeing Other departments;
  - masked numbers staying masked in every group, chart and download;
  - grouping by caller needing the caller numbers to be prepared;
  - hour grouping working for up to 31 days.
- [ ] **Step 2: admin docs.** Inventory row: `| Reports | … plus build your own report (columns, grouping, layout, page, formats), saved as templates | … |`. In the permission matrix, the `reports.build` row explanation becomes: "Build and save reports: the report builder and saving templates. Running a shared custom report needs only View reports."
- [ ] **Step 3: CHANGELOG** under `## [Unreleased]` → `### Added`:
  ```markdown
  - **Build your own report.** Choose up to 30 columns, put them in order and name them; group by date, department, person, caller number or outcome with subtotals and a total; show a table, a grouped summary, or a chart (bars or a line) with its table; and pick portrait or landscape, A4 or Letter, and how dates and lengths are written. Custom reports save as templates, print, and download as PDF, Excel or CSV. Everyone sees only the calls and columns their own access allows: summaries need access to call logs, other departments show as **Other departments**, and masked caller numbers stay masked everywhere.
  ```
- [ ] **Step 4: DESIGN.md** line as in Files.
- [ ] **Step 5: Check the diff.** Run `git diff --stat`.
  Expected: only the four files above.
- [ ] **Step 6: Commit.**
  ```bash
  git add README.md docs/admin-and-settings.md CHANGELOG.md DESIGN.md
  git commit -m "docs: build your own report

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

---

## Rulings made in this plan (check with the owner)

1. **Running or downloading a custom definition needs only `reports.view` and `reports.export`. `reports.build` gates the builder and saving.**
   - Shared custom templates must run for viewers who can't build, through the same routes.
   - The catalogue filters fields by the viewer's own capabilities, people and extensions follow Project 0's `in_view`, and grouping by caller needs what Project 4's Top and repeat callers needs (`calls.view`, one organisation, audited). So an ad-hoc definition reveals nothing a ready-made report wouldn't, and `reports.build` would add no protection to `run_report` or `export_response`.
   - This also means no new routes. The matrix gains two rows for the literal custom paths, so the 422 is exercised under every role.
2. **"Chart and table" is the chart above the grouped summary table.**
   - "Switched on or off" is the choice between that layout and the other two.
   - `chart` picks bars or a line.
   - A line needs a date group.
3. **Subtotal rows follow their group's rows.**
   - The words "Subtotal: N calls" go in the first column without an aggregate. Durations and whole numbers are summed, and yes/no columns count their Yes values.
   - There are no averages, because they wouldn't add up to the total (PDI-11).
4. **Grouping by hour is limited to 31 days.** It keeps the `CASE` small and the result readable.
5. **Groups never order by caller number.**
   - Callers order by calls, then by first call.
   - Departments and people order alphabetically, with Other last.
   - Sorting rows by department or person uses the same order, so hidden names never show by position.
6. **"Unknown" is the group for a call with no person or no caller number.** "No department" is the one for no department, as the design writes it.
7. **A custom template whose stored definition no longer validates is refused, not repaired.** It answers "This report uses a column that's no longer offered…", and its schedule pauses (S10) with Project 3's pause reason `unreadable`, which every `Unreadable` already gets (Task 4 Step 4).
8. **A refusal that depends on the viewer skips that viewer, never the schedule.** No visible columns, or a caller group without `calls.view`, is `CustomRefused`: 422 ad hoc, 409 on a template, a failed job in the worker, and a `no_access` skip for one recipient in Project 3.
9. **Whether a custom download goes to the background counts matching calls, not output rows.** `CUSTOM` registers no `count`, so Project 2's `count_rows` is `count(*)` over `report_query`. A grouped summary over many calls is built in the worker too, even though its file is small (AV-1).
10. **A masked sort is not a 422** (Project 0's ruling). It falls back to newest first in `build_custom`, so forced masking (Projects 1 and 3) can't turn a saved sort into an error.
