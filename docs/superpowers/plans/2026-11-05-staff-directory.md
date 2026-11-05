# Staff Directory Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each organisation keeps a list of its people (name, extension, department), and the AI receptionist puts callers through to a person by name, offering their department when they can't take the call.

**Architecture:** The list is a JSON column on `tenants`, saved through the existing `PUT /api/tenants/{id}` alongside the departments, and sent to the telephony service in `/internal/config`. The AI gets a second transfer tool, `transfer_to_person`. The call session resolves the person to an extension and runs the existing warm or cold transfer with the department's options. Each transfer attempt records the person, and the dashboard counts from those attempts.

**Tech Stack:** FastAPI, SQLAlchemy (SQLite, `_ensure_column` migrations), pydantic v2, asyncio telephony service with Gemini Live, React 19 + react-hook-form + zod + TanStack Query, vitest + MSW.

**Spec:** `docs/superpowers/specs/2026-11-05-staff-directory-design.md`

## Global Constraints

- **Name:** 1–50 characters after tidying (trimmed, with runs of spaces made one). The first character is a letter. Only letters in any script, combining marks (`unicodedata` category `M*`), spaces and `. ' -` are allowed.
- **Name messages:** "Use letters for the name." for a bad name; "Use up to 50 characters." for one that's too long.
- **Unique names:** unique per organisation, ignoring case and repeated spaces. A duplicate gets "There's already someone called {name}." on the later row.
- **Extension:** `^[0-9]{1,15}$`, the existing `Extension` type. Two people may share one.
- **Department:** an existing department key (`DepartmentKey`) or `null`. An unknown one gets "There's no department called {department}.".
- **Size:** at most 200 people per organisation. Over the limit gets "Up to 200 people." in the form; the API refuses it with a 422 too.
- **Who may edit:** `Cap.SETTINGS_DEPARTMENTS` (organisation admins and super admins), the same as departments.
- **Audit:** never contains people's names. `staff_directory` is audited by field name only, through `LONG_TEXT_FIELDS`.
- **After hours:** no staff are sent to the AI.
- **The department fallback:** only offered to the caller, never rung automatically.
- **Tests:** run in Docker (see Running tests), because this PC has no local Python or Node.
- **Commits:** every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Branch:** `feat/staff-directory`.

## Running tests

Backend, in the long-lived container `keevah-py` (started earlier with the repo at `/src`; recreate with `docker run -d --name keevah-py -v "G:\Projects\Keeva:/src:ro" python:3.12-slim sleep infinity`, then `apt-get install -y rsync` and `pip install -r requirements-dev.txt` in `/app`):

```bash
MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c 'rsync -a --exclude .git --exclude frontend --exclude logs --exclude data /src/ /app/ && cd /app && python -m pytest -q -p no:cacheprovider <tests>'
```

Frontend, in `keevah-node`. Create it once with `docker run -d --name keevah-node -v "G:\Projects\Keeva:/src:ro" node:22-bookworm-slim sleep infinity`, `apt-get install -y rsync`, then rsync the frontend and run `npm ci` in `/app/frontend`:

```bash
MSYS_NO_PATHCONV=1 docker exec keevah-node sh -c 'rsync -a --exclude node_modules /src/frontend/ /app/frontend/ && cd /app/frontend && npx vitest run <files>'
```

The full check (Task 11) adds `npx tsc -b --noEmit` and `npm run lint` in the node container, and the whole backend suite. On `master`, two tests already fail: `test_permission_matrix` agent-office ui/visualizer for super_admin.

## Review Focus

1. **A name in another script or with accents, such as "محمد علي" or "José Núñez".** It must be accepted, kept exactly, and offered to the AI in the tool's enum unchanged. Tested in Tasks 1 and 3.
2. **Two people sharing one extension.** The counts and the notes must follow the person on the transfer record, not an extension lookup. Tested in Tasks 6 and 7.
3. **The person declines, then the caller agrees to try their department.** A person's attempt must not use up the department's one try. Once the department itself has been tried, only a message is offered. Tested in Task 5.
4. **A department renamed in the form while people are in it.** They move with it, and the save doesn't fail on "There's no department called …". Tested in Task 9.
5. **A call after hours.** The receptionist must not offer anyone by name. Tested in Task 3.

