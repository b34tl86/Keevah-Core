# Themes per organisation, PR 1: themes, colours and fonts (#22, part 2) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An organisation with branding allowed picks one of six themes, sets optional Accent and Sidebar colours on top of its Brand colour, and picks one of five built-in typefaces or uploads its own font. The dashboard (light and dark, desktop and phone) and its call emails wear the result, and every text stays readable.

**Architecture:**
- **Themes** are fixed tables of values for existing CSS variables, held in Python (`backend/services/themes.py`) and mirrored to `frontend/src/lib/themes.json` for the dashboard. A test keeps the two equal.
- **Readability.** Part 1's OKLCH adjustment now takes the theme's own surfaces and ratio. The server works out the adjusted colours. `/auth/me` carries them with the theme key and font.
- **Applying it.** `applyBranding` writes the theme's variables plus the organisation's colours and font into the same `<style id="org-brand">`, and caches the resolved values (format v2) in `ng:brand:last` for first paint.
- **Fonts.** Bundled fonts are lazy stylesheets linked only when chosen. Uploaded fonts are checked with fontTools, stored re-encoded as WOFF2 in a `brand_fonts` table (mirroring `brand_logos`), and served with a content hash.

**Tech Stack:** FastAPI, SQLAlchemy (`_ensure_column`), fontTools and brotli (new), Pillow (existing), React 19, TanStack Query, react-hook-form with zod, Vite 8 (`?url` imports), @fontsource packages (new), vitest with MSW, and pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-org-themes-design.md`. This plan covers **Delivery PR 1 only**. The sign-in page at `/o/<short name>` (`/o/<short name>/theme.css`, the welcome line UI, `branding.signin_changed`, the remembered link) is PR 2. Read "Decisions from the builder check" 2, 4, 6, 7 and 8. Part 1 is `docs/superpowers/specs/2026-12-05-org-branding-design.md` and `docs/superpowers/plans/2026-12-05-org-branding.md`.

## Architecture decisions

1. **Theme tables.**
   - **Where they live.** The canonical table is `backend/services/themes.py` → `THEMES`. `python -m backend.services.themes` writes `frontend/src/lib/themes.json`, which `frontend/src/theme/themes.ts` types and exports. `tests/test_frontend_themes.py` asserts the JSON equals `THEMES`. This is the `role-caps.json` precedent.
   - **Why Python holds the full table, not a subset for emails:** PR 2's `/o/<short name>/theme.css` is rendered by the server and needs every value.
   - **Keys, in picker order:** `keevah`, `corporate_blue`, `emerald`, `slate`, `sand`, `high_contrast`.
   - **Each entry:** `{"label": str, "ratio": 4.5 | 7.0, "light": {var: "#rrggbb"}, "dark": {var: "#rrggbb"}}`. `ratio` is 7.0 for `high_contrast` only.
   - **The variables a theme sets, the same 32 in light and dark (`THEME_VARS`):**
     - `background`, `foreground`, `card`, `card-foreground`, `popover`, `popover-foreground`;
     - `primary`, `primary-foreground`, `secondary`, `secondary-foreground`, `muted`, `muted-foreground`, `accent`, `accent-foreground`;
     - `destructive`, `border`, `input`;
     - `sidebar`, `sidebar-foreground`, `sidebar-muted-foreground`, `sidebar-accent`, `sidebar-accent-foreground`, `sidebar-border`;
     - `board-head`, `board-head-foreground`, `board-rule`;
     - `tone-success-bg`, `tone-success-fg`, `tone-warning-bg`, `tone-warning-fg`, `tone-danger-bg`, `tone-danger-fg`.
   - **Never set by a theme** (part 1 and builder-check decision 2): `ring`, `wayfinding`, `sidebar-primary`, `sidebar-primary-foreground`, `sidebar-ring`, `strip-open`, `series-*`, `heat-*`, `tone-info|violet|indigo|neutral-*` and `radius`.
   - **The `keevah` entry** holds today's `index.css` values exactly, and a test pins that. It is never written into the style element, because `index.css` already holds it.
2. **The readability adjustment, generalised.**
   - Every adjuster takes a theme key and uses that theme's surfaces and ratio `r` (4.5, or 7 for High Contrast). With the default `"keevah"`, every part 1 result is unchanged, and the part 1 vectors are kept.
   - **Brand, light:** darken until `light.primary-foreground` on it, and it on `light.background` and `light.card`, reach `r`.
   - **Brand, dark:** lighten until `dark.primary-foreground` on it, and it on `dark.background`, `dark.card` and `dark.popover`, reach `r`.
   - **Sidebar, light:** darken until white reaches `max(7, r)`. This is the Sidebar colour, else Brand, as in part 1.
   - **Accent, light:** lighten until `light.accent-foreground` on it reaches `r`.
   - **Accent, dark:** darken until `dark.accent-foreground` on it reaches `r`.
   - A theme change recomputes everything, because the stored colours are the raw ones.
3. **Bundled fonts.**
   - **New dependencies, pinned exact like `@fontsource/fira-sans`:** `@fontsource/inter`, `@fontsource/ibm-plex-sans`, `@fontsource/noto-sans` and `@fontsource/ibm-plex-sans-arabic`. None of them is in `package.json` today.
   - **What's imported:** each font's `400.css`, `500.css`, `600.css` and `700.css`, as `?url` imports in `frontend/src/theme/fonts.ts`. Vite emits each as a processed, hashed CSS asset, with its WOFF2 files hashed too. The JS carries only 16 URL strings.
   - **Loading:** applying a font appends `<link rel="stylesheet" data-org-font>` elements for its four sheets. Fontsource's `unicode-range` and `font-display: swap` mean only the subsets actually used download, and text shows at once in the fallback.
   - **Fira Sans** stays imported statically in `index.css`, unchanged.
   - **The budget is enforced by a check:** `scripts/check-build.mjs` fails if a stylesheet linked from `index.html` declares any non-Fira bundled family, and still enforces 200 KB initial JS. `themes.json` adds about 3 KB gzip to the initial JS, which is the only growth.
4. **Uploaded fonts.**
   - **Dependencies:** `fonttools` and `brotli`, pinned exact in `requirements.txt`.
   - **Accepted:** the first 4 bytes are `wOF2` or `wOFF`, and the name is ignored. The header's `totalSfntSize` (uint32 big-endian at offset 16, in both formats) must be ≤ 8 MB, to refuse decompression bombs before decoding.
   - **Checked:** `TTFont` parses the file, and it must have `cmap`, `head`, `hhea`, `hmtx`, `maxp`, `name`, `OS/2`, `post`, and `glyf`+`loca` or `CFF `/`CFF2`.
   - **Stripped:**
     - Every table outside an allowlist is dropped. The allowlist is the required tables plus `kern`, `GDEF`, `GPOS`, `GSUB`, `BASE`, `VORG`, `fvar`, `gvar`, `avar`, `STAT`, `HVAR`, `MVAR` and `gasp`. So `SVG `, `sbix`, `CBDT`, `DSIG`, `meta` and the rest go.
     - All TrueType hinting goes: `fpgm`, `prep`, `cvt `, `cvar`, `hdmx`, `VDMX` and `LTSH`, plus `removeHinting()` on every glyph.
     - The `name` records are cut to IDs 0–6, 13, 14 and those referenced by `fvar`/`STAT`.
   - **Stored:** re-saved with `flavor="woff2"`.
   - **Limits:** 500 KB per uploaded file and per stored file. The stored total must be ≤ 1.5 MB.
   - **Slots:** `400`, `500`, `600`, `700`, or `variable`.
     - A `variable` file must have an `fvar` `wght` axis, and a static slot must not.
     - A variable upload replaces every static file, and a static upload removes the variable file.
   - **Storage:** table `brand_fonts`, one row per (tenant, slot), cascading on tenant delete. It is listed in `ORG_ROWS`.
   - **Serving:** `GET /api/branding/font/{tenant_id}/{slot}.{hash16}.woff2`, where `hash16` is the first 16 hex characters of the stored file's sha256.
     - Who gets it: an operator or a member of that organisation, with branding allowed. Anything else, including a stale hash, gets the same 404.
     - Headers: `Content-Type: font/woff2`, `Cache-Control: private, max-age=31536000, immutable`, `X-Content-Type-Options: nosniff` and `Cross-Origin-Resource-Policy: same-origin`.
     - The CSP's `font-src 'self'` already allows it.
   - **Licence:** the upload needs form field `licence_confirmed=true`, else 422 "Confirm you have the right to use this font."
   - **Audit:** `branding.font_uploaded` with `{slot, bytes, sha256, filename (≤100 chars, control characters removed), licence_confirmed: true}`, and `branding.font_removed` with `{slot}`.
5. **Applying it, and first paint.**
   - **What /auth/me carries:** `BrandingOut` gains `theme`, `accent_light`, `accent_dark`, `font` and `font_faces`. It stays `None` when branding isn't allowed or nothing differs from Keevah.
   - **The CSS:** `lookFrom(branding)` resolves it to an `OrgLook` `{light: vars, dark: vars, font}`, and `lookCss(look)` emits:
     - `:root:not(.dark){…}` and `:root.dark{…}` blocks: the theme's variables first, then part 1's brand overrides, accent and sidebar;
     - for a chosen font, `:root{--org-font:"<family>","Fira Sans"}`;
     - for an uploaded font, one `@font-face` per face, with `font-display:swap`, plus `html{font-synthesis-weight:none}`.
   - **index.css:** `--font-sans` becomes `var(--org-font, "Fira Sans"), ui-sans-serif, system-ui, sans-serif`.
   - **Cache v2:** `ng:brand:last` = `{v:2, tenantId, look:{light, dark, font}, signin:null}`. `signin` is reserved for PR 2's remembered link. Bundled fonts' `links` are cached as resolved hashed hrefs.
   - **theme-init.js:** reads v2 with strict validators:
     - variable names `^[a-z0-9-]+$`;
     - values `#rrggbb` or part 1's `color-mix(in srgb,#hex N%,#hex)` form;
     - a family from a fixed list of six;
     - links `^/assets/[\w.-]+\.css$`;
     - face URLs matching the font route;
     - weights `^\d{3}( \d{3})?$`.

     Its `lookCss` copy is kept identical by a test.
   - **Backward compatibility:** a cache without `v` (v1.21.0) still goes through the unchanged part 1 code path. For a v1.21.0 organisation (Keevah theme, Fira, no accent or sidebar), `lookCss` emits byte-for-byte part 1's `brandCss` output (a pinned test).
