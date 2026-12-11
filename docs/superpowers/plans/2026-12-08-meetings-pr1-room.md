# Meetings, PR 1 of 3: "The room" (#57) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Staff with `calls.meetings` can press **Add someone** on a call Keeva is handling, or on a meeting in progress. They can then **Drop** people, **Leave**, and **End meeting** from the live card. The conversation is kept in Call logs as one **Meeting** row, with its own filter. Keeva is not in the room in this PR.

**Architecture:**
- **The room.** A ConfBridge room on Keevah's Asterisk, named `keevah-<call_uuid>`, in a new `[keevah-meeting]` context.
  - Every added leg is AMI-Originated into the context's `s` exten. It goes through the existing `/consult` and `/consult-result` AGI steps (screened, or direct for the person who pressed the button), then `ConfBridge()`.
  - The caller is AMI-Redirected into the context's `join` exten once the presser is in the room.
- **Who tracks it.** The telephony service's new `MeetingRegistry` owns a meeting once the caller has left Keeva. It polls `ConfbridgeList` every 2 s, posts the live card, saves an encrypted state file, and ingests one CallLog row (`kind="meeting"`) when the meeting ends.
- **The dashboard path.** The dashboard reaches it through the existing loopback control port, which is generalised from one action to a table of actions.

**Tech Stack:** Asterisk 20 (app_confbridge, AMI, FastAGI, AudioSocket), Python asyncio, FastAPI, SQLAlchemy, Pydantic v2, pytest. React 19, TanStack Query, shadcn Dialog/Sheet, vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-12-07-meetings-design.md`, "Delivery" item 1 only. Facts about today's code: `.superpowers/sdd/meetings-facts.md` (not committed; read it if you're dispatched).

## After merging master (2026-12-11, e07e605)
Master gained About Keevah (#62) and staff sharing (#63). Where this changes the plan:
- **`PERSON_GRANTABLE` already has nine entries:** the contacts four, `branding.manage`, `settings.staff`, `settings.sharing`, `guide.view` and `guide.ask`. The two meeting caps are appended after `guide.ask`, making eleven. Every built-in role already holds `guide.view` and `guide.ask`, and Managers hold `settings.staff`, so tests compare each role's overlap with `PERSON_GRANTABLE` exactly rather than asserting it is empty.
- **`with_implied`** already adds `contacts.view` (edit/delete), `settings.staff` (from `settings.departments`) and `guide.view` (from `guide.ask`). The meetings implication is added beside them; the frontend `members/api.ts` mirrors all of them.
- **`CAP_GROUPS`** has a new "Help" group. The meeting caps stay in "Live calls".
- **Docs:** the extra-access paragraph in `docs/admin-and-settings.md` (now near line 478, "the nine permissions") becomes eleven and names the two meeting caps; its "Rolling back" note (near line 1178) gains the meeting caps. The permission matrix is now near line 1100.
- **The manuals feed Ask for help.** `docs/using-keevah.md` ("Taking over a live call") gets a "### Bring someone into the call" subsection in Task 10, so the help chat can answer it. Manual sections must start with a heading and parse under `tests/test_guide_corpus.py` and `tests/test_guide_blocks.py`.
- **About Keevah's "What's new"** is built from dated CHANGELOG releases only, so the `[Unreleased]` entry needs nothing else. `backend/guide/features.json` (mirrored in the frontend) lists pages, not settings sections; meetings add no page, so it is unchanged.
- The line numbers in `.superpowers/sdd/meetings-facts.md` predate the merge: find code by name, not by line.

## Architecture decisions

1. **How the caller gets into the room: AMI Redirect, after the presser is confirmed in the room.**
   - Keeva tells the caller she's bringing someone in, and the caller hears the waiting audio.
   - The presser's extension is Originated into `[keevah-meeting],s` with a *direct* consult, so answering is the yes, as with Take call. It joins the room.
   - Once `ConfbridgeList` shows the presser's leg in the room, the telephony service sends `Setvar KEEVAH_MEETING_ROOM` on the caller's channel, then `Redirect` to `[keevah-meeting],join,1`.
   - Asterisk closes the AudioSocket. The `CallSession` ends normally, but `_finish` hands its finished payload to the meeting instead of ingesting it and instead of posting `ended`.
   - If any step fails before the Redirect, the presser's leg is hung up and Keeva carries on with the caller. The caller is never moved into a room that isn't proven to work.
2. **Who owns a live meeting: `MeetingRegistry` in the telephony service, polling `ConfbridgeList`, with no AMI event reader.**
   - One AMI connection per meeting's poll loop, polling every 2 s, reconnecting on error.
   - The poll gives join times (first seen in the room) and leave times (first poll where they're gone). These are accurate to 2 s, which is enough for "who was there and for how long".
   - An event reader would need `read = call` events, a long-lived connection and resubscription logic, for meetings that are rare. Polling is stateless, which also makes resuming after a restart simple.
   - Each person is matched by the `ChannelId` we gave their Originate, which is their Uniqueid, or by the caller's channel name.
3. **Data model: a Meeting is the call's own CallLog row, with `kind="meeting"` and a `meeting` JSON column.** It is not a separate table and not a second row.
   - The call that became a meeting keeps its `call_uuid`, live card, transcript and summary with Keeva.
   - The meeting adds the people, who asked, and the end. The row is ingested once, when the meeting ends.
   - Tallies, reports, webhooks, CSV and department scope all work unchanged, and nothing is counted twice.
   - Live calls: the same card (the same `call_uuid`) gets `status="meeting"` and a `meeting` object, so the SSE stream needs no new event type.
4. **The dashboard control path: `serve_control(port, secret, handlers)`, with one parser per action.**
   - The actions are `put_through`, `meeting_add`, `meeting_drop` and `meeting_end`. **Leave** is `meeting_drop` of your own person, matched by `user_id`.
   - The backend gets `telephony_control.send(command, wait_seconds)`, plus thin wrappers.
   - Every action is synchronous, as Take call is. The HTTP reply carries the outcome ("Ahmed didn't answer"), and the live card carries the state.
5. **Screening and briefing: reuse the warm-transfer consult machinery as it is.**
   - The added person's leg runs the same `/consult` → AudioSocket → `ConsultSession` → `/consult-result` path. So a voicemail, queue or menu is reported as no answer by the existing `RECORDING` checks and `report_decision`.
   - The briefing is `build_consult_instruction` with a meeting variant: who's calling and why (from the call's details when it became a meeting), who asked, and "Can you join?".
   - The presser uses `direct=True` (no AI on their leg), exactly as Take call does.
   - The post-answer wait (`started`, then the decision, then closed) is extracted from `CallSession._consult` into `consult.await_outcome()` so both callers share it.
   - This costs one short Gemini session per added person, as a warm transfer already does. That is not "Keeva in the room".
6. **Dialplan: one new `[keevah-meeting]` context. No confbridge.conf.**
   - The room's options are set inline with `Set(CONFBRIDGE(bridge|user,...))` on Asterisk's built-in `default_bridge` and `default_user`. So there is nothing to generate or `#include`, and nothing that varies by organisation.
   - The people limit is enforced by the telephony service. `max_members=11` is a backstop: 10 people, plus Keeva in PR 2.
   - `manager.conf` gains `reporting` in `write`, because `ConfbridgeList` and `ConfbridgeListRooms` are reporting-class actions.
   - The upgrade notes follow the `[keevah-consult]` precedent (README "Upgrading", admin docs, troubleshooting, CHANGELOG).
   - **Room for PR 2:** Keeva joins as a `Local/keeva@keevah-meeting` leg. That is a new exten in the same context, and a new person kind `"keeva"` in the same people list.