---

### Task 1: Store and validate the staff list

**Files:**
- Modify: `backend/models/tenant.py` (next to `department_options`)
- Modify: `backend/database.py:121` (another `_ensure_column`)
- Modify: `backend/schemas/common.py` (next to `DepartmentKey`)
- Modify: `backend/schemas/tenant.py` (`TenantUpdate`, `TenantOut`, next to `department_options_problem`)
- Modify: `backend/routers/tenants.py:53` (`LONG_TEXT_FIELDS`) and `update_tenant` (`:151-159`)
- Modify: `backend/permissions.py:81-82` (`TENANT_FIELD_CAPS`)
- Test: `tests/test_staff_directory.py` (new; reuse the client, sign-in and tenant fixtures that `tests/test_department_options.py` uses)

**Interfaces:**
- Produces:
  - `Tenant.staff_directory: list[dict]`, each item `{"name": str, "extension": str, "department": str | None}`.
  - `StaffName` in `backend/schemas/common.py`.
  - `StaffMember(name: StaffName, extension: Extension, department: DepartmentKey | None = None)`, strict input.
  - `StaffEntry(name: str, extension: str, department: str | None = None)`, for output.
  - `TenantUpdate.staff_directory: list[StaffMember] | None` (max 200) and `TenantOut.staff_directory: list[StaffEntry]`.
  - `staff_directory_problem(staff: list[dict], departments: dict[str, str]) -> str | None` in `backend/schemas/tenant.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_staff_names_are_tidied_and_checked():
    assert StaffMember(name="  José   Núñez ", extension="1023").name == "José Núñez"
    assert StaffMember(name="محمد علي", extension="1024").name == "محمد علي"
    for bad in ("", "   ", "1234", "!!", "-John"):
        with pytest.raises(ValidationError, match="Use letters for the name."):
            StaffMember(name=bad, extension="1023")
    with pytest.raises(ValidationError, match="Use up to 50 characters."):
        StaffMember(name="A" * 51, extension="1023")

def test_staff_directory_problem():
    departments = {"billing": "1001"}
    john = {"name": "John Smith", "extension": "1023", "department": "billing"}
    assert staff_directory_problem([john], departments) is None
    assert staff_directory_problem([john, {**john, "name": "john smith"}], departments) == \
        "There's already someone called john smith."
    assert staff_directory_problem([{**john, "department": "sales"}], departments) == \
        "There's no department called sales."
    assert staff_directory_problem([{**john, "department": None}], {}) is None
```

Router tests, using `PUT /api/tenants/{id}` as an organisation admin:
- `test_the_staff_list_is_saved_and_returned`: PUT `{"staff_directory": [john, {"name": "Sam Lee", "extension": "1023", "department": None}]}` returns 200. A GET returns the same list, which shows two people sharing an extension is allowed.
- `test_a_person_in_a_missing_department_is_refused`: 422 whose detail is "There's no department called sales.".
- `test_the_departments_saved_in_the_same_request_count`: PUT `{"department_extensions": {"sales": "1002"}, "staff_directory": [{..., "department": "sales"}]}` returns 200.
- `test_removing_a_department_leaves_its_people_without_one`: save John in billing, then PUT `{"department_extensions": {}}` alone. GET shows John with `department` None.
- `test_201_people_are_refused`: 422.
- `test_the_audit_never_names_anyone`: the latest `tenant.updated` details have `edited == ["staff_directory"]`, and `"John Smith" not in json.dumps(details)`.
- `test_staff_is_edited_by_those_who_edit_departments`: a Manager without the cap gets the same refusal as for `department_extensions`. Mirror the existing department permission test.

- [ ] **Step 2: Run them and see them fail**

Run: backend tests `tests/test_staff_directory.py`. Expected: ImportError for `StaffMember` / `staff_directory_problem`.