6. **Emails.** `EmailBrand` gains `link_color`.
   - **Header:** the brand colour adjusted for the organisation's theme, else that theme's light `primary`.
   - **Links:** the same value.
   - **Keevah theme without a brand colour:** the header stays `DEFAULT_EMAIL_COLOR` (`#0f172a`) and the link stays `#1d4ed8`, so v1.21.0 emails are unchanged.
   - **When there's no brand:** `email_brand` returns `None` only when the theme is `keevah` and no colour, footer or logo is set.
7. **Backups and exports.**
   - The theme fields are `tenants` columns, which `ORG_ROWS["tenants"]` already carries.
   - `brand_fonts` is added to `ORG_ROWS`. The test that every model is either in `ORG_ROWS` or in `ORG_LEFT_OUT` enforces it.
   - Restoring a v1.21.0 backup with no new columns gives `theme='keevah'` and `font='fira_sans'` through the column defaults.

## Global Constraints
- **Before Task 1:** `git merge origin/master` into `feat/themes`. Master is 29 commits ahead, with the phone layout and `Manage staff directory`, and no conflicts are expected. Run the frontend checks once after the merge.
- **Permissions are part 1's.**
  - `tenants.branding_allowed` is set by super admins only.
  - Every change route needs `branding.manage`, through `org_scope(Cap.BRANDING_MANAGE)`: Owners, Admins, a person granted it, and operators.
  - Every change is refused with 403 and "A super admin needs to allow branding for this organisation." when branding isn't allowed.
  - Every new route gets a row in `tests/test_permission_matrix.py`.
