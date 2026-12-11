# Themes per organisation, PR 2: the branded sign-in page (#22) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each organisation with branding allowed gets its own sign-in page at `<Keevah address>/o/<short name>`, wearing its theme, colours, typeface, logo and an optional welcome line, while signing in works exactly as today and an unknown name can't be told from an unbranded one.

**Architecture:**
- **Server.** A Python port of the dashboard's `lookFrom`/`lookCss` (pinned to the TypeScript by shared vectors) renders `/o/<short>/theme.css`. A small public `look.json` carries the logo addresses, the welcome line and the bundled font. Logos and the uploaded font are served by short name and content hash. Every lookup is cached briefly, rate-limited, and answers identically for unknown, inactive, unallowed and unbranded organisations.
- **First paint.** For `/o/<short>` page paths the server adds `<link rel="stylesheet" href="/o/<short>/theme.css" data-org-signin>` to `index.html`. No inline code, so the CSP is unchanged. `theme-init.js` never paints the cached dashboard look on `/o/` paths.
- **Client.** A lazy route `/o/:short` (with `forgot-password` and `set-password` under it) fetches `look.json`, keeps the stylesheet link while it's mounted, and gives the existing sign-in pages their logo, welcome line and paths through a context. A branded sign-in remembers the short name in `ng:brand:last` (`signin`), so sign-out and an expired session return there.

**Tech Stack:** FastAPI, SQLAlchemy, slowapi, React 19, react-router (lazy routes), TanStack Query, react-hook-form with zod, vitest with MSW, pytest.

**Spec:** `docs/superpowers/specs/2026-12-08-org-themes-design.md`: "The sign-in page", the settings "Sign-in page" items, the live preview, Delivery PR 2, and builder-check decisions 1, 3 and 5. Part 1 of themes is `docs/superpowers/plans/2026-12-08-org-themes-pr1.md`. Its code is `backend/services/branding.py`, `backend/services/brand_logos.py` (`public()`), `backend/services/brand_fonts.py`, `frontend/src/theme/branding.ts`, `frontend/src/theme/fonts.ts`, `frontend/public/theme-init.js` and `frontend/src/lib/themes.json`.

