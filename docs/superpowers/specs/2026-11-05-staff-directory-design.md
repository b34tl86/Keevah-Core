# Staff directory: put callers through to a person by name

**Status:** agreed with the user on 2026-11-05 ("both proceed"). It came out of a test on the deployed server: each department has an extension, and so does every employee, but Keevah only knew departments. The workaround (adding each employee as a "department") hit the 50-entry limit, the lowercase names and the department counts. This document records the decisions so a builder can plan without the conversation.

## Intent

Callers often ask for someone by name ("Can I speak to John Smith?"). Today the receptionist can only offer departments (`Tenant.department_extensions`, name → extension). Each organisation should keep a list of its people, each with a name, an extension and a department. The receptionist should put callers through to a person by name, and offer that person's department when the person can't take the call.

## Goals

1. **A staff list per organisation**, edited in Settings → Reception settings → **Staff**, under Departments, and saved with the rest of that page. Each person has:
   - **name:** as said on the phone, for example "John Smith". 1–50 characters (the limit the live view and transfer records already use): letters in any script, with their accents, plus spaces and `. ' -`. Unique within the organisation, ignoring case and extra spaces.
   - **extension:** digits, 1–15, the same rule as a department's extension. Two people may share one, for example a shared desk phone.
   - **department:** one of the organisation's departments, or none.

   Limits: 200 people per organisation. The same people edit it as edit departments (`Cap.SETTINGS_DEPARTMENTS`: organisation admins and super admins).
2. **Asking for a person.** During opening hours, the receptionist is told who she can put through by name, with their departments: "John Smith (Sales), Maria Lopez (Support), Sam Lee". She uses a new tool, `transfer_to_person`, that takes the person's name exactly as listed, a one-sentence reason and the urgency.
   - When a caller gives a name that more than one person matches, such as "John" with two Johns, she asks which one and names their departments.
   - When a caller asks for someone who isn't on the list, she says she can't find them. She then offers the department that fits, or to take a message.
3. **How a person takes the call: their department's settings.**
   - A person in a department is transferred the way that department is set up (Cold or Warm) and gets its notes choice.
   - A person with no department is Warm, with no notes.
   - On a warm transfer the colleague is asked as themselves: "You have phoned John Smith because a caller wants to speak to them."
4. **When the person can't take the call.**
   - Each person is tried once per call, the same rule as departments.
   - If they decline or don't answer, the receptionist tells the caller. If the person has a department that hasn't been tried on this call, she offers to put the caller through to it. Otherwise, or if the caller would rather not, she offers to take a message for the person.
   - The department is never rung without the caller agreeing.
5. **The call's record.** Each transfer attempt records the person as well as the department (the person's department, or none). Call details read "Put through to John Smith (Sales)" or "John Smith (Sales) no answer", the same pattern as departments. Notes emails for a person go to their department's notes address, with the subject "Call notes: {caller} for John Smith".
6. **The dashboard.**
   - "By department" counts a call put through to a person under that person's department, if they have one.
   - A new "By person" list beside it, built on the same ranked bars, counts calls put through to each person.
   - Both are counted from the call's own transfer record, not by looking the extension up in today's settings, so renaming or moving someone later doesn't rewrite history.
7. **After hours, nobody is offered.** The staff list isn't sent to the AI, the same as departments today. Pressing 0 is unchanged.

## Non-goals

- A separate staff page, or a spreadsheet (CSV) import. The list lives in Reception settings and holds up to 200 people.
- Linking staff to dashboard user accounts. Staff don't sign in; Users is unchanged.
- Moving people already entered as departments (the earlier workaround) into Staff. The user moves them by hand.
- Ringing the department automatically when a person doesn't answer: it is only ever offered.
- A "message for" field on messages. Who a message is for stays in the summary and the message itself.
- Per-person Cold/Warm or notes settings: people follow their department.
- Showing staff in the Organisation Inspector.

## Design

### Data

- `Tenant.staff_directory`: JSON, a list of `{"name": str, "extension": str, "department": str | None}`, default `[]`, `server_default "[]"`. Added to existing databases at start-up with `_ensure_column`.
- `backend/schemas/common.py`: `StaffName`, stripped, with internal runs of spaces collapsed to one, using the letters rule above (the same rule as `_plain_name`, max 50).
- `backend/schemas/tenant.py`:
  - `StaffMember`, strict input: `name: StaffName`, `extension: Extension`, `department: DepartmentKey | None`.
  - `TenantUpdate.staff_directory: list[StaffMember] | None` (max 200), and `TenantOut.staff_directory`.
  - A `staff_directory_problem(staff, departments)` function, like `department_options_problem`: duplicate names ("There's already someone called John Smith.") and departments that don't exist ("There's no department called billing."). Returns plain-words messages.
- `backend/routers/tenants.py`:
  - A staff list that is sent is checked against the departments being saved in the same request, or the saved ones if the request doesn't change them. A person in a department that doesn't exist is refused.
  - When a save changes the departments but doesn't send the staff list, saved people whose department is gone are kept with `department: None`, the same way `department_options` drops options for removed departments.
  - The change is audited by field name only, as `ai_persona_prompt` is (`LONG_TEXT_FIELDS`), so the audit log never holds the names.