- **New tenant columns** (`_ensure_column`):
  - `theme VARCHAR(20) NOT NULL DEFAULT 'keevah'`;
  - `accent_color VARCHAR(7)`;
  - `sidebar_color VARCHAR(7)`;
  - `font VARCHAR(24) NOT NULL DEFAULT 'fira_sans'`;
  - `signin_welcome VARCHAR(120)`, which PR 2 sets. PR 1 only stores and backs it up.
- **Font keys:** `fira_sans`, `inter`, `ibm_plex_sans`, `noto_sans`, `ibm_plex_sans_arabic` and `uploaded`.
- **Families:** "Fira Sans", "Inter", "IBM Plex Sans", "Noto Sans", "IBM Plex Sans Arabic" and, for uploads, "Keevah Org Font".
- **Font weights:** 400, 500, 600 and 700 only.
  - A missing weight uses the nearest provided file, in this order: 400 → [400, 500, 600, 700]; 500 → [500, 400, 600, 700]; 600 → [600, 700, 500, 400]; 700 → [700, 600, 500, 400].
  - A variable font is one face with `font-weight: <min> <max>`.
- **Readability:** 4.5:1, or 7:1 on High Contrast, for the body-text pairs; 3:1 for controls.
  - Body-text pairs: `foreground`/`background`, `foreground`/`card`, `card-foreground`/`card`, `popover-foreground`/`popover`, `muted-foreground`/`background`, `muted-foreground`/`card`, `primary-foreground`/`primary`, `primary`/`background`, `accent-foreground`/`accent` and `sidebar-foreground`/`sidebar`.
  - All other text pairs need 4.5:1 on every theme.
- **Colours** come from existing tokens only. There are no new CSS variables except `--org-font`. Phone tap targets are at least 44 px. New components use logical properties (`ps-`, `pe-`, `ms-`, `me-`, `start-`, `end-`).
- **Initial JS** stays at or under 200 KB gzip (`npm run build` runs `scripts/check-build.mjs`).
- **Exact copy:**
  - Section titles: "Theme", "Colours", "Typeface".
  - Theme labels: "Keevah", "Corporate Blue", "Emerald", "Slate", "Sand", "High Contrast".
  - Colour fields: "Brand", "Accent", "Sidebar", each with the hint "Leave blank to use the theme's own."
  - Adjustment notes:
    - light: "Darkened to #xxxxxx so text on it stays readable." for Brand and Sidebar, and "Lightened to #xxxxxx so text on it stays readable." for Accent;
    - dark, prefixed "In dark mode: " with the direction reversed.
  - Upload: the button "Upload a font", the checkbox "We have the right to use this font", and the hint ".woff2 or .woff, up to 500 KB per file and 1.5 MB in all. One variable font, or up to four weights."
  - Errors:
    - "Upload a .woff2 or .woff font file.";
    - "The font file must be 500 KB or smaller.";
    - "Fonts can use 1.5 MB in all. Remove a weight first.";
    - "This isn't a variable font. Upload it as a single weight.";
    - "This is a variable font. Upload it as the variable font.";
    - "Confirm you have the right to use this font.";
    - "Upload a font file first."
