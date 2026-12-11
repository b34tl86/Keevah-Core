---
name: Keevah
description: The operator's status board for an AI phone receptionist run across many client organisations.
colors:
  ground: "#f3f4f1"
  ink: "#16191d"
  board-row: "#ffffff"
  sign-panel: "#262b33"
  sign-panel-active: "#323944"
  sign-panel-border: "#3a414c"
  sign-panel-ink: "#e6e9ec"
  sign-panel-muted: "#aeb6bf"
  board-head: "#16191d"
  board-head-ink: "#b9c1ca"
  board-rule: "#e6e8e3"
  hairline: "#dcdfd8"
  field-stroke: "#858b84"
  quiet-fill: "#eceee9"
  quiet-ink: "#565d66"
  wayfinding: "#f2b705"
  strip-open: "#a9d8bc"
  destructive: "#b42318"
  tone-success-bg: "#e2f2e9"
  tone-success-fg: "#146c43"
  tone-warning-bg: "#fdf0d5"
  tone-warning-fg: "#84480a"
  tone-danger-bg: "#fbe6e3"
  tone-danger-fg: "#a3241a"
  tone-info-bg: "#e2eefb"
  tone-info-fg: "#0b5394"
  tone-neutral-bg: "#eceee9"
  tone-neutral-fg: "#4a515b"
  tone-violet-bg: "#efe8fb"
  tone-violet-fg: "#5f2aa6"
  tone-indigo-bg: "#e7e9f2"
  tone-indigo-fg: "#2f3a5c"
  ground-dark: "#14181d"
  ink-dark: "#e8ebee"
  board-row-dark: "#1c2127"
  sign-panel-dark: "#0f1317"
  board-head-dark: "#0b0e11"
  board-rule-dark: "#262c33"
  hairline-dark: "#2c333b"
  quiet-ink-dark: "#a6afb9"
  strip-open-dark: "#2f6b4b"
typography:
  display:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.25rem"
    fontWeight: 600
    lineHeight: 1.4
    letterSpacing: "-0.01em"
  title:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1rem"
    fontWeight: 600
    lineHeight: 1.5
  figure:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.55
    fontFeature: "tnum"
  body:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.43
  label:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 600
    lineHeight: 1.33
    letterSpacing: "0.06em"
  caption:
    fontFamily: "Fira Sans, ui-sans-serif, system-ui, sans-serif"
    fontSize: "0.75rem"
    fontWeight: 400
    lineHeight: 1.33
  identifier:
    fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.43
rounded:
  strip: "3px"
  md: "4.8px"
  lg: "6px"
  xl: "8.4px"
  full: "9999px"
spacing:
  xs: "4px"
  sm: "8px"
  cell: "12px"
  md: "16px"
  lg: "24px"
  xl: "32px"
  rail-gap: "40px"
components:
  button-primary:
    backgroundColor: "{colors.sign-panel}"
    textColor: "{colors.board-row}"
    rounded: "{rounded.lg}"
    padding: "0 10px"
    height: "32px"
  button-outline:
    backgroundColor: "{colors.ground}"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "0 10px"
    height: "32px"
  button-outline-hover:
    backgroundColor: "{colors.quiet-fill}"
  input:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.lg}"
    padding: "4px 10px"
    height: "32px"
  board-head:
    backgroundColor: "{colors.board-head}"
    textColor: "{colors.board-head-ink}"
    typography: "{typography.label}"
    height: "40px"
    padding: "0 12px"
  board-row:
    backgroundColor: "{colors.board-row}"
    textColor: "{colors.ink}"
    padding: "14px 12px"
  board-row-hover:
    backgroundColor: "{colors.quiet-fill}"
  nav-item:
    backgroundColor: "{colors.sign-panel}"
    textColor: "{colors.sign-panel-ink}"
    rounded: "{rounded.md}"
    padding: "8px"
  nav-item-active:
    backgroundColor: "{colors.sign-panel-active}"
    textColor: "{colors.board-row}"
    rounded: "{rounded.md}"
  tone-pill-success:
    backgroundColor: "{colors.tone-success-bg}"
    textColor: "{colors.tone-success-fg}"
    rounded: "{rounded.full}"
    padding: "0 8px"
    height: "20px"
  tone-pill-danger:
    backgroundColor: "{colors.tone-danger-bg}"
    textColor: "{colors.tone-danger-fg}"
    rounded: "{rounded.full}"
    padding: "0 8px"
    height: "20px"
  day-strip:
    backgroundColor: "{colors.quiet-fill}"
    rounded: "{rounded.strip}"
    height: "16px"
---

# Design System: Keevah

## Overview

**Creative North Star: "The Concourse Status Board"**

Every client organisation is a flight on the board: one row, fixed columns, status in plain words. The operator reads the screen the way a traveller reads a departures board: find your row, read across, know whether anything needs you. The system is built from enamel sign panels and matte display glass translated into a working tool: a charcoal sign-panel sidebar, a cool off-white ground, white board rows on hairline rules under a near-black header strip with tracked uppercase column labels.

Colour is information, not decoration. The ground and panels are neutral; green, amber and red appear only on a state that means something (open, a warning, a failure), and signage yellow marks "you are here" and "now". One humanist signage sans, Fira Sans, does every job from the page title to the column labels, with tabular figures wherever numbers line up. Density is moderate: one row per organisation at a comfortable reading height, never a packed console.

The board is airport signage held to type, palette and row rhythm; it is not an airport costume. No black flap cells, no LED or dot-matrix type, no dark "hacker" console. The dark theme keeps the same panels and board on a deep slate ground rather than turning the screen into a black display.

