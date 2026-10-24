---
version: 1
slug: "frontend-src-components-layout-appshell-tsx"
primary_target: "frontend/src/components/layout/AppShell.tsx"
related_targets: ["frontend/src/features"]
---

# Keevah dashboard: every screen

Mode: Operate. Scope: the whole signed-in app and sign-in: shell and navigation, All organisations (the
operator's first screen), an organisation's overview and live calls, Call logs and call details, one
Settings area (organisation settings including call handling and users; platform settings: email server,
AI models, sign-in security), Audit log, System health, My account, Sign-in.

Audience and job: the operator (super admin) runs Keevah for several client businesses: spot which client
needs attention, open it, change anything about it in one place. Client staff (admin, viewer) review their
own calls. Confirmed constraints: keep the light / dark / system theme switch and the collapsible sidebar;
not a generic SaaS template, not a dense console, not playful, not dark "hacker".

Memorable moment: the board of organisations, where nothing moves except the value that changed.

## Direction contract

THESIS: Every client organisation is a flight on the board: one row, fixed columns, status in plain words. Refuses the stat-tile-and-card admin template.

OWN-WORLD: Charcoal sign-panel sidebar with an amber current-location bar; cool off-white ground; white board rows on hairline rules under a near-black header with tracked uppercase column labels; status words coloured green, amber, red only where they mean something; one humanist signage sans with tabular figures for every job. Dark theme keeps the panels on a deep slate ground.

STORY: The operator sees at once which client needs them, opens it, fixes it in the one Settings area, and leaves knowing the rest are on time.

FIRST VIEWPORT: Sidebar left. Top bar: search, local clock, theme, account. Platform strip: telephony, Gemini, email server, calls in progress. "All organisations" at display size, then the board across two thirds: organisation identity plate, local time, status, today's 24-hour strip, calls, last call. "Needs attention" column on the right. Clicking a row opens that organisation.

FORM: Concourse status board, candidate 4 of 7 on the grounded list. seed:32a513ba36863b22. Signature move: rows never move; a changed value rolls in place; each organisation's day is a 24-hour strip. Raises kept: identity plate everywhere, call length drawn to scale, one type family on a hairline grid.

FINISH: unreviewed and undocumented is unfinished; this build ends with the finish review, the verdict, DESIGN.md, and every shipping raster carrying its provenance
