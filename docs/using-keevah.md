# Using Keevah day to day

How to use Keevah's dashboard for everyday work: returning messages, reading calls, taking a live call, and looking
after your own account. It is written for receptionists and staff. Setting Keevah up is in the other manual,
"Administration and settings".

Keevah's AI receptionist answers your organisation's calls. It puts callers through to staff and takes messages, and
every call it handles is kept in Call logs, usually with a summary. Some messages on screen call the receptionist
Keeva.

**What you see depends on your role.** Your organisation's Owners and Admins choose each person's role, and any extra
access, on their entry under Settings → Members. The roles themselves are set up under Settings → Roles & permissions.
If a page or a button in this guide isn't there for you, your role doesn't include it: ask an Owner or Admin. The
built-in roles start like this:

| Role | What it includes |
|---|---|
| Owner, Admin | Everything in the organisation (only Owners manage other Owners). |
| Manager | The dashboard, call logs and transcripts (with export), marking messages returned, live calls, blocking numbers, reports, and the staff directory, departments, opening hours and knowledge. |
| Receptionist | The dashboard, call logs and transcripts, marking messages returned, taking a live call or sending it to the fallback, and blocking numbers. No export and no reports. |
| Staff | The dashboard, call logs and transcripts, and marking messages returned. Export is off unless an administrator switches it on. |

Someone can also be limited to some departments. They see only those departments' calls, and Call logs says so:
"You see calls for Sales only. Calls with no department aren't shown." Someone limited to some departments also can't
open the departments or opening hours pages, even as a Manager, nor the staff directory unless it was given to them
as their own extra access.

Someone whose **Can export call logs** switch is off (on their entry under Settings → Members) can't export call logs,
download reports or schedule report emails, whatever their role says; Managers included.

