# Commercial launch pack: what Keevah needs to be sold and run as a business

**Status:** direction agreed with the user on 2026-10-26 after a review of the whole dashboard (`/feature-dev`). The user chose four projects in this order: (1) this launch pack, (2) a daily-use dashboard (messages inbox with owners and alerts, live updates, transcript search, weekly reports), (3) WhatsApp (caller confirmations, staff alerts), (4) booking and integrations (calendar booking, webhooks and API keys, CRM links). For this pack the user chose the "cleaner structure" architecture over a minimal-change one, because projects 2–4 reuse its foundations. Blueprints: `blueprint-clean.md` (chosen) and `blueprint-minimal.md` in the session scratchpad; this document records the decisions so a builder can plan without them.

Context the user gave: the operator sells **directly** to businesses (no resellers or white-label); callers are **English only for now** (Arabic is a later project); **pricing isn't decided**, so usage is tracked and reported, with no plans or invoicing yet.

## Intent

Keevah answers calls well and is well administered and secured, but the operator can't yet run it as a business. They can't see what each organisation uses or costs. Callers aren't told they're talking to an AI. Summary emails carry whole transcripts. Nothing is backed up automatically, and nobody is told when something breaks. And every new organisation needs hand-holding to set up. This pack fixes those so the operator can sign customers with confidence, and lays the small foundations (a scheduler, an alert sender, an incident history) that the next three projects build on.

## Goals

1. **Usage tracking.** Each organisation's admins see their calls and call minutes per month. Only the super admin sees AI cost: a per-organisation table for a chosen month, with CSV, from rates the super admin sets.
2. **AI notice.** Every call opens with a short notice that the caller is speaking with an AI and that the call is transcribed. It is always on: admins can edit the wording but can't turn it off.
3. **Transcript-free summary emails by default.** Per organisation, the transcript in summary emails becomes optional and off.
4. **Automatic backups.** Encrypted nightly backups to a folder on the server (it can be a mounted NAS), keeping a set number. The design lets S3-compatible off-site storage be added later without redesign. There is a documented, tested restore.
5. **Outage alerts.** The super admins are emailed when something breaks and when it recovers, without alert storms.
6. **Setup checklist with a test call.** Each organisation has a checklist of what's set up and what's missing. A test call makes Keevah ring a number or extension the admin enters, through the organisation's own phone system, so they hear exactly what a caller hears.
7. **Invite users by email.** An admin enters an email and role, and the person sets their own password from a link. Admin-set passwords stay as a fallback.

## Non-goals (this pack)

- Plans, quotas, invoicing, payment providers.
- The S3/off-site backup target itself (only its interface).
- WhatsApp or any channel other than email.
- Arabic or any language setting.
- Per-user alert preferences, and showing incidents on the dashboard (project 2).
- Self-serve organisation sign-up, and phone-number provisioning.
- Custom roles; SSO.

## Anti-goals

- A test call must never count as usage, appear in "Messages to return" or the dashboard's numbers, or add to "Couldn't answer".
- A test call must never reach another organisation's receptionist. If the route is wrong, the test says so.
- The AI notice must never be skipped, paraphrased or cut short by the caller talking over it, and no admin can switch it off.
- Never an alert storm: a flapping check sends at most one "down" and one "recovered" message.
- The private key that decrypts backups is never stored on the server (it may be entered for a restore and held in memory only).
- No web user can choose a folder on the server that Keevah writes to. Backup locations are deployment settings.

## Who sees what

| | Super admin | Admin (own organisation) | Viewer |
|---|:-:|:-:|:-:|
| Usage: calls and minutes per month | any organisation | ✓ | |
| AI cost: rates, per-organisation cost table, CSV | ✓ | | |
| AI notice wording: edit, listen, reset | any | ✓ | |
| Transcript-in-email setting | any | ✓ | |
| Setup page and dashboard banner | any | ✓ | |
| Place a test call | any | ✓ | |
| Phone-system wiring fields (trunk, route) | ✓ | | |
| Backups: status, "Back up now" | ✓ | | |
| Alerts: open and recent incidents, "Send test alert" | ✓ | | |
| Invite users by email, resend | any role | own organisation, roles they may already create | |

Enforced in the API, never only hidden in the page. Audited events (details never include passwords, tokens, transcripts or file contents):
- `usage.exported`, `ai_cost_rates.changed`
- `tenant.ai_notice_changed`, `tenant.email_transcript_changed`, `tenant.wiring_changed`
- `test_call.requested` (with the number dialled), `test_call.finished`
- `backup.run_requested`, `backup.failed`
- `alert.test_sent`
- `user.invited`, `user.invite_resent`, `user.invite_accepted`, `user.invite_failed`

