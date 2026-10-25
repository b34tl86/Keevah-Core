# Group dashboard: one place to see how busy every client's phone line is

Date: 2026-10-25. Status: draft for approval (builder check done; answers folded in).
Mockup: `.superpowers/brainstorm/72498-1792905971/content/central-dashboard-v6.html` (dates closed, server status shown) and `central-dashboard-v4.html` (date picker open with a range). Both are local and not committed. Their numbers are made up.

## Why

The operator runs Keevah, the AI phone receptionist, for several client organisations. They want **one screen that shows how busy the whole group's calls are**: who is on the line right now, how many calls came in, how many minutes they added up to, and whether the servers are healthy. Today they have to open each organisation's page to see its live calls, and server health is a separate page. The purpose is to see how busy the group is. **Billing is not the purpose.**

## Who sees what (the operator decided this)

| Person | Sees |
|---|---|
| Super admin (the operator) | The **group dashboard**: every organisation together, plus **server status**. |
| A client's admins and viewers | The **same dashboard scoped to their own organisation only**, without the per-organisation table and **without server status**. |
| Client staff, when the operator allows it | Their own dashboard **plus server status**. Allowed by **one switch per organisation**, set by the super admin. |

The client staff's view of server status shows plain-word states only (working, something to look at, not set up), never technical detail such as server addresses, ports or model names. *(My call.)*

## Where it lives

- The super admin's home page (`/`, today the "All organisations" board, `features/board/BoardPage.tsx`) is **replaced** by the group dashboard. *(My call; the operator did not object.)*
- **Nothing on today's board is lost** *(my call)*:
  - The open or closed status, until when, local time, last call, the warning dot beside a name, the deactivated marker and the 24-hour opening-hours strip move into the "By organisation" table. The strip shows when the dates are a single day.
  - The **Needs attention** list (failed emails, calls that lost the AI, a failing check, each with a link to fix it) moves into the server status panel as "Things to look at", for super admins.
  - The **New organisation** button stays in the header.
- Clicking an organisation in that table opens that organisation's dashboard (`/organisations/:id`): the same layout, scoped to it.
- Client staff's home page (`/`, today `features/dashboard/DashboardPage.tsx`: identity band, live calls, recent calls) becomes their organisation's dashboard in the new layout. In the one-organisation view (client staff, and a super admin on `/organisations/:id`):
  - the **identity band** stays at the top: receptionist and voice, local time, open or closed, the 24-hour strip;
  - **Recent calls** stays at the bottom, because staff use it to open calls.

  *(My call.)*
- The per-organisation switch goes in **Settings → Reception settings → Organisation section**, which only super admins can edit today (name, subdomain, active). Label: "Show server status on this organisation's dashboard". It is off by default.

## What the dashboard shows, top to bottom

1. **Title and dates.**
   - The super admin's title is "Group dashboard"; client staff see their organisation's name. The subtitle names the organisation count (group view) and the chosen dates.
   - Quick buttons: **Today, Yesterday, 7 days, 30 days.**
   - A date button opens a two-month calendar. Click one day for a single date, or two days for a range. The dates can also be typed (From and To, day/month/year). Shortcuts: This month, Last month, A single date.
   - Future dates can't be picked. Ranges are capped at a reasonable maximum *(builder's call, e.g. 366 days)*.
   - The chosen dates are kept in the page address, so a view can be bookmarked or shared and survives a refresh. *(My call.)*
