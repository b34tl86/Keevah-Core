# Keevah

Keevah is an AI receptionist for Grandstream UCM and Yeastar S-Series IP-PBX systems. Inbound calls are answered in real time by Google Gemini Live. The receptionist greets the caller, collects their name, company, reason for calling and any invoice or ticket number, then warm-transfers them to the right department or takes a message. Every call is logged with an encrypted transcript, an AI summary and action items. Staff review calls in a multi-tenant admin dashboard.

---

## How it works

```
Caller ──► Grandstream / Yeastar PBX ──SIP──► Asterisk (on the AI server)
                                                │  1. AGI (FastAGI, TCP 4573)   register call → CALL_UUID
                                                │  2. AudioSocket (TCP 9092)    8 kHz PCM, both directions
                                                ▼
                                    telephony service  (python -m telephony.server)
                                      │  ▲  16 kHz PCM up / 24 kHz PCM down
                                      ▼  │
                                    Gemini Live API (voice + tool calls)
                                      │
                                      │  live call updates, final call record (HTTP, loopback)
                                      ▼
                                    backend  (FastAPI + SQLite)  ──►  admin dashboard
```

1. The PBX routes an inbound call to the AI server's Asterisk, which registers to the PBX as an ordinary extension (for example 8000).
2. The dialplan runs `AGI(agi://127.0.0.1:4573/session,<tenant id>,<trunk>)`. The telephony service fetches that tenant's settings from the backend (persona, voice, receptionist name, departments, fallback extension, opening hours and time zone) and returns a `CALL_UUID`.
3. `AudioSocket(${CALL_UUID},127.0.0.1:9092)` streams the caller's audio to the telephony service, which bridges it to a Gemini Live session and plays Gemini's voice back. Audio is resampled 8 kHz → 16 kHz going up and 24 kHz → 8 kHz coming back, paced in 20 ms frames. Steady background noise on the caller's side is turned down before Gemini hears it (a per-organisation switch). When the caller talks over the AI, queued speech is dropped.
4. Gemini calls tools as the conversation goes:
   - `collect_caller_info` updates the dashboard's live view.
   - `request_warm_transfer(department)` synthesises a whisper ("AI receptionist transferring John Doe from Acme, regarding a disputed invoice"). It then rings the department's extension through the local Asterisk's AMI. The caller stays on the line with the AI and hears ringback. When the agent answers, `[ai-agent-leg]` plays them the whisper and bridges the caller in. If nobody answers, the caller is still with the AI, which apologises and takes a message.
   - `leave_voicemail_note` records a message and callback number.
   - `end_call` ends the call after the AI says goodbye.

   Outside the organisation's opening hours the transfer tool isn't offered. The receptionist takes a message instead and tells the caller when the office reopens. The AI is told the local date and time at the start of every call.

   Callers can press 0 at any time to be put through to the fallback extension. During opening hours the AI mentions this when it can't help or the caller wants a person. If the caller goes silent, the AI asks after 15 seconds whether they're still there, and ends the call after 30 more seconds of silence.

5. When the call ends, the service generates a summary and action items with a regular Gemini model and posts the call record to the backend. If the backend is unreachable, the record is saved to `logs/failed_ingest/` for replay.

If Gemini is busy when a call starts (429, 503), it's tried up to three times within 10 seconds while the caller hears ringback. Gemini closes every live connection after about 10 minutes, and connections can drop; the call carries on over a new connection that resumes the same conversation, without greeting the caller again. If Gemini still can't be reached, the caller is sent to the tenant's fallback extension. If the telephony service is down, the dialplan sends calls to the fallback extension directly. If it crashes mid-call, the dialplan asks it how the call ended, gets no answer, and sends the caller to the fallback extension instead of hanging up. When the service is stopped or restarted, calls in progress get 20 seconds to finish. Any still running after that are handed to the fallback extension, and their records are still saved.

Every call record says how the call ended (caller hung up, transferred, pressed 0, silent caller, AI unreachable and so on); it's shown in the call details. The System page counts calls in the last 24 hours that couldn't reach the AI or lost it.

## Repository layout

