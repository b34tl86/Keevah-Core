# Reports, project 3: scheduled emails — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A person with **Schedule reports** can have a saved template emailed daily, weekly or monthly to members of the organisation. Each recipient's copy is built in their own access and sent as a sign-in link, or as a masked attachment where the organisation allows it. A recipient can stop it from My account.

**Architecture:**
- Three new tables: `report_schedules`, `report_schedule_recipients` and `report_schedule_runs`. Each carries `tenant_id` with ON DELETE CASCADE.
- One dispatcher job runs every 30 seconds, in the process that holds the scheduler lock. It claims due schedules with a conditional UPDATE and re-checks the owner. It writes one run row per period, made unique by `(schedule_id, period_first_day)`. Then it re-checks each recipient, renders their copy through Project 2's `RenderPool` (a spawned process), and sends on a 2-thread mail executor of its own.
- Owners manage schedules at `/api/report-schedules`. Recipients see their own rows at `/auth/report-emails`.

**Tech Stack:** FastAPI, SQLAlchemy on SQLite, Pydantic; the in-house `Scheduler` (`backend/services/scheduler.py`); `zoneinfo`; React 19, TanStack Query, react-hook-form with zod, Tailwind 4.

**Spec:** [docs/superpowers/specs/2026-11-26-reports-phase2-design.md](../specs/2026-11-26-reports-phase2-design.md) (section "Project 3", Security model S1–S10, "Shared names across the plans").

**Depends on (merged first):** Project 0 (`audit_filters`, `send_email_sync(..., attachments)`, `Attachment`, `clean_subject`, `busy_timeout`), Project 1 (`ReportTemplate`, `ReportTemplateShare`, `visible_template`, `template_request`, `MissingDepartment` and the other `TemplateRefused` refusals (`Unreadable`, `OutsideDepartments`; Project 1 Ruling 10), `Cap.REPORTS_SHARE`, the `/reports/t/:id` page), Project 2 (`RenderSpec` with its `fingerprint` and `needs_export`, `render_to_file`, `RenderPool`, `exports.scope_fingerprint`, `exports_dir`, `epoch.bump`, `Tenant.report_epoch`). This plan uses their shared names exactly.

**Two Project 2 names this plan uses that the design's shared-names list doesn't have yet.** Both come from `docs/superpowers/plans/2026-11-26-reports-p2-background-downloads.md`, and belong in the design's "Shared names / Project 2":
- `backend/services/reports/worker.py`: `render_pool`, the module-level `RenderPool` that the lifespan starts only in the process holding the scheduler lock, with `started: bool` (P2 Task 5).
- `backend/services/reports/render.py`: `row_cap_for(fmt) -> int`, 5,000 for PDF and 100,000 otherwise, read at call time (P2 Task 4).

**On purpose, unlike the design:** the design puts **Allowed email domains for report attachments** "under System → Email, for Owner and Admin". That page (`/settings/email`, the email server) is for operators only (`settings-search/index.ts:40`), so Owners and Admins couldn't reach it. The setting goes on Settings → Email summaries instead, limited to Owners, Admins and operators (Task 10).

## Global Constraints

- **Database:** SQLite, with no Alembic.
  - New tables come from the models through `Base.metadata.create_all` (`backend/main.py:65`).
  - New columns on existing tables go through `_ensure_column` (`backend/database.py:221`), called from `run_migrations` (`:49`). Indexes use `CREATE INDEX IF NOT EXISTS`.
  - Nothing new runs in the lifespan except registering the job (S9).
- **Tenant data:** every new table has `tenant_id` with `ForeignKey("tenants.id", ondelete="CASCADE")`. `tests/test_org_erasure.py` finds them by itself (`_tenant_tables`, line 88), and its `populate()` must give each one a row.
- **Times:** stored as naive UTC (`utcnow()`). A schedule's `at` is "HH:MM" in `Tenant.time_zone`. Weekly takes `weekday` 0–6 (Monday is 0). Monthly takes `monthday` 1–28.
- **Limits:**

  | Limit | Value |
  |---|---|
  | Schedules per organisation | 20 (`MAX_PER_ORG`) |
  | Schedules per person | 10 (`MAX_PER_OWNER`) |
  | Recipients per schedule | 20 (`MAX_RECIPIENTS`) |
  | Send now | 3 an hour per schedule (`SEND_NOW_PER_HOUR`), and 10 an hour per owner across all their schedules (`SEND_NOW_PER_OWNER_HOUR`) |
  | Failed runs in a row before pausing | 3 (`PAUSE_AFTER_FAILURES`) |
  | Largest attachment | 10 MB (`ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024`) |
  | Dispatcher interval | 30 seconds (`DISPATCH_EVERY`) |
  | Mail threads | 2 (`_MAIL_POOL`) |

- **Every check runs at every use:**
  - Owner: `User.is_active` first; then, for an operator, `is_super_admin`; then `resolve_scope`; then the caps (`reports.view`, `reports.schedule`, `reports.export` in attachment mode, and `reports.share` while anyone else is a recipient); then the template.
  - Recipient: the membership is switched on and accepted and belongs to the schedule's organisation, `User.is_active`, `resolve_scope` (for that same membership), `reports.view`, then `visible_template` in their own scope.
  - `Tenant.is_active` comes before all of these.
- **Email (S8):**
  - Mail is refused unless `email_service.is_encrypted(config)`.
  - The subject is `clean_subject(f"[{org}] {template} – {period label}")`, with an en dash.
  - The body holds the template name, the period, the row count, the link, and the owner's name with the way to stop. Every value is `html.escape`d in the HTML part.
  - Never a token, a file link or caller data.
  - Links come only from `public_url` (`backend/services/public_links.py:5`).
  - Attachment file names are `f"{report_key.replace('_', '-')}-{intended:%Y%m%d-%H%M%S}.{fmt}"`.
- **Pause reasons, exactly:** `by_owner`, `owner_access`, `template_hidden`, `template_changed`, `missing_department`, `unreadable`, `range`, `failures` and `no_recipients`.
- **Recipient skip reasons:** `inactive`, `no_access`, `no_reports_view`, `template_not_shared`, `erased_during_build` and `send_failed`.
- **Run reasons** (on a run row, and on its `_skipped` or `_failed` line): `organisation_off` (skipped), `no_server`, `no_tls` and `interrupted` (failed).
- **Downgrades from attachment to link:** `no_export`, `domain` and `too_large`.
- **Audit actions:** `reports.schedule_created`, `_changed`, `_paused`, `_resumed`, `_deleted`, `_send_requested`, `_sent` (one line per recipient), `_skipped`, `_failed` and `_unsubscribed`.
  - Filters are recorded only through `audit_filters()` (Project 0).
  - Lines written by the dispatcher use the owner's account with `actor_role="schedule"`. They never use a recipient's.
- **Tests:**
  - Backend: `docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <tests>"`. Where `tests/test_frontend_role_caps.py` runs, add `&& mkdir -p /app/frontend/src/lib && cp /src/frontend/src/lib/role-caps.json /app/frontend/src/lib/` before `cd /app`.
  - Frontend, with Node 24 at `/c/Users/nrivera/tools/node`: `cd frontend && npx vitest run <file>`, `npx tsc -b --noEmit`, `npm run lint`.
  - Known unrelated failures: 2 agent-office permission-matrix cases on the backend, and WaitingAudio "uploads only with the rights confirmation" on Node 24.
- **Wiring for every new piece:**
  - Every new `/api` route gets a `Row` in `tests/test_permission_matrix.py`.
  - The new Cap goes in `CAP_INFO`, `frontend/src/lib/role-caps.json`, the `capabilities.ts` union and the `capabilities.test.ts` counts.
  - New audit actions get labels in `frontend/src/features/audit/describe.ts`.
- **Copy:** plain words in sentence case, following DESIGN.md:
  - Segmented choice (line 324), Danger zone (line 415) and the Plain Words Rule (a dot plus a word).
  - Errors sit inline, with no toast for them.
- **Commits** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Stage explicit files only. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/` or `docs/research/`.

## Review Focus

1. **The organisation changes its time zone after schedules exist.** Each active schedule's next send moves to the same local time in the new zone. It is never left at the old zone's UTC instant (Task 9: `test_time_zone_change_moves_next_runs`).
2. **Allowed domains typed loosely, and recipient addresses in mixed case.** `" @Example.COM "` is stored as `example.com`. `Ann@EXAMPLE.com` matches it, but `ann@mail.example.com` doesn't (Task 10: `test_domains_are_tidied`; Task 8: `test_attachment_domain_match_is_exact_and_case_insensitive`).
3. **Every recipient is skipped in a run** (they all lost `reports.view`). The run is "skipped", not "failed". `consecutive_failures` stays where it was, and the schedule doesn't pause for failures (Task 8: `test_all_recipients_skipped_is_not_a_failure`).
4. **Send now clicked twice before the dispatcher picks it up.** One send goes out. The second click answers 202 and doesn't use up another of the 3 an hour (Task 5: `test_send_now_twice_queues_one_send`).
5. **The last recipient stops getting the report from My account.** The schedule pauses with `no_recipients` at its next run, instead of counting failures until it pauses for those (Task 7: `test_schedule_with_no_recipients_pauses`).

## Security coverage

Each test named here appears, with its assertions, in the owning task's test step.

| Threat / rule | What this plan does | Task | Test |
|---|---|---|---|
| **S1**, AZ-1, EX-1, PDI-13, INJ-8 | One `RenderSpec` per recipient, built from the recipient's `resolve_scope`, the request from `template_request` in their scope, and the tenant from the schedule, never the body | 8 | `test_scheduled_report_renders_in_each_recipients_scope` (end to end: the billing-only recipient's CSV has no support call; a recipient without `calls.view` gets no Summary column), `test_each_recipient_gets_their_own_spec` |
| **S2**, AZ-14, EX-4, EX-5 | Owner and recipient re-checks at every run: `User.is_active`, `Tenant.is_active`, `resolve_scope` and caps (Share while sending to others); the recipient's membership must be the schedule's organisation's | 4, 7, 8 | `test_worker_skips_disabled_operator_owner`, `test_inactive_tenant_sends_nothing_even_for_operator`, `test_schedule_pauses_when_owner_deactivated_or_downgraded` (incl. `share_lost_with_others`), `test_resume_refused_without_share_when_sending_to_others`, `test_deactivated_member_not_emailed`, `test_role_change_removing_reports_view_drops_recipient`, `test_recipient_membership_in_another_organisation_is_skipped` |
| **S3**, AZ-2, AZ-8 | `own_schedule` and the list both build on one `_own_query(scope)`: tenant, owner user id and owner membership id (`IS` for operators); 404 | 4, 5 | `test_own_schedule_is_404_for_anyone_but_its_owner`, `test_list_shows_only_own_schedules`, matrix rows `OWN_SCHEDULE` |
| AZ-13 | Scheduling needs `visible_template` in the owner's scope, and each recipient must see it in theirs; the recipient list loads the template the same way, and shows emails only with `members.view` | 4, 5 | `test_cannot_schedule_colleagues_private_template`, `test_recipient_who_cannot_open_the_template_is_refused`, `test_recipients_for_colleagues_private_template_is_404` |
| **S4**, AZ-3, EX-14, PDI-6 | Routes use `org_scope(..., allow_platform=False)`, so the all-organisations view gets 422 "Choose an organisation". A template with no organisation can't be scheduled. Operators can't be recipients (members only). | 4, 5 | `test_schedule_refused_in_all_organisations_view`, `test_all_org_template_cannot_be_scheduled` |
| **S5**, N2, INJ-6 | Email values escaped, subject cleaned, file name from key and timestamp only | 6, 8 | `test_report_emails_escape_user_text`, `test_subject_has_no_control_characters`, `test_attachment_file_name_is_key_and_time_only` |
| **S6**, EX-12, PDI-2, INJ-9 | One `reports.schedule_sent` / `_skipped` line per recipient in the owner's name; filters via `audit_filters`; CRUD, pause and unsubscribe audited | 5, 7, 8, 12 | `test_schedule_send_audited_per_recipient_in_owners_name`, `test_schedule_changes_are_audited`, `test_unsubscribe_deletes_row_and_audits` |
| **S7**, AZ-6, PDI-7 | FKs cascade from the tenant, template, owner user and membership, and recipient membership | 2 | `test_removed_member_schedules_and_recipient_rows_deleted`, `test_remove_erases_every_row_with_the_tenant_id` (populate extended) |
| S7, PDI-1, AV-5 | Sends keep no copy: each rendered file is unlinked after its send, and leftovers older than an hour are swept | 8, 7 | `test_sent_files_are_deleted_after_each_send`, `test_interrupted_runs_fail_and_leftover_files_go` |
| S7, PDI-14 (applied to attachments) | `Tenant.report_epoch` re-read in the mail thread immediately before the send; changed means unlink and rebuild once, then skip | 8 | `test_attachment_rebuilt_when_erase_runs_during_build`, `test_erase_between_render_and_send_rebuilds`, `test_erase_during_both_builds_skips_recipient` |
| **S8**, EX-6 | `is_encrypted` checked before any render; refusal fails the run and is audited | 8 | `test_report_email_refused_without_tls` |
| S8, EX-2 | Attachment only for a recipient with `reports.export`; choosing attachment needs it too | 4, 8 | `test_attachment_withheld_from_recipient_without_export`, `test_attachment_mode_needs_export_and_domains` |
| S8, EX-3 | `Tenant.report_attachment_domains`, empty by default, set only by Owners, Admins and operators, audited before and after; address read from `User.email` at send time | 2, 8, 10 | `test_attachment_not_sent_outside_allowed_domains`, `test_attachment_domain_match_is_exact_and_case_insensitive`, `test_custom_role_with_reception_settings_cannot_set_attachment_domains` |
| S8, EX-7, EX-8 | Body is template, period, rows and link; link from `PUBLIC_BASE_URL` only; no base URL means no link | 6 | `test_report_email_has_no_caller_data`, `test_report_email_link_uses_public_base_url_only` |
| S8, EX-11, AV-6 | Over 10 MB, a link is sent instead and the downgrade is audited | 8 | `test_oversize_attachment_falls_back_to_link` |
| S8, masking | `RenderSpec.mask_forced=True` for every attachment | 8 | `test_each_recipient_gets_their_own_spec` |
| **S9**, EX-9, AV-6 | One dispatcher job; conditional claim; partial unique `(schedule_id, period_first_day)`; one catch-up; caps; Send now 3 an hour per schedule and 10 an hour per owner (counted from audit lines, so deleting a schedule doesn't reset it); re-adding someone who stopped a report is audited; pause after 3 failures | 3, 4, 5, 7, 8 | `test_schedule_claim_is_conditional`, `test_restart_does_not_double_send`, `test_downtime_sends_latest_period_only`, `test_scheduled_period_unique_manual_runs_not`, `test_schedule_and_recipient_caps`, `test_send_now_limited_to_three_an_hour`, `test_send_now_limit_survives_delete_and_recreate`, `test_re_adding_someone_who_stopped_is_audited`, `test_three_failed_runs_pause` |
| S9, PDI-10 | `next_run` in the tenant zone, compared in UTC; the run stores its days and renders `range=custom` on them | 3, 8 | `test_next_run_once_across_dst_europe_london`, `test_next_run_is_always_after`, `test_missed_run_reports_intended_period` |
| S9, AV-1, AV-10 | Rendering only through `RenderPool`; DB work and SMTP on `_MAIL_POOL`; job is `async def` | 8 | `test_dispatch_holds_no_default_executor_thread`, `test_dispatch_renders_through_the_pool_only` |
| **S10**, EX-13 | Template edited by someone else pauses `template_changed`; version checked again at run time | 7, 9 | `test_template_edit_by_someone_else_pauses_schedule`, `test_owner_edit_keeps_schedule_running`, `test_version_mismatch_pauses_at_run` |
| S10, PDI-8 | `MissingDepartment` pauses `missing_department`, `Unreadable` pauses `unreadable`, `OutsideDepartments` pauses `owner_access` (any `TemplateRefused`, Project 1 Ruling 10); a recipient's `TemplateRefused` is a `no_access` skip; never widened | 7, 8 | `test_schedule_pauses_when_template_names_removed_department`, `test_schedule_pauses_when_template_is_unreadable`, `test_recipient_whose_template_refuses_is_skipped` |
| S10, owner access | Owner lost `reports.schedule`, `reports.view`, template visibility, `reports.export` in attachment mode, or `reports.share` while sending to others: pause `owner_access` or `template_hidden` | 7 | `test_schedule_pauses_when_owner_deactivated_or_downgraded`, `test_schedule_pauses_when_template_unshared_from_owner` |
| AZ-9 | `REPORTS_SCHEDULE` stripped with `can_export` off; CAP_INFO; matrix rows | 1, 5 | `test_can_export_off_removes_schedule`, `test_matrix` rows |
| AZ-6 (recipient FK) | `report_schedule_recipients.membership_id` CASCADE | 2 | `test_removed_member_schedules_and_recipient_rows_deleted` |
| AZ-7 | Department-name staleness. Template shares are pruned by Project 1. Here a missing department pauses (row above). `Membership.departments` keeps stale names on purpose (`services/memberships.py:237-242`), and the design doesn't change that. | — | not covered here: Project 1 and the existing rule |
| AZ-12 | Schedules never reuse `share_call`'s recipient rule; S1 tests cover them. Fixing `share_call` itself isn't in the design's Project 0 list. | — | out of scope |
| EX-7 (masking setting) | The threat model proposes an organisation setting "Mask caller numbers in emailed reports". The design makes it unnecessary: no caller data goes in the body, and attachments are always masked. | — | design decision (S8) |
| EX-6 (existing paths) | Call summary and department-note emails still send without TLS. | — | design decision 6 |
| Project 0 groundwork used | `clean_subject`, `send_email_sync` with attachments, the `audit_filters` allowlist, `busy_timeout`, and `scoped_filters` narrowing `people`. Project 0 tests them; the tests here only rely on them. | — | Project 0 |

## Known limits (accepted)

- **A restart in the middle of a run** doesn't resend that period to the recipients it hadn't reached yet. The run is marked failed (`interrupted`), and the next period sends as normal.
- **Link emails still build the report**, as a CSV in the worker, to count its rows. The file is deleted at once.
- **Only a schedule's owner sees and manages it.** Admins see every send, pause and change in the audit log.
- **A schedule removed with its template or its owner** has no audit line of its own. The template's or the member's removal line covers it.
- **Templates on "this month" or "last month"** can only be sent monthly. Otherwise the unique first-day key would drop every send after the first in a month.

---

### Task 1: The "Schedule reports" permission

**Files:**
- Modify: `backend/permissions.py:39`. Add `REPORTS_SCHEDULE` after `REPORTS_EXPORT`, plus its `CAP_INFO` entry after line 103, `_MANAGER_CAPS` at lines 157-159, and the `effective_caps` strip at line 237.
- Modify: `tests/test_permissions.py:22-27`, the `MANAGER` set.
- Modify: `frontend/src/lib/role-caps.json`, `frontend/src/lib/capabilities.ts:28-29`, `frontend/src/lib/capabilities.test.ts:26` (the owner count, `toHaveLength(29)`), and `frontend/src/test/roles.ts:96-97` (the mocked Reports group).
- Test: `tests/test_permissions.py`, `tests/test_frontend_role_caps.py`, `frontend/src/lib/capabilities.test.ts`

**Interfaces:**
- Produces:
  - `Cap.REPORTS_SCHEDULE = "reports.schedule"`.
  - `CAP_INFO[Cap.REPORTS_SCHEDULE] = CapInfo("Reports", "Schedule reports", "Have a saved report emailed on a schedule.")`.
  - Manager holds it. With `can_export` off, `effective_caps` removes `REPORTS_EXPORT` and `REPORTS_SCHEDULE`, along with `CALLS_EXPORT`.
  - Frontend: `"reports.schedule"` added to `Capability`.

- [ ] **Step 1: Write the failing tests.** In `tests/test_permissions.py`, add `Cap.REPORTS_SCHEDULE` to `MANAGER` with the comment `# scheduled report emails (#49)`, and add:
  ```python
  def test_can_export_off_removes_schedule():
      manager = builtin("manager")
      off = effective_caps(manager, Access(True, False, None))
      assert Cap.REPORTS_SCHEDULE not in off and Cap.REPORTS_EXPORT not in off and Cap.REPORTS_VIEW in off
      assert Cap.REPORTS_SCHEDULE in effective_caps(manager, Access(True, True, None))
      assert Cap.REPORTS_SCHEDULE in effective_caps(builtin("admin"), Access(True, False, None))  # full access
      assert Cap.REPORTS_SCHEDULE not in ROLE_CAPS["staff"] | ROLE_CAPS["receptionist"]
  ```
  In `capabilities.test.ts`, add `expect(can(makeMe("manager"), "reports.schedule")).toBe(true);`. Set the owner's `toHaveLength` to 32: today's 29, plus Project 1's two caps, plus this one.
