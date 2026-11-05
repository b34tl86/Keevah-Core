# Staff Calls and Contacts Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:**
- Staff calling from their extension are greeted by name.
- When the organisation allows it, they can ask Keevah to dial a UAE number after keying in a PIN.
- Each number dialled is saved to an organisation contact list that admins manage.

**Spec:** `docs/superpowers/specs/2026-11-05-staff-calls-and-contacts-design.md`

**Split:**
- Backend and telephony (B1–B5, T1–T3) are built in the main checkout.
- The dashboard (F1–F4) is built in parallel by a second agent, against the API contracts below.
- Both land on `feat/staff-calls`.

## API contracts (both halves build to these)

### Tenant

**`TenantOut` gains:**
- `dial_out_enabled: bool` (default false)
- `outside_line_prefix: str` (default "")
- `staff_with_pin: list[str]` (the staff names that have a PIN; read-only)

**`TenantUpdate` gains:**
- `dial_out_enabled?: bool`
- `outside_line_prefix?: str`, matching `^[0-9]{0,4}$`. A bad value gets 422 on `outside_line_prefix`: "Use up to 4 digits, or leave it empty."

Both fields need `Cap.DIAL_OUT_MANAGE`, a new cap that Owners and Admins have, through `frozenset(Cap)`.

### Staff PINs (`Cap.DIAL_OUT_MANAGE`, audited)

- `PUT /api/tenants/{tenant_id}/staff-pins` `{ "name": str, "pin": str }` → 204.
  - 422 on `pin`: "Use 4 to 6 digits." or "Choose a PIN that's harder to guess." The second is for all-one-digit PINs and runs of ascending or descending digits such as 1234 or 654321.
  - 422 on `name`: "There's no one called {name} on the saved staff list."
- `DELETE /api/tenants/{tenant_id}/staff-pins/{name}` → 204, even when there was no PIN. The name is URL-encoded.
- Saving `staff_directory` deletes the PINs of names no longer on it.

### Contacts (`Cap.DIAL_OUT_MANAGE`, audited)

**`ContactOut`:**
```json
{ "id": 1, "name": "Ahmed at Emaar", "number": "+971501234567",
  "created_at": "2026-11-05T10:00:00", "created_by": "John Smith",
  "last_dialled_at": "2026-11-05T10:00:00" | null, "last_dialled_by": "John Smith" | null, "times_dialled": 3 }
```

**Routes:**
- `GET /api/tenants/{tenant_id}/contacts` → `ContactOut[]`, sorted by name (case-insensitive).
- `POST /api/tenants/{tenant_id}/contacts` `{ name, number }` → 201 `ContactOut`. `created_by` is the signed-in person's name or email.
- `PUT /api/tenants/{tenant_id}/contacts/{contact_id}` `{ name, number }` → `ContactOut`.
- `DELETE /api/tenants/{tenant_id}/contacts/{contact_id}` → 204.

**Field errors (422):**
- on `name`:
  - "Enter a name."
  - "Use letters, digits, spaces and . ' - & , ( ) only, up to 80 characters."
  - "There's already a contact called {name}."
- on `number`:
  - "Enter a UAE mobile or landline number, like 050 123 4567."
  - "{number} is already saved as {other name}."

**Other errors:** 409 "Up to 1,000 contacts." and 404 for a contact of another organisation.

### Call records

`TransferAttempt` gains `dialled: str | None = None` (E.164) and `contact: str | None = None`. A dial-out attempt is `{department: null, person: staff, dialled, contact, style: "cold", outcome: "put_through", notes_due: false}`. It's never counted as "put through to staff".

### Audit actions

- `call.dialled_out` `{person, number, contact}`
- `staff.pin_set` `{person}`
- `staff.pin_removed` `{person}`
- `staff.pin_failed` `{person}`
- `staff.pin_locked` `{person}`
- `contact.created` / `contact.updated` / `contact.deleted` `{name, number}`

## Global constraints

