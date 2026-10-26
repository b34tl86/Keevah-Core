# Transfer Options Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each department chooses a cold transfer (straight through) or a warm one, where Keeva asks the colleague out loud first. Notes are emailed to the department's own address when due.

**Architecture:**
- **Settings.** Department options live in a new tenant JSON column beside the existing `department_extensions` mapping, which telephony keeps reading unchanged.
- **Cold transfers** redirect the caller's channel to a new dialplan context with no dial time limit.
- **Warm transfers** originate the colleague's leg into a new `[keevah-consult]` context:
  1. a FastAGI `/consult` step registers the leg;
  2. AudioSocket connects it to a short, narrow Gemini Live conversation (a `ConsultSession`);
  3. a FastAGI `/consult-result` step tells the dialplan whether to `Bridge()` the caller in or hang up.
- **Attempts and notes.** Each attempt is recorded on the call record. The backend emails notes after ingest, to the address saved for that department and nowhere else.

**Tech Stack:**
- Python 3.13, FastAPI, SQLAlchemy, SQLite;
- the telephony service (FastAGI, AudioSocket, Gemini Live via `telephony/gemini_audio_bridge.py`);
- Asterisk dialplan examples in `asterisk/`;
- React 19, TanStack Query, vitest, MSW.

**Spec:** `docs/superpowers/specs/2026-10-26-transfer-options-design.md`

## Global Constraints

- Departments keep working for existing organisations with no one opening Settings. `department_extensions` (name → digits) is unchanged. Missing options mean `{transfer: "warm", notes_email: null, send_notes: "never"}`.
- On a warm transfer the caller is **never** connected without the colleague's yes. The colleague leg uses the **new** context `[keevah-consult]`. With an old dialplan the Originate fails, which counts as no answer, so it fails safe.
- Notes go only to the department's saved `notes_email`, looked up by the **backend** at ingest. Telephony never sends or chooses an address.
- The AI notice is never played to the colleague. The colleague leg has no knowledge lookup and no tools except `report_decision`.
- Nothing the colleague says becomes a dial target, address or command. Extensions stay digits only. Emails are validated server-side.
- `build_system_instruction`'s output is byte-identical to today for every existing argument combination. Transfer guidance travels in tool results.
- Copy follows `DESIGN.md` (British, plain). Help line: "Cold puts the caller straight through. Warm: Keeva asks your colleague first. Use Cold for ring groups, queues or menus."
- Tests:
  - backend and telephony: `.venv/bin/python -m pytest -q`;
  - frontend, from `frontend/`: `npx vitest run`, `npx tsc -b --noEmit`, `npm run lint` (no new warnings), `npm run build` (initial JS under 200 KB);
  - lint: `uvx --offline ruff check <files>`.

  No network in tests: fake AMI, fake FastAGI streams, fake Gemini sessions, fake SMTP.
- Commit trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never stage `backend/main.py`'s agent-office lines or other people's uncommitted files. Nothing is pushed.
- Starts after the commercial launch pack's final review (both touch `call_session.py` and the settings form).

## Review Focus

1. **A queue, IVR or voicemail answers the colleague leg.** Keeva never speaks the caller's details into it. It counts as no answer within about 6 s (Task 3, `test_consult_hears_music_or_voicemail_and_leaves_nothing`).
2. **The colleague hangs up mid-sentence, or says nothing.** The caller is back with Keeva within the ring time plus 30 s at most, never in silence (Task 3, `test_colleague_hangup_returns_caller_to_keeva`, `test_consult_times_out_as_decline`).
3. **The caller hangs up while Keeva is consulting.** The colleague leg ends, and no notes go out for "ask" (Task 3, `test_caller_hangup_during_consult_ends_colleague_leg`).
4. **A department renamed or deleted between saving and a call.** Options for unknown names are ignored. A call to a department with no options uses the defaults (Task 1, `test_options_for_missing_department_ignored`; Task 2, `test_defaults_when_no_options`).
5. **The same department asked twice in one call after declining.** It is refused with a message offer. Every attempt is recorded in order (Task 2, `test_declined_department_not_rung_again`).

