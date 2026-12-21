# Contacts: Keep Permanently, More Details, How to Say the Name (#68) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An admin can keep any contact for good. Contacts hold a company, email, job title, notes and labelled extra numbers. Each contact, and any other name, can have a "how to say it" respelling that Keeva uses on every call.

**Architecture:**
- **Data.** New columns on `contacts` (`backend/models/contact.py`) and one new table `name_sounds` for names that aren't contacts. The existing routes in `backend/routers/contacts.py` and the service in `backend/services/contacts.py` grow, plus CSV import/export and a "say it" preview built on the existing `synthesize_announcement`.
- **Calls.** The telephony prompt gets the respelling through `ReturningCaller` and a new `name_sounds` list on `TelephonyConfig`.
- **Suggestions.** A caller's own correction comes back through `collect_caller_info` and becomes a suggestion, the same way a different name is suggested today.

**Tech Stack:** FastAPI + SQLAlchemy (SQLite, `create_all` + `_ensure_column` in `backend/database.py`), Gemini Live telephony (`telephony/`), pytest in Docker (`bash .superpowers/pytest.sh <paths> -q`), React + TS + react-hook-form/zod + TanStack Query + msw/vitest (`bash .superpowers/dash.sh`).

**Spec:** Showcase issue b34tl86/Keevah #68, "Keep contacts permanently, how to say a name, and company, email, other numbers and more details". There is no separate design doc. The decisions this plan makes on the issue's "To decide" points, and where it is silent, are listed under **Decisions** and are binding for every task.

## Global Constraints

- Nothing changes for existing contacts. They keep their name and number. Contacts saved from calls keep expiring unless kept. Hand-added and dial-out contacts become `kept = True` on upgrade, because today they are never removed.
- Permissions are the same as today:
  - `Cap.CONTACTS_VIEW` to see and export;
  - `Cap.CONTACTS_EDIT` to add, edit, keep, import, preview the sound and set name sounds;
  - `Cap.CONTACTS_DELETE` to delete and merge.
- Field limits:
  - `company` 120
  - `email` 254, checked for shape with the existing email validator used by staff/users (grep `EmailStr`/`email_problem` in `backend/schemas`)
  - `job_title` 80
  - `notes` 1000
  - `say_as` 60
  - at most 4 other numbers
- Other numbers are checked as the main number is (`contacts.checked` rules: a UAE number, or an unchanged existing one).
- Number labels are exactly `mobile`, `office`, `home`, `other` (shown as Mobile, Office, Home, Other).
- `say_as` may contain only letters (any script), spaces, `'` and `-`, 1–60 characters. It is the same character rule as `_plain_name` in `telephony/gemini_audio_bridge.py:130`, so the prompt never drops it. It is never shown as the name: Call logs, Reception, the live-call card and the Contacts list keep showing `name`.
- **Notes and email never go into the call prompt.** The company does, for a returning caller.
- New contact fields never go into audit details as values. `contact.updated` gains `"changed": [<field names>]` for the new fields. Name and number keep their existing before/after.
- `MAX_NAME_SOUNDS = 100` per organisation.
- CSV import: at most 1000 rows and 1 MB. It matches by number (main or other) to update, otherwise adds. The existing `MAX_CONTACTS` (1000 hand-added/dialled) cap still applies.
- The "say it" preview is rate-limited to `10/minute` per user. Nothing is stored or cached by name.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Decisions (made by this plan)

1. **No automatic keeping after N calls.** The issue leaves it open. Keeping stays an admin's choice, which is simpler and predictable. It can be added later.
2. **Optional details.** Company, email, job title, notes and labelled numbers are in. Address, website and preferred language are left out: nothing in Keevah would use them yet.
3. **No setting to let Keeva read notes or email.** Neither ever reaches the prompt, so there is no switch to build.
4. **Labelled numbers reuse `other_numbers`.** The existing `other_numbers` JSON list (merged numbers, already matched on incoming calls) stays the list of extra numbers. A new `number_labels` JSON dict (`{e164: label}`) labels them. Unlabelled numbers (old merges) show as "Other". Matching code is untouched.
5. **A caller erasure honours "kept"** exactly as it honours "added by hand" today. It deletes contacts that aren't kept. A kept contact is the business's own record, removed only by an admin, as the issue says.
6. **"Names that aren't contacts".** A short "How to say names" list on the Contacts page. Each entry is a written name plus a respelling (for example a department head). Keeva is told to say those names that way whenever they come up. If a contact has its own `say_as`, the contact's wins for that caller.
7. **Pronunciation suggestions come from the caller.** `collect_caller_info` gets an optional `name_said_as` argument. The call log stores it as `caller_say_as`. `returning_callers.after_call` turns a new one into `contact.suggested_say_as`, unless it equals the current `say_as` or `dismissed_say_as`. A call never changes a contact by itself.
8. **"Staff phone lookup"** isn't a separate feature in the code today. The company appears wherever the saved contact name already appears: the Reception card, the live-call card, call details, Call logs, and the AI receptionist's returning-caller context.

