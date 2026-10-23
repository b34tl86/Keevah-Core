# Administration and settings

What Keevah lets administrators configure, who may do what, and what is still missing. Written
2026-10-23 after an audit of the backend, dashboard and telephony service. Two Claude sessions worked on
this at the same time; this document covers both, and says which parts are still in progress.

## 1. What the app is

Keevah answers phone calls for organisations (tenants) with an AI receptionist. A FastAPI backend
stores organisations, users and call records in SQLite. A telephony service bridges Asterisk calls to
Gemini Live and fetches each organisation's settings for every call. The React dashboard is where staff
read calls and administer everything.

Three fixed roles, enforced on every API endpoint (the dashboard only hides what you can't use):

| Role | Scope |
|---|---|
| Super admin | Every organisation; creates organisations and other super admins; System page |
| Admin | Their own organisation: its users, its reception settings, its audit log, CSV export |
| Viewer | Their own organisation's dashboard and call logs, read-only |

## 2. Settings inventory

Status: **Working** (existed and works), **Added** (built in this round, tested), **In progress**
(the other session is building it), **Missing**, **Deployment** (set in `.env`, needs a restart; shown
read-only where useful).

| Area | Setting | Scope | Status |
|---|---|---|---|
| Organisation | Name, subdomain, active | Per organisation (super admin) | Working |
| Phone system | PBX host/port, AMI login, connection test | Per organisation | Working |
| AI receptionist | Persona and instructions, fallback extension, departments | Per organisation | Working |
| AI receptionist | Voice (with samples) | Per organisation | In progress |
| AI receptionist | Receptionist name ("this is Sarah speaking") | Per organisation | Prompt support added; setting not yet built |
| Notifications | Notification email, which calls trigger it, SMTP server, test email | Per organisation | In progress |
| Call handling | Agent ring time before falling back (25 s), maximum call length (30 min) | Per organisation | Missing (hard-coded in telephony) |
| Users | Add, edit, role, deactivate, reactivate, reset password | Per organisation | Working (now audited) |
| My account | Change own password, signed-in devices, sign out other devices | Per user | Added |
| Appearance | Light / dark / system theme | Per browser | Working (browser storage only) |
| Sign-in security | Lockout after N wrong passwords within M minutes | Platform (super admin) | Added |
| Sign-in security | Password rules, session lengths (15 min / 7 days), bcrypt cost | Platform | Code constants |
| Audit | Audit log of sign-ins and administration | Per organisation / platform | Added |
| System | Version, environment, models, health checks | Platform (super admin) | Added |
| Gemini | API key, voice and summary models | Deployment | Deployment (models shown on System) |
| Telephony | FastAGI / AudioSocket addresses, local Asterisk AMI, whisper folder | Deployment | Deployment (health shown on System) |
| Regional | Time zone, date format | Per organisation or user | Missing: everything shows UTC |
| Data | Call record retention, purge, audit log retention | Per organisation | Missing (nothing is ever deleted) |
| Data | CSV export | Per organisation | Working (now audited; still capped at 50,000 rows without a warning) |

## 3. Where things live in the dashboard

Current navigation, with this round's additions in **bold**:

- **Reception:** Overview, Call logs
- **Administration:** Users, Reception settings (admins) / Organisations (super admins), **Audit log**,
  **System** (super admins)
- **User menu:** **My account**, Sign out

Suggested next step for the Reception settings page, once the voice and email work lands: keep one page
per organisation with sections **Organisation · Phone system · AI receptionist · Departments ·
Notifications · Call handling · Data retention**, using the existing section navigation.

## 4. Permission matrix (enforced by the API)

| Capability | Super admin | Admin | Viewer |
|---|:-:|:-:|:-:|
| Dashboard, call logs, live calls | all orgs | own org | own org |
| Export call logs (audited) | ✓ | own org | |
| Users: add, edit, deactivate, reset passwords (audited) | ✓ (any) | own org, never super admins | |
| Change own role or active state | | | |
| Change own password | My account (needs current password) | same | same |
| Reception settings | any org | own org (not name/subdomain/active) | |
| Organisations: create, deactivate | ✓ | | |
| Audit log | all events | own org's events only | |
| System page and sign-in security policy | ✓ | | |
| `/internal/*` (telephony) | loopback address + shared secret only | | |

Safeguards checked in this round: admins can't create or promote super admins, can't see or edit users
outside their organisation, and nobody can change their own role or deactivate themselves. Since the
person acting is always an active super admin and can't deactivate themselves, the last active super
admin can't be deactivated through the API.

## 5. What changed in this round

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

## 6. Verification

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
- Viewers and admins get 403 from System, and viewers get 403 from the audit log.
- Admins never see other organisations' or super admins' events.
- Secrets never appear in the status response or in audit details.
- Passwords never appear in the audit log.
- Unknown emails lock exactly like real ones.
- Audit rows can't be changed.

## 7. Deploying

1. `pip install -r requirements.txt`. This adds `numpy`, which is used by the new audio resampler.
2. Restart the backend. The new tables are created automatically at start-up, and existing data is untouched.
3. Restart the telephony service. It needs the new health answer, or the System page reports it as down.
4. `scripts/run.sh` rebuilds the dashboard. Otherwise run `cd frontend && npm ci && npm run build`.

No `.env` changes are needed.

To roll back, deploy the previous code. The two new tables are simply ignored, and you can drop `audit_events` and `system_settings` if you want them gone.

## 8. Still missing, most important first

1. **Organisation changes aren't audited yet.** The tenant settings code is being changed by the other session. It should call `audit_service.record(db, "tenant.updated", ...)`.
2. **No data retention.** Call records and transcripts (personal data) are kept forever, and there is no scheduler to purge them. This needs a per-organisation retention setting and a daily job.
3. **Times are UTC only**, including "calls today". This needs an organisation time zone (and optionally a per-user one).
4. **No two-step sign-in and no password reset by email.** Email sending is arriving with the notifications work, which makes reset emails possible next.
5. **Call handling timings are hard-coded:** ring time 25 s, maximum call 30 min. They can be passed per organisation through `/internal/config` without restarting telephony.
6. **Other code constants:** password rules, session lengths and rate limits. Only the lockout policy is a runtime setting today.
7. **Fixed roles, not custom roles.** The three roles match how the app is used. Granular per-module permissions would add complexity without a current need, so revisit if more modules arrive.
8. **Signed-in devices have no names**, because the browser and IP aren't stored with sessions. Adding them needs a column on `user_sessions`.
9. **No schema migration tool.** Columns are added by hand-written `ALTER TABLE` checks in `backend/database.py`.
10. **Rate limits and lockout counts are per backend process.** Fine with the required single worker.
11. **Lockout trade-off:** someone who knows an email can keep that account locked by failing on purpose. They're still limited to 5 tries a minute per address, the lock is short, and every attempt is in the audit log.