---

### Task 1: Department options, attempts on the call record, and notes emails (Felix)

**Files:**
- Modify: `backend/models/tenant.py`, `backend/database.py` (column), `backend/schemas/tenant.py`, `backend/schemas/internal.py`, `backend/routers/internal.py`, `backend/models/call_log.py`, `backend/schemas/call_log.py`, `backend/services/call_service.py`, `backend/services/email_service.py`
- Test: `tests/test_department_options.py`, `tests/test_transfer_notes.py`

**Interfaces:**
- Produces:
  - `Tenant.department_options: dict[str, DepartmentOptions]` (JSON, default `{}`).
  - `DepartmentOptions` = `{transfer: "cold"|"warm", notes_email: EmailStr|None, send_notes: "always"|"ask"|"never"}`. Validation (422, plain messages):
    - every key must be a name in `department_extensions`;
    - `send_notes != "never"` requires `notes_email`;
    - `transfer == "cold"` can't have `send_notes == "ask"`.

    It's exposed on `TenantOut` and `TenantUpdate` (admins and super admins) and audited with the existing reception-settings audit.
  - `TelephonyConfig.department_options: dict[str, {transfer, send_notes}]`. **No email addresses go to telephony.**
  - `CallLog.transfer_attempts: list[{department, style: "cold"|"warm", outcome: "put_through"|"accepted"|"declined"|"no_answer", notes_due: bool}]` (JSON, default `[]`). It's accepted on `CallLogIngest` (optional, at most 10 entries) and returned on `CallLogOut`.
  - After a call is ingested (new call only), for each attempt with `notes_due`, send `send_department_notes_job(tenant_id, call_log_id, department, db_engine)` in the background. It reads the address from `tenant.department_options[department].notes_email` at send time, and sends nothing when the address is gone.
    - The email uses the summary email's content, with the transcript only when `email_include_transcript` is on.
    - Subject: `Call notes: {caller} for {department}`.
    - A failure is audited like the summary email's.
  - Copy for 422s:
    - `Choose a notes email before sending notes.`
    - `A cold transfer can't ask the colleague.`
    - `There's no department called {name}.`

- [ ] **Step 1: Failing tests:**
  - `test_options_saved_and_returned`;
  - the three validation tests (one per message);
  - Review Focus 4: `test_options_for_missing_department_ignored` (renaming a department drops its options on save);
  - `test_viewer_cannot_change_options`;
  - `test_telephony_config_has_no_email_addresses`;
  - `test_attempts_ingested_and_returned`;
  - `test_notes_sent_to_department_address_only`;
  - `test_notes_skipped_when_address_removed_before_send`;
  - `test_notes_respect_transcript_setting`;
  - `test_notes_failure_audited`;
  - `test_one_email_per_department_due`;
  - `test_old_payload_without_attempts_still_ingests`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: transfer options per department, and notes emailed to the department`.

### Task 2: Cold transfers, the repeat rule and attempt recording (Felix)

**Files:**
- Modify: `telephony/call_session.py` (`_transfer`), `telephony/warm_transfer.py` (add `cold_transfer`), `asterisk/extensions.conf.example` (add `[ai-transfer-cold]`)
- Test: `tests/test_call_session.py`, `tests/test_warm_transfer.py`

**Interfaces:**
- Consumes: `TelephonyConfig.department_options` (Task 1).
- Produces:
  - `AsteriskTransferer.cold_transfer(channel: str, extension: str) -> bool`: AMI `Redirect` to `[ai-transfer-cold]`, which runs `Dial(PJSIP/${EXTEN}@${TENANT_TRUNK},,m)` with no dial time limit, so the PBX's own no-answer handling applies.
  - In `CallSession`:
    - `self.transfer_attempts: list[dict]`, sent in the ingest payload only when non-empty (deploy-order safe).
    - `_transfer` branches on the department's style (default warm).
    - **Cold path:** the tool result tells the model to say it's putting them through now, then stop. Then it drains and redirects. The attempt is recorded as `put_through`, with `notes_due` = `send_notes == "always"`.
    - **Repeat rule:** a department whose last attempt in this call was `declined` or `no_answer` is refused with a tool result telling the model to offer a message for that department.
  - Task 3 supplies the warm path. Until then, warm keeps today's whisper behaviour and is recorded as `accepted` or `no_answer`.

- [ ] **Step 1: Failing tests:**
  - `test_cold_transfer_redirects_without_whisper`;
  - `test_cold_attempt_recorded_with_notes_due_when_always`;
  - Review Focus 5: `test_declined_department_not_rung_again`;
  - Review Focus 4: `test_defaults_when_no_options` (warm);
  - `test_attempts_only_in_payload_when_any`;
  - `test_instruction_unchanged` (byte-identical guard).
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: cold transfers, and one try per department`.

