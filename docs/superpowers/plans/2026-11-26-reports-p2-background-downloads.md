# Reports, project 2: background downloads — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A download of 5,000 rows or more becomes a background job that is built in a separate process, kept for 24 hours, listed under **Downloads** on the Reports page and mailed as a sign-in link. Only the person who asked can download it, and only while their access still matches.

**Architecture:** The router's helpers move to `backend/services/reports/render.py`, which can build a report with no request: it rebuilds the requester's scope from ids (S2), reads the long table 1,000 rows at a time, and writes a `.part` file that it then renames. A `ReportExport` row is the job, the access fingerprint and the file's record. An async worker loop runs only in the process that holds the scheduler lock. It claims one job at a time, hands it to a spawn-context `RenderPool` (one child process), compares the organisation's `report_epoch` before marking the job ready, and sends the ready email. Erasure, retention, a caller erase and removing a member each delete or expire the rows and unlink the files after the commit. An hourly sweep removes what is left.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic, `concurrent.futures.ProcessPoolExecutor` with `multiprocessing.get_context("spawn")`, openpyxl write-only, reportlab, slowapi; React 19, TanStack Query, Tailwind 4, msw/vitest.

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md) (section "Project 2", Security model S1–S10, "Shared names across the plans"). Phase 1 is [2026-11-24-reports-design.md](../specs/2026-11-24-reports-design.md).

## Global Constraints

- **Project 0 is merged first.** This plan uses its names as its plan (`2026-11-26-reports-p0-security-groundwork.md`) fixes them:
  - `audit.audit_filters(filters, *, known_people=frozenset(), known_departments=frozenset()) -> dict`;
  - `filters.scoped_filters(filters, scope, people_departments)`, with `ReportContext.people_departments`, and the router's `_people_departments(tenants, scope)`;
  - `call_detail.MASKED_UNSORTABLE` and `LIMITED_UNSORTABLE`, which `build_call_detail` folds into its sort choice;
  - `rate_limit.limit_per_user(item, name, user_id)`, and `export_report`'s per-person `limit_per_user(_EXPORT, "report-export", ...)` in place of `@limiter.limit(EXPORT_LIMIT)`;
  - `exporters.neutralise` / `pdf_text`, `email_service.clean_subject(value) -> str`, `email_service.send_email_sync(config, to_email, subject, text_content, html_content, attachments=None)`, and SQLite `PRAGMA busy_timeout = 5000`.

  The line numbers below are from 1.17.0, and Project 0 moved some of them, so find each function by name.
- **Database:** SQLite only, with no Alembic.
  - The new table comes from its model through `Base.metadata.create_all` (`main.py:65`), indexes included.
  - The new column `tenants.report_epoch` goes in through `_ensure_column` in `run_migrations`.
  - No backfill and nothing heavy runs in the lifespan (S9). The only start-up work is the crash sweep, a single UPDATE.
- **Thresholds**, exactly as the spec gives them:
  - A download of **5,000 rows or more (counted first)** becomes a background job. Smaller ones stay immediate.
  - A background CSV or Excel file stops at **100,000** rows and a PDF at **5,000**, and each says so in the file.
  - The all-organisations view never makes a job. It downloads immediately up to 5,000 rows, and above that it answers 422 `Choose one organisation for downloads over 5,000 rows`.
- **Caps** count active jobs (`pending` or `running`): **2 per person, 5 per organisation, 20 across the server**. A request identical to one still pending or running gets that job back, not a new one.
- **Files:**
  - They live in `data_home()/report-exports/<tenant_id>/`. Each folder is mode 700 and each file 600.
  - A file is written as `<name>.part` and then renamed with `os.replace`. Its name is random (`secrets.token_hex(16)` plus the format extension), never a report or template name.
  - Files are served with `FileResponse` and never read into memory.
  - They are never part of a backup.
  - A file expires 24 hours after it is ready. Its row is forgotten 7 days after it was asked for.
- **Downloading:**
  - The download is found only when `tenant_id`, `user_id` and `membership_id` all match the person asking (S3). Anything else answers 404 `Download not found`.
  - It needs `reports.view` and `reports.export`, enforced by the guard (403).
  - The requester's access fingerprint must still match. Otherwise it answers 410 `Your access has changed since this download was prepared`.
- **Rendering:**
  - Files are built only in `RenderPool`'s spawned child (`max_workers=1`), and only in the process that holds the scheduler lock. They are never built in a web or default-executor thread.
  - The worker loop is `async`. It awaits the pool, and makes each status change in its own short session through `asyncio.to_thread`. It never holds a thread while a file is being built.
- **Epoch:** clear history, a caller erase and a retention purge that deleted calls each increase `Tenant.report_epoch` in their own transaction. A job compares the epoch before it marks itself ready.
- **Ready email:**
  - It is sent only when `email_service.is_encrypted(config)`.
  - It goes to the requester's address as read at send time.
  - Its subject goes through `clean_subject`. Every value in the HTML is passed through `html.escape`.
  - The body holds the report title, the format, the row count and the link `public_url("/reports#downloads")`, or no link when `PUBLIC_BASE_URL` is unset. It never holds a token, a file, a public id or caller data.
- **Audit actions**, exactly:
  - The five new ones are `reports.export_requested`, `reports.export_ready`, `reports.export_downloaded`, `reports.export_failed` and `reports.export_expired`.
  - Each has `target_type="report_export"`, `target_id=<public id>` and `details` of `{report, format, rows}`, plus `filters` (through `audit_filters` only) on `requested`, and `reason` on `failed` and `expired`.
  - Immediate downloads keep `reports.exported` as they are.
- **Routes:** every new `/api` route gets a `Row` in `tests/test_permission_matrix.py`. No new capability: `reports.view` and `reports.export` cover everything.
- **Polling:** `GET /api/reports/exports` doesn't use the per-IP `DEFAULT_LIMIT` bucket. It has its own, larger per-address bucket (`300/minute`, counted before sign-in, so anonymous floods are still limited) and its own `60/minute` per person (`limit_per_user`). The screen polls with back-off from 2 to 30 seconds, stops while nothing is preparing, and stops while the tab is hidden.
- **Copy:** plain words in sentence case, following DESIGN.md:
  - A state is a dot plus a word, through `StateWord`.
  - The list follows the Backups page's hairline list, not a table.
  - A row's error sits inline in a live region, never in a toast.
- **Backend tests:** `$PYTEST <files>` below stands for `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <files>"`. Two cases in the agent-office permission matrix are known unrelated failures.
- **Frontend tests** run with Node 24 from `/c/Users/nrivera/tools/node`, in `frontend/`:
  - `npx vitest run <file>`, `npx tsc -b --noEmit` and `npm run lint`.
  - WaitingAudio's "uploads only with the rights confirmation" is a known failure on Node 24.