**Key Characteristics:**
- Charcoal sign-panel rail with a 3px signage-yellow bar on the current location.
- Every table wears the near-black board header with tracked uppercase labels.
- White rows on hairline rules; flat surfaces, depth from tone, not shadow.
- Status as a dot plus a plain word; colour only where it means something.
- One family (Fira Sans 400 to 700) for every role; tabular figures for every number.
- Rows never move; a changed value rolls into place.
- Each organisation's day is a 24-hour strip; each call's length is a bar to scale.

## Colors

A cool neutral ground and charcoal sign panels, with one signage yellow for wayfinding and state colours held back for state. Every text/background pair is tested for WCAG 2.2 AA in both themes (`src/test/contrast.test.ts` parses `index.css`); change a colour, run the tests.

### Primary
- **Sign-Panel Charcoal** (sign-panel): the sidebar rail, primary buttons and the light-theme focus ring. It is the signage material, not a brand accent; it never tints large content areas.
- **Concourse Signage Yellow** (wayfinding): "you are here" and "now". The 3px inset bar on the active sidebar item and the active Settings item, the now-marker on every day strip, text selection, and the dark-theme focus ring.

### Secondary
- **Board Head Black** (board-head): the header strip of every table in the app, carrying the column labels in Board Head Grey (board-head-ink).
- **Open-Hours Green** (strip-open): filled opening-hours spans on the day strip, at full strength when hours are set and at 55% when the organisation is always open.

### Tertiary (state tones)
- **Running Green** (tone-success-fg on tone-success-bg): Open, Always open, Live, Completed, healthy platform checks.
- **Caution Amber** (tone-warning-fg on tone-warning-bg): AI problems, reconnecting, platform warnings.
- **Failure Red** (tone-danger-fg on tone-danger-bg): failed emails, failing checks. Destructive actions use Destructive Red (destructive).
- **Transfer Blue** (tone-info-fg on tone-info-bg): transferred calls, a call being posted to the logs, the newest release ("Latest" in About Keevah).
- **Role Violet and Role Indigo** (tone-violet-*, tone-indigo-*): user-role pills only; they are categorical, not states.

### Neutral
- **Concourse Off-White** (ground): the page ground behind panels and board.
- **Departure Ink** (ink): body text, row names, figures, call ticks on the day strip.
- **Board Row White** (board-row): rows, lists, the top bar and contained surfaces.
- **Board Rule** (board-rule): the hairline between rows and list items.
- **Hairline Grey** (hairline): container borders, the server status panel's cell rules, day-strip hour marks.
- **Quiet Fill** (quiet-fill): row hover, the empty day strip, neutral tone pills.
- **Quiet Ink** (quiet-ink): secondary lines (receptionist · voice · city, remarks, descriptions).
- **Field Stroke** (field-stroke): input borders and the scrollbar thumb.
- **Dark theme**: Slate Ground (ground-dark), Slate Row (board-row-dark), Deep Panel (sign-panel-dark), Board Head Deep (board-head-dark), with ink, rules and Open-Hours Green (strip-open-dark) shifted to hold AA. The yellow does not change between themes.

