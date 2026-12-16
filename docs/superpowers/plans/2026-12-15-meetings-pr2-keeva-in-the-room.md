# Meetings, PR 2 of 3: "Keeva in the room" (#57) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Staff start a meeting by phone, Keeva joins the room as a silent note-taker (from the phone request or the dashboard's **Take notes** switch), anyone in the room can ask her by name to add a colleague or department, everyone who joins hears the notice, and when the meeting ends the person who asked gets a summary email.

**Architecture:**
- **Keeva is one more leg in the ConfBridge room.** The telephony service AMI-Originates `Local/keeva@keevah-meeting` into the room. One half runs `ConfBridge(room)`; the other half runs `AudioSocket` back to the telephony service, where a new `NotesSession` (a Gemini Live session with meeting instructions and three tools) hears the room's mix.
- **She is silent by default.** Her audio is gated: nothing she says reaches the room unless the person's last turn (from input transcription) contained her name, or it is the one fixed notice line. The prompt says the same; the gate is the guarantee.
- **The notice** is the existing recorded-PCM mechanism, played over `AudioSocket` to each leg before it is bridged. Someone already in the room when notes are switched on hears Keeva say the fixed line herself.
- **Phone start** reuses PR 1's `MeetingRegistry` (`create`, `ring`, `admit_caller`). The staff member is the "caller" who is moved into the room; targets are resolved from what they said, outside numbers behind the existing dial-out PIN.
- **The email** is sent by the backend when the meeting row is ingested, behind the existing encrypted-connection rule and the staff-sharing gate.

