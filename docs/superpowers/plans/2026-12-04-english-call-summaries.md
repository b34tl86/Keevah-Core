# English Call Summaries Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every call's summary and action items are written in English, behind an on/off switch for each organisation. Each call records the languages spoken. The transcript stays in the original language.

**Architecture:**
- The existing post-call summary request (`telephony/summary.py`) gains an English instruction and a `languages` field.
- The backend stores `CallLog.languages`, adds a filter and a CSV column, and adds the `Tenant.english_summaries` setting.
- The setting is wired exactly like `noise_reduction`.
- The frontend adds the switch, a language badge, a language filter, and right-to-left transcript lines.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite), the Gemini `google-genai` SDK, React with TanStack Query and Vitest/MSW.

**Spec:** `docs/superpowers/specs/2026-12-04-english-call-summaries-design.md`

## Global Constraints
- **Setting name:** `english_summaries`.
  - It is a boolean and defaults to true, for new and existing organisations alike. The migration is `ALTER TABLE tenants ADD COLUMN english_summaries BOOLEAN NOT NULL DEFAULT 1`.
  - It needs the `Cap.SETTINGS_RECEPTION` capability.
- **Switch label:** "Write call summaries in English".
  - **Hint:** "The transcript stays in the language the caller spoke."
- **Languages field:** `CallLog.languages`.
  - It is a JSON list of ISO 639-1 codes in order of first use, such as `["ar", "en"]`.
  - It is not encrypted. Null means unknown, or a call made before this change.
  - Each code must match `^[a-z]{2}$`. Duplicates are dropped and at most 5 codes are kept.
- **Badge text:**
  - "Spoken in Arabic" for one language, or "Spoken in Arabic, English" for several.
  - Show it only when at least one code is not `en`.
  - Get language names from `Intl.DisplayNames(['en'], {type: 'language'})`. If it doesn't know a code, show the code in uppercase.
- **Prompt instruction when the switch is on.** Use this text verbatim:
  > Write "summary" and "action_items" in English, whatever language the call was in. Copy names, phone numbers, extensions, reference numbers, dates, times, addresses and booking details exactly as said; do not translate or correct them. After a name said in a non-Latin script, add its original spelling in brackets, for example "Ahmed (أحمد)".
- **When the switch is off:** leave that instruction out. Everything else in the prompt stays as it is today.
- **Never translated:** transcripts and `voicemail_message`.
- **AI requests:** no new provider and no extra request per call.
- **Commits:** end every commit message with the implementer's own `Co-Authored-By:` model line. Stage explicit files only, and never stage `.env.discord.example`, `scripts/discord_claude_bot.py`, `.vscode/`, `docs/research/` or `.superpowers/`.

## Review Focus
1. **A malformed model reply** (`languages` missing, not a list, or containing `"Arabic"`, `"AR"` or `"ara"`): the summary must still be saved, with bad codes dropped. Test this in Task 2.
2. **A call with no transcript:** no summary request is made, and `languages` is stored as null rather than an empty list. Test this in Task 2.
3. **An older telephony service sending an ingest payload without `languages`:** the ingest must still succeed. Test this in Task 1.
4. **The language filter given a bad value such as `language=xx'--`:** it must answer 422 rather than return everything or error. Test this in Task 1.
5. **A summary written in the wrong language when the switch is on:** this can't be unit-tested; the live check covers it. Task 2's prompt test asserts that the verbatim instruction is present.

---

### Task 1: Backend — setting, storage, filter, CSV

**Files:**
- Modify:
  - `backend/models/tenant.py`, `backend/models/call_log.py`, `backend/database.py`;
  - `backend/schemas/tenant.py`, at the three places where `noise_reduction` appears;
  - `backend/schemas/internal.py`, `backend/routers/internal.py`, `backend/permissions.py`;
  - `backend/schemas/call_log.py`, which covers `CallLogIngest` and the call-log read schema;
  - `backend/services/call_service.py`, which covers `CallLogFilters` and `scoped_query`;
  - `backend/routers/call_logs.py`, which covers the query parameter and the CSV.