- [ ] **Step 2: Run.** Backend, with the role-caps copy: `tests/test_permissions.py tests/test_frontend_role_caps.py`. Frontend: `npx vitest run src/lib/capabilities.test.ts`. Expected: FAIL with `AttributeError: REPORTS_SCHEDULE` and a JSON mismatch.
- [ ] **Step 3: Implement.**
  - Add the enum member with the comment `# a saved template emailed on a schedule; the "can export" switch takes it away`.
  - Add it to the `CAP_INFO` entry, to `_MANAGER_CAPS` and to the strip set.
  - In `role-caps.json`, add `"reports.schedule"` in sorted position after `"reports.export"` for owner, admin and manager.
  - Add it to the `Capability` union.
  - In `test/roles.ts`, add `P("reports.schedule", "Schedule reports")`.
- [ ] **Step 4: Run** the same commands, plus `npx tsc -b --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/permissions.py tests/test_permissions.py frontend/src/lib/role-caps.json frontend/src/lib/capabilities.ts frontend/src/lib/capabilities.test.ts frontend/src/test/roles.ts
  git commit -m "feat(reports): Schedule reports permission, removed with the export switch

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 2: Schedule tables, the allowed-domains column, and erasure coverage

**Files:**
- Create: `backend/models/report_schedule.py`
- Modify: `backend/models/__init__.py`. Append an import block in the style of lines 33-39 (CallBlockEntry, CallerOptOut).
- Modify: `backend/models/tenant.py:99`. Add `report_attachment_domains` after `email_include_transcript`.
- Modify: `backend/database.py`, in `run_migrations` (`:49`). Add the `_ensure_column` call inside the `# Reports:` block (line 208), before that block's final `conn.commit()` (line 217).
- Modify: `tests/test_org_erasure.py:118-230`. `populate()` adds one row to each new table.
- Create: `tests/schedule_helpers.py`
- Test: `tests/test_report_schedules.py` (new)

**Interfaces:**
- Consumes: `ReportTemplate` (Project 1; `tenant_id`, `owner_user_id`, `owner_membership_id`, `name`, `report_key`, `filters`, `sort`, `desc`, `version`).
- Produces:
  - **`ReportSchedule`** (`__tablename__ = "report_schedules"`):
    - `id`
    - `tenant_id` FK tenants CASCADE, not null, indexed
    - `template_id` FK `report_templates.id` CASCADE, indexed
    - `owner_user_id` FK users CASCADE
    - `owner_membership_id` FK memberships CASCADE, nullable: null for an operator
    - `every: str(5)`: `day`, `week` or `month`
    - `at: str(5)`
    - `weekday: int = 0`, `monthday: int = 1`
    - `delivery: str(10) = "link"`: `link` or `attachment`
    - `format: str(4) = "pdf"`
    - `status: str(10) = "active"`: `active` or `paused`
    - `paused_reason: str(32) | None`
    - `template_version: int`
    - `consecutive_failures: int = 0`
    - `next_run_at: datetime | None`: null while paused
    - `send_now_at: datetime | None`
    - `last_run_at: datetime | None`
    - `created_at`, `updated_at`
    - `Index("ix_report_schedules_due", "status", "next_run_at")`
  - **`ReportScheduleRecipient`** (`report_schedule_recipients`): `id`, `tenant_id` FK CASCADE, `schedule_id` FK CASCADE, `membership_id` FK memberships CASCADE, and `UniqueConstraint("schedule_id", "membership_id")`.
  - **`ReportScheduleRun`** (`report_schedule_runs`):
    - `id`, `tenant_id` FK CASCADE, `schedule_id` FK CASCADE indexed
    - `period_first_day: date`, `period_last_day: date`
    - `intended_at: datetime`
    - `manual: bool = False`
    - `status: str(10)`: `sending`, `sent`, `skipped` or `failed`
    - `reason: str(32) | None`
    - `sent: int = 0`, `skipped: int = 0`, `failed: int = 0`
    - `created_at`, `finished_at`
    - `Index("uq_report_schedule_runs_period", "schedule_id", "period_first_day", unique=True, sqlite_where=text("manual = 0"))`
  - `Tenant.report_attachment_domains: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")`.
  - `tests/schedule_helpers.py`:
    - `make_template`, a thin wrapper over Project 1's `tests/report_helpers.make_template(db, user, tenant, *, report_key, filters, role_ids, departments, name)`, which takes the user before the tenant:
      ```python
      def make_template(db, tenant, owner, *, share_departments=(), **kw):
          return report_helpers.make_template(db, owner, tenant, departments=share_departments, **kw)
      ```
    - `make_schedule(db, template, owner: User, recipients: list[User], **fields) -> ReportSchedule`. It sets `template_version=template.version`, recipient rows by each user's membership in `template.tenant_id`, and `next_run_at` from `fields` or `datetime(2026, 11, 24, 4, 0)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_report_schedules.py`:
  ```python
  def test_upgrading_adds_report_attachment_domains(engine, tenant):   # one organisation row already there
      with engine.begin() as conn:
          conn.execute(text("ALTER TABLE tenants DROP COLUMN report_attachment_domains"))
      run_migrations(engine)
      with engine.connect() as conn:
          assert "report_attachment_domains" in {r[1] for r in conn.execute(text("PRAGMA table_info(tenants)"))}
          assert conn.execute(text("SELECT report_attachment_domains FROM tenants")).scalars().all() == ["[]"]

  def test_scheduled_period_unique_manual_runs_not(db, tenant, owner):
      schedule = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
      run = dict(tenant_id=tenant.id, schedule_id=schedule.id, period_first_day=date(2026, 11, 23),
                 period_last_day=date(2026, 11, 23), intended_at=datetime(2026, 11, 24, 4), status="sent")
      db.add(ReportScheduleRun(**run)); db.commit()
      db.add_all([ReportScheduleRun(**run, manual=True), ReportScheduleRun(**run, manual=True)]); db.commit()
      db.add(ReportScheduleRun(**run))
      with pytest.raises(IntegrityError):
          db.commit()

  def test_removed_member_schedules_and_recipient_rows_deleted(db, tenant, owner, manager):
      schedule = make_schedule(db, make_template(db, tenant, manager), manager, [manager, owner])
      owners_own = make_schedule(db, make_template(db, tenant, owner, name="Mine"), owner, [owner, manager])
      db.delete(manager.memberships[0]); db.commit()   # as memberships.remove_member does (memberships.py:412)
      db.expire_all()
      assert db.get(ReportSchedule, schedule.id) is None
      assert db.scalars(select(ReportScheduleRecipient.membership_id)
                        .where(ReportScheduleRecipient.schedule_id == owners_own.id)).all() == [owner.memberships[0].id]
  ```
  In `tests/test_org_erasure.py` `populate()`, after the webhooks block, add a template (Project 1's row, if `populate` doesn't already have one), one `ReportSchedule`, one recipient and one run for `staff`. The existing `test_remove_erases_every_row_with_the_tenant_id` then covers them. `test_clear_history_erases_calls_questions_usage_tests_and_dead_letters_only` must still pass: clear history keeps schedules and runs, which hold no caller data.
- [ ] **Step 2: Run** `tests/test_report_schedules.py tests/test_org_erasure.py`. Expected: FAIL at collection (`ModuleNotFoundError: backend.models.report_schedule`).
- [ ] **Step 3: Implement** the models as in Interfaces, each column with a one-line comment in the house style. Import `text` from `sqlalchemy` for the partial index. In `run_migrations`, add `_ensure_column(conn, "tenants", "report_attachment_domains", "JSON NOT NULL DEFAULT '[]'")` under a `# Reports: domains a scheduled report may be attached to (none: links only).` comment.
- [ ] **Step 4: Run** the same tests, plus `tests/test_models.py`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/models/report_schedule.py backend/models/__init__.py backend/models/tenant.py backend/database.py tests/schedule_helpers.py tests/test_report_schedules.py tests/test_org_erasure.py
  git commit -m "feat(reports): schedule, recipient and run tables; allowed attachment domains

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 3: When a schedule runs and which days it covers

**Files:**
- Create: `backend/services/reports/schedules.py`. This task adds the plan functions only.
- Test: `tests/test_report_schedule_plan.py` (new)

