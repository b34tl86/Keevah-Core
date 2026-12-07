# Meetings on Keevah's line, with Keeva as note-taker (#57)

**The user's choices on 2026-12-07:**
- Only staff can bring people into a call. Outside callers can never ask for a conference.
- Staff can add people in two ways: from the dashboard, and by asking Keeva by phone or during a meeting.
- Keeva joins meetings when asked, takes notes like a secretary, and emails them to the person who asked.
- Meetings run only on Keevah's own line, not on Teams, Zoom or other outside bridges.
- The approach is a conference room on Keevah's Asterisk, with Keeva joining as a participant.

**After the builder check, the user also decided:**
- Outside numbers are never added by voice mid-meeting, only from the dashboard.
- The first version covers meetings started by phoning Keeva, **Add someone** on calls Keeva is still handling, and **Add someone** on any meeting in progress. Calls already put through to a colleague come later.

Choices marked **(call)** are mine.

## Why
Staff want to pull colleagues or an outside party into a conversation without juggling transfers. Afterwards they want a written record (summary, action items, who was there) without anyone typing it up.

**Success looks like this:** a staff member says "Keeva, set up a meeting with 201 and Ahmed's mobile, and take notes". Everyone is connected within a minute, and the notes are in their inbox when it ends.

## Goals
1. **Start a meeting by phone.** A staff member rings Keeva from their extension and asks for a meeting with extensions, staff by name, departments, or outside numbers. Keeva rings each person, joins everyone into one room, and takes notes if asked.
2. **Add people during a meeting by voice.** For example, "Keeva, add Sara from Accounts". Keeva rings colleagues and departments and joins them in. Outside numbers mid-meeting are added only from the dashboard.
3. **Add someone from the dashboard.** On a call Keeva is still handling, or on a meeting in progress, staff choose Live calls → **Add someone**: a colleague, a department, or an outside number where allowed. The call becomes a meeting.
   - Staff can drop a person, or leave themselves, without ending it for the others.
   - A **Take notes** switch brings Keeva in as the note-taker.
4. **Keeva as secretary.**
   - She stays silent unless someone addresses her by name.
   - Everyone who joins hears the notice that Keeva is taking notes.
   - When the meeting ends, the person who asked gets an email with a summary, action items, and who attended and for how long.
   - The meeting is kept in Call logs as a **Meeting**.