- Test: `tests/test_english_summaries.py` (new). If adding the setting to the permission matrix breaks an existing permission test, update that test.

**Interfaces:**
- **Produces for Task 2:**
  - The internal call config JSON carries `english_summaries: bool`.
  - `CallLogIngest` accepts `languages: list[str] | None`.
- **Produces for Task 3:**
  - Tenant settings GET and PATCH include `english_summaries`.
  - Call-log list and detail items include `languages: list[str] | null`.
  - `GET /api/call-logs?language=ar` filters calls.
  - The CSV has a `languages` column, with codes joined by spaces.

- [ ] **Step 1: Write failing tests** in `tests/test_english_summaries.py`, following the fixtures used by nearby call-log and settings tests:
  - `test_setting_defaults_on_and_round_trips`: GET shows `english_summaries` as true, PATCH it to false, and GET shows false.
  - `test_setting_needs_reception_capability`: a role without `SETTINGS_RECEPTION` gets the same refusal as for `noise_reduction`.
  - `test_internal_config_carries_switch`: the internal call config returns `english_summaries` as false after PATCH.
  - `test_ingest_stores_languages`: ingest with `languages=["ar","en"]` makes the call read back with `languages == ["ar","en"]`.
  - `test_ingest_without_languages_still_works`: an ingest without the field reads back `languages is None`.
  - `test_ingest_rejects_bad_codes`: `["ara"]` gives 422. The schema enforces `^[a-z]{2}$` with a maximum of 5 items.
  - `test_filter_by_language`: with three calls having `["ar"]`, `["en","ar"]` and `["en"]`, `?language=ar` returns the first two.
  - `test_filter_rejects_bad_language`: `?language=xx'--` gives 422.
  - `test_csv_has_languages_column`: the header contains `languages`, and the `["en","ar"]` row has `en ar`.