**Where things are.** On a computer, the menu on the left has **Overview** (your organisation's dashboard), **Call
logs**, **Appointments** and **Reports**, then **Settings**, **Audit log** and **About Keevah** (see "Ask for help"),
each only if your role includes it. The round button with your initials at the top right (on a wide screen it shows
your name too) opens **My account** and **Sign out**. On a phone, a bar along the bottom has **Dashboard**, **Calls**,
**Messages** and **More**; **More** lists the other pages you can use.

## The dashboard and its numbers

The dashboard (**Overview** in the menu, **Dashboard** on a phone) shows how your organisation's calls went on the
dates you choose. It needs "View the dashboard", which every built-in role has. Its title is your organisation's
name, with the dates under it and when the numbers were last updated.

Above the numbers, a computer shows today at a glance: who answers (the receptionist's name and voice), the local
time, **Open** (until when) or **Closed** (when it reopens), or **Always open** when no opening hours are set, and
today's hours as a strip. A phone shows one line with **Open** or **Closed** and today's strip; press it for the rest.
Live calls and Messages to return have sections of their own in this manual. Super admins open Keevah on the **Group
dashboard**, the same numbers for every organisation together.

### Choosing the dates

- **On a computer:** press **Today**, **Yesterday**, **7 days** or **30 days**, or **Dates** to choose your own:
  click the first day and then the last (or type them under **From** and **To**), and press **Show**.
- **On a phone:** the period menu at the top has the same choices, and **Dates…** for your own.

You can choose up to 366 days, none in the future. The days and hours are your organisation's own, in its time
zone.

### The headline numbers

The five numbers at the top count the calls in the dates you chose. Test calls and blocked calls aren't counted.

| Number | What it counts |
|---|---|
| Calls received | Every call that reached the receptionist. |
| Handled by the receptionist | Calls she dealt with: answered and done, put through to staff, or a message taken. The note gives it as a share of all calls. |
| Hung up early | Calls where the caller said nothing: they hung up straight away, or stayed silent until Keevah ended the call. |
| Minutes on the phone | The total length of the calls. |
| Average call | The average length of a call, in minutes and seconds. |

Under each number, a line compares it with the same number of days just before, for example "↑ 18% on the 7 days
before" for dates that ended before today. When the dates include today, the last of the days before is counted only
up to the same hour, and the line says so: "on yesterday by this time", or "on the 7 days before by this time". When
there were fewer than 10 before, it gives the plain difference instead of a percentage, such as "↑ 3 calls on
yesterday by this time". "Same as …" means no change. The average call has no comparison when either period had no
calls, and gives the plain difference in seconds when there were fewer than 10 calls before. On a phone the numbers
are smaller: no share of calls under Handled, and no trend lines.

**Recent calls**, lower down, is different: it lists the last 20 calls whatever the dates, test calls (marked
**Test**) and blocked calls included.

**Calls per hour** (for one day) or **Calls per day** (for several) draws the calls over the dates; **Show as a
table** gives the same figures as a table.

### Put through, and how calls ended

- **How calls ended** splits the calls into **Answered and done** (the receptionist dealt with the caller herself;
  a caller who spoke and then hung up without being put through or leaving a message counts here too), **Put
  through to staff**, **Message taken** and **Hung up early**. Its **Put through to staff** counts every call put
  through to someone, including calls sent to the fallback extension, calls staff took from the dashboard, and staff
  dialling out through Keevah.
- The **Put through to staff** list (a tab, when there is also Put through to people) shows the departments calls were
  put through to, with how many each, so it can count fewer: calls staff took from the dashboard and staff dialling
  out aren't in it, and a call to an extension no department has shows as its number ("ext 100"). When anyone was put
  through by name, a second tab, **Put through to people**, lists them by person (up to ten rows, the quietest people
  together on the last). A call put through to a person counts under their department too. Both count from each
  call's own record, so renaming or moving someone later doesn't change past figures.

### What callers wanted and the busiest times

- **What callers wanted** lists the reasons callers called about, most first, with how many calls each; **Something
  else** and **No reason recorded** come last.
- **Busiest times**, shown when you choose two days or more, shades each hour of each day of the week by how many
  calls it had on average, with a sentence naming the busiest. **Show as a table** gives the numbers.
- **Recent calls** lists the last 20 calls, whatever the dates; select one to open it, or **All calls** for Call
  logs.

### Who sees which numbers

Someone limited to some departments sees numbers worked out from their own departments' calls only. The numbers
everyone else sees come from a count Keevah keeps as calls arrive, so they don't change when old calls are deleted
under data retention. If a super admin has switched it on for your organisation, the dashboard also shows the server's
status in plain words, but not to someone limited to some departments.

## Answering and returning messages

When the receptionist can't put a caller through, she offers to take a message. Each message waits in **Messages to
return** until someone rings the caller back and marks it returned. Test calls are never listed.

### Where messages wait

- **Overview** has a **Messages to return** card with the newest five and how many are waiting. Each message shows who
  called (their name, or their number), their company, when they called, the first line of their message, and the
  number to ring.
- **All messages**, at the top of the card, opens Call logs showing every call with the outcome **Message taken**,
  returned or not.
- On a phone, the **Messages** tab shows how many are waiting and lists every message still to return, newest first.
  **Load more** at the foot shows the next ones.

### Returning a message

1. Select the caller's name to open the call. Read **Message left** and the **AI summary**.
2. Ring the caller back. The number shown is the one they asked to be called on, or else the one they rang from. On a
   phone, tap it to ring.
3. When you've spoken to them, mark the message returned. It leaves the list of messages to return. What you see
   depends on where you do it:
   - **In an open call, on a computer:** **Mark as returned** turns into **Returned ✓**, with **Undo** beside it.
   - **On the dashboard's Messages to return card:** press **Mark as returned** and the message fades out of the card.
   - **On a phone, in the Messages tab or an open call:** **Mark as returned** in the Messages tab, or **Mark returned**
     along the bottom of an open call, shows "Marked as returned" for a moment with **Undo**.

On a phone, in the **Messages** tab and in the **Calls** list, you can also swipe a message to the left for **Call
back** and **Mark returned**, or use the menu button at the end of its row. Swiping doesn't work on the dashboard's card.
An open call on a phone has **Call back** and **Mark returned** along the bottom of the screen.

### Putting a message back

Open the call. On a computer, a returned message shows **Returned ✓**: press **Undo** beside it to put the message back
in the list. On a phone, press **Mark as waiting** along the bottom of the call. Straight after marking it on a phone,
**Undo** in the "Marked as returned" note does the same.

### Who can mark messages

Marking needs "Mark messages as returned". Owners, Admins, Managers, Receptionists and Staff have it. Without it you
see the messages but not the button. Each change is recorded in the audit log.

## Reading the call logs

**Call logs** lists every call the receptionist handled, newest first: when it started, the caller, the outcome, who it
was put through to and how long it lasted. Times are in your organisation's time zone; the line under the page title
names it.

### Finding a call

1. Type in **Search calls**: a caller's name, their company, a reference, or what they called about.
2. Choose an **Outcome**, if you want one kind of call.
3. Set the **From** and **To** dates.
4. **More filters** adds **Caller number**, **Caller name**, **Company**, **Reference** and **Language**, and boxes to
   show only calls where the caller asked for the receptionist's instructions, return calls, calls that needed
   attention, or calls that look like spam.

Each filter in use shows as a chip under the filters. Remove one with its cross, or all of them with **Clear all**. On
a phone, the search box is at the top and **Filter** opens the other filters; **Show calls** closes them.

### What the outcomes and marks mean

| On the call | Meaning |
|---|---|
| Completed | Handled by the AI receptionist. |
| Transferred | Put through to staff. |
| Message taken | The caller left a message. |
| Abandoned | The caller said nothing: they hung up straight away, or stayed silent until Keevah ended the call. |
| Blocked | The number is on a blocklist, so the call was turned away before the AI answered. |
| Needs attention | The caller seemed frustrated or stuck: they asked for a person, repeated themselves, or were unhappy. |
| Likely spam | The caller said nothing, or the same number kept making very short calls or rang many times. |
| Asked for instructions | The caller tried to get the receptionist to read out its instructions or settings, or to ignore its rules. |
| Test | A test call. |
| Spoken in Arabic (and so on) | The call wasn't in English only. |

### Reading a call

Select a call to open it. On a computer it opens beside the list; on a phone it fills the screen. It shows:

- The caller's name ("Unknown caller" when they gave none), their company and number, and the outcome.
- The details: **Started**, **Duration**, **Reference**, **Reason**, **Transferred to** and **Callback number**, and,
  when there's something to say, **Transfer** (each try at putting the caller through), **How it ended**, **Why it
  needed attention**, **Likely spam**, **Return call**, **Caller ID received** and **Staff**.
- **AI summary** and **Action items**.
- **Message left**, when the caller left one.
- **Appointments** booked, moved or cancelled on the call, if you can see appointments.
- **Transcript**: everything said, each line marked with the receptionist's name or **Caller**, and the time into the
  call. On a phone, tap **Transcript** to open it.

If your access doesn't include transcripts, the call says "Transcripts are hidden for you. Ask an admin if you need
them."

Along the top of a call are **Copy link**, which copies the call's address for a colleague who can also see calls, and,
depending on your role, **Resend summary email**, **Email to a member**, **Block this number** and **Mark as
returned**. Close the call with its cross or the Esc key to go back to the list, with your filters as they were.

### Exporting calls

With "Export call logs", **Export CSV** at the top of Call logs downloads the calls that match your filters as a
spreadsheet. Owners and Admins have it. Managers have it unless their **Can export call logs** switch is off; Staff
only when an Owner or Admin switches it on for them. Receptionists don't.

## Taking over a live call

While the receptionist is on a call, you can take the caller yourself on your own phone, or send them to your
organisation's fallback extension. Both need your organisation to allow it: an Owner, Admin or Manager (unless
they're limited to some departments) ticks "Let staff send live calls to the fallback" under Settings → Departments.
While it's off, the buttons don't appear.

- **Take call** needs "Take a call to their own phone", and **Send to fallback** needs "Send a call to the fallback".
  Owners, Admins, Managers and Receptionists have both. Staff don't.
- **Send to fallback** shows only when your organisation has a fallback extension.

### The Reception page

**Reception** (in the sidebar, under Reception) is the page to work from when you answer for the organisation. A
receptionist lands on it when they sign in; anyone else can switch between **Reception** and **Dashboard** with the
buttons at the top, and Keevah remembers the one they used last.

- **Live calls** come first, across the full width. Each call shows a large clock: how long the caller has been
  **Waiting** for a person to answer a transfer, or, for a call Keeva is still handling, how long it has been **On the
  call**. A waiting caller turns amber after 30 seconds and red after 60 ("Waiting a long time"). An organisation can
  change both times under Settings → Call timing.
- The list is in the order to look at it: calls that **Need attention** first, then the longest wait, then the rest in
  the order they rang.
- Each call has **Take call**, **Send to fallback**, **Send to…**, **Block number** and **Details**.
  **Send to…** lists the organisation's departments and the people on its staff list: pick one, and their extension
  rings while the caller holds; the caller is put through once someone answers, otherwise Keeva takes a message. It
  only offers where Send to fallback is on (Settings → Departments) and only to people who may take over calls.
  **Block number** puts the caller on the block list (Settings → Blocked numbers) so later calls from it are stopped; the
  call in progress carries on. Staff extensions and saved contacts are never blocked.
- Under the caller's name the card says what Keevah already knows: **Saved as** a contact's name, **Called 3 times this
  week** and **1 message not returned**. Anyone who can't read the call log sees the contact's name only.
- **Keyboard shortcuts**, while you aren't typing: **T** takes the call at the top, **F** sends it to the fallback and
  **?** lists them. A shortcut only ever acts on the top call.
- **Hung up recently** lists callers who hung up early in the last hour and haven't been dealt with (likely spam and
  test calls are left out). **Call back** rings them from your phone or softphone; **Mark as handled** takes them off the
  list. It is there for people who may read the call log.
- **Messages to return** and, when appointments are on, **Today's appointments** are underneath.
- **Big screen** (at the top) fills the window with the live calls and how long each caller has waited, in large type,
  for a monitor or TV at the front desk. It shows no caller names or numbers unless someone ticks **Show caller names**
  (remembered in that browser). Close it with the button or Escape.

**Alerts.** Under My account → Live call alerts, each person chooses, for this browser: a soft chime for a new call
and a different one for a call that needs attention (on by default for receptionists, off for everyone else); a
browser notification while Keevah is in the background, which opens the call when clicked (it asks your browser's
permission); the number of live calls in the tab, such as "(2) Live calls · Keevah", with a dot on the tab's icon; and
quiet hours with no sound. The chime is also silent while you are on a call you took. These work on every page, not
only Reception.

### Seeing calls in progress

- **On a computer:** **Overview** has a **Live calls** card. Each call shows the caller, why they're calling and how long
  they've been on. A caller who seems frustrated or stuck is marked **Needs attention** in red, with the reason. Select
  a call to open it. An open call shows what the receptionist has found out so far, such as **Caller number**,
  **Company**, **Reason for calling** and **Transfer target**, with the **Take call** and **Send to fallback** buttons.
- **On a phone:** while anyone is on the line, a strip above the bottom bar says "1 on the line now" (or however many)
  on every page. Tap it to open **On the line now**: a card for each call, with the caller, why they're calling, how
  long they've been on, the call's status and its department, and the **Take call** and **Send to fallback** buttons.

### Take the call to your own phone

1. On a computer, open the call; on a phone, tap the strip and find the call's card. Press **Take call** (it shows
   your extension, for example **Take call (ext 204)**).
