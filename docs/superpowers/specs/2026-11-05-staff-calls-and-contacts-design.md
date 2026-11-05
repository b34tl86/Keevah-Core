# Staff calling in: greeted by name, dialling out, and a contact list

**Status:** agreed with the user on 2026-11-05. They chose:
- **Contacts:** every number staff dial is saved with the name they gave, so it can be dialled by name next time.
- **Numbers:** UAE mobiles and landlines only.
- **Proof it's staff:** the caller's extension matches a staff entry, and they key in a dial-out PIN.

Everything else below follows from those choices and from how Keevah already works.

## Goals

1. **Staff are greeted by name.**
   - When a call's caller ID is the extension of someone on the staff list, the receptionist is told who's calling: "John Smith (Billing), calling from extension 1023".
   - She greets them by first name ("Hi John") and treats them as a colleague. The AI notice still plays as usual.
   - When an extension is shared, she asks which of them it is, naming them.
   - This works at all hours.
   - The caller ID is only ever a hint. It never unlocks anything on its own; dialling out also needs the PIN.
2. **Recognised staff can ask Keevah to dial an outside number**, when the organisation turns it on.
   - "Call 050 123 4567", or "Call Ahmed at Emaar" for a saved contact.
   - Keevah asks them to key in their dial-out PIN, then puts them through to the number.
   - Only UAE mobiles and landlines can be dialled. International, premium (0900), short and emergency numbers are refused, with the same rules as test calls.
   - Outside callers can never dial out. A caller whose number matches no staff extension isn't offered it at all.
3. **The PIN:**
   - 4 to 6 digits, set per person in Reception settings → Staff ("Dial-out PIN"). It's never shown again; it can only be changed or removed.
   - It's keyed in on the phone's keypad, ending with #, never said aloud, so it never appears in a transcript.
   - Two wrong tries end the dial-out on that call; the receptionist offers to help another way.
   - Five wrong tries for one person within an hour lock their dial-out for an hour. This is audited, and the organisation's admins are emailed.
   - People without a PIN can't dial out.
4. **The contact list** (Settings → **Contacts**, admins and owners):
   - Each contact has a name, a UAE number and when it was last dialled, by whom and how many times.
   - When staff dial a new number and give a name ("it's Ahmed at Emaar"), it's added. Without a name, it's saved as the number.
   - Dialling a saved number again updates its last-dialled time and count, and never duplicates it.
   - Admins can add, rename, change and delete contacts. Up to 1,000 per organisation.
   - Recognised staff can dial a contact by name. When several match, the receptionist asks which one.
5. **Records:**
   - The call record shows "Dialled Ahmed at Emaar (050 123 4567) for John Smith".
   - Every dial-out is in the audit log, with the person and the number. Admins can see which numbers were dialled and by whom.
   - Wrong PINs are audited without the digits.

## Non-goals

- Outside callers dialling out, ever.
- International numbers, a per-country allow list, or spending limits.
- Saying the PIN aloud, or voice recognition.
- Conference calls: the caller is put through to the number and Keevah leaves the call.
- Importing contacts (CSV) or syncing them with phones.
- Showing contacts to outside callers, or using them to recognise outside callers by name.

## Design

### Settings

- **`Tenant.dial_out_enabled: bool`**, off by default; Reception settings → Call handling, "Staff can dial outside numbers through Keevah".
- **`Tenant.outside_line_prefix: str`**: 0–4 digits, empty by default. It goes in front of every outside number, for PBXs that need "9" (say) for an outside line.

  The README says the PBX must allow the AI receptionist's extension to call outside, through its outbound routes.
- **Staff PINs** are kept apart from the staff list, in `staff_pins` (tenant_id, staff name, bcrypt hash, failure count, locked_until), so they are never sent to the telephony service.
  - Renaming or removing a person removes their PIN, so a renamed person sets a new one. The PIN dialog says so.
  - `TenantOut` reports, per person, only whether they have a PIN.
- **`contacts` table:** id, tenant_id, name (1–80 characters, plain letters as for staff, plus digits and `& , ( )`), number (E.164 `+9715…`), created_at, created_by (the staff name or the admin), last_dialled_at, last_dialled_by, times_dialled. Names are unique per organisation, ignoring case; numbers are unique too.

### Numbers

