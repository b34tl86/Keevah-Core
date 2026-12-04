# Return calls to the right colleague (issue #58), with Yeastar S-Series first

**Status:** the approach was agreed with the user on 2026-12-04. They chose option 1, each phone system's own push, and asked for Yeastar S-Series first. Their customers use a mix of S-Series, P-Series and Grandstream UCM. Choices marked **(ruling)** are mine.

## Intent and why
A colleague rings a customer from the company number and the customer misses the call. When the customer rings back, Keeva answers without knowing who called them. The customer has to explain, or ends up leaving a general message. Missed-call handling is the core problem Keevah exists to solve.

The goal: Keeva recognises a return call and puts the caller through to the colleague who rang them. If that colleague isn't free, Keeva takes a message for them.

## Goals
1. **Collect outbound calls.** Keevah records outbound calls from the phone system (call records, CDR) within seconds of each call ending.
2. **Match incoming callers.** When an incoming caller's number matches an outbound call made in the look-back window (default 48 hours), Keeva knows which extension made the call.
3. **Confirm before transferring.** Keeva asks the caller to confirm. For example: "Were you returning a call from one of our team?" Keeva never names the colleague before the caller confirms.
4. **Transfer or take a message.**
   - On a yes, Keeva puts the caller through to that extension.
   - If nobody answers, or the line is busy, Keeva takes a message for that colleague.
   - The colleague is told by email when their extension belongs to a member with an email address. The message also shows in Call logs.
5. **An organisation setting, off by default.** Owners and Admins turn it on, and every change is audited. Turning it on first checks the connection to the phone system.
6. **Show the result on the call.** The call record shows what happened: matched extension, confirmed or not, and the outcome.

## Non-goals (for this first release)
- **Other phone systems.** Yeastar P-Series (webhook), Grandstream UCM, Keevah's built-in Asterisk, 3CX, Avaya and CSV import come later. They plug into the same matching step.
- **A full outbound call log in the dashboard.** Keevah keeps only what matching needs.
- **Naming the colleague to an unconfirmed caller.**

## Anti-goals
- **Never put calls at risk.** The connection must never be the reason a phone system blocks Keevah's address.
  - One login at a time.
  - On a login refused for a wrong password or permission, stop and raise an alert. Never retry.
  - Network drops are retried with backoff, capped at one attempt every 5 minutes.
- **Never leak who works there.** A caller who doesn't confirm gets nothing about the earlier call.
- **Never delay answering.** If the call-record feed is down, calls are answered as today.

## Approaches considered
1. **Chosen: each phone system's own push, feeding one shared matching step.**
   - S-Series uses its manager connection (AMI) `Cdr` events.
   - P-Series and Grandstream use HTTP push, later.
2. **Rejected: pull records on a timer.** Repeated logins risk the IP block, and a quick callback can be missed.
3. **Rejected: CSV only.** Records go stale, and return calls rarely match.

### S-Series sub-choice: the manager connection (AMI) or the S-Series API v2 TCP stream **(ruling)**
- **Chosen: AMI.**
  - Keevah already stores each organisation's PBX host, port, AMI username and password, and has an AMI client (`backend/services/ami_service.py`).
  - The Yeastar developer guide documents `Event: Cdr` on AMI.
  - The same connector later works for Grandstream UCM's AMI and Keevah's own Asterisk.
  - The API v2 stream needs a second set of credentials, a separate "API" setting turned on in the PBX, and a clear-text login of its own. Both connections run over the customer's LAN.
- **Cost if wrong:** if the S-Series AMI user can't receive `Cdr` events, we add the API v2 TCP stream as a second S-Series connector.
- **Setup requirement:** the AMI user needs read permission for `cdr`, or the S-Series equivalent ("Call" or "CDR"). The setting's connection check confirms it.

## Design

### Settings
These are new organisation settings, in their own small model or on `Tenant`. The builder chooses, following the existing pattern.

| Setting | Values | Default | Who can change it |
|---|---|---|---|
| `return_calls_enabled` | bool | off | `settings.reception` |
| `return_calls_window_hours` | 24, 48 or 72 | 48 | `settings.reception` |

