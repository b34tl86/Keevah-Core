# Branding per organisation (#22, option B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An organisation that a super admin allows can set a logo (plus an optional dark-background logo), one brand colour that Keevah keeps readable, and an email footer line. These show on its dashboard and in its call emails.

**Architecture:**
- **Storage.** Branding fields live on `tenants`, and logos in a new `brand_logos` table, re-encoded with Pillow.
- **Colours.** `backend/services/branding.py` works out readable light and dark colours from the stored one.
- **Delivery.** The values reach the dashboard through `/auth/me` and are applied as CSS variables, cached per organisation so the next load has no flash. Call emails get the logo as an inline CID image.

**Tech Stack:** FastAPI, SQLAlchemy (columns via `_ensure_column` in `backend/database.py`), Pillow (new dependency, approved in the spec), React, TanStack Query, react-hook-form with zod, vitest with MSW, and pytest.

**Spec:** `docs/superpowers/specs/2026-12-05-org-branding-design.md`

## Global Constraints
- **Branding allowed.** `tenants.branding_allowed` (bool, default false). Only super admins change it. When false, nothing branded shows anywhere, but the stored branding is kept.
- **Permission.** New capability `branding.manage` ("Manage branding"), granted to `owner` and `admin` by default and listed in `PERSON_GRANTABLE`.
- **Colour.** `brand_color` is nullable `#rrggbb` (lower-case when stored).
  - **Light:** the colour, darkened in OKLCH with the same hue until white text reaches at least 4.5:1.
  - **Dark:** the colour, lightened in OKLCH until `#14181d` text reaches at least 4.5:1.
  - A colour that already passes is returned unchanged.
- **Email footer.** `email_footer` is nullable plain text, at most 200 characters, a single line (control characters rejected).
- **Logos.**
  - Variants `light` and `dark`, at most one each.
  - Accepted: PNG, JPEG or WebP, decided by Pillow opening the bytes, not by the name or the header.
  - SVG is refused, and so are files over 256 KB or 2000 px on a side.
  - Logos are stored re-encoded as PNG with no metadata.
- **Where it shows.**
  - Light theme: `--primary` and `--sidebar` use the light colour, with `--primary-foreground` and `--sidebar-foreground` white.
  - Dark theme: only `--primary` uses the dark colour, with `--primary-foreground` `#14181d`.
  - Unchanged: `--ring`, `--wayfinding`, the tone and state colours, and the chart series.
- **Emails.** The branded parts apply only to the HTML call emails built by `format_call_email`. **Ruling:** invites and alerts are plain-text system mail with no header, so they stay as they are.
- **Exact copy:**
  - Settings page title: "Branding".
  - The colour adjustment line: "Adjusted to #xxxxxx so text stays readable".
  - The reset button: "Reset to Keevah's colours".
  - Without permission: "A super admin needs to allow branding for this organisation."
  - The super admin switch: "Allow branding".
- **Audit events:**
  - `tenant.branding_updated`, with `changes` keys `brand_color`, `email_footer`, `logo_light` and `logo_dark`, where a logo's value is "changed" or "removed";
  - `tenant.branding_allowed`, with `changes.branding_allowed`.
- **Commits.** Each ends with `Co-Authored-By: <your model> <noreply@anthropic.com>`. Never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.
- **Tests:**
  - **Backend:** `MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/branding/ /pbrand/ && mkdir -p /pbrand/frontend/src/lib && rsync -a /src/.worktrees/branding/frontend/src/lib/role-caps.json /pbrand/frontend/src/lib/ && cd /pbrand && python -m pytest -q -p no:cacheprovider <files>"`
  - **Pillow in the container.** Pillow must be installed in keevah-py for the tests. Check with `python -c "import PIL"`. If it's missing, run `pip install Pillow` in the container, and say so in your report.
  - **Frontend:** in `frontend/`, with `PATH=/c/Users/nrivera/tools/node:$PATH`, run `npx vitest run <files>`, `npx tsc -b --noEmit` and `npm run lint`. Junction `frontend/node_modules` to `G:/Projects/Keeva/frontend/node_modules` if it's missing.
  - **Known failure:** WaitingAudio "uploads only with the rights confirmation".

## Review Focus
1. **An operator switches organisation.** The previous organisation's colour and logo must not stay applied, and an organisation without branding shows Keevah's colours. Test in Task 5.
2. **Branding is switched off after being set.** The dashboard reverts on the next `/auth/me`, emails revert, and the stored values remain. Tests in Tasks 1 and 4.
3. **A logo changes.** The URL carries a version (`?v=<updated_at epoch>`), so no stale cached logo shows. Test in Task 3.
4. **The theme is toggled after load.** Dark mode uses the dark brand colour without a reload. Test in Task 5.
5. **A logo is requested across organisations.** `GET /api/branding/logo/light` for a tenant you can't access returns 404, never another organisation's file. Test in Task 3.