- **Commits:** messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only, never `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

## Decisions this plan makes (the design left them open)

1. **What "rows" counts.** For Call detail and Messages it is the rows of the long table. For Department summary and Put through it is the calls they read, because building those reports costs that much even though their files are short.
2. **Relative dates are pinned when a download is asked for.** "Today" asked for at 23:59 and built at 00:01 still covers the day it was asked for. The job stores `range="custom"` with the resolved days, so the file's date chip shows the dates, for example `Date: 24 Nov 2026`.
3. **"The masking choice" is the job's own.** It is the saved request's `filters.mask_numbers`, or the row's `mask_forced`, and it can't change after the request. `request_export` always leaves `mask_forced=False`; Project 3 sets it. So `scope_fingerprint(scope)` covers the tenant, the user, the membership, the set of departments and `calls.view`. Department order and role names don't count.
4. **"Retention, for files older than the cut-off"** means ready files whose period starts before the cut-off, because those hold calls that retention has now deleted. Each job stores `period_start` for this. A purge that deleted calls also bumps the epoch.
5. **A caller erase:**
   - expires every ready download of the organisation (a file can't be searched for the caller);
   - deletes every job whose saved filter names the caller's number;
   - bumps the epoch, so jobs being built at that moment are rebuilt.
6. **Clear history and removing the organisation** delete the rows and the organisation's folder. A job being built at that moment finds its row gone and throws its file away. It is not rebuilt.
7. **Attempts and rebuilds:**
   - A rebuild after an erase doesn't count as an attempt.
   - A child crash or a restart counts as one. The second one fails the job: "retried once, then marked failed".
   - A render that runs longer than 30 minutes is ended and fails.
8. **The worker is a long-lived async task, not a scheduler `Job`.** The scheduler would log "still running; skipping" every 5 seconds during a long render. The hourly sweep is an ordinary `Job`.
9. **Lost capabilities answer 403, not 410.** A download needs `reports.export` at the guard. 410 is kept for changed access (departments, `calls.view`, a switched-off organisation) and for an expired or missing file.

## Review Focus

1. **A download of "Today" asked for just before midnight, or retried after a restart**, covers the day it was asked for, not the next one (Task 6).
2. **The app restarts twice while a job is being built.** The job shows Failed, with the reason in words. It never stays on "Preparing…" for ever (Task 8).
3. **Call detail sorted by a column with blanks and ties** (caller name, for example), with ties falling on chunk edges. The file has every row exactly once, in the order on screen. A masked file is never sorted by caller number, and a limited viewer's never by "Put through to" (Task 2's `resolve_sort`).
4. **A department-limited manager whose departments are saved in another order**, or whose role is renamed with the same permissions, can still download their file (Task 3).
5. **A ready file deleted from disk by hand, or held open on Windows while the sweep runs.** The download answers 410 "expired", and the sweep keeps going and removes the file on a later run (Tasks 7 and 9).
6. **Access widened after the claim and narrowed again before the download.** The build compares the fingerprint itself, so the file never holds more than the fingerprint the download is checked against (Task 4).

## Security coverage

| Threat / rule | What holds it | Task | Test |
|---|---|---|---|
| **AZ-2** (B) Another person's or organisation's job id | `own_export` filters by tenant, user and membership, and answers 404; matrix row | 3, 7 | `test_own_export_is_404_for_anyone_but_the_person_who_asked`, `test_download_answers_404_to_anyone_else`, matrix `GET /api/reports/exports/{export_id}/download` |
| **AZ-3** (B) The all-organisations view | It never makes a job and refuses over 5,000 rows. The worker builds only through `resolve_scope(user, tenant_id)` | 6, 4 | `test_all_organisations_view_downloads_up_to_5000_rows_only`, `test_render_builds_in_the_requesters_access_now` |
| **AZ-4** (B) The scope goes stale between request, build and download | Scope rebuilt at build and its fingerprint compared with the spec's there. Fingerprint checked at claim, before the email and at download (410). `reports.export` checked at download. No token in the email | 4, 7, 8 | `test_render_builds_in_the_requesters_access_now`, `test_render_refuses_access_widened_after_the_claim`, `test_no_ready_email_once_access_has_gone`, `test_a_job_whose_requester_lost_access_fails_before_it_is_built`, `test_download_answers_410_once_access_has_changed`, `test_download_needs_reports_export_still`, `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data` |
| **AZ-14** (B) The worker skips the account checks | `load_scope` refuses a switched-off account or organisation (operators too), a lost membership or a lost capability | 4, 8 | `test_render_refuses_when_the_account_organisation_or_capability_has_gone`, `test_a_job_whose_requester_lost_access_fails_before_it_is_built` |
| **EX-16** (B) One operator downloads or lists another's | `own_export` and `list_own` share one owner filter that compares `user_id`, not only `membership_id` (None for operators) | 3, 7 | `test_own_export_is_404_for_anyone_but_the_person_who_asked` (operator case), `test_one_operator_never_lists_anothers_downloads` |
| **EX-6** (B) Mail without TLS | `notify_ready` refuses unless `is_encrypted` | 8 | `test_no_ready_email_without_tls` |
| **EX-7** (B) Caller data in the subject or body | The body is the title, format, row count and link only | 8 | `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data` |
| **EX-8** (B) Where links point | `public_url` only (never the Host header), no token, no link without a base URL | 8 | `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data`, `test_the_ready_email_has_no_link_without_a_public_address` |
| **EX-10** (B) Erasing or purging leaves files | Clear history, remove and retention delete or expire rows, and unlink files after the commit | 9 | `test_clear_history_deletes_downloads_and_their_files`, `test_removing_an_organisation_deletes_its_download_folder`, `test_retention_ends_downloads_that_reach_past_the_cut_off`, `test_org_erasure` populate |
| **EX-17** (B) All-organisations files survive an erasure | No such files can exist: `tenant_id` is NOT NULL and the all-organisations view never makes a job (S4) | 3, 6 | `test_all_organisations_view_downloads_up_to_5000_rows_only` |
| **EX-11** (B, C) Attachment size | Not applicable here: Project 2 sends no attachments (the ready email is checked to have none). Project 3 owns this | 8 | `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data` |
| **N2** (B) Typed text in the new HTML email | `html.escape` on every value; one `href`, built from `public_url` | 8 | `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data` |
| **INJ-6** (B) Names in file names and mail headers | `render.file_name(key, time, fmt)` builds file names; the subject goes through `clean_subject` | 1, 7, 8 | `test_download_file_names_are_the_report_key_and_a_time`, `test_a_ready_download_is_served_from_disk_and_audited`, `test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data` (CR/LF in the name) |
| **INJ-8** (stored request JSON; applies to the job row) | `render_in` takes the organisation from the job, never from the saved filters | 4 | `test_render_takes_the_organisation_from_the_job_not_the_saved_filters` |
| **INJ-9** (B) Audit details | The `requested` line's filters go through `audit_filters`; the number is masked | 6 | `test_a_large_download_becomes_a_background_job` |
| **AV-1** (B) Rendering starves live calls or holds up a restart | Spawned child, one at a time, lowered priority; `stop()` terminates it; 30-minute limit | 5, 8 | `test_render_runs_in_a_spawned_child`, `test_stop_ends_a_running_render_within_2_seconds`, `test_a_render_over_the_time_limit_is_ended_and_the_pool_starts_again`, `test_lifespan_starts_the_pool_and_worker_only_with_the_scheduler_lock` |
| **AV-4** (B) Polling and job creation use up the shared limit | Poll route has its own larger per-address bucket (counted before sign-in) and its own per-person limit; caps and dedupe under one write lock; client back-off and hidden-tab stop | 6, 7, 11 | `test_polling_downloads_skips_the_shared_address_limit`, `test_anonymous_polling_is_still_limited_per_address`, `test_downloads_list_has_its_own_limit_per_person`, `test_download_caps_per_person_organisation_and_server`, `test_two_requests_at_once_cannot_pass_a_cap_together`, `test_the_same_request_while_it_is_prepared_reuses_the_job`, `nextPollMs backs off from 2 to 30 seconds` |
| **AV-2** (B) The whole download in memory | Keyset chunks of 1,000; summaries per chunk; streamed CSV and write-only Excel to disk; PDF reads at most 5,000; `FileResponse` | 2, 7 | `test_streamed_rows_are_read_1000_at_a_time_each_in_its_own_read`, `test_a_streamed_pdf_reads_and_decrypts_at_most_its_cap`, `test_a_ready_download_is_served_from_disk_and_audited` (read_bytes forbidden) |
| **AV-5** (B) Disk use, orphan files, crash recovery | 700 folders, every format's `.part` opened 600 with `O_EXCL\|O_NOFOLLOW` then renamed, 24-hour expiry, orphan sweep that tolerates locked files, restart sweep | 3, 4, 8, 9 | `test_exports_dir_is_private_and_per_organisation`, `test_render_writes_a_part_file_then_renames_it`, `test_a_restart_retries_a_running_job_once_then_fails_it`, `test_the_hourly_sweep_expires_old_files_and_forgets_old_rows`, `test_the_sweep_tolerates_a_file_it_cannot_delete_yet` |
| **AV-3** (B) SQLite locks | `busy_timeout` (Project 0); each chunk ends its read; each status change is its own short session | 2, 8 | `test_streamed_rows_are_read_1000_at_a_time_each_in_its_own_read` |
| **AV-10** (B) Jobs use up the default thread pool | The worker loop is async; bookkeeping takes one short `to_thread` call at a time, none during the build | 8 | `test_run_next_holds_no_thread_while_rendering` |
| **PDI-1** (B) Files outlive erasure | Every erase path plus the sweep; never backed up | 3, 9 | `test_report_downloads_never_go_into_a_backup`, `test_a_caller_erase_ends_ready_downloads_and_jobs_naming_the_number`, `test_clear_history_deletes_downloads_and_their_files`, `test_the_hourly_sweep_expires_old_files_and_forgets_old_rows` |
| **PDI-14** (B) A job built during an erase writes the erased caller | `report_epoch` compared in the same UPDATE that marks the job ready; on a mismatch the file goes and the job is built again | 8 | `test_an_erase_while_building_throws_the_file_away_and_builds_again` |
| **PDI-15** (B) The file reflects access at build time | Fingerprint compared at build (`AccessChanged`) and at download (410); download sent `Cache-Control: private, no-store` | 4, 7 | `test_render_refuses_access_widened_after_the_claim`, `test_download_answers_410_once_access_has_changed`, `test_a_ready_download_is_served_from_disk_and_audited` |
| **Masked or limited sort order** (P0's `MASKED_UNSORTABLE` / `LIMITED_UNSORTABLE`) A file's order gives masked numbers or other departments' people away | One `call_detail.resolve_sort` for the screen and the stream | 2, 4 | `test_a_streamed_file_never_sorts_by_a_column_the_viewer_cannot_sort`, `test_render_with_masking_forced_never_sorts_by_caller_number` |
| **PDI-6** (B) All-organisations exports unseen | No all-organisations jobs; every step audited in the organisation's log | 6, 7, 8, 9 | `test_all_organisations_view_downloads_up_to_5000_rows_only`, `test_a_large_download_becomes_a_background_job`, `test_a_ready_download_is_served_from_disk_and_audited`, `test_run_next_builds_the_oldest_waiting_job_and_marks_it_ready`, `test_a_failed_render_says_so_in_plain_words`, `test_the_hourly_sweep_expires_old_files_and_forgets_old_rows` |
| **PDI-7** (B) A removed member's downloads | `membership_id`/`user_id` CASCADE; `remove_member` unlinks files after the commit | 3, 9 | `test_removing_the_membership_or_account_deletes_the_rows`, `test_removing_a_member_deletes_their_downloads_and_files` |
| **S1** Output in the requester's own access | The child rebuilds the requester's scope; summaries need `calls.view` | 4 | `test_render_builds_in_the_requesters_access_now` |
| **S2** Checked again at every use | At claim (fingerprint), at build (`load_scope` plus fingerprint), before the ready email (`load_scope` plus fingerprint), at download (guard plus fingerprint plus the organisation being on) | 4, 7, 8 | as AZ-4 and AZ-14 |
| **S3** One lookup per object, 404 | `own_export`; 22-character random ids | 3, 7 | `test_own_export_is_404_for_anyone_but_the_person_who_asked`, `test_public_ids_are_random_22_character_tokens` |
| **S4** Nothing across all organisations | as AZ-3 | 6 | `test_all_organisations_view_downloads_up_to_5000_rows_only` |
| **S5** Outputs safe to open | The streamed CSV and Excel go through the same per-cell functions that Project 0 made safe; file names from the key and a time | 2, 1 | `test_streamed_files_match_the_in_memory_ones_and_stay_formula_safe`, `test_download_file_names_are_the_report_key_and_a_time` |
| **S6** Audit allowlist, every action audited | Five actions, filters through `audit_filters` | 6–9 | as PDI-6 |
| **S7** Nothing outlives erasure, retention or a member | as PDI-1, PDI-7 and PDI-14 | 3, 8, 9 | as listed |
| **S8** Mail encrypted, to members, no caller data | The requester is a member (or operator) by construction; TLS; link only | 8 | as EX-6, EX-7 and N2 |
| **S9** Background work can't slow live calls | as AV-1, AV-2, AV-4, AV-5 and AV-10; caps counted and inserted under `BEGIN IMMEDIATE`; no lifespan backfill | 2, 5–9, 11 | as listed |
| **S10** Saved things fail closed | Not applicable: Project 2 runs no templates. `template_id` is stored for Projects 3 and 5 and never read here | — | — |
| **Project 0 items** (`busy_timeout`, `audit_filters`, `neutralise`/`pdf_text`, `clean_subject`, subject inside `try`) | Consumed, not re-implemented; covered by Project 0's own tests | — | — |

## Known limits (accepted)

- A streamed Excel file sizes its columns from its first 1,000 rows.
- There is no free-disk check. The row caps and the 20-job server cap bound what can be on disk at once.
- An hourly retention purge on an organisation can make a job that is being built at that moment rebuild once.
- Without TLS, no ready email is sent. The Downloads list still shows the file.
- A job asked for before a department was removed is still built in the requester's current access. The department is simply not in it.

---

### Task 1: The render module: the router's helpers move out, rows are counted, caps come from the context

**Files:**
- Create: `backend/services/reports/render.py`
- Modify: `backend/routers/reports.py:40-116`. Move `FORMATS`, `_tenants_in_view`, `_zone_name`, `_department_keys`, `_department_labels`, `_department_options`, `_people`, `_people_departments` (Project 0), `_scoped` and `report_context` (Project 1 renamed `_context` to that) into `render.py` under public names. `_report`, the routes and `REPORT_NOT_FOUND` stay.
- Modify: `backend/routers/report_templates.py` (Project 1). Import `report_context` from `render` instead of the router.
- Modify: `backend/services/reports/registry.py:16-37`. `ReportContext` and `ReportDef` gain fields.
- Modify: `backend/services/reports/call_detail.py:76-83`. Change `page_window` and `over_limit`.
- Modify: `backend/services/reports/messages.py:43-78`. Add `count_messages`, and call `over_limit(total, ctx)`.
- Modify: `backend/services/reports/exporters.py:42-44`. Change the limit and the truncation note.
- Modify: `frontend/src/features/reports/ReportPage.tsx:170` and `ReportPage.test.tsx:182-185`. The alert's words change.
- Test: `tests/test_report_render.py` (new)

**Interfaces:**
- Consumes: Project 0's router as it now stands (`audit_filters` already replaces `_audit_filters`; `_context` already sets `people_departments`), and Project 0's three-argument `scoped_filters`.
- Produces:
  - `render.report_context(db, scope, *, for_export: bool) -> ReportContext`. This is the router's `report_context` (phase 1's `_context`, renamed by Project 1), unchanged.
  - `render.tenants_in_view(db, scope) -> list[Tenant]`, `render.department_options(tenants, scope) -> list[DepartmentOption]`, `render.people(tenants, scope) -> list[str]`, `render.people_departments(tenants, scope) -> dict[str, str | None]` and `render.scoped(filters, scope) -> ReportFilters`. `scoped` only pins the organisation; it does not narrow departments or people, which `scoped_filters` does.
  - `render.FORMATS: dict[str, tuple[str, Callable[[ReportResult], bytes | Iterator[str]]]]`, moved unchanged.
  - `render.file_name(report_key: str, at: datetime, fmt: str) -> str` returns `f'{report_key.replace("_", "-")}-{at:%Y%m%d-%H%M%S}.{fmt}'`. Both the immediate route and Task 7 use it (S5).
  - `render.count_rows(db, scope, report: ReportDef, req: ReportRequest, ctx: ReportContext) -> int`. It returns `report.count(...)` when the report has one. Otherwise, with `period = resolve_period(f, ctx.time_zone, ctx.today)` and `f = scoped_filters(scoped(req.filters, scope), scope, ctx.people_departments)`, it counts the calls matching `report_query(scope, f, period.start, period.end, [func.count()])`. `count_messages` and Call detail's count narrow the filters the same way.
  - `ReportContext.row_cap: int | None = None`. None means `exporters.EXPORT_ROW_LIMIT`, read at call time, so tests that patch the limit still work.
  - `ReportContext.streamed: bool = False`. True means "build the head only; the long table's rows come from `ReportDef.stream`".
  - `ReportDef.count: Callable[[Session, OrgScope, ReportRequest, ReportContext], int] | None = None` and `ReportDef.stream: Callable[[Session, OrgScope, ReportRequest, ReportContext], Iterator[list[dict]]] | None = None`. Task 2 fills `stream`.
  - `call_detail.row_cap(ctx) -> int`.
  - `call_detail.page_window(req, ctx)` returns `(1, 0)` when `ctx.streamed`, `(1, row_cap(ctx))` when exporting, and the page asked for otherwise.
  - `call_detail.over_limit(total_rows: int, ctx: ReportContext) -> bool` returns `total_rows > row_cap(ctx)`.
  - `messages.count_messages(db, scope, req, ctx) -> int` counts the calls with the outcomes the report keeps (the `total` its build reads), and is registered as `count`.
  - `exporters.EXPORT_ROW_LIMIT = 100_000` and `exporters.truncated_note(cap: int) -> str`. `TRUNCATED = truncated_note(EXPORT_ROW_LIMIT)` stays for the immediate path.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_render.py`. The helpers come from `tests/report_helpers.py`: `freeze` fixes now at Tue 24 Nov 2026 08:00 UTC, and `report_call` makes a call on 20 Nov.
  ```python
  from datetime import datetime

  from backend.models import Disposition, MemberRole
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.reports import exporters, render
  from backend.services.reports.registry import REPORTS
  from tests.conftest import make_member
  from tests.report_helpers import context, freeze, report_call, scope_for

  def test_the_report_context_is_built_outside_the_router(db, owner, tenant):
      tenant.time_zone = "Asia/Dubai"
      db.commit()
      ctx = render.report_context(db, scope_for(db, owner, tenant), for_export=True)
      assert (ctx.organisation, ctx.time_zone, ctx.departments, ctx.organisation_count, ctx.for_export) == \
          ("Test Corp", "Asia/Dubai", ("billing", "support"), None, True)
      assert (ctx.row_cap, ctx.streamed) == (None, False)

  def test_count_rows_counts_what_each_download_would_read(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      for outcome in (Disposition.voicemail, Disposition.abandoned, Disposition.completed, Disposition.transferred):
          report_call(db, tenant, disposition=outcome)
      scope, ctx = scope_for(db, owner, tenant), context(for_export=True)
      assert {key: render.count_rows(db, scope, r, ReportRequest(), ctx) for key, r in REPORTS.items()} == {
          "department_summary": 4, "messages_and_missed": 2, "put_through": 4, "call_detail": 4}

  def test_count_rows_stays_inside_the_viewers_departments(db, tenant, monkeypatch):
      freeze(monkeypatch)
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, department="billing")
      report_call(db, tenant, department="support", put_through_to="Sara Ali")
      scope = scope_for(db, lead, tenant)
      ctx = context(for_export=True, people_departments={"Sara Ali": "billing"})
      assert render.count_rows(db, scope, REPORTS["call_detail"], ReportRequest(), ctx) == 1
      # a person from another department: narrowed to nobody, so nothing is counted (Project 0's NOBODY)
      asked = ReportRequest(filters=ReportFilters(people=["Sara Ali"]))
      assert render.count_rows(db, scope, REPORTS["call_detail"], asked, ctx) == 0

  def test_download_file_names_are_the_report_key_and_a_time():
      assert render.file_name("call_detail", datetime(2026, 10, 20, 9, 30), "xlsx") == "call-detail-20261020-093000.xlsx"

  def test_the_caps_and_the_note_that_names_them():
      assert (exporters.EXPORT_ROW_LIMIT, exporters.PDF_ROW_LIMIT) == (100_000, 5_000)
      assert exporters.truncated_note(5_000) == "This download stops at 5,000 rows. Narrow the filters to get the rest."
  ```
  In `ReportPage.test.tsx:182-185`, rename the test to "says on screen when downloads would stop at the limit (R7)" and expect the text `Excel and CSV downloads stop at 100,000 rows and a PDF at 5,000. Narrow the dates or filters to get every row.`
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_render.py`
  Expected: FAIL at collection with `ImportError: cannot import name 'render'`.
- [ ] **Step 3: Implement.**
  - Moving the helpers is a pure move: the bodies don't change. The router imports `render`. The old private names are gone. `export_report` builds its file name with `render.file_name(key, utcnow(), body.format)`.
  - Register `count=count_messages` on the Messages entry in `REPORTS`.
  - `TRUNCATED`'s three readers in `exporters.py` (`to_csv`, `_write_sheet`, `_pdf`) write `truncated_note(EXPORT_ROW_LIMIT)`, read at call time.
  - Change `ReportPage.tsx:170` to the new text.
- [ ] **Step 4: Run them.**
  - `$PYTEST tests/test_report_render.py tests/test_reports_router.py tests/test_report_builders.py tests/test_report_exporters.py tests/test_report_department_summary.py tests/test_report_filters.py`. Expected: all pass. The phase 1 tests prove the move changed nothing.
  - `cd frontend && npx vitest run src/features/reports/ReportPage.test.tsx`. Expected: pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/render.py backend/routers/reports.py backend/routers/report_templates.py backend/services/reports/registry.py backend/services/reports/call_detail.py backend/services/reports/messages.py backend/services/reports/exporters.py frontend/src/features/reports/ReportPage.tsx frontend/src/features/reports/ReportPage.test.tsx tests/test_report_render.py
  git commit -m "refactor(reports): build reports outside the router, count rows first, caps from the context

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: The long table in chunks of 1,000, written to a file as it is read

**Files:**
- Modify: `backend/services/reports/call_detail.py`:
  - add `CHUNK`;
  - take the row mapping out of `build_call_detail` (the list comprehension at `:108-113` and the summaries block at `:115-119`) into `_rows`;
  - take the sort choice out of `build_call_detail` (the `SORTABLE` lookup, Project 0's `unsortable` sets and the fallback) into `resolve_sort`;
  - add `stream_call_detail` and `keyset_after`.
- Modify: `backend/services/reports/messages.py`. Move its row mapping into `_rows` and add `stream_messages`.
- Modify: `backend/services/reports/registry.py:41-49`. Register `stream=` on Messages and Call detail.
- Modify: `backend/services/reports/exporters.py:71-168` and `:516-548`:
  - `to_csv` and `_write_sheet` take the main table's rows as an iterable;
  - add `write_csv` and `write_xlsx`;
  - `to_pdf` gains `row_cap`.
- Test: `tests/test_report_streaming.py` (new)

**Interfaces:**
- Consumes: Task 1's `ReportContext.row_cap/streamed`, `call_detail.row_cap(ctx)` and `exporters.truncated_note`.
- Produces:
  - `call_detail.CHUNK = 1_000`. `stream_messages` uses `call_detail.CHUNK` too, read at call time (`call_detail.CHUNK`, never `from … import CHUNK`), so one patch changes both.
  - `call_detail.resolve_sort(req: ReportRequest, f: ReportFilters, scope: OrgScope) -> tuple[InstrumentedAttribute, bool]`, where `f` is the narrowed filters. `unsortable` is Project 0's `LIMITED_UNSORTABLE` for a limited scope plus `MASKED_UNSORTABLE` while `f.mask_numbers`. A sort in `unsortable` or not in `SORTABLE` falls back to `(SORTABLE["started_at"], True)`. `build_call_detail` and `stream_call_detail` both call it, and nothing else picks a Call detail order.
  - `call_detail.keyset_after(by: InstrumentedAttribute, value, last_id: int, desc: bool) -> ColumnElement[bool]`.
  - `call_detail.stream_call_detail(db, scope, req, ctx) -> Iterator[list[dict]]` and `messages.stream_messages(db, scope, req, ctx) -> Iterator[list[dict]]`. Each yields rows shaped exactly as the report's own table rows, `CHUNK` at a time, and stops after `row_cap(ctx)` rows. Each read is its own query, followed by `db.commit()`, so a long download never holds a read open and WAL checkpoints keep running. Call detail decrypts summaries per chunk, through the existing `_summaries`, and only with `calls.view`.
  - `exporters.write_csv(result: ReportResult, out: TextIO, chunks: Iterable[list[dict]], row_cap: int) -> None` and `exporters.write_xlsx(result: ReportResult, out: BinaryIO, chunks: Iterable[list[dict]], row_cap: int) -> None`. `write_xlsx` saves the workbook to the open file object it is given (openpyxl accepts one), never to a path, so Task 4 controls how the file is opened. Both write `result.tables[0]` from `chunks` in place of its own rows, then the total row if there is one, then `truncated_note(row_cap)` when `result.truncated`. Excel writes every other table as it does today.
  - `exporters.to_pdf(result, row_cap: int | None = None) -> bytes`. Its truncation note names `row_cap or EXPORT_ROW_LIMIT`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_streaming.py`:
  ```python
  import csv
  import io
  from datetime import datetime

  from openpyxl import load_workbook
  from sqlalchemy import event

  from backend.models import Disposition, MemberRole
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.reports import call_detail, exporters, messages
  from backend.services.reports.call_detail import build_call_detail
  from tests.conftest import make_member
  from tests.report_helpers import context, freeze, report_call, scope_for
  from tests.test_report_exporters import ROWS, csv_rows, sample, table

  STREAMED = {"for_export": True, "streamed": True}

  def flat(chunks):
      return [row for chunk in chunks for row in chunk]

  def test_streamed_call_detail_has_every_row_once_in_the_screen_order(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(call_detail, "CHUNK", 3)  # ties and blanks fall on chunk edges
      for minute, name in enumerate(["Ana", None, "Bo", "Ana", None, "Cy", "Bo", "Ana"]):
          report_call(db, tenant, caller_name=name, started_at=datetime(2026, 11, 20, 9, minute))
      scope = scope_for(db, owner, tenant)
      for sort, desc in (("caller_name", False), ("caller_name", True), ("started_at", False), (None, True),
                         ("not_a_column", False)):
          req = ReportRequest(sort=sort, desc=desc)
          screen = build_call_detail(db, scope, req, context()).tables[0].rows
          streamed = flat(call_detail.stream_call_detail(db, scope, req, context(**STREAMED)))
          assert [r["started_at"] for r in streamed] == [r["started_at"] for r in screen], (sort, desc)

  def test_a_streamed_file_never_sorts_by_a_column_the_viewer_cannot_sort(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(call_detail, "CHUNK", 2)
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      for minute, (number, person) in enumerate([("+15550000333", "Cy"), ("+15550000111", "Ana"), ("+15550000222", "Bo")]):
          report_call(db, tenant, department="support", caller_id=number, put_through_to=person,
                      started_at=datetime(2026, 11, 20, 9, minute))
      for who, req in ((owner, ReportRequest(filters=ReportFilters(mask_numbers=True), sort="caller_id", desc=False)),
                       (lead, ReportRequest(sort="put_through_to", desc=False))):
          scope = scope_for(db, who, tenant)
          f = req.filters.model_copy(update={"tenant_id": tenant.id})
          assert call_detail.resolve_sort(req, f, scope) == (call_detail.SORTABLE["started_at"], True)
          newest = build_call_detail(db, scope, ReportRequest(filters=req.filters), context()).tables[0].rows
          streamed = flat(call_detail.stream_call_detail(db, scope, req, context(**STREAMED)))
          assert [r["started_at"] for r in streamed] == [r["started_at"] for r in newest], req.sort

  def test_streamed_rows_are_read_1000_at_a_time_each_in_its_own_read(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      assert call_detail.CHUNK == 1_000
      monkeypatch.setattr(call_detail, "CHUNK", 2)
      for minute in range(5):
          report_call(db, tenant, started_at=datetime(2026, 11, 20, 9, minute))
      reads, commits = [], []

      def on_read(conn, cur, sql, *a):
          if "LIMIT" in sql and "ai_summary" not in sql:
              reads.append(sql)
      event.listen(db.get_bind(), "before_cursor_execute", on_read)
      real_commit = db.commit
      monkeypatch.setattr(db, "commit", lambda: commits.append(1) or real_commit())
      try:
          chunks = list(call_detail.stream_call_detail(db, scope_for(db, owner, tenant), ReportRequest(),
                                                       context(**STREAMED)))
      finally:
          event.remove(db.get_bind(), "before_cursor_execute", on_read)
      assert [len(c) for c in chunks] == [2, 2, 1]
      assert len(reads) == 3 and len(commits) == 3

  def test_a_streamed_pdf_reads_and_decrypts_at_most_its_cap(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(call_detail, "CHUNK", 2)
      for minute in range(7):
          report_call(db, tenant, started_at=datetime(2026, 11, 20, 9, minute))
      decrypted, real = [], call_detail._summaries
      monkeypatch.setattr(call_detail, "_summaries", lambda db, scope, ids: decrypted.extend(ids) or real(db, scope, ids))
      rows = flat(call_detail.stream_call_detail(db, scope_for(db, owner, tenant), ReportRequest(),
                                                 context(**STREAMED, row_cap=3)))
      assert len(rows) == 3 and len(decrypted) == 3

  def test_streamed_messages_match_the_screen(db, owner, tenant, monkeypatch):
      freeze(monkeypatch)
      monkeypatch.setattr(call_detail, "CHUNK", 2)
      for minute in range(5):
          report_call(db, tenant, disposition=Disposition.voicemail, started_at=datetime(2026, 11, 20, 9, minute))
      scope = scope_for(db, owner, tenant)
      screen = messages.build_messages_and_missed(db, scope, ReportRequest(), context()).tables[0].rows
      assert flat(messages.stream_messages(db, scope, ReportRequest(), context(**STREAMED))) == screen

  def test_streamed_files_match_the_in_memory_ones_and_stay_formula_safe(tmp_path):
      head = sample(tables=[table(rows=[])])
      out = io.StringIO()
      exporters.write_csv(head, out, iter([ROWS[:1], ROWS[1:]]), row_cap=100_000)
      assert list(csv.reader(io.StringIO(out.getvalue().removeprefix("\N{BYTE ORDER MARK}")))) == csv_rows(sample())
      with open(tmp_path / "r.xlsx", "wb") as f:
          exporters.write_xlsx(head, f, iter([ROWS[:1], ROWS[1:]]), row_cap=100_000)
      ws = load_workbook(tmp_path / "r.xlsx")["Departments"]
      assert ws["A3"].value == ROWS[1]["department"] and ws["A3"].data_type == "s"  # "=HYPERLINK(...)" stays text
      assert all(cell.data_type != "f" for row in ws.iter_rows() for cell in row)

  def test_a_streamed_file_says_where_it_stops(tmp_path):
      head = sample(tables=[table(rows=[])], truncated=True)
      out = io.StringIO()
      exporters.write_csv(head, out, iter([ROWS]), row_cap=100_000)
      assert list(csv.reader(io.StringIO(out.getvalue())))[-1] == [exporters.truncated_note(100_000)]
      with open(tmp_path / "r.xlsx", "wb") as f:
          exporters.write_xlsx(head, f, iter([ROWS]), row_cap=100_000)
      ws = load_workbook(tmp_path / "r.xlsx")["Departments"]
      assert ws.cell(row=ws.max_row, column=1).value == exporters.truncated_note(100_000)
  ```
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_streaming.py`
  Expected: FAIL with `AttributeError: module 'backend.services.reports.call_detail' has no attribute 'stream_call_detail'`.
- [ ] **Step 3: Implement.**
  - `keyset_after` matches SQLite's order, where NULLs come first ascending and last descending. Every query ends with `CallLog.id.desc()`, as `build_call_detail` orders it today:
    ```python
    def keyset_after(by, value, last_id, desc):
        if value is None:
            same = and_(by.is_(None), CallLog.id < last_id)
            beyond = false() if desc else by.is_not(None)  # NULLs are last going down, first going up
        else:
            same = and_(by == value, CallLog.id < last_id)
            beyond = or_(by < value, by.is_(None)) if desc else by > value
        return or_(same, beyond)
    ```
  - `stream_call_detail` narrows the filters as `build_call_detail` does (`scoped_filters(req.filters, scope, ctx.people_departments)`) and gets `by` and `desc` from `resolve_sort(req, f, scope)`. Never copy 1.17.0's inline sort code: it predates Project 0's unsortable sets. It selects `_PLAIN` plus `by` itself (to read the last row's value), with `.limit(min(CHUNK, left))`. Each chunk becomes rows through `_rows(page, f, scope, ctx)`, the mapping that `build_call_detail` now uses too. After each read it calls `db.commit()`.
  - `stream_messages` follows the same pattern, ordered by `started_at` desc then `id` desc, reading `call_detail.CHUNK` at call time.
  - Exporters: keep every cell going through the per-cell functions that Project 0 made formula-safe (`csv_safe`/`neutralise`, `_xlsx_cell`). In write-only mode the column widths must be set before the first row, so `write_xlsx` reads the first chunk and sizes the columns from it before it writes the header. `to_csv(result)` and `to_xlsx(result)` call the same code with `[table.rows]` (`to_xlsx` through a `BytesIO`).
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_streaming.py tests/test_report_builders.py tests/test_report_exporters.py tests/test_reports_router.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/call_detail.py backend/services/reports/messages.py backend/services/reports/registry.py backend/services/reports/exporters.py tests/test_report_streaming.py
  git commit -m "feat(reports): read long tables 1,000 rows at a time and write files as they are read

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: The download record, the organisation's epoch, the private folder and who a download belongs to

**Files:**
- Create: `backend/models/report_export.py`
- Modify: `backend/models/__init__.py:27-33`. Register `ReportExport` in the same pattern as `CallBlockEntry`.
- Modify: `backend/models/tenant.py:108`. Add `report_epoch` after `is_active`.
- Modify: `backend/database.py`. Add `_ensure_column(conn, "tenants", "report_epoch", "INTEGER NOT NULL DEFAULT 0")` after the `tenants` columns (`country_code`, about `:197`).
- Create: `backend/services/reports/epoch.py` and `backend/services/reports/exports.py`
- Modify: `backend/services/backup/archive.py:219-229` (`_kept_out`) and `:495-503` (`_allowed`)
- Modify: `tests/report_helpers.py`. Add `make_export`.
- Modify: `tests/test_org_erasure.py:118-211` (`populate`). Give `report_exports` a row, so `test_remove_erases_every_row_with_the_tenant_id` ("give every table a row in populate()") keeps passing.
- Test: `tests/test_report_exports.py` (new) and `tests/test_backup_dashboard.py` (after `test_identity_never_goes_into_a_backup`, `:613`)

**Interfaces:**
- Produces: the model.
  ```python
  class ReportExport(Base):
      """A download prepared in the background (#49): who asked, for what, and the file once it's built."""
      __tablename__ = "report_exports"
      __table_args__ = (
          Index("ix_report_exports_queue", "status", "created_at"),
          Index("ix_report_exports_owner", "tenant_id", "user_id", "created_at"),
          # The same request while one is waiting or being built is one row (S9).
          Index("ux_report_exports_waiting", "tenant_id", "user_id", "request_hash", unique=True,
                sqlite_where=text("status IN ('pending', 'running')")),
      )
      id: Mapped[int] = mapped_column(primary_key=True)
      public_id: Mapped[str] = mapped_column(String(22), unique=True)  # secrets.token_urlsafe(16)
      tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
      user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
      membership_id: Mapped[int | None] = mapped_column(ForeignKey("memberships.id", ondelete="CASCADE"))  # None: operator
      report_key: Mapped[str] = mapped_column(String(40))
      template_id: Mapped[int | None] = mapped_column(default=None)  # no FK: Projects 3 and 5 fill it; never read here
      fmt: Mapped[str] = mapped_column(String(4))
      request_json: Mapped[str] = mapped_column(EncryptedText)  # the ReportRequest: organisation and dates pinned
      request_hash: Mapped[str] = mapped_column(String(64))  # keyed digest, so identical requests can be found
      fingerprint: Mapped[str] = mapped_column(String(64))  # scope_fingerprint when it was asked for
      mask_forced: Mapped[bool] = mapped_column(default=False)
      period_start: Mapped[datetime]  # UTC start of the first day covered (retention, decision 4)
      status: Mapped[str] = mapped_column(String(8), default="pending")  # pending|running|ready|failed|expired
      attempts: Mapped[int] = mapped_column(default=0)
      epoch: Mapped[int] = mapped_column(default=0)  # Tenant.report_epoch when the build began
      counted_rows: Mapped[int] = mapped_column(default=0)
      rows: Mapped[int | None] = mapped_column(default=None)
      truncated: Mapped[bool] = mapped_column(default=False)
      file_name: Mapped[str | None] = mapped_column(String(40), default=None)  # random; never a report or template name
      size_bytes: Mapped[int | None] = mapped_column(default=None)
      error: Mapped[str | None] = mapped_column(String(200), default=None)  # plain words for the Downloads list
      created_at: Mapped[datetime] = mapped_column(default=utcnow)
      started_at: Mapped[datetime | None] = mapped_column(default=None)
      finished_at: Mapped[datetime | None] = mapped_column(default=None)
      expires_at: Mapped[datetime | None] = mapped_column(default=None)
  ```
- Produces: `Tenant.report_epoch: Mapped[int] = mapped_column(default=0)`, commented: every erase increases it; a download compares it before it is marked ready.
- Produces: `epoch.bump(db, tenant_id: int) -> None`, a Core `UPDATE tenants SET report_epoch = report_epoch + 1` with no commit, and `epoch.current(db, tenant_id) -> int`.
- Produces, in `exports.py`:
  - `PENDING, RUNNING, READY, FAILED, EXPIRED`, and `ACTIVE = (PENDING, RUNNING)`.
  - `FOLDER = "report-exports"` and `NOT_FOUND = "Download not found"`.
  - `exports_root() -> Path` and `exports_dir(tenant_id: int) -> Path`. Both create mode-700 folders (as `backup.runner.downloads_dir`) and raise `ExportStorageError` on a symbolic link or a file in the way.
  - `file_path(export) -> Path | None` returns `exports_dir(export.tenant_id) / export.file_name`, or `None` when `file_name` is unset. Going through `exports_dir` creates the mode-700 folders, so a caller can write to the path straight away.
  - `owned_by(scope) -> list[ColumnElement[bool]]`: `tenant_id == scope.tenant_id`, `user_id == scope.user.id`, and `membership_id == scope.membership_id`, or `IS NULL` for an operator. `own_export` and Task 7's `list_own` both filter with it, and nothing else decides whose a download is (EX-16).
  - `new_public_id() -> str`.
  - `scope_fingerprint(scope) -> str`, computed as `keyed_digest("report-export-access", scope.tenant_id, scope.user.id, scope.membership_id, "*" if scope.departments is None else ",".join(sorted(scope.departments)), Cap.CALLS_VIEW in scope.caps)`.
  - `own_export(db, scope, public_id: str) -> ReportExport`. It matches `public_id` and `owned_by(scope)`. On a miss it raises 404 `NOT_FOUND`.
  - `unlink_files(paths: Iterable[Path]) -> None` and `remove_tenant_exports(tenant_id: int) -> None`. Neither ever raises: each logs `OSError`, as `org_erasure._unlink` and `_remove_folder` do.
- Produces: `tests/report_helpers.make_export(db, user, tenant, **overrides) -> ReportExport`. It makes and commits a pending Call detail xlsx with:
  - a valid fingerprint, request JSON, public id and `period_start`;
  - a random `request_hash` (`uuid4().hex`), so that rows never collide on `ux_report_exports_waiting`;
  - `membership_id` set to the user's membership in `tenant`, or None for an operator.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_exports.py`:
  ```python
  import dataclasses, os, re, stat
  import pytest
  from fastapi import HTTPException
  from sqlalchemy import func, select, text

  from backend.database import run_migrations
  from backend.models import MemberRole, ReportExport, Tenant, UserRole
  from backend.permissions import Cap
  from backend.services import identity
  from backend.services.reports import epoch, exports
  from tests.conftest import add_membership, make_member, make_tenant, make_user
  from tests.report_helpers import make_export, scope_for

  def test_upgrading_adds_the_report_epoch(engine):
      with engine.begin() as conn:
          conn.execute(text("ALTER TABLE tenants DROP COLUMN report_epoch"))
      run_migrations(engine)
      with engine.connect() as conn:
          assert "report_epoch" in {r[1] for r in conn.execute(text("PRAGMA table_info(tenants)"))}

  def test_bump_increases_only_that_organisations_epoch(db, tenant):
      other = make_tenant(db, "Other", "other")
      epoch.bump(db, tenant.id); epoch.bump(db, tenant.id); db.commit()
      assert (epoch.current(db, tenant.id), epoch.current(db, other.id)) == (2, 0)

  def test_exports_dir_is_private_and_per_organisation(tenant):
      folder = exports.exports_dir(tenant.id)
      assert folder == identity.data_home() / "report-exports" / str(tenant.id) and folder.is_dir()
      if os.name == "posix":
          assert stat.S_IMODE(folder.stat().st_mode) == stat.S_IMODE(folder.parent.stat().st_mode) == 0o700
          folder.rmdir(); folder.symlink_to(identity.data_home())
          with pytest.raises(exports.ExportStorageError):
              exports.exports_dir(tenant.id)

  def test_scope_fingerprint_follows_the_access_that_shapes_a_file(db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support", "billing"])
      s = scope_for(db, lead, tenant)
      fp = exports.scope_fingerprint(s)
      assert exports.scope_fingerprint(dataclasses.replace(s, departments=frozenset({"billing", "support"}))) == fp
      assert exports.scope_fingerprint(dataclasses.replace(s, role=dataclasses.replace(s.role, name="Renamed"))) == fp
      for narrower in (dataclasses.replace(s, departments=frozenset({"support"})),
                       dataclasses.replace(s, departments=None),
                       dataclasses.replace(s, caps=s.caps - {Cap.CALLS_VIEW})):
          assert exports.scope_fingerprint(narrower) != fp

  def test_own_export_is_404_for_anyone_but_the_person_who_asked(db, tenant, owner, super_admin):
      bluebay = make_tenant(db, "Bluebay", "bluebay")
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      add_membership(db, manager, bluebay, MemberRole.manager)
      colleague = make_member(db, tenant, "c@test.com", MemberRole.manager)
      other_operator = make_user(db, "op2@example.com", UserRole.super_admin)
      mine, operators = make_export(db, manager, tenant), make_export(db, super_admin, tenant)
      assert exports.own_export(db, scope_for(db, manager, tenant), mine.public_id).id == mine.id
      assert exports.own_export(db, scope_for(db, super_admin, tenant), operators.public_id).id == operators.id
      for scope, public_id in ((scope_for(db, colleague, tenant), mine.public_id),
                               (scope_for(db, owner, tenant), mine.public_id),
                               (scope_for(db, manager, bluebay), mine.public_id),  # same person, other organisation
                               (scope_for(db, other_operator, tenant), operators.public_id),  # EX-16
                               (scope_for(db, manager, tenant), "x" * 22)):
          with pytest.raises(HTTPException) as e:
              exports.own_export(db, scope, public_id)
          assert (e.value.status_code, e.value.detail) == (404, "Download not found")

  def test_public_ids_are_random_22_character_tokens(db, tenant, owner):
      ids = {make_export(db, owner, tenant, request_hash=str(i)).public_id for i in range(5)}
      assert len(ids) == 5 and all(re.fullmatch(r"[A-Za-z0-9_-]{22}", i) for i in ids)

  def test_removing_the_membership_or_account_deletes_the_rows(db, tenant):
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      staff = make_member(db, tenant, "s@test.com", MemberRole.manager)
      make_export(db, manager, tenant); make_export(db, staff, tenant)
      db.delete(manager.memberships[0]); db.delete(staff); db.commit()
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
  ```
  In `tests/test_backup_dashboard.py`, after `test_identity_never_goes_into_a_backup`, add the same shape with a report file:
  ```python
  def test_report_downloads_never_go_into_a_backup(tmp_path, recipient):
      root = tmp_path / "live"; root.mkdir()
      sources = make_install(root)
      held = root / "data" / "report-exports" / "1" / "0a1b.xlsx"
      held.parent.mkdir(parents=True); held.write_bytes(b"PK")
      sources = archive.Sources(root=root, database=sources.database, env_file=sources.env_file,
                                knowledge=root / "data", failed_ingest=sources.failed_ingest)
      staging = tmp_path / "staging"; staging.mkdir()
      plain = archive.build(staging, sources=sources, recipient_text=recipient)
      import tarfile
      with tarfile.open(plain) as tar:
          assert not [n for n in tar.getnames() if "report-exports" in n.split("/")]
      assert archive._allowed("knowledge/report-exports/1/0a1b.xlsx") is False
  ```
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_exports.py tests/test_backup_dashboard.py::test_report_downloads_never_go_into_a_backup`
  Expected: FAIL with `ImportError: cannot import name 'ReportExport'`.
- [ ] **Step 3: Implement** the interfaces above.
  - In `archive.py`, add `exports.FOLDER` to what `_kept_out` and `_allowed` refuse, next to `NEVER_BACKED_UP`, as one tuple. Import the string rather than `exports`, to keep the backup module light.
  - `make_export` uses `exports.new_public_id()`, `exports.scope_fingerprint(scope_for(...))`, `ReportRequest().model_dump_json()` and `period_start=datetime(2026, 11, 18)`, and can be overridden by keyword.
  - In `test_org_erasure.py`'s `populate()`, add a ready `ReportExport` for `staff` through `make_export(db, staff, tenant, status="ready", file_name=uuid.uuid4().hex + ".xlsx")` (import `make_export` from `tests.report_helpers`), without writing a file. Task 9 writes the file and adds the clear-history assertions.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_exports.py tests/test_backup_dashboard.py tests/test_backup.py tests/test_models.py tests/test_org_erasure.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/models/report_export.py backend/models/__init__.py backend/models/tenant.py backend/database.py backend/services/reports/epoch.py backend/services/reports/exports.py backend/services/backup/archive.py tests/report_helpers.py tests/test_report_exports.py tests/test_backup_dashboard.py tests/test_org_erasure.py
  git commit -m "feat(reports): the background download record, its private folder and its owner check

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: Building a file with no request, in the requester's access now

**Files:**
- Modify: `backend/services/reports/render.py`
- Test: `tests/test_report_render.py`

**Interfaces:**
- Consumes:
  - Task 1's `report_context`, `scoped` and `REPORTS`.
  - Task 2's `stream`, `write_csv`, `write_xlsx` and `to_pdf(result, row_cap)`.
  - Task 3's `exports.scope_fingerprint`. `exports` imports `render` (Task 6), so `render_in` imports `scope_fingerprint` inside the function, with a comment naming the cycle.
  - `scope.resolve_scope`.
- Produces:
  - `RenderSpec`, a `@dataclass(frozen=True)` with `tenant_id: int`, `user_id: int`, `membership_id: int | None`, `report_key: str`, `template_id: int | None`, `request_json: str`, `fmt: Literal["pdf", "xlsx", "csv"]`, `row_cap: int`, `epoch: int`, `mask_forced: bool`, `fingerprint: str` (the row's, from the request) and, last, `needs_export: bool = True`. It is picklable: plain values only. `fingerprint` and `needs_export` are new to the design's "Shared names" list; the orchestrator adds them there. `needs_export` is always True for a download; Project 3 sets it False for a link-only recipient's row count, whose file is never sent.
  - `RenderOutcome`, a `@dataclass(frozen=True)` with `rows: int` and `truncated: bool`.
  - `class AccessChanged(Exception)`.
  - `row_cap_for(fmt) -> int` returns `exporters.PDF_ROW_LIMIT` for pdf and `exporters.EXPORT_ROW_LIMIT` otherwise, both read at call time.
  - `load_scope(db, *, tenant_id: int, user_id: int, membership_id: int | None, needs_export: bool = True) -> OrgScope`. It checks S2 in this order, and each failure raises `AccessChanged`:
    1. the user exists and `is_active`;
    2. the tenant exists and `is_active`;
    3. `resolve_scope(db, user, tenant_id)` doesn't raise `HTTPException`;
    4. `scope.membership_id == membership_id`;
    5. the scope holds `reports.view`, and `reports.export` when `needs_export` (`render_in` passes `spec.needs_export`).
  - `render_in(db, spec, out_path: Path) -> RenderOutcome`. Right after `load_scope`, it raises `AccessChanged` when `scope_fingerprint(scope) != spec.fingerprint`, so the file is always built in the access the download is later checked against (S1, S2, PDI-15). Nothing is written before that check.
  - `render_to_file(spec, out_path: Path) -> RenderOutcome` opens `SessionLocal()` (module global, so tests can patch it) and calls `render_in`. This is what the child process runs.

- [ ] **Step 1: Write the failing tests**, appended to `tests/test_report_render.py`. Add to its imports: `csv`, `io`, `os`, `stat`, `dataclasses`, `pytest`, `from sqlalchemy.orm import object_session, sessionmaker`, `Role` (to `backend.models`), `from backend.services import roles`, `from backend.services.reports import exports`, and `make_tenant` (to `tests.conftest`; `make_member` and `MemberRole` are already there).
  ```python
  def spec_of(user, tenant, fmt="csv", **request):
      """Call detail for `user` in `tenant`, with the fingerprint of their access now."""
      scope = scope_for(object_session(user), user, tenant)
      return render.RenderSpec(
          tenant_id=tenant.id, user_id=user.id, membership_id=scope.membership_id, report_key="call_detail",
          template_id=None, request_json=ReportRequest(**request).model_dump_json(), fmt=fmt,
          row_cap=render.row_cap_for(fmt), epoch=0, mask_forced=False, fingerprint=exports.scope_fingerprint(scope))
  ```
  Because the fingerprint is taken when `spec_of` runs, a test that changes access and then calls `spec_of` gets a spec for the changed access, as `claim_next` would make it.
  ```python
  def read_csv(path):
      return list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8-sig"))))

  def test_render_builds_in_the_requesters_access_now(db, tenant, tmp_path, monkeypatch):
      freeze(monkeypatch)
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
      report_call(db, tenant, department="billing", caller_id="+15550001111")
      report_call(db, tenant, department="support", caller_id="+15550002222")
      lead.memberships[0].departments = ["support"]  # narrowed before the build; spec_of fingerprints it as claimed
      db.commit()
      out = tmp_path / "f.csv"
      assert render.render_in(db, spec_of(lead, tenant), out) == render.RenderOutcome(rows=1, truncated=False)
      assert [r["Caller number"] for r in read_csv(out)] == ["+15550002222"]
      readers = Role(tenant_id=tenant.id, name="Report readers", caps=["reports.view", "reports.export"], is_builtin=False)
      db.add(readers); db.flush(); roles.assign(lead.memberships[0], readers); db.commit()
      render.render_in(db, spec_of(lead, tenant), out)
      assert "Summary" not in read_csv(out)[0]  # S1: no calls.view, no summaries

  @pytest.mark.parametrize("gone", ["account_off", "membership_off", "export_off", "organisation_off",
                                    "operator_off", "operator_organisation_off", "membership_replaced"])
  def test_render_refuses_when_the_account_organisation_or_capability_has_gone(db, tenant, super_admin, tmp_path, gone):
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      person = super_admin if gone.startswith("operator") else manager
      spec = spec_of(person, tenant)
      match gone:
          case "account_off": manager.is_active = False
          case "membership_off": manager.memberships[0].is_active = False
          case "export_off": manager.memberships[0].can_export = False
          case "organisation_off" | "operator_organisation_off": tenant.is_active = False
          case "operator_off": super_admin.is_active = False
          case "membership_replaced": spec = dataclasses.replace(spec, membership_id=spec.membership_id + 1000)
      db.commit()
      with pytest.raises(render.AccessChanged):
          render.render_in(db, spec, tmp_path / "f.csv")
      assert list(tmp_path.iterdir()) == []  # neither the file nor its .part

  def test_render_refuses_access_widened_after_the_claim(db, tenant, tmp_path, monkeypatch):
      freeze(monkeypatch)
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])
      report_call(db, tenant, department="billing")
      spec = spec_of(lead, tenant)  # the fingerprint the download will be checked against
      lead.memberships[0].departments = ["billing", "support"]; db.commit()  # widened after the claim
      with pytest.raises(render.AccessChanged):
          render.render_in(db, spec, tmp_path / "f.csv")
      assert list(tmp_path.iterdir()) == []

  def test_render_with_masking_forced_never_sorts_by_caller_number(db, tenant, owner, tmp_path, monkeypatch):
      freeze(monkeypatch)  # Project 3 relies on this path
      for minute, number in enumerate(["+15550000111", "+15550000222", "+15550000333"]):
          report_call(db, tenant, caller_id=number, started_at=datetime(2026, 11, 20, 9, minute))
      spec = dataclasses.replace(spec_of(owner, tenant, sort="caller_id", desc=False), mask_forced=True)
      render.render_in(db, spec, tmp_path / "f.csv")
      assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["•••333", "•••222", "•••111"]  # newest first

  def test_render_takes_the_organisation_from_the_job_not_the_saved_filters(db, tenant, owner, tmp_path, monkeypatch):
      freeze(monkeypatch)
      bluebay = make_tenant(db, "Bluebay", "bluebay")
      report_call(db, tenant, caller_id="+15550001111")
      report_call(db, bluebay, caller_id="+447700900123")
      spec = spec_of(owner, tenant, filters={"tenant_id": bluebay.id})
      render.render_in(db, spec, tmp_path / "f.csv")
      assert [r["Caller number"] for r in read_csv(tmp_path / "f.csv")] == ["+15550001111"]

  def test_render_masks_numbers_when_told_to(db, tenant, owner, tmp_path, monkeypatch):
      freeze(monkeypatch)
      report_call(db, tenant, caller_id="+15550001111")
      render.render_in(db, dataclasses.replace(spec_of(owner, tenant), mask_forced=True), tmp_path / "f.csv")
      assert read_csv(tmp_path / "f.csv")[0]["Caller number"] == "•••111"

  @pytest.mark.parametrize("fmt, writer", [("csv", "write_csv"), ("xlsx", "write_xlsx"), ("pdf", "to_pdf")])
  def test_render_writes_a_part_file_then_renames_it(db, tenant, owner, tmp_path, monkeypatch, fmt, writer):
      freeze(monkeypatch)
      report_call(db, tenant)
      out = tmp_path / f"f.{fmt}"

      def fail_halfway(*args, **kwargs):
          assert (tmp_path / f"f.{fmt}.part").exists() and not out.exists()
          raise OSError("disk full")
      monkeypatch.setattr(render.exporters, writer, fail_halfway)
      with pytest.raises(OSError):
          render.render_in(db, spec_of(owner, tenant, fmt), out)
      assert list(tmp_path.iterdir()) == []
      monkeypatch.undo(); freeze(monkeypatch)
      render.render_in(db, spec_of(owner, tenant, fmt), out)
      assert [p.name for p in tmp_path.iterdir()] == [f"f.{fmt}"]
      if os.name == "posix":
          assert stat.S_IMODE(out.stat().st_mode) == 0o600

  def test_render_to_file_opens_its_own_session(engine, db, tenant, owner, tmp_path, monkeypatch):
      freeze(monkeypatch)
      report_call(db, tenant)
      monkeypatch.setattr(render, "SessionLocal", sessionmaker(bind=engine))
      assert render.render_to_file(spec_of(owner, tenant), tmp_path / "f.csv").rows == 1

  def test_pdf_jobs_stop_at_the_pdf_cap_and_spreadsheets_at_100000():
      assert (render.row_cap_for("pdf"), render.row_cap_for("xlsx"), render.row_cap_for("csv")) == (5_000, 100_000, 100_000)
  ```
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_render.py`
  Expected: FAIL with `AttributeError: module 'backend.services.reports.render' has no attribute 'render_in'`.
