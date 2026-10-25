# Dashboard v2: what's missing from the group dashboard

**Status:** approved by the user on 2026-10-25 from the mockup at https://claude.ai/artifact/TahE9Vd9XL4R3ZrPdJWa5e (four boards: group, one organisation, phone, "calls aren't being answered"). This document records the decisions behind the mockup so a builder can work from it without the conversation.

**Builds on:** `2026-10-25-group-dashboard-design.md` (the dashboard as shipped: dates in the address, hourly tally, headline tiles, calls chart, live calls, by-organisation table, how calls ended, server status with a per-organisation switch).

## Why

The dashboard shows *how much* happened but not *whether anything is wrong right now*, *when* the busy times are, *why* people call, or *what needs doing*. A UI/UX review (UI UX Pro Max checklist, priorities 1–10) passed the existing page on accessibility, touch, layout and chart hygiene; the gaps are all content.

## What changes (the eight items)

1. **Status in the header.** A small pill beside the page title: "Calls are being answered" (green dot) or "N things to look at" (amber) or "Calls aren't being answered" (red). It links to the server status section at the bottom. Only when `server_status_visible` (super admin, or an organisation with the switch on). When the telephony check is `error`, a full-width `role="alert"` strip appears under the top bar: "Calls aren't being answered. {telephony detail or plain state}. Callers are going to each organisation's fallback extension." with "Open System health →" for the super admin. The server status panel stays at the bottom.
2. **Trend in each headline tile.** A small sparkline (one point per chart bucket) drawn from the same data as the chart, so a "↑ 12%" can be read as "ramped up Mon–Thu, quiet weekend". "On the line now" leaves the tiles and becomes the Live calls card's first line ("3 on the line now · 1 wrapping up"). Five tiles remain.
3. **Busiest times.** A 7 × 24 grid (weekday × local hour) of calls per hour over the chosen dates, each organisation on its own clock, six shades of the series-1 blue, with a one-sentence reading above it ("Busiest: Tuesdays and Thursdays, 10:00–12:00. Quietest: weekends.") and a "Show as a table" alternative. Shown for ranges of two days or more; a single date already has the hourly chart.
4. **What callers wanted.** The receptionist records an intent per call (`billing_inquiry`, `support_request`, `sales`, `general`, `other`, or none). Shown as a ranked bar list with counts and percentages; "No reason recorded" for calls without one.
5. **Messages to return** (one-organisation view only). Calls that ended in a message (`disposition = voicemail`) and haven't been marked as returned: caller, company, when, the first line of the message, the callback number as a `tel:` link, and a "Mark as returned" button (admins and super admins; viewers see the list without the button). Newest first, five shown, "N more waiting" and "All messages →" to the call logs filtered to messages. A returned message can be un-marked from the call's detail sheet.
6. **Put through to staff, by department.** Transfers broken down by department name (from the organisation's department list at the time; an extension that no longer maps shows as "ext 1001"). Ranked bar list.
7. **By organisation: sortable, two new columns.** Every numeric column header sorts (click toggles; `aria-sort`); default is Calls, busiest first. New columns: **After hours** (calls that arrived outside the organisation's opening hours; "—" when no hours are set) and **Messages** (voicemails). The phone layout shows both in its summary line.
8. **Small things.** The chart legend's entries are buttons that hide/show an organisation (colours stay fixed by organisation id). The page description ends "· updated N s ago" (from the dashboard query's last success, ticking). A single-organisation chart's label says "Calls per day" without "stacked by organisation".

## Data

All new numbers come from the tally so they survive retention:

- `call_tallies` gains `after_hours` (count of calls in that hour slot that arrived while the organisation was closed, by its opening hours at the time the call was saved; 0 when no hours are set).
- New table `call_tally_breakdowns(tenant_id, local_date, kind, key, calls)`, unique on the first four. `kind` is `intent` or `department`; `key` is the intent string (`none` when the call had none) or the department name (or `ext NNNN`). Written in the same transaction as the call, with the same atomic upsert as the tally.
- A second one-time backfill (marker `call_tally_backfilled_v2`) fills `after_hours` and the breakdowns from existing call records, using each organisation's *current* opening hours and department list (the only ones we have).
- `call_logs` gains `returned_at` (nullable datetime). `GET /api/call-logs/messages` lists unreturned voicemails for the viewer's scope; `POST /api/call-logs/{id}/returned` and `DELETE` the same set and clear it (admins and super admins, scoped; audited as `call_logs.message_returned` / `message_unreturned`).

`GET /api/dashboard`'s `stats` gains: per-bucket `handled`, `abandoned`, `seconds` (for the sparklines); `by_weekday_hour: int[7][24]` (empty when granularity is hour); `intents: {key: calls}`; `departments: {name: calls}`; and per organisation `after_hours: int | null` (null when no hours are set) and `messages: int`.

## Layout (from the mockup)

Group, top to bottom: header (title + status pill, "N organisations · dates · updated N s ago", date picker, New organisation) → five tiles → [calls chart | live calls] → by organisation → [busiest times | what callers wanted] → [how calls ended | put through to staff] → server status. The alert strip, when present, sits between the top bar and the header.

One organisation: header (name + pill, dates, Settings) → band (local time, open/closed, today's strip) → five tiles → [calls chart | live calls] → [messages to return | what callers wanted] → [recent calls | how calls ended + put through to staff] → busiest times → server status (when switched on).

Phone (below 768px): everything stacks in that order; live calls come before the tiles; the organisation table becomes stacked items; the heatmap keeps 24 columns (cells shrink to 14px).

## Constraints

- Design system (`DESIGN.md`): plain words, dot + word for states, tabular figures, hairline cards, series tokens `--series-1..8`, yellow only for "now"/location, British spelling. Every chart has a table alternative and a text summary (`aria-label`). Heatmap shades are validated for contrast and carry a legend.
- Client staff never receive other organisations' data; scoping stays in the API. The alert strip's detail for client staff is the plain state, never an address or port.
- Build budget: initial JS under 200 KB. Tests: vitest + MSW (frontend), pytest (backend). Lint: oxlint baseline 12 warnings; ruff clean on changed files.
- Nothing is pushed or merged without the user's say-so.

## Left to the builder

Exact copy of empty states; the heatmap's six-step shade values (validated with the dataviz palette validator against the card surface); where "Mark as returned" confirms (no confirmation: it is reversible); whether the sparkline has a baseline.