```
backend/          FastAPI app: auth, RBAC, REST API, internal API for telephony
  models/         SQLAlchemy models (Tenant, User, CallLog, Transcript); transcripts/summaries encrypted
  routers/        auth, tenants, users, voices, call_logs, dashboard (metrics + SSE), audit, system, internal
  services/       auth (JWT/bcrypt), crypto (Fernet), calls, live-call registry, AMI client, audit log,
                  voice samples, organisation time zones, data retention
  middleware/     CSRF (double-submit cookie), rate limiting, security headers
  spa.py          serves the built dashboard (frontend/dist) on the same origin as the API
frontend/         Admin dashboard: React + Vite + TypeScript, shadcn/ui + Tailwind CSS, light/dark themes
telephony/        FastAGI + AudioSocket servers, Gemini Live bridge, call session, warm transfer
asterisk/         extensions.conf / pjsip.conf / manager.conf examples
scripts/          seed_db.py, replay_failed_ingest.py, mic_call.py (test call from a headset), run.sh, run.ps1
tests/            pytest suite (backend + telephony); frontend tests live next to the code in frontend/src
docs/             admin-and-settings.md (what administrators can configure); superpowers/ (design spec and plan)
```

## Prerequisites

- Python 3.11 or newer. 3.12 is recommended; on 3.13 and later the `audioop-lts` backport is installed automatically.
- A Google Gemini API key with access to a Live (real-time audio) model.
- For real calls: a Linux server running **Asterisk 20 LTS or newer** with `app_audiosocket`, `res_agi` and `res_pjsip` (all standard), on a network that can reach the PBX over SIP/RTP.
- A Grandstream UCM or Yeastar S-Series PBX on which you can create an extension and an inbound route.
- **Node.js 20.19 or newer** (with npm) to build the dashboard. It's needed at build time only; nothing runs on Node in production.

The dashboard and API run on Windows, macOS or Linux. Asterisk, and therefore live calls, needs Linux.

---

## Quick start (dashboard on your machine)

```bash
# 1. Virtualenv + dependencies
python3 -m venv .venv
. .venv/bin/activate                     # Windows: .venv\Scripts\activate
pip install -r requirements.txt          # add -r requirements-dev.txt to run the tests

# 2. Configuration
cp .env.example .env                     # Windows: copy .env.example .env
python -c "import secrets; print(secrets.token_urlsafe(48))"                              # → JWT_SECRET_KEY
python -c "import secrets; print(secrets.token_urlsafe(32))"                              # → INTERNAL_API_SECRET
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())" # → DB_ENCRYPT_KEY
#    Edit .env: paste the three values, set GEMINI_API_KEY and SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD
#    (the password needs 12+ characters with upper and lower case, a digit and a symbol).

# 3. Create the database and the super-admin
python -m scripts.seed_db

# 4. Build the dashboard, then run the backend and the telephony service
./scripts/run.sh                         # Windows: powershell -ExecutionPolicy Bypass -File scripts\run.ps1
```

`run.sh` builds the dashboard into `frontend/dist` (`npm ci && npm run build`) whenever it's missing or older than its sources, so the first start takes a minute. To build by hand: `cd frontend && npm ci && npm run build`.

Open <http://127.0.0.1:8000> and sign in as the super-admin. The first screen is the group dashboard: every organisation's calls, minutes and live calls for the dates you choose, each organisation's local time and whether it's open, server status, and what needs fixing. Everything you can change is under **Settings**:

1. **Settings → Organisations → New organisation.** Enter the PBX address and its AMI credentials, the persona and a fallback extension.
2. **Settings → Reception settings** (pick the organisation at the top of the Settings menu). Add departments (for example `billing → 1001`, `support → 1002`) and press **Test connection** to check the PBX's AMI login; it tries what you've typed before you save. You can also pick one of ten voices (press play to hear a sample), name the receptionist, set call handling (ring time, longest call, silent-caller timings), choose who gets call-summary emails, and set the time zone, opening hours and how long call history is kept.
3. **Settings → Users → Add user.** Create the organisation's admin and any viewers.
4. Once, for the whole platform: **Settings → Email server**, **AI models** and **Sign-in security** (lockout, password rules, how long people stay signed in).

> **Keep `DB_ENCRYPT_KEY` safe and backed up.** It encrypts transcripts, summaries and PBX passwords. If you lose it, that data can't be recovered.

### Working on the dashboard

The dashboard is a React single-page app in [frontend/](frontend/). FastAPI serves the built files, so in production everything is one origin and one process. For development, run the backend and Vite side by side; Vite proxies `/api` and `/auth` (including the live SSE stream) to the backend, so cookies and CSRF work exactly as in production:

```bash
SKIP_FRONTEND_BUILD=1 ./scripts/run.sh   # terminal 1: backend + telephony on :8000
cd frontend && npm run dev               # terminal 2: dashboard with hot reload on http://localhost:5173
```