- **Audit:**
  - `branding.theme_changed`, with `changes` over `theme`, `accent_color`, `sidebar_color` and `font`;
  - `branding.font_uploaded` and `branding.font_removed`;
  - `brand_color` and `email_footer` stay on part 1's `tenant.branding_updated`. One save that changes both groups writes two events.
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - **Backend:** `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/themes/ /pthemes/ && mkdir -p /pthemes/frontend/src/lib && rsync -a /src/.worktrees/themes/frontend/src/lib/role-caps.json /src/.worktrees/themes/frontend/src/lib/themes.json /pthemes/frontend/src/lib/ && cd /pthemes && python -m pytest -q -p no:cacheprovider <files>"`.
    - Before `themes.json` exists, drop it from the second rsync.
    - Check that the container has `python -c "import fontTools, brotli"`. If not, `pip install` the pinned versions in keevah-py, and say so in your report.
  - **Frontend:** in `frontend/`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit` and `npm run lint`. Junction `frontend/node_modules` to `G:/Projects/Keeva/frontend/node_modules` if it's missing. After adding packages, run `npm install` in the main checkout's `frontend/` so the junction sees them.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation".

## Review Focus
1. **An organisation branded in v1.21.0, upgraded.** Its `/auth/me` colours, its dashboard CSS, its cached first paint and its emails are byte-identical to v1.21.0. Tests in Tasks 3, 5 and 6.
2. **The theme changes after a brand colour is saved.** The adjusted colours are recomputed for the new theme's surfaces (Keevah → High Contrast reaches 7:1). Test in Task 3.
3. **The uploaded font is removed while it's the chosen typeface, or a cached face URL goes stale.** The font falls back to `fira_sans` on the server, and the CSS always lists "Fira Sans" after the organisation's family, so text never disappears. Tests in Tasks 4 and 6.
4. **An operator moves from an organisation with an uploaded font and a theme to one without branding.** The style element and every `data-org-font` link are removed, and the cache is cleared. Test in Task 6.
5. **An old dashboard tab (v1.21.0 JS) saves branding after the upgrade.** It sends only `brand_color` and `email_footer`. The theme, accent, sidebar and font must stay as they are. Test in Task 3.

---

### Task 1: The theme tables

**Files:**
- Create:
  - `backend/services/themes.py`;
  - `frontend/src/lib/themes.json` (generated);
  - `frontend/src/theme/themes.ts`.
- Modify: `frontend/src/test/contrast.test.ts` (run its pairs over every theme).
- Test:
  - `tests/test_frontend_themes.py`;
  - `frontend/src/theme/themes.test.ts`;
  - `frontend/src/test/contrast.test.ts`.

**Interfaces:**
- Produces, in Python:
  - `THEME_KEYS: tuple[str, ...]` (picker order);
  - `THEME_VARS: tuple[str, ...]` (the 32 names in decision 1);
  - `THEMES: dict[str, dict]`, shaped as in decision 1;
  - `FONT_KEYS: tuple[str, ...]`;
  - `theme_of(key: str | None) -> dict`, where an unknown or `None` key gives `THEMES["keevah"]`;
  - `ratio(key: str | None) -> float`;
  - `__main__` printing `json.dumps(THEMES, indent=2)`.
- Produces, in TS:
  - `type ThemeKey`;
  - `THEMES: Record<ThemeKey, ThemeDef>` with `{label, ratio, light: Record<string,string>, dark: Record<string,string>}`;
  - `THEME_KEYS: ThemeKey[]`;
  - `THEME_VARS: readonly string[]`;
  - `themeOf(key: string | null | undefined): ThemeDef`.

- [ ] **Step 1: Write the failing tests.**
  - `test_frontend_themes_match_the_backend`: `json.loads(themes.json) == THEMES`.
  - `test_every_theme_sets_exactly_the_theme_vars_in_both_modes`.
  - `test_unknown_theme_is_keevah`: `theme_of("nope") is THEMES["keevah"]`, and `ratio("high_contrast") == 7.0`.
  - `themes.test.ts`: the `keevah` light and dark entries equal the `:root` and `.dark` values parsed from `index.css`, using `tokens()` from `contrast.test.ts` (export it).
  - `contrast.test.ts`: `describe.each(THEME_KEYS × ["light","dark"])`, with the tokens being `{...index.css tokens for that mode, ...theme[mode]}`.
    - `TEXT_PAIRS` need ≥ 4.5.
    - The body-text pairs (Global Constraints) need ≥ `theme.ratio`.
    - `UI_PAIRS` need ≥ 3, and the `wayfinding`/`sidebar` and `sidebar-ring`/`sidebar` pairs are included.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Write the tables.** `keevah` is copied from `index.css`. The anchors below may be nudged only to pass the contrast test; report any you changed. Derive the other variables in each theme's hue. Tones keep their meaning: green, amber, red.

  | theme | light background / card / foreground / primary / sidebar | dark background / card / popover / foreground / primary / sidebar |
  |---|---|---|
  | corporate_blue | `#f3f6fa` `#ffffff` `#121a26` `#1f4e8c` `#17325a` | `#0f1622` `#162030` `#1a2538` `#e6ecf4` `#8db6ef` `#0b111b` |
  | emerald | `#f1f6f3` `#ffffff` `#13201a` `#146c4b` `#143d2e` | `#0f1814` `#15221c` `#192820` `#e3efe8` `#6fd1a4` `#0a120e` |
  | slate | `#f4f5f7` `#ffffff` `#15181d` `#3b4656` `#2b313b` | `#121418` `#1a1d23` `#1e2128` `#e6e8ec` `#c5cbd5` `#0d0f12` |
  | sand | `#f6f2ea` `#fffdf8` `#231d14` `#7a4a1c` `#4a3826` | `#18140f` `#211c15` `#262019` `#f0e9dd` `#e2b98a` `#110e0a` |
  | high_contrast | `#ffffff` `#ffffff` `#000000` `#000000` `#000000` | `#000000` `#0b0b0b` `#111111` `#ffffff` `#ffffff` `#000000` |

  - `light.primary-foreground` is `#ffffff` on every theme.
  - `dark.primary-foreground` is the theme's dark `background`.
  - Generate the JSON with `python -m backend.services.themes > frontend/src/lib/themes.json`, run in the container and copied back, or with any Python. `themes.ts` imports the JSON and narrows its types.
- [ ] **Step 4: Run** `tests/test_frontend_themes.py`, then `npx vitest run src/theme/themes.test.ts src/test/contrast.test.ts`. They should pass.
- [ ] **Step 5: Commit.** `feat(themes): six themes as token tables, mirrored for the dashboard and checked for contrast (#22)`

### Task 2: Readability on each theme's surfaces

**Files:**
- Modify: `backend/services/branding.py`, `frontend/src/lib/brand-color.ts`.
- Test: `tests/test_brand_color.py`, `frontend/src/lib/brand-color.test.ts`, extended with the same vectors.

**Interfaces:**
- Consumes: `theme_of` and `ratio` (Task 1).
- Produces, in Python, with the same names in camelCase in TS. Every function takes `theme: str = "keevah"`.
  - `for_white_text(hex, theme)`, `for_sidebar(hex, theme)` and `for_dark_text(hex, theme)`, per decision 2. `for_dark_text` loses its `text` parameter, so update any caller.
  - `accent_light(hex, theme) -> str` and `accent_dark(hex, theme) -> str`.
  - `@dataclass(frozen=True) Colours(color_light, color_dark, color_sidebar, accent_light, accent_dark)`, all `str | None`.
  - `colours(tenant) -> Colours`. It replaces `theme_colours`, which callers move to.
    - `color_sidebar` comes from `sidebar_color`, else `brand_color`.
    - A stored value that isn't a colour counts as none, through `safe_hex`.
  - Delete `PAGE_GROUND`/`DARK_SURFACES` (Py and TS); the surfaces now come from the table.