- [ ] **Step 3: Implement**
  - **Column:** `staff_directory: Mapped[list[dict]] = mapped_column(JSON, default=list, server_default="[]")`, plus `_ensure_column(conn, "tenants", "staff_directory", "JSON NOT NULL DEFAULT '[]'")`.
  - **`StaffName`:** an `AfterValidator` that tidies, then applies the Global Constraints rule. It checks length first, so a long valid name gets the length message.
  - **`staff_directory_problem`:** compares names with `casefold()`, reports the later duplicate, and checks each non-null department against `departments`.
  - **`update_tenant`:**
    - When `changes.get("staff_directory") is not None`, turn the list into plain dicts and check it with `staff_directory_problem`. Check against `changes.get("department_extensions", tenant.department_extensions) or {}`, and on a problem raise 422 with that text.
    - Otherwise, when `department_extensions` changed, rewrite the saved list with `department: None` wherever the department is gone, the same way `department_options` is pruned.
  - **Audit and permissions:** add `"staff_directory"` to `LONG_TEXT_FIELDS` and to `TENANT_FIELD_CAPS` with `Cap.SETTINGS_DEPARTMENTS`.

- [ ] **Step 4: Run them and see them pass**

Run: backend tests `tests/test_staff_directory.py tests/test_department_options.py tests/test_tenants_router.py tests/test_permissions.py`. Expected: all pass.

- [ ] **Step 5: Commit**

`git commit -m "feat(staff): store each organisation's staff list, checked against its departments"` (with the Co-Authored-By line).

---

### Task 2: Send the staff list to the telephony service

**Files:**
- Modify: `backend/schemas/internal.py` (`TelephonyConfig`)
- Modify: `backend/routers/internal.py:81` (`telephony_config`)
- Test: `tests/test_internal_router.py`

**Interfaces:**
- Consumes: `Tenant.staff_directory` (Task 1).
- Produces: `TelephonyConfig.staff_directory: list[StaffPerson] = []`, where `StaffPerson(name: str, extension: str, department: str | None = None)`. In the telephony service, `config["staff_directory"]` is a list of dicts with those keys.

- [ ] **Step 1: Write the failing test** `test_the_config_carries_the_staff_list`: with John saved, `GET /internal/config/{id}` returns `staff_directory == [{"name": "John Smith", "extension": "1023", "department": "billing"}]`. An organisation with none returns `[]`.
- [ ] **Step 2: Run it and see it fail** (KeyError / missing field).
- [ ] **Step 3: Implement.** Pass `staff_directory=tenant.staff_directory or []`.
- [ ] **Step 4: Run it and see it pass**, together with `tests/test_internal_router.py`.
- [ ] **Step 5: Commit** `feat(staff): send the staff list with each call's settings`.

---

### Task 3: Tell the AI who it can put through, and give it the tool

**Files:**
- Modify: `telephony/gemini_audio_bridge.py:113-191` (`build_system_instruction`) and `:193-253` (`build_tools`)
- Modify: `telephony/server.py:64-91` (`bridge_factory`)
- Test: `tests/test_gemini_bridge.py`, `tests/test_server.py`

**Interfaces:**
- Consumes: `config["staff_directory"]` (Task 2).
- Produces:
  - `build_system_instruction(..., staff: list[dict] | None = None)` and `build_tools(departments, *, knowledge=False, staff=None)`.
  - The tool `transfer_to_person` takes `person` (enum of the names, sorted; required), `urgency` (`normal|urgent`) and `reason` (string). Its description: "Connect the caller to a person by name. Tell the caller you're connecting them first."

- [ ] **Step 1: Write the failing tests**