## The foundations

- **Scheduler** (`backend/services/scheduler.py`). One in-process scheduler for periodic jobs. It replaces today's bare retention-purge task (`backend/main.py:38`). Jobs run every N seconds or daily at a set time. A daily job remembers its last run, so after downtime it catches up once and never runs twice. One job's error never stops another. A lock file makes sure only one process runs jobs, even if someone starts a second worker. Used now by retention, backups, alert checks and test-call clean-up; later by digests, WhatsApp retries and webhook retries.
- **Alert sender** (`backend/services/notifications/`). A small channel interface (`send(recipient, notice)`), with email as the only channel now, plus `notify_operators(notice)` for all active super admins. WhatsApp plugs in later as a second channel.
- **Incident history** (`incidents` table): what broke, for which organisation if any, when it opened and closed, and whether "down" and "recovered" were sent. The System page shows it now; the daily-use dashboard reuses it later.
- **Public address** setting (`PUBLIC_BASE_URL` in `.env`), for invite links and "View in Keevah" links in emails now, and for webhooks and calendar callbacks later.

## 1. Usage

- **What counts.** A call's minutes are its duration rounded **up** to the whole minute (the telecoms norm); *(my call)*. Exact seconds are kept too. Usage is recorded in the hourly call tally (`call_tallies`). That tally survives data retention (`backend/services/retention.py` deletes only call records and transcripts), so a month's usage never shrinks when old calls are purged. A new rounded-minutes column with a one-off backfill keeps per-call rounding, which can't be rebuilt after calls are purged. Test calls are never tallied.
- **AI cost estimate** = minutes × the per-minute rate + calls × the per-call rate (for the summary), using the rates **in force for that month**. The super admin sets the rates and their currency (default USD) on the usage page; changing them starts a new period from the current month and never rewrites earlier months. The page says it's an estimate.
- **Admins: Settings → Organisation → Usage.** This month so far, and the last 12 months: month, calls, minutes. No cost.
- **Super admin: Settings → Platform → Usage & AI cost.** Month picker. One row per organisation: calls, minutes, estimated cost. Totals, CSV download (formula-safe, like the call-log export), and the rates form.

## 2. AI notice

- **Wording.** Per organisation. Empty means the default: `Hello, you're through to {receptionist_name}, {organisation}'s AI assistant. This call is transcribed.` When there's no receptionist name: `Hello, you're through to {organisation}'s AI assistant. This call is transcribed.` *(My call on the exact words.)* Admins edit it in Settings → Reception settings → AI receptionist, with **Listen** and **Reset to default**. Rules (rejected with a plain message otherwise): one line, at most 240 characters, only the `{receptionist_name}` and `{organisation}` placeholders, must contain "AI", and must mention that the call is transcribed or recorded (contains "transcri" or "record"). There is no off switch.
- **How it's heard.** The notice is pre-recorded in the organisation's chosen voice using the speech path the warm-transfer whisper already uses. It is cached on disk per (wording, voice, model) and re-recorded in the background when any of those change. On a call the telephony service plays it as the first audio, immediately, **while** the live model connects. The model's own greeting follows, so there's no extra wait beyond the notice itself. The caller talking can't cut it short (it sits outside the barge-in clear). It appears at the top of the transcript.
- **The live model** is told the notice has been played: greet briefly and don't repeat it.
- **If the recording isn't available** (a render failure), that call falls back to instructing the live model to say the notice first, word for word, and logs a warning. System health shows "AI notice audio missing for <organisation>".
- This touches `telephony/call_session.py` and `telephony/gemini_audio_bridge.py`. It is built **after** the knowledge-base fix pass has landed, which is changing those files now.

## 3. Transcript in summary emails

- A per-organisation setting: "Include the transcript in summary emails". It is off by default **for every organisation, including existing ones** *(the user agreed to off by default; the CHANGELOG must say existing organisations change)*. It goes in Settings → Reception settings → Email notifications, whose description today says the email includes the transcript (`NotificationsSection.tsx:38`).
- With it off, the email has the summary, action items and message, plus a "View in Keevah" link to the call when `PUBLIC_BASE_URL` is set.

## 4. Backups

