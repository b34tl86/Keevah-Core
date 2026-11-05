# Searching settings

**Status:** draft for review, 2026-11-05. The user chose: **every setting, and picking one jumps to it**.

Settings are spread over about a dozen pages, and Reception settings alone has nine sections. People have to know where a setting lives to find it. This adds a search that finds any setting by what it's called or what it's for, and opens it.

## Goals

1. **Where:** a search box at the top of the Settings menu (the sidebar on wide screens, above the page menu on phones). **Ctrl+K** (**⌘K** on a Mac) opens the same search from any page of the dashboard.
2. **What it finds:** every setting a person can change: each field, each section and each page. For example:
   - "voice", "ring", "opening hours", "transcript", "SMTP", "2-step", "password rules", "fallback", "staff", "retention".
   - Words people use that aren't the label also work: "timezone", "email server", "business hours", "transfer", "smtp password".
3. **What a result shows:** the setting's name and where it lives, for example "Ring a person for · Reception settings › Call handling". The best matches come first, at most 12.
4. **Picking one** opens that page (keeping the organisation a super admin has picked), scrolls to the section, focuses the field and highlights it for a moment, so the eye finds it.
5. **Only what the person can open:**
   - Admins don't see super-admin settings (subdomain, phone system wiring, the Platform pages).
   - Viewers see only My account.
   - A super admin who hasn't picked an organisation lands on the first one, as Settings does today.
6. **Keyboard and screen readers:** the combobox pattern. Arrow keys move through the results, Enter opens one, and Esc closes the search. The number of results is announced, and "No settings match 'xyz'" is said when nothing matches.

## Non-goals

- Searching the values people have saved (a department's name, a user's email, a knowledge note): it finds settings, not data.
- Searching call logs or the audit log.
- Correcting typos beyond case and accents ("Telefono" finds nothing).
- A search on the server: the list of settings ships with the dashboard.

## Design

- **One list of settings,** `frontend/src/features/settings-search/index.ts`. Each entry has:
  - a label, its words (synonyms), and where it lives (page, section);
  - a target: a page path plus an element id (a section's id, or a field's id);
  - the roles that can open it, and whether it's scoped to one organisation (`?tenant_id=`).

  Labels are the words on the page, so the search and the page say the same thing.
- **Matching:** case and accents are ignored, and every word typed must match the start of a word in the label, the section, the page or the synonyms. Matches rank in this order: the label starts with what was typed, a word of the label does, a section or page does, a synonym does. Ties go in page order.
- **Jumping:** navigate to `path#id`. The existing `useScrollToHash` is extended so that when the id is a field, it's focused (no scroll jump on phones) and given a two-second highlight ring, which is left out under `prefers-reduced-motion`. A field inside a closed or conditional part (such as opening hours while they're off) targets its section instead.
- **Keeping the list true:** a test renders each settings page and checks that every entry's target id exists there. If a field is renamed or moved, the test fails, rather than the search quietly leading nowhere.
- **The search box:** built from the existing Dialog, Input and listbox pieces; no new library.

## Testing

- **Matching:** prefixes, accents, several words, synonyms, ranking order, the 12-result limit, and filtering by role (admin, viewer, super admin).
- **Every entry's target exists on its page** (the test above).
- **The page:** typing in the Settings menu's box and picking "Ring a person for" opens Reception settings, with that field focused. Ctrl+K opens the search on the dashboard. Esc closes it and returns focus. A viewer sees only My account entries.
