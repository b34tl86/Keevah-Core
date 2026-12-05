# Phone layout (#56)

The user chose **Option B** on 2026-12-05, from the mockups on the canvas "Keevah phone layout". Choices marked **(call)** are mine.

## Why
People use Keevah on a phone when they're away from their desk. Mostly they take or redirect a live call, return a message, or check what a caller wanted. Today the phone layout is the desktop page squeezed into one column:
- live calls and the key numbers are two screens down;
- the navigation is the desktop sidebar behind a toggle;
- the tables need sideways scrolling.

Success means those jobs take one hand and two taps.

## Goals
1. **Navigation.** Phones get a bottom tab bar, plus a live strip that follows you to every page.
2. **The dashboard's first screen** shows what needs you.
3. **Tables become rows**, with find and filter.
4. **A call opens** with its message and summary first, and the actions fixed at the bottom.
5. **Settings** become a grouped list, with Save always reachable.
6. **Every page** has no sideways scrolling at 360 px. Tap targets are at least 44 px. Dark mode, large text, screen readers and right-to-left all work. The app can be added to the home screen.

## Non-goals
- Push notifications and working offline. They can follow later; this change has no service worker.
- Native apps.
- Changes to the desktop layout.
- Arabic translations of the interface. That's #33; this change only makes the layout work right to left.
- New find and sort features for long tables. That's #53; phones get the filters each page already has.

## Anti-goals
- A phone layout that hides something a person can do on desktop.
- A strip that pops up and covers what you're reading.

## Breakpoints (call)
- **Phones, below 768 px:** the tab bar and live strip. There's no sidebar.
- **Tablets and desktop, 768 px and up:** unchanged.

## Design (Option B)

### The shell on phones
- **Top bar, 52 px.**
  - The organisation switcher and the account menu.
  - The clock and theme switch move into the account menu.
  - The sidebar toggle is hidden.
- **Tab bar.** It's fixed to the bottom, 64 px tall plus the safe-area inset, on Sign-Panel Charcoal.
  - The tabs are **Dashboard, Calls, Messages and More**.
  - The current tab gets Sign-Panel Active, white semibold text, and the 3 px signage-yellow bar along its top edge. That follows the Wayfinding Rule.
  - Messages shows a badge with the number to return.
  - A tab the person can't use is left out, following the same capability rules as the sidebar (`navItemVisible`).
- **Messages (call).** This is a new page, `/messages`, listing every message to return. It uses the same rows and data as the dashboard's "Messages to return". Whether the API returns all of them or only the first few, the plan checks and adds paging where needed.
- **More.** A page that lists every other nav item the person can use, grouped like the sidebar: Appointments, Reports, Settings, Audit log, System health and My account.

### The live strip
- **When it shows.** While at least one call is live in scope, and the person can see live calls, a strip sits directly above the tab bar on every page.
  - It's 60 px tall, in Board Head Black with a 4 px signage-yellow bar on the start edge, for "now".
  - It reads "N on the line now". Under that is the call that most needs someone: a waiting caller first, otherwise the longest call, with its time running. "Take" shows on the right.
- **Opening it.** Tapping the strip opens a bottom sheet of live call cards, using the existing LiveCall data with `TakeCall` and `SendToFallback`.
  - Each card has a 48 px "Take the call" and "Send to fallback".
  - Status chips: Waiting for staff, With Keeva, Warm transfer, plus the department or person.
  - The sheet closes on swipe down, Escape or its close button.
- **When it hides.** The strip disappears when nobody is on the line. The page then gains the space back with no jump: the strip's height is reserved only while it shows, and it slides out in 150 ms. With reduced motion, it doesn't slide.
- **Data.** It uses the same query and polling as the dashboard's Live calls, so there's one fetch.
  - For operators, it shows live calls across every organisation in the current scope.
  - "Take" appears only where `TakeCall` would show today (calls.take and live transfers allowed). Otherwise the strip opens the sheet, which says what's happening without the action.
- **Screen readers.**
  - The strip is one button named "N on the line now. Open live calls".
  - A polite live region announces a change in the count, at most once every 10 seconds (call).
  - The sheet is a modal dialog.
- **The dashboard on phones** hides its Live calls card, because the strip replaces it.

### The dashboard's first screen on phones
1. The title and one period control, "Today ▾". It's a menu with the quick dates and "Dates…", which opens the existing calendar.
2. One line of opening hours, "Open · until 21:00", with the status pill and the day strip. Tapping it opens the hours detail.
3. Messages to return.
4. The headline tiles as three compact tiles in a row (Calls, Handled, Avg call), each label kept on one line. The other two tiles follow as a second row.
5. The remaining sections in today's phone order.