## Review Focus

1. **A number that is a merged/other number on contact A is typed as a new contact's main number or other number.** Expect a 422 "already saved as A" on the field, as for a main number today. Covered in Task 2.
2. **An import row whose number matches contact A's other number.** It updates A; it doesn't create a duplicate or hit the unique constraint. A row with a bad email or number is reported with its row number while the good rows are still saved. Covered in Task 3.
3. **Retention on an org with `retention_days` set, holding a call-saved contact last called 2 years ago with `kept=True`, and one with `kept=False`.** Only the unkept one goes. After upgrade, hand-added contacts are `kept=True`. Covered in Task 1.
4. **A respelling with digits, emoji or 61 characters; a caller's `name_said_as` that fails the rule.** The API answers 422. The call-time suggestion is silently ignored, never crashing the ingest. Covered in Tasks 2 and 5.
5. **Another organisation's contact id in keep (bulk), the say preview, or a name-sound delete; an import file that is not CSV/UTF-8.** These give 404, or 422 for the file, with nothing changed. Covered in Tasks 2–4.

---

### Task 1: New fields, the upgrade, and retention honouring "kept"

**Files:**
- Modify: `backend/models/contact.py`. Add:
  - `kept: bool` (default False)
  - `company`, `email`, `job_title`, `notes` (String, nullable)
  - `say_as` String(60)
  - `number_labels` JSON
  - `suggested_say_as` String(60)
  - `dismissed_say_as` String(60)
- Create: `backend/models/name_sound.py`. Table `name_sounds`: `id`, `tenant_id` (FK CASCADE, index), `name` String(80), `say_as` String(60), `created_at`, `created_by` String(254); `UniqueConstraint("tenant_id", "name")`. Register it in `backend/models/__init__.py`.
- Modify: `backend/database.py` `run_migrations` after the contacts block (:245): `_ensure_column` for each new column. Backfill `kept`, guarded by "column was missing": `UPDATE contacts SET kept = 1 WHERE source != 'call'`.
- Modify: `backend/services/retention.py` `_purge_caller_contacts` :65: add `Contact.kept.is_(False)`; update the docstrings at :3 and :66.
- Modify: `backend/services/caller_data.py` `_erase_contacts` :299: delete where `source == SOURCE_CALL and not kept`. `_find_contacts` marks kept contacts as kept (today: "not from a call").
- Test: `tests/test_retention.py`, `tests/test_contacts_upgrade.py` (new), `tests/test_caller_data.py`

**Interfaces:**
- Produces the columns above. Every later task reads them. `NameSound` model.

- [ ] **Step 1: Write the failing tests**:

```python
def test_a_kept_contact_saved_from_a_call_outlives_retention(db, tenant):
    tenant.retention_days = 30
    old = NOW - timedelta(days=700)
    kept = Contact(tenant_id=tenant.id, name="Johann", number="+971501111111", source="call", kept=True, last_called_at=old)
    gone = Contact(tenant_id=tenant.id, name="Sara", number="+971502222222", source="call", kept=False, last_called_at=old)
    purge_expired(db, now=NOW)
    assert {c.name for c in db.scalars(select(Contact))} == {"Johann"}

def test_the_upgrade_keeps_hand_added_and_dialled_contacts_and_not_call_saved_ones(engine):
    # old contacts table without the new columns, rows with source admin, dial_out, call → run_migrations
    assert kept_by_source == {"admin": True, "dial_out": True, "call": False}

def test_erasing_a_caller_leaves_a_kept_contact(...):
    # call-saved contact kept=True, then caller erase → still there; kept=False → removed
```

- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/pytest.sh tests/test_retention.py tests/test_contacts_upgrade.py tests/test_caller_data.py -q`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the same command plus `tests/test_contacts_and_pins.py tests/test_returning_callers.py`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(contacts): keep a contact permanently; room for more details (#68)`

### Task 2: Contacts API (details, labelled numbers, keep and bulk keep)

**Files:**
- Modify: `backend/routers/contacts.py`: `ContactIn` :24, `ContactOut` :30, `POST /contacts` :93, `PUT /contacts/{id}` :107, `merge` :144; new `POST /contacts/keep`
- Modify: `backend/services/contacts.py`: `checked` :61 grows to check the other numbers; `merge` :129 carries the new fields; new `say_as_problem(text: str) -> str | None` (the character rule from Global Constraints, returning the say_as message or None)
- Test: `tests/test_contact_details.py` (new)

**Interfaces:**
- `class OtherNumber(BaseModel): number: str (max 40); label: Literal["mobile","office","home","other"] = "other"`
- `ContactIn` adds:
  - `company: str | None`, `email: str | None`, `job_title: str | None`, `notes: str | None`, `say_as: str | None`
  - `other_numbers: list[OtherNumber] = []` (max 4)
  - `kept: bool | None = None`. On create, `None` means True (a contact added by hand is kept, as today). On update, `None` leaves it unchanged.
  - Blank strings become None. `extra="forbid"` stays.
- `ContactOut` adds the same fields, plus:
  - `other_numbers: list[{number, label}]`, built from `other_numbers` + `number_labels`, with "other" when there is no label;
  - `suggested_say_as`.
- `contacts.checked_details(db, tenant_id, payload, *, editing: Contact | None) -> dict`. It returns the cleaned new fields and the E.164 other numbers. Errors are `field_error(<field>, msg, 422)`, with field names `company`, `email`, `job_title`, `notes`, `say_as` and `other_numbers.<i>`. Messages:
  - email: "Enter an email address like name@example.com"
  - say_as: "Use letters only, as it should sound, for example Yohann"
  - a duplicate number: "This number is already saved for {name}" (an existing wording in `checked`, if there is one: reuse it)
  - more than 4: "Up to 4 other numbers"
- A number may not repeat the contact's own main number, and may not be any other contact's main or other number.
- `POST /contacts/keep`:
  - Body: `{ids: list[int] (1..500), kept: bool}`. Needs `CONTACTS_EDIT`.
  - Ids not in this org are ignored. It returns `{"updated": n}`.
  - It writes one audit line `contact.kept` with `{"count": n, "kept": bool}`.
  - Single-contact keeping goes through `PUT` with `kept`.
- Audit: `contact.updated` details gain `"changed": sorted(new-field names whose values changed)`, plus `"kept": bool` when that changed. Values are never written.

- [ ] **Step 1: Write the failing tests**:

```python
def test_a_contact_holds_company_email_title_notes_and_labelled_numbers(admin_client, tenant):
    body = {"name": "Johann Weber", "number": "0501111111", "company": "Weber GmbH", "email": "johann@weber.de",
            "job_title": "Buyer", "notes": "Prefers morning calls", "say_as": "Yohann",
            "other_numbers": [{"number": "042222222", "label": "office"}]}
    c = admin_client.post(f"/api/tenants/{tenant.id}/contacts", json=body, headers=H).json()
    assert c["kept"] is True and c["other_numbers"] == [{"number": "+97142222222", "label": "office"}]
    assert (c["company"], c["say_as"]) == ("Weber GmbH", "Yohann")

def test_a_call_from_an_other_number_is_recognised_as_the_contact(db, tenant, ...):
    assert contacts.by_number(db, tenant.id, "+97142222222").name == "Johann Weber"

@pytest.mark.parametrize("field,value", [("email", "not-an-email"), ("say_as", "Yo4nn"), ("say_as", "Y" * 61),
                                         ("company", "x" * 121), ("notes", "x" * 1001)])
def test_bad_details_are_refused_on_their_field(admin_client, tenant, field, value):
    r = admin_client.post(..., json={"name": "A", "number": "0501111111", field: value}, headers=H)
    assert r.status_code == 422 and _error_field(r) == field

def test_an_other_number_already_saved_for_someone_else_is_refused(...):  # field other_numbers.0, names the other contact

def test_keeping_many_contacts_at_once_is_one_audit_line_and_ignores_other_orgs(...):
    r = admin_client.post(f".../contacts/keep", json={"ids": [a.id, b.id, other_org_contact.id], "kept": True}, headers=H)
    assert r.json() == {"updated": 2} and _audit(db, "contact.kept")[0].details == {"count": 2, "kept": True}

def test_an_edit_logs_which_details_changed_but_never_their_values(...):
    d = _audit(db, "contact.updated")[-1].details
    assert d["changed"] == ["email", "notes"] and "johann@weber.de" not in json.dumps(d)

def test_merging_keeps_the_details_and_labels(...)
def test_a_manager_without_contact_editing_cannot_keep(...)  # 403, mirroring test_contacts_and_pins.py:104
```

- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/pytest.sh tests/test_contact_details.py -q`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_contact_details.py tests/test_contacts_and_pins.py tests/test_returning_callers.py tests/test_contact_names_in_calls.py -q`. Expected: pass.
- [ ] **Step 5: Commit** `feat(contacts): company, email, job title, notes, labelled numbers and keeping in bulk (#68)`

### Task 3: CSV export and import

**Files:**
- Create: `backend/services/contacts_csv.py`
- Modify: `backend/routers/contacts.py`: `GET /contacts/export`, `POST /contacts/import`
- Test: `tests/test_contacts_csv.py` (new)

**Interfaces:**
- Columns, in order: `name, number, company, email, job_title, notes, say_as, kept, mobile, office, home, other`.
  - `kept` is `yes` or `no`.
  - Each label column holds that label's numbers joined by `; `.
- `contacts_csv.write(contacts) -> str`.
- `contacts_csv.read(db, tenant_id, data: bytes, actor: str) -> ImportResult(added: int, updated: int, problems: list[{"row": int, "field": str, "message": str}])`.
  - Row numbers count the header as row 1.
  - Each row goes through the same `checked` and `checked_details` as the API.
  - A missing `kept` means `yes`. An empty cell leaves that field unchanged on update.
  - It is one transaction for the good rows.
- `GET /contacts/export` needs VIEW. It returns `text/csv` with filename `contacts.csv`. Audit `contacts.exported` with `{"rows": n}`.
- `POST /contacts/import`:
  - Multipart `file`. Needs EDIT. Rate limit `5/minute`.
  - It refuses with a 422 (field `file`): over 1 MB, more than 1000 rows, not UTF-8, or missing the `name` or `number` header.
  - It returns `ImportResult`. Audit `contacts.imported` with `{"added", "updated", "problems": len}`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_export_then_import_round_trips_every_field(admin_client, ...):
    csv_text = admin_client.get(f".../contacts/export").text
    # delete all, import the same text
    assert r.json() == {"added": 2, "updated": 0, "problems": []} and _contacts(db) == before

def test_an_import_row_matching_an_other_number_updates_that_contact(...):
    # row number = A's office number, company "New Co" → {"added": 0, "updated": 1}, A.company == "New Co"

def test_bad_rows_are_reported_and_good_rows_still_saved(...):
    # row 2 ok; row 3 email "x"; row 4 number "123"
    assert body["added"] == 1 and body["problems"] == [{"row": 3, "field": "email", "message": ANY},
                                                       {"row": 4, "field": "number", "message": ANY}]

def test_a_file_that_isnt_a_contacts_csv_is_refused(...):  # latin-1 bytes / no header / 2 MB → 422 field "file"
def test_export_and_import_are_in_the_audit_log(...)
```

- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/pytest.sh tests/test_contacts_csv.py -q`
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to check they pass.**
- [ ] **Step 5: Commit** `feat(contacts): export and import contacts as CSV (#68)`

### Task 4: How names are said (the list, the preview and suggestions)

**Files:**
- Modify: `backend/routers/contacts.py`:
  - `GET`/`PUT /name-sounds`
  - `POST /contacts/say`
  - `POST /contacts/{id}/suggestion` gains `field`
- Modify: `backend/services/contacts.py`: `say_as_problem(text) -> str | None` (the character rule). Task 2 needs it first, so Task 2 creates it and this task reuses it.
- Modify: `backend/models/call_log.py` (`caller_say_as`), `backend/database.py`, `backend/services/returning_callers.py` `after_call`
- Test: `tests/test_name_sounds.py` (new), `tests/test_returning_callers.py` (suggestion part)