### Organisation branding
An organisation a super admin has allowed can wear its own look (#22): a theme, up to three colours of its own on top, a typeface, and its logos. Organisations start on the Keevah theme, which is exactly the palette above.

**Themes.** Six fixed tables of values for the existing tokens, each with a light and a dark version: Keevah, Corporate Blue, Emerald, Slate, Sand and High Contrast (`backend/services/themes.py`, mirrored to `src/lib/themes.json`).
- **A theme may set** the page ground, cards, popovers and their text; primary, secondary, muted and accent with their text; destructive; borders and field strokes; the whole sign-panel set; the board head and its rule; and the success, warning and error tones, which keep their meaning (green, amber, red).
- **A theme may never set** the focus ring, Concourse Signage Yellow (the wayfinding bar, the now-marker, the sidebar focus ring), the sidebar's primary, Open-Hours Green, the chart series and heat scale, the info, violet, indigo and neutral tones, or the radius. There is no custom CSS, and no theme changes spacing or layout.

**Their own colours**, each optional, replace the theme's after Keevah moves them in OKLCH (hue kept, lightness only) until text on them is readable against that theme's own surfaces:
- **Brand** replaces `--primary` (buttons and links). Light: darkened until the theme's white text on it, and it on the theme's page ground and cards, reach the theme's ratio. Dark: lightened until the theme's dark text on it, and it on the dark page ground, cards and popovers, reach it.
- **Accent** replaces `--accent` alone (hover, focus fills, highlighted and selected items): lightened under the theme's accent text in light mode, darkened under it in dark mode. The ring and the yellow are never touched.
- **Sidebar** (light mode only, the rail and the phone tab bar; blank follows Brand): darkened until white text reaches 7:1, and the whole sign-panel set follows from it: white text, muted text at 80 % white (at least 4.5:1; on High Contrast the sidebar is darkened further, until this reaches 7:1 too), a darker active fill (30 % black), a border at 16 % white. The wayfinding bar and the sidebar focus ring stay signage yellow, at least 3:1 on the sidebar and on the active fill. The dark sidebar is always the theme's own.

**The ratio is 4.5:1, and 7:1 on High Contrast.** On High Contrast every body-text pair in the theme reaches 7:1, and so does the organisation's own colour: text on the buttons is black in dark mode, never `#14181d`, so the dark buttons hold 7:1 too. The colours are stored as typed, so a change of theme works them out again for the new surfaces. The Branding page says what it moved ("Darkened to #xxxxxx so text on it stays readable.").

`src/test/contrast.test.ts` checks every pair above on every theme in both modes, and on Keevah's light tokens again with brand colours applied (`#ffd200`, `#00c2ff`, `#00ff00`, `#1a3d7c`); `src/lib/brand-color.test.ts` and `tests/test_brand_color.py` pin the adjusted colours against each theme's ratio. A customer's red must never read as "failed", which is why the state tones belong to the theme, not to the organisation's colours.

**Typeface.** One family still does every job, but an organisation may choose it: Fira Sans (the default), Inter, IBM Plex Sans, Noto Sans, IBM Plex Sans Arabic, or its own uploaded font. Fira Sans always stands behind the chosen family, so text never disappears; the bundled fonts load only for organisations that use them; an uploaded font's missing weights take the nearest file it gave, and the browser never fakes bold.

**Emails.** Call emails head their band, and colour their link, with the Brand colour as light mode uses it on the organisation's theme, else that theme's primary; the Keevah theme keeps today's emails.

The sidebar and the email header band are dark surfaces in both modes and on every theme: they show the organisation's dark-background logo, or else its main logo on a white plate.

**The Branding page.** Themes are radio swatches, each a small light and dark screen in the theme's own colours (sidebar, two lines of text, a button), with a tick and a 1px primary ring on the chosen one and "In use" on the saved one, so the choice never rests on colour alone. Typefaces are radio cards with each name set in its own face. The preview carries every variable of the mode it shows on its own panel, so it shows that mode whatever the viewer's, and switches Light/Dark and Desktop/Phone with segmented choices (44px targets on phones). From a 52rem column the preview sits beside the settings and sticks under the top bar.

**Sign-in page.** `/o/<short name>` is the same sign-in page wearing the same checked look, rendered by the server as a stylesheet so it paints at once. On the dark panel the organisation's dark-background logo (else its main logo on a white plate, else the Keevah mark) stands in the mark's place, and the welcome line takes the tagline's place, as plain text that sets its own direction; with no welcome line there is no tagline. On a phone the logo replaces the icon. The form and its words stay Keevah's, and the page never names the organisation. Contrast holds because the page uses the same adjusted tokens the dashboard does, checked by the same tests, and a name with no look gets Keevah's own page.

### Named Rules
**The Wayfinding Rule.** Signage yellow says "you are here" or "now" and nothing else: the active-location bar, the day strip's now-marker, selection, the dark focus ring. It never fills a button, a heading or a status.

**The Plain Words Rule.** A state is a dot plus a word ("Open · until 18:00", "Closed · reopens tomorrow at 09:00"), never colour alone. Green, amber and red are spent only on states that mean something; Closed and Deactivated stay neutral.

## Typography

**Display Font:** Fira Sans (with ui-sans-serif, system-ui, sans-serif)
**Body Font:** Fira Sans, the same family
**Label/Mono Font:** Fira Sans for labels; ui-monospace for identifiers only (call IDs, extensions, keyboard shortcuts)

**Character:** A humanist signage sans with open apertures that stays legible small and calm large, set in weights 400 to 700 and tabular figures, so a column of times and counts reads like a departures board.

### Hierarchy
- **Display** (600, 2rem, 1.25, -0.02em): the page title, one per page ("Group dashboard", an organisation's name on its page). Balanced wrapping.
- **Headline** (600, 1.25rem, -0.01em): section titles inside a page ("Calls per day", "Live calls", "By organisation", "Recent calls") and the calls figure on a board row.
- **Title** (600, 1rem): the organisation name in an identity plate, list-item names.
- **Figure** (600, 1.125rem, tabular): local clocks on the board.
- **Body** (400, 0.875rem, 1.43): descriptions, remarks, table cells, the server status panel. Descriptions cap at 65ch.
- **Label** (600, 0.75rem, 0.06em, uppercase): table column labels on the board head, sidebar and Settings group labels. Nowhere else.
- **Caption** (400, 0.75rem): the identity plate's second line, time-zone abbreviations, "last 23:04".

### Named Rules
**The One Family Rule.** Fira Sans does every job, display to labels; there is no second display face. Monospace is for identifiers only. An organisation may choose another family for its dashboard (see Organisation branding): that family then does every job, with Fira Sans behind it.

**The Tabular Rule.** Every number that can sit above another (times, counts, durations, dates) uses tabular figures; tables, `<time>` and `[data-numeric]` get them by default.

## Layout

A collapsible sidebar rail (collapses to icons, Ctrl/⌘ B) beside a 56px sticky top bar holding the sidebar toggle, the organisation in context, the user's own day and clock, the theme switch and the account menu. Content sits in a centred column capped at 80rem, padded 16px on phones, 24px from 640px and 32px from 1024px (24px top on phones, 32px from 1024px). Sections stack on a 24px rhythm.

The dashboard is one page for the group and for each organisation. While the telephony service is down, an alert strip runs across the top of the content, above the page header.
- **The group**, top to bottom:
  - the page header: the title with its status pill, "N organisations · dates · updated N s ago", and the dates (quick choices and a calendar) and New organisation on the right;
  - one row of five headline tiles (five across from 1280px, three from 768px, two on phones with the fifth across the width);
  - the calls chart beside Live calls;
  - the By organisation table;
  - Busiest times beside What callers wanted;
  - How calls ended beside Put through to staff and Put through to people, on two tabs;
  - and last, the server status panel.

  A single date has no busiest times, so What callers wanted, How calls ended and Put through share one row of three.
- **One organisation**, top to bottom:
  - the header (its name with the pill, the dates, Settings);
  - the organisation band;
  - the tiles;
  - the chart beside Live calls;
  - Messages to return beside What callers wanted;
  - Recent calls beside How calls ended, with Put through under it;
  - Busiest times across the page;
  - and the server status panel when it is switched on.

From 1280px a wide section and a narrow one split 1.6 : 1, and lists side by side split evenly. Below 1280px each row stacks, with How calls ended before Recent calls. On phones (below 768px) there is no Live calls card; the live strip stands in for it.

From 768px By organisation is a board table (Organisation, Status, Local time, Today 00–24 when the chosen date is today, Calls, Handled, Hung up, Minutes, Avg call, After hours, Messages, Live, Last call). Every number sorts, and the table scrolls inside its own box rather than widening the page. Below 768px each organisation becomes a stacked list item in the same order, so nothing scrolls sideways at 390px.

Settings is one area with a 13.5rem left rail and a 40px gap from 1024px. The rail groups pages by the question someone opens Settings with: Organisation (the identity plate and Setup), Receptionist, Routing, Alerts and records, Access, Platform (super admins) and You. It is sticky, and scrolls on its own when it is taller than the screen. Each organisation page is short, one or two cards with one save bar; a page with one card leaves out the card's title, since the page title names it. Below 1024px the rail becomes a single native select with option groups.

System health puts a status pill beside its title, the dashboard's grammar in the checks' words: "1 problem, 3 to look at" in red, "N things to look at" in amber, "Everything is working" in green. It leads to the checks. From 1280px it splits 1.6 : 1:
- **Left, whether it's working:** Health checks, then Outage alerts. The checks are grouped as Needs a look (problems before warnings, each with its state pill beside the name), Working and Not set up (compact, two across when the card is wide enough), then Outside services, run on request.
- **Right, this server:** This server (version, environment, models, edition and server id as term-and-value rows), Updates and Backups (with a Backup settings link in its header).

The sections inside lay out by their column's width (container queries), not the window's. Below 1280px it is one column in that order.

Table cells pad 12px; board rows pad 14px vertically. List items pad 16px by 12px.

### Phones

Below 768px (the `useIsMobile()` breakpoint) the shell changes; from 768px up nothing does.
- **Tab bar.** Fixed to the bottom, 64px plus the safe-area inset, on Sign-Panel Charcoal. Dashboard, Calls, Messages (with a count, "99+" above 99) and More. The current tab is Sign-Panel Active with white semibold text and a 3px signage-yellow bar along its top edge. A tab the person can't use is left out. Every tap target is at least 44px.
- **Live strip.** While anyone is on the line, a 60px strip in Board Head Black with a 4px signage-yellow bar on its start edge sits above the tab bar on every page. It reads "N on the line now" and slides in and out over 150ms (no slide under reduced motion). Tapping it opens a bottom sheet of live calls, each with a 48px "Take the call" and "Send to fallback". The dashboard hides its Live calls card on phones, because the strip replaces it.
- **Stacking, bottom to top:** the tab bar, then a page's own fixed bar, then the strip.
- **Rows.** Calls, Messages, Members, Contacts, Appointments, the Audit log and Organisations are lists of one-line rows, at least 64px tall (`min-h-16`), instead of tables: a bold first line, up to two muted lines of `text-sm`, and a status or time at the end, all truncated with `min-w-0` so a long name never widens the page. A three-dot "Actions for {name}" button (44px) opens the same actions as the desktop row menu. Only Calls and Messages swipe. Chevrons flip under `rtl:rotate-180`; spacing uses logical properties.
- **Find and Filter.** A find box (16px text, so iOS does not zoom) sits beside a "Filter" button, "Filter (N)" with N filters on. The button opens a bottom sheet with the page's selects, and a "Show {things}" button. A "Sort by" row sits on the page, above the rows. Applied filters show as removable chips ("{label}: {value}") with "Clear all". Members, Departments and Staff use the same sheet from their list toolbar.
- **Settings list.** Below 768px `/settings` is a grouped list of pages, 52px rows like More, and each page has a "Settings" back link above its title that returns to the list (keeping an operator's chosen organisation). Leaving a page with unsaved changes asks "Discard unsaved changes?". Save buttons are 44px. From 768px up the side navigation is unchanged.
- **Add to home screen.** `manifest.webmanifest` (name Keevah, standalone, Sign-Panel Charcoal theme colour) with 192, 512 and maskable 512px icons and an Apple touch icon, all from `favicon.svg`'s own colours. The backend serves the manifest as `application/manifest+json`.
- **Breakpoints.** 768px (`md`, `useIsMobile()`) is the only switch between the phone and desktop layouts; the desktop DOM does not change. `scripts/phone_check.py` checks every route for sideways scrolling at 360px.

## Elevation & Depth

Flat. Surfaces at rest have no shadow: depth comes from tone (off-white ground, white rows, charcoal panels, a near-black board head) and from hairline borders and rules. Shadows exist only on things that float above the page (menus, the mobile sheet) and on the Settings save bar, which lifts as it sticks over the form.

### Shadow Vocabulary
- **Location bar** (`box-shadow: inset 3px 0 0 var(--wayfinding)`): not depth; the signage-yellow current-location bar on active navigation.
- **Sticky save bar** (`box-shadow: 0 -6px 16px -8px color-mix(in oklab, var(--foreground) 22%, transparent)`): the Settings form's save bar while it floats over content.
- **Menus** (`shadow-md` plus a 1px ring at 10% ink): dropdowns and selects.

### Named Rules
**The Hairline Rule.** Containers are separated by 1px borders and rules, not by shadow or by spacing alone. If a surface needs to stand out at rest, change its tone.

## Shapes

Gently squared. Containers of the board (the table wrapper, lists, the organisation band) round at 4.8px (md); buttons and inputs at 6px (lg); dialogs, cards and the save bar at 8.4px (xl); the day strip at 3px. State dots, tone pills and avatars are fully round. Bars inside the day strip and the duration bar are square-ended rectangles: hours are spans, calls are 2px ticks, now is a 5px yellow bar edged in ink.

## Components

### Buttons
Restrained and compact.
- **Shape:** gently squared (6px), 32px tall, 10px side padding, Body size at 500.
- **Primary:** Sign-Panel Charcoal with white text (inverted to light-on-slate in dark).
- **Outline:** the page's main secondary action ("New organisation", "Settings"): hairline border on the ground, Quiet Fill on hover.
- **Hover / Focus:** primary fades to 80%; focus draws a 3px ring at 50% of the ring colour (charcoal light, yellow dark). Pressed buttons drop 1px.
- **Destructive:** Destructive Red text on a 10% red wash.

### Chips
- **Style:** tone pills: fully round, 20px tall, 8px side padding, 0.75rem at 500, a tone background with its paired foreground. Used for call dispositions, roles and the Live indicator.
- **State:** the optional leading dot uses the text colour.
- **Link variant:** the dashboard's status pill is the one tone pill that is a link. It is 24px tall with 10px side padding and a 6px dot, and is underlined on hover (see Dashboard).

### Cards / Containers
- **Corner Style:** 4.8px for board containers and lists.
- **Background:** Board Row White on the off-white ground.
- **Shadow Strategy:** none at rest (see Elevation & Depth).
- **Border:** 1px hairline; items inside are divided by Board Rule hairlines.
- **Internal Padding:** 16px by 12px for list items; 20px for the organisation band.

### Inputs / Fields
- **Style:** 32px tall, 6px radius, 1px Field Stroke border, transparent fill (30% stroke wash in dark), 10px side padding.
- **Focus:** border turns to the ring colour with a 3px ring at 50%.
- **Error / Disabled:** Destructive Red border and a 20% red ring; disabled at 50% opacity.

### Segmented choice
- **Use:** two to three exclusive options on a settings row (Transfer: Cold · Warm; Send notes: Always · Ask the colleague · Never). Native radios in a fieldset with a legend, so it is one tab stop and arrow keys move the choice.
- **Style:** one bordered, rounded strip; the chosen segment is filled in the primary colour with semibold text, the others muted with a hover wash. Disabled at 50% opacity; an error draws a Destructive Red border and ring, with the message under it.
- **Size:** each segment is a 44px target on phones, about 30px from 640px.
- **Focus:** the ring sits on the label (the radio itself is visually hidden), drawn inside the segment in its own text colour so it shows on the chosen segment too.

### Navigation
- **Tabs:** where two dashboard lists share one place (Put through to staff · Put through to people), their titles become tabs on a hairline, in place of the section title. The chosen tab is in full ink with the 3px yellow location bar under it; the other is Quiet Ink, with a hairline-coloured bar on hover. Each carries its count in Caption. One tab stop: arrow keys, Home and End move and show at once. The row is 32px tall with an 8px gap, so the card starts level with its neighbours' cards. In a column under 360px the tabs step down to 14px, and under 320px the counts go to screen readers only, so the row never wraps. Both lists sit in the same place and the one not chosen keeps its room unseen, so the card is always the height of the longer list and switching tabs never moves what is below.
- **Sidebar:** the charcoal sign panel. Group labels in the Label style in Sign-Panel Muted. Items are 14px text with a 16px icon, 8px padding, 4.8px radius; hover fills Sign-Panel Active. The active item fills Sign-Panel Active, goes semibold white and carries the 3px yellow location bar on its left edge. Collapses to icons; on phones it opens as a sheet.
- **Settings rail:** the same grammar on the ground. Group labels in the Label style in full ink, and a hairline rule between groups; each group is a labelled `group` for screen readers. It is an accordion with one group open at a time, so the rail fits the screen. The current page's group opens on arrival. Every other label is a button with a chevron and a muted hover fill that folds its group open (0.2s, height only, none under reduced motion). Organisation never folds: it holds the plate, the picker and Setup. The group's items sit indented under it on a hairline, in Quiet Ink at regular weight. The active item is on a white fill, semibold, with the same yellow location bar laid on that hairline, and its group's label carries a small yellow dot. Setup carries its progress ("2 of 6") in Caption on the right until the required steps are done.

### Board Table
Every table in the app shares the board header: a near-black strip 40px tall with Label-style column labels in Board Head Grey. Rows are white, divided by Board Rule hairlines, hover to Quiet Fill, and a whole row is one link (the name's link stretches across it). Figures are tabular; the calls-today count is right-aligned at Headline size with "last 23:04" beneath.

### Identity Plate
The same identity on every screen: the organisation name (Title on the board, Display on its own page) above a Caption line "receptionist · voice · city". A danger or warning dot before the name means something needs attention; "(deactivated)" follows in Quiet Ink. At table scale outside the board (call logs) it drops the voice.

### Day Strip
An organisation's day as a fixed 24-hour strip, 16px tall at 3px radius, on Quiet Fill: hairline marks at 06, 12 and 18; opening hours as Open-Hours Green spans; each call as a 2px ink tick; now as a 5px signage-yellow bar edged in ink. The organisation page adds a 00 / 06 / 12 / 18 / 24 scale beneath; the board keeps it bare. It carries a text alternative ("Open 09:00 to 18:00; 5 calls today").

### Dashboard
The one place figures stand alone.

**Header status.** Beside the title sits the status pill, the tone pill's one link variant: 24px tall, 10px side padding, a 6px dot and a plain phrase. It reads "Calls are being answered" in green, "2 things to look at" in amber, or "Calls aren't being answered" in red. It is underlined on hover and leads to the server status panel at the foot of the page. The page description ends "· updated N s ago".

**Header controls.** The quick dates, Dates, and the page's action (Settings, or New organisation on the group). On phones they take two rows: the quick dates across the width, then Dates beside the action, each 44px tall; a long range shortens in the button, the description says it in full. From 640px they sit in one row at 32px. The status pill and the back link keep their size but reach 44px to tap.

**Alert strip.** While the telephony service is down, the alert strip sits above the header:
- Failure Red text on its wash, with a hairline at 30% red;
- the dot, then "Calls aren't being answered." in semibold;
- the check's state in plain words, and where callers are going.

Client staff read the state only, never an address or a port. The super admin also gets "Open System health →".

**Headline tiles** are a single row of five hairline cards (4.8px radius, Board Row White, 16px by 12px):
- a Body label in Quiet Ink;
- the figure at 1.75rem semibold tabular;
- an optional Caption note;
- a change line in Caption ("↑ 18% on the 24 days before", "↓ 5% on yesterday by this time"). When the earlier figure is under 10 in the tile's unit (calls, minutes, seconds), or an average rests on fewer than 10 calls, it gives the plain difference instead ("↑ 32 calls on yesterday by this time"), never a percentage of next to nothing; no change reads "Same as …";
- a sparkline: a 96 by 28 line in Quiet Ink at 1.5px, scaled from zero, its latest point an ink dot. It has one point per chart bucket, so it is drawn from the same numbers as the chart, and today's line stops at the current hour.

The change line is text, never a green or red badge. Average call leaves it out when either side had no calls, since an average of nothing is no figure. Who is on the line now is not a tile: it leads the Live calls card ("3 on the line now · 1 wrapping up").

**Charts** are hand-drawn SVG on a hairline card:
- stacked bars, one series per organisation in the fixed order `--series-1` to `--series-7` (by organisation id, so an organisation keeps its colour), the smallest beyond seven folding into "Other" (`--series-8`);
- a recessive grid and axis in Hairline Grey and Quiet Ink; the axis counts in whole numbers at an even 1, 2 or 5 step (0, 10, 20 … 50), three to six ticks, never 0, 13, 25;
- a tooltip on hover and focus, and "Show as a table" for the same numbers;
- for two or more series, a legend whose entries are buttons (28px hairline pills) that hide and show an organisation. A hidden one keeps its place with a hollow swatch and its name struck through. The others keep their colours, and the table still lists everyone.
- a custom report's line chart (date groupings only) follows the same axis rule and "Show as a table", and appears on screen, in print and in the PDF but not in Excel or CSV; its grouped tables use one row group for each group, with a subtotal row.

The series colours are validated for colour-blind separation in both themes; they never stand for a state.

**Busiest times** is a 7 × 24 grid of weekday by local hour: calls an hour on an average such day, each organisation on its own clock. It shows only for two dates or more, since a single date already has the hourly chart.
- **Shades:** six shades of the series-1 blue, `--heat-0` to `--heat-5`, where None is Quiet Fill. They run light to dark in the light theme and dim to bright in the dark one, so the busiest hours carry the most contrast in both.
- **Contrast:** steps 3 to 5 hold at least 3:1 against the card, checked by the contrast test:
  - light: 3.20, 5.11, 8.55;
  - dark: 3.86, 6.08, 9.30.
- **Reading it:** a sentence above names the busiest hours ("Busiest: Tuesdays and Thursdays, 10:00–12:00."). A key gives the scale. "Show as a table" gives the numbers. A weekday the dates don't include reads "Not in these dates", never as a quiet day. When the dates end today, today's hours still to come average over the earlier such days, or read "Not yet" when there are none.

**Bar lists** share one row grammar so lists side by side line up column for column: a label, then a square-ended bar in Quiet Ink at 70% on Quiet Fill, scaled to the largest row, then the figures.
- How calls ended keeps its fixed order and shows counts.
- The ranked lists (What callers wanted, Put through) put the busiest first. Each row shows its count in semibold and its share in Quiet Ink. The catch-alls ("Something else", "No reason recorded") go last.
- Reports reuse the heat tokens and the ranked-bar style above. Filters on a report are chips: each shows one filter, changes when selected and reads the same on screen, in print and in the PDF.

**By organisation** sorts on every number:
- the head label is the button, and the sorted column carries its arrow and `aria-sort`;
- a number sorts most first on its first press, and the next press flips it;
- the note under the heading says the order ("sorted by calls, most first").

After hours shows "—" for an organisation with no opening hours, never a misleading 0. Last call carries its zone as Local time does ("18:11 GST"); a call on an earlier day is its date. When the table is squeezed, two-word labels break onto two lines inside the 40px strip.

**Messages to return** (one organisation) is a list on a hairline card. Each row shows:
- the caller, as a link to the call;
- their company, and when they called on the organisation's clock ("today 14:27", "Sat 24 Oct 16:40");
- the first line of the message, in Quiet Ink;
- the number to ring, as an outline button with a phone icon (a `tel:` link). A callback that isn't one number is shown as written;
- for admins, "Mark as returned" (outline, no confirmation: the call's own page undoes it, "Returned ✓ · Undo").

It lists five at most, then "N more waiting", with "All messages →" leading to the call logs.

### Knowledge page
Settings → Organisation → Knowledge. Plain sections on hairline cards, with no new tile or chart.

- **Source states** are a dot plus a plain word: Ready, Read with gaps, Couldn't read, Reading…. The API's detail line sits beneath in Caption. While reading, only the progress is shown.
- **Not read** pages in a link's pages sheet are a dot plus the word too (a warning dot, "Not read", then the reason), never colour alone.
- **Remove** buttons use the Destructive variant. Update, Dismiss and the other row actions stay outline or ghost.
- **Errors** sit inline under the control that caused them, with a live region. The page raises no toast for them. Focus returns to a sensible control after a remove or a closed sheet.

### Danger zone
The pattern for actions that erase for good. It is at the foot of an organisation's Data retention page (super admins only): Clear history and Remove organisation. It is also at the foot of a report template's page, for those who can change it, with one row: Delete template.

- **The card:** a hairline card like the settings sections, titled "Danger zone", with a 30% Destructive Red hairline instead of the usual one. Nothing else on it is red except the buttons.
- **A row per action,** divided by hairlines: the action's name in semibold, one plain sentence in Quiet Ink saying what goes and what stays, and a Destructive button on the right ("Clear history…", "Remove organisation…"; stacked beneath on phones). The ellipsis says a question follows.
- **Confirm by typing the name.** The button opens an alert dialog that starts on Cancel, so Enter never erases anything. The title names the organisation, one sentence says what is erased, and a line each for anything else worth knowing first (what a clear does to the setup checklist; that earlier nightly backups keep a copy until the last {keep} backups have been replaced, with the server's configured count, or that backups aren't set up). The organisation's name is typed exactly: case counts, spaces around it don't. The danger button stays off until it matches, and while the request is out the dialog can't be closed or sent twice.
- **A precondition is said, not hidden.** Remove stays visible but off while the organisation is on, with "Switch the organisation off first." beside it, described to screen readers by that line.
- **Errors and results.** A wrong name is shown under the field; anything else (switched back on meanwhile, too many tries, no connection) sits above the buttons. No toast for errors. A clear is announced in a status line on the row once the dialog has closed; a removal leaves the page for the Organisations list and says so in a toast. Deleting a template returns to Reports with the one toast, "Deleted {name}".
- **Words:** say what is erased and that it can't be undone, in plain words; never "Are you sure?".

### Backups page
Settings → Platform → Backups (super admins). Plain hairline cards, one after another, with one save bar for the settings:
- **Where backups go:** a segmented choice (Folder · Network share · Cloud storage), then only that kind's fields. A saved password or secret key is never shown: the field shows "Saved" (a success dot and word) with an outline Change button. Change opens an empty password field, with Keep saved to undo. **Test connection** (outline, with an icon) sits under the fields with a caption saying what it does; its result is the shared test result line.
- **Encryption key**, **When and how many** (Daily · Weekly · Monthly, then the day, the time and the time zone; Keep: The last few · For some days, then the number) and **Who hears how it went** (addresses, and a checkbox for failures only).
- **After a location change**, a status box under the save bar says how many backups stayed behind and offers "Copy the existing N backups there" or "Leave them". Copying is followed in a status line.
- **Backups:** a hairline list (not a table, so it fits 390px): time, size, a dot and word (Saved / Failed), what started it, and Restore… on the right. A failed run shows its reason beneath.
- **Restore:** numbered steps in plain words (1. The backup, 2. Check it), then the checked backup's facts as term-and-value pairs, a plain paragraph when it came from another server, the current password, and a Destructive "Restore this backup…" that opens the confirm dialog (starts on Cancel; says what is replaced, that calls are cut off and that the old files are kept). While it runs: a spinner and "Restoring… Keevah will restart", then the outcome as a dot and word.

System health → This server adds the edition and the server id (monospace, an identifier). When a backup from another server was restored, a **Re-enter after moving servers** card leads the left column: one row per secret, a warning dot and its name, and an "Enter it again" link to its page.

### Roles & permissions page
Settings → Access → Roles & permissions. One hairline table card, like Members: the role's name (with a neutral "Built-in" tone badge for the five built-ins) and its description beneath, People (tabular, right), Permissions (a count, "All" for Owner and Admin; hidden on phones), and row actions on the right: a ghost Edit (or View, for a role the person can't change) and a "More actions" menu with Duplicate and, for the organisation's own roles, a destructive Delete. Deleting a role someone has says "Move its N people to another role first" as an error toast; an unused one asks first.
- **The role dialog:** Start from (a native select: Empty, then every role; only for a new role), Name, Description (optional), then one `fieldset` per group (Dashboard, Live calls, Call logs, Messages, Knowledge, Contacts, Reception, People, Reports, Integrations, Privacy, Help) with its `legend`, and a checkbox per permission with its label and a muted one-line explanation beneath (`aria-describedby`). A permission the person doesn't hold is shown disabled, with "You don't have this permission yourself, so you can't give it." under its explanation in the warning tone. A built-in opens read only, every box disabled, the description saying it can only be duplicated, and the footer has Close.
- **What they can do** (the Members dialog): a muted, bordered box under the role picker, a term-and-value list of the same groups, each with the permissions the person has after their switches, or "No access" in muted text, so what they can't do reads as plainly as what they can.

### About Keevah
`/about` (Manage in the sidebar, More on phones): one scrolling page in a 64rem column, then the manuals' reading view and the Ask for help sheet.
- **Header:** the page title with a neutral "Version 1.23.0" tone badge beside it, the description, and two actions: Read the manuals (outline, book icon) and Ask for help (primary, only with that permission). Both are 44px on phones.
- **Jump bar:** the Tabs grammar as page navigation, `nav` "On this page". It sticks under the 56px top bar on the ground, with a hairline beneath, and scrolls sideways on its own (no scrollbar) rather than wrapping; on phones it runs edge to edge. Each link is 44px tall, 14px medium in Quiet Ink. The section being read is in full ink with the 3px signage-yellow location bar under it and `aria-current="location"`: the last section whose heading has passed 40% of the screen, or the last one at the foot of the page. A chosen link keeps the marker while its heading is on screen and moves focus to that heading. Manuals closes the bar from 640px (phones have Read the manuals in the header).
- **Start here:** numbered steps in one hairline card, divided by Board Rule hairlines, side by side from 1024px; each number is a 24px round badge in the primary colour with its own text colour, in tabular figures.
- **What you can do:** hairline cards, one to three across. Each has a 36px tile with the card's 16px icon, its title, a muted line and a link with an arrow (flipped in RTL). The tile is neutral (Quiet Fill and ink), like every surface that isn't a state: green, amber, blue and violet already mean something, so a card never borrows one for decoration.
- **Latest:** the newest release in What's new carries an info tone badge reading "Latest" beside its version, never a yellow fill (yellow says "you are here").
- **The Ask for help sheet:** a side sheet from the right, up to 28rem wide, from 768px; the full screen below it. The header holds the title, "Answers come from Keevah's manuals." (from 768px), New conversation (ghost) and Close (44px on phones), and under them the notice: Caution Amber text on its wash with a 30% amber hairline, as the sheet's description. Questions are bubbles at the end edge (primary fill, its own text colour, at most 85% wide); answers at the start edge on Quiet Fill (at most 92%), as plain paragraphs and lists, never HTML. Pages the answer points to are outline buttons; under a Board Rule hairline, "From the manual:" lists the sections it came from as underlined Caption links in the reading view's link colour (the info tone's text, 4.5:1 on Quiet Fill in every theme), each opening its section in a new tab, marked with a small external-link icon and "(opens in a new tab)" in its name, so the conversation, kept only in the page's memory, stays put; the page buttons open in the same tab. Waiting shows a spinner with Stop; a problem is a Failure Red wash with Try again; a cut-short answer adds a muted italic line saying so. Suggested questions are round outline chips. Every target is 44px on phones.

**The Sticky Notice Rule.** A notice that says where what you type goes (Ask for help's "Your question is sent to Google's Gemini …") sits above the conversation and the input, outside the part that scrolls, and can't be closed: it is on screen whenever someone types.

### Live call actions
In a call's dialog under Live calls: **Take call (ext 204)** is the primary button, Send to fallback the outline one beneath it; both full width on phones. Pressing Take call shows a spinner and "Ringing your phone (ext 204)…", with a polite status line saying to answer the phone. Someone without an extension gets an inline bordered form in its place (Your extension, a hint, "Save and take call" and Cancel), which saves it and takes the call. Results are toasts. Both buttons are disabled while someone else is putting the call through, and hidden when the organisation's live transfer switch is off.

### Duration Bar
A call's length drawn to scale: a 64px by 6px round-ended track in Quiet Fill, filled in ink at 45% (80% when the call hit the maximum), beside the tabular duration. The bar hides below 640px.

### Rolling Value
The board's one motion. When a value on the board changes (a clock minute, a status word, a count), it rolls in from above: 240ms, `cubic-bezier(0.16, 1, 0.3, 1)`, translate from -60% with opacity 0. The first render does not roll; reduced motion removes it.

### Overlays
Sheets, dialogs and menus are the only other motion. A sheet slides in 200ms on the same exponential ease-out and leaves in 150ms; dialogs and menus fade in 100ms. Their scrim is a flat 20% black, never a backdrop blur. Under reduced motion they appear at once, and a spinner keeps turning, slower, since it is the only sign that something is still working.

### Named Rules
**The Fixed Row Rule.** Rows and columns never move or reorder on update; only the changed value rolls in place, so the eye finds the change without the list reshuffling.

**The Charcoal Head Rule.** Every table uses the board header strip. No light or borderless table heads.

## Do's and Don'ts

### Do:
- **Do** mark the current location and the current moment with signage yellow (#f2b705) and nothing else.
- **Do** show every organisation with the same identity plate: name, then receptionist · voice · city.
- **Do** write status as a dot plus a plain word, with the remark beside it ("until 18:00").
- **Do** use the board header strip (near-black, 0.75rem semibold uppercase at 0.06em) on every table.
- **Do** set every number in tabular figures and right-align counts.
- **Do** separate surfaces with 1px hairlines and tone; keep surfaces flat at rest.
- **Do** let a changed value roll in place (240ms, exponential ease-out) and keep everything else still.
- **Do** keep every text/background pair at WCAG 2.2 AA in both themes and run the contrast test after any colour change.
- **Do** collapse board rows into stacked items below 768px so nothing scrolls sideways at 390px.
- **Do** write a phone number grouped as it is said ("+971 50 555 0101", "04 555 0101") and keep it on one line; show an extension, another country's number or a callback in words exactly as given.
- **Do** name a call's reason with the one label list (`lib/callReasons.ts`) wherever it appears, and make a name possessive with `possessive()`: "Harbourline Logistics'", never "Logistics's".

### Don't:
- **Don't** build the admin-template pattern of a row of stat tiles over a card grid anywhere but the dashboard; elsewhere figures go in a sentence or on the board row. The dashboard's one row of headline tiles is the exception, built as in Dashboard above.
- **Don't** turn the board into an airport costume: no black flap cells, no LED or dot-matrix type, no split-flap animation.
- **Don't** make the dark theme a black "hacker" console; keep panels and rows on the slate ground.
- **Don't** add a second display face or use monospace for anything but identifiers.
- **Don't** colour a state that doesn't mean something; Closed and Deactivated stay neutral.
- **Don't** reorder, slide or re-sort board rows when data refreshes.
- **Don't** add ambient or decorative motion; loading skeletons and spinners are the only other movement.
- **Don't** use playful illustration, mascots or pastel decoration.