---

### Task 1: Data, permission and the super admin switch

**Files:**
- Modify:
  - `backend/models/tenant.py` (`branding_allowed`, `brand_color`, `email_footer`);
  - `backend/database.py` (`_ensure_column` for the three columns);
  - `backend/permissions.py` (`Cap.BRANDING_MANAGE = "branding.manage"`, owner and admin defaults, `PERSON_GRANTABLE`);
  - the role-caps export (`frontend/src/lib/role-caps.json`, regenerated however the repo does it; grep for `role-caps.json`);
  - `backend/routers/tenants.py` (`branding_allowed` in the tenant update: super admin only, audited `tenant.branding_allowed`; `TenantUpdate` and `TenantOut` in `backend/schemas/tenant.py`);
  - `backend/services/backup/archive.py` (new table classified, included in organisation backups);
  - `frontend/src/features/audit/describe.ts` (labels for both events).
- Create:
  - `backend/models/brand_logo.py` (`BrandLogo`: id, tenant_id with FK cascade, variant `light`/`dark`, content_type, data `LargeBinary`, updated_at; unique on (tenant_id, variant)), registered in `backend/models/__init__.py`.
- Test:
  - `tests/test_branding_model.py`;
  - extend `tests/test_permission_matrix.py` for the update rule;
  - extend `tests/test_org_erasure.py` or the backup test for the new table.

**Interfaces:**
- Produces:
  - `Cap.BRANDING_MANAGE`;
  - the `Tenant.branding_allowed`, `.brand_color` and `.email_footer` columns;
  - the `BrandLogo` model;
  - `TenantOut.branding_allowed: bool`.

- [ ] **Step 1:** Write the failing tests:
  - a new tenant has `branding_allowed False` and the other fields None;
  - an owner and an admin hold `branding.manage`, and a manager doesn't;
  - `branding.manage` can be granted to one person as extra access;
  - a super admin PATCH `branding_allowed: true` saves it and audits `tenant.branding_allowed`;
  - an owner sending `branding_allowed` is refused (403, or the field is ignored; follow how `appointments_enabled` behaves for non-operators);
  - deleting a tenant removes its `brand_logos`;
  - an organisation backup includes `brand_logos`.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement, following exactly how `appointments_enabled` was added: the column, the `_ensure_column`, the operator-only update and the audit.
- [ ] **Step 4:** Run the new tests plus `tests/test_permission_matrix.py tests/test_tenants*.py tests/test_org_erasure.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(branding): branding fields, logos table, Manage branding permission and the Allow branding switch (#22)`.

### Task 2: Readable colours (OKLCH)

**Files:**
- Create:
  - `backend/services/branding.py`;
  - `frontend/src/lib/brand-color.ts`, a TypeScript copy for the live preview.
- Test:
  - `tests/test_brand_color.py` and `frontend/src/lib/brand-color.test.ts`, with the same test vectors.

**Interfaces:**
- Produces, in Python and the same names in camelCase in TypeScript:
  - `contrast(a_hex: str, b_hex: str) -> float` (WCAG 2.x relative luminance);
  - `for_white_text(hex: str) -> str` (light theme);
  - `for_dark_text(hex: str, text: str = "#14181d") -> str` (dark theme);
  - `normalise(hex: str) -> str`, which lower-cases and accepts `#rgb`, `#rrggbb` and mixed case, and raises `ValueError` otherwise.

- [ ] **Step 1:** Write the failing tests, the same vectors in both languages:
  - `for_white_text("#1a3d7c") == "#1a3d7c"` (a dark navy passes unchanged);
  - `contrast(for_white_text("#ffd200"), "#ffffff") >= 4.5`, keeping the hue within 3° in OKLCH;
  - `contrast(for_dark_text("#1a3d7c"), "#14181d") >= 4.5`;
  - `for_dark_text("#ffd200") == "#ffd200"` (it already passes);
  - `normalise("#ABC") == "#aabbcc"`, and `normalise("blue")` raises;
  - the result is always a valid `#rrggbb`, including for `#000000` and `#ffffff`.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement sRGB ↔ OKLab ↔ OKLCH. Step lightness by 0.01 toward 0 (white text) or toward 1 (dark text) until the contrast is at least 4.5. Clip to the sRGB gamut by reducing chroma. There's no new dependency for the maths.
- [ ] **Step 4:** Run both tests. They should pass.
- [ ] **Step 5:** Commit: `feat(branding): brand colours adjusted in OKLCH until text stays readable (#22)`.

### Task 3: Branding API, logos and /auth/me

**Files:**
- Create:
  - `backend/routers/branding.py`, registered in `backend/main.py`;
  - `backend/schemas/branding.py`.