## Rulings (gaps in the spec, decided here)
1. **Public routes live under `/o/<short>/`, not `/api/`:**
   - `theme.css`, `look.json`, `logo/<variant>.<hash16>.png` and `font/<slot>.<hash16>.woff2`.
   - Why: `tests/test_permission_matrix.py` requires every `/api` route to refuse signed-out requests, and these routes are public by design.
   - Each route is limited to `120/minute` per address with `@limiter.limit` (the default `/api` limiter doesn't cover `/o/`). They are left out of the OpenAPI schema.
2. **First paint.**
   - The server injects the stylesheet link into `index.html` for `/o/<short>` page paths.
   - Client-side navigation into a sign-in page (after sign-out) adds the same link from script. A brief repaint there is accepted.
3. **Identical answers.** `look.json` carries only `branded`, `welcome`, `logo_light_url`, `logo_dark_url` and `font` (a bundled font key or `null`).
   - **Same body and headers:** an unknown name, an inactive organisation, one without branding allowed, and one allowed with nothing set all get the same `PLAIN` body and the same headers. Their `theme.css` is an empty 200 with the same headers.
   - **Same work:** every uncached lookup runs the same three queries (tenant by short name; logos; font files), using tenant id `-1` when there is no usable organisation.
   - **Cache:** results are cached in-process for 30 s (at most 512 names). They are forgotten on every branding write and every organisation update.
4. **Public files.**
   - Logos and the uploaded font are served under the short name with a content hash, only while the organisation is active with branding allowed. The font is served only while it is the chosen typeface.
   - Tenant ids never appear on the public page.
5. **The preview stays in Settings.** "Preview sign-in page" switches the Branding page's live preview to the sign-in page, with the unsaved values. It does not open `/o/<short>`, because a signed-in person is sent straight through it, as `/login` does today.
6. **The remembered link follows the last sign-in.**
   - A sign-in at `/o/<short>` remembers the short name; one at `/login` forgets it.
   - Only the short name is stored, and it is checked against the short-name pattern when read, so it can never point off-site.
7. **Bad and unknown names.** A short name that doesn't match the pattern after lower-casing (`/o/Bad_Name!`) redirects to `/login`. An unknown valid name shows the plain page at its own address.
8. **Invites** link to `/o/<short>/set-password` whenever the organisation is active with branding allowed. The page falls back to plain if nothing is set.
9. **Copy on the branded page.**
   - Keevah's operator tagline ("Every client's phone line, on one board.") gives way to the welcome line, or to nothing.
   - The Keevah mark stays when there's no logo.
   - The logo's alt text is "Organisation logo": the page never names the organisation.
   - "Sign in" and "Keevah administration" stay.
10. **The sign-in look is the dashboard look:** the theme, the adjusted colours and the typeface, rendered by the server.
11. **The link Settings shows** is `signin_url` (built from `PUBLIC_BASE_URL`) when that is set, else the browser's origin plus `signin_path`.

## Global Constraints
- **Short-name pattern:** `^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$` (`backend/schemas/common.py` `Subdomain`).
  - The server and the client lower-case the path segment before checking it.
  - The router matches case-insensitively.
- **Unchanged.** Signing in, two-step, password reset, invites' accept flow, `/auth/me` and the dashboard's `applyBranding` output.
  - The sign-in page never sets or changes the active organisation (`keevah:active-org`).
- **No inline scripts or styles.** The CSP in `backend/middleware/security_headers.py` is not changed.
- **Initial JS** stays ≤ 200 KB gzip. It was 198.7 KB before this PR. Everything for the sign-in page goes in lazy chunks, except the remembered-link reader and the route entry. Each task that touches initial code records the before and after numbers from `npm run build`.
- **Headers:**
  - `theme.css`: `text/css; charset=utf-8`;
  - `look.json`: `application/json`;
  - both: `Cache-Control: no-cache`, `ETag: "<first 16 hex of sha256(body)>"` (a match on `If-None-Match` gives 304 with the same headers and no body) and `Cross-Origin-Resource-Policy: same-origin`;
  - logo and font: `Cache-Control: public, max-age=31536000, immutable` and `Cross-Origin-Resource-Policy: same-origin`, with `image/png` or `font/woff2`. The global middleware already adds `X-Content-Type-Options: nosniff`;
  - any miss: 404 `{"detail": "Not Found"}`.
- **Welcome line:** plain text, at most 120 characters after trimming; blank clears it. It is refused (422 on the server, the same words on the client) when it holds:
  - control characters (U+0000–U+001F, U+007F–U+009F);
  - U+2028 or U+2029;
  - bidi controls (`BIDI_CONTROLS`).
- **Exact copy:**
  - Section title "Sign-in page", with the info text "Your own sign-in page, with your logo, theme, typeface and welcome line. Signing in works as on Keevah's own page, and everyone lands in their own organisation."
  - Link label "Sign-in link", and the button "Copy link". Toasts: "Link copied." and "Couldn't copy. Select it and copy it yourself."
  - When there's no usable short name: "This organisation's short name can't be used in a link. A super admin can change it."
  - The field "Welcome line", with the hint "Optional. One line of plain text, up to 120 characters, such as “Welcome to Acme's reception dashboard”."
  - The error "The welcome line is one line of plain text, up to 120 characters."
  - The button "Preview sign-in page".
  - The preview's segmented choice: legend "Page", choices "Dashboard" and "Sign-in page".
  - Logo alt: "Organisation logo".
  - Audit: action `branding.signin_changed`, shown as "Changed the organisation's sign-in page", with the field `signin_welcome` labelled "Welcome line".
- **UI rules.** Colours come from tokens only, with no new CSS variables. Tap targets are ≥ 44 px on phones (`min-h-11 sm:min-h-0`). Use logical properties. The welcome line renders as text with `dir="auto"`.
- **Commits** end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/`, `.superpowers/` or `.worktrees/`.
- **Tests.**
  - **Backend** (no local Python): `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/signin/ /sign/ && mkdir -p /sign/frontend/src/lib && rsync -a /src/.worktrees/signin/frontend/src/lib/role-caps.json /src/.worktrees/signin/frontend/src/lib/themes.json /src/.worktrees/signin/frontend/src/lib/look-vectors.json /sign/frontend/src/lib/ && cd /sign && python -m pytest -q -p no:cacheprovider <files>"`. Drop `look-vectors.json` from the rsync until Task 1 creates it.
  - **Frontend:** in `frontend/`, with `export PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit`, `npm run lint` (17 warnings is the baseline) and `npm run build`. `node_modules` is installed in the worktree.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation".

## Review Focus
1. **The session expires while working after a branded sign-in.** RequireAuth sends the person to `/o/<short>?next=<page>`. After signing in they return to that page. A `next` that is itself a sign-in page (`/o/…`, `/login`) gives `/`, never a loop. Tests in Tasks 4 and 5.
2. **A link typed in capitals or with a trailing slash (`/O/ACME/`).** It shows the same branded page, the server injects the lower-case stylesheet link, and the remembered name is lower case. Tests in Tasks 2 and 5.
3. **The owner saves a new welcome line or logo, or a super admin turns branding off or renames the short name.** The next load of the page reflects it straight away in that server process (the cache is forgotten), and the ETag changes. A staff member's remembered link to an old name shows the plain page, not an error. Tests in Tasks 2 and 3.
4. **The cached dashboard look of another organisation never paints on `/o/<short>`.** After signing in there, the sign-in stylesheet is removed, so the dashboard wears only the look of the organisation the person lands in, which may not be the one in the link. Tests in Tasks 4 and 5.
5. **A member of several organisations signs in through one organisation's link.** They land where they normally would: the sign-in page never writes `keevah:active-org` and never sends `tenant_id`. Test in Task 5.

---

### Task 1: The organisation's look as CSS, on the server

**Files:**
- Create:
  - `backend/services/org_look.py`;
  - `frontend/src/lib/look-vectors.json` (generated);
  - `frontend/src/theme/look-vectors.test.ts`.
- Test: `tests/test_org_look.py`.

**Interfaces:**
- Consumes: `THEMES` and `theme_of` (`backend/services/themes.py`), `branding.for_white_text` and the other adjusters, and `BrandingOut`/`FontFaceOut` (`backend/schemas/branding.py`).
- Produces:
  - `FONT_FAMILY: dict[str, str]`, the same six as `frontend/src/theme/fonts.ts` `FONT_FAMILY`;
  - `BUNDLED_FONTS: tuple[str, ...] = ("inter", "ibm_plex_sans", "noto_sans", "ibm_plex_sans_arabic")`;
  - `look_css(b: BrandingOut | None) -> str`. It returns byte-for-byte what `lookCss(lookFrom(b))` returns in TypeScript, and `""` when `lookFrom` would give `null`;
  - `vectors() -> list[dict]`;
  - `python -m backend.services.org_look`, which prints `json.dumps(vectors(), indent=2)` + newline.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_org_look.py::test_vectors_file_is_current`: `json.loads(Path("frontend/src/lib/look-vectors.json").read_text()) == vectors()`.
  - `test_v121_brand_only_matches_part_one`: for `theme="keevah"`, `font="fira_sans"` and the colours `for_white_text("#ffd200")`, `for_dark_text("#ffd200")`, `for_sidebar("#ffd200")`, the result equals part 1's brandCss bytes. Write them out from `frontend/src/theme/branding.ts` `brandCss`.
  - `test_values_that_are_not_colours_are_dropped`: `color_light="#fff;}body{x"` adds nothing. A face URL `"/x.woff2"` or weight `"bold"` is dropped, and with no face left the uploaded font gives no font block. The output never contains `<`, `\` or `url(` other than a validated face URL.
  - `look-vectors.test.ts`: `it.each(vectors)` asserts `(lookFrom(v.branding) ? lookCss(lookFrom(v.branding)!) : "") === v.css`.
- [ ] **Step 2: Run them.** They should fail: no module, no file.
- [ ] **Step 3: Implement `org_look.py`** as a line-by-line port of `lookFrom`, `sidebarTokens`, `block`, `fontOf` and `lookCss` in `frontend/src/theme/branding.ts`. Dict order must match JS object order.
  - **Colours:** taken only when they match `^#[0-9a-f]{6}$` (case-insensitive, as `hexOrNull` does).
  - **Faces:** taken only when the URL fullmatches `^/(?:api/branding/font/\d+|o/[a-z0-9-]{1,63}/font)/(?:400|500|600|700|variable)\.[0-9a-f]{16}\.woff2$` and the weight `^\d{3}( \d{3})?$`.
  - **`vectors()`** builds `BrandingOut` inputs with the real adjusters and returns `[{"branding": <model_dump()>, "css": look_css(...)}]` for these seven cases:
    1. `keevah` with brand `#ffd200`;
    2. `sand` with accent `#1a3d7c` and font `inter`;
    3. `high_contrast` with brand `#1a3d7c` and sidebar `#00c2ff`;
    4. `emerald` alone;
    5. `corporate_blue` with brand `#0b5394` and an uploaded font with faces `/api/branding/font/7/400.0123456789abcdef.woff2` at `"400"` and `/api/branding/font/7/700.fedcba9876543210.woff2` at `"700"`;
    6. `keevah` with nothing set (css `""`);
    7. `uploaded` with no faces on `slate`.
  - Generate the JSON in the container and copy it back: `docker exec keevah-py sh -c "cd /sign && python -m backend.services.org_look" > frontend/src/lib/look-vectors.json`.
- [ ] **Step 4: Run** `tests/test_org_look.py`, then `npx vitest run src/theme/look-vectors.test.ts src/theme/branding.test.ts`. They should pass.
- [ ] **Step 5: Commit.** `feat(signin): the organisation's look rendered as CSS on the server, pinned to the dashboard's (#22)`

### Task 2: The public sign-in look: theme.css, look.json, logo and font, and first paint

**Files:**
- Create: `backend/services/signin_page.py` and `backend/routers/signin_page.py`.
- Modify:
  - `backend/main.py` (include the router before `register_spa`);
  - `backend/spa.py` (the link injection);
  - `backend/services/brand_fonts.py` (`files`/`faces` take an optional `url` builder);
  - `tests/conftest.py` (`SPA_INDEX` gains a `<head>`);
  - `frontend/vite.config.ts` (dev proxy).
- Test: `tests/test_signin_page.py`.

**Interfaces:**
- Consumes: `org_look.look_css` and `org_look.BUNDLED_FONTS` (Task 1), `brand_logos.public`-style colour and font resolution, `branding.colours`, `brand_fonts.faces`, `limiter`.
- Produces:
  - **In `signin_page.py`:**
    - `SHORT: re.Pattern`;
    - `TTL_SECONDS = 30`, `MAX_CACHED = 512`;
    - `@dataclass(frozen=True) SigninLook(css: str, branded: bool, welcome: str | None, logo_light_url: str | None, logo_dark_url: str | None, font: str | None)`, with `PLAIN = SigninLook("", False, None, None, None, None)`;
    - `short_name(raw: str) -> str | None`, which lower-cases and checks the pattern;
    - `look_for(db, short: str) -> SigninLook`;
    - `logo_file(db, short, variant, digest16) -> bytes | None` and `font_file(db, short, slot, digest16) -> bytes | None`;
    - `forget() -> None`;
    - `link_tag(short) -> str`, which returns `<link rel="stylesheet" href="/o/{short}/theme.css" data-org-signin>`.
  - **URL shapes:** `/o/{short}/logo/{light|dark}.{sha256(png)[:16]}.png` and `/o/{short}/font/{slot}.{sha256[:16]}.woff2`.
  - **`look_for` rules:**
    - A usable organisation is active, with branding allowed. Anything else gives `PLAIN`, after the same three queries (rulings 3).
    - `css = look_css(public-style BrandingOut with the public face URLs)`.
    - `branded = bool(css or a logo or welcome)`.
    - `font` = the tenant's font if it is in `BUNDLED_FONTS`, else `None`. A font is reported only when `branded`.
  - **In the router**, `SIGNIN_PAGE_LIMIT = "120/minute"`, and the four `GET` routes in rulings 1, with the headers in Global Constraints.
    - The `look.json` body is exactly `{"branded", "welcome", "logo_light_url", "logo_dark_url", "font"}`.
    - The font route answers only while the tenant's font is `uploaded`.
  - **In `spa.py`:** a page path whose first segment, lower-cased, is `o` and whose second segment passes `short_name` gets `link_tag(short)` inserted before the first `</head>`. A file with no `</head>` is served unchanged.

- [ ] **Step 1: Write the failing tests** in `tests/test_signin_page.py`. Use `world.tenant_a`, give it a subdomain, and call `signin_page.forget()` in a fixture.
  - `test_branded_theme_css`: Sand with brand `#1a5fb4` gives 200 `text/css`. The body equals `org_look.look_css` of the tenant, and contains `--background:` and `--primary:`. The headers are as specified, and the body never contains the tenant's name.
  - `test_unknown_inactive_unallowed_and_plain_are_identical`: for `/o/nobody-here`, an inactive branded tenant, a branded tenant with `branding_allowed=False`, and an allowed tenant with nothing set:
    - `theme.css` and `look.json` give the same status, the same body (`""`, and `{"branded": false, "welcome": null, "logo_light_url": null, "logo_dark_url": null, "font": null}`) and the same headers, ignoring `date`;
    - `ETag` is equal across all four.
  - `test_look_json_for_a_branded_org`:
    - a welcome line, a light logo and font `inter` give `branded: true`, the welcome line and `logo_light_url` matching `^/o/acme/logo/light\.[0-9a-f]{16}\.png$`;
    - `logo_dark_url` is `null` and `font` is `"inter"`;
    - with font `uploaded` and a file, `font` is `null` and `theme.css` holds `@font-face` with `src:url(/o/acme/font/400.<16 hex>.woff2)` and no `/api/`.
  - `test_if_none_match_gives_304`.
  - `test_logo_and_font_serving`:
    - the URL from `look.json` serves the bytes with `image/png`, the immutable cache header and CORP;
    - a wrong hash, the other variant, an unknown name, an inactive tenant and a not-allowed tenant all give the same 404;
    - the font route answers 200 only while `font == "uploaded"`, and 404 once the font is `inter`.
  - `test_short_names_are_lower_cased_and_checked`:
    - `/o/ACME/theme.css` equals `/o/acme/theme.css`;
    - `/o/bad_name!/theme.css` gives the empty 200.
  - `test_page_gets_the_stylesheet_link`:
    - `GET /o/acme`, `/o/ACME/`, `/o/acme/forgot-password` and `/o/nobody-here` each carry `<link rel="stylesheet" href="/o/<lower>/theme.css" data-org-signin>` before `</head>`, with `text/html` and `no-cache`;
    - `/o/bad_name!` and `/login` carry no `data-org-signin`.
  - `test_rate_limited_per_address`: with the limiter enabled, the 121st `theme.css` within a minute is 429 for any name.
  - `test_injection_attempts_stay_inert`: a hand-set `brand_color='#fff;}</style><script>'` and `theme='x</style>'` give a `theme.css` with no `<`. A welcome line containing `</script>` comes back as the JSON string, unaltered.
  - `test_cached_then_forgotten`: change `signin_welcome` in the database without `forget()`, and `look.json` still gives the old line; after `forget()` it gives the new one.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
  - **The cache:** a dict guarded by a `threading.Lock`, keyed by short name, holding `(expires, SigninLook)`. It is cleared when full.
  - **`brand_fonts`:** `files(db, tenant_id, url=face_url)` and `faces(db, tenant, url=face_url)`, where `url(tenant_id, slot, digest) -> str`. The defaults keep every existing caller unchanged.
  - **The routes:** `include_in_schema=False`. Each one takes `request: Request` for slowapi.
  - **Dev:** a Vite proxy entry `"^/o/[^/]+/(?:theme\\.css|look\\.json|logo/|font/)"` to `BACKEND`.
  - **`tests/conftest.py`:** `SPA_INDEX = "<!doctype html><html><head><title>Keevah</title></head><body><div id=root></div></body></html>"`.
- [ ] **Step 4: Run** `tests/test_signin_page.py tests/test_spa.py tests/test_brand_fonts.py tests/test_branding*.py tests/test_permission_matrix.py`. They should pass.
- [ ] **Step 5: Commit.** `feat(signin): /o/<short name>/theme.css and its public look, the same for every name without one (#22)`

### Task 3: The welcome line, the link and the invites, in the API

**Files:**
- Modify:
  - `backend/schemas/branding.py`;
  - `backend/routers/branding.py`;
  - `backend/routers/tenants.py` (call `signin_page.forget()` after an organisation update commits);
  - `backend/routers/invites.py` (`deliver`).
- Test: `tests/test_signin_settings.py`.

**Interfaces:**
- Consumes: `signin_page.forget` and `signin_page.short_name` (Task 2), and `public_links.public_url`.
- Produces:
  - **`BrandingIn.signin_welcome: str | None`:**
    - changed only when present in the body (`model_fields_set`);
    - validated as in Global Constraints, with the message `BAD_WELCOME = "The welcome line is one line of plain text, up to 120 characters."`.
  - **`BrandingSettingsOut` gains:**
    - `signin_welcome: str | None`;
    - `signin_path: str | None`: `/o/<short>`, or `None` when the subdomain fails the pattern;
    - `signin_url: str | None`: `public_url(signin_path)`, or `None`.
  - **Audit:** `SIGNIN_FIELDS = ("signin_welcome",)`, audited as `branding.signin_changed` with `{"changes": {"signin_welcome": [old, new]}}`, only when it changed.
  - **`signin_page.forget()`** is called after every committed write in `routers/branding.py` (save, logo up and down, font up and down) and in `routers/tenants.py`.
  - **Invites:** the link is `public_url(f"/o/{short}/set-password")` when the tenant is active, branding is allowed and the short name passes, else `public_url(SET_PASSWORD_PAGE)`. The `#token=` suffix is unchanged.
- [ ] **Step 1: Write the failing tests:**
  - a round trip of PUT `{"brand_color": null, "email_footer": null, "signin_welcome": "  Welcome to Acme  "}`: GET returns `"Welcome to Acme"`, `signin_path == "/o/<subdomain>"`, and `signin_url` is `None` without `PUBLIC_BASE_URL` and `"https://k.example/o/<subdomain>"` with it (monkeypatch `settings.public_base_url`);
  - each of these gives 422 with `BAD_WELCOME`: 121 characters, `"a\nb"`, `"a b"` and `"a‮b"`;
  - an old client's body without `signin_welcome` leaves it as it is, and `""` clears it;
  - `branding.signin_changed` is audited once with only `signin_welcome`, nothing on a no-op, and a save changing the theme and the welcome line writes both `branding.theme_changed` and `branding.signin_changed`;
  - **a save shows on the public page at once:** GET `/o/<short>/look.json`, PUT a new welcome line, and GET again shows the new line and a different `ETag`;
  - the same holds after a super admin PUTs `branding_allowed: false`, which gives `PLAIN`, and after a renamed `subdomain`, where the old name gives `PLAIN` and the new one gives the look;
  - **invites:** with `PUBLIC_BASE_URL` set, `deliver()` for a branded active tenant passes `https://k.example/o/<short>/set-password#token=…` to `security_mail.send_invite` (monkeypatched), and an unallowed tenant gets `https://k.example/set-password#token=…`;
  - a manager without `branding.manage` gets 403 on PUT, as before.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.** Follow the existing `THEME_FIELDS` pattern for the "only when sent" rule and the audit split.
- [ ] **Step 4: Run** `tests/test_signin_settings.py tests/test_signin_page.py tests/test_branding*.py tests/test_invites.py tests/test_members*.py tests/test_tenants_router.py tests/test_permission_matrix.py`. They should pass.
- [ ] **Step 5: Commit.** `feat(signin): welcome line and sign-in link in branding settings, audited; branded invites (#22)`

### Task 4: The remembered link (initial bundle), sign-out and expired sessions

**Files:**
- Modify:
  - `frontend/src/theme/branding.ts`;
  - `frontend/src/lib/safe-next.ts`;
  - `frontend/src/components/layout/HeaderMenus.tsx`;
  - `frontend/public/theme-init.js`.
- Test:
  - `frontend/src/theme/branding.test.ts`;
  - `frontend/src/lib/safe-next.test.ts` (create it if missing);
  - `frontend/src/theme/theme-init.test.ts`;
  - the existing HeaderMenus or guards tests, extended.

**Interfaces:**
- Produces, in `branding.ts`:
  - `export const BRAND_CACHE_KEY = "ng:brand:last"`, which replaces the private `CACHE_KEY`;
  - `export const SHORT_NAME = /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/`;
  - `rememberedSignin(): string | null`, which reads `signin` from the cache and returns it only if it is a string matching `SHORT_NAME`;
  - `signinPath(): string`, which gives `/o/<short>` or `/login`.
- `applyBranding(b, tenantId)` keeps `signin: rememberedSignin()` in what it writes.
  - With no look, it writes `{v: 2, tenantId: null, look: null, signin}` when there is a remembered link, and removes the key otherwise.
- Produces, in `safe-next.ts`:
  - `isSigninPath(path: string): boolean`, true for `/login`, `/login/…` and `/o` or `/o/…`, in any case;
  - `safeNext` returns `/` for any sign-in path;
  - `loginUrlFor(location)` uses `signinPath()` as its base, and a sign-in path or `/` gives the base with no `next`.
- `UserMenu` sign-out navigates to `signinPath()`, read after `signOut()` resolves.
- `theme-init.js`: the sign-in regex becomes `/^\/(login|forgot-password|welcome|set-password|o)(\/|$)/i`.
- [ ] **Step 1: Write the failing tests:**
  - `applyBranding(null, null)` with a cache `{v:2, tenantId:7, look:{…}, signin:"acme"}` leaves `{v:2, tenantId:null, look:null, signin:"acme"}`, and without `signin` removes the key;
  - `applyBranding(b, 9)` keeps `signin:"acme"`;
  - `rememberedSignin()` gives `null` for `"//evil.com"`, `"../x"`, `"a/b"`, `"ACME"`, `42` and a broken JSON string, and `"acme"` for `"acme"`;
  - `loginUrlFor({pathname:"/calls", search:"?a=1", hash:""})` is `/o/acme?next=%2Fcalls%3Fa%3D1` with `signin:"acme"` cached, and `/login?next=…` without it;
  - `loginUrlFor` of `/o/acme` is `/o/acme`;
  - `safeNext("/o/acme")`, `safeNext("/O/acme/forgot-password")` and `safeNext("/o")` each give `/`;
  - sign-out from the user menu with `signin:"acme"` cached lands on `/o/acme`, and without it on `/login`;
  - **theme-init:** with a v2 cache for the active org, `/o/acme`, `/O/ACME/` and `/o/acme/set-password` paint no `#org-brand` and no `link[data-org-font]`.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.** Keep the additions small: they are in the initial bundle.
- [ ] **Step 4: Run** the tests above, the full vitest, tsc, lint and `npm run build`. Record initial JS before and after in your report; it must stay ≤ 200 KB.
- [ ] **Step 5: Commit.** `feat(signin): the browser remembers the branded sign-in link for sign-out and expired sessions (#22)`

### Task 5: The branded sign-in pages

**Files:**
- Create:
  - `frontend/src/features/login/signin-look.ts`;
  - `frontend/src/features/login/OrgSignin.tsx`.
- Modify:
  - `frontend/src/router.tsx`;
  - `frontend/src/components/layout/BrandLogo.tsx` (export the presentational part);
  - `frontend/src/features/login/AuthLayout.tsx`;
  - `frontend/src/features/login/LoginPage.tsx`;
  - `frontend/src/features/login/ForgotPasswordPage.tsx`;
  - `frontend/src/features/login/AcceptInvitePage.tsx`.
- Test: `frontend/src/features/login/OrgSignin.test.tsx`, plus small additions to the existing LoginPage, ForgotPassword and AcceptInvite tests.

**Interfaces:**
- Consumes: `look.json` (Task 2), `BRAND_CACHE_KEY`, `SHORT_NAME` and `rememberedSignin` (Task 4), `loadFontSheets` and `FONT_SHEETS` (`theme/fonts.ts`), and `api.get`.
- Produces:
  - **In `signin-look.ts`:**
    - `interface SigninLook { branded: boolean; welcome: string | null; logo_light_url: string | null; logo_dark_url: string | null; font: string | null }`;
    - `signinLookQuery(short: string)`, with key `["signin-look", short]`, `retry: false` and `staleTime: 60_000`;
    - `rememberSignin(short: string | null): void`, which merges `signin` into the cache, creating `{v:2, tenantId:null, look:null, signin}`, and with `null` drops it (removing the key when there's no look);
    - `SigninContext` with `useSignin(): { short: string | null; look: SigninLook | null; paths: { signIn: string; forgot: string } }`. The default is `{ short: null, look: null, paths: { signIn: "/login", forgot: "/forgot-password" } }`;
    - `cleanLook(raw: unknown): SigninLook`. A logo URL is kept only if it matches `^/o/<short>/logo/(light|dark)\.[0-9a-f]{16}\.png$`, `font` only if it is a key of `FONT_SHEETS`, and `welcome` only if it is a string of at most 120 characters.
  - **`OrgSignin`** (the route element):
    - it lower-cases and checks `:short`, and an invalid one becomes `<Navigate to={"/login" + search} replace />`;
    - while `look.json` is pending, it shows the same centred spinner as `PublicOnly`;
    - it keeps exactly one `link[data-org-signin][href="/o/<short>/theme.css"]` in `<head>` (reusing the server's), and removes every `link[data-org-signin]` on unmount;
    - it calls `loadFontSheets(look.font)` for a bundled font;
    - it provides `SigninContext` and renders `<Outlet />`.
  - **Routes:** `{ path: "/o/:short", lazy: OrgSignin, children: [{ index: true, element: <PublicOnly />, children: [{ index: true, lazy: LoginPage }] }, { path: "forgot-password", lazy: ForgotPasswordPage }, { path: "set-password", lazy: AcceptInvitePage }] }`.
  - **`BrandLogo.tsx`** exports `LogoMark({ light, dark, alt, surface, className })`. This is the current markup, with `BrandLogo` wrapping it, so the shell's output is unchanged.
  - **`AuthLayout`**, when `look?.branded`:
    - the panel shows `LogoMark surface="dark"` (alt "Organisation logo") in place of the Keevah mark when there's a logo;
    - the welcome line (`dir="auto"`, the panel's large type) replaces the tagline, and with no welcome line there's no tagline.
  - **`AuthHeading`**, when branded with a logo, shows `LogoMark surface="page"` in place of the phone icon (`lg:hidden` as now). The welcome line shows under it on phones (`lg:hidden`, `text-base font-medium`, `dir="auto"`).
  - **The pages:**
    - LoginPage's "Forgot password?" goes to `paths.forgot`, and `finish()` calls `rememberSignin(short)` before `signedIn(me)`;
    - ForgotPasswordPage's "Back to sign in" and its after-change navigation go to `paths.signIn`;
    - AcceptInvitePage's three `/login` uses go to `paths.signIn`.
- [ ] **Step 1: Write the failing tests** in `OrgSignin.test.tsx`, with MSW and `renderRoutes` using the real `routes` or an equivalent tree.
  - **Branded:** `/o/acme` with `look.json` `{branded:true, welcome:"Welcome to Acme's reception dashboard", logo_light_url:"/o/acme/logo/light.0123456789abcdef.png", logo_dark_url:null, font:"inter"}` gives:
    - the welcome line;
    - an `img[alt="Organisation logo"]` with that src;
    - no "Every client's phone line" text;
    - a "Forgot password?" link to `/o/acme/forgot-password`;
    - one `link[data-org-signin][href="/o/acme/theme.css"]`;
    - the Inter 400 sheet linked as `data-font-preview`.
  - **Unknown:** `/o/nobody` with the plain body renders the same visible text as `/login` (compare `container.textContent` after the spinner goes), the tagline included.
  - **Bad name:** `/o/Bad_Name!` redirects to `/login`.
  - **Capitals:** `/O/ACME/` fetches `/o/acme/look.json`.
  - **Signing in:** at `/o/acme`, it stores `signin:"acme"` and lands on `/`. `link[data-org-signin]` is gone afterwards, and `localStorage["keevah:active-org"]` and every request's `tenant_id` are as they would be at `/login` (compare with a sign-in at `/login`).
  - **Plain sign-in:** signing in at `/login` after a branded one removes `signin`.
  - **Expired:** `/o/acme?next=%2Fcalls` shows "Sign in to continue where you left off." and lands on `/calls`.
  - **Two-step:** the code step at `/o/acme` still shows the logo.
  - **Other pages:** `/o/acme/forgot-password` "Back to sign in" goes to `/o/acme`. `/o/acme/set-password` with no token shows "Go to sign in", linking to `/o/acme`.
  - **Bad answers:** a `look.json` with `logo_light_url:"https://evil/x.png"` or `font:"x"` shows no image and loads no sheet.
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.** Follow the existing auth page patterns. Keep the context and query in the lazy login chunk, and import nothing new into eager modules except the route entry.
- [ ] **Step 4: Run** the full vitest, tsc, lint and `npm run build`. Record initial JS, which must stay ≤ 200 KB, and the login chunk's size.
- [ ] **Step 5: Commit.** `feat(signin): the branded sign-in page at /o/<short name>, with its logo, welcome line and look (#22)`

### Task 6: Settings → Branding: the Sign-in page section and its preview

**Files:**
- Create: `frontend/src/features/branding/SigninPreview.tsx`.
- Modify:
  - `frontend/src/features/branding/BrandingPage.tsx`;
  - `frontend/src/features/branding/api.ts`;
  - `frontend/src/features/branding/test-utils.ts` (fixture fields);
  - `frontend/src/features/audit/describe.ts`;
  - `frontend/src/features/settings-search/index.ts`.
- Test: `frontend/src/features/branding/BrandingPage.test.tsx`, plus any describe or search test that lists actions or ids.

**Interfaces:**
- Consumes: `signin_welcome`, `signin_path` and `signin_url` (Task 3), `LogoMark` (Task 5), and `previewStyle`/`lookFrom` (part 1).
- Produces:
  - **`BrandingSettings`** gains `signin_welcome: string | null`, `signin_path: string | null` and `signin_url: string | null`. **`BrandingInput`** gains `signin_welcome?: string | null`.
  - **The form:**
    - the zod `welcome` field is trimmed, at most 120 characters, with no `[\u0000-\u001f\u007f-\u009f  ‪-‮⁦-⁩]`, all with the one Global Constraints message;
    - Save sends `signin_welcome: v.welcome.trim() || null`;
    - "Use the theme's colours" still doesn't send it.
  - **The section**, a `Section id="brand-signin" title="Sign-in page"` inside the form after Email footer:
    - the link, read-only and selectable, with **Copy link** (`navigator.clipboard.writeText`, then the toasts);
    - or, when `signin_path` is `null`, the no-short-name sentence;
    - the Welcome line field;
    - **Preview sign-in page**, which sets the preview to the sign-in page and calls `document.getElementById("brand-preview")?.scrollIntoView({ block: "nearest" })`.
  - **The preview:**
    - `view: "dashboard" | "signin"` is lifted into `BrandingForm`;
    - `PreviewSection` adds `Segmented name="brand-preview-page" legend="Page"`;
    - with "signin" it renders `SigninPreview({ mode, screen, theme, look, fontFamily, uploadedFont, logoLight, logoDark, welcome, branded })` in place of the dashboard panel and the email header.
  - **`SigninPreview`:**
    - desktop is the panel (`bg-sidebar`, dark-surface logo or the Keevah mark, the welcome line, or the tagline only when not `branded`) beside a form column;
    - phone is one column (page-surface logo, welcome line, "Sign in", two field outlines and a primary "Sign in" button);
    - it is painted with `previewStyle(theme, mode, look)`, like the dashboard preview.
    - `branded` = `look !== null || logo || welcome || font !== "fira_sans"`.
  - **Audit (`describe.ts`):** `"branding.signin_changed": "Changed the organisation's sign-in page"` and the field label `signin_welcome: "Welcome line"`.
  - **Search:** `{ ...BRANDING, label: "Sign-in page", id: "brand-signin", words: ["login page", "sign in page", "sign-in link", "login link", "welcome line", "welcome message"] }`.
- [ ] **Step 1: Write the failing tests:**
  - the section shows `https://k.example/o/acme` from `signin_url`, and `location.origin + "/o/acme"` when `signin_url` is null;
  - **Copy link** writes it to a mocked `navigator.clipboard` and toasts "Link copied.";
  - `signin_path: null` shows the no-short-name sentence and no Copy link;
  - typing a welcome line makes the form dirty, and Save PUTs `signin_welcome` trimmed;
  - 121 characters, or a pasted `‮`, shows the error and sends nothing;
  - **Preview sign-in page** switches the preview's Page choice to "Sign-in page", and the preview shows the unsaved welcome line and the light logo (in Light, the page-surface logo on Phone);
  - the Page, Mode and Screen choices each work in the sign-in view, with tap targets `min-h-11` on phones;
  - the audit describer renders a `branding.signin_changed` row as "Changed the organisation's sign-in page" with "Welcome line: … → …".
- [ ] **Step 2: Run them.** They should fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the full vitest, tsc, lint and `npm run build`. Everything should pass except the known failure.
- [ ] **Step 5: Commit.** `feat(signin): Settings → Branding gains the sign-in link, welcome line and a sign-in preview (#22)`

### Task 7: Manuals, README, CHANGELOG, DESIGN.md and the guide

**Files:**
- Modify:
  - `docs/admin-and-settings.md` (Settings → Branding);
  - `docs/using-keevah.md` (Signing in);
  - `README.md` (feature list);
  - `CHANGELOG.md` (`[Unreleased]` → Added);
  - `DESIGN.md` (Organisation branding);
  - `backend/guide/features.json` and `frontend/src/features/guide/features.json`, kept identical.
- Test: `tests/test_guide_features.py`, `tests/test_guide*.py` and the frontend guide tests. These keep the mirrors equal and the manuals parseable.

- [ ] **Step 1: Write the manuals from the code as built:**
  - **`admin-and-settings.md`** gets a **Sign-in page** bullet group:
    - the link and Copy link;
    - the welcome line rules;
    - what the page shows and doesn't (no name; the tagline gives way);
    - that unknown, inactive and unbranded links show Keevah's plain page and can't be told apart;
    - that signing in is unchanged and the person lands in their usual organisation;
    - the remembered link (sign-out and an expired session return to it, and a sign-in at the plain page forgets it);
    - that forgot-password, set-password and two-step keep the look;
    - branded invite links;
    - the preview's Page choice;
    - the public routes and their limit (120 a minute per address);
    - `branding.signin_changed`.
  - **Also in that file:** update "What the dashboard gets" ("never on the sign-in pages" now includes `/o/…`) and the Preview bullet.
  - **`using-keevah.md` Signing in:** one short paragraph. Your organisation may give you its own sign-in link (`…/o/<short name>`), and it works the same. After using it, signing out or an ended session brings you back to it.
  - **CHANGELOG:** "**Each organisation's own sign-in page.**" followed by one paragraph in the style of the entries around it, ending "(#22)".
  - **README:** one feature-list line.
  - **DESIGN.md:** a "Sign-in page" paragraph under Organisation branding. It covers the panel (logo on the dark surface, the welcome line in the tagline's place), the phone (the logo in place of the icon), that the form and its copy are Keevah's, and that contrast holds because the page uses the same checked tokens.
  - **`features.json` (both):** the `branding` entry's text becomes "Your logo, colours, typeface and theme across the dashboard, your own sign-in page and emails."
- [ ] **Step 2: Run** `tests/test_guide*.py tests/test_launcher.py` in Docker and `npx vitest run src/features/guide`. They should pass.
- [ ] **Step 3: Commit.** `docs(signin): the branded sign-in page in the manuals, README, CHANGELOG and DESIGN.md (#22)`

---

## Self-review
- **Spec coverage:**

  | Requirement | Task |
  |---|---|
  | `/o/<short>` with the logo, theme, font and welcome line | 2 and 5 |
  | The plain sign-in keeps Keevah's look | 4 (theme-init) and 5 (default context) |
  | Unknown, inactive or no branding gives the same plain page | 2 (server), 5 (client) |
  | Nothing shown beyond the owner's choices | 2 (`look.json` fields, no name, no tenant id) and 5 (alt text) |
  | Signing in unchanged; the person lands where they normally would | 5 |
  | A small cached public endpoint by short name; nothing loads before first paint | 2 |
  | Decision 3: `theme.css`, empty but identical for unknown names, CSP unchanged | 2 |
  | Decision 5: the remembered link, sign-out and expiry, the look kept on forgot, set-password and two-step, branded invites, `/login` plain | 3, 4 and 5 |
  | Settings: the link with Copy link, a welcome line ≤ 120, Preview sign-in page | 6 |
  | The live preview gains the sign-in page, light/dark and desktop/phone | 6 |
  | Audit `branding.signin_changed` | 3 and 6 |
  | Limit of 120 characters | 3 and 6 |
  | The 200 KB budget | 4 and 5 |
  | Backups (`signin_welcome` is a tenants column that part 1 already carries) | no change |
  | Carry-overs: `applyBranding(null)` keeps `signin`; `o` in the theme-init regex; a lazy sign-in; no enumeration; a rate limit; safe headers | 4, 4, 5, 2, 2 and 2 |
- **Types:**
  - These names are used the same way throughout: `SigninLook` (Python dataclass and TS interface, with the same field names as the JSON), `look_css`/`lookCss`, `rememberedSignin`, `rememberSignin`, `signinPath`, `SHORT_NAME`/`SHORT`, `BRAND_CACHE_KEY`, `LogoMark`, `useSignin` and `signin_page.forget`.
  - `brand_fonts.files`/`faces` gain a defaulted `url` parameter only.
- **Proportion:** the plan holds signatures, rules and test assertions. Its only literal blocks are the exact copy and the route tree.