- [ ] **Step 3: Implement `render_in`:**
  1. Call `load_scope(...)`, then compare `scope_fingerprint(scope)` with `spec.fingerprint` and raise `AccessChanged` on a difference.
  2. Look up `report = REPORTS[spec.report_key]`.
  3. `req = ReportRequest.model_validate_json(spec.request_json)`, with its filters replaced by `scoped(req.filters, scope)`, and `mask_numbers=True` when `spec.mask_forced`. Set the mask before building, so `resolve_sort` sees it.
  4. `ctx = dataclasses.replace(report_context(db, scope, for_export=True), row_cap=spec.row_cap, streamed=report.stream is not None)`.
  5. `result = report.build(db, scope, req, ctx)`, and `chunks = report.stream(db, scope, req, ctx)` when streamed, otherwise `[result.tables[0].rows]` (or `[]` when there are no tables).
  6. Write the file. For every format the `.part` file is opened once with `os.open(part, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0o600)`, as `backup.runner._keep_for_download` does, and wrapped with `os.fdopen(fd, "wb")`. No writer opens a path itself, so none follows a link or takes the umask's mode.
     - CSV: `write_csv` through `io.TextIOWrapper(raw, encoding="utf-8", newline="")`.
     - Excel: `write_xlsx(result, raw, chunks, spec.row_cap)`.
     - PDF: put the rows into `result.tables[0]` with `model_copy` (they are at most 5,000 because of the cap) and `raw.write(to_pdf(result, spec.row_cap))`.
  7. Count the rows as the chunks pass. `os.replace(part, out_path)`.
  8. On any exception, unlink the `.part` file and raise again.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_render.py tests/test_report_streaming.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/render.py tests/test_report_render.py
  git commit -m "feat(reports): build a report file away from a request, in the requester's access now

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: The render pool: one spawned child, ended on stop or after 30 minutes