2. The receptionist tells the caller she's putting them through, and your phone rings. The button says **Ringing your
   phone (ext 204)…**.
3. Answer your phone. "The caller is through to you on extension 204" confirms it.

If you don't answer, the receptionist goes back to the caller and offers to take a message.

If Keevah doesn't have your extension yet, it asks for it first: type it under **Your extension** (digits only, like
204) and press **Save and take call**. It's kept under My account → Your extension for next time. On a phone, the strip
at the bottom also has a **Take** button that rings your phone straight away, once your extension is saved.

### Send the call to the fallback extension

1. On a computer, open the call; on a phone, tap the strip and find the call's card. Press **Send to fallback** (for
   example **Send to fallback (ext 100)**).
2. Confirm with **Send to 100**, or press **Keep with Keeva** to leave the call as it is.
3. The receptionist tells the caller she's putting them through, and the extension rings. The caller is connected once
   someone answers. If nobody does, the receptionist comes back and offers to take a message.

### Bring someone into the call

While Keeva is still on a call, you can add a colleague, a department or, where you're allowed, an outside number, so everyone talks together. Your Owner or Admin must have turned on **Meetings** (Settings → Receptionist). If it's off, the button doesn't appear.

1. Open the call and press **Add someone**. Choose **Colleague**, **Department** or **Outside number**. Outside numbers need "Add outside numbers to meetings", and are for UAE numbers only.
2. Your own phone rings first. Answer it, and you're in the call with the caller.
3. Then the person you chose is rung. They're asked first, and told who is calling, before they're put in. A voicemail or a phone menu doesn't count as an answer. If they don't answer, or say no, you're told, and Keeva stays with the caller.

