# Roadmap

Where Keevah is today, the technology gaps between that and a product we can sell to many clients, and the order
we plan to close them. It is a plan, not a promise: dates move when the trial or a client teaches us something.

Last reviewed: 2026-11-07, at v1.10.0.

![Keevah roadmap: shipped in v1.10, then the live trial, Q1 to Q4 2027](docs/roadmap.svg)

## In short

**Keevah today** answers a business's calls on its existing Grandstream or Yeastar phone system, puts callers
through to the right person or takes a message, and keeps an encrypted transcript and summary of every call, all run
from one dashboard for many client organisations.

**Coming next**, in order:

| When | Theme | What it adds |
|---|---|---|
| Now – Dec 2026 | **Live trial** | Two weeks beside the current receptionist; tune answers from real calls; call timing and a backup schedule in Settings. |
| Q1 2027 | **Ready to sell** | Visitor sign-in with Emirates ID scanning, an Arabic-speaking receptionist, webhooks, PostgreSQL and monitoring, restore from the dashboard. |
| Q2 2027 | **Keevah Cloud** | Keevah Edge on each client's site, managed from one cloud app; licence keys; Keevah calls a visitor's host. |
| Q3 2027 | **Grow** | Billing, calendar booking, call recordings, a ready-made Edge VM image. |
| Q4 2027 | **Scale** | A second AI provider, 3CX and FreePBX, simulated test calls on every release, a multi-server cloud app. |

---

## Where we are (v1.10.0)

What already ships, grouped by area. The [CHANGELOG](CHANGELOG.md) has the detail.

| Area | What Keevah does today |
|---|---|
| **Answering calls** | Gemini Live answers on the client's own Grandstream UCM or Yeastar PBX through Asterisk (FastAGI + AudioSocket). Greets, collects name, company, reason and reference number, then cold or warm transfers, or takes a message. Opening hours, out-of-hours notice, AI disclosure notice, silent-caller handling, noise handling. |
| **Knowledge** | Per-organisation notes, documents (PDF, Word) and crawled web pages; the receptionist searches them during a call. "Ask Keevah" to test answers, and a list of questions it couldn't answer. |
| **Staff and routing** | Departments with a fallback extension, staff directory, staff PINs, dial-out contacts, staff calls and consult transfers. |
| **Call records** | Encrypted transcripts, AI summary, action items, how the call ended. Call logs with filters, CSV export, summary emails (resend, email to a member). |
| **Dashboard** | Overview with live calls (SSE), headline numbers, outcomes, busiest times, by department / person / organisation, messages to return. Group view across organisations. |
| **Multi-tenant admin** | Organisations, roles (super admin, admin, viewer), invites, Settings as a page per job, settings search, setup checklist with a test call. |
| **Security** | Two-step sign-in (TOTP, recovery codes), lockout policy, CSRF, rate limiting, strict CSP, security headers, Fernet-encrypted secrets and transcripts, audit log, data retention and organisation erasure. |
| **Operations** | One-command Ubuntu installer (HTTPS, firewall, Asterisk wiring), updates from the dashboard (private GitHub releases), nightly age-encrypted backups and restore, outage alerts, health checks, AI usage and cost, PyInstaller packages. |
| **Quality** | Backend pytest suite and frontend Vitest suite on every pull request; colour contrast tested in both themes. |

---

## Technology gaps

Each gap names what's missing, why it matters for selling Keevah, and what we'd build. Ordered by priority.

### P0: needed before a second paying client

**1. Real database migrations and PostgreSQL**
- *Today:* SQLite by default, with schema changes written by hand as `ALTER TABLE` statements in
  `backend/database.py`. A server database URL works in theory but isn't tested in CI.
- *Why it matters:* every new column is a risk on an upgrade, there's no way to roll a migration back, and the
  cloud app (gap 2) will need a server database.
- *Build:* Alembic with a baseline migration taken from today's models; retire the hand-written `ALTER TABLE`s;
  run the test suite against PostgreSQL as well as SQLite in CI.