- [ ] **Step 1: Write the failing tests,** the same vectors in both languages:
  - every part 1 vector still passes with the default theme;
  - `forWhiteText("#1a3d7c", "high_contrast")`: contrast with `#ffffff` ≥ 7, and with `#ffffff` (the HC background) ≥ 7;
  - `contrast(forDarkText("#1a3d7c","high_contrast"), "#000000") >= 7`;
  - `contrast(accentLight("#1a3d7c","keevah"), "#16191d") >= 4.5`, and the hue stays within 3°;
  - `contrast(accentDark("#ffd200","keevah"), "#e8ebee") >= 4.5`;
  - `accentLight("#eceee9","keevah") === "#eceee9"` (it already passes);
  - for every theme key, `forWhiteText("#ffd200", key)` reaches `ratio(key)` against white and against that theme's `light.background` and `light.card`;
  - `colours()` with `sidebar_color` set uses it, and without it follows `brand_color`.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement** with part 1's `_adjust(hex, against, direction, ratio)`. Accent light is `direction=+1`, and accent dark is `-1`.
- [ ] **Step 4: Run** `tests/test_brand_color.py tests/test_branding_api.py` and `npx vitest run src/lib/brand-color.test.ts src/test/contrast.test.ts`. They should pass.
- [ ] **Step 5: Commit.** `feat(themes): colours kept readable against each theme's own surfaces, with 7:1 on High Contrast (#22)`

### Task 3: Theme, colours and typeface in the API and /auth/me

**Files:**
- Modify:
  - `backend/models/tenant.py` and `backend/database.py` (the five columns);
  - `backend/schemas/branding.py`;
  - `backend/routers/branding.py`;
  - `backend/services/brand_logos.py` (`public()`);
  - `frontend/src/types/api.ts` (`Branding`);
  - `frontend/src/features/branding/api.ts` (types only);
  - `frontend/src/features/audit/describe.ts`.
- Test: `tests/test_branding_themes_api.py`.

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - **`BrandingIn` gains `theme: str | None`, `accent_color: str | None`, `sidebar_color: str | None` and `font: str | None`.**
    - These four are changed only when present in the body (`model_fields_set`).
    - When present: `theme` must be in `THEME_KEYS` and `font` in `FONT_KEYS`, and null is refused for both. A blank colour clears it.
    - `brand_color` and `email_footer` keep part 1's rule.
    - `font="uploaded"` with no stored font → 422 "Upload a font file first."
  - **`BrandingSettingsOut` gains:**
    - `theme`, `accent_color`, `sidebar_color`, `accent_light`, `accent_dark`, `font`;
    - `fonts: list[FontFileOut]`, with `FontFileOut {slot: str, bytes: int, weight: str, url: str}` (Task 4 fills it; an empty list until then);
    - `fonts_total_bytes: int`.
  - **`BrandingOut` gains:**
    - `theme: str`, `accent_light: str | None`, `accent_dark: str | None`, `font: str`;
    - `font_faces: list[FontFaceOut]`, with `FontFaceOut {url: str, weight: str}`.
    - It is `None` when branding isn't allowed, or when there's no colour or logo, the theme is `keevah`, there's no accent and the font is `fira_sans`.
  - **TS `Branding`** mirrors `BrandingOut`.
  - **Audit:** `branding.theme_changed` with `{"changes": {field: [old, new]}}`, written only when one of the four changed.

- [ ] **Step 1: Write the failing tests:**
  - a round trip of theme, accent, sidebar and font, with GET returning `accent_light` and `accent_dark` computed;
  - `/auth/me` carries `theme`, `font` and the adjusted colours;
  - **v1.21.0 equality:** a tenant with only `brand_color="#ffd200"` gets `/auth/me` `color_light`, `color_dark` and `color_sidebar` equal to `for_white_text("#ffd200")`, `for_dark_text("#ffd200")` and `for_sidebar("#ffd200")`, with `theme == "keevah"` and `font == "fira_sans"`;
  - **a theme change recomputes:** save `#ffd200` on keevah, PUT `{"theme":"high_contrast"}`, and `contrast(color_light, "#ffffff") >= 7`;
  - **an old client's body:** PUT `{"brand_color": "#123456", "email_footer": null}` leaves the theme, accent, sidebar and font unchanged;
  - an unknown theme, an unknown font, `theme: null` and a bad accent each give 422;
  - `font: "uploaded"` with no font gives 422 "Upload a font file first.";
  - **not allowed:** 403, and `/auth/me` `branding: null` while the stored values remain;
  - a theme-only organisation (no colour or logo) gets a non-null `/auth/me` branding;
  - `branding.theme_changed` is audited once with only the changed fields, nothing is audited on a no-op, and a save changing the brand and the theme writes both events;
  - a manager without the capability gets 403.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
  - `_ensure_column` as in part 1.
  - The audit split is by field group.
  - `describe.ts`: "Changed the organisation's theme", "Uploaded a font" and "Removed a font", with field labels "Theme", "Accent colour", "Sidebar colour" and "Typeface".
- [ ] **Step 4: Run** the new file plus `tests/test_branding_api.py tests/test_permission_matrix.py tests/test_auth*.py`, then `npx tsc -b --noEmit`. They should pass.
- [ ] **Step 5: Commit.** `feat(themes): theme, accent, sidebar and typeface saved per organisation and sent with /auth/me (#22)`