## Non-goals
- Outside callers asking for a conference.
- Meetings on Teams, Zoom or other outside bridges (a possible follow-up).
- Calls that never touched Keevah's line, such as a call made directly on the Yeastar. The Yeastar's own conference feature covers those.
- Audio recordings (#32), video, and screen sharing.
- **In the first version:** calls already put through to a colleague, or taken with Take call. Keevah stops tracking those calls today, and following them needs new tracking of connected calls. That's a later piece.
- Keeva joining in by herself.

## Anti-goals
- Keeva talking over people, or answering anyone who didn't address her.
- Notes going to anyone other than the person who asked, and the organisation's Call logs.
- A caller who isn't staff being able to start a meeting, add people, or get notes.
- A meeting that keeps ringing people or runs forever. Limits apply to both.

## Constraints
- **Only calls Keevah is still tracking can be joined:** calls Keeva is handling, and meetings. Calls already put through, or taken with Take call, aren't tracked once connected, so they come later.
- **It needs Asterisk's ConfBridge.** The dialplan gains a meeting context. This is an upgrade step, documented the way `[keevah-consult]` was.
- **Each person on the line counts as a call** for capacity. #36 isn't built yet, so this means the counts shown are honest, nothing more.
- **AI cost:** Keeva listening to a meeting costs per minute. Meeting minutes appear separately on the Usage page.

## Approaches considered
- **A. A ConfBridge room on Keevah's Asterisk, with Keeva as one participant. Chosen.**
  - Adding someone means originating their line into the room. Dropping someone means hanging up their channel.
  - Keeva's audio stream hears the room's mix.
  - It builds on the existing AMI Originate and Redirect used for warm transfers.
- **B. Keeva mixing the legs herself, in the telephony service.** Rejected: it's fragile, CPU-heavy, adds delay, and duplicates what Asterisk does.
- **C. The Yeastar's own conference rooms, driven over AMI.** Rejected: Keevah can't reliably control them, and Keeva couldn't take notes there.

## Design

### Who can do what (call)
- **Dashboard.** Two new capabilities:
  - **Start meetings** (`calls.meetings`): add colleagues and departments to a live call, drop people, and switch notes on. Given to Owners, Admins, Managers and Receptionists.
  - **Add outside numbers to meetings** (`calls.meetings_outside`): given to Owners, Admins and Managers.
  - Both are also available as extra access for one person.
- **By phone.**
  - A caller recognised as staff from their extension, using the existing staff-match rules, may start a meeting with colleagues, departments and outside numbers.
  - Outside numbers need that staff member's **dial-out PIN**. It's keyed on the phone before the room opens, using the same rule and mechanism as staff dial-out today.
- **By voice during a meeting** (the user's decision, plus my call):
  - Keeva hears one mixed stream and can't tell who is speaking, so **anyone in the room** may ask her to add a colleague or a department. The worst case is a colleague's phone ringing.
  - **Outside numbers are never added by voice mid-meeting.** The PIN can't be keyed in the room and mustn't be spoken, so those go through the dashboard, behind a login.
- **Switches (call).**
  - Outside numbers also need the organisation's existing **dial-out** switch and outside-line prefix.
  - Dashboard actions also need the existing **live transfers** switch, as Take call does.
  - A caller who isn't recognised as staff is never offered meetings.
- **Organisation switch.** **Meetings** is off by default, under Settings → Receptionist. It has a limit on people per meeting (default 6, at most 10) and a maximum length for Keeva's notes (60 minutes; call: Keeva's live connection is built for about an hour). After that she says goodbye and leaves, and the meeting carries on without notes.

### Starting a meeting by phone
1. Staff ring Keeva and ask. Keeva confirms who to ring and whether to take notes.
2. The staff member is moved into a new room and hears the waiting audio while it fills. Keeva rings each person:
   - extensions and departments through the organisation's trunk, as a transfer does;
   - outside numbers with the outside-line prefix and the existing dial-out number rules.
3. **Each added line is screened first, as warm transfers are (call).** A voicemail, queue or phone menu is never joined, and is reported as not answering. A person who answers hears the notice and is joined in. Anyone who doesn't answer within the ring time is reported back: "Ahmed didn't answer." The others carry on.
4. With notes on, Keeva joins the room, says one short line ("Keeva here, taking notes"), and then stays silent.

### Keeva in the room
- **When she speaks.** Only when addressed by name, and only to:
  - add someone;
  - say who is on the call;
  - stop taking notes and leave;
  - answer "are you still there?".
- **Anything else** gets "I can only add people or take notes in a meeting."
- **Adding people by voice** covers colleagues and departments only, as above.
- **The notice.** Each person hears it as they join, before they're connected: "Keeva, an AI assistant, is taking notes on this call." Joining with notes off plays no notice. **Switching notes on mid-meeting plays the notice to everyone already in the room (call).**
- **Who said what.** Keeva hears one mixed stream, so she can't reliably tell speakers apart. Her summary names people only when it's clear from what was said (call).

### From the dashboard
- **Add someone** appears for people with `calls.meetings` on a call Keeva is still handling, and on a meeting in progress.
- **On a call Keeva is handling (call):**
  - The person pressing it is rung first on their own extension, as Take call does, so they're in the meeting.
  - Then the person they add is rung, screened, briefed on who's calling (as a warm transfer briefs), and joined on a yes.
- **Picking a person.** A colleague comes from the staff directory, a department from the departments, and an outside number needs `calls.meetings_outside`.
- **The call becomes a meeting.** Its live card lists the people with their join times, each with **Drop**, plus **Leave**, **Take notes** on or off, and **End meeting**.
- **If Keeva was still talking to the caller,** she tells them she's bringing someone in and then steps out. With **Take notes** on, she rejoins as note-taker.

### When it ends
- **When the meeting ends:** when the last person leaves, or when someone with the capability presses **End meeting**.
- **The email** goes to the person who asked for the meeting:
  - for a phone request, the email on their staff directory entry (#52);
  - for a dashboard request, the member's account email.

  It contains the summary, action items, the people with their join and leave times and how long they stayed, and the total length. It's sent only over an encrypted connection, the same rule as other call-detail emails. With no address, or no encryption, the notes stay in Call logs and the meeting record says why no email was sent.
- **Call logs** show a **Meeting** row with:
  - who asked and when;
  - the people and their times;
  - the summary, action items and transcript, behind the same transcript permissions as calls.

  The Call logs filter gains **Meetings**.
- **Audit:** `meetings.started`, `meetings.person_added`, `meetings.person_dropped`, `meetings.ended` and `meetings.notes_sent`.

### Settings, usage and docs
- **Settings → Receptionist → Meetings:** the switch, the people limit and the notes time limit.
- **Usage page:** meeting minutes with Keeva, shown apart from call minutes.
- **README, docs/admin-and-settings.md and the dialplan example:** the ConfBridge context and the upgrade step.

## Delivery (call)
Three pull requests, each usable on its own:
1. **The room.** The ConfBridge context, adding, dropping and ending from the dashboard, the Meeting record and the Call logs filter. No Keeva in the room yet.
2. **Keeva by phone and in the room.** Starting meetings by phone, adding people by voice, the PIN for outside numbers, the notice, and notes with the email.
3. **Polish.** The Usage page minutes, the limits' edge cases, the docs and the dialplan upgrade notes.

## Left to the builder
- How Keeva's audio stream joins the room (for example, a Local channel that runs AudioSocket on one side and ConfBridge on the other), and how the room is named.
- The data model for meeting participants, and whether a Meeting is a CallLog with a kind or its own table.
- How "addressed by name" is detected: Keeva's prompt and tools, or a wake-word check.