**Interfaces:**
- Consumes: `local_time.zone` (`services/local_time.py:14`); `resolve_period(filters, zone, today) -> Period` (`services/reports/filters.py:108`); `ReportFilters`.
- Produces:
  - `next_run(schedule, tenant, after: datetime) -> datetime`: naive UTC in, naive UTC out, strictly after `after`.
  - `latest_due(schedule, tenant, now: datetime) -> datetime`: the last planned time at or before `now`, walking on from `schedule.next_run_at`.
  - `period_for(filters: ReportFilters, tenant, intended: datetime) -> Period`: the template's relative range on the local date of `intended`.
  - `RANGE_NEEDS_MONTHLY = frozenset({"this_month", "last_month"})`.
  - `range_problem(filters, every) -> str | None`. It returns:
    - for `"custom"`: "Templates with fixed dates can't be scheduled. Choose a date range like Last 7 days."
    - for a month range not sent monthly: "A report on this month or last month can only be sent monthly."
    - otherwise None.

- [ ] **Step 1: Write the failing tests.** `S` builds a `SimpleNamespace(every=..., at=..., weekday=..., monthday=..., next_run_at=...)`. `T` builds `SimpleNamespace(time_zone=...)`.
  ```python
  LONDON = T("Europe/London")

  def test_next_run_daily_weekly_monthly_in_the_tenant_zone():
      dubai = T("Asia/Dubai")
      assert next_run(S("day", "08:00"), dubai, datetime(2026, 11, 24, 3, 59)) == datetime(2026, 11, 24, 4, 0)
      assert next_run(S("day", "08:00"), dubai, datetime(2026, 11, 24, 4, 0)) == datetime(2026, 11, 25, 4, 0)
      assert next_run(S("week", "08:00", weekday=0), dubai, datetime(2026, 11, 26)) == datetime(2026, 11, 30, 4, 0)
      assert next_run(S("month", "08:00", monthday=28), dubai, datetime(2026, 11, 28, 5)) == datetime(2026, 12, 28, 4)

  def test_next_run_once_across_dst_europe_london():
      s = S("day", "01:30")
      spring = next_run(s, LONDON, datetime(2026, 3, 28, 2, 0))
      assert spring == datetime(2026, 3, 29, 1, 30)            # 01:30 doesn't exist: taken as 02:30 BST
      assert next_run(s, LONDON, spring) == datetime(2026, 3, 30, 0, 30)
      autumn = next_run(s, LONDON, datetime(2026, 10, 24, 1, 0))
      assert autumn == datetime(2026, 10, 25, 0, 30)           # first of the two 01:30s (BST)
      assert next_run(s, LONDON, autumn) == datetime(2026, 10, 26, 1, 30)   # never the second 01:30 that night

  def test_next_run_is_always_after():
      s = S("day", "01:30")
      for minute in range(0, 24 * 60, 10):                     # every 10 minutes around the autumn change
          after = datetime(2026, 10, 24, 12) + timedelta(minutes=minute)
          assert next_run(s, LONDON, after) > after

  def test_downtime_catch_up_is_the_latest_slot_only():
      s = S("day", "08:00", next_run_at=datetime(2026, 11, 20, 4, 0))
      assert latest_due(s, T("Asia/Dubai"), datetime(2026, 11, 24, 10, 0)) == datetime(2026, 11, 24, 4, 0)

  def test_missed_run_reports_intended_period():
      p = period_for(ReportFilters(range="yesterday"), T("Asia/Dubai"), datetime(2026, 11, 23, 21, 0))  # 01:00 on the 24th
      assert (p.first_day, p.last_day, p.label) == (date(2026, 11, 23), date(2026, 11, 23), "23 Nov 2026")

  def test_range_rules():
      assert range_problem(ReportFilters(range="custom", date_from=date(2026, 11, 1), date_to=date(2026, 11, 2)), "day")
      assert range_problem(ReportFilters(range="last_month"), "week")
      assert range_problem(ReportFilters(range="this_month"), "month") is None
      assert range_problem(ReportFilters(range="last_7_days"), "day") is None
  ```
- [ ] **Step 2: Run** `tests/test_report_schedule_plan.py`. Expected: FAIL (`ImportError`).
- [ ] **Step 3: Implement.**
  - `next_run` follows `backup/options.next_run` (`services/backup/options.py:377-399`), with one fix. That code compares two aware times in the same zone, and Python then ignores `fold`. On the autumn night, the second 01:30 would compare as "after" the first, so `next_run` could return a time before `after`. Compare in UTC instead:
    ```python
    tz = local_time.zone(tenant.time_zone or "UTC")
    hour, minute = map(int, schedule.at.split(":"))
    day = after.replace(tzinfo=UTC).astimezone(tz).date()
    for _ in range(400):
        if (schedule.every == "day" or (schedule.every == "week" and day.weekday() == schedule.weekday)
                or (schedule.every == "month" and day.day == schedule.monthday)):
            # fold=0: a time the clocks skip is taken as written in the old offset; a repeated one is the first
            candidate = datetime.combine(day, time(hour, minute), tzinfo=tz).astimezone(UTC).replace(tzinfo=None)
            if candidate > after:
                return candidate
        day += timedelta(days=1)
    raise ValueError("No run found in the next 400 days")
    ```
  - `latest_due`: start with `due = schedule.next_run_at`. While `next_run(schedule, tenant, due) <= now`, move `due` on. Stop after 400 steps.
  - `period_for`: `local_day = intended.replace(tzinfo=UTC).astimezone(tz).date()`, then return `resolve_period(filters, tenant.time_zone or "UTC", local_day)`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/schedules.py tests/test_report_schedule_plan.py
  git commit -m "feat(reports): schedule times in the organisation's zone, one catch-up, and the period each run covers

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 4: Schedule rules: who may schedule what, to whom

**Files:**
- Create: `backend/schemas/report_schedules.py`
- Modify: `backend/services/reports/schedules.py`. Add the lookup and the rules.
- Test: `tests/test_report_schedules.py`

**Interfaces:**
- Consumes: `visible_template(db, scope, template_id)`, `template_request(db, scope, template, page, sort, desc)` and `MissingDepartment` (Project 1); `resolve_scope` and `usable_memberships` (`services/scope.py:91`, `:58`); `Cap.REPORTS_SHARE` (Project 1); Task 3's `next_run` and `range_problem`.
- Produces:
  - **Schemas** (`backend/schemas/report_schedules.py`):
    - `ScheduleChange(BaseModel)`, with `extra="forbid"`:
      - `every: Literal["day", "week", "month"]`
      - `at: Clock` (the pattern from `backup/options.py:39`)
      - `weekday: int = Field(0, ge=0, le=6)`, `monthday: int = Field(1, ge=1, le=28)`
      - `delivery: Literal["link", "attachment"] = "link"`
      - `format: Literal["pdf", "xlsx", "csv"] = "pdf"`
      - `recipients: list[int] = Field(max_length=20)`, membership ids. The service checks that there is at least one, so the matrix guard answers first.
    - `ScheduleCreate(ScheduleChange)`: adds `template_id: int = Field(ge=1)`.
    - `RecipientOut(membership_id, name, email: str | None, is_you: bool, can_open: bool)`. `email` is None for everyone but yourself unless the asker holds `members.view`.
    - `RecipientOptions(people: list[RecipientOut], attachments_allowed: bool)`. `attachments_allowed` is `bool(tenant.report_attachment_domains)`. The dialog reads the zone and organisation name from `me.active` (`time_zone`, `tenant_name`; `types/api.ts:17-42`), so they aren't repeated here.
    - `ScheduleOut`:
      - `id`, `template_id`, `template_name`
      - `every`, `at`, `weekday`, `monthday`, `time_zone`
      - `delivery`, `format`
      - `recipients: list[RecipientOut]`
      - `status`, `paused_reason`
      - `next_run_at: datetime | None`
      - `last_run: RunOut | None`, where `RunOut(at, status, sent, skipped, failed)`
      - `send_now_pending: bool`
    - `ReportEmailOut(id, organisation, template_name, every, at, weekday, monthday, owner_name)`.
  - **Service** (`backend/services/reports/schedules.py`):
    - `PAUSE_REASONS: tuple[str, ...]`, in the Global Constraints order.
    - `_own_query(scope) -> Select[ReportSchedule]`: `tenant_id == scope.tenant_id`, `owner_user_id == scope.user.id`, and `owner_membership_id` matching `scope.membership_id` (`IS NULL` for operators). The only place that rule is written.
    - `own_schedule(db, scope, schedule_id) -> ReportSchedule`: `_own_query(scope).where(id == schedule_id)`. Nothing found is a 404 "Schedule not found".
    - `list_own(db, scope, template_id: int | None) -> list[ReportSchedule]`: `_own_query(scope)`, optionally narrowed by `template_id`, ordered by `id`.
    - `check_change(db, scope, template, body: ScheduleChange) -> list[Membership]`. It raises `HTTPException` with the messages listed under Step 3.
    - `create(db, scope, body: ScheduleCreate) -> ReportSchedule`.
    - `change(db, scope, schedule, body: ScheduleChange) -> ReportSchedule`.
    - `pause(db, schedule, reason: str, *, actor: User, actor_role: str) -> None`. It sets the status, the reason and `next_run_at=None`, and audits `reports.schedule_paused`. It doesn't commit.
    - `resume(db, scope, schedule, now) -> ReportSchedule`.
    - `delete(db, scope, schedule) -> None`.
    - `request_send_now(db, scope, schedule, now) -> None`.
    - `recipient_options(db, scope, template) -> RecipientOptions`.
    - `schedule_out(db, schedule) -> ScheduleOut`.
    - `can_open(db, membership, template) -> bool`: `resolve_scope` for the member, then `visible_template`. False on any `HTTPException`.

- [ ] **Step 1: Write the failing tests.** These are service-level, with scopes from `resolve_scope(db, user, tenant.id)`. The fixtures are `tenant`, `owner`, `manager`, `staff`, `super_admin`, `admin`, `pending` and `outsider`.
  ```python
  def body(template_id: int, **kw):
      return ScheduleCreate(**{"template_id": template_id, "every": "week", "at": "08:00", "weekday": 0,
                               "recipients": [], **kw})

  def test_cannot_schedule_colleagues_private_template(db, tenant, owner, manager):
      private = make_template(db, tenant, owner)
      with pytest.raises(HTTPException) as e:
          create(db, scope_of(db, manager, tenant), body(template_id=private.id, recipients=[mid(manager)]))
      assert e.value.status_code == 404

  def test_all_org_template_cannot_be_scheduled(db, tenant, super_admin):
      everywhere = make_template(db, None, super_admin)                 # tenant_id None: all organisations
      with pytest.raises(HTTPException) as e:
          create(db, resolve_scope(db, super_admin, tenant.id), body(template_id=everywhere.id))
      assert e.value.status_code == 404                                 # not visible in one organisation's scope

  def test_recipient_who_cannot_open_the_template_is_refused(db, tenant, owner, manager):
      t = make_template(db, tenant, owner)                              # private
      with pytest.raises(HTTPException) as e:
          create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner), mid(manager)]))
      assert e.value.status_code == 422 and "Manager can't open this template" in e.value.detail

  def test_sending_to_others_needs_share(db, tenant, owner, manager):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      mine = create(db, scope_of(db, manager, tenant), body(template_id=t.id, recipients=[mid(manager)]))
      assert mine.owner_membership_id == mid(manager)
      with pytest.raises(HTTPException) as e:                           # Managers don't hold reports.share
          create(db, scope_of(db, manager, tenant), body(template_id=t.id, recipients=[mid(manager), mid(owner)]))
      assert e.value.status_code == 403

  def test_recipients_are_this_organisations_usable_members(db, tenant, owner, pending, outsider):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      for bad in ([], [mid(pending)], [outsider.memberships[0].id], [999999]):
          with pytest.raises(HTTPException) as e:
              create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=bad))
          assert e.value.status_code == 422

  def test_fixed_dates_and_month_ranges(db, tenant, owner):
      custom = make_template(db, tenant, owner, filters={"range": "custom", "date_from": "2026-11-01",
                                                         "date_to": "2026-11-07"})
      month = make_template(db, tenant, owner, filters={"range": "last_month"}, name="Month")
      for t, every in ((custom, "month"), (month, "week")):
          with pytest.raises(HTTPException) as e:
              create(db, scope_of(db, owner, tenant), body(template_id=t.id, every=every, recipients=[mid(owner)]))
          assert e.value.status_code == 422

  def test_attachment_mode_needs_export_and_domains(db, tenant, owner, manager):
      t = make_template(db, tenant, manager)
      with pytest.raises(HTTPException) as e:                           # no allowed domains yet
          create(db, scope_of(db, manager, tenant), body(template_id=t.id, delivery="attachment",
                                                          recipients=[mid(manager)]))
      assert e.value.status_code == 422 and "allowed email domains" in e.value.detail
      tenant.report_attachment_domains = ["test.com"]; db.commit()
      manager.memberships[0].can_export = False; db.commit()
      with pytest.raises(HTTPException) as e:                           # export off: no reports.schedule at all
          create(db, scope_of(db, manager, tenant), body(template_id=t.id, delivery="attachment",
                                                          recipients=[mid(manager)]))
      assert e.value.status_code == 403 and e.value.detail == "You can't schedule reports."   # step 0

  def test_resume_refused_without_share_when_sending_to_others(db, tenant, owner, manager):
      s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), manager,
                        [manager, owner], status="paused", paused_reason="by_owner", next_run_at=None)
      with pytest.raises(HTTPException) as e:                           # Managers don't hold reports.share
          resume(db, scope_of(db, manager, tenant), s, datetime(2026, 11, 24))
      assert e.value.status_code == 403 and e.value.detail == "Sending it to others needs Share report templates."
      assert db.get(ReportSchedule, s.id).status == "paused"

  def test_schedule_and_recipient_caps(db, tenant, owner):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      for _ in range(10):
          create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner)]))
      with pytest.raises(HTTPException) as e:
          create(db, scope_of(db, owner, tenant), body(template_id=t.id, recipients=[mid(owner)]))
      assert e.value.status_code == 409 and e.value.detail == "You have 10 schedules, the most one person can have."
      with pytest.raises(ValidationError):
          ScheduleCreate(template_id=1, every="day", at="08:00", recipients=list(range(1, 22)))
      second = make_member(db, tenant, "owner2@test.com", MemberRole.owner)
      for _ in range(10):                                               # 20 in the organisation now
          create(db, scope_of(db, second, tenant), body(template_id=t.id, recipients=[mid(second)]))
      third = make_member(db, tenant, "owner3@test.com", MemberRole.owner)
      with pytest.raises(HTTPException) as e:
          create(db, scope_of(db, third, tenant), body(template_id=t.id, recipients=[mid(third)]))
      assert e.value.status_code == 409 and e.value.detail == "This organisation has 20 schedules, the most it can have."

  def test_own_schedule_is_404_for_anyone_but_its_owner(db, tenant, owner, admin, super_admin, outsider):
      s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
      assert own_schedule(db, scope_of(db, owner, tenant), s.id) is s
      for who in (admin, super_admin):
          with pytest.raises(HTTPException) as e:
              own_schedule(db, resolve_scope(db, who, tenant.id), s.id)
          assert e.value.status_code == 404
  ```
  `scope_of` and `mid` (membership id) go in `tests/schedule_helpers.py`.