### Task 4: Uploaded fonts

**Files:**
- Create:
  - `backend/models/brand_font.py`, registered in `backend/models/__init__.py`;
  - `backend/services/brand_fonts.py`;
  - `tests/font_fixtures.py`.
- Modify:
  - `backend/routers/branding.py`;
  - `backend/services/backup/archive.py` (`"brand_fonts": "tenant_id = :t"`);
  - `requirements.txt` (`fonttools==<current>` and `brotli==<current>`, exact);
  - `tests/test_permission_matrix.py`.
- Test: `tests/test_brand_fonts.py`, plus the existing backup and erasure tests.

**Interfaces:**
- Consumes: Task 3's `BrandingSettingsOut.fonts`, `FontFileOut`, `FontFaceOut` and `Tenant.font`.
- Produces:
  - **`BrandFont`:** `id`, `tenant_id` (FK cascade, index), `slot String(8)`, `data LargeBinary`, `sha256 String(64)`, `weight_min SmallInteger`, `weight_max SmallInteger`, `filename String(100)`, `updated_at`. Unique on (`tenant_id`, `slot`).
  - **`brand_fonts.py`:**
    - `SLOTS = ("400","500","600","700","variable")`;
    - `MAX_FILE = 500 * 1024`;
    - `MAX_TOTAL = 1536 * 1024`;
    - `MAX_SFNT = 8 * 1024 * 1024`;
    - `class FontProblem(ValueError)`;
    - `reencode(data: bytes, slot: str) -> tuple[bytes, int, int]` (the WOFF2 bytes, `weight_min`, `weight_max`);
    - `save(db, tenant_id, slot, woff2, wmin, wmax, filename) -> None`, which applies the variable/static replacement rule and the total limit;
    - `files(db, tenant_id) -> list[FontFileOut]`;
    - `faces(db, tenant) -> list[FontFaceOut]` (the nearest-weight mapping; one face `"<min> <max>"` for a variable font);
    - `face_url(tenant_id, slot, sha256) -> str`.
  - **Routes:**
    - `PUT /api/tenants/{tenant_id}/branding/font/{slot}`: multipart `file` plus form `licence_confirmed`, returning `BrandingSettingsOut`;
    - `DELETE /api/tenants/{tenant_id}/branding/font/{slot}`: when the last file goes and `tenant.font == "uploaded"`, the font becomes `fira_sans`, recorded in the same `branding.font_removed` details as `font: ["uploaded","fira_sans"]`;
    - `GET /api/branding/font/{tenant_id}/{name}`, where `name` matches `^(400|500|600|700|variable)\.[0-9a-f]{16}\.woff2$`, per decision 4.
  - **Matrix rows:** the PUT and DELETE are `outsider(ADMINS, HIDDEN)`, and the GET is `outsider(EVERYONE, HIDDEN)`.
  - **`tests/font_fixtures.py`:** `make_font(*, flavor="woff2", weight=400, variable=False, extra_tables=(), hinted=False) -> bytes`, built with `fontTools.fontBuilder.FontBuilder` (a few glyphs, `fvar` with `wght` 100–900 when variable, a dummy `SVG ` or `DSIG` table from `extra_tables`, and `fpgm`/`prep` with glyph programs when hinted).

- [ ] **Step 1: Write the failing tests:**
  - WOFF2 and WOFF uploads are both stored as WOFF2 (`data[:4] == b"wOF2"`), with the sha256 recorded;
  - a font with `SVG ` and `DSIG` tables and hinting is stored without them: reopen it, check `"SVG " not in font`, `"fpgm" not in font`, and no glyph has a `program`;
  - refused with "Upload a .woff2 or .woff font file.":
    - a raw TTF (`\x00\x01\x00\x00`);
    - an SVG text named `x.woff2`;
    - a truncated WOFF2 (the first 200 bytes);
    - a WOFF2 whose header claims `totalSfntSize` of 9 MB;
  - a 501 KB upload → "The font file must be 500 KB or smaller.";
  - a total over the limit, with `MAX_TOTAL` monkeypatched small → "Fonts can use 1.5 MB in all. Remove a weight first.";
  - a static font in `variable` → "This isn't a variable font. …", and a variable font in `500` → "This is a variable font. …";
  - without `licence_confirmed=true` → 422 "Confirm you have the right to use this font.";
  - a variable upload removes the statics, and a static upload removes the variable;
  - **the nearest-weight mapping:** with only 400 and 700, `faces()` maps 500 to the 400 URL and 600 to the 700 URL;
  - **serving:**
    - the URL from `/auth/me` serves `font/woff2` with the immutable cache header and nosniff;
    - a wrong hash gives 404;
    - a member of tenant A asking for tenant B's font URL gets 404;
    - with branding not allowed, 404;
  - deleting the last file while `font == "uploaded"` resets it to `fira_sans`, and `/auth/me` `font_faces == []`;
  - the audit rows `branding.font_uploaded` (details include `licence_confirmed: True` and the sha256) and `branding.font_removed`;
  - an organisation backup includes `brand_fonts`, and deleting the tenant removes its rows.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
  - `reencode`: decision 4, in that order: signature, header size, `TTFont(BytesIO(data))`, required tables, the variable check, the allowlist drop, dehinting, the name cut, `font.flavor = "woff2"`, save, then size.
  - Any fontTools exception becomes `FontProblem(BAD_FILE)`.
  - The route reads `MAX_FILE + 1` bytes and runs `reencode` in `asyncio.to_thread`, as the logo upload does.
- [ ] **Step 4: Run** `tests/test_brand_fonts.py tests/test_permission_matrix.py tests/test_backup*.py tests/test_org_erasure.py tests/test_branding*.py`. They should pass.
- [ ] **Step 5: Commit.** `feat(themes): organisations upload their own font, checked, stripped and re-encoded as WOFF2 (#22)`