```python
STAFF = [{"name": "John Smith", "extension": "1023", "department": "customer_service"},
         {"name": "Sam Lee", "extension": "1024", "department": None},
         {"name": "محمد علي", "extension": "1025", "department": "billing"}]

def test_the_ai_is_told_who_it_can_put_through_by_name():
    text = build_system_instruction("Be kind.", "Acme", {"billing": "1001"}, staff=STAFF)
    assert "People you can put callers through to by name: John Smith (customer service), Sam Lee, محمد علي (billing)." in text
    assert "call `transfer_to_person` with the name exactly as listed" in text
    assert "ask which one they mean, naming their departments" in text

def test_the_person_tool_lists_the_names_exactly():
    (tools,) = build_tools({}, staff=STAFF)
    tool = next(d for d in tools["function_declarations"] if d["name"] == "transfer_to_person")
    assert tool["parameters"]["properties"]["person"]["enum"] == sorted(p["name"] for p in STAFF)
    assert tool["parameters"]["required"] == ["person"]

def test_people_without_departments_can_still_be_put_through():
    text = build_system_instruction("Be kind.", "Acme", {}, staff=STAFF)
    assert "You cannot transfer calls" not in text and "request_warm_transfer" not in text

def test_no_staff_no_person_tool():
    assert all(d["name"] != "transfer_to_person" for d in build_tools({"billing": "1001"})[0]["function_declarations"])
```

In `tests/test_server.py`, `test_nobody_is_offered_by_name_after_hours`: `bridge_factory` with `staff_directory=STAFF` and opening hours closed every day (the format `telephony/hours.py` reads) builds tools with no `transfer_to_person`, and the instruction doesn't contain "John Smith".

- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - **Routing lines:** with people, add these two lines. The departments' own line and its "nobody is available" line keep their current wording. "You cannot transfer calls…" appears only when there are neither departments nor people.
    > - People you can put callers through to by name: {name (department with "_" as spaces), …, in name order}. If the caller asks for one of them, tell them you're connecting them, then call `transfer_to_person` with the name exactly as listed and a one-sentence reason for them.
    > - If more than one person matches the name the caller gives, ask which one they mean, naming their departments. If the caller asks for someone who isn't listed, say you can't find them, then offer the department that fits or to take a message.
  - **Tool:** `build_tools` inserts the tool after `request_warm_transfer`.
  - **After hours:** `bridge_factory` sends `staff = (config.get("staff_directory") or []) if is_open else []` to both functions.
- [ ] **Step 4: Run them and see them pass:** `tests/test_gemini_bridge.py tests/test_server.py`.
- [ ] **Step 5: Commit** `feat(staff): the receptionist can put callers through to a person by name`.

---

### Task 4: The colleague's leg is asked as the person

**Files:**
- Modify: `telephony/consult.py:155-198` (`build_consult_instruction`)
- Test: `tests/test_consult.py`

**Interfaces:**
- Consumes: `summary["person"]`, set by Task 5; absent for department transfers.
- Produces: no new names.

- [ ] **Step 1: Write the failing test** `test_a_person_is_asked_as_themselves`: with `summary={"person": "John Smith", "department": "billing", ...}`:
  - The text contains "You have phoned John Smith because a caller wants to speak to them, and the caller is waiting on hold."
  - It contains `"John speaking"`.
  - It doesn't contain "a colleague in billing".

  Existing department tests stay unchanged.
- [ ] **Step 2: Run it and see it fail.**
- [ ] **Step 3: Implement.** With a person (`_value(summary.get("person"), 50)`), the opening sentence names them, and the greeting example becomes `"Hello?" or "{first word of the name} speaking"`. Without a person, the text is exactly as today.
- [ ] **Step 4: Run it and see it pass:** `tests/test_consult.py`.
- [ ] **Step 5: Commit** `feat(staff): a warm transfer to a person asks them by name`.

---

### Task 5: Put the caller through to a person

**Files:**
- Modify: `telephony/call_session.py`:
  - `:537`: dispatch, so `"transfer_to_person"` also goes to `self._on_transfer`.
  - `_transfer`: branches on `call.name`.
  - `_warm_transfer` and `_cold_transfer`: take a person.
  - `_record_attempt` (`:821`).
- Test: `tests/test_call_session.py` (`build()`, `with_options`, `FakeTransferer`, `transfer_result`)

**Interfaces:**
- Consumes:
  - `config["staff_directory"]` (Task 2).
  - The consult summary key `person` (Task 4).
