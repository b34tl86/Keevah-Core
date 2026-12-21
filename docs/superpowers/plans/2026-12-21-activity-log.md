# Activity Log and Message Tracking (#71) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Admins can see, in the Audit log, every email sent about a call and whether it reached the intended person, plus what each dashboard user opened and did, with filters, a per-person Activity view and a CSV export.

**Architecture:** Every email about a call writes one audit line per recipient through one new helper (`backend/services/deliveries.py`). Opening a call or its transcript writes a throttled view line, following the existing `recording.played` pattern. The audit API gains type groups, person, call and date filters, a CSV export and a per-person summary. The dashboard's Audit log page, the call detail sheet and My account show them. View lines are purged after a per-organisation period. Everything else in the audit log stays immutable.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite, no alembic: `create_all` + `_ensure_column` in `backend/database.py`), pytest in Docker (`bash .superpowers/pytest.sh <paths> -q`), React + TS + TanStack Query + msw/vitest (`bash .superpowers/dash.sh`).

**Spec:** Showcase issue b34tl86/Keevah #71, "Activity log: what each user did, and whether each message reached the right person". There is no separate design doc. The decisions this plan makes where the issue is silent are listed under **Decisions** and are binding for every task.

## Global Constraints

- No message text, transcript text, summaries, email subjects or passwords in any audit line. Delivery lines hold kind, address, intended recipient (type, id and name of a *colleague, department or the organisation*, never the caller), parts and result.
- **Caller data never goes in the new lines.** Caller names and numbers never appear in delivery or view details, so a caller erasure has nothing to blank there (pinned by a test).
- Audit lines stay immutable through the ORM. The only removal is the view-line purge, done with a Core `delete(AuditEvent.__table__)` that is restricted to the view actions.
- One line per recipient for every email about a call, whether sent, failed or not sent.
- Results and audit `outcome`:
  - `sent` → `"success"`
  - `failed` → `"failure"`
  - `not_sent` → `"skipped"`
- Delivery action names:
  - `call_logs.email_sent`
  - `call_logs.email_failed` (the existing name, kept: `services/system_status.py:154` and `services/board.py:72` count it)
  - `call_logs.email_not_sent`
- Delivery `kind` values: `summary`, `resend`, `share`, `transfer_notes`, `return_call`, `meeting_notes`.
- View action names: `call_logs.viewed` and `call_logs.transcript_viewed`, with a window of `VIEW_WINDOW = timedelta(minutes=5)` per person per call.
- Type groups and their user-facing labels:
  - `signins` "Sign-ins"
  - `calls` "Calls"
  - `messages` "Messages and shares"
  - `exports` "Exports"
  - `users` "Users"
  - `settings` "Settings"
- Scoping:
  - `Cap.AUDIT_VIEW` with `org_view_clause` covers your own organisation.
  - Operator scope (`tenant_id is None`) sees everything.
  - Users see only their own lines, through `/auth/activity`.
- View-line retention is a tenant column `activity_view_days`: INTEGER, nullable, default 365. Allowed values are 30, 90, 180, 365, or null for "keep".
- Copy: sentence case, plain words, no "webhook/config" jargon. The note on My account reads: "Keevah records what you open and change in the dashboard, so your organisation's admins can see it in the Audit log."
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisions (made by this plan, where the issue is silent)

