# Super admins' time zone

The user approved this design on 2026-12-04 ("go"). Choices marked **(ruling)** are mine.

## Problem
Super admins (operators) see every time and date in UTC, because `OrgScope.zone` returns UTC for operators. The dashboard, though, counts in the organisation's own zone. So a super admin's Call logs for a Dubai organisation are 4 hours off, days split in different places, and the totals don't match the dashboard. The clock next to the user's name also shows UTC.

## Goals
1. **One organisation uses its own zone.** When an operator is looking at one organisation, every time, date filter and report uses that organisation's time zone, the same as its members see.
2. **The operator's own zone everywhere else.** In all-organisations views and platform pages, operators use their own time zone. It is set in **My account → Time zone**.
3. **Members are unchanged.** Organisation members keep their organisation's zone.

## Design
- **The setting.** Add a nullable `users.time_zone` column, `VARCHAR(64)`, holding an IANA name validated with `zoneinfo`. Only operators see and edit it, in My account, through the existing account update endpoint. Changes are audited as `account.updated` with `changes.time_zone`, or on whatever line the existing account changes use.
- **Null means UTC** **(ruling)**: this is today's behaviour. My account suggests the browser's zone with a "Use <zone>" button, so setting it takes one click.
- **`OrgScope.zone`** follows these rules:
  - an operator with `scope.tenant` set uses the tenant's zone, or UTC;
  - an operator without a tenant (all organisations) uses the user's own zone, or UTC;
  - a member uses the tenant's zone, as today.

  Everything that already reads `scope.zone` (call-log date filters, reports, exports, the dashboard's `viewer_zone` fallback) follows automatically.
- **`/auth/me` `time_zone`** is the active organisation's zone when there is one, otherwise the operator's own zone, otherwise UTC. The dashboard already displays every time in this zone and labels it with `zoneLabel()`.
- **Changed text.** Update any text or docs that say "UTC for super admins". `docs/admin-and-settings.md` line 88 says this today.

## Non-goals
- No personal time zone for members.
- Times are not stored differently. They stay in UTC in the database.

## Verification
- **Backend:**
  - An operator viewing a Dubai organisation: its Call logs date filter covers Dubai's midnight to midnight.
  - An operator in the all-organisations view uses their own zone, or UTC when it is unset.
  - `/auth/me` reports the right zone in each case.
  - The setting is refused for non-operators and for unknown zones, and a change is audited.
- **Frontend:** the My account time-zone field is shown to operators only, the "Use <zone>" suggestion works, and the field saves.
- **Both full test suites.**