- Produces: attempt dicts `{"department": str | None, "style", "outcome", "notes_due", "person"?: str}`. The `person` key is present only for a person transfer.
- Internal signatures:
  - `_person_transfer(self, call: ToolCall) -> bool`
  - `_warm_transfer(self, call, department: str | None, extension, send_notes, person: str | None = None)`
  - `_cold_transfer(self, call, department: str | None, extension, notes_due, person: str | None = None)`
  - `_record_attempt(self, department, style, outcome, notes_due, person: str | None = None)`

- [ ] **Step 1: Write the failing tests.** Each puts `JOHN = {"name": "John Smith", "extension": "1023", "department": "billing"}` in `session.ctx.config["staff_directory"]`.
  - `test_a_caller_is_put_through_to_a_person_by_name`:
    - Setup: `FakeTransferer(ring_seconds=0.05, decision="accepted")`, then `bridge.tool("transfer_to_person", person="John Smith")`.
    - The consult rang `"1023"`.
    - `consult.summary["person"] == "John Smith"`.
    - `transfer_attempts == [{"department": "billing", "person": "John Smith", "style": "warm", "outcome": "accepted", "notes_due": False}]`.
    - The transfer result's instructions are "Tell the caller in one short sentence that you'll check whether John Smith is free to take the call, then stop speaking. Don't promise that they will."
  - `test_a_person_follows_their_departments_cold_setting`: with billing set to cold, `transferer.cold_calls` has extension `"1023"`, and the attempt has style `"cold"`, outcome `"put_through"` and person `"John Smith"`.
  - `test_a_person_without_a_department_is_warm_with_no_notes`: with `department=None`, the attempt has department None, style `"warm"` and `notes_due` False.
  - `test_when_a_person_declines_the_ai_offers_their_department`: on a declined decision, the AI is told exactly "[System notice: John Smith can't take the call right now. Apologise briefly, then offer to put them through to billing instead, or to take a message for John Smith.]"
  - `test_once_the_department_has_been_tried_only_a_message_is_offered`: billing declines first through `request_warm_transfer`, then John declines. The notice is "[System notice: John Smith can't take the call right now. Apologise briefly and offer to take a message for John Smith.]"
  - `test_the_department_can_still_be_rung_after_the_person_declined`: John declines, then `request_warm_transfer(department="billing")` returns `transferring: True`.
  - `test_a_person_is_tried_once`: a second `transfer_to_person` for John returns `transferring: False` with a reason containing "has already been tried on this call".
  - `test_an_unknown_person_is_refused`: `person="Nobody Here"` returns `transferring: False` with reason "Unknown person. Offer a department that fits, or take a message." Nothing is rung.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - **Resolving the person:** `_person_transfer` finds the person by exact name; the enum guarantees the spelling. It checks one try per person (the last attempt with that `person`). Then it applies the same no-trunk refusal as departments. It takes style and notes from `department_options[department]`, or Warm and never when there's no department, and calls the warm or cold path with the person.
  - **The department's one try** in `_transfer` now counts only attempts without a `person`. A person's attempt never uses up their department's try.
  - **The warm path with a person:**
    - The person's name goes in the checking words, the live status (`department=person`), `summary["person"]` and the attempt.
    - On decline or no answer it sends the notice above. It offers the department when the person has one and no person-less attempt for that department exists on the call.
  - **Cold path:** the attempt carries the person.
- [ ] **Step 4: Run them and see them pass:** `tests/test_call_session.py`.
- [ ] **Step 5: Commit** `feat(staff): ring a person, and offer their department when they can't take the call`.

---

### Task 6: The person on the call record and in notes emails

**Files:**
- Modify: `backend/schemas/call_log.py:22-28` (`TransferAttempt`)
- Modify: `backend/routers/internal.py:147-148` (the notes dispatch)
- Modify: `backend/services/email_service.py:335-366` (`send_department_notes_job`)
- Test: `tests/test_transfer_notes.py`

