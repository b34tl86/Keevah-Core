# Changelog

All notable changes to Keevah are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). The version lives in `pyproject.toml` and `frontend/package.json`.

## [Unreleased]

## [1.35.0] - 2026-12-24

Call transcripts can be emailed to staff-directory people when the organisation allows it, and one person can be given Email and share calls.

### Added

- **Transcripts to the staff directory.** A new switch on Settings → Staff directory → Who calls can be emailed to, **Staff-directory people can be sent the transcript**, lets "Email this call to a member" include the transcript for staff-directory people too. It is off for every organisation. Turning it on needs Manage who calls can be emailed to and Read transcripts, and each change is in the audit log. They still get no link to the call.
- **Email and share calls for one person.** Owners and Admins can give a member **Email and share calls** under Settings → Members → Extra access, for example a receptionist who sends calls on to colleagues. The members list shows it as "Sharing calls".

## [1.34.3] - 2026-12-23

A warm transfer no longer goes silent when the colleague answers and waits.

### Fixed

- **A warm transfer no longer goes silent when the colleague answers and waits.** Keeva used to wait for the colleague to speak first, so someone who picked up and waited heard nothing and the transfer ended as no answer. If they haven't spoken 2 seconds after answering, Keeva now greets them first ("Hi, it's Keeva from reception. Are you there?") and introduces the caller once they answer, so a voicemail that picks up silently still hears nothing about the caller. The telephony log also now says, for each colleague's leg, whether any sound reached Keeva from the colleague's phone and whether Gemini heard it.

## [1.34.2] - 2026-12-22

Settings → Receptionist uses a left section rail and a 2×2 Bento grid.

### Changed

- **Receptionist settings redesigned with a sticky left section rail and 2×2 Bento grid.** The **Instructions** editor spans full width at the top, **Identity & Voice** and **Summaries & Escalation** sit side-by-side below it, and **Meetings** and **Call recording** align cleanly beneath them, with a live status & quick-jump rail on desktop.

## [1.34.1] - 2026-12-22

Call logs fit without sideways scrolling, using compact outcome icons and hover details.

### Changed