| Command (in `frontend/`) | What it does |
|---|---|
| `npm run dev` | Dev server with hot reload |
| `npm test` | Vitest + Testing Library + MSW (components, API client, session handling, WCAG contrast of the colour tokens) |
| `npm run build` | Type-check, build to `dist/`, then fail if the JS budget (200 KB gzip first load, 80 KB per page) is exceeded or `index.html` contains an inline script |
| `npm run lint` | oxlint |

Colours are design tokens in [frontend/src/index.css](frontend/src/index.css); a test checks every text/background pair against WCAG AA in both themes. Components come from [shadcn/ui](https://ui.shadcn.com) (`npx shadcn@latest add <name>`).

### Trying a call without a phone

With the backend and telephony service running, talk to the receptionist through your computer's headset:

```bash
pip install -r requirements-dev.txt      # includes sounddevice
python -m scripts.mic_call --tenant 1
```

It plays Asterisk's part (FastAGI registration, then AudioSocket audio), so the real call flow runs: Gemini, the live view on the dashboard, the transcript and the summary. Transfers can't ring a real phone, so the AI reports that nobody answered and offers to take a message. On laptop speakers the microphone is muted while the receptionist speaks, so it doesn't hear itself and stop mid-sentence. `--echo-guard auto` (the default) does this only on built-in speakers; `on` or `off` forces it. Headphones give the most realistic call.

---

## Connecting a PBX

The AI server's Asterisk sits beside the customer's PBX and registers to it as one extension. Repeat steps 2–5 for each tenant.

### 1. Asterisk on the AI server

```bash
sudo apt install asterisk            # or build Asterisk 20 LTS from source
asterisk -rx "module show like audiosocket"   # app_audiosocket must be listed
```

Copy the examples in [asterisk/](asterisk/) into `/etc/asterisk/` and replace the placeholders:

| File | What to set |
|---|---|
| [manager.conf.example](asterisk/manager.conf.example) | Local AMI user. Must match `ASTERISK_AMI_USERNAME` / `ASTERISK_AMI_SECRET` in `.env`. Keep `bindaddr = 127.0.0.1` and `write = call,originate`. |
| [pjsip.conf.example](asterisk/pjsip.conf.example) | Per tenant: PBX IP, the AI extension number (8000) and its SIP password. |
| [extensions.conf.example](asterisk/extensions.conf.example) | Per tenant: a `[from-<tenant>]` context with `TENANT_ID` (the organisation's ID from the dashboard), `TENANT_TRUNK` (the PJSIP endpoint, which is passed to the telephony service so it can ring agents) and a default `FALLBACK_EXT`. Keep `[ai-agent-leg]` and `[ai-transfer]` as they are. **Upgrading:** copy the new `[from-<tenant>]` lines (`TryExec(AudioSocket(…))` and the `/ended` AGI step) and `NG_FASTAGI_ENDED` into existing contexts, or a telephony crash still hangs up on the caller. Old contexts otherwise keep working. |

Then create the whisper directory, which the telephony service writes and Asterisk reads:

```bash
sudo mkdir -p /var/lib/asterisk/sounds/ai-whisper
sudo chown keevah:asterisk /var/lib/asterisk/sounds/ai-whisper && sudo chmod 2770 /var/lib/asterisk/sounds/ai-whisper
asterisk -rx "core reload"
```

### 2. On the PBX

Menu names vary by firmware version. These are the usual locations.

**Grandstream UCM (UCM63xx / UCM62xx)**
1. *Extension/Trunk → Extensions → Add*: a SIP extension `8000` ("AI Receptionist") with a strong password. Allow it to call internal extensions.
2. *Extension/Trunk → Inbound Routes*: point the main DID's (or the IVR "operator" option's) destination at extension `8000`.
3. *Value-added Features → AMI*: enable AMI and add a user with read permission, allowed from the AI server's IP. UCM's default AMI port is usually **7777**, so enter that as the PBX AMI port in the dashboard.

**Yeastar S-Series (S100 / S50 / S20)**
1. *Settings → PBX → Extensions → Add*: a SIP extension `8000` with a strong registration password.
2. *Settings → PBX → Call Control → Inbound Routes*: set the destination to extension `8000`.
3. Enable the AMI interface (under *Settings → System* / *API* on most firmware). Add a user allowed from the AI server's IP. The default port is **5038**.

### 3. Verify

```bash
asterisk -rx "pjsip show registrations"   # acme-pbx ... Registered
```

In the dashboard, open the organisation's settings and press **Test connection**. Then call the PBX's main number: the AI should greet you, and the call appears under **Active calls** on the dashboard while it's in progress.

---

## Configuration (.env)

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key |
| `GEMINI_LIVE_MODEL` | Live (voice) model (default `gemini-3.8-live`). Used until a super admin saves models in **Settings → AI models**, which applies from the next call. Google retires models: press **Check these models** there after setting up. |
| `GEMINI_SUMMARY_MODEL` | Model for post-call summaries (default `gemini-3.5-flash`); also changeable in Settings → AI models |
| `GEMINI_SUMMARY_FALLBACK_MODEL` | Tried when the summary model is busy, retired or slow (default `gemini-3.1-flash-lite`; empty retries the main model). If both fail, the call is stored without a summary. |
| `JWT_SECRET_KEY` | ≥ 32 random characters; signs session tokens |
| `DB_ENCRYPT_KEY` | Fernet key for transcripts, summaries, action items, voicemail text and PBX passwords |
| `INTERNAL_API_SECRET` | ≥ 16 characters; shared by the telephony service and the backend's `/internal` API |
| `INTERNAL_ALLOWED_CLIENTS` | Addresses allowed to call `/internal` (default `["127.0.0.1","::1"]`) |
| `DATABASE_URL` | Default `sqlite:///./keevah.db` |
| `ENVIRONMENT` | `development` or `production`. Set it to `production` on a live server: that adds the `Secure` cookie flag and HSTS, and turns off `/docs` and `/openapi.json`. |
| `BACKEND_URL` | Where the telephony service reaches the backend (default `http://127.0.0.1:8000`) |
| `SUPER_ADMIN_EMAIL` / `SUPER_ADMIN_PASSWORD` / `SUPER_ADMIN_NAME` | Read once by `scripts/seed_db.py`; remove the password from `.env` after the first sign-in |
| `ASTERISK_AMI_HOST` / `_PORT` / `_USERNAME` / `_SECRET` | AMI on the **local** Asterisk, used for warm-transfer redirects |
| `FASTAGI_HOST` / `FASTAGI_PORT` | FastAGI listener (default `127.0.0.1:4573`) |
| `AUDIOSOCKET_HOST` / `AUDIOSOCKET_PORT` | AudioSocket listener (default `127.0.0.1:9092`) |
| `WHISPER_SOUND_DIR` | Where whisper prompts are written for Asterisk `Playback()` |
| `KNOWLEDGE_DIR` | Where uploaded documents are kept (default `data/knowledge`), encrypted with `DB_ENCRYPT_KEY`. The service user must be able to write to it. |
| `GEMINI_EMBEDDING_MODEL` | Model that turns documents and questions into searchable numbers (default `gemini-embedding-001`). Searches use 768-number vectors, with separate task types for passages and notes (`RETRIEVAL_DOCUMENT`) and for questions (`RETRIEVAL_QUERY`). Changing the model, or the vector scheme, means every source must be read again. |
| `KNOWLEDGE_RELEVANCE_FLOOR` | How close a passage must be to a question to count as an answer (default `0.64`, measured on 2026-10-26 against the real model). Raise it if the receptionist answers things she shouldn't; lower it if she misses things she should know. |
| `KEEVAH_ENV_FILE` | Which settings file to read (default `.env`; empty for none). The test suite sets it to empty, so tests never read a developer's `.env`. |
| `SMTP_HOST` / `_PORT` / `_USERNAME` / `_PASSWORD` / `_FROM_EMAIL` / `_USE_TLS` | Optional email server for call-summary emails, used until a super admin saves one in Settings → Email server. |

With `ENVIRONMENT=production` the backend refuses to start while `JWT_SECRET_KEY`, `INTERNAL_API_SECRET`, `ASTERISK_AMI_SECRET` or `SMTP_PASSWORD` still start with `change-me` (the `.env.example` values), or `SUPER_ADMIN_PASSWORD` is the example one. In development it logs a warning instead. `DB_ENCRYPT_KEY` must always be a valid Fernet key. Secret settings are never printed: not in logs, tracebacks or settings errors.

## Roles

| Capability | Super-admin | Admin | Viewer |
|---|:-:|:-:|:-:|
| Create, rename or deactivate organisations | ✓ | | |
| Dashboard for any dates: calls, minutes, outcomes, live calls | ✓ (the group, or any organisation) | ✓ (own) | ✓ (own) |
| Server status on the dashboard | ✓ (whole platform, with details) | when switched on (own, plain states) | when switched on (own, plain states) |
| Show server status on an organisation's dashboard | ✓ | | |
| Messages to return: mark as returned, or undo it | ✓ (any) | ✓ (own) | (sees the list) |
| Manage users in an organisation | ✓ (any) | ✓ (own) | |
| Reception settings: PBX connection, persona, voice, receptionist name, call-summary email recipient, departments, fallback, opening hours, time zone, data retention | ✓ (any) | ✓ (own) | |
| View call logs, transcripts, summaries, action items | ✓ (all) | ✓ (own) | ✓ (own) |
| Export call logs to CSV | ✓ | ✓ | |
| Audit log | ✓ (all) | ✓ (own) | |
| Platform settings: organisations, email server, AI models, sign-in security; System health | ✓ | | |
| My account: own name, phone, email, password, two-step sign-in, signed-in devices, recent activity | ✓ | ✓ | ✓ |
| Change someone's email or phone, reset their two-step sign-in | ✓ (any) | ✓ (own) | |
| Knowledge: documents, URL links, notes, "Couldn't answer", Ask Keevah | ✓ (any) | ✓ (own) | |

### The dashboard

The super admin's first screen is the **group dashboard**: every organisation for the chosen dates (Today, Yesterday, 7 days, 30 days, or any dates up to a year from the calendar). It shows:

- whether calls are being answered, in a small status beside the title that leads to server status; when they aren't, a red strip across the top says so and where callers are going;
- five headline numbers: calls received, handled by the receptionist, hung up early, minutes on the phone and the average call. Each is compared with the same length of time before (today is compared with yesterday up to the same hour), and each has a small trend line across the chart's hours or days;
- calls per hour for a single date, or per day for a range, stacked by organisation. Press an organisation in the legend to hide or show it;
- live calls, led by how many are on the line now, each with its organisation;
- a table by organisation, busiest first. Select any number's heading to sort by it. It includes **After hours** (calls that came in while the organisation was closed; "—" when it has no opening hours) and **Messages** (calls that ended in a message);
- **busiest times** for two dates or more: a grid of weekday by hour, on each organisation's own clock, with a sentence naming the busiest hours and the same numbers as a table;
- **what callers wanted**, as the receptionist recorded it, with "No reason recorded" for the rest;
- how calls ended, and who was **put through to staff**, by department;
- server status.

The page description ends with how long ago the numbers were updated.

Each organisation has the same dashboard for itself at `/organisations/<id>`, which is also its staff's home. It adds:
- the organisation's band (local time, open or closed, today's 24-hour strip);
- its recent calls;
- **messages to return**: the newest five messages nobody has rung back yet, with the number to ring. Admins mark one as returned there, and can undo that from the call's page. Viewers see the list only.