**Interfaces:**
- Consumes: the attempt dicts from Task 5.
- Produces:
  - `TransferAttempt.department: str | None` and `person: str | None = None`, both max 50.
  - `send_department_notes_job(tenant_id, call_log_id, department, db_engine=None, person: str | None = None)`.

- [ ] **Step 1: Write the failing tests**
  - `test_notes_for_a_person_name_them`: ingest a call with the attempt `{department: "billing", person: "John Smith", style: "warm", outcome: "accepted", notes_due: True}`, with billing's notes address set. One email goes to billing's address, with subject "Call notes: {caller} for John Smith".
  - `test_two_people_on_one_call_get_one_email_each`: John and Maria, both billing and both `notes_due`, mean two sends with their own subjects.
  - `test_a_person_without_a_department_sends_no_notes`: an attempt with `department: None`, person Sam and `notes_due: True` is accepted by ingest (201), and no notes job is started.
- [ ] **Step 2: Run them and see them fail** (validation error on `department: None`).
- [ ] **Step 3: Implement.**
  - **Dispatch:** dedupe on `(department, person)` over attempts with `notes_due` and a department. Pass `person=` as a keyword.
  - **Subject:** when a person is given, `named` is the person's name; otherwise it's the department, as today.
- [ ] **Step 4: Run them and see them pass:** `tests/test_transfer_notes.py tests/test_internal_router.py tests/test_schemas.py`.
- [ ] **Step 5: Commit** `feat(staff): call records and notes emails name the person`.

---

### Task 7: Count calls by person

**Files:**
- Modify: `backend/services/call_tally.py:47-51` (`_breakdown_keys`) and `:87` (its caller in the tally function)
- Modify: `backend/services/dashboard_stats.py:103-120` (`Stats`) and `:207-247`
- Test: `tests/test_call_tally.py`, `tests/test_dashboard_stats.py`

**Interfaces:**
- Consumes: `CallLog.transfer_attempts` (Task 6).
- Produces:
  - `_breakdown_keys(tenant, intent, extension, attempts: list[dict] | None = None) -> list[tuple[str, str]]`.
  - The breakdown kind `"person"`.
  - `Stats.people: dict[str, int]`.

- [ ] **Step 1: Write the failing tests**
  - `test_a_call_to_a_person_counts_under_their_department_and_them`:
    - A call with `transferred_to_extension="1023"`, where 1023 is shared by John and Maria and is no department's extension, with the attempt `{department: "billing", person: "John Smith", outcome: "accepted", ...}`.
    - The breakdowns are `("department", "billing")` and `("person", "John Smith")`, and there's no `"ext 1023"`.
  - `test_calls_without_attempts_keep_the_extension_lookup`: the press-0 case, unchanged.
  - `test_the_dashboard_counts_people`: `stats.people == {"John Smith": 1}`, and `stats.departments == {"billing": 1}`, so person rows never land in departments.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - **`_breakdown_keys`:** the last attempt with outcome `put_through` or `accepted` decides. It yields department (when set) and person (when set). With no such attempt, today's extension lookup stays.
  - **Caller:** pass `log.transfer_attempts`. The backfills keep calling without attempts.
  - **`dashboard_stats`:** route `kind == "department"` and `kind == "person"` explicitly; no `else`.
- [ ] **Step 4: Run them and see them pass:** `tests/test_call_tally.py tests/test_dashboard_stats.py`.
- [ ] **Step 5: Commit** `feat(staff): count calls put through to each person`.

---

### Task 8: Staff in the settings form's model

**Files:**
- Modify: `frontend/src/types/api.ts`:
  - `Tenant`, `TenantUpdate`, `TransferAttempt`.
  - The dashboard stats type, which lives in `features/dashboard/api.ts:73`.
- Modify: `frontend/src/features/settings/settings-form.ts`:
  - `SECTIONS`, the schema, `valuesFrom`, `buildPayload`.
  - `resolveServerErrors` (`:531`).
- Test: `frontend/src/features/settings/settings-form.test.ts`

