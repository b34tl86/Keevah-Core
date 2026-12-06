# Staff and member tables, and uploads (#53, #52, #51)

The user asked to proceed with #53, #52 and #51 on 2026-12-05. The issues hold the detailed requirements, and this design records how they're built. Choices marked **(call)** are mine.

## Why
Setting up an organisation means typing every department, person and member by hand, and finding one person among 200 means scrolling. These three issues make the lists readable (#52), searchable (#53) and quick to fill (#51).

## How it's built (approach, call)
- **#53 find, filter and sort run in the browser.**
  - The lists are small: at most 200 staff, and members and departments are fewer.
  - The existing `useTableControls` hook (Users and Organisations) gains filters, a "Showing X of Y" count and Clear, and keeps its state per page and per organisation in `sessionStorage`. So find, filters and sort survive editing a row and coming back during the visit.
  - There are no new endpoints.
- **#51 uploads are checked on the server, in two steps.** **Preview** parses the file and returns every row marked New, Update, No change or Error, with the reason. **Apply** sends the same file again with the chosen mode.
  - The server re-parses the file and saves the valid rows. Nothing is stored between the two steps, so "uploaded files are not kept" holds by design.
  - Spreadsheets are read with openpyxl, which Keevah already uses for report exports.
  - The server enforces every rule: the 200-staff limit, the last Owner, role ceilings, invites and departments.
- **Order and PRs.** **PR A** is #53 + #52, the tables, the email field and the PIN icon. **PR B** is #51, the uploads, whose preview table reuses PR A's table.
- **Phones.** #56 PR 3 later turns these same tables into rows.

The other way considered was parsing files in the browser and saving through the existing endpoints. It was rejected: the server would still need every check, and members need server-side invites anyway.

## #52 Staff directory
- **One line per person:** name, extension, department, email, the PIN icon, and an extension warning icon with its reason on hover or focus. The fields stay editable in place, as today: the Staff directory and Departments are lists edited inside the settings form, not tables with an Edit dialog **(found while planning)**. Find, filter and sort change only which rows show and in what order. The saved order never changes, and adding a person clears the find box and filters so the new row is visible.
- **Email.** Optional, validated as an address. The same address can't be used twice in one organisation, compared case-insensitively. Changes are audited like other staff changes. It's included in backups and organisation exports.
- **PIN icon.**
  - The icon shows whether a PIN is set, with "PIN set" or "No PIN" as text for screen readers.
  - The value is never sent to the browser, put in a download or read from an upload.
  - The status comes from the existing `staff_with_pin` names.
- **Other names or spellings** (mentioned in #51) **aren't added (call)**. No such field exists today, and nothing asked for it beyond the upload column.

## #53 Find, filter and sort
These apply to Departments, Staff directory and Members.
- **Find box.** Live, ignores case, works with Arabic and other scripts (`localeCompare` with base sensitivity and NFC-normalised text). It matches:
  - name, extension, department and email;
  - and role, on Members.
- **Filters**, as listed in #53:
  - **Staff:** department, PIN set or not set, has email, extension warnings.
  - **Departments:** transfer cold or warm, has notes email, has its own waiting audio.
  - **Members:** role, access (transcripts, export, departments), and active, switched off or invited.
- **Sorting.** Clicking a heading sorts by it, and clicking again reverses. The heading is a button, with `aria-sort` and an arrow. A sort change is announced politely.
- **Around the table:**
  - "Showing 12 of 148" and **Clear** above the table;
  - **Download shown rows** appears once #51's downloads exist.

## #51 Uploads
- **On each page** (Departments, Staff directory and Members), for people who can change that list:
  - **Upload list**;
  - **Download template** (CSV and XLSX);
  - **Download current list**.
- **Files.**
  - `.csv` must be UTF-8; a byte-order mark is allowed.
  - `.xlsx` uses the first sheet only.
  - Files are at most 1 MB and 1,000 rows.
  - Any cell starting with `=`, `+`, `-` or `@` is read as text, never a formula. On download, such a value is prefixed with `'` to block CSV injection.
- **Columns** are as in #51. Departments and roles are matched by name, ignoring case. A department that doesn't exist is an **Error**, with no offer to create it **(call)**, because that's simpler and safer.
- **The preview** shows each row with its status and reason, using the #53 table with an "Errors only" filter.
  - Choose **Add new only** or **Add and update**. Matching is by name for departments and staff, and by email for members.
  - Error rows are skipped, and **Download rows with errors** gives a CSV to fix and upload again.
- **Members.**
  - Uploaded members get the normal invite.
  - Nobody can give a role above their own.
  - The last Owner can't be removed or downgraded.
  - These are the same rules as adding a member by hand, run per row.
- **Limits and records.**
  - The staff limit of 200 is checked, and the preview says how many rows would go over.
  - Each apply is audited as `import.departments`, `import.staff` or `import.members`, with the file name and the added, updated and skipped counts.
  - Super admins pick the organisation as usual.

## Non-goals
- Other names or spellings for staff.
- Uploads for Contacts, Blocked numbers or Dial-out contacts. #53 lists these as "later".
- Server-side search.

## Verification
- **Backend:**
  - the staff email is validated and unique, and included in backups;
  - the PIN never appears in any response or download;
  - preview and apply for each list, covering every error reason;
  - formulas are read as text, and the CSV injection prefix is added on download;
  - the 200 limit;
  - member role ceilings, the last Owner and invites;
  - the audit rows;
  - permission matrix rows for every new route.
- **Frontend:**
  - find (including Arabic), every filter, sort and its announcement;
  - "Showing X of Y" and Clear;
  - the state is kept after editing and after coming back;
  - the one-line staff row, the PIN icon text and the warning icon;
  - the upload preview, the mode choice and the error download.
- **By hand:** upload a 150-person staff list in Arabic and English from Excel, and check it with 200 staff on screen.
