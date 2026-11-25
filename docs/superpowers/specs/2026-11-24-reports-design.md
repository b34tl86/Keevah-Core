# Reports, phase 1: ready-made reports (#49)

## Why
Managers want finished reports they can read, print and forward, without exporting the call log and cleaning it up in a spreadsheet. The target is the owner's mockup of a **Department summary**: a one-page report with its filters shown as chips, six headline numbers, outcomes by department, peak hours, and a department table with totals.

## Decisions
- **Every call records the department it was about.** (Owner's choice, option 1.) Keeva notes the department when she handles a call herself or takes a message, not only when she puts it through. When she doesn't, the after-call summary fills it in from the transcript. Calls from before this change get a department from their transfer attempts where they have one; otherwise they show as **No department**. Keeva can note a department at any hour, including when the office is closed and nobody can be put through. A caller who asked Keevah not to keep their details still has the call's department kept, since it identifies no one.
- **Keevah's own data only.** (My call; the owner went to planning without answering.) Reports cover what Keevah sees. What happens on the phone system after Keeva hands a call over (staff talk time, staff availability, queues, IVR, SLA, the number dialled) needs the phone system's call records and is a separate request. So Agent Performance and Queue/SLA reports are out.
- **Ready-made reports first.** (My call, as above.) Phase 1 is this plan. Phase 2: save as template, share with a role or department, scheduled email, background exports. Phase 3: the custom builder (pick columns, grouping, layout).

## Approaches considered
1. **Ready-made reports first** (chosen): useful in about two weeks, and phases 2 and 3 build on it.
2. Scheduled email first: email attachments and per-organisation schedules come early, so the on-screen report gets less care.
3. The full builder first: most flexible, but nothing ships for about six weeks, and its screens are the hardest part.

## Phase 1 scope

### Data recorded on each call
- `department`: the department key the call was about (Keeva's note, else the department of the last transfer attempt that reached someone, else the summary's pick), or none.
- `put_through_to`: the person a call was put through to by name, if any.
- `transfer_wait_seconds`: how long the caller waited (waiting audio) while Keeva put them through, summed over the call. None on calls before this change.
- `after_hours`: whether the call started outside the organisation's opening hours, worked out when the call is saved.
- Indexes per organisation on start time, department and outcome.
- Old calls: `department` and `put_through_to` are filled from their transfer attempts, and `after_hours` from today's opening hours (my call: opening hours may have changed since, but it is the best available). Wait time stays empty.

### Reports
1. **Department summary**, as in the mockup:
   - Header: title, subtitle and dates, organisation, who generated it and when, time zone.
   - Filter chips.
   - Six cards: total calls (vs the previous period of the same length), answered by Keeva (share), put through (share and warm share), messages taken (not returned), abandoned (share, vs previous), average wait during transfer (longest).
   - Outcomes by department as stacked bars.
   - Peak hours: a weekday × hour grid of calls, limited to the hours that have calls.
   - Department table: total, Keeva, put through, put-through rate, messages, not returned, abandoned, average length, average wait, repeat callers; then a total row. A **No department** row appears when there are such calls.
2. **Messages and missed calls**: messages taken and abandoned calls, one row each, with returned (and when).
3. **Put through**: calls put through, grouped by person and by department, with warm vs cold and attempts that weren't answered or were declined.
4. **Call detail**: every call, one row each, with the columns of today's call log export plus department, put through to, wait time, after hours, returned.

"Repeat callers" means numbers of at least 6 digits that called more than once in the period, so withheld numbers never count. "Answered by Keeva", "put through", "message taken", "abandoned" and "blocked" are the existing call outcomes.

### Filters (chips, editable)
- Dates: today, yesterday, last 7 days, last 30 days, this month, last month, custom range (up to 366 days).
- Hours: all, business hours only, after hours only.
- Departments (several, including No department); people (several).
- Outcomes (several).
- Caller number: exact or starts with; staff or outside callers.
- Test calls: left out by default.
- Messages: returned or not returned.
- Call length: minimum and maximum.
- Needs attention, asked for instructions, likely spam.
- Organisation: super admins can choose one or all.
- Display: hide caller numbers (show only the last 3 digits).

### Output
- On screen, then the browser's print view, and downloads: **PDF** (drawn on the server, same content including charts), **Excel** (numbers as numbers, one sheet per table), **CSV** (the report's main table).
- Every download goes in the audit log: report, format, rows and filters.
- Downloads stop at 50,000 rows, and say so in the file and on screen when they do. A PDF's long tables stop at 5,000 rows and point to Excel or CSV for the rest.
- Durations read m:ss everywhere (0:14, 3:42, 1:02:05), as in the mockup; Excel keeps them as numbers.
- The PDF embeds Noto Sans and Noto Sans Arabic, so Arabic names and arrows print.
- The filter chips read the same on screen, in print and in the PDF.
- Times use the organisation's time zone. An operator looking at one organisation uses that organisation's zone; across all organisations, the shared zone if they all have one, else UTC.

### Access
- New permissions: **View reports** (Owner, Admin, Manager) and **Download reports** (Owner, Admin, Manager; also needs the member's "can export" switch).
- Department-limited members see only their departments' calls, as in the call log, and only those departments in the filters. The call log now also counts a call as theirs when it was about their department, not only when it was offered to it. In reports they get one row per department of theirs, plus an **Other departments** row for calls in their view that were about another department or none; other departments are never named.
- Summaries and action items in Call detail follow the call log's rules.

### Performance
- 100,000 calls in under 10 seconds: reports query only the columns they need and never decrypt, except summaries and action items in Call detail.

## Non-goals (phase 1)
Saving, sharing and scheduling reports; picking columns or grouping; organisation logo (#22); recording links (#32); AI cost column; the other ready-made reports in #49 (caller history, top and repeat callers, staff dial-out, spam and blocked, daily/weekly/monthly summary); background exports; "receptionists see only their own calls"; phone-system call records.

## Anti-goals
- Report totals that don't match the call log for the same filters.
- A report showing calls outside a member's departments.
- A report page that is heavier on a phone than the dashboard.

## Left to the builder
Exact chart drawing in the PDF, column widths, file names, and copy beyond what is written here, following DESIGN.md.