- **Nightly** at `BACKUP_TIME` (default 02:30, server time). It also runs once at start-up if the last success is more than 26 hours old, and on demand ("Back up now" on the System page, rate-limited).
- **Contents:** a consistent database snapshot (SQLite's online backup API, safe while the app writes, then `PRAGMA integrity_check` on the copy), the knowledge files folder, the failed-ingest folder and `.env`. Also a manifest with version, checksums and a fingerprint of the encryption key.
- **Encryption:** the archive is encrypted to an **age** public key (`BACKUP_AGE_RECIPIENT`). The server holds only the public key. The operator generates the key pair off the server and keeps the private key in a password manager plus a printed copy. Because `.env` (with the database encryption key) is inside the backup, that one private key is all a restore needs. The builder chooses between a Python age binding (preferred: no system install) and the `age` tool.
- **Where:** `BACKUP_DIR` (a folder or mounted NAS, owned by the service user, mode 700). Writes go to a temporary file, then a rename. It keeps `BACKUP_KEEP` copies (default 14) and prunes only its own file pattern. The destination is behind a small target interface (`put/list/get/delete`) with a folder target now; an S3-compatible target is a later addition.
- **Restore:** `scripts/restore_backup.py` verifies the manifest and checksums, extracts to a staging folder, and with `--apply` swaps the files in while the services are stopped. *(My call.)* It takes the private key one of two ways, and the tests cover both. Either the key is pasted at a prompt or piped in, held in memory only and never written to disk. Or the archive was decrypted on another machine and the decrypted file is given instead. The README gets a restore drill for both.
- **Not set up yet** (`BACKUP_DIR` or `BACKUP_AGE_RECIPIENT` missing, as on every existing install). *(My call.)* In production this opens one "Backups aren't set up" incident: one alert, then the daily reminder until it's fixed. In development it only shows "Not set up" on the System page. Start-up is never refused because of it.
- **System page → Backups:** last backup time, result, size, the next scheduled run, and "Back up now". A failed backup opens an incident (§5), as does no successful backup in 26 hours.

## 5. Outage alerts

| What | How it's checked | How often |
|---|---|---|
| Telephony service | the existing telephony check | 60 s |
| Keevah's own Asterisk | the existing local Asterisk manager check | 60 s |
| Gemini | the existing Gemini check, plus 3 or more calls that couldn't connect to Gemini in 10 minutes | 5 min |
| Each organisation's phone line | the organisation's trunk, as seen by Keevah's own Asterisk (reachable or registered), read through the local manager connection | 5 min |
| Email server | connect and log in, nothing sent | 15 min |
| Backups | reported by the backup job, plus "no success in 26 hours" and "not set up" | after each run, and hourly |

*(My call.)* Alerts watch what calls depend on: Keevah's own Asterisk and each organisation's trunk to it. They **never** log in to a customer's PBX manager on a timer. That login doesn't carry calls. A firewalled or changed manager password would keep raising false alarms, and repeated failed logins can make some PBXs (e.g. Grandstream UCM, Yeastar) block the AI server's address, which would stop calls. The customer-PBX login stays on the "Test connection" button only. An organisation's line is watched once it's active and its wiring fields are filled in.

- **No storms.** A problem opens only after 2 failures in a row and closes after 2 successes. No repeats while it stays down. All changes in one round go into one email. At most 12 alert emails an hour. Nothing is sent in the first 2 minutes after start-up. One daily reminder while anything is still open. Open incidents survive a restart.
- **Recipients:** every active super admin, by email. An email-server outage can't be emailed; it is reported in the recovery email and shown on the System page.
- **System page → Alerts:** open incidents and the last 30 days, plus "Send test alert".

## 6. Setup checklist and test call

- **Wiring fields** (super admin only, in Reception settings → PBX connection): the organisation's phone-system trunk name (the PJSIP endpoint, e.g. `acme-pbx`) and route name (the dialplan context, e.g. `from-acme`), pre-filled from the organisation's subdomain.
- **Wiring is unique and checked before dialling.** *(My call.)* No two organisations may share a trunk name or a route name. Before every test call, the backend asks Keevah's own Asterisk for that trunk's endpoint. It refuses to dial unless the endpoint exists and its inbound context is the stored route name. Otherwise it reports plainly: "The phone system sends this trunk's calls to <context>, not <route>" or "Asterisk has no trunk called <trunk>". Together with the token claim below, this proves the whole path real callers take: trunk → route → this organisation. It also means a mistyped trunk can't ring a person at another company.
- **The test call.** The admin enters a number or extension (`+` and 2–20 digits) and presses "Ring this number". The backend asks the local Asterisk (manager `Originate`, as warm transfer already does) to ring that number through the organisation's trunk. When it's answered, the call runs the organisation's **real** route, so the person hears exactly what a caller hears, and the test proves the route reaches the right organisation. The call carries a one-off test token. When the telephony service registers the call it claims the token with the backend. If the route sends the call to a different organisation, the test fails with "This line is set up for another organisation" and the call isn't treated as that organisation's test.
- **Test calls end to end:**
  - marked as tests on the call record;
  - shown in Call logs with a "Test" badge, so the transcript can be reviewed;
  - never tallied (usage, dashboard numbers);
  - left out of "Messages to return" and "Couldn't answer";
  - the summary email is always sent, whatever the email setting, with the subject starting "[Test call]", which proves email delivery too.
- **Live status** on the card: Ringing → Answered → Talking to {receptionist name} → Finished, or No answer / Couldn't place the call (with a plain reason). One test at a time per organisation, at most 5 an hour. Every test is audited with the number dialled. A test stuck for more than 10 minutes is closed by the scheduler.
- **Setup page.** Settings → Organisation → **Setup**, first in the organisation group. The checklist is worked out from existing data:
  - **Required:**
    1. Phone system wiring entered (super admin).
    2. PBX connection tested successfully.
    3. Receptionist name and voice chosen.
    4. At least one department.
    5. A summary-email recipient, with the email server set up.
    6. A completed test call.
  - **Optional:** opening hours; knowledge added.
  - Each item links to where it's done.
- **Dashboard banner** for admins (and the super admin on that organisation's dashboard) until the required items are done: "Finish setting up Keevah: 4 of 6 done", linking to Setup. "Hide for now" hides it for that browser.

## 7. Invites

- In the user dialog, **Invite by email** is the default when the email server and `PUBLIC_BASE_URL` are set; otherwise only **Set a password** is offered, as today. The same role and organisation rules as creating a user apply.
- The person gets an email with a link to a public **Set your password** page. The link works once and lasts 72 hours. Its token sits after `#`, so it never reaches server logs, and is stored only as a keyed digest, reusing the existing verification-code machinery (one live link per user, cooldown, consume). Setting the password follows the password-reset rules (strong-password check, sessions revoked, audited). Then the person signs in as usual, two-step rules included.
- In the users table, pending invites show "Invited · Resend". An admin setting a password, a password reset or an email change cancels a pending invite. A failed send is audited and shown.

## Data (new)

- `incidents`: id, key (`telephony`, `gemini`, `pbx:<tenant_id>`, `email`, `backup`), tenant_id (nullable), title, detail, opened_at, closed_at, down_sent, recovered_sent, last_reminded_at.
- `test_calls`: id, tenant_id, requested_by_user_id, target, token digest, status, detail, call_uuid, call_log_id (set null on delete), created_at, updated_at.
- `tenants`: ai_notice_template, email_include_transcript (default false), asterisk_trunk and asterisk_context (each unique across organisations when set).
- `call_logs`: is_test. `call_tallies`: rounded minutes. `users`: invite_sent_at.
- System settings: AI cost rate periods, backup status, scheduler last runs.
- `.env`: `PUBLIC_BASE_URL`, `AI_NOTICE_DIR`, `BACKUP_DIR`, `BACKUP_KEEP`, `BACKUP_TIME`, `BACKUP_AGE_RECIPIENT`. All go in `.env.example` with comments.

## Constraints

- **House rules** (`DESIGN.md`): plain words, British spelling, dot + word for states, hairline cards, board table heads, tabular figures, no motion.
- **Frontend:** initial JS under 200 KB; new pages are lazy routes. No new frontend dependencies.
- **Tests:** pytest (backend and telephony) and vitest + MSW (frontend). No network in tests: AMI, SMTP, Gemini and the backup target are faked.
- **Python dependencies:** at most one, for age encryption.
- **Build order:** the AI-notice telephony work starts after the knowledge-base fix pass is merged into this branch.
- **Integration:** nothing is pushed or merged without the user's say-so. `backend/routers/agent_office.py` and the agent-office lines in `backend/main.py` belong to someone else and are never staged.

## Operator set-up (documented in the README and admin guide)

- Per organisation: enter the trunk and route names. The route's dialplan must match any extension (`_X!`), as the example does.
- Keevah's own Asterisk manager user gains read access to endpoint status (in `manager.conf`, the `system` read class alongside today's `call,originate`). The test call's pre-dial check and the line alerts use it. `manager.conf.example` is updated.
- On each PBX: allow the AI extension to dial out if test calls should reach mobiles or landlines. Without that, only internal extensions can be tested.
- Backups: generate an age key pair off the server; put the public key in `.env`; keep the private key offline. Set `BACKUP_DIR` (and mount the NAS there).
- Set `PUBLIC_BASE_URL` and `AI_NOTICE_DIR`.

## Left to the builder

- Exact table and column names beyond those above, and the scheduler's internals.
- The Python age binding versus the `age` tool.
- Layouts within the house style: the Setup page, the usage tables, and the System page's Backups and Alerts sections.
- The wording of status lines and error messages, in the house voice.
- How the notice buffer is paced in `call_session.py`, as long as the anti-goals hold.