- Modify:
  - `backend/schemas/auth.py` (`ActiveOrganisation.branding: BrandingOut | None`);
  - the `/auth/me` builder;
  - `pyproject.toml` (`Pillow`, pinned like the other deps).
- Test:
  - `tests/test_branding_api.py`;
  - rows in `tests/test_permission_matrix.py` for every new route.

**Interfaces:**
- Consumes: Task 1's model and capability, and Task 2's `for_white_text`, `for_dark_text` and `normalise`.
- Produces:
  - `GET /api/tenants/{tenant_id}/branding` → `BrandingSettingsOut {allowed, brand_color, color_light, color_dark, email_footer, logo_light_url, logo_dark_url}`, needing `branding.manage`. Operators always pass.
  - `PUT /api/tenants/{tenant_id}/branding` with `BrandingIn {brand_color: str | None, email_footer: str | None}`:
    - 403 with "A super admin needs to allow branding for this organisation." when not allowed;
    - 422 on a bad colour or footer;
    - audit `tenant.branding_updated`, only when something changed.
  - `PUT /api/tenants/{tenant_id}/branding/logo/{variant}` (multipart `file`) and `DELETE` the same path:
    - re-encoded to PNG;
    - 422 for SVG, an unreadable image, over 256 KB or over 2000 px;
    - audited.
  - `GET /api/branding/logo/{variant}`: the active organisation's logo, from the same active-org rule as `/auth/me`.
    - 404 when there's none, branding isn't allowed, or there's no access;
    - `Cache-Control: private, max-age=86400`;
    - `X-Content-Type-Options: nosniff`.
  - `BrandingOut {color_light: str | None, color_dark: str | None, logo_light_url: str | None, logo_dark_url: str | None}` on `ActiveOrganisation.branding`. It's `None` when not allowed or nothing is set. The URLs carry `?v=<updated_at epoch>`.

- [ ] **Step 1:** Write the failing tests:
  - round trip: set a colour and footer, then GET shows `color_light` and `color_dark` computed;
  - `/auth/me` carries `branding`;
  - not allowed → PUT gives 403 and `/auth/me` gives `branding: null`, while the stored values remain;
  - PNG, JPEG and WebP upload, and are re-encoded;
  - an SVG, a `.png` name holding SVG text, a 300 KB file and a 2500 px image each give 422;
  - the logo URL's `v` changes after a re-upload;
  - a member of tenant A asking for `/api/branding/logo/light` with tenant B active gets 404, the same as no logo;
  - a manager without the capability gets 403;
  - audit rows for colour, footer and logo.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement. Pillow: `Image.open(BytesIO(data))`, then `img.verify()`, reopen, refuse `img.format not in {"PNG", "JPEG", "WEBP"}`, check the size, convert to RGBA, and save as PNG with `optimize=True`. Read at most 256 KB + 1 bytes from the upload.
- [ ] **Step 4:** Run the new tests plus the matrix and `tests/test_auth*.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(branding): branding settings, logo upload and serving, and branding in /auth/me (#22)`.

### Task 4: Branded call emails

**Files:**
- Modify:
  - `backend/services/email_service.py`:
    - `format_call_email(..., brand: EmailBrand | None = None)`;
    - `_sync_send_email(..., inline_images: list[InlineImage] | None = None)`, which adds each image as a related part of the HTML (`msg.get_payload()[1].add_related(data, maintype, subtype, cid=f"<{cid}>")`);
    - every caller of `format_call_email` passes `email_brand(db, tenant)` and its logo.
- Create: `EmailBrand` and `email_brand(db, tenant) -> EmailBrand | None`, in `backend/services/branding.py`.
- Test: `tests/test_branding_email.py`.

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `@dataclass(frozen=True) InlineImage(cid: str, data: bytes, content_type: str)`;
  - `@dataclass(frozen=True) EmailBrand(color: str, footer: str | None, logo: InlineImage | None)`;
  - `email_brand` returns `None` when not allowed, or when no colour, footer or logo is set.

- [ ] **Step 1:** Write the failing tests:
  - with a brand, the HTML header has `background: <color_light>` and an `<img src="cid:brand-logo">`, the built message has a related `image/png` part with Content-ID `<brand-logo>`, and the footer text appears, HTML-escaped;
  - without branding, the HTML is identical to today's (compare with a call that has no brand);
  - when branding isn't allowed, there's no brand even with stored values;
  - a footer containing `<script>` appears escaped.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement. The brand header keeps `tenant.name` as text next to the logo, and the logo `alt` is the organisation name. Use the existing escaping helpers.
- [ ] **Step 4:** Run `tests/test_branding_email.py` and the existing email tests (`tests/test_email*.py` and the return-call email tests). They should pass.
- [ ] **Step 5:** Commit: `feat(branding): call emails carry the organisation's logo, colour and footer (#22)`.