7. **Concurrency and failure:**
   - **A leg that fails to originate,** or never reaches `/consult`, counts as no answer. The latter logs a one-time warning naming `[keevah-meeting]`.
   - **The last person leaving:** the meeting ends when, after it opened, at most one person is in the room and nobody is ringing. That last person is hung up.
   - **AMI unreachable during a poll** is "unknown", never "empty": the meeting carries on.
   - **The telephony service restarting:** each meeting's state, and the call payload once it exists, is saved encrypted under `<log_dir>/meetings/`. At start-up, meetings whose room still has people are resumed. Those whose room is gone are ingested with `end_reason="lost"`.
   - **Two dashboard users:**
     - Turning a call into a meeting uses `registry.claim` (one at a time), and the `CallSession` `busy` guard.
     - On a meeting, a per-meeting `asyncio.Lock` reserves a "ringing" slot before ringing, so the people limit holds under concurrent adds.
     - A second Drop gets `not_found`.
     - End cancels the ringing adds, which hangs their legs up.

## Rulings on spec gaps
1. **Drop, Leave and End exist only once the call is a meeting.** On a call Keeva is handling, the only action is Add someone, which turns it into a meeting.
2. **On a meeting in progress, the presser isn't rung.** They can add themselves from the staff directory.
3. **A meeting ends when one person is left** (after it opened) and nobody is ringing. That person is hung up, rather than left alone listening to hold music.
4. **People limit: 3 to 10, default 6.** It counts everyone in the room or ringing, including the caller and the presser.
5. **The outside-line prefix may be empty.** The dial-out switch must be on, and the prefix is applied as set, the same as staff dial-out today. Only UAE numbers (`uae_number`) are allowed.
6. **The live strip still counts one per call.** A meeting card says "Meeting · N people". Each person counting toward #36 capacity is out of scope.
7. **The presser's leg is not screened** (direct, as Take call). Only added people are screened.
8. **The staff directory is the colleague list.** Members' extensions are only used for the presser.

## Global Constraints
- **Capabilities:**
  - `calls.meetings` ("Start meetings"): Owner, Admin, Manager and Receptionist.
  - `calls.meetings_outside` ("Add outside numbers to meetings"): Owner, Admin and Manager.
  - Both are in `PERSON_GRANTABLE`, and `calls.meetings_outside` implies `calls.meetings` (backend `with_implied` and frontend `members/api.ts`).
- **Gates on every meeting action:** the organisation's `allow_live_transfer`, `meetings_enabled` and `calls.meetings`.
  - Outside numbers also need `calls.meetings_outside` and `dial_out_enabled`. The number must pass `uae_number`, and it is dialled as `dial_string(e164, outside_line_prefix)`.
- **Settings → Receptionist → Meetings:**
  - `meetings_enabled`: default off.
  - `meetings_max_people`: integer 3–10, default 6.
  - Both use `Cap.SETTINGS_RECEPTION`.
  - The 60-minute notes limit and the notes switch are PR 2. Don't add them.
- **Routes**, each with an `org_scope(...)` gate, `@limiter.limit("20/minute")` on POST/DELETE, and a row in `tests/test_permission_matrix.py` plus `docs/admin-and-settings.md`'s matrix:
  - `GET /api/live-calls/meeting-choices`: `calls.meetings`.
  - `POST /api/live-calls/{call_uuid}/meeting/people`: `calls.meetings`, and `calls.meetings_outside` for `kind="outside"`.
  - `DELETE /api/live-calls/{call_uuid}/meeting/people/{person_id}`: `calls.meetings`.
  - `POST /api/live-calls/{call_uuid}/meeting/leave`: `calls.meetings`.
  - `POST /api/live-calls/{call_uuid}/meeting/end`: `calls.meetings`.
- **Audit actions:**
  - `meetings.started`, `meetings.person_added` and `meetings.person_dropped` (with `{"left": true}` for Leave) are recorded by the routes.
  - `meetings.ended` is recorded by the End route, or by ingest for a meeting that ended by itself.
  - `meetings.notes_sent` is PR 2.
- **Names, exact:**
  - The room is `keevah-<call_uuid>`, the context is `keevah-meeting`, and the room variable is `KEEVAH_MEETING_ROOM`.
  - Person ids are `secrets.token_hex(4)`.
  - The live status is `"meeting"`, and the CallLog kinds are `"call"` and `"meeting"`.
- **Copy, exact:**
  - "Add someone", "Drop", "Leave", "End meeting", "Meeting", "Meetings".
  - "Meeting · N people" ("1 person").
  - "Meetings are off for this organisation. An admin can turn them on in Settings → Receptionist."
  - "This meeting already has N people, the most it can have."
  - "That person has already left."
  - "This meeting has ended."
  - "Your phone didn't answer, so nobody was added. Keeva is still with the caller."
  - "NAME didn't answer." and "NAME said no."
- **Dashboard:**
  - Only existing tokens. 44 px targets on phones. Logical properties (`ps-`/`pe-`/`ms-`/`me-`/`start-`/`end-`).
  - Initial JS stays at or under 200 KB gzip (`npm run build` runs `check-build.mjs`). The Add someone dialog is `React.lazy`, because `LiveCallsSheet` lives in AppShell.
