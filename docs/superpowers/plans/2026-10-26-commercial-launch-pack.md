# Commercial Launch Pack Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make Keevah sellable and runnable as a business. That means usage and AI cost, the AI notice on every call, transcript-free summary emails, automatic backups, outage alerts, a setup checklist with a real test call, and invites by email.

**Architecture:** Three small shared foundations come first: an in-process scheduler, an alert sender with an email channel, and an incident history. Every part then builds on them. Backend tasks (FastAPI, SQLAlchemy, SQLite) and telephony tasks (FastAGI, AudioSocket, Gemini Live) come before the frontend tasks (React), so the API shapes below are fixed before any page uses them. Docs come last.

**Tech Stack:**
- Backend: Python 3.13, FastAPI, SQLAlchemy 2, SQLite (WAL), pydantic-settings, google-genai, `pyrage` (new; age encryption).
- Asterisk manager (AMI) through `backend/services/ami_service.AmiClient`.
- Frontend: React 19, TanStack Query, Tailwind, vitest, MSW.

**Spec:** `docs/superpowers/specs/2026-10-26-commercial-launch-pack-design.md`. Read it with this plan: the plan argues from it.

## Global Constraints

- Copy follows `DESIGN.md`: plain words, British spelling, dot + word for states, hairline cards, board table heads, tabular figures, no motion.
- Roles are enforced in the API, never only hidden in the page. A viewer gets 403 on every new admin route. An admin's `tenant_id` is always their own. A super admin must name an organisation (`tenant_id`) on organisation-scoped routes.
- Audit actions use exactly these names: `usage.exported`, `ai_cost_rates.changed`, `tenant.ai_notice_changed`, `tenant.email_transcript_changed`, `tenant.wiring_changed`, `test_call.requested`, `test_call.finished`, `backup.run_requested`, `backup.failed`, `alert.test_sent`, `user.invited`, `user.invite_resent`, `user.invite_accepted`, `user.invite_failed`. Details never include passwords, tokens, transcripts or file contents.
- Frontend initial JS stays under 200 KB; new pages are lazy routes. No new frontend dependencies.
- At most one new Python dependency: `pyrage` for age encryption.
- No network in tests: AMI, SMTP, Gemini and the backup target are faked.
- New columns go through `_ensure_column` in `backend/database.py`; new tables through `Base.metadata.create_all`, as today.
- New `.env` settings, each in `.env.example` with a comment: `PUBLIC_BASE_URL` (default empty), `AI_NOTICE_DIR` (default `data/ai-notice`), `BACKUP_DIR` (default empty), `BACKUP_KEEP` (default 14), `BACKUP_TIME` (default `02:30`), `BACKUP_AGE_RECIPIENT` (default empty). Secret-looking fields use `Field(repr=False)`, as the existing secrets do.
- Never stage `backend/main.py`'s agent-office lines or `backend/routers/agent_office.py`. When a task must change `backend/main.py`, stage only its own hunks (`git add -p`). Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Nothing is pushed.
- Verification commands:
  - backend and telephony: `.venv/bin/python -m pytest -q`;
  - lint: `uvx --offline ruff check <changed files>` (ruff isn't in `.venv`);
  - frontend, from `frontend/`: `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` (12 existing warnings, no new ones), `npm run build`.

## Review Focus

1. **Month boundaries in the organisation's time zone.** A call at 23:30 local on 31 October counts in October, even when it's already 1 November in UTC (Task 4, `test_usage_month_uses_local_date`).
2. **A check that flaps** (down, up, down within minutes) sends at most one "down" and one "recovered" email, and a restart mid-outage doesn't send "down" again (Task 5, `test_flapping_check_sends_one_down_one_recovered`, `test_open_incidents_survive_restart`).
3. **A test call nobody answers, or one the phone service never claims.** It ends "No answer" or "Couldn't place the call: …", is never left "Ringing" forever, and frees the one-at-a-time slot (Task 7, `test_unanswered_test_call_frees_slot`, `test_stuck_test_call_closed_after_10_minutes`).
4. **An AI notice template that renders badly:**
   - `{receptionist_name}` used when no name is set;
   - an unknown or broken `{placeholder}`;
   - a long organisation name pushing the notice past 240 characters.

   Each is refused at save with a plain message, or falls back to the default wording at call time; never a crash or a silent call (Task 9, `test_template_with_name_but_no_name_falls_back_to_default`, `test_unknown_placeholder_refused`, `test_rendered_length_checked_at_save`).
5. **An invite link opened after the person's email was changed, the user was deactivated, or an admin set their password.** It says "This link has expired or was already used." and never sets a password (Task 3, `test_invite_cancelled_by_email_change`, `test_invite_refused_for_inactive_user`, `test_admin_set_password_cancels_invite`).

---

## File map

| Area | Create | Modify |
|---|---|---|
| Foundations | `backend/services/scheduler.py`, `backend/services/notifications/__init__.py`, `backend/services/notifications/email.py`, `backend/services/public_links.py`, `backend/services/csv_export.py` | `backend/main.py` (lifespan), `backend/services/retention.py`, `backend/routers/call_logs.py` (CSV helpers moved), `backend/config.py` |
| Transcript setting | | `backend/models/tenant.py`, `backend/schemas/tenant.py`, `backend/services/email_service.py` |
| Invites | `backend/routers/invites.py` | `backend/models/user.py`, `backend/services/verification_codes.py`, `backend/routers/users.py`, `backend/schemas/user.py`, `backend/routers/auth.py` (`/auth/options`), `backend/services/security_mail.py` |
| Usage | `backend/services/usage.py`, `backend/services/ai_cost.py`, `backend/routers/usage.py` | `backend/models/call_log.py`, `backend/models/call_tally.py`, `backend/services/call_tally.py`, `backend/services/call_service.py`, `backend/routers/call_logs.py` (messages), `backend/services/board.py` |
| Alerts | `backend/models/incident.py`, `backend/services/alerts/{__init__,engine,monitors}.py`, `backend/routers/alerts.py` | `backend/services/ami_service.py` (`action_list`), `backend/services/system_status.py` |
| Backups | `backend/services/backup/{__init__,targets,archive,runner}.py`, `scripts/restore_backup.py`, `scripts/backup_now.py` | `requirements.txt`, `backend/routers/system.py` |
| Test call | `backend/models/test_call.py`, `backend/services/test_calls.py`, `backend/routers/test_calls.py` | `backend/models/tenant.py`, `backend/schemas/tenant.py`, `backend/routers/tenants.py`, `backend/routers/internal.py`, `backend/schemas/internal.py`, `telephony/fastagi.py`, `telephony/service.py`, `telephony/backend_client.py`, `asterisk/manager.conf.example` |
| Setup | `backend/services/setup_checklist.py` | `backend/routers/tenants.py` |
| AI notice | `backend/services/ai_notice.py`, `telephony/notice.py` | `backend/models/tenant.py`, `backend/schemas/tenant.py`, `backend/routers/tenants.py`, `backend/routers/internal.py`, `backend/schemas/internal.py`, `telephony/call_session.py`, `telephony/gemini_audio_bridge.py`, `telephony/server.py`, `backend/services/system_status.py` |
| Frontend | `frontend/src/features/usage/*`, `frontend/src/features/setup/*`, `frontend/src/features/login/SetPasswordPage.tsx`, `frontend/src/features/system/{BackupsSection,AlertsSection}.tsx` | `frontend/src/router.tsx`, `frontend/src/features/settings/{SettingsLayout,ReceptionistSection,NotificationsSection,PbxSection}.tsx`, `frontend/src/features/users/{UserDialog,UsersPage,api}.ts(x)`, `frontend/src/features/system/SystemPage.tsx`, `frontend/src/features/dashboard/DashboardPage.tsx`, `frontend/src/types/api.ts` |
| Docs | | `README.md`, `CHANGELOG.md`, `docs/admin-and-settings.md`, `.env.example`, `DESIGN.md` (if new patterns) |

---

### Task 1: Foundations — scheduler, alert sender, public links, CSV helper (Felix)

**Files:**
- Create: `backend/services/scheduler.py`, `backend/services/notifications/__init__.py`, `backend/services/notifications/email.py`, `backend/services/public_links.py`, `backend/services/csv_export.py`
- Modify: `backend/main.py:34-44` (lifespan), `backend/services/retention.py:51-66`, `backend/routers/call_logs.py:77-92`, `backend/config.py`
- Test: `tests/test_scheduler.py`, `tests/test_notifications.py`, `tests/test_public_links.py`

**Interfaces:**
- Produces:
  - `Job(name: str, run: Callable[[], Any], every: timedelta | None = None, daily_at: time | None = None)` (dataclass; `run` may be sync, which runs in a thread, or async).
  - `Scheduler(session_factory, *, lock_path: Path, now: Callable[[], datetime] = …)`, with `.add(job)`, `async .start() -> bool` (False and runs nothing when another process holds the lock), `async .stop()`, and `.status() -> list[JobStatus]` (`name, last_run_at, last_ok, next_run_at`).
  - The module-level `scheduler` instance that `main.py` creates and starts.
  - `Notice(subject: str, lines: list[str], severity: Literal["info","warning","critical"] = "info", link: str | None = None)` and `Recipient(name: str, email: str | None, phone: str | None = None)`.
  - The `Channel` protocol: `name`, `configured(db) -> bool`, `send(db, to: Recipient, notice: Notice) -> tuple[bool, str]`. `EmailChannel` implements it with the platform SMTP (`resolve_smtp_config(db)` + `send_email_sync`).
  - `notify_operators(db, notice: Notice) -> list[tuple[Recipient, bool, str]]`: every active super admin, over every configured channel.
  - `public_url(path: str) -> str | None`: `settings.public_base_url` joined with `path`; None when unset.
  - `csv_safe(value) -> str` and `csv_lines(header: list[str], rows: Iterable[Sequence]) -> Iterator[str]`: moved verbatim from `call_logs.py`.
  - Settings: `public_base_url: str = ""`, `scheduler_lock_file: str = "data/scheduler.lock"`.

- [ ] **Step 1: Write the failing tests**
  - `test_every_job_runs_on_interval` (fake clock: a 60 s job runs at 0, 60, 120 s).
  - `test_daily_job_catches_up_once` (last run stored yesterday 02:30, started today at 09:00 → runs once now, then next at tomorrow 02:30; a restart right after doesn't run it again; the last run is stored in `SystemSetting("job:<name>")`).
  - `test_job_error_isolated` (a job raising doesn't stop another job or the scheduler; `status()` shows `last_ok=False`).
  - `test_second_process_runs_nothing` (two schedulers on the same `lock_path`: the second `start()` returns False and never calls a job).
  - `test_retention_runs_through_scheduler` (the lifespan registers a `retention` job with `every=timedelta(hours=1)`).
  - `test_notify_operators_emails_active_super_admins_only` (an inactive super admin and an admin are skipped).
  - `test_notify_without_email_server_reports_not_sent` (returns `(recipient, False, "No email server is set up")`).
  - `test_public_url_joins_and_none_when_unset` (`"https://app.keevah.ae"` + `"/call-logs/5"` → `"https://app.keevah.ae/call-logs/5"`; a trailing slash doesn't double).
  - The call-log CSV tests stay green after the move.
- [ ] **Step 2: Run them; they fail** (`ModuleNotFoundError: backend.services.scheduler`, …).
- [ ] **Step 3: Implement.** The lock is `fcntl.flock(LOCK_EX | LOCK_NB)` on `lock_path`, held for the process's life. Daily times are server local time. Replace the bare `asyncio.create_task(purge_periodically(...))` in `main.py` with `scheduler.add(Job("retention", …, every=timedelta(hours=1)))` and `await scheduler.start()`; stop it on shutdown. Delete `purge_periodically` and adapt its test.
- [ ] **Step 4: Run the new tests, then the full suite;** all pass.
- [ ] **Step 5: Commit:** `feat: a shared scheduler, alert sender and public links`.

### Task 2: Transcript-free summary emails by default (Felix)

**Files:**
- Modify: `backend/models/tenant.py`, `backend/database.py` (column), `backend/schemas/tenant.py`, `backend/services/email_service.py:122-277`
- Test: `tests/test_email_service.py`

**Interfaces:**
- Consumes: `public_url` (Task 1).
- Produces: `Tenant.email_include_transcript: bool` (NOT NULL, default false; `_ensure_column` adds it with `DEFAULT 0`, so existing organisations become false). It is exposed in `TenantOut` and `TenantUpdate` as `email_include_transcript`, editable by admins and super admins. A change is audited as `tenant.email_transcript_changed` with `{"include": bool}`.

- [ ] **Step 1: Failing tests:**
  - `test_summary_omits_transcript_by_default`: neither the text nor the HTML body contains any transcript line.
  - `test_summary_includes_transcript_when_enabled`.
  - `test_summary_links_to_call_when_public_url_set`: the body contains `https://app.keevah.ae/call-logs/<id>` and the words `View in Keevah`.
  - `test_existing_tenant_defaults_to_false_after_migration`.
  - `test_transcript_setting_change_audited`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** Gate both transcript blocks (text and HTML) on the setting. Add the "View in Keevah" line and link (escaped in HTML) when `public_url` returns a value.
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: summary emails leave out the transcript unless an organisation asks for it`.

### Task 3: Invite users by email (Felix)

**Files:**
- Create: `backend/routers/invites.py`
- Modify: `backend/models/user.py`, `backend/database.py`, `backend/services/verification_codes.py`, `backend/routers/users.py:61-97`, `backend/schemas/user.py`, `backend/routers/auth.py` (`/auth/options`), `backend/services/security_mail.py`, `backend/main.py` (include the router; stage only that hunk)
- Test: `tests/test_invites.py`

**Interfaces:**
- Consumes: `public_url` (Task 1); the existing `verification_codes.verify/consume/discard`, the strong-password check and `revoke_all_sessions` used by `routers/password_reset.py:63-84`.
- Produces:
  - `User.invite_sent_at: datetime | None` and `User.invite_failed: bool` (default false).
  - `UserOut.invite_status: "pending" | "failed" | None`. `failed` means the last invite email couldn't be sent; it is set by the background send and audited `user.invite_failed`. `pending` means sent and not yet accepted. `None` means not invited, or the invite was accepted or cancelled.
  - `UserCreate` gains `invite: bool = False`. `password` becomes optional and is required when `invite` is false.
  - `verification_codes.issue_link(db, user, purpose: str, ttl: timedelta) -> str` returns a token `"<user_id>.<token_urlsafe(32)>"` and stores only its keyed digest in `code_hash`. `verification_codes.verify_link(db, token: str, purpose: str) -> tuple[User, VerificationCode]` raises `CodeError("invalid" | "expired")`.
  - Routes:
    - `POST /api/users` with `invite: true` → 201 `UserOut` (`invite_status: "pending"`), and the email is sent in the background. When invites aren't available (no email server or no `PUBLIC_BASE_URL`): 503 `Email invites aren't available: set up the email server and the public address, or set a password instead.`
    - `POST /api/users/{id}/invite` → 202 (resend, allowed when `invite_status` is `pending` or `failed`; 409 `This person has already set their password.` otherwise; the existing cooldown applies → 429).
    - `POST /auth/invite/accept {token: str, password: str}` → 204. Errors:
      - 400 `This link has expired or was already used.` for an invalid, expired, consumed or cancelled token, or an inactive user;
      - 422 with the existing weak-password message.

      Rate-limited like password reset.
    - `GET /auth/options` gains `invites: bool`.
  - Link: `public_url("/set-password") + "#token=" + token`. TTL 72 hours, purpose `"invite"`.
  - An admin setting a password, a completed password reset, or an email change discards the invite (`discard(db, user, "invite")`) and clears `invite_sent_at`.

- [ ] **Step 1: Failing tests:**
  - `test_invite_creates_pending_user_and_emails_link`: the link has `#token=` and the stored hash isn't the token.
  - `test_invite_single_use`.
  - `test_invite_expires_after_72_hours`.
  - `test_invite_503_without_email_server_or_public_url`.
  - `test_admin_cannot_invite_super_admin`.
  - `test_invite_scoped_to_own_organisation`.
  - `test_accept_weak_password_keeps_link_usable`.
  - `test_accept_sets_password_revokes_sessions_and_audits`.
  - `test_resend_respects_cooldown`.
  - Review Focus 5: `test_invite_cancelled_by_email_change`, `test_invite_refused_for_inactive_user`, `test_admin_set_password_cancels_invite`.
  - `test_password_reset_cancels_invite`.
  - `test_options_reports_invites`.
  - `test_failed_invite_email_audited_and_marked_failed` (`user.invite_failed`; `invite_status == "failed"`; a resend that succeeds sets it back to `pending`).
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** Pull `create_user`'s role and organisation checks into one helper that both paths use. An invited user gets an unusable random password hash. Tokens compare with `secrets.compare_digest` via the keyed digest.
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: invite people by email to set their own password`.

### Task 4: Usage tracking and AI cost (Felix)

**Files:**
- Create: `backend/services/usage.py`, `backend/services/ai_cost.py`, `backend/routers/usage.py`
- Modify: `backend/models/call_log.py`, `backend/models/call_tally.py`, `backend/database.py`, `backend/services/call_tally.py:52-77,95-127`, `backend/services/call_service.py:77-115`, `backend/routers/call_logs.py` (messages list), `backend/services/board.py:65-82`, `backend/main.py` (router; own hunk only)
- Test: `tests/test_usage.py`, `tests/test_call_tally.py`

**Interfaces:**
- Consumes: `csv_lines`/`csv_safe` (Task 1).
- Produces:
  - Columns: `CallLog.is_test: bool` (default false) and `CallTally.rounded_minutes: int` (default 0). `call_tally.record` adds `ceil(duration_seconds / 60)` and **returns without tallying when `log.is_test`**. A one-off backfill (flagged in a `SystemSetting`, like `_backfill_v2`) recomputes `rounded_minutes` from surviving calls and uses `ceil(seconds / 60)` for slots whose calls were purged.
  - Test calls are left out of the messages list (`call_logs.py` voicemail list), the board, and `compute_metrics`.
  - `usage.monthly(db, tenant_id: int, months: int = 12, today: date | None = None) -> list[MonthUsage]`, where `MonthUsage(month: str "YYYY-MM", calls: int, minutes: int)`. Newest first, including the current month, and months with no calls shown as 0. The month comes from the tally's organisation-local date.
  - `usage.by_organisation(db, month: str) -> list[OrgUsage]`, where `OrgUsage(tenant_id, name, calls, minutes, estimated_cost: float | None)`.
  - `ai_cost.get_rates(db) -> CostRates` (`currency: str = "USD"`, `periods: list[Period(from_month: str, per_minute: float, per_call: float)]`), stored in `SystemSetting("ai_cost_rates")`.
  - `ai_cost.save_rates(db, currency, per_minute, per_call, actor) -> CostRates` adds or replaces the period starting in the current month and leaves earlier periods untouched.
  - `ai_cost.rate_for(rates, month) -> Period | None`.
  - `ai_cost.estimate(minutes, calls, period) -> float | None`.
  - Routes:
    - `GET /api/usage?tenant_id=` (admin and super admin; viewer 403) → `{"months": [{"month","calls","minutes"}]}`.
    - `GET /api/system/usage?month=YYYY-MM` (super admin) → `{"month", "currency", "rate": {"per_minute","per_call"} | null, "rows": [OrgUsage…], "totals": {"calls","minutes","estimated_cost"}}`.
    - `&format=csv` returns `text/csv` with columns `Organisation, Calls, Minutes, Estimated AI cost (<currency>)`, audited `usage.exported` with the month.
    - `GET /api/system/ai-cost-rates` → `CostRates`; `PUT /api/system/ai-cost-rates {currency, per_minute, per_call}` → `CostRates`, audited `ai_cost_rates.changed`.

- [ ] **Step 1: Failing tests:**
  - `test_minutes_round_up_per_call` (61 s → 2, 0 s → 0).
  - `test_test_call_not_tallied`.
  - `test_usage_survives_retention_purge` (totals unchanged after `purge_expired`).
  - Review Focus 1: `test_usage_month_uses_local_date`.
  - `test_monthly_returns_12_months_with_zeros`.
  - `test_admin_sees_no_cost`.
  - `test_viewer_forbidden`.
  - `test_other_org_usage_ignored_for_admin`.
  - `test_cost_uses_rate_in_force_for_that_month` (a rate saved in November doesn't change October's estimate).
  - `test_no_rates_means_null_cost`.
  - `test_usage_csv_formula_safe_and_audited`.
  - `test_backfill_rounded_minutes_once`.
  - `test_messages_board_and_metrics_exclude_test_calls`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: usage per organisation and an AI cost estimate`.

### Task 5: Outage alerts and the incident history (Felix)

**Files:**
- Create: `backend/models/incident.py`, `backend/services/alerts/__init__.py`, `backend/services/alerts/engine.py`, `backend/services/alerts/monitors.py`, `backend/routers/alerts.py`
- Modify: `backend/services/ami_service.py` (add `action_list`), `backend/services/system_status.py`, `backend/main.py` (register monitor jobs and the router; own hunks only)
- Test: `tests/test_alerts.py`, `tests/test_ami_service.py`

**Interfaces:**
- Consumes: `Scheduler`/`Job`, `Notice`, `notify_operators` (Task 1); existing `check_telephony`, `check_asterisk`, `check_gemini`, `check_email`.
- Produces:
  - `Incident` (table `incidents`): `id, key, tenant_id (nullable, cascade), title, detail, opened_at, closed_at, down_sent: bool, recovered_sent: bool, last_reminded_at`. At most one open incident per (key, tenant_id).
  - `AmiClient.action_list(name, **fields) -> list[dict[str, str]]` collects the events of an event-list reply until `EventList: Complete`.
  - `Observation(key: str, tenant_id: int | None, ok: bool, title: str, detail: str)`.
  - `AlertEngine(session_factory, notify=notify_operators, now=…)`, with:
    - `.observe(observations: list[Observation])`: opens after 2 consecutive failures and closes after 2 consecutive successes. All transitions in one call go into one `Notice`. At most 12 emails per rolling hour. Nothing is sent in the first 120 s after start; held transitions go out after that.
    - `.remind()`: daily, while anything is open.
  - Monitors registered as scheduler jobs:
    - `telephony` (60 s, `check_telephony`);
    - `asterisk` (60 s, local manager check);
    - `gemini` (5 min, `check_gemini`, or 3 or more calls in the last 10 minutes whose end reason is the one the telephony service records when Gemini can't be reached; check `CallLog.end_reason` values);
    - `line:<tenant_id>` (5 min; for each active organisation whose `asterisk_trunk` is set, read through the **local** manager: the trunk's outbound registration is `Registered`, or, without a registration, its AOR contact is `Reachable`/`Avail`. "Unknown" counts as ok; at most 5 at a time). **Never** log in to a customer PBX on a timer;
    - `email` (15 min, connect and log in, nothing sent);
    - the `backup` key is opened and closed by Task 6.
  - An email-server outage is recorded but can't be emailed; the recovery email says when it was down.
  - `remind` runs daily at 09:00 server time.
  - Routes (super admin):
    - `GET /api/system/incidents?days=30` → `{"open": [IncidentOut], "recent": [IncidentOut]}`, where `IncidentOut = {id, key, tenant_id, tenant_name, title, detail, opened_at, closed_at}`;
    - `POST /api/system/alerts/test` → 202 `{"sent": n}`, audited `alert.test_sent`.
  - A `check_alerts` row on the System page's checks: "Alerts can't be delivered: no email server" when that's true.

- [ ] **Step 1: Failing tests:**
  - `test_alert_needs_two_failures`;
  - `test_recovery_after_two_ok`;
  - `test_no_repeat_while_down`;
  - `test_transitions_in_one_round_one_email`;
  - `test_hourly_cap_12`;
  - `test_quiet_first_two_minutes_then_sent`;
  - Review Focus 2: `test_flapping_check_sends_one_down_one_recovered`, `test_open_incidents_survive_restart`;
  - `test_email_outage_reported_on_recovery`;
  - `test_daily_reminder_while_open`;
  - `test_line_monitor_reads_local_trunk_status_never_customer_pbx` (the fake customer-PBX check must not be called);
  - `test_line_monitor_skips_unwired_and_inactive`;
  - `test_action_list_collects_events_until_complete`;
  - `test_incidents_route_super_admin_only`;
  - `test_test_alert_sent_and_audited`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** Consecutive counts live in memory; incidents in the DB. On start, the engine loads open incidents so it never re-sends "down".
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: outage alerts to the super admins, with an incident history`.

### Task 6: Automatic encrypted backups (Felix)

**Files:**
- Create: `backend/services/backup/__init__.py`, `backend/services/backup/targets.py`, `backend/services/backup/archive.py`, `backend/services/backup/runner.py`, `scripts/backup_now.py`, `scripts/restore_backup.py`
- Modify: `requirements.txt` (`pyrage`), `backend/config.py`, `backend/routers/system.py`, `backend/main.py` (job registration; own hunk)
- Test: `tests/test_backup.py`

**Interfaces:**
- Consumes: `Scheduler`/`Job` (Task 1); `AlertEngine` and `Observation` (Task 5).
- Produces:
  - `BackupTarget` protocol: `put(name: str, source: Path)`, `list() -> list[str]`, `get(name: str, dest: Path)`, `delete(name: str)`. `FolderTarget(root: Path)` writes `name + ".part"`, then renames, and lists and deletes only `keevah-backup-*.tar.gz.age`.
  - `archive.build(staging: Path) -> Path` contains:
    - a database snapshot (`sqlite3.Connection.backup`, then `PRAGMA integrity_check == "ok"`);
    - `settings.knowledge_dir`;
    - `logs/failed_ingest`;
    - `.env`;
    - `manifest.json` (`version`, file sha256s, a fingerprint of `DB_ENCRYPT_KEY` = sha256 of the key, first 16 hex).
  - `archive.encrypt(path, recipient: str) -> Path` uses `pyrage.x25519.Recipient.from_str` and streams.
  - `runner.run_backup(session_factory, target, now) -> BackupResult(ok, at, size_bytes, name, detail)` stores the status in `SystemSetting("backup_status")`, prunes to `BACKUP_KEEP`, and reports `Observation("backup", None, ok, …)` to the engine.
  - "Not set up": in production, an open `backup` incident titled "Backups aren't set up"; in development, status only.
  - Jobs: daily at `BACKUP_TIME`; once at start when the last success is older than 26 h; hourly "no success in 26 hours".
  - Routes (super admin):
    - `GET /api/system/backups` → `{"configured": bool, "last": {"at","ok","size_bytes","detail"} | null, "next_run_at": str | null, "keep": int, "copies": int}`;
    - `POST /api/system/backups/run` → 202 (one per 10 minutes, then 429), audited `backup.run_requested`. A failure is audited `backup.failed`.
  - `scripts/restore_backup.py ARCHIVE [--decrypted] [--apply] [--root .]`:
    - without `--decrypted`, it reads the age identity from stdin (`getpass` when a terminal), holds it in memory only, and never writes it;
    - it verifies the manifest and checksums, extracts to `<root>/restore-staging/`, and with `--apply` swaps files in (it refuses while the backend port answers).

- [ ] **Step 1: Failing tests:**
  - `test_backup_consistent_while_writing` (a thread inserting rows during the backup; the restored DB passes the integrity check);
  - `test_backup_includes_knowledge_env_and_failed_ingest`;
  - `test_backup_encrypted_to_recipient_and_restorable_with_identity`;
  - `test_restore_from_decrypted_archive`;
  - `test_restore_refuses_bad_checksum`;
  - `test_restore_never_writes_identity` (no file under the root contains the identity);
  - `test_prunes_only_own_files_to_keep`;
  - `test_failure_opens_backup_incident_and_audits`;
  - `test_not_set_up_opens_incident_in_production_only`;
  - `test_startup_backup_when_last_success_old`;
  - `test_backup_route_super_admin_only_and_rate_limited`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** If `pyrage` can't be installed on Python 3.13 here, use the `age` tool through `subprocess` instead and ledger the ruling.
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: nightly encrypted backups with a tested restore`.

### Task 7: The test call (Felix)

**Files:**
- Create: `backend/models/test_call.py`, `backend/services/test_calls.py`, `backend/routers/test_calls.py`
- Modify: `backend/models/tenant.py`, `backend/database.py`, `backend/schemas/tenant.py`, `backend/routers/tenants.py`, `backend/services/call_service.py:100-115`, `backend/services/email_service.py` (subject and trigger), `backend/routers/internal.py`, `backend/schemas/internal.py`, `telephony/fastagi.py:44-80`, `telephony/service.py:47-76`, `telephony/backend_client.py`, `asterisk/manager.conf.example`, `backend/main.py` (router; own hunk)
- Test: `tests/test_test_calls.py`, `tests/test_fastagi.py` (or the existing AGI test file), `tests/test_service.py`

**Interfaces:**
- Consumes: `CallLog.is_test` (Task 4); `AmiClient.action_list` (Task 5); `Scheduler`/`Job` (Task 1).
- Produces:
  - `Tenant.asterisk_trunk` and `Tenant.asterisk_context` (String, nullable, each unique when set). Super admin only (added to `SUPER_ADMIN_TENANT_FIELDS`). Names match `^[A-Za-z0-9_.-]{1,64}$`. A clash gives 409 `Another organisation already uses this trunk.` or `… this route.`. A change is audited `tenant.wiring_changed`.
  - `TestCall` (table `test_calls`): `id, tenant_id, requested_by_user_id, target, token_hash, status, detail, call_uuid, call_log_id (SET NULL), created_at, updated_at`. `status` is one of `checking | ringing | answered | talking | finished | no_answer | failed`.
  - `test_calls.start(db, tenant, user, target) -> TestCall`:
    - `target` must match `^\+?[0-9]{2,20}$`;
    - 409 `A test call is already in progress.` when one is active;
    - 429 `Up to 5 test calls an hour.`;
    - 422 `Ask the operator to enter this organisation's phone wiring first.` when unwired;
    - audited `test_call.requested` with the target.
  - The background `run(test_id, engine)` does these steps in order:
    1. **Check before dialling.** It reads the local manager `PJSIPShowEndpoint Endpoint=<trunk>`. The endpoint's `Context` must equal `asterisk_context`. Otherwise the call fails with `The phone system sends this trunk's calls to <context>, not <route>.` or `Asterisk has no trunk called <trunk>.`.
    2. **Dial.** `Originate`:
       - `Channel=PJSIP/<target>@<trunk>`;
       - `Context=<asterisk_context>`, `Exten=0`, `Priority=1`;
       - `Timeout=ring_seconds*1000`;
       - `CallerID="Keevah test call"`;
       - `Variable=KEEVAH_TEST=<token>`.
    3. **Update the status.** `ringing`, then `answered` on success, or `no_answer`/`failed` with a plain detail.
  - `test_calls.claim(db, token, tenant_id, call_uuid) -> ClaimResult(ok: bool, reason: str | None)`. A wrong organisation fails the test with `This line is set up for another organisation.`. On success the status becomes `talking`.
  - `ingest_call` sets `is_test` on a call whose `call_uuid` was claimed, and links `call_log_id`. That moves the status to `finished` (audited `test_call.finished`) and skips the "Couldn't answer" recording.
  - A scheduler job every minute fails tests stuck for more than 10 minutes.
  - The summary email always sends for a test call; its subject is prefixed `[Test call] `.
  - Routes (admin and super admin, scoped; viewer 403):
    - `POST /api/tenants/{id}/test-calls {target}` → 202 `TestCallOut {id, status, detail, target, created_at, updated_at, call_log_id}`;
    - `GET /api/tenants/{id}/test-calls?limit=5`;
    - `GET /api/tenants/{id}/test-calls/{test_id}`;
    - another organisation's id → 404.
  - Internal: `POST /internal/test-calls/claim {token, tenant_id, call_uuid}` → `{"ok": bool, "reason": str | null}` (loopback + secret, like the others).
  - Telephony:
    - The FastAGI handler sends `GET VARIABLE KEEVAH_TEST` before `register`, and puts a non-empty value in `env["keevah_test"]`. Any error there means a normal call.
    - `register()` claims through `backend_client.claim_test_call(token, tenant_id, call_uuid) -> dict | None`. A refused claim makes `register` return `{"_hangup": "1"}`, and the handler then sends the AGI `HANGUP` command instead of setting variables. A claim that can't be reached (None) is asked once more; if it still can't be confirmed, the call is hung up and logged. (Changed in Task 7's fix round: it first continued as a normal call, but an unconfirmed test call could then reach another organisation's receptionist.)
  - `asterisk/manager.conf.example`: `read = call,system`.

- [ ] **Step 1: Failing tests:**
  - `test_wiring_fields_super_admin_only_and_unique`;
  - `test_test_call_refused_when_trunk_context_differs` (fake `action_list` returns `Context: from-globex`);
  - `test_test_call_refused_for_unknown_trunk`;
  - `test_test_call_originate_fields`;
  - `test_test_call_rejects_unsafe_target` (`"123;Hangup"`, `"1"`, 21 digits);
  - `test_one_test_call_per_org`;
  - `test_five_per_hour`;
  - `test_test_call_other_org_404`;
  - Review Focus 3: `test_unanswered_test_call_frees_slot`, `test_stuck_test_call_closed_after_10_minutes`;
  - `test_claim_wrong_tenant_fails_test`;
  - `test_ingest_marks_test_and_skips_tally_and_unanswered`;
  - `test_test_call_email_always_sent_with_prefix`;
  - `test_fastagi_reads_keevah_test_variable`;
  - `test_fastagi_get_variable_failure_registers_normally`;
  - `test_refused_claim_hangs_up`;
  - `test_claim_unreachable_continues_as_normal_call`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: ring a phone through the organisation's own line to test the receptionist`.

### Task 8: The setup checklist (Felix)

**Files:**
- Create: `backend/services/setup_checklist.py`
- Modify: `backend/routers/tenants.py`
- Test: `tests/test_setup_checklist.py`

**Interfaces:**
- Consumes: wiring fields and `TestCall` (Task 7); `has_knowledge` (`backend/services/knowledge/index.py`); `resolve_smtp_config`; the audit log's latest PBX connection test (the action `routers/tenants.py:112-140` records).
- Produces:
  - `setup_checklist.build(db, tenant) -> Setup(items: list[Item], required_done: int, required_total: int)`, where `Item(key, label, done: bool, required: bool, link: str, detail: str | None)`.
  - Keys in this order:
    - `wiring` (required; "Phone system wiring entered");
    - `pbx` (required; "PBX connection tested");
    - `receptionist` (required; name **and** voice set);
    - `departments` (required; at least one);
    - `email` (required; a summary recipient and an email server);
    - `test_call` (required; a `finished` test call);
    - `hours` (optional; opening hours set);
    - `knowledge` (optional; `has_knowledge`).
  - Links:
    - `/settings/reception#pbx` (for `wiring` and `pbx`);
    - `/settings/reception#receptionist`;
    - `/settings/reception#departments`;
    - `/settings/reception#notifications`;
    - `/settings/setup#test-call`;
    - `/settings/reception#hours`;
    - `/settings/knowledge`.

    Use `SettingsForm`'s real section ids if they differ, and say so.
  - Route: `GET /api/tenants/{id}/setup` (admin and super admin, scoped; viewer 403) → `Setup`.

- [ ] **Step 1: Failing tests:**
  - `test_new_org_has_nothing_done`;
  - `test_each_item_turns_done` (one test per key, parametrised);
  - `test_failed_latest_pbx_test_not_done`;
  - `test_optional_items_not_counted`;
  - `test_setup_viewer_forbidden_and_other_org_404`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: a setup checklist for each organisation`.

### Task 9: The AI notice (Felix)

Starts only after the knowledge-base fix pass is merged into this branch (it changes `call_session.py` and `gemini_audio_bridge.py`).

**Files:**
- Create: `backend/services/ai_notice.py`, `telephony/notice.py`
- Modify: `backend/models/tenant.py`, `backend/database.py`, `backend/schemas/tenant.py`, `backend/routers/tenants.py`, `backend/routers/internal.py`, `backend/schemas/internal.py`, `telephony/call_session.py` (pacer, barge-in clear at about `:344`, `_ai_speaking`, `_finish`), `telephony/gemini_audio_bridge.py:96-150`, `telephony/server.py`, `backend/services/system_status.py`
- Test: `tests/test_ai_notice.py`, `tests/test_call_session.py`, `tests/test_gemini_audio_bridge.py` (or the existing instruction tests)

**Interfaces:**
- Produces:
  - `Tenant.ai_notice_template: str | None`.
  - `ai_notice.DEFAULT = "Hello, you're through to {receptionist_name}, {organisation}'s AI assistant. This call is transcribed."`
  - `ai_notice.DEFAULT_NO_NAME = "Hello, you're through to {organisation}'s AI assistant. This call is transcribed."`
  - `ai_notice.validate(template: str, tenant) -> str | None`. It returns a plain error for each failure:
    - `The notice must fit on one line.`
    - `The notice can be up to 240 characters.` (checked on the rendered text, with the organisation's current name)
    - `Only {receptionist_name} and {organisation} can be filled in.`
    - `The notice must say the caller is speaking with an AI.` (the word `AI`)
    - `The notice must say the call is transcribed or recorded.` (contains `transcri` or `record`, case-insensitive)
  - `ai_notice.render(tenant) -> str`. It uses the template, or the default. When `{receptionist_name}` is needed but no name is set, it uses `DEFAULT_NO_NAME`.
  - `ai_notice.key(text, voice, model) -> str` (sha256 hex).
  - `ai_notice.path(key) -> Path` (`AI_NOTICE_DIR/<key>.pcm`, 24 kHz s16le).
  - `async ai_notice.ensure_audio(text, voice, model) -> Path | None`: a per-key lock, an atomic write, rendered with the same Gemini speech path `voice_service` uses.
  - Re-render in the background whenever the template, receptionist name, organisation name, voice or live model changes, and for every active organisation at start-up.
  - Settings: `ai_notice_dir`.
  - Routes (admin and super admin, scoped):
    - `PUT /api/tenants/{id}` accepts `ai_notice_template` (null or `""` → default), audited `tenant.ai_notice_changed`;
    - `GET /api/tenants/{id}/ai-notice` → `{"text": str, "is_default": bool, "audio_ready": bool}`;
    - `POST /api/tenants/{id}/ai-notice/preview {template: str | null}` → `audio/wav` (validates first → 422 with the message; at most 10 a minute per user).
  - `TelephonyConfig` gains `ai_notice_text: str` and `ai_notice_key: str`.
  - `telephony/notice.load(key, notice_dir) -> bytes | None` reads 24 kHz PCM and resamples to 8 kHz with `audio.Resampler`, with a small in-memory cache.
  - `CallSession`:
    - a separate `_notice` buffer that the pacer plays **before** `_outbuf`, starting at once when the AudioSocket connects;
    - never cleared by barge-in or the transfer clear;
    - counted in `_ai_speaking`;
    - written to the transcript as the receptionist's first entry at 0 ms.
  - `build_system_instruction(…, notice_played: bool = False, notice_text: str | None = None)`:
    - With `notice_played=True`, the opening rule becomes: greet briefly on behalf of `{tenant_name}`{introduce} and ask how you can help; the caller has just heard a recorded notice that they're speaking with an AI and that the call is transcribed, so don't repeat it.
    - With `notice_text` (fallback when the audio is missing), the rule starts: your first words must be exactly the notice, then ask how you can help.
    - With neither, the output is byte-identical to today.
  - System health: an `ai_notice` check that warns `AI notice audio missing for <organisation>` for each active organisation whose current key has no file.

- [ ] **Step 1: Failing tests:**
  - `test_default_wording_with_and_without_name`;
  - `test_template_requires_ai_and_transcription`;
  - Review Focus 4: `test_unknown_placeholder_refused`, `test_rendered_length_checked_at_save`, `test_template_with_name_but_no_name_falls_back_to_default`;
  - `test_key_changes_with_text_voice_model`;
  - `test_ensure_audio_atomic_and_locked`;
  - `test_rerender_on_change`;
  - `test_preview_validates_and_rate_limited`;
  - `test_notice_plays_before_greeting`;
  - `test_notice_survives_barge_in`;
  - `test_notice_in_transcript_at_zero`;
  - `test_fallback_instruction_when_audio_missing`;
  - `test_instruction_unchanged_without_notice_args` (byte-identical);
  - `test_health_warns_when_notice_audio_missing`;
  - `test_notice_cannot_be_turned_off` (no field or route disables it).
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: every call opens with the AI notice`.

### Task 10: Settings, users and the set-password page (Ava)

**Files:**
- Create: `frontend/src/features/login/SetPasswordPage.tsx` (+ test)
- Modify: `frontend/src/router.tsx` (public `/set-password`), `frontend/src/features/settings/{ReceptionistSection,NotificationsSection,PbxSection,settings-form}.ts(x)`, `frontend/src/features/users/{UserDialog,UsersPage,api,table-parts}.ts(x)`, `frontend/src/types/api.ts`
- Test: `frontend/src/features/settings/SettingsPage.test.tsx`, `frontend/src/features/users/UsersPage.test.tsx`, `frontend/src/features/login/SetPasswordPage.test.tsx`

**Interfaces:**
- Consumes the routes and fields from Tasks 2, 3, 7 and 9 exactly as given there.

- [ ] **Step 1: Failing tests:**
  - AI receptionist section:
    - `notice field shows the default when empty and saves a custom wording`;
    - `notice validation message appears under the field` (422 from the API);
    - `Listen plays the preview` (the audio element gets a blob URL);
    - `Reset to default clears the template`;
    - `no control turns the notice off`.
  - Email notifications: `transcript checkbox off by default and saves`. The section's description no longer says the email includes the transcript.
  - PBX connection:
    - `wiring fields shown to super admin only`;
    - `empty wiring fields are pre-filled from the subdomain` (`acme` → `acme-pbx` and `from-acme`; nothing is saved until Save);
    - `409 wiring clash shown under the field`.
  - Users:
    - `dialog defaults to Invite by email when options.invites`;
    - `only Set a password when invites unavailable`;
    - `pending user shows Invited · Resend`;
    - `failed invite shows Invite not sent · Resend`;
    - `resend calls the API and announces it`.
  - Set password: `reads token from the fragment, sets password, goes to sign in`; `expired link shows the plain message and a link to sign in`; `weak password shows the rule and keeps the token`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.** Reuse `NewPasswordFields` and the forgot-password layout. The token is read from `location.hash` and never put in the query string or logs.
- [ ] **Step 4: Run vitest, tsc, lint and build;** all pass, initial JS under 200 KB.
- [ ] **Step 5: Commit:** `feat: notice wording, transcript setting, wiring and invites in the dashboard`.

### Task 11: Usage, Setup and the dashboard banner (Ava)

**Files:**
- Create: `frontend/src/features/usage/{UsagePage,PlatformUsagePage,api}.ts(x)` (+ tests), `frontend/src/features/setup/{SetupPage,TestCallCard,SetupBanner,api}.ts(x)` (+ tests)
- Modify: `frontend/src/router.tsx` (`settings/usage`, `settings/platform-usage`, `settings/setup`), `frontend/src/features/settings/SettingsLayout.tsx` (Organisation group: **Setup** first, then Reception settings, Knowledge, Users, **Usage**; Platform group: **Usage & AI cost** after AI models), `frontend/src/features/dashboard/DashboardPage.tsx` (banner), `frontend/src/types/api.ts`

**Interfaces:**
- Consumes Tasks 4, 7 and 8's routes as given.

- [ ] **Step 1: Failing tests:**
  - Usage:
    - `org usage shows 12 months of calls and minutes, no cost`;
    - `viewer has no Usage menu item`;
    - `platform usage month picker, rows, totals and estimated cost`;
    - `CSV download link carries the month`;
    - `rates form saves and says it applies from this month`;
    - `no rates shows "Set rates to see an estimate"`.
  - Setup:
    - `setup lists required then optional with dot + word`;
    - `each item links to where it's done`.
  - Test call:
    - `test call card validates the number`;
    - `test call card shows Ringing → Answered → Talking to <name> → Finished` (poll every 2 s while active; stop when done);
    - `failed test shows the plain reason`;
    - `409 in progress and 429 an hour shown inline`.
  - Banner:
    - `banner shows "Finish setting up Keevah: 4 of 6 done" for admins until complete`;
    - `Hide for now hides it for this browser` (localStorage in try/catch);
    - `no banner for viewers`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run vitest, tsc, lint and build.**
- [ ] **Step 5: Commit:** `feat: usage pages, the setup checklist and a test-call card`.

### Task 12: System page — Backups and Alerts (Ava)

**Files:**
- Create: `frontend/src/features/system/{BackupsSection,AlertsSection}.tsx` (+ tests)
- Modify: `frontend/src/features/system/{SystemPage,api}.ts(x)`, `frontend/src/types/api.ts`

**Interfaces:**
- Consumes Tasks 5 and 6's routes as given.

- [ ] **Step 1: Failing tests:**
  - Backups:
    - `backups shows last time, result, size, copies and next run`;
    - `not set up shows how to set it up`;
    - `Back up now posts and announces; 429 shown inline`.
  - Alerts:
    - `alerts lists open incidents first, then the last 30 days`;
    - `Send test alert posts and announces how many were sent`;
    - `"Alerts can't be delivered" row shown when no email server`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run vitest, tsc, lint and build.**
- [ ] **Step 5: Commit:** `feat: backups and alerts on the System page`.

### Task 13: Docs (Archie)

**Files:**
- Modify: `README.md`, `CHANGELOG.md`, `docs/admin-and-settings.md`, `.env.example`, `asterisk/manager.conf.example` (if Task 7 left a comment to add), `DESIGN.md` (only if Tasks 10–12 introduced a new pattern)

- [ ] **Step 1:** README.
  - Operations: the scheduler; alerts and who gets them; backups (`age-keygen` off the server, the public key in `.env`, `BACKUP_DIR` on a NAS mode 700, `BACKUP_KEEP`, `BACKUP_TIME`); the **restore drill**, both with the key at the prompt and from a decrypted archive.
  - Test calls: the trunk and route names; `read = call,system`; the AI extension's outbound permission.
  - Settings: `PUBLIC_BASE_URL` and `AI_NOTICE_DIR`.
  - Every new `.env` row in the settings table.
- [ ] **Step 2:** CHANGELOG.
  - Each part in plain words.
  - **Existing organisations' summary emails stop including transcripts**, and how to switch them back on.
  - Callers now hear the AI notice first.
  - The new manager permission.
- [ ] **Step 3:** `docs/admin-and-settings.md`: the inventory, the permission matrix (every row in the spec's "Who sees what"), audited events, and section 8 (strike what this pack closes).
- [ ] **Step 4:** Check every claim against the code: routes, defaults, limits (5 test calls an hour, 72-hour invites, 14 copies, 240 characters, 12 alert emails an hour).
- [ ] **Step 5: Commit:** `docs: the commercial launch pack`.
