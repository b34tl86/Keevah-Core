# Call recording, release 1: the part Keeva handles (#32)

Spec for issue #32 of the showcase repo (b34tl86/Keevah). The whole-call part, including after a transfer, is a
separate issue (#67) and is **out of scope here**.

## Intent
Let an organisation record the calls Keeva answers, keep the audio encrypted for a chosen time, and let permitted
people play, download or delete it from the call log. Callers are always told. It is off until an administrator
switches it on.

## Goals
- A **Record calls** toggle in Settings → Reception settings → Call recording. Off by default, per organisation.
- Retention choice: 30 / 90 / 180 / 365 days, or until deleted. Old recordings are deleted automatically.
- Recording can't be switched on until the AI notice says the call is **recorded** (today's wording says
  "transcribed", which isn't enough).
- Each department can be excluded from recording (for example HR). The department is only known once the caller says
  what they need, so recording starts for every call and is **discarded in full** the moment an excluded department
  is chosen (a transfer to it, or it is noted on the call); the call log says "Not recorded: excluded department".
- A caller on the do-not-record/transcribe list (#37) is never kept: the recording is discarded when the call is saved.
- Caller and Keeva on separate channels, Opus, encrypted at rest, linked to the call log entry beside the
  transcript and summary.
- Play (with the transcript alongside, jump to a point), download, delete one recording.
- Four permissions: Listen to recordings, Download recordings, Delete recordings, Manage recording settings.
- Audit log: every play, download, delete and settings change.
- System health shows storage used, with a low-space warning. Backups include recordings, with an option to leave
  them out.
- A failed recording never affects the call; the call log shows "Not recorded" with the reason.

## Non-goals
- Anything after a transfer to a person or department (#67). A transferred call's recording ends at the transfer.
- Recording staff dial-out and consult legs, or meetings (Keeva's own notes calls).
- Speech-to-text from the audio (transcripts come from the model as today).
- Editing, sharing links, or exporting audio outside the dashboard download.

## Anti-goals
- Recording that is on without the caller being told.
- Any delay to the call, the greeting, or a transfer.
- Audio stored unencrypted, even briefly on disk.

## Constraints
- Reuse `backend/services/crypto.py` (`encrypt_bytes` / `decrypt_bytes`, the transcript key). No new key.
- `ffmpeg` is already installed by `scripts/install.sh`; recording can't be switched on where it is missing.
- The telephony service and the backend are separate processes sharing a folder, as for waiting audio
  (`WAITING_AUDIO_DIR`); recordings get their own folder per organisation.
- Public repo rules: nothing private in the issue, docs or CHANGELOG.

## Approaches considered
- **A. Keeva part only, inside Keevah (chosen by the user).** Testable here; no dialplan change.
- B. Whole call only, in Asterisk `MixMonitor`. Full call, but untestable here and bypasses the notice check.
- C. Both together. Largest release, and the Asterisk half would ship untested.
Chosen: A, with B tracked as #67. Settings and storage built here are reused by B unchanged.

## Design
- **Capture:** in `CallSession` at the Asterisk boundary, where both sides are already 8 kHz: caller frames in, Keeva
  frames out. Two channels (caller left, Keeva right), piped to a single `ffmpeg` child encoding Opus, so audio is
  never held as raw PCM for long. Recording starts when the call starts (the notice is part of it) and stops at the
  transfer or hang-up.
- **Storing:** when the call ends, the encoded file is encrypted with `encrypt_bytes` and written to
  `RECORDINGS_DIR/<tenant>/<name>.opus.enc` (name unguessable, not the caller's number). No plaintext file is
  written. A maximum length (two hours) bounds memory.
- **Linking:** the call log entry gets a recording state (recorded / not recorded + reason) and the file name;
  the call detail shows the player. Playing and downloading decrypt on the fly in the backend.
- **Settings:** a `call_recording` setting on the organisation (enabled, retention, excluded departments), saved
  through the same route and normaliser pattern as `waiting_audio`. Switching on is refused while the notice doesn't
  say recorded or `ffmpeg` is missing; the page says why.
- **Retention:** a daily job deletes files past the retention and clears the call log link.
- **Permissions and audit:** four new caps in `backend/permissions.py` with plain descriptions; every play,
  download, delete and settings change is an audit event.
- **Storage:** System health reads the folder size and warns on low disk space; backups include the folder unless
  an "include recordings" option is off.

## Left to the builder
Exact column names, migration, the audio mix and `ffmpeg` flags, the player component, wording of the settings
copy and the "Not recorded" reasons, test layout.

## Must be checked on a real call (cannot be tested here)
A recording of an actual call is clear on both sides; the notice is heard first; a transferred call keeps working
and the recording stops cleanly at the transfer.