- **One rule, `uae_number(text) -> str | None`** (`backend/services/phone_numbers.py`, mirrored in the telephony service). It accepts these forms of a UAE number and gives back E.164 (`+9715…`):
  - 05X XXX XXXX, 0X XXX XXXX, +971 …, 00971 …, with spaces or dashes allowed.
  - It refuses premium (900), short and emergency numbers (`test_calls.EMERGENCY_NUMBERS` and its prefixes) and anything else.
- **Dialled as** `outside_line_prefix + national form` (0 50 123 4567 → `0501234567`).

### The call

- **The config** sent to the telephony service gains `dial_out_enabled` and `outside_line_prefix`. It also gains `contacts` (name and number), sent only when dial-out is on. They aren't secret, but the AI is only given them for recognised staff.
- **`bridge_factory`** matches `caller_number` to the staff list's extensions (digits only, exact).
  - On a match, `build_system_instruction` gets `caller_staff=[{name, department}]` and says who is calling and how to greet them.
  - When dial-out is on, it also adds the dial-out lines and the contacts, and `build_tools` adds `dial_out`.
- **The tool `dial_out`:** `number` (string), or `contact` (enum of contact names), plus `name` (the name the caller gave for a new number) and `staff` (which person, when the extension is shared). Its description says it dials only after a PIN.
- **The call session (`_dial_out`):**
  1. Check the number with `uae_number`. If it's refused, tell the AI why in one sentence it can repeat.
  2. Tell the AI: "Ask them to key in their dial-out PIN and press hash." From then on, keypad digits are collected (0 is a digit here, not "a person"), up to 6 digits plus #, with a 20-second limit. They're never logged and never shown to the AI.
  3. Send the PIN to the backend: `POST /internal/dial-out/verify {tenant_id, call_uuid, staff, pin}` → `{ok, reason}`. The backend checks it against the hash, counts failures and locks.
  4. If the PIN is right, the backend saves or updates the contact, through the same request with the number and name. The AI says "Putting you through", and the caller is cold-transferred to `prefix + national number` through `[ai-transfer]`. The attempt is recorded as `{"dialled": "+97150…", "contact": name, "person": staff, "style": "cold", "outcome": "put_through"}`.
  5. If the PIN is wrong: one more try, then the dial-out stops for this call.

### Dashboard

- **Settings → Contacts** (Organisation group, `Cap.CONTACTS_MANAGE`, owners and admins): a searchable table with name, number, last dialled (when and by whom) and times dialled. It has Add, Edit and Delete (with a confirm). The API is `GET/POST /api/tenants/{id}/contacts` and `PUT/DELETE …/contacts/{contact_id}`, audited.
- **Reception settings:**
  - The Staff rows get a "Dial-out PIN" button that opens a small dialog to set, change or remove the PIN. It shows only "PIN set" or "No PIN".
  - Call handling gets the dial-out switch and the outside-line prefix.
- **Call details:** "Dialled Ahmed at Emaar (050 123 4567) for John Smith".
- **The audit log:**
  - `call.dialled_out`: who, the number and the contact.
  - `staff.pin_set`, `staff.pin_removed` and `staff.pin_failed`, with the person but never the digits.
  - `staff.pin_locked`.
  - `contact.created`, `contact.updated` and `contact.deleted`.

## Edge cases

- **A shared extension:** the receptionist asks which person it is. The PIN then decides; it's checked for the person they name.
- **A staff member renamed or removed in Reception settings:** their PIN is deleted; they set a new one.
- **A contact that's deleted mid-call:** the number is still dialled, and re-added only if the PIN is right.
- **An organisation with dial-out off:** staff are still greeted by name, but no `dial_out` tool is offered. Asked to dial out, the receptionist says it isn't switched on.
- **A number that's already a contact, given with a new name:** the contact keeps its name. Renaming is for admins.

## Testing

- **Numbers:** every UAE form; premium, short, emergency and international numbers refused; the prefix applied.
- **The backend:** PIN set, verify, wrong tries, lock and audit; contacts CRUD, limits and duplicates; the config carrying the new fields; PINs never in the config or in `TenantOut`; the permission matrix rows.
- **Telephony:**
  - staff recognised by extension, including a shared one; outside callers given no tool;
  - keypad digits collected only while a PIN is asked for, and never logged;
  - a right PIN dials `prefix + national` and saves the contact; two wrong PINs stop it;
  - after hours, staff can still dial out.
- **The dashboard:** the Contacts page (list, search, add, edit, delete), the PIN dialog, the Call handling switch and prefix, the call details wording, and the audit labels.