- [ ] **Step 2: Run** `tests/test_report_schedules.py`. Expected: the new tests FAIL (`ImportError: own_schedule`).
- [ ] **Step 3: Implement.** The template always comes through `visible_template`, which answers 404 for one the person can't see: `create` first calls `visible_template(db, scope, body.template_id)`, and `change` and `resume` call `visible_template(db, scope, schedule.template_id)`. Then `check_change` checks in this order, stopping at the first problem:
  0. Without `REPORTS_VIEW` and `REPORTS_SCHEDULE`: 403 "You can't schedule reports." The route guard checks it too; the service doesn't rely on that.
  1. `scope.tenant is None`: 422 "Choose one organisation to schedule a report." This normally can't happen, since routes don't allow the all-organisations view.
  2. `template.tenant_id != scope.tenant_id`: 404.
  3. `range_problem(ReportFilters.model_validate(template.filters), body.every)`: 422.
  4. `template_request(db, scope, template, 1, template.sort, template.desc)` raises any `TemplateRefused` (`MissingDepartment`, `OutsideDepartments`, `Unreadable`): 422 with its `.detail` (for `MissingDepartment`, "This template names a department that no longer exists").
  5. Attachment mode:
     - without `REPORTS_EXPORT`: 403 "Attachments need Download reports.";
     - with no allowed domains: 422 "Attachments need allowed email domains. An Owner or Admin sets them under Settings → Email summaries.".
  6. Recipients:
     - none: 422 "Choose at least one person.";
     - duplicates are dropped;
     - each must be a usable membership of `scope.tenant_id` (the `_members` rule, `routers/call_logs.py:183-189`), otherwise 422 "Choose people from this organisation." The same message is used whether the id exists elsewhere or not.
  7. Anyone other than `scope.membership_id` without `REPORTS_SHARE`: 403 "Sending it to others needs Share report templates."
  8. Each recipient with `can_open` False: 422 "{name} can't open this template. Share it with them first."
  9. On create only:
     - the owner has 10 schedules: 409 "You have 10 schedules, the most one person can have.";
     - the organisation has 20: 409 "This organisation has 20 schedules, the most it can have."

  `create` and `change`:
  - write the fields and replace the recipient rows;
  - set `template_version=template.version` and `next_run_at=next_run(...)`, but only while the schedule is active;
  - audit `reports.schedule_created` or `reports.schedule_changed` with `{template_id, every, at, weekday, monthday, delivery, format, recipients: [membership ids]}`;
  - commit.

  `resume`:
  - re-run the owner-side checks (steps 0, 2-5 and 7 against the stored recipients, plus `can_open` for the owner);
  - set `status="active"`, `paused_reason=None`, `consecutive_failures=0`, `template_version=template.version` and `next_run_at=next_run(schedule, tenant, now)`;
  - audit `reports.schedule_resumed`.

  `delete` audits `reports.schedule_deleted` with `{template_id}`.

  `request_send_now`:
  - not active: 409 "Resume the schedule first.";
  - `send_now_at` already set: return (idempotent);
  - `runs where manual and created_at >= now - 1h` reaches `SEND_NOW_PER_HOUR`: 429 "Send now works 3 times an hour for each schedule. Try again later.";
  - `reports.schedule_send_requested` audit lines with `actor_id == schedule.owner_user_id` and `created_at >= now - 1h` reach `SEND_NOW_PER_OWNER_HOUR` (10): 429 "Send now works 10 times an hour across your schedules. Try again later." Audit lines outlive a deleted schedule, so deleting and re-creating one doesn't reset this;
  - otherwise set `send_now_at=now` and audit `reports.schedule_send_requested` with `{template_id}`.

  `recipient_options`:
  - `people`: every usable member, each with `can_open`, for a holder of `REPORTS_SHARE`, and only the person themselves otherwise;
  - `email` only for yourself, or for everyone when the scope holds `MEMBERS_VIEW`; otherwise None;
  - ordered by name;
  - `attachments_allowed` from the tenant.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/report_schedules.py backend/services/reports/schedules.py tests/schedule_helpers.py tests/test_report_schedules.py
  git commit -m "feat(reports): schedule rules — own lookup, visible templates, members only, caps

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 5: Schedule routes and their place in the permission matrix

**Files:**
- Create: `backend/routers/report_schedules.py`
- Modify: `backend/main.py:34`. Import `report_schedules`, and add `app.include_router(report_schedules.router)` next to the reports router.
- Modify: `tests/test_permission_matrix.py:267-270`. Add rows after the reports rows.
- Modify: `tests/conftest.py:578-682`. `world()` adds a template and a schedule owned by `people["owner"]`, plus `ids["schedule_id"]`.
- Test: `tests/test_report_schedules_router.py` (new)

