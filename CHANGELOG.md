# Changelog

All notable changes to Keevah are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). The version lives in `pyproject.toml` and `frontend/package.json`.

## [Unreleased]

### Added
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