The call card now says **Meeting**, with how many people are in it. Use **Drop** on a person to remove them, **Leave** to go while the others carry on, or **End meeting** to finish it for everyone. A meeting ends by itself when one person is left. Add someone again at any time, up to the most the meeting can hold.

After the call, it shows in Call logs as a **Meeting**. Choose **Meetings** under the filters to see only these.

#### Have Keeva take notes

Keeva can join the meeting and take notes. Switch **Take notes** on from the meeting card, or tick **Take notes** when you add someone to a call. You can switch it off again from the card.

- **Everyone is told.** Keeva always plays a short notice that she, an AI assistant, is taking notes when she joins the room. Anyone who joins while notes are on also hears it before they enter. If the notice isn't ready yet, Keeva doesn't join, you see "Keeva couldn't join. The meeting carries on.", and the meeting goes on without notes.
- **Ask her by name.** Keeva is quiet unless someone says her name. Then she can add a colleague or a department, say who is here, or stop taking notes. She won't give opinions or join the conversation.
- **When the notes stop.** Keeva leaves when someone asks her to stop, at the longest time your admin has set under Settings → Receptionist → Meetings, or when the meeting ends. The meeting carries on after she goes. The time limit applies each time notes are switched on, so switching them off and on again starts a new limit.
- **What is kept.** What the room said is used to write the summary and the action items, and it is saved in the call's transcript as the caller's side. The summary and action items are in Call logs, with who was there, when Keeva took notes and why she stopped.
- **The email.** The notes are emailed to the person who asked for the meeting, and to nobody else, and only if your email server is set up to use encryption. The email has the summary, the action items, who joined and left, and how long the meeting was. It says who asked for the notes ("Asked for by …"), and warns when Keeva's notes ended early (at the time limit or because of a fault), so the end of the meeting may not be covered. If you're a member of Keevah it also links to the call in Call logs. Call logs says whether it was sent: "Notes emailed to the person who asked", "No email sent: no address on file", "No email sent: the email server isn't encrypted", "No email sent: this address can't receive notes" or "The notes email couldn't be sent".