The group dashboard for operators follows the same order. By organisation becomes rows, as below.

### Lists instead of tables (below 768 px)
- **Which tables.** Call logs, Messages, Members, Departments, Staff directory, Contacts, Appointments, Audit log and the Tenants list render each record as a one-line row. Desktop keeps the board table.
- **Call logs rows** show:
  - the time;
  - the name and the reason, which is cut short with an ellipsis if it doesn't fit;
  - the outcome pill and the duration.
- **Filters.** A find box with a Filter button that opens a sheet holding that page's existing filters. Active filters show as removable chips.
- **Swipe actions.**
  - On Call logs and Messages, swiping a row left shows "Call back" (a `tel:` link) and "Mark returned", with calls.mark_returned.
  - Swiping is never the only way to do something. The call's page has the same two actions, and each row has an actions menu for keyboards and screen readers (call).

### A call on phones
- `CallDetailSheet` opens full screen, in this order:
  1. the caller and their status;
  2. the Message;
  3. the Summary, in English, noting the spoken language;
  4. the Transcript, folded, with its translation;
  5. the Details.
- A fixed action bar holds "Call back" and "Mark returned", or "Mark as waiting" when it's already returned. That makes marking a message returned two taps from a list.

### Settings on phones
- `/settings` on a phone is the grouped list: the rail's groups, one row per page, and the current value where there's a short one. The find box (settings search) is at the top.
- Each settings page has a back link to the list.
- The save bar is fixed at the bottom, above the tab bar.
- Fields:
  - one field per row;
  - `inputmode` and `type` set for keyboards: numeric for extensions and PINs, email, tel;
  - 16 px input text, so phones don't zoom.

### Throughout
- **Safe areas.** Spacing uses logical properties (`padding-inline-start`) so right-to-left mirrors cleanly, and `env(safe-area-inset-*)` is applied to the tab bar, the strip, the sheets and the save bar.
- **No sideways scrolling.** A test renders every route at 360 px and checks that `document.documentElement.scrollWidth` is at most 360.
- **Add to home screen (call).** A web app manifest with Keevah's name, icons (192, 512 and maskable) and `theme_color` set to Sign-Panel Charcoal. Also the `apple-touch-icon` and `display: standalone`. There's no service worker.
- **DESIGN.md** gets a "Phones" section: the tab bar, the live strip, list rows and the breakpoints.

## Decisions from the builder check (all calls)
1. **One live stream.** `useLiveCalls` (the `/api/events/calls` stream) moves into a provider in the shell.
   - The strip, the sheet and the dashboard all read from that provider, and its `onCallEnded` refresh lives there.
   - It runs on every page for anyone who can see live calls. That's the same capability that gates the dashboard's Live calls today, and the plan names it from `LiveCalls.tsx`.
2. **Messages paging.** `GET /api/call-logs/messages` gains `offset`, and the page has a "Load more" button that loads 25 at a time.
   - This is the one backend change in #56, with tests for scope and paging.
3. **Messages badge.** It shows `MessagePage.total`, displayed as "99+" above 99.
   - It's refreshed by the existing call-log query invalidation, plus once a minute.
   - For operators, it counts across the current scope: one organisation, or all of them.
4. **Who sees Messages.**
   - The tab and the `/messages` route need `calls.view`, the same capability as Call logs, and that includes operators.
   - `/messages` works at every width, but it's added to the sidebar only on phones, through the More page. So the desktop sidebar is unchanged.
5. **Tabs and roles.**
   - A tab the person can't use is dropped, and the remaining tabs share the width.
   - More is always there, because it holds My account at the least.
   - The Dashboard tab points to whatever `/` is for that person: the group dashboard or the Overview.
6. **More's contents.** Every `NAV_GROUPS` item the person can use, except the ones already in tabs, in the sidebar's groups, plus My account at the end.
7. **Tablets.** No change. The sidebar keeps today's behaviour from 768 px. The "starting collapsed" line and "two columns on tablets" are dropped, so 768 px and up is untouched.
8. **Top bar.** It stays 56 px. On phones, the clock and theme switch move into the account menu: the theme becomes three menu items, and the clock is the menu's first line. A long organisation name is cut short with an ellipsis.
9. **Which call the strip shows.**
   - It shows the caller who has been waiting longest. With nobody waiting, it shows the longest call.
   - "Take" acts on that one call, using that call's own organisation and the existing `TakeCall` rules. That includes operators, on the organisation of each call.
