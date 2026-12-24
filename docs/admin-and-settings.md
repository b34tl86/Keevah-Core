# Administration and settings

How to set Keevah up and run it for an organisation: every setting, who may change it, and where it lives in the
dashboard. It is written for Owners and Admins, and for super admins, who run Keevah for every organisation.
Everyday work (messages, call logs, live calls and your own account) is in the other manual, "Using Keevah day to
day".

It has four parts. "What the app is" says what Keevah is and who may do what. "Settings inventory" lists every
setting in one table. "Where things live in the dashboard" goes through the dashboard page by page, with a section
for each feature: how to use it, and who can. "Permission matrix" says which role may use each part of Keevah. The
parts after it are notes for the people who build and deploy Keevah.

## 1. What the app is

Keevah answers phone calls for organisations (tenants) with an AI receptionist. A FastAPI backend
stores organisations, users and call records in SQLite. A telephony service bridges Asterisk calls to
Gemini Live and fetches each organisation's settings for every call. The React dashboard is where staff
read calls and administer everything.

One login can belong to several organisations, with a role in each. Access is enforced on every API request,
from the database (the dashboard only hides what you can't use):

| Who | Scope |
|---|---|
| Super admin (operator) | Every organisation and the platform: creates organisations and other super admins; System page; Settings → Platform → Accounts. Never a member of an organisation. |
| Owner | Everything in their organisation, including its other Owners. Every organisation keeps at least one active Owner. |
| Admin | Everything in their organisation except managing Owners. |
| Manager | Dashboard and calls (with export), departments, opening hours and knowledge; reads the reception settings; takes live calls. Can't manage people, see usage, run Setup or read the audit log. |
| Receptionist | Dashboard, live calls, call logs and transcripts, marking messages returned; takes a live call to their own extension or sends it to the fallback; sees the contact list (view only), the bookings list (not the booking settings) and the blocked numbers. No settings, people, knowledge or usage, and no export. |
| Staff | Dashboard and calls, and marking messages returned. Export is off by default. |
| The organisation's own roles | Whatever their Owners and Admins tick under Settings → Roles & permissions (see "Roles and permissions"). |

Everyone but Owners and Admins also has three switches in each organisation: can read transcripts, can export call
logs, and which departments' calls they see (all, or a chosen list). Someone limited to departments sees only
those departments' calls (offered to or about them), counts and live calls; calls with no department are shown only to people who see
every department.

## 2. Settings inventory

Every setting Keevah has, in one table, with who sets it and where. The Status column says what you can do with it
today:

- **Working** and **Added**: available now, in the place the row names. Added marks the newer ones; both work the same.
- **Missing**: Keevah doesn't have it. The note says what happens instead.
- **Deployment**: set in the server's settings file (`.env`, or `keevah.env` in the packaged app) by whoever runs
  the server, and applied after a restart. Where useful, the dashboard shows it read-only.
- **Code constants**: fixed in Keevah itself; no setting changes them.
- **The fallback until a super admin saves Settings → Backups**: set in the server's settings file, and used only
  until a super admin saves the same setting on Settings → Backups, which then takes over.

| Area | Setting | Scope | Status |
|---|---|---|---|
| Organisation | Name, subdomain, active | Per organisation (super admin) | Working |
| Organisation | Show server status on its dashboard: its staff see plain states (calls answered, their own AI and email problems), never addresses, ports, model names or other organisations | Per organisation (super admin, Settings → Phone system → Organisation) | Added |
| Phone system | PBX host/port, AMI login, connection test | Per organisation | Working |
| AI receptionist | Persona and instructions, fallback extension, departments | Per organisation | Working |
| AI receptionist | Departments: Rings (Department · Fallback), Transfer (Cold · Warm). Staff directory: Send notes per person (Never · Always · Ask them) | Per organisation (admins and super admins) | Added |
| AI receptionist | Staff: people callers can ask for by name (name, extension, department, optional email), up to 200 | Per organisation (admins and super admins) | Added |
| AI receptionist | Voice: thirteen voices with samples | Per organisation | Added |
| AI receptionist | Receptionist name ("this is Sarah speaking") | Per organisation | Added |
| AI receptionist | Background-noise reduction on callers' audio | Per organisation | Added |
| AI receptionist | Write call summaries in English (on by default): the summary, action items and reason for the call are in English whatever language the caller spoke. The transcript stays in the language spoken | Per organisation (Edit reception settings) | Added (#54) |
| Call logs | Calls not spoken only in English show "Spoken in Arabic" (and so on); a Language filter (Arabic, English, Hindi, Urdu, Tagalog, French, Russian, Chinese) shows only those calls, and the CSV export has a Languages column | Per call | Added (#54) |
| AI receptionist | Notice frustrated callers (on by default), and what Keeva does then: Offer to put them through · Put them through automatically | Per organisation (Edit reception settings) | Added (#42) |
| Call logs | Calls where the caller was frustrated or stuck are marked "Needs attention", with the reason; a filter shows only those calls, and the CSV export has a column for it | Per call | Added (#42) |
| Notifications | Call-summary recipient, which calls, test email | Per organisation | Added |
| Notifications | Resend a call's summary email from its page in Call logs, to the recipient, whatever the trigger (owners, admins and super admins; audited) | Per call | Added |
| Call logs | Calls where the caller tried to get the receptionist's instructions or settings, or to make it ignore its rules, are marked "Asked for instructions", with what they said; a filter shows only those calls, and the CSV export has a column for it | Per call | Added (#7) |
| Reports | Ten ready-made reports (Department summary, Messages and missed calls, Put through, Call detail, Period summary, Peak hours, Top and repeat callers, Caller history, Spam and blocked, Staff dial-out) plus build your own report (columns, grouping, layout, page, formats), saved as templates; filters as chips; PDF, Excel and CSV downloads, audited, with background downloads of 5,000 rows or more, kept 24 hours; save a report as a template, private or shared with roles and departments; scheduled report emails to members (daily, weekly or monthly), and the allowed email domains for report attachments | Per organisation (operators: one or all) | Added |
| Notifications | Email a call to members of its organisation from its page in Call logs: pick the people (no typed addresses) and what to include (caller details, summary, transcript). The dropdown lists the members, then a **Staff directory** group. Which staff-directory people are listed is the organisation's own setting, **Who calls can be emailed to** (Settings → Staff directory, `tenants.staff_share_mode`, changed with `settings.sharing`). **Staff at your own domains** (`domains`, the default, and every organisation's until someone changes it: v1.23.0's rule) lists a person only when their address is on a domain that an active Owner or Admin of the organisation (anyone with `members.invite`) already signs in with, and never at a public email provider: Keevah keeps a list of the common public email, internet-provider and relay domains (Gmail, Outlook, Yahoo, iCloud, Proton, BT, Comcast, Orange, Duck…), and a domain counts as public when it is one of them or any part of one (x.gmail.com). The list can't cover every provider. So in this mode editing the staff list, or a member changing their own sign-in email, can't open a new domain: the staff path reaches nobody an Owner or Admin couldn't already invite. **Everyone on the staff directory** (`anyone`) lists everyone with an address, at any domain, public providers included: whoever can edit the staff directory then chooses where a call can go, which is why only `settings.sharing` turns it on. **Nobody on the staff directory** (`off`) lists none, and a send that picks anyone from it is refused with 422 "Emailing calls to the staff directory is turned off for this organisation." In every mode the address must be one plain (ASCII) address, and anyone already a member (same address) shows once, as a member. The dropdown says in one line who was left out and why, for example "3 staff aren't listed: no email address (1), an address at a domain no Owner or Admin signs in with (2)." (or "Emailing calls to the staff directory is turned off."), and the dialog's intro mentions the staff directory only when it isn't off. Staff-directory people get the caller details and summary only, never the transcript (they have no Keevah account: picking one turns Transcript off, and the server refuses it with 422) and no "View in Keevah" link. The request takes only its own fields (`user_ids`, `staff`, `details`, `summary`, `transcript`; anything else is a 422) and names a staff-directory person by key (their name, spaces collapsed, any case) with the address the dialog showed, as a check only: the server looks them up in the call's own organisation's staff list, runs the same checks again when sending (422 saying why), and answers 409 "{name}'s email address changed: check and send again." if the address isn't the one shown; the dialog then unticks whoever's address changed (everyone else stays picked), so they are picked again from the list, which shows the new address. The call only ever goes to the staff list's address (`GET /api/call-logs/{id}/staff-recipients` returns `people`; the organisation's `mode`; `hidden`, how many were left out by reason (`no_email`, `domain`, `public`, `member`, `not_ascii`, `off`), which with `people` add up to the staff list; and `hidden_public`, the same as `hidden.public`, kept for older dashboards). The transcript only goes to members who may read transcripts. At most 10 people in all; it is sent only when the email server uses encryption (TLS), one email per person, and is audited as `call_logs.shared` (`to`: every address sent, `parts`, and `staff`: the staff-directory addresses among them) (owners, admins and super admins) | Per call | Added |
| Notifications | Email server (host, port, login, From address), test email to yourself | Platform (super admin, Settings → Email server) | Added |
| Notifications | Failed emails in the audit log, on the dashboard's server status and in System health | Per organisation / platform | Added |
| Call handling | Opening hours: when closed, the receptionist doesn't put callers through to departments or staff by name and tells them when it reopens (pressing 0, return calls and staff taking a live call still work) | Per organisation | Added |
| Call handling | Press 0 for the fallback extension | Per organisation: Settings → Departments → "Let callers press 0 to reach a person" (off by default; needs the fallback extension) | Added |
| Call handling | Agent ring time (25 s), longest call (30 min), silent-caller check-in (15 s) and hang-up (30 s more) | Per organisation | Added (Settings → Call timing) |
| Reception view | A caller waiting on a transfer turns amber after `wait_amber_seconds` (30) and red after `wait_red_seconds` (60, always longer); the live call carries both, and `waiting_since` (set by the server when the call reaches "transferring", cleared when it leaves) | Per organisation | Added (Settings → Call timing, `settings.reception`) |
| Users | Add, edit, role, deactivate, reactivate, reset password | Per organisation | Working (now audited) |
| My account | Own name, phone and email (email needs the password, plus a code to the new address when an email server is set up) | Per user | Added |
| My account | Change own password; signed-in devices by name and address; sign out one or all others | Per user | Added |
| My account | Two-step sign-in with an authenticator app, recovery codes | Per user | Added |
| My account | Recent activity: sign-ins, failed attempts, changes, administrators' changes to you | Per user | Added |
| Sign-in | "Forgot password?" by emailed code (when an email server is set up) | Platform | Added |
| Users | Change someone's email or phone; reset their two-step sign-in | Per organisation | Added |
| Appearance | Light / dark / system theme | Per browser | Working (browser storage only) |
| Sign-in security | Lockout after N wrong passwords within M minutes | Platform (super admin) | Added |
| Sign-in security | Password length and character mix, device sign-in days, sign-in renewal minutes | Platform (super admin) | Added (Settings → Sign-in security) |
| Sign-in security | Require two-step sign-in for admins and super admins | Platform (super admin) | Added (Settings → Sign-in security) |
| Sign-in security | bcrypt cost, rate limits | Platform | Code constants |
| Audit | Audit log of sign-ins and administration | Per organisation / platform | Added |
| System | Version, environment, models, health checks (including AI problems and failed emails in the last 24 h) | Platform (super admin) | Added (System health) |
| System | Updates: the newest release and what's in it; update now or at a chosen time, with a backup first and the old version put back if it fails | Platform (super admin, System health → Updates, on installer-set-up servers) | Added |
| System | Back up first before an update: ticked by default; to the backup location (kept, labelled "Before update to X", optional copy to download), or without backups set up a one-off backup to download, set up backups, or no backup (confirmed and audited); last backup shown; a reminder email an hour before a scheduled update | Platform (super admin, update dialog) | Added |
| System | Version: the installed version and the last two installed before it; roll back with today's data kept, or with the backup taken before the update restored (needed past a release older versions can't run on); health check after; emails when it starts and ends; audited | Platform (super admin, Settings → Version, on installer-set-up servers; packages: install the previous package) | Added |
| System | Automatic rollback: when an update fails its health check, put the previous version back (code only) and email the super admins | Platform (super admin, Settings → Version) | Added (off by default) |
| System | GitHub access: a GitHub token for checking and downloading releases from a private repository, tried with GitHub before it's saved, kept encrypted | Platform (super admin, System health → Updates → GitHub access) | Added |
| Gemini | Live, summary and backup summary models, with a check | Platform (super admin) | Added (Settings → AI models; `.env` gives the defaults) |
| Gemini | API key: calls, summaries, knowledge and Ask for help all use it; kept encrypted, never shown again (only its last four characters) | Platform (super admin, Settings → AI models or the first-run setup) | Added (until one is saved there, the server's settings file applies) |
| Telephony | FastAGI / AudioSocket addresses, local Asterisk AMI | Deployment | Deployment (health shown in System health) |
| Regional | Time zone (opening hours, "calls today", date filters, every time shown) | Per organisation. A super admin looking at one organisation sees its zone; across every organisation they see their own (My account → Time zone), UTC until they set it | Added |
| Regional | Date format, a time zone for members | — | Missing (day month year, 24-hour clock) |
| Knowledge | Documents (PDF, Word; 20 MB, 50 per organisation), URL links (10 per organisation, 200 pages each), notes (1,000 characters, 100 per organisation) | Per organisation (Settings → Knowledge, under Receptionist) | Added |
| Knowledge | Couldn't answer: questions the receptionist couldn't answer, numbers blanked out | Per organisation | Added |
| Knowledge | URL links: See the pages and text, with View text on each page (exactly what was read from it) and "Little text" on pages that look built by JavaScript | Per organisation | Added |
| Knowledge | Ask Keevah: try a question and see its sources and the passages its answer came from | Per organisation | Added |
| Data | Call record retention: forever or 30 days to 7 years, hourly purge, audited | Per organisation | Added |
| Data | Audit log retention | Per organisation | Added (records of who opened calls are kept for the chosen period, 1 year by default; everything else is kept) |
| Data | CSV export (a `test_call` column marks test calls) | Per organisation | Working (now audited; still capped at 50,000 rows without a warning) |
| Usage | Calls and call minutes per month, this month and the last 12 (each call rounded up to the minute, in the organisation's own months; test calls not counted) | Per organisation (Settings → Usage, under Alerts and records) | Added |
| Usage | AI cost estimate per organisation for a month, CSV, and the rates (per minute, per call, currency; from the month saved, the month as it is in UTC+14; earlier months keep theirs) | Platform (super admin, Settings → Platform → Usage & AI cost) | Added |
| AI receptionist | AI notice wording (empty is the standard one; one line, up to 240 characters, only `{receptionist_name}` and `{organisation}`, must say AI and "transcribed" or "recorded"), Listen, Reset to default. On by default; the organisation can switch it off (its own compliance decision). | Per organisation | Added |
| AI receptionist | Waiting audio (#27): hold tone (default), built-in music (four generated tracks), an upload, or silence; waiting messages (typed, spoken in the receptionist's voice, or uploaded) every 15 to 300 seconds; uploads (MP3, WAV, M4A, OGG; 20 MB, 10 minutes; rights confirmation); previews; a test call; each department's own on the Departments page | Per organisation (Settings → Waiting audio) | Added |
| AI receptionist | Call recording (#32): **Record calls** (off by default; needs the AI notice to say the call is recorded, and `ffmpeg`), **Keep recordings for** (30, 90, 180, 365 days or until deleted), departments never recorded, **Include recordings in backups** (on by default). Records only the Keeva part of the call, not the stretch after a transfer | Per organisation (Settings → Receptionist → Call recording; `recordings.manage`) | Added |
| Notifications | Include the transcript in summary emails (off for every organisation) | Per organisation (Settings → Email summaries) | Added |
| Phone system | Trunk name and route name on Keevah's Asterisk, unique across organisations | Per organisation (super admin; Settings → Phone system) | Added |
| Setup | Checklist of six required and two optional items, a dashboard banner, and test calls (one at a time, 5 an hour; admins ring extensions and UAE numbers only) | Per organisation (Settings → Organisation → Setup) | Added |
| Users | Invite by email (link works once, 72 hours), resend, pending status; switching someone off cancels their link | Per organisation (when an email server and `PUBLIC_BASE_URL` are set) | Added |
| Data | Clear history and Remove organisation (Danger zone), each with the name typed; Remove blanks the details of the organisation's earlier audit lines | Per organisation (super admin; Settings → Data retention) | Added |
| System | Backups: last run, size, next run, Back up now (a dialog: everything or one organisation; the location, a download or both; a label; Keep) with its progress, link to the settings | Platform (super admin; System page) | Added |
| Backups | Location (folder, SMB share, S3-compatible bucket) with Test connection, the age public key, schedule (daily, weekly, monthly, at a time in a time zone), retention (count or days), who is emailed; Back up now; the list of backups (Manual with who and label, Kept with a pin, filter All / Scheduled / Manual / Kept, Download with its SHA-256, Keep / Unpin, at most 10 kept); restore from the list or an uploaded file (never a backup of one organisation) | Platform (super admin, Settings → Backups) | Added (`.env` is the fallback until saved) |
| System | Outage alerts: open incidents, the last 30 days, Send test alert | Platform (super admin; System page) | Added |
| Backups | `BACKUP_DIR` (relative: from the Keevah folder), `BACKUP_AGE_RECIPIENT`, `BACKUP_KEEP` (14 archives), `BACKUP_TIME` (02:30) | Deployment | The fallback until a super admin saves Settings → Backups |
| Links and jobs | `PUBLIC_BASE_URL` (empty: no links), `AI_NOTICE_DIR` (`data/ai-notice`), `RECORDINGS_DIR` (`data/recordings`), `SCHEDULER_LOCK_FILE` (`data/scheduler.lock`); these paths, when relative, are from the Keevah folder | Deployment | Deployment |

## 3. Where things live in the dashboard

Navigation since the 2026-10-24 redesign:

- **Reception:** Group dashboard (super admins: every organisation, server status and a table by
  organisation, for any dates) or Overview (everyone else: their own organisation's dashboard), Call logs,
  Appointments (with "View appointments", while the organisation has appointments on) and Reports (with "View
  reports"). A super admin opens one organisation's dashboard at `/organisations/<id>`.
- **Manage:** Settings, Audit log (with "View the audit log"), System health (super admins; it also holds Updates,
  Backups and Outage alerts), About Keevah (see About Keevah and Ask for help)
- **User menu:** My account, Sign out

**Settings** is one area with its own menu:

- **Organisation** (super admins pick any organisation at the top): Setup (with "Run setup": the checklist and test
  calls, with "2 of 6" beside it until the required steps are done) and Branding (with "Manage branding": see
  Settings → Branding).
- **Receptionist**, how calls are answered: Voice and greeting (persona, name, voice, noise reduction, English
  summaries, frustrated callers), AI notice, Knowledge (with "View knowledge": documents, URL links, notes, Couldn't
  answer, Ask Keevah), Appointments (with "Manage appointments", while the organisation has appointments on: see
  Settings → Appointments), Opening hours (with the time zone), Call timing and Waiting audio (what callers hear
  while they wait, its uploads and a test call).
- **Routing**, where calls go: Departments (with the fallback extension), Staff directory (with dial-out PINs, and
  Who calls can be emailed to), Dialling out, Contacts (with "View contacts": callers saved from calls, the numbers
  staff can dial out to, and returning caller settings) and Blocked numbers (with "Block callers": see Blocked
  numbers).
- **Alerts and records:** Email summaries, Data retention (with the Danger zone at its foot, for super admins) and
  Usage (with "View usage").
- **Access:** Members (with "View people": invite people, their role and access, switch off, remove), Roles &
  permissions (with "Manage roles and permissions": see Roles and permissions), and Phone system (the organisation's
  name and subdomain, the PBX connection and its wiring).
- **Integrations** (with "Manage webhooks and API tokens"): Webhooks and API tokens, each with a section below.
- **Privacy** (with "Handle caller data requests"): Caller data requests.
- **Organisation switcher:** someone in more than one organisation picks the one in use from the header; each
  browser tab keeps its own, and every request names it (`?tenant_id=`).
- **Platform** (super admins): Organisations (marked "Needs an owner" when they have no active Owner), Accounts
  (every login and how many organisations it belongs to), Email server, AI models, Calendar apps, AI cost, Blocked
  numbers (blocked for every organisation), Sign-in security, Backups and Version.
- **You:** My account.

A page with a permission named beside it shows only to people who have that permission; the others show to people
who can change something on them; super admins see every page. Each organisation page is short and has its own save
bar; leaving it with unsaved changes asks first. A save sends the whole organisation, so a problem on another page
stops it, and the message links to that page. Old links to `/settings/reception#…` open the page that has that
setting.

On phones, Settings is a list of pages, grouped as the menu is, with Search settings at the top (and, for a super
admin, the organisation picker); each page has a back link, "Settings", to the list, keeping the organisation a super
admin picked. Someone with a single page goes straight to it.

**Search settings** sits at the top of the Settings menu, and **Ctrl+K** (**⌘K** on a
Mac) opens it from any page. It finds any setting, section or page by its name or by other words for it
("timezone", "business hours", "smtp password"), best matches first, at most 12. Picking one opens that page,
keeping the organisation a super admin has picked, and focuses the field with a two-second highlight (none with
reduced motion). Admins never see super-admin settings (the Organisation section, phone system wiring, the Danger
zone, the Platform pages), and everyone finds only the pages their capabilities open. It finds settings, not saved values such as a
department's name.

Old addresses redirect: `/tenants` → Settings → Organisations, `/users` and `/settings/users` → Settings → Members,
`/settings?tenant_id=` → that organisation's reception settings (on a computer; on a phone `/settings` is the list of pages, and `?tenant_id=` picks the organisation on that list).

### The group dashboard

What an organisation's dashboard shows, and what each number counts, is in the day-to-day manual under "The
dashboard and its numbers". Super admins open Keevah on the **Group dashboard**, the same numbers for every
organisation together:

- **Calls per hour** or **Calls per day** is stacked by organisation (the seven busiest, the rest together as
  **Other**); press an organisation in the legend to hide or show it.
- **By organisation** has a row for each organisation: its status, local time, **Calls**, **Handled**, **Hung up**,
  **Minutes**, **Avg call**, **After hours** (calls outside its opening hours), **Messages** (messages taken),
  **Live** and **Last call**. Select a heading to sort by it, and an organisation to open its own dashboard.
- **New organisation**, at the top, opens Settings → Organisations.

The busiest times count each organisation on its own clock. The server status panel shows the whole platform to
super admins; an organisation's own staff see it only when a super admin switches it on for them (Settings → Phone
system → Organisation), in plain words.

### The receptionist's name and voice

Settings → **Voice and greeting** (under Receptionist). Changing it needs "Edit reception settings"
(`settings.reception`): Owners and Admins.

1. Open **Settings**, then **Voice and greeting**.
2. Under **Receptionist name**, type the name the receptionist uses, for example Sarah, or leave it empty for no name.
   She introduces herself with it ("Acme, this is Sarah speaking"), and still tells callers she's an AI assistant if
   they ask. Up to 40 characters, starting with a letter: letters in any language, spaces, apostrophes, hyphens and
   full stops.
3. Choose a **Receptionist voice**. There are ten, five female and five male, each with a style; Aoede is the default.
   The line under the list describes the voice you picked.
4. Press **Preview** to hear a sample of the picked voice (**Stop** ends it). Nothing is saved yet: until you save,
   callers keep hearing the saved voice.
5. Press **Save changes**.

A new name or voice also re-records the AI notice in that voice, in the background (see AI notice, below). The same
page has **Persona & instructions** (what the receptionist knows and how she answers, up to 20,000 characters),
**Reduce background noise on callers' audio**, **Write call summaries in English**, and **Notice frustrated callers**
(see Frustrated callers).

To switch a line of the instructions off without deleting it, start it with `//`. The line stays in the box, greyed
out and crossed out, and the receptionist never hears it. Delete the `//` to switch it back on. A `//` elsewhere in a
line, as in a web address, changes nothing.

### AI notice

Settings → **AI notice** (under Receptionist). Every call opens with this recorded notice, before the receptionist
speaks. Changing it needs "Edit the AI notice" (`settings.ai_notice`): Owners and Admins.

The standard wording is "Hello, you're through to {receptionist_name}, the AI assistant at {organisation}. This call
is transcribed.", with the receptionist's name and the organisation's name filled in. With no receptionist name it is
"Hello, you're through to the AI assistant at {organisation}. This call is transcribed."

To use your own wording:

1. Open **Settings**, then **AI notice**.
2. Type the wording in the **AI notice** box. It must:
   - fit on one line, up to 240 characters (a `{receptionist_name}` counts as 40, the longest name allowed);
   - say the caller is speaking with an AI (the word "AI");
   - say the call is transcribed or recorded;
   - fill in only `{receptionist_name}` and `{organisation}`.
3. Press **Listen** to hear it in the saved voice and receptionist name. Nothing is saved.
4. Press **Save changes**.

A wording with `{receptionist_name}` can be saved without a receptionist name, but until one is set on Voice and
greeting, callers hear the standard wording without a name.

**Reset to default** empties the box; once you save, the standard wording is used again. Under the box, **Callers
hear now** shows the notice in use, whether it is **Your wording** or the **Standard wording**, and whether it is
**Recorded**. Until it is recorded, the receptionist reads it out at the start of each call. It is recorded again in
the background whenever the wording, the receptionist's name, the organisation's name, the voice or the live AI model
changes.

**Play this notice on calls** is on by default. Unticked, calls open straight into the receptionist with no AI or
recording disclosure. That is the organisation's own compliance decision: in many places telling callers they're
speaking with an AI, and that the call is recorded, is a legal requirement.

### Knowledge

Settings → **Knowledge** (under Receptionist) is what the receptionist knows about your organisation, such as its
products, services, prices and policies, and answers callers from. "View knowledge" (`knowledge.view`) opens the page
and Ask Keevah; adding, changing and removing need "Add and edit knowledge" (`knowledge.edit`). Owners, Admins and
Managers have both; Receptionists and Staff have neither.

It has three kinds of source:

- **Documents**: PDF or Word (.docx) files, up to 20 MB each and 50 in all. Press **Upload a document** and choose
  the file. Keevah checks it really is a PDF or Word file ("Upload a PDF or Word (.docx) file.") and reads it in the
  background. Its status reads **Reading…**, then **Ready**, **Read with gaps** (part of it couldn't be read) or
  **Couldn't read**. Scanned or image-only pages aren't read, as there is no text recognition. To replace a
  document, **Remove** it and upload the new version.
- **URL links**: a web page and the pages beneath it, up to 10 links and 200 pages each. Type the **Web address**
  and press **Add a URL link**. Keevah reads the pages beneath the address you gave, and no other site. If that
  address redirects to another site, it follows it and reads the pages beneath the new address. It obeys the site's
  `robots.txt`, and refuses internal or private addresses. It doesn't run a page's JavaScript: a page that
  gave little text is flagged **Little text**, and is best added as a note. **See the pages and text** lists every
  page read, and **View text** on a page shows exactly what Keevah read from it. A link is read once: press
  **Update** to read it again.
- **Notes**: short facts in your own words, up to 1,000 characters each and 100 in all. Press **Add a note**, type
  it under **Note**, and press **Save note**. **Edit** and **Remove** are on each note. A note wins over documents
  and URL links when they disagree, so use one to correct what a document gets wrong.

**On a call**, the receptionist answers only from her instructions and your own documents, URL links and notes,
never from general knowledge. While looking something up she says she'll check, then answers in a sentence or two. She never makes up an
email address, phone number, website, name or address: she gives them only exactly as they are written in her
instructions or in what she found, and otherwise says she doesn't have them and offers to take a message or put the
caller through. Nothing here is ever shared with another organisation. An organisation with no knowledge gets no
lookup at all.

**Questions to answer**, at the top of the page, lists the questions callers asked in the last 30 days that the receptionist couldn't find in
your knowledge, with how often each was asked, and nothing about who asked (email addresses and phone numbers are
blanked out). Press **Answer** to write the answer as a note, or **Dismiss** to clear it; a question comes
back if it is asked again.

Your material is under three tabs: **Documents**, **Links** and **Notes**.

**Ask Keevah**, beside them (below the questions on a phone), puts a question the way a caller would and shows the answer from the same
search a caller's question gets; the receptionist's own words on a call may differ slightly. **Show the passage it
came from** (or **Show the 3 passages it came from**) shows what it found. Type the question and press **Ask**: use it
to check an answer before a caller asks. Each person can ask 10 questions a minute.

### Opening hours

Settings → **Opening hours** (under Receptionist). Changing the hours needs "Edit opening hours" (`settings.hours`):
Owners, Admins and Managers, unless they're limited to some departments. The **Time zone** on the same page needs
"Edit reception settings" (`settings.reception`): Owners and Admins, and any role given it. Without it the page says
"Only an owner or admin can change it."

1. Open **Settings**, then **Opening hours**.
2. Check the **Time zone**. Opening hours use it, and the receptionist is told the local time on every call.
3. Tick **Set opening hours**. Unticked, Keevah is always open: calls can be transferred at any time.
4. For each day, tick the day to open on it and set the time it opens and the time it closes (one period a day). An
   unticked day shows **Closed**.
5. Press **Save changes**. A day must open before it closes, so the same time twice is refused too ("Monday must open
   before it closes."), and a day's hours can't run past midnight.

**What happens to calls while you're closed.** Outside opening hours, and on closed days, the receptionist still
answers calls, but:

- she doesn't put callers through to a department or to anyone on the staff list. She offers to take a message and
  tells the caller when you reopen, for example "tomorrow at 09:00";
- a caller who presses 0 still rings the fallback extension;
- a colleague calling from their own extension is still greeted by name, and a caller returning a colleague's missed
  call is still put through (see Return calls);
- staff can still take a call in progress to their own phone, or send it to the fallback, from the dashboard.

There are no holiday dates: only the weekly days above.

### Waiting audio

Settings → **Waiting audio** (under Receptionist): what callers hear while they wait for a person, that is while the
receptionist checks with a colleague on a warm transfer, and while staff take the call or send it to the fallback.
Changing it needs "Edit reception settings" (`settings.reception`): Owners and Admins.

1. Open **Settings**, then **Waiting audio**.
2. Under **What callers hear**, choose one:
   - **Hold tone** (the default): a soft tone every few seconds, so callers know the line is still open. **Play**
     plays it.
   - **Built-in music**: calm music made by Keevah for phone lines. Choose a track (**Calm piano**, **Soft acoustic**,
     **Light corporate** or **Ambient**); each has its own **Play** button.
   - **Your own audio**: music you uploaded (see Uploads, below). Choose one of your uploads.
   - **Silence**: not recommended, as callers may think they've been cut off and hang up.
3. If you like, add **Waiting messages**: short messages played between the music, such as "Thanks for waiting,
   we'll be with you shortly." Press **Add a typed message** and type it (one line, up to 200 characters), or **Add a
   recording** and choose an uploaded message. Up to 5 messages, which take turns. Set **Play a message every**, from
   15 to 300 seconds of music between messages (45 to start with).
4. Press **Save changes**.

A typed message is spoken in the receptionist's voice. It is recorded in the background after you save, and until it
is ready it is left out of calls ("Being recorded in the receptionist's voice…").

**Uploads**, on the same page: uploading and deleting a file happen at once, but choosing an upload for callers to
hear (under What callers hear, or as a recorded message) takes effect only when you press **Save changes**.

1. Under **File**, choose an MP3, WAV, M4A or OGG file, up to 20 MB and 10 minutes. (A server without the ffmpeg
   converter takes WAV only, and the page says so.)
2. Under **It's**, choose **Music, to play on a loop** or **A message, to play between the music (up to a minute)**.
3. Tick **I have the rights to use this audio on calls**, then press **Upload**. Keevah converts the file for phone
   lines ("Converting…"): one channel, the volume evened out and the silence at either end trimmed.

An organisation can keep up to 20 uploads. The bin button beside an upload deletes it, for good. An upload in use
can't be deleted: choose something else in its place and save first.

**Test call**, also on the page: type an **Extension to ring**, choose what to **Play** (the organisation's waiting
audio or a department's), and press **Ring**. Keevah rings the extension, plays the saved waiting audio with a message
if there is one, and hangs up. It plays what is saved, so save your changes first. Test calls, these and Setup's
together, go one at a time and at most 5 an hour for an organisation, and an Admin can ring only extensions and local
UAE numbers.

**Each department's own.** On Settings → **Departments**, **Waiting audio by department** lets a department play
something else: **The organisation's waiting audio** (the default), **Hold tone**, one of the built-in tracks, one of
your uploads, or **Silence (not recommended)**. When a department has its own, **Play the waiting messages between it**
says whether the organisation's waiting messages play there too. The same permission applies.

When the phone system itself has the call (a cold transfer, a caller pressing 0, or the way to the fallback), callers
hear the same audio, where Keevah looks after the phone system's music-on-hold settings: a cold transfer to a
department plays that department's choice, and pressing 0 and the fallback always play the organisation's. Silence
with no messages gives ringing there, and staff dialling out to an outside number always hear ringing. Where Keevah
doesn't look after those settings, callers hear the phone system's own music on hold.

### Departments and transfers

Settings → Departments. Each department has a name, an extension and two choices:

| Field | Choices | Rule |
|---|---|---|
| Rings | Department · Fallback | **Department** rings the department's own extension (the start). **Fallback** rings the organisation's fallback extension instead, so one person can take several departments' calls; the receptionist still tells the caller she's putting them through to the department (Sales, say), the call log still shows that department, and the transfer follows the Transfer choice below. Fallback needs a fallback extension (the API refuses with "Set a fallback extension before sending a department's calls there."); with none, the call rings the department's own extension. |
| Transfer | Cold · Warm | **Cold** puts the caller straight through. **Warm**: the receptionist asks the colleague first. Use Cold for ring groups, queues or menus, where nobody can answer a question. |

On a wide screen each choice is an icon: a building for Department, a life buoy for Fallback, a snowflake for Cold and a flame for Warm. Point at one, or move to it with the keyboard, to see what it does. On a narrower screen the words show beside the icons. The Staff directory's **Send notes** works the same way: a crossed-out circle for Never, an envelope for Always and a question mark for Ask them.

- **The receptionist never tells callers to press 0.** She offers to put them through to a department herself (or to take a message). Pressing 0 still works where Let callers press 0 is on.
- **Existing departments are Warm and ring their own extension.** Call notes aren't a department setting: each person in the Staff directory has their own **Send notes** (see Call notes below).
- **Who can edit:** Owners, Admins and Managers (unless limited to some departments) of their organisation, and super admins. Staff can't open these pages. Changes appear in the audit log with the before and after.
- **One try per department per call.** A department that didn't take the call, or didn't answer, isn't rung again in that call; the receptionist offers a message.
- **What the caller hears on a warm transfer:** the receptionist says she's checking and the waiting audio plays (the department's own, or the organisation's; a soft hold tone unless changed). If the colleague takes the call, the caller is put through. If not, the receptionist comes back and offers to take a message.
- **What the colleague hears:** the receptionist waits for a person to speak, says who's calling (the name the caller gave; if they gave none, the name their number is saved under in Contacts or from an earlier call, said as "the number is saved as…"; and the caller's number) and why, and asks whether they'll take the call (and, when they're set to be asked, whether they want the notes by email). Only a yes puts the caller through. She says nothing until she has heard the colleague's whole greeting. She's built to recognise voicemail, recorded menus, queue messages and music, count them as no answer and leave no caller details; no one speaking within a few seconds is no answer too. That check is the AI's own judgement with an English phrase list behind it. It catches the usual greetings but isn't a guarantee, so use Cold where a recording can answer. About 8 seconds of silence after she asks counts as a no. The colleague's words aren't recorded.
- **Call logs** show each call's transfer attempts, for example "Sales didn't take it · Support no answer · message taken". The list shows the last outcome. "Didn't take it" also covers a caller who hung up while the colleague was being asked.
- **Notes emails** go after the call (see Call notes below). They hold the same content as the call summary email, with the transcript only if the organisation includes transcripts. The subject is "Call notes: {caller} for {person or department}", with "[Test call] " in front for Setup's test call.
- **Upgrade:** warm transfers need the `[keevah-consult]` context in `extensions.conf` and a `dialplan reload` (see the README). Until then colleagues' phones may still ring and go silent when answered, every warm transfer counts as no answer, and the receptionist offers the caller a message. The telephony log warns once per call, naming `[keevah-consult]`. The old whisper-style warm transfer (the staff member hearing a recorded summary) is gone, and so are `WHISPER_SOUND_DIR` and the System page's "Transfer announcements folder" check.
- **Upgrade for meetings:** meetings arrive with the Meetings switch (Settings → Receptionist), which is off until an admin turns it on, so this can be done first. **Updating does this for you:** the installer, including an update from System health, runs the script below. **To run it by hand:** on the Keevah server run `sudo bash scripts/fix-asterisk.sh` (add `--check` to only see what is missing). It adds `[keevah-consult]` and `[keevah-meeting]` if they are missing, gives Keevah's manager user `call,originate,system,reporting`, keeps a dated copy of each file it changes, reloads Asterisk and checks the result; running it again changes nothing. It never edits a section you already have, and tells you when your `[keevah-meeting]` is an older copy. System health also shows a "Meeting dialplan" row when the context is missing or an older copy. It likewise shows a "Warm transfer dialplan" row when `[keevah-consult]` is missing: a warm transfer then rings the colleague, whose phone goes silent when answered, and the caller is offered a message. The manual steps follow. Copy the `[keevah-meeting]` context from `asterisk/extensions.conf.example` into `extensions.conf`. Check that `asterisk -rx "module show like confbridge"` shows `app_confbridge.so` running. Add `reporting` to the `[keevah]` user's `write` in `manager.conf`, so Keevah can see who is in the room. Then run `dialplan reload` and `manager reload` (see the README). Without `[keevah-meeting]`, a person rung into a meeting hears nothing and counts as no answer. Without `reporting`, Keevah can't see who is in the room, and the telephony log says so once. **Upgrade for Keeva in the room:** add the new `keeva` exten in `[keevah-meeting]`. If you copied that context before this release, add these three lines together at the end of the `[keevah-meeting]` context and run `dialplan reload`: `exten => keeva,1,NoOp(Keeva taking notes)`, ` same => n,AudioSocket(${KEEVAH_NOTES_UUID},127.0.0.1:9092)`, ` same => n,Hangup()`. Keeva needs it to join a meeting's room; without it, notes can't start and the meeting carries on. Keevah sends the notes id as `_KEEVAH_NOTES_UUID`, with the underscore, so the other half of the Local channel can read it as `${KEEVAH_NOTES_UUID}`. **Upgrade for the notice each joiner hears:** if you copied `[keevah-meeting]` before this release, add these two lines at the top of the `join` exten, right after its first line, and run `dialplan reload`: ` same => n,AGI(agi://127.0.0.1:4573/meeting-notice,${KEEVAH_MEETING_ROOM})` and ` same => n,TryExec(AudioSocket(${KEEVAH_NOTICE_UUID},127.0.0.1:9092))`. When notes are on, everyone who joins hears "Keeva, an AI assistant, is taking notes on this call." before they enter the room; without these lines they join without it. Keeva also always plays the notice herself when she joins, so the people already in the room hear it either way.

### Sending a live call to the fallback (issue #16)

Settings → Departments → Fallback extension → "Let staff send live calls to the fallback". Off by default, for each organisation; it needs a fallback extension.

- **Who:** owners, admins, managers, receptionists and super admins (the `calls.take_over` capability), and any role with it. Staff can't.
- **Where:** open a call in progress from Live calls on the dashboard → "Send to fallback (ext 100)" → confirm.
- **What the caller hears:** Keeva says she's putting them through, then the waiting audio (the hold tone unless the organisation chose otherwise) while the fallback rings. The caller is connected only once someone answers. If nobody answers within the organisation's ring time, Keeva comes back and offers to take a message. It uses the warm-transfer wiring (`[keevah-consult]`) with no question asked, so nothing new is needed in `extensions.conf`.
- **One person at a time.** A second person gets "Sam Lee is already putting this call through", and the call shows who is doing it. While it rings, Keeva can't transfer or end the call herself; a caller who presses 0 still goes to the fallback.
- **Records:** the call log says "Sent to the fallback by Sam Lee" (or "Sam Lee tried to send it to the fallback · no answer"), and how it ended reads "A member of staff took it from the dashboard". The audit log records "Sent a live call to the fallback" with the extension and whether anyone answered.
- **If it can't reach the phone service:** the dashboard says so, and the call stays with Keeva. (The dashboard reaches the telephony service on a port open only on the server itself, `TELEPHONY_CONTROL_PORT`, 4580 by default.)

### Frustrated callers (issue #42)

Settings → Voice and greeting → "Notice frustrated callers". On by default, for each organisation. Changing it needs
"Edit reception settings" (`settings.reception`) and is audited like the other reception settings.

- **The signs:** the caller asks for a person, repeats themselves, says they're unhappy, sounds upset, or Keeva
  couldn't help them twice. Keeva notices these herself and flags the call. Keevah also reads the transcript for a
  caller asking for a real person (a human, an agent, a manager; asking for a department doesn't count), the same
  request said twice, and Keeva saying twice that she doesn't have the information. Calls from a colleague on the staff
  list aren't checked this way. A raised voice isn't measured, because phone lines even out the volume; Keeva hears the
  caller's tone.
- **What Keeva does then** ("What the receptionist does then"):
  - **Offer to put them through** (default): she apologises and offers a person, or an urgent message.
  - **Put them through automatically**: she puts them through at once, to the department that fits if she knows it,
    otherwise to the fallback extension (rung once, like Send to fallback, with the waiting audio).
  - Either way, if nobody answers, the office is closed or the line can't transfer, she takes an urgent message.
- **Live calls:** the call shows a red **Needs attention** badge with an icon and the reason, and its dialog asks a
  receptionist to take the call or send it to the fallback. It stays until the call ends.
- **Call logs:** a **Needs attention** badge, "Why it needed attention" on the call's page, the filter "Only calls that
  needed attention" (`?needs_attention=true`, with the call-log read permission) and a `needs_attention` CSV column.
  The reason is kept encrypted, like the transcript.
- **Records:** a put-through to the fallback reads "Sent to the fallback by Keeva" (or the receptionist's name).

### Taking a live call to your own phone (issue #17)

The same switch as sending to the fallback ("Let staff send live calls to the fallback", Settings → Departments)
turns this on: with it off, both buttons are hidden and the API refuses both.

- **Who:** anyone whose role has "Take a call to their own phone" (`calls.take`): owners, admins, managers,
  receptionists and the organisation's own roles that include it. Staff can't. Super admins aren't members, so they
  have no extension and can't take calls.
- **Your extension:** each person has one per organisation, since an extension belongs to that organisation's phone
  system. An Owner or Admin sets it on the person's Members entry (it suggests the Staff directory's extension when
  the names match), or the person sets it on My account → Your extension ("My extension in Harbourline"). Digits
  only, up to 15.
- **Where:** open a call in progress from Live calls → "Take call (ext 204)". Someone without an extension is asked
  for one there; it's saved and the call is taken. The button says "Ringing your phone (ext 204)…" while it rings.
- **What the caller hears:** as for the fallback: Keeva says she's putting them through, the waiting audio plays while
  the extension rings, and the caller is connected once it's answered. Unanswered, Keeva comes back and offers to
  take a message.
- **One person at a time,** shared with Send to fallback: whoever presses second gets "Already taken by Sam Lee".
- **Records:** the call log says "Taken by Sam Lee (Receptionist) at 10:42" (or "… tried to take it · no answer"),
  and the audit log records `live_call.taken` with the extension, whether it was answered and the person's role.
- **API:** `POST /api/live-calls/{call_uuid}/take` (409 `{"code": "no_extension"}` with no extension;
  409 when it's switched off or someone else has the call); `GET /api/live-calls/options` says what the person may
  do with a call in an organisation; `PUT /auth/organisations/{id}/extension` sets your own extension.

### On a phone (issue #56)

Below 768 px wide, a tab bar runs along the bottom: Dashboard, Calls, Messages (with how many are waiting to be
returned) and More. While anyone is on the line, a strip above it says "N on the line now" on every page. Tap it to
open the live calls, then **Take the call** or **Send to fallback**. The dashboard's Live calls card is hidden on a
phone, because the strip replaces it. **Messages** lists every message to return, with **Load more** and **Undo**;
it's available at every width but isn't in the sidebar. **More** lists the other pages you can use. From 768 px up
nothing changes.

### Roles and permissions (issue #17)

Settings → Access → Roles & permissions (needs "Manage roles and permissions", `roles.manage`: Owners and Admins).

- **Built-in roles** (Owner, Admin, Manager, Receptionist, Staff) are the same everywhere and can't be changed or
  deleted. Duplicate one to make a variant.
- **New role:** start from any role or from empty, give it a name and description, and tick its permissions. They're
  grouped as Dashboard, Live calls, Call logs, Messages, Knowledge, Contacts, Reception, People, Reports,
  Integrations, Privacy and Help, each with a line saying what it allows. Platform work
  (organisations, AI models, the email server, backups, AI cost, System health) stays with super admins and isn't in
  the list.
- **Nobody gives what they don't have.** Permissions you don't hold are shown but can't be ticked; the API refuses
  making, changing, deleting, duplicating with, or giving a role with any permission you don't hold, and only Owners
  (and super admins) give the Owner role.
- **A role in use can't be deleted:** "Move its 3 people to another role first".
- **Changes apply at once** to everyone with the role, without signing out: every request reads the role from the
  database.
- **Extra access for one person (#60, #61):** Settings → Members → Edit (or Invite) has an **Extra access** box under Departments, for roles without full access. It holds the thirteen permissions that can be given to a person alone: `contacts.view`, `contacts.edit`, `contacts.delete`, `appointments.view`, `appointments.manage` ("Manage appointments": Settings → Appointments, with its calendars, bookable hours and booking rules; includes View appointments), `branding.manage` ("Manage branding"), `settings.staff` ("Manage staff directory": the staff list without PINs, for example a receptionist who keeps the extension list and email addresses), `settings.sharing` ("Manage who calls can be emailed to": the staff directory's **Who calls can be emailed to** setting and nothing else), `guide.view` ("About Keevah"), `guide.ask` ("Ask for help", which includes About Keevah), `calls.meetings` ("Start meetings") and `calls.meetings_outside` ("Add outside numbers to meetings", which includes Start meetings) and `calls.resend_email` ("Email and share calls": email a call to members and staff-directory people from Call logs, for example a trusted receptionist; a transcript still needs Read transcripts) (anything else is refused with 422). Ticking Add and edit, or Merge and delete, also ticks View, ticking Manage appointments also ticks View appointments, and ticking Ask for help also ticks About Keevah, and ticking Add outside numbers to meetings also ticks Start meetings. Only permissions the person making the change holds themselves are listed and accepted (the same rule as roles; operators may give all thirteen), and only people with `members.change_role` can give them, inviting included: an invite with extras from anyone else is refused with 403. Owner and Admin keep none. They're stored in `memberships.extra_caps`, join the role's permissions at once (no sign-out), and are cleared when the person becomes an Owner or Admin. The members list shows "Contacts: view / edit / delete", "Appointments" (or "Appointments: manage"), "Branding", "Staff directory", "Emailing calls", "Sharing calls", "Meetings" (or "Meetings: outside numbers"), and "Ask for help" (or "About Keevah" when only that is given) in the access column, "What they can do" counts them, and the change is on the `user.access_changed` audit line as `extra_caps`, before and after.
- **Assigning:** pick the role when inviting someone, or on their Members entry, which shows "What they can do",
  group by group.
- **Audit:** `role.created`, `role.updated` and `role.deleted` with the permissions before and after;
  `user.role_changed` with the old and new role and their permissions. An audit line by someone with a custom role
  shows that role's name.
- **Roles as data:** the `roles` table holds the built-ins (no organisation, a key, seeded and kept in step at
  start-up from `BUILTIN_ROLES`) and each organisation's own. `memberships.role_id` points at the role; the older
  `memberships.role` is kept in step for older readers (Receptionist and custom roles read "staff" there), but every
  decision comes from the role row.

### Inviting a member

Settings → **Members** (under Access) lists the people who use Keevah for the organisation, with their role, their
status (**Active**, **Invited**, **Invite failed** or **Switched off**) and when they last signed in. Inviting needs
"Invite people" (`members.invite`): Owners and Admins.

1. Open **Settings**, then **Members**, and press **Invite someone**.
2. Type their **Full name**, **Email** and, if you like, **Phone (optional)**.
3. Choose their **Role**. Only roles you may give are listed, and only an Owner (or a super admin) gives the Owner
   role; Staff is chosen to start with. The line under the list says what the role is for.
4. If they will take live calls on their own phone, type their **Extension (optional)**: **Take call** rings it.
5. For any role but Owner and Admin, choose what they can see: **Can read transcripts**, **Can export call logs**,
   **Departments** (see Department limits, below) and, if you hold "Change people's roles", **Extra access**:
   permissions for this person only, on top of their role (see Roles and permissions, above).
6. Under **How they get in**, choose **Email an invite**, then press **Send invite**. Or choose **Set a password**,
   type their **Password**, and press **Add**: they can sign in at once, with the password you share with them
   securely.

**How they get in** shows only when Keevah can send email and knows its own address (`PUBLIC_BASE_URL`). Otherwise
you set a password for them and press **Add**.

**Set a password is for someone new to Keevah.** For an email that already has a Keevah account, Keevah refuses it:
"This person already has a Keevah account. Send an invite instead." In the dashboard, someone who already has an
account always joins from an invite, with the account they have, so adding them needs Keevah's email set up (see How
they get in, above).

**The invite email.** A new person gets "You're invited to Keevah" with a link to choose a password; someone who
already has a Keevah account gets "You've been added to … on Keevah" and joins with the account they have. The link
works once, for 72 hours. What they do with it is in the day-to-day manual, under "Joining from an invite email".

- The person shows as **Invited** until they join. **Invite failed** shows when the email couldn't be sent, and after
  their address changed or they were switched off and on again: their old link no longer works, so send it again.
- **Resend invite**, in their row's menu, sends a new link ("Invite sent again to …"); the old one stops working. It
  can be sent at most once a minute ("Wait a minute before sending another invite.").
- **Remove**, in the same menu, cancels an invite: "Their invite stops working."
- **Edit** on their row changes their role, extension and access later. For several people at once, see Uploading
  lists.

### Department limits

Anyone whose role isn't Owner or Admin can be limited to some departments. It is set on their entry: Settings →
**Members** → **Edit** (or **Invite someone**) → **Departments**. Untick **All departments** and tick the departments
they see; at least one must be ticked ("Choose at least one department, or All departments"). Setting it while
inviting needs "Invite people" (`members.invite`); changing it later needs "Change people's roles"
(`members.change_role`). Owners and Admins have both.

**What it hides.** They see only the calls offered to or about their departments: a call that tried one of them, a
call about one of them, or a call put through to one of those departments' extensions. Calls that went to no
department show only to people who see every department. This applies wherever calls show: Call logs (which says "You see calls for Sales
only. Calls with no department aren't shown."), Messages to return, the dashboard's figures and live calls, reports
and the report emails sent to them, and Appointments (only bookings made on calls they can see). The dashboard's
server status panel isn't shown to them.

**What it takes away.** Whatever their role says, they can't open Departments or Opening hours, or handle caller data
requests (one caller's calls span every department). They can't open the Staff directory either, unless it was given
to them as their own extra access. They can't add or change webhooks or create API tokens ("Only someone who sees
every department's calls can set this up: it sends or reads all of them."). A report template they share can go only
to their own departments, not to roles or other departments.

**What it never narrows.** Extra access given to the person works in full: someone given **Manage staff directory**
edits the whole organisation's staff list. Other permissions, such as blocking numbers, editing knowledge or contacts,
aren't limited by department.

**A department renamed or removed.** It stays ticked for them, shown as "No longer a department: …", until someone
unticks it. Someone still ticked for the old name keeps seeing the calls recorded under it, but not the department's
new calls: untick the old name and tick the new one. Someone ticked for the new name doesn't see calls recorded under
the old name, except calls put through to the department's extension when it kept the same one. While an old name is
still ticked, any other change to their departments is refused ("There's no
department called …"), so untick it first.

### Staff

Settings → Staff directory. The people callers can ask for by name.

**Who:** `settings.staff` (Owners, Admins and Managers, or anyone given **Manage staff directory** as a role permission or as extra access under Settings → Members) opens the page and edits the list, and uploads it (`/api/tenants/{id}/imports/staff/...` take `settings.departments` or `settings.staff`). It never gives dial-out PINs: the key buttons, the PIN filter, `staff_with_pin` in the organisation and the PIN routes all take `dial_out.manage` (Owners and Admins), so Managers don't see PINs. Staff recognition and the Departments page take `settings.departments`. `GET` and `PUT /api/tenants/{id}` accept `settings.view` or `settings.staff`; `staff_directory` takes `settings.departments` or `settings.staff`, every other field keeps its own permission. Renaming someone still removes their PIN. `settings.departments` implies `settings.staff` (`with_implied`, also applied when a stored role is read), so anyone who edits departments can always open this page, custom roles created later included; there is no upgrade step. A department limit does not narrow `settings.staff` given to one person: they edit the whole organisation's staff list. Without `settings.view`, `GET` and `PUT /api/tenants/{id}` return only the staff list and the department names and extensions (`tenant_view`, an allowlist: every other field is blank or its default), and saving a staff list does not rewrite the Asterisk config or record notices. `staff_with_pin` is filled only for people with `dial_out.manage`. Someone who cannot see PINs gets a note under a renamed person: "Renaming may remove this person's dial-out PIN, if they have one."

**Who calls can be emailed to** is a card on the same page, for people with "Manage who calls can be emailed to": see
"Who calls can be emailed to" below.

| Field | Rule |
|---|---|
| Name | As said on the phone, for example "John Smith". Up to 50 characters: letters in any language with their accents, spaces and `. ' -`, starting with a letter ("Use letters for the name."). Each name once per organisation, whatever its capitals or spacing ("There's already someone called John Smith.", shown on the later row). |
| Extension | Digits, up to 15. Two people can share one, such as a shared desk phone. |
| Department | One of the organisation's departments, or None. |
| Email | Optional. A valid address, up to 254 characters, used once in the organisation whatever its capitals ("{email} is already used by {name}."). Saved with the domain in lowercase and spaces trimmed. Call notes go here. |
| Send notes | Never (the start) · Always · Ask them. Always and Ask them need an email ("Add an email for {name} before sending them call notes."). Ask them isn't offered in a Cold department, where nobody is asked ("{name} can't be asked about notes: …"). |

- **Up to 200 people** per organisation ("Up to 200 people.").
- **A person takes calls the way their department is set up:** Cold or Warm. Someone with no department is Warm. Their call notes are their own Send notes, not their department's.
- **Asking for someone:** during opening hours the receptionist knows who she can put through by name, with their departments. If more than one person matches the name a caller gives ("John", with two Johns), she asks which one, naming their departments. If the caller asks for someone who isn't listed, she says she can't find them and offers a department that fits, or a message. After hours nobody is offered by name.
- **On a warm transfer** the receptionist asks the person by name whether they'll take the call.
- **When the person can't take it**, the receptionist offers their department instead, or a message for them. The department is only offered, never rung unless the caller agrees. Each person is tried once per call, and their try doesn't use up their department's one try; once the department itself has been tried, only a message is offered.
- **Renaming a department** in Settings → Departments moves its people with it. **Removing a department** asks first and says how many people are in it ("1 person in billing will have no department."); they're left with no department. An API save that renames or removes a department without sending the staff list also leaves its people with no department.
- **Who can edit:** the same people as departments: admins (their organisation) and super admins. The audit log says the staff list was edited ("Staff edited"), never who is on it.
- **Call logs** name the person: "Put through to John Smith (Billing) · warm · accepted", or "Sam Lee no answer" for someone with no department.
- **Notes emails** for a person go to that person only, at their own email, with the subject "Call notes: {caller} for John Smith". Someone with no department gets notes too.
- **Dashboard:** a call put through to a person counts under their department on the **Put through to staff** tab, and under their name on the **Put through to people** tab, which is shown when anyone was put through by name (up to ten rows, the quietest people together on the last). Both count from the call's own record, so renaming or moving someone later doesn't change past figures.
- **Upgrade:** people added as departments to get around the old 50-department limit stay departments. Move them to Staff by hand.
- **Warnings:** under the list, "Check these extensions" names anyone with no extension, an extension that isn't digits only, an extension that isn't the **Extension length** set under Staff recognition, and extensions shared by two or more people (the receptionist then asks which of them is calling). They're warnings: a shared extension still saves.

### Call notes

Call notes go to people, not departments (#74). Each person in Settings → Staff directory has **Send notes**:

| Choice | What happens |
|---|---|
| Never | No notes (the start). |
| Always | Notes after every call put through to them, and after every call put through to their department. |
| Ask them | On a warm transfer the receptionist asks whoever answers whether they want the notes; a yes sends them. Not offered in a Cold department. |

- **A caller asks for a person:** the notes go to that person, and only to them.
- **A caller is put through to a department:** the notes go to everyone in it on Always. If anyone in it is on Ask them, the receptionist asks whoever answers, and a yes sends the notes to the people on Ask them too.
- **Nobody gets the same notes twice**, however many transfers a call had.
- **Who calls can be emailed to** (below) applies: someone it doesn't allow gets nothing, and the audit log says so (with their name). A failure is recorded in the audit log as an email failure, as are notes for someone with no email. The logs name the call, never the address.
- **Changes to Send notes** are in the audit log as "staff.send_notes_changed", with the person, before and after.
- **Upgrade from a department notes email:** the update moves each department's notes email to the person in the Staff directory with that email, with the department's choice (a cold department's ask becomes Always), unless they already have their own. An address that matches nobody keeps getting that department's notes, and a named person's in it whose own Send notes is Never, so nothing stops arriving. Settings → Departments lists these under **Call notes now go to people**. Give the address to the right person in the Staff directory (it moves to them when you save), or press **Stop sending**.

### Who calls can be emailed to

A card on Settings → Staff directory decides who from the staff directory **Email to a member** offers on a call's
page. Members of the organisation can always be sent a call; this is only about the staff directory. Choose one, then
press **Save changes**:

- **Nobody on the staff directory**: calls can be emailed to members only. The dialog then says "Emailing calls to
  the staff directory is turned off."
- **Staff at your own domains** (where every organisation starts): someone is offered only when their email address is
  at a domain that someone who can invite members (Owners and Admins, or a role with "Invite people") already signs in
  with, and never at Gmail, Outlook or another public email provider. Editing the staff list can't send a call anywhere
  new.
- **Everyone on the staff directory**: anyone on it with an email address, at any domain, Gmail and Outlook included.
  The card warns: "Anyone who can edit the staff directory can then choose where a call goes."

In every mode an address with accented or non-Latin letters isn't offered, and someone whose address is a member's is
listed under Members instead. Staff-directory people never get a link to the call, and get the transcript only while
**Staff-directory people can be sent the transcript** is on.

**Staff-directory people can be sent the transcript** (below the three choices; off for every organisation): lets
"Email this call to a member" include the transcript for staff-directory people too. While it is on the card warns:
"Transcripts then leave Keevah by email, word for word, to people with no Keevah account." Turning it on needs
"Manage who calls can be emailed to" and Read transcripts (someone without transcripts sees "Only someone who can
read transcripts can turn this on."); turning it off needs only the first. While **Nobody on the staff directory** is
chosen it can't be turned on ("Turned off: calls can't be emailed to the staff directory."). Members are still sent the
transcript only if they can read transcripts themselves, and the sender needs Read transcripts too. Each change is an
audit line, "Changed whether staff-directory people can be sent the transcript", On or Off (`tenants.staff_transcripts`,
`tenant.staff_transcripts_changed`). Transfer notes are unchanged: they follow **Include the transcript in summary
emails**.

**Who can change it:** "Manage who calls can be emailed to": Owners and Admins have it, and they can give it to anyone
in a role or as extra access under Settings → Members. A department limit doesn't narrow it. Managers, and anyone with
only "Manage staff directory", don't see the card: being able to edit the staff list isn't enough. Someone with only
"Manage who calls can be emailed to" sees the card but not the staff list.

**Recorded:** each change is a line in the audit log, "Changed who calls can be emailed to", with the new choice and
the one before, for example "Everyone on the staff directory · before: Staff at your own domains".

**Restoring a backup** taken before Keevah had this setting puts every organisation back on **Staff at your own
domains**, whatever it had been switched to since.

### Find, filter and sort long lists (#52, #53)

Members, the Staff directory and Departments each have a find box, a **Filter** menu and sortable column headings.

- **Find** narrows the list as you type, with no button. It ignores capitals and accents and works in Arabic. It looks at name, extension, department and email (Members also match the role; Departments match name and extension).
- **Filter** menu, one group per question. Choices within a group match either (Warm or Cold); different groups must all match.
  - **Members:** role; access (can read transcripts, can export, all departments, some departments); status (Active, Switched off, Invited). A failed invite counts as Invited.
  - **Staff directory:** department; PIN set or not set (only with `settings.departments`); has an email or none; extension warnings.
  - **Departments:** Transfer (Cold, Warm); Waiting audio (has its own, or uses the organisation's).
  - **Staff directory:** also Call notes (Never, Always, Ask them).
- **Count line:** while the find box or a filter is in use, "Showing {visible} of {total}" with a **Clear** button.
- **Sort:** click a heading to sort by it (names A first); click again to reverse. The heading says which way it sorts (`aria-sort`, and an arrow), and a screen reader hears "Sorted by {column}, A to Z".
- **Remembered for the visit:** find text, filters and sort are kept in the browser tab (`sessionStorage`, key `ng:list:{page}:{organisation}`), per organisation, so editing a row and coming back finds the list as you left it. A filter choice that no longer exists is ignored.
- **In the Staff directory and Departments** (lists inside a form): find, filter and sort never change the order the list is saved in. **Add** clears the find box and filters first, so the new row shows. A row with an error always shows, even if the filter would hide it. While you edit a row, the list holds its order, so the row doesn't jump or vanish under you.
- **Staff directory lines:** one line per person with their email, a **PIN** key button (strong when a PIN is set, faint when not; "PIN set" or "No PIN" for a screen reader; the PIN itself never reaches the browser) and a warning icon when their extension needs a look. The warning's text is its name and tooltip.

### Uploading lists (#51)

Departments, the Staff directory and Members can each be filled from a CSV or Excel file. Upload list and Download sit next to the find box (on Members, beside **Invite someone**). Only people who can change that list see Upload list and the template and current-list downloads: `settings.departments` for Departments, `settings.staff` for Staff, `members.invite` together with `members.view` for Members. Everyone who can see a list can download **Shown rows (CSV)**: the rows the find box and filters leave, made in your browser.

- **How it works:** choose the file and Keevah shows every row first, as New, Update, No change or Error, with the reason for each error. Nothing is saved until you press **Apply**. Use **Errors only** under Filter to see just the problems, and **Download rows with errors** to get them as a CSV with a Problem column, fix them and upload again. Choosing the same file again reads it again.
- **Two modes:** **Add new only** is the default and leaves everyone already in the list alone. **Add and update** also changes the rows that match someone already there.
- **Columns** (the first row of the file; capitals and spaces in the headings don't matter, and the Download template button gives you a file with them):
  - **Departments:** Name, Extension, Transfer (warm or cold, optional). An older file's Notes email column still uploads; it's ignored, and the preview says so.
  - **Staff:** Name, Extension, Department, Email. People are matched by name, ignoring capitals and spaces.
  - **Members:** Name, Email, Role, Extension, Departments. People are matched by email. Separate several departments with `;`.
- **Department names are tidied.** The upload trims the name, makes it lower case, and turns each run of spaces and hyphens into one `_`: "Sales Team" and "sales-team" both become `sales_team`. The result must start with a letter and use only letters, numbers and `_`, up to 50 characters, or the row is an Error. A department in a Staff or Members row is matched the same way.
- **Limits:** a file up to 1 MB and 1,000 rows, the first sheet only, a CSV saved as UTF-8 (the Excel option "CSV UTF-8"). An organisation can have 200 staff and 50 departments. New rows past a limit are Errors ("Over the 200-person limit"), and the preview says how many.
- **Uploads only add or update. They never remove** a department, a person or a member, and they never touch a PIN. Someone missing from the file stays as they are.
- **A blank cell keeps what is saved.** On an update, an empty Transfer, Email or Send notes (or any empty optional cell) leaves the stored value alone. Members are the exception: a blank Departments cell means all departments, so on an existing member it sets them to all departments. Name changes for existing members aren't made by an upload: names are changed by the person.
- **Formulas are read as text.** A cell that starts with `=`, `+`, `-` or `@` is never calculated, and an Excel formula cell is read as the value Excel last saved. Downloads put a `'` in front of such cells so Excel doesn't run them, and an upload takes one leading `'` off again, only when `=`, `+`, `-` or `@` follows it.
- **Members follow the usual rules.** A new row sends an invite like **Invite someone**; a file can invite at most 200 new members, and new rows past that are Errors ("Invite at most 200 new members in one file."); the role must be one you may give; an Admin can't make an Owner; the organisation always keeps an Owner. A row that changes an existing member also needs `members.change_role`, otherwise it's an Error ("You can't change existing members' access."). Your own row shows as **No change** when it matches what you have, and is an Error ("Change your own access from another Owner or Admin.") when it doesn't. Members are saved one row at a time, so if some rows fail the rest are still saved, and the dialog stays open listing the rows that weren't. A row that fails for an unexpected reason is listed as "Couldn't save this row. Try again." and the rest still go through.
- **Unsaved changes first.** On Departments and Staff, Upload list is off while the page has unsaved changes ("Save or discard your changes first."), because an upload saves at once. After Apply the page shows the saved list.
- **Limit on use:** 20 previews and 20 applies an hour for each person, for each list (the template and current-list downloads aren't counted).
- **Audit log:** one line per Apply, `import.departments`, `import.staff` or `import.members`, with the file name, the mode, and how many were added, updated and skipped.

### Staff recognition

Settings → Staff directory → **Staff recognition**. Someone on the staff list calling from their own extension is greeted by first name ("Hi John") and treated as a colleague, at any hour; on a shared extension the receptionist asks which of them it is.

- **How it matches:** the telephony service reads the caller ID the phone system sends as digits only, whatever it comes wrapped in (`sip:1023@pbx`, `"John Smith" <1023>`, `PJSIP/1023-0000002a`, `+971 4-234 1023`; `unknown` or `anonymous` is no number), and compares it with each person's extension, also as digits. The extension itself always matches. Then, in this order:
  - **Prefixes to take off** (optional, up to 10, digits only, up to 15 each, with a comma between them; spaces, dashes and + are dropped on save): a caller ID that is a prefix followed by an extension matches, so `9` lets `91023` match 1023, and your main number `+971 4 234` lets `+97142341023` match it. The longest prefix is tried first.
  - **Extension length** (optional, 2 to 10): a longer caller ID matches by its last that-many digits, for a phone system that sends staff calls as a full number. An outside number ending in the same digits is then greeted as that person too, so prefixes are the safer choice where they work. Empty: the extension only.
  - **Recognise staff by the caller ID name** (off by default): when the number matches nobody, a caller ID name that is someone's full name on the list matches them, ignoring capitals, spaces, digits and anything in front such as a ring group's name ("Sales: John Smith").
- **The greeting is the opening:** the receptionist's first turn on the call is the colleague greeting itself, not just a rule in her instructions, so she opens with "Hi John" every time. When she has to say the AI notice herself (its recording is missing), she says it word for word first, then greets them. After the recorded notice she greets them straight away.
- **Only the greeting:** the caller ID can be faked from outside lines, so it never gives anyone more. Dialling out always needs the person's dial-out PIN, checked by the backend.
- **Test recognition:** enter a caller ID as the phone system shows it (and, optionally, its caller ID name) and press **Test**: "Recognised as John Smith (their extension, after a prefix).", "Shared by John Smith and Sam Lee: …" or "Not recognised: the receptionist answers as for an outside caller.", with the digits it read. It uses the list and settings on the page, saved or not, by the same rules as a call (`POST /api/tenants/{id}/staff-recognition/test`, for people who can edit the staff list). It saves nothing.
- **Every call records it:** Call logs show **Caller ID received** (exactly as the phone system sent it, with its caller ID name) and **Staff**: "Recognised as John Smith (by their extension after a prefix)", "Shared extension: John Smith or Sam Lee", "Not recognised", or "Not recognised: the staff list wasn't loaded". A live call's card says "Recognised as John Smith" for a colleague, and its details show both lines. Calls from before this version show neither. The telephony log has the raw caller ID, the name and the result for each call at debug level, and a warning when a call's settings came without a staff list.
- **A broken entry doesn't stop calls:** a staff list entry saved before a rule tightened, that the telephony service can't read, is left out of the call's settings (with a warning in the backend log) instead of failing them, which used to send every call to the fallback extension.
- **Who can change it:** `settings.departments` (the staff list itself also opens to `settings.staff`, but not these options). The audit log records the changes like other settings.

### Dial-out PIN

Each saved person in Staff has a **key** button at the end of their line. It opens a small dialog to set, change or remove their dial-out PIN, and its tooltip says "PIN set" or "No PIN". A new or renamed person is saved first; until then the key is faint and says so.

- **The PIN:** 4 to 6 digits ("Use 4 to 6 digits."). Easy ones such as 1111, 1234 or 654321 are refused ("Choose a PIN that's harder to guess."). It's never shown again, only changed or removed, and it never appears in a toast, a log or the audit log.
- **It acts at once,** apart from the page's Save. A person not saved yet, or renamed and not saved, shows "Save first". **Renaming or removing someone removes their PIN**, so a renamed person needs a new one.
- **What it's for:** staff calling from their own extension can ask the receptionist to dial an outside number when **Call handling → Staff can dial outside numbers through Keevah** is on. They key in the PIN on their phone and press #. People without a PIN can't dial out.
- **Call handling** also has an optional **Outside line prefix** (up to 4 digits, shown once dial-out is on) for a phone system that needs, say, 9 before an outside number.
- **Who can change them:** admins (their organisation) and super admins. The audit log records `staff.pin_set` and `staff.pin_removed` with the person's name.

### Contacts

Settings → **Contacts** (needs **View contacts**, `contacts.view`: Owners and Admins, and anyone given it as a role permission or as extra access). Callers who gave their name on a call, the outside numbers staff can ask Keevah to dial by name, and contacts an admin added.

- **The list** shows each contact's name, where it came from (**From a call**, **Dial-out** or **Added by an admin**), its number (as dialled in the UAE: 050 123 4567, 04 234 5678; other countries as +44…), the numbers merged into it, its last call and number of calls, and when it was last dialled, by whom and how many times. Search finds a contact by name or by any of its numbers however it's typed; the filter shows one source at a time.
- **Their calls:** the number of calls, and **See their calls** in the row's menu, open Call logs filtered to the contact's number.
- **Filled in by dial-outs:** each number staff dial is saved with the name they gave, or as the number when they gave none, marked Dial-out. Dialling it again updates its count; it's never added twice.
- **Add, Edit and Delete:** a name (up to 80 characters: letters, digits, spaces and `. ' - & , ( )`, each once per organisation) and a UAE mobile or landline number, each number once. A contact saved from a call keeps its own number (from any country) when only its name changes. Delete asks first. Up to 1,000 contacts added by admins or dialled by staff per organisation; contacts from calls don't count towards that (up to 5,000 of them). A deleted number dialled again is saved again.
- **Who can do what:** `contacts.view` opens the page and the list; `contacts.edit` (Add and edit contacts) adds **Add contact**, **Edit** and **Use it** or **Keep** on a suggested name; `contacts.delete` (Merge and delete contacts) adds **Merge** and **Delete**. Edit and delete always include view. The Returning callers card and the links to Dialling out need `dial_out.manage`. A person can be given these without a role change: see **Extra access** under Roles and permissions.
- **Merge:** two contacts for the same person become one. The one you opened keeps its name and number; the other's numbers, calls and dial-outs move to it, and the other is deleted. Calls from any of its numbers are recognised as the contact.
- **The audit log** records `contact.created`, `contact.updated`, `contact.merged` and `contact.deleted` with the name and number, and `contacts.caller_settings_changed` with what changed.

#### Keeping contacts and their details (issue #68)

- **Keep a contact** so it is never removed: data retention never deletes a kept contact, and a caller data request leaves it alone. Contacts added by hand or dialled are kept on upgrade. Select several contacts in the list to **Keep** them or **Let expire** together. Needs **Add and edit contacts**.
- **Details:** each contact can hold a company, email, job title and notes. **Notes are for staff only** and are never said to callers. Click a contact to open its details panel.
- **Other numbers:** up to 4 more numbers, labelled Mobile, Office, Home or Other. A call from any of them is recognised as this contact.
- **How to say it:** a respelling of the name (for example "shiv-awn" for Siobhan) that Keeva uses on calls. It is never shown as the name. **Play** has Keeva say it in your organisation's voice so you can check it (10 a minute per person).
- **How to say names** card: for names that aren't contacts, up to 100. Add the name and how to say it.
- **Suggestions from calls:** when a caller corrects how their name is said, Keeva suggests the new respelling on the contact: **Use it** or **Keep as it is**. A call never changes a contact by itself.
- **Company on calls:** a returning caller's company shows next to the saved name in Reception, the live-call card, call details and Call logs, and Keeva knows it during the call.
- **Export CSV / Import CSV** (the buttons above the list). Columns, in order: `name`, `number`, `company`, `email`, `job_title`, `notes`, `say_as`, `kept` (yes/no), `mobile`, `office`, `home`, `other`. Several numbers in one of the last four columns are joined by "; ". Import takes at most 1,000 rows and 1 MB. A row matching any saved number of a contact updates it, otherwise it adds one; an empty cell leaves that field unchanged. Bad rows are listed by row number while the good rows are still saved. In an export, every number cell (`+971…`) and any text cell beginning with `=`, `+`, `-` or `@` starts with a `'`, so a spreadsheet keeps it as text (and doesn't turn a number into `9.7E+11` or run a formula); an import takes that `'` off again. An export can hold more rows than one import accepts (1,000), so import a large list in parts.
- **Who can do what:** **View contacts** to see and export; **Add and edit contacts** to add, edit, keep, import, Play and set how names are said; **Merge and delete contacts** to delete and merge.

### Returning callers (issue #41)

The **Returning callers** card at the top of Settings → Contacts (needs `dial_out.manage`: Owners and Admins).

- **Recognise returning callers** (on by default): at the start of a call, Keevah looks the caller's number up in Contacts first, then in the organisation's calls from the last **30 days** (7 days to a year). A contact is recognised however long ago they last called, and after data retention has deleted their calls.
- **What Keeva is told:** the caller's name, if known, and whether a message they left is still waiting to be returned (which day, and which department has it). Never what was said, never a transcript. Calls from a recognised staff extension aren't treated as returning callers.
- **What Keeva does with it:** caller ID can be faked, so she treats it as unconfirmed. She may check once ("Is that Sara?" or "Welcome back, is that Sara?"), mentions the open message only if the caller asks about it or it's clearly why they're calling ("it's still with Sales"), never says what the message said, and never shares call details or anything private because of the caller ID.
- **Save callers as contacts** (on by default): after a call where the caller gave their name, the name and number are saved as a contact marked From a call. A number that's already a contact keeps its name: the new name shows under it as a suggestion (**Use it** or **Keep**), and a name you kept isn't suggested again. Staff extensions and blocked numbers are never saved; test calls aren't either.
- **Country code for local numbers** (971, the UAE, by default): numbers are matched in international form, so 050 123 4567, 0501234567 and +971 50 123 4567 are the same caller.
- **Data retention:** with a retention period set, contacts from calls whose caller hasn't called within the period are deleted with the old calls (audited as `contacts.purged`). Dial-out and admin contacts stay, and so does any contact that is kept.

### Return calls (issue #58)

The **Return calls** card on Settings → Call timing (`settings.reception`: Owners, Admins and super admins).

- **What it does:** when a colleague rings someone from their extension and isn't answered, that person may ring back. With the switch on, Keeva asks "Were you returning a call…", then warm-transfers the caller to the colleague who rang them, or takes their message if the colleague doesn't answer. A caller who says no is handled as any other caller.
- **Only missed outbound calls count.** Keevah keeps them for 72 hours, and the **look-back** (24, 48 or 72 hours, 48 by default) decides how far back a missed call still counts. The transfer goes through even outside opening hours. A missed call stops counting once the same number has been rung and answered since, or once the caller has returned it (confirmed, put through, or a message taken); a later missed call counts again.
- **The colleague's reminder:** when Keeva rings the colleague, she reminds them when they called the caller, to the minute on the organisation's clock ("you rang them today at 2:20 pm"). The caller never hears the time or the colleague's extension.
- **Setup:** on your Yeastar S-Series, the manager user Keevah uses needs read access to call records (AMI read access). A switch-on that can't be checked is refused with a message on the switch.
- **The connection shows under the switch:** *Connecting…*; *Connected · last record 5 minutes ago*; *Reconnecting to the phone system…*; or, when it stopped, the reason with a **Reconnect** button. A warning appears if the connection is up but no call records have arrived. Reconnect is audited as `return_calls.reconnected`; changing the switch or the look-back is audited with the other organisation settings.
- **On the call:** the call page shows a **Return call** row ("Returning a call from ext 201 · put through", "· message taken" or "· caller said no"), and the Call logs filter **Return calls** lists only these calls.

### Meetings (issue #57)

The **Meetings** card on Settings → Receptionist (`settings.reception`: Owners, Admins and super admins). Staff bring colleagues, departments and outside numbers into a call that Keeva is still handling, and the call becomes a meeting.

- **The switch and the limit:** **Meetings** is off until an admin turns it on. **People per meeting** is 3 to 10 (6 by default). Each person on the line counts as a call while they're in the meeting.
- **Who can do what:** **Start meetings** (`calls.meetings`) is for Owners, Admins, Managers and Receptionists. **Add outside numbers to meetings** (`calls.meetings_outside`) is for Owners, Admins and Managers, and includes Start meetings. Both can be given to one person as extra access under Settings → Members, or in a role.
- **What has to be on:** "Let staff send live calls to the fallback" (Settings → Departments) and **Meetings**. An outside number also needs **Dial out** switched on. It must be a UAE number, and it is dialled with the outside-line prefix, as dial-out does.
- **What happens:** the person who presses **Add someone** is rung first on their own extension. Keeva then rings each person they add, screens the call, and tells them who is calling. A voicemail, a queue or a phone menu is never joined: it counts as no answer. The meeting ends when one person is left, or when someone presses **End meeting**.
- **Call logs:** a meeting is a **Meeting** row with the people who were in it, and the **Meetings** filter lists only these.
- **Audit:** `meetings.started`, `meetings.person_added`, `meetings.person_dropped` (with "left" when someone leaves) and `meetings.ended`. An outside number is recorded in its national form (for example 050 123 4567), never the number the phone system dials. Changing the switch or the limit is audited with the other organisation settings.
- **Upgrade:** meetings need the `[keevah-meeting]` context and AMI `reporting`. For notes, the context also needs the `keeva` exten and, in the `join` exten, the two notice lines. See "Upgrade for meetings" under Warm transfers above, and the README. Until they are added, Keeva can't join a room and joiners don't hear the notice.
- **Notes:** staff switch **Take notes** on from the live meeting card, or tick it when they add someone. Keeva joins the room as a person, listens, and speaks only when someone says her name (the receptionist's name). She can add a colleague or a department by voice, say who is here and stop taking notes when asked; she gives no opinions. Keeva always plays a fixed notice ("Keeva, an AI assistant, is taking notes on this call.") when she joins, and the dialplan's notice lines let everyone who joins while notes are on hear it before they enter the room. If that recording isn't ready yet, notes are refused ("Keeva couldn't join. The meeting carries on."). Notes stop when asked, at the time limit, or when the meeting ends.
- **Longest time Keeva takes notes:** 10, 15, 20, 30, 45 or 60 minutes (60 by default), or **Until the meeting ends** (`meetings_notes_minutes`, 10 to 60, or 0 for until the meeting ends). Once Keeva has been taking notes that long she says goodbye and leaves, and the meeting carries on without notes. Until the meeting ends has no time limit except a safety limit of four hours, so a meeting that somehow never ends can't run on for ever. The limit applies each time notes are switched on: switching them off and on again starts a new one.
- **What is kept:** the room's words are used only to make the summary and action items, with the same summary models as calls (the **English summaries** setting applies). They are saved in the call's transcript as the caller's side, so Call logs shows the summary, the action items, who joined and left, when notes ran and why they stopped, and what happened to the email.
- **The notes email:** sent only to the person who asked for the meeting, never anyone else, and only over an encrypted (TLS) mail connection. A meeting started from the dashboard goes to that member's account email. One started by phone goes to the member with that extension, else to the staff directory's address for it when "Who calls can be emailed to" allows. The email has the summary, the action items, who joined and left and for how long, the total length, and a link to the call in Call logs (members only). Call logs says whether it was sent, or why not: no address, the email server isn't encrypted, the address can't receive notes, or the send failed.
- **Starting a meeting by phone:** staff can phone Keeva and ask for one. Only a caller recognised by an exact caller ID (the extension, or the extension after a known prefix) is offered it, and only two requests are taken on one call. An outside number also needs **Dial out**, the outside-line prefix and the caller's dial-out PIN, keyed on the keypad and never spoken. A name Keeva can't find is read back and nobody is rung.

### Call recording (issue #32)

The **Call recording** card on Settings → Receptionist (`recordings.manage`, **Manage recording settings**: Owners, Admins and super admins; anyone who can open Settings sees the card read-only). Keeva records its part of each call so that staff can listen back. *Whether recording is allowed, and what callers must be told, is your own compliance decision: check it with your own adviser.*

- **What is recorded:** one stereo file per call, the caller on one side and Keeva on the other, from the moment the call starts (so the AI notice is the first thing on it) until the call ends or is handed over. **The stretch after a transfer to a person or department is not recorded** (recording the whole call is tracked separately). A call that becomes a meeting keeps the recording of its Keeva part, before the meeting; nothing in the meeting itself is recorded. The calls Keeva makes to colleagues during a transfer and staff dial-out calls are not recorded. While a member of staff keys in their dial-out PIN, the caller's side of the recording is silent. A call is recorded for at most two hours; if it runs longer, the first two hours are kept and the call detail says "too long".
- **Switching on:** tick **Record calls** and press **Save changes**. It is off by default. It is refused, with the reason beside the box, when:
  - the AI notice is off, or its wording (yours, or the standard one when you haven't set your own) doesn't say the call is recorded: "Add that the call is recorded to the AI notice first." The word is "recorded" or "recording", in the notice's own words: the organisation's and the receptionist's names filled into it don't count (an organisation called "Northside Recording Studio" doesn't make the standard wording say it), and nor does a negated one such as "will not be recorded", "won't be recorded", "no recording is made" or "unrecorded". The standard wording says only "transcribed", so reword it under AI notice first. The reverse is enforced too, on every save while recording is on: changing the notice so it no longer says "recorded", or switching the notice off, is refused with "Turn off call recording before removing 'recorded' from the AI notice or switching the notice off: callers must be told while recording is on." A change elsewhere that would make callers hear the standard notice instead (clearing the receptionist name your wording uses, or renaming the organisation so the wording no longer fits) is refused with "Turn off call recording first: after this change callers would hear the standard AI notice, which doesn't say the call is recorded." And whatever got an organisation there, a call is only recorded while the notice its callers hear says so.
  - the server has no `ffmpeg`: "This server can't record calls yet: install ffmpeg."
  Turning recording on or off, or changing the notice, applies to the next call; a call already under way keeps what it started with.
- **Keep recordings for:** 30, 90, 180 or 365 days, or **Until deleted** (the default). A daily job deletes a recording once its call is older than that, using the organisation's setting at the time. Only the audio goes: the call log, summary and transcript stay, and the call detail simply has no player.
- **Don't record these departments:** tick the departments whose calls must never be recorded. When the caller is put through to one (by a transfer to it, to a person in it, or to someone who needs attention in it), or the department is noted on the call, everything recorded so far is thrown away and the call log says "Not recorded: an excluded department". A department can't be renamed or removed while it is on this list: untick it first. The department the summary model works out *after* the call is not checked.
- **Callers who asked not to be recorded:** a call from a number on the "Don't record or transcribe this number" list (see Caller data requests) is never recorded, whatever the settings say: the telephony service is told not to record that call, so no recording of it is made (and one that arrived anyway would be thrown away when the call is saved). It has no recording and no "Not recorded" note.
- **Not recorded:** when a call was meant to be recorded but wasn't, the call detail's **Recording** section says "Not recorded" and why, for example "ffmpeg is not installed" (on the telephony server), "the recording failed", "recording unreadable" or "too big to keep". The call itself is never affected: it is answered, put through and logged as usual.
- **Who can do what:**

  | Permission | What it allows | Owner | Admin | Manager | Receptionist | Staff |
  |---|---|:-:|:-:|:-:|:-:|:-:|
  | `recordings.listen`, **Listen to recordings** | play a call's recording in the call detail | ✓ | ✓ | | | |
  | `recordings.download`, **Download recordings** | save it to the computer (an `.opus` file) | ✓ | ✓ | | | |
  | `recordings.delete`, **Delete recordings** | delete a call's recording for good | ✓ | ✓ | | | |
  | `recordings.manage`, **Manage recording settings** | the card above | ✓ | ✓ | | | |

  None of the four implies another. A custom role (Settings → Roles & permissions) can be given any of them, and they appear under Call logs (listen, download, delete) and Reception (manage). Listening and downloading also need `calls.transcripts`: a recording is the words of the call, so someone who may not read the transcript may not hear it, and gets "You can't hear the recording of a call whose words you can't read". Delete does not need it. A department-limited person reaches only the recordings of calls in their departments. Another organisation's or another department's call answers "Call log not found", exactly as a call that doesn't exist; an unrecorded call and a recording whose file is gone answer "There is no recording for this call".
- **The call detail:** a **Recording** section with a player (nothing is loaded until Play is pressed), **Download** and **Delete recording** (which asks first: "The recording is removed for good and can't be restored. The call's summary and transcript stay."). Each section shows only to those who hold its permission. When the person can play the call, the time at the start of each transcript line is a button, "Play from m:ss", that plays the recording from that line.
- **Storage:** System health shows **Call recordings storage** ("X used; Y free") while any organisation has recording switched on. It warns when the disk holding the recordings has under 10 percent or under 5 GB free. The size is counted at most every five minutes. A recording takes roughly 1 to 2 MB for a quarter of an hour of talk, and no more than about 21 MB for the two-hour limit.
- **Backups:** **Include recordings in backups** is ticked by default. A whole-server backup includes the recordings of the organisations that keep it ticked; a backup of one organisation includes its own only if it does. Restoring puts back the recordings of the organisations that are in the backup, one organisation at a time: an organisation's current folder is first set aside as `recordings/<id>.before-restore-<time>` beside it (delete it once you are happy; it still counts in the storage line), and organisations that aren't in the backup keep theirs. Recordings made after the backup was taken stay on disk but no call log points to them once an older database is back. Moving to another server re-encrypts the recordings with the new server's key, like the transcripts. Untick the box for an organisation that would rather not have recordings in its backup copies, which are kept for `BACKUP_KEEP` backups.
- **Privacy and erasure:** a recording goes when its call log goes: data retention, **Erase this caller's data** in Caller data requests, **Clear history**, and **Remove organisation** (which deletes the organisation's whole recordings folder). Caller data requests' download is the transcript and summary; it does not include audio. A file that can't be deleted at that moment is logged and stays on disk (see Technical notes below).
- **Audit:** `recording.played`, `recording.downloaded`, `recording.deleted` (each with the call, who and when; they show as "Listened to a call recording", "Downloaded a call recording" and "Deleted a call recording") and `recording.settings_changed` ("Changed the call recording settings", listing which settings changed, never the department names). Moving around in the player doesn't fill the log: a listen by the same person to the same call is one line per ten minutes. Downloads are always logged.
- **Upgrade:** nothing in Asterisk changes. The telephony service and the backend must both be on this version, and `ffmpeg` must be installed on the server that runs the telephony service (the installer adds it). Until the backend is upgraded it refuses a call record that carries a recording, and the telephony service saves that record, encrypted, in `logs/failed_ingest` to be replayed after the upgrade.
- **Not yet checked on a real line:** this was built and tested with audio made in the tests. Before relying on it, make a recorded test call and check that both sides are clear, that the notice is heard first, that a transferred call still works and its recording stops at the transfer, and three things this release can't settle here: a staff member's dial-out PIN keyed in on a trunk that sends keypad tones in the audio (the caller's side is left out of the recording while a PIN is asked for and keyed in; check none of it is audible), playback in Safari on a Mac, iPhone or iPad (it may not play Ogg Opus; Download still works), and that "Play from" on the transcript can be off after Keeva's connection to Gemini was renewed during a long call (the transcript's times start again from 0 then).

### Blocked numbers (issue #35)

Settings → **Blocked numbers** (`calls.block`: Owners, Admins, Managers, Receptionists, and super admins with
`?tenant_id=`). Spam and robocalls are turned away before the AI answers.

- **Add a number:** a number or a prefix ("Every number starting with it"), on the blocklist or, for a whole number,
  the allow list, with an optional note. Typed with digits, spaces, `+`, `-`, brackets or dots: 3 to 15 digits for a
  number, 2 to 12 for a prefix. Up to 2,000 entries. The page refuses a staff extension ("Staff are never blocked."),
  a contact an admin added or staff dialled, a number on the allow list, and a number already listed.
- **Matching:** numbers are compared as digits, whatever the phone system wraps them in. `00` and `+` are the same;
  a local number with its leading 0 (`050 123 4567`) matches the same number with a country code of up to 3 digits
  (`+971 50 123 4567`). A prefix matches the start of the number as it arrives.
- **Never blocked:** staff on the staff list (by number; a caller ID name can be made up), contacts an admin added or
  staff dialled (Added by an admin, Dial-out), and the allow list, which also beats a prefix and the platform's list.
  A contact saved **From a call** (returning callers, #41) is not protected: a spam caller who once gave a name can
  still be blocked, and a blocked number is never saved or counted as a contact.
- **Webhooks** (#40): a blocked call sends no `call.started` or `call.ended`; it never reached the receptionist.
- **Block this number** on a call's details (Call logs), and **Block** on rows flagged as likely spam. Both ask first.
  A call that showed no number can't be blocked.
- **The lists** show each entry, its note, when and how it was added (here, from a call, or auto-blocked) and by whom,
  and how many calls it has blocked. Removing one asks first.
- **What blocked callers get** (`settings.reception`, Owners and Admins; others see it read only): **Hang up**
  (default), **Play a short message, then hang up** (up to 160 characters, `{organisation}` filled in; empty means
  "Sorry, {organisation} can't take your call. Goodbye."; recorded in the receptionist's voice like the AI notice, and
  until it is, callers are hung up on), or **Send to the fallback extension** (hang up when there isn't one).
- **Block likely spam automatically** (off by default): a number flagged for very short repeat calls, or many calls in
  an hour, goes on the blocklist as "Auto-blocked as likely spam".
- **Likely spam** on a call (Call logs badge, a line in the details saying why, and a "Only calls that look like spam"
  filter): the caller said nothing on a call of 10 seconds or more (not put through and no message left); or three
  calls under 15 seconds from one number within 24 hours; or five calls from one number within an hour.
- **Blocked calls** are logged with the outcome "Blocked" and how they ended (hung up, message, fallback). They are
  counted apart in the hourly tally (`call_tallies.blocked`), shown as "Blocked calls" on Usage, and never counted as
  calls, minutes, AI cost, or on the dashboard and group board. No summary email is sent for them.
- **Platform list:** Settings → Platform → **Blocked numbers** (super admins) blocks numbers and prefixes for every
  organisation. It has no allow list; each organisation's allow list, staff and contacts still get through.
- **The audit log** records `call_block.added`, `call_block.removed`, `call_block.auto_added`,
  `call_block.settings_changed`, `call_block.platform_added` and `call_block.platform_removed`, with the number.
- **If Keevah can't check in time:** a call whose block check gets no answer within 2 seconds is let through.

### Data retention: how long calls are kept

Settings → **Data retention** (under Alerts and records). Changing it needs "Edit reception settings"
(`settings.reception`): Owners and Admins.

1. Open **Settings**, then **Data retention**.
2. Under **Keep call history for**, choose **Forever** (the default), **30 days**, **90 days**, **6 months**, **1
   year**, **2 years** or **7 years**.
3. Press **Save changes**.

- Keevah checks once an hour and deletes calls older than the period: the call logs, with their transcripts, AI
  summaries and messages. Deleted calls can't be recovered. Choosing a shorter period than before warns first: "After
  you save, calls older than 30 days are deleted within the hour."
- Contacts saved from calls go too, once their caller hasn't called within the period (see Returning callers). Contacts
  an admin added or staff dialled stay.
- Each deletion is recorded in the audit log, and the audit log itself is kept whatever the period.
- A report download that covered the deleted days is prepared again, or expires.
- Retention deletes calls, and contacts saved from calls, only. Appointments (with the caller's name, number, email
  and notes), Couldn't answer questions and the dashboard's call counts stay (except for someone limited to some
  departments, whose dashboard is worked out from the calls themselves), and earlier backups keep a copy until
  they're replaced. To remove one caller's data everywhere, use Caller data requests, below.
- Super admins also have a **Danger zone** at the foot of this page, with **Clear history** and **Remove
  organisation**.

### Webhooks

Settings → **Webhooks** (under Integrations) sends call events to another system, such as a CRM, a helpdesk, Zapier
or Make, as they happen. It needs "Manage webhooks and API tokens": Owners and Admins have it, and a custom role can
include it. Someone limited to some departments can't add a webhook or change one, switching it on or off included
("Only someone who sees every department's calls can set this up: it sends or reads all of them.").

- **Add webhook:** the **Address**, a **Name (optional)**, and **Send when**: A call starts, A call ends, A caller
  leaves a message, A call is put through to staff, An appointment is booked, An appointment is moved, An
  appointment is cancelled. On a normal install Keevah only accepts a public `https://` address: never `localhost`
  or a private network address, also checked again each time it sends. The person who runs the server can allow
  private addresses in its settings file, which is meant for trying a webhook out on a development machine (where
  `http://` is accepted too). **Include transcript** sends word for word what was said; only someone who can read
  transcripts can turn it on. Up to 10 webhooks per organisation.
- **The signing secret** is shown once, when the webhook is added: give it to whoever looks after the other system,
  which checks each request's signature with it. You won't see it again. **New signing secret**, in the webhook's
  menu, makes a new one, and the old one stops working at once.
- **Send test** sends a sample event; its result shows in the delivery log within a few seconds. **Show delivery
  log** lists the last deliveries and how each went, and **Resend** sends one again. The log keeps 30 days.
- **When a request fails** (no answer within 10 seconds, or an answer that isn't a success), Keevah tries again for
  about a day (ten tries in all). A webhook whose requests have all failed for more than a day, at least 50 tries in
  a row, is switched off, and the organisation's Owners are emailed. Fix the other system, switch the webhook back on,
  and resend what you need from the log.
- **Edit**, **Switch off** (or **Switch on**) and **Delete** are in the webhook's menu. Deleting it deletes its
  delivery log too.
- Adding, changing, switching off and deleting a webhook, and a new signing secret, are in the audit log; the secret
  never is.

What each request carries and how to check its signature is in Keevah's API guide (docs/api.md).

### API tokens

Settings → **API tokens** (under Integrations) lets another system read the organisation's calls and messages
through Keevah's API. It needs "Manage webhooks and API tokens", like Webhooks, and someone limited to some
departments can't make a token.

1. Press **Create token**.
2. Give it a **Name**, like the system that uses it.
3. Under **It can**, tick only what that system needs: **Read calls** (calls with their summaries and action items),
   **Read messages** (messages callers left, waiting or returned) or **Mark messages returned**.
4. Choose when it **Expires**: in 30 days, in 90 days (the default), in a year, or never.
5. Press **Create token**, then copy the token from **Copy your API token**. Keep it as safe as a password:
   it's shown this once, and Keevah keeps only a scrambled copy (a hash) it can check against.

- A token reaches only this organisation, and only what was ticked. Nobody can give a token more than they can do
  themselves: reading calls and messages needs "View call logs and messages", and marking messages returned needs
  "Mark messages as returned".
- The list shows what each token can do, when it expires, when it was last used, and whether it's Active, Expired or
  Revoked.
- **Revoke** stops a token at once, and it can't be switched back on: anything using it needs a new token. A lost
  token is revoked and replaced the same way.
- Up to 25 tokens per organisation that are neither revoked nor expired.
- Making and revoking a token are in the audit log; the token itself never is.

How another system uses a token is in Keevah's API guide (docs/api.md).

### Audit log (issue #71)

The Audit log (Manage → **Audit log**, for people with **View the audit log**) records who did what in your
organisation's dashboard. It never holds what a call or message said: no transcripts, summaries, message text or
email subjects, and never a caller's name or number.

- **Six types.** Sign-ins, Calls, Messages and shares, Exports, Users and Settings. Pick one to narrow the list.
- **Filters and export.** Filter by person, by call, by date and by result (Done, Failed, Not sent or Blocked). **Export CSV**
  downloads what you are looking at, and the export is itself recorded under Exports.
- **Emails about a call.** Every email Keevah sends about a call (the summary, a resend, a share, transfer notes, a
  return-call message and meeting notes) leaves one line per person, so you can see who it reached. Open a call and
  look at **Emails about this call**: each person shows **Sent**, **Failed** or **Not sent**, and who sent it.
  People with **View the audit log** also see the address and, for Failed and Not sent, the reason. If the person's
  saved address has been changed since the email went, the line says **This address has changed since**, so you know
  the email went to the old one.
- **Who opened what.** Opening a call, and reading its transcript, is recorded with the person's name and the time. It
  is written at most once every 5 minutes for the same person and call, so scrolling back and forth doesn't fill the log.
- **A person's Activity.** On **Members**, **View activity** (and on the operator Accounts page) shows one person's
  lines, when they last signed in and when they were last active.
- **How long records of who opened calls are kept.** Settings → **Retention** → **Keep records of who opened calls
  for**: 30 days, 90 days, 6 months, 1 year (the default) or **Keep them**. Only the "opened a call" lines are
  removed after that; every other line is kept.
- **Everyone is told.** My account says: "Keevah records what you open and change in the dashboard, so your
  organisation's admins can see it in the Audit log."
- **When a caller or an organisation is erased.** These lines never hold a caller's name or number, so erasing a
  caller leaves nothing of them here. Removing an organisation keeps its lines (what happened, who and when) and
  clears their details.

### Caller data requests (issue #37)

Settings → **Privacy → Caller data requests** (`callers.data_requests`, **Handle caller data requests**: Owners and
Admins, custom roles that are given it, and super admins with `?tenant_id=`). A department-limited person never has it,
even in a custom role: one caller's calls span every department. *Not legal advice: check your process with your own
adviser.*

- **Find a caller** by phone number (any spelling: `050 123 4567`, `+971 50 123 4567`, `00971…`, a SIP caller ID; read
  with the organisation's country code) or by name. A number also finds the numbers merged into the same contact. A
  name (at least two letters, any case) lists the numbers that gave it on a call or are saved under it; **Open** one to
  see that caller. Caller names are stored as typed, so this is a plain search of the last 500 matching calls; calls
  that showed no number can't be told apart and aren't listed.
- **What it lists**, each with a count: calls (date, outcome, department, and whether there's a transcript, summary or
  message; each links to the call), appointments booked under their number or on their calls (#39), contacts, block
  and allow list entries, webhook deliveries about them (queued and
  logged), calls not saved yet (the telephony service's unsaved call records), and earlier audit lines that named the
  number. Up to 200 of each are listed; downloads and erases always cover all of them. "On a call now" shows while the
  caller is on a call.
- **Download (JSON)**: their calls with times, outcome, department, name and company given, summary, action items,
  message, callback number and the transcript; the way their name is said and their company on each call; their
  appointments (type, times, status, name, number, email, notes, calendar); their contacts (with company, email, job
  title, notes, how to say the name, whether it's kept, and the other numbers with their labels); and calls not saved
  yet. Times are UTC. A name search also finds a contact by how its name is said or by its company.
- **Erase this caller's data**: type the number again to confirm. Deletes their calls with the transcripts, summaries
  and messages, Keevah's record of their appointments, contacts saved **From a call**, webhook deliveries about them
  (queued or logged, `appointment.*` included), and their unsaved call records. **The appointments' events stay in the
  organisation's Google or Outlook calendar**: Keevah doesn't touch them here, and the page says to delete them there.
  Earlier `appointment.*` audit lines for those bookings keep what happened, with the caller's name blanked. **Kept**, and shown as such: contacts an admin added, staff dialled or someone chose to keep (a contact saved from a call that isn't kept goes, with its company, email, notes and the rest), and the block and allow lists
  (the organisation's own decisions; remove them by hand on Contacts or Blocked numbers). Earlier audit lines that named
  the number (contacts, block lists, dialling out) keep what happened, who and when, with the number and the name
  beside it replaced by "(erased)". Refused while the caller is on a call.
- **Dashboard and usage numbers don't change**: they come from the hourly call tally, which counted each call when it
  was saved and holds no caller details. A department-limited person's dashboard is worked out from the calls
  themselves, so like data retention an erase takes those calls out of it.
- **Not reachable from here:** summary emails already sent, what other systems received from webhooks or the API, and
  earlier backups (they go once the last `BACKUP_KEEP` backups have been replaced).
- **Don't record or transcribe this number** (on its own, or ticked when erasing): calls from that number (and its
  merged numbers) keep only when they were, how long, how they ended, the kind of call (such as billing) and where they
  went, and the number, so a message can still be returned. No transcript, summary, message text, name, company, reference or notes are kept, its
  questions don't go to Couldn't answer, and it's never saved as a contact. Keevah makes no call recording of those calls, even while Call recording is on. Only a scrambled form of the number is stored, made with the server's
  encryption key (`DB_ENCRYPT_KEY`), so the list can't be read back: the page shows how many numbers are on it, and typing a number shows
  whether it is. Changing that key loses the list.
- **The audit log** records `caller_data.searched`, `caller_data.exported`, `caller_data.erased`,
  `caller_data.opt_out_added` and `caller_data.opt_out_removed`, each with a request id, who, when and counts, and never
  the number or the name: only `caller_ref`, a keyed hash of the number, so requests about the same caller can be
  matched up. The download's file carries the same request id. Search is limited to 30 a minute; export, erase and the
  switch to 10.

### Caller numbers in reports

Reports that group calls by caller treat a number as one caller however it was written: with the organisation's
country code, "+971…" and "0…" are the same caller. A caller ID that isn't a number ("anonymous", an extension) is
never grouped as one caller. Each call gets this form when it is saved.

Calls saved before Keevah did this are worked out in the background, 500 calls a minute, carrying on after a
restart. Until that has finished, the reports that group callers, and any report run with a list of caller numbers,
say "Preparing caller numbers…", and downloading them is refused. Changing an organisation's country code starts the
work again for every organisation's calls; a background download of a caller report made meanwhile may count a caller
under both forms.

Known limits: Caller history matches one number exactly and doesn't add numbers merged into the same contact (Settings
→ Privacy "Find a caller" does), and its templates can't be cloned, because the caller number isn't copied.

### Scheduled report emails

A saved report template can be emailed on a schedule (`reports.schedule`, **Schedule reports**: Owners, Admins and
Managers; the "can export" switch takes it away, and a member's schedules then pause). It needs the template; sending
to anyone but yourself also needs `reports.share`. An operator must choose one organisation first. The schedule is
made from the template's page, and its owner sees, pauses, resumes, sends now and deletes it there.

- **When:** every day, every week (a weekday) or every month (day 1 to 28), at a time in the organisation's time zone.
  A report on "this month" or "last month" can only go monthly. A time-zone change moves the next send. A dispatcher
  looks for due schedules every 30 seconds, and runs only in the process that holds the scheduler lock
  (`SCHEDULER_LOCK_FILE`), like the background downloads.
- **After downtime:** one catch-up email covers the days the latest missed send was meant for, not the days around now;
  earlier missed periods aren't sent. Each run stores its period (first and last day), and a period is sent once.
- **Who gets it:** members of the organisation only, up to 20 a schedule. Each person's copy is built in their own
  access (department limit, caller-number masking). Someone who has lost access to the template, or whose membership
  is switched off, is skipped and the run records why.
- **Links or files:** by default the email holds a sign-in link to the template, for the right organisation and dates
  (anyone who can open the template sees those dates; it is a date-only override and doesn't widen access). A file
  (PDF, Excel or CSV) is attached only when the schedule asks for it, the recipient has `reports.export`, and their
  address is at an allowed domain. The file is always masked. A file over 10 MB goes as a link; a recipient who no
  longer qualifies gets a link.
- **Allowed email domains for report attachments:** Settings → Email summaries → Report attachments; none by default
  (links only). Owners, Admins and operators can change it, but not a custom role that holds `settings.reception`.
  Each change is audited (`tenant.report_attachment_domains_changed`) with both lists, domain names only.
- **TLS:** scheduled emails are not sent without an encrypted mail server: the run fails as "no server" or "no TLS".
  Existing call-summary emails still send without TLS, and System → Email shows a warning.
- **Limits:** 20 schedules an organisation, 10 a person, 20 recipients a schedule. Send now: 3 an hour for each
  schedule and 10 an hour for each person.
- **Pauses (and says why):** `by_owner`; `owner_access` (the owner lost access or the right to schedule);
  `template_hidden`; `template_changed` (someone other than the owner edited or reshared the template; the owner's own
  edits update the recorded version and don't pause it); `missing_department`; `unreadable`; `range` (the template's dates
  no longer suit how often it is sent); `no_recipients`; `failures` (3 runs in a row failed). A share dropped when a department
  is removed doesn't pause at once: the next run's checks catch it. Resuming clears the failure count.
- **What removes schedules:** their template (deleting it), their owner (removed from the organisation or account
  deleted), a recipient (removed from the organisation: their line goes; with none left, it pauses) and the organisation
  (removed). Schedule definitions and recipients are in organisation backups; run
  history isn't.
- **Recipients stop a report** under My account → Reports emailed to me, for any report sent to them. Owner names there
  are full names or "A colleague", never an address.
- **One builder:** scheduled and background downloads share one report-building process and take turns; a stuck build
  times out without stopping the other.
- **Audit actions:** `reports.schedule_created`, `_changed`, `_paused`, `_resumed`, `_deleted`, `_send_requested`,
  `_sent`, `_skipped`, `_failed` and `_unsubscribed`. Their details hold ids only (a sent line says "To a member
  (#5)"), never an address; a line the sender writes carries the schedule owner's address in the usual actor column.
- **Known limits:** a period older than the data retention builds from what is left. A limited owner (Project 1
  follow-up) sees only their own departments' people and shares in the template. Restoring an organisation backup
  brings its schedules back without their run history, so the first send after a restore may send the latest period
  again.

### Appointment booking

Issue #39. The receptionist books, moves and cancels appointments in Google Calendar or Microsoft 365 during calls.
It is set up under Settings → Calendar apps (super admins) and Settings → Appointments (Owners and Admins), the
sections below; what happens on a call, and the Appointments page, are under Appointments on a call.

### Settings → Calendar apps

For appointment booking. Super admins, once per server.

Keevah is self-hosted, so each server uses its own OAuth apps. The page (Settings → Platform → Calendar apps) shows the **Redirect URI** to register:
`<PUBLIC_BASE_URL>/calendar/callback` (without `PUBLIC_BASE_URL`, the address the page was opened on; set it so the
address is the one people really use, and use `https` everywhere except `localhost`). Client secrets are encrypted
with `DB_ENCRYPT_KEY`, never shown again (leave the box blank to keep the saved one), and need entering again after
moving to a new server. Changes are audited as `calendar.apps_updated`, never with the secrets.

**Google**

1. In the [Google Cloud console](https://console.cloud.google.com/), create a project (or pick one).
2. **APIs & Services → Library**: enable the **Google Calendar API**.
3. **OAuth consent screen**: choose External (or Internal for a Google Workspace organisation), fill in the app name
   and support email, and add the scopes `https://www.googleapis.com/auth/calendar.events` and
   `https://www.googleapis.com/auth/calendar.readonly`. While the app is in Testing, add each Google account that will
   connect as a test user (or publish the app; Google may ask to verify it).
4. **Credentials → Create credentials → OAuth client ID**: type **Web application**; under **Authorised redirect URIs**
   add the Redirect URI from the Calendar apps page exactly.
5. Copy the **Client ID** and **Client secret** into Settings → Calendar apps → Google and save.

**Microsoft 365 / Outlook**

1. In the [Microsoft Entra admin center](https://entra.microsoft.com/), **Applications → App registrations → New
   registration**. Supported account types: this organisation only, or any organisation (and personal accounts, if
   wanted). Redirect URI: platform **Web**, the Redirect URI from the Calendar apps page.
2. **Certificates & secrets → New client secret**; copy its **Value** (not its ID). It expires: note the date and enter
   a new one before then.
3. **API permissions → Add a permission → Microsoft Graph → Delegated**: `Calendars.ReadWrite` and `offline_access`.
   Grant admin consent if your tenant requires it.
4. From **Overview**, copy the **Application (client) ID**, and the **Directory (tenant) ID** for a single-tenant
   app (otherwise leave **Directory** as `common`, or `organizations`). Enter them with the secret and save.

### Settings → Branding

Owners and Admins: `branding.manage`. The organisation's theme, colours, typeface, email footer and logos (not part of
appointment booking).

Needs a super admin to tick **Allow branding** for the organisation first (Settings → Phone system → Organisation; super admins only, audited as `tenant.branding_allowed`). Until then the page says "A super admin needs to allow branding for this organisation." and shows no form, the API answers 403 with the same words, and nothing branded shows anywhere. What was set is kept, and comes back when branding is allowed again.

The page has Theme, Colours, Typeface, Email footer and Logos, with a preview beside them on a wide screen (under them on a narrow one). **Nothing changes for anyone until you press Save**, except a logo or a font file, which is stored the moment it's uploaded. While there's something to save, the Save button floats at the bottom of the window. After saving, the dashboard picks the look up at once, and remembers it for the next load so there's no flash of Keevah's look.

- **Theme**: six ready-made themes, each with a light and a dark version: Keevah (today's look, and where every organisation starts), Corporate Blue, Emerald, Slate, Sand and High Contrast. A theme sets the whole palette: the page, cards, borders, the sidebar, text, and the success, warning and error colours. Each theme is a swatch showing it in light and in dark; the chosen one has a tick and a border, and the saved one says "In use". Choosing one shows it in the preview at once. Each person still picks light or dark mode for themselves, from the top bar.
- **Colours**: Brand, Accent and Sidebar. Each is a colour picker paired with a hex field (`#rrggbb`; `#rgb` is accepted), and each is optional: "Leave blank to use the theme's own." Keevah keeps each one readable, keeping its hue and moving only its lightness, and says what it changed under the field:
  - **Brand** is the buttons and links. In light mode it is darkened until white text on it, and it on the page and on cards, reach 4.5:1. In dark mode it is lightened until the theme's dark text on it, and it on the dark page, cards and menus, reach 4.5:1. The note reads "Darkened to #xxxxxx so text on it stays readable." or "In dark mode: lightened to #xxxxxx so text on it stays readable."
  - **Accent** is the quiet highlight: hover, focus fills and highlighted or selected items. In light mode it is lightened until the theme's text on it reaches 4.5:1 ("Lightened to #xxxxxx so text on it stays readable."), and in dark mode darkened ("In dark mode: darkened to …").
  - **Sidebar** is the side panel in light mode, and the tab bar along the bottom on a phone. It is darkened until white text on it reaches 7:1, so its quieter text and the yellow "you are here" bar stay readable too; on High Contrast it is darkened further, until its quieter text reaches 7:1 as well. Left blank, it follows Brand ("Follows Brand in light mode."), as it did before themes. In dark mode the sidebar keeps the theme's own.
  - **On High Contrast every colour is moved until text on it reaches 7:1**, not 4.5:1. The colours are stored as typed, so changing the theme works them out again for the new theme's surfaces.
  - A colour that already passes is used as it is, with no note. A stored value that isn't a colour (a restored or hand-edited database) is treated as none.
  - **Use the theme's colours** clears Brand, Accent and Sidebar at once and saves. The theme, typeface and footer stay as they are, and so does anything half edited.
- **Typeface**: Fira Sans (Keevah's own), Inter, IBM Plex Sans, Noto Sans, IBM Plex Sans Arabic (Latin and Arabic), or Uploaded font. Each name is shown in its own face, and the preview shows the chosen one. The built-in fonts come with Keevah, so they work on a server with no internet access, and they're loaded only for organisations that use them. Fira Sans always stands behind the chosen typeface, so text never disappears while a font loads or if it fails. **Uploaded font** can be chosen once there's a font file ("Upload a font file first." until then).
- **Uploading a font** (under Your own font): choose the **Weight** (Regular (400), Medium (500), Semibold (600), Bold (700), or Variable (all weights)) and the **Font file**, tick **We have the right to use this font**, then **Upload a font**. The button stays off until the box is ticked, and the box is ticked again for each upload.
  - ".woff2 or .woff, up to 500 KB per file and 1.5 MB in all. One variable font, or up to four weights." A variable font replaces the weights, and a weight replaces the variable font.
  - The file's contents decide, not its name. Keevah checks that it really is a font, removes anything that isn't needed to draw text (pictures, colour glyphs, signatures, hinting programs, most of the names), and stores it again as WOFF2.
  - A weight you didn't upload uses the nearest one you did (Medium uses Regular, Semibold uses Bold), and the browser never fakes bold.
  - A font file is stored at once, like a logo, and listed with its size and how much of the 1.5 MB is used. The first file also chooses Uploaded font on the page, to use once you press Save. **Remove** deletes one file at once; removing the last one while the uploaded font is in use switches the typeface back to Fira Sans.
  - What can go wrong, in the page's words: "Upload a .woff2 or .woff font file.", "The font file must be 500 KB or smaller.", "Fonts can use 1.5 MB in all. Remove a weight first.", "This isn't a variable font. Upload it as a single weight.", "This is a variable font. Upload it as the variable font." and "Confirm you have the right to use this font." Each person can upload 20 fonts an hour.
  - Three answers mean "try again", not "this file is wrong": "Another font is being checked. Try again in a moment." when the server is already checking as many fonts as it can, "Another change to the fonts was saved at the same moment. Try again." when two uploads or removals collide, and "Fonts can't be checked on this server right now. Try again later." when the server can't start its font check at all (tell whoever runs the server).
  - The files are served only to the organisation's own members and operators, with the file's hash in the address, so a changed font is fetched afresh and an unchanged one is kept for a year.
- **What a theme can't change**: the focus rings and the yellow "you are here" marker (they're how Keevah shows where you are), chart colours, corner shapes, spacing and layout. There's no custom CSS.
- **Logos**: a logo, and an optional one for dark backgrounds (the light one is used when there isn't one). A PNG, JPEG or WebP, up to 256 KB and 2000 px on a side; the file's contents decide, not its name. SVG is refused. Logos are re-encoded as PNG with no metadata, scaled down (never up, aspect kept) to fit 320 × 80 px, twice the 160 × 40 they are shown at; one still over 100 KB after that is refused with 422 ("The logo is too detailed …"). The sidebar and the email header band are dark in both modes, so they show the dark-background logo, or the main one on a white plate. A logo is saved when you upload it; **Remove** deletes it. Its address carries a version, so a changed logo shows at once.
- **Email footer**: one line of plain text, up to 200 characters, above the call emails' own footer (in the plain-text part too); control characters and bidirectional overrides are refused. Only the HTML call emails are branded: the header band, the "View in Keevah" link, the logo in place of the "Keevah AI Receptionist" label, and the footer line. On the Keevah theme the header band takes the Brand colour as light mode uses it and the link stays blue, as before themes. On any other theme both take the Brand colour as that theme uses it in light mode, else the theme's own button colour. Invites and alerts are plain-text system mail and stay as they are.
- **Preview**: **Light** or **Dark**, and **Desktop** or **Phone**. Desktop shows the top bar, the sidebar, a card with a button and a highlight, the success, warning and error colours, and the email header; Phone shows the top bar, the card and the tab bar. It shows the unsaved choices in the mode chosen, whatever mode you're using yourself. **Page** chooses what it shows: **Dashboard** or **Sign-in page**. **Preview sign-in page** (under Welcome line) switches it to the sign-in page, with the unsaved logo, colours, typeface and welcome line. It doesn't open the real page, because someone who is signed in is sent straight past it.
- **Sign-in page** ("Your own sign-in page, with your logo, theme, typeface and welcome line. Signing in works as on Keevah's own page, and everyone lands in their own organisation."): each organisation with branding allowed has its own sign-in page at `<Keevah's address>/o/<short name>`, wearing its theme, colours, typeface and logo. The short name is the organisation's **Subdomain** (Settings → Phone system → Organisation), which only super admins can change.
  - **Sign-in link** shows the address, with **Copy link** ("Link copied." or "Couldn't copy. Select it and copy it yourself."). It is built from `PUBLIC_BASE_URL` when that is set, else from the address the browser is on. When the short name can't be used in a link, the page says "This organisation's short name can't be used in a link. A super admin can change it." (in the **Subdomain** field under Settings → Phone system → Organisation).
  - **Welcome line**: optional, one line of plain text, up to 120 characters after trimming, such as "Welcome to Acme's reception dashboard". Blank clears it. Control characters, line breaks and text-direction overrides are refused: "The welcome line is one line of plain text, up to 120 characters." It is saved with **Save**, like the rest of the page.
  - **What the page shows**: the logo for dark surfaces on the dark panel (the dark-background logo, else the main one on a white plate, as in the sidebar), or the Keevah mark when there is no logo, and the welcome line where Keevah's own tagline ("Every client's phone line, on one board.") would be; with no welcome line there is no tagline either. On a phone the logo takes the place of the icon. The form and its words ("Sign in", "Keevah administration") are Keevah's. The page never shows the organisation's name; the logo's alt text is "Organisation logo".
  - **Unknown, switched-off and unbranded names look the same.** A name nobody has, an inactive organisation, one without **Allow branding**, and one with nothing set all get Keevah's plain sign-in page at that address, with identical answers from the server, so a link can't be used to find out which organisations exist.
  - **Signing in is unchanged.** The same email, password and two-step code; the person lands in their usual organisation, not necessarily the one in the link. The page never changes the organisation they are working in.
  - **Remembered link.** A sign-in at `/o/<short name>` makes the browser remember the short name (only that, with Keevah's last look, under `ng:brand:last`), and a sign-in at `/login` forgets it. Signing out, or a session that ends, then returns to the organisation's page (an ended session says "Sign in to continue where you left off.", and returns to the page they were on). A `next` that is itself a sign-in page goes to `/`, never round in a circle. A remembered name that no longer has a look shows the plain page.
  - **Other pages.** Forgot password, set password and two-step keep the look (`/o/<short name>/forgot-password`, `/o/<short name>/set-password`). Any other path under `/o/<short name>`, such as a typo or `/o/acme/login`, goes to the branded sign-in page; a name that isn't a valid short name goes to `/login`. The short name is read in any case, so `/O/ACME/` is the same page.
  - **Invites.** An invite for an organisation that is active with branding allowed links to `/o/<short name>/set-password`, so the new person sets their password on the branded page. It falls back to the plain look if nothing is set; other invites link to `/set-password` as before.
  - **Public routes.** `GET /o/<short name>/theme.css` (the look as a stylesheet, linked into the page by the server so it paints at once), `/o/<short name>/look.json` (whether it is branded, the welcome line, the two logo addresses and a bundled typeface), `/o/<short name>/logo/{light|dark}.<hash>.png` and `/o/<short name>/font/<slot>.<hash>.woff2`. They need no sign-in and are left out of the API schema. Each is limited to 120 a minute per address. The stylesheet and the look are kept on the server for up to 30 seconds, and forgotten at once when the branding or the organisation changes; they carry an `ETag` and are checked afresh each time. A name without a look gets an empty stylesheet and a plain look, the same whatever the reason. A logo or font file that isn't served, for any reason (unknown name, branding off, a stale hash, an uploaded font that is not the chosen typeface), is the same 404. The files' addresses carry a hash, so a changed file is fetched afresh and an unchanged one is kept for a year.
  - **Audit**: `branding.signin_changed` ("Changed the organisation's sign-in page"), with `changes` over `signin_welcome`, shown as "Welcome line". It is written separately from `tenant.branding_updated` and `branding.theme_changed`; one save that changes several writes each. The welcome line is sent in the same `PUT /api/tenants/{id}/branding` as the rest, and is changed only when sent, so an older dashboard tab's save leaves it alone. `GET` of the branding also returns `signin_path` and `signin_url` (`null` when the short name can't be used).
- **Routes** (`branding.manage`):
  - `GET` and `PUT /api/tenants/{id}/branding`. `brand_color` and `email_footer` are always sent (blank clears). `theme`, `accent_color`, `sidebar_color` and `font` are changed only when sent, so an older dashboard tab's save leaves them alone; an unknown theme or font, or `null` for either, is 422, and `font: "uploaded"` without a file is 422 "Upload a font file first.".
  - `PUT` and `DELETE /api/tenants/{id}/branding/logo/{light|dark}` (multipart `file`).
  - `PUT` and `DELETE /api/tenants/{id}/branding/font/{400|500|600|700|variable}` (multipart `file` and `licence_confirmed=true`). A busy server answers 429 "Another font is being checked. Try again in a moment.", a collision 409 "Another change to the fonts was saved at the same moment. Try again.", and a server that can't run the check 503 "Fonts can't be checked on this server right now. Try again later.".
  - `GET /api/branding/font/{organisation}/{slot}.{hash}.woff2` serves a font file to the organisation's members and operators; anything else, a stale hash included, is the same 404.
- **Audit**: the colour, footer and logos are `tenant.branding_updated`, with `changes` keys `brand_color`, `email_footer`, `logo_light` and `logo_dark` (a logo's value is "changed" or "removed"). The theme, Accent, Sidebar and typeface are `branding.theme_changed` ("Changed the organisation's theme"), with `changes` over `theme`, `accent_color`, `sidebar_color` and `font`, shown by their names on the page ("Theme: Keevah → Sand"); one save that changes both groups writes both. Font files are `branding.font_uploaded` (slot, size, hash, file name and the licence confirmation) and `branding.font_removed`.
- **What the dashboard gets**: `GET /auth/me` carries the look in `active.branding`: the theme, the colours as each mode uses them (`color_light`, `color_dark`, `color_sidebar`, `accent_light`, `accent_dark`), the logo addresses, the typeface (`font`) and the uploaded font's files (`font_faces`). It is `null` when branding isn't allowed, or when nothing differs from Keevah's look. A super admin looking at an organisation (its dashboard, or settings with `?tenant_id=`) sees its branding: the shell asks `/auth/me?tenant_id=` for that organisation. The first paint reuses the last look only in a tab using the same organisation, and never on the sign-in pages (`/login` and `/o/…`).
- **Backups**: organisation exports and backups carry the theme, colours, typeface, font files and the sign-in page's welcome line, as they carry logos. An organisation restored from a backup made before themes starts on the Keevah theme with Fira Sans.
- **Who**: `branding.manage` ("Manage branding") is held by Owners and Admins, and can be given to one person as extra access (Settings → Members).

### Settings → Appointments

For appointment booking. Owners and Admins: `appointments.manage`.

- **Calendars**: **Connect a calendar** picks Google or Microsoft 365 (only those set up on the server) and whose
  calendar it is: the organisation's, a department's or a person's on the staff list. The browser goes to Google or
  Microsoft to sign in and comes back to `/calendar/callback`, which finishes the connection. The sign-in uses the
  authorization code flow with PKCE; its `state` is single-use, expires after 10 minutes and only works in the
  browser session that started it. Refresh tokens are encrypted and access tokens renewed automatically. When a
  calendar stops working (access removed, password changed, token expired) it shows **Reconnect**, the audit log
  records `calendar.needs_reconnect`, and types booking into it aren't offered until it's reconnected.
  **Disconnect** revokes Keevah's access at Google (Microsoft: remove it under the account's app permissions) and
  leaves the types that used it without a calendar. Up to 50 calendars per organisation.
- **Appointment types** (up to 20): name, length (5–480 minutes), buffer before and after (0–240 minutes; the buffers
  must be clear in the calendar but may run outside the bookable hours), and which calendar it books into.
- **Bookable hours**: up to three periods a day, in the organisation's time zone (Settings → Opening hours → Time zone). An
  appointment must fit inside a period. Daylight saving changes are handled: a start the clocks skip is never offered.
- **Booking rules**: how far ahead (1–365 days), the minimum notice, and start times every 15, 30 or 60 minutes.
- **Let Keevah book appointments on calls**: booking is offered to callers only when this is on, a calendar is
  connected and working, and a type books into it. The page says what's missing.

Audited: `calendar.connected`, `calendar.reconnected`, `calendar.disconnected`, `calendar.connect_failed`,
`calendar.needs_reconnect`, `appointments.settings_updated`, and each `appointment.booked`, `appointment.rescheduled`
and `appointment.cancelled` (type, start, caller name, call), plus `appointment.email_failed`.

### Appointments on a call

The receptionist gets four tools only when booking is ready: find free times (by type, day and preferred time),
book, reschedule and cancel. She offers two or three times, reads back the type, day, date, time, name and number,
and books only after the caller agrees. Right before creating or moving the event the calendar's busy times are read
again, together with what Keevah has booked into it, and each calendar takes one booking at a time, so two callers
can't get the same time. A retried request (same call, type and start) returns the booking already made, and the
event's id is derived from the same key, so a retry never makes a second event. Callers can move or cancel only
bookings Keevah made, found by the number they're calling from and the day (or a number they give together with the
name it was booked under). A caller who gives an email address gets a confirmation (booked, moved or cancelled)
through the platform's email server, only over an encrypted connection.

**Appointments** (sidebar, `appointments.view`: Owners and Admins, or anyone given **View appointments** as a role permission or as extra access, and only while the organisation has Appointments switched on): upcoming, past or all bookings, each linked to the call it was made on. A
call's page shows the bookings made, moved or cancelled on it (also with `appointments.view`).

**The organisation switch.** Operators turn Appointments on or off for an organisation with **Appointments for this organisation** (Settings → Phone system → Organisation; operators only). Off, the sidebar entry, Settings → Appointments and the bookings on calls disappear for everyone there, operators included, the API answers "Appointments isn't turned on for this organisation." (403), and the receptionist doesn't offer booking. Nothing is deleted. **Settings → Calendar apps → New organisations get Appointments** sets what an organisation created from now on starts with (on by default); organisations that exist keep their own setting. The change is audited as `platform.defaults_updated`. Someone limited to some departments sees only bookings
made on calls they can see.

### About Keevah and Ask for help

**About Keevah** (in the menu under Manage; under More on a phone) is a page about Keevah itself: the first things to
do (**Start here**), what each page is for (**What you can do**) and what changed in each release (**What's new**).
Steps and cards for pages you can't open are left out. **Read the manuals**, at the top of the page, opens this manual
and "Using Keevah day to day", section by section.

**Who can use it.** Two permissions, in the **Help** group under Settings → Roles & permissions:

- **About Keevah** (`guide.view`): the page and the manuals.
- **Ask for help** (`guide.ask`): the **Ask for help** button on the page. It includes About Keevah.

Every built-in role has both. Roles your organisation made before this version were given both once, when Keevah was
updated; untick them on a role to take them away, and they don't come back. Either can also be given to one person as
**Extra access** (see Roles and permissions). A department limit doesn't narrow them, and super admins have both.

**Asking a question.** Press **Ask for help**, type a question about using Keevah (up to 500 characters) and press
**Send**. Ask for help reads only the two manuals, never your calls, callers, members or settings. It answers in a few
short paragraphs, with numbered steps where the manual has them. Under the answer, **From the manual:** links to the
sections it came from, each opening in a new tab so the conversation stays as it is, and a button opens each page it
points to that you can open. When the manuals don't cover the question, it says "The guide doesn't cover that." rather
than guessing, and names the closest section when there is one. You can ask a follow-up: it sees the last few
questions and answers, and a short follow-up such as "Who can do that?" is matched to the manuals together with your
last full question (not another follow-up). A follow-up about something the manuals don't cover still gets "The
guide doesn't cover that." **New conversation** starts again.

**What is sent, and what is kept.** Your question, and the last few questions and answers, are sent to Google's Gemini
with the parts of the manuals that match it, using the same Gemini key as calls unless Ask for help has its own
(below). If the key it uses is
on Google's free tier, Google may use what is sent to improve its products. So, as the panel says, don't type caller
names, phone numbers or other personal details. Keevah doesn't store questions or answers: they aren't saved, logged or
put in the audit log, and the conversation is gone when you leave the page.

**Its own key (optional).** A super admin can give Ask for help a separate Gemini key under Settings → AI models →
Ask for help key, so help questions don't use up the limit calls depend on. While one is saved, Ask for help uses only
that key: if it reaches its limit, help is unavailable for a while and calls aren't affected. **Remove help key** goes
back to the calls' key.

**When it can't answer**, the panel says why:

- No Gemini key: "AI help isn't set up. Ask your administrator to add a Gemini key in Settings → AI models." A super
  admin adds it there.
- Each person can ask 20 questions an hour. After that: "You've asked a lot of questions. Try again in a few minutes."
- Many people asking at once: "Help is busy right now. Try again in a moment."
- Gemini not answering, or no connection: "Help isn't available right now. Try again in a moment."
- A conversation too long to send: "That conversation is too long to send. Start a new conversation."
- Ask for help taken away from you while the panel is open: "You don't have access to Ask for help."
- An answer that ran out of room says "The answer was cut short; ask a narrower question."

## 4. Permission matrix (enforced by the API)

Everything an organisation uses needs a permission (a capability, named below as `calls.view` and so on), and the
platform pages need a super admin. Keevah checks it on every request, not only by hiding what you can't use. Naming
an organisation you can't use gives "Organisation not found", and a missing permission is refused.

| Capability (what it covers) | Owner | Admin | Manager | Receptionist | Staff |
|---|:-:|:-:|:-:|:-:|:-:|
| `dashboard.view`: overview, metrics, board, live calls and the live stream, server status (when shown, not for department-limited people) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `calls.view`: call list, call detail, messages (also needed, with `reports.view`, for the Top and repeat callers and Caller history reports) | ✓ | ✓ | ✓ | ✓ | ✓ |
| `calls.transcripts`: transcripts in the call detail | ✓ | ✓ | switch (on) | switch (on) | switch (on) |
| `calls.export`: CSV export (follows the department limit) | ✓ | ✓ | switch (on) | | switch (off) |
| `reports.view`: the Reports page and running a report (follows the department limit; 30 runs a minute per person) | ✓ | ✓ | ✓ | | |
| `reports.export`: report downloads (10 a minute per person) | ✓ | ✓ | switch (on) | | |
| `reports.build`: build and save reports: the report builder and saving templates, and clone a shared one (needs `reports.view`). Running a shared custom report needs only View reports | ✓ | ✓ | ✓ | | |
| `reports.share`: share templates with roles and departments, and change or delete any shared template. Someone limited to some departments shares only to their own departments, and can change only their own templates | ✓ | ✓ | | | |
| `reports.schedule`: email a saved report on a schedule (needs the template; sending to others needs `reports.share`; the "can export" switch takes it away) | ✓ | ✓ | switch (on) | | |
| `calls.mark_returned`: mark a message returned, or undo it | ✓ | ✓ | ✓ | ✓ | ✓ |
| `calls.resend_email`: email a call's summary again, or share a call with members and staff-directory people (it shows their names and email addresses); can be given to one person as Extra access | ✓ | ✓ | | | |
| `calls.take`: take a live call to your own extension | ✓ | ✓ | ✓ | ✓ | |
| `calls.take_over`: send a live call to the fallback extension | ✓ | ✓ | ✓ | ✓ | |
| `calls.meetings`: bring colleagues into a live call and run the meeting: `GET /api/live-calls/meeting-choices` (names only), `POST /api/live-calls/{call_uuid}/meeting/people` (add someone; a department-limited person only on calls of their departments), `DELETE /api/live-calls/{call_uuid}/meeting/people/{person_id}` (drop), `POST /api/live-calls/{call_uuid}/meeting/leave` and `POST /api/live-calls/{call_uuid}/meeting/end`. Also needs "Let staff send live calls to the fallback" and Meetings (Settings → Receptionist) switched on; refused 409 otherwise. Audited as `meetings.started`, `meetings.person_added`, `meetings.person_dropped` and `meetings.ended` | ✓ | ✓ | ✓ | ✓ | extra |
| `calls.meetings_outside`: add an outside UAE number to a meeting (needs `calls.meetings`, which it includes, and Dial out switched on); the audit line shows the number in its national form (for example 050 123 4567), never the number the phone system dials | ✓ | ✓ | ✓ | extra | extra |
| `calls.block`: block and unblock callers (Blocked numbers, Block this number), the allow list, and the block list in the Spam and blocked report | ✓ | ✓ | ✓ | ✓ | |
| `settings.view`: read reception settings and the AI notice | ✓ | ✓ | ✓ | | |
| `settings.reception`: PBX, persona, voice and samples, receptionist name, call handling, notifications, retention, time zone, PBX and email tests | ✓ | ✓ | | | |
| `settings.departments`: departments, their options, the fallback extension, the staff matching options (extension length, prefixes, caller ID name), live transfer, and the staff list (not its dial-out PINs) | ✓ | ✓ | ✓ unless department-limited | | |
| `settings.staff`: Settings → Staff directory: see and edit the staff list (names, extensions, departments, email addresses) and upload it; never dial-out PINs, staff matching or Departments. Needs no `settings.view`. A role's copy goes with a department limit, like `settings.departments`; one given to a person alone does not | ✓ | ✓ | ✓ unless department-limited | extra | extra |
| `settings.sharing`: Settings → Staff directory → Who calls can be emailed to: nobody, staff at the organisation's own domains (the default) or everyone on the staff directory, whatever the domain. Audited as `tenant.staff_share_mode_changed`. Needs no `settings.view`; a department limit does not narrow it | ✓ | ✓ | extra | extra | extra |
| `settings.hours`: opening hours | ✓ | ✓ | ✓ unless department-limited | | |
| `settings.ai_notice`: notice wording, on/off, Listen | ✓ | ✓ | | | |
| `recordings.listen`: play a call's recording (also needs `calls.transcripts`): `GET /api/call-logs/{id}/recording`, which supports byte ranges; audited as `recording.played` | ✓ | ✓ | | | |
| `recordings.download`: save a call's recording (also needs `calls.transcripts`): `GET /api/call-logs/{id}/recording/download`; audited as `recording.downloaded` | ✓ | ✓ | | | |
| `recordings.delete`: delete a call's recording, keeping the call: `DELETE /api/call-logs/{id}/recording`; audited as `recording.deleted` | ✓ | ✓ | | | |
| `recordings.manage`: the call recording settings (`call_recording_enabled`, `call_recording_keep_days`, `call_recording_excluded_departments`, `call_recording_in_backups`); audited as `recording.settings_changed` | ✓ | ✓ | | | |
| `dial_out.manage`: dialling out, the outside-line prefix, staff PINs, the returning caller settings | ✓ | ✓ | | | |
| `contacts.view`: open Contacts and see the list | ✓ | ✓ | extra | extra | extra |
| `contacts.edit`: add and edit contacts, answer a suggested name (includes `contacts.view`) | ✓ | ✓ | extra | extra | extra |
| `contacts.delete`: merge and delete contacts (includes `contacts.view`) | ✓ | ✓ | extra | extra | extra |
| `appointments.view`: the Appointments page and a call's bookings | ✓ | ✓ | extra | extra | extra |
| `appointments.manage`: Settings → Appointments: connect and disconnect calendars, appointment types, bookable hours, booking rules | ✓ | ✓ | | | |
| `branding.manage`: Settings → Branding: theme, colours, typeface and font files, logo, email footer (only when a super admin has allowed branding) | ✓ | ✓ | extra | extra | extra |
| `knowledge.view`: knowledge, Couldn't answer, Ask Keevah (read only without `knowledge.edit`) | ✓ | ✓ | ✓ | | |
| `knowledge.edit`: upload, add, change and remove knowledge; answer or dismiss questions | ✓ | ✓ | ✓ | | |
| `members.view`: the Members page and the roles list | ✓ | ✓ | | | |
| `members.invite`: invite or add people, resend and cancel invites | ✓ | ✓ | | | |
| `members.change_role`: change people's role, switches and extension, switch them off, remove them, and (for people only here) their sign-in details | ✓ | ✓ | | | |
| `roles.manage`: Settings → Roles & permissions | ✓ | ✓ | | | |
| `usage.view`, `setup.run` (Setup checklist, test calls), `audit.view` | ✓ | ✓ | | | |
| `integrations.manage`: Settings → Webhooks and Settings → API tokens: add, change, test, switch off and delete webhooks, their delivery logs and signing secrets; make and revoke API tokens (never with more than the maker can do). Someone limited to some departments can't add or change a webhook or make a token | ✓ | ✓ | | | |
| `callers.data_requests`: Settings → Privacy → Caller data requests (find, export, erase, don't record); never for department-limited people | ✓ | ✓ | | | |
| `guide.view`: the About Keevah page and the manuals | ✓ | ✓ | ✓ | ✓ | ✓ |
| `guide.ask`: Ask for help, answered from the manuals by Google's Gemini, 20 questions an hour per person (includes `guide.view`) | ✓ | ✓ | ✓ | ✓ | ✓ |

**Report downloads.** A download of 5,000 rows or more (ready-made reports and templates alike) becomes a background job, and people with Download reports (`reports.export`) see their own under Downloads on the Reports page. The all-organisations view never creates one: over 5,000 rows (5,000 calls for a summary report, which has no long table) it asks for one organisation. Only the person who asked can download the file, while their access is unchanged, for 24 hours. The "ready" email goes to them alone, with no caller data and no attachment, only when the email server uses TLS; it links to Downloads when the public address is set, and otherwise says where to find it. The files are in `<data folder>/report-exports/<organisation id>/` (mode 700) and are never in an organisation backup. A caller erase deletes the downloads that name the caller (directly or through a template) and bumps the organisation's erase marker: every other ready download expires, and builds in progress are discarded and rebuilt. Clear history deletes every download of the organisation, and bumps the marker too, so a build in progress is never marked ready. Removing the member who asked, permanently deleting their account and Remove organisation delete the downloads concerned. Data retention expires the downloads whose dates reach into the days it purges; it doesn't bump the erase marker, so other downloads keep their 24 hours. Deleting a template fails its waiting or running downloads; a finished file stays until its 24 hours end. A job still waiting or being prepared 7 days after it was asked for (as after a backup restore) fails at the hourly sweep, so it never builds or emails anyone. Caps: 2 being prepared per person, 5 per organisation and 20 on the server. Background Excel and CSV stop at 100,000 rows and PDF at 5,000. The work runs in one separate process, one build at a time, started by the process that runs the timed jobs; it runs at lowered priority except on Windows, which has no such setting there (nor the no-follow file open used elsewhere). In a streamed Excel file, column widths come from the first 1,000 rows. There are no new permissions.

An organisation's own roles hold whichever of these they're given. `PUT /api/tenants/{id}` checks only the fields
whose value actually changes, each against its capability (`TENANT_FIELD_CAPS`); name, subdomain, status, server
status and phone wiring are operators' only. Super admins have every capability in every organisation.

Who can give and change which role: someone with `members.invite` (to invite) or `members.change_role` (to change)
may give a role only when it holds no capability they don't hold themselves, after their own switches, and only
Owners give the Owner role. They may change someone only when they could give that person's current role, and a role
change needs giving the new one too. Nobody changes their own role, switches or status, and the last active Owner
can't be demoted, switched off or removed. For the built-ins that works out as:

| The actor | Owner | Admin | Manager | Receptionist | Staff |
|---|:-:|:-:|:-:|:-:|:-:|
| Owner, super admin | ✓ | ✓ | ✓ | ✓ | ✓ |
| Admin | | ✓ | ✓ | ✓ | ✓ |
| Manager, Receptionist, Staff | | | | | |

An organisation's admins change a person's sign-in details (email, password, two-step) only when that person
belongs to no other organisation. Otherwise only the person (My account) or a super admin can.

- **Upgrade:** the built-in Manager now holds `reports.build`, so a custom role with `members.change_role` but without `reports.build` can no longer give or manage Managers; tick Build and save reports on that role to restore it.
- **Upgrade:** the organisation's own roles were given `guide.view` and `guide.ask` once, when Keevah was updated to the version with About Keevah. A role that unticks them afterwards keeps them off.
- **Rolling back:** a Keevah version from before About Keevah doesn't know **About Keevah**, **Ask for help**, **Manage who calls can be emailed to**, **Start meetings** or **Add outside numbers to meetings**. If Keevah is rolled back to one with today's data kept, changing a custom role's permissions there, or changing anything on someone's entry under Settings → Members, removes them from that role or person, and updating Keevah again doesn't give them back: tick them again on the role (Settings → Roles & permissions) or under the person's **Extra access**. Built-in roles, Owners and Admins keep them.

The table below is the earlier, per-feature view; where it says "Admin" read Owner and Admin, and "Viewer" Staff.

| Capability | Super admin | Admin | Viewer |
|---|:-:|:-:|:-:|
| Dashboard, call logs, live calls | all orgs | own org | own org |
| Server status on the dashboard | whole platform, with details | own org's plain states, when switched on | same as admin |
| Messages to return: mark returned, or undo it (audited) | any org | own org | own org (Staff can, since people and permissions) |
| Export call logs (audited) | ✓ | own org | |
| Members: invite, change role and access, switch off, remove (audited; Settings → Members) | any org | own org, by the grant table | |
| Change own role or active state | | | |
| Change own password | My account (needs current password) | same | same |
| Change own name, phone, email; two-step sign-in; devices; activity | My account (email and two-step changes need the password) | same | same |
| Change someone's email or phone, reset their two-step sign-in | ✓ (any) | own org, only someone who belongs nowhere else | |
| Departments: Rings, Transfer (audited); Staff directory: Send notes (audited per person) | any org | own org | |
| Staff list (audited as edited, never the names) | any org | own org | |
| Dialling out: the switch, outside-line prefix, staff dial-out PINs and Contacts (audited; PINs never shown) | any org | own org (Owners and Admins) | |
| Organisation settings (every page from Voice and greeting to Phone system) | any org | own org (not name/subdomain/active/server status switch) | |
| Organisations: create, deactivate, show server status to their staff | ✓ | | |
| Knowledge: add and remove documents, URL links and notes; edit a note; update a link; dismiss a question (audited); Ask Keevah (not audited) | any org | own org | |
| Audit log | all events | own org's events only | |
| Update Keevah: now or scheduled, with their password (audited) | ✓ | | |
| Platform settings (email server, AI models, sign-in security) and System health | ✓ | | |
| Usage: calls and minutes per month | any org | own org | |
| AI cost: rates, per-organisation cost table, CSV (audited) | ✓ | | |
| AI notice: on/off switch, wording, listen, reset (audited) | any org | own org | |
| Waiting audio: the choice, each department's own, uploads, deletions (all audited), previews and its test call (`settings.reception`) | any org | own org | |
| Call recording: the settings (`recordings.manage`), and playing, downloading and deleting a call's recordings (their own permissions; all audited) | any org | own org | |
| Include the transcript in summary emails (audited) | any org | own org | |
| Setup checklist and dashboard banner | any org | own org | |
| Place a test call (audited, with the number dialled, and how it ended) | any org, any number | own org; extensions (2–6 digits) and UAE numbers only, never `0900`/`+971 900` premium or international numbers (403 "Ask the platform operator to ring this number.") | |
| Phone system wiring: trunk and route names (audited) | ✓ | can't change (403) | |
| Invite people by email, resend an invite (audited); an existing account just joins | ✓ (any role) | own org, roles they may give | |
| Backups: status, Back up now with its choices, downloads, Keep and Unpin (all audited); outage alerts: incidents, Send test alert (audited) | ✓ | | |
| Clear history, Remove organisation (audited) | ✓ | | |

Safeguards: admins can't create or promote super admins, can't see or edit users
outside their organisation, and nobody can change their own role or deactivate themselves. Since the
person acting is always an active super admin and can't deactivate themselves, the last active super
admin can't be deactivated through the API.

## 5. What changed in this round
<!-- guide:skip -->

Backend:
- `backend/models/audit.py`: `audit_events` table. Updates and deletes are refused at ORM level.
- `backend/models/system_setting.py`: `system_settings` table (one validated JSON value per key).
- `backend/services/audit_service.py`: `record(...)`, which strips secret-looking keys, plus the failed-sign-in count used for lockout.
- `backend/services/security_policy.py`: the lockout policy (`GET`/`PUT /api/system/security-policy`).
- `backend/services/system_status.py` and `backend/routers/system.py`: `/api/system/status`, `POST /api/system/checks/{gemini|asterisk}`.
- `backend/routers/audit.py`: `GET /api/audit-events` (filters: category, action, outcome, email, dates, organisation; paged).
- `backend/routers/auth.py`:
  - lockout and auditing on sign-in and sign-out;
  - `POST /auth/password`;
  - `GET /auth/sessions`;
  - `POST /auth/sessions/revoke-others`.
- `backend/routers/users.py`: every change is audited, and your own password can't be changed here.
- `backend/routers/call_logs.py`: exports are audited.
- `backend/middleware/rate_limit.py`: the 200/min limit now really applies to `/api` and `/auth`.
- `telephony/fastagi.py`: answers `agi://…/health` without registering a call.

Dashboard: `features/account`, `features/audit`, `features/system`, a shared `components/common/Section`,
two sidebar items, and a "My account" menu item.

### Second round (2026-10-24)

Backend:
- `backend/voice_catalog.py`: the one list of the thirteen voices. Samples come from `backend/services/voice_service.py`.
- `backend/schemas/tenant.py`: `receptionist_name`, `time_zone`, `opening_hours` and `retention_days`, each validated (real time zones only; hours must open before they close and not overlap; 7 to 3650 days).
- `backend/services/local_time.py`: an organisation's calendar. Used for "calls today", the call-log and audit-log date filters, and `time_zone` in `/auth/me`.
- `backend/services/retention.py`: the hourly purge, started from `backend/main.py`.
- `backend/config.py`: production refuses the `.env.example` secrets; `DB_ENCRYPT_KEY` must be a Fernet key.
- New columns are added to existing databases at start-up (`backend/database.py`).

Telephony: `telephony/hours.py` decides whether the office is open, in the organisation's time zone, and when it reopens. `telephony/server.py` tells the AI the local time and leaves out transfers to departments and staff while closed.

Email (finished from the other session's work):
- `backend/services/email_settings.py` and `/api/system/email-settings`: the platform email server.
- `backend/services/email_service.py`: summaries go only to the organisation's own recipient, through the platform server. Failures are audited as `call_logs.email_failed`. Times are in the organisation's zone.
- `backend/services/system_status.py`: the "Call summary emails (24 h)" check.
- Dashboard: `features/system/EmailSettingsSection.tsx`, `features/settings/NotificationsSection.tsx`, and a shared `components/common/TestResult.tsx` for every test button.

Call reliability (built in a separate branch, merged in `2a1acaf`):
- `telephony/gemini_audio_bridge.py`: session resumption, and retries for a busy Gemini.
- `telephony/call_session.py`: ringback while connecting, press 0, the silent-caller check, and why each call ended.
- `telephony/fastagi.py` and `telephony/service.py`: the `/ended` AGI answer that lets the dialplan send a caller to a person after a crash.
- `asterisk/extensions.conf.example`: the new dialplan.
- `call_logs.end_reason`, the System page "AI problems (24 h)" check, and "How it ended" in call details.

Dashboard:
- Settings sections `HoursSection` and `RetentionSection`, plus the receptionist name field.
- `components/ui/native-select.tsx`.
- `lib/format.ts` shows every time in the organisation's zone.

### Third round (2026-10-25): the group dashboard

Backend:
- `backend/models/call_tally.py` and `backend/services/call_tally.py`: `call_tallies`, one row per organisation, local date and hour. Each call is counted when its record arrives; existing calls are counted once at start-up. Retention doesn't touch it, so the dashboard's history outlives deleted call records.
- `backend/services/dashboard_stats.py`: the numbers for any dates (quick choices or 1 to 366 days), in each organisation's own days and hours, compared with the same length of time before (today: with yesterday up to the same hour).
- `backend/services/dashboard_status.py`: the server status panel. The whole platform for super admins; for an organisation with the switch on, plain states only. The phone-exchange check runs at most once a minute.
- `backend/routers/dashboard.py`: `GET /api/dashboard` (the group or one organisation for super admins; always their own for everyone else) and `GET /api/dashboard/status`.
- `tenants.show_server_status`, added to existing databases at start-up.

Dashboard:
- `features/dashboard/DashboardPage.tsx`: one page for the group and each organisation, replacing the board (`features/board/BoardPage.tsx`).
- The dates live in the address (`?range=7d`, `?from=2026-10-01&to=2026-10-24`), with `period.ts` and `DateRangePicker.tsx`.
- `HeadlineNumbers`, `CallsChart`, `CallOutcomes`, `ByOrganisation` and `ServerStatusPanel`; `LiveCalls`, `RecentCalls` and `OrganisationBand` moved into their own files.
- The switch is in `features/settings/OrganisationSection.tsx`.

Dashboard v2 (same day; spec `docs/superpowers/specs/2026-10-25-dashboard-v2-design.md`):

Backend:
- `backend/models/call_tally_breakdown.py` (`call_tally_breakdowns`: calls by intent and by department per organisation and local date), `call_tallies.after_hours` and `call_logs.returned_at`. All three are added to existing databases at start-up; `after_hours` and the breakdowns are backfilled once from the call records, and `returned_at` starts empty.
- `backend/services/call_tally.py`: the new counts.
- `backend/services/dashboard_stats.py`: the numbers behind the trends, busiest times, reasons and departments.
- `backend/routers/call_logs.py`: `GET /api/call-logs/messages`, and `POST`/`DELETE /api/call-logs/{id}/returned` (audited as `call_logs.message_returned` and `call_logs.message_unreturned`).

Dashboard, in `features/dashboard/`:
- the status pill, alert strip and "updated" line: `StatusPill.tsx`, `AlertStrip.tsx`, `UpdatedAgo.tsx`;
- the tile trends: `Sparkline.tsx`;
- the new sections: `BusiestTimes.tsx`, `WhatCallersWanted.tsx`, `ByDepartment.tsx` (both on `RankedBars.tsx`), and `MessagesToReturn.tsx`;
- the helpers behind them: `breakdowns.ts`.

Elsewhere:
- the returned control is in `features/call-logs/CallDetailSheet.tsx`;
- the heatmap shades are `--heat-0` to `--heat-5` in `index.css`, checked by `test/contrast.test.ts`.

### Fourth round (2026-10-25): the knowledge base

Spec: `docs/superpowers/specs/2026-10-25-knowledge-base-design.md`.

Backend:
- `backend/models/knowledge.py`: `knowledge_sources`, `knowledge_pages`, `knowledge_chunks` and `knowledge_questions`.
- `backend/schemas/knowledge.py` and `backend/routers/knowledge.py`: `GET /api/knowledge`, documents, URL links (add, update, pages), notes, dismissing a question, and `POST /api/knowledge/ask` (10 a minute per person). Admins only; every change is audited, never with note text.
- `backend/services/knowledge/`: `storage.py` (encrypted files in `KNOWLEDGE_DIR`), `extract.py` (PDF and Word), `crawl.py` (the web reader), `index.py` (chunking, embedding, search), `jobs.py` (background reading), `providers.py` (Gemini), `ask.py` and `questions.py`.
- `backend/routers/internal.py`: `GET /internal/knowledge/{tenant_id}/search`, and `has_knowledge` in the call's settings. Questions the receptionist couldn't answer travel in the call's ingest payload (`unanswered_questions`).
- `GEMINI_EMBEDDING_MODEL`, `KNOWLEDGE_RELEVANCE_FLOOR` (default 0.64, measured 2026-10-26; changing the model or vector scheme means every source is read again) and `KNOWLEDGE_DIR` in `backend/config.py`; `KEEVAH_ENV_FILE` chooses the settings file (default `.env`, empty for none); `pypdf`, `python-docx` and `python-multipart` in `requirements.txt`.

Telephony: `search_knowledge` in `telephony/gemini_audio_bridge.py` (offered only when the organisation has knowledge), `telephony/call_session.py` and `telephony/backend_client.py`.

Dashboard: `features/knowledge/` (`KnowledgePage`, `Documents`, `UrlLinks`, `LinkPages`, `Notes`, `NoteForm`, `CouldntAnswer`, `AskKeevah`, `HowItAnswers`, `SummaryLine`, `StateLine`, `api.ts`, `format.ts`) and the Knowledge entry in `features/settings/`.

### Fifth round (2026-10-26): the commercial launch pack

Spec: `docs/superpowers/specs/2026-10-26-commercial-launch-pack-design.md`. Every viewer request to a new admin route gets 403; an admin's organisation is always their own; a super admin names one (`tenant_id`) on organisation-scoped routes.

Foundations:
- `backend/services/scheduler.py`: the one scheduler for timed jobs, with a lock file (`SCHEDULER_LOCK_FILE`) so only one process runs them.
- `backend/services/notifications/`: the alert sender (email today) and `notify_operators` for every active super admin.
- `backend/services/alerts/` (`engine.py`, `monitors.py`) and `incidents`: the outage checks and their history. A problem opens after 2 failed checks and closes after 2 good ones. "Resolved" goes out once the check's own results have been good for 15 minutes in a row from the result that closed it (`incidents.steady_since`): never while its latest result (the engine's run for that check) is a failure, and a failure in those 15 minutes clears `steady_since`, which is set again by the second good result after it. It's judged from that check's results, not the clock, so another check reporting in the same scheduler tick can't release it; a check not heard from since a restart goes by the clock from `steady_since`. Failing again before then (within 60 minutes of closing, while "Resolved" is still held back) opens the same incident again, with no second "Down"; once "Resolved" has gone out, a new failure is a new incident with its own "Down". `forget` settles a held "Resolved" as "No longer watched", and `open_keys` includes held incidents so the line round forgets them too. At most 12 alert emails an hour; none in the first 2 minutes after start-up; one reminder a day at 09:00, for incidents whose last email is at least 12 hours older than that 09:00. A line is watched once the organisation is active and both its trunk and route are set; the Gemini check's "calls couldn't connect" count leaves out test calls.
- `backend/services/public_links.py`: links built from `PUBLIC_BASE_URL`.

Features:
- Usage: `backend/services/usage.py`, `ai_cost.py`, `backend/routers/usage.py` (`GET /api/usage`, `GET /api/system/usage`, `GET`/`PUT /api/system/ai-cost-rates`). `call_tallies.rounded_minutes` holds each call rounded up.
- AI notice: `backend/services/ai_notice.py` (wording, recording, health check), `GET /api/tenants/{id}/ai-notice` and `POST …/ai-notice/preview`; `telephony/notice.py` and `telephony/call_session.py` play it. `tenants.ai_notice_template`.
- Transcript in emails: `tenants.email_include_transcript` (false); `backend/services/email_service.py`.
- Backups: `backend/services/backup/` (`archive.py`, `targets.py` with FolderTarget, SmbTarget and S3Target, `options.py` for Settings → Backups, `runner.py`, `rekey.py` for moving servers, `restore.py` for restores from the dashboard), `backend/services/identity.py` (the server id in `data/identity/`, never backed up) and `licence.py` (the licence slot: SelfHosted today), `backend/routers/backups.py` (`/api/system/backups`, `/run` one every 10 minutes for everyone together (an optional body: scope, organisation_id, destination, label, keep), `/preflight` (running, the wait, kept, free space), `/list`, `/archives/{name}/download` (the encrypted file, its sha256 in `X-Checksum-SHA256`), `/archives/{name}/keep` (PUT keeps, DELETE unpins; at most 10), `/settings`, `/test-location` 10 a minute (a folder failure has a `code` and `can_create`; a pass may have a `warning`), `/create-folder` 10 a minute (#24: the missing folder only, mode 700, never under an unmounted `/etc/fstab` mount point), `/copy`, `/restore`, `/restore/uploads` in parts of up to 8 MB and 50 GB in all, `/restore/check` 10 an hour), `scripts/restore_helper.sh` (root's keevah-restore, started by keevah-restore.path), `scripts/backup_now.py`, `scripts/restore_backup.py`. New dependency `pyrage`. Each run, and the hourly watch's first run at start-up, deletes `.keevah-backup-<8 characters>` staging folders beside the database and `keevah-backup-<time>Z.tar.gz.age.part` files in `BACKUP_DIR` not changed for an hour (those names only, links never followed). The restore script prints every destination before `--apply` moves anything and refuses (everything stays in `restore-staging/`) a database not ending `.db`, settings not named `.env`, a folder part that is a file, `--root` itself, one part inside another, or anything under `backend/`, `frontend/`, `telephony/`, `scripts/`, `.git/`, `.venv/` or `restore-staging/` (all compared without case). Back up now (#25): each archive saved to a location has a `backup_records` row (`backend/models/backup_record.py`: who, why, label, kept, sha256), keyed by its name and the location; retention skips kept ones and counts each organisation's `keevah-org-<subdomain>-<time>Z.tar.gz.age` apart. A backup of one organisation is `archive.build_organisation`: the database copy keeps the rows `ORG_ROWS` lists and empties every other table (tests check each model is in `ORG_ROWS` or `ORG_LEFT_OUT`), its manifest says `scope: "organisation"` (format 3) and every restore refuses it. A backup made for download waits in `<data folder>/backup-downloads/` (mode 700) for an hour or until downloaded; the hourly watch removes it after that. Progress is SystemSetting `backup_progress` while a run lasts.
- Alerts: `GET /api/system/incidents`, `POST /api/system/alerts/test`.
- Setup and test calls: `backend/services/setup_checklist.py`, `test_calls.py`; `GET /api/tenants/{id}/setup`; `POST`/`GET /api/tenants/{id}/test-calls`; `POST /internal/test-calls/claim`; `tenants.asterisk_trunk` and `asterisk_context` (each unique); `call_logs.is_test`; `test_calls` table.
- Invites: `backend/routers/invites.py` (`POST /auth/invite/accept`), `POST /api/users/{id}/invite`, `invite: true` on `POST /api/users`; `users.invite_sent_at`, `invite_failed`.
- Clear history and Remove organisation: `backend/services/org_erasure.py`; `POST /api/tenants/{id}/clear-history` and `…/remove` (10 a minute each), the typed name in `confirm_name`.

Limits, checked against the code: 5 test calls an hour per organisation and one at a time, a test stuck 10 minutes is closed; invites last 72 hours and can be resent after a minute; 14 backups kept by default (a count of archives, of the whole server's and of each organisation's apart); at most 10 kept (pinned) backups; a backup made for download waits an hour; backup leftovers are deleted after an hour unchanged; 26 hours without a good backup is an incident; the notice is at most 240 characters; 12 alert emails an hour; "Resolved" waits for 15 minutes of the check's own good results (a failure starts them again) and an incident reopens only while its "Resolved" is held back, reminders are at least 12 hours apart; test calls never ring 112, 911, 999, 998, 997, 996 or 000, however many dialling prefixes (`+`, `00`, `971`, a trunk `0`) come first.

Audited events (details never include passwords, tokens, transcripts or file contents):

| Event | Who | Notes |
|---|---|---|
| `usage.exported` | super admin | the month; platform-wide line |
| `ai_cost_rates.changed` | super admin | before and after |
| `tenant.ai_notice_changed` | admin, super admin | before and after wording |
| `tenant.email_transcript_changed` | admin, super admin | on or off |
| `tenant.wiring_changed` | super admin | trunk and route, before and after |
| `test_call.requested` | admin, super admin | the number dialled |
| `test_call.finished` | system | however the test ended: `outcome` (`finished`, `no_answer`, `failed`) with the reason (`detail`) or the call record (`call_log_id`); never the token |
| `backup.run_requested` | super admin | "Back up now", with its options: scope, organisation, destination, label, keep |
| `backup.downloaded` | super admin | which backup, its sha256 and size, and whether it was made for download or came from the location |
| `backup.kept` / `backup.unpinned` | super admin | which backup and its label |
| `backup.failed` | system or the person who pressed the button | the reason, what started it and, for Back up now, its options |
| `backup.settings_changed` | super admin | the settings before and after (a saved secret only as has_*) |
| `backup.location_tested` | super admin | the location (no secret) and the result |
| `backup.folder_created` | super admin | the backup folder Create folder made (mode 700, owned by the service user) |
| `backup.copy_requested` | super admin | copying the old location's backups to the new one |
| `backup.restore_checked` | super admin | which backup, when it was made, whether it came from this server (or why the check failed) |
| `backup.restore_refused` | super admin | a wrong password when asking for a restore |
| `backup.restore_requested` | super admin | the backup handed to the restore helper |
| `backup.restore_completed` / `backup.restore_failed` | the person who asked | recorded when Keevah starts on the restored data (or after a rollback) |
| `alert.test_sent` | super admin | how many were sent |
| `user.invited`, `user.invite_resent` | admin, super admin | |
| `user.invite_accepted` | the invited person | |
| `user.invite_failed` | system | the email couldn't be sent |
| `tenant.history_cleared` | super admin | what was erased, by kind |
| `tenant.removed` | super admin | name, id and what was erased; the audit log keeps it. The organisation's earlier lines stay with their details blanked (`{}`): action, outcome, actor, time and target are kept |

### People and permissions (R2 and R3)

Spec: `docs/superpowers/specs/2026-10-27-people-and-permissions-design.md`; plan:
`docs/superpowers/plans/2026-10-27-people-and-permissions.md`.

- Every route reads the scope (`backend/services/scope.py: resolve_scope`): the organisation the request names
  and what the person may do there. Only `require_role`'s definition is left (`tests/test_no_legacy_guards.py`: 0
  uses).
- Calls, messages, export, metrics, the board, the dashboard and live calls follow departments
  (`call_service.department_clause`); a department-limited person's dashboard is built from the call logs. The live
  stream re-checks access on a clock and ends when the person's access changes.
- Audit lines record the organisation and the actor's role at the time (`actor_role`); an organisation's log also
  shows its current members' sign-ins.
- `/auth/me?tenant_id=` lists the usable memberships and the active organisation's capabilities, which decide every
  menu, page and button in the dashboard. An organisation switcher appears for people in more than one.
- The members API (`/api/tenants/{id}/members`) and Settings → Members replace the Users page. Invites are pending
  memberships: someone who already has an account just joins, and each organisation's link is its own.
  `/api/users` is now operators' only (Settings → Platform → Accounts). A new organisation can invite its first
  Owner.
- Staff can mark messages returned: the one permission that widened.

### Roles, the Receptionist and Take call (issue #17)

- Roles are rows (`roles`, `memberships.role_id`); `effective_caps` reads the role row and then the switches. The
  built-ins are seeded at start-up and every membership points at its row; nothing needs doing by hand.
- New capabilities: `calls.take`, `roles.manage`, and `members.manage` split into `members.invite` and
  `members.change_role`. Managers gain `calls.take`.
- Giving roles is a subset rule (section 4). Settings → Roles & permissions makes the organisation's own roles.
- Each person has an extension per organisation, and Take call rings it (section 3).
- Knowledge is read only for a role with `knowledge.view` but not `knowledge.edit`.

### Waiting audio (issue #27)

- **Setting:** `tenants.waiting_audio` (JSON; null is the hold tone): `{"default": {source, track, file_id, messages, message_every}, "departments": {name: {source, track, file_id, messages: bool}}}`, schema in `backend/schemas/waiting_audio.py`. Saved through `PUT /api/tenants/{id}` with the other settings (`TENANT_FIELD_CAPS`: `settings.reception`, departments' own included); renamed or removed departments take their own with them. Audited as `tenant.waiting_audio_changed` with a summary (never the messages' words).
- **Uploads:** `waiting_audio_files` rows (kind, name, sha256 key, length, rights confirmed, who). `backend/services/waiting_audio.py` checks the content (not the name), reads WAV with the standard library and anything else with `ffmpeg`, then trims, evens out and (for music) crossfades the loop, and keeps only the 8 kHz result in `WAITING_AUDIO_DIR/<tenant>/<key>.pcm`. Routes in `backend/routers/waiting_audio.py`: list (`settings.view`), upload, delete (409 while in use), play an upload, play a track or the tone, preview a typed message, and the test call (all `settings.reception`). Audited as `waiting_audio.uploaded` / `waiting_audio.deleted`.
- **Built-in music:** `telephony/hold_music.py` generates the four tracks note by note at 8 kHz (no recordings, nothing to license), placed on a circle so the loop has no seam; the levels every waiting sound is brought to live there too.
- **Typed messages** are recorded by the AI notice's job (`ai_notice.wanted`), keyed by words, voice and model, and kept by its tidy-up.
- **Calls:** `/internal/config` sends the choice resolved to keys; `telephony/waiting.py` makes each wait's player (fallbacks: a missing upload is the hold tone, a missing message is left out) and `telephony/call_session.py` plays it in all three waits, fading 200 ms on answer, when Keeva speaks again, and into the first words she says. A test call (`test_calls.purpose = "waiting_audio"`) is claimed as usual, plays in `telephony/service.py`, hangs up and reports `/internal/test-calls/finished`; Setup's list leaves it out.
- **Transfers Asterisk handles (#30):** `backend/services/transfer_audio.py`, called from `asterisk_config.sync()` (start-up, every organisation save, after typed messages are recorded, and the hourly notice job), writes each wired organisation's and department's choice as `ASTERISK_CONFIG_DIR/moh/<class>/wait.sln` (8 kHz slin, messages mixed in every `message_every` seconds) and a `mode=files` class in `ASTERISK_CONFIG_DIR/musiconhold.conf`; a changed class list requests the reload (the reload unit runs `module reload res_musiconhold.so`). `/internal/config` adds each choice's class as `moh`; `telephony/waiting.py transfer_class()` picks it, and `AsteriskTransferer` sets `AI_MOH_CLASS` before the Redirect (cold transfer: the department's; press 0 and the fallback: the organisation's; staff dial-out: empty, ringing). The route sets the organisation's class for the dialplan's own fallback `Dial()`.
- **Health, backups, removal:** System health → Waiting audio; `waiting_audio/` in whole-server and one-organisation backups (`waiting_audio_files` in `ORG_ROWS`); Remove organisation deletes the folder.

### Call recording (issue #32)

- **Settings:** four columns on `tenants`: `call_recording_enabled` (false), `call_recording_keep_days` (null: until deleted; otherwise 30, 90, 180 or 365), `call_recording_excluded_departments` (JSON list of department names, de-duplicated; an unknown name is a 422) and `call_recording_in_backups` (true). They are saved through `PUT /api/tenants/{id}` like the other settings, each needing `recordings.manage` in `TENANT_FIELD_CAPS`. Turning it on is judged by `backend/services/call_recording.py` `problem()`: `ai_notice.tells_recorded(tenant)` must hold (the notice is on, and the wording callers hear, `ai_notice.effective_template` after `wording()`'s fallbacks to the standard wording, with its `{organisation}` and `{receptionist_name}` placeholders removed as `validate()` removes them, matches `ai_notice.says_recorded`: the word "record", "recorded" or "recording" with no "not", "never", "no" or "n't" (straight or curly apostrophe) in the three words before it, and never "unrecorded"; any case and spacing), and `shutil.which("ffmpeg")` must find ffmpeg on the backend's host. While recording is on, every save is judged after the update with the same helper: refused with `KEEP_NOTICE` when the request touched `ai_notice_template` or `ai_notice_enabled`, otherwise with `KEEP_NOTICE_DEFAULT`. A department on the exclusion list can't be renamed or removed. Audited as `recording.settings_changed` with `{"fields": [...]}`, and left out of the generic `tenant.updated` line so department names never reach the log.
- **The recorder:** `/internal/config` sends `recording: {enabled, excluded_departments}`, and `telephony/call_session.py` reads it once when the call starts. `enabled` is true only when `call_recording_enabled` is on, `ai_notice.tells_recorded` holds (whatever route got the organisation into its state) and the caller (the `caller` query, as E.164 with the organisation's country code) isn't on the opt-out list (`caller_data.is_opted_out`); a failed opt-out lookup records nothing. `telephony/recorder.py` keeps each side's 8 kHz audio in a buffer: up to five seconds until the encoder is running (`STARTUP_FRAMES`, mixed into its queue as it starts, so a slow start doesn't clip the notice), then half a second at most (`SIDE_FRAMES`; older audio is dropped), and every 20 ms mixes one frame from each (silence for a quiet side) into stereo, caller on the left and Keeva on the right. The caller's audio is taken as it arrives from Asterisk, before echo gating and noise reduction; Keeva's is each frame the pacer wrote (the notice, Keeva, waiting audio and ringback). The stereo goes to one `ffmpeg` child: `-f s16le -ar 8000 -ac 2 -i pipe:0 -c:a libopus -b:a 24k -application voip -f ogg pipe:1`, so no raw audio is kept (24k in `voip` mode, because at 16k libopus folds the two sides together). `ffmpeg` is found with `shutil.which("ffmpeg")` on the telephony host; without it the call isn't recorded and its record says "ffmpeg is not installed". At two hours (`max_seconds` 7200) the recorder stops taking audio and keeps what it has (`recording_note` "too long"). Feeding stops when the call is handed over (a transfer or a meeting), and starts again if a cold transfer or dial-out fails and the caller comes back. The caller's side isn't fed while a dial-out PIN is being collected (`_pin_keys` set), so keypad tones a trunk sends in the audio stay out. The encoder is started in the background so neither the notice nor the AI connection waits for it.
- **Finishing:** after the caller's line is closed, `_finish_recording` gives starting and finishing one deadline of 15 seconds (`RECORDING_FINISH_SECONDS`), then kills the encoder whatever it is doing. `run()` drops a recorder `_finish_recording` never reached (an error before the teardown) in a `finally`, so no encoder or mixer is left running. Nothing the recorder does can fail or delay a call: every call into it is guarded, and a failure only leaves `recording_note` ("the recording failed"). A department on the exclusion list, chosen by a transfer or noted on the call (`collect_caller_info`, `leave_voicemail_note`, a transfer to a person or department), makes the recorder discard what it has and the note "an excluded department". A department chosen only by the summary model afterwards is **not** caught.
- **Ingest:** the call's record (`POST /internal/calls/ingest`) carries `recording` (the Ogg Opus file, base64) and `recording_note` (why there is none, or why it is short; up to 500 characters, kept to 120), left out when recording was off. The backend decides about size itself: more than 60 MB (`MAX_BYTES`) is judged before it is decoded and dropped with "too big to keep"; bad or empty base64 is dropped with "recording unreadable"; either way the call's record is saved. A call from a number on the opt-out list stores nothing and no note (a backstop: the config already told the telephony service not to record it). The recording is kept even if the setting was switched off during the call. If the database commit fails, the file is deleted again. The telephony client's timeout is 120 s for read and write only when a recording is attached (5 s otherwise). A dead-lettered record (`logs/failed_ingest`) carries its recording, encrypted with the rest, and replays through the same route. The base64, the request's JSON and a dead letter that carries a recording are made in a worker thread (`asyncio.to_thread`), so the other calls on the event loop don't wait for them.
- **Files:** `RECORDINGS_DIR/<organisation id>/<64 hex>.opus.enc` (default `data/recordings`; a relative path is from the Keevah folder, and the packaged app sets it inside its data folder). The name is random, never the caller's number. The file is encrypted with `encrypt_bytes` (`DB_ENCRYPT_KEY`) and written to a `.part` file first, then renamed; no plain file is written. `call_logs` gets `recording_name`, `recording_seconds` (from the Ogg's last page, or the call's length) and `recording_note`; the call detail shows them as a `recording` block (`state` recorded or not_recorded, `seconds`, `reason`) and never the file name. The backend decrypts a recording for each request and never caches or logs it. The player's range requests (`206`) are answered from the decrypted audio.
- **Retention:** the job `recording_retention` (`backend/main.py`, daily, with the scheduler's lock) runs `call_recording.purge_expired`: for each organisation with keep days it deletes the files of older calls, then clears `recording_name`, `recording_seconds` and `recording_note` (the call log stays), in batches of 500 call logs. A file the disk won't delete keeps its link and is tried again next run. It also removes `.part` files more than a day old.
- **Deleting with the call:** data retention, `caller_data._erase_calls` (Caller data requests), Clear history and Remove organisation delete the files after their database commit. Remove organisation removes the organisation's whole folder.
- **Health:** System health's `recordings_storage` check ("Call recordings storage") is present only while an organisation has recording on, and warns at under 10 percent or 5 GB free; the dashboard's platform status shows the same line.
- **Backups:** `recordings/` in whole-server and one-organisation backups, only for organisations with `call_recording_in_backups` (read from the backup's own database copy). A restore replaces one organisation at a time and sets each replaced folder aside as `recordings/<id>.before-restore-<time>`, which the storage line counts until it is deleted. Restoring to another server re-encrypts the files to its key.
- **Known limits:**
  - A file whose delete failed after its call log was already removed (retention, an erase, Clear history) stays on disk, is logged, and nothing deletes it later: no job removes a file just because no call log points to it, so a wrong or empty database can never cost recordings. Delete it by hand. The same goes for a file left behind when a person deletes a recording from the call detail and the disk refuses (logged by `call_recording.remove`; the call log's link is already cleared, so nothing tries it again).
  - The dashboard recognises the refusal messages for the Record calls box by their text (the two "Turn off call recording …" ones by that start), to put each beside the box or in the page's error; a reworded message in the backend needs the dashboard changed with it.
  - A call that becomes a meeting sends its record, with the pre-meeting recording, when the meeting ends. Until then the meeting's state file (`telephony/meetings.py` `_save`, kept so a restart doesn't lose the meeting) holds that record, so each state save during the meeting turns the recording into JSON and encrypts it on the event loop: milliseconds for a short Keeva part, longer for a long one.
  - A department chosen only by the summary model isn't an exclusion (above).
  - Only the Keeva part of the call is recorded; the part after a transfer isn't. Recording the whole call is tracked separately.
  - Not yet checked on a real Asterisk line.

## 6. Verification
<!-- guide:skip -->

Run on 2026-10-23:
- Backend: `pytest` gave **359 passed**. 47 of these are new: audit log, lockout, My account, System, rate limit, FastAGI health.
- Dashboard: `npm test` gave **240 passed**, including 14 new tests for the three pages. `npm run typecheck` is clean. `npm run lint` shows no new warnings.
- Build: new pages are 2.5–3.4 KB gzip each, against the 80 KB per-page budget.
- Browser check, on a copy of the database with a temporary super admin on separate ports (deleted afterwards):
  - sign-in;
  - the new menu items;
  - wrong current password rejected;
  - health checks showing a real "Problem" for a stopped telephony service;
  - policy saved, kept after a reload, and visible in the audit log with before and after values;
  - no sideways scrolling at 390 px in dark mode;
  - no page errors or server errors.

Security checks covered by tests:
- Members get 403 from System, and Managers and Staff get 403 from the audit log.
- Admins never see other organisations' or super admins' events.
- Secrets never appear in the status response or in audit details.
- Passwords never appear in the audit log.
- Unknown emails lock exactly like real ones.
- Audit rows can't be changed.

Second round, run on 2026-10-24 against exactly what was committed (other work in progress left out):
- Backend: **463 passed**.
- Dashboard: **258 passed**, type-check clean, build within budget.
- Browser check on a copy of the database with a temporary admin, for an organisation set to Asia/Dubai:
  - call times shown 4 hours ahead of UTC and labelled GST;
  - "Calls today" counted from Dubai midnight;
  - the retention warning shown before saving a shorter period.

## 7. Deploying
<!-- guide:skip -->

1. `pip install -r requirements.txt`. This adds `numpy`, which is used by the new audio resampler, and `tzdata`.
2. Restart the backend. New tables and columns are added automatically at start-up, and existing data is untouched. Organisations start on UTC, always open, keeping call history forever, so nothing changes until an admin sets them.
3. Restart the telephony service. It needs the new health answer, or the System page reports it as down, and it reads opening hours from the backend.
4. Update each `[from-<tenant>]` dialplan context from `asterisk/extensions.conf.example` (`TryExec(AudioSocket(…))` and the `/ended` AGI step), then `asterisk -rx "dialplan reload"`. Without it, a telephony crash mid-call still hangs up on the caller.
5. `scripts/run.sh` rebuilds the dashboard. Otherwise run `cd frontend && npm ci && npm run build`.

No `.env` changes are needed, unless a production `.env` still has `change-me` values from `.env.example`: the backend now refuses to start with them.

For the commercial launch pack (2026-10-26): `pip install -r requirements.txt` adds `pyrage`; set `PUBLIC_BASE_URL`, `BACKUP_DIR` and `BACKUP_AGE_RECIPIENT`; give the manager user `write = call,originate,system`; enter each organisation's trunk and route names; make `AI_NOTICE_DIR` visible to both services. The README's Operations section has the details and the restore drill. Existing organisations' summary emails stop including transcripts, and every call opens with the AI notice.

To roll back, deploy the previous code. The two new tables are simply ignored, and you can drop `audit_events` and `system_settings` if you want them gone.

## 8. Still missing, most important first
<!-- guide:skip -->

1. ~~Organisation changes aren't audited~~. Done: changes, connection tests and deactivation are now recorded.
2. ~~No data retention~~. Done: per-organisation retention with an hourly purge. The audit log is still kept forever.
3. ~~Times are UTC only~~. Done: organisation time zone everywhere. A per-user time zone and date format are still missing.
4. ~~No two-step sign-in and no password reset by email~~. Done: authenticator-app two-step sign-in (optional, or required for admins), recovery codes, admin reset and a server command, and password reset by emailed code.
5. ~~Call handling timings are hard-coded~~. Done: per organisation, in Settings → Call timing.
6. ~~Other code constants~~. Password rules and session lengths are now runtime settings (Settings → Sign-in security), and the Gemini models too (Settings → AI models). Rate limits and the bcrypt cost remain code constants.
7. ~~Fixed roles, not custom roles~~. Done (issue #17): five built-in roles, Receptionist among them, and each organisation's own under Settings → Roles & permissions.
8. ~~Signed-in devices have no names~~. Done: each sign-in records its browser and address; sessions from before this change show "Unknown device".
9. **No schema migration tool.** Columns are added by hand-written `ALTER TABLE` checks in `backend/database.py`.
10. **Rate limits and lockout counts are per backend process.** Fine with the required single worker.
11. **Lockout trade-off:** someone who knows an email can keep that account locked by failing on purpose. They're still limited to 5 tries a minute per address, the lock is short, and every attempt is in the audit log.
12. ~~Backups go to a folder only~~. Done: Settings → Backups sends them to a folder, an SMB share or an S3-compatible bucket, on a daily, weekly or monthly schedule, and restores from the dashboard. Still open: a backup location per organisation (the issue's optional item), Azure Blob, and WhatsApp for backup results.
13. **Alerts are email to super admins only.** No per-user alert preferences, no other channel, and incidents aren't shown on the dashboard yet.
14. **No plans, quotas or invoicing.** Usage and an AI cost estimate are reported; nothing is limited or billed. The cost rates share one currency.
15. **Knowledge files in a backup are copied one by one**, so a file being written during a backup can be half-copied (the database copy is consistent).