#### Start a meeting by phone

If you're on your extension, you can phone Keeva and ask her to start a meeting. Say who you want: a colleague's name or extension, a department or an outside UAE number. You can also ask her to take notes.

- **Only people Keeva recognises.** Keeva offers this only when the number you call from is your extension, or your extension after one of your organisation's known prefixes. A caller she only half recognises, or an outside caller, is treated as an ordinary caller.
- **Outside numbers need a PIN.** Dialling out must be switched on for your organisation, and you need a dial-out PIN from your admin. Keeva asks for it and you key it on the phone's keypad. Never say it aloud.
- **Names she can't find.** She reads back a name she isn't sure about and doesn't ring anyone.
- **Two asks a call.** Only two meeting requests are taken on one call, refused ones included.

Everyone is rung and asked at once. You hear waiting music, are told who didn't answer, and are put into the room with whoever said yes.

### One person at a time

Only one person can move a call. While someone is putting it through, the call shows **Being put through by** with their
name, and the buttons are greyed out for everyone else. Someone who tries at the same moment is told, for example,
"Already taken by Sam Lee."

### After the call

On a computer, an ended call stays in **Live calls** for a moment as **Summarising…**. If you have it open, it then
says **Summary & call record ready**, and **View log** opens it in Call logs. The call says who moved it, for example
"Taken by Sam Lee (Receptionist) at 10:42" or "Sent to the fallback by Sam Lee" ("… tried to take it · no answer" when
nobody answered).

## Appointments

If your organisation uses appointment booking, the receptionist books, moves and cancels appointments in the
organisation's Google or Microsoft 365 calendar during calls. A caller who gives an email address gets a confirmation
by email. **Appointments** in the menu lists the bookings.

It needs "View appointments": Owners and Admins have it, and an Owner or Admin can give it to anyone else, as a role
permission or as extra access. It shows only while appointments are switched on for your organisation.

### Seeing appointments

1. Open **Appointments**.
2. Choose **Upcoming**, **Past** or **All**.
3. Each appointment shows **When**, **Type**, **Caller**, **Number** and **Status** (**Booked** or **Cancelled**). Times
   are in each appointment's own time zone.
4. Press **View call** to open the call it was booked on. On a phone, tap the appointment.

### Appointments on a call

A call's page has an **Appointments** part when an appointment was booked, moved or cancelled on it, for example "On
this call: booked, then rescheduled from Mon 17 Nov, 09:00". **All appointments** opens the full list.

### What the list can't do

The list shows bookings only: you can't book, move or cancel an appointment from the dashboard. Callers do that with
the receptionist on a call. Connecting calendars and choosing appointment types and hours are for Owners and Admins,
under Settings → Appointments.

## Reports

**Reports** has ready-made reports of your calls. It needs "View reports": Owners, Admins and Managers have it.

| Report | What it shows |
|---|---|
| Department summary | Calls and outcomes by department, with peak hours. |
| Messages and missed calls | Messages taken and calls that hung up, and whether each was returned. |
| Put through | Calls put through, by person and by department, and the tries nobody answered. |
| Call detail | Every call, one row each. |
| Period summary | Calls by day, week or month, with the change on the period before. |
| Peak hours | Calls by weekday and hour, on the organisation's clock. |
| Top and repeat callers | Callers who rang more than once, most calls first. |
| Caller history | Every call from one number. |
| Spam and blocked | Blocked calls and likely spam, and why. |
| Staff dial-out | Outside calls staff made through Keeva, by person. |

### Opening a report

1. Open **Reports** and choose a report under **Ready-made**.
2. Change what it covers with the chips under the title. Select a chip, such as **Date**, to change it, or press **Add
   filter** for another, such as **Departments**, **Outcomes** or **Caller name**.
3. Select a column heading to sort by it, where the column allows.
4. Press **Print** to print it, or **Download** and choose **PDF**, **Excel** or **CSV**. Download needs "Download
   reports" (Owners, Admins and Managers), and isn't there when your **Can export call logs** switch is off.

**Caller history** first asks for a **Caller number**: type it and press **Show calls**.

A download of 5,000 rows or more is prepared in the background: "Preparing your download. Find it under Downloads on
the Reports page." It appears under **Downloads** at the foot of the Reports page, and is kept for 24 hours.

### Saving a report as a template

With "Build and save reports" (Owners, Admins and Managers):

1. Open a report and set its filters.
2. Press **Save as template** and give it a **Name**.
3. If you can share templates, choose roles or departments under **Share with (optional)**. Everyone it's shared with
   sees only the calls their own access allows.
4. Press **Save template**. It's listed under **My templates** on the Reports page.

Templates that others shared with you are under **Shared with me**. **New report**, at the top of the Reports page,
builds a report of your own: its columns, grouping and layout.