- **Call logs table uses compact outcome icons and hover tooltips (#81).** Full-word outcome badges (Completed, Transferred, Message taken, Abandoned, Blocked, Test, Meeting, Asked for instructions, Likely spam, Needs attention, spoken language, and transfer notes) are now compact icons with hover details, and the Block button on spam rows is icon-only.
- **Duration shows exact time spent on hover (#81).** The duration progress bar stays visible and reveals the full time spent when hovered or focused.

## [1.34.0] - 2026-12-22

Contacts can be kept for good, hold more details, and Keeva says names the way they sound.

### Added

- **Contacts can be kept permanently and hold a company, email, job title, notes and labelled extra numbers; Keeva says a name the way it's pronounced, and contacts can be imported and exported as CSV (#68).**

## [1.33.0] - 2026-12-21

The Audit log now tracks every email about a call and who opened which call.

### Added

- **The Audit log shows every email sent about a call and whether it reached each person, who opened which call, a person's activity, and can be filtered by date and exported (#71).**

## [1.32.4] - 2026-12-21

Settings → Departments and the Staff directory no longer overlap.

### Fixed

- **Settings → Departments and the Staff directory no longer overlap.** The Rings choice ran into Transfer ("Fallback" showed as "Fall"). On a wide screen, Rings, Transfer and Send notes are now icons, each saying what it does when you point at it; on a narrower screen the words show beside the icons. Send notes is now a three-way choice like Transfer, with Ask them still off in a Cold department. The department and email columns are wider, a long one shows in full when you point at it, and the column headings all look alike. On a phone, the Departments headings no longer run into each other.
## [1.32.3] - 2026-12-21

Keeva sounds more like a person.

### Changed

- **Keeva sounds more like a person (#79).** Before she asks anything, she responds to what the caller said in her own words ("Of course, I can pass a message on to the team"), varies how she starts instead of opening with "Sure", and asks the way a person would ("What would you like me to pass on?"). Her turns can be a little longer, never curt. She still asks one question at a time and waits for the answer.

## [1.32.2] - 2026-12-21

Switch a line of the receptionist's instructions off without deleting it.

### Added

- **Switch a line of the receptionist's instructions off without deleting it.** In Settings → Receptionist, start a line of **Persona & instructions** with `//`: it stays in the box, greyed out and crossed out, and the receptionist never hears it. The box counts the lines switched off. Delete the `//` to switch the line back on.

## [1.32.1] - 2026-12-19

Keeva no longer asks the same question twice in a row.

### Fixed

- **Keeva no longer asks the same question twice in a row.** When she noted something about the caller (that they want to leave a message, their name or company) while asking a question, the note's reply made her speak again, and she repeated the question before the caller could answer. Those notes are now taken in the background without a reply from her.

## [1.32.0] - 2026-12-19

Call notes go to the person the caller asked for, at their own email (#74).

### Changed

- **Call notes are set for each person, in the Staff directory.** Each person has **Send notes**: Never (the start), Always, or Ask them. Always and Ask them need the person's email; Ask them isn't offered in a Cold department, where nobody is asked. Notes for a call put through to a person go to that person only. Notes for a call put through to a department go to everyone in it on Always, and, when whoever answers says yes, to everyone on Ask them. Nobody gets the same call's notes twice, and "Who calls can be emailed to" applies: someone it doesn't allow gets nothing, and the audit log says so. Changes to Send notes are in the audit log with the person's name.
- **Departments no longer have Notes email or Send notes**, in Settings → Departments, its filters, or its file upload and download. An older departments file with a Notes email column still uploads, and says the column was ignored. The staff directory's file has a new **Send notes** column.
- **Your department notes addresses move to people when you update.** On first start, each department's notes email moves to the person in the Staff directory with that email, with the department's choice (a Cold department's ask becomes Always), unless they already chose their own. An address that matches nobody keeps getting the department's notes, so none are lost: Settings → Departments lists these under **Call notes now go to people**, to give to the right person in the Staff directory or stop.

### Fixed

- **Notes for a named person went to their department's address.** A caller put through to someone by name had the notes sent to that person's department, and someone with no department never got any, even with their email in the Staff directory.
- **Updates said "The updater didn't start" after an update that had installed.** When the updater began in the same second as the request, the dashboard took its run for an older one.

## [1.31.3] - 2026-12-18

A warm transfer waits for the colleague's own yes.

### Fixed

- **A warm transfer waits for the colleague's yes.** Keeva could put the caller through after telling the colleague who was calling, without the colleague having said yes: the AI reported a yes, and the check only made sure she had started speaking. Now a yes counts only when the colleague has said something after she started telling them about the caller. A yes reported before that makes her ask "Can you take the call?" and wait; a second one counts as a no. Her instructions on the colleague's call also say to stop and wait for the answer.

## [1.31.2] - 2026-12-18

Keeva waits for the answer to a question before she asks the next.

### Added

- **The System page checks the warm transfer part of your phone system.** A new row, **Warm transfer dialplan**, warns when Asterisk has no `[keevah-consult]` section. Without it a warm transfer rings your colleague, but their phone goes silent when they answer and the caller is told the transfer can't be done. The row says how to fix it. The telephony log now also records Asterisk's own reason when a colleague's phone can't be rung, so a transfer that ends at once can be traced.

### Fixed

- **Keeva no longer misses short answers.** The calmer voice detection made Gemini less sensitive to the start of speech, which could clip the first syllable of a short answer such as a name or "yes" on a phone line, so she asked again or went on to the next question. How speech starts is back to Gemini's own setting; the longer wait before she decides the caller has finished stays.
- **Keeva waits for the answer to a question.** She could ask a second question before the caller had answered the first. Her rules now say a turn holds at most one question, that it is the last thing she says, and that she waits for the answer before asking the next one, including the name, company and reason she asks for before a transfer.

## [1.31.1] - 2026-12-18

A department can ring the fallback extension, and the receptionist no longer tells callers to press 0.

### Added

- **A department can ring the fallback extension.** In Settings → Departments each department has a new **Rings** choice, **Department** (the start, as before) or **Fallback**. A department set to Fallback sends its calls to the fallback extension, so one colleague can take Sales, Support and the rest. The receptionist still tells the caller she's putting them through to that department, she takes their name, company and reason first, and the call log still shows the department. Setting Fallback needs a fallback extension. If nobody answers, she offers to take a message, as for any department.

### Changed

- **The receptionist no longer tells callers to press 0.** She offers to put them through to a department herself, or to take a message. Pressing 0 still works where Let callers press 0 is on. A sales question she can't answer now goes to the Sales department if there is one (set it to Fallback to ring the fallback extension), and otherwise becomes a message; the Knowledge page says so.

## [1.31.0] - 2026-12-18

Keeva can record calls, so you can listen back.

### Added

- **Keeva can now record calls, so you can listen back.** Settings → Receptionist → **Call recording** has a **Record calls** box, off by default. Recording starts when the call starts, so the AI notice is part of it. Only the Keeva part of the call is recorded: the stretch after a transfer to a person or department is **not** recorded (that is tracked separately). A call that becomes a meeting keeps the recording of its Keeva part, before the meeting; nothing in the meeting itself is recorded, and neither are colleagues rung during a transfer or staff dial-out calls. Each recording is stereo, the caller on one side and Keeva on the other, and is kept for at most two hours of talk.
- **Callers must be told.** Switching recording on is refused until the AI notice is on and says the call is recorded (the standard wording says only "transcribed", so reword it first), and while recording is on the notice can't be switched off or reworded to drop "recorded". The notice is judged on its own words, as callers hear it: an organisation or receptionist name with "Recording" in it doesn't count, nor does "not recorded". While recording is on, any save that would leave callers hearing the standard notice instead (clearing the receptionist name your wording uses, or a rename that makes it too long) is refused too, and a call is never recorded while the notice callers hear doesn't say so. It is also refused if the server has no `ffmpeg`.
- **Who is recorded.** Callers on the "Don't record or transcribe this number" list are never recorded: no recording of their call is made at all. A department can be excluded: if the caller is put through to it, or it is noted on the call, what was recorded so far is thrown away and the call log says "Not recorded: an excluded department". The setting is read once when a call starts, so a change applies to the next call.
- **How long they are kept.** **Keep recordings for** is 30, 90, 180 or 365 days, or until deleted (the default). A daily job deletes older recordings; the call log, summary and transcript stay.
- **Listening back.** The call detail has a **Recording** player, and the time on each transcript line plays the recording from there. Four new permissions, none given to Managers, Receptionists or Staff: **Listen to recordings**, **Download recordings**, **Delete recordings** and **Manage recording settings**. Owners and Admins have all four, and a custom role can be given any of them. Listening and downloading also need the right to read transcripts, so nobody can hear a call whose words they can't read. Every play, download and delete is written to the audit log, and so is a change to the settings.
- **Kept safe.** Recordings are encrypted on the server and never held unencrypted on disk. They go when their call log is deleted (data retention, a caller's erasure, Clear history) and with their organisation. System health shows a **Call recordings storage** line while any organisation records, with a warning when the disk is nearly full. **Include recordings in backups** is ticked by default; a restore replaces the recordings of only the organisations the backup holds.
- Recording has not been checked on a real Asterisk line yet, so check a call on your own line before relying on it: that both sides are clear, the notice is heard first, that a transferred call still works and its recording stops at the transfer, and three things this release can't settle here: a staff member's dial-out PIN keyed in on a trunk that sends keypad tones in the audio (the caller's side is left out of the recording while a PIN is asked for and keyed in; check none of it is audible), playback in Safari on a Mac, iPhone or iPad (it may not play Ogg Opus; Download still works), and that "Play from" on the transcript can be off after Keeva's connection to Gemini was renewed during a long call (the transcript's times start again from 0 then).

### Fixed

- **The packaged app keeps recordings in its data folder.** `RECORDINGS_DIR` now defaults to a folder in the app's data folder, as the waiting audio does, so recordings never land inside the app itself.

## [1.30.6] - 2026-12-18

Three more voices for the receptionist: Daro, Hali and Fola.

### Added

- Three more voices for the receptionist: Daro (confident, low), Hali (calm, medium-high) and Fola (friendly, medium), from Google's newer voice library. Settings → Receptionist → Voice lists them with a sample. They may not exist on every Live model: if a sample can't be played, that voice is not available on your model, so pick another or change the model in Settings → AI models.

## [1.30.5] - 2026-12-18

System health tells you when Asterisk is missing what a conference call needs.

### Added

- System health shows a "Meeting dialplan" row when Asterisk has no `[keevah-meeting]` context (so a conference call would ring nobody), or has an older copy without Keeva's note-taking line. The row says to run `scripts/fix-asterisk.sh`, which updating does for you. It is asked of Asterisk's manager once a minute and shows nothing when Asterisk can't be asked.

## [1.30.4] - 2026-12-17

Keeva introduces herself in a meeting when asked, and can take notes until the meeting ends.

### Added

- Keeva can take notes until the meeting ends. Settings → Receptionist → Meetings has a new choice under "Longest time Keeva takes notes": "Until the meeting ends". It has no limit but a safety one of four hours.
- In a meeting, Keeva introduces herself when someone says her name and asks her to: two short sentences saying she is the AI receptionist, that she is taking notes, and what she can do for them in the meeting. She is still silent otherwise.

## [1.30.3] - 2026-12-17

Updating fixes a conference call that rings nobody, by itself, and the log says why when it can't.

### Added

- **Updating now adds the Asterisk parts meetings and warm transfers need, by itself.** An update never rewrote `extensions.conf`, so an older install could lack `[keevah-meeting]` and a conference call rang nobody. The installer (so updating from System health too) now runs `scripts/fix-asterisk.sh`, which adds `[keevah-consult]` and `[keevah-meeting]` if they are missing and gives Keevah's manager user `call,originate,system,reporting`. You can also run it yourself: `sudo bash scripts/fix-asterisk.sh` (`--check` only reports). It keeps a dated copy of every file it changes, reloads Asterisk and checks the result, is safe to run again, and never edits a section you already have.

### Fixed

- When meetings can't ring anyone because `[keevah-meeting]` is missing from Asterisk's `extensions.conf`, the telephony log now says so, with the fix, instead of only noting that nobody answered.

## [1.30.2] - 2026-12-17

Send to… is on the live call window and panel of the dashboard.

### Added

- "Send to…" is on the live call window and the live calls panel, next to Take call, so an administrator can send a call on to a department or person from the dashboard as well as from Reception.

## [1.30.1] - 2026-12-17

Keeva waits for callers to finish speaking before she answers.

### Fixed

- Keeva waits longer for the caller to finish. A pause to think, or to find a number, no longer counts as the end of the turn, so she stops answering over callers who are still speaking. She now waits a full second of silence, and a pause in the middle of a sentence no longer ends the turn.

## [1.30.0] - 2026-12-17

Reception gets a Directory in the sidebar, pressing 0 becomes a switch, Keeva asks who is calling before a transfer, and Call logs name callers who are already contacts.

### Added — Directory in the sidebar

- Reception in the sidebar now has a **Directory** heading with Staff directory, Contacts and Blocked numbers indented under it, so they are one click away instead of inside Settings. Each shows only to people who can open it, the heading shows while any of them does, and on a phone they are listed on the More page. The pages themselves, and where they also appear in Settings, are unchanged.
- **Manage appointments** can be given to one person: Settings → Members → Edit → Extra access has a new switch, so an Owner or Admin can let a named member open Settings → Appointments (calendars, bookable hours, booking rules) without making a custom role. Everyone else stays without it, and it includes viewing the bookings list.
- The built-in **Receptionist** role can now view the contact list and the appointments list (view only: editing contacts, and the Appointments settings page with its calendars, bookable hours and booking rules, stay with managers and admins). Receptionists no longer get a Settings entry in the sidebar just for Contacts and Blocked numbers: those two are under Directory. A custom role holding only those permissions is the same.

### Changed

- **Keeva asks who is calling before she transfers.** Her built-in rules now tell her to get the caller's name, company and reason (one question at a time, skipping what she was already told) before she puts a caller through to a department or a named person. She does not ask first in an emergency, or when the organisation's own instructions say to transfer at once.
- **Pressing 0 is now a switch, off by default.** Under Settings → Departments, "Let callers press 0 to reach a person" decides whether a caller pressing 0 is put through to the fallback extension. While it is off, pressing 0 does nothing and Keeva never mentions it, so a stray key can no longer send a caller to the fallback. Organisations that relied on press 0 need to turn it on.

### Fixed

- **Call logs name a caller who is already a contact.** A call from a saved contact no longer shows "Unknown caller" when the caller did not give their name on that call: the list and the call detail show the contact name (including calls already logged), and new calls are stored under it. A name the caller gave on the call still wins, a number saved only as digits has no name to show, and a caller who asked not to be recorded is never named.

## [1.29.0] - 2026-12-17

Every titled card gets the dark board header, and two My account text problems are fixed.

### Changed — Titled cards have a board header

- Every titled card on Settings, My account and the platform pages now has the dark title strip that tables already wear, with the title in the same small capitals. Nothing else moves, and no setting, field or wording changes. The page's first card, whose title is the page title, keeps its plain look.
- My account: the Two-step tile's line now wraps instead of being cut off with an ellipsis, and the email in Profile sits on its own row so it no longer breaks in the middle of a word.

## [1.28.0] - 2026-12-16

My account answers "is my account safe?" first, and Keeva keeps the language of the call.

### Changed — My account answers "is my account safe?" first

- My account opens with three tiles: whether two-step sign-in is on (highlighted when it's off), how many devices are signed in, and your last sign-in. Each links to the section that changes it.
- Below them the page is two columns on a wide screen (one on a phone): Profile, extension, alerts, time zone and reports on the left; Password, Two-step sign-in, Devices and Recent activity on the right.
- Recent activity shows the last three entries, with Show all activity for the rest.

### Changed — Keeva keeps the language of the call

- Keeva greets in English. If the caller speaks another language (Arabic, Russian, Hindi, Tagalog and others) for two full sentences, the call switches to it and stays there, including right after an interruption. A single word, a name or line noise no longer changes the language. If she slips anyway, she is quietly reminded of the call language (at most 3 times a call).
- Line noise and one-word interjections cut her off less. Set `KEEVAH_CALM_VAD=0` to go back to the old interruption sensitivity.
- Not yet checked on a real call: these settings were chosen without a live-model test.

## [1.27.0] - 2026-12-16

Meetings: bring colleagues into a call, and let Keeva take notes.

### Added
- **Meetings on Keevah's line.** While Keeva is on a call, staff press **Add someone** on Live calls to bring in a colleague, a department or, for people allowed, an outside UAE number. The person's own phone rings first, then each added person is asked and told who is calling before they join, and a voicemail or phone menu counts as no answer. The call becomes a meeting: staff can drop someone, leave, or end it, and it ends by itself when one person is left. It shows in Call logs as a Meeting, with a Meetings filter. Turn it on under Settings → Receptionist → Meetings, which also sets the most people in a meeting (3 to 10, 6 by default); it needs "Let staff send live calls to the fallback" on, and outside numbers need Dial out on. Two new permissions, Start meetings (Owners, Admins, Managers and Receptionists) and Add outside numbers to meetings (Owners, Admins and Managers), can be given to one person under Members → Extra access. Each step is in the audit log. Keeva taking notes and starting a meeting by phone are described below. (#57)
- **Upgrade note for meetings: copy `[keevah-meeting]` into `extensions.conf` and give the manager user `reporting`.** Meetings are off until an admin switches them on, so this can be done first. Copy the `[keevah-meeting]` context from `asterisk/extensions.conf.example`, check that `asterisk -rx "module show like confbridge"` lists `app_confbridge.so` as Running, and add `reporting` to the `[keevah]` user's `write` line in `manager.conf` (`write = call,originate,system,reporting`). Then run `dialplan reload` and `manager reload`. `scripts/install.sh` refreshes the `manager.conf` write line for a file it wrote; it never touches `extensions.conf`. Until `[keevah-meeting]` is there, a person Keevah rings into a meeting hears nothing and counts as no answer. Without `reporting`, Keevah can't see who is in the room.
- **Keeva takes notes in a meeting.** A staff member switches **Take notes** on from the live meeting card, or ticks it when adding someone. Keeva joins the room as a person and listens. She speaks only when addressed by name, and can add a colleague, say who is here and stop taking notes when asked; she gives no opinions. Everyone who joins first hears a short notice that an AI assistant is taking notes, and if that recording isn't ready, notes are refused and the meeting carries on. Notes stop when asked, at the time limit, or when the meeting ends. **Longest time Keeva takes notes** (Settings → Receptionist → Meetings, 10 to 60 minutes, 60 by default) sets the limit. What the room said is used only to write the summary and action items, and is saved in the transcript as the caller's side. (#57)
- **Start a meeting by phoning Keeva.** A staff member on their extension can ask Keeva to ring people and put them in a meeting, with or without notes. Only a caller recognised by an exact caller ID is offered it, and at most two requests are taken on a call. Outside numbers need Dial out, the outside-line prefix and the caller's PIN, keyed on the keypad and never spoken. A name she can't find is read back and nobody is rung. (#57)
- **Notes are emailed to the person who asked.** The summary, the action items, who joined and left and for how long, the length of the meeting and a link to Call logs (for members). Never sent to anyone else, and only over an encrypted mail connection. A meeting started on the dashboard goes to that member's account email; one started by phone goes to the member with that extension, else to the staff directory address if the sharing setting allows. (#57)
- **Meetings in Call logs show the notes.** The Meeting section says when Keeva took notes and why she stopped, and what happened to the email in a plain sentence, such as "Notes emailed to the person who asked" or "No email sent: the email server isn't encrypted". (#57)
- **Upgrade note for Keeva in the room: add the `keeva` exten and the notice lines to `[keevah-meeting]`.** If you copied `[keevah-meeting]` before this release, add the `keeva` exten (`NoOp`, `AudioSocket(${KEEVAH_NOTES_UUID},127.0.0.1:9092)`, `Hangup()`) at the end, and the two notice lines (`AGI(agi://127.0.0.1:4573/meeting-notice,${KEEVAH_MEETING_ROOM})` and `TryExec(AudioSocket(${KEEVAH_NOTICE_UUID},127.0.0.1:9092))`) at the top of the `join` exten. Then run `dialplan reload`. Without them Keeva can't join a room and joiners don't hear the notice.

### Changed
- **My account has one layout.** A jump bar at the top takes you to Profile, Time zone, Password, Two-step, Devices, Reports and Activity. Every section is a full-width card like Time zone, with narrow fields and the button under them, so Password and Two-step no longer sit side by side. Signed-in devices and Recent activity read as clean rows.

## [1.26.2] - 2026-12-15

The Reception buttons stop repeating the extension.

### Changed
- **Take call and Send to fallback no longer repeat the extension.** The buttons just say **Take call** and **Send to fallback**; the extension shows when you hover and while the phone is ringing. When the fallback is your own extension, **Send to fallback** is not offered, because it would only be a second **Take call**.

## [1.26.1] - 2026-12-15

The Reception page has a new layout.

### Changed
- **A new layout for the Reception page.** One status strip at the top says how many calls are on the line, how many need you and the longest wait, beside Alerts, Shortcuts, Big screen and the Reception | Dashboard switch. Live calls are rows of a board table, longest wait first, each with a bar under the clock drawn to scale. **Take call** is the one main button, **Send to…** sits under it, and Send to fallback, Block number and Details are small actions. Messages to return, today's appointments and callers who hung up now stand in a column beside the calls, and on a phone each call is a card with full-width buttons.

## [1.26.0] - 2026-12-15

The Reception page shows who is calling, lets you send a call on or block a number, lists callers who hung up and has a big screen.

### Added
- **Who is calling, on the Reception page.** Under the caller's name each live call says what Keevah already knows: the saved contact's name, how many times they called this week, and how many of their messages nobody has returned. (#64)
- **Send a call on, and block a number, from the Reception page.** **Send to…** offers the organisation's departments and the people on its staff list; **Block number** adds a spam caller to the block list for later calls. The call log records a call sent this way as "Sent on by" the person who did it. (#64)
- **Callers who hung up recently, on the Reception page.** A list of callers who hung up early in the last hour, with **Call back** and **Mark as handled**. Likely spam and test calls are left out. (#64)
- **A big screen for the front desk.** **Big screen** on the Reception page fills the window with the live calls and the wait times in large type. It shows no caller names or numbers unless someone switches them on. (#64)
- **Keyboard shortcuts on the Reception page.** T takes the call at the top, F sends it to the fallback, ? lists them. They do nothing while you are typing or a dialog is open. (#64)

## [1.25.0] - 2026-12-14

A Reception page and alerts for incoming calls.

### Added
- **A Reception page.** Under Reception in the sidebar, a page built around live calls: each call shows how long the caller has waited, turns amber after 30 seconds and red after 60 (an organisation can change both under Settings → Call timing), and has Take call, Send to fallback and Details beside it. Calls that need attention come first, then the longest wait. Messages to return and today's appointments sit underneath. Receptionists land on it when they sign in; Owners, Admins and others switch between Reception and Dashboard with the buttons at the top, and Keevah remembers their choice. (#64)
- **Alerts for calls, even when Keevah is in the background.** Under My account → Live call alerts, each person can switch on a soft chime for a new call and a different one for a call that needs attention, a browser notification that opens the call, the live call count in the tab title with a dot on the tab icon, and quiet hours with no sound. They work on every page. Receptionists have the chime on to start with. (#64)

## [1.24.2] - 2026-12-14

A tidier Members page.

### Fixed
- **The Members table fits the screen.** Long names, email addresses and access summaries wrap, so the table no longer scrolls sideways and the edit buttons stay in view.

## [1.24.1] - 2026-12-11

A clearer Knowledge page.

### Changed
- **A new layout for the Knowledge page.** Questions callers asked that couldn't be answered come first, documents, links and notes are tabs, and Ask Keevah stays beside them.

## [1.24.0] - 2026-12-11

Ask Keevah how to use Keevah, give each organisation its own sign-in page, and keep dial-out PINs to those who manage dialling out.

### Changed
- **Only "Manage dialling out" shows dial-out PINs.** People who can edit departments but not manage dialling out, such as Managers, no longer see who has a PIN or the PIN buttons on the Staff directory. Owners and Admins are unaffected.
- **Search and pages in the role popup.** The permission list under Settings → Roles & permissions has a search box and shows ten at a time.

### Added
- **A separate Gemini key for Ask for help.** Under Settings → AI models, a super admin can give Ask for help its own key, so help questions don't use up the limit calls depend on. It is optional: without one, Ask for help uses the same key as calls. (#62)
- **Each organisation's own sign-in page.** An organisation with branding allowed now has its own sign-in page at `/o/<short name>`, wearing its theme, colours, typeface and logo, with an optional welcome line where Keevah's tagline would be. Organisations already branded get the page at once: their existing logo, theme, colours and typeface appear at `/o/<short name>` for anyone who has the link (nothing else about the organisation is shown). Settings → Branding shows the sign-in link with Copy link, takes the welcome line (one line of plain text, up to 120 characters, audited as `branding.signin_changed`), and the preview can show the sign-in page instead of the dashboard. Signing in works as before and everyone lands in their own organisation; forgot password, set password and two-step keep the look, new invites link to the branded page, and signing out or an ended session returns to it. A name that is unknown, switched off or unbranded shows Keevah's plain page and can't be told apart, so the link never reveals which organisations exist. (#22)
- **About Keevah, with the manuals and Ask for help.** A new About Keevah page (under Manage, or More on a phone) shows how to get started, what each page is for and what changed in each release, and opens Keevah's two manuals section by section. Ask for help answers questions about using Keevah from those manuals only, shows the sections it used, and says so when they don't cover a question; the question is sent to Google's Gemini, and Keevah keeps nothing about it. Two new permissions under Settings → Roles & permissions, About Keevah and Ask for help, are on for every role to start with and can be unticked. (#62)
- **Choose who on the staff directory a call can be emailed to.** Settings → Staff directory has a new choice, "Who calls can be emailed to": nobody on the staff directory, staff at your own domains, or everyone on the staff directory with an email address, Gmail and Outlook included. Nothing changes until someone switches it: every organisation starts on "Staff at your own domains", which is how it worked before. Owners and Admins can change it, and they can give it to someone else as a role permission or under Settings → Members → Extra access ("Manage who calls can be emailed to"). Being able to edit the staff directory isn't enough to change it. Each change is in the audit log. "Email this call to a member" now says in one line which staff aren't listed and why, for example "3 staff aren't listed: no email address (1), an address at a domain no Owner or Admin signs in with (2)." Whatever the choice, the call goes to the address on the staff directory, never the transcript or a "View in Keevah" link, and only over an encrypted connection. (#63)

## [1.23.0] - 2026-12-10

Each organisation can have its own look (themes, colours and fonts), and a call can be emailed to people on the staff directory.

### Added
- **Themes, colours and fonts per organisation.** Under Settings → Branding, an organisation with branding allowed picks one of six themes, each with a light and a dark version: Keevah, Corporate Blue, Emerald, Slate, Sand and High Contrast. It can add an Accent and a Sidebar colour to its Brand colour; Keevah keeps text on each one readable (7:1 on High Contrast) and says what it changed. It can use Inter, IBM Plex Sans, Noto Sans or IBM Plex Sans Arabic instead of Fira Sans, or upload its own font after ticking that it has the right to use it. The preview switches between light and dark, and desktop and phone, and nothing changes until Save. Call emails take the theme's colours. Organisations branded before look exactly as they did. (#22)
- **Email a call to people on the staff directory too.** "Email this call to a member" now lists, after the members, staff-directory people whose email address is on a domain that Owners or Admins (people who can invite members) already sign in with. Addresses at the common public email, internet-provider and relay domains (Gmail, Outlook, Yahoo, BT, Comcast, Orange, Duck and others, and any part of them) are never listed: invite those people as members instead. Keevah takes the address from the staff directory and checks it again when sending; if it changed since the dialog showed it, nothing is sent and the dialog unticks that person, so they are picked again from the list, which shows the new address. They get the caller details and summary, never the transcript or a "View in Keevah" link.

### Fixed
- **Reloading a page no longer signs you out later.** A reload could leave your sign-in out of step, and about 30 seconds later the next page you opened sent you to the sign-in page.

## [1.22.2] - 2026-12-08

Give someone the staff list without PINs, and pick members from a dropdown when emailing a call.

### Added
- **The other lists are rows on a phone, settings is a list of pages, and Keevah can be added to the home screen.** Below 768 px, Members, Contacts, Appointments, the Audit log and Organisations are lists of one-line rows. Members, Contacts and Organisations add a find box, a Filter sheet and an actions menu, the Audit log has a find box and a Filter sheet, and Appointments has its Upcoming, Past and All tabs. Settings is a list of pages with a back link on each. On iPhone or Android you can add Keevah to the home screen and open it like an app. On a phone, the rows, their actions menus, the find box, the Filter button, the filter chips and the Save buttons are at least 44 px high. (#56)
- **Give someone the staff list without the PINs.** A new permission, Manage staff directory, lets a person see and edit the staff list (names, extensions, departments and email addresses) and upload it, without dial-out PINs or the rest of Settings. Tick it for one person under Settings → Members → Extra access (for example a receptionist who keeps the extension list), or in a role. Owners, Admins and Managers have it already, and so does any role that can edit departments. A department limit does not narrow it when given to one person, who then edits the whole organisation's staff list.

### Changed
- **Emailing a call to members: pick people from a dropdown.** "Send to" is now one dropdown with a find box (by name or email) and a ticked list, so it stays short however many members there are. The people picked show as tags under it, each with a button to remove them.

## [1.22.1] - 2026-12-08

The Staff directory keeps each person on one line, with the dial-out PIN behind the key button.

### Changed
- **The Staff directory keeps each person on one line.** The dial-out PIN is set, changed or removed from the key button at the end of the line, which opens the same small dialog. The key is strong when a PIN is set and faint when not.

## [1.22.0] - 2026-12-07

Phones get rows, a full-screen call and a dashboard that opens on what needs you; upload Departments, Staff and Members from a CSV or Excel file; and colleagues are told who is calling.

### Fixed
- **Colleagues are told who's calling.** When a caller hasn't said their name, the colleague Keeva rings is now told the name their number is saved under (in Contacts or from an earlier call, said as "the number is saved as…") and the caller's number, instead of hearing that Keeva doesn't know. This applies to every warm transfer.

### Added
- **Phones get rows, a full-screen call and a dashboard that opens on what needs you.** Below 768 px, Call logs is a list of rows with a find box and a Filter sheet, and Call logs and Messages rows have swipe and menu actions: Call back and Mark returned. A call opens full screen with the message first and Call back and Mark returned at the bottom, and shows whether it was returned. The dashboard opens with one period menu (Today, Yesterday, 7 days, 30 days, Dates…), an hours line (tap it for the full day), Messages to return and compact tiles; the group dashboard lists its organisations as rows. Tablets and desktop look the same as before. (#56)
- **A reminder when a returned call is put through.** For a return call, Keeva reminds the colleague when they rang the caller, for example "you rang them today at 2:20 pm". Only the colleague hears the time. (#58)
- **Upload Departments, the Staff directory and Members from a CSV or Excel file.** Upload list and Download are next to the find box (and beside Invite someone on Members). You see every row as New, Update, No change or Error before anything is saved, then choose Add new only (the default) or Add and update. Uploads only add or update and never remove anyone. Download a template, the current list, the rows with errors, or the rows you are looking at. (#51)

## [1.21.0] - 2026-12-07

Return calls on the Yeastar S-Series, a tab bar for phones, branding per organisation, find, filter and sort for long lists, and extra access for one person.

### Added
- **Find, filter and sort long lists.** Members, the Staff directory and Departments each have a find box (name, extension, department, email; capitals and accents don't matter, and Arabic works), a Filter menu and headings you click to sort. While a find or filter is in use, "Showing 3 of 12" and Clear appear. Your choices are kept for the visit, per organisation. In the Staff directory and Departments they never change the order the list is saved in, and Add shows the new row. (#52, #53)
- **Staff can have an email address.** Optional, shown on the person's line in the Staff directory with a PIN icon (PIN set or No PIN) and a warning icon for extension problems. Each address can be used once in an organisation, whatever its capitals. (#52)
- **Phones get a tab bar and a live strip.** Below 768 px, a bar along the bottom has Dashboard, Calls, Messages (with how many are waiting to be returned) and More. While anyone is on the line, a strip above it says "2 on the line now" on every page; tap it to see the calls and Take the call or Send to fallback. The dashboard no longer shows its Live calls card on a phone, because the strip replaces it. There's also a new Messages page, at every width (not in the sidebar), with Load more and Undo, and a More page that lists everything else. Tablets and desktop look the same as before. (#56)
- **Return calls.** When a colleague rings someone and isn't answered, and that person rings back, Keeva now asks whether they are returning a call and puts them through to that colleague, or takes their message. Turn it on under Settings → Call timing → Return calls, with a look-back of 24, 48 or 72 hours; the settings card shows whether Keevah is connected to the phone system's call records and has a Reconnect button. On your Yeastar S-Series, the manager user Keevah uses needs read access to call records. The call page shows "Returning a call from ext 201", and Call logs has a new Return calls filter. Only missed outbound calls count, and they are kept for 72 hours; a missed call stops counting once the number has been answered or the caller has returned it. (#58)
- **Extra access for one person.** An Owner or Admin (or an operator) can give a Manager, Receptionist, Staff member or custom-role member something their role doesn't include, without changing their role: **View contacts**, **Add and edit contacts**, **Merge and delete contacts** and **View appointments**. It's the new **Extra access** box in Settings → Members, under Departments. Only what you hold yourself is listed, Add and edit and Merge and delete always include View, and Owners and Admins don't have the box because they already have everything. A member's access summary in the list shows it ("Contacts: edit", "Appointments"), "What they can do" counts it, and the audit log's "Changed what someone can see or do" line shows the change. (#60, #61)
- **Contacts has its own permissions.** View contacts, Add and edit contacts (adding, editing and answering a suggested name) and Merge and delete contacts are new permissions in Settings → Roles & permissions, so Contacts no longer needs the power to change dialling out. The returning caller settings and the links to Dialling out still need **Manage dialling out**. (#61)
- **View appointments is its own permission,** and the Appointments page and a call's list of appointments need it. (#60)
- **Operators can switch Appointments off for an organisation** with "Appointments for this organisation" under Settings → Phone system → Organisation (operators only). Off, nobody there sees Appointments (operators included), the receptionist stops booking or cancelling, and nothing is deleted. Who can give which roles and extra access doesn't change. **Settings → Calendar apps** has "New organisations get Appointments" for what new organisations start with; it's on by default and audited as "Changed what new organisations start with". (#60)
- **Branding per organisation.** A super admin can tick **Allow branding** for an organisation (Settings → Phone system → Organisation). Its owners and admins, and anyone given **Manage branding**, then get **Settings → Branding**: a logo (and an optional one for dark backgrounds), one brand colour, and a footer line for call emails, with a live preview in light and dark. The colour shows on the dashboard's buttons and sidebar, the logo in the top bar and sidebar, and all three in call emails. Keevah darkens the colour a little (or lightens it in dark mode) where text on it would be hard to read, darkens the sidebar further so its labels and the yellow marker stay readable, and says what it adjusted. Logos are stored small (320 × 80 at most) so call emails stay light. Super admins see an organisation's branding while looking at it. Switching branding off hides everything at once and keeps what was set. **Manage branding** is also available as extra access for one person under Settings → Members. (#22)

### Changed
- **Contacts now has its own permissions; Managers no longer see Appointments unless given View appointments.** Owners and Admins keep everything. Custom roles that could use dialling out get the three contacts permissions once, when Keevah updates. No custom role gets View appointments on its own: an Owner or Admin ticks it under Settings → Roles & permissions. Managers, Receptionists and Staff get neither Contacts nor Appointments by default; an Owner or Admin gives them to a person under Settings → Members.

## [1.20.1] - 2026-12-04

Super admins see each organisation's times in its own time zone, and set their own for views across organisations.

### Fixed
- **Super admins now see times in the right time zone.** Looking at one organisation, every time and date filter (Call logs, reports, exports) now uses that organisation's own zone, so it matches its dashboard. Across all organisations, super admins see their own zone, set under My account → Time zone (UTC until they choose one).

## [1.20.0] - 2026-12-04

Six more ready-made reports, five more filters, a report builder of your own, and call summaries in English whatever language the caller spoke.

### Added
- **Call summaries in English, whatever language the caller spoke.** A new switch under Settings → Receptionist, "Write call summaries in English" (on by default), makes the summary and action items come out in English. The transcript always stays in the language spoken, and shows right to left where it should. The call log shows "Spoken in Arabic" (and so on) on calls that were not English only, has a new Language filter, and the CSV export has a Languages column. (#54)
- **Six more ready-made reports.** Period summary (calls by day, week or month, with the change on the period before), Peak hours (calls by weekday and hour), Top and repeat callers, Caller history (every call from one number), Spam and blocked (with the block list for people who can block callers) and Staff dial-out. Top and repeat callers and Caller history need **View call logs** and one organisation, on screen, in downloads, templates and scheduled emails; every view and download of Caller history is audited by a reference to the caller, never the number, except a non-owner's download of a shared Caller history template, where the number is masked for them. After upgrading, reports that group callers show "Preparing caller numbers…" while older calls are read in the background.
- **Five more report filters.** Caller name, company and reference (contains, 2 to 100 characters); wait during transfer; time of day in the organisation's zone; a list of caller numbers, pasted or from a file of up to 1 MB and 5,000 numbers, used for that one view only; and, for Period summary, totals by day, week or month. A Caller history template can't be cloned, because its caller number isn't copied. The text filters and the list are never saved in a template, and a download with a list that would go to the background (5,000 rows or more) is refused. The audit log keeps only a flag for each text filter and the number of numbers in a list.
- **Build your own report.** Choose from 22 columns, put them in order and name them; group by date, department, person, caller number or outcome with subtotals and a total; show a table, a grouped summary, or a chart (bars, or a line for a date grouping) with its table; and pick portrait or landscape, A4 or Letter, and how dates and lengths are written. Custom reports save as templates, print, and download as PDF, Excel or CSV. Everyone sees only the calls and columns their own access allows: summaries need access to call logs, other departments show as **Other departments**, and masked caller numbers stay masked everywhere, and a caller who opted out has their details hidden.

### Changed
- **Repeat callers in the Department summary now count every form of a number as one caller** (+971…, 0…), for each organisation.
- **In the new reports, a masked report blanks a Caller ID name, or a "Saved as" name, that holds digits,** because carriers and phones often put the number there. Call detail and Messages don't do this yet.

## [1.19.0] - 2026-11-27

Report templates you can save and share, background downloads for large reports, and scheduled report emails.

### Added
- **Report templates.** Save a report with its filters and sort as a template, private to you or shared with roles and departments. Everyone runs a template in their own access, so a department-limited member still sees only their departments, and a saved caller number shows masked to others. Clone a shared template into your own, and delete one from its Danger zone by typing its name. Templates are kept in organisation backups, and are removed with their owner, with an erased caller, and, when history is cleared, those that save a caller number. Two new permissions: **Build and save reports** (Owners, Admins and Managers) and **Share report templates** (Owners and Admins). Custom roles tick them under Settings → Roles & permissions.
- **Background downloads.** Report downloads of 5,000 rows or more, for ready-made reports and templates alike, are prepared in the background and listed under **Downloads** on the Reports page, which refreshes by itself. When one is ready, the person who asked gets an email (a link to Downloads when the public address is set, otherwise where to find it), with no caller details and no attachment, sent only over an encrypted connection. Only that person can download it, while their access is unchanged, for 24 hours. Limits: 2 being prepared per person, 5 per organisation and 20 on the server; background Excel and CSV stop at 100,000 rows and PDF at 5,000. The all-organisations view never creates one: over 5,000 rows (5,000 calls for a summary report) it asks you to choose one organisation. A caller erase deletes the downloads that name the caller, directly or through a template; every other ready download of the organisation expires, and any being prepared is discarded and rebuilt. Clear history deletes all of the organisation's downloads. Removing the member, permanently deleting the account, and data retention (for downloads whose dates reach into purged days) end the downloads concerned. Deleting a template fails its waiting or running downloads; a finished file stays for its 24 hours. Files are left out of organisation backups, and every step is in the audit log. On Windows the preparing work has no lowered priority, and streamed Excel column widths come from the first 1,000 rows.
- **Scheduled report emails.** Have a saved report template emailed daily, weekly or monthly (day 1 to 28), at a time in your organisation's zone, to up to 20 members. Each person's copy is built with their own access, and someone who has lost access is skipped. After downtime one catch-up email covers the latest missed period; earlier missed ones aren't sent. It arrives as a sign-in link that opens the right organisation and dates, or as a PDF, Excel or CSV attachment with caller numbers masked, for people with **Download reports** at an email domain an Owner or Admin allows (Settings → Email summaries; none by default). A file over 10 MB goes as a link. Scheduled emails go only through an email server that uses TLS; call-summary emails are unchanged, and System → Email now warns when TLS is off. A schedule pauses, and says why, when someone other than its owner changes the template, the template can't be read or names a department that is gone, its owner loses access, or it fails 3 times in a row; the owner's own edits don't pause it. Recipients can stop any report sent to them under **My account → Reports emailed to me**. A new permission, **Schedule reports**, for Owners, Admins and Managers; turning off a member's export switch removes it. In the audit log, a schedule line's details name people by number, never by address; the actor column shows the account that acted, as on every line.

### Changed
- **A department-limited template owner sees only their own departments' people and shares.** The template keeps the saved people and departments outside their access when they save, and the share list shows them only what they can choose.
- **Background downloads and scheduled emails take turns** in one report-building process, so a slow build never stops another.
- **Excel and CSV report downloads now go up to 100,000 rows** (was 50,000).
- **Managers can build reports, so custom roles may need Build.** A custom role with `members.change_role` but without `reports.build` can no longer give or manage Managers, because the built-in Manager now holds it. Tick **Build and save reports** on that role to restore it.
- **Clearing history is audited for templates.** The `tenant.history_cleared` line counts the report templates removed, and the confirmation says they go. It now also counts the report downloads removed.

## [1.18.0] - 2026-11-26

Super admins can permanently delete operators and accounts from the Accounts page, alongside report security and email fixes.

### Added
- **Delete operators and accounts.** Operators (super admins) can permanently delete another user or operator account from Settings → Platform → Accounts (`DELETE /api/users/{user_id}/permanent`), with a confirmation prompt and audit logging (`user.deleted`). Own accounts and the last active Owner of any organisation are protected.

### Security
- **Email subjects stay on one line.** Line breaks and control characters are taken out of every email subject. A call summary for a caller whose name held a line break used to fail; it now goes.
- **Reports keep to each person's departments.** A department-limited member's person filter keeps only people in their departments; asking only for someone else's shows no calls. Put through and Call detail show anyone else as **Other departments**.
- **Downloads are safe to open.** Excel and CSV never hold a formula, in any column, header, title or sheet name, and numbers stay numbers. PDF text is always drawn as text.
- **The audit log keeps less.** A download's audit line keeps a fixed list of its filters: the caller number masked, as before; people and departments only when they are the organisation's; and anything else typed recorded only as used.

### Changed
- **No sorting by caller number while numbers are masked.** The order would give the numbers away.
- **Report limits are per person.** Running reports is limited to 30 a minute and downloads to 10 a minute for each person, instead of for everyone at the same address.
- **The database's 5-second wait for a lock is now set explicitly.** It no longer depends on Python's default.

## [1.17.0] - 2026-11-25

A new Reports page with four ready-made reports you can print or download, and every call now records the department it was about.

### Added
- **Reports.** A new Reports page with four ready-made reports: **Department summary** (headline numbers, outcomes by department, peak hours and a department table with totals), **Messages and missed calls**, **Put through** (by person and department, warm or cold, and attempts nobody answered) and **Call detail**. Filters show as chips you can change, and read the same on screen, in print and in the PDF. Download as PDF, Excel or CSV; every download is recorded in the audit log. Two new permissions, **View reports** and **Download reports**, for Owners, Admins and Managers.

### Changed
- **Every call records the department it was about.** Keeva notes the department when she handles a call herself or takes a message, at any hour, not only when she puts it through; when she doesn't, the summary after the call picks one. Calls also record who they were put through to, how long the caller waited during a transfer, and whether they came in after hours. Older calls get a department from their transfers where they have one.
- **Department-limited members see calls about their departments.** A call counts as theirs when it was about one of their departments, as well as when it was offered to one.

## [1.16.4] - 2026-11-24

Test calls ring again, and line alerts can tell whether a trunk is registered.

### Fixed
- **Test calls and line alerts can read the trunk again.** Every test call stopped with "Keevah's Asterisk wouldn't show the trunk's settings", and line alerts couldn't tell whether a trunk was registered. Asterisk checks a manager command against the user's `write` permissions, but setup put `system` under `read`, where it does nothing. Keevah's manager user now has `write = call,originate,system` and `read = call`. Updating, or running the installer again, changes a `manager.conf` the installer wrote and reloads the manager. If you wrote `manager.conf` yourself, the installer explains the change instead: add `system` to `write`, then run `asterisk -rx "manager reload"`.

## [1.16.3] - 2026-11-24

The dashboard's Put through to staff and Put through to people are now two tabs in one place.

### Changed
- **Put through on two tabs.** On the dashboard, **Put through to staff** and **Put through to people** are now two tabs in one place instead of two lists one above the other. Each tab shows its number of calls, and the chosen one is underlined in yellow. The box stays the size of the longer list whichever tab is chosen, so switching never moves anything below it. It opens on staff, or on people when no call went to a department. Arrow keys, Home and End move between the tabs. When nobody was asked for by name, the staff list shows on its own, as before.

## [1.16.2] - 2026-11-23

Settings, Platform and System pages are much shorter and all the same width, Appointments sits in two columns on a wide screen, and a few things move where something changes.

### Changed
- **Motion where something changes.** A message marked as returned fades out before the list closes up. The test call's step trail grows in step by step, and its last dot pulses once when the test passes. Call logs' **More filters** panel folds open instead of snapping. **Hide for now** fades the setup reminder out before the dashboard moves up. Under reduced motion each one happens at once.
- **Shorter pages.** Settings, Platform and System pages are much shorter. Section headers are lighter, short fields sit side by side, departments and bookable hours take one line each, empty lists say so in one line, and the persona box grows with its text instead of starting 12 lines tall. Explanations sit behind a **?** beside each setting: hover over it with a mouse, or tap or use the keyboard to read it. Warnings, requirements, ranges and what to type stay on the page. Text that was said twice is said once.
- **Appointments in two columns.** On a wide screen, Settings → Appointments shows calendars and appointment types on the left, and bookable hours and booking rules on the right, under the switch that turns booking on. Each day's hours fit on one line, each appointment type is three rows instead of four, and booking rules are one row each. Narrower screens keep one column.

### Fixed
- **One width for every Settings page.** Form pages, list pages and My account now share one width and start at the same left edge. My account opens inside Settings, with its menu, for anyone who can use Settings. Pages no longer shift sideways when one is long enough to scroll and the next isn't.

## [1.16.1] - 2026-11-13

The dashboard shows what changed: numbers roll into place and new callers drop into Live calls. The sidebar collapses without re-laying out the page on every frame.

### Changed
- **Dashboard motion.** The five headline numbers and the live call count roll into place when they change, as values on the board already do. A caller who comes in while the dashboard is open drops into Live calls, and a call that has just ended fades in as it wraps up. Calls already on the line when the page opens stay still. Every move uses transform and opacity only, and none play under reduced motion.
- **Smoother sidebar collapse.** The page beside the sidebar now moves once instead of being re-laid out on every frame of the slide. Badges no longer animate every property that changes.

## [1.16.0] - 2026-11-12

Keeva books appointments, recognises returning callers, notices frustrated callers and blocks spam; webhooks and an API connect other systems; and one caller's data can be found, exported or erased.

### Added
- **Caller data requests** (#37), in a new **Settings → Privacy** group: find, export and erase one caller's data without touching anyone else's. *Not legal advice: check your process with your own adviser.*
  - **Find a caller** by number (any spelling, and numbers merged into the same contact) or by name. It lists their calls (date, outcome, department, transcript, summary, message), appointments (#39), contacts, block list entries, webhook deliveries about them and calls not saved yet.
  - **Download** everything as a JSON file: calls with transcripts, summaries and messages, appointments and contacts.
  - **Erase**, after typing the number again: calls with their transcripts, summaries and messages, Keevah's record of their appointments, contacts saved from calls, webhook deliveries about them and unsaved call records. Contacts staff added and the block lists stay, shown as Kept. Appointment events stay in the organisation's Google or Outlook calendar, to delete there. Earlier audit lines that named the number keep what happened, with the number blanked. Dashboard and usage counts don't change.
  - **Don't record or transcribe this number**: its calls keep only the time and outcome, and it's never saved as a contact. Only a keyed hash of the number is stored.
  - A new permission, **Handle caller data requests** (`callers.data_requests`), for Owners and Admins, never for department-limited people. Every request is audited with a request id, who and when, never the caller's number or name.
- **Appointment booking** with Google Calendar and Microsoft 365 / Outlook (#39). The receptionist finds free times, books, moves and cancels appointments during calls, reading the details back before confirming.
  - **Settings → Calendar apps** (super admins): the server's own Google and Microsoft OAuth apps, with the redirect address to register and step-by-step setup in `docs/admin-and-settings.md`. Client secrets are encrypted.
  - **Settings → Appointments** (new `appointments.manage` permission, Owners and Admins): connect calendars (the organisation's, a department's or a person's) with a secure sign-in (PKCE, a one-off state tied to your session), appointment types with length and buffers, bookable hours, how far ahead, minimum notice and start-time step. Off until a calendar is connected and a type books into it.
  - Never double-books: the calendar is checked again right before each booking, one booking at a time per calendar, and a retried booking never makes a second event.
  - Tokens refresh automatically; a calendar that stops working shows **Reconnect** and booking pauses for it.
  - Callers can move or cancel bookings made by phone, found by their number and the day. A caller who gives an email gets a confirmation.
  - **Appointments** page, and bookings on the call's page. Every connection, setting change and booking is in the audit log.
  - Webhooks (#40) can send `appointment.booked`, `appointment.rescheduled` and `appointment.cancelled`, queued with the change itself; `docs/api.md` lists their fields.
- **Spam and robocall blocking** (#35). Blocked callers never reach the AI and don't count as AI usage.
  - **Settings → Blocked numbers**: each organisation's blocklist and allow list, by whole number or by prefix (such as `+234`). Numbers are matched however the phone system writes them (`+44…`, `0044…`, `050…` or `+971 50…`). Staff extensions, contacts an admin added or staff dialled, and numbers on the allow list are never blocked; a contact saved From a call (#41) can still be blocked, and a blocked number is never saved as one.
  - **Block this number** in a call's details in Call logs, and a **Block** button on calls flagged as likely spam. Unblock in Settings → Blocked numbers.
  - **What blocked callers get** (owners and admins): hang up (the default), a short message in the receptionist's voice (recorded once, like the AI notice), or the fallback extension. The call is decided before the AI starts.
  - **Likely spam**: a call where the caller said nothing, very short calls again and again from one number, or many calls from one number in an hour are flagged "Likely spam" with the reason. Call logs can filter on it. **Block likely spam automatically** is off by default.
  - **Blocked calls** are logged as "Blocked" (Call logs filter by outcome), counted apart on Usage, and left out of calls, minutes, the dashboard and AI cost.
  - **Settings → Platform → Blocked numbers**: super admins block numbers for every organisation.
  - A new permission, **Block callers** (`calls.block`), for Owners, Admins, Managers and Receptionists. Blocking, unblocking, auto-blocking and changes to what blocked callers get are in the audit log.
- **Notice frustrated callers** (#42), in Settings → Voice and greeting, on by default. When a caller asks for a person, repeats themselves, says they're unhappy, sounds upset, or Keeva can't help them twice, she flags the call and offers a person.
  - **What the receptionist does then:** **Offer to put them through** (the default), or **Put them through automatically**: to the right department if she knows it, otherwise the fallback extension. If nobody answers, or the office is closed, she takes an urgent message.
  - Keeva notices the signs herself. Keevah also checks the transcript for a caller asking for a real person, the same request said twice, and Keeva saying twice that she doesn't have the information. A raised voice isn't measured; Keeva hears the caller's tone.
  - **Live calls** on the dashboard shows **Needs attention** with the reason (a red badge with an icon and the words), so a receptionist can take the call. Screen readers hear how many calls need attention.
  - **Call logs**: a **Needs attention** badge, the reason on the call's page, a filter "Only calls that needed attention", and a `needs_attention` column in the CSV export.
- **Webhooks and an API for other systems** (#40), in a new **Settings → Integrations** group, for Owners and Admins (a new permission, *Manage webhooks and API tokens*, for custom roles). [docs/api.md](docs/api.md) is the reference, with curl examples and how to check a signature in Python and Node.
  - **Webhooks:** an address, the events to send (`call.started`, `call.ended`, `message.taken`, `call.transferred`, `appointment.booked`) and a signing secret, shown once and replaceable. Each request carries the call's id, times, caller number, outcome, summary and action items; the transcript only with **Include transcript** on, which only someone who reads transcripts can switch on. Requests are signed (`Keevah-Signature: t=…,v1=…`, HMAC-SHA256 of the time and the body).
  - Events are queued with the change they describe and sent by a background job: 10-second timeout, retried with growing gaps for about a day, then marked failed. Each webhook has a delivery log (result, tries, status code, time taken, a short reason) with **Resend** and **Send test**. A webhook failing for more than a day is switched off and its owners are emailed.
  - Webhooks only go to `https://` addresses in production, never to private, loopback or link-local ones: the address is checked each time it's sent to, and redirects aren't followed. `WEBHOOKS_ALLOW_PRIVATE_TARGETS=true` lifts that on a development machine.
  - **API tokens:** a name, what it can do (`calls:read`, `messages:read`, `messages:write`), and an expiry of 30, 90 or 365 days or never. Shown once and stored only as a hash; revoke at any time; the list shows when each was last used. Nobody can give a token more than they can do.
  - **`/api/v1`:** list calls (dates, outcome, caller number, pages) and get one, list messages (waiting, returned or all), mark a message returned. `Authorization: Bearer kv_…` only, never cookies; 120 requests a minute per token; a token only ever sees its own organisation.
  - The audit log records webhooks added, changed, switched off and deleted, new secrets, and tokens made and revoked, never a secret or token. Tokens and secrets are taken out of the logs. Clear history also erases what webhooks sent about the calls.
- **Returning callers** (#41): Keeva knows when a number has called before.
  - At the start of a call the number is looked up in Contacts first, then in the organisation's recent calls. Numbers are matched in international form (+971…), so local and international forms are the same caller.
  - Keeva is told only the caller's name, if known, and whether a message they left is still waiting (which day, which department). She treats caller ID as unconfirmed: she checks before using the name ("Is that Sara?"), mentions the message only when the caller asks or it's clearly why they're calling, and never shares call details or private information because of it.
  - Callers who give their name are saved as contacts marked **From a call**. A number that's already a contact keeps its name; the new one is shown as a suggestion to use or keep. Staff extensions, blocked numbers and test calls are never saved.
  - Settings → Contacts → **Returning callers**: Recognise returning callers (on; look back 30 days), Save callers as contacts (on), and the country code for local numbers (971).
  - **Contacts** (was Dial-out contacts): filter by From a call, Dial-out or Added by an admin; merge two contacts for the same person; each contact shows its last call and number of calls, with a link to its calls in Call logs. Merges are in the audit log.
  - Contacts from calls follow data retention: removed when the caller hasn't called within the retention period.

## [1.15.0] - 2026-11-12

Back up before every update, roll back from the dashboard, and keep secrets out of the logs.

### Added
- `LOG_LEVEL` setting: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`; empty means `INFO` (#11). The README has a new section, "Logs".
- The release checks every package, and the dashboard build, for source maps, debug symbols (`.pdb`) and development files (`__pycache__`, `.env`, `.git`, `node_modules`), and stops if it finds any (`packaging/check_release_artifact.py`, #11). The CI build of the dashboard runs the same check.
- System health → Updates: **Back up first**, in both Update now and Schedule, ticked by default (#31).
  - With backups set up, a full backup goes to the backup location before updating. The dialog names the location (never its credentials) with its free space. The backup is kept out of automatic clean-up and labelled "Before update to X". Update now can also download a copy; the update waits until it's downloaded.
  - Without backups set up, the dialog offers: **Download a backup to this computer, then update** (a one-off encrypted backup, to the saved age key or a public key pasted in the dialog), **Set up backups** (opens Settings → Backups, with a link back), or **Update without a backup**.
  - Updating without a backup needs "I understand I can't roll back without a backup" ticked, and is recorded in the audit log ("Chose to update without a backup first").
  - The dialog shows when the last backup was taken ("Last backup: 3 days ago").
  - A scheduled update booked without backups says so. It takes a backup after all if they're set up by then. Every super admin gets a reminder email an hour before it runs, saying whether a backup will be taken.
  - The progress shows **Backing up first**. After the update, the page shows the backup's label and where it is, with a link to roll back. A failed backup still stops the update, with the reason.
- **Settings → Version**: roll back to an earlier version from the dashboard (#19), super admins only.
  - Lists the installed version and the last two installed before it, with when and by whom.
  - **Roll back** asks for your password and which data to keep: **Keep today's data** (only the code goes back; the default) or **Restore the backup taken before the update** (with its private key, used once; the dialog says how many calls would be lost).
  - A release older versions can't run on is listed in code with its reason; rolling back past it offers only the restore.
  - Keevah restarts on the earlier version and must pass a health check before the rollback counts as done; otherwise the version you had is put back. Calls during the restart go to the fallback extension, as in any restart.
  - Super admins are emailed when a rollback starts and when it finishes. The audit log records who, from which version to which, the data choice and the result.
  - **Automatic rollback** (off by default): when an update fails its health check, the previous version is put back (code only) and super admins are emailed.
  - Downloadable packages: the page says to install the previous release's package, with a link.
- Updates now finish with a **health check**: Keevah must answer and its services must be running. An update that fails it is reported as failed (or put back, with automatic rollback).
- **Upgrading:** updating from System health installs the new updater as part of the update; nothing to do by hand. The installer starts `/var/lib/keevah-update/history.json` (the versions installed here), so the version you're updating from can be rolled back to. Installed by hand: run the installer again.

### Changed
- The backend now logs its own messages at `INFO` by default (before, only warnings showed). Chatty libraries (httpx, websockets, google-genai and others) stay at `WARNING`, even with `LOG_LEVEL=DEBUG`, because at debug level they print whole requests, AI instructions included (#11).

### Security
- Keys, tokens and passwords are taken out of every log line of the backend and the telephony service, including error tracebacks and the web server's request lines, and replaced with `[REDACTED]` (#11). This covers Google/Gemini, OpenAI, Anthropic, GitHub and AWS keys, age secret keys, private keys, JWTs, `Bearer` tokens, `password=`/`secret=`/`token=`/`api_key=` in links, forms and JSON, passwords in `user:password@` links, the secret settings' exact values, and keys and passwords saved in the dashboard once they are used.
- The telephony service no longer logs the backend's reply when a call record or live update is refused: a validation error repeats what was sent, which could be a call's transcript. It logs the field and the reason only (#11).

## [1.14.2] - 2026-11-12

Callers hear your waiting audio on every transfer, backup folders can be created from the dashboard, and the voice picker is one short list.

### Changed
- Settings → Voice and greeting: the ten voice cards are now one compact **Receptionist voice** list (#20). Voices are grouped by Female and Male, each shown as name, gender and style (for example "Kore — Female · Firm"), with the default marked "(Default)". Under the list is the picked voice's gender, style and description. **Preview** plays the voice picked in the list, before you save; callers keep hearing the saved voice until you press **Save**, and the page says so.

### Fixed
- Settings → Backups: a backup folder that doesn't exist can now be created from the dashboard (#24). When Test connection says the folder is missing and Keevah can write to the folder it would be in, the page offers **Create folder**. It asks first, creates only that folder (mode 700, owned by Keevah's service user), records it in the audit log and tests again.
  - Keevah never creates a folder where a NAS should be: if the folder, or a folder it's in, is listed in `/etc/fstab` but isn't mounted, it says "This looks like a NAS mount point that isn't mounted. Mount the NAS, then test again." and offers no Create folder. Backups never fall back to the local disk, even when an empty folder is already there where the NAS should be.
  - Each problem has its own message and next step: the folder is missing, the folder it would be in is missing, Keevah can't create it there, Keevah isn't allowed into it (such as a home folder), a NAS isn't mounted, it's a file, or Keevah can't write to it.
  - A folder open to other users passes the test with a warning and the command to close it (`chmod 700`).
  - The README has a new section, "Choosing a backup folder", with the commands to create the folder by hand and to mount a NAS.
- Cold transfers, the caller pressing 0 and the fallback after a problem now play the waiting audio that's set, instead of the phone system's default music or plain ringing (#30).
  - The department's own waiting audio plays when it has one, otherwise the organisation's, with the waiting messages at the set interval. Hold tone, built-in music and your own audio all play as chosen. Silence rings.
  - Staff dialling out to an outside number hear ringing, like any outgoing call.
  - Keevah writes each organisation's waiting audio as Asterisk music on hold (`ASTERISK_CONFIG_DIR/musiconhold.conf` and `moh/`), again whenever it changes. A change takes effect on the next call, without restarting Asterisk.
  - If an upload can't be read, callers hear the hold tone. If the audio can't be written, System health → Waiting audio says so.
- **Upgrading:** run the installer again (updating from System health does this). It adds the music on hold folder and its `#include`, and updates the `[ai-transfer]` it wrote. Set up by hand: copy the new `[ai-transfer]`, and the `Set(AI_MOH_CLASS=…)` and fallback `Dial(…)` lines of `[from-acme]`, from `asterisk/extensions.conf.example`, then run `asterisk -rx "dialplan reload"`. Until then transferred callers hear Asterisk's default music, as before.

## [1.14.1] - 2026-11-10

The receptionist gives contact details exactly as your website has them, and never makes them up.

### Added
- Knowledge → URL links: **See the pages and text** now has **View text** on each page, showing exactly what Keevah read from it, so you can check that contact details such as a careers email are there (#29).
- A page that looks built by JavaScript and gave little text is flagged "Little text" in the pages list, and the link's status line counts them, for example "1 page may need JavaScript (little text read)". Keevah can't run a page's JavaScript: add what such a page says as a note.
- Ask Keevah shows the passages its answer came from: press **Show the passages it came from** under the answer.

### Fixed
- The receptionist no longer makes up contact details (#29). On a test call, asked for the careers contact, she gave an email address built from the organisation's website instead of the one on its careers page.
  - She now looks in the knowledge for contact details, careers, jobs and recruitment, departments and people, and anything else about the organisation her instructions don't already answer.
  - She never makes up an email address, phone number, website, name or address. She gives them only exactly as written in her instructions or knowledge; otherwise she says she doesn't have them and offers to take a message or put the caller through.
- URL links keep contact details they used to lose:
  - The address or number behind an email or phone link, such as "Email us (hr@example.com)".
  - Email addresses hidden by Cloudflare's email protection, which came through as "[email protected]".
  - Email addresses, phone numbers and postal addresses in a site's header, footer and sidebars. The rest of the menus and footer is still left out, and the contact lines are kept once per link.
- **Admins: press Update on each URL link** to read it again with these changes and to fill in View text. Until then a link keeps answering from what it read before.

## [1.14.0] - 2026-11-10

Music and messages while callers wait, staff greeted by name every time, and tidier release notes.

### Added
- Settings → Staff directory → Staff recognition (#28), for phone systems that dress up the extension:
  - Prefixes to take off, such as a ring group's code or your main number, so `91023` or `+971 4 234 1023` is recognised as extension 1023.
  - Extension length: a full number is matched by its last digits.
  - Recognise staff by the caller ID name, when the number matches nobody (off by default).
  - Test recognition: enter a caller ID and see who it would be greeted as, using the list and settings on the page, saved or not.
- The Staff directory warns about extensions that are missing, not digits only, not the extension length, or shared.
- Call logs show the caller ID received (with its caller ID name) and who it matched on the staff list: "Recognised as John Smith", "Shared extension", "Not recognised" or "the staff list wasn't loaded". A live call's card shows a recognised colleague, and its details show both. The telephony log records the raw caller ID and the result for each call.
- The caller ID still only decides the greeting: dialling out always needs the person's PIN.
- Waiting audio: choose what callers hear while they wait for someone (#27), in Settings → Receptionist → Waiting audio.
  - Hold tone (the default, as before), built-in music, your own audio, or silence (with a warning that callers may think they've been cut off). Every choice can be played in the browser first.
  - Four built-in tracks: Calm piano, Soft acoustic, Light corporate and Ambient. Keevah makes them itself for phone lines, so there's nothing to license or download.
  - Upload MP3, WAV, M4A or OGG files, up to 20 MB and 10 minutes, with the box "I have the rights to use this audio on calls" ticked. Keevah converts each one for phone lines: one channel at the call's sample rate, the volume evened out, the silence at either end trimmed, and music made into a seamless loop. WAV works on any server; MP3, M4A and OGG need ffmpeg, which the Linux installer now adds. An upload that's in use can't be deleted until something else is chosen.
  - Waiting messages, played between the music every so often (15 to 300 seconds), taking turns: type one and it's spoken in the receptionist's voice (recorded again when the words or the voice change), or upload a recording.
  - Each department can play its own waiting audio, set on the Departments page, with or without the messages.
  - It plays during warm transfers, while a call is sent to the fallback, and while a receptionist's own phone rings to take it. Music loops without a seam, sits well below speech, and fades out over a fifth of a second when the call is answered or the receptionist comes back, never with a click.
  - Test call: ring an extension and hear the saved waiting audio, the organisation's or a department's.
  - If an upload can't be played, callers hear the hold tone instead, and System health says which organisation is affected.
  - Uploads are kept on the server and included in backups, both whole-server ones and backups of one organisation. Changing the waiting audio needs "Edit reception settings"; the audit log records uploads, deletions and every change.

### Changed
- System health → Updates: What's new keeps to a fixed height, so long release notes no longer stretch the page (#23). Notes that don't fit fade out, with a View release notes button (it says how many releases when there's more than one); short notes show in full.
- The release notes open in a dialog: every release since the one installed, newest first, scrolling inside the dialog, with Update now and Schedule at the bottom. It fills the screen on a phone. See what's new on the dashboard opens the same dialog.
- Closing the Update now and Schedule dialogs puts focus back on the button that opened them.

### Fixed
- Staff calling from their own extension are now greeted by first name every time (#28). Before, the receptionist sometimes answered them as an outside caller.
  - The caller ID is read the same way whatever the phone system wraps it in, such as `sip:1023@pbx`, `"John Smith" <1023>` or `+971 4-234 1023`, and extensions saved with spaces or dashes still match.
  - The colleague greeting ("Hi John") is now the receptionist's opening line itself, not only a rule she's given, including straight after the AI notice when she says it.
  - A staff list entry the telephony service can't read no longer stops calls being answered: it's left out and logged.

## [1.13.0] - 2026-11-10

Back up now, your way: one organisation or everything, saved or downloaded, labelled and kept.

### Added
- Back up now lets you choose how the backup is made (#25), on System health → Backups and now on Settings → Backups too.
  - What to include: everything, or one organisation. A backup of one organisation holds its data, its knowledge files and its unsaved call records, without the server's settings or keys and without anyone's password. It can't be restored on its own yet: a restore says so and changes nothing.
  - Where to save it: the backup location, a download to your computer, or both. A download waits on the server for an hour, or until it's downloaded.
  - A label, such as "Before moving to the new server", shown in the list of backups and in the email.
  - Keep this backup: automatic clean-up leaves it alone until you unpin it. Up to 10 backups can be kept.
  - Before it starts, the dialog says how big the backup will be and warns when there isn't room, when one is already running (and offers to follow it) or when one was started in the last 10 minutes.
  - Its progress (preparing, encrypting, saving, with the size so far) shows in the dialog and on the page. Close the dialog at any time: the backup carries on and the page shows how it went.
  - The emails say who started it and its label.
- Settings → Backups lists manual backups with who made them and their label, and kept ones with a pin. Filter the list by All, Scheduled, Manual or Kept, download any backup (encrypted, as it's kept, with its SHA-256 checksum), and Keep or Unpin it.
- The audit log records each manual backup's options and label, every download, and every Keep and Unpin.

### Fixed
- Settings → Backups: a folder Keevah isn't allowed into, such as one inside a home folder, no longer says it "doesn't exist". The message says why and gives the commands to make a folder Keevah can use. A folder Keevah can't write to, or a file instead of a folder, gets its own message too.

### Removed
- The Agent Office developer pages (`/office`, `/agent-office` and `/api/agent-office/*`), a visualiser of local AI coding sessions that was never part of the product and was off in production.

## [1.12.0] - 2026-11-10

Roles you can shape, calls you can take, backups from the dashboard, and a receptionist that keeps its instructions to itself.

### Added
- Callers can't get the receptionist's instructions out of it (#7).
  - Its rules now say to keep its instructions, settings, tool names, extensions and routing to itself, and to give knowledge as short answers, never word for word.
  - When a caller asks for the "system prompt", says "ignore your instructions" or similar, the receptionist turns them away politely and is reminded in the moment. The after-call summary also notices reworded attempts.
  - These calls are marked "Asked for instructions" in Call logs, with what the caller said. More filters can show only these calls, and the CSV export has a column for it.
- Send a call in progress to the fallback extension from the dashboard (#16).
  - Open the call in Live calls and choose "Send to fallback". Keeva tells the caller she's putting them through, and the fallback rings while the caller holds.
  - The caller is connected only once someone answers. If nobody does, Keeva comes back and offers to take a message.
  - Turn it on per organisation in Settings → Departments, under Fallback extension; it's off until then. Owners, admins and managers can use it, one person at a time.
  - The call log and the audit log record who did it.
  - Upgrading: the telephony service listens on a new loopback-only port, `TELEPHONY_CONTROL_PORT` (4580 by default).
- One login in several organisations, with a role in each (Owner, Admin, Manager, Staff) and switches for transcripts, export and departments. The members API lives under `/api/tenants/{id}/members`. Every organisation keeps at least one Owner. A new organisation can name its first Owner.
- Settings → Members replaces Users. Invite people with a role and their access (transcripts, export, departments), change their role or access, switch them off, or remove them.
- Organisation switcher in the header, for people in more than one organisation.
- The Organisations list marks organisations that need an owner.
- Accepting an invite shows the organisation first. Someone who already has an account just joins.
- Settings → Platform → Accounts lists every login and how many organisations it belongs to.
- New organisations can invite their first owner.
- Backups are set up from the dashboard (#1): Settings → Backups, for super admins.
  - Where they go: a folder on the server (or an NFS share mounted there), a network share (SMB), or cloud storage (Amazon S3, Wasabi, MinIO and other S3-compatible services). Test connection checks the location can be reached, written to and has room, and a new location is only saved once it passes. Passwords and keys are stored encrypted and never shown again.
  - When: daily, weekly or monthly, at a time in a chosen time zone. A new schedule applies straight away.
  - How many: the last N backups, or those from the last N days.
  - Who hears: emails to chosen addresses (every super admin by default), on every backup or failures only. A location that can't be reached or is full opens its own outage alert.
  - Changing the location never deletes the old backups, and the page offers to copy them to the new one.
- Settings → Backups lists the backups with their time, size and result, and restores one from the list or from an uploaded file. The private key is used once to check the backup and never stored. Keevah then stops, swaps the files in, and starts again, putting the old files back if it doesn't come up.
- Each server has its own id, shown on System health with its edition ("Self-hosted"). It's never in a backup, so a future licence can't travel with one.
- Moving to a new server: restoring a backup made elsewhere brings the data, re-encrypted to the new server's key, but not the old server's passwords and keys. System health lists what to enter again. The README has the steps.
- The packaged app can restore a backup: from the dashboard, or with `keevah restore FILE`.
- A Receptionist role, and roles of your own (#17).
  - Receptionist: the dashboard, live calls, call logs and transcripts, and marking messages returned. They can take a live call or send it to the fallback, but can't open settings, people, knowledge or usage, and can't export.
  - Settings → Roles & permissions (Owners and Admins) lists the roles and how many people have each. Built-in roles can't be changed, only duplicated. A new role starts from any role or from empty; tick what it can do, each permission explained in a line.
  - Nobody can make or give a role with a permission they don't have themselves, and permissions you don't have are shown but can't be ticked. A role someone has can't be deleted until they're moved to another.
  - Changes to a role apply to everyone with it straight away.
  - Pick the role when inviting someone or on their Members entry, which shows what they can do.
  - The audit log records roles made, changed and deleted, and role changes, with the permissions before and after.
- Take call: take a call in progress to your own phone from the dashboard (#17).
  - Open the call in Live calls and choose "Take call". Keeva tells the caller she's putting them through, your extension rings, and the caller is connected once you answer. If you don't, Keeva takes a message.
  - One person at a time: whoever presses second sees "Already taken by" and the name.
  - Each person has an extension in each organisation, set on their Members entry or on My account ("My extension in …"). Without one, the dashboard asks for it first.
  - It follows the same switch as Send to fallback; with it off, both buttons are hidden.
  - The call log shows "Taken by Sam Lee (Receptionist) at 10:42", and the audit log records it.

### Changed
- Permissions: "manage members" is now two, "Invite people" and "Change people's roles", and there's a new "Manage roles and permissions". Owners and Admins have all three, as before. Managers can now take live calls to their own phone.
- Someone who can view knowledge but not edit it sees it read only.
- API: members take `role_id` (a built-in's `role` key still works) and an `extension`, and return `role_id`, `role_name`, `full_access`, `capabilities`, `extension` and `can_resend`; `role` is the built-in's key or `custom`. `/auth/me` adds `role_name` and `extension`. New: `GET /api/permissions`, `/api/roles`, `POST /api/live-calls/{id}/take`, `GET /api/live-calls/options` and `PUT /auth/organisations/{id}/extension`.
- Menus, pages and buttons follow what each person may do in the organisation they're using.
- Invites: someone who already has a Keevah account gets "You've been added to {organisation}" and joins without choosing a new password. Each organisation's invite link works on its own, and links sent before the upgrade still work.
- `/api/users` is now for operators only: accounts across the platform.
- Audit log: each line shows the role the person had at the time, and an organisation's log also shows its current members' sign-ins.
- Staff can now mark messages returned, and undo it. Viewers, who became Staff, could only read the list. This is the one permission that widens in this release.
- API: `/auth/me` adds `is_super_admin`, `memberships` and `active` (the organisation in use, with its capabilities and departments). It takes `?tenant_id=`. `role`, `tenant_id` and `tenant_name` are deprecated and will be removed.
- Calls and the dashboard follow each person's access: someone limited to some departments sees only those departments' calls, counts and live calls (calls with no department aren't shown to them), and someone without the transcripts switch sees the summary but not the transcript.
- A backup keeps the settings file's secrets in a separately sealed part, restored only on the server the backup came from.
- Backups no longer need settings in `.env`. Servers that use `BACKUP_DIR` and the other `.env` settings keep working until the settings are saved in the dashboard.

## [1.11.0] - 2026-11-09

System health shows what needs a look first.

### Changed
- System health is laid out for a glance. The title says what needs a look ("1 problem, 3 to look at"), and problems and warnings come first. Working checks follow in a compact list, then the ones not set up. On wide screens it's two columns: the checks and outage alerts on the left, and the server's version, updates and backups on the right.

## [1.10.1] - 2026-11-09

The Settings menu is easier to scan: clearer group titles, and groups that fold away.

### Changed
- The Settings menu's group titles stand out from the pages under them. Titles are in full-strength text with a line between groups, and each group's pages are indented beneath its title. The group you're in is marked in yellow, and screen readers name the group as you move into it.
- The Settings menu folds its groups: only the group of the page you're on is open, and clicking another group's title opens that one instead. The whole menu now fits on the screen without scrolling.

## [1.10.0] - 2026-11-06

Settings is a page per job, grouped by what you came to do, instead of one long Reception settings page.

### Changed

- **Settings, a page per job.** The long Reception settings page is now ten short pages, grouped in the Settings
  menu by what you came to do:
  - **Receptionist:** Voice and greeting, AI notice, Knowledge, Opening hours, Call timing.
  - **Routing:** Departments (now with the fallback extension), Staff directory, Dialling out (the switch and the
    outside line prefix, moved out of call handling), Dial-out contacts.
  - **Alerts and records:** Email summaries, Data retention (with the Danger zone), Usage.
  - **Access:** Users, Phone system (the organisation's name and subdomain, the PBX connection and its wiring).

  Each page has its own save bar, and leaving with unsaved changes asks first. A save that's stopped by a setting
  on another page says which page, with a link. Setup shows "2 of 6" beside it until the required steps are done.
  Old links and bookmarks to Reception settings open the page that has that setting now, and the settings search
  points at the new pages. "Usage & AI cost" is now "AI cost", and Contacts is "Dial-out contacts".

## [1.9.1] - 2026-11-06

The Users page no longer crashes, call details open at full width, and motion is calmer.

### Fixed

- **The Users page no longer crashes** when it lists an account with a role the dashboard doesn’t know (a "member"
  account): the role shows as a plain word.
- **A call’s details panel opens at its full width** (and so does a link’s pages panel in Knowledge). They were
  held to 384px, so the actions wrapped and long organisation names broke over three lines.
- **Server status cells no longer draw a double line** at the right edge of the panel.

### Changed

- **Calmer motion.** Side panels slide in on an ease-out and leave faster, the sidebar collapses with the same
  ease, and the dimmed page behind a dialog or panel is no longer blurred. With reduced motion switched on, a loading
  spinner keeps turning (slower) instead of freezing.
- **On phones the fifth headline tile spans the width** instead of sitting alone in half of it.

## [1.9.0] - 2026-11-06

Admins can email a call to members of its organisation, choosing what to include.

### Added

- **Email a call to a member.** A call's page in Call logs has an **Email to a member** button for admins and super
  admins. Pick people from the organisation's members (there is no box to type an address, so nothing goes outside it)
  and what to include: caller details, summary, transcript. The transcript only goes to members who may read
  transcripts. Keevah sends it only when the email server uses encryption (TLS), sends each person their own email,
  and records who got what in the audit log ("Emailed a call to members").

## [1.8.0] - 2026-11-06

Admins can resend a call’s summary email from its page in Call logs.

### Added

- **Resend summary email** on a call's page in Call logs. Admins and super admins send the call's summary to the
  organisation's recipient again, whatever the email trigger says: after fixing the email server, say, or for a call
  the trigger skipped. It says why when it can't (no recipient, no email server, the server refused it), and each
  send is in the audit log.

## [1.7.0] - 2026-11-06

Updating from the dashboard now works while the repository is private: a super admin saves a GitHub token once,
and checking and installing releases use it.

### Added

- **Updates from a private repository.** System health → Updates has a **GitHub access** setting for a GitHub
  token (fine-grained, Contents: Read-only). Keevah tries it with GitHub before saving it, keeps it encrypted, and
  shows only its last four characters. When GitHub turns the server away, the check now says the repository is
  private and points at the setting, instead of asking you to check the internet connection.

### Changed

- **The updater installs a release the dashboard already downloaded** when it can't reach GitHub itself. Only the
  backend holds the GitHub token.

## [1.6.0] - 2026-11-05

Staff calling in from their own extension are greeted by name. When the organisation allows it, they can ask Keevah
to dial an outside UAE number after keying in a PIN, and every number they dial is kept on a contact list admins
manage.

### Added

- **Staff are greeted by name.** When the caller ID is a staff member's extension, the receptionist greets them by first name, at any hour; on a shared extension she asks which of them it is. The caller ID only decides the greeting, never what they may do.
- **Staff can have Keevah dial an outside number** (Reception settings → Call handling, off by default). A recognised member of staff asks for a UAE mobile or landline, or a saved contact by name.
  - **The PIN:** they key in their dial-out PIN and press #. The receptionist never hears it, and it never appears in transcripts or logs.
  - **Which numbers:** only UAE mobiles and landlines. International, premium (900), free-phone, short and emergency numbers are refused.
  - **Wrong PINs:** two end dialling out for the call, and five in an hour lock the person's PIN for an hour.
  - **Records:** each number dialled is saved to the contact list. Every dial-out is on the call's record and in the audit log.
  - **On the PBX:** the AI receptionist's extension needs an outbound route. Some PBXs also need a prefix for an outside line, which goes in the "Outside line prefix" setting. See README → Connecting a PBX.

- **Settings → Contacts** (admins and super admins): the outside numbers staff can ask Keevah to dial by name. It lists each contact's name, UAE number, when it was last dialled and by whom, and how many times, with a search by name or number. Admins add, edit and delete contacts (Delete asks first); the server's reasons, such as a number already saved under another name, show under the field. Search settings finds it as "Contacts".
- **Dial-out PIN for each saved person** in Reception settings → Staff. It shows "PIN set" or "No PIN" and opens a dialog to set, change or remove it, at once and apart from the page's Save. The PIN is typed into a masked number field and never shown again. Someone not saved yet shows "Save first", and renaming someone removes their PIN.
- **Reception settings → Call handling: "Staff can dial outside numbers through Keevah"** (off by default), with an optional **Outside line prefix** of up to 4 digits once it's on.
- **Call details say who dialled out:** "Dialled Ahmed at Emaar (050 123 4567) for John Smith". The audit log has plain labels for dial-outs, PIN changes, wrong and locked PINs (never the digits) and contact changes.

## [1.5.1] - 2026-11-05

A fix for warm transfers: when the colleague hung up first, the caller was sent to the fallback extension.

### Fixed

- **A caller rang the fallback extension when the colleague they'd been put through to hung up first.** On a warm transfer Asterisk pulls the caller into the colleague's call. When the colleague ended it, Asterisk didn't hang up the caller: it restarted them in their own dialplan, after the AI's step. There Keevah didn't recognise the call as finished, so the fallback extension rang. Now the caller's line is marked to hang up the moment the colleague says yes, and the example dialplan's `Bridge()` hangs them up too (its `x` option). The mark works with the dialplan servers already have: nothing on Asterisk needs changing.

## [1.5.0] - 2026-11-05

Keevah can now be updated from the dashboard: System health shows each new release, and installs it now or at a
chosen time, with a backup first and the old version put back if the install fails. Every setting can also be
found by name from a search box in Settings, or with Ctrl+K.

### Added

- **Search settings.** A search box at the top of the Settings menu, and **Ctrl+K** (**⌘K** on a Mac) from any page, find any setting by its name or what it's for ("ring", "opening hours", "SMTP", "2-step", "business hours"), showing where it lives, such as "Ring a person for · Reception settings › Call handling". Picking one opens the page, keeps the organisation a super admin has picked, and focuses the field with a two-second highlight (left out with reduced motion). Arrow keys, Enter and Esc work, and screen readers hear how many settings were found. People only find what they can open: admins don't see super-admin settings and viewers see only My account. Links to a field (`/settings/reception#call-ring_seconds`) now work too, even for a super admin who hasn't picked an organisation yet.
- **Update Keevah from the dashboard.** On a server set up with the installer, System health → **Updates** shows the newest release, with the changelog of every release since yours.
  - **Now or later:** a super admin installs it now, or schedules it for a date and time in the next 30 days, confirming with their password. The confirm dialog says how many calls are in progress. A scheduled update the server was off for is recorded as missed, never run late.
  - **Safe to try:** a backup is taken first when backups are set up, and a failed backup changes nothing. If the installer fails, the version that was running is put back.
  - **On the dashboard:** super admins see one line when a release is out. Keevah checks daily.
  - **Records:** each step is in the audit log.
  - **Setting it up:** the installer sets up a root updater, `keevah-update.path` with `keevah-update.service`, which installs only release tags, as root. The server's checkout then sits on a release tag instead of `master`. Install the release that brings this the old way, once.

## [1.4.0] - 2026-11-05

Callers can now ask for a person by name, not only a department. A Linux server installs with one command and
is finished in the browser, where the Gemini key and each organisation's Asterisk wiring are now entered too.

### Added

- **Callers can ask for a person by name.** Reception settings has a **Staff** section under Departments: each person's name, extension and department (or none), up to 200 per organisation. Names are as said on the phone, in any language, up to 50 characters and each once; two people can share an extension.
  - **The call:** during opening hours the receptionist puts callers through with a new tool, `transfer_to_person`. A person takes the call the way their department is set up (someone with no department is Warm, with no notes), is asked by name on a warm transfer, and is tried once per call. If they can't take it, the receptionist offers their department or a message; the department is never rung unless the caller agrees.
  - **The form:** renaming a department moves its people with it; removing one asks first and leaves them with no department.
  - **Records:** call details and notes emails name the person. The audit log says the staff list was edited, never who is on it. The dashboard adds "Put through to people".
  - People added as departments to get around the 50-department limit can be moved to Staff by hand.
- **A one-command installer for Linux servers that asks nothing.** `sudo bash scripts/install.sh` installs and wires everything (packages, the dashboard build, `.env` with fresh keys, the database, Asterisk from the examples, systemd services, Nginx with a self-signed certificate on the server's IP address, or Let's Encrypt with `--domain`, and ufw), then prints the dashboard's address with a one-time setup code. Options: `--domain`, `--email`, `--pbx-from`, `--no-firewall`, `--backup-key`, `--backup-dir`, `--dry-run`. It needs no terminal, so it also runs unattended. Safe to run again after an update. See README → Install on a server.
- **The Welcome page: Keevah is set up in the browser on the first visit.** `/welcome` creates the first super admin (it asks for the installer's setup code, `SETUP_CODE`, or, without one, only answers a browser on the server itself, and refuses for good once a super admin exists), then asks for the Gemini API key and the first organisation. The sign-in page sends people there while nobody can sign in.
- **The Gemini API key is entered in the dashboard.** The Welcome page and Settings → AI models check it with Google, then store it encrypted; it takes precedence over `GEMINI_API_KEY` in `.env`, which is now optional. The telephony service is sent it with each call's settings, so a new key applies from the next call without a restart.
- **Each organisation's Asterisk wiring is written from the dashboard.** Reception settings → PBX → Phone system wiring takes the AI receptionist's SIP extension and password (super admins; the password is stored encrypted and never shown). With `ASTERISK_CONFIG_DIR` set (the installer sets `/etc/asterisk/keevah`), saving writes every organisation's trunk and route from the examples into files Asterisk `#include`s, and the installer's `keevah-asterisk-reload.path` unit reloads Asterisk; the trunk and route are named after the subdomain unless chosen. Switching an organisation off takes them out. Asterisk tells organisations apart by their PBX's address, so no two wired organisations may share one (an organisation admin can't claim another's calls by taking its PBX address). The System page has an *Asterisk wiring* check.

### Fixed

- **Warm transfers with the Gemini key entered in the dashboard hung up on every colleague.** The colleague's leg is its own Gemini conversation, and it was given the call's voice and model but not its key, so it fell back to `.env`'s `GEMINI_API_KEY`, which the installer leaves empty. It failed the moment the colleague answered ("the colleague's AI conversation couldn't start (RuntimeError); counted as declined" in the telephony log), their leg was hung up, and the caller was told nobody could take the call. The leg now uses the call's key.
- **The installer stopped while building the dashboard (exit status 243) when the `keevah` user already existed without its home folder.** npm keeps its cache there; the installer now makes `/var/lib/keevah` for `keevah` on every run, and names the step it was on when something fails.

## [1.3.0] - 2026-10-30

The warm transfer's colleague leg was being silently killed by Asterisk before it could ever ask a colleague
anything, which had gone unnoticed because the path had only ever run against protocol-level fakes. This release
fixes that against a real PBX and a live Gemini session, adds an on/off switch for the AI notice, and brings in an
internal Agent Office visualiser and an Organisation Inspector panel for the Organisations page.

### Added

- **The AI notice can be switched off per organisation.** Reception settings → AI notice has a checkbox, on by default. Turning it off is the organisation's own compliance decision: in many places, telling callers they're speaking with an AI and that the call is recorded is a legal requirement, not just a courtesy. Admins and super admins change it; nothing changes for an organisation that leaves it on.
- **Organisation Inspector.** The Organisations page gets a side panel (Overview, PBX, AI receptionist, Departments, Danger zone) for a selected organisation, addressable by `?tenant_id=`.
- **Agent Office.** An internal, super-admin-only visualisation of background agent activity; off in production.

### Fixed

- **Warm transfers: a colleague who answered and spoke was almost always hung up on as "no answer" within about two seconds.** Asterisk's `AudioSocket()` ends a channel after roughly two seconds with nothing sent in either direction. Keeva's colleague leg is built to stay silent for several seconds while waiting for them to speak first, so in practice the leg was killed before she could say a word — this had never been caught because the warm-transfer path had only been exercised with protocol-level fakes, not a real PBX. The colleague's leg now keeps the link alive with silence while she's deliberately quiet, both before and during the Gemini connection.
- **`asterisk/extensions.conf.example`'s fallback line failed to load.** An unescaped `;` inside `NoOp(AI receptionist unavailable; ringing ${FALLBACK_EXT})` was read as a comment by Asterisk's dialplan parser ("No closing parenthesis found?"), breaking the rest of the `[from-<tenant>]` context. Existing installs should re-copy that `NoOp()` line (or the whole context) and run `asterisk -rx "dialplan reload"`.

### Changed

- **A colleague's warm-transfer leg now waits 15 seconds of silence before giving up, not 8.** Gives a slow Gemini reply room to arrive before the system assumes the colleague walked away.

## [1.2.0] - 2026-10-27

People now belong to organisations through memberships, with Owner, Admin, Manager and Staff roles underneath
the pages you already use. Nothing looks different yet and nobody gains a permission; the Members page comes later.
On first start everyone is moved into a membership of their organisation (back up first).

### Changed

- **Upgrade: on first start everyone moves into a membership of their organisation.** Admins become Admin, and the oldest active admin of each organisation becomes its Owner. Viewers become Staff, with transcripts and without export, as today. Nobody gains a permission. An organisation with no admin who could own it gets no Owner: it's logged and recorded in the audit log (`tenant.owner_missing`). The move runs once; the audit log records it with its counts (`membership.backfilled`).
- **Every organisation keeps an active Owner.** On the Users page, deactivating the organisation's only active Owner, or making them a viewer, is refused: "Every organisation needs an owner. Make someone else an owner first." An admin added or edited in an organisation that has no active Owner becomes its Owner.
- **The Users page shows the server's reason for a refused change.** Only a real email clash lands on the email field; the last-Owner refusal appears as a form error when editing, and as a message when deactivating. The audit log words `membership.backfilled` and `tenant.owner_missing` as "People moved to memberships" and "Organisation has no owner".
- **Access and sign-in read memberships.** Signing in needs one organisation you can use: your membership there is on and accepted, and the organisation is on. Someone whose only invite is still waiting can't sign in, and an open session ends when the last such organisation goes. A refused sign-in is recorded with the reason `no_organisation` (it was `inactive_organisation`).
- **Switching an organisation off now blocks only that organisation's memberships; switching it back on restores them.** Someone who also belongs to an organisation that is on can still sign in.
- **Naming an organisation you don't belong to now answers 404 "Organisation not found".** It used to fall back to your own organisation.
- **Deactivating someone on the Users page switches off their membership of that organisation, not their login.** They lose access to that organisation, and switching them on again, from the Users page or the coming Members page, brings it back. An operator's own login is still switched off as a whole. Switching someone on whose sign-in is switched off everywhere is refused with a message saying so; nothing else changes.
- **Upgrade: logins switched off before this release are switched on again, once.** Their switch-off was copied to their membership on the previous upgrade, so they still can't sign in.
- **"Require two-step sign-in for admins" covers operators, and every Owner and Admin of an organisation.** Managers and Staff aren't asked.
- **An invite link joins only the organisation it names**, and works only while that invite, the organisation and the account are on.

## [1.1.0] - 2026-10-27

Cold or warm transfers per department: Keeva asks the colleague out loud before putting a caller through,
and call notes can be emailed to the department. Needs the new `[keevah-consult]` dialplan context (see Changed).

### Added

- **Cold or warm, per department.** Settings → Departments has Transfer (Cold · Warm), Notes email and Send notes (Always · Ask the colleague · Never). Cold puts the caller straight through, with no ring limit. Warm: the receptionist asks your colleague first. Use Cold for ring groups, queues or menus. Existing departments become Warm with no notes, so nothing changes until someone edits them. Send notes starts as Ask the colleague when a warm row gets its first notes email; clearing the email and typing it again keeps the choice the row had. Admins and super admins edit; viewers can't open Reception settings. Each row's Transfer, Notes email and Send notes are named after their department for screen readers ("Transfer for billing").
- **Colleagues now answer out loud.** On a warm transfer the receptionist tells the caller she's checking, and a soft hold tone plays. She rings the colleague, waits for a person to speak, says who's calling and why, and asks whether they'll take the call (and, on "Ask the colleague", whether they want the notes by email). Only a yes puts the caller through. She says nothing until she has heard the colleague's whole greeting. She's built to recognise voicemail, recorded menus, queue messages and music, count them as no answer and leave no caller details; no one speaking within a few seconds is no answer too. That check is the AI's own judgement with an English phrase list behind it. It catches the usual greetings but isn't a guarantee, so use Cold where a recording can answer. If the colleague doesn't take the call (a no, or about 8 seconds of silence after she asks), the receptionist comes back and offers a message. If the caller hangs up or presses 0 while the colleague's phone is still ringing, it stops ringing. The colleague's words aren't recorded.
- **One try per department per call.** A department that didn't take the call or didn't answer isn't rung again in that call.
- **Call logs show the transfer attempts** ("Sales didn't take it · Support no answer · message taken"), and the list shows the last outcome.
- **Call notes by email.** After the call, to the department's saved address only: the summary email's content, with the transcript only if the organisation includes transcripts. Subject: "Call notes: {caller} for {department}", with "[Test call] " in front for Setup's test call. Department names are said and written as the dashboard shows them ("customer service", not "customer_service"). Notes that can't go because the department has lost its notes address (or was renamed) since the call are recorded in the audit log, like a failed send. The logs name the department and the call, never the address.

### Changed

- **Upgrade step: warm transfers need the new `[keevah-consult]` dialplan context.** Copy it from `asterisk/extensions.conf.example` into `extensions.conf` and run `asterisk -rx "dialplan reload"`. Until then colleagues' phones may still ring and go silent when answered, every warm transfer counts as no answer, and the receptionist offers the caller a message; nobody is put through. The telephony log warns once per call, naming `[keevah-consult]`. Today's whisper-style warm transfer is gone.
- **`[ai-transfer]` update (optional).** It now dials with no time limit when the department is Cold (channel variable `AI_TRANSFER_COLD=1`) and for 30 seconds otherwise. With the old context, cold transfers still ring, for 30 seconds only.

### Removed

- The whisper path: `[ai-agent-leg]`, the whisper recordings and the `ai-whisper` folder, the `WHISPER_SOUND_DIR` setting, and the System page's "Transfer announcements folder" check. An old `WHISPER_SOUND_DIR` in `.env` is ignored. You can delete the folder and the `[ai-agent-leg]` context.

## [1.0.2] - 2026-10-27

Fixes for backups, invites and sign-in codes, the knowledge base, and test calls, left over from the
commercial launch pack's reviews.

### Fixed

- **A password-reset or email-change code works once, even if sent twice at the same moment.** The second request is told the code is wrong or used, instead of both going through.
- **Setting a password from an invite is quicker for everyone else.** The password is prepared before the link is spent, so other requests aren't held up meanwhile.
- **A document that keeps crashing the server is read again only once.** After a restart, interrupted documents are read again one at a time; one that stops the server twice is marked failed ("Reading stopped twice..."). Notes left saving by a crash show as failed with "Edit the note to try again."
- **Backups no longer refuse network drives that don't report their size.** The free-space check is skipped for a disk that says it has no size, and on a single disk only the larger of the two needs counts.
- **Only Word files are accepted as Word files.** A spreadsheet or slide deck renamed to .docx is refused again; Word files that keep their main text under an unusual name still work.
- **Reads cut short by a restart pick up again.** When Keevah starts, documents left on "Reading…" are read again, and links stuck reading are released so they can be updated straight away (a first read shows as failed, a re-read keeps its earlier pages).
- **More Word files can be added to the knowledge base.** Files whose main text isn't stored under the usual name (some tools write it elsewhere) are now accepted and read; the size and file-type checks are unchanged.
- **Saving a note no longer hangs when Gemini is down.** It gives up after 14 seconds, before the page does: a new note is kept and shown as failed, and an edit says "Couldn't save the change: try again" and keeps the old note.
- **Invite links are read exactly as sent.** A link whose person number had extra leading zeros used to work as if they weren't there; it's now refused like any other altered link.
- **An invite link works once, even if it's opened twice at the same moment.** Two people (or two tabs) setting a password from the same link can no longer both succeed; the second is told the link has been used.
- **Restoring a backup accepts a database with any file name.** The restore script puts the database back under the name DATABASE_URL gives it (or the name of the database already there), not only a `.db` file.
- **"Back up now" isn't used up by a refusal.** Pressing it while a backup is already running (or before backups are set up) gets the 409 message without starting the 10-minute wait before it can be pressed again.
- **Backups check there's room first.** If the disk beside the database or the backup folder is too full for a backup, it now stops before writing anything and says which one is short, rather than failing half way and leaving a partial file.
- **Test calls refuse "0000" too.** A trunk 0 in front of an emergency number written with zeros ("0000", "0971000") is now refused for everyone, like every other emergency number.

## [1.0.1] - 2026-10-27

The first downloadable packages (Preview) for Windows, macOS and Linux, the checks and release pipeline
behind them, and a dozen wording and display fixes found while preparing the public showcase.

### Added
- **Packages for Windows, macOS and Linux (Preview).** Each release carries `keevah-<version>-windows.zip`,
  `keevah-<version>-macos.zip` (Apple silicon) and `keevah-<version>-linux.zip` (x64), with `SHA256SUMS.txt`. They
  need no Python or Node.js. Live calls still need Linux with Asterisk.
- **The `keevah` launcher** in each package. The first run makes a data folder of the user's own (`keevah.env` with
  new keys, readable only by its owner, and the database), asks for the Gemini API key, which can stay empty, and
  for the first super admin; the password is never written down. Every run then starts the backend (and the
  telephony service on Linux), waits for the dashboard and opens it. Ctrl+C stops everything; if one part stops, so
  does the rest. `keevah setup` changes the Gemini key; `keevah --help` lists `--port`, `--data-dir`,
  `--no-browser`, `--telephony` and `--no-input`.
- `THIRD-PARTY-NOTICES.txt` in each package: the open-source software inside it, with the licence texts.
- `LOG_DIR`: where the telephony service writes its log and the call records it couldn't deliver (default `logs`,
  from the Keevah folder, as before).
- Checks on every pull request and push (backend tests; the dashboard's tests, type check, lint and build), and a
  release workflow that builds, smoke-tests and publishes the packages from a version tag and mirrors the release
  to the public showcase. `CONTRIBUTING.md` has the release steps.

### Fixed

- **Names ending in "s" no longer sound wrong.** An organisation called "Harbourline Logistics" is now "Harbourline Logistics'", not "Harbourline Logistics's", in the AI notice (including a wording an organisation wrote with `{organisation}'s`), in what the receptionist says about products and services, and in trunk alerts. It applies to `{receptionist_name}'s` too ("James'"), accepts the lookalike apostrophes (‘ ʼ ´ `) in a saved wording, and leaves a name that already ends in "'s" ("Lloyd's") as it is. The notice's character counter follows the same rule.
- **Searching for a number copied from the screen finds the call.** "Search calls" and the caller filter match "+971 50 555 0101" and "050-555-0101" against the stored "+971505550101" and "0505550101": spaces, hyphens and brackets are ignored when the text is a phone number. Word searches are unchanged.
- **"Read the call" on the Test call card looks like a link** (underlined, in the text colour), instead of plain words that seemed cut off.
- **The default AI notice reads better.** "Hello, you're through to Keeva, the AI assistant at Harbourline Logistics. This call is transcribed." Organisations on the default wording get it automatically. Each new wording is recorded in the background; until then the AI says the notice at the start of the call.
- **Usage starts when the organisation does.** The monthly list no longer shows a year of empty months for a new organisation. It begins at the month the organisation was created, or at its earliest month with calls if that is earlier.
- **A call's details include the receptionist's name** (the current one), for the dashboard.
- **The dashboard says names ending in "s" properly too:** on the test call card, the Usage page, the Knowledge page and the Clear history question ("Clear Harbourline Logistics' history?"). Reception settings show the new default AI notice.
- **The calls chart's axis reads in whole, even steps:** 0, 10, 20, 30, 40, 50, never 0, 13, 25, 38, 50, whether there are 3 calls or 1,250.
- **No more "↑ 3200% on yesterday".** When the earlier figure is under 10 (calls, minutes or seconds), or an average rests on fewer than 10 calls, the headline tiles give the plain difference instead ("↑ 32 calls on yesterday by this time"). 0 to 0 says "Same as …", and an average of no calls isn't compared at all.
- **Phone numbers are grouped and stay in one piece:** "+971 50 555 0101", "04 555 0101". A number no longer breaks across two lines on the call sheet. UAE numbers written without the "+" ("971505550101", "00971505550101") are grouped too. Extensions, other countries' numbers and callbacks written in words are shown as given.
- **A call's reason reads the same everywhere:** "Billing question" in the call sheet, the call logs, Live calls and Recent calls, as on the dashboard (not "Billing inquiry").
- **The transcript names the receptionist** ("Keeva · 0:00"), or says "Receptionist" when the organisation hasn't named one, instead of "AI receptionist".
- **The By organisation table gives the last call's time zone** ("18:11 GST"), as its Local time column does, so it can't be mistaken for the UTC used elsewhere for super admins.
- **The dashboard header fits a phone:** the date controls and Settings or New organisation take two rows at most, with 44 px tap targets (a page's back link reaches upwards, not into the title), and the group dashboard no longer scrolls sideways at 390 px.
- The backend starts on Windows again: the timed jobs' lock used a Unix-only module, so it couldn't be imported
  there. On Windows the lock file is now locked with the Windows equivalent.
- Without a Gemini API key, the telephony service starts, and calls go straight to the fallback extension; before,
  it stopped at start-up. The timed Gemini check no longer fails with an error in the log every five minutes, and
  **Check Gemini** on the System page says the key isn't set.
- Telephony switched off on purpose (the Mac and Windows packages) is no longer reported as an outage: new setting
  `TELEPHONY_ENABLED` (default `true`); when `false`, the System page and the dashboard say live calls are off on
  this computer, and no incident or alert email is opened. The transfer announcements folder isn't checked then
  either, so the super admin's dashboard no longer shows it as a thing to look at for good.
- Signing in works in the packages over plain `http://127.0.0.1`: new setting `COOKIE_SECURE` (default: follow
  `ENVIRONMENT`, as before). A package's first-run `keevah.env` sets it to `false`, because Safari may refuse
  Secure cookies on plain http; set it to `true` if you put Keevah behind HTTPS.
- The launcher's first run puts the database and the first super admin in the data folder even when the shell has
  a `DATABASE_URL` (or another setting `keevah.env` holds) set for something else. `keevah.env` now wins over the
  shell in the launcher itself, as it already did for the backend and the telephony service, whatever the case of
  the setting's name.
- On macOS and Linux, everything the packaged Keevah writes (the database, logs, recordings, documents) is readable
  only by its owner, also when `--data-dir` names a folder that already existed. Before, only a data folder Keevah
  made itself was private. The warm-transfer whisper stays readable by Asterisk, which plays it as its own user.

## [1.0.0] - 2026-10-26

The knowledge base and the commercial launch pack. This section lists everything since 0.2.0,
including what 0.9.0 (25 October) first released on master.

**Upgrading from 0.9.0 or earlier:**
- Add the new settings from `.env.example`:
  - `PUBLIC_BASE_URL`, `AI_NOTICE_DIR`, `SCHEDULER_LOCK_FILE`;
  - `BACKUP_DIR`, `BACKUP_KEEP`, `BACKUP_TIME`, `BACKUP_AGE_RECIPIENT`;
  - `KNOWLEDGE_RELEVANCE_FLOOR`.
- Give the Asterisk manager user `read = call,system`. Make sure each organisation's dialplan route answers extension `0` (`_X!` does).
- Cap the reverse proxy's request bodies at about 21 MB.
- Read knowledge sources again: press Update on URL links, re-upload documents and re-save notes.
- Summary emails no longer include the transcript unless an organisation turns it back on.
- Every call now opens with the AI notice.

### Added

The commercial launch pack: what the operator needs to sell Keevah and run it as a business.

- **Usage per organisation** (Settings → Organisation → Usage, admins): calls and call minutes for this
  month and the last 12. Each call is rounded up to the whole minute, and a call counts in the month of
  the organisation's own calendar (23:30 on 31 October there is October). The figures come from the
  hourly tally, so they don't shrink when old calls are deleted. Test calls are never counted.
- **AI cost estimate** (Settings → Platform → Usage & AI cost, super admins only): pick a month and see
  calls, minutes and an estimated AI cost for every organisation, with totals and a CSV download
  (audited). The super admin enters a rate per minute and per call, and a currency (USD to start); a
  new rate applies from the month it is saved and earlier months keep theirs. "The month it is saved" is
  the month in the latest time zone (UTC+14), so a rate saved late on the 31st (UTC) starts the next
  month rather than rewriting one that has already ended east of UTC; the page opens on that month too.
  It is an estimate, not a bill, and admins never see it.
- **Every call opens with an AI notice.** "Hello, you're through to Sarah, Acme's AI assistant. This
  call is transcribed." (without the name when none is set). It is recorded in the organisation's voice,
  played the moment the call connects while the AI starts up, can't be cut short by the caller
  speaking, and is the first line of the transcript. Admins can reword it (Reception settings → AI
  receptionist: one line, up to 240 characters, only `{receptionist_name}` and `{organisation}`, and it
  must say AI and say the call is transcribed or recorded), listen to it and reset it. **It can't be
  switched off.** If the recording is missing, the AI says the notice word for word as its first words
  instead, and System health shows "AI notice audio missing for …".
- **Summary emails can include the transcript, off by default** (Reception settings → Email
  notifications). With it off, the email has the summary, action items and message, and a "View in
  Keevah" link to the call when `PUBLIC_BASE_URL` is set.
- **Nightly encrypted backups** to a folder or mounted NAS (`BACKUP_DIR`), encrypted to an age public
  key (`BACKUP_AGE_RECIPIENT`) so the server never holds the key that opens them. Each archive holds a
  consistent copy of the database, the knowledge files, the unsaved call records and `.env`.
  `BACKUP_KEEP` (14) is a count of archives, not days: after each successful backup the oldest beyond it
  are deleted, and a failed run deletes nothing. It runs at `BACKUP_TIME` (02:30), at start-up when the
  last good one is over 26 hours old, and on demand (System → Backups → Back up now, super admins).
  Plain copies and half-written archives left by a run that was killed half way are deleted by the next
  run and at every start-up, once they haven't changed for an hour. `python -m scripts.restore_backup`
  checks an archive, prints where each part goes, and swaps it in; it refuses a destination a backup
  never has (a database that isn't a `.db` file, settings not named `.env`, the Keevah folder itself, one
  part inside another, or anything in `backend/`, `frontend/`, `telephony/`, `scripts/`, `.git/` or
  `.venv/`), leaving everything in `restore-staging/`. The README has the restore drill. New dependency
  `pyrage`.
- **Outage alerts.** Every active super admin is emailed when the telephony service, Keevah's own
  Asterisk, Gemini, the email server, an organisation's phone line or the backups stop working, and again
  when they recover, with a history of incidents (System → Alerts) and a Send test alert button. A
  problem opens after two failed checks and closes after two good ones. A check that flaps sends one
  "Down" and one "Resolved": "Resolved" waits until the check's own results have been good for 15 minutes
  in a row from the one that closed the incident (a failure starts them again, and another check
  reporting at the same moment can't release it), and failing again before then opens the same incident
  again, with no new email; after "Resolved", a new failure is a new incident with its own "Down". There
  are at most 12 alert emails an hour, none in the first two minutes after a start-up, and one reminder a
  day (09:00) while something is still open, for incidents last emailed at least 12 hours before. Open
  incidents, and these rules, survive a restart. An organisation's line is watched once both its trunk
  and route names are entered. Keevah never logs in to a customer's PBX on a timer.
- **A setup checklist for every organisation** (Settings → Organisation → Setup): phone system wiring,
  PBX connection tested, receptionist named with a voice, a department, a summary-email recipient with an
  email server, and a completed test call, plus opening hours and knowledge as optional. Admins see
  "Finish setting up Keevah: 4 of 6 done" on their dashboard until the required items are done, and can
  hide it for now in that browser.
- **Test calls.** On the Setup page an admin enters a number or extension and Keevah rings it through the
  organisation's own phone line, so they hear exactly what a caller hears. Super admins enter the
  organisation's **trunk** and **route** names (Reception settings → PBX connection); before every test
  call Keevah checks that its Asterisk sends that trunk's calls to that route, so a test can't ring
  through, or reach the receptionist of, another organisation. The card shows Ringing, Answered, Talking,
  Finished, No answer or why the call couldn't be placed. One test at a time per organisation, at most 5
  an hour, every one audited with the number dialled and again with how it ended (finished, no answer or
  failed, and why). An organisation's admin can ring extensions and UAE numbers only (not `0900`/`900`
  premium numbers); anything else needs the platform operator ("Ask the platform operator to ring this
  number."), and a super admin can ring any number. Nobody can test-call an emergency number (112, 911,
  999, 998, 997, 996, 000, also behind any dialling prefixes such as `+`, `00`, `971` or a trunk `0`). A
  test call shows a "Test" badge in Call logs (and `yes` in the export's `test_call` column), is never
  counted as usage, in the dashboard or by the Gemini outage check, and is left out of Messages to return
  and Couldn't answer. Its summary email is always sent, with the subject starting "[Test call]".
- **Invite people by email.** In Settings → Users, "Invite by email" (the default once an email server
  and `PUBLIC_BASE_URL` are set) emails a link where the person sets their own password; "Set a password"
  stays as before. The link works once and lasts 72 hours. Its token sits after `#`, so it never reaches
  a server log. Users who haven't accepted show "Invited · Resend"; if the email couldn't be sent, "Invite
  not sent · Resend". An admin setting a password, or a password reset, cancels the pending invite.
  Switching someone off cancels it too, so switching them on again within the 72 hours can't revive the
  old link (they show "Invite not sent · Resend"), and an invite can't be resent to someone switched off.
- **Clear history and Remove organisation** (Danger zone, at the foot of an organisation's Reception
  settings; super admins only). Clear history erases the organisation's calls and transcripts,
  messages to return, Couldn't answer questions, usage figures, test calls and unsaved call records,
  and keeps its settings, users, knowledge and incidents. Remove organisation erases the organisation
  and everything about it, including its users, knowledge files and notice recording, and only works
  once it is switched off. Both need the organisation's name typed, cannot be undone, and leave one line
  in the audit log. Remove also blanks the details of the organisation's earlier audit lines, keeping
  what happened, who did it, when and to what; its own `tenant.removed` line keeps its details. Copies in
  earlier nightly backups remain until the last `BACKUP_KEEP` backups have been replaced. After a clear,
  the checklist's "Test call completed" goes back to "To do".
- **A shared scheduler** runs the timed jobs (data retention, outage checks, backups, test-call
  clean-up). A lock file (`SCHEDULER_LOCK_FILE`) makes sure only one process runs them.
- New audit events: `usage.exported`, `ai_cost_rates.changed`, `tenant.ai_notice_changed`,
  `tenant.email_transcript_changed`, `tenant.wiring_changed`, `test_call.requested`,
  `test_call.finished`, `backup.run_requested`, `backup.failed`, `alert.test_sent`, `user.invited`,
  `user.invite_resent`, `user.invite_accepted`, `user.invite_failed`, `tenant.history_cleared` and
  `tenant.removed`.
- New `.env` settings, all optional: `PUBLIC_BASE_URL`, `AI_NOTICE_DIR`, `BACKUP_DIR`, `BACKUP_KEEP`,
  `BACKUP_TIME`, `BACKUP_AGE_RECIPIENT` and `SCHEDULER_LOCK_FILE`. A relative `AI_NOTICE_DIR`,
  `BACKUP_DIR` or `SCHEDULER_LOCK_FILE` is from the Keevah folder, whatever folder a process starts in.
- **A Knowledge page** (Settings → Organisation → Knowledge) where admins teach the receptionist about
  their organisation. It shows what has been read and how many questions are still unanswered.
  Super admins pick the organisation; viewers have no access.
- **Documents:** upload PDF or Word files (up to 20 MB, 50 per organisation). Each shows Ready, Read
  with gaps, Couldn't read or Reading…. Scanned PDFs aren't read.
- **URL links:** add a web page and the pages beneath it (up to 10 links, 200 pages each). `robots.txt`
  is respected, other sites are never followed, and internal or private addresses are refused. **See
  the pages** lists what was read and what wasn't; **Update** reads the link again and keeps the old
  pages if that fails.
- **Notes:** short facts typed in (up to 1,000 characters, 100 per organisation). A note wins over a
  document or page that says something different.
- **Couldn't answer:** the questions callers asked that the receptionist couldn't answer, with how
  often and how the call ended. Questions only, with numbers blanked out. Answer one with a note, or
  dismiss it.
- **Ask Keevah:** put a question to the knowledge base and see the answer with its sources.
- **The receptionist looks things up on calls.** Asked about products, services, prices, policies or
  opening times, she checks the knowledge base and answers in a sentence or two. An organisation with
  no knowledge gets the receptionist unchanged.
- **People manage their own account** (user menu → My account): name, phone number and email. Changing
  the email needs your password and, when an email server is set up, a code sent to the new address;
  other devices are signed out and the old address gets a notice. Role and organisation stay with
  administrators, who can now also change someone's email and phone.
- **Two-step sign-in** with an authenticator app and ten one-time recovery codes, set up from My
  account. Super admins can require it for admins and super admins (Settings → Sign-in security);
  anyone affected sets it up at sign-in before getting in. Administrators can reset it for someone who
  lost their phone, and `python -m scripts.reset_two_step <email>` does it from the server.
- **Forgot password?** on the sign-in page, when an email server is set up: a 6-digit code by email,
  then a new password. Every device is signed out; two-step sign-in still applies.
- **Signed-in devices by name** ("Chrome on macOS", with the address), and signing out one device.
- **Recent activity** on My account: sign-ins, failed attempts and changes to your account in plain
  words, including what an administrator changed.
- **Security notices by email** (when an email server is set up): a changed or reset password, a
  changed email address (to the old one), two-step sign-in turned on, off or reset, and new recovery
  codes, whoever made the change.
- **A new look** for the whole dashboard: a charcoal sign-panel sidebar with a yellow "you are here"
  bar, board-style tables with a near-black header strip, Fira Sans with tabular figures, light and
  dark themes (every text colour pair meets WCAG AA in both). The sign-in page carries the same panel.
- **The group dashboard** is the super admin's first screen, for any dates (Today, Yesterday, 7 days,
  30 days, or a range from the calendar, kept in the address): calls received, handled, hung up early,
  minutes on the phone and the average call, each compared with the time before; calls per hour or per
  day stacked by organisation; live calls with their organisation; a table by organisation (local
  time, open or closed, today's 24-hour strip, calls, minutes, last call); how calls ended; and
  server status with what needs fixing. `GET /api/dashboard` and `GET /api/dashboard/status` serve
  it. Each organisation has the same dashboard for itself (`/organisations/<id>`), which is client
  staff's home, with its recent calls.
- **Server status for an organisation's staff**, one switch per organisation (super admins: Settings →
  Reception settings → Organisation). They see plain states only: whether calls are being answered
  and their own AI and email problems, never addresses, ports, model names or other organisations.
- **Call history that outlives retention:** an hourly tally per organisation feeds the dashboard, so
  its numbers stay when old call records are deleted. Existing calls are counted once at start-up.
- **One Settings area** with its own menu: pick any organisation, then its reception settings and
  its users; the platform's organisations, email server, AI models and sign-in security; and My
  account. Old addresses (`/tenants`, `/users`, `/settings?tenant_id=`) redirect.
- **Call handling per organisation** (Settings → Reception settings → Call handling): how long an
  agent's phone rings on a transfer (25 s), the longest call (30 min), and the silent-caller check-in
  and hang-up (15 s, 30 s). Sent with each call; no telephony restart.
- **AI models in the app** (Settings → AI models): the Gemini live, summary and backup summary
  models, with a "Check these models" button. Applies from the next call; the `.env` values are the
  defaults. The API key stays in `.env`.
- **Password rules and sign-in lengths** (Settings → Sign-in security): minimum length (8 to 64),
  whether a character mix is required, how long a device stays signed in (7 days) and how often the
  sign-in renews (15 min). `GET /auth/password-rules` tells forms the current rules.
- **Ten voices**, five female and five male, each with Google's own description. Press play in
  Reception settings to hear a sample in that voice; samples are made once and kept in
  `data/voice_previews/`.
- **Receptionist name** (Reception settings → AI receptionist): "Acme, this is Sarah speaking."
  Letters in any language, spaces, apostrophes, hyphens and full stops, up to 40 characters.
- **Opening hours and time zone** per organisation (Reception settings → Opening hours). Outside
  opening hours the receptionist doesn't transfer: it takes a message and tells the caller when the
  office reopens. The AI is told the local date and time on every call. No hours set means always
  open, as before; the time zone starts as UTC.
- **Times in the organisation's time zone** on the overview, call logs, call details, live calls and
  the audit log, labelled with the zone's short name (GST, BST). "Calls today" starts at the
  organisation's midnight, and call-log and audit-log date filters mean its calendar days. Super
  admins see every organisation, so they stay on UTC. `GET /auth/me` returns `time_zone`.
- **Data retention** per organisation (Reception settings → Data retention): keep call history
  forever (the default) or for 30 days to 7 years (the API accepts 7 to 3650 days). An hourly job in
  the backend deletes older calls with their transcripts and summaries, 500 at a time so calls
  finishing meanwhile can still be saved, and records each deletion in the audit log ("Deleted old
  calls", by System). The audit log itself is kept. Saving a shorter period shows a warning first.
- New dependency `tzdata`, for time zones on systems without a zone database (such as Windows).
- **Email server in Settings.** Super admins set the mail server once, for every organisation,
  and send themselves a test email. Until one is saved, the `SMTP_*` values in `.env` are used.
- **Failed call-summary emails are no longer silent.** Each one, including "no email server is set
  up", is recorded in the organisation's audit log ("Couldn't email a call summary", with the
  reason), and System health has a "Call summary emails (24 h)" check.
- **Test the PBX connection before saving.** "Test connection" tries what's typed in the form; the
  saved settings are used when nothing has changed.
- **Long calls survive Gemini closing the connection.** Gemini Live ends every connection after about
  ten minutes, and connections drop; either used to send the caller to the fallback extension mid-
  conversation. The call now continues on a new connection that resumes the same conversation (up to
  six times per call), without greeting the caller again.
- **A busy Gemini at call start is tried again** (three attempts within 10 seconds) while the caller
  hears ringback instead of silence.
- **Press 0 for a person.** Callers can press 0 at any time to ring the fallback extension; during
  opening hours the AI mentions it when it can't help. Needs DTMF sent as RFC 4733 by the trunk.
- **Silent callers.** After 15 seconds of silence the AI asks whether the caller is still there; after
  30 more it says goodbye and ends the call.
- **Why each call ended** is stored with the call (`end_reason`) and shown in the call details ("How
  it ended"). System health has an "AI problems (24 h)" check counting calls that couldn't reach
  the AI or lost it.
- **Whether calls are being answered, beside the dashboard's title**: "Calls are being answered", "N
  things to look at" or "Calls aren't being answered", leading to server status. When telephony is
  down, a red strip across the top says so and where callers are going.
- **A trend line in each headline tile**, across the same hours or days as the chart. Who is on the
  line now moved from the tiles to the top of Live calls ("3 on the line now · 1 wrapping up").
- **Busiest times** (two dates or more): calls an hour by weekday and hour, on each organisation's own
  clock, with a sentence naming the busiest hours and a table of the same numbers.
- **What callers wanted**: the reasons the receptionist recorded, ranked, with counts and shares.
- **Put through to staff, by department**: transfers by department name; an extension no longer in
  the list shows as "ext 1001".
- **Messages to return** on an organisation's dashboard: the newest five messages nobody has rung
  back yet, with the number to ring, and "Mark as returned" for admins (undo it from the call's
  page). `GET /api/call-logs/messages`, `POST` and `DELETE /api/call-logs/{id}/returned`; both
  changes are audited.
- **The table by organisation sorts** on any number, and has two new columns: **After hours** (calls
  that came in while the organisation was closed; "—" when it has no opening hours) and **Messages**.
- **Hide an organisation in the chart** by pressing its name in the legend; colours stay put.
- The dashboard says how long ago its numbers were updated ("updated 12 s ago").

- **Upgrade note (knowledge base):** sources read before the 768-number search aren't searched until
  they are read again. Press **Update** on each URL link, upload each document again and save each note
  again. Until then, calls for that organisation get no knowledge tool. Search now uses separate task
  types for passages and questions; the relevance cutoff is `KNOWLEDGE_RELEVANCE_FLOOR` (default 0.64).
- `KEEVAH_ENV_FILE` chooses the settings file (default `.env`; empty for none). Secret settings are
  never printed, and the tests never read a developer's `.env`.

### Changed
- **Summary emails no longer include the transcript, for every organisation, existing ones too.** The
  email now carries the summary, action items and message, with a "View in Keevah" link to the call when
  `PUBLIC_BASE_URL` is set. To switch the transcript back on for an organisation, an admin (or a super
  admin) ticks **Include the transcript in summary emails** in Settings → Reception settings → Email
  notifications. The whole conversation is always in Call logs.
- **Every call now opens with the AI notice**, for every organisation, as described above. Callers
  hear a few seconds of recorded speech before the receptionist's own greeting, and the notice is the
  first line of each transcript. Nothing needs to be set up: an organisation without its own wording
  uses the standard one. Recordings are made in the background after the upgrade (at start-up, then
  hourly), and a call that comes before its recording is ready has the AI say the notice instead.
- **A new manager permission.** Keevah's own Asterisk manager user needs `read = call,system`
  (it was `call`), so Keevah can read each trunk's settings and state for test calls and line alerts.
  Without it a test call stops with "Keevah's Asterisk wouldn't show the trunk's settings" and line alerts
  stay quiet. Update `/etc/asterisk/manager.conf` from `asterisk/manager.conf.example` and run
  `asterisk -rx "manager reload"`.
- **Upgrading.** Install the new dependency (`pip install -r requirements.txt` adds `pyrage`) and restart
  the backend and the telephony service; new columns and tables are added at start-up. Nothing is
  backed up until `BACKUP_DIR` and `BACKUP_AGE_RECIPIENT` are both set; in production the System page and
  an alert say "Backups aren't set up" until then. Test calls and line alerts wait until a super admin has
  entered an organisation's trunk and route names. Start-up is never refused because of any of this.
- `POST /api/users` takes `invite: true` instead of a password. The call-log API gains `is_test`, and the
  call-log CSV export a `test_call` column (`yes` or empty).
- The `.env` setting `PUBLIC_BASE_URL` makes links in emails and alerts; empty means no links, and invites
  by email are not offered.
- `POST /auth/login` now answers with a `status`: `signed_in`, `two_step_required` or
  `two_step_setup_required`. Saving the sign-in security policy needs the new
  `require_two_step_for_admins` field. My account's endpoints moved to their own module; their
  addresses are unchanged.
- The System page is now **System health** only; its sign-in security and email settings moved to
  Settings. The overview's stat tiles became the organisation's board band.
- New passwords are checked against the live rules by the API (a 422 on the password field), not by
  fixed request validation.
- **Production refuses the example secrets.** With `ENVIRONMENT=production` the backend won't start
  while `JWT_SECRET_KEY`, `INTERNAL_API_SECRET`, `ASTERISK_AMI_SECRET` or `SMTP_PASSWORD` still start
  with `change-me`, or `SUPER_ADMIN_PASSWORD` is the one published in `.env.example`; development logs
  a warning. `DB_ENCRYPT_KEY` must be a valid Fernet key in every environment, so a bad key fails at
  start-up instead of on the first encrypted value.
- The overview's recent calls and the live-call dialog showed the viewer's browser time while every
  other page showed UTC. All pages now use the organisation's time. Call-summary emails do too.
- **Email notifications** (Reception settings): each organisation chooses its own recipient and which
  calls to email, and sends a test to that address. Summaries only ever go to the organisation's own
  recipient. The per-organisation email server fields are gone from the API and the dashboard; their
  database columns are kept, unused.
- **A telephony crash mid-call no longer hangs up on the caller.** The dialplan runs AudioSocket
  inside `TryExec` and then asks the telephony service (`agi://…/ended`) whether the AI ended the call
  on purpose; with no answer the caller goes to the fallback extension. **Upgrading:** copy the new
  lines from `asterisk/extensions.conf.example` into each `[from-<tenant>]` context. On shutdown the
  service now keeps answering that question until its calls have finished.

### Fixed
- **CSV exports and spreadsheet formulas, behind spaces.** A cell that starts with spaces and then `=`,
  `+`, `-` or `@`, or with their full-width forms (`＝＋－＠`), is now neutralised like one that starts with
  them.
- **Knowledge base, after review:**
  - Uploads must really be a PDF or Word file; a Word file that unpacks past 150 MB, 30 MB outside
    pictures or 2,000 parts is refused ("This document is too large to read.").
  - The same URL link can't be added twice. A start link that redirects is read on the final site, within
    the path given or the path it redirected to. Menu, footer and social links aren't counted as skipped;
    the status line sums up skips by reason ("Read 31 pages · 2 skipped (PDF links)"); a page with no
    text says so. An update that finds no text keeps the pages read before. Each connection goes to the
    address that was checked, closing a DNS-rebinding gap.
  - On calls, passages are up to 4,000 characters, Arabic and other non-Latin questions are recorded in
    Couldn't answer, and without a Sales department callers are told they can press 0 for a colleague.
    The Knowledge page's copy follows the organisation's departments.
  - Ask Keevah answers within 14 seconds or says "Couldn't get an answer: try again."
  - Either deploy order is safe, backend or telephony first.
  - Production needs `ENVIRONMENT=production` (it hides `/docs` and `/openapi.json`); the proxy should
    cap bodies at about 21 MB.
- **The dashboard scrolled sideways on a laptop screen.** The chart's hidden table took the width of
  the page, and a wide table by organisation pushed the page out. The page now fits, and the table
  scrolls inside its own box when it must.
- **Voice samples all sounded alike.** Each sample was generated in the default voice, and a sample
  that failed was saved as a chime and served from then on. Samples now use their own voice, failures
  aren't saved, and previews are limited to 10 a minute per address.

## [0.9.0] - 2026-10-25

**The group dashboard and reception settings.** Its changes are listed in full under 1.0.0 above. In short:
- **The dashboard:** one dashboard for the whole group and for each organisation, with:
  - headline numbers with sparklines, a calls chart and how calls ended;
  - busiest times, what callers wanted, and transfers by department;
  - messages to return, and a sortable table of organisations;
  - server status, with a per-organisation switch;
  - dates kept in the address.
- **Settings, all in one area:** opening hours and time zone per organisation; data retention; call timings; AI models; password and sign-in rules; the email server, with per-organisation recipients.
- **Your account:** two-step sign-in, password reset by email, signed-in devices and activity.
- **Calls:**
  - callers can press 0 for a person;
  - a silent caller is checked on;
  - long calls survive Gemini closing the connection;
  - a busy Gemini is tried again with ringback;
  - every call says how it ended;
  - an hourly call tally survives data retention.

## [0.2.0] - 2026-10-23

The product is renamed from NextGen Receptionist to Keevah. The admin dashboard is rebuilt as a
React app with a new layout, light and dark themes, and fixes for the UI gaps found in review. Call
handling (Asterisk, telephony service, Gemini Live, warm transfer, the `/internal` API) is unchanged
apart from one new receptionist rule (see Fixed).

### Added
- **New dashboard** in `frontend/`: React 19 + Vite + TypeScript, shadcn/ui on Tailwind CSS v4,
  TanStack Query, React Router, react-hook-form + zod. FastAPI serves the build from
  `frontend/dist` on the same origin, so sign-in cookies, CSRF and the live call stream work as before.
- **Light and dark themes** that follow the operating system, with a Light / Dark / System menu.
  Every colour pair meets WCAG 2.2 AA contrast in both themes, enforced by a test.
- **Layout:** collapsible sidebar (icon rail on desktop, slide-over on phones, Ctrl/⌘+B),
  header with organisation name, theme menu and account menu, skip-to-content link, and focus moved
  to the page on navigation.
- **Overview:** stat tiles, live calls with status and elapsed time (click for details), and recent
  calls that open the call's details.
- **Call logs:** filters kept in the URL (shareable and bookmarkable), removable filter chips,
  Clear all, and a call detail side panel with its own link (`/call-logs/<id>`) that survives a reload.
- **Users:** search, role and status filters, sortable columns, reactivating deactivated users, a
  live password-rule checklist, and styled confirmation before deactivating.
- **Organisations:** search, status filter, sortable columns; the create form suggests the subdomain.
- **Reception settings:** section navigation, a save bar that appears with unsaved changes, a warning
  before leaving with unsaved changes, per-field and per-department errors, persona character counter,
  and "Test saved connection" that explains it tests the last saved values.
- Network errors, timeouts and expired sessions are handled on every request: one shared session
  refresh, then a return to sign-in that keeps the page address and filters.
- `GET /auth/me` now returns `tenant_name` (typed `MeResponse`), so every role can see its organisation.
- Frontend test suite (Vitest + Testing Library + MSW) and a build check that fails on an inline
  script or a JavaScript budget overrun (200 KB gzip first load, 80 KB per page).
- `CHANGELOG.md`.
- **Audit log** (`/audit`, `GET /api/audit-events`): sign-ins, failed and blocked sign-ins, sign-outs,
  password changes, user changes (with before/after values), password resets, (de)activations,
  call-log exports, organisation changes and connection tests, and security-policy changes, each
  with who, when, from which address and the outcome. New passwords are noted as changed, never
  with their value; persona edits are noted without copying the text. Admins see their own organisation's events, super admins see everything. Events can't be
  edited or deleted (the ORM refuses), and anything that looks like a secret is dropped from details.
- **Per-account sign-in lockout.** After 10 wrong passwords for one account within 15 minutes, that
  account is locked until the failures age out, whatever address the attempts come from. Unknown
  emails lock the same way, so the answer never reveals which accounts exist. A successful sign-in
  resets the count. Super admins can change both numbers on the System page.
- **My account** (`/account`, user menu): change your own password (needs the current one; other
  devices are signed out, this one stays signed in), see your signed-in devices, and sign out the
  others. Admins can no longer change their own password from Users without the current password.
- **System page** for super admins (`/system`): version, environment, models, and live health checks
  (database, disk space, telephony service, unsaved call records waiting for replay, the transfer
  announcements folder, calls in progress). Gemini and the local Asterisk manager are checked on
  request only. The telephony check is a real FastAGI exchange (`agi://…/health`), not a port scan,
  so it never creates a call or a log entry. New tables `audit_events` and `system_settings` are
  created automatically at start-up.

### Changed
- **Renamed to Keevah:** dashboard, page titles, API docs title, package names (`keevah`,
  `keevah-dashboard`) and the example names for new installs: database file `keevah.db`, AMI user
  `keevah`, Linux user `keevah`, `keevah-backend` / `keevah-telephony` systemd units, `/opt/keevah`.
  **Upgrading:** if your `.env` doesn't set `DATABASE_URL`, set it to `sqlite:///./nextgen.db` (or
  rename the file to `keevah.db`) before starting, or the app opens a new, empty database. Existing
  `.env`, `manager.conf` and systemd files keep working as they are.
- Content-Security-Policy: scripts from the dashboard's own origin only (the Tailwind CDN is gone),
  plus `object-src 'none'` and `font-src 'self'`.
- `scripts/run.sh` and `scripts/run.ps1` build the dashboard when it's missing or out of date
  (`SKIP_FRONTEND_BUILD=1` to skip). Node.js 20.19+ is needed at build time only.
- Dashboard pages are served by the SPA; unknown `/api`, `/auth` and `/internal` paths still return
  JSON 404s, and a missing build returns a clear 503.
- `tests/test_pages.py` became `tests/test_dashboard_api.py` (API checks only); new `tests/test_spa.py`.
- **More conversational receptionist.** It used to ask for name, company and reason in one breath.
  It now lets the caller explain first, asks one question at a time, doesn't re-ask what the caller
  already said, asks for the name when it's needed (the company only when it matters), and
  acknowledges answers. `collect_caller_info` no longer requires a name or reason, so details are
  recorded as they come. If a caller asks, it says honestly that it is an AI assistant.
- `build_system_instruction` takes an optional `receptionist_name` ("Demo Company, this is Sarah
  speaking"); only a short plain name is accepted, in any script. `synthesize_announcement` takes an
  optional `voice` so the transfer whisper can use the receptionist's voice.

### Fixed
- The receptionist no longer switches language on a noisy line. Unclear audio was misheard as
  Spanish or Hindi and the AI answered in that language; it now speaks English (unless the
  organisation's own instructions say otherwise), asks the caller to repeat when it can't make them
  out, and switches only when the caller clearly speaks another language or asks to.
- **Clearer voice.** Call audio was resampled with `audioop.ratecv`, which has no filter: the 4-12 kHz
  part of the AI's voice (2-7% of its energy) folded back into the phone band as a harsh edge on "s"
  sounds, upsampled audio was muffled, and a sample split across two chunks lost a byte. A filtered
  polyphase resampler (`telephony/audio.py`, about 4 ms delay) now does every conversion: caller to
  Gemini, Gemini to caller, the transfer whisper and the headset test tool. `numpy` is a new dependency.
- **Background-noise reduction on callers' audio** (`telephony/noise.py`), on by default with a per-
  organisation switch in Reception settings. Steady noise (air conditioning, line hiss) is turned
  down by up to 12 dB before Gemini hears it; speech passes, after 0.5 s of listening so a caller who
  talks straight away isn't learnt as noise. Measured with Gemini on a hissy line as loud as the
  voice: key words heard went from 0% to about 47% on average (6 tries each), and Gemini stopped
  answering in other languages mid-sentence; no change on moderate noise. Adds 16 ms of delay.
- **The 200 requests/minute limit now applies** to `/api` and `/auth`, per client address. slowapi's
  middleware looks routes up in `app.routes`, where FastAPI keeps included routers as nested objects,
  so it never found one and let every request through. A small path-based middleware replaces it.
  `/internal` (telephony) and the dashboard's own files are never limited.

### Removed
- Jinja2 templates (`backend/templates/`), `backend/web.py`, `static/` and the `jinja2` dependency.
- Server-rendered page routes and the page-only `LoginRedirect` / `PageForbidden` handling.

### Known issues (to fix next)
- Backend and security items from the 2026-10-23 review: database migrations, rejecting placeholder
  secrets, Gemini session resumption and more. See `docs/admin-and-settings.md` for the settings and
  administration gaps still open (retention, time zones, two-step sign-in, organisation changes in
  the audit log).

## [0.1.0] - 2026-10-23

First release: AI receptionist for Grandstream UCM and Yeastar S-Series PBXs with Gemini Live,
warm transfer, encrypted call logs and a multi-tenant Jinja dashboard.