**Files:**
- Create: `backend/services/reports/worker.py`
- Create: `tests/report_worker_targets.py`. These are targets the child can import, kept light.
- Test: `tests/test_report_worker.py` (new)

**Interfaces:**
- Consumes: Task 4's `RenderSpec`, `RenderOutcome` and `render_to_file`.
- Produces:
  - `RENDER_TIMEOUT = timedelta(minutes=30)`.
  - `class RenderTimeout(Exception)`, `class RenderCrashed(Exception)` and `class PoolStopped(Exception)`.
  - `class RenderPool`, with:
    - `__init__(self, target: Callable[[RenderSpec, Path], RenderOutcome] = render_to_file, *, timeout: float = RENDER_TIMEOUT.total_seconds())`;
    - `start()`, which makes `ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"), initializer=_child_started)`;
    - `stop()`, which is idempotent, terminates every child, joins each for up to 2 s (then kills it), and calls `shutdown(wait=False, cancel_futures=True)`;
    - `started: bool` and `processes() -> list[multiprocessing.Process]`;
    - `async run(spec, out_path) -> RenderOutcome`.
  - `render_pool = RenderPool()`, the module-level pool that `main.py` owns.
  - `_child_started()` runs `log_safety.configure(settings)`, then `os.nice(10)` where the platform has it, so live calls and the web process win the CPU.
  - `run` behaviour:
    - It raises `PoolStopped` when the pool isn't started.
    - It awaits `asyncio.wrap_future(executor.submit(target, spec, out_path))` under `asyncio.wait_for(..., timeout)`.
    - A timeout restarts the pool (stop, then start) and raises `RenderTimeout`.
    - `BrokenProcessPool` restarts the pool and raises `RenderCrashed`.
    - The target's own exceptions (for example `AccessChanged`) propagate unchanged.

- [ ] **Step 1: Write the failing tests.** In `tests/report_worker_targets.py`, add `def dispatch(spec, out_path)`, which branches on `spec.report_key`:
  - `"pid"` writes `f"{os.getpid()} {multiprocessing.get_start_method()}"` and returns `RenderOutcome(1, False)`;
  - `"slow"` writes `"started"` and then sleeps 60 s;
  - `"crash"` calls `os._exit(1)`.

  In `tests/test_report_worker.py`:
  ```python
  import asyncio, dataclasses, os, time
  import pytest

  import tests.report_worker_targets as targets
  from backend.services.reports.render import RenderOutcome, RenderSpec
  from backend.services.reports.worker import PoolStopped, RenderCrashed, RenderPool, RenderTimeout

  SPEC = RenderSpec(tenant_id=1, user_id=1, membership_id=None, report_key="pid", template_id=None,
                    request_json="{}", fmt="csv", row_cap=10, epoch=0, mask_forced=False, fingerprint="x")

  async def until(condition, seconds=30):
      for _ in range(int(seconds * 10)):
          if condition():
              return
          await asyncio.sleep(0.1)
      raise AssertionError("timed out")

  async def test_render_runs_in_a_spawned_child(tmp_path):
      pool = RenderPool(target=targets.dispatch); pool.start()
      try:
          assert await pool.run(SPEC, tmp_path / "f") == RenderOutcome(1, False)
      finally:
          pool.stop()
      pid, method = (tmp_path / "f").read_text().split()
      assert int(pid) != os.getpid() and method == "spawn"

  async def test_stop_ends_a_running_render_within_2_seconds(tmp_path):
      pool = RenderPool(target=targets.dispatch); pool.start()
      task = asyncio.create_task(pool.run(dataclasses.replace(SPEC, report_key="slow"), tmp_path / "f"))
      await until(lambda: (tmp_path / "f").exists())
      children, began = pool.processes(), time.monotonic()
      pool.stop()
      assert time.monotonic() - began < 2 and children and not any(p.is_alive() for p in children)
      with pytest.raises((RenderCrashed, asyncio.CancelledError, PoolStopped)):
          await task

  async def test_a_render_over_the_time_limit_is_ended_and_the_pool_starts_again(tmp_path):
      pool = RenderPool(target=targets.dispatch, timeout=8); pool.start()  # 8 s: the child's start-up fits inside it
      try:
          with pytest.raises(RenderTimeout):
              await pool.run(dataclasses.replace(SPEC, report_key="slow"), tmp_path / "slow")
          assert (await pool.run(SPEC, tmp_path / "f")).rows == 1
      finally:
          pool.stop()

  async def test_a_crashed_child_gives_a_fresh_pool(tmp_path):
      pool = RenderPool(target=targets.dispatch); pool.start()
      try:
          with pytest.raises(RenderCrashed):
              await pool.run(dataclasses.replace(SPEC, report_key="crash"), tmp_path / "x")
          assert (await pool.run(SPEC, tmp_path / "f")).rows == 1
      finally:
          pool.stop()

  async def test_a_pool_that_is_not_started_builds_nothing(tmp_path):
      with pytest.raises(PoolStopped):
          await RenderPool(target=targets.dispatch).run(SPEC, tmp_path / "f")
  ```
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_worker.py`
  Expected: FAIL with `ModuleNotFoundError: No module named 'backend.services.reports.worker'`.
- [ ] **Step 3: Implement** the interfaces.
  - Python 3.12 has no `ProcessPoolExecutor.terminate_workers()`, so `processes()` reads `executor._processes.values()`. Say so in a one-line comment.
  - Check that `packaging/launcher.py:913` still calls `multiprocessing.freeze_support()` first under `__main__`: a spawned child of the packaged app re-runs the exe through it. Also check that `scripts/install.sh:742` runs `python -m uvicorn`, whose `__main__` is guarded.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_worker.py`
  Expected: all pass, in under a minute.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/worker.py tests/report_worker_targets.py tests/test_report_worker.py
  git commit -m "feat(reports): render pool, one spawned child that stop and a time limit end

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: Asking for a download: small ones stay files, large ones become jobs

