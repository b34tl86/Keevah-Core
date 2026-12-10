# Themes per organisation (#22, part 2)

This builds on part 1: branding per organisation, shipped in v1.21.0 (`docs/superpowers/specs/2026-12-05-org-branding-design.md`). Part 1 gave each organisation, when a super admin allows branding:
- a logo, with an optional one for dark backgrounds;
- one brand colour, which Keevah keeps readable;
- a footer line for call emails.

**The user's choices on 2026-12-07:**
- Themes are per organisation.
- The goal is to match each company's look more closely: themes, more colours and fonts.
- Organisations can also upload their own font file.
- Each organisation gets its own sign-in page with its logo.
- That sign-in page lives at a link on the Keevah address, such as `keevah.example.com/acme`, not on a domain of its own.

Choices marked **(call)** are mine.

## Why
Clients want Keevah to look like their own tool. Their staff use it every day, and a familiar look makes the dashboard feel like part of their company, not someone else's product. A sign-in page in their own colours, with their own logo, is the first thing staff see.

**Success:** an Owner picks a theme close to the company's look, sets the brand and accent colours, chooses the company font or uploads it, and shares the branded sign-in link. Staff see their company's look from sign-in onwards, in light and dark mode, and every text stays readable.

## Goals
1. **Six ready-made themes**, each with light and dark versions:
   - Keevah, today's look and the default;
   - Corporate Blue;
   - Emerald;
   - Slate;
   - Sand;
   - High Contrast.

   A theme sets the whole palette: page, cards, borders, sidebar, text, and the success, warning and error tones.
2. **Their own colours on top of a theme:**
   - **Brand**, as today, for buttons and links;
   - **Accent**, for highlights and selected items;
   - **Sidebar**.

   Each stays readable in light and dark mode. Keevah adjusts what it must and says what it adjusted, as part 1 does for the brand colour.
