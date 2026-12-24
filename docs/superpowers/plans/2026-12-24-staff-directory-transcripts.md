# Transcripts to the staff directory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Owners and Admins can give one person "Email and share calls", and an organisation switch lets a call's transcript be emailed to staff-directory people.

**Architecture:** `calls.resend_email` joins `PERSON_GRANTABLE`. A new tenant column `staff_transcripts` (bool, default false) is edited with `settings.sharing`; turning it on also needs `calls.transcripts`. `share_call` lets a staff transcript through only while it is on, and `/staff-recipients` reports it so the dialog can offer the tick.

**Tech Stack:** FastAPI, SQLAlchemy, SQLite; React 19, TypeScript, TanStack Query, vitest.

**Spec:** docs/superpowers/specs/2026-12-24-staff-directory-transcripts-design.md

## Global Constraints

- Switch label: "Staff-directory people can be sent the transcript". Off for every organisation, existing ones included.
- Warning while on: "Transcripts then leave Keevah by email, word for word, to people with no Keevah account."
- Audit line text: "Changed whether staff-directory people can be sent the transcript", on or off.
- Extra access label "Email and share calls"; members-list summary "Sharing calls".
- Staff-directory people never get a link to the call, switch on or off.
- Turning the switch on needs `settings.sharing` and `calls.transcripts`; off needs `settings.sharing` only.
- Initial JS budget 202 KB (`bash .superpowers/dash.sh`); master is at about 201 KB.
- Tests run in Docker only: `bash .superpowers/pytest.sh <paths> -q`, `bash .superpowers/vt.sh <path>`.

## Review Focus

