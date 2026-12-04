# English call summaries (issue #54, narrowed)

## Intent
Managers who don't speak the caller's language still need to know what every call was about. Keevah keeps the transcript in the language the caller spoke, and writes the summary and action items in English, so everyone in the organisation can read them.

## Goals
- The summary and action items are written in English for every call, whatever language was spoken. This is controlled by an on/off switch for each organisation.
- The language or languages spoken on each call are recorded and shown.
- The transcript and the caller's message stay as they were said.

## Non-goals (agreed with the user, 2026-12-04)
- **No translated transcript, and no side-by-side view.** The original transcript is enough.
- **No "summarise into" language choice.** Summaries are English only.
- **Past calls are not re-summarised.**
- **No search by English words in non-English transcripts.**

## Anti-goals
- **Names, numbers, extensions, dates and booking details must not be translated or "corrected".**
  - They are copied exactly as said.
  - A name said in a non-Latin script keeps its original spelling in brackets, for example "Ahmed (أحمد)".
- **No new AI provider and no second AI pass.** Translation happens in the existing post-call summary request, to the same provider. This keeps the data-residency note in #34 true.

## Approaches
1. **Chosen: the existing summary step writes in English.** One request, as today. It adds a language field to the reply.
2. **A second pass to translate the summary.** This doubles the cost and the delay for the same result. Rejected.
3. **Translate on demand in the dashboard.** This costs money every time a call is viewed, and is slow. Rejected.

## Design
- **Setting:** `Tenant.english_summaries`, a boolean, on by default for both new and existing organisations. It is my call that existing organisations get it on too.
  - It follows `noise_reduction` end to end:
    - the model and column, with an ALTER in `backend/database.py`;
    - the tenant schemas;
    - the permission map (`Cap.SETTINGS_RECEPTION`);
    - the internal call config (`backend/routers/internal.py`, `schemas/internal.py`);
    - the Reception settings screen.
  - The switch is labelled "Write call summaries in English", with the hint "The transcript stays in the language the caller spoke."
  - Changes are audited as for other reception settings.
- **Summary step** (`telephony/summary.py`):
  - When the switch is on, the prompt tells the model to write the summary and action items in English, and to keep names, numbers, extensions, dates and booking details exactly as said, with non-Latin names followed by their original spelling in brackets.
  - When the switch is off, the language instruction is left out, so the behaviour is the same as today.
  - The schema always gains `languages`: the languages spoken, as ISO 639-1 codes in order of first use, for example `["ar", "en"]`.
  - The model's reply is validated: codes must be lowercase two-letter strings, with at most 5 kept and the rest dropped.
- **Storage:** `CallLog.languages`, plain JSON with nothing encrypted, because a language code isn't personal. It is null when unknown or for older calls. It is sent through the ingest schema.
- **Call logs UI:**
  - A "Spoken in Arabic" badge (or "Arabic, English") appears on the call page and in the list, but only when a language other than English was spoken.
  - The transcript is shown with `dir="auto"` on each line, so Arabic reads right to left.
  - A "Language" filter is added to the call list.
  - The CSV export gains a `languages` column.
- **Emails and webhooks:** no change. They already use the summary.

## Left to the builder
- How language names are displayed: use `Intl.DisplayNames` in the frontend, and keep a small map in Python for the CSV or keep the codes there.
- Where exactly the filter sits in the existing call-log filter bar.
- Test wording.

## Verification
- **Unit tests for the summary step:**
  - the English instruction is present when the switch is on and absent when it is off;
  - the languages are parsed and cleaned.
- **Backend tests:**
  - the setting round-trip and its permission;
  - ingesting and storing languages;
  - the language filter;
  - the CSV column.
- **Frontend tests:** the badge, the filter and the switch.
- **A live check with a test call in Arabic,** if a key and phone system are available. Otherwise, a recorded transcript fed through the summary step with the real model, only if the user allows the cost.