### Emailing a report on a schedule

With "Schedule reports" (Owners, Admins and Managers, but not when your **Can export call logs** switch is off, even
as a Manager):

1. Open a saved template from **My templates** or **Shared with me**.
2. Press **Schedule an email**.
3. Under **Send**, choose **Daily**, **Weekly** or **Monthly**, then the day and the time (**At**, in the organisation's
   time zone).
4. Under **To**, tick who gets it. They must be members of the organisation; sending to anyone but yourself needs
   "Share report templates".
5. Under **As**, choose **A link** or **An attachment** (then the **File**: PDF, Excel or CSV). **An attachment** can't
   be chosen without "Download reports" ("Attachments need Download reports."), or while no email domains are allowed
   for attachments ("No email domains are allowed for attachments yet, so it sends a link."). Then it sends a link.
   Even with attachments, only people with "Download reports" whose address is at an allowed domain get the file;
   everyone else gets a link.
6. Press **Save schedule**. It's listed under **Scheduled emails** on the template's page.

A template with fixed dates of its own can't be scheduled, and a report on "this month" or "last month" can only go
monthly. To stop getting a report someone emails you, see "Reports emailed to me" under Your account.

## Finding someone in the staff directory

**Settings → Staff directory** lists the people callers can ask for by name, with their extension, department and
email. It opens for people with "Manage staff directory": Owners and Admins, and Managers and other roles that
include it, unless they're limited to some departments. Anyone an Owner or Admin gives it as their own extra access
(on their entry under Settings → Members) keeps it even when limited to some departments, and then sees the whole
organisation's list. Receptionists and Staff don't have it unless they're given it.

The same page is where the list is edited, but finding, filtering and sorting only change what you see, never the list
itself.

### Find a person

1. Open **Settings**, then **Staff directory** (under Routing). On a phone, open **More**, then **Settings**.
2. Type in the find box. The list narrows as you type. It looks at the name, extension, department and email, and
   ignores capitals and accents.
3. Press **Filter** to narrow it further by **Department**, **Email** (**Has an email** or **No email**) or **Extension
   warnings**. People who look after dial-out PINs also see **Dial-out PIN**.
4. While you find or filter, the list says "Showing 3 of 40" (for example). **Clear** shows everyone again.

### Sort and download

- Select **Name**, **Extension**, **Department** or **Email** to sort by it; select it again to reverse. **Saved
  order** puts the list back in the order it was saved in.
- **Download** → **Shown rows (CSV)** saves the people you're looking at as a spreadsheet.
- What you typed, filtered and sorted is kept while the browser tab stays open, so the list is as you left it when you
  come back to it.

If you can email calls, the **Email to a member** dialog also lists staff-directory people: see "Emailing a call to a
colleague".

## Emailing a call to a colleague

You can email a call to members of your organisation, and to people on its staff directory, from the call's page. It
needs "Email and share calls": Owners and Admins have it, and so does any role an Owner or Admin gives it to.

### Send a call

1. Open the call in **Call logs**.
2. Press **Email to a member**. The dialog **Email this call to a member** opens.
3. Under **Send to**, press **Choose members**. The list has the organisation's **Members** first, then a **Staff
   directory** group; type in **Find by name or email** to find someone. Tick each person, up to 10. When your
   organisation has chosen **Nobody on the staff directory**, there is no Staff directory group, and the dialog says
   "Emailing calls to the staff directory is turned off."
4. Under **Include**, tick what to send:
   - **Caller details**: name, company, phone number, callback number and reference.
   - **Summary**: what the call was about, action items and any voicemail.
   - **Transcript**: everything said on the call.
5. Press **Send email**. "Sent to sam@example.com", or "Sent to 3 people", confirms it.

### Who gets what

- Each person gets their own email, at the address on their Keevah account or in the staff directory. You can't type
  an address. Members' emails link to the call in Keevah; staff-directory people's don't.
- The transcript goes only to members who can read transcripts, and only if you can read them yourself. Choosing
  someone who can't, or anyone from the staff directory, turns **Transcript** off and says why. Staff-directory people
  get the caller details and summary only, because they have no Keevah account.
- Which staff-directory people are listed is your organisation's choice, **Who calls can be emailed to** under
  Settings → Staff directory (Owners and Admins, or anyone given "Manage who calls can be emailed to"). To start
  with it's **Staff at your own domains**: someone is listed only when their email is on a work domain that someone
  who can invite members (your Owners and Admins, or a role with "Invite people") already signs in with, never a
  personal address (Gmail, Outlook…). It can also be **Everyone on the staff directory** (any address, personal ones
  included) or **Nobody on the staff directory**. Whatever the choice, an address with accented or non-Latin letters
  isn't listed. The list says in one line who was left out and why, for example "3 staff aren't listed: no email
  address (1), an address at a domain no Owner or Admin signs in with (2)."
