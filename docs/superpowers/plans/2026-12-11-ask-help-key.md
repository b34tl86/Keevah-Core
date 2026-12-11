# Separate Ask for help key Implementation Plan

**Goal:** A super admin can give Ask for help its own Gemini key in Settings → AI models.

**Spec:** docs/superpowers/specs/2026-12-11-ask-help-key-design.md

## Task 1: Backend
- `backend/services/gemini_key.py`: SystemSetting `guide_gemini_api_key`; `for_help(db) -> str` (own key, else
  `current(db)`), `help_state(db)`, `save_help(db, key, actor)`, `remove_help(db)`.
- `backend/routers/system.py`: GET, PUT, DELETE `/api/system/help-key`, super admin only; audit
  `settings.help_key_updated` / `settings.help_key_removed`.
- `backend/services/guide_ask.py` uses `for_help`. `backup/rekey.py` lists the new secret.
- Tests: `tests/test_gemini_key.py`, `tests/test_permission_matrix.py`.

## Task 2: Page and docs
- `AiModelsPage.tsx`: "Ask for help key (optional)" section with Save and Remove; `features/system/api.ts`;
  audit labels in `features/audit/describe.ts`.
- Test: `PlatformPages.test.tsx`.
- `docs/admin-and-settings.md`, `README.md`, `CHANGELOG.md`.