2. **Server status** (super admin, or client staff when their organisation's switch is on).
   - **States**, each a dot plus a word: **Working**, **Something to look at**, **Not working**, **Not set up**.
   - **Overall line** in plain words, e.g. "Calls are being answered · 1 thing to look at · checked 20 s ago".
   - **Super admins** (group view, and also on `/organisations/:id`) see the whole platform:
     - every check `backend/services/system_status.py` already runs: telephony service, the phone exchange (Asterisk manager), database, disk space, AI problems (24 h), call summary emails, unsaved call records, transfer announcements folder;
     - the "Things to look at" list;
     - a link to System health.
   - **Client staff** see only what concerns them, scoped to their organisation *(my call)*:
     - the shared services their calls depend on: the telephony service and the phone exchange, as a plain state with no detail;
     - **their own** AI problems (24 h) and **their own** call summary emails (their recipient, their failed sends).
     - They never see other organisations' trouble, database, disk, unsaved records, the folder, addresses, ports or model names.
   - **Refresh:** every minute, by itself. The phone-exchange check runs on that refresh, with the server reusing one result per minute.
   - It does **not** call Gemini on every refresh, because that uses quota. AI health on the dashboard comes from "AI problems (24 h)"; the Gemini model check stays a button on System health. *(My call.)*
3. **Six headline numbers** for the chosen dates:
   - Calls received
   - Handled by the receptionist (with % of calls)
   - Hung up early
   - Minutes on the phone
   - Average call (m:ss)
   - On the line now

   Each of the first five is compared with the period just before it:
   - for whole past days, the same number of days before (e.g. "↑ 18% on the 24 days before");
   - when the dates include today, the comparison stops at the same time of day (e.g. "Today so far" against "yesterday by this time"), so a morning never looks like a collapse *(my call)*.

   "On the line now" is always live, whatever the dates.
4. **Calls chart**, stacked by organisation (group view) or a single series (one organisation):
   - It shows **calls per hour** when one date is chosen and **calls per day** for a range.
   - **Hours and days are each organisation's own local ones** *(my call)*. A Dubai client's 10:00 call counts at 10, and so does a London client's 10:00 call. So the bars always add up to the headline numbers and the table.
   - The "now" marker appears only in the one-organisation view. In the group view "now" is a different local hour for each organisation.
   - Hovering a bar shows the counts. There is a legend. A "now" marker appears when today is in view.
   - With more than 7 organisations, the smallest are folded into "Other" so colours stay distinguishable. *(Builder may pick the exact threshold.)*
5. **Live calls**, right now, from every organisation in view. The same live data the organisation pages use today (`/api/live-calls` and `/api/events/calls`), so it updates by itself. Clicking a call opens its live details, as today.
6. **By organisation** (group view only), busiest first:
   - calls
   - handled
   - hung up early
   - minutes (with a bar)
   - average call
   - plus the old board's open or closed status and local time

   Each row links to that organisation's dashboard.
7. **How calls ended**: answered and done, put through to staff, message taken, hung up early, as counts with bars.
8. **Recent calls** (one-organisation view): as on today's organisation page.

## Definitions (so numbers agree everywhere)

- **A call** is a row in `call_logs` whose `started_at` falls in the chosen dates.
- **Handled by the receptionist** = dispositions `completed`, `transferred` or `voicemail`. **Hung up early** = `abandoned`.
- **How calls ended** maps `completed` to "Answered and done", `transferred` to "Put through to staff", `voicemail` to "Message taken" and `abandoned` to "Hung up early".
- **Minutes on the phone** = the sum of `duration_seconds` divided by 60, shown as whole minutes (plus "11 h 33 min" when it is over an hour). **Average call** = the average `duration_seconds`.
- **Dates and hours are each organisation's own**, the same rule as today's board: "Today" starts at each organisation's own midnight, a range covers each organisation's own dates, and the hourly chart uses each organisation's local hours.
- **The page address keeps quick choices as words** (today, yesterday, 7 days, 30 days), so a bookmark of "today" stays today; chosen dates are kept as dates. *(My call.)*

## Daily tally (the operator chose this)

Organisations can have old calls deleted automatically (data retention, as little as 30 days). So the dashboard does **not** count from `call_logs` alone.
- **What it is:** a small **tally per organisation per local hour**: calls, each way a call ended, and total seconds.
- **No caller details at all,** so it is kept when retention deletes the calls themselves.
- **When it's written:** whenever a call record is saved (the telephony ingest), in the same transaction.
- **Backfill:** it is filled once from the calls already stored, when the change is deployed.
- **What reads it:** headline numbers, the chart, the table and "How calls ended" all read the tally, so the numbers stay consistent and quick over long ranges.
- **Times:** the organisation's local hour is fixed when the call is saved, using the organisation's time zone at that moment.
- **Deleting an organisation** deletes its tally.

## Constraints

- Follow the project's design system (`DESIGN.md`): charcoal table heads, plain words, a dot plus a word for states, yellow only for "now" and location, British spelling.
- **This dashboard deliberately uses headline-number tiles and charts.** The operator asked for "a real dashboard". `DESIGN.md` currently prefers figures in a sentence over stat tiles, so it must be updated to sanction tiles and charts on the dashboard.
- Charts follow the dataviz rules. The two-series colours are validated: blue `#2a78d6`, orange `#eb6834`. More series take the next validated hues in fixed order. Every chart has a legend and a text alternative.
- Client staff must never receive other organisations' data, nor server-status detail beyond plain states. Tenant scoping is enforced by the API, not just hidden in the page.
- Light and dark themes, phone widths (the layout stacks), and the existing initial-bundle budget (200 KB; 181 KB used). The calendar and charts should not push it over: lazy-load or build them by hand. Don't add a heavy chart library without checking the size.
- Queries are aggregates done in the database (GROUP BY), not per-row loops, so a 30-day group view stays fast.

## Not doing (non-goals)

- Billing, invoices or per-client cost reports.
- Exports from the dashboard (CSV export already exists on Call logs).
- Comparing arbitrary periods or custom charts.
- Per-user time zones (still a separate missing setting).
- Changing what System health shows.

## Settled by the builder check (the builder may rely on these)

- "Client staff" means a client organisation's admins and viewers.
- The default dates are Today.
- Organisations with no calls in the dates still appear in the table, with zeros.
- Series colours follow the validated categorical order: blue, orange, aqua, yellow, magenta, green, violet, red. Each organisation keeps its colour whatever is filtered.

## Left to the builder

- API shape: one endpoint for the dashboard data (dates, scope) is the likely fit, plus one for the scoped server status that client staff may see.
- Whether the old `/api/board` and `/api/metrics` endpoints are kept, reused or retired once nothing uses them.
- The calendar component, built by hand or a small dependency within budget.
- The exact range cap, the "Other" threshold, and the refresh intervals.
- Tests: an API test for each definition above (including tenant scoping and the switch), and screen tests for the date controls, the role-based panels and the empty states (no calls in range, no organisations, server status off).