**Interfaces:**
- Consumes: the Task 4 service.
- Produces:
  - Routes under `APIRouter(prefix="/api/report-schedules")`. This is a prefix of its own, so `POST /api/reports/{key}` (`routers/reports.py:130`) can never take these paths. The guard is `SCHEDULE = org_scope(Cap.REPORTS_VIEW, Cap.REPORTS_SCHEDULE)`, with no `allow_platform` (S4).

    | Method and path | Answers |
    |---|---|
    | `GET ""` | `?template_id=` optional; `list[ScheduleOut]`, the person's own schedules only |
    | `POST ""` | `ScheduleCreate` → 201 `ScheduleOut` |
    | `GET "/recipients"` | `?template_id=` required; `visible_template(db, scope, template_id)` first (404 for one the person can't see), then `RecipientOptions` |
    | `PUT "/{schedule_id}"` | `ScheduleChange` → `ScheduleOut` |
    | `POST "/{schedule_id}/pause"` | → `ScheduleOut` (reason `by_owner`) |
    | `POST "/{schedule_id}/resume"` | → `ScheduleOut` |
    | `POST "/{schedule_id}/send-now"` | → 202 `{"queued": true}` |
    | `DELETE "/{schedule_id}"` | → 204 |

  - Each `{schedule_id}` handler calls `own_schedule` before reading anything else.

- [ ] **Step 1: Write the failing tests.**
  - In `test_permission_matrix.py`:
    ```python
    SCHEDULERS = {**MANAGERS, "manager_no_export": DENY}  # reports.schedule: Owners, Admins, Managers (export switch on), operators
    OWN_SCHEDULE = {"super_admin": HIDDEN, "owner": ALLOW, "admin": HIDDEN, "manager": HIDDEN,
                    "receptionist": DENY, "staff": DENY, "staff_limited": DENY,
                    "manager_no_export": DENY, "manager_limited": HIDDEN}  # only its owner, else 404
    SCHEDULE_CHANGE = {"every": "week", "at": "08:00", "weekday": 0, "monthday": 1, "delivery": "link",
                       "format": "pdf", "recipients": []}  # past the guard: 422, nobody chosen
    ```
  - Add rows: `GET`/`POST /api/report-schedules` and `GET /api/report-schedules/recipients?template_id={template_id}` (the `world()` template, shared so every scheduler sees it) take `outsider(SCHEDULERS, HIDDEN)`. The six `{schedule_id}` rows take `outsider(OWN_SCHEDULE, HIDDEN)`, with `body=SCHEDULE_CHANGE` on the `PUT`.
  - Router tests:
  ```python
  def test_schedule_refused_in_all_organisations_view(super_admin_client):
      assert super_admin_client.post("/api/report-schedules", json={}, headers=H).status_code == 422
      assert super_admin_client.get("/api/report-schedules").json()["detail"] == "Choose an organisation"

  def test_schedule_changes_are_audited(owner_client, db, tenant, owner):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      created = owner_client.post("/api/report-schedules", headers=H, json={
          "template_id": t.id, "every": "day", "at": "08:00", "recipients": [mid(owner)]})
      assert created.status_code == 201 and created.json()["status"] == "active"
      sid = created.json()["id"]
      assert owner_client.put(f"/api/report-schedules/{sid}", headers=H, json={
          "every": "week", "at": "07:30", "weekday": 4, "recipients": [mid(owner)]}).status_code == 200
      assert owner_client.post(f"/api/report-schedules/{sid}/pause", headers=H).json()["paused_reason"] == "by_owner"
      assert owner_client.post(f"/api/report-schedules/{sid}/resume", headers=H).json()["status"] == "active"
      assert owner_client.delete(f"/api/report-schedules/{sid}", headers=H).status_code == 204
      actions = db.scalars(select(AuditEvent.action).where(AuditEvent.target_type == "report_schedule")
                           .order_by(AuditEvent.id)).all()
      assert actions == ["reports.schedule_created", "reports.schedule_changed", "reports.schedule_paused",
                         "reports.schedule_resumed", "reports.schedule_deleted"]

  def test_send_now_limited_to_three_an_hour(owner_client, db, tenant, owner):
      s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
      for _ in range(3):                                          # three manual runs already this hour
          db.add(ReportScheduleRun(tenant_id=tenant.id, schedule_id=s.id, manual=True, status="sent",
                                   period_first_day=date(2026, 11, 24), period_last_day=date(2026, 11, 24),
                                   intended_at=utcnow()))
      db.commit()
      r = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
      assert r.status_code == 429 and r.json()["detail"].startswith("Send now works 3 times an hour")

  def test_send_now_twice_queues_one_send(owner_client, db, tenant, owner):
      s = make_schedule(db, make_template(db, tenant, owner), owner, [owner])
      first = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
      second = owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H)
      assert first.status_code == second.status_code == 202
      db.refresh(s)
      assert s.send_now_at is not None
      assert owner_client.get(f"/api/report-schedules?template_id={s.template_id}").json()[0]["send_now_pending"]

  def test_send_now_limit_survives_delete_and_recreate(owner_client, db, tenant, owner):
      t = make_template(db, tenant, owner)
      for _ in range(10):                                         # ten schedules, one Send now each
          s = make_schedule(db, t, owner, [owner])
          assert owner_client.post(f"/api/report-schedules/{s.id}/send-now", headers=H).status_code == 202
          assert owner_client.delete(f"/api/report-schedules/{s.id}", headers=H).status_code == 204
      fresh = make_schedule(db, t, owner, [owner])
      r = owner_client.post(f"/api/report-schedules/{fresh.id}/send-now", headers=H)
      assert r.status_code == 429 and "10 times an hour across your schedules" in r.json()["detail"]

  def test_list_shows_only_own_schedules(admin_client, super_admin_client, db, tenant, owner):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      make_schedule(db, t, owner, [owner])
      for client in (admin_client, super_admin_client):
          r = client.get(f"/api/report-schedules?template_id={t.id}&tenant_id={tenant.id}")
          assert r.status_code == 200 and r.json() == []

  def test_recipients_for_colleagues_private_template_is_404(admin_client, db, tenant, owner):
      private = make_template(db, tenant, owner)                  # Admins hold reports.share
      assert admin_client.get(f"/api/report-schedules/recipients?template_id={private.id}").status_code == 404
  ```
- [ ] **Step 2: Run** `tests/test_report_schedules_router.py tests/test_permission_matrix.py`. Expected: FAIL, with 404s and `test_every_api_route_is_in_the_matrix` failing until the routes exist.
- [ ] **Step 3: Implement** the thin handlers over the service. `list` calls `list_own`, so it shares `_own_query` with `own_schedule` and never writes the filter itself. `recipients` calls `visible_template` before `recipient_options`. In `world()`, build the template and schedule after `people` exist, with the owner as the only recipient.
- [ ] **Step 4: Run** the same tests, plus `tests/test_reports_router.py`, which proves the reports routes are untouched. Expected: PASS, apart from the 2 known agent-office cases.
- [ ] **Step 5: Commit.**
  ```
  git add backend/routers/report_schedules.py backend/main.py tests/test_permission_matrix.py tests/conftest.py tests/test_report_schedules_router.py
  git commit -m "feat(reports): schedule routes for their owners, in the permission matrix

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 6: The report email

**Files:**
- Create: `backend/services/reports/schedule_email.py`
- Test: `tests/test_report_schedule_email.py` (new)

**Interfaces:**
- Consumes: `clean_subject` (Project 0), `public_url`.
- Produces:
  - `format_report_email(*, organisation: str, template_name: str, template_id: int, period_label: str, first: date, last: date, rows: int, truncated: bool, owner_name: str, attachment_format: str | None) -> tuple[str, str, str]`, returning `(subject, text, html)`.
  - `FORMAT_NAMES = {"pdf": "PDF", "xlsx": "Excel", "csv": "CSV"}`.

  The fixed copy, one paragraph each, in this order:
  1. The template name.
  2. The period label.
  3. `"{n:,} rows, from the calls you can see."` (`1 row` when there is one). When `truncated`, `"More than {n:,} rows, from the calls you can see."`.
  4. `"Open it in Keevah: {link}"`. When `public_url` is None, `"Open Reports in Keevah to see it."`.
  5. In attachment mode, `"The report is attached as {PDF}."`.
  6. `"{owner} set this up for you. To stop getting it, open My account in Keevah, then Reports emailed to me."`

  The link is `public_url(f"/reports/t/{template_id}?range=custom&date_from={first:%Y-%m-%d}&date_to={last:%Y-%m-%d}")`: integers and dates only.

- [ ] **Step 1: Write the failing tests.**
  ```python
  ARGS = dict(organisation="Harbourline", template_name="Weekly calls", template_id=7, period_label="16–22 Nov 2026",
              first=date(2026, 11, 16), last=date(2026, 11, 22), rows=42, truncated=False, owner_name="Ann Lee",
              attachment_format=None)

  def test_report_email_has_no_caller_data(monkeypatch):
      monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.test")
      subject, text, html = format_report_email(**ARGS)
      assert subject == "[Harbourline] Weekly calls – 16–22 Nov 2026"
      assert "42 rows" in text and "+971" not in text + html and "token" not in text + html
      assert "https://app.keevah.test/reports/t/7?range=custom&date_from=2026-11-16&date_to=2026-11-22" in text

  def test_report_email_link_uses_public_base_url_only(monkeypatch):
      monkeypatch.setattr(settings, "public_base_url", "")
      _, text, html = format_report_email(**ARGS)
      assert "Open Reports in Keevah to see it." in text and "href" not in html and "http" not in text

  def test_report_emails_escape_user_text(monkeypatch):
      monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.test")
      evil = '<a href="//evil">x</a>'
      _, _, html = format_report_email(**{**ARGS, "template_name": evil, "owner_name": evil, "organisation": evil})
      assert "<a href=\"//evil\">" not in html and "&lt;a href=&quot;//evil&quot;&gt;" in html
      assert all(h.startswith("https://app.keevah.test/") for h in re.findall(r'href="([^"]+)"', html))

  def test_subject_has_no_control_characters():
      subject, _, _ = format_report_email(**{**ARGS, "template_name": "Calls\r\nBcc: x@evil.test"})
      assert "\r" not in subject and "\n" not in subject
  ```
- [ ] **Step 2: Run** `tests/test_report_schedule_email.py`. Expected: FAIL (`ImportError`).
- [ ] **Step 3: Implement.** Build the paragraphs once. Produce the text by joining them with a blank line. The HTML puts each paragraph through `html.escape(...)`, with the link as `<a href="{html.escape(link, quote=True)}">Open it in Keevah</a>`. The subject goes through `clean_subject`.
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/schedule_email.py tests/test_report_schedule_email.py
  git commit -m "feat(reports): scheduled report email: name, period, rows and a sign-in link only

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 7: Claiming due schedules and checking the owner (database side)

**Files:**
- Modify: `backend/services/reports/schedules.py`
- Test: `tests/test_report_schedule_dispatch.py` (new)

**Interfaces:**
- Consumes: Tasks 3-4; `template_request` and `MissingDepartment`; `audit_service.record` (`services/audit_service.py:34`); `exports_dir` (Project 2).
- Produces:
  - `@dataclass(frozen=True) Claim(schedule_id: int, intended_at: datetime, manual: bool)`.
  - `claim(db, schedule_id, old: datetime, new: datetime, *, manual: bool) -> bool`. This is one conditional UPDATE:
    - scheduled: `WHERE id = :id AND status = 'active' AND next_run_at = :old`, setting `next_run_at = :new`;
    - manual: `WHERE id = :id AND send_now_at = :old`, setting `send_now_at = NULL`.

    It commits, and returns `rowcount == 1`.
  - `claim_due(db, now) -> list[Claim]`. It takes active schedules with `next_run_at <= now` or `send_now_at IS NOT NULL`, in `next_run_at` order, at most 200 a tick. A scheduled claim's `intended_at` is `latest_due(...)`, and its `new` is `next_run(schedule, tenant, now)`. A manual claim's `intended_at` is `now`.
  - `@dataclass(frozen=True) RunPlan`: `run_id`, `schedule_id`, `tenant_id`, `template_id`, `report_key`, `owner_user_id`, `owner_name`, `organisation`, `template_name`, `period_first`, `period_last`, `period_label`, `intended_at`, `delivery`, `fmt`, `manual`, `epoch`, and `recipients: tuple[int, ...]` (membership ids).
  - `prepare_run(db, claim: Claim) -> RunPlan | None`, in this order:
    1. The schedule is gone: None. Otherwise compute `period = period_for(...)` on `claim.intended_at` now, so every run row below has its days.
    2. `Tenant.is_active` False: write a run row with status `skipped` and reason `organisation_off`, audit `reports.schedule_skipped` with that reason, and return None. The schedule isn't paused.
    3. Owner checks, each a `pause` plus None:
       - `not owner.is_active`, a membership-less owner who is no longer an operator, a `resolve_scope` `HTTPException`, a missing `REPORTS_VIEW`/`REPORTS_SCHEDULE` (or `REPORTS_EXPORT` in attachment mode), or a recipient whose `membership_id` isn't `owner_membership_id` while the owner lacks `REPORTS_SHARE`: `owner_access`;
       - `visible_template` 404: `template_hidden`;
       - `template.version != schedule.template_version`: `template_changed`;
       - `range_problem(...)`: `range`;
       - `MissingDepartment`: `missing_department`; `Unreadable` (Project 5's `StaleDefinition` included): `unreadable`; `OutsideDepartments`: `owner_access`;
       - no recipient rows: `no_recipients`.
    4. Insert a `ReportScheduleRun` with status `sending`. On `IntegrityError`, roll back and return None: that period was already sent.

    Both run inserts (steps 2 and 4) set `period_first_day=period.first_day`, `period_last_day=period.last_day`, `intended_at=claim.intended_at` and `manual=claim.manual`. Without `manual`, a Send now run would hit the unique index of the scheduled one.
  - `finish_run(db, run_id, *, sent: int, skipped: int, failed: int, reason: str | None = None) -> None`:
    - status: `failed` when `reason` is set or (`failed > 0 and sent == 0`); `sent` when `sent > 0`; otherwise `skipped`;
    - a `failed` run adds 1 to `consecutive_failures`, and at `PAUSE_AFTER_FAILURES` it calls `pause(..., "failures")`;
    - a `sent` run sets it back to 0;
    - sets `last_run_at`.
  - `fail_interrupted(db, now) -> int`:
    - runs still `sending` that were created more than an hour before `now` become `failed` with reason `interrupted`, counted as failures;
    - it unlinks `schedule-*` files older than an hour in each tenant's `exports_dir`.

- [ ] **Step 1: Write the failing tests.** The fixture `org` in `tests/test_report_schedule_dispatch.py` sets up:
  - the conftest `tenant` ("Test Corp"), switched to `Asia/Dubai`, so the conftest `manager` and friends belong to it;
  - `owner` (Owner);
  - a template owned by the owner, `call_detail` with `{"range": "yesterday"}`, shared with department `billing`;
  - a daily 08:00 schedule to the owner, with `next_run_at = datetime(2026, 11, 24, 4, 0)`.
  ```python
  def test_schedule_claim_is_conditional(db, org):
      s = org.schedule
      assert claim(db, s.id, s.next_run_at, datetime(2026, 11, 25, 4), manual=False) is True
      assert claim(db, s.id, datetime(2026, 11, 24, 4), datetime(2026, 11, 25, 4), manual=False) is False

  def test_restart_does_not_double_send(db, org):
      plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
      assert plan.period_first == date(2026, 11, 23)
      assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None  # same period
      assert db.scalar(select(func.count()).select_from(ReportScheduleRun)) == 1

  def test_downtime_sends_latest_period_only(db, org):
      org.schedule.next_run_at = datetime(2026, 11, 20, 4); db.commit()
      claims = claim_due(db, datetime(2026, 11, 24, 10, 0))
      assert claims == [Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)]
      db.refresh(org.schedule)
      assert org.schedule.next_run_at == datetime(2026, 11, 25, 4)
      assert claim_due(db, datetime(2026, 11, 24, 10, 0)) == []

  def test_worker_skips_disabled_operator_owner(db, org, super_admin):
      s = make_schedule(db, make_template(db, org.tenant, super_admin, share_departments=["billing"]),
                        super_admin, [org.owner])
      super_admin.is_active = False; db.commit()
      assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
      db.refresh(s)
      assert (s.status, s.paused_reason) == ("paused", "owner_access")
      line = last_audit(db, "reports.schedule_paused")
      assert line.actor_id == super_admin.id and line.actor_role == "schedule"

  def test_inactive_tenant_sends_nothing_even_for_operator(db, org, super_admin):
      s = make_schedule(db, make_template(db, org.tenant, super_admin, share_departments=["billing"]),
                        super_admin, [org.owner])
      org.tenant.is_active = False; db.commit()
      assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
      run = db.scalars(select(ReportScheduleRun).where(ReportScheduleRun.schedule_id == s.id)).one()
      assert (run.status, run.reason) == ("skipped", "organisation_off")
      assert db.get(ReportSchedule, s.id).status == "active"
      assert last_audit(db, "reports.schedule_skipped").details["reason"] == "organisation_off"

  @pytest.mark.parametrize("change", ["membership_off", "account_off", "role_staff", "export_off_attachment",
                                      "share_lost_with_others"])
  def test_schedule_pauses_when_owner_deactivated_or_downgraded(db, org, change):
      m = make_member(db, org.tenant, "mgr@test.com", MemberRole.admin)   # an Admin: holds reports.share
      to = [m, org.owner] if change == "share_lost_with_others" else [m]
      s = make_schedule(db, make_template(db, org.tenant, m, share_departments=["billing"]), m, to,
                        delivery="attachment")
      apply_change(db, m, change)
      # apply_change: membership is_active off / User.is_active off / roles.assign staff /
      # roles.assign manager with can_export off / roles.assign manager (schedule, no share)
      assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
      db.refresh(s)
      assert (s.status, s.paused_reason, s.next_run_at) == ("paused", "owner_access", None)

  def test_schedule_pauses_when_template_unshared_from_owner(db, org, manager):
      t = make_template(db, org.tenant, org.owner, share_departments=["billing"])
      s = make_schedule(db, t, manager, [manager])
      db.execute(delete(ReportTemplateShare).where(ReportTemplateShare.template_id == t.id)); db.commit()
      assert prepare_run(db, Claim(s.id, datetime(2026, 11, 24, 4), False)) is None
      assert db.get(ReportSchedule, s.id).paused_reason == "template_hidden"

  def test_version_mismatch_pauses_at_run(db, org):
      org.template.version += 1; db.commit()
      assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
      assert db.get(ReportSchedule, org.schedule.id).paused_reason == "template_changed"

  def test_schedule_pauses_when_template_names_removed_department(db, org):
      org.template.filters = {"range": "yesterday", "departments": ["sales"]}; db.commit()   # no such department
      assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
      assert db.get(ReportSchedule, org.schedule.id).paused_reason == "missing_department"

  def test_schedule_pauses_when_template_is_unreadable(db, org):
      org.template.filters = {"range": "yesterday", "outcomes": ["no-such-outcome"]}; db.commit()  # Project 1's Unreadable
      assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
      assert db.get(ReportSchedule, org.schedule.id).paused_reason == "unreadable"

  def test_schedule_with_no_recipients_pauses(db, org):
      db.execute(delete(ReportScheduleRecipient)); db.commit()
      assert prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False)) is None
      assert db.get(ReportSchedule, org.schedule.id).paused_reason == "no_recipients"

  def test_three_failed_runs_pause(db, org):
      for day in (24, 25, 26):
          plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, day, 4), False))
          finish_run(db, plan.run_id, sent=0, skipped=0, failed=1)
      s = db.get(ReportSchedule, org.schedule.id)
      assert (s.status, s.paused_reason, s.consecutive_failures) == ("paused", "failures", 3)

  def test_interrupted_runs_fail_and_leftover_files_go(db, org):
      plan = prepare_run(db, Claim(org.schedule.id, datetime(2026, 11, 24, 4), False))
      leftover = exports_dir(org.tenant.id) / "schedule-abc.csv"; leftover.write_text("x")
      os.utime(leftover, (time.time() - 7200,) * 2)
      assert fail_interrupted(db, utcnow() + timedelta(hours=2)) == 1
      assert db.get(ReportScheduleRun, plan.run_id).reason == "interrupted" and not leftover.exists()
  ```
  `apply_change(db, member, change)` goes in `tests/schedule_helpers.py`, as do `last_audit` and the `org` fixture's builder.
- [ ] **Step 2: Run** `tests/test_report_schedule_dispatch.py`. Expected: FAIL (`ImportError: claim`).
- [ ] **Step 3: Implement** as in Interfaces. Audit lines written here use `audit_service.record(db, action, tenant_id=schedule.tenant_id, actor=owner_user, actor_role="schedule", target_type="report_schedule", target_id=schedule.id, details={...})`. A `paused` line carries `{"template_id", "reason"}`.
- [ ] **Step 4: Run** the same tests, plus `tests/test_report_schedules.py`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/schedules.py tests/schedule_helpers.py tests/test_report_schedule_dispatch.py
  git commit -m "feat(reports): claim due schedules once, re-check the owner, pause and record each run

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 8: Sending: each recipient's own copy, through the worker, by TLS mail

**Files:**
- Modify: `backend/services/reports/schedules.py`. Add `dispatch_due`, the recipient decisions and `jobs()`.
- Modify: `backend/main.py:87-88`. Register `schedules.jobs(SessionLocal)` after the webhook jobs.
- Test: `tests/test_report_schedule_send.py` (new)

**Interfaces:**
- Consumes:
  - `RenderSpec` and `render_to_file` (Project 2).
  - The running pool, `worker.render_pool` (Project 2; see "Depends on"). When `pool` isn't passed, `dispatch_due` uses it, and while `render_pool.started` is False it claims nothing and returns 0. A `render.AccessChanged` from `pool.run` is a `no_access` skip for that recipient.
  - `exports_dir`; `Tenant.report_epoch`; `Attachment` and `send_email_sync` (Project 0); `resolve_smtp_config` and `is_encrypted` (`services/email_service.py:49`, `:34`).
  - Task 6's `format_report_email`; Task 7's `claim_due`, `prepare_run`, `finish_run` and `fail_interrupted`.
  - `render.row_cap_for(fmt)` (Project 2; see "Depends on").
- Produces:
  - `@dataclass(frozen=True) Recipient(membership_id: int, user_id: int, email: str, mode: Literal["link", "attachment"], fmt: str, downgraded: str | None, spec: RenderSpec)`.
  - `recipient_for(db, plan: RunPlan, membership_id: int) -> Recipient | str`, which returns a `Recipient` or a skip reason:
    - membership missing, switched off or not accepted, `membership.tenant_id != plan.tenant_id`, or the account off: `inactive`;
    - `resolve_scope` raises, or the scope it returns has `rscope.membership_id != membership_id`: `no_access`;
    - no `REPORTS_VIEW`: `no_reports_view`;
    - `visible_template` 404: `template_not_shared`;
    - `template_request` in `rscope` raises any `TemplateRefused` (for example `OutsideDepartments`): `no_access`.

    Otherwise:
    - The request is `template_request(db, rscope, template, 1, template.sort, template.desc)`, with its filters copied as `range="custom", date_from=plan.period_first, date_to=plan.period_last`.
    - Attachment mode applies when `plan.delivery == "attachment"`, `rscope.can(REPORTS_EXPORT)` (else downgrade `no_export`) and the address's domain, `email.rsplit("@", 1)[1].lower()`, is in `tenant.report_attachment_domains` (else downgrade `domain`).
    - The spec is `RenderSpec(tenant_id=plan.tenant_id, user_id=user.id, membership_id=membership_id, report_key=plan.report_key, template_id=plan.template_id, request_json=request.model_dump_json(), fmt=plan.fmt if attachment else "csv", row_cap=render.row_cap_for(fmt), epoch=plan.epoch, mask_forced=attachment, fingerprint=exports.scope_fingerprint(rscope), needs_export=attachment)`. `needs_export=False` lets Project 2's `load_scope` build a link recipient's row count without `reports.export`; the file is deleted, never sent.
  - `async dispatch_due(now: datetime, *, session_factory=SessionLocal, pool: RenderPool | None = None) -> int`. It returns the number of runs handled.
  - `jobs(session_factory) -> list[Job]`, which is `[Job("report-schedules", _tick, every=DISPATCH_EVERY)]`. `_tick` is an `async def` that calls `dispatch_due(utcnow(), session_factory=session_factory)`.

- [ ] **Step 1: Write the failing tests.**
  - **Fixture `org`** (Asia/Dubai):
    - owner;
    - `full`: a Manager at `full@allowed.test`;
    - `billing_only`: a Manager at `billing@allowed.test`, `departments=["billing"]`;
    - `no_calls`: a custom role with `reports.view` and `reports.export` but no `calls.view`, at `nocalls@allowed.test`;
    - `no_export`: a Manager with `can_export=False`, at `noexport@allowed.test`;
    - `outside`: a Manager at `ann@gmail.test`.
    - Template: `call_detail`, `{"range": "yesterday"}`, shared with department `billing` and with the custom role.
    - Calls: on 2026-11-23 Dubai time, one billing call and one support call, `caller_id="+971501234567"`, `callback_number="+971509876543"`.
    - `report_attachment_domains=["allowed.test"]`.
    - Schedule: daily 08:00, attachment, csv, to all five, `next_run_at=datetime(2026, 11, 24, 4)`. `plan.recipients` is in membership id order, and `full` is made first, so `full`'s copy is always built first.
  - **Fixture `mail`:**
    - patches `email_service.resolve_smtp_config` to `SmtpConfig("smtp.test", 587, None, None, "no-reply@test.keevah.ai", use_tls=True)`;
    - patches `email_service.send_email_sync` to append `{"to", "subject", "text", "html", "files": [(a.filename, a.path.read_bytes()) for a in attachments or []]}`;
    - sets `settings.public_base_url` to `https://app.keevah.test`.
  - **`FakePool(size=None, on_run=None)`** records each `(spec, out_path)` in `.calls` and writes `"rows\n"` to `out_path`, or `size` bytes when that is set. Before returning it calls `on_run(n)`, where `n` is the 1-based count of `run` calls so far. It returns `RenderOutcome(rows=1, truncated=False)`.
  - **`InlinePool`** calls `render.render_to_file(spec, out_path)` in-process, bound to the test engine the way Project 2's tests bind it. If `render_to_file` takes no session factory, patch `backend.services.reports.render.SessionLocal` to `sessionmaker(bind=engine)`.
  - Every test calls `await dispatch_due(datetime(2026, 11, 24, 4, 0, 30), session_factory=sessionmaker(bind=engine), pool=...)`, through a `run(org, pool)` helper.
  - Also in `tests/schedule_helpers.py`:
    - `one(mail, to)` returns the one email to that address;
    - `sent_line(org, to)` and `skipped_line(org, membership_id)` return the audit line;
    - `latest_run(db)`;
    - `erase_now(engine, tenant_id)` calls Project 2's `epoch.bump` in its own session and commits;
    - `CountingExecutor(ThreadPoolExecutor)` counts `submit` calls in `.submitted`.
  ```python
  async def test_scheduled_report_renders_in_each_recipients_scope(org, mail, inline_pool):
      await run(org, inline_pool)
      csv_of = {m["to"]: m["files"][0][1].decode("utf-8-sig") for m in mail if m["files"]}
      assert "Billing" in csv_of["billing@allowed.test"] and "Support" not in csv_of["billing@allowed.test"]
      assert "Support" in csv_of["full@allowed.test"]
      assert "Summary" in csv_of["full@allowed.test"].splitlines()[0]          # calls.view: the column is there
      assert "Summary" not in csv_of["nocalls@allowed.test"].splitlines()[0]   # no calls.view: no summary column
      assert all("+971501234567" not in text and "+971509876543" not in text for text in csv_of.values())
      assert mask_number("+971501234567") in csv_of["full@allowed.test"]      # masked, not just missing
      assert mask_number("+971509876543") in csv_of["full@allowed.test"]

  async def test_each_recipient_gets_their_own_spec(org, mail, fake_pool):
      await run(org, fake_pool)
      specs = {s.user_id: s for s, _ in fake_pool.calls}
      assert specs[org.billing_only.id].membership_id == mid(org.billing_only)
      assert {s.tenant_id for s in specs.values()} == {org.tenant.id}
      attached = {org.full.id, org.billing_only.id, org.no_calls.id}          # export and an allowed domain
      assert {u for u, s in specs.items() if s.mask_forced} == attached        # every attachment masked
      assert {s.fmt for s in specs.values()} == {"csv"}                        # the schedule's format; links count by CSV
      req = ReportRequest.model_validate_json(specs[org.full.id].request_json)
      assert (req.filters.range, req.filters.date_from, req.filters.date_to) == \
          ("custom", date(2026, 11, 23), date(2026, 11, 23))

  async def test_attachment_withheld_from_recipient_without_export(org, mail, fake_pool):
      await run(org, fake_pool)
      email = one(mail, "noexport@allowed.test")
      assert email["files"] == [] and "Open it in Keevah" in email["text"]
      assert sent_line(org, "noexport@allowed.test").details["downgraded"] == "no_export"

  async def test_attachment_not_sent_outside_allowed_domains(org, mail, fake_pool):
      await run(org, fake_pool)
      assert one(mail, "ann@gmail.test")["files"] == []
      assert sent_line(org, "ann@gmail.test").details["downgraded"] == "domain"

  async def test_attachment_domain_match_is_exact_and_case_insensitive(org, mail, fake_pool, db):
      org.full.email = "Full@ALLOWED.test"; org.outside.email = "ann@mail.allowed.test"; db.commit()
      await run(org, fake_pool)
      assert one(mail, "Full@ALLOWED.test")["files"] and not one(mail, "ann@mail.allowed.test")["files"]

  async def test_deactivated_member_not_emailed(org, mail, fake_pool, db):
      org.full.memberships[0].is_active = False; db.commit()
      await run(org, fake_pool)
      assert not [m for m in mail if m["to"] == "full@allowed.test"]
      assert skipped_line(org, mid(org.full)).details["reason"] == "inactive"

  async def test_role_change_removing_reports_view_drops_recipient(org, mail, fake_pool, db):
      roles.assign(org.full.memberships[0], roles.builtin(db, "staff")); db.commit()
      await run(org, fake_pool)
      assert skipped_line(org, mid(org.full)).details["reason"] == "no_reports_view"

  async def test_recipient_whose_template_refuses_is_skipped(org, mail, fake_pool, db):
      org.template.filters = {"range": "yesterday", "departments": ["support"]}; db.commit()  # billing_only: OutsideDepartments
      await run(org, fake_pool)
      assert skipped_line(org, mid(org.billing_only)).details["reason"] == "no_access"
      assert one(mail, "full@allowed.test")  # the others still get theirs

  async def test_all_recipients_skipped_is_not_a_failure(org, mail, fake_pool, db):
      for m in org.recipients:
          roles.assign(m.memberships[0], roles.builtin(db, "staff"))
      db.commit()
      await run(org, fake_pool)
      s = db.get(ReportSchedule, org.schedule.id)
      assert (latest_run(db).status, s.consecutive_failures, s.status) == ("skipped", 0, "active")

  async def test_report_email_refused_without_tls(org, mail, fake_pool, db, monkeypatch):
      monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: SmtpConfig(
          "smtp.test", 587, None, None, "x@test", use_tls=False))
      await run(org, fake_pool)
      assert mail == [] and fake_pool.calls == []                # nothing built either
      assert (latest_run(db).status, latest_run(db).reason) == ("failed", "no_tls")
      assert last_audit(db, "reports.schedule_failed").details["reason"] == "no_tls"

  async def test_oversize_attachment_falls_back_to_link(org, mail, monkeypatch):
      await run(org, FakePool(size=10 * 1024 * 1024 + 1))
      assert one(mail, "full@allowed.test")["files"] == []
      assert sent_line(org, "full@allowed.test").details["downgraded"] == "too_large"

  async def test_attachment_file_name_is_key_and_time_only(org, mail, fake_pool):
      await run(org, fake_pool)
      assert one(mail, "full@allowed.test")["files"][0][0] == "call-detail-20261124-040000.csv"

  async def test_sent_files_are_deleted_after_each_send(org, mail, fake_pool):
      await run(org, fake_pool)
      assert fake_pool.calls and not any(path.exists() for _, path in fake_pool.calls)
      assert list(exports_dir(org.tenant.id).glob("schedule-*")) == []

  async def test_attachment_rebuilt_when_erase_runs_during_build(org, mail, db, engine):
      pool = FakePool(on_run=lambda n: n == 1 and erase_now(engine, org.tenant.id))  # an erase during the first build
      await run(org, pool)
      first, again = pool.calls[0][0], pool.calls[1][0]
      assert again.user_id == first.user_id and again.epoch == first.epoch + 1   # rebuilt with the new epoch
      assert len([m for m in mail if m["files"]]) == 3                           # and still sent, once each

  async def test_erase_during_both_builds_skips_recipient(org, mail, db, engine):
      pool = FakePool(on_run=lambda n: n in (1, 2) and erase_now(engine, org.tenant.id))
      await run(org, pool)
      assert pool.calls[0][0].user_id == pool.calls[1][0].user_id == org.full.id
      assert skipped_line(org, mid(org.full)).details["reason"] == "erased_during_build"
      assert not [m for m in mail if m["to"] == "full@allowed.test"]             # nothing sent to them at all
      assert not any(path.exists() for _, path in pool.calls)

  async def test_erase_between_render_and_send_rebuilds(org, mail, fake_pool, db, engine, monkeypatch):
      original, erased = schedules.format_report_email, []
      def erase_then_format(**kw):                                               # runs after the render, before the send
          if kw["attachment_format"] and not erased:                             # the first attachment: full's
              erased.append(erase_now(engine, org.tenant.id))
          return original(**kw)
      monkeypatch.setattr(schedules, "format_report_email", erase_then_format)
      await run(org, fake_pool)
      first, again = fake_pool.calls[0][0], fake_pool.calls[1][0]
      assert again.user_id == first.user_id == org.full.id and again.epoch == first.epoch + 1
      assert len([m for m in mail if m["to"] == "full@allowed.test"]) == 1       # the rebuilt copy, once

  async def test_schedule_send_audited_per_recipient_in_owners_name(org, mail, fake_pool, db):
      org.template.filters = {"range": "yesterday", "caller_number": "+971501234567"}; db.commit()
      await run(org, fake_pool)
      lines = db.scalars(select(AuditEvent).where(AuditEvent.action == "reports.schedule_sent")).all()
      assert len(lines) == 5 and {l.actor_id for l in lines} == {org.owner.id}
      assert {l.actor_role for l in lines} == {"schedule"}
      assert {l.details["delivery"] for l in lines} == {"attachment", "link"}
      assert all("+971501234567" not in json.dumps(l.details) for l in lines)
      assert lines[0].details["period"] == {"from": "2026-11-23", "to": "2026-11-23"}

  async def test_recipient_membership_in_another_organisation_is_skipped(org, mail, fake_pool, db, outsider):
      row = db.scalars(select(ReportScheduleRecipient).where(ReportScheduleRecipient.membership_id == mid(org.full))).one()
      row.membership_id = outsider.memberships[0].id; db.commit()                # the database allows it; only create checks
      await run(org, fake_pool)
      assert skipped_line(org, outsider.memberships[0].id).details["reason"] == "inactive"
      assert not [m for m in mail if m["to"] == outsider.email]

  async def test_dispatch_holds_no_default_executor_thread(org, mail, fake_pool):
      loop = asyncio.get_running_loop()
      counting = CountingExecutor(); loop.set_default_executor(counting)
      await run(org, fake_pool)
      assert counting.submitted == 0 and mail

  async def test_dispatch_renders_through_the_pool_only(org, mail, fake_pool, monkeypatch):
      monkeypatch.setattr(render, "render_to_file", lambda *a, **k: pytest.fail("rendered in-process"))
      await run(org, fake_pool)
      assert len(fake_pool.calls) == 5
  ```