### Task 5: Theme colours in call emails

**Files:**
- Modify: `backend/services/branding.py` (`EmailBrand`, `email_brand`) and `backend/services/email_service.py` (the "View in Keevah" link colour).
- Test: `tests/test_branding_email.py`.

**Interfaces:**
- Consumes: `colours()` (Task 2) and `theme_of` (Task 1).
- Produces: `EmailBrand(color, footer, logo, logo_on_plate=False, link_color: str = "#1d4ed8")`, with the colour rules in decision 6.

- [ ] **Step 1: Write the failing tests:**
  - an Emerald organisation with no brand colour gets a header `background: <THEMES["emerald"]["light"]["primary"]>` and a link in the same colour;
  - a brand colour on High Contrast gives a header equal to `for_white_text(brand, "high_contrast")`;
  - **Keevah theme, brand only:** the HTML equals the v1.21.0 output (header `for_white_text(brand)`, link `#1d4ed8`);
  - **Keevah theme, nothing set:** `email_brand` is `None`, and the HTML is identical to an unbranded email;
  - not allowed → `None`, whatever the theme.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/test_branding_email.py tests/test_email*.py` and the return-call email tests. They should pass.
- [ ] **Step 5: Commit.** `feat(themes): call emails take the theme's colours (#22)`

### Task 6: The dashboard wears the theme, colours and font, with no flash

**Files:**
- Create: `frontend/src/theme/fonts.ts`.
- Modify:
  - `frontend/package.json` (the four `@fontsource` packages, exact versions);
  - `frontend/src/index.css` (`--font-sans`);
  - `frontend/src/theme/branding.ts`;
  - `frontend/public/theme-init.js`;
  - `frontend/scripts/check-build.mjs`.
- Test:
  - `frontend/src/theme/branding.test.ts`;
  - `frontend/src/theme/theme-init.test.ts`;
  - `frontend/src/theme/fonts.test.ts`.

**Interfaces:**
- Consumes: `THEMES` and `themeOf` (Task 1), and `Branding` (Task 3).
- Produces:
  - **`fonts.ts`:**
    - `type FontKey`;
    - `FONT_FAMILY: Record<Exclude<FontKey,"uploaded">, string> & { uploaded: "Keevah Org Font" }`;
    - `FONT_SHEETS: Record<"inter"|"ibm_plex_sans"|"noto_sans"|"ibm_plex_sans_arabic", string[]>`, the four `?url` imports each;
    - `loadFontSheets(key: FontKey, weights?: number[]): void`, which appends missing `<link rel="stylesheet" data-org-font href>` and is idempotent.
  - **`branding.ts`:**
    - `interface OrgLook { light: Record<string,string>; dark: Record<string,string>; font: { family: string; links: string[]; faces: { url: string; weight: string }[] } | null }`;
    - `lookFrom(b: Branding | null): OrgLook | null`;
    - `lookCss(look: OrgLook): string`;
    - `applyBranding(b, tenantId)`, same signature. It writes the style, syncs the `data-org-font` links (adding the needed ones and removing the rest), and writes cache v2;
    - `brandCss` stays exported for the compatibility test.

- [ ] **Step 1: Write the failing tests:**
  - **v1.21.0 compatibility:** for `{theme:"keevah", font:"fira_sans", accent null}` plus part 1 colours, `lookCss(lookFrom(b)!)` equals `brandCss(light, dark, sidebar)`, and the cache's `look` reproduces it;
  - a Sand look contains `:root:not(.dark){--background:<sand light background>` and `:root.dark{` with Sand's dark values, and brand overrides come after the theme values in each block;
  - an accent gives `--accent:<accent_light>` in light and `--accent:<accent_dark>` in dark, and never touches `--ring`, `--wayfinding` or `--sidebar-ring`;
  - font `inter` gives `--org-font:"Inter","Fira Sans"` and four `link[data-org-font]` whose hrefs are `FONT_SHEETS.inter`;
  - an uploaded font with faces gives one `@font-face{font-family:"Keevah Org Font";src:url(<url>) format("woff2");font-weight:<w>;font-display:swap}` per face, plus `font-synthesis-weight:none`;
  - a face URL not matching the font route, or a colour that isn't `#rrggbb`, is dropped;
  - switching from tenant 7 (Sand, Inter) to tenant 9 (`null`) removes the style and every `data-org-font` link, and clears `ng:brand:last`;
  - **theme-init:**
    - a v2 cache for the active org paints the same CSS and links as `applyBranding`, and the two `lookCss` copies are identical (the existing source-comparison pattern);
    - a v1 cache (no `v`) paints exactly part 1's CSS;
    - a v2 cache carrying `--x:url(javascript:…)`, a link `https://evil/x.css` or a family outside the list paints nothing from those entries;
    - sign-in paths stay unpainted;
  - `fonts.test.ts`: `loadFontSheets` twice adds each link once.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
  - `npm install --save-exact` the four packages.
  - `index.css`: `--font-sans: var(--org-font, "Fira Sans"), ui-sans-serif, system-ui, sans-serif;`.
  - `check-build.mjs`: fail when any CSS referenced from `dist/index.html` contains `font-family:"?(Inter|IBM Plex Sans|Noto Sans)`.
  - Then build once:
    - check that `dist/assets` holds the processed font CSS, with `url(/assets/…woff2)` inside;
    - if Vite emits unprocessed CSS for `?url`, report it before working round it.
- [ ] **Step 4: Run** the new tests, the full vitest, tsc and lint, then `npm run build`. Expected:
  - everything passes apart from the known failure;
  - the build prints "Build check passed", with initial JS ≤ 200 KB;
  - record the initial-JS number before and after in your report.