**Tech Stack:** Asterisk 20 (ConfBridge, AMI Originate, AudioSocket), Python asyncio, Gemini Live (`telephony/gemini_audio_bridge.py`), FastAPI, SQLAlchemy, Pydantic v2, pytest; React 19, vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-12-07-meetings-design.md`, "Delivery" item 2. PR 1 plan: `docs/superpowers/plans/2026-12-08-meetings-pr1-room.md` (merged into this branch with master v1.26.0).

## Global Constraints
- Outside numbers are **never** added by voice mid-meeting; only from the dashboard, or at the start of a phone request with the staff member's dial-out PIN keyed on the keypad. The PIN is never spoken, never in a transcript, never logged.
- Only a caller recognised as staff (`CallContext.recognition()` is `recognised`) may start a meeting by phone. A caller who is not staff is never offered meetings.
- Keeva speaks only when addressed by name, and only to: add someone, say who is on the call, stop taking notes and leave, answer "are you still there?". Anything else: "I can only add people or take notes in a meeting."
- Notice text, exact: "Keeva, an AI assistant, is taking notes on this call." Joining with notes off plays no notice.
- Notes email goes only to the person who asked, only over an encrypted connection (`email_service.is_encrypted`), and is recorded in Call logs either way.
- Notes limit: `meetings_notes_minutes`, default 60, 10 to 60. At the limit Keeva says goodbye and leaves; the meeting carries on.
- Not in this PR (PR 3): Usage page meeting minutes and the `call_tally` fix, edge cases of the limits, final docs. PR 1's `via: "dashboard"` stays valid.
- Copy is sentence case, plain words, no "AI" jargon beyond the notice text.

## Review Focus
- **Keeva talks when nobody addressed her** (background chat, someone says "Keevah" inside another word, a transcript that is empty). Expected: silence; test the gate with no name, a partial name, and a name in a previous turn.
- **The meeting never ends** because Keeva's leg counts as a person. Expected: the meeting ends when the last human leaves.
- **A joiner skips the notice** (leg answers while notes are being switched on; a leg that reconnects). Expected: every human leg hears it or is told by Keeva.
- **The notes email goes to the wrong person or in clear text.** Expected: asked-by only, TLS only, a recorded reason when not sent.
- **The PIN or an outside number appears in a transcript, log, state file or audit entry.** Expected: it does not.
- **Keeva's leg fails to come up** (Originate refused, AudioSocket never connects). Expected: the meeting continues without notes and the card says notes did not start.

---

### Task 1: The "keeva" person, "phone" requests and the notes record (shared types)

**Files:**
- Modify: `telephony/meetings.py` (`Target.kind` :77, `Person.kind` :89, `Meeting.record()` :155, `Meeting.live()` :149), `backend/schemas/call_log.py` (`MeetingPerson.kind` :80, `MeetingRecord` :96), `backend/schemas/internal.py` (`LivePerson.kind` :113), `frontend/src/types/api.ts`
- Test: `tests/test_meeting_record.py`, `tests/test_meetings.py`

**Interfaces:**
- Produces: `PersonKind` includes `"keeva"`; `Meeting.via: Literal["dashboard","phone"]` (new field, default `"dashboard"`) used by `record()`; `Meeting` gains `via`, `asked_by_extension: str | None` (the staff extension for a phone request) and `notes_requested: bool = False` (set when notes are asked for, before anyone enters, so the notice plays); `MeetingRecord` gains `asked_by_extension: str | None`, `notes: bool = False`, `notes_started_at: datetime | None`, `notes_ended_reason: Literal["asked","limit","meeting_ended","failed"] | None`, `email: Literal["sent","no_address","no_tls","not_allowed","failed"] | None`. Telephony never receives an email address; Task 9 resolves it in the backend from `tenant.staff_directory` by `asked_by_extension`.
- Rule change: `_tick`'s "at most one person left" counts only people whose `kind != "keeva"`; `Meeting.max_people` counting excludes Keeva (the dialplan backstop stays 11).

- [ ] **Step 1: Failing tests** in `tests/test_meetings.py`: `test_a_meeting_with_only_keeva_left_ends` (people: one human `left`, Keeva `in` → `_tick` closes as `last_left`); `test_keeva_does_not_count_toward_the_people_limit`. In `tests/test_meeting_record.py`: `test_record_carries_via_and_notes_fields`.
- [ ] **Step 2: Run them; expect FAIL** (`pytest tests/test_meetings.py tests/test_meeting_record.py -q`).
- [ ] **Step 3: Implement** the literals, fields and the `_tick`/count rule above; mirror the types in `frontend/src/types/api.ts`.
- [ ] **Step 4: Run; expect PASS**, then the full `tests/test_meeting*.py` and `tsc`.
- [ ] **Step 5: Commit** `feat(meetings): the keeva person, phone requests and the notes record (#57)`.

### Task 2: The notes time limit setting

**Files:**
- Modify: `backend/models/tenant.py` (new column `meetings_notes_minutes`, Integer, default 60), `backend/database.py` (migration entry like `meetings_max_people`), `backend/schemas/tenant.py` (`TenantUpdate` with `Annotated[int, Field(ge=10, le=60)]`, `TenantOut`), `backend/schemas/internal.py` + `backend/routers/internal.py` (`TelephonyConfig`), `frontend/src/features/settings/MeetingsSection.tsx`, `settings-form.ts`, `SettingsForm.tsx`
- Test: `tests/test_meetings_settings.py` (or the file where `meetings_max_people` is tested), `MeetingsSection.test.tsx`

**Interfaces:**
- Produces: `config["meetings_notes_minutes"]: int` in the telephony config; a labelled select "Longest time Keeva takes notes" (10, 15, 20, 30, 45, 60 minutes) beside the people limit.

- [ ] **Step 1: Failing tests:** default is 60; 9 and 61 are refused (422); the config sent to telephony carries it; the section shows and saves it.
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`pytest <file> -q`, `npx vitest run MeetingsSection`).
- [ ] **Step 5: Commit** `feat(meetings): a limit on how long Keeva takes notes (#57)`.

### Task 3: Keeva's leg: dialplan, Originate and the AudioSocket route