**Interfaces:**
- Consumes: the API shape from Task 1.
- Produces:
  - Types: `StaffMember = { name: string; extension: string; department: string | null }`; `TransferAttempt.department: string | null` and `person?: string | null`; dashboard `people: Record<string, number>`.
  - Form model: `MAX_STAFF = 200`; `StaffRow = { name: string; extension: string; department: string }` (`""` for none); `staffRow(name?, extension?, department?)`; `isBlankStaffRow(row)`; `SettingsValues.staff: StaffRow[]`.
  - Helpers: `staffList(rows: StaffRow[]): StaffMember[]`; `followDepartmentRename(rows: StaffRow[], from: string, to: string): StaffRow[]`; `clearDepartment(rows: StaffRow[], name: string): StaffRow[]`.
  - `SECTIONS` gains `{ id: "staff", label: "Staff" }` after departments.

- [ ] **Step 1: Write the failing tests**
  - `valuesFrom` maps `department: null` to `""`, and `buildPayload(...).staff_directory` maps it back to `null`.
  - Blank rows are dropped, and names are tidied: "  John   Smith " becomes "John Smith".
  - The schema puts these on the row's path:
    - "Enter the person's name." on `staff.0.name` for an extension with no name.
    - "Use letters for the name." for "1234".
    - "Use up to 50 characters."
    - "Enter an extension." and "Use digits only, up to 15." on `staff.0.extension`.
    - "There's already someone called john smith." on `staff.1.name`.
  - 201 filled rows give the form-level "Up to 200 people.".
  - `followDepartmentRename(rows, "billing", "accounts")` changes only the billing rows. `clearDepartment(rows, "billing")` sets them to `""`.
  - `resolveServerErrors`:
    - "There's already someone called John Smith." lands on the later John row's name.
    - "There's no department called sales." lands on the department field of the first row in sales.
    - Anything else under `staff_directory` lands on the section.
- [ ] **Step 2: Run them and see them fail:** `src/features/settings/settings-form.test.ts`.
- [ ] **Step 3: Implement**, following the existing departments code: `departmentRows`, `departmentsDict`, `placeOnRow`. Name validity uses the same rule as the backend (`tidyName` + the letters rule; reuse `isPlainName` if it matches, otherwise add `isStaffName`).
- [ ] **Step 4: Run them and see them pass.**
- [ ] **Step 5: Commit** `feat(staff): the settings form carries the staff list`.

---

### Task 9: The Staff section in Reception settings

**Files:**
- Create: `frontend/src/features/settings/StaffSection.tsx`
- Modify: `frontend/src/features/settings/SettingsForm.tsx` (render it after `DepartmentsSection`)
- Modify: `frontend/src/features/settings/DepartmentsSection.tsx` (rename and removal)
- Test: `frontend/src/features/settings/SettingsPage.test.tsx`

**Interfaces:**
- Consumes: Task 8's helpers and `SettingsValues.staff`.
- Produces: `StaffSection({ form }: { form: UseFormReturn<SettingsValues> })`.

- [ ] **Step 1: Write the failing tests** (MSW, as the existing department tests):
  - `adds a person and saves them`: Add person, type "John Smith", "1023" and choose Billing, then Save. The PUT body's `staff_directory` is `[{ name: "John Smith", extension: "1023", department: "billing" }]`.
  - `the department list follows the departments being edited`: a department "sales" added in the form, before saving, is offered in the person's Department select, together with "None".
  - `renaming a department moves its people`: with John saved in billing, rename the billing row to "accounts" and save. The PUT has `department_extensions` keyed `accounts` and John's `department: "accounts"`.
  - `removing a department asks first and leaves its people without one`: remove billing. The confirm reads "1 person in billing will have no department.". Confirming, then saving, sends John with `department: null`, and cancelling keeps billing.
  - `a duplicate name is marked on the second row`.
  - `adding stops at 200 people`: with 200 rows, Add person is disabled, and "Up to 200 people." is shown.
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - **Row layout:** `useFieldArray` over `staff`, following `DepartmentsSection`'s grid, inputs, `FieldError` and the remove button's `aria-label` pattern ("Remove John Smith", or "Remove this person" when the name is empty).
  - **Department choices:** the department rows' normalised non-blank names, through `useWatch`, labelled with `humanize`, plus "None".
  - **Renaming in `DepartmentsSection`:** on a name field's blur, if its normalised name changed from a name people use, apply `followDepartmentRename`.
  - **Removing in `DepartmentsSection`:** for a row whose name people use, `useConfirm` first with "{n} {person|people} in {name} will have no department.", then `clearDepartment`.
