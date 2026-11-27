# Reports, the rest of #49: templates, background downloads, scheduled emails, more reports, and the builder

Follows [the phase 1 design](2026-11-24-reports-design.md), which shipped in 1.17.0. The owner asked for the remaining #49 work planned in the order proposed, "so we don't leave out security issues". So this design opens with the security model every project must follow, and each plan proves it with tests.

## Why
Managers want reports they can keep, share, receive without asking, and shape themselves, without exporting the call log to a spreadsheet. Each of those also moves call data further from where it is protected today: to colleagues with less access, to inboxes, into files on disk, and into report shapes nobody reviewed. The security rules below keep the data inside each person's own access.

## Projects and order
Each project ships on its own, with its own plan, branch and release.

| # | Project | Needs |
|---|---|---|
| 0 | **Security groundwork**: fix phase 1 weaknesses that the new work would make worse | — |
| 1 | **Saved templates and sharing** | 0 |
| 2 | **Background downloads** | 0 |
| 3 | **Scheduled emails** | 1, 2 |
| 4 | **More ready-made reports and filters** | 0 (its number-list filter and templates use 1) |
| 5 | **Build your own report** | 1, 2, 4's caller-number column |

**Out of all of them:** "receptionists see only calls they took or were put through to them". Receptionists can't open Reports today, and Keevah doesn't record which member took a call. It needs a call-log access change and a member-to-call link first, so it is a separate request. Also out, as in the issue: a drag-and-drop dashboard designer, AI-written insights, a live wallboard, recording links (#32), the organisation logo (#22) and the AI cost column.

## Security model (binding on every project)

**S1. Output runs in the viewer's own access.** A report is always built in the scope of the person who will see it: the viewer on screen, the requester of a background download, and **each recipient separately** for a scheduled email. Never the template author's or the schedule owner's. Every builder, new ones included, goes through `scoped_filters` and `call_service.in_scope`. Fields that need a capability (summaries and action items need `calls.view`) are dropped for anyone without it.

**S2. Access is checked again at every use.** At every run, send and download, the code calls `resolve_scope` again. Before that, it checks the account is switched on (`User.is_active`) and the organisation is switched on (`Tenant.is_active`), because a background job has no sign-in request to do that. A person who has left, been switched off, or lost a capability stops receiving and downloading at once.

**S3. One lookup per object, and 404 for anything not yours.**
- Each new object has one function that loads it: `visible_template`, `own_export`, `own_schedule`.
- The function filters by the organisation from the scope and by the person's right to see the object, and answers 404 otherwise.
- It filters by user id as well as membership id, because operators have no membership id.
- Ids in URLs are random 22-character tokens for downloads, and integers elsewhere, since every one of those reads is checked.

**S4. No sharing, scheduling or background work across all organisations.**
- An operator's all-organisations view can save **private** templates only.
- It can't share or schedule them, and can't download more than 5,000 rows. Over that, it answers "Choose one organisation for downloads over 5,000 rows".
- This keeps every saved or sent copy inside one organisation, where erasure, retention and the audit log can reach it.

**S5. Outputs are safe to open.**
- In CSV and Excel, every text value from a person or a caller is neutralised so it can't run as a formula. This covers column labels, titles, group and subtotal headings, sheet names and the truncation line. Numbers stay numbers.
- In the PDF, text is escaped before it reaches reportlab markup.
- In emails, every value is HTML-escaped, and the subject has CR, LF and other control characters stripped.
- File names are built from the report key and a timestamp only, never from a template name.
- Formats, layouts, page sizes and group-bys are fixed lists (enums), never free text. Builder fields come from a fixed catalogue, never raw SQL.

**S6. The audit log keeps an allowlist, never what was typed.**
- `_audit_filters` becomes an allowlist.
- A caller number is masked.
- A free-text search (name, company or reference) is recorded only as `{field: true}`.
- An uploaded number list is recorded as its count.
- Every new action is audited: templates saved, changed, shared, cloned and deleted; downloads requested, ready, downloaded, failed and expired; schedules created, changed, paused, deleted, sent (one line per recipient, with link or attachment) and skipped. Caller history viewed is audited with a `caller_ref` only.

**S7. Nothing outlives erasure, retention or a member.**
- New tables carry `tenant_id` with ON DELETE CASCADE, so clear history and remove organisation reach them.
- Files are deleted after the commit:
  - by clear history, remove organisation and a caller erase;
  - by an hourly sweep once they are 24 hours old;
  - by retention, for files older than the cut-off.
- A download that was being built while an erase ran is thrown away and built again. Each organisation has a `report_epoch` that every erase increases, and the job compares it before marking itself ready.
- Export files are never part of backups.
- Removing a member deletes their templates (shared ones too), their schedules, their recipient rows and their downloads.

**S8. Mail only goes encrypted, to members, without caller data in it.**
- Report emails are refused unless the email server uses TLS (`email_service.is_encrypted`).
- Recipients are chosen from the organisation's members only, stored by membership, and their address is read from their account at send time.
- The subject is `[Org] Template name – period`. The body holds the template name, the period, the row count and a sign-in link to the page in Keevah. There is never a token, a file link or caller data.
- Attachments go only to a member who holds `reports.export`, at an email domain the organisation allows. Masking is always on for attachments.
- The organisation's allowed domains start empty, so out of the box every schedule sends links.

**S9. Background work can't slow live calls.**
- Downloads and scheduled sends are built in one separate worker process (spawn, one at a time), owned by the process that holds the scheduler lock. They never run in the web process's threads.
- Rows are read in chunks of 1,000 and written to the file as they go.
- Polling for a download's status has its own per-person limit, apart from the shared per-IP limit.
- Caps hold everywhere: 2 active downloads per person, 5 per organisation and 20 across the server. Identical pending requests reuse the same job.
- SQLite gets a `busy_timeout`. Large backfills run as batched scheduler jobs, never at start-up.

**S10. Saved things fail closed.**
- A template naming a department that no longer exists refuses to run ("This template names a department that no longer exists"). It is never widened to all departments. Its schedule pauses.
- Removing a department removes it from template shares.
- A template edited by someone other than a schedule's owner pauses that schedule until the owner confirms it.

## Project 0: Security groundwork
These are fixes to phase 1 that the later projects depend on, each with a test:
- `scoped_filters` also narrows `people` to the viewer's departments' staff.
- In Put through, an attempt counts under its person only when that person's department is the viewer's. Anything else goes under "Other departments".
- Exporters follow S5:
  - the Excel cell type follows the value, not the column kind;
  - headers and titles are neutralised in Excel and CSV;
  - PDF text is escaped.
- `_audit_filters` becomes the S6 allowlist.
- `_sync_send_email` strips control characters from the subject. It builds the message inside its `try`, so a bad subject returns `(False, reason)`. It accepts attachments.
- SQLite gets `PRAGMA busy_timeout = 5000`.
- Running a report on screen is limited to 30 a minute per person, keyed by user rather than IP.
- Sorting by caller number is refused while numbers are masked, because the order would reveal them.

## Project 1: Saved templates and sharing
- **What a template is:** a ready-made report plus its filters, sort and display options, saved under a name (1–80 characters, no control characters). The filters are checked again through `ReportFilters` every time it is loaded, and `tenant_id` is never stored.
- **Who sees it:**
  - **Private** by default.
  - It can be **shared with roles** in the organisation, and with **departments**. Department means members limited to that department, plus every member who sees all departments.
  - The person running a shared template always gets their own access (S1).
- **Who can change it:**
  - The owner can edit, share and delete it.
  - Holders of **Share report templates** who see every department can also edit and delete shared templates.
  - Everyone else it is shared with can run it and **Clone** it. A clone is a private copy, without the caller-number filter.
- **What others see:** people other than the owner see the saved caller-number filter masked. They can't change a shared template's filters in place; they clone it instead.
- **Ready-made reports** can be cloned into a template.
- **Limits:** 100 templates per person per organisation, 500 per organisation, 20 shares per template, and filters of 16 KB or less.
- **New permissions:**

  | Permission | Owner | Admin | Manager |
  |---|---|---|---|
  | **Build and save reports** (`reports.build`) | ✓ | ✓ | ✓ |
  | **Share report templates** (`reports.share`) | ✓ | ✓ | — |
  | **Schedule reports** (`reports.schedule`) | ✓ | ✓ | ✓ |

  Turning off a member's "can export" switch also removes **Schedule reports**. Custom roles can be given any of these.
- **A limited sharer** can share only to departments within their own.
- **Screens:**
  - The Reports page lists **Ready-made**, **My templates** and **Shared with me**.
  - A template opens at `/reports/t/{id}`.
  - **Save as template** sits next to Print and Download.
  - Deleting follows the Danger zone pattern.

## Project 2: Background downloads
- **Size threshold:** a download of 5,000 rows or more (counted first) becomes a background job, and smaller ones stay immediate.
- **Row caps:** a background CSV or Excel stops at 100,000 rows, and a PDF at 5,000. Each says so in the file.
- **Screen:** a **Downloads** list on the Reports page shows the person's own jobs: preparing, ready, failed or expired, with the row count. It polls with back-off from 2 to 30 seconds, and stops while the tab is hidden.
- **Ready email:** when the file is ready, the requester gets an email if the server uses TLS. It is a sign-in link to the Downloads list, with no file and no token.
- **Downloading:**
  - Only the person who asked can download it.
  - They must still hold `reports.view` and `reports.export`.
  - Their access must match what it was when they asked: the same departments, `calls.view`, and the masking choice. Otherwise they get "Your access has changed since this download was prepared", with status 410.
  - Files expire after 24 hours.
- **Storage:**
  - Files live under `data_home()/report-exports/<tenant_id>/`, in folders only the app can read (mode 700).
  - Each file is written to a `.part` file and then renamed, under a random name.
  - It is served as a file, never read into memory.
- **Crash recovery:** a job that was running when the app stopped is retried once, then marked failed.

## Project 3: Scheduled emails
- **What it sends:** a schedule sends one saved template **daily, weekly or monthly** at a local time in the organisation's zone. Weekly takes a weekday. Monthly takes a day from 1 to 28.
- **Period:** the template's own relative date range, worked out for the run's intended time. Each run stores the days it covered, so a restart never sends the same period twice, and a long outage sends only the latest missed period once. Templates with a fixed custom range can't be scheduled.
- **Recipients:**
  - Up to 20 organisation members.
  - Adding anyone other than yourself needs **Share report templates**.
  - Each recipient gets the report built in their own access (S1).
  - A recipient who can't view reports is skipped, and the skip is audited.
- **Delivery:**
  - **Link** by default.
  - **Attachment** (PDF, Excel or CSV) only when the organisation has listed allowed email domains, and only for recipients who hold `reports.export` at one of those domains. Numbers are always masked in attachments.
  - An attachment over 10 MB becomes a link.
- **Pausing:**
  - A schedule pauses when its owner loses access to the template or to **Schedule reports**, or leaves.
  - It also pauses when its template names a department that no longer exists, or someone else edits the template.
  - It pauses after 3 failed runs in a row.
  - Each pause is audited, and shown on the schedule.
- **Limits:**
  - 20 schedules per organisation and 10 per person.
  - **Send now** is limited to 3 an hour per schedule.
- **Stopping as a recipient:** a recipient can stop receiving a report from **Reports emailed to me** on their account page.
- **New organisation setting:** **Allowed email domains for report attachments**, under Settings → Email summaries, for Owner and Admin. (System → Email is for operators only.) It starts empty.

## Project 4: More ready-made reports and filters
**Reports**
- **Peak hours.** Calls by weekday and hour.
- **Period summary.** Daily, weekly or monthly totals with change against the previous period. It reads calls only. Periods before the retention cut-off show as "Not kept", never as 0.
- **Spam and blocked.** Blocked and likely-spam calls in the viewer's access. The organisation's block-list entries show only to people with `calls.block`. Platform-wide entries never show.
- **Caller history.** Everything for one number:
  - It needs `calls.view` and is audited with a `caller_ref`.
  - Names, companies and summaries of callers who opted out are hidden.
- **Top and repeat callers.** It needs `calls.view` and is audited with a `caller_ref`.
- **Staff dial-out.** Outside calls staff made through Keeva, by person. People outside the viewer's departments show as "Other departments".

**Caller number column**
- A new `caller_e164` column holds the caller's number in one standard form, through `phone_numbers.e164` and the organisation's country code. Every report uses it, so repeat-caller counts agree everywhere.
- It is filled for old calls by a batched scheduler job that can resume. Reports that need it show "Preparing caller numbers…" until that job is done.

**Filters**
- **Caller name, company and reference:** contains, 2 to 100 characters, using the existing escaped search.
- **Wait during transfer:** a minimum and a maximum.
- **Time of day:** from and to, in the organisation's zone, correct across clock changes.
- **Caller number list:**
  - Pasted or uploaded, up to 5,000 numbers and 1 MB.
  - Matched exactly on `caller_e164`.
  - For one run only. It is never saved in a template or a schedule, and the audit log keeps only its count.

## Project 5: Build your own report
- **What it is:** a template of kind **Custom**. The person picks:
  - columns from a fixed field catalogue, up to 30, with their order and their labels (up to 60 characters each);
  - one group-by: date (hour, day, week or month), department, person, caller number or outcome, with subtotals and a total;
  - the sort;
  - the layout: **table**, **grouped summary**, or **chart and table**, with the chart switched on or off and drawn as bars or a line.
- **Page:** portrait or landscape, A4 or Letter.
- **Formats:** the date format (`24 Nov 2026`, `24/11/2026` or `2026-11-24`) and the duration format (`m:ss`, `h:mm:ss` or seconds).
- **The field catalogue:** each field declares its column, kind, whether it is encrypted, whether it can be masked, and the capability it needs.
  - Transcripts are not in the catalogue.
  - Summaries and action items need `calls.view`. A report that includes them stops at 5,000 rows.
- **How grouping works:**
  - Grouping runs in the database.
  - Grouping by caller groups on `caller_e164` and masks only when shown. It keeps the top 1,000 callers plus "Other".
  - Grouping by department or person follows S1, with "Other departments".
  - Subtotals add up to the total, with "No department" and "Unknown" groups included.
- **Where it shows:** the builder opens from **New report** and from **Edit** on a custom template. It renders on screen, in print, and in all three downloads.
- **No summary cards** in custom reports: DESIGN.md allows stat tiles only on the dashboard.

## Non-goals
- Receptionist own-calls access.
- A dashboard designer, AI insights, a wallboard.
- Recording links, the organisation logo and AI cost.
- Public or tokenised download links.
- Report emails to addresses that aren't members.
- Schedules and shares across all organisations.
- Encrypting export files at rest. They are app-only, expire within 24 hours, are erased with the organisation, and are never backed up.

## Anti-goals
- Anyone, in any output, seeing calls or fields their own access wouldn't show them in the call log.
- A file, email or saved filter that survives erasing the caller, clearing history, or removing the member or organisation.
- A background download or scheduled send that makes a live call wait for its settings.
- Report totals that don't match the call log for the same filters.

## Left to the builder
Exact copy beyond what is written here, following DESIGN.md. Column widths, chart drawing, and the shapes of internal helpers. Indexes beyond those named, where tests show a need.

## Decided without the owner (calls to check)
1. **Manager roles.** Manager gets **Build and save** and **Schedule**, but not **Share**.
2. **Shared templates** are deleted with their owner, not transferred.
3. **Attachments** need an allowed-domains list. Links only until one is set.
4. **Number lists** are never saved.
5. **Export files** are not encrypted on disk, as listed under non-goals.
6. **Existing email paths stay as they are.** Call summary and department-note emails still send without TLS when the server isn't encrypted. Changing that would stop those emails for organisations without TLS, so it is left for the owner to decide.

## Rulings made while planning (calls to check)
7. **Excel text** is made safe by storing it as a text cell, not by adding a leading apostrophe. CSV gets the apostrophe.
8. **Caller name, company and reference** filters are never saved in a template, like the number list.
9. **Top and repeat callers** is audited with its row count and filters, not one `caller_ref` per caller. Caller history keeps the `caller_ref`.
10. **Holders of Share report templates who see every department** may change a shared template's filters. People it is only shared with clone it instead.
11. **Custom reports can be run with View reports alone.** Build and save reports is needed for the builder and for saving. Grouping by caller needs `calls.view` and one organisation.
12. **A masked or out-of-scope sort** falls back to newest first and is never refused.
13. **Not owned by any plan, left as they are:**
   - A member's saved department list keeps the names of removed departments. That is deliberate in the members code, and their access is the same as before.
   - Emailing a call to a member doesn't check the recipient's departments. That is a separate fix to the call-email feature.

## Rulings made while building (calls to check)
Project 2 (background downloads) differs from the spec above in three places:
14. **The fingerprint leaves out masking.** The access fingerprint a download is tied to doesn't include the mask choice (decision 3), so changing it doesn't end a download.
15. **Clear history deletes jobs.** It removes background downloads (and their files) instead of rebuilding them (decision 6). That fails closed: nothing built before the clear can be served.
16. **Retention doesn't bump the erase marker.** `report_epoch` rises for Clear history and a caller erase only. A retention purge instead expires ready downloads whose dates reach into the purged days and unlinks their files, and marks running builds that reach them so they rebuild after the purge. Other downloads keep their 24 hours. This replaces the plan's rule that a purge which deleted calls raises `report_epoch`.
Project 3 (scheduled report emails) differs from the spec above in four places:
17. **Allowed attachment domains need full access (T19, amended).** Only Owners, Admins and operators can change them, as the spec says; holding the Email summaries permission (`settings.reception`) isn't enough, because widening the list lets report files leave the organisation. An earlier ruling allowed every holder of that permission and was withdrawn.
18. **The template run route takes a date-only override.** Anyone who can open a template may run it over other dates (`range`, `date_from`, `date_to`), so the email link's period applies for every recipient. Any other filter change still needs the right to manage the template. Dates never widen access: the scope still narrows the result.
19. **Sent audit lines hold ids only.** `reports.schedule_sent` names the recipient's membership id ("To a member (#5)"), never an email address, so an address doesn't outlive a removed member in the audit log.
20. **A pruned share doesn't pause a schedule at once.** Removing a department drops its shares, but the schedules aren't paused then; the run-time visibility check (`template_hidden`) catches it at the next send.

## Shared names across the plans
The six plans are written separately. These names are fixed, so later plans can rely on earlier ones.

**Project 0**
- `backend/services/reports/audit.py`: `audit_filters(filters: ReportFilters) -> dict` is the S6 allowlist. It replaces `_audit_filters` in the router.
- `backend/services/reports/exporters.py`: `neutralise(value: str) -> str` makes text formula-safe and drops control characters. `pdf_text(value: str) -> str` escapes text for reportlab markup.
- `backend/services/email_service.py`:
  - `Attachment(filename: str, content_type: str, path: Path)` is a frozen dataclass.
  - `send_email_sync(config, to_email, subject, text_content, html_content, attachments: list[Attachment] | None = None) -> tuple[bool, str]`.
  - `clean_subject(value: str) -> str`.
- `backend/services/reports/filters.py`: `scoped_filters(filters, scope, people_departments: dict[str, str | None])` also narrows `people`. `NOBODY` stands for "none of the people asked for are in your departments", and `in_view(department, scope)` says whether a department is the viewer's.
- `backend/middleware/rate_limit.py`: `limit_per_user(name, rate)`, keyed on `(name, str(user_id))`.

**Project 1**
- Models in `backend/models/report_template.py`:
  - `ReportTemplate`, with columns `id`, `tenant_id` (FK CASCADE, null only for an operator's all-organisations template), `owner_user_id` (FK users CASCADE), `owner_membership_id` (FK memberships CASCADE, null for operators), `name`, `report_key`, `filters` (JSON), `sort`, `desc`, `version`, `created_at` and `updated_at`.
  - `ReportTemplateShare`, with columns `id`, `template_id` (FK CASCADE), `role_id` (FK roles CASCADE, nullable) and `department` (nullable). Exactly one of `role_id` and `department` is set.
- `backend/services/reports/templates.py`:
  - `visible_template(db, scope, template_id) -> ReportTemplate`. It answers 404 when the template isn't visible.
  - `can_manage(scope, template) -> bool`.
  - `template_request(db, scope, template, page, sort, desc) -> ReportRequest`. It raises `MissingDepartment` (S10).
  - `prune_department_shares(db, tenant_id, kept: set[str]) -> int`.
- Refusals: `TemplateRefused`, with the subclasses `MissingDepartment`, `Unreadable` and `OutsideDepartments`.
- Capabilities: `Cap.REPORTS_BUILD = "reports.build"` and `Cap.REPORTS_SHARE = "reports.share"`.

**Project 2**
- `backend/services/reports/render.py`:
  - `report_context(db, scope, *, for_export) -> ReportContext` (moved from the router).
  - `RenderSpec`, a frozen, picklable dataclass: `tenant_id`, `user_id`, `membership_id`, `report_key`, `template_id | None`, `request_json`, `fmt`, `row_cap`, `epoch`, `mask_forced`, `fingerprint`, `needs_export: bool = True`. Also `row_cap_for(...)` and `file_name(...)`.
  - `render_to_file(spec, out_path) -> RenderOutcome(rows: int, truncated: bool)`. It runs inside the worker process, where it rebuilds the scope itself (S2).
- `backend/services/reports/worker.py`: `RenderPool`, with `start()`, `stop()` and `async run(spec, out_path) -> RenderOutcome`. It uses a spawn-context `ProcessPoolExecutor(max_workers=1)`. The shared instance is `worker.render_pool`.
- `backend/models/report_export.py`: `ReportExport`. Its `public_id` is a 22-character random token.
- `backend/services/reports/exports.py`:
  - `own_export(db, scope, public_id)`.
  - `scope_fingerprint(scope) -> str`.
  - `exports_dir(tenant_id) -> Path`.
  - `remove_tenant_exports(tenant_id)`.
- `backend/services/reports/epoch.py` with `bump(db, tenant_id)`, and a new column `Tenant.report_epoch` (int, default 0).

**Project 3**
- Models in `backend/models/report_schedule.py`: `ReportSchedule`, `ReportScheduleRecipient` (`membership_id` FK CASCADE) and `ReportScheduleRun`, which has a unique `(schedule_id, period_first_day)`.
- `backend/services/reports/schedules.py`:
  - `own_schedule(db, scope, schedule_id)`.
  - `next_run(schedule, tenant, after) -> datetime`.
  - `async dispatch_due(now)`.
- `Cap.REPORTS_SCHEDULE = "reports.schedule"`.
- `Tenant.report_attachment_domains`, a JSON list.
- Pause reasons include `unreadable` (the saved template no longer validates), which Project 5 reuses.

**Project 4**
- `CallLog.caller_e164`, with an index `(tenant_id, caller_e164)`.
- `backend/services/caller_numbers.py`:
  - `normalise(caller_id, country_code) -> str | None`.
  - `backfill_batch(db, limit=500) -> bool`, which returns True when finished.
  - `ready(db) -> bool`.
- In `registry`: `waits`, `runnable`, `check`, `PREPARING` and `ONE_ORGANISATION`.
- New `ReportFilters` fields: `caller_name`, `caller_company`, `caller_reference`, `min_wait_seconds`, `max_wait_seconds`, `time_from`, `time_to` (`"HH:MM"`) and `number_list` (never saved).

**Project 5**
- `report_key = "custom"`.
- A new column `ReportTemplate.definition` (JSON).
- `backend/schemas/report_builder.py`: `CustomDefinition`.
- `backend/services/reports/fields.py`: `FIELDS: dict[str, Field]`.
- `backend/services/reports/custom.py`: `build_custom`.