**Files:**
- Modify: `asterisk/extensions.conf.example` (`[keevah-meeting]`), `telephony/rooms.py` (new `Rooms.add_keeva`), `telephony/service.py` (`handle_audiosocket`: route a notes uuid to `NotesSession`), `docs/admin-and-settings.md` + `README.md` (dialplan upgrade note: the new `keeva` exten)
- Test: `tests/test_rooms.py` (with `tests/test_ami.py`'s `FakeAmi`), `tests/meeting_fakes.py` (`FakeRooms.add_keeva`), `tests/test_meeting_service.py`

**Interfaces:**
- Produces:
  - Dialplan exten `keeva` in `[keevah-meeting]`: `Set(CONFBRIDGE...)` not needed; it runs `AudioSocket(${KEEVAH_NOTES_UUID},127.0.0.1:9092)` and hangs up.
  - `AsteriskRooms.add_keeva(room: str, notes_uuid: str) -> str`: AMI `Originate` with `Channel=Local/keeva@keevah-meeting/n`, `Application=ConfBridge`, `Data=<room>`, `Variable=_KEEVAH_NOTES_UUID=<notes_uuid>` (underscore so the other half of the Local channel inherits it; the exten reads `${KEEVAH_NOTES_UUID}`)`, returns the leg's channel name; raises `RoomError` when AMI refuses.
  - `FakeRooms.add_keeva(room, notes_uuid)` records it, appends a member `kind="keeva"` to `members_by_room`.
  - `service.handle_audiosocket` looks up `notes_uuid` in `MeetingRegistry.notes` (a dict `notes_uuid -> NotesSession`) before the consult and direct paths.
- Decision (verify on a real Asterisk, listed under "Manual check"): the `Application=ConfBridge` Originate runs ConfBridge on the half joined to the originator and the dialplan exten on the other half, so audio flows room <-> AudioSocket.

- [ ] **Step 1: Failing tests:** `test_add_keeva_originates_a_local_leg_into_the_room` (FakeAmi sees the Originate with those fields); `test_add_keeva_raises_when_ami_refuses`; `test_an_audiosocket_for_a_notes_uuid_goes_to_its_session` (service test with a stub session).
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`pytest tests/test_rooms.py tests/test_meeting_service.py -q`).
- [ ] **Step 5: Commit** `feat(meetings): Keeva's leg into the room (#57)`.

### Task 4: The notice for each joiner

**Files:**
- Modify: `backend/services/ai_notice.py` (record the meeting notice: `meeting_notice_text()`, `meeting_notice_key(voice, model)`), `backend/schemas/internal.py` + `internal.py` (`TelephonyConfig.meeting_notice_key`), `telephony/notice.py` (no change expected; `load(key, notice_dir)`), `telephony/service.py` (a `/meeting-notice` FastAGI step and an AudioSocket that plays the PCM then closes), `asterisk/extensions.conf.example` (`[keevah-meeting]` `s` exten: after `consult-result` accepts and before `join`, `AGI(.../meeting-notice,${KEEVAH_MEETING_ROOM})` then `TryExec(AudioSocket(${KEEVAH_NOTICE_UUID},127.0.0.1:9092))`; the same two lines also go at the top of the `join` exten, so a caller moved in by Redirect hears it too. Confirm `KEEVAH_MEETING_ROOM` is set on legs started by `rooms.ring_in` and add it to the Originate `Variable` list if not)
- Test: `tests/test_ai_notice.py`, `tests/test_meeting_service.py`

**Interfaces:**
- Produces: `FastAGI /meeting-notice` derives the call_uuid from the room name and sets `KEEVAH_NOTICE_UUID` only when `Meeting.notes_requested` is true; the AudioSocket for that uuid writes `notice.load(key, dir)` as audio frames (as `_play_blocked_message` does) and closes. A caller moved into the room hears it through the `join` exten; for notes asked for at the start, `notes_requested` is set before `admit_caller` so the starter hears it.
- Notes switched on mid-meeting: no AudioSocket; Keeva says the fixed line herself when she joins (Task 5).

- [ ] **Step 1: Failing tests:** `test_the_meeting_notice_is_recorded_with_the_exact_text`; `test_a_leg_joining_a_meeting_with_notes_hears_the_notice`; `test_a_leg_joining_a_meeting_without_notes_hears_nothing`.
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS. Step 5: Commit** `feat(meetings): everyone joining a meeting with notes hears the notice (#57)`.

### Task 5: `NotesSession`: Keeva as the silent note-taker

**Files:**
- Create: `telephony/meeting_notes.py`
- Modify: `telephony/gemini_audio_bridge.py` (a meeting instruction in `build_system_instruction`, `build_meeting_tools()`), `telephony/meetings.py` (`MeetingRegistry.notes_on(call_uuid, *, by) -> Literal["started","already","off","unavailable"]`, `notes_off(call_uuid, *, by, reason)`, `notes: dict[str, NotesSession]`), `telephony/server.py` (build the bridge for a notes session)
- Test: `tests/test_meeting_notes.py` (new; fakes follow `tests/test_call_session.py`'s `FakeBridge`)

**Interfaces:**
- Produces:
  - `class NotesSession(meeting: Meeting, bridge, registry: MeetingRegistry, *, limit_seconds: int, receptionist_name: str)` with `async run(reader, writer)`, `transcript: list[tuple[str, str]]`, `async stop(reason)`.
  - **The audio gate:** `speaks_now() -> bool` is true only when (a) the current turn's input transcription contains `receptionist_name` (case-insensitive, whole word), or (b) the fixed notice line is being played. All other bridge audio is dropped, not queued.
  - Tools (declared in `build_meeting_tools`): `add_person(name: str)` (colleague or department only; resolved with the same directory the dashboard uses; refuses anything that looks like a phone number: "Outside numbers can only be added from the dashboard."), `who_is_here()`, `stop_notes()`. `add_person` calls `registry.add(call_uuid, Target(kind, ...), by="keeva (asked in the room)")` and answers the room with the result.
  - On join, when notes were switched on mid-meeting, she speaks the notice line once; when started at meeting start the notice already played (Task 4), so she says only "Keeva here, taking notes."
  - At `limit_seconds` she says goodbye, `stop("limit")`, and her leg hangs up; `MeetingRecord.notes_ended_reason = "limit"`.
  - `registry.notes_on` Originates her leg (Task 3 `add_keeva`), registers a `Person(kind="keeva")`, sets `meeting.record().notes = True`. If the leg does not come up within `JOIN_CHECK_SECONDS`, it returns `"unavailable"`, sets `notes_ended_reason = "failed"` and the meeting carries on.

- [ ] **Step 1: Failing tests (fake bridge and rooms):**
  - `test_she_is_silent_when_no_one_says_her_name` (input transcription without her name; her audio is dropped)
  - `test_she_speaks_when_addressed_by_name` and `test_a_name_in_an_earlier_turn_does_not_open_the_gate`
  - `test_add_person_adds_a_colleague` and `test_add_person_refuses_a_phone_number`
  - `test_stop_notes_hangs_up_her_leg_and_the_meeting_continues`
  - `test_the_limit_says_goodbye_and_leaves`
  - `test_a_leg_that_never_comes_up_marks_notes_failed_and_the_meeting_carries_on`
  - `test_notes_off_in_the_settings_refuses_notes_on` (`"off"`)
- [ ] **Step 2: Run; FAIL** (`pytest tests/test_meeting_notes.py -q`).
- [ ] **Step 3: Implement** the class, the gate, the tools and the registry methods. Keep the transcript lines `(speaker_label, text)` with the speaker `"Room"` (one mixed stream, so never a person's name).
- [ ] **Step 4: Run; PASS**, then all `tests/test_meeting*.py` and `tests/test_gemini_bridge.py`.
- [ ] **Step 5: Commit** `feat(meetings): Keeva takes notes in the room (#57)`.

### Task 6: The meeting summary

**Files:**
- Modify: `telephony/summary.py` (a meeting prompt and `summarize_meeting`), `telephony/meetings.py` (`_deliver` merges the notes into the ingest payload), `telephony/server.py` (wire the summariser)
- Test: `tests/test_summary.py`, `tests/test_meetings.py`

**Interfaces:**
- Produces: `summarize_meeting(generate, transcript: list[tuple[str, str]], people: list[dict], *, english: bool) -> Notes` using a meeting prompt: purpose, decisions, action items with an owner only when the speaker is clear from what was said, who attended. `_deliver` builds `record["transcript"]` from the caller's earlier session plus the notes transcript, `record["summary"]` and `record["action_items"]` from `summarize_meeting`; with notes off the record is unchanged (the PR 1 behaviour).
- Limits: the ingest caps stay (summary 20,000, 50 action items of 500).

- [ ] **Step 1: Failing tests:** `test_a_meeting_with_notes_ingests_a_summary_and_action_items`; `test_a_meeting_without_notes_ingests_as_before`; `test_summary_failure_still_ingests_the_row` (summariser raises → the row is ingested without a summary, nothing lost).
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS. Step 5: Commit** `feat(meetings): a summary and action items for a meeting with notes (#57)`.

### Task 7: Take notes from the dashboard

**Files:**
- Modify: `telephony/control.py` (action `meeting_notes` with a validator: `call_uuid`, `on: bool`, `by`), `telephony/service.py` (`meeting_notes(cmd)`), `backend/services/telephony_control.py` (wrapper), `backend/routers/live_calls.py` (`POST /api/live-calls/{call_uuid}/meeting/notes`, body `{"on": bool}`, `Cap.CALLS_MEETINGS`, audit `meetings.notes_on` / `meetings.notes_off`), `backend/schemas/internal.py` (`LiveMeeting.notes: bool`), `backend/permissions` matrix test, `frontend/src/features/dashboard/MeetingPanel.tsx` (a "Take notes" switch)
- Test: `tests/test_meeting_control.py`, `tests/test_meeting_routes.py`, `tests/test_permission_matrix.py` (new row, `outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN)` with `body={"on": True}`), `MeetingPanel.test.tsx`

**Interfaces:**
- Consumes: Task 5 `MeetingRegistry.notes_on/notes_off`.
- Produces: the live card shows "Keeva is taking notes" with a switch; a failed start shows "Keeva couldn't join. The meeting carries on."; the dashboard's **Add someone** flow gets a "Take notes" checkbox that, when ticked, calls `notes_on` once the room is open.

- [ ] **Step 1: Failing tests** for each file above (control validator accepts/refuses; route 409 when meetings are off, 404 for another organisation's call, audit written; the panel switch posts and shows the failure text).
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`pytest tests/test_meeting_control.py tests/test_meeting_routes.py tests/test_permission_matrix.py -q`, `npx vitest run MeetingPanel`).
- [ ] **Step 5: Commit** `feat(meetings): switch Keeva's notes on and off from the live card (#57)`.

### Task 8: Start a meeting by phone

**Files:**
- Modify: `telephony/call_session.py` (`start_meeting_by_phone`, the `start_meeting` tool handler in `_handle_tools` :713, and `TAKEOVER_BLOCKS` :58), `telephony/gemini_audio_bridge.py` (`_start_meeting_tool`, inserted beside `_dial_out_tool` at :619; prompt lines in `_colleague_lines` :358), `telephony/staff_calls.py` (resolve spoken targets to a `Target`), `telephony/backend_client.py` (reuse `dial_out` for the PIN check; a new `verify_pin(tenant_id, staff, pin)` only if `dial_out` cannot be reused)
- Test: `tests/test_call_session.py` (meeting-by-phone tests beside the existing meeting-from-call tests), `tests/test_staff_calls.py`

**Interfaces:**
- Produces:
  - Tool `start_meeting(people: list[str], notes: bool)` offered only when `meetings_enabled` and the caller is recognised staff. Each entry is an extension, a staff name, a department, or an outside number.
  - `CallSession.start_meeting_by_phone(people, notes) -> Literal["started","needs_pin","wrong_pin","off","unavailable","nobody_answered"]`: resolve entries (unknown ones are read back to the caller and refused); outside numbers need `dial_out_enabled`, the outside-line prefix, and the PIN collected with the existing `_collect_pin` (`PIN_MAX_DIGITS`, `PIN_TRIES=2`) and verified with the existing `/internal/dial-out` check; then `registry.create(..., asked_by=staff name, user_id=None)`, set `meeting.via = "phone"`, `registry.ring` each target, `admit_caller`, and `notes_on` when asked.
  - The staff member hears the waiting audio while the room fills (the existing `_start_waiting`). A person who does not answer is reported back: "Ahmed didn't answer."
  - Voice requests never carry the PIN: the PIN is collected from the keypad after Keeva says to key it.

- [ ] **Step 1: Failing tests:** `test_a_staff_caller_starts_a_meeting_with_two_colleagues`; `test_a_caller_who_is_not_staff_is_never_offered_the_tool`; `test_an_outside_number_needs_the_pin` and `test_a_wrong_pin_twice_ends_the_request`; `test_the_pin_is_not_in_the_transcript_or_the_state_file`; `test_someone_who_doesnt_answer_is_reported_back`; `test_meetings_off_refuses_politely`.
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`pytest tests/test_call_session.py tests/test_staff_calls.py -q`).
- [ ] **Step 5: Commit** `feat(meetings): staff start a meeting by phoning Keeva (#57)`.

### Task 9: The notes email

**Files:**
- Modify: `backend/routers/internal.py` (after ingest of `kind="meeting"` with `meeting.notes`, queue the job), `backend/services/email_service.py` (`send_meeting_notes_job(tenant_id, call_log_id, db_engine)`, `format_meeting_email(...)`), `backend/routers/call_logs.py` (reuse `_StaffGate` for a phone requester), `backend/schemas/call_log.py` (`MeetingRecord.email`, `requested_by_email` kept server-side only)
- Test: `tests/test_meeting_email.py` (new), `tests/test_email_service.py`

**Interfaces:**
- Produces:
  - Recipient: for `via="dashboard"`, the member's account email (`asked_by_user_id` → `User.email`); for `via="phone"`, the `email` of the staff directory entry whose `extension` equals `asked_by_extension`, accepted only when `_StaffGate.problem(person)` is empty.
  - Sent only when `is_encrypted(config)`; otherwise `MeetingRecord.email = "no_tls"`. No address: `"no_address"`. Gate refused: `"not_allowed"`. SMTP error: `"failed"` plus the existing `call_logs.email_failed` audit.
  - Body: summary, action items, each person with join and leave times and how long they stayed, the total length, a link to the Call logs row. Audit `meetings.notes_sent` on success.

- [ ] **Step 1: Failing tests:** `test_the_dashboard_requester_gets_the_notes`; `test_the_phone_requester_gets_them_at_their_directory_address`; `test_no_address_records_no_address_and_sends_nothing`; `test_without_tls_nothing_is_sent_and_the_row_says_so`; `test_an_address_the_staff_gate_refuses_is_not_used`; `test_nobody_else_is_copied`; `test_a_meeting_without_notes_sends_no_email`.
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`pytest tests/test_meeting_email.py tests/test_email_service.py -q`).
- [ ] **Step 5: Commit** `feat(meetings): the notes are emailed to the person who asked (#57)`.

### Task 10: Call logs, the manual and the changelog

**Files:**
- Modify: `frontend/src/features/call-logs/` (the Meeting detail shows notes status, the summary and action items, and the email status as a plain sentence: "Notes emailed to you", "No email sent: no address on file", "No email sent: the email server isn't encrypted"), `docs/using-keevah.md` ("### Bring someone into the call": notes, asking Keeva by name, what she will and won't do), `docs/admin-and-settings.md` (the new setting and the `keeva` exten upgrade note), `README.md` (the "Upgrading to meetings" paragraph), `CHANGELOG.md` (`[Unreleased]` entries)
- Test: `frontend/src/features/call-logs/*.test.tsx`

- [ ] **Step 1: Failing tests** for the three email-status sentences and the notes block in the Meeting detail.
- [ ] **Step 2: Run; FAIL. Step 3: implement. Step 4: run; PASS** (`npx vitest run call-logs`, `npx tsc -b --noEmit`, `npm run build` stays under the 201 KB budget).
- [ ] **Step 5: Commit** `docs(meetings): notes in Call logs, the manual and the changelog (#57)`.

---

## Verification before this PR is merged
1. Full backend suite and the dashboard suite, as in the release process.
2. A real-browser check of the live card's Take notes switch with the Playwright container pattern used for the Reception view (`logs/rc.py`).
3. **Manual check on a real Asterisk (cannot be automated here, so it gates the release):**
   - The Originate with `Application=ConfBridge` plus the `keeva` exten really leaves audio flowing both ways between the room and the AudioSocket.
   - A joiner hears the notice before the room.
   - Two humans and Keeva: she stays silent until addressed, adds a colleague by voice, and her leg leaves at `stop_notes`.
   - The meeting ends when both humans leave while Keeva is still in the room.
   - A phone-started meeting with one outside number: the PIN is keyed, never spoken.
   - Meetings stay off until an admin switches them on; the dialplan upgrade note is complete.

## Self-review notes
- **Spec coverage (PR 2):** phone start (Task 8), adding by voice (Task 5), PIN for outside numbers (Task 8), the notice (Tasks 4 and 5), notes and the email (Tasks 5, 6, 9), the notes limit (Tasks 2 and 5), `meetings.notes_sent` (Task 9). Left to PR 3: Usage minutes and the `call_tally` change, edge cases of the limits, final docs. Left out by the user's choices: outside callers asking for conferences, Teams or Zoom, calls already put through.
- **Risks I am carrying:** the Local-channel Originate pattern is verified only on a real Asterisk; the audio gate depends on Gemini's input transcription arriving before it starts to speak, so the gate holds audio until the turn's transcription is complete (a small delay when she is addressed is acceptable, speaking out of turn is not).
- **Type names** used across tasks: `Person(kind="keeva")`, `MeetingRegistry.notes_on/notes_off`, `NotesSession`, `Rooms.add_keeva`, `MeetingRecord.notes/notes_started_at/notes_ended_reason/email`, `config["meetings_notes_minutes"]`, `meeting_notice_key`.
