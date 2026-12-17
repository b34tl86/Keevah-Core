# Keevah

Keevah is an AI receptionist for Grandstream UCM and Yeastar S-Series IP-PBX systems. Inbound calls are answered in real time by Google Gemini Live. The receptionist greets the caller, collects their name, company, reason for calling and any invoice or ticket number, then puts them through to the right department or person (cold or warm), takes a message, answers from the organisation's knowledge or books an appointment in Google Calendar or Microsoft 365 / Outlook. It recognises returning callers and saves them as contacts, turns away blocked numbers and likely spam before the AI answers, and flags frustrated callers and offers them a person. Every call is logged with an encrypted transcript, an AI summary and action items. Summaries are written in English whatever language the caller spoke (a per-organisation switch; the transcript stays in the language spoken), and the call log shows which languages were spoken and can filter by language. Owners and Admins can give one person extra access (Contacts, Appointments, Branding, the staff directory, who calls can be emailed to, About Keevah and Ask for help) without changing their role, and operators can switch Appointments off for an organisation. Staff review calls in a multi-tenant admin dashboard, with a call log and ready-made reports you can save as templates and share; webhooks and an API pass calls on to other systems, and Settings → Privacy finds, exports or erases one caller's data.

---

## Install on a server

One command sets up everything on an Ubuntu 24.04 LTS server: the dashboard, the backend, Asterisk for live calls,
HTTPS and the firewall. It asks nothing. When it's done it prints the dashboard's address, and you finish setting up
there, in the browser: your account, the Gemini key and the first organisation.

### What you need

- **A server or virtual machine with Ubuntu 24.04 LTS**, internet access and an account that can use `sudo`. 2 CPUs,
  4 GB of memory and 20 GB of disk are plenty. It must reach the PBX over SIP and RTP (the same office network is
  simplest).
- **A Google Gemini API key** from https://aistudio.google.com/apikey, with access to the Live voice models. It's
  entered in the dashboard, not on the server.