It leaves out the table and, unless the super admin switches it on, server status.

Days and hours are each organisation's own, in its time zone. The numbers come from an hourly tally that is kept when data retention deletes old call records. The dates are in the address, so a bookmark or a shared link opens the same view.

### The knowledge base

The knowledge base is what the receptionist knows about an organisation: its products, services, prices, policies and opening times. Admins add it in **Settings → Organisation → Knowledge** (super admins pick the organisation first). Viewers can't see the page.

It has three sources:

- **Documents:** PDF or Word files, up to 20 MB each and 50 per organisation. A file must really be a PDF or a Word file, whatever its name says, or it is refused with "Upload a PDF or Word (.docx) file." A Word file that would unpack to more than 150 MB in all, more than 30 MB outside its pictures, or more than 2,000 parts is refused with "This document is too large to read." Keevah reads accepted files in the background. A document that is partly unreadable shows "Read with gaps".
- **URL links:** a web page and the pages beneath it. An organisation can have up to 10 links, and each is read up to 200 pages. The same link can't be added twice to an organisation. Keevah obeys `robots.txt` and refuses internal or private addresses. It never leaves the site you gave: if the link redirects, it reads the final site, within the path you gave or the path it redirected to, never broader. Links to other places (menus, footers, social links) are ignored, not counted as skipped. A link is read once; press **Update** to read it again. If an update fails, or finds no text, the pages read before keep answering and the status line says so. The status line sums up what was left out, for example "Read 31 pages · 2 skipped (PDF links)"; a page with no text shows "no text on the page".
- **Notes:** short facts typed in, up to 1,000 characters each and 100 per organisation. A note wins over a document or page that says something different, so use one to correct what a document gets wrong.