- Switch turned off between opening the dialog and pressing Send with Transcript ticked: the server refuses with the existing 422 ("… isn't a Keevah member, so they can't be sent a transcript. Untick Transcript, or leave them out."). Test in Task 1.
- Mixed recipients (a member who can't read transcripts plus staff, switch on): still refused for that member. Test in Task 1.
- A person given only Extra access "Email and share calls" without "Read transcripts" switched on: they can share details and summary, never a transcript (existing 403). Test in Task 1.
- Someone with `settings.sharing` as Extra access but transcripts switched off tries to turn the switch on: 403; the same save turning it off works. Test in Task 1.
- Staff mode "Nobody on the staff directory" with the switch on: nothing changes (no staff are offered); the switch stays visible but disabled with a note. Test in Task 2.

---

### Task 1: Backend

**Files:**
- Modify: `backend/permissions.py` (PERSON_GRANTABLE; TENANT_FIELD_CAPS `"staff_transcripts": Cap.SETTINGS_SHARING`)
- Modify: `backend/models/tenant.py` (`staff_transcripts: Mapped[bool]`, default False, server_default "0"), `backend/database.py` (`_ensure_column(conn, "tenants", "staff_transcripts", "BOOLEAN NOT NULL DEFAULT 0")`)
- Modify: `backend/schemas/tenant.py` (TenantUpdate `staff_transcripts: bool | None = None`; TenantOut `staff_transcripts: bool = False`, next to `staff_share_mode`)
- Modify: `backend/routers/tenants.py` (the update: 403 when turning on without `calls.transcripts`; audited on its own, not in the generic change line; not a side effect, like `staff_share_mode`)
- Modify: `backend/routers/call_logs.py` (`share_staff_recipients` returns `"transcripts": tenant.staff_transcripts`; `share_call` refuses a staff transcript only when off, and sends `transcript=body.transcript and (not from_staff_list or tenant.staff_transcripts)`, `link=not from_staff_list` unchanged)
- Test: create `tests/test_staff_transcripts.py`; update `tests/test_permissions.py` / `tests/test_tenant_field_caps.py` sets that list SETTINGS_SHARING fields or the grantable caps.

**Interfaces:**
- Produces: tenant JSON field `staff_transcripts: boolean`; `GET /api/call-logs/{id}/staff-recipients` adds `transcripts: boolean`; audit event `tenant.staff_transcripts_changed`, details `{"include": bool}`; 403 message `"You can't read transcripts, so you can't let them be sent to the staff directory"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_staff_transcripts.py`, using the fixtures of `tests/test_staff_send_notes.py` / the existing share tests (find them with `grep -ln "staff-recipients\|/share" tests`):
  - `test_switch_is_off_by_default` — a new tenant's JSON has `staff_transcripts is False`.
  - `test_extra_access_can_give_email_and_share_calls` — a Receptionist given `extra_caps=["calls.resend_email"]` gets 200 on `/staff-recipients` and can POST `/share` with details+summary to a staff person; without it, 403.
  - `test_turning_on_needs_transcripts` — a member with `settings.sharing` as extra access and `can_read_transcripts=False`: PUT `{"staff_transcripts": true}` → 403 with the message above, column unchanged; an Admin → 200; the first member turning it off → 200.
  - `test_audit_line` — turning on then off records two `tenant.staff_transcripts_changed` lines with `{"include": True}` then `{"include": False}`.
  - `test_staff_transcript_refused_when_off` — POST `/share` with `transcript: true` and a staff pick → 422 containing "isn't a Keevah member".
  - `test_staff_transcript_sent_when_on` — switch on: same POST → 200; the email to the staff address contains the transcript text and no call link; `call_logs.shared` details `parts` include "transcript" and `staff` lists the address.
  - `test_member_who_cant_read_transcripts_still_refused` — switch on, a member without transcripts plus a staff person, transcript ticked → 422 "can't read transcripts".
  - `test_sender_without_transcripts_still_403` — switch on, sender with extra `calls.resend_email` but transcripts switched off, transcript ticked → 403.
  - `test_staff_recipients_reports_switch` — `/staff-recipients` has `transcripts` matching the column.
- [ ] **Step 2: Run them, expect FAIL**: `bash .superpowers/pytest.sh tests/test_staff_transcripts.py -q`
- [ ] **Step 3: Implement** the file changes above.
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_staff_transcripts.py tests/test_permissions.py tests/test_tenant_field_caps.py tests/test_permission_matrix.py tests/test_tenants_router.py tests/test_tenant_audit.py -q` — expect only failures that master already has (`test_every_tenant_update_field_has_a_capability`'s `after_hours_press_zero_department`, fixed in PR #69).
- [ ] **Step 5: Commit** `feat(calls): transcripts to the staff directory behind a switch; Email and share calls as extra access`

### Task 2: Dashboard, docs, CHANGELOG

**Files:**
- Modify: `frontend/src/types/api.ts` (Tenant `staff_transcripts: boolean`; staff-recipients response `transcripts: boolean`)
- Modify: `frontend/src/features/settings/settings-form.ts` (+ test) — field `staff_transcripts`, saved with the sharing card's fields
- Modify: `frontend/src/features/settings/StaffSharingSection.tsx` (+ `SettingsPage.test.tsx`) — a Switch under the three modes
- Modify: `frontend/src/features/call-logs/ShareCallDialog.tsx` (+ `CallDetailSheet.test.tsx`)
- Modify: `frontend/src/features/members/api.ts` (+ `api.test.ts`) — grantable entry and summary
- Modify: `frontend/src/features/audit/describe.ts` (+ test)
- Modify: `docs/admin-and-settings.md` (the Staff directory sharing section; the line "Staff-directory people never get the transcript or a link to the call."; the Extra access list "twelve" → "thirteen"; the capabilities table row for `calls.resend_email`), `CHANGELOG.md` (Unreleased → Added)

**Interfaces:**
- Consumes: Task 1's `staff_transcripts`, `transcripts`, `tenant.staff_transcripts_changed`.

- [ ] **Step 1: Write the failing tests:**
  - StaffSharingSection: the switch is labelled "Staff-directory people can be sent the transcript", unchecked by default; when checked the warning text from Global Constraints shows; when the mode is "Nobody on the staff directory" the switch is disabled with the note "Turned off: calls can't be emailed to the staff directory."; without `calls.transcripts` the switch is disabled while off, with the note "Only someone who can read transcripts can turn this on."
  - ShareCallDialog: with `transcripts: false` and a staff person picked, Transcript is disabled with the existing "isn't a Keevah member" note; with `transcripts: true` it can be ticked and the POST body has `transcript: true`.
  - members api: `"calls.resend_email"` listed with label "Email and share calls" and hint "Email a call's details, summary and, when they can read transcripts, the transcript, to members and staff-directory people."; the access summary shows "Sharing calls".
  - describe: `tenant.staff_transcripts_changed` with `{include: true}` reads "Changed whether staff-directory people can be sent the transcript: on" (and ": off"); `calls.resend_email` in the caps label map reads "Email and share calls".
- [ ] **Step 2: Run each, expect FAIL** (`bash .superpowers/vt.sh <path>`, one path per run).
- [ ] **Step 3: Implement**, reusing the existing Switch component and the card's form wiring.
- [ ] **Step 4: Run the gate** `bash .superpowers/dash.sh > .superpowers/dash.log 2>&1; tail -15 .superpowers/dash.log` — expect all tests passed and "Build check passed".
- [ ] **Step 5: Commit** `feat(settings): switch for transcripts to the staff directory; docs`
