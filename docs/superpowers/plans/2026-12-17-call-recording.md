# Call Recording (release 1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let an organisation record the part of each call Keeva handles, keep it encrypted for a chosen time, and let permitted people play, download or delete it from the call log.

**Architecture:** `CallSession` feeds both audio directions (8 kHz, at the Asterisk boundary) into a `Recorder` that pipes a two-channel stream to one `ffmpeg` child encoding Opus. At the end of the call the encoded bytes are Fernet-encrypted and written to `RECORDINGS_DIR/<tenant>/<name>.opus.enc`; the call log entry links to it through the ingest payload. The backend decrypts on the fly to play or download. Settings follow the Meetings (#57) pattern: flat tenant columns, a settings card, caps in `SETTINGS_FIELD_CAPS`.

**Tech Stack:** FastAPI, SQLAlchemy, Python telephony service (asyncio), `ffmpeg` (already installed by `scripts/install.sh`), Fernet via `backend/services/crypto.py`, React + TypeScript + vitest.

**Spec:** `docs/superpowers/specs/2026-12-17-call-recording-design.md` (the whole-call part is issue #67 and out of scope).

## Global Constraints

- Off by default; per organisation.
- Retention choices: 30 / 90 / 180 / 365 days, or until deleted (`None`).
- Recording can't be switched on until the AI notice says the call is "recorded" and `ffmpeg` is present.
- Audio is never written unencrypted to disk. Maximum recording length 7200 seconds.
- Reuse `encrypt_bytes` / `decrypt_bytes` in `backend/services/crypto.py`; no new key.
- Recording never delays or fails a call; a failure shows "Not recorded" with a reason.
- Four new caps: `recordings.listen` "Listen to recordings", `recordings.download` "Download recordings", `recordings.delete` "Delete recordings", `recordings.manage` "Manage recording settings".
- Audit events: `recording.played`, `recording.downloaded`, `recording.deleted`, `recording.settings_changed`.
- Public repo: no private details in docs, CHANGELOG or tests.
- Backend tests run in Docker `python:3.12-slim` with `requirements-dev.txt` and `ffmpeg` installed (`apt-get install -y ffmpeg`); dashboard tests via `bash .superpowers/dash.sh` style (node:22). Tests that need real ffmpeg skip when it is absent.

## Review Focus

1. `ffmpeg` is missing or dies mid-call: the call carries on, the recording is marked failed with a reason, no exception reaches the caller (Task 3).
2. The call ends abruptly (caller hangs up mid-sentence): the file written is still a decodable Opus file (Task 3).
3. A caller on the do-not-record list (#37): nothing is kept, file deleted when the call is saved (Task 4).
4. Deleting a call log (retention, caller erasure, organisation erasure) must delete its recording file, or encrypted audio outlives its record (Task 6).
5. A setting changed mid-call: the call keeps the setting it started with; the next call uses the new one (Task 3).

---

### Task 1: Settings fields, notice rule and the telephony config

**Files:**
- Modify: `backend/models/tenant.py`, `backend/database.py` (`_ensure_column` lines near 197), `backend/schemas/tenant.py` (update model ~line 334, out model ~438), `backend/routers/tenants.py`, `backend/permissions.py` (`SETTINGS_FIELD_CAPS` ~line 287), `backend/schemas/internal.py` (`TelephonyConfig`), `backend/routers/internal.py` (`telephony_config`), `backend/services/ai_notice.py`
- Create: `backend/services/call_recording.py`
- Test: `tests/test_call_recording_settings.py`

**Interfaces:**
- Produces: tenant columns `call_recording_enabled: bool` (default False), `call_recording_keep_days: int | None` (30/90/180/365 or None), `call_recording_excluded_departments: list[str]` (JSON, default `[]`), `call_recording_in_backups: bool` (default True). `TelephonyConfig.recording: {"enabled": bool, "excluded_departments": list[str]}`. `call_recording.problem(tenant, ffmpeg_present: bool) -> str | None` (the reason it can't be enabled). `ai_notice.says_recorded(text: str) -> bool`.

- [ ] **Step 1: Write failing tests** in `tests/test_call_recording_settings.py`: (a) PATCH `call_recording_enabled=true` is refused with 422 and a message containing "notice" while the notice wording says only "transcribed"; (b) accepted once the notice reads "…This call is recorded."; (c) refused with a message containing "ffmpeg" when `shutil.which` is patched to `None`; (d) `call_recording_keep_days=45` is rejected, `None` and `90` accepted; (e) unknown department names in `call_recording_excluded_departments` are rejected, known ones saved; (f) a user without `recordings.manage` gets 403 on any of the four fields; (h) changing any of the four fields writes an audit event `recording.settings_changed` naming the fields, not the values of the department list; (g) `/internal/config/{id}` returns `recording` with `enabled` false by default, true after enabling, and the excluded names.
- [ ] **Step 2: Run** `pytest tests/test_call_recording_settings.py -q` — expect FAIL.
- [ ] **Step 3: Implement** the columns (with `_ensure_column` migration lines), schema fields (a `RecordingKeepDays = Literal[30, 90, 180, 365] | None`), `ai_notice.says_recorded` (case-insensitive: the words "recorded" or "recording"), `call_recording.problem`, validation in the tenants route where `waiting_audio` is normalised, the four fields mapped to `Cap.RECORDINGS_MANAGE` (Task 2 adds the cap; add the enum member here so the map compiles), and the `recording` block in `telephony_config`. The existing `SAYS_TRANSCRIBED` message stays for the notice editor; recording adds its own message "Add that the call is recorded to the AI notice first."
- [ ] **Step 4: Run** the new test file plus `tests/test_ai_notice*.py tests/test_tenants*.py` — expect PASS.
- [ ] **Step 5: Commit** `feat(recording): settings fields, notice rule and telephony config (#32)`.

### Task 2: Permissions

**Files:**
- Modify: `backend/permissions.py` (`Cap`, `CAP_GROUPS`, `CAP_INFO`, built-in role sets ~lines 224-231)
- Test: `tests/test_permissions.py` (add cases) or `tests/test_recording_permissions.py`

**Interfaces:**
- Produces: `Cap.RECORDINGS_LISTEN`, `RECORDINGS_DOWNLOAD`, `RECORDINGS_DELETE`, `RECORDINGS_MANAGE` with the values in Global Constraints, group "Call logs" for the first three and "Reception" for manage.

- [ ] **Step 1: Write failing tests**: each cap has a `CAP_INFO` entry with a non-empty label and explanation; the existing test that every `Cap` appears in `CAP_INFO` passes; the built-in Administrator role has all four; the built-in read-only/staff roles have none; `recordings.download` and `recordings.delete` are not implied by `recordings.listen`.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** the enum members, `CAP_INFO` entries (plain explanations: "Play recorded calls", "Save recorded calls to this computer", "Delete a recorded call", "Turn call recording on and choose how long it is kept"), and add all four to the administrator set only.
- [ ] **Step 4: Run** `pytest tests/test_permissions*.py tests/test_roles*.py -q` — expect PASS.
- [ ] **Step 5: Commit** `feat(recording): four recording permissions (#32)`.

### Task 3: The recorder in the telephony service

**Files:**
- Create: `telephony/recorder.py`
- Modify: `telephony/call_session.py` (hook where caller frames arrive and Keeva frames are written to the Asterisk socket; teardown at ~line 480; ingest payload near line 1951), `telephony/server.py` (build a recorder factory from config), `telephony/backend_client.py` only if the payload needs it
- Test: `tests/test_recorder.py`, `tests/test_call_session_recording.py`

**Interfaces:**
- Produces: `class Recorder` in `telephony/recorder.py`:
  - `Recorder(ffmpeg_path: str | None, *, max_seconds: int = 7200)`
  - `async start() -> None` (never raises; sets `failure` on error)
  - `feed_caller(pcm_8k: bytes) -> None` and `feed_keeva(pcm_8k: bytes) -> None` (non-blocking; drop audio rather than wait)
  - `discard(reason: str) -> None` (stops, throws everything away; `failure = reason`)
  - `async finish() -> bytes | None` (encoded Opus, `None` if discarded or failed)
  - `failure: str | None`, `seconds: int`
- Consumes: Task 1's `recording` config block (`enabled`, `excluded_departments`).
- Produces for Task 4: the ingest payload gains `recording: {"seconds": int, "ogg": bytes-as-base64} | None` and `recording_note: str | None` ("Not recorded" reasons: "ffmpeg is not installed", "the recording failed", "an excluded department", "too long", "recording was off").

- [ ] **Step 1: Write failing tests** for `Recorder` using a stub encoder script (a small Python file that copies stdin to stdout) injected via `ffmpeg_path`, plus one real-ffmpeg test marked skip-if-missing: (a) two interleaved feeds produce output of both channels (stereo, left caller / right Keeva) — decode the real-ffmpeg output and assert two channels and non-silence on each; (b) `finish()` after an abrupt end still returns decodable data (real ffmpeg); (c) `ffmpeg_path=None` → `start()` doesn't raise, `failure == "ffmpeg is not installed"`, `finish()` returns `None`, feeds are no-ops; (d) the encoder process killed mid-call → feeds don't raise, `failure == "the recording failed"`; (e) `discard("an excluded department")` → `finish()` is `None` and the reason is kept; (f) beyond `max_seconds` it stops accepting audio and keeps what it has, `failure` stays `None` but `seconds == max_seconds`; (g) `feed_*` returns in under 5 ms with a stalled encoder (bounded queue drops frames).
  Then in `tests/test_call_session_recording.py`, with the existing `CallSession` test harness: (h) recording enabled → the payload carries `recording`; (i) disabled → no recorder is started and the payload has neither `recording` nor `recording_note`; (j) an excluded department chosen (transfer or noted department) → `discard` called, payload `recording_note == "an excluded department"`; (k) the recording ends at the transfer: no audio fed after the bridge hands over; (l) a recorder that raises in `finish()` never changes the call's disposition or delays hang-up past the existing timing; (m) a settings change after the call started doesn't affect it (config read once at start).
- [ ] **Step 2: Run** `pytest tests/test_recorder.py tests/test_call_session_recording.py -q` — expect FAIL.
- [ ] **Step 3: Implement `Recorder`**: spawn `ffmpeg -f s16le -ar 8000 -ac 2 -i pipe:0 -c:a libopus -b:a 16k -f ogg pipe:1` with raw PCM stereo interleaved from a 20 ms mixing tick that pairs the latest caller frame (left) with the latest Keeva frame (right), silence when one side is quiet. Bounded `asyncio.Queue` (drop oldest on full). Read stdout concurrently into a `bytearray`. Everything wrapped so no exception leaves the class.
- [ ] **Step 4: Wire `CallSession`**: create the recorder in `run()` when `ctx.config["recording"]["enabled"]` is true; feed at the points where caller 8 kHz frames are received from the Asterisk reader and where Keeva's 8 kHz frames are written to it; call `discard("an excluded department")` where a department is chosen (the transfer-to-department handlers and `department_noted`) when its name is in `excluded_departments`; stop feeding when the bridge hands the call over (transfer); in `_teardown`, `finish()` inside the existing error guard and add `recording` and `recording_note` to the ingest payload.
- [ ] **Step 5: Run** the two test files and `pytest tests/test_call_session*.py tests/test_telephony*.py -q` — expect PASS.
- [ ] **Step 6: Commit** `feat(recording): record the Keeva part of a call (#32)`.

### Task 4: Storing the recording and linking it to the call log

**Files:**
- Create: none new beyond Task 1's `backend/services/call_recording.py` (extend it)
- Modify: `backend/config.py` (`recordings_dir: str = "data/recordings"`, validator list at ~line 150), `backend/models/call_log.py`, `backend/database.py` (`_ensure_column` for the new columns), `backend/schemas/internal.py` (ingest payload: `recording`, `recording_note`), `backend/services/call_service.py` (ingest at ~line 200-207), `backend/schemas/call_log.py` (detail out: `recording: {"state": "recorded"|"not_recorded", "seconds": int|None, "reason": str|None} | None`)
- Test: `tests/test_call_recording_store.py`

**Interfaces:**
- Produces in `backend/services/call_recording.py`: `folder(tenant_id: int) -> Path`; `new_name() -> str` (64 hex chars); `path(tenant_id: int, name: str) -> Path` (raises `ValueError` on a name that isn't 64 hex chars, as `waiting_audio.audio_path`); `save(tenant_id: int, opus: bytes) -> str` (encrypts with `encrypt_bytes`, writes atomically via a `.part` file, returns the name); `read(tenant_id: int, name: str) -> bytes | None` (decrypted); `delete(tenant_id: int, name: str) -> None` (missing file is fine); `used_bytes(tenant_id: int | None = None) -> int`.
- CallLog columns: `recording_name: str | None` (String 64), `recording_seconds: int | None`, `recording_note: str | None` (String 120).

- [ ] **Step 1: Write failing tests**: (a) `save` then `read` round-trips and the stored bytes don't contain the plain Opus header `OggS`; (b) `path` refuses `../x` and short names; (c) ingest with a `recording` payload for a normal caller stores the file and the call detail shows `state == "recorded"` with the seconds; (d) ingest with only `recording_note` shows `not_recorded` with that reason and no file; (e) **do-not-record caller (#37)**: ingest for an opted-out caller stores nothing, links nothing, and the detail shows no recording block; (f) an organisation with recording switched off when the call arrives (setting turned off mid-call) still stores the call's recording, since the call started with it on — assert it is kept and playable; (g) a payload recording over 60 MB is rejected without failing the call log itself.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** the service functions, config, columns and migration, ingest handling (`private` from `caller_data.is_opted_out` → skip saving), and the detail schema.
- [ ] **Step 4: Run** the new file plus `tests/test_ingest*.py tests/test_call_logs*.py` — expect PASS.
- [ ] **Step 5: Commit** `feat(recording): store recordings encrypted and link them to the call log (#32)`.

### Task 5: Play, download and delete (API)

**Files:**
- Create: `backend/routers/recordings.py`
- Modify: `backend/main.py` (include router, near the other `include_router` calls), `backend/schemas/call_log.py` if the list needs a `has_recording` flag
- Test: `tests/test_recordings_api.py`

**Interfaces:**
- Consumes: Task 4's `call_recording.read/delete/path`, Task 2's caps.
- Produces: `GET /api/call-logs/{call_id}/recording` (cap `recordings.listen`, streams `audio/ogg`, honours `Range` so the player can jump), `GET /api/call-logs/{call_id}/recording/download` (cap `recordings.download`, `Content-Disposition: attachment; filename="call-<id>.opus"`), `DELETE /api/call-logs/{call_id}/recording` (cap `recordings.delete`, 204, clears the three CallLog columns and the file). Each scoped to the caller's organisation like `_call_in_scope` in `backend/routers/call_logs.py`.

- [ ] **Step 1: Write failing tests**: (a) listen with the cap returns the decrypted bytes and writes an audit event `recording.played`; (b) a user with `calls.view` but not `recordings.listen` gets 403; (c) a `Range: bytes=0-99` request returns 206 and 100 bytes; (d) download sets attachment disposition and audits `recording.downloaded`; (e) delete removes the file and columns, audits `recording.deleted`, and a second delete returns 404; (f) another organisation's call id returns 404, never the audio; (g) a call whose recording the user may not hear (also lacks `calls.transcripts` for that department, if the existing `_reads_transcripts` rule applies) follows the same rule as transcripts.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** the router, using the existing audit helper in `backend/services/audit_service.py` and the org-scoping dependency used by `call_logs.py`; decrypt once per request; implement a single `Range` slice.
- [ ] **Step 4: Run** `pytest tests/test_recordings_api.py tests/test_audit*.py -q` — expect PASS.
- [ ] **Step 5: Commit** `feat(recording): play, download and delete a recording (#32)`.

### Task 6: Retention, erasure, storage and backups

**Files:**
- Modify: `backend/services/retention.py` (`purge_expired`, ~line 28-45), `backend/services/caller_data.py` (`_erase_calls`, ~line 265), `backend/services/org_erasure.py`, `backend/services/backup/archive.py` (FOLDERS/MEMBERS/`_files_under` blocks near lines 47-61 and 452-456), `backend/services/backup/runner.py` (~lines 431, 461), `backend/services/dashboard_status.py` or the System health service that lists checks, `backend/main.py` (scheduler job)
- Test: `tests/test_recording_retention.py`

**Interfaces:**
- Consumes: Task 4's `call_recording.delete/used_bytes`.
- Produces: `call_recording.purge_expired(db_factory) -> int` (deletes recordings older than each organisation's `call_recording_keep_days`; clears the link, leaves the call log), registered as a daily scheduler `Job("recording_retention", …)`; `call_recording.storage_status() -> {"used_bytes": int, "free_bytes": int, "low": bool}` (`low` when free space under 10 percent or 5 GB).

- [ ] **Step 1: Write failing tests**: (a) with keep_days=30, a 31-day-old recording is deleted (file gone, link cleared, call log kept) and a 29-day-old one stays; `None` deletes nothing; (b) existing `purge_expired` deleting an old call log also deletes its recording file; (c) caller erasure (`_erase_calls`) deletes the files of the erased calls; (d) organisation erasure removes the organisation's whole recordings folder; (e) a one-organisation backup includes that organisation's recording files when `call_recording_in_backups` is true and leaves them out when false; a full backup does the same per organisation; (f) `storage_status` reports used bytes for recordings and `low` is true when `shutil.disk_usage` is patched to 3 percent free; System health shows the storage line only when any organisation has recording enabled.
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** each piece, reusing the waiting-audio folder handling in the backup code (`recordings` member name, folder via `settings.recordings_dir`); an unrecoverable file-delete error is logged and retried next run, never raised.
- [ ] **Step 4: Run** `pytest tests/test_recording_retention.py tests/test_retention.py tests/test_backup*.py tests/test_caller_data*.py tests/test_org_erasure*.py -q` — expect PASS.
- [ ] **Step 5: Commit** `feat(recording): retention, erasure, storage and backups (#32)`.

### Task 7: Dashboard: settings card, call detail player, System health

**Files:**
- Create: `frontend/src/features/settings/CallRecordingSection.tsx`, `frontend/src/features/settings/CallRecordingSection.test.tsx`, `frontend/src/features/call-logs/RecordingPlayer.tsx`, `frontend/src/features/call-logs/RecordingPlayer.test.tsx`
- Modify: `frontend/src/features/settings/page-routes.tsx` / `pages.ts` (place the card in Reception settings beside Meetings), `frontend/src/features/settings/settings-form.ts` (new fields), `frontend/src/features/call-logs/CallDetailSheet.tsx` and `api.ts`, the System page component for the storage line, the backups section for nothing (the backup choice lives in the card)

**Interfaces:**
- Consumes: Tasks 1, 4, 5, 6 API fields: `call_recording_enabled`, `call_recording_keep_days`, `call_recording_excluded_departments`, `call_recording_in_backups`; call detail `recording`; the three recording endpoints; the settings save error message for "notice".
- Produces: `CallRecordingSection` (a card titled "Call recording" with a **Record calls** switch, "Keep recordings for" select 30/90/180/365 days/Until deleted, department checkboxes, "Include recordings in backups" switch) and `RecordingPlayer` (props `{ callId: number; seconds: number; can: { download: boolean; delete: boolean } }`).

- [ ] **Step 1: Write failing tests**: (a) the section shows the switch off by default and the retention select; (b) turning it on and saving sends the four fields; (c) when the server refuses with a notice message, that message is shown next to the switch and the switch returns to off; (d) departments list matches the organisation's departments; (e) a user without `recordings.manage` sees the card read-only; (f) `RecordingPlayer` renders an audio element pointing at the recording URL, a Download link only with `can.download`, a Delete button only with `can.delete` that asks to confirm before calling DELETE; (g) call detail with `recording.state == "not_recorded"` shows "Not recorded" and the reason, and a call with no recording block shows nothing; (h) the player's transcript lines are clickable and set `currentTime` from each line's `timestamp_ms` (transcript timing already exists); (i) System page shows "Recordings: X used" and a warning when `low`.
- [ ] **Step 2: Run** `npx vitest run` for the new files — expect FAIL.
- [ ] **Step 3: Implement** the card (reuse `SettingsSection` and the form conventions in `MeetingsSection.tsx`), the player (a native `<audio controls>` with `preload="none"`), the detail integration gated by the user's caps, and the System line. Copy follows the plain-language rules: "Record calls", "Keep recordings for", "Recordings are encrypted and deleted automatically." Run the board-header look unchanged (use `SettingsSection`).
- [ ] **Step 4: Run** `bash .superpowers/dash.sh`-style checks: `npx tsc -b --noEmit`, full `npx vitest run`, `npm run build` (initial JS budget 201 KB; the card and player load lazily with their routes so the budget isn't affected) — expect all green.
- [ ] **Step 5: Commit** `feat(recording): settings card, player and storage line (#32)`.

### Task 8: Documentation and CHANGELOG

**Files:**
- Modify: `CHANGELOG.md` (`[Unreleased]`: one "Added — Call recording" entry), `docs/admin-and-settings.md` (a "Call recording" section: switching on, the notice rule, retention, departments, permissions, storage, backups, privacy), `README.md` (config table row for `RECORDINGS_DIR`, `ffmpeg` requirement line near 705/722), `docs/` technical section describing the telephony recorder and the file layout (follow the waiting-audio entry at `docs/admin-and-settings.md:1446`)

- [ ] **Step 1:** Write the CHANGELOG entry in the same plain voice as the existing ones, and state plainly that the stretch after a transfer is not recorded (tracked separately).
- [ ] **Step 2:** Write the admin and technical docs; name `RECORDINGS_DIR` (default `data/recordings`), the four permissions and the audit events.
- [ ] **Step 3:** Run the whats-new generator test (`npm run -s whats-new`) and the docs tests (`pytest tests/test_docs*.py -q` if present) — expect PASS.
- [ ] **Step 4: Commit** `docs(recording): admin guide, technical notes and changelog (#32)`.

## Finishing

- Run the full backend suite in two halves (`tests/test_[a-l]*.py`, `tests/test_[m-z]*.py`) in Docker with `requirements-dev.txt` and ffmpeg installed; the one known flaky test is `test_drop_of_someone_who_joined_while_their_ring_looked_for_them`.
- A real-call check is still needed before the feature is called working: a recorded call is clear on both sides, the notice is heard first, a transferred call keeps working and its recording stops at the transfer.