- If someone's address in the staff directory changed while the dialog was open, nothing is sent and the dialog says
  so ("Sam Lee's email address changed: check and send again."). They're unticked and everyone else stays ticked;
  choose them again to see the new address, then press **Send email**.
- If the call can't be sent, the dialog says why. Every email sent is recorded in the audit log.

### Other ways to share a call

- **Resend summary email** sends the call's summary email again to your organisation's summary recipient (set under
  Settings → Email summaries). "Summary sent to …" confirms it. It needs the same permission.
- **Copy link** copies the call's address. A colleague who can see calls opens it after signing in; anyone who can't
  see that call gets "Call not found".

## Blocking a number

Blocking stops spam and nuisance callers: calls from a blocked number never reach the receptionist, and they don't
count as AI usage. It needs "Block callers": Owners, Admins, Managers and Receptionists have it. You find blocked
numbers under **Settings → Blocked numbers**.

Some numbers are never blocked: staff extensions, contacts that staff dial or an admin added, and numbers on the allow
list.

### Block the caller from a call

1. Open the call in **Call logs**.
2. Press **Block this number**.
3. Keevah asks "Block 050 123 4567?" (the caller's number). Press **Block**.

"… blocked. Their calls won't reach the receptionist." confirms it. On a computer, a call marked **Likely spam** also
has a **Block** button on its row in Call logs. A call that showed no number can't be blocked, so it has no button.

### Block or allow a number yourself

1. Open **Settings**, then **Blocked numbers** (under Routing).
2. Under **Add a number**, type the **Number**. Digits, spaces, `+`, `-`, brackets and dots are fine.
3. Choose the **Match**: **This number**, or **Every number starting with it** to block a prefix.
4. Choose the **List**: **Block**, or **Always allow** to make sure a number always gets through. A prefix can only be
   blocked.
5. Add a **Note (optional)** if it helps, then press **Block** (or **Add to allow list**).

Keevah refuses a staff extension ("That's a staff extension. Staff are never blocked."), a number saved in Contacts
that staff dial or an admin added, a number on the allow list ("That number is on the allow list. Remove it there
first."), and a number that's already listed.

### Unblock a number

1. Open **Settings → Blocked numbers**.
2. In the **Blocklist**, press the bin button beside the number.
3. Press **Unblock**. Calls from it reach the receptionist again.

To take a number off the **Allow list**, press its bin button, then **Remove**. Each list shows when and how a number
was added ("Added here", "Blocked from a call" or "Auto-blocked as likely spam") and by whom, and the blocklist shows
**Calls blocked**.

### What blocked callers hear

**What blocked callers get** on the same page says what happens to a blocked caller: **Hang up**, **Play a short
message, then hang up**, or **Send to the fallback extension**. Only Owners and Admins can change it. Blocked calls are
still listed in Call logs, with the outcome **Blocked**.

## Your account

**My account** is under the round button with your initials at the top right (on a wide screen your name shows beside
it). It holds your details, your password and how you sign in.

### Joining from an invite email

When someone invites you to their organisation, Keevah emails you a link. If you're new to Keevah the email is
"You're invited to Keevah"; if you already use Keevah, it says "You've been added to … on Keevah". The link works
once, for 72 hours.

1. Open the link in the email.
2. New to Keevah: type a **New password**, and again under **Confirm new password**, then press **Set password and
   join**. Already using Keevah: press **Join …** (your organisation's name).
3. Sign in with the email address the invite was sent to, and your password.

If you were signed in already, the page says the organisation "is now in your list of organisations", and **Switch to
…** opens it. If you were signed in as someone else, it says "This invite is for …": the invited account has joined,
and nothing changes for the account you're signed in with.

If the page says "This link has expired or was already used.", ask whoever invited you to send a new invite. It also
says so when the invite was cancelled, or sent again (only the newest link works).

### Signing in

1. Open Keevah's address in your browser. The **Sign in** page opens.
2. Type your **Work email** and **Password**, and press **Sign in**.
3. If two-step sign-in is on for you, Keevah asks for the **6-digit code** from your authenticator app: type it and
   press **Sign in**. Without your phone, press **Use a recovery code instead**.

Your organisation may give you its own sign-in link, which ends `/o/` and your organisation's short name. It works the
same way, with your organisation's look. After you use it, signing out, or a session that has ended, brings you back to
it.

Keevah then opens the Overview, your organisation's dashboard (super admins get the Group dashboard). If Keevah sent
you to sign in from another page, for example because your session had ended, the sign-in page says "Sign in to
continue where you left off.", and you go back to that page. If you belong to more than one organisation, choose the
one you want in the top bar.

If your role must use two-step sign-in and you haven't set it up, Keevah asks you to now (**Set up two-step
sign-in**): scan the code with an authenticator app, type the code, press **Turn on two-step sign-in**, save your
recovery codes, tick **I've saved these codes somewhere safe** (**Continue** stays greyed out until you do) and press
**Continue**.

When signing in doesn't work:

- "That email and password don't match an active account." Check both and try again. Forgotten the password: see
  "If you forget your password" below. If they're right, your account, or your place in the organisation, may be
  switched off: ask an Owner or Admin.
- "Too many failed sign-in attempts. Try again in 10 minutes." (or however long): after too many wrong passwords or
  two-step codes, the account is locked for a while. Wait, then try again.
- "Too many sign-in attempts. Wait a minute and try again." Too many tries from your connection in a short time:
  wait a minute.
- "Your sign-in form expired. Reload the page and try again." Reload the page and sign in again.

### Your details

1. Under **Profile**, change your **Name** or **Phone (optional)** and press **Save**.
2. To change your email address, press **Change email**. Type the **New email address** and your **Current password**,
   and press **Change email**. If Keevah asks you to **Check your email**, type the **Code from the email** sent to the
   new address and press **Confirm**. Your other devices are signed out.

Your **Role** and **Organisation** are shown there too. If either is wrong, ask an administrator.

### Changing your password

1. Under **Password**, type your **Current password**.
2. Type the **New password**, and again under **Confirm new password**.
3. Press **Change password**. You stay signed in on this browser; everywhere else is signed out.

### If you forget your password

1. On the sign-in page, press **Forgot password?** (it's there when Keevah can send email).
2. Type your **Work email** and press **Send code**.
3. Type the **Code from the email**, then your **New password** twice, and press **Change password**. The code works for
   15 minutes; **Send a new code** sends another.
4. Sign in with your new password.

If there's no **Forgot password?** link, ask an Owner or Admin of your organisation to set a new password for you. They
can also reset your two-step sign-in if you lose your phone and your recovery codes. If your login also belongs to
another organisation, an operator (who runs Keevah for every organisation) does it instead.

### Two-step sign-in

Two-step sign-in asks for a code from your phone as well as your password, so a stolen password alone can't get into
your account.

1. Under **Two-step sign-in**, press **Set up**.
2. Type your **Current password** and press **Continue**.
3. Scan the code with an authenticator app on your phone, type the **Code from the app**, and press **Turn on**.
4. Save your recovery codes with **Copy** or **Download**, tick **I've saved these codes somewhere safe**, and press
   **Done**. Your other devices are signed out.

From then on, signing in asks for the **6-digit code** from the app. If you don't have your phone, press **Use a
recovery code instead**: each recovery code works once. **New recovery codes** makes a fresh set, and **Turn off**
switches two-step sign-in off, unless it's required for you.

### Signed-in devices

**Signed-in devices** lists where your account is signed in; "This browser" is the one you're using. Press **Sign out**
beside a device to sign it out, or **Sign out other devices** for all of them. If you don't recognise a device, sign it
out and change your password.

### Your extension

**Your extension** holds your own phone's extension in each organisation you belong to, for **Take call** on a live
call. Type it under "My extension in …" (digits only) and press **Save**. Leave it blank if you don't take calls there.

### Reports emailed to me

**Reports emailed to me** lists reports someone set up to email you. Press **Stop**, then **Stop getting it**, for any
you don't want. Whoever set it up can add you again.

### Recent activity

**Recent activity** lists sign-ins and changes to your account, newest first.

### Light or dark theme

- **On a computer:** press the sun or moon button in the top bar and choose **Light**, **Dark** or **System** (System
  follows your computer's setting).
- **On a phone:** press the button with your initials at the top right, and choose under **Theme**.

The choice is kept in this browser only. Your organisation's colours and logo are set by an administrator.

### Signing out

Press the round button with your initials at the top right and choose **Sign out**.

## Ask for help

**About Keevah** (in the menu; under **More** on a phone) is a page about Keevah itself: the first things to do, what
each page is for, what changed in each release, and **Read the manuals**, which opens this guide and "Administration
and settings". Its **Ask for help** button opens a panel where you can ask how to do something in Keevah.

- It answers only from these two manuals: never from your calls, callers, members or settings, and never from the web.
  When the manuals don't cover a question, it says "The guide doesn't cover that." and names the closest section when
  there is one.
- Under an answer, **From the manual:** links to the sections it used, each opening in a new tab, and a button opens
  each page it points to that you can open.
- You can ask a follow-up, such as "Who can do that?". **New conversation** starts again.
- Your question, and the last few questions and answers, are sent to Google's Gemini. Don't type caller names, phone
  numbers or other personal details; the panel says so too.
- A question can be up to 500 characters, and each person can ask 20 an hour.
- Nothing is kept: questions and answers aren't saved, and the conversation is gone when you leave the page.
- It needs "Ask for help", which every built-in role has. If you don't see the button, ask an Owner or Admin.