**Interfaces:**
- `GET /name-sounds` (VIEW) returns `[{"name", "say_as"}]`, sorted by name.
- `PUT /name-sounds` (EDIT):
  - Body `[{"name", "say_as"}]`, which replaces the list (max `MAX_NAME_SOUNDS`).
  - `name` follows the contact name rule (`name_problem`). Duplicate names, ignoring case, are a 422 on `items.<i>.name`.
  - Audit `contacts.name_sounds_changed` with `{"count": n}`.
- `POST /contacts/say` (EDIT, `10/minute`):
  - Body `{"say_as": str}`, checked with `say_as_problem`.
  - It returns `audio/wav` of Keeva saying exactly that text, in the organisation's voice (`tenant.ai_voice`). It calls `synthesize_announcement(gemini_connector(gemini_key.current()), ai_models.get_models(db).live_model, text, voice=tenant.ai_voice)` then `pcm_to_wav`, as `backend/services/voice_service.py:48` does.
  - `PreviewUnavailable` or no key gives 503 "Keeva can't say it right now. Try again in a minute."
- Suggestion: `SuggestionIn{accept: bool, field: Literal["name","say_as"] = "name"}`.
  - For `say_as`: accept sets `say_as = suggested_say_as` (re-checked); dismiss sets `dismissed_say_as`. Both clear `suggested_say_as`.
  - 409 when there is nothing to answer.
  - Accepting writes `contact.updated` with `{"changed": ["say_as"], "suggested": True}`.

- [ ] **Step 1: Write the failing tests**:

```python
def test_the_name_sounds_list_is_replaced_and_logged(...)
def test_two_sounds_for_the_same_name_are_refused(...)  # "Johann" and "johann" → 422 items.1.name
def test_the_say_preview_returns_keevas_voice_for_the_respelling(admin_client, monkeypatch, ...):
    # monkeypatch synthesize_announcement to capture (text, voice) and return b"\0\0" * 10
    assert r.headers["content-type"] == "audio/wav" and captured == ("Yohann", tenant.ai_voice)
def test_the_preview_refuses_digits_and_is_rate_limited(...)  # 422; the 11th call in a minute → 429
def test_accepting_a_sound_suggestion_sets_how_to_say_it(...)
def test_dismissing_a_sound_suggestion_stops_it_coming_back(...)  # after_call with the same say_as → no suggestion
```

- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/pytest.sh tests/test_name_sounds.py tests/test_returning_callers.py -q`
- [ ] **Step 3: Implement.**
  - Add `caller_say_as` (String 60, nullable) to `backend/models/call_log.py`, with `_ensure_column(conn, "call_logs", "caller_say_as", "VARCHAR(60)")`. Task 5 fills it at ingest.
  - `returning_callers.after_call` (:113–117) sets `contact.suggested_say_as = call_log.caller_say_as`, unless it is empty, equals `say_as`, or equals `dismissed_say_as`.
- [ ] **Step 4: Run them to check they pass.**
- [ ] **Step 5: Commit** `feat(contacts): how to say a name: a list for any name, a spoken preview, and suggestions from calls (#68)`

### Task 5: Keeva uses the respelling and the company on calls

**Files:**
- Modify: `backend/schemas/internal.py` `ReturningCaller` :39 (adds `say_as: str | None = None`, `company: str | None = None`); `TelephonyConfig` (adds `name_sounds: list[NameSoundOut] = []`, max 100)
- Modify: `backend/services/returning_callers.py` `context` :76 (fills them from the contact); `backend/routers/internal.py` `_returning_caller` :113 and the config build (:195: `name_sounds` from the table); the call-log ingest (wherever `caller_company` from `collect_caller_info` is stored) stores `caller_say_as` after `say_as_problem` passes, and drops it silently otherwise
- Modify: `telephony/gemini_audio_bridge.py`:
  - `_returning_lines` :145
  - the prompt builder near :352 (a "how to say names" block)
  - the `collect_caller_info` declaration :702 (adds `name_said_as`)
- Modify: `telephony/call_session.py`: `_caller_details` :1123 passes the respelling for the colleague briefing; `_on_collect_info` carries `name_said_as` into the call record sent to the backend
- Modify: `telephony/server.py:116` (passes `name_sounds`)
- Test: `tests/test_gemini_bridge.py`, `tests/test_call_session.py`, `tests/test_returning_callers.py`, `tests/test_internal*.py` (the internal config test)

**Interfaces:**
- Prompt wording (exact):
  - Returning caller with a respelling, appended to the existing "Is that {name}?" line: `Their name is written {name} and said "{say_as}": always say it that way, and never spell it out.`
  - Returning caller with a company: `They're with {company}.` A company that fails the `_plain_name`-style check (letters, digits, space and `.'&-`, at most 60) is left out.
  - Name sounds block, only when the list is non-empty: `How to say some names: when you say one of these, say it the way shown. {name} is said "{say_as}"; …` (at most 100, joined with `; `).
- The `collect_caller_info` property: `"name_said_as": {"type": "string", "description": "Only if the caller tells you how their name is said, or corrects how you said it: the name spelled the way it sounds, in plain letters (for example Yohann for Johann)."}`.
- Changing the prompt changes the pinned SHA-256 digests in `tests/test_gemini_bridge.py`, `tests/test_call_session.py` and `tests/test_return_call_telephony.py`. Update them from the `- <old>` / `+ <new>` pairs in the failures, and repeat until none fail. Only prompts that now have a non-empty block may change. A prompt with no say_as, company or name sounds must keep its old digest, and the test `test_the_closed_office_prompt_without_a_return_call_is_unchanged` proves it.

- [ ] **Step 1: Write the failing tests**:

```python
def test_a_returning_callers_respelling_is_used_and_the_written_name_kept(...):
    prompt = _prompt(returning_caller={"name": "Johann", "say_as": "Yohann"})
    assert 'Their name is written Johann and said "Yohann"' in prompt

def test_the_company_helps_but_notes_and_email_never_reach_the_prompt(db, tenant, ...):
    # contact with company, notes "VIP secret", email → internal config's returning_caller
    assert cfg["returning_caller"]["company"] == "Weber GmbH" and "VIP secret" not in json.dumps(cfg)

def test_name_sounds_go_into_the_prompt(...):  # 'Johann is said "Yohann"' in the prompt
def test_a_prompt_without_any_of_this_is_unchanged(...)  # digest equal to the pre-change pinned value
def test_a_callers_correction_becomes_a_suggestion_never_a_change(...):
    # ingest with caller_say_as "Yohann" for a contact Johann → contact.say_as is None, suggested_say_as == "Yohann"
def test_a_correction_that_isnt_plain_letters_is_ignored(...)  # "Yo4nn" → nothing stored, ingest 200
def test_the_briefing_to_a_colleague_says_the_name_as_it_sounds(...)  # _caller_details uses say_as when present
```

- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/pytest.sh tests/test_gemini_bridge.py tests/test_call_session.py tests/test_returning_callers.py tests/test_return_call_telephony.py -q`
- [ ] **Step 3: Implement**, then update the pinned digests as described.
- [ ] **Step 4: Run** the telephony and internal tests (`tests/test_gemini_bridge.py tests/test_call_session.py tests/test_return_call_telephony.py tests/test_returning_callers.py tests/test_internal*.py tests/test_consult*.py tests/test_meetings.py`). Expected: all pass, except the known flaky `test_meetings.py::test_drop_of_someone_who_joined_while_their_ring_looked_for_them`.
- [ ] **Step 5: Commit** `feat(calls): Keeva says a name the way it sounds and knows a returning caller's company (#68)`

### Task 6: The company where the contact's name shows

**Files:**
- Modify: `backend/routers/live_calls.py` `GET /context` :198–224 (adds `contact_company`); `backend/services/call_service.py` `contact_names` :185 and `names_for` users (returns the company too, as `contact_company` on the list and detail; it does not overwrite `caller_company` from the call)
- Modify: `frontend/src/types/api.ts` (:1244 context type; call log types gain `contact_company?: string | null`), `frontend/src/features/reception/api.ts:21` `contextLine` ("Saved as Johann Weber, Weber GmbH"), `features/dashboard/LiveCalls.tsx:185`, `LiveCallDialog.tsx:94`, `features/call-logs/CallDetailSheet.tsx:333/:393`, `CallLogRows.tsx:56`, `CallLogsPage.tsx:396`
- Test: `tests/test_contact_names_in_calls.py`, `tests/test_live_calls*.py`; the matching frontend tests

**Interfaces:**
- Company shown is `call.caller_company || call.contact_company`. The caller's own words from this call win.
- Display: the name on its line, then the company in muted text after it, separated by a thin space and comma. On phone width the company goes on its own line under the name. When it is empty, nothing is added.

- [ ] **Step 1: Write the failing tests.** Backend: the context and the call list both carry `contact_company` for a saved contact's number, and none for opted-out callers (mirror the existing opted-out test). Frontend: the Reception context line reads "Saved as Johann Weber, Weber GmbH". A call row without `caller_company` shows the contact's company.
- [ ] **Step 2: Run them to check they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `bash .superpowers/pytest.sh tests/test_contact_names_in_calls.py tests/test_live_calls*.py -q` and the dashboard checks. Expected: pass.
- [ ] **Step 5: Commit** `feat(calls): show a saved contact's company next to their name (#68)`

### Task 7: Contacts page (list, kept, bulk keep, details, import/export)

**Files:**
- Modify: `frontend/src/types/api.ts` `Contact` :207 and `ContactInput` :231
- Modify: `frontend/src/features/contacts/api.ts` (`contactApi.keep`, `exportUrl`, `importFile`)
- Modify: `frontend/src/features/contacts/ContactsPage.tsx`, `ContactRows.tsx`, `labels.ts`
- Create: `frontend/src/features/contacts/ContactDetails.tsx` (the detail view), `ImportDialog.tsx`
- Test: `frontend/src/features/contacts/ContactsPage.test.tsx` (`makeContact` :15 gains every new field with null/[]/false defaults), `ImportDialog.test.tsx` (new)

**Interfaces:**
- Desktop table:
  - Columns: a selection checkbox; name, with a pin icon (`PinIcon`, tooltip "Kept: the retention period never removes it") when kept, and the job title muted under it; company; number (+N other); history; actions.
  - On phone width the rows show the name, company and pin.
- Filter "Kept": All contacts / Kept / Can expire. "Can expire" means `source === "call" && !kept`. It sits next to the existing source filter.
- Search (`searchText` :65) also covers company, email, job title, notes, say_as and every other number.
- Selecting rows shows a bar: "{n} selected", "Keep permanently", "Let expire", "Clear". It calls `contactApi.keep(ids, kept)`, then invalidates `contactKeys.list`, then toasts "Kept {n} contacts" or "{n} contacts can expire again".
- Pressing a row's name opens `ContactDetails` (a sheet, like the call detail sheet). It shows all fields, the labelled numbers, the notes labelled "Notes (staff only, never said to callers)", "Kept" or "Can expire" with the date it would expire if not kept, plus Edit and Delete as today.
- Header buttons, gated by caps: "Export CSV" (VIEW) and "Import CSV" (EDIT). `ImportDialog` takes a file input, shows the result "Added {a}, updated {u}" and lists problems as "Row {row}: {message}".

- [ ] **Step 1: Write the failing tests**:
  - A kept contact shows the pin with its tooltip text.
  - The "Can expire" filter shows only unkept call-saved contacts.
  - Searching "weber" finds by company.
  - Selecting two rows and pressing "Keep permanently" posts `{ids:[..], kept:true}` and toasts "Kept 2 contacts".
  - The details sheet shows "Office" with the number and the notes label.
  - Import shows "Row 3: …" problems.
- [ ] **Step 2: Run them to check they fail.** `bash .superpowers/dash.sh > .superpowers/dash.log 2>&1; tail -40 .superpowers/dash.log`
- [ ] **Step 3: Implement.** Keep the page's existing structure and components (`SortableHead`, `FilterSelect`, `SortBar`). Check at desktop, tablet and 375 px that nothing overlaps (the screenshot harness notes are in memory `work-state`).
- [ ] **Step 4: Run** the dashboard checks. Expected: whats-new, tsc, vitest and build pass, with the initial JS still under the 202 KB budget (the import dialog and details sheet are lazy if needed).
- [ ] **Step 5: Commit** `feat(contacts): kept contacts, more details, bulk keep, and CSV import/export on the Contacts page (#68)`

### Task 8: Contact dialog, how to say it, and the name sounds card

**Files:**
- Modify: `frontend/src/features/contacts/ContactDialog.tsx` (zod schema :30, `FIELDS` :29)
- Create: `frontend/src/features/contacts/SayItButton.tsx`, `NameSoundsCard.tsx`
- Modify: `ContactRows.tsx` `Suggestion` :13 (a `field` prop for "say_as"), `ContactsPage.tsx` :178/:348/:393 (renders the say-as suggestion too)
- Test: `ContactsPage.test.tsx`, `ContactDialog.test.tsx` (new, if none), `NameSoundsCard.test.tsx` (new)

**Interfaces:**
- Dialog fields, in order: name; number; "How to say it" (`say_as`, helper text: "Only if the name isn't said the way it's written, for example Yohann for Johann. Keeva uses it on calls; it's never shown as the name.") with a `SayItButton`; company; job title; email; other numbers (up to 4 rows of a number input + label select Mobile/Office/Home/Other + remove, then "Add a number"); notes (textarea, helper "Staff only, never said to callers"); a "Keep permanently" switch (default on for a new contact).
- `FIELDS` includes every server field name, including `other_numbers.<i>`, so `applyFieldErrors` focuses the right input.
- `SayItButton({ text })`: "Play" button, disabled while empty or invalid. It POSTs `/contacts/say`, plays the WAV through an `Audio` object URL, and revokes the URL when playback ends. On 503 or 429 it toasts the server message.
- Suggestion copy for `say_as`: "Johann told Keeva it's said "Yohann"." with buttons "Use it" / "Keep as it is".
- `NameSoundsCard`: card title "How to say names". Description: "For names Keeva might say that aren't contacts, such as a colleague or department head." It has an editable list of name + "Said as" + Play + remove, an "Add a name" button and a Save button. Saving PUTs the whole list. Server errors map onto `items.<i>.<field>`. It is placed under `CallerSettingsCard` on the Contacts page, visible with VIEW and editable with EDIT.

- [ ] **Step 1: Write the failing tests**:
  - Saving the dialog with an other number posts `other_numbers: [{number, label: "office"}]`.
  - A 422 on `other_numbers.0` focuses that input.
  - The "say_as" field rejects "Yo4nn" client-side with the server's wording.
  - Play posts `{say_as: "Yohann"}`.
  - The say_as suggestion's "Use it" posts `{accept: true, field: "say_as"}`.
  - NameSoundsCard saves the list, and shows a 422 under the second row's name.
- [ ] **Step 2: Run them to check they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** the dashboard checks. Expected: pass.
- [ ] **Step 5: Commit** `feat(contacts): edit every detail, hear how a name is said, and set how other names are said (#68)`

### Task 9: Caller data requests, docs and changelog

**Files:**
- Modify: `backend/services/caller_data.py` `_export_contacts` :293 (adds company, email, job_title, notes, say_as, kept and labelled `other_numbers`); name search :651 also matches `say_as` and `company`
- Modify: the contacts doc (`grep -rln "Contacts" docs/*.md`), `CHANGELOG.md` `[Unreleased]`, and the What's new source if the dash.sh check needs it
- Test: `tests/test_caller_data.py`, `tests/test_org_erasure.py`

- [ ] **Step 1: Write the failing tests.**
  - A caller's export includes every new field of their contact.
  - Erasing a caller removes an unkept call-saved contact with its details, and leaves a kept one (Decision 5).
  - Removing an organisation removes its `name_sounds` rows (cascade). Assert the count is 0.
- [ ] **Step 2: Run them to check they fail, then implement, then check they pass.** `bash .superpowers/pytest.sh tests/test_caller_data.py tests/test_org_erasure.py -q`
- [ ] **Step 3: Docs.** Cover keeping a contact, the new details, other numbers, how to say a name (contact and list), the Play button, suggestions from calls, and CSV import/export with its columns. Add the CHANGELOG `[Unreleased]` → Added line: "Contacts can be kept permanently and hold a company, email, job title, notes and labelled extra numbers; Keeva says a name the way it's pronounced, and contacts can be imported and exported as CSV (#68)."
- [ ] **Step 4: Run the full backend suite and the dashboard checks**, as in the other plan's Task 7.
- [ ] **Step 5: Commit** `docs(contacts): keeping contacts, details, and how names are said (#68)`