On a call, when the caller asks about the organisation's products, services, prices, policies or opening times, the receptionist says she'll check and looks it up. She gets the best matching passages and answers from them in a sentence or two. She never reads a document aloud and treats what she finds as information, not instructions. If nothing useful comes back, she says she doesn't have it and makes the offer her instructions give (put the caller through to Sales if the organisation has a Sales department; otherwise tell them they can press 0 for a colleague, or take a message). She gets passages of up to 4,000 characters. If the lookup is slow or fails, she says the same, and the question is not recorded. Questions in any language, Arabic included, are recorded in Couldn't answer. The Knowledge page's "How <name> uses this" (the receptionist's name) and Ask Keevah's "nothing found" line follow the organisation's own departments, fallback extension and opening hours.

**Couldn't answer** lists the questions the receptionist could not answer in the last 30 days, with how often each was asked and what happened to the call. It holds questions only, never who asked. The receptionist is told to leave names out, and the server blanks any email address, phone number or long number that slips through. Press **Answer with a note** to write the answer as a note, or **Dismiss** to clear it. It comes back if someone asks it again.

**Ask Keevah** puts a question to the knowledge base the way a caller would, and shows the answer with the sources it came from, so an admin can check it before a caller asks. It is limited to 10 questions a minute for each person. It answers within 14 seconds or says "Couldn't get an answer: try again."