The phone system type comes from the existing PBX fields. This release supports S-Series only. Grandstream and others show as "Not available yet for this phone system" until #44 adds the phone-system choice.

- **Switching on.** The server runs an AMI connection check: it logs in, confirms the `cdr` event class is permitted where it can, and logs off. If the check fails, the switch stays off and the message names the problem: "Keevah couldn't sign in to the phone system's manager connection" or "The manager user isn't allowed to read call records". This uses the existing `check_ami` and its blocked-target rules.
- **Audit.** Changes are audited through `tenant.updated`, as other settings are.

### The listener (backend)
- **One long-running task per organisation** with the setting on and AMI fields filled. It runs in the backend process and is started in `lifespan`.
- **Reconciliation.** A supervisor loop compares the running tasks with the settings every 60 seconds. It starts and stops tasks, so there is no restart on a setting change.
- **Connecting.** Each task connects with `AmiClient`, logs in once and reads events.
- **Events used:** `Cdr` only. `Newchannel` and `DialBegin` aren't needed.
- **What counts as outbound:**
  - `DestinationContext` or the destination channel shows an outbound trunk, or the call's source is an internal extension and the destination is an outside number.
  - The builder confirms the exact field rule against a real S-Series capture. Until then, use "source is an extension of the organisation's configured length (`staff_extension_length`) and destination is longer than that". That uses the same extension rules as staff recognition.
- **What is stored:** `OutboundCall(tenant_id, extension, number_e164, started_at, answered: bool, pbx_call_id)`, unique on `(tenant_id, pbx_call_id)`.
  - Numbers are normalised with the existing `phone_numbers.e164` and the organisation's country code.
  - Nothing else is kept: no duration, no recording, no names.
- **Retention.** Rows older than the largest window (72 hours) are deleted by a scheduler job **(ruling)**. That keeps outbound call data out of backups and away from data retention. Cost if wrong: there's no history to report on later.
- **Failures:**
  - **Login refused:** stop, set the organisation's state to "stopped: sign-in refused", raise an alert through the existing alerts system, and don't retry until the settings change or someone presses Reconnect.
  - **Network drop:** retry after 5 s, 15 s, 60 s and 300 s, then every 300 s. Show the state as "reconnecting".
  - **A malformed event:** skip it and count it.
- **State and dashboard.** The state (connected, reconnecting or stopped, the last event time, and records seen in the last 24 hours) is kept in memory and shown on the settings card.

### Matching at the start of a call
- `telephony_config` (in `backend/routers/internal.py`) already looks up returning callers. It gains `return_call`.
- **The lookup:**
  - Normalise the caller ID to E.164.
  - Find the newest `OutboundCall` for that number within the window.
  - Skip staff extensions, blocked numbers and hidden or invalid caller IDs.
- **The result passed to telephony:** `{"extension": "201", "when": "yesterday afternoon", "several": bool}`.
  - The extension is checked against the organisation's extension pattern.
  - `several` is true when other extensions also called that number in the window.
  - The colleague's name goes to telephony only as `display_name` for after the caller confirms. Keeva never says it unprompted **(ruling)**. Cost if wrong: the caller hears "I'll put you through to the colleague who called" instead of a name.
- **No match, hidden caller ID, or the feature off:** `return_call` is null, and behaviour is exactly as today.

### On the call (telephony)
- **Prompt lines.** A new block in `build_instructions`, beside `_returning_lines`, built from checked values only:
  - "The caller's number was called from extension X recently."
  - "After your opening, ask once whether they're returning a call from the team."
  - "Never name the colleague or describe the earlier call before they confirm."
  - "If they confirm, offer to put them through."
- **When the caller confirms:** Keeva uses the existing transfer to an extension. It is a warm or cold transfer, following the organisation's transfer style setting, as for a person.
- **When nobody answers, or the line is busy:** Keeva uses the existing message-taking flow, with the message addressed to that colleague.
- **When the caller says no:** the call carries on as any call.
- **When `several` is true:** Keeva offers the most recent colleague, and if the caller isn't sure, asks who they were trying to reach. This follows the issue.
- **Recorded on the call log**, in new fields on `CallLog`, plain JSON with no personal data: `return_call: {extension, confirmed: bool|null, outcome: "put_through"|"message"|"declined"|null}`.