- `backend/permissions.py`: `TENANT_FIELD_CAPS["staff_directory"] = Cap.SETTINGS_DEPARTMENTS`.

### Telephony configuration

- `TelephonyConfig.staff_directory: list[{name, extension, department}]`, default `[]`, sent by `/internal/config/{tenant_id}`.
- `telephony/server.py` `bridge_factory`: like departments, sends an empty list after hours.

### The AI (`telephony/gemini_audio_bridge.py`)

- `build_system_instruction(..., staff=...)` adds a routing line when there are people:
  - "People you can put callers through to by name: John Smith (Sales), Maria Lopez (Support), Sam Lee. Call `transfer_to_person` with the name exactly as listed."
  - The matching rules: several matches → ask which one, naming departments; not on the list → say so, then offer the department that fits or a message.
- `build_tools(..., staff=...)` adds `transfer_to_person`: `person` (enum of the names), `urgency`, `reason`, with only `person` required. `request_warm_transfer` is unchanged.
- The colleague's leg (`telephony/consult.py` `build_consult_instruction`):
  - With a `person` in the summary, the leg is told "You have phoned {person}", not "a colleague in {department}".
  - The example greeting becomes "{first name} speaking".

### The call (`telephony/call_session.py`)

- `transfer_to_person` resolves the name to `(extension, department)`. An unknown name gets `transferring: false` with "Unknown person", and the AI is told to offer the departments.
- One try per person: the last attempt for that person declined or wasn't answered → refused, with "offer {department} or a message for {person}".
- Style and notes come from the department's options (`department_options[department]`), or Warm with no notes when there's no department.
- `_warm_transfer` and `_cold_transfer` take an optional person, so the live status, the summary passed to the consult and the attempt record carry it.
- A person who declined or didn't answer gets this system notice:
  - With an untried department: "[System notice: John Smith can't take the call right now. Apologise briefly, then offer to put them through to Sales instead, or to take a message for John Smith.]"
  - Otherwise, the message-only form.
- `_record_attempt(department, style, outcome, notes_due, person=None)` adds `"person"` only when there is one.

### The call record and counts

- `TransferAttempt.person: str | None` (max 50). `department` becomes `str | None`, because a person may have none; old rows always have a department.
- `send_department_notes_job` is given the attempt's person for the subject. Attempts with no department send no notes.
- `call_tally._breakdown_keys`:
  - For a call with a put-through or accepted attempt, it uses that attempt: `("department", attempt.department)` when present and `("person", attempt.person)` when present.
  - For calls without attempts, it uses today's extension lookup.
  - The breakdown table's `kind` gains `"person"`.
  - No backfill: older calls had no people.
- `dashboard_stats`: adds `people: dict[str, int]`, the same way as `departments`.

### Dashboard (frontend)

- **`features/settings/StaffSection.tsx`**, in Reception settings under Departments:
  - **Rows:** Name, Extension, and Department (a select of the departments being edited, plus "None"), with a remove button. An **Add person** button adds a row.
  - **Errors:** shown per row; a duplicate name is marked on the later row, the same way duplicate department names are.
  - **Renaming a department** in the form moves its people with it.
  - **Removing a department:** the confirm says how many people are in it and that they'll have no department.
- **`settings-form.ts`:** staff in the schema, the values and the payload. Blank rows are dropped, as for departments.
- **`features/dashboard/ByPerson.tsx`**, on `RankedBars.tsx`, beside `ByDepartment`. It's hidden when nobody was put through in the period.
- **Call details (`call-logs/transfers.ts`):** attempts with a person read "John Smith (Sales)", or "John Smith" when there's no department.
- **`types/api.ts`** and **`audit/describe.ts`:** the new field and its audit wording.

### Errors and edge cases

- A person whose department is renamed in Reception settings moves with it, because the form follows the rename. An API call that renames a department without sending the staff list leaves them with no department, under the rule above.
- A name with only spaces or punctuation is refused, with "Use letters for the name."
- 200 people are allowed; the 201st is refused with "Up to 200 people."
- An organisation with people but no departments works: everyone is Warm with no notes.
- Prompt injection through a name: names are limited to letters, spaces and `. ' -`, so they can't carry instructions or quotes.

## Testing

- **Backend:**
  - Schema rules: names, extensions, duplicates, unknown departments and the 200 limit.
  - The router: a removed department clears people's department, permissions per role, and the audit holds no names.
  - Internal config: after-hours handling is in telephony, and the staff list is sent.
  - The permission matrix: no new routes.
- **Telephony:**
  - The instruction lists people with their departments, and the tool enum is the names.
  - Unknown person and one try per person.
  - The person follows the department's Cold/Warm, and Warm when there's no department.
  - The notice offers the untried department, or only a message once the department has been tried.
  - The consult instruction names the person.
  - The attempt records the person.
- **Counts:**
  - A call to a person counts under their department and under "person".
  - Old calls keep the extension lookup.
  - `dashboard_stats.people`.
- **Frontend:**
  - StaffSection: add, remove, duplicate-name errors, the department select follows the departments being edited, and the removal confirm.
  - ByPerson shows and hides correctly.
  - Call details wording.
- **Docs:** README (Reception settings, the call flow), docs/admin-and-settings.md, CHANGELOG.