**Files:**
- Modify: `backend/services/reports/exports.py`
- Modify: `backend/schemas/reports.py`. Add `ExportOut` after `ExportRequest` (`:167-173`).
- Modify: `backend/routers/reports.py`, the `export_report` route (`:146-167` in 1.17.0)
- Modify: `backend/routers/report_templates.py` (Project 1's `POST /{template_id}/export`): the same decision, so a large template download is never built in the web process (S9, AV-1)
- Modify: `tests/report_helpers.py`. Add `audit_lines`.
- Test: `tests/test_report_downloads.py` (new)

**Interfaces:**
- Consumes:
  - Task 1's `count_rows`, `report_context`, `scoped` and `file_name`.
  - Task 3's model, `scope_fingerprint` and `new_public_id`.
  - Task 4's `row_cap_for`.
  - `audit.audit_filters`, `filters.scoped_filters` and `NO_DEPARTMENT` (Project 0), and `crypto.keyed_digest`.
- Produces, in `exports.py`:
  - `BACKGROUND_FROM = 5_000` and `ALL_ORGANISATIONS_MAX = 5_000`. Both are read at call time, so tests can patch them.
  - `MAX_PER_PERSON = 2`, `MAX_PER_ORGANISATION = 5`, `MAX_ON_SERVER = 20` and `KEEP_FOR = timedelta(hours=24)`.
  - The copy:
    ```python
    CHOOSE_ONE_ORGANISATION = "Choose one organisation for downloads over 5,000 rows"
    TOO_MANY_YOURS = f"You already have {MAX_PER_PERSON} downloads being prepared. Wait for one to finish."
    TOO_MANY_HERE = (f"This organisation already has {MAX_PER_ORGANISATION} downloads being prepared. "
                     "Try again in a few minutes.")
    TOO_MANY_SERVER = "Keevah is preparing as many downloads as it can. Try again in a few minutes."
    ```
  - `_active_counts(db, scope) -> tuple[int, int, int]`: active jobs for the person, the organisation and the server, in one query. The caps read it, and the race test slows it.
  - `pinned(req: ReportRequest, ctx: ReportContext) -> tuple[ReportRequest, datetime]` returns the request with a relative range changed to `range="custom"` and the resolved `date_from`/`date_to` (decision 2), and the period's UTC start.
  - `request_export(db, scope, report_key: str, req: ReportRequest, ctx: ReportContext, fmt: str, rows: int, *, request: Request | None, template_id: int | None = None) -> ReportExport` (`template_id` is stored on the row and in `RenderSpec`, and is part of the dedupe hash), in this order:
    1. pin the dates;
    2. `request_json = pinned.model_dump_json()` and `request_hash = keyed_digest("report-export", scope.tenant_id, scope.user.id, report_key, template_id, fmt, request_json)`;
    3. take the database's write lock: `db.commit()` (ends anything the request opened), then `db.connection().exec_driver_sql("BEGIN IMMEDIATE")`. Steps 4–8 run under it, so two different requests arriving together can't both pass a cap (S9). It is held for a few small statements only;
    4. return the existing active row with that hash (dedupe), committing to release the lock;
    5. enforce the caps in the order person, organisation, server, each answering 429 with its message after a rollback;
    6. insert the row with `mask_forced=False` (Project 3 sets it), and on an `IntegrityError` from `ux_report_exports_waiting`, roll back and return the row that won;
    7. audit `reports.export_requested` with `{report, format, rows, filters: audit_filters(scoped_filters(pinned.filters, scope, ctx.people_departments), known_people=frozenset(ctx.people_departments), known_departments=frozenset(ctx.department_labels) | {NO_DEPARTMENT})}`, exactly as Project 0's `export_report` records `reports.exported`;
    8. commit.
  - `export_out(export: ReportExport, now: datetime) -> ExportOut`. Its status is `"preparing"` for pending or running; `"expired"` for expired, or ready past `expires_at`; otherwise the row's status. Its `rows` is the row's `rows`, else `min(counted_rows, row_cap_for(fmt))`.
- Produces, in `schemas/reports.py`: `class ExportOut(BaseModel)` with `id: str` (the public id), `report: str`, `title: str`, `format: Literal["pdf", "xlsx", "csv"]`, `status: Literal["preparing", "ready", "failed", "expired"]`, `rows: int`, `truncated: bool`, `created_at: datetime`, `expires_at: datetime | None` and `error: str | None`.
- Produces: the route `POST /api/reports/{key}/export`. It keeps its guard and its per-person limit (`limit_per_user(_EXPORT, "report-export", ...)`, Project 0), then:
  1. `rows = count_rows(...)`.
  2. When `scope.tenant is None`, more than `ALL_ORGANISATIONS_MAX` rows answers 422 `CHOOSE_ONE_ORGANISATION`; anything else is the immediate path.
  3. Otherwise, rows `>= BACKGROUND_FROM` answers `JSONResponse(export_out(job, utcnow()).model_dump(mode="json"), status_code=202)`.
  4. Anything else is the immediate path, unchanged (a file, audited as `reports.exported`).
- Produces: the same four steps in Project 1's `POST /api/reports/templates/{template_id}/export`, after `visible_template`, its `limit_per_user` and `template_request`, with `request_export(..., template_id=template.id)`. Test: `test_a_large_template_download_becomes_a_background_job` (202, a `ReportExport` with the template's id, nothing built inline). The screen's 202 handling (Task 10) covers the template page's download menu too.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_downloads.py`:
  ```python
  import json, threading, time
  from datetime import date, datetime

  import pytest
  from fastapi import HTTPException
  from fastapi.testclient import TestClient
  from sqlalchemy import func, select, update
  from sqlalchemy.orm import Session

  from backend.database import Base, get_engine
  from backend.models import MemberRole, ReportExport, Tenant, User
  from backend.schemas.reports import ReportRequest
  from backend.services.reports import exports, render
  from backend.services.reports.registry import REPORTS
  from tests.conftest import authenticate, make_call_log, make_member, make_tenant
  from tests.report_helpers import audit_lines, freeze, make_export, scope_for

  CSRF = {"X-CSRF-Token": "test-csrf-token"}
  DAY = {"range": "custom", "date_from": "2026-10-20", "date_to": "2026-10-20"}

  @pytest.fixture
  def calls(db, tenant):
      return [make_call_log(db, tenant, caller_id=f"+1555000{n:04}") for n in range(3)]  # 20 Oct 2026, 09:30

  @pytest.fixture
  def small(monkeypatch):  # 2 rows or more go to the background
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 2)
      monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 2)

  def ask(client, key="call_detail", fmt="xlsx", filters=DAY, query=""):
      return client.post(f"/api/reports/{key}/export{query}", json={"filters": filters, "format": fmt}, headers=CSRF)

  lines = audit_lines  # from tests/report_helpers.py (this task adds it)

  def test_a_small_download_is_still_a_file(owner_client, db, calls, monkeypatch):
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 4)
      r = ask(owner_client, fmt="csv")
      assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0 and len(lines(db, "reports.exported")) == 1

  def test_a_large_download_becomes_a_background_job(owner_client, db, tenant, owner, calls, small):
      r = ask(owner_client, filters={**DAY, "caller_number": "+1555000", "caller_match": "starts_with"})
      assert r.status_code == 202
      body = r.json()
      assert (body["status"], body["rows"], body["report"], body["title"], body["format"]) == \
          ("preparing", 3, "call_detail", "Call detail", "xlsx")
      job = db.scalar(select(ReportExport))
      assert (job.public_id, job.tenant_id, job.user_id, job.membership_id, job.status, job.counted_rows) == (
          body["id"], tenant.id, owner.id, owner.memberships[0].id, "pending", 3)
      assert job.fingerprint == exports.scope_fingerprint(scope_for(db, owner, tenant))
      [line] = lines(db, "reports.export_requested")
      assert (line.target_type, line.target_id, line.details["report"], line.details["format"], line.details["rows"]) == \
          ("report_export", body["id"], "call_detail", "xlsx", 3)
      assert "+1555000" not in json.dumps(line.details)  # INJ-9: the filters go through audit_filters
      assert lines(db, "reports.exported") == []

  def test_a_background_job_keeps_the_dates_it_was_asked_for(owner_client, db, tenant, small, monkeypatch):
      freeze(monkeypatch)  # Tue 24 Nov 2026 08:00 UTC
      for minute in range(3):
          make_call_log(db, tenant, started_at=datetime(2026, 11, 24, 7, minute))
      assert ask(owner_client, filters={"range": "today"}).status_code == 202
      saved = ReportRequest.model_validate_json(db.scalar(select(ReportExport)).request_json)
      assert (saved.filters.range, saved.filters.date_from, saved.filters.date_to, saved.filters.tenant_id) == \
          ("custom", date(2026, 11, 24), date(2026, 11, 24), tenant.id)
      assert db.scalar(select(ReportExport.period_start)) == datetime(2026, 11, 24)

  def test_the_same_request_while_it_is_prepared_reuses_the_job(owner_client, db, calls, small):
      first, again = ask(owner_client).json(), ask(owner_client).json()
      assert first["id"] == again["id"] and len(lines(db, "reports.export_requested")) == 1
      assert ask(owner_client, fmt="csv").json()["id"] != first["id"]  # another format is another job

  def test_download_caps_per_person_organisation_and_server(app, db, tenant, owner, calls, small, monkeypatch):
      client = authenticate(TestClient(app), owner)
      assert ask(client, fmt="xlsx").status_code == ask(client, fmt="csv").status_code == 202
      r = ask(client, fmt="pdf")
      assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_YOURS)
      db.execute(update(ReportExport).values(status="ready")); db.commit()  # finished ones don't count
      for n in range(5):
          make_export(db, make_member(db, tenant, f"m{n}@test.com", MemberRole.manager), tenant)
      r = ask(client, fmt="pdf")
      assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_HERE)
      db.execute(update(ReportExport).values(status="failed")); db.commit()
      monkeypatch.setattr(exports, "MAX_ON_SERVER", 1)
      bluebay = make_tenant(db, "Bluebay", "bluebay")
      make_export(db, make_member(db, bluebay, "b@bluebay.test", MemberRole.manager), bluebay)
      r = ask(client, fmt="pdf")
      assert (r.status_code, r.json()["detail"]) == (429, exports.TOO_MANY_SERVER)

  def test_two_requests_at_once_cannot_pass_a_cap_together(tmp_path, monkeypatch):
      # A file database, a session per thread: the in-memory test engine shares one connection.
      engine = get_engine(f"sqlite:///{tmp_path / 'race.db'}"); Base.metadata.create_all(engine)
      with Session(engine) as setup:
          tenant = make_tenant(setup); owner = make_member(setup, tenant, "o@test.com", MemberRole.owner)
          ids = (tenant.id, owner.id)
      monkeypatch.setattr(exports, "MAX_PER_PERSON", 1)
      real_count = exports._active_counts  # the cap count, slowed so both requests would pass it unlocked

      def slow_count(*args, **kwargs):
          counts = real_count(*args, **kwargs); time.sleep(0.3); return counts
      monkeypatch.setattr(exports, "_active_counts", slow_count)
      answers = []

      def ask_for(fmt):
          with Session(engine) as db:
              scope = scope_for(db, db.get(User, ids[1]), db.get(Tenant, ids[0]))
              ctx = render.report_context(db, scope, for_export=True)
              try:
                  exports.request_export(db, scope, "call_detail", ReportRequest(), ctx, fmt, 5_000, request=None)
                  answers.append(202)
              except HTTPException as e:
                  answers.append(e.status_code)
      threads = [threading.Thread(target=ask_for, args=(fmt,)) for fmt in ("csv", "xlsx")]
      for t in threads: t.start()
      for t in threads: t.join()
      assert sorted(answers) == [202, 429]
      engine.dispose()

  def test_all_organisations_view_downloads_up_to_5000_rows_only(super_admin_client, db, tenant, calls, monkeypatch):
      monkeypatch.setattr(exports, "ALL_ORGANISATIONS_MAX", 3)
      monkeypatch.setattr(exports, "BACKGROUND_FROM", 1)
      assert ask(super_admin_client, fmt="csv").status_code == 200  # 3 rows: at the cap, a file
      make_call_log(db, tenant)
      r = ask(super_admin_client, fmt="csv")
      assert (r.status_code, r.json()["detail"]) == (422, "Choose one organisation for downloads over 5,000 rows")
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0

  def test_an_operator_on_one_organisation_gets_a_job_of_their_own(super_admin_client, db, tenant, super_admin, calls, small):
      assert ask(super_admin_client, query=f"?tenant_id={tenant.id}").status_code == 202
      job = db.scalar(select(ReportExport))
      assert (job.user_id, job.membership_id, job.tenant_id) == (super_admin.id, None, tenant.id)
  ```
  Add `audit_lines(db, action) -> list[AuditEvent]` (the audit lines with that action, oldest first) to `tests/report_helpers.py`. Later tasks use it too.
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_downloads.py`
  Expected: FAIL, because `test_a_large_download_becomes_a_background_job` gets 200 instead of 202.
- [ ] **Step 3: Implement** the interfaces. The audit line uses `audit_service.record_in(db, scope, "reports.export_requested", request=request, target_type="report_export", target_id=job.public_id, details=...)`.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_downloads.py tests/test_reports_router.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/exports.py backend/schemas/reports.py backend/routers/reports.py backend/routers/report_templates.py tests/report_helpers.py tests/test_report_downloads.py
  git commit -m "feat(reports): downloads of 5,000 rows or more become background jobs, with caps and dedupe

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: The Downloads list, with its own polling limit, and downloading a prepared file

**Files:**
- Modify: `backend/routers/reports.py`. Add two routes.
- Modify: `backend/services/reports/exports.py`. Add `list_own` and `ready_file`.
- Modify: `backend/middleware/rate_limit.py:40-61`. `DefaultRateLimitMiddleware` counts the poll route in its own per-address bucket.
- Modify: `tests/test_permission_matrix.py:267-270`. Add rows after the reports rows.
- Modify: `tests/conftest.py:647-682`. `world` gets the manager's running download.
- Modify: `tests/report_helpers.py`. Add `make_ready_export`.
- Test: `tests/test_report_downloads.py`

**Interfaces:**
- Consumes: Task 3's `own_export` and `file_path`, Task 6's `export_out` and `ExportOut`, and Task 1's `file_name`.
- Produces:
  - `GET /api/reports/exports` returns `list[ExportOut]`, the person's own 20 newest in this organisation. Its guard is `org_scope(Cap.REPORTS_VIEW)` (no all-organisations view). Its per-person limit is Project 0's helper, called first in the route: `limit_per_user(_POLL, "report-status", scope.user.id)`, with `POLL_LIMIT = "60/minute"` and `_POLL = parse(POLL_LIMIT)` beside `RUN_LIMIT`.
  - `GET /api/reports/exports/{export_id}/download` returns a `FileResponse(path, media_type=FORMATS[fmt][0], filename=file_name(report_key, created_at, fmt), headers={"Cache-Control": "private, no-store"})`, as the other personal-data downloads do (`backups.py:275`, `caller_data.py:168`). Its guard is `org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_EXPORT)`. It audits `reports.export_downloaded` and commits before it answers.
  - `exports.list_own(db, scope, limit: int = 20) -> list[ReportExport]` filters with Task 3's `owned_by(scope)` (tenant, user, and membership or IS NULL), newest `created_at` first.
  - `exports.ready_file(db, scope, export) -> Path`, checking in this order:
    - the organisation is switched off → 410 `ACCESS_CHANGED`;
    - pending or running → 409 `NOT_READY = "This download isn't ready yet"`;
    - failed → 409 `NOT_PREPARED = "This download couldn't be prepared"`;
    - expired, past `expires_at`, or the file missing → 410 `EXPIRED = "This download has expired. Download the report again."`. A missing file also marks the row expired and commits;
    - the fingerprint differs → 410 `ACCESS_CHANGED = "Your access has changed since this download was prepared"`.
  - `rate_limit.OWN_LIMITS: frozenset[tuple[str, str]] = frozenset({("GET", "/api/reports/exports")})`, `POLL_ADDRESS_LIMIT = "300/minute"` and `_poll_address = parse(POLL_ADDRESS_LIMIT)`. These routes have their own per-person limit, so the shared `DEFAULT_LIMIT` bucket leaves them alone. They are still counted per address, in their own bucket `("poll", client)`, before sign-in is checked: a request without a sign-in gets its 401 only after that count, so a flood of them is still limited (AV-4).