- [ ] **Step 4: Run them and see them pass:** `src/features/settings/SettingsPage.test.tsx src/features/settings/settings-form.test.ts`.
- [ ] **Step 5: Commit** `feat(staff): a Staff section in Reception settings`.

---

### Task 10: People on the dashboard, in call details and in the audit log

**Files:**
- Create: `frontend/src/features/dashboard/ByPerson.tsx`
- Modify: `frontend/src/features/dashboard/DashboardPage.tsx:255,263,278` (beside each `ByDepartment`)
- Modify: `frontend/src/features/call-logs/transfers.ts` (`describeAttempt`)
- Modify: `frontend/src/features/audit/describe.ts:94` (the field labels)
- Test: `frontend/src/features/dashboard/sections.test.tsx`, `frontend/src/features/call-logs/transfers.test.ts`, `frontend/src/features/audit/describe.test.ts`

**Interfaces:**
- Consumes: `people` from Task 7 and `TransferAttempt.person` from Task 8.
- Produces: `ByPerson({ people }: { people: Record<string, number> })`, which renders nothing when `people` is empty.

- [ ] **Step 1: Write the failing tests**
  - **ByPerson:** `ByPerson` with `{ "John Smith": 3, "Sam Lee": 1 }` shows the title "Put through to people", both names, and the note "4 calls, by person". With `{}` it renders nothing.
  - **`describeAttempt`:**
    - `{ department: "billing", person: "John Smith", style: "warm", outcome: "accepted" }` gives "Put through to John Smith (Billing) · warm · accepted".
    - `{ department: null, person: "Sam Lee", outcome: "no_answer" }` gives "Sam Lee no answer".
    - Department-only attempts read as before.
  - **Audit:** a `tenant.updated` entry with `edited: ["staff_directory"]` reads with the label "Staff".
- [ ] **Step 2: Run them and see them fail.**
- [ ] **Step 3: Implement.**
  - **`ByPerson`:** built on `RankedBars`, like `ByDepartment`; labels are the names as given.
  - **`describeAttempt`:** names the attempt by `person (humanize(department))`, `person`, or `humanize(department)`.
  - **Audit label:** `staff_directory: "Staff"`.
- [ ] **Step 4: Run them and see them pass:** those three test files, plus `src/features/dashboard/DashboardPage.test.tsx`.
- [ ] **Step 5: Commit** `feat(staff): people on the dashboard, in call details and in the audit log`.

---

### Task 11: Docs and the full check

**Files:**
- Modify: `README.md`:
  - The Reception settings step (`:248`).
  - The call flow (`:136`): `transfer_to_person`, a person following their department, and the department offer.
  - The permissions table row (`:389`).
- Modify: `docs/admin-and-settings.md`: the settings table (`:35-36`) and a **Staff** subsection under "Departments and transfers" (`:107`).
- Modify: `CHANGELOG.md`: an `[Unreleased] → Added` entry, "**Callers can ask for a person by name.**", covering the list's rules, the call flow and the dashboard.

- [ ] **Step 1: Write the docs** from the spec's Goals, in the README's existing style. These are user-facing words: no internal function names except the tool name, which the README's call flow already uses for `request_warm_transfer`.
- [ ] **Step 2: Run the whole backend suite.** Expected: everything passes except the two known agent-office failures.
- [ ] **Step 3: Run the frontend check:** `npx tsc -b --noEmit && npm run lint && npx vitest run`. Expected: no type errors, no lint errors, all tests pass.
- [ ] **Step 4: Commit** `docs(staff): the staff directory in the README, the admin guide and the changelog`.
