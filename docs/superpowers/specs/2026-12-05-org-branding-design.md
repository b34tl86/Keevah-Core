# Branding per organisation (#22, option B)

The user chose **option B** on 2026-12-05: per-organisation branding with a logo, branded emails, and one brand colour checked for readability. Choices marked **(call)** are mine.

## Why
Organisations want Keevah to look like theirs: their logo on the dashboard their staff use, and their logo and colour on the emails their staff receive. One brand colour gives that recognition without letting an organisation make the dashboard hard to read.

## Goals
1. **Logo.** An organisation uploads its logo, and an optional second version for dark backgrounds. Its members see it in the top bar and at the top of the sidebar. A super admin looking at that organisation sees it too.
2. **Brand colour.** One brand colour is used on:
   - the main buttons;
   - the sidebar and the phone tab bar, in the light theme;
   - the main buttons only, in the dark theme.
3. **Emails** for that organisation carry the logo, the brand colour as the header and an optional footer line. This covers the HTML call emails: call summaries, a call emailed to a member, and colleague and return-call emails. Invites and alerts are plain-text system mail with no header, so they stay as they are **(call, found while planning)**.
4. **Readability is guaranteed.** Keevah adjusts a colour until it meets WCAG AA. Green, amber and red still mean status only, and the yellow "you are here" marker and focus rings stay as they are.
5. **Who controls it.**
   - A super admin switches branding on per organisation ("Allow branding"). It's off by default.
   - Inside the organisation, a new **Manage branding** permission controls who can change it.
   - Every change goes in the audit log.

## Non-goals
- Ready-made themes, full colour sets, fonts, corner roundness and density. That's option C, kept for later.
- A branded sign-in page. People sign in before Keevah knows their organisation, so it stays Keevah's.
- Platform-wide white-labelling, such as renaming "Keevah" everywhere.
- Custom CSS. That's not allowed, for security.

## Anti-goals
- A brand colour that makes a button, a link or the sidebar unreadable in either theme.
- A logo that can carry scripts, or that leaks to another organisation.

## Design

### Settings → Organisation → Branding
The page shows for people with Manage branding, in an organisation where branding is allowed. Otherwise it explains that a super admin must allow branding.

The fields:
- **Logo.** PNG, JPEG or WebP, up to 256 KB, shown at up to 160 × 40 px. **SVG isn't accepted (call)**, because it can carry scripts and raster logos are enough.
- **Logo for dark backgrounds.** Optional, with the same rules. Without it, the dark theme shows the main logo on a light plate.
- **Brand colour.** A colour picker and a hex field, with "Reset to Keevah's colours".
- **Email footer line.** Optional plain text, up to 200 characters, for example "Al Noor Clinic · 04 123 4567".
- **Preview.** A small preview shows the top bar, the sidebar, a main button and an email header, in light and dark. Nothing changes for anyone until **Save**.

### The colour rule (call)
- **Light theme:**
  - The brand colour fills the main buttons, the sidebar and the phone tab bar, with white text.
  - If white text on the colour falls below 4.5:1, Keevah darkens the colour in OKLCH, keeping its hue, until it passes. It shows "Adjusted to #xxxxxx so text stays readable".
- **Dark theme:**
  - The brand colour fills the main buttons, with dark text (#14181d).
  - Keevah lightens it until it reaches 4.5:1.
  - The sidebar stays Keevah's dark slate.
- **Unchanged in both themes:** the focus ring, the yellow wayfinding bar, the state colours and the chart colours.
- **Storage.** The colour is stored as given. The adjusted light and dark values are worked out on the server, so the dashboard and the emails use the same values.
- **Delivery.** The dashboard gets them with `/auth/me` for the active organisation, and sets the CSS variables `--primary` and `--sidebar` (light), and `--primary` (dark), before the page draws, so there's no flash of the default colours.

### Emails
- **Header.** The organisation's logo replaces "Keevah AI Receptionist". The logo is embedded in the email as an inline image (CID), not linked, so email clients show it without fetching anything (call).
- **Colours.** The header background is the adjusted light brand colour with white text. Without branding, emails look exactly as they do today.
- **Footer.** The footer line, when set, goes above the existing footer.

### Data
- **Tenant fields:**
  - `branding_allowed` (bool, default false), set by super admins only;
  - `brand_color` (nullable `#rrggbb`);
  - `email_footer` (nullable text).
- **Logos.** A new table, `brand_logos`: tenant_id, variant (`light` or `dark`), content_type, bytes, updated_at. At most one per variant.
- **Upload checks.** The content type is checked against the file's own bytes, not the name. Images are decoded and re-encoded server-side (Pillow), which strips metadata and anything hidden. Files over 256 KB or 2000 px on a side are refused.
- **Serving.** `GET /api/branding/logo/{variant}` is scoped to the active organisation (the same rule as `/auth/me`), with `Cache-Control: private` and a version in the URL so changes show at once.
- **Backups and exports.** The logos and fields are included in organisation backups and exports.

### Permissions and audit
- **New capability** `branding.manage`:
  - granted to Owner and Admin by default;
  - grantable to one person as extra access (#60), following `PERSON_GRANTABLE`;
  - with a row in the permission matrix tests.
- **Turning branding off.** `branding_allowed` is changed only by super admins, under Settings → Phone system → Organisation, next to "Appointments for this organisation". Turning it off hides the branding but keeps it, so turning it back on restores it.
- **Audit events:**
  - `tenant.branding_updated`, with `changes` covering the colour, footer and "logo changed or removed";
  - `tenant.branding_allowed`.

## Approaches considered
- **A. Logo and emails only.** Smallest, but the dashboard wouldn't feel like theirs.
- **B. A plus one brand colour, with a readability guarantee.** Chosen.
- **C. A full theme per organisation.** Several times the work, and it risks unreadable dashboards.

## Left to the builder
- How the colour adjustment is coded, using OKLCH maths in Python with a matching TypeScript copy for the preview, or the preview asking the server.
- Where the logo sits exactly in the top bar and sidebar, following DESIGN.md's identity plate.

## Verification
- **Backend:**
  - Branding is refused unless allowed, and needs `branding.manage`.
  - SVG and spoofed files are refused, and oversized files too.
  - Images are re-encoded.
  - Another organisation's logo is never served.
  - Contrast adjustment is checked with a light yellow (lightened) and a dark navy (unchanged).
  - Emails carry the CID logo and header colour.
  - Backups include branding.
  - The audit events are recorded.
  - The permission matrix covers the new routes.
- **Frontend:**
  - The Branding page validates the colour and shows "Adjusted to …".
  - The preview updates, and nothing applies until Save.
  - The theme loads with no flash.
  - The contrast test includes adjusted brand colours.
- **By hand:** brand an organisation, then check the dashboard in light and dark, on desktop and phone, plus a summary email in Gmail and Outlook.