- [ ] **Step 1: Write the failing tests.** First add `make_ready_export` to `tests/report_helpers.py`. Tasks 8 and 9 use it too.
  ```python
  def make_ready_export(db, user, tenant, data=b"PK\x03\x04 a workbook", **overrides):
      job = make_export(db, user, tenant, **{"status": "ready", "file_name": uuid.uuid4().hex + ".xlsx", "rows": 3,
                        "created_at": utcnow() - timedelta(hours=1), "finished_at": utcnow(),
                        "expires_at": utcnow() + timedelta(hours=24), **overrides})
      exports.file_path(job).write_bytes(data)
      return job
  ```
  (`created_at` is an hour ago by default, so Task 9's sweep never forgets these rows as older than 7 days.)
  Then append to `tests/test_report_downloads.py`. Add to its imports: `from datetime import timedelta`, `from pathlib import Path`, `from limits import parse`, `from backend.database import utcnow`, `from backend.middleware import rate_limit`, `UserRole` (to `backend.models`), `add_membership` and `make_user` (to `tests.conftest`) and `make_ready_export` (to `tests.report_helpers`), with `ready = make_ready_export`:
  ```python
  def fetch(client, job):
      return client.get(f"/api/reports/exports/{job.public_id}/download")

  def test_the_downloads_list_shows_only_your_own_in_this_organisation(owner_client, db, tenant, owner):
      bluebay = make_tenant(db, "Bluebay", "bluebay"); add_membership(db, owner, bluebay, MemberRole.owner)
      waiting = make_export(db, owner, tenant, created_at=datetime(2026, 10, 20, 9, 0))
      done = ready(db, owner, tenant, request_hash="b")
      old = make_export(db, owner, tenant, status="ready", request_hash="c", expires_at=utcnow() - timedelta(minutes=1),
                        created_at=datetime(2026, 10, 19, 9, 0))
      make_export(db, make_member(db, tenant, "c@test.com", MemberRole.manager), tenant)  # a colleague's
      make_export(db, owner, bluebay)  # their own, in another organisation
      body = owner_client.get(f"/api/reports/exports?tenant_id={tenant.id}").json()
      assert [(e["id"], e["status"]) for e in body] == [
          (done.public_id, "ready"), (waiting.public_id, "preparing"), (old.public_id, "expired")]

  def test_one_operator_never_lists_anothers_downloads(app, db, tenant, super_admin):
      make_export(db, super_admin, tenant)  # membership_id None, like every operator's
      first = authenticate(TestClient(app), super_admin)
      second = authenticate(TestClient(app), make_user(db, "op2@example.com", UserRole.super_admin))
      assert len(first.get(f"/api/reports/exports?tenant_id={tenant.id}").json()) == 1
      assert second.get(f"/api/reports/exports?tenant_id={tenant.id}").json() == []  # EX-16

  def test_polling_downloads_skips_the_shared_address_limit(owner_client, monkeypatch):
      monkeypatch.setattr(rate_limit, "_default", parse("3/minute"))
      for _ in range(6):
          assert owner_client.get("/api/reports/exports").status_code == 200
      assert owner_client.get("/api/reports").status_code == 200  # the address's 3 are untouched

  def test_anonymous_polling_is_still_limited_per_address(app, monkeypatch):
      monkeypatch.setattr(rate_limit, "_poll_address", parse("3/minute"))
      anonymous = TestClient(app)
      assert [anonymous.get("/api/reports/exports").status_code for _ in range(4)] == [401, 401, 401, 429]

  def test_downloads_list_has_its_own_limit_per_person(app, owner, manager):
      mine, theirs = authenticate(TestClient(app), owner), authenticate(TestClient(app), manager)
      assert all(mine.get("/api/reports/exports").status_code == 200 for _ in range(60))
      assert mine.get("/api/reports/exports").status_code == 429
      assert theirs.get("/api/reports/exports").status_code == 200  # same address, another person

  def test_a_ready_download_is_served_from_disk_and_audited(owner_client, db, tenant, owner, monkeypatch):
      job = ready(db, owner, tenant, created_at=datetime(2026, 10, 20, 9, 30))
      monkeypatch.setattr(Path, "read_bytes", lambda self: pytest.fail("read into memory"))
      r = fetch(owner_client, job)
      assert r.status_code == 200 and r.content == b"PK\x03\x04 a workbook"
      assert r.headers["content-disposition"] == 'attachment; filename="call-detail-20261020-093000.xlsx"'
      assert r.headers["cache-control"] == "private, no-store"
      [line] = lines(db, "reports.export_downloaded")
      assert (line.target_id, line.details) == (job.public_id, {"report": "call_detail", "format": "xlsx", "rows": 3})

  def test_download_answers_404_to_anyone_else(app, db, tenant, owner, super_admin):
      job = ready(db, owner, tenant)
      colleague = authenticate(TestClient(app), make_member(db, tenant, "c@test.com", MemberRole.manager))
      operator = authenticate(TestClient(app), super_admin)
      assert fetch(colleague, job).status_code == 404
      assert operator.get(f"/api/reports/exports/{job.public_id}/download?tenant_id={tenant.id}").status_code == 404
      assert fetch(authenticate(TestClient(app), owner), job).status_code == 200

  def test_download_answers_410_once_access_has_changed(app, db, tenant):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
      job, client = ready(db, lead, tenant), authenticate(TestClient(app), lead)
      lead.memberships[0].departments = ["support", "billing"]; db.commit()
      assert fetch(client, job).status_code == 200  # the same departments in another order (Review Focus 4)
      lead.memberships[0].departments = ["support"]; db.commit()
      r = fetch(client, job)
      assert (r.status_code, r.json()["detail"]) == (410, "Your access has changed since this download was prepared")

  def test_an_operators_download_stops_when_the_organisation_is_switched_off(app, db, tenant, super_admin):
      job, client = ready(db, super_admin, tenant), authenticate(TestClient(app), super_admin)
      tenant.is_active = False; db.commit()
      assert client.get(f"/api/reports/exports/{job.public_id}/download?tenant_id={tenant.id}").status_code == 410

  def test_download_needs_reports_export_still(app, db, tenant):
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      job, client = ready(db, manager, tenant), authenticate(TestClient(app), manager)
      manager.memberships[0].can_export = False; db.commit()
      assert fetch(client, job).status_code == 403

  def test_download_of_an_unfinished_expired_or_missing_file(owner_client, db, tenant, owner):
      waiting = make_export(db, owner, tenant)
      failed = make_export(db, owner, tenant, status="failed", request_hash="f")
      lapsed = ready(db, owner, tenant, request_hash="l", expires_at=utcnow() - timedelta(seconds=1))
      gone = ready(db, owner, tenant, request_hash="g")
      exports.file_path(gone).unlink()
      answers = [fetch(owner_client, job) for job in (waiting, failed, lapsed, gone)]
      assert [(r.status_code, r.json()["detail"]) for r in answers] == [
          (409, "This download isn't ready yet"), (409, "This download couldn't be prepared"),
          (410, "This download has expired. Download the report again."),
          (410, "This download has expired. Download the report again.")]
      db.refresh(gone)
      assert gone.status == "expired"
  ```
  In `tests/test_permission_matrix.py`, after the `/api/reports/{key}/export` row:
  ```python
  # Only the person who asked (World: the manager's download, still being built: past the guard, 409).
  THE_REQUESTER = {"super_admin": HIDDEN, "owner": HIDDEN, "admin": HIDDEN, "manager": ALLOW, "receptionist": DENY,
                   "staff": DENY, "staff_limited": DENY,
                   "manager_no_export": DENY, "manager_limited": HIDDEN}  # Project 1's two people
  Row("GET", "/api/reports/exports", outsider(MANAGERS, HIDDEN)),  # reports.view: one's own downloads
  Row("GET", "/api/reports/exports/{export_id}/download", outsider(THE_REQUESTER, HIDDEN)),
  ```
  (`THE_REQUESTER` goes with the other access sets near line 45.) In `world` (`conftest.py`), after `people`, add a `ReportExport` for `people["manager"]` in Harbourline, status `"running"`, and `ids["export_id"] = its public_id`.
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_downloads.py tests/test_permission_matrix.py`
  Expected: FAIL. The new tests get 404 or 405 (no such routes), and `test_every_api_route_is_in_the_matrix` fails until the routes exist.
- [ ] **Step 3: Implement.**
  - In `DefaultRateLimitMiddleware.__call__`, when `(scope["method"], scope["path"]) in OWN_LIMITS`, hit `_poll_address` under `("poll", client)` instead of `_default` under `("default", client)`, with the same 429 answer. Read `_poll_address` and `_default` at call time, so tests can patch them.
  - Declare `GET /exports` before any `GET /{...}` route. There is none today, but say so in a comment.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_downloads.py tests/test_permission_matrix.py tests/test_rate_limit*.py`
  Expected: all pass, apart from the 2 known agent-office cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/routers/reports.py backend/services/reports/exports.py backend/middleware/rate_limit.py tests/report_helpers.py tests/test_report_downloads.py tests/test_permission_matrix.py tests/conftest.py
  git commit -m "feat(reports): Downloads list with a per-person poll limit, and the requester-only download

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 8: The worker: claim, check, build, compare the epoch, mark ready, email, recover

**Files:**
- Create: `backend/services/reports/export_jobs.py`
- Modify: `backend/main.py:64-98` (lifespan)
- Test: `tests/test_report_export_jobs.py` (new)

**Interfaces:**
- Consumes:
  - Task 3's `epoch` and `exports`; Task 4's `RenderSpec`, `RenderOutcome`, `AccessChanged`, `load_scope` and `row_cap_for`; Task 5's `RenderPool`, `RenderTimeout`, `RenderCrashed` and `render_pool`.
  - `email_service.resolve_smtp_config`, `is_encrypted`, `send_email_sync` and `clean_subject`, and `public_links.public_url`. `export_jobs` does `from backend.services import email_service, public_links` and makes every call through the module (`email_service.send_email_sync(...)`), so tests can patch `export_jobs.email_service.*`. `public_url` reads `settings.public_base_url` at call time already.
- Produces:
  - `IDLE_SECONDS = 2` and `MAX_ATTEMPTS = 2`.
  - The copy:
    ```python
    ACCESS_CHANGED_WAITING = "Your access changed before this download was ready."
    FAILED_ERROR = "This download couldn't be prepared. Try again."
    FAILED_TIMEOUT = "This download took too long to prepare. Narrow the filters and try again."
    FAILED_RESTART = "This download stopped when Keevah restarted. Try again."
    ```
  - `Claimed`, a `@dataclass(frozen=True)` with `export_id: int`, `public_id: str`, `spec: RenderSpec` and `out_path: Path`.
  - `claim_next(db) -> Claimed | None`. It takes the oldest pending row. When `load_scope` raises, or `scope_fingerprint(scope) != row.fingerprint`, it fails the row with `ACCESS_CHANGED_WAITING` (reason `"access_changed"`) and moves on. Otherwise it sets `status=running`, `attempts += 1`, `epoch=epoch.current(...)`, a new random `file_name` and `started_at`, commits, and returns the claim. The claim's spec carries `fingerprint=row.fingerprint`, which `render_in` compares again in the child.
  - `finish(db, claimed, outcome) -> bool`. One Core UPDATE sets `status=ready`, `rows`, `truncated`, `size_bytes`, `finished_at` and `expires_at = finished_at + KEEP_FOR`, `WHERE id = :id AND status = 'running' AND epoch = (SELECT report_epoch FROM tenants WHERE id = report_exports.tenant_id)`.
    - When the row matches, it audits `reports.export_ready` and returns True.
    - Otherwise it unlinks the file. If the row still exists and is running, it goes back to pending with `attempts -= 1`, because a rebuild isn't an attempt (decision 7). It returns False.
  - `fail(db, claimed, message: str, reason: str, *, retry: bool = False) -> None`. With `retry` and `attempts < MAX_ATTEMPTS`, the row goes back to pending. Otherwise it becomes failed with `error=message`, audits `reports.export_failed` with `reason`, and unlinks any `.part` file or file. A row that is gone means nothing to do.
  - `notify_ready(db, export_id) -> bool`, which emails the requester as below.
  - `async run_next(session_factory, pool) -> bool`.
  - `async work(session_factory, pool) -> None`: for ever, `if not await run_next(...): await asyncio.sleep(IDLE_SECONDS)`. A failed round is logged and never ends the loop.
  - `recover_interrupted(session_factory) -> int`. Running rows with `attempts < MAX_ATTEMPTS` go back to pending. The rest fail with `FAILED_RESTART` (reason `"interrupted"`).
  - Audit lines from the worker use `audit_service.record(db, action, tenant_id=row.tenant_id, actor=<requester User>, actor_role=None, target_type="report_export", target_id=row.public_id, details=...)`.
- The ready email, exactly. The title comes from `REPORTS[key].title`, the format name from `{"pdf": "PDF", "xlsx": "Excel", "csv": "CSV"}`, and the link is `public_url("/reports#downloads")`:
  ```python
  subject = clean_subject(f"[{tenant.name}] Your {title} download is ready")
  text = (f"Your {title} download for {tenant.name} ({fmt_name}, {rows:,} rows) is ready.\n\n"
          + (f"Open Downloads in Keevah to save it: {link}\n" if link else "Open Reports in Keevah and find it under Downloads.\n")
          + "It's kept for 24 hours.\n")
  # html: the same three sentences as <p>, every value through html.escape, the link as the only <a href>
  ```
  It is sent with `send_email_sync(config, user.email, subject, text, html)` and no attachments. Before anything else, it calls `load_scope(db, tenant_id=..., user_id=..., membership_id=...)` and compares `scope_fingerprint(scope)` with the row's fingerprint (S2: checked again at every send). It returns False, without sending, on `AccessChanged` or a different fingerprint (an organisation, account or membership switched off, `reports.export` lost, departments changed), when there is no config, or when `not is_encrypted(config)`.
- The order of `run_next`. The bookkeeping uses one `asyncio.to_thread` at a time, and none while `pool.run` is awaited:
  ```python
  if not pool.started: return False
  claimed = await asyncio.to_thread(_with_session, session_factory, claim_next)
  if claimed is None: return False
  try:
      outcome = await pool.run(claimed.spec, claimed.out_path)
  except AccessChanged:  await asyncio.to_thread(..., fail, claimed, ACCESS_CHANGED_WAITING, "access_changed")
  except RenderTimeout:  await asyncio.to_thread(..., fail, claimed, FAILED_TIMEOUT, "timeout")
  except RenderCrashed:  await asyncio.to_thread(..., fail, claimed, FAILED_RESTART, "crashed", retry=True)
  except Exception:      log.exception(...); await asyncio.to_thread(..., fail, claimed, FAILED_ERROR, "error")
  else:
      if await asyncio.to_thread(..., finish, claimed, outcome):
          await asyncio.to_thread(..., notify_ready, claimed.export_id)
  return True
  ```
  `CancelledError` (shutdown) propagates, and the row stays running for `recover_interrupted`.
- `main.py` wiring:
  - `from backend.services.reports import export_jobs` and `from backend.services.reports.worker import render_pool`.
  - Before the lifespan's `try`, set `exports_task = None`. Inside `if await scheduler.start():`, run `render_pool.start()`, then `export_jobs.recover_interrupted(SessionLocal)`, then `exports_task = asyncio.create_task(export_jobs.work(SessionLocal, render_pool))`.
  - In `finally`, after `await scheduler.stop()`: cancel `exports_task` and await it under `suppress(asyncio.CancelledError)`, then `render_pool.stop()`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_export_jobs.py`:
  ```python
  import asyncio, inspect, re
  from datetime import datetime, timedelta

  import pytest
  from fastapi.testclient import TestClient
  from sqlalchemy.orm import sessionmaker

  from backend.config import settings
  from backend.models import MemberRole
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services.email_service import SmtpConfig
  from backend.services.reports import epoch, export_jobs, exports
  from backend.services.reports.render import AccessChanged, RenderOutcome, RenderSpec
  from backend.services.reports.worker import RenderCrashed, RenderTimeout
  from backend.services.scheduler import Scheduler
  from tests.conftest import PUBLIC_BASE, make_member
  from tests.report_helpers import audit_lines as lines, make_export, make_ready_export

  @pytest.fixture
  def factory(engine):
      return sessionmaker(bind=engine, expire_on_commit=False)

  class FakePool:
      started = True
      def __init__(self, during=None, error=None):
          self.specs, self.during, self.error = [], during, error
      async def run(self, spec, out_path):
          self.specs.append(spec)
          if self.during: self.during()
          if self.error: raise self.error
          out_path.write_bytes(b"file")
          return RenderOutcome(rows=3, truncated=False)

  async def test_run_next_builds_the_oldest_waiting_job_and_marks_it_ready(factory, db, tenant, owner):
      first = make_export(db, owner, tenant, created_at=datetime(2026, 11, 1))
      second = make_export(db, owner, tenant, request_hash="2", created_at=datetime(2026, 11, 2))
      pool = FakePool()
      assert await export_jobs.run_next(factory, pool) is True
      db.expire_all()
      assert (first.status, first.rows, first.attempts, first.size_bytes) == ("ready", 3, 1, 4)
      assert first.expires_at == first.finished_at + timedelta(hours=24) and exports.file_path(first).is_file()
      assert pool.specs == [RenderSpec(tenant_id=tenant.id, user_id=owner.id, membership_id=owner.memberships[0].id,
                                       report_key="call_detail", template_id=None, request_json=first.request_json,
                                       fmt="xlsx", row_cap=100_000, epoch=0, mask_forced=False,
                                       fingerprint=first.fingerprint)]
      assert second.status == "pending"
      assert [l.target_id for l in lines(db, "reports.export_ready")] == [first.public_id]

  async def test_run_next_holds_no_thread_while_rendering(factory, db, tenant, owner, monkeypatch):
      make_export(db, owner, tenant)
      in_flight, seen, real = [0], [], asyncio.to_thread
      async def counting(fn, *a, **k):
          in_flight[0] += 1
          try: return await real(fn, *a, **k)
          finally: in_flight[0] -= 1
      monkeypatch.setattr(export_jobs.asyncio, "to_thread", counting)
      await export_jobs.run_next(factory, FakePool(during=lambda: seen.append(in_flight[0])))
      assert seen == [0] and inspect.iscoroutinefunction(export_jobs.run_next)

  async def test_an_erase_while_building_throws_the_file_away_and_builds_again(factory, db, tenant, owner):
      job = make_export(db, owner, tenant)
      def erase():
          with factory() as other:
              epoch.bump(other, tenant.id); other.commit()
      await export_jobs.run_next(factory, FakePool(during=erase))
      db.expire_all()
      assert (job.status, job.attempts) == ("pending", 0) and list(exports.exports_dir(tenant.id).iterdir()) == []
      await export_jobs.run_next(factory, FakePool())
      db.expire_all()
      assert job.status == "ready" and job.epoch == 1

  @pytest.mark.parametrize("change", ["narrowed", "organisation_off", "account_off"])
  async def test_a_job_whose_requester_lost_access_fails_before_it_is_built(factory, db, tenant, change):
      lead = make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["billing", "support"])
      job, pool = make_export(db, lead, tenant), FakePool()
      match change:
          case "narrowed": lead.memberships[0].departments = ["support"]
          case "organisation_off": tenant.is_active = False
          case "account_off": lead.is_active = False
      db.commit()
      await export_jobs.run_next(factory, pool)
      db.expire_all()
      assert (job.status, job.error, pool.specs) == ("failed", "Your access changed before this download was ready.", [])
      assert lines(db, "reports.export_failed")[0].details["reason"] == "access_changed"

  async def test_a_failed_render_says_so_in_plain_words(factory, db, tenant, owner):
      for n, (error, words) in enumerate(((ValueError("x"), export_jobs.FAILED_ERROR),
                                          (RenderTimeout(), export_jobs.FAILED_TIMEOUT),
                                          (AccessChanged(), export_jobs.ACCESS_CHANGED_WAITING))):
          job = make_export(db, owner, tenant, request_hash=str(n))
          await export_jobs.run_next(factory, FakePool(error=error))
          db.refresh(job)
          assert (job.status, job.error) == ("failed", words)
      crashed = make_export(db, owner, tenant, request_hash="c")
      await export_jobs.run_next(factory, FakePool(error=RenderCrashed()))
      db.refresh(crashed); assert (crashed.status, crashed.attempts) == ("pending", 1)  # retried once
      await export_jobs.run_next(factory, FakePool(error=RenderCrashed()))
      db.refresh(crashed); assert (crashed.status, crashed.error) == ("failed", export_jobs.FAILED_RESTART)

  def test_a_restart_retries_a_running_job_once_then_fails_it(factory, db, tenant, owner):
      job = make_export(db, owner, tenant, status="running", attempts=1)
      assert export_jobs.recover_interrupted(factory) == 1
      db.refresh(job); assert job.status == "pending"
      job.status, job.attempts = "running", 2; db.commit()
      export_jobs.recover_interrupted(factory)
      db.refresh(job)
      assert (job.status, job.error) == ("failed", "This download stopped when Keevah restarted. Try again.")

  def outbox(monkeypatch, *, tls: bool = True) -> list[tuple]:
      sent = []
      monkeypatch.setattr(export_jobs.email_service, "resolve_smtp_config",
                          lambda db, tenant=None: SmtpConfig("smtp.test", 587, None, None, "no-reply@test", tls))
      monkeypatch.setattr(export_jobs.email_service, "send_email_sync", lambda *args: sent.append(args) or (True, "sent"))
      return sent

  async def test_ready_email_is_a_sign_in_link_with_no_token_file_or_caller_data(factory, db, tenant, owner, monkeypatch):
      sent = outbox(monkeypatch)
      monkeypatch.setattr(settings, "public_base_url", PUBLIC_BASE)
      tenant.name = 'Acme <a href="//evil">x</a>\r\nBcc: x@evil.test'; db.commit()
      job = make_export(db, owner, tenant, request_json=ReportRequest(
          filters=ReportFilters(caller_number="+15550001111")).model_dump_json())
      await export_jobs.run_next(factory, FakePool())
      db.refresh(job)
      [(config, to, subject, text, html_body)] = sent  # five arguments: no attachments
      assert to == owner.email and "\r" not in subject and "\n" not in subject
      assert subject.endswith("Your Call detail download is ready")
      assert f"{PUBLIC_BASE}/reports#downloads" in text
      assert re.findall(r'href="([^"]+)"', html_body) == [f"{PUBLIC_BASE}/reports#downloads"]
      assert "Acme &lt;a href=" in html_body and '<a href="//evil">' not in html_body  # N2
      for secret in (job.public_id, job.file_name, "+15550001111", "0001111"):
          assert secret not in text and secret not in html_body

  async def test_no_ready_email_without_tls(factory, db, tenant, owner, monkeypatch):
      sent = outbox(monkeypatch, tls=False)  # port 587 without STARTTLS
      job = make_export(db, owner, tenant)
      await export_jobs.run_next(factory, FakePool())
      db.refresh(job)
      assert sent == [] and job.status == "ready"  # the list still shows it

  @pytest.mark.parametrize("change", ["organisation_off", "membership_off", "export_off"])
  def test_no_ready_email_once_access_has_gone(db, tenant, monkeypatch, change):
      sent = outbox(monkeypatch)
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      job = make_ready_export(db, manager, tenant)  # built; access changes before the email
      match change:
          case "organisation_off": tenant.is_active = False
          case "membership_off": manager.memberships[0].is_active = False
          case "export_off": manager.memberships[0].can_export = False
      db.commit()
      assert export_jobs.notify_ready(db, job.id) is False and sent == []

  async def test_the_ready_email_has_no_link_without_a_public_address(factory, db, tenant, owner, monkeypatch):
      sent = outbox(monkeypatch)
      monkeypatch.setattr(settings, "public_base_url", None)
      make_export(db, owner, tenant)
      await export_jobs.run_next(factory, FakePool())
      [(_, _, _, text, html_body)] = sent
      assert "href" not in html_body and "Open Reports in Keevah and find it under Downloads." in text

  class LifecyclePool:
      def __init__(self):
          self.started = self.stopped = False
      def start(self):
          self.started = True
      def stop(self):
          self.stopped = True

  @pytest.mark.parametrize("holds_lock", [True, False])
  def test_lifespan_starts_the_pool_and_worker_only_with_the_scheduler_lock(engine, tmp_path, monkeypatch, holds_lock):
      from backend import main  # as tests/test_alerts.py:926
      sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")
      async def start() -> bool:
          return holds_lock
      worked, pool = [], LifecyclePool()
      async def work(session_factory, p):
          worked.append(p)
      monkeypatch.setattr(sched, "start", start)
      monkeypatch.setattr(main, "scheduler", sched)
      monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine))
      monkeypatch.setattr(main, "render_pool", pool)
      monkeypatch.setattr(main.export_jobs, "work", work)
      with TestClient(main.create_app()):
          pass
      assert (pool.started, worked == [pool], pool.stopped) == (holds_lock, holds_lock, True)
  ```
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_export_jobs.py`
  Expected: FAIL with `ModuleNotFoundError: No module named 'backend.services.reports.export_jobs'`.