- [ ] **Step 5: Commit.** `feat(themes): the dashboard applies the theme, colours and typeface before first paint (#22)`

### Task 7: Settings → Branding: theme picker, colours, typeface, upload, preview, and docs

**Files:**
- Create:
  - `frontend/src/features/branding/ThemePicker.tsx`;
  - `frontend/src/features/branding/TypefaceSection.tsx`;
  - `frontend/src/features/branding/adjustment-note.ts`.
- Modify:
  - `frontend/src/features/branding/BrandingPage.tsx`;
  - `frontend/src/features/branding/api.ts` (`uploadFont` and `removeFont`);
  - `frontend/src/features/branding/preview-tokens.ts` (Keevah's values now come from `THEMES.keevah`; keep `DEFAULT_EMAIL_COLOR`);
  - the settings search index ("theme", "font", "typeface", "accent");
  - `docs/admin-and-settings.md`;
  - `CHANGELOG.md` (`[Unreleased]` → Added: "**Themes, colours and fonts per organisation.**");
  - `DESIGN.md` (Organisation branding: what themes may and may not change, and that 7:1 holds on High Contrast).
- Test:
  - `frontend/src/features/branding/BrandingPage.test.tsx` (update part 1's "Adjusted to" assertions to the new copy);
  - `frontend/src/features/branding/TypefaceSection.test.tsx`.

**Interfaces:**
- Consumes:
  - Task 2's `forWhiteText`, `forDarkText`, `forSidebar`, `accentLight` and `accentDark` (with the theme);
  - Task 3's routes and `BrandingSettings`;
  - Task 4's font routes;
  - Task 6's `lookFrom`, `lookCss`, `loadFontSheets` and `applyBranding` (after Save);
  - `THEMES`.
- Produces: `adjustmentNote(kind: "brand"|"sidebar"|"accent", mode: "light"|"dark", given: string, adjusted: string): string | null`. It returns `null` when unchanged, and the copy from Global Constraints otherwise.

- [ ] **Step 1: Write the failing tests:**
  - the picker shows six radio swatches named by the theme labels, each with a light and a dark chip, and the saved one is checked;
  - choosing Sand updates the preview's `--background` at once, and sends nothing until Save;
  - Save sends `{brand_color, email_footer, theme, accent_color, sidebar_color, font}` and re-fetches `/auth/me`;
  - on High Contrast, Brand `#1a3d7c` shows the note with `forWhiteText("#1a3d7c","high_contrast")`, and Accent `#1a3d7c` shows "Lightened to #… so text on it stays readable.";
  - the typeface list is radios showing each label in its own family (`style.fontFamily`), and opening the page loads the 400 sheets of the four bundled fonts;
  - upload:
    - the button stays disabled until "We have the right to use this font" is ticked;
    - it sends multipart `file` plus `licence_confirmed=true` to the chosen slot;
    - the server's 422 message is shown;
    - the "Uploaded font" option is enabled only when a file exists;
  - the preview has Light/Dark and Desktop/Phone toggles, and each tap target is ≥ 44 px (`min-h-11`);
  - not allowed → part 1's message and no form.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
  - Follow the existing form (react-hook-form, zod).
  - The preview sets the look's variables on its own panel through the `style` prop, using `lookFrom` on the unsaved values, so it shows the chosen mode whatever the viewer's.
  - Font uploads take effect on the stored files at once, like logos. The chosen typeface applies only on Save.
  - Slots read "Regular (400)", "Medium (500)", "Semibold (600)", "Bold (700)" and "Variable (all weights)".
- [ ] **Step 4: Run** the full frontend checks, `npm run build`, then the backend `tests/test_permission_matrix.py tests/test_branding*.py tests/test_brand_fonts.py`. They should pass apart from the known failure.
- [ ] **Step 5: Commit.** `feat(themes): Settings → Branding gains themes, accent and sidebar colours, typefaces and font upload, with docs (#22)`

---

## Self-review
- **Spec coverage, PR 1:**

  | Requirement | Task |
  |---|---|
  | Six themes in light and dark | 1 |
  | Brand, Accent and Sidebar, readable, with the adjustment said | 2, 3 and 7 |
  | Five fonts plus an upload; signature, re-encoding, licence, hashed long-cache serving and fallback | 4 and 6 |
  | Emails | 5 |
  | Audit `theme_changed`, `font_uploaded`, `font_removed` | 3 and 4 |
  | Decision 2 (accent replaces `--accent`; the ring and wayfinding are kept) | 6 |
  | Decision 4 (v1.21.0 unchanged) | 3, 5 and 6 |
  | Decision 6 (weights, limits) | 4 |
  | Decision 7 (7:1, recomputed on a theme change) | 2 and 3 |
  | Decision 8 (emails, backups, dependencies) | 4 and 5 |
  | 200 KB budget, fonts only when used | 6 |
  | Desktop/phone preview switch | 7 |

  Left to PR 2: the sign-in page, `/o/<short>/theme.css`, the public endpoint and its rate limit, the welcome line UI, `branding.signin_changed`, the remembered link and the invite links. The data (`signin_welcome`, the cache's `signin` key, and the full Python table) is ready.
- **Types:**
  - `Colours`, `FontFaceOut`, `FontFileOut`, `OrgLook`, `lookFrom`, `lookCss`, `loadFontSheets`, `accentLight`/`accent_light` and `theme_of`/`themeOf` are used with the same names throughout.
  - `theme_colours` is replaced by `colours` in Task 2, and its callers in `routers/branding.py` and `brand_logos.public` move with it (Task 3 extends them).
- **Proportion:** the theme anchors are the only values table, because the spec leaves the values to the builder and the contrast test is the gate.