10. **Stacking, from the bottom of the screen up:**
    1. the tab bar;
    2. a page's own fixed bar (the settings save bar);
    3. the live strip.

    The page reserves space for whatever is showing. The full-screen call view and the sheets cover the strip and the tab bar.
11. **The sheet.** On phones it replaces `LiveCallDialog` and reuses its card content and the same actions. Desktop keeps the dialog.
12. **Row actions.**
    - "Mark returned" shows only on calls that ended in a message, for people with calls.mark_returned. There's no confirmation, and an "Undo" toast instead.
    - "Call back" uses the callback number when there is one, otherwise the caller ID, and is hidden when there's neither.
13. **Rows for other tables.**
    - The plan gives each one its fields: its primary name, a secondary line, and its status or role.
    - Every action a desktop row has stays reachable from the row's actions menu.
    - The find box appears only where the page already has search. The Filter sheet holds exactly the filters the page has today.
14. **The settings list** shows page names only, with no current values. Today's redirect for a person with a single settings page stays, and the unsaved-changes prompt keeps working.
15. **The dashboard pieces map to existing components:**
    - The "Today ▾" menu replaces the quick-date buttons and the Dates button on phones.
    - The hours line reuses the day strip, and tapping it scrolls to the hours section.
    - The tiles are the existing headline tiles.
16. **The call view.**
    - Full screen is a phone mode of `CallDetailSheet`, not a new route.
    - The Summary is #54's English summary, already built.
    - The action bar shows only the actions the person can use, and is hidden when there are none.
17. **360 px check.** jsdom can't measure layout, so this is a Playwright script run by hand before the PR, not in CI, to protect the Actions storage quota. It covers every route as a member and as an operator, with long names in the data.
18. **Add to home screen.**
    - The manifest uses `name` and `short_name` "Keevah", `start_url` and `scope` "/", `display` standalone, and `theme_color` #262b33.
    - The PNG icons are generated once from `favicon.svg` and committed to `frontend/public`.
    - The plan checks how FastAPI serves `/manifest.webmanifest` and the icons.
19. **Right to left.** Only the new shell, strip, sheet and row components use logical properties. A full pass over the codebase belongs with #33. Chevrons and the swipe direction mirror under `dir="rtl"`, which is checked by hand.
20. **Colours.** Every colour comes from tokens that already exist in DESIGN.md and index.css: Sign-Panel Charcoal and Active, Board Head Black, wayfinding yellow and the tones. There are no new colours.
21. **The announcement** says each change in the count, including "Nobody on the line", with the last change in any 10-second window spoken at its end. With reduced motion, the strip appears and goes without sliding.
22. **Accessibility and checks.**
    - The tab bar is a `nav` labelled "Main". Focus order is the page, then the strip, then the tab bar.
    - Right-to-left, large text, dark mode and 44 px targets are checked by hand.
    - A live call for testing is made on the real phone system or with the existing test fixtures.

## Delivery (call)
Three pull requests, each usable on its own:
1. The phone shell, the live strip and sheet, the Messages page and paging, and More.
2. The dashboard's first screen, the call view, and Call logs and Messages as rows with filters and swipe.
3. The other tables as rows, settings on phones, the manifest, and the DESIGN.md and README updates.

## Approaches considered
- **A: five tabs, with Live as its own tab.** It's simple and matches the issue as written. But it spends a tab on something that's usually empty, and taking a call means leaving the page you're on.
- **B: four tabs plus a live strip.** Chosen. "Take" is one tap from every page and disappears when it isn't needed.
- **C: a "now" board with a menu sheet.** It has the most content room, but costs one more tap for every move between pages.

## Left to the builder
- Component structure, including whether the list rows share one `ResponsiveList`.
- How the existing table pages switch between rows and table: a `useIsMobile` hook already backs the sidebar.
- The swipe gesture implementation, with no new dependency unless it's small and maintained.
- Icon artwork for the manifest, generated from `favicon.svg`.

## Verification
- **Unit tests (vitest):**
  - The tab bar shows only the tabs a person can use.
  - The strip appears and disappears with the live count.
  - "Take" shows only with calls.take.
  - The sheet opens and closes, and Escape closes it.
  - Messages lists every message to return.
  - Mark returned works from a row action and from the call page.
- **Layout check:** every route at 360 px has no sideways scroll; this is a test.
- **Contrast:** the new tokens are added to the contrast test.
- **By hand on a real phone (iPhone and Android):**
  - Take a live call from the strip on the Call logs page.
  - Mark a message returned in two taps.
  - Check right-to-left with `dir="rtl"`, large text, and VoiceOver/TalkBack on the strip and the sheet.
  - Add to the home screen.
- **README:** phone-width screenshots are updated.