- [ ] **Step 3: Implement** the interfaces and the `main.py` wiring above.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_export_jobs.py tests/test_alerts.py::test_lifespan_registers_the_monitors tests/test_backup.py::test_lifespan_registers_backup_jobs tests/test_scheduler.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/export_jobs.py backend/main.py tests/test_report_export_jobs.py
  git commit -m "feat(reports): background download worker with epoch check, ready email and restart recovery

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: Nothing outlives an erase, retention, a member or a day

**Files:**
- Modify: `backend/services/reports/exports.py`. Add `expire_ready`, `forget_caller`, `clear_tenant` and `files_of_membership`.
- Modify: `backend/services/reports/export_jobs.py`. Add `sweep` and `jobs`.
- Modify: `backend/main.py:75-88`. Register `export_jobs.jobs(SessionLocal)` with the other jobs.
- Modify: `backend/services/org_erasure.py:56-81` (`clear_history`) and `:84-128` (`remove`)
- Modify: `backend/services/retention.py:26-49` (`purge_expired`)
- Modify: `backend/services/caller_data.py:531-538` (`erase`)
- Modify: `backend/services/memberships.py:405-417` (`remove_member`)
- Modify: `tests/test_org_erasure.py:118-211` (`populate`) and `:236-262` (the clear-history test)
- Test: `tests/test_report_export_cleanup.py` (new)

**Interfaces:**
- Consumes: Task 3's `epoch.bump`, `exports_dir`, `file_path`, `unlink_files` and `remove_tenant_exports`.
- Produces:
  - `exports.expire_ready(db, tenant_id, *, reason: Literal["time", "erased", "retention"], started_before: datetime | None = None, now: datetime | None = None) -> list[Path]`.
    - With `reason="time"` it marks ready rows past `expires_at`. With `reason="retention"` it marks ready rows whose `period_start < started_before`. With `reason="erased"` it marks every ready row of the organisation.
    - Each marked row becomes expired, with `file_name` kept so the sweep can find a file left behind, and is audited as `reports.export_expired` with that `reason`.
    - It doesn't commit. It returns the files to unlink after the commit.
  - `exports.forget_caller(db, tenant_id, is_theirs: Callable[[str | None], bool]) -> list[Path]` deletes every row, in any status, whose decrypted request has `filters.caller_number` that `is_theirs`. It returns their files.
  - `exports.clear_tenant(db, tenant_id) -> int` deletes the organisation's rows.
  - `exports.files_of_membership(db, membership_id) -> list[Path]`.
  - `export_jobs.KEEP_ROWS = timedelta(days=7)` and `export_jobs.ORPHAN_AGE = timedelta(hours=1)`.
  - `export_jobs.sweep(session_factory, now: datetime | None = None) -> None`. For each organisation it runs `expire_ready(reason="time")`, commits and unlinks. Then:
    - it deletes rows that aren't active and were created more than `KEEP_ROWS` ago;
    - it unlinks any file in an organisation's folder that no ready or running row names (a running row also owns its `.part` file) and whose mtime is older than `ORPHAN_AGE`;
    - it removes the folders of organisations that no longer exist.

    It never raises on `OSError`, including a Windows `PermissionError` for a file that is still being downloaded: such a file stays and is an orphan on a later run.
  - `export_jobs.jobs(session_factory) -> list[Job]` returns `[Job("report-exports-sweep", partial(sweep, session_factory), every=timedelta(hours=1))]`.
- The hooks. Each one runs in the transaction it describes, and its files are unlinked after the commit:
  - **`clear_history`**: before the audit line, `exports.clear_tenant(db, tenant_id)` and `epoch.bump(db, tenant_id)`. After the commit, `exports.remove_tenant_exports(tenant_id)`. The `erased` dict stays as it is.
  - **`remove`**: the tenant cascade takes the rows. After the commit, `exports.remove_tenant_exports(tenant_id)`.
  - **`purge_expired`**: in the `if count:` branch, `epoch.bump(db, tenant.id)`, then `paths = exports.expire_ready(db, tenant.id, reason="retention", started_before=now - timedelta(days=tenant.retention_days))` before that branch's commit, then `exports.unlink_files(paths)` after it.
  - **`caller_data.erase`**: after the finders, `epoch.bump(caller.db, caller.tenant.id)`, then `paths = exports.forget_caller(caller.db, caller.tenant.id, caller.is_theirs) + exports.expire_ready(caller.db, caller.tenant.id, reason="erased")`, then `caller.after_commit.append(partial(exports.unlink_files, paths))`. The returned counts don't change.
  - **`remove_member`**: before `db.delete(membership)`, `paths = exports.files_of_membership(db, membership.id)`. After `db.commit()`, `exports.unlink_files(paths)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_export_cleanup.py`. `make_ready_export` and `audit_lines` come from `tests/report_helpers.py` (Tasks 6 and 7).
  ```python
  import os, time
  from datetime import timedelta
  from pathlib import Path

  import pytest
  from fastapi.testclient import TestClient
  from sqlalchemy import func, select
  from sqlalchemy.orm import sessionmaker

  from backend.database import utcnow
  from backend.models import MemberRole, ReportExport
  from backend.schemas.reports import ReportFilters, ReportRequest
  from backend.services import caller_data, memberships, org_erasure, retention
  from backend.services.reports import epoch, export_jobs, exports
  from tests.conftest import authenticate, make_call_log, make_member
  from tests.report_helpers import audit_lines, make_export, make_ready_export, scope_for

  @pytest.fixture
  def factory(engine):
      return sessionmaker(bind=engine, expire_on_commit=False)

  def test_the_sweep_runs_hourly(factory):
      [job] = export_jobs.jobs(factory)
      assert (job.name, job.every) == ("report-exports-sweep", timedelta(hours=1))

  def test_the_hourly_sweep_expires_old_files_and_forgets_old_rows(factory, db, tenant, owner):
      lapsed = make_ready_export(db, owner, tenant, expires_at=utcnow() - timedelta(minutes=1))
      fresh = make_ready_export(db, owner, tenant, request_hash="f")
      ancient = make_export(db, owner, tenant, status="failed", request_hash="a", created_at=utcnow() - timedelta(days=8))
      folder = exports.exports_dir(tenant.id)
      orphan, new_orphan = folder / "orphan.xlsx", folder / "new.xlsx.part"
      orphan.write_bytes(b"x"); new_orphan.write_bytes(b"x")
      os.utime(orphan, (time.time() - 7200,) * 2)
      gone_org = exports.exports_dir(9999); (gone_org / "a.csv").write_bytes(b"x")  # no such organisation
      export_jobs.sweep(factory)
      db.expire_all()
      assert lapsed.status == "expired" and not exports.file_path(lapsed).exists()
      assert fresh.status == "ready" and exports.file_path(fresh).exists()
      assert db.get(ReportExport, ancient.id) is None
      assert not orphan.exists() and new_orphan.exists() and not gone_org.exists()
      assert [(l.target_id, l.details["reason"]) for l in audit_lines(db, "reports.export_expired")] == [(lapsed.public_id, "time")]

  def test_the_sweep_tolerates_a_file_it_cannot_delete_yet(factory, db, tenant, owner, monkeypatch):
      job = make_ready_export(db, owner, tenant, expires_at=utcnow() - timedelta(minutes=1))
      held, real = exports.file_path(job), os.unlink

      def unlink(path, *args, **kwargs):  # Windows: a file still being downloaded can't be deleted
          if Path(path) == held:
              raise PermissionError(13, "in use")
          return real(path, *args, **kwargs)
      monkeypatch.setattr(os, "unlink", unlink)
      export_jobs.sweep(factory)  # no exception
      db.expire_all(); assert job.status == "expired" and held.exists()
      monkeypatch.setattr(os, "unlink", real)
      os.utime(held, (time.time() - 7200,) * 2)
      export_jobs.sweep(factory)
      assert not held.exists()  # an orphan now: gone on the next run

  def test_clear_history_deletes_downloads_and_their_files(db, tenant, owner, super_admin):
      job = make_ready_export(db, owner, tenant)
      org_erasure.clear_history(db, tenant, super_admin)
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0
      assert not exports.file_path(job).exists() and epoch.current(db, tenant.id) == 1

  def test_removing_an_organisation_deletes_its_download_folder(db, tenant, owner, super_admin):
      make_ready_export(db, owner, tenant)
      folder = exports.exports_dir(tenant.id)
      tenant.is_active = False; db.commit()
      org_erasure.remove(db, tenant, super_admin)
      assert not folder.exists()

  def test_a_caller_erase_ends_ready_downloads_and_jobs_naming_the_number(app, db, tenant, owner):
      make_call_log(db, tenant, caller_id="+15550001111")
      done = make_ready_export(db, owner, tenant)
      naming = make_export(db, owner, tenant, request_hash="n", request_json=ReportRequest(
          filters=ReportFilters(caller_number="+1 555 000 1111")).model_dump_json())
      other = make_export(db, owner, tenant, request_hash="o")
      caller = caller_data.find_caller(db, tenant, "+15550001111")
      caller_data.erase(caller); db.commit()
      for step in caller.after_commit:
          step()
      db.expire_all()
      assert done.status == "expired" and not exports.file_path(done).exists()
      assert db.get(ReportExport, naming.id) is None and other.status == "pending"
      assert epoch.current(db, tenant.id) == 1
      r = authenticate(TestClient(app), owner).get(f"/api/reports/exports/{done.public_id}/download")
      assert r.status_code == 410

  def test_retention_ends_downloads_that_reach_past_the_cut_off(db, tenant, owner):
      tenant.retention_days = 30; db.commit()
      make_call_log(db, tenant, started_at=utcnow() - timedelta(days=40))
      reaching = make_ready_export(db, owner, tenant, period_start=utcnow() - timedelta(days=40))
      recent = make_ready_export(db, owner, tenant, request_hash="r", period_start=utcnow() - timedelta(days=10))
      retention.purge_expired(db)
      db.expire_all()
      assert reaching.status == "expired" and not exports.file_path(reaching).exists()
      assert recent.status == "ready" and epoch.current(db, tenant.id) == 1
      retention.purge_expired(db)  # nothing deleted: no bump
      assert epoch.current(db, tenant.id) == 1

  def test_removing_a_member_deletes_their_downloads_and_files(db, tenant, owner):
      manager = make_member(db, tenant, "m@test.com", MemberRole.manager)
      job = make_ready_export(db, manager, tenant)
      memberships.remove_member(db, scope_for(db, owner, tenant), manager.memberships[0])
      assert db.scalar(select(func.count()).select_from(ReportExport)) == 0 and not exports.file_path(job).exists()
  ```
  In `tests/test_org_erasure.py`, `populate()`'s ready `ReportExport` (Task 3) now has its file written through `exports.file_path(...)`, returned as `made["report_file"]`. The clear-history test adds `"report_exports"` to its "== 0" tuple and asserts `not made["report_file"].exists()`. The other organisation's file is checked to still be there in `test_clear_history_leaves_other_organisations_untouched`.