### Telling the colleague
When a message is taken for the matched extension, the **member** whose `Membership.extension` equals it gets an email. It uses the existing message email, with the subject "Message from a caller returning your call". Members with no extension, or no email, aren't emailed. The message always shows in Call logs.

### Dashboard
- **The settings card** goes in Settings → Call handling. The builder may choose a better place, following DESIGN.md. It has:
  - the switch, the window choice, and the connection state;
  - setup text: "On your Yeastar S-Series, the manager user Keevah uses needs read access to call records".
- **The call page** shows "Returning a call from ext 201 · put through" or "· message taken".
- **The call list** gets a filter, "Return calls".

## Constraints
- Python and FastAPI. Use the existing `AmiClient`. No new dependency.
- Tests can't reach a real PBX. Use a fake AMI server (asyncio) that speaks the protocol, and record one real `Cdr` event from the user's S-Series as a fixture when they can supply one.

## Left to the builder
- Where the settings live (Tenant columns or a small table).
- Exact prompt wording, inside the rules above.
- The card's layout.
- How the supervisor loop is wired into `lifespan`.

## Verification
- **Unit tests:**
  - parsing `Cdr` events into `OutboundCall` (outbound versus internal versus inbound);
  - normalising numbers;
  - the window rules;
  - the `several` flag;
  - staff and blocked numbers excluded;
  - prompt lines built only from checked values, with a caller-ID name carrying text not used.
- **Fake AMI tests:**
  - connect, log in once, receive events, store them;
  - an auth failure stops with no retry and raises an alert;
  - a drop backs off and reconnects;
  - switching the setting off stops the task.
- **Telephony tests:** confirmed leads to a transfer to the extension; no answer leads to a message for the colleague; declined carries on; no `return_call` gives today's behaviour.
- **Live check on the user's S-Series before release:** make an outbound call from an extension, call back from that mobile, and confirm Keeva offers the transfer.

## Decisions after the builder check (2026-12-04)

These are my calls unless marked otherwise.

1. **A new event reader.**
   - Add an event-streaming reader beside `AmiClient` in `backend/services/ami_events.py`. It logs in with `Events: cdr`, reads events with no idle timeout, and sends `Action: Ping` every 60 s on the same session to detect a dead connection.
   - A Ping is not a login. Two missed Pong replies mean the connection has dropped.
   - `AmiClient` and `check_ami` stay unchanged.
2. **Event format.**
   - Parse standard Asterisk `Cdr` fields: `UniqueID` is `pbx_call_id`, plus `Source`, `Destination`, `DestinationContext`, `Channel`, `DestinationChannel`, `Disposition` and `StartTime`.
   - The parser is a pure function, so a real S-Series capture can replace the guesses (see the open question below).
   - **Outbound rule:** the source matches a staff extension, using the same rules as staff recognition (`staff_extension_length` or an exact staff-list match), and the destination, after the organisation's strip-prefixes, normalises to a valid outside E.164 number. Anything else is ignored.
3. **One process runs the listeners.**
   - Only the scheduler-lock holder runs them, so there is one login per phone system.
   - Their state is stored in the database: a new table `return_call_links(tenant_id PK, state, detail, last_event_at, events_24h, updated_at)`. Every worker can read it for the settings card.
4. **The stopped state survives restarts.**
   - "Stopped: sign-in refused" is kept in that table, so a restart never logs in again with the same password.
   - The stop is cleared only by a change to the PBX host, port or AMI credentials, or by the **Reconnect** button.
   - Reconnect is `POST /api/tenants/{id}/return-calls/reconnect`. It needs `settings.reception` and is audited as `return_calls.reconnected`.
5. **The connection check.**
   - Switching on logs in once with `Events: cdr`, confirms the login, and logs off.
   - Keevah can't read the user's permissions over AMI, so the card shows a warning when no call records have arrived for 24 hours while connected: "No call records from the phone system yet. Check that the manager user can read call records."
6. **The transfer target.**
   - The transfer goes to the matched extension through a new transfer path that takes an extension. It isn't limited to the staff list.
   - The extension must match the organisation's extension pattern.
   - It is a **warm transfer** with the note "returning your call". One try. Opening-hours rules are not applied, because the colleague rang the caller recently.
   - If nobody answers or the line is busy, Keeva takes a message.