### Task 5: The dashboard wears the brand

**Files:**
- Create:
  - `frontend/src/theme/branding.ts`: `applyBranding(b: Branding | null, tenantId: number | null)`, which sets or clears the CSS variables and the cache;
  - `frontend/src/components/layout/BrandLogo.tsx`.
- Modify:
  - `frontend/src/types/api.ts` (`ActiveOrganisation.branding`);
  - the place where `/auth/me` data lands (the auth provider), so it calls `applyBranding` before the shell renders;
  - `frontend/public/theme-init.js` (apply the cached branding for `localStorage["ng:brand:last"]` before paint);
  - `AppShell.tsx` and `AppSidebar.tsx` (show `BrandLogo`).
- Test: `frontend/src/theme/branding.test.ts` and `frontend/src/components/layout/BrandLogo.test.tsx`.

**Interfaces:**
- Consumes: `BrandingOut` from Task 3.
- Produces: `applyBranding`. It writes one `<style id="org-brand">` element with `:root{--primary:…;--sidebar:…;--primary-foreground:#fff;--sidebar-foreground:#fff}` and `.dark{--primary:…;--primary-foreground:#14181d}`. With `null` it removes the element. It caches `{tenantId, color_light, color_dark}` under `ng:brand:last`, wrapped in try/catch.

- [ ] **Step 1:** Write the failing tests:
  - `applyBranding` adds the style with both blocks, and `applyBranding(null)` removes it;
  - switching from tenant 7 (branded) to tenant 9 (null) removes the style;
  - toggling `.dark` on the root changes the computed `--primary` (assert on the style text);
  - `BrandLogo` shows the light logo, or the dark one under `.dark` (falling back to the light logo on a light plate), with alt text set to the organisation name;
  - with no branding it renders nothing and the Keevah wordmark stays.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement.
  - **theme-init.js:** read `ng:brand:last` in try/catch and write the same style element. The auth provider replaces or removes it once `/auth/me` arrives.
  - **CSP:** the CSP allows same-origin scripts only, and a style element created from script is allowed. Check `backend/main.py`'s CSP for `style-src`. If inline styles are blocked, set the variables with `document.documentElement.style.setProperty` for the light values instead, and use a `data-brand` attribute for the dark ones. Say which you used in your report.
- [ ] **Step 4:** Run the new tests, then the full vitest, tsc and lint. Everything should pass apart from the known failure.
- [ ] **Step 5:** Commit: `feat(branding): the dashboard uses the organisation's colour and logo, with no flash (#22)`.

### Task 6: Settings → Branding page, the Allow branding switch, docs

**Files:**
- Create:
  - `frontend/src/features/branding/BrandingPage.tsx`;
  - `frontend/src/features/branding/api.ts`.
- Modify:
  - `frontend/src/router.tsx` (settings child `branding` under `RequireCap cap="branding.manage"`);
  - `frontend/src/features/settings/pages.ts` (or the rail definition), adding "Branding" to the Organisation group;
  - the settings search index;
  - the organisation settings page that holds "Appointments for this organisation", adding "Allow branding", visible to super admins only;
  - `docs/admin-and-settings.md`;
  - `CHANGELOG.md` (`[Unreleased]` → Added: "**Branding per organisation.**");
  - `DESIGN.md` (a short "Organisation branding" note under Colors: what the brand colour may and may not change).
- Test: `frontend/src/features/branding/BrandingPage.test.tsx`.

**Interfaces:**
- Consumes: Task 3's routes, Task 2's `forWhiteText` and `forDarkText` for the preview, and Task 5's `applyBranding` after a save.

- [ ] **Step 1:** Write the failing tests:
  - entering `#ffd200` shows "Adjusted to #xxxxxx so text stays readable", with the value from `forWhiteText`;
  - Save sends PUT, and the page re-fetches `/auth/me`;
  - "Reset to Keevah's colours" sends `brand_color: null`;
  - uploading an SVG shows the server's message;
  - when not allowed, the page shows "A super admin needs to allow branding for this organisation." and no form;
  - the preview shows the top bar, sidebar, a button and the email header in light and dark;
  - the super admin sees "Allow branding" on the organisation page, and an owner doesn't.
- [ ] **Step 2:** Run them. They should fail.
- [ ] **Step 3:** Implement with react-hook-form and zod, following an existing settings section such as `HoursSection.tsx`. Nothing applies before Save. The colour input is a native `<input type="color">` paired with a hex text field.
- [ ] **Step 4:** Run the full frontend checks, then the backend `tests/test_permission_matrix.py tests/test_branding*.py`. They should pass.
- [ ] **Step 5:** Commit: `feat(branding): Settings → Branding with a live preview, the Allow branding switch, and docs (#22)`.