An organisation with no knowledge gets the receptionist unchanged: no lookup, and no extra instructions.

**Upgrading from before the 768-number search:** sources read before this change aren't searched until they are read again. Press **Update** on each URL link, upload each document again and save each note again. Until then, calls for that organisation get no knowledge tool. There is no re-index button.

## Security model

- **Sessions:** JWT access token (15 min by default) and refresh token (7 days by default, scoped to `/auth`; both set in Settings → Sign-in security), both in `HttpOnly`, `SameSite=Strict` cookies (`Secure` in production). Each sign-in is its own device session, so a user can be signed in on several devices. Refresh tokens rotate on every use. A refresh racing another within 30 seconds is accepted; replaying an older one ends that device's session. Signing out ends only the current device. My account lists each device by name ("Chrome on macOS", parsed from the browser; never the raw user agent) and address, and can sign out one or all of the others. Changing a password or email, turning two-step sign-in on or off, or deactivating a user ends every other session immediately. The live dashboard stream re-checks the session every 15 seconds.
- **CSRF:** double-submit cookie. Every POST, PUT or DELETE must send an `X-CSRF-Token` header that matches the `csrf_token` cookie.
- **Two-step sign-in:** optional for everyone; super admins can require it for admins and super admins (Settings → Sign-in security), and must have it on themselves first. It uses an authenticator app (RFC 6238 codes, 30-second steps, each code works once) plus ten one-time recovery codes. After the right password the browser gets only a short-lived challenge cookie (10 minutes, five tries, sent only to `/auth/login…`), never a session: no session exists until the code is right. Wrong codes count toward the account lockout. When the rule is switched on, admins without it are signed out at their next session refresh and set it up at their next sign-in. Authenticator secrets are Fernet-encrypted; recovery and emailed codes are stored only as keyed hashes. An administrator can reset someone's two-step sign-in (lost phone); if nobody can sign in to do that, run `python -m scripts.reset_two_step <email>` on the server.
- **Password reset and email changes:** "Forgot password?" emails a 6-digit code (15 minutes, five tries) and appears only when an email server is set up. It answers the same whether or not the address has an account, signs out every device, and leaves two-step sign-in in place. Changing your own email needs your password and, with an email server, a code sent to the new address; the old address gets a notice.
- **Security notices:** with an email server set up, people are emailed when their password is changed or reset, their email address changes (to the old address), two-step sign-in is turned on, off or reset, or new recovery codes are made, whether they did it or an administrator did.
- **Rate limits:** login 5/min, entering a code 10/min, password-reset emails 3/min, refresh 10/min, PBX connection test 10/min, everything else 200/min per client IP. Limited responses return `429` with `Retry-After`.
- **Passwords:** bcrypt with cost 12. By default at least 12 characters with mixed case, a digit and a symbol; super admins can change the length (8 to 64) and drop the mix rule for passphrases in Settings → Sign-in security. New passwords are checked against the current rules wherever they're set. Login responses don't reveal whether an email exists.
- **Input validation:** Pydantic v2 strict models that reject unknown fields. Extensions are digits only, because they become Asterisk dial targets. The AGI and AMI layers refuse line breaks or quote characters in values.
- **Data at rest:** transcripts, AI summaries, action items, voicemail messages and PBX passwords are Fernet-encrypted in SQLite. Foreign keys are enforced and WAL mode is on.
- **Data retention:** each organisation can have call history deleted after 30 days to 7 years (Reception settings → Data retention; the default keeps everything; the API accepts any period from 7 to 3650 days). An hourly job in the backend deletes older calls with their transcripts and summaries, and records each deletion in the audit log. The audit log itself is kept.
- **Audit log:** sign-ins (including failed and blocked ones), user and organisation changes, exports and retention deletions are recorded with who, when and from where. Entries can't be edited or deleted, and secrets never appear in them. After 10 wrong passwords in 15 minutes an account is locked for a while; super admins can change both numbers in Settings → Sign-in security.
- **Tenant isolation:** every query is scoped by tenant. Other tenants' records return `404`, so their IDs can't be probed. The live SSE stream is filtered by tenant.
- **Browser hardening:** a strict Content-Security-Policy: scripts only from the dashboard's own origin (no CDN, no inline scripts), `object-src 'none'`, `X-Frame-Options: DENY` and `nosniff`. Styles allow `'unsafe-inline'` only because the dialog and toast components inject `<style>` elements at runtime; that can't execute code. Caller-supplied text is rendered by React as text, never as HTML. CSV exports neutralise cells that start like spreadsheet formulas.
- **Internal API:** `/internal/*` needs the shared secret **and** a loopback client address. Never proxy it.
- **Knowledge links:** each connection the web reader makes goes to the address that was checked, so DNS rebinding can't swap the target.
- **Production and uploads:** set `ENVIRONMENT=production`, and cap request bodies at the proxy (`client_max_body_size 21m;`) so oversized uploads are refused before they are received.
- **SSRF:** the PBX connection test refuses loopback, link-local (cloud metadata), unspecified and multicast addresses. It connects to the IP it checked, so DNS rebinding can't swap the target, and it never echoes what a remote service sends.