- **On the PBX** (the menus are under [On the PBX](#2-on-the-pbx)):
  - an extension for the AI receptionist, such as `8000`, and its SIP password
  - AMI turned on, with a user allowed from the server's IP address (Yeastar's port is 5038, Grandstream UCM's 7777)
  - the front desk's extension, and the extension of each department callers can ask for
- **For a domain name with a free Let's Encrypt certificate:** the domain's DNS pointing at the server, and port 80
  reachable from the internet. Without one, the dashboard is on the server's IP address with a self-signed
  certificate.

On Windows Server, run Ubuntu 24.04 in a Hyper-V virtual machine on an *External* virtual switch, so it has its own
address on the office network, and install inside it. Live calls need Linux; only the dashboard runs on Windows.

### Install

```bash
sudo apt update && sudo apt install -y git      # if git isn't installed yet
sudo git clone https://github.com/b34tl86/Keevah-Core /opt/keevah
sudo bash /opt/keevah/scripts/install.sh
```

While the repository is private, `git clone` asks for a username and password. Enter your GitHub username, and as the
password a personal access token, not your GitHub password. To make one, go to GitHub → *Settings → Developer
settings → Personal access tokens → Fine-grained tokens*, with access to only this repository and *Contents:
Read-only*. Git doesn't save it on the server. To update from the dashboard, enter the same token in **System health
→ Updates → GitHub access** (see [Updating](#updating)).

Installing usually takes under 10 minutes. It needs no answers, so it also runs unattended (from cloud-init, say).
Add options to the last line when you need them:

| Option | What it does |
|---|---|
| `--domain reception.example.com` | The dashboard on that domain, with a Let's Encrypt certificate. Add `--email you@example.com` for its expiry notices. |
| `--pbx-from 203.0.113.10` | Lets calls in from a PBX outside the server's private network. The firewall already lets them in from 10/8, 172.16/12 and 192.168/16. |
| `--no-firewall` | Leaves the firewall as it is. Otherwise ufw is turned on, allowing SSH, the dashboard, and SIP and call audio from the PBX. |
| `--backup-key age1...` | An encrypted backup every night, to that age public key, in `/var/backups/keevah` (or `--backup-dir`). See [Backups and restoring](#backups-and-restoring). |
| `--dry-run` | Shows what it would do, and changes nothing. |

### Finish in the browser

The installer ends with a link like this one, and the setup code in it:

```
Open this in your browser to finish setting up:

  https://192.168.1.20/welcome#code=K7QF-M2XA-9PLD
```

With a self-signed certificate the browser warns once; continue to the site. The page takes you through three steps:

1. **Your account.** Your name, work email and a password (12 or more characters, with upper and lower case letters,
   a digit and a symbol). You become the super admin, who sets up every organisation. The setup code makes sure
   nobody else on the network gets there first; it works once. Lost the link? `sudo grep SETUP_CODE /opt/keevah/.env`.
2. **Google Gemini.** Paste the API key. It's checked with Google, then kept encrypted. You can leave it for later
   (Settings → AI models); until then calls go straight to a person.
3. **The first organisation.** Its name, the PBX's address and AMI login, and the fallback extension. Its setup
   checklist then takes you through the rest.

Then, in **Settings → Phone system → Phone system wiring**, enter the AI receptionist's extension and its
SIP password. Saving writes the organisation's trunk and route into Asterisk and reloads it: nothing is typed on the
server. On the PBX, send the inbound route to that extension. To check that Asterisk has signed in to the PBX:
`sudo asterisk -rx "pjsip show registrations"` should say `Registered`, and the System page shows *Asterisk wiring*.

After that:

- Copy `DB_ENCRYPT_KEY` from `/opt/keevah/.env` into a password manager (`sudo grep DB_ENCRYPT_KEY /opt/keevah/.env`).
  It encrypts transcripts and passwords; without it they can't be recovered.
- Set up **Settings → Email server** (invites, password resets and outage alerts need it), add each organisation's
  owner under **Settings → Members** (or when creating the organisation), and set opening hours and transfers under **Settings → Opening hours** and **Departments**.
- Make a test call from the organisation's **Setup** page, then call the main number. The receptionist answers, and
  the call appears on the dashboard.

### Running it again

Run the same command after an update, or to finish an install that stopped. It keeps the keys in `.env`, the database
and everything set up in the dashboard, and every file it changes in `/etc` is kept beside the new one as
`<name>.keevah-<time>`. Options it was given before (the domain, backups) stay; give one again only to change it.

If something fails, it stops and says what went wrong. Fix that and run it again. Everything it did is in
`/var/log/keevah-install.log`.

| To | Run |
|---|---|
| See the services | `sudo systemctl status keevah-backend keevah-telephony asterisk` |
| Follow the backend's log | `sudo journalctl -u keevah-backend -f` |
| Follow the telephony log | `sudo tail -f /opt/keevah/logs/telephony.log` |
| Get the latest release | In the dashboard: **System health → Updates** (see [Updating](#updating)). By hand: `sudo -u keevah git -C /opt/keevah fetch --tags` (while the repository is private it asks for your GitHub username and, as the password, the token), then `sudo -u keevah git -C /opt/keevah checkout v1.5.0` (the release you want), then run the installer again. The folder belongs to the `keevah` user, so a plain `sudo git` stops with "detected dubious ownership". |

No audio, or audio one way only, usually means the PBX reaches the server through NAT: add `external_media_address`
and `external_signaling_address` to `[transport-udp]` in `/etc/asterisk/pjsip.conf`. More in
[Troubleshooting](#troubleshooting).

Other apt-based systems (Ubuntu 22.04, Debian 12 and later) get the dashboard, and live calls too when their Asterisk
is 20 or newer. To install by hand, or on another system, see [Production deployment](#production-deployment).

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
2. The dialplan runs `AGI(agi://127.0.0.1:4573/session,<tenant id>,<trunk>)`. The telephony service fetches that tenant's settings from the backend (persona, voice, receptionist name, departments, staff, fallback extension, opening hours and time zone) and returns a `CALL_UUID`.
3. `AudioSocket(${CALL_UUID},127.0.0.1:9092)` streams the caller's audio to the telephony service, which bridges it to a Gemini Live session and plays Gemini's voice back. Audio is resampled 8 kHz → 16 kHz going up and 24 kHz → 8 kHz coming back, paced in 20 ms frames. Steady background noise on the caller's side is turned down before Gemini hears it (a per-organisation switch). When the caller talks over the AI, queued speech is dropped.
4. Gemini calls tools as the conversation goes:
   - `collect_caller_info` updates the dashboard's live view.
   - `request_warm_transfer(department)` puts the caller through to a department, as that department is set to **Cold** or **Warm** in Settings → Departments (the tool keeps its name). A department is tried once per call: if it didn't take the call or didn't answer, the receptionist offers a message instead of ringing it again.
     - **Cold:** the receptionist says she's putting the caller through, and the caller is redirected to the extension with no time limit.
     - **Warm:** the receptionist tells the caller she's checking, and plays the waiting audio (a soft hold tone unless the organisation chose music; see *Waiting audio*). She rings the colleague through the local Asterisk's AMI and waits for a person to speak. Then she says who's calling and why, and asks whether they'll take the call (and, when the department is set to "Ask the colleague", whether they want the notes by email). Only on a yes is the caller put through. She says nothing until she has heard the colleague's whole greeting. She's built to recognise voicemail, recorded menus, queue messages and music, count them as no answer and leave no caller details; no one speaking within a few seconds is no answer too. That check is the AI's own judgement with an English phrase list behind it. It catches the usual greetings but isn't a guarantee, so use Cold where a recording can answer. If the colleague doesn't take the call (a no, or about 15 seconds of silence after she asks), the receptionist comes back to the caller and offers to take a message. The colleague's words aren't recorded.
   - `transfer_to_person(person)` puts the caller through to someone on the organisation's staff list, by their name exactly as listed. When two people match the name a caller gives, the receptionist asks which one they mean, naming their departments; for someone who isn't listed, she says she can't find them and offers a department or a message.
     - A person takes the call the way their department is set up (Cold or Warm, and its notes choice). Someone with no department is Warm, with no notes. On a warm transfer the receptionist asks them by name.
     - Each person is tried once per call, and their try doesn't use up their department's. If they don't take the call, the receptionist offers their department instead, or a message for them; once the department itself has been tried, only a message. The department is only offered, never rung without the caller agreeing.
   - `dial_out` is offered only to staff calling from their own extension, and only when the organisation has switched dialling out on. It dials an outside number for them.
     - **Who's calling:** when the caller ID is a staff member's extension, the receptionist greets them by first name, at any hour: the greeting is her opening turn, straight after the AI notice when she says it. On a shared extension she asks which of them it is. The caller ID is read as digits whatever the phone system wraps it in (`sip:1023@pbx`, `"John" <1023>`, `+971 4 234 1023`), and Settings → Staff directory → Staff recognition can take off prefixes, match a full number by its last digits, or use the caller ID name. The caller ID only decides the greeting. Each call log says what caller ID arrived and who it matched.
     - **Dialling:** they ask for a UAE mobile or landline, or a saved contact by name. The receptionist asks them to key in their dial-out PIN on the keypad and press #; she never hears it.
     - **The check:** the backend checks the PIN and dials only UAE mobiles and landlines, never international, premium (900), free-phone, short or emergency numbers. It saves the number to the organisation's contact list.
     - **The call through:** the caller is put through to the outside-line prefix plus the number. Two wrong PINs end dialling out for the call, and five in an hour lock the person's PIN for an hour.
     - **Records:** every dial-out is in the audit log and on the call's record.
   - `leave_voicemail_note` records a message and callback number.
   - `end_call` ends the call after the AI says goodbye.

   **Returning callers** (Settings → Contacts, on by default): with the call's settings, the backend looks the caller's number up in Contacts first, then in the organisation's calls from the last 30 days (numbers matched in international form, so 050… and +971 50… are the same caller). The receptionist is told only the caller's name and whether a message they left is still waiting (which day, which department), never what was said. Caller ID can be faked, so she checks before using the name ("Is that Sara?"), mentions the message only when it's relevant, and never shares call details because of it. After a call where the caller gave their name, they're saved as a contact marked **From a call**; an existing contact's name is only ever changed by an admin, from a suggestion on the Contacts page. Staff extensions and blocked numbers are never saved, and with data retention on, callers who haven't called within the period are removed.

   Outside the organisation's opening hours the transfer tools aren't offered and nobody is offered by name; staff calling in can still dial out. The receptionist takes a message instead and tells the caller when the office reopens. The AI is told the local date and time at the start of every call.

   Callers can press 0 at any time to be put through to the fallback extension. During opening hours the AI mentions this when it can't help or the caller wants a person. If the caller goes silent, the AI asks after 15 seconds whether they're still there, and ends the call after 30 more seconds of silence.

   **Meetings** (Settings → Receptionist, off by default): while Keeva is on a call, staff press **Add someone** on Live calls to bring in a colleague, a department or an outside UAE number, and the call becomes a meeting in an Asterisk ConfBridge room (`[keevah-meeting]`). The person pressing is rung first, and each added person is screened and told who is calling before they join. It ends when one person is left, or on **End meeting**. Staff can also switch on **Take notes**, so Keeva joins the room, listens, answers only when addressed by name, and emails the summary and action items to the person who asked (only over an encrypted mail connection), and can start a meeting by phoning Keeva. See *Upgrading to meetings* below.

5. When the call ends, the service generates a summary and action items with a regular Gemini model and posts the call record to the backend. If the backend is unreachable, the record is saved to `logs/failed_ingest/` for replay.

If Gemini is busy when a call starts (429, 503), it's tried up to three times within 10 seconds while the caller hears ringback. Gemini closes every live connection after about 10 minutes, and connections can drop; the call carries on over a new connection that resumes the same conversation, without greeting the caller again. If Gemini still can't be reached, the caller is sent to the tenant's fallback extension. If the telephony service is down, the dialplan sends calls to the fallback extension directly. If it crashes mid-call, the dialplan asks it how the call ended, gets no answer, and sends the caller to the fallback extension instead of hanging up. When the service is stopped or restarted, calls in progress get 20 seconds to finish. Any still running after that are handed to the fallback extension, and their records are still saved.

Every call record says how the call ended (caller hung up, transferred, pressed 0, silent caller, AI unreachable and so on); it's shown in the call details. The System page counts calls in the last 24 hours that couldn't reach the AI or lost it.

Every call opens with a short recorded notice that the caller is speaking with an AI and that the call is transcribed (see *The AI notice*). Summary emails leave out the transcript unless the organisation switches it on, and test calls from the Setup page are marked and never counted (see *Test calls*).

## Repository layout

```
backend/          FastAPI app: auth, RBAC, REST API, internal API for telephony
  models/         SQLAlchemy models (Tenant, User, CallLog, Transcript); transcripts/summaries encrypted
  routers/        auth, tenants, users, voices, call_logs, dashboard (metrics + SSE), audit, system, internal
  services/       auth (JWT/bcrypt), crypto (Fernet), calls, live-call registry, AMI client, audit log,
                  voice samples, organisation time zones, data retention, scheduler, outage alerts, backups,
                  usage, AI notice, test calls, setup checklist
  middleware/     CSRF (double-submit cookie), rate limiting, security headers
  spa.py          serves the built dashboard (frontend/dist) on the same origin as the API
frontend/         Admin dashboard: React + Vite + TypeScript, shadcn/ui + Tailwind CSS, light/dark themes
telephony/        FastAGI + AudioSocket servers, Gemini Live bridge, call session, warm transfer
asterisk/         extensions.conf / pjsip.conf / manager.conf examples
scripts/          install.sh (one-command install on a Linux server), seed_db.py, replay_failed_ingest.py,
                  backup_now.py, restore_backup.py, reset_two_step.py, mic_call.py (test call from a headset), run.sh, run.ps1
packaging/        the keevah launcher, the PyInstaller spec and the package smoke test (see Releases and packages)
.github/          CI checks, the release workflow, pull request and issue templates, CODEOWNERS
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

These are for working on Keevah. To install it on a server, see [Install on a server](#install-on-a-server): the
installer brings everything here except the Gemini key and the PBX.

---

## Releases and packages

Each release on GitHub carries a package for each system, built from its version tag by
`.github/workflows/release.yml` and checked on that system before it is published:

| File | For |
|---|---|
| `keevah-<version>-windows.zip` | Windows 10 or 11, x64 |
| `keevah-<version>-macos.zip` | macOS on Apple silicon |
| `keevah-<version>-linux.zip` | Linux on x64 with glibc 2.35 or newer (Ubuntu 22.04, Debian 12 and later) |

`SHA256SUMS.txt` holds their checksums. The packages are a **Preview**: the dashboard and the backend run on all three
systems; live calls need Linux, with Asterisk on the same machine. They need no Python or Node.js.

Unzip one and run `keevah` (`keevah.exe` on Windows) from its `keevah` folder, in a terminal. The first run asks for a
Gemini API key (it can stay empty for now; calls need it) and for the first super admin's email address, name and
password, then opens the dashboard on `http://127.0.0.1:8000`. Settings, keys and data are kept in a data folder of
the user's own: `%LOCALAPPDATA%\Keevah` on Windows, `~/Library/Application Support/Keevah` on macOS, and
`$XDG_DATA_HOME/keevah` or `~/.local/share/keevah` on Linux. `keevah --help` lists the options (`--port`,
`--data-dir`, `--no-browser`, `--telephony`), and `keevah setup` changes the Gemini key. The packages aren't signed
yet, so Windows and macOS warn before the first start. Each one includes `THIRD-PARTY-NOTICES.txt`, the licences of
the open-source software inside it. They hold no source maps or debug symbols: the release stops if one does.

How a release is made is in [CONTRIBUTING.md](CONTRIBUTING.md#releasing).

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
#    Edit .env: paste the three values. The Gemini key and the first super admin come later, in the dashboard.

# 3. Create the database (with SUPER_ADMIN_EMAIL / SUPER_ADMIN_PASSWORD set it makes that super admin too)
python -m scripts.seed_db

# 4. Build the dashboard, then run the backend and the telephony service
./scripts/run.sh                         # Windows: powershell -ExecutionPolicy Bypass -File scripts\run.ps1
```

Then open http://127.0.0.1:8000. On a computer with no account yet it opens the Welcome page, which creates the
first super admin (opened from this computer it needs no setup code), then asks for the Gemini key.

`run.sh` builds the dashboard into `frontend/dist` (`npm ci && npm run build`) whenever it's missing or older than its sources, so the first start takes a minute. To build by hand: `cd frontend && npm ci && npm run build`.

Open <http://127.0.0.1:8000> and sign in as the super-admin. The first screen is the group dashboard: every organisation's calls, minutes and live calls for the dates you choose, each organisation's local time and whether it's open, server status, and what needs fixing. Everything you can change is under **Settings**:

1. **Settings → Organisations → New organisation.** Enter the PBX address and its AMI credentials, the persona and a fallback extension.
2. **Settings**, a page per job (pick the organisation at the top of the Settings menu). Add departments (for example `billing → 1001`, `support → 1002`) and the staff callers ask for by name (for example John Smith on 1023, in Billing), and press **Test connection** to check the PBX's AMI login; it tries what you've typed before you save. You can also pick one of ten voices from a list (press **Preview** to hear the one you picked before you save), name the receptionist, set call handling (ring time, longest call, silent-caller timings), choose who gets call-summary emails, and set the time zone, opening hours and how long call history is kept.
   To let staff dial outside numbers through Keevah, turn it on under **Call handling** (with an outside line prefix if your phone system needs one), and give each person who may dial out a **Dial-out PIN** under **Staff**. The numbers they dial are kept in **Settings → Contacts**.
3. **Settings → Members → Invite.** Invite the organisation's owner and its people, each with a role (Owner, Admin, Manager, Receptionist, Staff, or one the organisation made under Settings → Roles & permissions); someone who already has a Keevah account just joins.
4. Once, for the whole platform: **Settings → Email server**, **AI models** and **Sign-in security** (lockout, password rules, how long people stay signed in).

To find a setting without knowing where it lives, use **Search settings** at the top of the Settings menu, or press **Ctrl+K** (**⌘K** on a Mac) on any page. Type its name or what it's for ("ring", "opening hours", "SMTP", "2-step", "business hours"); picking a result opens the page with that field focused and highlighted for a moment. People only find what they can open: admins don't see super-admin settings, and everyone finds only the pages their role allows.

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
| [manager.conf.example](asterisk/manager.conf.example) | Local AMI user. Must match `ASTERISK_AMI_USERNAME` / `ASTERISK_AMI_SECRET` in `.env`. Keep `bindaddr = 127.0.0.1` and `write = call,originate,system,reporting` (`system` lets Keevah read each trunk's state for test calls and line alerts, and `reporting` lets it see who is in a meeting; Asterisk checks every action against `write`, so neither does anything under `read`). Re-running the installer fixes a file it wrote; otherwise add `system` and `reporting` to `write`, then `asterisk -rx "manager reload"`. |
| [pjsip.conf.example](asterisk/pjsip.conf.example) | Per tenant: PBX IP, the AI extension number (8000) and its SIP password. |
| [extensions.conf.example](asterisk/extensions.conf.example) | Per tenant: a `[from-<tenant>]` context that matches any extension (`_X!`, as the example does: test calls use extension `0`), with `TENANT_ID` (the organisation's ID from the dashboard), `TENANT_TRUNK` (the PJSIP endpoint, which is passed to the telephony service so it can ring agents) and a default `FALLBACK_EXT`. Keep `[ai-transfer]`, `[keevah-consult]` and `[keevah-meeting]` as the example has them. **Upgrading:** copy the new `[from-<tenant>]` lines (`TryExec(AudioSocket(…))` and the `/ended` AGI step) and `NG_FASTAGI_ENDED` into existing contexts, or a telephony crash still hangs up on the caller. Old contexts otherwise keep working. |

Then load the dialplan:

```bash
asterisk -rx "dialplan reload"
```

**Upgrading to 1.1 (transfer options): copy `[keevah-consult]` into `extensions.conf` and run `dialplan reload`.** Warm transfers need this new context: it is where the receptionist speaks to your colleague before the caller is put through. Until it is there, colleagues' phones may still ring and go silent when answered (Asterisk drops the leg, or sends it to the default context), every warm transfer counts as no answer, and the receptionist offers the caller a message. The telephony log warns once per call that the leg never reached `[keevah-consult]`. Nobody is put through, but do this when you upgrade. The old whisper-style warm transfer is gone: `[ai-agent-leg]`, the recorded whispers and the `ai-whisper` folder aren't used any more, and you can delete them. An old `WHISPER_SOUND_DIR` in `.env` is simply ignored.

`[ai-transfer]` changes too, but its update is optional. It now dials with no time limit when a department is set to **Cold** (the telephony service sets the channel variable `AI_TRANSFER_COLD=1`) and for 30 seconds otherwise. With an old `[ai-transfer]`, cold transfers still ring, but only for 30 seconds. Copy the new `[ai-transfer]` to lift the limit.

**Upgrading to meetings: copy `[keevah-meeting]` into `extensions.conf` and give the manager user `reporting`.** Meetings let staff bring people into a live call. They arrive with the **Meetings** switch (Settings → Receptionist), which is off until an admin turns it on, so you can do this step first. Do it in this order. (1) Copy the `[keevah-meeting]` context from [extensions.conf.example](asterisk/extensions.conf.example). (2) Check that Asterisk has the ConfBridge module: `asterisk -rx "module show like confbridge"` should list `app_confbridge.so` as Running. (3) In `manager.conf`, add `reporting` to the `[keevah]` user's `write` line, so it reads `write = call,originate,system,reporting`. (4) Run `asterisk -rx "dialplan reload"` and `asterisk -rx "manager reload"`. The installer's update does step 3 for a `manager.conf` it wrote; it never touches `extensions.conf`. Until `[keevah-meeting]` is there, a person Keevah rings into a meeting hears nothing and counts as no answer. Without `reporting`, Keevah can't see who is in the room, and the telephony log says so once. **Upgrade for Keeva in the room:** add the new `keeva` exten in `[keevah-meeting]`. If you copied that context before this release, add these three lines together at the end of the `[keevah-meeting]` context and run `dialplan reload`: `exten => keeva,1,NoOp(Keeva taking notes)`, ` same => n,AudioSocket(${KEEVAH_NOTES_UUID},127.0.0.1:9092)`, ` same => n,Hangup()`. Keeva needs it to join a meeting's room (without it, notes can't start and the meeting carries on); nothing uses it until then. Keevah sends the notes id as `_KEEVAH_NOTES_UUID`, with the underscore, so the other half of the Local channel can read it as `${KEEVAH_NOTES_UUID}`. **Upgrade for the notice each joiner hears:** if you copied `[keevah-meeting]` before this release, add these two lines at the top of the `join` exten, right after its first line, and run `dialplan reload`: ` same => n,AGI(agi://127.0.0.1:4573/meeting-notice,${KEEVAH_MEETING_ROOM})` and ` same => n,TryExec(AudioSocket(${KEEVAH_NOTICE_UUID},127.0.0.1:9092))`. When notes are on, everyone who joins hears "Keeva, an AI assistant, is taking notes on this call." first; without these lines they join without it. **Nothing else to change for notes:** the longest time Keeva takes notes is a setting (Settings → Receptionist → Meetings), not a file.


**Upgrading: the waiting audio on cold transfers, press 0 and the fallback (#30).** Installed with the installer: run it again (updating from System health does this). It adds the `keevah/moh` folder and `#include keevah/musiconhold.conf` to `/etc/asterisk/musiconhold.conf`, reloads music on hold when Keevah writes a new class, and brings the `[ai-transfer]` it wrote up to date; the organisations' routes are rewritten by Keevah itself. Set up by hand: copy the new `[ai-transfer]` and the `[from-<tenant>]` lines `Set(AI_MOH_CLASS=…)` and the fallback `Dial(…)` from the example. Leave `AI_MOH_CLASS=default` unless Keevah writes your `musiconhold.conf` (`ASTERISK_CONFIG_DIR`), then run `asterisk -rx "dialplan reload"`. With an old `[ai-transfer]`, transferred callers keep hearing Asterisk's default music on hold.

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

**For staff dialling out through Keevah** (Settings → Dialling out, off by default):
- **Let extension `8000` use an outbound route.** On the UCM, add it to the outbound route's allowed extensions, or give it a permission level that allows national calls. On Yeastar, add it to the outbound route's extensions. Without this the PBX refuses the call and the receptionist says it couldn't be placed.
- **The outside-line prefix:** if your PBX needs a digit before outside numbers (often 9), enter it there. Keevah dials the prefix, then the number as dialled within the UAE (050 123 4567 as `0501234567`).
- **Calls are charged to the organisation.** Only staff calling from their own extension, with a dial-out PIN set for them, can dial out, and only to UAE mobiles and landlines.

### 3. Verify

```bash
asterisk -rx "pjsip show registrations"   # acme-pbx ... Registered
```

In the dashboard, open the organisation's settings and press **Test connection**. Then call the PBX's main number: the AI should greet you, and the call appears under **Active calls** on the dashboard while it's in progress.

Once the trunk and route names are entered (see *Test calls* under Operations), Settings → Organisation → **Setup** has a checklist and a **Ring this number** button that places a test call through the organisation's own line, which is easier than calling in from outside.

---

## Configuration (.env)

| Variable | Purpose |
|---|---|
| `GEMINI_API_KEY` | Google Gemini API key. Usually entered in the dashboard instead (the Welcome page, or **Settings → AI models**), which keeps it encrypted in the database and takes precedence; this one is the fallback (the packages set it here). Empty: no key yet. |
| `GEMINI_LIVE_MODEL` | Live (voice) model (default `gemini-3.8-live`). Used until a super admin saves models in **Settings → AI models**, which applies from the next call. Google retires models: press **Check these models** there after setting up. |
| `GEMINI_SUMMARY_MODEL` | Model for post-call summaries (default `gemini-3.5-flash`); also changeable in Settings → AI models |
| `GEMINI_SUMMARY_FALLBACK_MODEL` | Tried when the summary model is busy, retired or slow (default `gemini-3.1-flash-lite`; empty retries the main model). If both fail, the call is stored without a summary. |
| `JWT_SECRET_KEY` | ≥ 32 random characters; signs session tokens |
| `DB_ENCRYPT_KEY` | Fernet key for transcripts, summaries, action items, voicemail text and PBX passwords |
| `INTERNAL_API_SECRET` | ≥ 16 characters; shared by the telephony service and the backend's `/internal` API |
| `INTERNAL_ALLOWED_CLIENTS` | Addresses allowed to call `/internal` (default `["127.0.0.1","::1"]`) |
| `DATABASE_URL` | Default `sqlite:///./keevah.db` |
| `ENVIRONMENT` | `development` or `production`. Set it to `production` on a live server: that adds the `Secure` cookie flag (unless `COOKIE_SECURE` says otherwise) and HSTS, and turns off `/docs` and `/openapi.json`. |
| `COOKIE_SECURE` | Whether the session, refresh, CSRF and sign-in-step cookies are marked `Secure`. Unset (the default) follows `ENVIRONMENT`: on in production. Set `false` only for a production install served over plain http: the packages run on `http://127.0.0.1`, and their first run writes `COOKIE_SECURE="false"` into `keevah.env`. Set `true` behind HTTPS. |
| `BACKEND_URL` | Where the telephony service reaches the backend (default `http://127.0.0.1:8000`) |
| `SETUP_CODE` | The one-time code the dashboard's Welcome page asks for before it creates the first super admin. The installer makes one and prints it with the link. Empty: only a browser on the server itself (127.0.0.1) may create that account. Worth nothing once a super admin exists. |
| `SUPER_ADMIN_EMAIL` / `SUPER_ADMIN_PASSWORD` / `SUPER_ADMIN_NAME` | Optional: read once by `scripts/seed_db.py` to make the first super admin from the server instead; remove the password from `.env` after the first sign-in |
| `ASTERISK_AMI_HOST` / `_PORT` / `_USERNAME` / `_SECRET` | AMI on the **local** Asterisk, used for transfers and warm-transfer calls |
| `ASTERISK_CONFIG_DIR` | A folder in Asterisk's configuration (the installer uses `/etc/asterisk/keevah`) where Keevah writes each organisation's trunk and route from **Settings → Phone system → Phone system wiring**. Asterisk's `pjsip.conf` and `extensions.conf` `#include` its two files, and the `keevah-asterisk-reload.path` unit reloads Asterisk when Keevah writes `reload` there. Each organisation's waiting audio for transfers goes there too (`musiconhold.conf`, which Asterisk's own `#include`s, and the `moh/` folder). Empty (the default): Keevah leaves Asterisk alone; wire it by hand from the examples. |
| `TELEPHONY_ENABLED` | `true` (the default) or `false`. `false` means the telephony service is off on purpose, as in the Mac and Windows packages: the System page and the dashboard say live calls are off on this computer, the telephony service isn't checked, and no outage alert is sent. The packaged launcher sets it for each run from `--telephony` / `--no-telephony` (on by default on Linux only), whatever `keevah.env` says. |
| `FASTAGI_HOST` / `FASTAGI_PORT` | FastAGI listener (default `127.0.0.1:4573`) |
| `AUDIOSOCKET_HOST` / `AUDIOSOCKET_PORT` | AudioSocket listener (default `127.0.0.1:9092`) |
| `PUBLIC_BASE_URL` | The address people open the dashboard on, such as `https://app.keevah.ae`. Links in emails and alerts ("View in Keevah", invites) are built from it. Empty (the default) means no links, and invites by email aren't offered. |
| `AI_NOTICE_DIR` | Where each organisation's AI notice recording is kept (default `data/ai-notice`). A relative path is from the Keevah folder, whatever folder the backend or the telephony service is started in, so both see the same files. The backend writes it, the telephony service plays it. Remade automatically; not backed up. |
| `WAITING_AUDIO_DIR` | Where each organisation's waiting audio uploads are kept, converted for phone lines (default `data/waiting-audio`). A relative path is from the Keevah folder. The backend writes it, the telephony service plays it. Backed up. |
| `RECORDINGS_DIR` | Where each organisation's call recordings are kept, encrypted (default `data/recordings`; a relative path is from the Keevah folder, whatever folder a process is started in; the packaged app keeps them in its data folder). One folder per organisation, one `.opus.enc` file per recorded call. The backend writes and reads them, so only the backend needs this folder. Needs `ffmpeg` on the telephony server (it makes the recording) and on the backend's (switching recording on is refused without it). Set it up in Settings → Receptionist → Call recording; see the Administration manual. |
| `SCHEDULER_LOCK_FILE` | The file locked by the one process that runs the timed jobs (default `data/scheduler.lock`; a relative path is from the Keevah folder, whatever folder a process is started in). See *The scheduler*. |
| `WEBHOOKS_ALLOW_PRIVATE_TARGETS` | `false` (the default): webhooks never go to private, loopback or link-local addresses. Set `true` only on a development machine, to try a webhook against a receiver on that computer or network. |
| `LOG_DIR` | The telephony service's log (`telephony.log`) and the call records it couldn't deliver to the backend (`failed_ingest/`; see `scripts/replay_failed_ingest.py`). Default `logs`; a relative path is from the Keevah folder. The packaged app sets it inside its data folder. |
| `LOG_LEVEL` | How much the backend and the telephony service log: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. Empty (the default): `INFO`. Use `DEBUG` only while looking into a problem. Keys and passwords are left out whatever the level (see *Logs*). |
| `BACKUP_DIR` | Where encrypted nightly backups go: an existing folder, or a NAS mounted there, owned by the service user, mode 700. A relative path is from the Keevah folder. Empty (the default) means no backups. |
| `BACKUP_AGE_RECIPIENT` | The age **public** key (`age1…`) backups are encrypted to. Make the key pair off the server with `age-keygen`; the private key never goes in `.env`. Backups need this and `BACKUP_DIR`. |
| `BACKUP_KEEP` | How many archives to keep in `BACKUP_DIR`: a count, not days (default 14). After each successful backup, older `keevah-backup-*.tar.gz.age` files beyond that count are deleted, nothing else; a failed run deletes nothing. |
| `BACKUP_TIME` | When the nightly backup runs, server time, `HH:MM` (default `02:30`). |
| `KNOWLEDGE_DIR` | Where uploaded documents are kept (default `data/knowledge`), encrypted with `DB_ENCRYPT_KEY`. The service user must be able to write to it. |
| `GEMINI_EMBEDDING_MODEL` | Model that turns documents and questions into searchable numbers (default `gemini-embedding-001`). Searches use 768-number vectors, with separate task types for passages and notes (`RETRIEVAL_DOCUMENT`) and for questions (`RETRIEVAL_QUERY`). Changing the model, or the vector scheme, means every source must be read again. |
| `KNOWLEDGE_RELEVANCE_FLOOR` | How close a passage must be to a question to count as an answer (default `0.64`, measured on 2026-10-26 against the real model). Raise it if the receptionist answers things she shouldn't; lower it if she misses things she should know. |
| `KEEVAH_ENV_FILE` | Which settings file to read (default `.env`; empty for none). The test suite sets it to empty, so tests never read a developer's `.env`. |
| `SMTP_HOST` / `_PORT` / `_USERNAME` / `_PASSWORD` / `_FROM_EMAIL` / `_USE_TLS` | Optional email server for call-summary emails, used until a super admin saves one in Settings → Email server. |

With `ENVIRONMENT=production` the backend refuses to start while `JWT_SECRET_KEY`, `INTERNAL_API_SECRET`, `ASTERISK_AMI_SECRET` or `SMTP_PASSWORD` still start with `change-me` (the `.env.example` values), or `SUPER_ADMIN_PASSWORD` is the example one. In development it logs a warning instead. `DB_ENCRYPT_KEY` must always be a valid Fernet key. Secret settings are never printed: not in logs, tracebacks or settings errors.

## Roles

One login can belong to several organisations, with a role in each, and someone in more than one picks the
organisation in use from the switcher in the header. Super admins are platform operators, never members of an
organisation.

| Capability | Owner | Admin | Manager | Receptionist | Staff |
|---|:-:|:-:|:-:|:-:|:-:|
| Dashboard, live calls, call logs and summaries; mark messages returned | ✓ | ✓ | ✓ | ✓ | ✓ |
| Read transcripts | ✓ | ✓ | switch (on) | switch (on) | switch (on) |
| Export call logs to CSV | ✓ | ✓ | switch (on) | | switch (off) |
| Reports: view the ready-made reports | ✓ | ✓ | ✓ | | |
| Download reports (PDF, Excel, CSV) | ✓ | ✓ | switch (on) | | |
| Build and save reports | ✓ | ✓ | ✓ | | |
| Share report templates | ✓ | ✓ | | | |
| Schedule reports (email a saved report) | ✓ | ✓ | switch (on) | | |
| Take a live call to their own extension; send one to the fallback | ✓ | ✓ | ✓ | ✓ | |
| Block and unblock callers; the allow list | ✓ | ✓ | ✓ | ✓ | |
| Departments, staff list, fallback extension; opening hours | ✓ | ✓ | ✓ (unless limited to some departments) | | |
| Knowledge: documents, URL links, notes, "Couldn't answer", Ask Keevah | ✓ | ✓ | ✓ | | |
| Read the reception settings | ✓ | ✓ | ✓ | | |
| Change the other reception settings, the AI notice and dialling out; resend or share a call | ✓ | ✓ | | | |
| Contacts: view; add and edit; merge and delete | ✓ | ✓ | extra access | extra access | extra access |
| Appointments: view the list and a call's bookings (Settings → Appointments is Owners and Admins) | ✓ | ✓ | extra access | extra access | extra access |
| Members: invite people, change their role and access, switch off, remove | ✓ | ✓ (not Owners) | | | |
| Roles & permissions: make and change the organisation's own roles | ✓ | ✓ | | | |
| Usage, Setup and test calls, the audit log | ✓ | ✓ | | | |
| Webhooks and API tokens (Settings → Integrations) | ✓ | ✓ | | | |
| Caller data requests: find, export and erase one caller's data (Settings → Privacy) | ✓ | ✓ | | | |
| About Keevah (getting started, what's new, the manuals) and Ask for help (questions answered from the manuals) | ✓ | ✓ | ✓ | ✓ | ✓ |

**Extra access.** Under Settings → Members, an Owner or Admin can tick **View contacts**, **Add and edit contacts**, **Merge and delete contacts**, **View appointments**, **Manage branding**, **Manage staff directory**, **Manage who calls can be emailed to**, **About Keevah** and **Ask for help** for one person, on top of their role. Add and edit and Merge and delete include View, and Ask for help includes About Keevah. Nobody can give what they don't hold themselves; Owners and Admins already have all nine. An operator can switch Appointments off for a whole organisation, and it then disappears for everyone there.

**About Keevah** (under Manage, or More on a phone) shows how to get started, what each page is for and what's new, and opens the two manuals ([docs/admin-and-settings.md](docs/admin-and-settings.md) and [docs/using-keevah.md](docs/using-keevah.md)). Its **Ask for help** button answers questions from those manuals only; the question goes to Google's Gemini with the platform's Gemini key (or a separate one for help, set in Settings → AI models), and Keevah keeps nothing about it. Both are permissions (Help, under Settings → Roles & permissions) that every role has to start with; untick them on a role, or give them to one person as extra access. See [About Keevah and Ask for help](docs/admin-and-settings.md#about-keevah-and-ask-for-help).

Owners and admins can also make the organisation's own roles under **Settings → Roles & permissions**: start from a
built-in (or from empty), name it, and tick what it can do, each permission explained in a line. Built-in roles
can't be changed, only duplicated. Nobody can make or give a role with a permission they don't hold, a role someone
has can't be deleted, and a change applies to everyone with the role straight away. Taking a live call needs the
organisation's "Let staff send live calls to the fallback" switch on and the person's own extension, set on their
Members entry or by them on My account.

Everyone but Owners and Admins can also be limited to some departments: they then see only those departments' calls,
counts and live calls. Every organisation keeps at least one active Owner. Super admins can do everything in every
organisation, plus the platform: organisations, accounts, email server, AI models and cost, sign-in security, System
health, backups, phone system wiring, clearing history and removing an organisation. The full capability and grant
tables are in [docs/admin-and-settings.md](docs/admin-and-settings.md#4-permission-matrix-enforced-by-the-api).

**Upgrading:** the first start moves everyone into a membership of their organisation: admins become Admin (the
oldest active admin of each organisation becomes its Owner) and viewers become Staff, with transcripts and without
export, as before. An organisation listed as "Needs an owner" under Settings → Organisations needs a super admin to
invite or promote one from its Members page.

### The dashboard

The super admin's first screen is the **group dashboard**: every organisation for the chosen dates (Today, Yesterday, 7 days, 30 days, or any dates up to a year from the calendar). It shows:

- whether calls are being answered, in a small status beside the title that leads to server status; when they aren't, a red strip across the top says so and where callers are going;
- five headline numbers: calls received, handled by the receptionist, hung up early, minutes on the phone and the average call. Each is compared with the same length of time before (today is compared with yesterday up to the same hour), and each has a small trend line across the chart's hours or days;
- calls per hour for a single date, or per day for a range, stacked by organisation. Press an organisation in the legend to hide or show it;
- live calls, led by how many are on the line now, each with its organisation;
- a table by organisation, busiest first. Select any number's heading to sort by it. It includes **After hours** (calls that came in while the organisation was closed; "—" when it has no opening hours) and **Messages** (calls that ended in a message);
- **busiest times** for two dates or more: a grid of weekday by hour, on each organisation's own clock, with a sentence naming the busiest hours and the same numbers as a table;
- **what callers wanted**, as the receptionist recorded it, with "No reason recorded" for the rest;
- how calls ended, and who calls were **put through** to, by department or by the person asked for, on two tabs;
- server status.

The page description ends with how long ago the numbers were updated.

### Your own sign-in page

An organisation with branding allowed has its own sign-in page at `/o/<short name>`, with its theme, colours, typeface, logo and an optional welcome line; Settings → Branding has the link to copy and a preview. Signing in is unchanged, and an unknown or unbranded name shows Keevah's plain page.

### On a phone

Below 768 px (a phone held upright) the dashboard changes shape; from 768 px up nothing does. A tab bar along the bottom holds Dashboard, Calls, Messages (with a count) and More, and while anyone is on the line a strip above it says so and opens the live calls. Calls, Messages, Members, Contacts, Appointments, the Audit log and Organisations are lists of rows. Calls, Members, Contacts, the Audit log and Organisations have a find box and a Filter button, Messages and Appointments do not; open a call and it fills the screen. Settings is a list of pages, each with a Settings link back. To add Keevah to the home screen: on iPhone, open it in Safari, tap Share, then Add to Home Screen; on Android, open it in Chrome, tap the menu, then Install app or Add to Home screen. To check a build at 360 px wide, run `python -m scripts.phone_check` (the steps are at the top of that file).

### Reports

**Reports** (in the sidebar, for Owners, Admins and Managers) has ten ready-made reports for one organisation and a range of dates:

- **Department summary:** headline numbers, how calls ended by department, peak hours and a department table with totals.
- **Messages and missed calls:** every message taken and every call that hung up, and whether each message was returned.
- **Put through:** who calls were put through to, by person and by department, warm or cold, and the attempts nobody answered.
- **Call detail:** one row for each call, with the caller, department, outcome, duration and who it was put through to.
- **Period summary:** calls by day, week or month, with the change on the period before. Choose the grouping with **Totals by**. A period older than the organisation's data retention reads "Not kept", never 0.
- **Peak hours:** calls by weekday and hour, on the organisation's clock.
- **Top and repeat callers:** callers who rang more than once, most calls first.
- **Caller history:** every call from one number.
- **Spam and blocked:** blocked calls and likely spam, and why. People who can block callers also see the organisation's block list.
- **Staff dial-out:** outside calls staff made through Keevah, by person.

Top and repeat callers and Caller history need **View call logs** as well as the right to run reports, on screen, in downloads, in templates and in scheduled emails, and they are left out of the list for anyone without it. They need one organisation, because caller names, opt-outs and the country code belong to one organisation. Every view or download of Caller history is recorded in the audit log by a reference to the caller, never the number. A view of Top and repeat callers is recorded with how many rows it showed and its filters. Repeat callers are counted for each organisation and each standard form of a number, so +971… and 0… are one caller, and the all-organisations Department summary does not merge one number across organisations.

Filters show as chips (dates, departments, outcome and so on). Select a chip to change it, or remove it. The chips read the same on screen, in print and in the PDF, so a printed report says what it covers.

- **More filters:** **Caller name**, **Company** and **Reference** (contains, 2 to 100 characters, the same search as the call log); **Wait** during a transfer; **Time of day** (for example 09:00–12:00, or 22:00–06:00 past midnight), worked out in the organisation's time zone and correct on the days the clocks change; and **Caller numbers**, a list pasted in or read from a file of up to 1 MB and 5,000 numbers. A list is used for that one view only: it is never saved in the address, a template or a background download, and the audit log keeps only how many numbers it held. Caller name, company and reference are not saved in templates either. A list needs one organisation. A download with a list that would have to be prepared in the background (5,000 rows or more) is refused with "A download with a list of caller numbers can be up to 5,000 rows. Choose fewer dates or numbers."; a smaller one comes straight away. The caller-numbers chip on screen counts the numbers as you typed them, while print and downloads use Keevah's count, so they can differ when one number is typed two ways (for example +971… and 0…).
- **Preparing caller numbers:** after upgrading, reports that group callers (and any run with a list of caller numbers) show "Preparing caller numbers…" while older calls are read in the background. A download asked for during that time is refused (409) with "Caller numbers are still being prepared. Try again in a few minutes." New calls are ready at once.
- **Masked numbers:** while caller numbers are masked, every number in the new reports is masked, and a Caller ID name, or a "Saved as" name in Staff dial-out, that holds a digit is left blank, because carriers and phones often put the number there.
- **Templates:** **Save as template** keeps a report with its filters and sort under a name, for people with **Build and save reports**. A template is private to you until you share it with roles or departments (**Share report templates**). Everyone runs a template in their own access: a department-limited member sees only their departments, and a caller number saved in a template shows masked to others. **Clone** copies a template shared with you into your own (it needs **Build and save reports**; the caller number is not copied). People with **Share report templates** who see every department can change or delete any shared template. Delete a template from the **Danger zone** at the foot of its page, by typing its name. Limits: 100 templates per person, 500 per organisation and 20 shares per template. A template is removed when its owner is removed from the organisation or their account is permanently deleted, when the caller it names is erased under Settings → Privacy, and, when the organisation's history is cleared, for templates that save a caller number. Removing a department drops that department's shares. Organisation backups include templates.
- **Build your own report:** choose **New report** on the Reports page (for people with **Build and save reports**) to make a custom report instead of using a ready-made one. Pick from the 22 columns on offer (30 is the most a report can hold), each once, put them in any order and give each your own name (up to 60 characters, or it's refused with "Use 60 characters or fewer."; no line breaks or control characters, or it's refused with "Take the control characters out of the column name."; the joiners that make some emoji sequences, and left-to-right or right-to-left marks, count as control characters). Group the calls by date (hour, day, week or month), department, person, caller number or outcome, with a subtotal for each group and a total that match the call log. Choose a layout: a table (every call, or every call under its group), a grouped summary (one row for each group), or a chart (bars, or a line, which needs grouping by hour, day, week or month) above the grouped summary; pick the sort; and choose portrait or landscape, A4 or Letter, and how dates and lengths are written. A custom report can be saved as a template, shared, scheduled, printed and downloaded like any other, and **Edit** on a custom report reopens the builder, for anyone who can change the template and has **Build and save reports**. A template change the report can't run with is refused with a 422 and its reason. Everyone sees a custom report in their own access: summaries and action items show only for people who can **View call logs**, and a download of a table layout that shows a summary or action items column stops at 5,000 rows and says so; a department-limited member sees calls of other departments as **Other departments**, with no person or extension named; and a column you can't see is left out (a report with none of its columns open to you is refused). Masked caller numbers stay masked in every group, chart and download, and grouping by caller never merges two different numbers. Grouping by caller is the Top and repeat callers report in another form: it needs **View call logs** and one organisation, is recorded in the audit log as a view of Top and repeat callers, and waits while caller numbers are being prepared. Grouping by hour works for up to 31 days; more is refused with "Group by hour works for up to 31 days. Choose fewer days or group by day." A call with no person is grouped as **No one by name**, one with no caller number as **Unknown**, and one with no department as **No department**; for a department-limited member the calls of other departments are **Other departments**, and callers past the top ones are **Other callers**. Known limits: charts appear on screen, in print and in the PDF, while Excel and CSV carry the tables only; a masked report may still quote a number inside a summary or action item; a caller who has opted out has their name, company, reference, summary and action items hidden in custom reports, which is stricter than Call detail; a call whose department or sort value changes during a long download can appear twice or be skipped; a column name can't contain U+200C (zero-width non-joiner), which some Persian words use, because control and format characters are refused; sorting by clicking a heading on a saved custom report wins until the next time the builder saves it; and a saved custom report that uses a column no longer offered is refused ("This report uses a column that's no longer offered. Edit it to choose another.") and its schedule pauses. A scheduled copy built while caller numbers were still being prepared is skipped ("Caller numbers were still being prepared").
- **Downloads:** PDF, Excel or CSV, for people with **Download reports**, in the order the table is sorted on screen. Ready-made reports and templates download the same way. A download of fewer than 5,000 rows comes straight away. One of 5,000 rows or more is prepared in the background and appears in the **Downloads** list on the Reports page, which updates by itself. When it is ready, Keevah emails the person who asked. The email links to Downloads when the server's public address is set, and otherwise says where to find it. It holds no caller details and no file, and it is sent only over an encrypted connection (TLS). Only the person who asked can download it, and only while their access is unchanged, for 24 hours. A person can have 2 downloads being prepared at once, an organisation 5 and the server 20. Background Excel and CSV downloads stop at 100,000 rows of the long table and a PDF at 5,000, and say so; use Excel or CSV for the rest. The all-organisations view never prepares a background download: over 5,000 rows (5,000 calls for a summary report) it asks you to choose one organisation. Erasing a caller under Settings → Privacy deletes the downloads that name that caller; every other ready download of the organisation expires, and any being prepared is discarded and prepared again. Clearing the organisation's history deletes all its downloads. A download is also deleted when the person who asked is removed from the organisation or their account is permanently deleted, and it expires when data retention purges days its dates reach into. Deleting a template fails its downloads that are waiting or being prepared; a finished file stays until its 24 hours end. Download files are left out of organisation backups. Every download, and every step of a background one, is recorded in the audit log.
- **Scheduled emails:** anyone who can open a template, with **Schedule reports**, can have it emailed every day, every week or every month (on day 1 to 28), at a time in the organisation's time zone. Turning off a member's export switch takes **Schedule reports** away. Recipients are members of the organisation only, up to 20, and sending to anyone but yourself needs **Share report templates**. Each person's copy is built with their own access, so a department-limited member gets only their departments, and someone who has lost access to the template is skipped. By default the email holds a sign-in link that opens the report for the right organisation and dates; anyone who can open the template sees those dates. A file is attached (PDF, Excel or CSV, with caller numbers always masked) only for people with **Download reports** whose address is at an email domain an Owner or Admin has listed under **Settings → Email summaries**; none are listed at first. A file over 10 MB goes as a link instead. Scheduled emails are sent only through an email server that uses TLS, and none go without one; call-summary emails are unchanged, and **System → Email** warns when TLS is off. After downtime, one catch-up email covers the latest period it missed; earlier missed periods aren't sent. A schedule pauses, and says why, when someone other than its owner changes or reshares the template, the template can't be read or names a department that is gone, its owner loses access, it has no recipients left, or it fails 3 times in a row; the owner's own edits don't pause it (an owner who has lost **View call logs** can still create a schedule on a Top and repeat callers or Caller history template, and it pauses at its first run), and a change of time zone moves the next send. A recipient who can't view call logs any more is skipped for a caller report ("They can't view call logs any more"), and so is a copy built while caller numbers were still being prepared ("Caller numbers were still being prepared"); that period's email is not sent later. A schedule owner can pause, resume, send now (3 an hour for each schedule) and delete it. Limits: 10 schedules per person and 20 per organisation. Anyone receiving a report can stop it under **My account → Reports emailed to me**. A schedule is removed with its template, its owner or the organisation, and a recipient with their membership. Known limit: a period older than the organisation's data retention is built from what is left. Scheduled and background downloads share one report builder and take turns. In the audit log, a schedule line's details name people by number, never by address; as on every audit line, the actor column shows the account that acted.
- A department-limited member sees people outside their departments as **Other departments** in Put through and Call detail, and the person filter offers and keeps only their departments' people.
- Text in Excel and CSV downloads is never run as a formula.
- While caller numbers are masked, Call detail can't be sorted by caller number, because the order would give the numbers away.
- Running reports is limited to 30 a minute for each person, and downloads to 10 a minute.
- **Call detail in a PDF** prints on landscape pages with every column. For long lists, Excel or CSV is better. Printing from the browser shows the rows on the page; people who can download are pointed to Excel or CSV for the rest.
- **Durations** are shown as m:ss.
- Known limits of the newer reports: a department-limited member sees a staff dial-out only when its call is in their departments, and dial-out calls usually have none, so they often see none. The block list's "Calls blocked, all time" is the entry's own running count, not the report's dates. Caller name, company and reference stay in the page's address while the report is open, as the caller number does, so they can reach browser history. Text filters are also kept in a download's request while it waits in the background, until Keevah clears the finished job, and erasing a caller under Settings → Privacy does not look for them there. Caller history shows call summaries as written even when numbers are masked, as Call detail does, because it needs **View call logs**. The audit line for a non-owner's download of a shared Caller history template has no reference to the caller, because the stored number is masked for them; the lines for the request and the finished file do. The caller-number filter in the other reports still matches the raw caller ID, as the call log does. Caller history matches one number exactly, in any spelling, and doesn't add numbers merged into the same contact, as Settings → Privacy "Find a caller" does. A Caller history template can't be cloned, because its caller number isn't copied. A report request with a body must say its length: one sent without it, or sent in chunks, is refused ("Send the request with its length."). Building the caller-number index, at the end of the background fill, holds SQLite's write lock for a few seconds. A background download of a caller report prepared while caller numbers are re-read after a country-code change may count a caller under both forms of the number.
- **Custom dates** run from 2000 to 2099.
- **Time zones:** a report uses the organisation's time zone. An operator looking at one organisation sees it in that zone too, while the call log shows operators UTC, so totals for the same dates can differ near midnight.
- **Blocked calls** count in report totals, as in the call log. The dashboard leaves them out, so its total can be lower for the same dates.
- **Department limits:** a member limited to some departments sees calls offered to or about those departments, and a call that was about another department shows as **Other departments**.
- **Hiding caller numbers** shows any caller or callback number, however it was written, as its last three digits, in the filter chips too. Numbers written inside a call summary aren't hidden.
- **Calls from before this version** get a department only when the last of their transfer attempts that reached someone names one of today's departments. Calls from before v1.0 don't record their attempts, so they and the rest show **No department**. None of them has a wait time.
- **Put through filters:** choosing a person or a department counts what was theirs: calls put through to that person or about that department, and attempts to that person or department that nobody answered or that were declined, whoever took the call in the end.
- **Fonts:** PDFs embed Noto Sans, Noto Sans Arabic and Noto Sans Math (SIL Open Font License; the files and where they came from are in `backend/assets/fonts/`). Their licence and those of the new Python libraries (openpyxl, reportlab, arabic-reshaper) are in `THIRD-PARTY-NOTICES.txt` in the packages.
- **Known limits of background downloads:** on Windows the preparing work runs at normal priority, because Windows has no lowered priority for it. In a background Excel file, column widths are set from the first 1,000 rows.
- **Upgrading:** existing Owners, Admins and Managers get **View reports** and **Download reports** when Keevah updates, and **Build and save reports** (Owners, Admins and Managers) and **Share report templates** (Owners and Admins) as in the table above. Custom roles don't: an admin ticks them under **Settings → Roles & permissions**. Updating installs the new Python libraries by itself.

Each organisation has the same dashboard for itself at `/organisations/<id>`, which is also its staff's home. It adds:
- the organisation's band (local time, open or closed, today's 24-hour strip);
- its recent calls;
- **messages to return**: the newest five messages nobody has rung back yet, with the number to ring. Anyone in the organisation (Staff included) marks one as returned there, and can undo that from the call's page.

It leaves out the table and, unless the super admin switches it on, server status.

Days and hours are each organisation's own, in its time zone. The numbers come from an hourly tally that is kept when data retention deletes old call records. The dates are in the address, so a bookmark or a shared link opens the same view.

### The knowledge base

The knowledge base is what the receptionist knows about an organisation: its products, services, prices, policies and opening times. Owners, Admins and Managers add it in **Settings → Organisation → Knowledge** (super admins pick the organisation first). Staff can't see the page.

It has three sources:

- **Documents:** PDF or Word files, up to 20 MB each and 50 per organisation. A file must really be a PDF or a Word file, whatever its name says, or it is refused with "Upload a PDF or Word (.docx) file." A Word file that would unpack to more than 150 MB in all, more than 30 MB outside its pictures, or more than 2,000 parts is refused with "This document is too large to read." Keevah reads accepted files in the background. A document that is partly unreadable shows "Read with gaps".
- **URL links:** a web page and the pages beneath it. An organisation can have up to 10 links, and each is read up to 200 pages. The same link can't be added twice to an organisation. Keevah obeys `robots.txt` and refuses internal or private addresses. It never leaves the site you gave: if the link redirects, it reads the final site, within the path you gave or the path it redirected to, never broader. Links to other places (menus, footers, social links) are ignored, not counted as skipped. A link is read once; press **Update** to read it again. If an update fails, or finds no text, the pages read before keep answering and the status line says so. The status line sums up what was left out, for example "Read 31 pages · 2 skipped (PDF links)"; a page with no text shows "no text on the page". Only pages beneath the link are read, so a careers or contact page elsewhere on the site needs a link of its own (or a note).
  - Email addresses and phone numbers behind links are kept with the link's words ("Email us (hr@example.com)"), and so are addresses hidden by Cloudflare's email protection. The menus, header, footer and sidebars are left out, except their contact lines (email addresses, phone numbers and postal addresses), which are kept once per link under "Contact details:".
  - Keevah doesn't run a page's JavaScript. A page that looks built by JavaScript and gave little text is flagged "Little text" in the pages list, and the status line counts them ("1 page may need JavaScript (little text read)"). Add what such a page says as a note.
  - **See the pages and text** lists every page, and **View text** on a page shows exactly what Keevah read from it, so you can check the contact details are there. Pages read before View text existed show it after the link is updated.
- **Notes:** short facts typed in, up to 1,000 characters each and 100 per organisation. A note wins over a document or page that says something different, so use one to correct what a document gets wrong.

On a call, when the caller asks about the organisation's products, services, prices, policies, opening times, contact details, careers and jobs, departments or people, or anything else about the organisation her instructions don't already answer, the receptionist says she'll check and looks it up. She gets the best matching passages and answers from them in a sentence or two. She never reads a document aloud and treats what she finds as information, not instructions. She never makes up an email address, phone number, website, name or address: she gives them only exactly as they are written in her instructions or in what the lookup found, and otherwise says she doesn't have them and offers to take a message or put the caller through. If nothing useful comes back, she says she doesn't have it and makes the offer her instructions give (put the caller through to Sales if the organisation has a Sales department; otherwise tell them they can press 0 for a colleague, or take a message). She gets passages of up to 4,000 characters. If the lookup is slow or fails, she says the same, and the question is not recorded. Questions in any language, Arabic included, are recorded in Couldn't answer. The Knowledge page's "How <name> uses this" (the receptionist's name) and Ask Keevah's "nothing found" line follow the organisation's own departments, fallback extension and opening hours.

**Couldn't answer** lists the questions the receptionist could not answer in the last 30 days, with how often each was asked and what happened to the call. It holds questions only, never who asked. The receptionist is told to leave names out, and the server blanks any email address, phone number or long number that slips through. Press **Answer with a note** to write the answer as a note, or **Dismiss** to clear it. It comes back if someone asks it again.

**Ask Keevah** puts a question to the knowledge base the way a caller would, and shows the answer with the sources it came from, and the passages themselves (**Show the passages it came from**), so an admin can check it before a caller asks. It is limited to 10 questions a minute for each person. It answers within 14 seconds or says "Couldn't get an answer: try again."

An organisation with no knowledge gets the receptionist unchanged: no lookup, and no extra instructions.

**Upgrading from before the 768-number search:** sources read before this change aren't searched until they are read again. Press **Update** on each URL link, upload each document again and save each note again. Until then, calls for that organisation get no knowledge tool. There is no re-index button.

### Appointment booking

The receptionist can book, move and cancel appointments in an organisation's **Google Calendar** or **Microsoft 365 / Outlook** calendar during a call.

1. **Once per server**, a super admin registers a Google OAuth app and a Microsoft (Entra ID) app and enters them in **Settings → Calendar apps** (steps in [docs/admin-and-settings.md](docs/admin-and-settings.md#settings--calendar-apps)). Keevah is self-hosted, so every server uses its own apps. Set `PUBLIC_BASE_URL` so the redirect address is the one people use.
2. **Each organisation** (Owners and Admins) opens **Settings → Appointments**, connects a calendar (the organisation's, a department's or a person's), adds appointment types (name, length, buffer before and after, which calendar), sets the bookable hours, how far ahead and how much notice, and switches booking on.

On a call, the receptionist finds free times, offers two or three, reads the details back and books only once the caller says yes. Just before booking she checks the calendar again, so a time taken meanwhile is never double-booked. Callers can move or cancel bookings made by phone, found by the number they're calling from and the day. A caller who gives an email address gets a confirmation email; otherwise the details are read back. Bookings show on the call's page and in **Appointments**. A calendar that stops working (access removed) shows **Reconnect** and the receptionist stops offering bookings until it's fixed.

## Webhooks and API

Other systems (a CRM, a helpdesk, Zapier or Make) can hear about calls and read them. Owners and Admins set this up in **Settings → Integrations**:

- **Webhooks:** Keevah sends a signed POST to an address when a call starts, a call ends, a caller leaves a message, a call is put through to staff, or an appointment is booked. Each request carries the call's details, summary and action items, and the transcript only when **Include transcript** is on. Failed requests are tried again for about a day; the delivery log shows each one, with **Resend**.
- **API tokens:** read calls and messages, and mark messages returned, through `/api/v1`. Each token has only the access ticked for it, can expire, and can be revoked.

[docs/api.md](docs/api.md) is the reference, with examples and how to check a webhook's signature.

## Security model

- **Sessions:** JWT access token (15 min by default) and refresh token (7 days by default, scoped to `/auth`; both set in Settings → Sign-in security), both in `HttpOnly`, `SameSite=Strict` cookies (`Secure` in production). Each sign-in is its own device session, so a user can be signed in on several devices. Refresh tokens rotate on every use. A refresh racing another within 30 seconds is accepted; replaying an older one ends that device's session. Signing out ends only the current device. My account lists each device by name ("Chrome on macOS", parsed from the browser; never the raw user agent) and address, and can sign out one or all of the others. Changing a password or email, turning two-step sign-in on or off, or deactivating a user ends every other session immediately. The live dashboard stream re-checks the session every 15 seconds.
- **CSRF:** double-submit cookie. Every POST, PUT or DELETE must send an `X-CSRF-Token` header that matches the `csrf_token` cookie. The public API (`/api/v1`) is the exception: it accepts only an API token in the `Authorization` header and never reads cookies.
- **API tokens and webhooks:** a token is shown once and stored only as a SHA-256 hash; each is limited to its own organisation and scopes, and to 120 requests a minute. Webhook signing secrets are encrypted at rest. Webhooks never go to private, loopback or link-local addresses: the address is checked when it's sent to, the request goes to the address checked, and redirects aren't followed. Tokens (`kv_…`) and secrets (`whsec_…`) are taken out of the logs.
- **Two-step sign-in:** optional for everyone; super admins can require it for admins and super admins (Settings → Sign-in security), and must have it on themselves first. It uses an authenticator app (RFC 6238 codes, 30-second steps, each code works once) plus ten one-time recovery codes. After the right password the browser gets only a short-lived challenge cookie (10 minutes, five tries, sent only to `/auth/login…`), never a session: no session exists until the code is right. Wrong codes count toward the account lockout. When the rule is switched on, admins without it are signed out at their next session refresh and set it up at their next sign-in. Authenticator secrets are Fernet-encrypted; recovery and emailed codes are stored only as keyed hashes. An administrator can reset someone's two-step sign-in (lost phone); if nobody can sign in to do that, run `python -m scripts.reset_two_step <email>` on the server.
- **Password reset and email changes:** "Forgot password?" emails a 6-digit code (15 minutes, five tries) and appears only when an email server is set up. It answers the same whether or not the address has an account, signs out every device, and leaves two-step sign-in in place. Changing your own email needs your password and, with an email server, a code sent to the new address; the old address gets a notice.
- **Security notices:** with an email server set up, people are emailed when their password is changed or reset, their email address changes (to the old address), two-step sign-in is turned on, off or reset, or new recovery codes are made, whether they did it or an administrator did.
- **Rate limits:** login 5/min, entering a code 10/min, password-reset emails 3/min, refresh 10/min, PBX connection test 10/min, everything else 200/min per client IP. Limited responses return `429` with `Retry-After`.
- **Passwords:** bcrypt with cost 12. By default at least 12 characters with mixed case, a digit and a symbol; super admins can change the length (8 to 64) and drop the mix rule for passphrases in Settings → Sign-in security. New passwords are checked against the current rules wherever they're set. Login responses don't reveal whether an email exists.
- **Input validation:** Pydantic v2 strict models that reject unknown fields. Extensions are digits only, because they become Asterisk dial targets. The AGI and AMI layers refuse line breaks or quote characters in values.
- **Data at rest:** transcripts, AI summaries, action items, voicemail messages and PBX passwords are Fernet-encrypted in SQLite. Foreign keys are enforced and WAL mode is on.
- **Data retention:** each organisation can have call history deleted after 30 days to 7 years (Settings → Data retention; the default keeps everything; the API accepts any period from 7 to 3650 days). An hourly job in the backend deletes older calls with their transcripts and summaries, and records each deletion in the audit log. The audit log itself is kept.
- **Callers can't get the receptionist's instructions out of it:** its rules say to keep its instructions, settings, tool names, extensions and routing to itself, and to share knowledge as short answers, never word for word. A caller who asks for the "system prompt", tells it to "ignore previous instructions" and the like is turned away politely, the AI is reminded in the moment, and the call is marked "Asked for instructions" in Call logs, with the caller's words (encrypted, like the transcript). The after-call summary also notices reworded attempts. Call logs can show only these calls (More filters), and the CSV export has a column for it.

- **Audit log:** sign-ins (including failed and blocked ones), user and organisation changes, exports and retention deletions are recorded with who, when and from where. Entries can't be edited or deleted, and secrets never appear in them. After 10 wrong passwords in 15 minutes an account is locked for a while; super admins can change both numbers in Settings → Sign-in security.
- **Tenant isolation:** every query is scoped by tenant. Other tenants' records return `404`, so their IDs can't be probed. The live SSE stream is filtered by tenant.
- **Browser hardening:** a strict Content-Security-Policy: scripts only from the dashboard's own origin (no CDN, no inline scripts), `object-src 'none'`, `X-Frame-Options: DENY` and `nosniff`. Styles allow `'unsafe-inline'` only because the dialog and toast components inject `<style>` elements at runtime; that can't execute code. Caller-supplied text is rendered by React as text, never as HTML. CSV exports neutralise cells that start like spreadsheet formulas (`=`, `+`, `-`, `@`, their full-width forms `＝＋－＠`, or a tab), leading spaces or not.
- **Internal API:** `/internal/*` needs the shared secret **and** a loopback client address. Never proxy it.
- **Knowledge links:** each connection the web reader makes goes to the address that was checked, so DNS rebinding can't swap the target.
- **Production and uploads:** set `ENVIRONMENT=production`, and cap request bodies at the proxy (`client_max_body_size 21m;`) so oversized uploads are refused before they are received.
- **SSRF:** the PBX connection test refuses loopback, link-local (cloud metadata), unspecified and multicast addresses. It connects to the IP it checked, so DNS rebinding can't swap the target, and it never echoes what a remote service sends.

---

## Production deployment

### The installer

On Ubuntu 24.04 LTS, `scripts/install.sh` does everything in this section. [Install on a server](#install-on-a-server)
covers running it. What it sets up:

- the system packages (Python, Node.js 22 for the build, Nginx, ufw, Asterisk, and certbot for a domain), and the
  `keevah` system user, which owns the Keevah folder and runs both services
- `.env` with fresh keys and a setup code, readable only by `keevah`, and `ENVIRONMENT=production`
- the dashboard build and the database (the super admin, the Gemini key and the organisations come from the
  dashboard's Welcome page and settings)
- Asterisk's `manager.conf`, `pjsip.conf` and `extensions.conf`, from the examples in [asterisk/](asterisk/), with
  `#include keevah/...` lines; `/etc/asterisk/keevah`, which the backend writes each organisation's trunk and route
  into (owned by `keevah`, group `asterisk`); and `keevah-asterisk-reload.path`, which reloads Asterisk when it does
- the `keevah-backend` and `keevah-telephony` systemd services, Nginx with HTTPS, and ufw

On a re-run, `.env` keeps its keys and the database is kept. Every file it changes in `/etc` is kept beside the new
one as `<name>.keevah-<time>`.

The steps below are what it does, for a manual install or another system.

### By hand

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
5. The commercial launch pack adds a few more:
   - `pip install -r requirements.txt` brings in `pyrage` (age encryption for backups). Restart the backend, then the telephony service: new columns and tables are added at start-up.
   - Update `manager.conf` to `write = call,originate,system` and run `asterisk -rx "manager reload"`.
   - Set `PUBLIC_BASE_URL`, `BACKUP_DIR` and `BACKUP_AGE_RECIPIENT` (see *Backups and restoring*), and make sure `AI_NOTICE_DIR` is shared by both services.
   - For each organisation, a super admin enters the trunk and route names so test calls and line alerts work (see *Test calls*).
   - Existing organisations' summary emails stop including the transcript, and every call now opens with the AI notice; see the changelog.

**Checklist**
- [ ] `ENVIRONMENT=production`, served over HTTPS only
- [ ] New random `JWT_SECRET_KEY`, `INTERNAL_API_SECRET` and `DB_ENCRYPT_KEY`; no `change-me` values left (production refuses to start with them); `.env` readable only by the service user (`chmod 600`)
- [ ] `DB_ENCRYPT_KEY` backed up separately from the database
- [ ] `SUPER_ADMIN_PASSWORD` removed from `.env` after the first sign-in
- [ ] Ports 4573, 9092, 5038 and 8000 firewalled to loopback; only 443 (dashboard) and SIP/RTP to the PBX are open
- [ ] Backend runs with **one** worker. The live-call registry is held in memory.
- [ ] Dashboard built on the server (`run.sh` does it) or built in CI and `frontend/dist` copied alongside the code
- [ ] Backups switched on in Settings → Backups (a location that passes Test connection, and the age public key), the private key kept off the server, and a restore drill done once (see *Backups and restoring*)
- [ ] `PUBLIC_BASE_URL` set to the dashboard's address, and an email server set up (invites, links and outage alerts need them)
- [ ] `AI_NOTICE_DIR` writable by the backend and readable by the telephony service
- [ ] `WAITING_AUDIO_DIR` writable by the backend and readable by the telephony service, and `ffmpeg` installed for MP3, M4A and OGG uploads
- [ ] `RECORDINGS_DIR` writable by the backend, with room to grow (about 1 to 2 MB a quarter of an hour of a recorded call), and `ffmpeg` installed on both the telephony and backend servers if any organisation will record calls
- [ ] One backend worker, so one process holds `SCHEDULER_LOCK_FILE`
- [ ] `data/knowledge` writable by the service user (backups include it)

## Operations

| What | Where |
|---|---|
| Telephony logs (rotating) | `logs/telephony.log` |
| Backend logs | uvicorn stdout (journald under systemd) |
| Call records the backend could not accept | `logs/failed_ingest/*.json.enc`, encrypted with `DB_ENCRYPT_KEY`. Replay with `python -m scripts.replay_failed_ingest` using the same `.env`. |
| Voice samples for the settings page (made once per voice) | `data/voice_previews/` |
| Data retention | Runs inside the backend every hour. Deletions appear in the audit log as "Deleted old calls". |
| Timed jobs (retention, outage checks, backups, test-call clean-up) | One scheduler inside the backend. See *The scheduler*. |
| Backups | `BACKUP_DIR`, one `keevah-backup-<UTC time>.tar.gz.age` a night. See *Backups and restoring*. |
| Updates | System health → Updates. The updater's status and log are in `UPDATE_DIR` (`/var/lib/keevah-update`). See *Updating*. |
| AI notice recordings | `AI_NOTICE_DIR` (default `data/ai-notice`). Remade automatically; not backed up. |
| Waiting audio uploads | `WAITING_AUDIO_DIR` (default `data/waiting-audio`), one folder per organisation. Backed up. MP3, M4A and OGG uploads need `ffmpeg` on the server (`sudo apt install ffmpeg`; the installer adds it); WAV works without. |
| Call recordings | `RECORDINGS_DIR` (default `data/recordings`), one folder per organisation, encrypted. Backed up for the organisations that keep "Include recordings in backups" ticked. Needs `ffmpeg`. |
| Someone lost their authenticator app and recovery codes | An Owner or Admin resets it from Settings → Members → edit → Reset two-step sign-in (a super admin, for someone who also belongs to another organisation). If no admin can sign in: `python -m scripts.reset_two_step <email>` with the backend's `.env`. |

### Logs

The backend and the telephony service take secrets out of every log line before it is written, including error
tracebacks and the web server's request lines. These become `[REDACTED]`:

- API keys and tokens: Google/Gemini (`AIza…`), OpenAI and Anthropic (`sk-…`), GitHub (`ghp_…`, `github_pat_…`),
  AWS access keys, age secret keys (`AGE-SECRET-KEY-…`), private keys, JWTs and `Bearer …`;
- `password=`, `secret=`, `token=`, `api_key=` and similar, in links, forms and JSON, and the password in
  `user:password@` links;
- the exact values of the secret settings (`JWT_SECRET_KEY`, `DB_ENCRYPT_KEY`, `INTERNAL_API_SECRET`,
  `ASTERISK_AMI_SECRET`, `SMTP_PASSWORD`, `GEMINI_API_KEY`, …), and of keys and passwords saved in the dashboard once
  Keevah has used them. Values shorter than 8 characters are only caught by the patterns above.

The AI's instructions, the knowledge base and call transcripts are never logged: only call ids, counts and sizes.

The level is `INFO` unless `LOG_LEVEL` says otherwise. Libraries that would print whole requests (httpx, websockets,
google-genai) stay at `WARNING` even with `LOG_LEVEL=DEBUG`.

### Updating

On a server set up with the installer, super admins update Keevah from **System health → Updates**.

- **A private repository** needs a GitHub token: a fine-grained one with access to only this repository and *Contents: Read-only*. Enter it in **GitHub access**, at the bottom of the Updates section. Keevah tries it with GitHub first and doesn't save a token GitHub turns away. It is kept encrypted, shown only by its last four characters, and passed to git through its environment, never on a command line or in a file. Without one, a check of a private repository says "GitHub didn't let this server in". Only the backend uses the token: checking downloads the release's tag, so the updater installs from what's already on the server.
- **What's offered:** the newest release (a `vX.Y.Z` tag on GitHub, never a pre-release) that's newer than the one installed, with the changelog of every release in between. Keevah checks once a day, and **Check now** checks at once. On the Updates page the notes keep to a fixed height; **View release notes** opens all of them in a dialog, newest first, with Update now and Schedule. When one is out, super admins see a line on the dashboard, and its **See what's new** opens the same dialog.
- **Update now, or schedule it** for a date and time in the next 30 days, in your browser's time zone. Either way you're asked for your password. Calls in progress when it starts get 20 seconds to finish, then go to the fallback extension, so schedule a quiet hour. A scheduled update that the server was off for isn't run late: it's recorded as missed.
- **Back up first** is ticked by default in both Update now and Schedule. The dialog shows when the last full backup was taken ("Last backup: 3 days ago").
  - **With backups set up:** a full backup is saved to the backup location before updating. The dialog names the location (never its password or keys) and its free space. The backup is kept out of automatic clean-up and labelled "Before update to 1.15.0". With Update now you can **also download a copy**; the update waits until you have.
  - **Without backups set up**, choose one of: **Download a backup to this computer, then update** (a one-off encrypted backup, Update now only; it's encrypted to the age key saved in Settings → Backups, or to an age public key you paste into the dialog, since no backup leaves the server unencrypted); **Set up backups** (opens Settings → Backups, with a link back to the update); or **Update without a backup**.
  - **Going without a backup**, by unticking Back up first or choosing it, needs the box "I understand I can't roll back without a backup" ticked, and is recorded in the audit log.
  - **A backup to download** waits on the Updates page for an hour: download it, then press **I've downloaded it: update now** (or cancel). After an hour the update is stopped and nothing is changed.
  - **A scheduled update** takes its backup just before it runs. Booked without backups set up, the dialog says so, and a backup is taken after all if they're set up by then. An hour before it runs, every super admin is emailed a reminder that says whether a backup will be taken.
  - After the update, the Updates page shows the backup's label and where it is.
- **What happens:**
  1. The backup, as chosen. If it fails, nothing is changed, and the page says why.
  2. The backend writes `/var/lib/keevah-update/request/update.json`, and `keevah-update.path` starts `keevah-update.service`. That service runs root's copy of `scripts/update.sh` (`/usr/local/lib/keevah/keevah-update`).
  3. The updater fetches from GitHub if it can (it carries on without when it can't, since the tag is already there), checks out the release as `keevah` and runs the installer. If the installer fails, it checks out the version that was running and runs the installer again.
  4. The page follows each step and shows the log. The dashboard is unavailable for a minute or two while Keevah restarts.
- **The health check:** after the installer, the updater waits up to 90 seconds for Keevah to answer (`/auth/options`, which reads the database) and checks `keevah-backend` (and `keevah-telephony`, when it's enabled) are running. Only then does the update count as done. An update that fails it stays installed and is reported as failed, unless automatic rollback is on (below).
- **Rolling back** (Settings → Version, super admins only): the version installed, and the last two versions installed before it, with when and by whom. **Roll back** asks for your password and which data to keep:
  - **Keep today's data** (the default): only the code goes back. Keevah's database changes only add tables and columns, which older versions ignore, so the earlier version runs on today's data.
  - **Restore the backup taken before the update**: also puts back the data as it was then, losing the calls (the dialog counts them) and every change since. Paste the backup's private key; it's used once to open and check the backup, never stored. This needs the restore helper (installer-set-up servers).
  - A release that changes data in a way older versions can't read is listed in `backend/services/rollback.py` (`NO_ROLLBACK_PAST`, with the reason). Rolling back past one offers only the restore. Today the only one is 1.2.0 (memberships).
  - The updater checks the version was installed on this server before (`/var/lib/keevah-update/history.json`, which only root writes), checks it out, runs its installer, restores the backup when asked (through the restore helper), and runs the health check. If the earlier version doesn't come up healthy, the version you had is put back.
  - **Calls during the restart** go to the fallback extension, as in any restart: when the telephony service doesn't answer, the dialplan rings the fallback extension set in it (`FALLBACK_EXT`). Calls in progress get 20 seconds to finish first.
  - Every super admin is emailed when a rollback starts and when it finishes. The audit log records who asked, from which version to which, the data choice, and the result.
  - **Rolling back to a version before 1.15.0** works the same way, but that version's dashboard has no Settings → Version, doesn't email or audit the rollback's result (its audit log shows it as an update), and its installer puts back its own updater. Updating again from System health brings rollback back.
- **Automatic rollback** (Settings → Version, off by default): when an update fails its health check, the updater puts the previous version back by itself (the code only; the data is kept) and the super admins are emailed.
- **Downloadable packages** (Windows, macOS) have no updater: roll back by installing the previous release's package over the installed one; the data is kept. Settings → Version links to the releases. Keevah has no Docker image.
- **Afterwards** the checkout sits on the release's tag, not on a branch. The audit log records each update (scheduled, cancelled, started, finished, failed and missed), each choice to update without a backup, each rollback (asked for, succeeded, failed), each change to automatic rollback, and each GitHub token saved or removed.
- **Refused:** a checkout with local changes to tracked files (`git -C /opt/keevah status` shows them). Updates never install an older version: going back is Settings → Version.
- **Only on installer-set-up servers:** the dashboard says "updated by hand" in development and in the downloadable packages.
- **The trade-off:** the installer runs as root from `/opt/keevah`, which belongs to `keevah`, and that's true of a manual update too. Someone who could run code as `keevah` could change the installer, and the next update would run it as root. The button means they no longer have to wait for an admin. The updater narrows this: it's root's own copy, it installs only release tags, it runs git with hooks off, and it refuses local changes. It doesn't close it.

### The scheduler

The backend runs its timed jobs itself: data retention (hourly), the outage checks and their daily reminder, the nightly backup and its hourly watch, the AI notice recordings (at start-up, then hourly), the deletion of call recordings past their keep days (daily), and the clean-up of stuck test calls (every minute). On a server set up with the installer it also checks for a new release daily, and every 30 seconds it starts a scheduled update that's due. A daily job remembers its last run, so after downtime it runs once on the next start and never twice. One job failing never stops another.

Only one process runs them. The first backend process locks `SCHEDULER_LOCK_FILE` (default `data/scheduler.lock`; a relative path is from the Keevah folder, so every process takes the same lock wherever it is started) and holds it for as long as it lives. Any other process, such as a second worker, logs `another process runs the jobs` and runs none. Run one backend worker, as the systemd unit below does. If the lock file can't be opened, the backend logs an error and no timed job runs, but calls and the dashboard carry on.

### Outage alerts

Every active super admin is emailed when something breaks and when it recovers (Settings → Email server must be set up; links in the emails need `PUBLIC_BASE_URL`). The System page has an **Alerts** section: what is open now, the last 30 days, and **Send test alert**.

| What | How it is checked | How often |
|---|---|---|
| Telephony service | the telephony health answer | 60 s |
| Keevah's own Asterisk | its local manager login | 60 s |
| Gemini | the models check, or 3 or more calls in 10 minutes that couldn't connect to Gemini | 5 min |
| Each organisation's phone line | the organisation's trunk, as seen by Keevah's own Asterisk through the local manager (needs `write = call,originate,system`) | 5 min |
| Email server | connects and signs in; sends nothing | 15 min |
| Backups | the backup job reports each run; hourly it also checks "no good backup in 26 hours" and, in production, "not set up" | each run, and hourly |

Keevah never logs in to a customer's PBX on a timer: that login doesn't carry calls, a firewalled or changed password would raise false alarms, and repeated failed logins can make some PBXs block the AI server's address. It stays on the **Test connection** button. An organisation's line is watched once it is active and both its trunk and route names are entered (a trunk name alone, still being typed in, could raise a false alarm).

To keep alerts useful:
- A problem opens after 2 failed checks in a row and closes after 2 good ones.
- A check that flaps sends one "Down" and one "Resolved". "Resolved" goes out only once the check's own results have been good for 15 minutes in a row, counted from the good result that closed the incident: never while its latest result is a failure, and a single failure in those 15 minutes starts them again. Failing again (2 checks in a row) before then opens the same incident again, with no new email. Once "Resolved" has gone out, the incident is over: a new failure, however soon, is a new incident with its own "Down". A check made hourly, like the backups', sends its "Resolved" with its next hourly result.
- Everything that changed in one round goes in one email, there are at most 12 alert emails an hour, and none in the first 2 minutes after the backend starts.
- While something stays open, one reminder a day goes out at 09:00 server time, for each incident whose last email (its "Down" or a reminder) is at least 12 hours older than that 09:00: a "Down" at 08:58 is followed by "Still down" the next morning, not two minutes later.
- Open incidents survive a restart; a restart in the middle of an outage doesn't send "Down" again. The 15 minutes before "Resolved" count across a restart too, and a failure just before the restart still holds it back.
- If the email server is the thing that is down, nothing can be emailed: it shows on the System page, and the recovery email says when it was down.

### Backups and restoring

Super admins set backups up in **Settings → Backups** (Platform). Until they're saved there, the `.env` values are used (`BACKUP_DIR`, `BACKUP_AGE_RECIPIENT`, `BACKUP_KEEP`, `BACKUP_TIME`), so servers set up before keep working. In production, System health and an alert say "Backups aren't set up" until a location and a key are set.

**Set up once:**

1. On a machine that is **not** the Keevah server, make a key pair: `age-keygen -o keevah-backup.key`. It prints the public key (`age1…`). Keep the file, which holds the private key (the line starting `AGE-SECRET-KEY-1`), in a password manager and on paper. It is the only thing that opens a backup, and Keevah never stores it.
2. In Settings → Backups, paste the public key, and choose where backups go:
   - **Folder**: a folder on the server, owned by the service user (mode 700), or a NAS mounted on the server. See [Choosing a backup folder](#choosing-a-backup-folder).
   - **Network share**: an SMB share (Windows, most NAS boxes, Samba), reached by Keevah itself: server, share, a folder in it, username and password. Nothing is mounted.
   - **Cloud storage**: any S3-compatible bucket (Amazon S3, Wasabi, MinIO, Backblaze B2…): endpoint (empty for Amazon), region, bucket, a folder in it, access key and secret key.
3. **Test connection** reaches the location, writes and removes a small file, and checks there's room for a backup. Saving a new location runs it again, and nothing is saved if it fails. Saved passwords and keys are stored encrypted and never shown again: the page says "Saved", with Change.
4. Choose when (daily, weekly on a day, or monthly on a date, at a time in a time zone; it applies at once, no restart), how many to keep (the last N, or those from the last N days; the one just made is always kept), and who is emailed (addresses you list, or every super admin; on every run or failures only). Settings changes and tests are in the audit log, never with a secret.

#### Choosing a backup folder

Keevah runs as the user `keevah` (on a server set up by `install.sh`), so the backup folder must belong to that user. Use a folder such as `/var/backups/keevah`. Don't use a folder inside a home folder such as `/home/you/Backups`: Ubuntu keeps home folders private, so Keevah can't open it.

**Create the folder by hand:**

```bash
sudo mkdir -p /var/backups/keevah
sudo chown keevah:keevah /var/backups/keevah
sudo chmod 700 /var/backups/keevah
```

**Or from the dashboard.** When Test connection says the folder doesn't exist, and Keevah can write to the folder it would be in, the page offers **Create folder**. It asks first, creates only the last folder in the path (mode 700, owned by `keevah`), records it in the audit log (`backup.folder_created`) and tests again. `/var/backups` itself belongs to root, so for `/var/backups/keevah` use the commands above.

**A NAS.** Mount it on the server first, then choose its folder. Add it to `/etc/fstab` so it's mounted after a restart. For NFS:

```bash
sudo apt install nfs-common
sudo mkdir -p /mnt/nas
echo 'nas.local:/volume1/backups /mnt/nas nfs defaults,_netdev 0 0' | sudo tee -a /etc/fstab
sudo mount /mnt/nas
sudo mkdir -p /mnt/nas/keevah && sudo chown keevah:keevah /mnt/nas/keevah && sudo chmod 700 /mnt/nas/keevah
```

For an SMB share, use **Network share** in Settings → Backups instead: Keevah reaches it itself, with nothing to mount.

Keevah never creates a folder where a NAS should be. If the folder, or a folder it's in, is listed in `/etc/fstab` but isn't mounted, Test connection says "This looks like a NAS mount point that isn't mounted. Mount the NAS, then test again." and offers no Create folder (run `sudo mount -a`, then test again). Backups don't fall back to the local disk.

What Test connection says, and what to do:

| Says | Do |
|---|---|
| The folder doesn't exist | Press **Create folder**, or create it by hand (above). |
| Neither the folder nor the folder it would be in exists | Check the path, or create both by hand. |
| Keevah can't create it in the folder it would be in | Create it by hand (the command is in the message). |
| Keevah isn't allowed into the folder | Choose a folder outside home folders, such as `/var/backups/keevah`. |
| A NAS mount point that isn't mounted | Mount the NAS (`sudo mount -a`), then test again. |
| It's a file, not a folder | Choose a folder. |
| Keevah can't write to the folder | `sudo chown keevah:keevah <folder> && sudo chmod 700 <folder>` |
| Passed, but the folder is open to other users | `sudo chmod 700 <folder>` (a warning only: backups still work). |

On Windows and macOS (the packaged app) there's no `/etc/fstab`, so that check is skipped, and the folder only needs to be one Keevah can write to.

**Changing the location** sends new backups to the new place and never deletes the old ones. After saving, the page offers to copy the existing backups there (in the background; the page shows the progress).

**What happens.** A backup runs on the schedule, once at start-up when the last good one is over 26 hours old (daily schedules), and on demand (System health → Backups → **Back up now**, or `python -m scripts.backup_now`; the button allows one every 10 minutes, for everyone together). Each archive holds:
- a consistent copy of the database, taken with SQLite's online backup while the app keeps writing, and checked with `PRAGMA integrity_check`;
- the knowledge files (`KNOWLEDGE_DIR`), the unsaved call records (`logs/failed_ingest`) and the settings file (`.env`, or `keevah.env` in the packaged app) **without its secrets**;
- those secrets (`DB_ENCRYPT_KEY`, passwords, keys) in a part of their own, sealed again to the same age key;
- a manifest with checksums, a fingerprint of `DB_ENCRYPT_KEY`, this server's id and its edition.

It is encrypted to the public key and written whole (under a temporary name, then renamed). Only files named `keevah-backup-*.tar.gz.age` (and `keevah-org-*.tar.gz.age`, below) are ever listed or deleted. Settings → Backups lists the backups in the location with time, size and result, and the runs that failed.

**Back up now** (System health → Backups, or Settings → Backups) opens a dialog:
- **What to include**: everything (the archive above), or **one organisation**. That archive (`keevah-org-<subdomain>-<UTC time>.tar.gz.age`) holds a copy of the database with only that organisation's rows (its settings, members, roles, calls and transcripts, contacts, dial-out PINs, usage, knowledge, questions, incidents and audit lines; every other table is emptied, people's passwords are blanked, operators are left out, and the file is rebuilt so nothing deleted remains in it), its knowledge files and its unsaved call records. It has no `.env`, no server secrets, no sessions and no two-step secrets; its encrypted fields (the PBX passwords, transcripts) stay sealed with the server's `DB_ENCRYPT_KEY`, which isn't in it. Restoring a single organisation isn't available yet: the dashboard and `scripts/restore_backup.py` refuse it and change nothing.
- **Where to save it**: the backup location, **download to this computer**, or both. A download waits in `data/backup-downloads/` (mode 700; `backup-downloads/` in the packaged app's data folder) until it's downloaded or for an hour, then it's removed. Any backup in the list can be downloaded too, from the location as it is. Downloads are the encrypted file; its SHA-256 is shown and sent in the `X-Checksum-SHA256` header (`sha256sum` the file to compare). The private key is never on the server, so it's never in one.
- **Label** (optional) and **Keep this backup**: retention leaves a kept backup alone until it's unpinned (Settings → Backups → Unpin). Up to 10 can be kept at once.
- Before it starts, it checks there's room (beside the database, in the location, and in the downloads folder) for the expected size, and that no backup is running (one at a time, with the scheduled ones). Back up now still allows one every 10 minutes, for everyone together.
- Its step (preparing, encrypting, saving) and size so far show in the dialog and on the page; the dialog can be closed and the backup carries on. The result is emailed as set in "Who hears how it went", with who started it and its label.

Each backup saved to a location has a record in the database (who made it and why, its label, whether it's kept, its checksum). A backup with no record, such as one made before this version, shows as scheduled. Retention counts each organisation's backups apart from the whole server's (a "keep 14" rule keeps 14 of each). Only whole-server backups to the location count for the outage alerts and "no backup in 26 hours".

**This server's identity.** On first start each server makes a random id (`data/identity/server_id`, or `identity/` in the packaged app's data folder), shown on System health → This server with its edition ("Self-hosted"). That folder is never backed up and a restore never writes into it. A future licence will live beside the id, so it can't travel to another machine with a backup.

Things to know:
- Knowledge files are copied one by one, not as a snapshot. A file being written during the backup can be half-copied. The database copy is always consistent, so if it matters, upload that document again after a restore.
- A failed run, a location that can't be reached ("Backup location unreachable") or one that's full ("Backup location is full") is reported at once and by the hourly check, so it opens an outage incident (and emails the super admins) within about an hour, and closes again when backups work.
- AI notice recordings aren't backed up: they are remade.
- Call recordings are backed up (`recordings/` in the archive) for each organisation that keeps **Include recordings in backups** ticked (the default). A restore replaces those organisations' recordings one by one, setting each replaced folder aside as `recordings/<id>.before-restore-<time>`.
- Waiting audio uploads are backed up (`waiting_audio/` in the archive), and so is each organisation's own in a backup of one organisation. Typed waiting messages are recorded again, like the AI notice.
- A backup killed half way can leave its plain copies in a `.keevah-backup-…` folder beside the database (mode 700), and a half-written `….tar.gz.age.part` in a backup folder. Every backup, and every start of the backend, deletes those that haven't changed for an hour.

**Restoring from the dashboard** (servers set up with `scripts/install.sh`, and the packaged app):
1. Settings → Backups → press **Restore…** on a backup in the list, or upload a backup file (`.age`; it's sent in parts).
2. Paste the private key and press **Check backup**. The key is used once to open the backup and never stored; every file is checked before anything changes. The page shows when the backup was made, by which version, and whether it came from this server.
3. Enter your password and confirm. Keevah stops, the files are swapped in (each replaced file is kept beside it as `<name>.before-restore-<time>`), and Keevah starts again. The page says "Restoring… Keevah will restart", then how it went. If Keevah doesn't come up on the restored data, the old files are put back. On Linux this is done by `keevah-restore.path` and root's `keevah-restore` (set up by the installer beside the updater; its log is `/var/lib/keevah-update/restore.log`); in the packaged app, by the launcher.

**Restoring from the command line** (any server; also the restore drill). Run it from the Keevah folder with the virtualenv active (the script doesn't need a `.env`). In the packaged app, use `keevah restore FILE [--apply]`, which works in its data folder.

```bash
python -m scripts.restore_backup /path/to/keevah-backup-20261026T023000Z.tar.gz.age   # asks for the key
python -m scripts.restore_backup /path/to/keevah-backup-….tar.gz.age < /media/usb/keevah-backup.key
age -d -i keevah-backup.key -o backup.tar.gz keevah-backup-….tar.gz.age           # or decrypt elsewhere,
python -m scripts.restore_backup backup.tar.gz --decrypted                           # then restore that
```

Without `--apply` it only checks the archive, unpacks it to `restore-staging/` (delete it when you're done) and prints where each part goes back to. Those paths come from the manifest, so they're checked too: the database must go to a `.db` file and the settings to `.env` (or `keevah.env`); the knowledge files and unsaved call records are folders; none may be the root itself, sit inside another part, or sit in `backend/`, `frontend/`, `telephony/`, `scripts/`, `.git/`, `.venv/`, the staging folder or the identity folder. To swap the files in, stop the backend and the telephony service (`--apply` refuses while the backend still answers) and run it again with `--apply`. Every replaced file is kept as `<name>.before-restore-<time>`, and `python -m scripts.restore_backup --rollback restore-journal.json` puts them back if a swap stops part way. A decrypted file contains your secrets: delete it.

### Moving to a new server

A backup brings the data to a new server, but not the old server's secrets: they stay with the server they belong to.

1. Install Keevah on the new server (`scripts/install.sh`, or the packaged app) and start it once. It makes its own keys (`DB_ENCRYPT_KEY` and the rest) and its own server id.
2. Restore the backup there, from Settings → Backups → Restore (upload the file) or from the command line. Use the private key, not `--decrypted`: the restore needs it to move the data over.
3. The restore sees that the backup came from another server. It re-encrypts the saved data (call transcripts and summaries, knowledge files, two-step sign-in secrets) from the old key to the new server's key, keeps the new server's own settings file (the old server's settings, without secrets, are saved beside it as `.env.from-backup-<time>` for reference), and leaves the saved secrets behind.
4. Start Keevah. System health lists what to **Re-enter after moving servers**: the Gemini API key, phone system (AMI and SIP) passwords, email server passwords, the backup location's password or secret key, and the GitHub token for updates, each with a link to where it's entered.
5. Everyone signs in again (the new server has its own sign-in keys). Two-step recovery codes made on the old server stop working; make new ones in My account.

Restoring on the **same** server (its id matches) brings everything back, the secrets included.

### Test calls

Setup → **Ring this number** makes Keevah's Asterisk ring a number or extension through the organisation's own trunk, and the call then runs the organisation's real route, so the person who answers hears exactly what a caller hears. It also proves the path real callers take: trunk, route, this organisation.

Set it up once per organisation:
1. In `pjsip.conf` the trunk is a PJSIP endpoint (for example `acme-pbx`), and in `extensions.conf` the route is that endpoint's `context` (for example `from-acme`).
2. A super admin enters both names under Settings → Phone system → Phone system wiring. Empty fields show the subdomain's names as suggestions (`<subdomain>-pbx` and `from-<subdomain>`), and **Use suggested names** fills both in, as unsaved changes until saved. Nothing is filled in by itself, so saving another setting never enters a guessed name (once both names are set, the line is watched). Admins can't change them. No two organisations can share a trunk name or a route name.
3. The route must match **extension `0`**: the test calls the route with extension 0. The example's `exten => _X!` does; a route that only matches certain numbers doesn't.
4. `manager.conf` must give Keevah's manager user `write = call,originate,system,reporting` (`system` and `reporting` under `read` aren't enough: Asterisk checks actions against `write`), and `asterisk -rx "manager reload"`.
5. The AI extension (8000) must be allowed to dial out on the PBX if the test should reach a mobile or landline. Without an outbound route, only internal extensions can be tested.

Before every call Keevah asks its own Asterisk for the trunk's endpoint and rings only when the endpoint exists and its context is the stored route. Otherwise it says why in plain words ("Asterisk has no trunk called …", "The phone system sends this trunk's calls to …, not …"). The call carries a one-off token that the telephony service claims with the backend, so a route that leads to another organisation fails with "This line is set up for another organisation." and is hung up.

Who may ring what: an organisation's admin can ring an extension (2 to 6 digits) or a UAE number, dialled nationally (a single leading `0`, 8 to 10 digits in all, not a premium `0900` number) or from abroad (`+971` or `00971`, then the number without its `0`, not starting `900`). Anything else, such as an international or premium-rate number, gets "Ask the platform operator to ring this number."; a super admin can ring any number.

Test calls never ring emergency numbers (112, 911, 999, 998, 997, 996, 000, also behind any dialling prefixes: `+`, `00`, `971` or a trunk `0`, however many, as in `+00971999` or `+9710999`), whoever asks: "Test calls can't ring emergency numbers."

Rules: one test at a time per organisation, at most 5 an hour, the ring time is the organisation's agent ring time (25 s by default), a number is `+` and 2 to 20 digits, and every test is audited with the number dialled (`test_call.requested`) and again with how it ended (`test_call.finished`: finished, no answer or failed, with the reason). A test stuck for 10 minutes is closed ("No answer", "Couldn't place the call …", never "Ringing" for ever). The card shows Ringing, Answered, Talking to the receptionist, Finished. The call appears in Call logs with a **Test** badge (and `yes` in the CSV export's `test_call` column); it isn't counted as usage, on the dashboard or by the Gemini outage check, adds nothing to Messages to return or Couldn't answer, and its summary email always goes out with the subject starting "[Test call]", which also proves email delivery.

### The AI notice

Every call opens with a short recorded notice: "Hello, you're through to Sarah, the AI assistant at Acme. This call is transcribed." (without the name when no receptionist name is set). It can't be switched off. Admins can reword it in Settings → AI notice (one line, up to 240 characters, only `{receptionist_name}` and `{organisation}`, it must say AI and say the call is transcribed or recorded), listen to it, and reset it.

The backend records it in the organisation's voice into `AI_NOTICE_DIR` (default `data/ai-notice`; a relative path is from the Keevah folder, so the backend and the telephony service see the same folder wherever each is started). The telephony service plays it as the first audio of each call while the live model connects, and the caller talking can't cut it short. Both processes need the folder: the backend writes it, the telephony service reads it.

If the recording is missing or unreadable, that call still opens with the notice: the AI is told to say it as its first words, word for word, and a warning is logged. System health shows "AI notice audio missing for <organisation>" until it is remade (at start-up, then hourly, and whenever the wording, name, organisation name, voice or live model changes).

### Frustrated callers

Keeva notices when a caller is frustrated or stuck: they ask for a person, repeat themselves, say they're unhappy, sound upset, or she couldn't help them twice. She flags the call and offers to put them through to a person, or takes an urgent message. Settings → Voice and greeting → **Notice frustrated callers** (on by default) also lets her **put them through automatically**: to the right department if she knows it, otherwise the fallback extension.

Keevah checks the transcript as well, for a caller asking for a real person, the same request said twice, and Keeva saying twice she doesn't have the information. A raised voice isn't measured (phone lines even out the volume); Keeva hears the tone herself.

A flagged call shows **Needs attention**, with the reason, on the dashboard's Live calls, so a receptionist can take it. Call logs marks it too, with a filter for those calls.

### Waiting audio

What callers hear while they wait for someone: during a warm transfer, while a call is sent to the fallback, while a receptionist's own phone rings to take it, and while the extension rings after a cold transfer, after the caller presses 0, or after a problem sends the call to the fallback. Set in Settings → Receptionist → Waiting audio, by anyone with "Edit reception settings":

- **Hold tone** (the default), **built-in music** (Calm piano, Soft acoustic, Light corporate, Ambient: generated by Keevah itself for phone lines, so there's nothing to license), **your own audio**, or **silence** (not recommended: callers may think they've been cut off).
- **Uploads:** MP3, WAV, M4A or OGG, up to 20 MB and 10 minutes (a recorded message up to a minute), with "I have the rights to use this audio on calls" ticked (recorded with the upload and in the audit log). Each file is checked by its content and converted for phone lines: one channel at 8 kHz, the volume evened out, the silence at either end trimmed, and music made into a seamless loop. Only the converted audio is kept, in `WAITING_AUDIO_DIR/<organisation id>/`. WAV needs nothing extra; MP3, M4A and OGG need `ffmpeg` on the server (the installer adds it). Without it those uploads are refused with "This server can't convert MP3 files yet: install ffmpeg, or upload a WAV."
- **Waiting messages:** played between the music every 15 to 300 seconds, taking turns. A typed one is spoken in the receptionist's voice, recorded like the AI notice (into `AI_NOTICE_DIR`) and recorded again when its words or the voice change; until it's ready it's left out of calls.
- **Per department:** on the Departments page each department can play its own waiting audio, with or without the messages.
- **On the line:** music sits at about the hold tone's level, well below speech, loops without a seam and fades out over 200 ms when the call is answered or the receptionist comes back. If an upload is missing or can't be read, the caller hears the hold tone and System health → Waiting audio names the organisation.
- **Test call:** rings an extension through the organisation's line and plays the saved waiting audio (the organisation's or a department's) for about 45 seconds, or until the first message has played, then hangs up. It counts towards the test call limits (one at a time, five an hour).
- **Transfers Asterisk handles** (cold transfers, press 0, the fallback after a problem; #30): once the caller is handed to Asterisk, Asterisk plays the waiting audio. With `ASTERISK_CONFIG_DIR` set (the installer sets it), Keevah writes each organisation's waiting audio, and each department's own, as an Asterisk music on hold class: a phone-ready file in `ASTERISK_CONFIG_DIR/moh/<class>/wait.sln` with the waiting messages mixed in at the set interval, and the class in `ASTERISK_CONFIG_DIR/musiconhold.conf`. Classes are named `keevah-<organisation id>` and `keevah-<organisation id>-<department>-<code>`. They're written again at start-up, when the waiting audio or departments are saved, and once a typed message is recorded; a new class makes Asterisk reload its music on hold, without a restart. Before each transfer the telephony service sets `AI_MOH_CLASS` on the caller's channel, and `[ai-transfer]` dials with `m(${AI_MOH_CLASS})`. **Silence** with no messages rings instead. **Staff dialling out** to an outside number always hear ringing, like any outgoing call. If an upload can't be read, the hold tone is written instead; if the file can't be written at all, System health → Waiting audio names the organisation.

### Spam and robocall blocking

Settings → **Blocked numbers** keeps an organisation's blocklist and allow list (#35). Owners, Admins, Managers and
Receptionists can use it (the **Block callers** permission).

- **Block a number or a prefix** there, or press **Block this number** on a call in Call logs. Calls flagged as likely
  spam also have a **Block** button in the list. Numbers are matched however the phone system writes them, so
  `+44 7700 900123`, `0044 7700 900123` and `447700900123` are the same number, and `050 123 4567` matches
  `+971 50 123 4567`. A prefix matches the start of the number (`+234` blocks every Nigerian number).
- **Never blocked:** staff extensions on the staff list, contacts an admin added or staff dialled, and numbers on the
  allow list. A contact saved **From a call** can still be blocked, and a blocked number is never saved as a contact.
  A blocked call sends no webhooks.
- **What blocked callers get** (Owners and Admins): **hang up** (the default), **a short message** in the
  receptionist's voice (recorded once, like the AI notice; until it is recorded the caller is hung up on), or the
  **fallback extension**. The telephony service asks the backend about each call before the AI starts, so a blocked
  caller never reaches Gemini. If the backend can't answer within 2 seconds, the call goes ahead as normal.
- **Likely spam:** a call is flagged when the caller said nothing on a call of 10 seconds or more, when one number has
  made three calls under 15 seconds in a day, or when one number has called five times in an hour. Staff, contacts and
  allowed numbers are never flagged. **Block likely spam automatically** (off by default) blocks a number for the last
  two.
- **Blocked calls** show as "Blocked" in Call logs and on Usage, and never count as calls, minutes, AI cost or on the
  dashboard.
- Super admins also have Settings → Platform → **Blocked numbers** for numbers blocked for every organisation.
- The audit log records each block, unblock, auto-block and change to what blocked callers get.

### Caller data requests

Settings → Privacy → **Caller data requests** (#37) is for when a caller asks what Keevah holds about them, or asks for
it to be deleted. Owners and Admins can use it (the **Handle caller data requests** permission); a department-limited
person can't, since one caller's calls span every department. *This is not legal advice: check how you handle these
requests with your own adviser.*

- **Find a caller** by phone number, written any way (numbers merged into the same contact are found too), or by name
  to see which numbers gave it. The page lists their calls (date, outcome, department, and whether there's a
  transcript, summary or message), appointments, contacts, block list entries, webhook deliveries about them and calls
  not saved yet.
- **Download (JSON)**: their calls with summaries, messages and transcripts, their appointments and their contacts.
- **Erase**, after typing the number again: their calls with transcripts, summaries and messages, Keevah's record of
  their appointments, contacts saved from their calls, webhook deliveries about them and their unsaved call records.
  Contacts your staff added and the block lists stay (shown as Kept, to remove by hand). Appointment events stay in
  your Google or Outlook calendar: delete them there. Older audit lines that named the number keep what happened, with the
  number blanked. Dashboard and usage numbers don't change. Emails already sent, what other systems received, and
  earlier backups aren't reachable from here.
- **Don't record or transcribe this number**: its calls keep only when they were and how they ended, and it's never
  saved as a contact. Only a keyed hash of the number is stored.
- Every search, download, erase and change is in the audit log with a request id, who and when, and counts, never the
  number or name: only a keyed reference, so requests about the same caller can be matched up. Details in
  [docs/admin-and-settings.md](docs/admin-and-settings.md#caller-data-requests-issue-37).

### Usage and AI cost

Settings → Organisation → **Usage** shows an organisation's calls and call minutes month by month, from the month the organisation joined (or its first calls, if earlier), up to 12 months. A call counts in the month of the organisation's own calendar, and its minutes are rounded up to the whole minute. The figures come from the hourly tally, so they don't shrink when data retention deletes old calls, and test calls are never counted.

Super admins also have Settings → Platform → **AI cost**: pick a month for one row per organisation (calls, minutes, estimated cost), totals, and a CSV download (audited). The cost is minutes times the rate per minute plus calls times the rate per call, using the rates in force that month; rates and currency are entered on that page, apply from the month they are saved, and never rewrite earlier months. "The month they are saved" is the month in the latest time zone (UTC+14), which is also the month the page opens on: a rate saved at 21:00 UTC on 31 October starts in November, because October has already ended for organisations east of UTC. It is an estimate, not a bill, and admins never see cost.

### Inviting people

Settings → Members → Invite sends an email (when an email server and `PUBLIC_BASE_URL` are both set) with the role and access chosen there; the invite is a pending membership until it's accepted. The link opens an accept page that shows the organisation first: a new person chooses a password there, and someone who already has a Keevah account just joins, keeping their password (their email says "You've been added to …"). The link works once and lasts 72 hours, and its token sits after `#` so it never reaches a server log. Each organisation's link is its own, so someone can hold invites from two organisations at once; resending replaces only that organisation's link, and waits a minute between sends. Accepting joins the invited account only, whoever is signed in on that computer. A new person's password follows the password rules, signs them out everywhere and is audited. Until they join, the Members list shows "Invited" (or "Invite failed" when the email couldn't be sent). Changing the person's email, or a super admin switching their login off, withdraws their links ("Invite failed"), so a new one can be sent. Without invites, an Owner or Admin can still add a new person with a password; a super admin can also add an existing account directly. Removing a pending invite also removes the account it created, unless that account belongs to another organisation.

### Clear history and Remove organisation

Both are in the **Danger zone** at the foot of an organisation's Data retention page, for super admins only (the API refuses anyone else). Each asks for the organisation's name to be typed exactly, can't be undone, and leaves one line in the audit log (`tenant.history_cleared`, `tenant.removed`).

| | Clear history | Remove organisation |
|---|---|---|
| Erases | calls with their transcripts, messages to return, Couldn't answer questions, usage figures, test calls, unsaved call records | all of that, and the organisation itself: settings, users (with their sessions and two-step sign-in), knowledge and its files, incidents, its notice recording (unless another organisation uses the very same one) |
| Keeps | settings, users, knowledge, incidents, the audit log | the audit log, with the details of the organisation's earlier lines blanked (what happened, who did it, when and to what stay), and platform-wide settings |
| When | any time | only once the organisation is switched off |

- Clear history also un-ticks the setup checklist's "Test call completed".
- There is no restore. Earlier nightly backups keep a copy until the last `BACKUP_KEEP` backups (14 by default) have been replaced by newer ones.
- Remove organisation's own audit line (`tenant.removed`) keeps its details: the name, the id and what was erased.
- An organisation's number is never given to a new organisation.
- Removing a large organisation holds SQLite's write lock while its rows go, so calls can't be saved for that moment: do it outside busy hours.
- A call record that arrives late for a removed organisation can't be saved. It stays in `logs/failed_ingest/` and keeps the System page's "Unsaved call records" warning until you delete the file by hand.

## Running the tests

```bash
pip install -r requirements-dev.txt
pytest -q                                # backend + telephony
cd frontend && npm ci && npm test        # dashboard
```

The suite covers authentication and session revocation, CSRF, rate limits, RBAC and tenant isolation, encryption at rest, the API, the audit log and lockout, opening hours and time zones, data retention, serving the dashboard (and keeping unknown API paths JSON 404s), and SSE. The dashboard tests cover the API client (CSRF, one shared session refresh, timeouts, field errors), route guards, every page against a mocked API, and colour contrast. On the telephony side it covers the AudioSocket and FastAGI protocols, resampling, the Gemini bridge (against the SDK's real message types), the full call session (pacing, barge-in, every tool, warm transfer, fallbacks, dead-lettering) and the AMI client (against a fake AMI server).

Before a release, `KEEVAH_EVAL_KEY=<a Gemini key> python scripts/guide_eval.py` asks Ask for help 25 typical questions against the real model and prints each answer with its sources, for a person to read. It isn't part of the suite: it needs the key, which it takes only from that variable.

## Troubleshooting

| Symptom | Check |
|---|---|
| Caller hears ringing, then the fallback extension | Is the telephony service running? Look for `FastAGI registration failed` or `No telephony config` in `logs/telephony.log`. Does `TENANT_ID` in the dialplan match an active organisation? |
| Call connects but there's silence | `GEMINI_LIVE_MODEL` must be a Live model your key can use. Look for `could not start the Gemini session` in the log. |
| Every warm transfer counts as no answer, and the AI offers a message | Is `[keevah-consult]` in `extensions.conf`, and was `dialplan reload` run? Without it no warm transfer can be put through. Then the local AMI credentials (`ASTERISK_AMI_*`) and `manager.conf` `write = call,originate,system,reporting`. Check that the AGI line passes `${TENANT_TRUNK}` and that the department's extension exists on the PBX. |
| The AI takes a message instead of transferring | Check the organisation's opening hours and time zone in Settings → Opening hours: outside opening hours the receptionist doesn't transfer. |
| Cold transfers hang up after 30 seconds of ringing | `[ai-transfer]` in `extensions.conf` is the old one. Copy the new `[ai-transfer]` from the example (it dials with no limit when `AI_TRANSFER_COLD=1`). |
| A colleague is asked, says yes, and the caller is back with the receptionist | The bridge didn't happen within 10 seconds: check `[keevah-consult]` against the example. |
| Someone is rung into a meeting, answers, and hears nothing (Keevah says they didn't answer) | Is `[keevah-meeting]` in `extensions.conf`, and was `dialplan reload` run? Compare it with the example. The telephony log warns when the leg never reached it. |
| A meeting starts but Keevah can't tell who is in the room | The manager user needs `reporting` in `write` in `manager.conf` (`write = call,originate,system,reporting`), then `asterisk -rx "manager reload"`. The telephony log says so once. Also check that `asterisk -rx "module show like confbridge"` lists `app_confbridge.so` as Running. |
| Pressing 0 does nothing | The trunk must send DTMF as RFC 4733 (RTP events), not SIP INFO or in-band audio, so AudioSocket receives it. |
| Calls are cut off when the telephony service restarts | Update the `[from-<tenant>]` contexts from `extensions.conf.example` (see *Connecting a PBX*). |
| Call-summary emails don't arrive | The dashboard's "Things to look at" list (under Server status), System health's "Call summary emails (24 h)" check and the audit log ("Couldn't email a call summary") say why. Check Settings → Email server and send yourself a test. Once it's fixed, open the call in Call logs and press **Resend summary email** (admins and super admins): it goes to the organisation's recipient whatever the email trigger says, says why if it can't, and is audited as "Sent a call summary again" (at most 10 a minute). |
| "Forgot password?" isn't on the sign-in page | It needs an email server: set one in Settings → Email server. |
| Codes from the authenticator app are refused | The server's clock must be right (codes change every 30 seconds): keep NTP running. The phone's clock matters too. |
| "Test connection" fails | AMI is enabled on the PBX and the AI server's IP is allowed. The port is often 7777 on UCM and 5038 on Yeastar. |
| A test call says "Asterisk has no trunk called …" or "The phone system sends this trunk's calls to …, not …" | The organisation's trunk and route names (Settings → Phone system, super admins) must match Keevah's own Asterisk: the trunk is its PJSIP endpoint in `pjsip.conf`, and that endpoint's `context` must be the route. See *Test calls*. |
| A test call says "wouldn't show the trunk's settings" | The local manager user needs `write = call,originate,system,reporting` in `manager.conf` (not `system` under `read`); re-run the installer, or edit it and run `asterisk -rx "manager reload"`. |
| A test call rings, then "The call didn't go through" or never reaches the receptionist | The route must match extension `0` (`exten => _X!,1,…`, as the example does). To reach a mobile or landline, the AI extension needs an outbound route on the PBX; without one only internal extensions can be tested. |
| A test call ends "This line is set up for another organisation." | The route sent the call to a different organisation's receptionist: fix the route's `TENANT_ID`, or the wiring names. |
| System health says "AI notice audio missing for …" | The recording is remade in the background (at start-up, then every hour, and when the wording, name, voice or model changes). Until then each call has the AI say the notice. If it stays, check `AI_NOTICE_DIR` is writable by the backend and readable by the telephony service, and that Gemini is reachable. |
| Alerts or invites never arrive | They need an email server (Settings → Email server); invite links also need `PUBLIC_BASE_URL`. An outage of the email server itself can't be emailed: it shows on the System page and in the recovery email. |
| System page: "Backups aren't set up", "Backup failed" or "No backup in 26 hours" | `BACKUP_DIR` and `BACKUP_AGE_RECIPIENT` in `.env` (then restart). The folder must already exist and be writable by the service user: an unmounted NAS fails loudly rather than filling the local disk. The System page's Backups card says why the last run failed. |
| No backups, checks or alerts, and the backend log says `Scheduler: can't open the lock file …` or `another process runs the jobs` | The lock file (`SCHEDULER_LOCK_FILE`) can't be opened by the service user, or another backend process holds it. Run one backend worker, and make the file's folder writable. |
| Dashboard shows "Reconnecting…" behind Nginx | The `/api/events/` block needs `proxy_buffering off`. |

## Known limitations

- The telephony path is verified with protocol-level tests and fakes. It has **not** yet been exercised against physical Grandstream hardware or in this repository's CI. The warm-transfer consult leg has now been run against a real Yeastar PBX and a live Gemini Live session, which surfaced and fixed a real bug: Asterisk's `AudioSocket()` was silently ending the colleague's leg after about two seconds of intentional silence (while Keeva waits for them to speak), well inside both the colleague's first-speech window and a normal Gemini round trip. Do a staged test call before go-live.
- Session resumption was checked against the live Gemini model by dropping a connection mid-call. Gemini's own 10-minute cut-off and its busy (429/503) answers were not reproduced live. Press 0, the crash fallback and ringback while connecting follow Asterisk 20's documentation and source, but haven't been tried on a real Asterisk yet.
- Knowledge base: scanned or image-only PDFs aren't read (there is no OCR). A document whose first reading is interrupted by a restart stays "Reading…"; remove it and upload it again. Re-reading a URL link is manual (**Update**). Answers come only in the receptionist's language: the knowledge base is not translated.
- Single server: SQLite and an in-memory live-call registry mean one backend worker. Moving to PostgreSQL is a `DATABASE_URL` change; scaling out live state would need a shared pub/sub such as Redis.
- Times are stored in UTC and shown in the organisation's time zone (super admins, who see every organisation, get UTC). The date format is fixed: day month year, 24-hour clock.