- [ ] **Step 2: Run them.** `$PYTEST tests/test_report_export_cleanup.py tests/test_org_erasure.py`
  Expected: FAIL with `AttributeError: module 'backend.services.reports.export_jobs' has no attribute 'sweep'`, and the clear-history test fails on `report_exports`.
- [ ] **Step 3: Implement** the interfaces and hooks above.
- [ ] **Step 4: Run them.** `$PYTEST tests/test_report_export_cleanup.py tests/test_org_erasure.py tests/test_retention.py tests/test_caller_data.py tests/test_members*.py tests/test_report_downloads.py`
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/exports.py backend/services/reports/export_jobs.py backend/main.py backend/services/org_erasure.py backend/services/retention.py backend/services/caller_data.py backend/services/memberships.py tests/test_report_export_cleanup.py tests/test_org_erasure.py
  git commit -m "feat(reports): downloads end with erasure, retention, a removed member and after a day

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 10: The screen hands a large download to Downloads; the audit log names the new actions

**Files:**
- Modify: `frontend/src/lib/api.ts:136-157`. File results carry `status`; add `getFile`.
- Modify: `frontend/src/features/reports/types.ts:149-156`. Add `ExportStatus` and `ExportJob`.
- Modify: `frontend/src/features/reports/api.ts`. Change `downloadReport`; add `reportKeys.exports` and `downloadExport`.
- Modify: `frontend/src/features/reports/DownloadMenu.tsx`
- Modify: `frontend/src/features/audit/describe.ts:42` and `:272-277`
- Test: `frontend/src/features/reports/api.test.ts`, `DownloadMenu.test.tsx`, `test-utils.ts` (`mockExport` gains a 202 option), and `frontend/src/features/audit/describe.test.ts`

**Interfaces:**
- Consumes: Task 6's 202 body (`ExportOut`) and Task 7's routes.
- Produces:
  - `request()` with `responseType: "file"` resolves to `{ blob, fileName, status }`, and `api.postForFile`'s type gains `status: number`.
  - `api.getFile(path, opts?: { query?: Query; timeoutMs?: number })` returns the same shape over GET.
  - `type ExportStatus = "preparing" | "ready" | "failed" | "expired"`.
  - `interface ExportJob { id: string; report: string; title: string; format: ExportFormat; status: ExportStatus; rows: number; truncated: boolean; created_at: string; expires_at: string | null; error: string | null }`.
  - `downloadReport(key, req): Promise<{ kind: "saved"; name: string } | { kind: "preparing"; job: ExportJob }>`. On 202 it parses `await blob.text()` as an `ExportJob` and saves nothing.
  - `reportKeys.exports = (tenantId: number | null) => ["reports", "exports", tenantId] as const`.
  - `downloadExport(job: ExportJob): Promise<string>` gets `/api/reports/exports/${job.id}/download` through `api.getFile` (with `EXPORT_TIMEOUT_MS`), saves it under the server's name, and returns the name.
  - DownloadMenu on `"preparing"`:
    - `toast.success("Preparing your download. Find it under Downloads on the Reports page.", { action: { label: "Open Downloads", onClick: () => navigate("/reports#downloads") } })`;
    - invalidates `["reports", "exports"]`.

    Errors (429, 422) stay `toast.error(errorMessage(error))`.
  - In describe.ts, the labels are:
    - `reports.export_requested` → "Asked for a report download"
    - `reports.export_ready` → "Report download ready"
    - `reports.export_downloaded` → "Downloaded a prepared report"
    - `reports.export_failed` → "Couldn't prepare a report download"
    - `reports.export_expired` → "A report download expired"

    All five share `reports.exported`'s summary ("Call detail as Excel, 12 rows").

- [ ] **Step 1: Write the failing tests.**
  - `api.test.ts`: change the existing test's expectations to `{ kind: "saved", name: ... }`, and add:
    ```ts
    it("downloadReport hands a large download to the background and saves nothing", async () => {
      const saved = stubSaving();
      mockExport({ preparing: makeExportJob({ id: "a".repeat(22), status: "preparing" }) });
      expect(await downloadReport("call_detail", { filters: DEFAULT_FILTERS, format: "xlsx", sort: null, desc: true }))
        .toEqual({ kind: "preparing", job: expect.objectContaining({ id: "a".repeat(22), status: "preparing" }) });
      expect(saved).toEqual([]);
    });
    ```
  - `DownloadMenu.test.tsx`:
    ```ts
    it("says a large download is being prepared and links to Downloads", async () => {
      const saved = stubSaving();
      mockExport({ preparing: makeExportJob() });
      const { user } = renderPage(<DownloadMenu reportKey="call_detail" filters={DEFAULT_FILTERS} />, { me: makeMe("manager") });
      await user.click(screen.getByRole("button", { name: "Download" }));
      await user.click(screen.getByRole("menuitem", { name: "Excel" }));
      expect(await screen.findByText("Preparing your download. Find it under Downloads on the Reports page.")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Open Downloads" })).toBeInTheDocument();
      expect(saved).toEqual([]);
      expect(screen.getByRole("button", { name: "Download" })).not.toHaveAttribute("aria-disabled", "true");
    });
    ```
  - `describe.test.ts`, in "report downloads":
    ```ts
    it("name the background download's steps", () => {
      expect(["requested", "ready", "downloaded", "failed", "expired"].map((s) => eventLabel(`reports.export_${s}`))).toEqual([
        "Asked for a report download", "Report download ready", "Downloaded a prepared report",
        "Couldn't prepare a report download", "A report download expired"]);
      expect(eventSummary(event("reports.export_ready", { report: "call_detail", format: "xlsx", rows: 12345 })))
        .toBe("Call detail as Excel, 12,345 rows");
    });
    ```
  - `test-utils.ts`: add `makeExportJob(overrides?)`. `mockExport({ preparing })` answers `HttpResponse.json(preparing, { status: 202 })`.
- [ ] **Step 2: Run them.** `cd frontend && npx vitest run src/features/reports/api.test.ts src/features/reports/DownloadMenu.test.tsx src/features/audit/describe.test.ts`
  Expected: FAIL, because `downloadReport` returns a string and the labels are missing.
- [ ] **Step 3: Implement** the interfaces.
- [ ] **Step 4: Run them.** The same vitest command, then `npx tsc -b --noEmit` and `npm run lint`.
  Expected: all pass, with no type or lint errors.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/lib/api.ts frontend/src/features/reports/types.ts frontend/src/features/reports/api.ts frontend/src/features/reports/DownloadMenu.tsx frontend/src/features/reports/api.test.ts frontend/src/features/reports/DownloadMenu.test.tsx frontend/src/features/reports/test-utils.ts frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts
  git commit -m "feat(reports): hand large downloads to Downloads; audit words for the new steps

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 11: The Downloads list on the Reports page, polling with back-off

**Files:**
- Create: `frontend/src/features/reports/DownloadsList.tsx`
- Modify: `frontend/src/features/reports/api.ts`. Add `downloadsQuery` and `nextPollMs`.
- Modify: `frontend/src/features/reports/ReportsPage.tsx:13-50`. Add the section after the report list.
- Test: `frontend/src/features/reports/DownloadsList.test.tsx` (new) and `ReportsPage.test.tsx`

**Interfaces:**
- Consumes: Task 10's `ExportJob`, `reportKeys.exports` and `downloadExport`, plus `StateWord` from `components/common/badges.tsx:91`, `formatDateTime` from `lib/format.ts:75`, and `useAuth()`.
- Produces:
  - `nextPollMs(polls: number): number` returns `Math.min(30_000, 2_000 * 2 ** polls)`.
  - `downloadsQuery(tenantId: number | null)` is `queryOptions` over `GET /api/reports/exports`, with:
    - `refetchInterval: (query) => preparing(query.state.data) ? nextPollMs(pollsSincePreparing(query)) : false`, where the poll count is the `dataUpdateCount` since the list last had nothing preparing, kept in the query's `meta`, or as a module map keyed by tenant;
    - `refetchIntervalInBackground: false`, so polling stops while the tab is hidden;
    - `refetchOnWindowFocus: true`.
  - `DownloadsList()` is a section with `id="downloads"`, heading "Downloads", and the description "Downloads of 5,000 rows or more are prepared here. Each is kept for 24 hours." It renders only when `me.active` is set and `can(me, "reports.export")`. The rows are a hairline `<ul aria-label="Downloads">` in the Backups list's grammar. Each row has:
    - the title and format ("Call detail · Excel");
    - beneath it: `"12,345 rows · asked for {formatDateTime(created_at)}"`, with ", stopped at the limit" when `truncated`;
    - on the right, a `StateWord`: Preparing… (progress), Ready (success), Failed (danger, with `error` beneath in Quiet Ink) or Expired (neutral);
    - for Ready, an outline "Download" button with a download icon. While it saves it shows a spinner and "Downloading…". Its error (`errorMessage`) sits under the row in a `role="alert"` line. There is no toast.
  - Empty: "Nothing here yet." Loading: two skeleton rows. A load error: the shared `ErrorState` with "Couldn't load your downloads".

- [ ] **Step 1: Write the failing tests** in `DownloadsList.test.tsx`:
  ```ts
  it("nextPollMs backs off from 2 to 30 seconds", () => {
    expect([0, 1, 2, 3, 4, 9].map(nextPollMs)).toEqual([2000, 4000, 8000, 16000, 30000, 30000]);
  });
  it("polls only while something is preparing, never in a hidden tab", () => {
    const options = downloadsQuery(7);
    expect(options.refetchIntervalInBackground).toBe(false);
    const asQuery = (data: ExportJob[]) => ({ state: { data, dataUpdateCount: 1 } }) as never;
    expect(typeof options.refetchInterval === "function" && options.refetchInterval(asQuery([makeExportJob({ status: "ready" })]))).toBe(false);
    expect(typeof options.refetchInterval === "function" && options.refetchInterval(asQuery([makeExportJob({ status: "preparing" })]))).toBeGreaterThanOrEqual(2000);
  });
  it("lists each download with its state as a dot and a word", async () => {
    mockDownloads([makeExportJob({ id: "r".repeat(22), status: "ready", rows: 12345 }),
      makeExportJob({ id: "p".repeat(22), status: "preparing" }),
      makeExportJob({ id: "f".repeat(22), status: "failed", error: "This download couldn't be prepared. Try again." }),
      makeExportJob({ id: "e".repeat(22), status: "expired" })]);
    renderPage(<DownloadsList />, { me: makeMe("manager") });
    const list = await screen.findByRole("list", { name: "Downloads" });
    expect(within(list).getAllByRole("listitem").map((li) => li.textContent)).toEqual([
      expect.stringMatching(/Call detail · Excel.*12,345 rows.*Ready/), expect.stringMatching(/Preparing…/),
      expect.stringMatching(/Failed.*This download couldn't be prepared\. Try again\./), expect.stringMatching(/Expired/)]);
    expect(within(list).getAllByRole("button", { name: "Download" })).toHaveLength(1);
  });
  it("saves a ready file, and says inline why it can't", async () => {
    const saved = stubSaving();
    mockDownloads([makeExportJob({ id: "r".repeat(22), status: "ready" })]);
    server.use(http.get("/api/reports/exports/:id/download", () =>
      new HttpResponse("PK", { headers: { "Content-Disposition": 'attachment; filename="call-detail-20261124-100500.xlsx"' } })));
    const { user } = renderPage(<DownloadsList />, { me: makeMe("manager") });
    await user.click(await screen.findByRole("button", { name: "Download" }));
    await waitFor(() => expect(saved).toEqual(["call-detail-20261124-100500.xlsx"]));
    server.use(http.get("/api/reports/exports/:id/download", () =>
      HttpResponse.json({ detail: "Your access has changed since this download was prepared" }, { status: 410 })));
    await user.click(screen.getByRole("button", { name: "Download" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Your access has changed since this download was prepared");
  });
  it("isn't shown to someone who can't download, nor to an operator on all organisations", () => {
    const asked = mockDownloads([]);
    renderPage(<DownloadsList />, { me: makeMe("manager", { active: { ...makeMe("manager").active!, capabilities: ["reports.view"] } }) });
    renderPage(<DownloadsList />, { me: makeMe("super_admin") });
    expect(screen.queryByRole("heading", { name: "Downloads" })).not.toBeInTheDocument();
    expect(asked).toEqual([]);
  });
  ```
  In `test-utils.ts`, add `mockDownloads(jobs: ExportJob[]): URLSearchParams[]`. It answers `GET /api/reports/exports` with `jobs` and returns the query of each request, as `mockCatalog` does. In `ReportsPage.test.tsx`, the first test keeps its four links, and also expects `screen.findByRole("heading", { name: "Downloads" })`. Mock the downloads route empty there.
- [ ] **Step 2: Run them.** `cd frontend && npx vitest run src/features/reports/DownloadsList.test.tsx src/features/reports/ReportsPage.test.tsx`
  Expected: FAIL with `Failed to resolve import "./DownloadsList"`.
- [ ] **Step 3: Implement** the interfaces. Read DESIGN.md's Backups page, Plain Words Rule and Knowledge page errors (`:219`, `:404-410`, `:422-430`) first. Rows collapse cleanly at 390px: the state and the button go beneath on phones.
- [ ] **Step 4: Run them.** The same vitest command, then `npx vitest run src/features/reports`, `npx tsc -b --noEmit` and `npm run lint`.
  Expected: all pass.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/DownloadsList.tsx frontend/src/features/reports/DownloadsList.test.tsx frontend/src/features/reports/api.ts frontend/src/features/reports/ReportsPage.tsx frontend/src/features/reports/ReportsPage.test.tsx frontend/src/features/reports/test-utils.ts
  git commit -m "feat(reports): Downloads list on the Reports page, polling with back-off

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 12: Docs: README, admin and settings, changelog

**Files:**
- Modify: `README.md:474`. Replace the Downloads bullet in "Reports".
- Modify: `docs/admin-and-settings.md:57`. Extend the Reports row, and add a short "Report downloads" paragraph near the reports permissions (`:510-511`).
- Modify: `CHANGELOG.md:7` (`[Unreleased]`)

**Interfaces:**
- Consumes: the exact values in Global Constraints.

- [ ] **Step 1: Write the text.**
  - **README**, the Downloads bullet, in plain words. It must say: 5,000 rows or more are prepared in the background and listed under **Downloads**; an email with a sign-in link when ready (only over an encrypted connection); only the person who asked can download it, while their access is unchanged, for 24 hours; background Excel and CSV stop at 100,000 rows and PDF at 5,000; the all-organisations view stops at 5,000 rows; every step is in the audit log.
  - **docs/admin-and-settings.md:**
    - The table row adds "background downloads of 5,000 rows or more, kept 24 hours".
    - The paragraph says the files are in `<data folder>/report-exports/<organisation id>/` (mode 700), are never in a backup, and are deleted by Clear history, Remove organisation, a caller erase, data retention and removing the member who asked.
    - It also gives the caps (2 per person, 5 per organisation, 20 on the server).
    - It notes that the work runs in one separate low-priority process, started by the process that runs the timed jobs.
  - **CHANGELOG `[Unreleased]`:**
    - Under `### Added`: "**Background downloads.** Report downloads of 5,000 rows or more are prepared in the background and listed under **Downloads** on the Reports page, with an email when they're ready…" (the same facts, in one paragraph).
    - Under `### Changed`: "Excel and CSV report downloads now go up to 100,000 rows (was 50,000)."
- [ ] **Step 2: Check.** Every number in the three files matches Global Constraints, which you can confirm with `grep -n "5,000\|100,000\|24 hours" README.md docs/admin-and-settings.md CHANGELOG.md`. There are no new permissions to document.
- [ ] **Step 3: Run the whole suite once.**
  - Backend: `$PYTEST tests`. Expected: everything passes but the 2 known agent-office permission-matrix cases.
  - Frontend: `cd frontend && npx vitest run && npx tsc -b --noEmit && npm run lint`. Expected: everything passes but WaitingAudio's "uploads only with the rights confirmation" on Node 24.
- [ ] **Step 4: Commit.**
  ```
  git add README.md docs/admin-and-settings.md CHANGELOG.md
  git commit -m "docs(reports): background downloads

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