- [ ] **Step 2: Run** `tests/test_report_schedule_send.py`. Expected: FAIL (`ImportError: dispatch_due`).
- [ ] **Step 3: Implement.**
  - `_MAIL_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="report-mail")`. Every database call and `send_email_sync` runs through `loop.run_in_executor(_MAIL_POOL, ...)`, each with its own short session. Nothing uses `asyncio.to_thread`.
  - Call the mail functions through the module, as `email_service.resolve_smtp_config(...)`, `email_service.is_encrypted(...)` and `email_service.send_email_sync(...)` (`from backend.services import email_service`), and the email as `format_report_email` looked up in this module. The tests patch those names; a `from ... import` of the functions would miss the patches.
  - `dispatch_due`:
    1. Off the loop, call `fail_interrupted` and then `claim_due`.
    2. For each claim, call `prepare_run`. When it returns None, go to the next claim.
    3. Resolve the SMTP config. If there is none, call `finish_run(reason="no_server")`. If it isn't encrypted, call `finish_run(reason="no_tls")`. Either way, audit `reports.schedule_failed` and render nothing.
    4. For each recipient in `plan.recipients`:
       - call `recipient_for`;
       - a string answer is a skip, audited as `reports.schedule_skipped` with `{schedule_id, template_id, period, recipient, reason}`;
       - otherwise set `out = exports_dir(tenant_id) / f"schedule-{secrets.token_urlsafe(16)}.{fmt}"` and `outcome = await pool.run(spec, out)`;
       - if `out.stat().st_size > ATTACHMENT_MAX_BYTES`, downgrade to `too_large`;
       - format the email with Task 6;
       - for an attachment, the send is one `_MAIL_POOL` call that re-reads `Tenant.report_epoch` in its own session immediately before `send_email_sync`. If the epoch changed since the spec was built, it sends nothing and says so. The loop then unlinks the file and renders once more with the new epoch, then formats and checks again. If it changed a second time, the recipient is skipped with `erased_during_build` and nothing is sent to them. A caller erase only removes tracked export files, so this check and the `finally` below are what keep an erased caller out of these `schedule-*` files;
       - after a send, audit `reports.schedule_sent` with `{schedule_id, template_id, report, period: {"from", "to"}, recipient: membership_id, to: email, delivery, format (attachment only), rows, downgraded, manual, filters: audit_filters(<the filters used>)}`;
       - a `(False, reason)` from sending is a `send_failed` skip that counts in `failed`;
       - unlink `out` in a `finally`.
    5. Call `finish_run`.
  - In the lifespan (`main.py`), add `for job in schedules.jobs(SessionLocal): scheduler.add(job)`, with the comment `# scheduled report emails: only where the timed jobs run`.
- [ ] **Step 4: Run** the same tests, plus `tests/test_report_schedule_dispatch.py`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/schedules.py backend/main.py tests/test_report_schedule_send.py
  git commit -m "feat(reports): send each recipient their own copy, through the worker, by TLS mail only

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 9: Template edits and time-zone changes reach their schedules

