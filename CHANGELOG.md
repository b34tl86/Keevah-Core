# Changelog

All notable changes to Keevah are recorded here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). The version lives in `pyproject.toml` and `frontend/package.json`.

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