### Task 3: Warm transfers with a spoken yes or no (Felix)

**Files:**
- Create: `telephony/consult.py`
- Modify: `telephony/fastagi.py` (paths `/consult` and `/consult-result`), `telephony/service.py` (consult registry, AudioSocket routing), `telephony/warm_transfer.py` (`start_consult`), `telephony/call_session.py` (warm path, hold tone), `telephony/server.py` (factory), `asterisk/extensions.conf.example` (`[keevah-consult]`)
- Test: `tests/test_consult.py`, `tests/test_call_session.py`, `tests/test_audio_protocols.py`

**Interfaces:**
- Consumes: Task 2's attempts and repeat rule; `GeminiLiveBridge` and the Gemini connector; `TelephonyConfig` voice and live model.
- Produces:
  - **Dialplan** `[keevah-consult]`:
    1. `AGI(agi://127.0.0.1:4573/consult,${KEEVAH_CONSULT_ID})` sets `KEEVAH_CONSULT_UUID`.
    2. `AudioSocket(${KEEVAH_CONSULT_UUID},127.0.0.1:9092)`.
    3. `AGI(agi://127.0.0.1:4573/consult-result,${KEEVAH_CONSULT_ID})` sets `KEEVAH_CONSULT_RESULT` (`accept`|`decline`).
    4. `GotoIf` accept → `Bridge(${AI_CALLER_CHANNEL})`, else `Hangup()`.

    A missing context makes the Originate fail, which counts as no answer.
  - `AsteriskTransferer.start_consult(caller_channel, trunk, extension, consult_id, label) -> bool` (answered or not): an Originate into `[keevah-consult]` with `KEEVAH_CONSULT_ID` and `AI_CALLER_CHANNEL`.
  - **Service registry:** `TelephonyService.consults: dict[consult_id, ConsultContext]` holds:
    - the caller summary: name, company, reason, urgency, and the department;
    - `ask_notes: bool`;
    - an `asyncio.Future[ConsultResult]`.

    A `consult_id` is `secrets.token_urlsafe(16)`, single use, and expires with the caller's call.
  - **`ConsultSession` (`telephony/consult.py`)** runs a Gemini Live conversation on the colleague's AudioSocket:
    - Instruction: `build_consult_instruction(organisation, receptionist_name, summary, ask_notes)`.
    - Its only tool: `report_decision(person: bool, accept: bool, wants_notes: bool)`.
    - It waits for a person to speak first.
    - Music, a menu, a queue or a voicemail greeting, or 6 s with no speech, → `person=False`, ending the leg without leaving details.
    - An unclear reply gets one more question.
    - It ends with `ConsultResult(outcome: "accepted"|"declined"|"no_answer", wants_notes: bool)`.
    - Hang-up or 30 s without a decision → declined (no answer if nobody spoke).
    - A failure to start counts as declined.
  - **`CallSession` warm path:**
    1. The tool result tells the model to say it's checking whether they're free, then stop.
    2. Drain, then play a soft generated hold tone (no audio file) while `start_consult` rings and the consult runs.
    3. **Accepted:** the dialplan bridges the caller to the colleague. Record `accepted`, with `notes_due` = `send_notes == "always"` or (`"ask"` and `wants_notes`).
    4. **Otherwise:** stop the tone, notify the model that the colleague can't take the call and it should offer a message, and record `declined` or `no_answer`, with `notes_due` = `send_notes == "always"`.
    5. **Caller hang-up during the consult:** cancel the consult (the colleague leg hangs up via `/consult-result` → decline).
  - **Colleague-side recording:** none. Its words aren't stored.