- [ ] **Step 2: Run** the tests with
  ```
  MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync ... /src/ /p54/ && cd /p54 && python -m pytest -q -p no:cacheprovider tests/test_english_summaries.py"
  ```
  (This is the project's usual rsync command with the test directory `/p54`.) Expect them to fail.
- [ ] **Step 3: Implement.**
  - Add `Tenant.english_summaries`: `Mapped[bool] = mapped_column(Boolean, default=True)`, with the ALTER from the Global Constraints next to the `noise_reduction` one.
  - Add `CallLog.languages`: `Mapped[list[str] | None] = mapped_column(JSON)`, with `ALTER TABLE call_logs ADD COLUMN languages JSON` guarded the same way as the other call_logs ALTERs in `database.py`.
  - Add a `language: str | None` field to `CallLogFilters`. The query parameter pattern is `^[a-z]{2}$`. Match with `exists(select 1 from json_each(call_logs.languages) where value = :language)`.
  - Store `languages` on ingest in `call_service.ingest_call`.
  - Copy every place `noise_reduction` is wired for the tenant setting, including the internal config `english_summaries=tenant.english_summaries is not False`.
- [ ] **Step 4: Run the new tests, then the full backend suite.** Expect everything to pass.
- [ ] **Step 5: Commit** with the message `feat(calls): store the languages spoken on a call; English summaries switch (#54)`.

### Task 2: Telephony — English summary and language detection

**Files:**
- Modify:
  - `telephony/summary.py`, which covers `SUMMARY_SCHEMA`, `PROMPT`, `Notes` and `summarize_call`;
  - `telephony/server.py`, which covers the `summarizer` closure;
  - `telephony/call_session.py`, around lines 1454–1490, which builds the ingest payload.
- Test: `tests/test_summary.py`, or the existing summary test file if there is one (grep for `summarize_call` in tests).

**Interfaces:**
- **Consumes:**
  - The config key `english_summaries`. If it's missing, treat it as true.
  - The ingest field `languages`.
- **Produces:**
  - `summarize_call(generate, transcripts, collected, departments=(), *, english: bool = True) -> Notes`.
  - `Notes.languages: list[str] | None`.

- [ ] **Step 1: Write failing tests:**
  - `test_prompt_has_english_instruction_when_on`: the captured prompt contains the verbatim instruction from the Global Constraints.
  - `test_prompt_has_no_english_instruction_when_off`: with `english=False`, the prompt contains no `in English` instruction.
  - `test_languages_parsed`: the model returns `"languages": ["AR", "ar", "en", "Arabic", "fr", "de", "es", "it"]`, and `notes.languages == ["ar","en","fr","de","es"]`. Codes are lowercased before validation, duplicates dropped, invalid entries dropped, and at most 5 kept.
  - `test_languages_missing_or_bad`: when `languages` is absent, or is the string `"ar"`, the result is `notes.languages is None` and the summary is still returned.
  - `test_no_transcript_no_languages`: with an empty transcript, the result is `Notes(None, [])` and `.languages is None`.
  - `test_session_sends_languages_and_switch`: following the existing call_session ingest tests, the ingest payload contains `languages`, and the summarizer received `english_summaries` from the config.
- [ ] **Step 2: Run the tests.** Expect them to fail.
- [ ] **Step 3: Implement.**
  - Add `"languages": {"type": "array", "items": {"type": "string"}}` to `SUMMARY_SCHEMA`. Don't make it required.
  - Add this line to the prompt bullets: `- "languages": the languages spoken on the call, as ISO 639-1 codes in order of first use.`
  - Add `{english}` to the prompt, with the verbatim instruction or an empty string.
  - In `server.py`, pass `english=config.get("english_summaries", True) is not False`.
  - In `call_session.py`, put `notes.languages` into the payload as `"languages"`. Use `None` when the summary failed.
- [ ] **Step 4: Run the new tests, then the full backend suite.** Expect everything to pass.
- [ ] **Step 5: Commit** with the message `feat(calls): summaries in English whatever the caller's language, and the languages spoken (#54)`.

### Task 3: Frontend and docs

**Files:**
- Modify:
  - `frontend/src/types/api.ts`;
  - `frontend/src/features/settings/ReceptionistSection.tsx`, `settings-form.ts`;
  - `frontend/src/features/audit/describe.ts`, which needs a label for the setting change;
  - the call-log list and call detail components in `frontend/src/features/call-logs/`, including the filter bar and the transcript lines;
  - the call-logs API client, for the `language` parameter.
- Create: `frontend/src/features/call-logs/language.ts`, which exports `languageNames(codes: string[]): string` and `spokenBadge(codes: string[] | null): string | null`.
- Docs:
  - README feature list;
  - `CHANGELOG.md` `[Unreleased]` → Added;
  - `docs/admin-and-settings.md`, with a row for the switch.
- Tests: `language.test.ts`; extend the existing settings, call-log list and call-detail tests.

**Interfaces:** consumes everything Task 1 produces.

- [ ] **Step 1: Write failing tests:**
  - `language.test.ts`:
    - `spokenBadge(["ar"])` returns `"Spoken in Arabic"`;
    - `spokenBadge(["ar","en"])` returns `"Spoken in Arabic, English"`;
    - `spokenBadge(["en"])` returns `null`;
    - `spokenBadge(null)` returns `null`;
    - `spokenBadge(["zz"])` returns `"Spoken in ZZ"`.
  - **Settings:** the switch "Write call summaries in English" is shown checked, and turning it off sends `english_summaries: false`.
  - **Call list and detail:** the badge shows for `["ar"]` but not for `["en"]`, and each transcript line has `dir="auto"`.
  - **Filter:** choosing Arabic requests `language=ar`. The filter's options are a fixed list: Arabic, English, Hindi, Urdu, Tagalog, French, Russian and Chinese, plus "Any language".
- [ ] **Step 2: Run** with
  ```
  /c/Users/nrivera/tools/node/... npx vitest run <files>
  ```
  Expect the tests to fail.
- [ ] **Step 3: Implement,** following the existing switch and filter components and `DESIGN.md`.
- [ ] **Step 4: Run** `tsc -b --noEmit`, `npm run lint` and the full `npx vitest run`. Expect everything to pass except the known WaitingAudio "uploads only with the rights confirmation" failure on Node 24.
- [ ] **Step 5: Commit** with the message `feat(call-logs): language badge and filter, English summaries switch; docs (#54)`.