**Files:**
- Modify: `backend/services/reports/schedules.py`. Add `template_edited` and `replan_tenant`.
- Modify: `backend/routers/report_templates.py` (Project 1). Both places that raise `version` call `schedules.template_edited(db, template, scope.user)` right after the bump, before the commit:
  - the `PATCH "/{template_id}"` handler;
  - the `PUT "/{template_id}/shares"` handler, after its `set_shares` call (`backend/services/reports/templates.py`) and the bump that follows it (Project 1 plan, Task 4: "then `set_shares`; it bumps `version`").
- Modify: `backend/routers/tenants.py:314`. Once `changed` is computed: `if "time_zone" in changed: schedules.replan_tenant(db, tenant, utcnow())`.
- Test: `tests/test_report_schedules.py`

**Interfaces:**
- Produces:
  - `template_edited(db, template, editor: User) -> int`. For each active schedule on the template:
    - one the editor owns gets its `template_version` updated;
    - any other is paused with `template_changed`, with an audit line whose actor is the schedule's owner and `actor_role="schedule"`.

    It returns the number paused and doesn't commit.
  - `replan_tenant(db, tenant, now) -> int`. Every active schedule in the tenant gets `next_run_at = next_run(schedule, tenant, now)`.

- [ ] **Step 1: Write the failing tests.**
  ```python
  def test_template_edit_by_someone_else_pauses_schedule(admin_client, db, tenant, owner, admin):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      s = make_schedule(db, t, owner, [owner])
      assert edit_template(admin_client, t.id, name="Weekly calls (all)").status_code == 200  # Project 1's route
      db.refresh(s)
      assert (s.status, s.paused_reason) == ("paused", "template_changed")

  def test_share_change_by_someone_else_pauses_schedule(admin_client, db, tenant, owner):
      t = make_template(db, tenant, owner, share_departments=["billing"])
      s = make_schedule(db, t, owner, [owner])
      r = admin_client.put(f"/api/reports/templates/{t.id}/shares", json={"roles": [], "departments": []}, headers=H)
      assert r.status_code == 200
      db.refresh(s)
      assert (s.status, s.paused_reason) == ("paused", "template_changed")

  def test_owner_edit_keeps_schedule_running(owner_client, db, tenant, owner):
      t = make_template(db, tenant, owner)
      s = make_schedule(db, t, owner, [owner])
      assert edit_template(owner_client, t.id, name="Renamed").status_code == 200
      db.refresh(s); db.refresh(t)
      assert s.status == "active" and s.template_version == t.version

  def test_time_zone_change_moves_next_runs(owner_client, db, tenant, owner):
      tenant.time_zone = "Asia/Dubai"; db.commit()
      s = make_schedule(db, make_template(db, tenant, owner), owner, [owner], every="day", at="08:00")
      s.next_run_at = next_run(s, tenant, utcnow()); db.commit()
      assert owner_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"time_zone": "Europe/London"}).status_code == 200
      db.refresh(s)
      local = s.next_run_at.replace(tzinfo=UTC).astimezone(ZoneInfo("Europe/London"))
      assert local.strftime("%H:%M") == "08:00" and s.next_run_at > utcnow()
  ```
  `H = {"X-CSRF-Token": "test-csrf-token"}`, as in `tests/test_org_erasure.py:75`. `edit_template` is Project 1's PATCH:
  ```python
  def edit_template(client, template_id, **change):
      t = client.get(f"/api/reports/templates/{template_id}").json()
      return client.patch(f"/api/reports/templates/{template_id}", json={"version": t["version"], **change}, headers=H)
  ```
- [ ] **Step 2: Run** `tests/test_report_schedules.py`. Expected: the four new tests FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Pass the editor as `scope.user`.
- [ ] **Step 4: Run** the same tests, plus `tests/test_tenants_router.py` and `tests/test_report_templates_router.py` (Project 1). Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/services/reports/schedules.py backend/routers/tenants.py backend/routers/report_templates.py tests/test_report_schedules.py
  git commit -m "feat(reports): a template edited by someone else pauses its schedules; zone changes move them

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 10: Allowed email domains for report attachments (setting)

**Files:**
- Modify: `backend/schemas/tenant.py:233-311` (`TenantUpdate`) and `:317` (`TenantOut`).
- Modify: `backend/permissions.py:183-205`. Add `"report_attachment_domains": Cap.SETTINGS_RECEPTION` to `TENANT_FIELD_CAPS`. That capability is only the first gate: custom roles can hold it.
- Modify: `backend/routers/tenants.py`. In `_check_fields` (`:139`), a changed `report_attachment_domains` also needs `scope.is_operator or scope.role.full_access` (Owner or Admin), else 403 "Only an Owner or Admin can change the allowed email domains." In the update handler, pop it from `changed` (next to `email_include_transcript`, `:315`) and audit it on its own as `tenant.report_attachment_domains_changed` with `{"before": [...], "after": [...]}`. Domains aren't caller data, so both lists are recorded.
- Modify: `frontend/src/types/api.ts:476,536`. Add `report_attachment_domains?: string[]` to `Tenant` and `TenantUpdate`.
- Modify: `frontend/src/features/settings/settings-form.ts`:
  - `SECTIONS` (:40-57): add `{ id: "report-attachments", label: "Report attachments", page: "email", cap: "settings.reception" }` after `notifications`;
  - `canUseSection`: for `report-attachments`, also require `me.is_super_admin` or `me.active?.role` of `"owner"` or `"admin"`, as the server does;
  - `FIELD_SECTIONS` (:74);
  - `makeSchema` (:526);
  - `valuesFrom` (:662);
  - `buildPayload` (:767);
  - `FIELD_CAPS` (:832);
  - `FIELD_LABELS` (:913).
- Create: `frontend/src/features/settings/ReportAttachmentsSection.tsx`
- Modify: `frontend/src/features/settings/SettingsForm.tsx:209`. Add `case "report-attachments"`.
- Modify: `frontend/src/features/settings-search/index.ts:253`. Add an entry.
- Test: `tests/test_tenants_router.py`, `tests/test_tenant_field_caps.py`, `frontend/src/features/settings/settings-form.test.ts`, `frontend/src/features/settings/SettingsPages.test.tsx`

**Interfaces:**
- Produces:
  - `TenantUpdate.report_attachment_domains: list[str] | None = Field(None, max_length=20)`. A `mode="before"` validator:
    - strips each entry, drops a leading `@`, lower-cases it and removes duplicates, keeping the order;
    - checks each against `^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$`;
    - otherwise raises "Enter domains like example.com, one per line.".
  - `TenantOut.report_attachment_domains: list[str] = []`.
  - Frontend form value `report_attachment_domains: string`, one domain per line.

- [ ] **Step 1: Write the failing tests.**
  ```python
  def test_domains_are_tidied(admin_client, db, tenant):
      r = admin_client.put(f"/api/tenants/{tenant.id}", headers=H,
                           json={"report_attachment_domains": [" @Example.COM ", "example.com", "harbour.ae"]})
      assert r.status_code == 200 and r.json()["report_attachment_domains"] == ["example.com", "harbour.ae"]
      bad = admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["*.evil"]})
      assert bad.status_code == 422

  def test_managers_cannot_widen_attachment_domains(manager_client, tenant):
      r = manager_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["gmail.com"]})
      assert r.status_code == 403

  def test_domain_change_audited_with_both_lists(admin_client, db, tenant):
      admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["harbour.ae"]})
      admin_client.put(f"/api/tenants/{tenant.id}", headers=H, json={"report_attachment_domains": ["example.com"]})
      line = last_audit(db, "tenant.report_attachment_domains_changed")
      assert line.details == {"before": ["harbour.ae"], "after": ["example.com"]}
  ```
  In `tests/test_tenant_field_caps.py`, with `custom_role` from `tests/test_roles.py:24`:
  ```python
  def test_custom_role_with_reception_settings_cannot_set_attachment_domains(app, db, tenant):
      role = custom_role(db, tenant, "Front desk lead", Cap.SETTINGS_VIEW, Cap.SETTINGS_RECEPTION)
      member = make_member(db, tenant, "lead@test.com", MemberRole.staff)
      roles.assign(member.memberships[0], role); db.commit()
      client = authenticate(TestClient(app), member)
      r = client.put(url(tenant), json={"report_attachment_domains": ["gmail.com"]}, headers=H)
      assert (r.status_code, r.json()["detail"]) == (403, "Only an Owner or Admin can change the allowed email domains.")
      assert client.put(url(tenant), json={"notification_email": "desk@test.com"}, headers=H).status_code == 200
  ```
  Frontend:
  - In `settings-form.test.ts`, `"Example.com\nharbour.ae\n"` builds `["Example.com", "harbour.ae"]`, and the server tidies it.
  - `"not a domain"` fails with the same message as the server.
  - `SettingsPages.test.tsx`: the Email summaries page shows **Report attachments** to an Owner, and not to a Manager or to a custom role holding `settings.reception`.
- [ ] **Step 2: Run** `tests/test_tenants_router.py tests/test_tenant_field_caps.py -k domains` and `npx vitest run src/features/settings`. Expected: FAIL.
- [ ] **Step 3: Implement.** The card is a hairline settings section titled "Report attachments". It holds a `Textarea` labelled "Allowed email domains", with this hint under it: "Scheduled reports go as a file only to members whose address is at one of these domains, one per line. Leave it empty to send links only." The settings-search entry is `{ ...EMAIL_SUMMARIES, label: "Report attachments", id: "report-attachments", words: ["attachments", "domains", "scheduled reports"] }`.
- [ ] **Step 4: Run** the same tests, plus `tests/test_permissions.py tests/test_tenant_field_caps.py`, `npx tsc -b --noEmit` and `npm run lint`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/schemas/tenant.py backend/permissions.py backend/routers/tenants.py tests/test_tenants_router.py tests/test_tenant_field_caps.py frontend/src/types/api.ts frontend/src/features/settings/settings-form.ts frontend/src/features/settings/settings-form.test.ts frontend/src/features/settings/ReportAttachmentsSection.tsx frontend/src/features/settings/SettingsForm.tsx frontend/src/features/settings/SettingsPages.test.tsx frontend/src/features/settings-search/index.ts
  git commit -m "feat(reports): allowed email domains for report attachments, empty by default

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 11: Shared segmented control, the schedules API client and its words

**Files:**
- Create: `frontend/src/components/common/Segmented.tsx`. Move it from `frontend/src/features/platform/BackupsPage.tsx:833-882`, unchanged, and add an optional `disabled?: boolean` per choice (50% opacity, `aria-disabled`, not selectable).
- Create: `frontend/src/components/common/Segmented.test.tsx`
- Modify: `frontend/src/features/platform/BackupsPage.tsx`. Delete the local copy and import the shared one.
- Create: `frontend/src/features/reports/schedules/types.ts`, `api.ts`, `words.ts` and `words.test.ts`.

**Interfaces:**
- Produces:
  - `Segmented<T extends string>({ name, legend, choices: Array<{ value: T; label: ReactNode; disabled?: boolean }>, value, onChange, className })`.
  - `types.ts`: `Schedule`, `ScheduleChange`, `ScheduleCreate`, `ScheduleRecipient` (`email: string | null`), `RecipientOptions` (`{ people: ScheduleRecipient[]; attachments_allowed: boolean }`) and `ReportEmail`, mirroring `backend/schemas/report_schedules.py`. Also `PauseReason`, the union of the nine reasons.
  - `api.ts`:
    - `scheduleKeys`;
    - `schedulesQuery(templateId)` (GET, with `refetchInterval` 30 s while any schedule has `send_now_pending`);
    - `recipientsQuery(templateId)`, returning `RecipientOptions`;
    - `createSchedule`, `changeSchedule`, `pauseSchedule`, `resumeSchedule`, `sendScheduleNow` and `deleteSchedule`;
    - `reportEmailsQuery()` and `stopReportEmail(id)`.
  - `words.ts`:
    - `cadenceText(s) -> string`: "Daily at 08:00", "Weekly on Monday at 08:00" or "Monthly on day 28 at 08:00".
    - `PAUSE_TEXT: Record<PauseReason, string>`:

      | Reason | Text |
      |---|---|
      | `by_owner` | "Paused" |
      | `owner_access` | "Paused: you can't schedule this report any more" |
      | `template_hidden` | "Paused: you can no longer open the template" |
      | `template_changed` | "Paused: someone else changed the template. Check it, then resume." |
      | `missing_department` | "Paused: the template names a department that no longer exists" |
      | `unreadable` | "Paused: the template's saved settings can no longer be read. Edit it, then resume." |
      | `range` | "Paused: the template's dates can't be sent on this schedule" |
      | `failures` | "Paused after 3 failed sends in a row" |
      | `no_recipients` | "Paused: nobody is left to send it to" |

    - `nextRunText(iso, zone) -> string`: "Next: Mon 30 Nov, 08:00", in the organisation's zone.

- [ ] **Step 1: Write the failing tests.**
  - `Segmented.test.tsx`: one radiogroup named by its legend. Arrow keys move the choice. A disabled choice can't be picked. Clicking calls `onChange` with the value.
  - `words.test.ts`: `cadenceText` for all three frequencies, `PAUSE_TEXT` has a key for each of the nine reasons, and `nextRunText("2026-11-30T04:00:00", "Asia/Dubai") === "Next: Mon 30 Nov, 08:00"`.
- [ ] **Step 2: Run** `npx vitest run src/components/common/Segmented.test.tsx src/features/reports/schedules/words.test.ts`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. The API calls name the tab's organisation as `reports/api.ts` does (`tenantQuery`).
- [ ] **Step 4: Run** the same tests, plus the Backups page tests (`npx vitest run src/features/platform`), `npx tsc -b --noEmit` and `npm run lint`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/components/common/Segmented.tsx frontend/src/components/common/Segmented.test.tsx frontend/src/features/platform/BackupsPage.tsx frontend/src/features/reports/schedules/types.ts frontend/src/features/reports/schedules/api.ts frontend/src/features/reports/schedules/words.ts frontend/src/features/reports/schedules/words.test.ts
  git commit -m "refactor: share the segmented choice; schedules API client and wording

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 12: Reports emailed to me (My account)

**Files:**
- Modify: `backend/routers/account.py:233`. Add two routes before the sessions block.
- Modify: `backend/services/reports/schedules.py`. Add `my_report_emails` and `unsubscribe`.
- Create: `frontend/src/features/account/ReportEmailsSection.tsx`, `frontend/src/features/account/ReportEmailsSection.test.tsx`
- Modify: `frontend/src/features/account/AccountPage.tsx:19` (after `DevicesSection`)
- Test: `tests/test_report_schedules_router.py`, `tests/test_report_schedules.py`