- [ ] **Step 1: Failing tests:**
  - `test_consult_registry_single_use_and_expires`;
  - `test_fastagi_consult_paths_set_variables`;
  - `test_consult_instruction_has_no_notice_and_no_knowledge`;
  - `test_report_decision_accept_with_notes`;
  - Review Focus 1: `test_consult_hears_music_or_voicemail_and_leaves_nothing`;
  - Review Focus 2: `test_colleague_hangup_returns_caller_to_keeva`, `test_consult_times_out_as_decline`;
  - Review Focus 3: `test_caller_hangup_during_consult_ends_colleague_leg`;
  - `test_hold_tone_plays_during_consult_and_stops`;
  - `test_accept_bridges_and_records_attempt`;
  - `test_decline_offers_message_and_records_attempt`;
  - `test_consult_start_failure_is_decline`;
  - `test_old_dialplan_originate_failure_is_no_answer`.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them, then the full suite.**
- [ ] **Step 5: Commit:** `feat: warm transfers ask the colleague first`.

### Task 4: Departments settings and the transfer line in Call logs (Ava)

**Files:**
- Modify: `frontend/src/features/settings/{DepartmentsSection,settings-form}.ts(x)`, `frontend/src/features/call-logs/{CallDetailSheet,CallLogsPage}.tsx`, `frontend/src/types/api.ts`
- Test: `frontend/src/features/settings/SettingsPage.test.tsx`, `frontend/src/features/call-logs/*.test.tsx`

**Interfaces:**
- Consumes: Task 1's `department_options` and `transfer_attempts` shapes and 422 messages.

- [ ] **Step 1: Failing tests:**
  - each department row shows Transfer (Cold · Warm), Notes email and Send notes (Always · Ask the colleague · Never);
  - "Ask the colleague" is not offered on a cold row;
  - Send notes is Never and disabled without an email, and becomes Ask the colleague when an email is typed on a warm row;
  - renaming a row keeps its options; removing it drops them;
  - the 422 messages appear under the right field;
  - the help line;
  - Call logs detail shows "Put through to Support · warm · accepted" or "Sales declined · Support no answer · message taken" from `transfer_attempts`, and the list shows the last outcome in the existing outcome cell.
- [ ] **Step 2: Run; they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run vitest, tsc, lint and build.**
- [ ] **Step 5: Commit:** `feat: cold or warm per department, and transfer outcomes in Call logs`.

### Task 5: Docs (Archie)

- [ ] **Step 1:** README:
  - the new dialplan contexts `[ai-transfer-cold]` and `[keevah-consult]`;
  - **the upgrade step**: copy them into `extensions.conf` and run `dialplan reload`. Until then warm transfers count as no answer and cold transfers fail safe.
- [ ] **Step 2:** `docs/admin-and-settings.md`: the Departments fields, the rules, who can edit them, and what callers and colleagues hear.
- [ ] **Step 3:** CHANGELOG:
  - existing departments become Warm;
  - colleagues now answer out loud;
  - "Use Cold for ring groups, queues or menus".
- [ ] **Step 4:** check each claim against the code.
- [ ] **Step 5: Commit:** `docs: transfer options`.