**2. Cloud control plane for Keevah Edge**
- *Today:* one installation serves many organisations from one server. There's no link between installations.
- *Why it matters:* the planned model is an on-prem **Keevah Edge** (Keevah + Asterisk) per client, managed from a
  central cloud app. Without it, every client is a separate server to sign in to, update and watch.
- *Build:*
  - Edge registration: an enrolment code from the cloud, then a per-Edge identity (mutual TLS or a signed token).
  - Outbound-only connection from Edge to cloud (Edge sits behind the client's firewall): heartbeat, version,
    health checks, call counts.
  - Settings sync: the cloud holds each organisation's settings and pushes changes; Edge keeps working on its
    last-known settings when the link is down.
  - Fleet view in the cloud: every Edge, its health, version and last seen; staged updates (one Edge first, then
    the rest).
  - Decide what leaves the client's site. Transcripts and recordings stay on Edge by default; only counts,
    health and settings travel.

**3. Licensing and billing**
- *Today:* AI usage and cost are measured per organisation, but nothing turns that into a licence or an invoice.
- *Why it matters:* this is what makes Keevah a product rather than an internal tool.
- *Build:* signed licence keys that Edge checks (with a grace period offline), plans with call or minute
  allowances, and a billing provider (such as Stripe) in the cloud app fed by the usage figures Keevah already keeps.

**4. Observability**
- *Today:* the System page, outage alerts and logs on disk. No metrics endpoint, tracing or central error reporting.
- *Why it matters:* with several Edges, problems have to be seen before a client calls to report them.
- *Build:* OpenTelemetry traces across the call path (AudioSocket → Gemini → transfer → ingest); a Prometheus
  `/metrics` endpoint (active calls, Gemini latency, transfer outcomes, failed ingests); error reporting (Sentry or
  self-hosted GlitchTip); Edge ships these summaries to the cloud over the link from gap 2.

### P1: makes Keevah worth more to each client

**5. Language: Arabic and per-organisation language**
- *Today:* the receptionist speaks English and switches only when the caller clearly speaks another language. The
  dashboard is English only.
- *Why it matters:* clients in the UAE and the wider Gulf expect Arabic on the phone, and some staff will want an
  Arabic dashboard.
- *Build:* a per-organisation primary language and allowed languages for the receptionist (greeting, notices,
  prompts); summaries in the organisation's language; then dashboard i18n with right-to-left layout.

**6. Integrations: webhooks first, then CRM and calendars**
- *Today:* call results leave Keevah only by email and CSV.
- *Why it matters:* clients want the call in their own systems, and booking is the most-requested receptionist job.
- *Build:* signed outbound webhooks (call ended, message taken, transfer failed) with retries and a delivery log;
  then connectors for a CRM or helpdesk; then calendar availability and booking (Google Calendar, Microsoft 365);
  SMS or WhatsApp follow-up to the caller.

**7. Visitor management with Emirates ID scanning**
- *Today:* Keevah handles callers only; visitors at the front desk are logged on paper or not at all.
- *Why it matters:* the same front desk Keevah supports also signs visitors in, and in the UAE that means taking
  Emirates ID details. One product for calls and visitors is a stronger offer.
- *Build (design agreed, spec to follow):*
  - **v1:** a Visitors page. The receptionist scans the back of the Emirates ID with a webcam, phone camera or
    upload; Keevah reads the machine-readable zone on the server (RapidOCR) and checks its check digits, with an
    optional Gemini fallback an admin switches on. Name, nationality, ID expiry, host and reason are logged. The ID
    number and images are encrypted, the number shown masked, reveals audited, and everything deleted with the
    organisation's retention period. The host is told by email or on the dashboard.
  - **v2:** Keevah rings the host's extension and announces the visitor, and repeat visitors are recognised.

**8. Move remaining fixed values into Settings**
- *Today:* agent ring time (25 s), maximum call length (30 min), silent-caller timings, password rules and session
  lengths are fixed in code or `.env` (see PRODUCT.md).
- *Build:* per-organisation call timing and platform security settings, with safe limits, following the
  "operator never needs a terminal" principle.

**9. Backups: a schedule in Settings and restore from the dashboard**
- *Today:* one backup a night at `BACKUP_TIME` (02:30), keeping `BACKUP_KEEP` (14) copies, both fixed in `.env`.
  Restoring means a terminal on the server: stop the backend and telephony, then run `scripts/restore_backup.py`.
- *Why it matters:* a client's IT person should be able to choose when backups run and put one back without SSH,
  and a restore is the moment nobody wants to be reading a script's help text.
- *Build:*
  - **Schedule:** on the System page's Backups section, a super admin sets the time, how often (daily, or chosen
    weekdays), how many copies to keep and the backup folder, with safe limits; the next run is shown in the
    server's time zone. `.env` values become the defaults.
  - **Restore:** pick a backup from the list (or upload one), paste the private key in the browser, where it's held
    in memory for the decryption only and never stored, and Keevah checks the whole archive first (manifest, every
    file's sha256, database integrity) and shows what will be replaced. On confirmation with the super admin's
    password, a helper outside the backend stops the services, swaps the files in (keeping each as
    `.before-restore-<time>`), starts Keevah again and reports how it went; if Keevah doesn't come back healthy,
    the files from before are put back. Every restore is audited.
  - A test restore that only checks a backup, changing nothing, so clients can prove their backups work.

**10. Call recordings**
- *Today:* encrypted transcripts, not audio.
- *Build:* optional, encrypted per-call audio, off by default, with consent notice wording, retention and role
  access to match transcripts.

### P2: reach and resilience

**11. AI provider abstraction**
- *Today:* Gemini Live only, so an outage or price change at Google affects every call.
- *Build:* a provider interface in `telephony/` for the live voice model and for summaries; a second provider
  (such as OpenAI Realtime) as fallback; the System page chooses per organisation.

**12. More phone systems**
- *Today:* Grandstream UCM and Yeastar S-Series.
- *Build:* 3CX and FreePBX/Issabel guides and AMI or API wiring; a SIP-trunk mode for clients with no PBX.

**13. Containers and the Edge appliance**
- *Today:* the Ubuntu installer and PyInstaller packages.
- *Build:* Docker images for backend and telephony, a Compose file for Edge, and a ready-made VM image (Hyper-V,
  VMware, Proxmox) so a client's IT can stand up Edge without SSH.

**14. Scaling beyond one process**
- *Today:* rate limits, live-call state and the scheduler live in one process's memory.
- *Build:* Redis (or PostgreSQL) for rate limits, live calls and SSE fan-out; a single scheduler leader. Needed
  for the cloud app, not for a single Edge.

**15. Call quality testing**
- *Today:* unit tests and manual test calls.
- *Build:* scripted caller simulations (recorded audio in, expected transfer or message out) run against each
  release; load tests for concurrent calls per Edge; a scorecard of answer quality from real calls the client flags.

---

## Timeline

| When | Milestone | Gaps |
|---|---|---|
| **Now – Dec 2026** | Internal trial: two weeks beside the current receptionist. Collect what callers ask and what Keevah couldn't answer. | Fix what the trial finds; 8, 9 (schedule) |
| **Q1 2027** | Ready to sell: Alembic + PostgreSQL, observability, webhooks, Arabic receptionist, visitor sign-in v1, restore from the dashboard. | 1, 4, 5, 6 (webhooks), 7 (v1), 9 (restore) |
| **Q2 2027** | Keevah Cloud v1: Edge enrolment, heartbeat, settings sync, fleet view, licence keys; Keevah calls the host. | 2, 3, 7 (v2) |
| **Q3 2027** | Billing live, calendar booking, recordings, Docker and the Edge VM image. | 3, 6, 10, 13 |
| **Q4 2027** | Second AI provider, 3CX and FreePBX, call simulations in CI, scaling the cloud app. | 11, 12, 14, 15 |

## How to change this page

Edit it in a `docs/…` pull request like any other change. When a gap is closed, move it into "Where we are" and
add the release to the CHANGELOG.