3. **A typeface:**
   - one of five built in: Fira Sans (today's), Inter, IBM Plex Sans, Noto Sans and IBM Plex Sans Arabic;
   - or an uploaded font file.
4. **Their own sign-in page** at `<Keevah address>/o/<organisation short name>` (decision 1), with:
   - their logo;
   - their theme and font;
   - an optional welcome line, for example "Welcome to Acme's reception dashboard".

   The plain sign-in address keeps Keevah's own look.
5. **Call emails** use the theme's colours as well as the logo and brand colour they use today.

## Non-goals
- Renaming "Keevah" in the product, and per-organisation favicons.
- Organisations on their own domains or subdomains.
- Corner style, spacing or layout changes.
- Custom CSS or code of any kind. It isn't allowed, for security.
- A platform-wide theme for super admins. Keevah's own look stays as it is.

## Anti-goals
- Any text or control that isn't readable, in either mode or on any theme.
- A theme or font that slows the dashboard for organisations that don't use it.
- An uploaded file that can run code or carry anything but a font.
- The sign-in page revealing whether an organisation exists, or anything about it beyond what its owner chose to show.

## Constraints
- **The same permissions as part 1.** Branding is allowed per organisation by a super admin. It's changed by Owners and Admins and anyone given **Manage branding**, and every change is audited.
- **The 200 KB budget for initial JS.** Built-in fonts are bundled with Keevah, not fetched from Google, so they work on servers with no internet access. They load only when an organisation uses them. The default Fira Sans stays as it is.
- **Readability is checked the way part 1 does it:** OKLCH adjustment, mirrored in Python and TypeScript, with pinned vectors. High Contrast must reach at least 7:1 for body text.

## Approaches considered
- **A. Themes as fixed sets of token values, layered under the organisation's own colours. Chosen.** Each theme is a table of light and dark values for the existing CSS variables. The organisation's brand, accent and sidebar colours replace the matching variables after readability checks, and the result is applied the way part 1 applies the brand colour (`<style id="org-brand">` and the first-paint cache). No component changes.
- **B. Free-form colour pickers for every variable.** Rejected: too many ways to make an unreadable dashboard, and much harder to keep readable automatically.
- **C. Theme stylesheets loaded per organisation.** Rejected: separate files to keep in step with every component change, and a flash of the wrong theme on first paint.

## Design

### Settings → Branding
- **The theme picker** shows the six themes as swatches, each with a light and dark preview. The current one is marked, and choosing one shows it in the live preview at once.
- **Colours:** Brand (today's field), Accent and Sidebar. Each is optional; blank uses the theme's own. Under each, Keevah says what it adjusted, for example "Darkened a little so white text on it stays readable".
- **Typeface:**
  - a list of the five built-in fonts, each shown in its own face;
  - **Upload a font**, one file in `.woff2` or `.woff`, at most 500 KB, for regular weight with an optional bold.
- **Sign-in page:**
  - the link, `<Keevah address>/o/<short name>`, with **Copy link**;
  - an optional **Welcome line**, plain text of at most 120 characters;
  - **Preview sign-in page**.
- **The live preview** gains the sign-in page and switches light/dark and desktop/phone.

Changes apply only on **Save**, as they do today.

### Uploaded fonts (call)
- **Accepted:** `.woff2` and `.woff` only. The file is checked by its signature, not just its name. Keevah decodes it, rejects anything that isn't a valid font, and stores a re-encoded copy, the way logos are re-encoded.
- **Licence:** a confirmation box, "We have the right to use this font".
- **Serving:** the font is served from Keevah with a long cache and a content hash in the name. It's loaded only by that organisation's users and on its sign-in page.
- **Fallback:** if the font file fails to load, the theme's fallback stack is used. Text never disappears.

### The sign-in page
- **Unknown links:** `/o/<short name>` for an unknown or inactive organisation, or one without branding allowed, shows the plain Keevah sign-in page. It looks the same as a real organisation without branding, so nobody can tell whether a name exists.
- **What the page shows:** only the logo, theme, font and welcome line. No organisation name unless it's in the logo or welcome line, and no other details.
- **Signing in works exactly as today.** After sign-in, the person lands in their own organisation. A person who belongs to several organisations still lands where they normally would, so the link is only a look.
- **Speed:** the branded look is fetched by a small public endpoint by short name. It's cached, and nothing loads before the first paint.

### Emails
Call emails take the theme's brand and header colours, as well as the logo and footer line they already use.

### Audit and limits
- **Audit:** `branding.theme_changed`, `branding.font_uploaded`, `branding.font_removed` and `branding.signin_changed`, alongside part 1's actions.
- **Limits:** one uploaded font per organisation (regular plus optional bold), and a 120-character welcome line.

## Delivery (call)
Two pull requests:
1. **Themes, colours and fonts** for the dashboard and emails, including uploaded fonts.
2. **The sign-in page** at `/<short name>`, with the welcome line and its preview.

## Left to the builder
- The exact colour values for each theme, chosen to pass the readability checks in both modes.
- How bundled fonts are split so each loads only when used.
- How the first-paint cache (`ng:brand:last`) is extended to carry the theme and font.
- The public branding endpoint's caching, and its rate limit.

## Decisions from the builder check (all calls)
1. **The link.**
   - **Address:** the sign-in link is `<Keevah address>/o/<short name>`, for example `keevah.example.com/o/acme`. The `/o/` prefix keeps organisation names from ever clashing with Keevah's own pages (`/settings`, `/reports`, …).
   - **Short name:** the organisation's existing short name (the `subdomain` field). It's unique, and only super admins can change it. Changing it changes the link, and the Branding page shows the new link.
2. **Accent** replaces the quiet highlight colour: hover, focus fills and highlighted menu items. The yellow "you are here" marker and the focus rings stay Keevah's yellow, as part 1 ruled. They're the wayfinding signal.
3. **First paint on the sign-in page.**
   - **The stylesheet:** the page links a same-origin stylesheet, `/o/<short name>/theme.css`, so the look is in place before the page draws.
   - **Unknown names:** for an unknown name, or an organisation without branding, the stylesheet is empty but otherwise identical (same status, same headers), so it doesn't reveal which names exist.
   - **Security policy:** there are no inline scripts or styles, so the CSP stays as it is.
4. **Organisations already branded in v1.21.0 see no change on upgrade.**
   - A blank Sidebar colour follows Brand in light mode, as today.
   - In dark mode the sidebar uses the theme's dark sidebar, as part 1 does with Keevah's slate.
   - Existing organisations start on the Keevah theme.
5. **Getting back to the branded page.**
   - The browser remembers the organisation's link after a branded sign-in (in the same local cache as part 1's first paint). Sign-out and an expired session return there.
   - The forgot-password, set-password and two-step pages keep the look when reached from it.
   - Invites for an organisation with branding link to its branded set-password page.
   - The plain `/login` keeps Keevah's look.
6. **Font weights.**
   - **Files:** an upload can be one variable font, or up to four files for 400, 500, 600 and 700.
   - **Missing weights** use the nearest one provided, with 500 falling back to 400 and 600 to 700. The browser never fakes bold.
   - **Limits:** at most 500 KB per file and 1.5 MB in total.
7. **High Contrast keeps 7:1.** On the High Contrast theme, the organisation's own colours are adjusted until body text on them reaches at least 7:1, not 4.5:1. The readability checks take the theme's own surfaces, not only Keevah's, so a theme change recomputes the adjusted values.
8. **Smaller decisions.**
   - **Emails:** with a theme but no brand colour, the theme's brand colour heads emails.
   - **Backups:** organisation exports and backups include the theme, colours, welcome line and font files, as they include logos.
   - **Dependencies:** font checking adds `fontTools` and `brotli` to the backend requirements.