1. **Failed keeps its old action name.** The System page and the board keep counting it, so they also count `call_logs.email_not_sent`: someone missed their notes either way. Task 2 changes both counters to `action.in_(("call_logs.email_failed", "call_logs.email_not_sent"))`.
2. **The existing summary lines stay.** `call_logs.email_resent`, `call_logs.shared` and `meetings.notes_sent` still say what a person did. The per-recipient delivery lines are added next to them.
3. **"Address no longer matches" is worked out when read, not stored.** Each line stores `intended = {"type": "org"|"member"|"staff"|"department", "id"?: int, "name"?: str}`. The history endpoint compares `to` with today's saved address: `tenant.notification_email` for org, `User.email` for member, the staff-directory entry's email for staff, and the department's notes address(es) for department.
4. **Who sees a call's delivery history.** Anyone who can see the call sees who it was for, the kind and the result. The address and the reason are shown only to people with `audit.view`, because colleagues' addresses aren't everyone's business.
5. **Last sign-in and last active.** Last sign-in is `User.last_login_at`. Last active is the newest audit line with that `actor_id` in scope. No per-request tracking is added.
6. **The meeting-notes opt-out stays silent.** A meeting whose caller opted out (#37) still sends nothing and writes no line, as today.

## Review Focus

1. **The SMTP server is missing for a whole batch** (return call to 3 colleagues, no server). Expect three `failed` lines, one per address, not one line. Covered in Task 2.
2. **A share where one of three recipients fails.** Expect two `sent` lines and one `failed` line, and the response's `failed` list still matching. Covered in Task 1.
3. **The same person reopens a call 20 times in 5 minutes, then again after 6 minutes.** Expect 2 view lines. Opening the call without the transcript right logs `call_logs.viewed` only. Covered in Task 3.
4. **An org admin passes `?tenant_id=<other org>` or `person=<user in another org>`** to the list, the export and the person summary. Expect no lines from the other org, and a 404 for the other org's person. Covered in Task 4.
5. **The view purge must not touch other lines.** It runs on an org with `activity_view_days=30` holding old `call_logs.viewed`, `recording.played` and `auth.login` lines. Only the view lines go. An org with `null` keeps everything. Covered in Task 6.

---

### Task 1: Delivery lines for the summary, resend and share

**Files:**
- Create: `backend/services/deliveries.py`
- Modify: `backend/services/email_service.py` (`deliver_call_summary` :435, `send_call_to_member` :457, `_record_failure` :746)
- Modify: `backend/routers/call_logs.py` (`resend_summary_email` :196, `share_call` :421, to pass actor, request and intended)
- Test: `tests/test_deliveries.py` (new; reuse the `outbox`, `save_server` and `H` fixtures/helpers from `tests/test_email_service.py` the way `tests/test_share_call.py` imports them)

**Interfaces:**
- Produces, in `backend/services/deliveries.py`:
  - `SENT, FAILED, NOT_SENT = "sent", "failed", "not_sent"`
  - `ACTIONS = {SENT: "call_logs.email_sent", FAILED: "call_logs.email_failed", NOT_SENT: "call_logs.email_not_sent"}`
  - `OUTCOMES = {SENT: "success", FAILED: "failure", NOT_SENT: "skipped"}`
  - `def record(db: Session, tenant_id: int, call_log_id: int, *, kind: str, result: str, to: str | None, intended: dict, parts: list[str] | None = None, reason: str = "", actor: User | None = None, actor_role: str | None = None, request: Request | None = None) -> None`. It writes one line via `audit_service.record` with `target_type="call_log"` and `details={"kind", "to"?, "intended", "parts", "result", "reason"[:300]?}`, then commits. On `failed` and `not_sent` it logs an error the same way `_record_failure` does today, without the address when `quiet`.
  - `def org(tenant: Tenant) -> dict` returns `{"type": "org"}`.
  - `def member(user: User) -> dict` returns `{"type": "member", "id": user.id, "name": <display name or email local part>}`.
  - `def staff(name: str) -> dict`.
  - `def department(name: str) -> dict`.
- `_record_failure` becomes a thin wrapper over `deliveries.record(..., result=FAILED)`, so failure details keep `to`, `reason`, `department` and `person`. Tasks 2–5 rely on the action names above.
- `deliver_call_summary(db, tenant, call_log, *, kind="summary", actor=None, actor_role=None, request=None)`: the router passes `kind="resend"` and the actor.
- `send_call_to_member(..., *, intended: dict, actor: User | None = None, actor_role: str | None = None, request=None)`.

- [ ] **Step 1: Write the failing tests** in `tests/test_deliveries.py`:

```python
def test_a_summary_after_a_call_leaves_one_sent_line(db, tenant, outbox, ...):
    # deliver_call_summary(db, tenant, call) with a working server
    line = _lines(db, call.id)[0]
    assert line.action == "call_logs.email_sent" and line.outcome == "success" and line.actor_id is None
    assert line.details == {"kind": "summary", "to": tenant.notification_email, "intended": {"type": "org"},
                            "parts": ["details", "summary"] + (["transcript"] if tenant.email_include_transcript else []),
                            "result": "sent"}

def test_a_failed_summary_keeps_its_old_action_and_says_why(...):
    # _sync_send_email patched to (False, "Authentication failed: 535")
    assert [(l.action, l.outcome, l.details["result"], l.details["reason"]) for l in _lines(db, call.id)] == \
        [("call_logs.email_failed", "failure", "failed", "Authentication failed: 535")]

def test_a_resend_is_logged_against_the_person_who_pressed_it(admin_client, ...):
    # POST /api/call-logs/{id}/email
    sent = [l for l in _lines(db, call.id) if l.action == "call_logs.email_sent"]
    assert sent[0].details["kind"] == "resend" and sent[0].actor_id == admin.id
    assert any(l.action == "call_logs.email_resent" for l in _events(db))  # the existing line stays

def test_a_share_that_reaches_only_some_people_shows_each_persons_result(admin_client, ...):
    # three members picked; _sync_send_email fails for the second address only
    by_to = {l.details["to"]: l.details["result"] for l in _lines(db, call.id)}
    assert by_to == {a: "sent", b: "failed", c: "sent"}
    assert all(l.details["kind"] == "share" and l.details["intended"]["type"] == "member" for l in _lines(db, call.id))
    assert response.json()["failed"] == [{"email": b, "reason": ANY}]

def test_a_share_to_a_staff_directory_person_names_them(admin_client, ...):
    assert line.details["intended"] == {"type": "staff", "name": "Sara Ali"}

def test_delivery_lines_never_hold_the_caller(db, tenant, outbox, ...):
    # call with caller_name="Johann Weber", caller_id="+971501234567"; run summary + share
    text = json.dumps([l.details for l in _lines(db, call.id)])
    assert "Johann" not in text and "501234567" not in text
```

`_lines(db, call_id)` selects the `AuditEvent` rows with `target_type == "call_log"`, `target_id == str(call_id)` and `action.like("call_logs.email_%")`, ordered by id, after `db.expire_all()`.

- [ ] **Step 2: Run the tests to check they fail**

Run: `bash .superpowers/pytest.sh tests/test_deliveries.py -q`
Expected: FAIL (`ModuleNotFoundError: backend.services.deliveries`).

- [ ] **Step 3: Implement `deliveries.py`** and wire `deliver_call_summary`, `send_call_to_member`, `_record_failure`, `resend_summary_email` and `share_call`. `parts` for the summary comes from what `format_call_email` included: details, summary, and transcript when `tenant.email_include_transcript`. For a share it comes from the `ShareCall` flags. Share members use `deliveries.member(user)`, and staff people use `deliveries.staff(person["name"])`.

- [ ] **Step 4: Run the new tests plus the existing email tests**

Run: `bash .superpowers/pytest.sh tests/test_deliveries.py tests/test_email_service.py tests/test_share_call.py tests/test_share_call_staff.py -q`
Expected: all pass. A test that asserted exact `email_failed` details may need `kind` and `intended` added. Update the assertion, not the behaviour.

- [ ] **Step 5: Commit** `feat(audit): one line per recipient for call summaries, resends and shares (#71)`

### Task 2: Delivery lines for transfer notes, return-call messages and meeting notes

**Files:**
- Modify: `backend/services/email_service.py`: `send_transfer_notes_job` :474, `send_return_call_message_job` :536, `send_meeting_notes_job` :706
- Modify: `backend/services/system_status.py:154`, `backend/services/board.py:72`
- Test: `tests/test_deliveries.py` (extend), `tests/test_system_status.py` or the existing test for the 24 h failed-email count (find with `grep -rn "email_failed" tests`)

**Interfaces:**
- Consumes `deliveries.record`, `deliveries.department`, `deliveries.staff` and `deliveries.member` from Task 1.
- Transfer notes:
  - A recipient refused by `transfer_notes.recipients`, or by the staff gate (`NOT_ALLOWED`, no address), gets `result=NOT_SENT` with `to=None`, the reason, and intended `department(name)` or `staff(name)`.
  - A send gets `SENT` or `FAILED` with the intended person or department that brought that address in. Keep the address together with its intended in `sends`.
- A return-call message gets intended `member(user)` for each colleague. Select `User` rows, not just emails, so the name is known.
- Meeting notes:
  - Intended is `member(user)` or `staff(name)` from `_meeting_recipient`.
  - `no_tls` and `no_address`/`not_allowed` become `NOT_SENT` lines (with `to` when known).
  - Opted-out callers still write nothing (Decision 6).
  - `quiet=True` keeps the address out of the server log.

- [ ] **Step 1: Write the failing tests**:

```python
def test_department_notes_leave_a_line_per_colleague_with_the_department_named(...):
    # department "Sales" with two staff set to get notes; one send fails
    assert sorted((l.details["intended"]["name"], l.details["result"]) for l in _lines(db, call.id)) == \
        [("Sales", "failed"), ("Sales", "sent")]

def test_a_colleague_the_share_setting_doesnt_allow_is_not_sent_with_the_reason(...):
    line = _lines(db, call.id)[0]
    assert (line.action, line.outcome, line.details["result"]) == ("call_logs.email_not_sent", "skipped", "not_sent")
    assert "to" not in line.details and line.details["reason"]

def test_no_mail_server_gives_one_failed_line_per_colleague(...):
    # return call to extension 201 shared by three active members, no server saved
    assert [l.details["result"] for l in _lines(db, call.id)] == ["failed"] * 3

def test_meeting_notes_sent_and_not_sent_are_both_logged(...):
    # sent → one email_sent line, kind "meeting_notes"; no TLS → one email_not_sent line, reason "no_tls"

def test_an_opted_out_callers_meeting_writes_no_delivery_line(...):
    assert _lines(db, call.id) == []

def test_not_sent_counts_with_failed_on_the_system_page(...):
    # one email_failed and one email_not_sent line in the last 24 h → the System page count is 2
```

- [ ] **Step 2: Run the tests to check they fail.** `bash .superpowers/pytest.sh tests/test_deliveries.py -q`. Expected: the new tests FAIL.
- [ ] **Step 3: Implement the three jobs and the two counters.**
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_deliveries.py tests/test_email_service.py tests/test_meeting_email.py tests/test_staff_email.py tests/test_transfer_notes*.py tests/test_return_call*.py tests/test_system_status.py tests/test_board*.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(audit): delivery lines for transfer notes, return-call messages and meeting notes (#71)`

### Task 3: View lines, and a call's delivery history

**Files:**
- Modify: `backend/routers/call_logs.py`: `call_log_detail` :180 (add `request: Request`, log views, commit); new `GET /api/call-logs/{call_id}/deliveries`
- Create: `backend/services/delivery_history.py`
- Modify: `backend/services/activity.py` `_YOURS` (plain words for your own lines)
- Modify: `backend/routers/recordings.py`: move `_heard_lately` into a shared `audit_service.done_lately(db, *, action, actor_id, tenant_id, call_id, window) -> bool` and use it in both places
- Modify: `frontend/src/features/call-logs/CallDetailSheet.tsx`, `frontend/src/features/call-logs/api.ts`; create `frontend/src/features/call-logs/DeliveryHistory.tsx`
- Test: `tests/test_call_views.py` (new), `tests/test_delivery_history.py` (new), `frontend/src/features/call-logs/DeliveryHistory.test.tsx` (new)

**Interfaces:**
- `VIEW_WINDOW = timedelta(minutes=5)` in `backend/services/audit_service.py`.
- In `call_log_detail`, after the scope check:
  - Write `call_logs.viewed` unless `done_lately`.
  - When transcripts are returned (the user has `Cap.CALLS_TRANSCRIPTS` and the call has any), also write `call_logs.transcript_viewed` unless `done_lately`.
  - Details are `{}`. Operator views (no tenant membership) are logged with the call's `tenant_id`.
- `delivery_history.lines(db, scope, call) -> list[dict]`, newest first. Each dict has:
  - `at`, `kind`, `result`, `intended`
  - `by`: actor email or `None` for Keevah
  - `to` and `reason`: only when `scope.can(Cap.AUDIT_VIEW)`
  - `changed: bool`: true when `to` differs, ignoring case, from today's saved address for `intended`. Always false for `not_sent` without `to`.
- `GET /api/call-logs/{call_id}/deliveries` uses `Cap.CALLS_VIEW` and `allow_platform=True`, goes through `get_call_log`, and returns `{"items": [...]}`.
- Frontend: `callLogKeys.deliveries(id)`, `deliveriesQuery(id)`, and `DeliveryHistory({ callId })`.
  - Section heading "Emails about this call".
  - Each row shows the recipient ("Sales department", "Sara Ali", "Your organisation's summary address") and the result as a `ToneBadge`: Sent, Failed, Not sent.
  - The time is shown as a `<time>`. "by {person}" appears for resends and shares.
  - The address and reason show when present.
  - A `changed` row adds the warning text "This address has changed since".
  - Empty state: "No emails about this call yet."

- [ ] **Step 1: Write the failing backend tests**:

```python
def test_opening_a_call_is_logged_once_in_five_minutes(admin_client, admin, db, tenant, make_call_log, freezer):
    for _ in range(20): admin_client.get(f"/api/call-logs/{call.id}")
    freezer.tick(timedelta(minutes=6)); admin_client.get(f"/api/call-logs/{call.id}")
    views = _events(db, "call_logs.viewed")
    assert len(views) == 2 and {v.actor_id for v in views} == {admin.id} and views[0].target_id == str(call.id)

def test_the_transcript_view_is_logged_only_for_someone_who_got_the_transcript(...):
    # a member without calls.transcripts opens a call with transcripts → viewed only, no transcript_viewed

def test_another_persons_view_is_logged_against_them(...):  # two users → two lines with the right actor_id

def test_the_history_shows_each_recipient_and_flags_a_changed_address(...):
    # share to member Sara at sara@old.example; then Sara's email changes to sara@new.example
    item = admin_client.get(f"/api/call-logs/{call.id}/deliveries").json()["items"][0]
    assert item["changed"] is True and item["to"] == "sara@old.example" and item["result"] == "sent"

def test_without_the_audit_right_the_history_hides_addresses_and_reasons(viewer_client, ...):
    assert "to" not in item and "reason" not in item and item["intended"]["name"]

def test_another_organisations_call_history_is_not_found(...):  # 404
```

- [ ] **Step 2: Run the tests to check they fail.** `bash .superpowers/pytest.sh tests/test_call_views.py tests/test_delivery_history.py -q`
- [ ] **Step 3: Implement the backend.** In `activity._YOURS` add:
  - `"call_logs.viewed": "You opened a call"`
  - `"call_logs.transcript_viewed": "You read a call's transcript"`
  - `"call_logs.email_sent": "You sent a call by email"`, applied only when the actor is the user, which the feed already does.
- [ ] **Step 4: Write the failing frontend test** `DeliveryHistory.test.tsx`. Use msw to return three items (sent, failed with a reason, not sent with `changed: true`). Assert:
  - the three recipient names and the badges Sent, Failed and Not sent;
  - the reason text;
  - "This address has changed since";
  - and, with an empty list, "No emails about this call yet."
- [ ] **Step 5: Implement `DeliveryHistory`** and place it in `CallDetailSheet` below the existing summary/transcript blocks.
- [ ] **Step 6: Run** `bash .superpowers/pytest.sh tests/test_call_views.py tests/test_delivery_history.py tests/test_recordings*.py tests/test_call_logs*.py -q` and `bash .superpowers/dash.sh > .superpowers/dash.log 2>&1; tail -30 .superpowers/dash.log`. Expected: all pass.
- [ ] **Step 7: Commit** `feat(audit): log who opens calls and transcripts; show a call's email history (#71)`

### Task 4: Audit API (types, filters, CSV export, a person's activity)

**Files:**
- Create: `backend/services/audit_types.py`
- Modify: `backend/routers/audit.py`, `backend/schemas/audit.py`
- Test: `tests/test_audit_filters.py` (new)

**Interfaces:**
- `audit_types.GROUPS: dict[str, tuple[str, ...]]`, where a pattern ending in `.` is a prefix and anything else is exact:
  - `signins`: `("auth.",)`
  - `calls`:
    - `("call_logs.viewed", "call_logs.transcript_viewed", "call_logs.message_returned", "call_logs.message_unreturned",`
    - ` "recording.played", "recording.downloaded", "recording.deleted", "live_call.", "call.", "message.taken", "meetings.started",`
    - ` "meetings.ended", "meetings.person_added", "meetings.person_dropped", "reports.caller_history_viewed")`
  - `messages`: `("call_logs.email_sent", "call_logs.email_failed", "call_logs.email_not_sent", "call_logs.email_resent", "call_logs.shared", "meetings.notes_sent")`
  - `exports`: `("call_logs.exported", "reports.exported", "reports.export_", "usage.exported", "caller_data.exported", "audit.exported")`, where `reports.export_` is a prefix match on `action LIKE 'reports.export_%'` with the underscore escaped
  - `users`: `("user.", "role.")`
  - `settings`: `("settings.", "tenant.", "branding.", "staff.", "contacts.", "contact.", "knowledge.", "waiting_audio.", "recording.settings_changed", "appointments.settings_updated", "calendar.", "webhook.", "api_token.", "call_block.", "department.")`
- `audit_types.clause(group: str) -> ColumnElement[bool]`.
- The old `Category` values (auth, user, call_logs, settings, tenant, reports) keep working as prefix matches for API compatibility. `category` accepts both sets.
- New query params on `GET /api/audit-events`:
  - `person: int | None`: an actor_id, which must be a member of the scoped org. Otherwise there are no rows. Operators can pass any id.
  - `call: int | None`: `target_type == "call_log"` and `target_id == str(call)`.
  - `outcome` gains `"skipped"`.
  - `date_from` and `date_to` already exist.
- `GET /api/audit-events/export` takes the same params minus paging.
  - It returns `text/csv` with columns `time, person, role, type, action, result, call, ip, organisation` (organisation for operators only), capped at 10,000 rows, newest first.
  - `action` is the raw action string. The dashboard has the plain words, and the CSV keeps the stable key.
  - It writes `audit.exported` with `details={"filters": {...non-empty params}, "rows": n}` before streaming.
  - `ip` is included. Details are not included.
- `GET /api/audit-events/people/{user_id}` returns `{"user_id", "email", "name", "last_sign_in", "last_active"}`, or 404 when the person isn't in the scoped org (an operator sees anyone). The timeline is the list endpoint with `person=`.
- Factor the shared filter building of list and export into one `_filtered(scope, **params) -> Select`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_each_type_finds_its_lines(admin_client, db, tenant, ...):
    # seed one line each: auth.login, call_logs.viewed, call_logs.email_sent, call_logs.exported, user.invited, settings.updated
    for group, action in [("signins","auth.login"), ("calls","call_logs.viewed"), ("messages","call_logs.email_sent"),
                          ("exports","call_logs.exported"), ("users","user.invited"), ("settings","settings.updated")]:
        assert [e["action"] for e in admin_client.get("/api/audit-events", params={"category": group}).json()["items"]] == [action]

def test_person_call_result_and_dates_filter_together(...):
    params = {"person": sara.id, "call": call.id, "outcome": "failure", "date_from": "2026-12-20", "date_to": "2026-12-20"}
    assert [e["id"] for e in admin_client.get("/api/audit-events", params=params).json()["items"]] == [expected.id]

def test_the_csv_export_uses_the_same_filters_and_is_itself_logged(...):
    r = admin_client.get("/api/audit-events/export", params={"category": "messages"})
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert r.headers["content-type"].startswith("text/csv") and {row["action"] for row in rows} <= set(GROUPS["messages"])
    assert _events(db, "audit.exported")[0].details == {"filters": {"category": "messages"}, "rows": len(rows)}

def test_no_one_sees_another_organisations_activity(admin_client, ...):
    # lines in org B; admin of org A asks with ?tenant_id=B, person=<B's user>, call=<B's call>, and on /export
    assert every response has no B lines; admin_client.get(f"/api/audit-events/people/{b_user.id}").status_code == 404

def test_a_persons_activity_shows_last_sign_in_and_last_active(...):
    assert body == {"user_id": sara.id, "email": ..., "name": ..., "last_sign_in": <sara.last_login_at iso>,
                    "last_active": <newest line with actor_id sara iso>}

def test_without_the_audit_right_the_export_and_person_view_are_refused(viewer_client, ...):  # 403 both
```

- [ ] **Step 2: Run the tests to check they fail.** `bash .superpowers/pytest.sh tests/test_audit_filters.py -q`
- [ ] **Step 3: Implement** `audit_types.py`, the router changes and the schema additions (`PersonActivityOut`).
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_audit_filters.py tests/test_audit.py tests/test_security_audit.py tests/test_tenant_audit.py tests/test_report_audit.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(audit): types, person/call/date filters, CSV export and a person's activity (#71)`

### Task 5: Audit log page and a person's Activity view

**Files:**
- Modify: `frontend/src/features/audit/AuditLogPage.tsx`, `api.ts`, `describe.ts`
- Create: `frontend/src/features/audit/PersonActivityPage.tsx`
- Modify: `frontend/src/router.tsx` (route `audit/people/:userId` under the same `<RequireCap cap="audit.view">`); the Users page row menu (`frontend/src/features/users/…`, the row actions component) gets "View activity" for people with `audit.view`
- Test: `frontend/src/features/audit/AuditLogPage.test.tsx` (extend), `PersonActivityPage.test.tsx` (new), `describe.test.ts` (extend)

**Interfaces:**
- Consumes the Task 4 API: `category` with the six groups, `person`, `call`, `outcome` incl. `skipped`, `date_from`, `date_to`, `/export` and `/people/{id}`.
- `AuditFilters` gains `person?: number`, `call?: number`, `date_from?: string` and `date_to?: string`. `CATEGORY_OPTIONS` becomes the six labels from Global Constraints, plus "All types".
- Result options: Any result, Done (`success`), Failed (`failure`), Not sent (`skipped`), Blocked (`denied`).
- Date range: two `<input type="date">` labelled "From" and "To" in the existing filter bar. A call filter appears as a removable chip "Call #123" when set from a link (`?call=123`). The call detail sheet links "See in the Audit log" for `audit.view` holders.
- "Export CSV" button: `api` download of `/api/audit-events/export` with the current filters, using the same download helper the Call logs export uses.
- `describe.ts` `LABELS`:
  - `call_logs.email_sent` "Emailed a call"
  - `call_logs.email_failed` "Couldn't email a call" (was "Couldn't email a call summary")
  - `call_logs.email_not_sent` "Didn't email a call"
  - `call_logs.viewed` "Opened a call"
  - `call_logs.transcript_viewed` "Read a call's transcript"
  - `audit.exported` "Exported the audit log"
- The detail line for delivery actions is "{kind in words} to {intended in words}", for example "Department notes to Sales", "Shared with Sara Ali", "Summary to your organisation's address", followed by the reason when present. Kind words:
  - summary "Summary"
  - resend "Summary sent again"
  - share "Shared"
  - transfer_notes "Call notes"
  - return_call "Return-call message"
  - meeting_notes "Meeting notes"
- `OUTCOMES` gains `skipped` "Not sent".
- `PersonActivityPage`:
  - Heading: the person's name. Below it, "Last signed in {relative time}" and "Last active {relative time}" (or "Never").
  - Then the same table as the Audit log, filtered with `person` fixed. All other filters and the export still work.

- [ ] **Step 1: Write the failing tests**:
  - Choosing type "Messages and shares" and result "Not sent" requests `category=messages&outcome=skipped`.
  - Setting From/To sends `date_from`/`date_to`.
  - "Export CSV" requests `/api/audit-events/export` with the same params.
  - `?call=12` shows the chip "Call #12", and removing it drops `call`.
  - `describe` gives "Call notes to Sales" for a `call_logs.email_sent` line with `kind: "transfer_notes", intended: {type: "department", name: "Sales"}`.
  - `PersonActivityPage` shows "Last signed in" and "Never" for `last_active: null`, and requests the list with `person=<id>`.
- [ ] **Step 2: Run them to check they fail** (`bash .superpowers/dash.sh > .superpowers/dash.log 2>&1; tail -40 .superpowers/dash.log`).
- [ ] **Step 3: Implement.** Reuse `PhoneListBar`, `FilterSelect` and `SearchInput`, and keep the page's existing layout. On phone width, the date inputs wrap onto their own row.
- [ ] **Step 4: Run** `bash .superpowers/dash.sh > .superpowers/dash.log 2>&1; tail -40 .superpowers/dash.log`. Expected: whats-new, tsc, vitest and build all pass.
- [ ] **Step 5: Commit** `feat(audit): types, dates, result and call filters, CSV export and a person's Activity page (#71)`

### Task 6: How long view lines are kept, and the note on My account

**Files:**
- Modify: `backend/models/tenant.py` (`activity_view_days`), `backend/database.py` `run_migrations` (`_ensure_column(conn, "tenants", "activity_view_days", "INTEGER DEFAULT 365")`), `backend/schemas/tenant.py` (validator allowing 30, 90, 180, 365, None), `backend/routers/tenants.py` (`NULLABLE_FIELDS` :292; the change is audited as the other retention fields are)
- Modify: `backend/services/retention.py`: new `_purge_view_lines(db, tenant, now) -> int`, called for every tenant with `activity_view_days` set, independent of `retention_days`
- Modify: `frontend/src/features/settings/RetentionSection.tsx` (a select "Keep records of who opened calls for" with 30 days, 90 days, 6 months, 1 year, "Keep them"), the tenant types/`valuesFrom` in the settings form
- Modify: `frontend/src/features/account/ActivitySection.tsx` (the note from Global Constraints, under the heading)
- Test: `tests/test_retention.py` (extend), `tests/test_tenant_settings*.py` (find the existing retention_days settings test and extend it), `RetentionSection` and `ActivitySection` tests

**Interfaces:**
- `_purge_view_lines`:
  - It runs `db.execute(delete(AuditEvent.__table__).where(tenant_id == tenant.id, action.in_(("call_logs.viewed", "call_logs.transcript_viewed")), created_at < now - days))`.
  - It returns the rowcount. When the rowcount is above 0 it writes `audit.views_purged` with `{"deleted": n, "days": days}`.
  - `describe.ts` label for that line: "Removed old records of who opened calls".

- [ ] **Step 1: Write the failing tests**:

```python
def test_old_view_lines_go_and_nothing_else_does(db, tenant):
    tenant.activity_view_days = 30
    # seed at NOW-40d: call_logs.viewed, call_logs.transcript_viewed, recording.played, auth.login, call_logs.email_sent;
    # and call_logs.viewed at NOW-10d
    purge_expired(db, now=NOW)
    left = {e.action for e in _events(db)} - {"audit.views_purged"}
    assert left == {"recording.played", "auth.login", "call_logs.email_sent", "call_logs.viewed"}  # the 10-day-old view stays

def test_keep_them_keeps_every_view_line(db, tenant): tenant.activity_view_days = None  # nothing removed

def test_an_upgrade_keeps_a_year_of_view_lines(engine): # run_migrations on an old tenants table → activity_view_days == 365

def test_only_the_offered_periods_are_accepted(admin_client): # PUT 45 → 422; 90 → 200 and an audit line for the change
```

  Frontend: the select shows "1 year" for 365 and saves 90 for "90 days". ActivitySection shows the note text exactly.
- [ ] **Step 2: Run them to check they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_retention.py tests/test_tenant*.py tests/test_org_erasure.py -q` and the dashboard checks. Expected: all pass.
- [ ] **Step 5: Commit** `feat(audit): choose how long records of who opened calls are kept (#71)`

### Task 7: Erasure, docs and changelog

**Files:**
- Test: `tests/test_caller_data.py` (extend), `tests/test_org_erasure.py` (extend)
- Modify: `docs/admin-and-settings.md` (or whichever doc covers the Audit log: `grep -rln "Audit log" docs`), `CHANGELOG.md` `[Unreleased]`, `frontend/src/features/…/whats-new` source if the dashboard's What's new list is fed from it (the dash.sh `whats-new` check says which file)

- [ ] **Step 1: Write the tests**:

```python
def test_erasing_a_caller_leaves_nothing_of_them_in_delivery_and_view_lines(admin_client, db, tenant, ...):
    # call from +971501234567 "Johann Weber": summary sent, share failed, opened twice; then caller erase
    lines = [e for e in _events(db) if e.action.startswith("call_logs.") and e.target_id == str(call_id)]
    assert lines and "501234567" not in json.dumps([e.details for e in lines]) and "Johann" not in json.dumps(...)

def test_removing_an_organisation_blanks_its_delivery_lines(...):
    # after org_erasure.remove: the email_sent line survives and its details == {}
```

- [ ] **Step 2: Run them.** They should pass already through the design. If one fails, fix the writer that leaked caller data, not the test.
- [ ] **Step 3: Docs.** One section, "Audit log", covering the six types, the filters and export, emails about a call (Sent / Failed / Not sent, and the "address has changed" flag), who sees addresses, a person's Activity view, and how long records of who opened calls are kept. CHANGELOG `[Unreleased]` → Added: "The Audit log shows every email sent about a call and whether it reached each person, who opened which call, a person's activity, and can be filtered by date and exported (#71)."
- [ ] **Step 4: Run the full backend suite and the dashboard checks.** `bash .superpowers/pytest.sh tests -q -x --deselect tests/test_meetings.py::test_drop_of_someone_who_joined_while_their_ring_looked_for_them` and `bash .superpowers/dash.sh`. Expected: pass, apart from `tests/test_guide_features.py`, which needs the frontend inside the container (a known local-only failure).
- [ ] **Step 5: Commit** `docs(audit): the activity log and email tracking (#71)`