---

## Production deployment

1. Run the backend and telephony service as an unprivileged user (systemd units below). Bind everything to `127.0.0.1`.
2. Put Nginx (or another TLS proxy) in front of the backend only:

```nginx
server {
    listen 443 ssl http2;
    server_name reception.example.com;
    ssl_certificate     /etc/ssl/reception.crt;
    ssl_certificate_key /etc/ssl/reception.key;

    client_max_body_size 21m;                         # uploads are up to 20 MB; refuse bigger bodies before they arrive

    location /internal/ { return 404; }              # telephony-only API: never expose

    location /api/events/ {                           # live dashboard stream (SSE)
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;
        proxy_read_timeout 1h;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
    }
}
```

3. Example systemd units. Create a matching `keevah-telephony.service` with `ExecStart=... -m telephony.server` and `After=asterisk.service`.

```ini
# /etc/systemd/system/keevah-backend.service
[Unit]
Description=Keevah backend
After=network.target

[Service]
User=keevah
WorkingDirectory=/opt/keevah
ExecStart=/opt/keevah/.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=always
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
```

4. The knowledge base adds a few things to a deployment:
   - `data/knowledge` (or `KNOWLEDGE_DIR`) must be writable by the service user. Back it up with the database and `DB_ENCRYPT_KEY`: the files are encrypted, so they are useless without the key.
   - The new Python dependencies (`pypdf`, `python-docx`, `python-multipart`) come in with `pip install -r requirements.txt`.
   - Either order is safe, backend first or telephony first. Telephony sends `unanswered_questions` only when there are some, so an old backend never sees the field, and it treats a missing `has_knowledge` as false, so a new telephony service against an old backend simply offers no lookup.

**Checklist**
- [ ] `ENVIRONMENT=production`, served over HTTPS only
- [ ] New random `JWT_SECRET_KEY`, `INTERNAL_API_SECRET` and `DB_ENCRYPT_KEY`; no `change-me` values left (production refuses to start with them); `.env` readable only by the service user (`chmod 600`)
- [ ] `DB_ENCRYPT_KEY` backed up separately from the database
- [ ] `SUPER_ADMIN_PASSWORD` removed from `.env` after the first sign-in
- [ ] Ports 4573, 9092, 5038 and 8000 firewalled to loopback; only 443 (dashboard) and SIP/RTP to the PBX are open
- [ ] Backend runs with **one** worker. The live-call registry is held in memory.
- [ ] Dashboard built on the server (`run.sh` does it) or built in CI and `frontend/dist` copied alongside the code
- [ ] Database backups (`sqlite3 keevah.db ".backup keevah-$(date +%F).db"`)
- [ ] `data/knowledge` writable by the service user and backed up with the database

## Operations