7. **Messages.**
   - The message is recorded with `return_call.extension`.
   - The email goes to every active member whose `Membership.extension` equals that extension, with the subject "Message from a caller returning your call".
   - If no member has that extension, it is an ordinary message: the call's department, else general. Call logs always show it.
8. **Which outbound calls count.** (decided by the user, 2026-12-04)
   - Every outbound call from the organisation's phone system, whatever trunk or caller ID it used.
   - **Only calls the customer did not answer** (`answered = false`): a true "returning your call", as the user chose.
9. **Matching.** Exact E.164 equality only, after normalising with the organisation's country code and strip-prefixes. No partial-digit matching.
10. **Priority and privacy.**
    - The return-call question comes before the returning-caller name check. If both apply, Keeva asks about the return call first and mentions the name only after.
    - Opted-out callers are still routed, because routing keeps nothing that was said. `return_call` is stored for them too, since it holds no caller details.
11. **The colleague's name never goes to the model.**
    - There is no `display_name`. Keeva says "I'll put you through to the colleague who called you".
    - The transfer and the message use the extension only.
12. **Storage and retention.**
    - Add an index on `(tenant_id, number_e164, started_at)`.
    - The lookup uses the current window.
    - The cleanup job, run by the lock holder, deletes rows older than 72 hours.
    - A caller-data erase deletes `outbound_calls` rows for that number, and a caller-data export lists them.
13. **Settings storage.**
    - Two `Tenant` columns, `return_calls_enabled` and `return_calls_window_hours`, audited through `tenant.updated` and gated by `settings.reception`.
    - People with `settings.reception` see the connection state.
    - The call list's "Return calls" filter uses a new indexed boolean, `CallLog.return_call_matched`.

## The user's answers (2026-12-04)
- **A. Answered:** only missed outbound calls count.
- **B. Answered:** yes. Keevah captures one real `Cdr` event on the Keevah server with `scripts/capture_ami_cdr.py`, which is read-only and masks the numbers. The parser fixture is built from it.

## The real S-Series `Cdr` event (captured 2026-12-04, numbers masked)
This was captured from the user's S-Series (`Asterisk Call Manager/2.8.0`) over AMI with `Events: cdr`. Ext 201 rang an outside mobile, unanswered:
```
Event: Cdr
Privilege: cdr,all
Source: 201
Destination: xxxxxxxx140
DestinationContext: General_DLPN_DialPlan201
CallerID: "xxx" <201>
Channel: PJSIP/xxx-xxx01e4e
DestinationChannel: PJSIP/trunk-SIP-TRUNK-endpoint-xxx01e4f
LastApplication: Dial
LastData: PJSIP/xxxxxxx140@trunk-SIP-TRUNK-endpoint,,tTKkWwXxb(add_diversion,...
StartTime: 2026-12-04 17:34:59
AnswerTime:
EndTime: 2026-12-04 17:35:35
Duration: 35
BillableSeconds: 0
Disposition: NO ANSWER
UniqueID: 1796391299.11477
LinkedID: 1796391299.11477
UserField: Outbound
```

**What this settles. These replace the guesses in decision 2.**
- **Direction:** the S-Series writes the call's direction in `UserField`, and outbound calls have `UserField: Outbound`. This is the outbound rule. A `DestinationChannel` on a trunk (`trunk-` in the channel name) is a second check.
- **Colleague:** `Source` is the extension.
- **Outside number:** `Destination` is the number as dialled, in local format: 11 characters, with its leading digits masked here. Normalise it with the organisation's country code and strip-prefixes.
- **Missed or answered:** `Disposition` is `NO ANSWER`, `ANSWERED`, `BUSY` or `FAILED`. A call counts as "missed by the customer" when `Disposition != ANSWERED` (or `BillableSeconds == 0`).
- **Time:** `StartTime` is the phone system's local time, with no zone given. Read it in the organisation's time zone and store it in UTC.
- **Duplicates:** `UniqueID` is `pbx_call_id`.
- **Login:** the manager login works with the AMI user Keevah already has. `Events: cdr` was accepted, and `Privilege: cdr,all` shows the user can read call records.