- **Tests never touch a real PBX.** Use `FakeAmi` (tests/test_ami.py), the fakes in `tests/test_call_session.py`, and the new `tests/meeting_fakes.py`. `conftest.no_live_ports` refuses ports 5038, 9092 and others.
- **Commits** end with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - Backend, in container keevah-py:
    `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/meetings/ /pmeet/ && mkdir -p /pmeet/frontend/src/lib && rsync -a /src/.worktrees/meetings/frontend/src/lib/role-caps.json /pmeet/frontend/src/lib/ && cd /pmeet && python -m pytest -q -p no:cacheprovider <files>"`
  - Frontend: in `frontend/` with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit`, `npm run lint` and `npm run build`. If `frontend/node_modules` is missing in the worktree, junction it to `G:/Projects/Keeva/frontend/node_modules`.
  - Known failure: WaitingAudio "uploads only with the rights confirmation".

## Review Focus
1. **The caller hangs up while the presser's phone rings.** The presser's leg stops ringing, no meeting is left behind, and the call is ingested as an ordinary call, not lost. Test in Task 6.
2. **An Asterisk without `[keevah-meeting]`, or without app_confbridge or the `reporting` permission.** The caller stays with Keeva, the presser's leg is hung up, a warning names the missing piece, and the dashboard gets 409 "unavailable". Test in Task 6.
3. **AMI can't be reached during a meeting.** Nobody is marked as left and the meeting doesn't end. Polling resumes when AMI is back. Test in Task 5.
4. **Two people press Add someone at the people limit.** Exactly one phone rings, and the other gets "full". Test in Task 5.
5. **The telephony service restarts mid-meeting.** The meeting is resumed from its state file, Drop and End still work, and exactly one Meeting row is ingested. If the room emptied while the service was down, the row has `end_reason="lost"`. Test in Task 5.

---

### Task 1: Capabilities and the Meetings switch (backend)

**Files:**
- Modify: `backend/permissions.py`:
  - `Cap`: `CALLS_MEETINGS = "calls.meetings"` and `CALLS_MEETINGS_OUTSIDE = "calls.meetings_outside"`;
  - `CAP_INFO`, in the "Live calls" group: "Start meetings" and "Add outside numbers to meetings";
  - `_RECEPTIONIST_CAPS` gets meetings; `_MANAGER_CAPS` gets both;
  - `PERSON_GRANTABLE` gets both;
  - `with_implied`: outside → meetings;
  - `TENANT_FIELD_CAPS`: both fields → `SETTINGS_RECEPTION`.
- Modify: `backend/models/tenant.py` (after `return_calls_window_hours`): `meetings_enabled` Boolean (default False, server_default "0") and `meetings_max_people` Integer (default 6, server_default "6").
- Modify: `backend/database.py` (after line 128): two `_ensure_column` calls, `"BOOLEAN NOT NULL DEFAULT 0"` and `"INTEGER NOT NULL DEFAULT 6"`.
- Modify: `backend/schemas/tenant.py`:
  - `MeetingPeople = Annotated[int, Field(ge=3, le=10)]`;
  - `TenantUpdate` gets `meetings_enabled: bool | None` and `meetings_max_people: MeetingPeople | None`;
  - `TenantOut` gets both.
- Modify: `backend/schemas/internal.py` `TelephonyConfig` (`meetings_enabled: bool = False`, `meetings_max_people: int = 6`) and `backend/routers/internal.py:127-170`, which fills them.
- Modify: `frontend/src/lib/role-caps.json` and `frontend/src/lib/capabilities.ts` (`Capability` union).
- Test: `tests/test_permissions.py`, `tests/test_member_extras.py`, `tests/test_frontend_role_caps.py`, `tests/test_editable_settings.py` and `tests/test_internal_router.py`.

**Interfaces:**
- Produces:
  - `Cap.CALLS_MEETINGS` and `Cap.CALLS_MEETINGS_OUTSIDE`.
  - `Tenant.meetings_enabled: bool` and `Tenant.meetings_max_people: int`.
  - The `TelephonyConfig` keys `meetings_enabled` and `meetings_max_people`, which the telephony side reads from `ctx.config`.

- [ ] **Step 1:** Write the failing tests:
  - `test_meeting_caps_by_role`:
    - `calls.meetings` is in owner, admin, manager and receptionist and not in staff;
    - `calls.meetings_outside` is in owner, admin and manager only.
  - `test_meetings_outside_implies_meetings`: `with_implied({Cap.CALLS_MEETINGS_OUTSIDE}) >= {Cap.CALLS_MEETINGS}`.
  - In test_member_extras, `test_meeting_caps_are_grantable_extras`: granting `calls.meetings_outside` to a Staff member gives effective caps containing both.
  - `test_meetings_settings_save_and_bounds`:
    - PATCH `meetings_enabled=true, meetings_max_people=8` saves both;
    - `2` and `11` give 422;
    - a fresh tenant reads `false` and `6`.
  - `test_internal_config_carries_meetings`: the config has `meetings_enabled` and `meetings_max_people`.
- [ ] **Step 2:** Run them with the backend command. They should fail on the missing attributes.
- [ ] **Step 3:** Implement the changes listed under Files. Keep role-caps.json's lists sorted.
- [ ] **Step 4:** Run `tests/test_permissions.py tests/test_member_extras.py tests/test_frontend_role_caps.py tests/test_editable_settings.py tests/test_internal_router.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): calls.meetings caps and the Meetings switch (#57)`.

### Task 2: The Meeting record and the Meetings filter (backend)

**Files:**
- Modify: `backend/models/call_log.py`:
  - `kind: Mapped[str] = mapped_column(String(10), default="call", server_default="call", index=True)`;
  - `meeting: Mapped[dict | None] = mapped_column(JSON(none_as_null=True), nullable=True)`.
- Modify: `backend/database.py`: `_ensure_column(conn, "call_logs", "kind", "VARCHAR(10) NOT NULL DEFAULT 'call'")` and `_ensure_column(conn, "call_logs", "meeting", "JSON")`.
- Modify: `backend/schemas/call_log.py`:
  - add `MeetingPerson` and `MeetingRecord`, beside `ReturnCallRecord`;
  - `CallLogIngest` gets `kind: Literal["call","meeting"] = "call"` and `meeting: MeetingRecord | None = None`, with a model validator: `kind == "meeting"` ⇔ `meeting is not None`;
  - `CallLogOut` gets `kind` and `meeting`.
- Modify: `backend/services/call_service.py`: `CallLogFilters.meetings: bool | None`, and `if filters.meetings: query.where(CallLog.kind == "meeting")`.
- Modify: `backend/routers/call_logs.py:48-67`: a `meetings` query param, the same way as `return_calls`.
- Modify: `backend/routers/internal.py` `ingest`: on a newly created row with `kind == "meeting"` and `meeting.end_reason != "ended"`, `audit_service.record(db, "meetings.ended", tenant_id=..., target_type="call", target_id=call_uuid, details={"reason": end_reason, "people": n})`.
- Test: `tests/test_meeting_record.py`

**Interfaces:**
- Produces, used by Task 5 and Task 9:
  - `MeetingPerson`:
    - `label` (ShortText ≤80);
    - `kind: Literal["caller","staff","department","outside"]` (PR 2 adds `"keeva"`);
    - `number` (`^[+0-9]{1,20}$` | None);
    - `added_by` (≤80 | None);
    - `outcome: Literal["joined","no_answer","declined","failed"]`;
    - `joined_at` and `left_at` (`JsonDatetime | None`);
    - `dropped_by` (≤80 | None).
  - `MeetingRecord`:
    - `asked_by` (≤80) and `asked_by_user_id: int | None`;
    - `via: Literal["dashboard"]` (PR 2 adds `"phone"`);
    - `started_at` and `ended_at`;
    - `end_reason: Literal["last_left","ended","lost"]` and `ended_by` (≤80 | None);
    - `people: list[MeetingPerson]`, at most 30.
  - `GET /api/call-logs?meetings=true`.

- [ ] **Step 1:** Write the failing tests in `tests/test_meeting_record.py`:
  - `test_ingest_stores_a_meeting`: ingest with `kind="meeting"` and a two-person `meeting`. The row has `kind == "meeting"`, `meeting["people"][1]["outcome"] == "joined"`, and the `GET /api/call-logs/{id}` output carries both.
  - `test_meeting_kind_needs_a_record`: `kind="meeting"` without `meeting` gives 422, and `meeting` with `kind="call"` gives 422.
  - `test_plain_calls_are_kind_call`: an ingest without the keys stores `kind == "call"`.
  - `test_meetings_filter`: one call and one meeting. `?meetings=true` returns only the meeting, and the CSV export with the same filter has one row.
  - `test_meetings_filter_respects_departments`: a department-limited viewer doesn't see a meeting on another department.
  - `test_ingest_audits_a_meeting_that_ended_by_itself`: `end_reason="last_left"` gives one `meetings.ended` audit row; `end_reason="ended"` gives none; a replay of the same `call_uuid` adds none.
- [ ] **Step 2:** Run `tests/test_meeting_record.py`. It should fail.
- [ ] **Step 3:** Implement the changes listed under Files. `ingest_call` needs no change, because the new fields are model columns.
- [ ] **Step 4:** Run `tests/test_meeting_record.py tests/test_internal_router.py tests/test_call_logs_router.py tests/test_return_call_storage.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): a Meeting is the call's own row, with a Meetings filter (#57)`.

### Task 3: The control port takes several actions

**Files:**
- Modify: `telephony/control.py`:
  - `Handler = Callable[[dict], Awaitable[str]]`;
  - `parse_command(raw, secret) -> tuple[dict | None, str | None]`, which checks the secret, then dispatches on `action` to the per-action validators `_put_through`, `_meeting_add`, `_meeting_drop` and `_meeting_end`;
  - `serve_control(port, secret, handlers: dict[str, Handler], host=HOST)`, where `ok = result in OK_RESULTS`.
- Modify: `backend/services/telephony_control.py`:
  - `send(command: dict, *, wait_seconds: float) -> str` (adds the secret; the same error words);
  - `put_through(...)` keeps its signature;
  - new `meeting_add`, `meeting_drop` and `meeting_end`.
- Modify: `telephony/service.py` `start()`: `handlers={"put_through": lambda c: self.put_through(c["call_uuid"], c["extension"], c["by"], c["reason"])}`. The meeting handlers are added in Task 6.
- Test: `tests/test_live_transfer.py` (its existing control cases, adapted to `handlers`) and `tests/test_meeting_control.py`.

**Interfaces:**
- Produces:
  - `OK_RESULTS = frozenset({"put_through","added","dropped","ended"})`.
  - The command shapes after validation (`by` is whitespace-collapsed, ≤80):
    - `{"action":"meeting_add","call_uuid","by","user_id":int>0,"host_extension":str|None,"target":{"kind":"staff"|"department"|"outside","dial":"^[0-9]{1,15}$","label":str≤80,"number":"^\+[0-9]{8,15}$" (outside only, else absent)}}`;
    - `{"action":"meeting_drop","call_uuid","person_id":"^[0-9a-f]{8}$","by","user_id":int>0}`;
    - `{"action":"meeting_end","call_uuid","by"}`.
  - `telephony_control.meeting_add(call_uuid, *, by, user_id, host_extension: str | None, target: dict, ring_seconds: int) -> str`, which waits `2 * ring_seconds + 90`.
  - `meeting_drop(call_uuid, person_id, *, by, user_id) -> str` and `meeting_end(call_uuid, *, by) -> str`, which each wait 20 s.
  - An action with no handler answers `"bad_request"`.

- [ ] **Step 1:** Write the failing tests:
  - Parametrised `parse_command` cases for each meeting action:
    - valid;
    - a bad uuid;
    - a dial with letters;
    - `kind="pbx"`;
    - a person_id of 9 characters;
    - `user_id=0`;
    - a label over 80;
    - `host_extension="12a"`;
    - a wrong secret → `"forbidden"`.
  - `test_serve_control_dispatches_by_action`: with handlers for two actions, each gets its command and `ok` follows `OK_RESULTS`; an unregistered action gives `{"ok": false, "result": "bad_request"}`.
  - `test_meeting_add_round_trip`: `telephony_control.meeting_add` against `serve_control(0, SECRET, {...})` returns the handler's word, and the handler saw `target["dial"]`.
- [ ] **Step 2:** Run `tests/test_meeting_control.py tests/test_live_transfer.py`. They should fail.
- [ ] **Step 3:** Implement the changes listed under Files.
- [ ] **Step 4:** Run the same files. They should pass.
- [ ] **Step 5:** Commit: `refactor(control): the dashboard's control port takes several actions (#57)`.

### Task 4: Rooms on Asterisk, the dialplan and the upgrade notes

**Files:**
- Create: `telephony/rooms.py`
- Modify: `asterisk/extensions.conf.example`: a commented `[keevah-meeting]` after `[ai-transfer]`, and a "Meeting" line in the call flow header.
- Modify: `asterisk/manager.conf.example`: `write = call,originate,system,reporting`, with the comment updated.
- Modify:
  - `README.md` (:317/:325 "Upgrading", troubleshooting :1043);
  - `docs/admin-and-settings.md` (:176 dialplan notes): the upgrade step is to copy `[keevah-meeting]`, check `module show like confbridge`, add `reporting` to the AMI `write`, then reload.
- Modify: `tests/test_ami.py` `FakeAmi`:
  - `lists: dict[str, list[dict]]`, answered as `Response: Success` + events + `EventList: Complete`;
  - `errors: dict[str, str]`, answered as `Response: Error` with that Message.
- Create: `tests/meeting_fakes.py` with `FakeRooms`.
- Test: `tests/test_rooms.py`

**Interfaces:**
- Produces, in `telephony/rooms.py`:
  - `MEETING_CONTEXT = "keevah-meeting"`, `ROOM_VARIABLE = "KEEVAH_MEETING_ROOM"`.
  - `room_name(call_uuid: str) -> str`, which returns `f"keevah-{call_uuid}"`, and `room_call_uuid(room: str) -> str | None`.
  - `RoomMember`, a frozen dataclass: `channel: str`, `uniqueid: str`, `number: str`, `name: str`.
  - `class Rooms(Protocol)`, implemented by `AsteriskRooms(ami_factory, *, ring_timeout=25)`:
    - `ring_in(trunk: str, dial: str, room: str, consult_id: str, label: str, *, channel_id: str, ring_timeout: int | None = None) -> bool`. This is a synchronous Originate:
      - `Channel=PJSIP/{dial}@{trunk}`, `Context=keevah-meeting`, `Exten=s`, `Priority=1`;
      - `Timeout=ring*1000`, `CallerID="Meeting: {label}"`;
      - `Variable=KEEVAH_CONSULT_ID={id},KEEVAH_MEETING_ROOM={room}`, `ChannelId=channel_id`.
      - Unsafe values return False, using `warm_transfer._SAFE_TOKEN` and `_EXTENSION`.
      - On `CancelledError` it hangs `channel_id` up in the background, then re-raises.
    - `move_in(channel: str, room: str) -> bool`: `Setvar KEEVAH_MEETING_ROOM` then `Redirect Context=keevah-meeting Exten=join Priority=1`.
    - `members(room: str) -> list[RoomMember] | None`: `ConfbridgeList Conference=room` through `action_list`.
      - An `AmiError` whose message has "No active conferences" or "No Conference by that name" gives `[]`.
      - Any other failure gives `None`, logging once per room a warning that names `reporting` in manager.conf when the message says "Permission denied".
    - `hang_up(channel: str) -> bool`: AMI `Hangup`.
    - `rooms() -> list[str] | None`: `ConfbridgeListRooms`, only names starting `keevah-`; `[]` on "No active conferences".
  - `tests/meeting_fakes.py`:
    - `FakeRooms`:
      - `members_by_room: dict[str, list[RoomMember]]`;
      - `answer: dict[str, bool]`, keyed by dial;
      - `fail_members: bool`, meaning return None;
      - `moved`, `hung_up` and `rung` lists;
      - an `on_ring` hook that plays the leg through a `ConsultContext`, the same way `FakeTransferer` does.
    - `member(channel=..., uniqueid=...)`.

The dialplan, exactly (the comments are yours, in the file's style):

```
[keevah-meeting]
exten => s,1,NoOp(Meeting: asking before joining ${KEEVAH_MEETING_ROOM})
 same => n,AGI(agi://127.0.0.1:4573/consult,${KEEVAH_CONSULT_ID})
 same => n,TryExec(AudioSocket(${KEEVAH_CONSULT_UUID},127.0.0.1:9092))
 same => n,AGI(agi://127.0.0.1:4573/consult-result,${KEEVAH_CONSULT_ID})
 same => n,GotoIf($["${KEEVAH_CONSULT_RESULT}" = "accept"]?join,1)
 same => n,Hangup()
exten => join,1,GotoIf($["${KEEVAH_MEETING_ROOM}" = ""]?done)
 same => n,Set(CONFBRIDGE(bridge,max_members)=11)
 same => n,Set(CONFBRIDGE(user,music_on_hold_when_empty)=yes)
 same => n,Set(CONFBRIDGE(user,announce_user_count)=no)
 same => n,ConfBridge(${KEEVAH_MEETING_ROOM})
 same => n(done),Hangup()
```

- [ ] **Step 1:** Write the failing tests in `tests/test_rooms.py`, against `FakeAmi`:
  - `test_ring_in_originates_into_keevah_meeting`: checks the Channel, Context, Exten, Variable and ChannelId fields above, and that the call is synchronous.
  - `test_ring_in_refuses_unsafe_values`: a room with a comma, a dial with `#`.
  - `test_ring_in_cancelled_hangs_the_leg_up`: delay Originate, cancel, and a `Hangup Channel=<channel_id>` is seen.
  - `test_move_in_sets_the_room_then_redirects`: action order Setvar, then Redirect, with `Exten == "join"`.
  - `test_members_reads_the_list`: two `ConfbridgeList` events give two `RoomMember`s with Uniqueid and Channel.
  - `test_members_empty_room_is_empty_not_unknown`: an error "No active conferences." gives `[]`.
  - `test_members_permission_denied_is_unknown`: gives `None`, with one warning containing "reporting".
  - `test_rooms_lists_only_keevah_rooms`.
  - `test_room_name_round_trip`: `room_call_uuid(room_name(u)) == u`; `room_call_uuid("other")` is None.
- [ ] **Step 2:** Run `tests/test_rooms.py`. It should fail on the import.
- [ ] **Step 3:** Implement `rooms.py` and the FakeAmi additions, then write the dialplan, the manager.conf change and the upgrade docs.
- [ ] **Step 4:** Run `tests/test_rooms.py tests/test_ami.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): ConfBridge rooms over AMI, and the [keevah-meeting] dialplan (#57)`.

### Task 5: MeetingRegistry: ringing people in, tracking, ending, resuming

**Files:**
- Create: `telephony/meetings.py`
- Modify: `telephony/consult.py`:
  - extract `await_outcome(consult, *, answered_at: float, timing, on_missing: Callable[[], None]) -> str` from `CallSession._consult`, covering the wait for `started`, the decision, then `closed` (returning ACCEPTED, DECLINED or NO_ANSWER);
  - `build_consult_instruction` gets the meeting variant, used when `summary.get("meeting")` is a dict `{"asked_by": str}`. The opening is: "You have phoned a colleague because {asked_by} would like them to join a call with a caller who is on the line now." The question is "Can you join the call?";
  - `ACCEPT_NEXT` becomes per-consult: "Thank them in a few words and say you're joining them in now. Then stop speaking." for meetings.
- Modify: `telephony/call_session.py` `_consult`: it calls `await_outcome`. Its behaviour is unchanged.
- Test: `tests/test_meetings.py`, and `tests/test_consult.py` (the instruction variant), plus the whole of `tests/test_call_session.py` as a regression check.

**Interfaces:**
- Consumes:
  - `Rooms`, `room_name` and `RoomMember` (Task 4);
  - `ConsultContext`, `open_consult(..., direct=)` and `close_consult` (the service's consult registry);
  - `Backend.post_live` and `Backend.ingest`;
  - `Timing`;
  - `encrypt_value` / `decrypt_value` (as `_dead_letter`).
- Produces, in `telephony/meetings.py`:
  - `Target`, a frozen dataclass: `kind: Literal["staff","department","outside","host"]`, `dial: str`, `label: str`, `number: str | None = None` (the E.164, for outside numbers only).
  - `Person`, a dataclass:
    - `id`, `label`, `kind` (`"caller"|"staff"|"department"|"outside"`; the host is `"staff"`), `dial: str | None`, `number: str | None` (the E.164 for outside numbers, else `dial`; the caller's is their caller ID);
    - `channel: str` (the Originate ChannelId, or the caller's channel name);
    - `state: Literal["ringing","in","left","no_answer","declined","failed"]`;
    - `added_by: str | None`, `user_id: int | None`;
    - `joined_at`, `left_at: datetime | None`, `dropped_by: str | None`.
  - `Meeting`:
    - fields: `call_uuid`, `tenant_id`, `room`, `trunk`, `asked_by`, `asked_by_user_id`, `started_at`, `max_people`, `brief: dict`, `settings: dict`, `people: list[Person]`, `opened: bool`, `ended_at`, `end_reason`, `ended_by`, `call_payload: dict | None`;
    - `live() -> dict`: the `LiveMeeting` shape of Task 7;
    - `record() -> dict`: the `MeetingRecord` shape of Task 2. `outcome` is `"joined"` for in/left, and `number` is `Person.number`.
  - `MeetingRegistry(rooms, consults, backend, *, timing, store_dir: Path | None, poll_seconds=2.0, heartbeat_seconds=600)`, with `meetings: dict[str, Meeting]`:
    - `create(ctx: CallContext, *, asked_by: str, user_id: int | None, brief: dict, settings: dict) -> Meeting`: adds the caller as a `Person` with `state="ringing"` and `channel=ctx.channel`, and saves the state file.
    - `ring(meeting, target: Target, *, by: str, user_id: int | None, direct: bool) -> str`, which returns `"added" | "no_answer" | "declined" | "full" | "ended" | "failed"`:
      - under the lock, check that `in + ringing < max_people` (else `"full"`), then append a ringing person;
      - open a consult with `summary={**brief, "meeting": {"asked_by": by}}` and `caller_channel=""`;
      - `rooms.ring_in(...)`, then `await_outcome` (`on_missing` logs once, naming `[keevah-meeting]`);
      - on ACCEPTED, wait up to `timing.consult_bridge` for the person to show in `rooms.members(room)`, which gives `"added"`. Otherwise hang them up and return `"failed"`.
    - `add(call_uuid, target, *, by, user_id) -> str`: `"not_found"` for an unknown or ended meeting, else `ring(..., direct=False)` as a tracked task that `end()` cancels.
    - `admit_caller(meeting) -> bool`: `rooms.move_in(caller.channel, room)`, then wait up to `timing.consult_bridge` for the caller in `members`. True sets `opened=True` and starts the poll task.
    - `drop(call_uuid, person_id, *, by, user_id) -> str`, which returns `"dropped" | "not_found" | "failed"`. A person whose `user_id == user_id` is recorded as having left, with no `dropped_by`.
    - `end(call_uuid, *, by) -> str`, which returns `"ended" | "not_found"`. It cancels ringing tasks, hangs everyone in the room up, and finishes with `end_reason="ended"`.
    - `discard(call_uuid) -> None`: the conversion failed, so hang up anyone rung, delete the state file, and forget it. Nothing is ingested.
    - `call_finished(call_uuid, payload: dict) -> None`: stores the payload and saves.
    - `resume() -> int`, run at start-up, and `stop() -> None`, which cancels the polls and keeps the files.
  - The poll loop, each tick:
    - `members(room)`. `None` means skip the tick, with no state change.
    - A person seen gets `state="in"`, with `joined_at` set once.
    - A person who was in and isn't seen now gets `state="left"` and `left_at=now`.
    - Any change posts live (`status="meeting"`, `meeting=live()`) and saves. A heartbeat post goes out every `heartbeat_seconds`, so the registry's 2 h stale timer never drops a quiet meeting.
    - It ends with `end_reason="last_left"` when `opened`, at most one person is `"in"`, and nobody is ringing. The remaining person is hung up.
  - Finishing:
    - Wait up to `timing.summary_timeout + 15` for `call_payload`. Without it, use a minimal payload: call_uuid, `caller_id="unknown"`, `disposition="completed"`, started_at, and `end_reason="meeting"`.
    - Send `{**payload, "kind": "meeting", "meeting": record(), "ended_at": ..., "duration_seconds": ...}` to `backend.ingest`. On False, dead-letter it the same way as `CallSession._dead_letter`.
    - Then post `status="ended"` and delete the state file.
  - The state file is `<store_dir>/<call_uuid>.meeting.enc`: `encrypt_value(json)` of the meeting's fields (settings minus `gemini_api_key`) and `call_payload`, written with mode 0o600.

- [ ] **Step 1:** Write the failing tests in `tests/test_meetings.py`, with `FakeRooms`, `FakeConsults`-like consults from `tests/meeting_fakes.py`, `FakeBackend` and `FAST` timing:
  - `test_ring_adds_a_person_who_says_yes`: the person's state is `"in"` with `joined_at`, a live post has `status == "meeting"`, and the consult summary has `meeting.asked_by`.
  - `test_ring_reports_no_answer_and_decline`: `answer=False` gives `"no_answer"`; a decision of no gives `"declined"`; the person is kept with that state.
  - `test_ring_never_reaching_consult_warns_once`: answered, but `started` is never set, gives `"no_answer"` and one warning containing "[keevah-meeting]".
  - `test_full_meeting_refuses_concurrently` (Review Focus 4): `max_people=3`, two in, and two `add`s gathered together. Exactly one rings; the other returns `"full"`.
  - `test_poll_marks_left_and_ends_with_one_left`: caller, host and guest are in; the guest disappears (`left_at` is set); then the caller disappears. The host is hung up, `end_reason == "last_left"`, and one ingest is made with `kind == "meeting"`, three people, and a live `ended` post.
  - `test_ami_down_is_not_empty` (Review Focus 3): `fail_members=True` for 5 ticks means nobody is marked as left and nothing ends. The ticks after that resume.
  - `test_drop_and_leave`: drop with another `user_id` sets `dropped_by`; drop of your own person has no `dropped_by`; a second drop returns `"not_found"`.
  - `test_end_stops_ringing_legs`: one leg ringing (`ring_in` is blocked), then `end()`. The ring task is cancelled, the FakeRooms records the hang-up, `end_reason == "ended"` and `ended_by` is set.
  - `test_ingest_waits_for_the_call_payload`: end before `call_finished`, then call `call_finished`. The ingested payload has the transcript from the call payload.
  - `test_failed_ingest_is_dead_lettered`.
  - `test_resume_after_restart` (Review Focus 5): save a meeting with a payload, then build a new registry on the same `store_dir`:
    - the room still has two people: `resume()` returns 1, and `drop` and `end` work;
    - the room is empty: one ingest with `end_reason == "lost"`, and the file is removed.
  - `test_state_file_holds_no_api_key`: decrypt the file; `"gemini_api_key"` is absent.
  - In `test_consult.py`, `test_meeting_instruction_asks_to_join`: it contains "join the call" and the asker's name, and not "take the call".
- [ ] **Step 2:** Run `tests/test_meetings.py tests/test_consult.py`. They should fail.
- [ ] **Step 3:** Implement `meetings.py` and the `consult.py` extraction, and switch `CallSession._consult` to `await_outcome`.
- [ ] **Step 4:** Run `tests/test_meetings.py tests/test_consult.py tests/test_call_session.py tests/test_transfer_notes.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): MeetingRegistry rings, screens, tracks and ends meetings (#57)`.

### Task 6: A call Keeva is handling becomes a meeting; service wiring

**Files:**
- Modify: `telephony/call_session.py`:
  - a `meetings: MeetingRegistry | None = None` constructor parameter, and `self.meeting_uuid: str | None`;
  - `start_meeting_task(host_extension: str, *, by: str, user_id: int) -> asyncio.Task`;
  - `start_meeting_on_request(...) -> str`;
  - `_finish`: when `self.meeting_uuid` is set, call `self.meetings.call_finished(call_uuid, payload)` instead of `ingest`/`_dead_letter`, and skip `_live(status="ended")`.
- Modify: `telephony/service.py`:
  - `self.meetings = MeetingRegistry(rooms, self, backend, timing=timing, store_dir=meetings_dir)`, and pass `meetings=self.meetings` to each `CallSession`;
  - `meeting_add(cmd)`, `meeting_drop(cmd)` and `meeting_end(cmd)` handlers, registered in `start()`;
  - `await self.meetings.resume()` in `start()`, and `await self.meetings.stop()` in shutdown.
- Modify: `telephony/server.py`: build `AsteriskRooms` with the same AMI factory as the transferer, and pass `rooms=` and `meetings_dir=Path(cfg.log_dir) / "meetings"`.
- Test: `tests/test_call_session.py` (new cases at the end) and `tests/test_meeting_service.py`

**Interfaces:**
- Consumes: `MeetingRegistry.create/ring/admit_caller/discard/add/drop/end/call_finished` (Task 5), and `Target` (Task 5).
- Produces:
  - `start_meeting_on_request(host_extension, *, by, user_id) -> "started" | "host_no_answer" | "busy" | "off" | "unavailable"`:
    1. **Checks.**
       - `"off"` when `ctx.config.get("meetings_enabled")` is falsy.
       - `"unavailable"` without a channel, a trunk or `meetings`.
       - `"busy"` under the same conditions as `put_through_on_request`.
    2. **Keeva steps out.**
       - Set `_taking_over` and `_transferring`, and post live `status="transferring"`.
       - `_tell_ai`: "[System notice: a colleague is bringing someone into this call. Tell the caller in one short sentence that you're bringing a colleague in now, then stop speaking. Don't call any tools.]"
       - Then `_drain(wait_for_speech=True)` and `_start_waiting(None)`.
    3. **Create the meeting.**
       - `brief = {**self._caller_details(), "caller_company": ..., "reason": intent or "a general enquiry"}`.
       - `settings` comes from `CONSULT_SETTINGS`.
       - `max_people = ctx.config.get("meetings_max_people", 6)`.
    4. **Ring the presser.** `ring(meeting, Target("host", host_extension, by), direct=True)`. Anything but `"added"`: `discard`, and Keeva is told "[System notice: nobody answered, so the caller is still with you. Apologise briefly and carry on.]". Return `"host_no_answer"` (or `"unavailable"` for `"failed"`).
    5. **Move the caller.** Set `meeting_uuid`, set `_end_reason = "meeting"`, and add a `_record_attempt(None, "meeting", "started", False, by=by, reason="meeting")`. Then `admit_caller`.
       - False: clear `meeting_uuid`, restore `_end_reason`, `discard`, and Keeva resumes as in step 4. Return `"unavailable"`.
       - True: return `"started"`.
  - `TelephonyService.meeting_add(cmd)`:
    - If the call is in `meetings.meetings`, return `meetings.add(...)`.
    - Elif it is in `sessions`: without `host_extension`, return `"no_extension"`. Otherwise wait for `start_meeting_task`; anything but `"started"` is returned as is; then return `meetings.add(...)`.
    - Else `"not_found"`.
  - `meeting_drop` and `meeting_end` return `meetings.drop/end`, or `"not_found"`.

- [ ] **Step 1:** Write the failing tests:
  - `test_add_turns_the_call_into_a_meeting`:
    - the presser answers and the caller's channel is moved (`FakeRooms.moved == [(channel, room)]`);
    - the socket closes;
    - the session's `_finish` doesn't ingest and posts no `ended`;
    - the registry holds the payload with the transcript;
    - `end_reason == "meeting"`.
  - `test_presser_no_answer_keeps_keeva` (`host_no_answer`): nothing is moved, Keeva gets the notice, the live status returns to `in_progress`, and no meeting is left.
  - `test_caller_hangs_up_while_presser_rings` (Review Focus 1): hang up during `ring_in`. The presser's leg is hung up, no meeting is left in the registry or the store, and exactly one ordinary ingest with `kind` absent passes `assert_valid_ingest`.
  - `test_old_dialplan_keeps_keeva` (Review Focus 2): three cases.
    - The presser answers but never reaches `/consult`: "[keevah-meeting]" is in the logs.
    - Accepted, but `members` stays `[]` (no ConfBridge).
    - `members` returns None (no `reporting`).
    - In each case, result `"unavailable"`, the caller is never moved, and the presser's leg is hung up.
  - `test_redirect_fails_keeps_keeva`: `move_in` False gives `"unavailable"`, and the meeting is discarded.
  - `test_meetings_off`: `"off"`, and nothing rings.
  - `test_busy_while_taking_over`.
  - In `test_meeting_service.py`:
    - `meeting_add` on an existing meeting goes to `add` and never touches a session;
    - on an unknown call it returns `"not_found"`;
    - without `host_extension` on a Keeva-handled call it returns `"no_extension"`;
    - `start()` registers all four handlers;
    - `resume()` runs at start.
- [ ] **Step 2:** Run `tests/test_call_session.py tests/test_meeting_service.py`. They should fail.
- [ ] **Step 3:** Implement the changes listed under Files.
- [ ] **Step 4:** Run `tests/test_call_session.py tests/test_meeting_service.py tests/test_meetings.py tests/test_live_transfer.py tests/test_server.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): Add someone turns a call Keeva is handling into a meeting (#57)`.

### Task 7: Dashboard routes, the live card's meeting, and the permission matrix

**Files:**
- Modify: `backend/schemas/internal.py`:
  - `LiveStatus` gains `"meeting"`;
  - add `LivePerson` and `LiveMeeting`;
  - `LiveCallUpdate.meeting: LiveMeeting | None = None`.
- Modify: `backend/routers/live_calls.py`:
  - `live_call_options` gains `can_meet`, `can_meet_outside`, `meetings_enabled` and `meeting_max_people`;
  - the new routes in the Global Constraints;
  - `take_call` and `transfer_to_fallback` give 409 "This call is a meeting now." when `live["status"] == "meeting"`.
- Modify: `docs/admin-and-settings.md`: the matrix rows (:612-640) for the five routes, and the extra-access paragraph at :262 (its count of permissions goes up by two).
- Test: `tests/test_meeting_routes.py` and `tests/test_permission_matrix.py`

**Interfaces:**
- Consumes: `telephony_control.meeting_add/drop/end` (Task 3), `uae_number` and `dial_string`, `registry.active/claim/release`, and `_membership` and `_who`.
- Produces:
  - `LivePerson`:
    - `id` (`^[0-9a-f]{8}$`), `label` (≤80);
    - `kind: Literal["caller","staff","department","outside"]`;
    - `state: Literal["ringing","in","left","no_answer","declined","failed"]`;
    - `joined_at: JsonDatetime | None`, `user_id: int | None`.
  - `LiveMeeting`: `asked_by` (≤80), `started_at`, `max_people: int`, `people: list[LivePerson]` (at most 20).
  - `GET /meeting-choices` returns `{"staff": [{"name", "department"}], "departments": [{"key", "name"}], "outside": bool}`, where `outside` is `can(calls.meetings_outside) and dial_out_enabled`. It never returns extensions or emails.
  - `POST /{call_uuid}/meeting/people`:
    - Body: `{"kind": "staff"|"department"|"outside", "name"?: str, "department"?: str, "number"?: str}`, STRICT_INPUT.
    - It resolves `staff` by exact name from `staff_directory`, `department` from `department_extensions`, and `outside` via `uae_number`, then `dial_string(e164, outside_line_prefix)`, sending the E.164 as `target.number`. An unknown name or a bad number gives 422.
    - When the card isn't a meeting: `registry.claim(call_uuid, who)` (409 "{holder} is already bringing someone in."), the caller's extension (409 NO_EXTENSION), and release afterwards.
    - Response: `{"result": "added"|"no_answer"|"declined"|"host_no_answer", "label": str}`.
    - Audit: `meetings.started` when the card wasn't a meeting and the result isn't `host_no_answer`, plus `meetings.person_added` with `{kind, label, result}`. The number is never in the audit for outside numbers; use `label`, as `national(e164)`.
  - `DELETE /{call_uuid}/meeting/people/{person_id}` gives `{"result": "dropped"}`; audit `meetings.person_dropped`.
  - `POST /{call_uuid}/meeting/leave` finds the card's person with `user_id == scope.user.id` (else 404 "You're not in this meeting.") and drops them; audit `meetings.person_dropped` with `{"left": true}`.
  - `POST /{call_uuid}/meeting/end` gives `{"result": "ended"}`; audit `meetings.ended`.
  - New `FAILURES` entries:
    - `"off"`: 409, with the Global Constraints copy;
    - `"full"`: 409, "This meeting already has N people, the most it can have.";
    - `"no_extension"`: 409, NO_EXTENSION;
    - `"not_found"` on the people route: 404, "That person has already left.";
    - `"ended"` on the meeting routes: 404, "This meeting has ended.";
    - `"failed"`: 502.
- `tests/test_permission_matrix.py`: `MEETERS = TAKERS  # calls.meetings`, then one row per route. The POST/DELETE rows use `outsider({**MEETERS, "manager_limited": HIDDEN}, HIDDEN)`, and the GET choices row uses `outsider(MEETERS, HIDDEN)`.

- [ ] **Step 1:** Write the failing tests in `tests/test_meeting_routes.py`. Reuse the fixtures from `tests/test_live_transfer.py:216-240` (`live_call`, plus a `meetings_enabled` tenant), and monkeypatch the three `telephony_control.meeting_*` functions with recorders.
  - `test_add_colleague_converts_with_my_extension`: the recorder sees `host_extension` and `target.dial` from the directory; the response is `{"result": "added"}`; the audits are `meetings.started` and `meetings.person_added`.
  - `test_add_on_a_meeting_sends_no_host`: the card has `status="meeting"`, so `host_extension` is None and there's no claim.
  - `test_outside_needs_cap_switch_and_valid_number`:
    - a Receptionist gets 403;
    - a Manager with `dial_out_enabled=False` gets 409;
    - `"12"` gives 422;
    - `"050 123 4567"` with prefix `"9"` gives `dial == "90501234567"`.
  - `test_meetings_off_and_live_transfers_off`: each gives 409 with its copy.
  - `test_two_pressers_convert_one_at_a_time`: a held claim gives 409 naming the holder.
  - `test_drop_leave_end`:
    - Leave sends my own person id and `user_id`, and someone not in the meeting gets 404;
    - Drop of a gone person gives 404 "That person has already left.";
    - End audits `meetings.ended`.
  - `test_take_refused_on_a_meeting`: 409.
  - `test_choices_hide_extensions`: there's no `"extension"` key anywhere in the JSON.
  - `test_live_update_carries_the_meeting`: POST `/internal/calls/live` with `status="meeting"` and a meeting is stored in the registry. A meeting with 21 people gives 422.
  - `test_department_limited_manager_sees_meeting_of_own_department`: the card's department is kept while it's a meeting.
- [ ] **Step 2:** Run `tests/test_meeting_routes.py tests/test_permission_matrix.py`. They should fail.
- [ ] **Step 3:** Implement the schema and route changes, the matrix rows, and the docs rows.
- [ ] **Step 4:** Run `tests/test_meeting_routes.py tests/test_permission_matrix.py tests/test_live_transfer.py tests/test_internal_router.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): add, drop, leave and end from the dashboard (#57)`.

### Task 8: Live card: Add someone and the meeting panel (frontend)

**Files:**
- Modify: `frontend/src/types/api.ts`: `LiveStatus` gains `"meeting"`; add `LivePerson` and `LiveMeeting`; `LiveCall.meeting?: LiveMeeting | null`; `LiveCallOptions` gains the four fields from Task 7.
- Create: `frontend/src/features/dashboard/AddSomeone.tsx`, the button plus a lazy `AddSomeoneDialog`.
- Create: `frontend/src/features/dashboard/AddSomeoneDialog.tsx`, with three choices (Colleague, Department, Outside number); the third shows only when `outside`.
- Create: `frontend/src/features/dashboard/MeetingPanel.tsx`
- Modify: `frontend/src/features/dashboard/api.ts`: `meetingChoicesQuery(tenantId)` and the mutations `addToMeeting`, `dropFromMeeting`, `leaveMeeting` and `endMeeting`.
- Modify:
  - `LiveCallDialog.tsx` (~:156): a meeting card renders `<MeetingPanel call/>` and no TakeCall or SendToFallback; any other card adds `<AddSomeone call/>`;
  - `features/live/LiveCallsSheet.tsx`, the same way;
  - the status label helper: "Meeting", and "Meeting · N people" counting people in the `"in"` state.
- Test: `frontend/src/features/dashboard/AddSomeone.test.tsx` and `frontend/src/features/dashboard/MeetingPanel.test.tsx`

**Interfaces:**
- Consumes: the routes and shapes of Task 7; the `request` and `toast` patterns of `TakeCall.tsx`; `can(me, "calls.meetings")`; `me.id`.
- Produces:
  - `AddSomeone({ call, compact? })`, which renders only when `options.can_meet && options.meetings_enabled && options.allow_live_transfer` and the status isn't `"ended"`/`"ending"`.
  - `MeetingPanel({ call })`:
    - each person row has the label, the state ("Ringing", "Joined 10:42", "Left", "Didn't answer", "Said no"), and **Drop** for `"in"`/`"ringing"`;
    - **Leave** shows when a person has `user_id === me.id` and state `"in"`;
    - **End meeting** asks for confirmation;
    - **Add someone** is disabled with the hint "This meeting is full." when `in + ringing >= max_people`.
  - Request timeouts: add 240 000 ms, the others 30 000 ms.
  - Toasts:
    - `added` → "NAME joined.";
    - `no_answer` → "NAME didn't answer.";
    - `declined` → "NAME said no.";
    - `host_no_answer` → the Global Constraints copy;
    - errors → the server's message.

- [ ] **Step 1:** Write the failing tests, with MSW handlers as in `TakeCall.test.tsx:31-54`:
  - `AddSomeone`:
    - it's hidden without `calls.meetings`, and when `meetings_enabled` is false;
    - choosing a colleague POSTs `{kind:"staff", name}` to `/api/live-calls/:uuid/meeting/people?tenant_id=…`, and the toast reads "Sara Ali joined.";
    - `no_answer` gives "Sara Ali didn't answer.";
    - the Outside number choice is absent when `outside` is false;
    - an invalid number shows the server's 422 message.
  - `MeetingPanel`:
    - three people render with their states;
    - Drop sends DELETE to the person's id;
    - Leave is shown only for my own person;
    - End asks first, then POSTs;
    - full disables Add someone with the hint;
    - Take call and Send to fallback aren't rendered on a meeting card.
  - At 375 px: the Drop, Leave and End buttons have the `min-h-11` class.
- [ ] **Step 2:** Run `npx vitest run src/features/dashboard/AddSomeone.test.tsx src/features/dashboard/MeetingPanel.test.tsx`. They should fail.
- [ ] **Step 3:** Implement. `AddSomeoneDialog` is `React.lazy`, imported only from `AddSomeone`.
- [ ] **Step 4:** Run those tests, then `npx vitest run src/features/dashboard src/features/live`, `npx tsc -b --noEmit`, `npm run lint` and `npm run build`. They should pass, with the initial JS ≤ 200 KB.
- [ ] **Step 5:** Commit: `feat(meetings): Add someone and the meeting panel on live calls (#57)`.

### Task 9: Call logs: the Meetings filter and the Meeting row (frontend)

**Files:**
- Modify: `frontend/src/types/api.ts`: `CallLog.kind`, `CallLog.meeting`, the `MeetingRecord` and `MeetingPerson` types, and `CallLogFilters.meetings?: boolean`.
- Modify: `frontend/src/features/call-logs/useCallLogFilters.ts`: `FILTER_KEYS` gets `"meetings"` after `"return_calls"`, `FILTER_LABELS` gets "Meetings", and the parser handles it.
- Modify: `FilterChips.tsx` (the chip "Yes"), and `FilterBar.tsx` (a Checkbox "Meetings", described as "Only calls that became a meeting").
- Modify: `CallLogRows.tsx`: a "Meeting" badge when `kind === "meeting"`.
- Modify: `CallDetailSheet.tsx`: a "Meeting" section with:
  - "Asked for by NAME at TIME";
  - each person's label, kind, joined and left times, minutes stayed, and "Dropped by NAME" when set;
  - the end: "Everyone left", "Ended by NAME" or "Keevah lost track of this meeting".
- Test: `useCallLogFilters.test.ts` (the order assertion :61-65), `CallLogRows.test.tsx` and `CallDetailSheet.test.tsx`

- [ ] **Step 1:** Write the failing tests:
  - the filter order has `"meetings"` after `"return_calls"`, and `?meetings=true` parses to `true`;
  - a row with `kind:"meeting"` shows "Meeting";
  - the detail sheet shows "Asked for by Sam Lee", "Joined 10:42 · Left 10:58 · 16 min" for a person, and "Ended by Sam Lee".
- [ ] **Step 2:** Run `npx vitest run src/features/call-logs`. It should fail.
- [ ] **Step 3:** Implement. Times use the existing zone-aware formatters (`useCallLogZone`).
- [ ] **Step 4:** Run `npx vitest run src/features/call-logs`, `npx tsc -b --noEmit` and `npm run lint`. They should pass.
- [ ] **Step 5:** Commit: `feat(meetings): Meeting rows and a Meetings filter in Call logs (#57)`.

### Task 10: Settings → Receptionist → Meetings, extra access, audit labels and docs

**Files:**
- Create: `frontend/src/features/settings/MeetingsSection.tsx` (`id="meetings"`), modelled on `ReturnCallsSection.tsx`:
  - the Switch "Meetings";
  - a Select "People per meeting" with options 3–10;
  - the hint "Staff can add colleagues, departments and outside numbers to a live call from the dashboard. Each person counts as a call while they're on the line."
- Modify: `frontend/src/features/settings/settings-form.ts`. Following the precedent of the `return_calls_*` entries:
  - `SECTIONS` gets `{ id: "meetings", label: "Meetings", page: "receptionist", cap: "settings.reception" }`;
  - add the field map, the zod schema, `defaultValues`, `toPayload`, the caps map, the field list and the audit labels;
  - `SettingsForm.tsx` gets `case "meetings"`;
  - `settings-search/index.ts` gets an entry.
- Modify:
  - `frontend/src/features/members/api.ts:81-107`: the two extras, with labels from `CAP_INFO`, and the implication `out.add("calls.meetings")`;
  - `AccessFields.tsx`;
  - `features/audit/describe.ts`: the capability labels (:260), the five `meetings.*` action labels (:75), and the field labels and value formatting (:239, :311).
- Modify:
  - `docs/admin-and-settings.md`: a "### Meetings (issue #57)" section after Return calls, covering the switch, the limit, who can do what, the dialplan upgrade link, and what's coming in PR 2;
  - `CHANGELOG.md`: `[Unreleased]` → Added, with "**Meetings on Keevah's line.**" plus one paragraph, and an Upgrade note for `[keevah-meeting]` and AMI `reporting`;
  - `README.md`: the feature list.
- Test: `frontend/src/features/settings/MeetingsSection.test.tsx`, `settings-form.test.ts`, the members api test, and `describe` tests if present.

- [ ] **Step 1:** Write the failing tests:
  - the section renders on the Receptionist page for `settings.reception`;
  - turning the switch on and choosing 8 sends `{meetings_enabled: true, meetings_max_people: 8}`;
  - without the cap it's read-only;
  - granting "Add outside numbers to meetings" also ticks "Start meetings";
  - `describe` labels `meetings.person_added` as "Added someone to a meeting".
- [ ] **Step 2:** Run `npx vitest run src/features/settings src/features/members src/features/audit`. It should fail.
- [ ] **Step 3:** Implement, and write the docs.
- [ ] **Step 4:** Run the full checks:
  - the full `npx vitest run` (only the known WaitingAudio failure is allowed), `npx tsc -b --noEmit`, `npm run lint` and `npm run build`;
  - the backend command with `tests/` (the whole suite).

  Everything should pass.
- [ ] **Step 5:** Commit: `feat(meetings): Settings → Receptionist → Meetings, extra access and docs (#57)`.

---

## Self-review notes
- **Spec coverage for PR 1:**
  - ConfBridge context: Task 4.
  - Add, Drop, Leave and End on a Keeva-handled call and on a meeting: Tasks 5, 6, 7 and 8.
  - Screening and briefing: Task 5.
  - The presser rung first: Task 6.
  - The Meeting record and the filter: Tasks 2 and 9.
  - The caps: Tasks 1 and 10.
  - The switch and limit: Tasks 1 and 10.
  - Outside numbers and their gates: Task 7.
  - The live-transfers switch: Task 7.
  - Audit (the four PR 1 actions): Tasks 2 and 7.
  - Upgrade docs: Tasks 4 and 10.
  - Deliberately left to PR 2: notes, Keeva in the room, phone and voice requests, the notice, the email, the 60-minute limit, and `meetings.notes_sent`.
- **Ready for PR 2:**
  - the person kind `"keeva"` and `via: "phone"` are additive Literals;
  - `[keevah-meeting]` gains a `keeva` exten;
  - `MeetingRegistry.ring` already takes any `Target`;
  - a phone-started meeting is a `CallSession` calling `create` and `admit_caller`, as Task 6 does.
- **Names checked across tasks:**
  - `Rooms.ring_in/move_in/members/hang_up/rooms`;
  - `MeetingRegistry.create/ring/add/admit_caller/drop/end/discard/call_finished/resume/stop`;
  - the control actions `meeting_add/meeting_drop/meeting_end`;
  - the result words `added/no_answer/declined/full/ended/not_found/failed/host_no_answer/busy/off/unavailable/no_extension`.