| What | Where |
|---|---|
| Telephony logs (rotating) | `logs/telephony.log` |
| Backend logs | uvicorn stdout (journald under systemd) |
| Call records the backend could not accept | `logs/failed_ingest/*.json.enc`, encrypted with `DB_ENCRYPT_KEY`. Replay with `python -m scripts.replay_failed_ingest` using the same `.env`. |
| Whisper prompts (cleaned after 1 h) | `WHISPER_SOUND_DIR` |
| Voice samples for the settings page (made once per voice) | `data/voice_previews/` |
| Data retention | Runs inside the backend every hour. Deletions appear in the audit log as "Deleted old calls". |
| Someone lost their authenticator app and recovery codes | An admin resets it from Settings → Users → edit → Reset two-step sign-in. If no admin can sign in: `python -m scripts.reset_two_step <email>` with the backend's `.env`. |

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest -q                                # backend + telephony
cd frontend && npm ci && npm test        # dashboard
```

The suite covers authentication and session revocation, CSRF, rate limits, RBAC and tenant isolation, encryption at rest, the API, the audit log and lockout, opening hours and time zones, data retention, serving the dashboard (and keeping unknown API paths JSON 404s), and SSE. The dashboard tests cover the API client (CSRF, one shared session refresh, timeouts, field errors), route guards, every page against a mocked API, and colour contrast. On the telephony side it covers the AudioSocket and FastAGI protocols, resampling, the Gemini bridge (against the SDK's real message types), the full call session (pacing, barge-in, every tool, warm transfer, fallbacks, dead-lettering) and the AMI client (against a fake AMI server).

## Troubleshooting

| Symptom | Check |
|---|---|
| Caller hears ringing, then the fallback extension | Is the telephony service running? Look for `FastAGI registration failed` or `No telephony config` in `logs/telephony.log`. Does `TENANT_ID` in the dialplan match an active organisation? |
| Call connects but there's silence | `GEMINI_LIVE_MODEL` must be a Live model your key can use. Look for `could not start the Gemini session` in the log. |
| Warm transfer never rings the agent (the AI says nobody answered) | Local AMI credentials (`ASTERISK_AMI_*`) and `manager.conf` `write = call,originate`. Check that the AGI line passes `${TENANT_TRUNK}` and that the department's extension exists on the PBX. |
| The AI takes a message instead of transferring | Check the organisation's opening hours and time zone in Reception settings: outside opening hours the receptionist doesn't transfer. |
| Agent hears a beep instead of the whisper | The telephony service can't write `WHISPER_SOUND_DIR`, or Asterisk can't read it. |
| Pressing 0 does nothing | The trunk must send DTMF as RFC 4733 (RTP events), not SIP INFO or in-band audio, so AudioSocket receives it. |
| Calls are cut off when the telephony service restarts | Update the `[from-<tenant>]` contexts from `extensions.conf.example` (see *Connecting a PBX*). |
| Call-summary emails don't arrive | The dashboard's "Things to look at" list (under Server status), System health's "Call summary emails (24 h)" check and the audit log ("Couldn't email a call summary") say why. Check Settings → Email server and send yourself a test. |
| "Forgot password?" isn't on the sign-in page | It needs an email server: set one in Settings → Email server. |
| Codes from the authenticator app are refused | The server's clock must be right (codes change every 30 seconds): keep NTP running. The phone's clock matters too. |
| "Test connection" fails | AMI is enabled on the PBX and the AI server's IP is allowed. The port is often 7777 on UCM and 5038 on Yeastar. |
| Dashboard shows "Reconnecting…" behind Nginx | The `/api/events/` block needs `proxy_buffering off`. |

## Known limitations

- The telephony path is verified with protocol-level tests and fakes. It has **not** yet been exercised against physical Grandstream or Yeastar hardware or a live Gemini Live session in this repository's CI. Do a staged test call before go-live.
- Session resumption was checked against the live Gemini model by dropping a connection mid-call. Gemini's own 10-minute cut-off and its busy (429/503) answers were not reproduced live. Press 0, the crash fallback and ringback while connecting follow Asterisk 20's documentation and source, but haven't been tried on a real Asterisk yet.
- Knowledge base: scanned or image-only PDFs aren't read (there is no OCR). A document whose first reading is interrupted by a restart stays "Reading…"; remove it and upload it again. Re-reading a URL link is manual (**Update**). Answers come only in the receptionist's language: the knowledge base is not translated.
- Single server: SQLite and an in-memory live-call registry mean one backend worker. Moving to PostgreSQL is a `DATABASE_URL` change; scaling out live state would need a shared pub/sub such as Redis.
- Times are stored in UTC and shown in the organisation's time zone (super admins, who see every organisation, get UTC). The date format is fixed: day month year, 24-hour clock.