**Interfaces:**
- Consumes: Task 11's `reportEmailsQuery`, `stopReportEmail` (`features/reports/schedules/api.ts`), the `ReportEmail` type (`types.ts`) and `cadenceText` (`words.ts`).
- Produces:
  - `GET /auth/report-emails` → `list[ReportEmailOut]`: rows whose membership is one of the signed-in user's (`Membership.user_id == user.id`), ordered by organisation, then template name. These routes are under `/auth`, not `/api`, so they need no matrix row.
  - `DELETE /auth/report-emails/{recipient_id}` → 204. Any row that isn't theirs is a 404 "Not found".
  - `my_report_emails(db, user) -> list[ReportEmailOut]`.
  - `unsubscribe(db, user, recipient_id, request) -> None`. It audits `reports.schedule_unsubscribed`:
    - `tenant_id` is the row's;
    - `actor=user`;
    - `actor_role` is the recipient's role label, from `roles.spec_of(db, membership).label`;
    - details are `{schedule_id, template_id}`.
  - `create` and `change` (Task 4) now look up, for each membership being added, whether its user has a `reports.schedule_unsubscribed` line with this `template_id` in the tenant. Any found are listed as `re_added: [membership ids]` in the `_created` or `_changed` audit details. They are still added: the dialog says "{owner} can add you again."

- [ ] **Step 1: Write the failing tests.** In `tests/test_report_schedules.py`:
  ```python
  def test_re_adding_someone_who_stopped_is_audited(db, tenant, owner, manager):
      s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner, manager])
      rid = db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.membership_id == mid(manager)))
      unsubscribe(db, manager, rid, request=None)
      change(db, scope_of(db, owner, tenant), s, ScheduleChange(every="week", at="08:00",
                                                                 recipients=[mid(owner), mid(manager)]))
      assert last_audit(db, "reports.schedule_changed").details["re_added"] == [mid(manager)]
  ```
  In `tests/test_report_schedules_router.py`:
  ```python
  def test_unsubscribe_deletes_row_and_audits(manager_client, db, tenant, owner, manager):
      s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [owner, manager])
      [row] = manager_client.get("/auth/report-emails").json()
      assert row["template_name"] == "Weekly calls" and row["owner_name"] == "Owner"
      assert manager_client.delete(f"/auth/report-emails/{row['id']}", headers=H).status_code == 204
      assert manager_client.get("/auth/report-emails").json() == []
      assert last_audit(db, "reports.schedule_unsubscribed").details == {"schedule_id": s.id, "template_id": s.template_id}

  def test_cannot_unsubscribe_someone_else(staff_client, db, tenant, owner, manager):
      s = make_schedule(db, make_template(db, tenant, owner, share_departments=["billing"]), owner, [manager])
      rid = db.scalar(select(ReportScheduleRecipient.id).where(ReportScheduleRecipient.schedule_id == s.id))
      assert staff_client.delete(f"/auth/report-emails/{rid}", headers=H).status_code == 404
  ```
  Frontend, `ReportEmailsSection.test.tsx`:
  - It lists "Weekly calls · Weekly on Monday at 08:00 · from Ann Lee · Harbourline".
  - **Stop** opens an alert dialog with focus on Cancel. Confirming sends a DELETE and the row goes.
  - With none, it shows "No reports are emailed to you."
- [ ] **Step 2: Run** `tests/test_report_schedules.py tests/test_report_schedules_router.py -k "re_adding or unsubscribe"` and `npx vitest run src/features/account/ReportEmailsSection.test.tsx`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The section is titled "Reports emailed to me", with the description "Reports someone set up to email you. Stop any you don't want."
  - Each row reads `{template} · {cadence} · from {owner} · {organisation}`, with an outline **Stop** on the right that stacks beneath on phones.
  - The dialog title is "Stop getting {template}", with the line "{owner} can add you again." It starts on Cancel. The confirm button is "Stop getting it".
  - Errors sit inline above the buttons.
  - The cadence is Task 11's `cadenceText`.
- [ ] **Step 4: Run** the same tests, plus `npx tsc -b --noEmit`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add backend/routers/account.py backend/services/reports/schedules.py tests/test_report_schedules.py tests/test_report_schedules_router.py frontend/src/features/account/ReportEmailsSection.tsx frontend/src/features/account/ReportEmailsSection.test.tsx frontend/src/features/account/AccountPage.tsx
  git commit -m "feat(reports): Reports emailed to me, where a recipient stops a scheduled report

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 13: Schedule dialog and the schedules list on the template page; audit wording

**Files:**
- Create: `frontend/src/features/reports/schedules/ScheduleDialog.tsx`, `ScheduleDialog.test.tsx`, `SchedulesSection.tsx` and `SchedulesSection.test.tsx`.
- Modify: `frontend/src/features/reports/TemplatePage.tsx` (Project 1, routed at `reports/t/:id`). Render `<SchedulesSection template={template} />` under the report, and add a **Schedule an email** outline button in the `ReportHeader` actions next to **Save as template**. It is shown when `can(user, "reports.schedule")`, the view isn't all organisations, and the template's range isn't `custom`.
- Modify: `frontend/src/features/audit/describe.ts:42` (labels) and `:272` (summaries), plus `describe.test.ts`.

**Interfaces:**
- Consumes: Task 11's `Segmented`, `api.ts` and `words.ts`; `useCan`/`can` (`lib/capabilities.ts`); `useConfirm` (`components/common/confirm.tsx:73`); the form pattern of `RoleForm` (`features/roles/RoleDialog.tsx:57`, react-hook-form and zod).
- Produces:
  - `ScheduleDialog({ template, schedule?, open, onOpenChange })`. It has, in order:
    - **Send:** a `Segmented` with Daily · Weekly · Monthly. For a template on `this_month` or `last_month`, Daily and Weekly are `disabled`, Monthly is chosen, and the line beneath reads "A report on this month or last month can only be sent monthly."
    - **On**, for Weekly: a weekday `NativeSelect`.
    - **On day**, for Monthly: 1–28, with the InfoTip "Up to the 28th, so every month has it."
    - **At:** a time input, and under it the line "In {zone}, {organisation}'s time zone.", from `me.active.time_zone` and `me.active.tenant_name`.
    - **To:** checkboxes from `recipientsQuery(...).people`, each showing the name, and the email when the server sent one. Members with `can_open: false` are disabled, with "Can't open this template". Without `reports.share`, only "You" is listed, with "Sending it to others needs Share report templates."
    - **As:** a `Segmented` with A link · An attachment. The attachment choice is disabled, with the reason as a line beneath, when the person lacks `reports.export` ("Attachments need Download reports.") or `recipientsQuery(...).attachments_allowed` is false ("No email domains are allowed for attachments yet, so it sends a link."). Otherwise, under it: "Only people with Download reports whose address is at an allowed domain get the file. Everyone else gets a link. Caller numbers are always masked in the file."
    - **File**, for an attachment: a `Segmented` with PDF · Excel · CSV.

    Server errors sit inline under the field named in their message, or above the buttons. The buttons are Cancel and **Save schedule**.
  - `SchedulesSection({ template })` is a hairline list titled "Scheduled emails". Each row has:
    - `cadenceText`, then "To {n} people" or "To you", then "As a link" or "As {PDF} attachments".
    - A state: a dot plus a word. "Active" carries `nextRunText`. "Paused" carries `PAUSE_TEXT`.
    - The last run: "Last sent {date}: {sent} sent, {skipped} skipped".
    - Actions: Edit, Send now (only while active; its result is the status line "Sending within a minute." or the inline error), Pause or Resume, and **Delete…**. Delete opens an alert dialog that starts on Cancel. The title is "Delete the {cadence lowercased} email of {template}", with the line "It stops for everyone it goes to. This can't be undone." The button is "Delete schedule".

    A paused `template_changed` row's Resume reads "Check and resume".
  - `describe.ts`:
    - labels:

      | Action | Label |
      |---|---|
      | `reports.schedule_created` | "Scheduled a report email" |
      | `_changed` | "Changed a report email schedule" |
      | `_paused` | "Paused a report email" |
      | `_resumed` | "Resumed a report email" |
      | `_deleted` | "Deleted a report email schedule" |
      | `_sent` | "Emailed a scheduled report" |
      | `_skipped` | "Skipped a scheduled report email" |
      | `_failed` | "A scheduled report email failed" |
      | `_unsubscribed` | "Stopped getting a report email" |
      | `_send_requested` | "Asked to send a report email now" |
      | `tenant.report_attachment_domains_changed` | "Changed the allowed email domains for report attachments" |

    - summaries:
      - `_sent` reads "To {to} as {a link|PDF}, {rows} rows". A downgrade adds ", a link instead ({no Download reports | address not at an allowed domain | file over 10 MB})".
      - `_paused` reads its reason with the same words as `PAUSE_TEXT`.
      - `_skipped` and `_failed` read their reason with these words:

        | Reason | Text |
        |---|---|
        | `inactive` | "The person is no longer an active member" |
        | `no_access` | "The person can't use this organisation any more" |
        | `no_reports_view` | "The person can't see reports" |
        | `template_not_shared` | "The person can't open the template" |
        | `erased_during_build` | "Caller data was erased while it was being built" |
        | `send_failed` | "The email couldn't be sent" |
        | `organisation_off` | "The organisation is switched off" |
        | `no_server` | "No email server is set up" |
        | `no_tls` | "The email server doesn't use TLS" |
        | `interrupted` | "Keevah restarted while it was sending" |
      - `tenant.report_attachment_domains_changed` reads "From {before, or none} to {after, or none}".

- [ ] **Step 1: Write the failing tests.**
  - `ScheduleDialog.test.tsx` (msw):
    - A Manager without `reports.share` sees only "You".
    - The attachment choice is disabled with "No email domains are allowed for attachments yet, so it sends a link." when `/recipients` answers `attachments_allowed: false`.
    - For a `last_month` template, Daily and Weekly are disabled and Monthly is chosen.
    - Picking Weekly shows **On**. Saving POSTs `{template_id, every: "week", at: "08:00", weekday: 0, monthday: 1, delivery: "link", format: "pdf", recipients: [<own id>]}`.
    - A 422 "Manager can't open this template. Share it with them first." shows under **To**.
  - `SchedulesSection.test.tsx`:
    - A paused `template_changed` schedule shows a dot, "Paused: someone else changed the template. Check it, then resume." and a **Check and resume** button that POSTs `/resume`.
    - **Delete…** opens with focus on Cancel.
    - Send now shows "Sending within a minute.".
  - `describe.test.ts`: a `reports.schedule_sent` event with `downgraded: "domain"` reads "To ann@gmail.test as a link, 12 rows, a link instead (address not at an allowed domain)". A `_failed` event with `reason: "no_tls"` reads "The email server doesn't use TLS". Every new action has a label, and every skip and run reason has words.
- [ ] **Step 2: Run** `npx vitest run src/features/reports/schedules src/features/audit`. Expected: FAIL.
- [ ] **Step 3: Implement** as in Interfaces. Use `min-h-11` targets on phones (the Segmented control already has them). The rows stack below 768px, with no sideways scroll at 390px.
- [ ] **Step 4: Run** the same tests, plus `npx vitest run src/features/reports`, `npx tsc -b --noEmit` and `npm run lint`. Expected: PASS.
- [ ] **Step 5: Commit.**
  ```
  git add frontend/src/features/reports/schedules/ScheduleDialog.tsx frontend/src/features/reports/schedules/ScheduleDialog.test.tsx frontend/src/features/reports/schedules/SchedulesSection.tsx frontend/src/features/reports/schedules/SchedulesSection.test.tsx frontend/src/features/reports/TemplatePage.tsx frontend/src/features/audit/describe.ts frontend/src/features/audit/describe.test.ts
  git commit -m "feat(reports): schedule a template by email, and see, pause, resume and delete its schedules

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```

### Task 14: Docs and changelog

**Files:**
- Modify: `README.md`. Add a Roles-table row near line 416, and a "Scheduled emails" paragraph in `### Reports` (line 463).
- Modify: `docs/admin-and-settings.md`:
  - §2 inventory (line 57): extend the Reports row;
  - §4 matrix (after line 511): add a `reports.schedule` row;
  - a "Scheduled report emails" subsection under §3, after "Caller data requests" (line 372).
- Modify: `CHANGELOG.md`, under `## [Unreleased]`.

**Interfaces:** Consumes the names from Tasks 1–13; produces no code.

- [ ] **Step 1: README.**
  - Roles row: `| Schedule reports (email a saved report) | ✓ | ✓ | switch (on) | | |`.
  - The paragraph says:
    - daily, weekly or monthly at a local time;
    - members only, up to 20, each getting their own access;
    - a sign-in link by default;
    - attachments only to people with Download reports at an allowed domain, always masked, and a link over 10 MB;
    - needs an email server with TLS;
    - pauses, and why;
    - **Reports emailed to me** on My account.
- [ ] **Step 2: Admin docs.**
  - Matrix row: `` `reports.schedule`: email a saved report on a schedule (needs the template; sending to others needs `reports.share`) `` with ✓ ✓ switch (on) – –.
  - The subsection covers:
    - the dispatcher (every 30 s, only in the process with the scheduler lock);
    - one catch-up after downtime;
    - the period stored per run;
    - the setting **Allowed email domains for report attachments** (Settings → Email summaries; Owners, Admins and operators only, not custom roles with `settings.reception`; each change audited with both lists);
    - the limits (20 per organisation, 10 per person, 20 recipients, Send now 3 an hour per schedule and 10 an hour per person);
    - the pause reasons;
    - the audit actions.
- [ ] **Step 3: CHANGELOG** under `## [Unreleased]`:
  ```markdown
  ### Added
  - **Scheduled report emails.** Have a saved report template emailed daily, weekly or monthly, at a time in your organisation's zone, to up to 20 members. Each person's copy is built with their own access. It arrives as a sign-in link, or as a PDF, Excel or CSV attachment, with caller numbers masked, for people with **Download reports** at an email domain your organisation allows (Settings → Email summaries; none by default). Report emails go only through an email server that uses TLS. A schedule pauses, and says why, when its owner loses access, someone else changes the template, a department it names is removed, or it fails 3 times in a row. Recipients can stop a report under **My account → Reports emailed to me**. A new permission, **Schedule reports**, for Owners, Admins and Managers; turning off a member's export switch removes it.
  ```
- [ ] **Step 4: Check.** Run `git diff --stat`. Expected: only the three files above.
- [ ] **Step 5: Commit.**
  ```
  git add README.md docs/admin-and-settings.md CHANGELOG.md
  git commit -m "docs: scheduled report emails, the attachment domains setting and Schedule reports

  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
  ```
