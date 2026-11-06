# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

**Primary: the operator.** An IT provider who installs Keevah and runs it for several client businesses
(each one an "organisation"). They sign in as super admin to set up new clients, change any
organisation's settings, manage users, keep the service healthy, and look into calls when a client asks.
They work at a desk, usually in one sitting per task, and often switch between organisations.

**Secondary: client staff.** Each organisation's admins and viewers review their own calls, transcripts,
summaries and follow-ups during the working day. Admins also manage their own users and reception settings.

## Product Purpose

Keevah answers a business's phone calls with an AI receptionist (Google Gemini Live) on the business's
existing Grandstream UCM or Yeastar PBX. It greets the caller, collects who they are and why they're calling,
warm-transfers them to the right person or takes a message, and records each call with an encrypted
transcript, an AI summary and action items.

Success: every call is answered well, and the operator can set up and look after many client organisations
from the dashboard alone, without editing code, `.env` files or servers for routine changes.

## Positioning

Keevah sits beside the client's own phone system rather than replacing it: an Asterisk server registers to
the PBX as one extension, so there's no number porting. Each department is cold (straight through) or warm (the receptionist asks the
colleague out loud, and the caller is put through only on a yes). One installation serves many organisations, each with
its own voice, receptionist name, persona, departments, opening hours, time zone, email recipient and
data-retention period.

## Operating Context

- Setting up a client: PBX address and AMI login (with a connection test), persona and voice, departments
  and extensions, fallback extension, opening hours and time zone, call-summary email recipient, retention.
- Looking after the service: System page health checks (database, disk, telephony service, AI problems,
  failed emails, unsaved call records), the audit log, sign-in lockout policy, the platform email server.
- Reviewing calls: live calls as they happen, call logs with search and filters, call details with
  transcript, summary, action items and how the call ended, CSV export.
- Example deployments use Asia/Dubai time and a Sunday-to-Thursday week. The interface is in English.

## Capabilities and Constraints

- Roles: super admin (every organisation), admin (own organisation), viewer (own organisation, read-only).
  Enforced by the API; the dashboard only hides what a role can't use.
- Pages today: Overview, Call logs (with call details), Users, Settings (a page per job) / Organisations, Audit log,
  System, My account, Sign-in. Light, dark and system themes.
- Stack: React 19, Vite, TypeScript, Tailwind CSS v4, shadcn/ui, TanStack Query; FastAPI backend serves the
  built dashboard on the same origin.
- Hard limits: a strict Content-Security-Policy (scripts only from the app's own origin, no CDNs or inline
  scripts); fonts self-hosted; JavaScript budget of 200 KB gzip first load and 80 KB per page; every
  text/background colour pair meets WCAG 2.2 AA in both themes (enforced by a test).
- Settings direction (confirmed 2026-10-24): everything an operator changes routinely is editable in the
  app, in one Settings area, and a super admin can change everything about any organisation from one place.
  Today several values are fixed in code or `.env`: agent ring time (25 s), maximum call length (30 min),
  silent-caller timings (15 s + 30 s), Gemini models, password rules, session lengths (15 min / 7 days).
- Deployment secrets and wiring stay in `.env` (confirmed): Gemini API key, JWT and internal secrets, the
  database encryption key, listener addresses. Changing them from the app could lock the operator out or
  make stored data unreadable.
- The operator's first screen shows every organisation at a glance with its health (confirmed).
- Keep (confirmed): the light / dark / system theme switch, and sidebar navigation that collapses to icons.

## Brand Commitments

- Name: **Keevah**, shown as "Keevah · AI Receptionist". No logo artwork exists beyond `frontend/public/favicon.svg`.
- Voice: plain, short, specific English. Says what happened and what to do next; avoids telecom jargon
  except where exactness matters (extensions, ports, AMI).
- The interface must not feel like a generic SaaS admin template, a dense server console, a playful
  consumer app, or a dark "hacker" screen (confirmed).

## Evidence on Hand

- Real product content: settings, health checks, audit events, call records with transcripts from test
  calls in the development database.
- No customers, testimonials, logos, pricing or metrics exist. Never invent them.

## Product Principles

1. The operator never needs a terminal for routine changes.
2. Failures are never silent: a dropped AI connection, a failed email or a missed record is visible in the dashboard.
3. Each organisation's data stays its own.
4. A caller is never left in silence or cut off; settings that affect callers say so plainly.

## Accessibility & Inclusion

WCAG 2.2 AA colour contrast in light and dark themes (tested), full keyboard use, screen-reader
announcements for live status and test results, no sideways scrolling at 390 px.