- **UAE numbers:** `uae_number(text) -> str | None` accepts `05X…`, `0[2-9]…`, `+971…` and `00971…` (spaces and dashes allowed), giving E.164. It refuses premium (`900…`), emergency and short numbers, and anything else. It reuses `test_calls.EMERGENCY_NUMBERS`.
- **Dialling:** the dial string is `outside_line_prefix + "0" + E.164 without "+971"`.
- **PINs:** never logged, never in transcripts, never in `TelephonyConfig` or `TenantOut`. They're stored bcrypt-hashed, with the same hasher as passwords.
- **Wrong tries:** 2 wrong PINs end the dial-out on a call. 5 in an hour lock that person for an hour (audited, and admins are emailed through the existing alert or notification mail if that's simple; otherwise audit only).
- **Tests:** in Docker.
- **Commits:** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

---

## Backend

### B1. UAE numbers
- [ ] Create `backend/services/phone_numbers.py` with `uae_number` and `dial_string(e164, prefix)`, plus `tests/test_phone_numbers.py`.

### B2. Tenant fields, the cap and PINs
- [ ] Add columns with `_ensure_column`: `Tenant.dial_out_enabled` and `outside_line_prefix`. Create a `StaffPin` model (tenant_id, name, pin_hash, failures, window_started_at, locked_until).
- [ ] Add `Cap.DIAL_OUT_MANAGE` and `TENANT_FIELD_CAPS` entries. Add the schemas and the `staff_with_pin` output, and prune PINs when `staff_directory` changes.
- [ ] Add the PIN routes, then test them, including the permission matrix rows.

### B3. Contacts
- [ ] Add the `Contact` model, `backend/services/contacts.py` (validate, create, update, delete, `record_dialled`), the routes in `backend/routers/contacts.py`, the audit entries and the tests.

### B4. Internal: the config and dial-out
- [ ] `TelephonyConfig` gains `dial_out_enabled`, `outside_line_prefix` and `contacts: list[{name, number}]`; the contacts are sent only when dial-out is on.
- [ ] Add `POST /internal/dial-out` `{tenant_id, call_uuid, staff, pin, number, name}` → `{ok, reason, dial, contact}`. It returns one of these reasons:
  - `off` (dial-out is off), `bad_number`, `no_pin`, `locked`, `wrong_pin` (with tries left counted per call by telephony).
  - On `ok`, it upserts the contact, audits `call.dialled_out` and returns the dial string.

### B5. Call records
- [ ] `TransferAttempt.dialled`/`contact`. `_breakdown_keys` ignores attempts with `dialled`. Notes dispatch ignores them, since they have no department.

## Telephony

### T1. Recognise staff
- [ ] In `bridge_factory`, match `caller_number` digits to the staff extensions.
- [ ] `build_system_instruction(..., caller_staff=[...], dial_out=bool, contacts=[...])` gets the greeting lines, plus the dial-out lines when dial-out is on.
- [ ] `build_tools(..., dial_out=bool, contacts=[...], caller_staff=[...])` adds the `dial_out` tool. Tests.

### T2. The dial-out tool and PIN keypad collection
- [ ] Call session: `dial_out` dispatch. Check the number with the telephony copy of `uae_number`.
- [ ] Ask for the PIN, then collect keypad digits in PIN mode, where 0 doesn't mean "a person". Stop at `#`, 6 digits, or 20 s.
- [ ] Call `POST /internal/dial-out`. On `ok`, cold-transfer to the dial string and record the attempt; on `wrong_pin`, allow one retry; otherwise a notice.
- [ ] Never log the digits. Tests.

### T3. Backend client
- [ ] `BackendClient.dial_out(...)`.

## Dashboard (second agent)

### F1. Types and Contacts page
- [ ] `types/api.ts`: `Contact`, the `Tenant` fields and `TransferAttempt.dialled`/`contact`.
- [ ] `features/contacts/` with API hooks and `ContactsPage`: a search filter, a table (cards on phones), and Add/Edit dialogs with field errors on name and number. Delete asks first.
- [ ] Add the route `/settings/contacts` and an entry in the Settings menu's Organisation group (ADMIN_ROLES, scoped). Add a settings-search index entry.
- [ ] Tests with MSW.

### F2. Reception settings
- [ ] Call handling: "Staff can dial outside numbers through Keevah" (a checkbox) and "Outside line prefix" (optional digits, shown when the box is on). Add both to the form model and the payload.
- [ ] Staff rows: a "Dial-out PIN" control for saved people only. It shows "PIN set" or "No PIN" and opens a dialog to set, change or remove the PIN; a row that isn't saved yet says "Save first".
- [ ] Hint: "Renaming someone removes their PIN."
- [ ] Settings-search entries. Tests.

### F3. Call details and the audit log
- [ ] `describeAttempt`: an attempt with `dialled` reads "Dialled Ahmed at Emaar (050 123 4567) for John Smith". Without a contact name, or without a person, it reads "Dialled 050 123 4567" or "… for John Smith".
- [ ] Audit labels and summaries for the new actions, never showing a PIN. Tests.

### F4. Docs
- [ ] Add a CHANGELOG Unreleased entry (dashboard parts), the README "Reception settings" step, and `docs/admin-and-settings.md` (Contacts and Staff PIN).

## Finish
- [ ] Docs for the backend and telephony: README call flow and PBX note (outbound route for the AI extension, outside line prefix).
- [ ] Full backend suite, full frontend check and build.
