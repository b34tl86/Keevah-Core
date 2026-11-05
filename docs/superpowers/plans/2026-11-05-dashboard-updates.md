# Dashboard Updates Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A super admin sees on System health when a newer Keevah release is out, reads what's in it, and installs it now or at a date and time they choose. A failed update puts the old version back.

**Architecture:**
- The backend (user `keevah`) checks GitHub's release tags with git and shows the CHANGELOG sections in between.
- To update, it takes a backup, then writes a request file. A systemd path unit starts a root oneshot, `keevah-update.service`. That service runs a root-owned copy of `scripts/update.sh`, which:
  - checks out the tag as `keevah`;
  - runs `scripts/install.sh` as root;
  - rolls back on failure;
  - writes `status.json` and `update.log`, which the backend reads.
- A scheduler job starts scheduled updates, records outcomes in the audit log, and checks daily.

**Tech Stack:** FastAPI, SQLAlchemy (`SystemSetting` JSON rows), the in-process scheduler (`backend/services/scheduler.py`), bash + systemd (install.sh), React 19 + TanStack Query, vitest + MSW, pytest.

**Spec:** `docs/superpowers/specs/2026-11-05-dashboard-updates-design.md`

## Global Constraints

- **Versions offered:** tags matching `^v(\d+)\.(\d+)\.(\d+)$` only (no pre-releases), strictly newer than `pyproject.toml`'s version, newest first.
- **Paths:**
  - `UPDATE_DIR` (in `.env`, set by the installer) is `/var/lib/keevah-update`, owned by root, mode 0755. It holds `status.json` and `update.log`, which only root writes.
  - Its subfolder `request/` is owned by `keevah`, mode 0700. The backend writes `request/update.json` there.
  - Updates are available only when `UPDATE_DIR` is set and its `request/` folder exists.
- **The request file:** JSON `{"tag", "requested_by", "at"}`, at most 4 KB. The updater ignores it if it's a symlink or not a regular file, and deletes it before acting.
- **Who:** super admins only. Starting or scheduling needs `current_password`, checked with `account_service.require_current_password`; a refusal is audited as `system.update_refused`.
- **Schedule:** in the future (at least 1 minute ahead) and within 30 days; one at a time. A new request replaces a pending one. A schedule more than 10 minutes late (the server was off) is marked missed, not run.
- **Backups:** when `backups.configured()`, an update starts only after a successful backup. A failed backup stops the update, and the failure is audited.
- **Audit actions:** `system.update_scheduled`, `system.update_cancelled`, `system.update_started`, `system.update_succeeded`, `system.update_failed`, `system.update_rolled_back`, `system.update_missed`, `system.update_refused`. Each records the from and to versions.
- **Git as `keevah`:** always `-c core.hooksPath=/dev/null`. A working tree with tracked changes is refused.
- **Tests:** in Docker (`keevah-py`, `keevah-node`). The updater's tests need `git`; they skip without it.
- **Commits:** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branch `feat/dashboard-updates`.

## Running tests

As in `2026-11-05-staff-directory.md`: backend in `keevah-py` (rsync `/src` to `/app`, then pytest), frontend in `keevah-node`. Install `git` in `keevah-py` once with `apt-get install -y git` for the updater's tests.

## Review Focus

1. **The root/`keevah` boundary:**
   - The updater never follows a symlink.
   - It never writes inside a folder `keevah` can write to.
   - It installs only a validated, newer tag.
   - It never runs git hooks.
2. **A failed install rolls back,** and the page says what happened after the backend comes back.
3. **A scheduled time is shown in the super admin's zone, stored in UTC.** A missed one never runs late.
4. **Each outcome is audited exactly once,** even though several requests and restarts read the same `status.json`.

---

### Task 1: Releases and their notes (pure functions)

**Files:** create `backend/services/updates.py`; test `tests/test_updates.py`.

**Produces:**
- `parse_version(text) -> tuple[int, int, int] | None`
- `newer_releases(tags: list[str], installed: str) -> list[str]` (newest first)
- `release_notes(changelog: str, installed: str, latest: str) -> list[dict]`, each `{"version", "date", "body"}`, newest first, for installed < version ≤ latest.

- [ ] Tests:
  - `v1.10.0` is newer than `v1.9.0`.
  - Pre-releases and junk tags are ignored.
  - Nothing is offered when the installed version is newest.
  - The notes take the sections between two versions and skip `[Unreleased]`.
- [ ] See them fail, implement, see them pass, commit `feat(updates): know which releases are newer and what's in them`.

### Task 2: Git, the request file and the updater's status

**Files:** `backend/config.py` (`update_dir: str = ""`), `backend/services/updates.py`, `.env.example`; test `tests/test_updates.py`.

**Produces:**
- `available() -> bool`
- `list_tags() -> list[str]`: `git ls-remote --tags --refs origin`, 20 s timeout. Raises `UpdateCheckError` with plain words.
- `changelog_at(tag) -> str`: fetches the one tag, then `git show <tag>:CHANGELOG.md`.
- `read_run() -> dict | None`: `status.json`, or None.
- `log_tail(lines=40) -> list[str]`
- `pending_request() -> dict | None`
- `write_request(tag, user_id)`: atomic, via a temp file and rename inside `request/`. It refuses when the folder is a symlink.

- [ ] Tests (git faked through a `run_git` seam):
  - Tags are parsed from `ls-remote` output.
  - A timeout gives "Couldn't reach GitHub".
  - The request is written atomically and can be read back.
  - `read_run` survives a missing or broken file.
  - `available()` is false without `UPDATE_DIR`, or without `request/`.
- [ ] Commit `feat(updates): read releases with git and hand requests to the updater`.

### Task 3: Checking, starting, scheduling and recording outcomes

**Files:** `backend/services/updates.py`, `backend/main.py` (scheduler jobs); test `tests/test_updates.py`.

**Produces:** state in `SystemSetting` row `"updates"`: `{"check": {...}, "scheduled": {...} | None, "preparing": {...} | None, "recorded_run": str | None}`.
- `check(db) -> dict`
- `start(db, user, tag)`: marks it preparing; then, in a background task, backup → `write_request`. On a backup failure: audited, and the preparing state is cleared with the reason.
- `schedule(db, user, tag, at)`
- `cancel(db, user)`
- `tick(db, now)`:
  - starts a schedule that's due;
  - marks one more than 10 minutes late as missed;
  - audits a finished run once (`recorded_run`);
  - clears `preparing` once the request is written or `status.json` shows the run.
- `jobs()`: `Job("updates.tick", every=30 s)` and `Job("updates.check", every=24 h)`.

- [ ] Tests:
  - due → started (a request is written, the start is audited);
  - late → missed (no request, audited);
  - a finished `status.json` → audited once, even when `tick` runs twice;
  - a backup failure → no request;
  - a backup success → a request;
  - cancel clears the schedule.
- [ ] Commit `feat(updates): start, schedule and record updates`.

### Task 4: The API

**Files:** `backend/routers/updates.py` (prefix `/api/system/updates`), `backend/main.py`, `backend/schemas/updates.py`; tests `tests/test_updates_router.py`, `tests/test_permission_matrix.py` (new rows).

**Routes:**
- `GET`: `{available, installed, check, latest, notes, scheduled, preparing, run, log, live_calls}`
- `POST /check`: 10 a minute.
- `POST {current_password, at?}`: 202.
  - Without `at`, it starts now; with `at`, it schedules.
  - 409 when not available, when up to date, or while one is preparing or running.
  - 422 on `at` when it's in the past or more than 30 days ahead.
  - 400 `current_password` when the password is wrong.
- `DELETE /scheduled`: 204, or 404 when nothing is scheduled.

- [ ] Tests: each status code above, super-admin only (permission matrix), and the audit entries.
- [ ] Commit `feat(updates): the updates API for System health`.

### Task 5: The root updater

**Files:** create `scripts/update.sh`; test `tests/test_update_script.py`. It uses temp git repos: an "origin" with tags `v1.0.0`/`v1.1.0`/`v1.2.0`, whose `scripts/install.sh` stub exits 0, or 1 when the file `FAIL` is in the tree.

**Behaviour:**
- Paths come from `KEEVAH_APP_DIR`, `KEEVAH_UPDATE_DIR` and `KEEVAH_SERVICE_USER`, with the server's defaults. An empty user runs git directly; the tests use that.
- The whole body is inside `main() { ...; }; main "$@"; exit`, so replacing the file mid-run is safe.
- Steps:
  1. Check the request (a regular file, 4 KB at most) and delete it. Parse it with `python3 -I`.
  2. Check the tag: it matches the pattern and is newer (`sort -V`).
  3. `status.json` says fetching. Run `git fetch --tags --force origin`, refuse tracked changes, and note the previous HEAD.
  4. `checkout --detach <tag>`, then installing: run `install.sh < /dev/null`.
  5. On failure, rolling_back: check out the previous HEAD and run the installer again.
  6. Outcome: `succeeded`, `rolled_back` or `failed`.
- Every line goes to `update.log`, which is truncated for each run. `status.json` is written by temp file and rename.

- [ ] Tests:
  - updates to a newer tag;
  - ignores a symlinked request;
  - refuses an older tag, a bad tag or local changes;
  - rolls back when the installer fails;
  - `status.json` has id, from, to, step and outcome.
- [ ] Commit `feat(updates): the updater that installs a release and rolls back on failure`.

### Task 6: The installer sets it up

**Files:** `scripts/install.sh`.

**Changes:**
- A `configure_updates` step after `install_services`. It writes:
  - `/usr/local/lib/keevah/keevah-update`, from `scripts/update.sh` with the paths filled in, root 0755;
  - `/var/lib/keevah-update` (root 0755) and `request/` (keevah 0700);
  - `keevah-update.path`, with `PathExists=/var/lib/keevah-update/request/update.json`;
  - `keevah-update.service`: oneshot, root, `TimeoutStartSec=45min`.

  It also runs `env_set UPDATE_DIR /var/lib/keevah-update` and enables the path unit.
- `show_plan` and `finish` mention it.

- [ ] Check with `bash -n`, then shellcheck if available. The end-to-end check is in Task 9.
- [ ] Commit `feat(install): set up the dashboard's updater`.

### Task 7: The Updates section on System health

**Files:** `frontend/src/features/system/api.ts`, `frontend/src/features/system/UpdatesSection.tsx`, `SystemPage.tsx`, `frontend/src/features/audit/describe.ts`; tests `UpdatesSection.test.tsx`, `describe.test.ts`.

**States:**
- not available;
- up to date (with the last check, and Check now);
- available (version, what's new, Update now, Schedule);
- scheduled (when, in the person's zone; Cancel);
- preparing/backing up;
- running (step, log tail, polling every 3 s, allowed to fail while the backend restarts);
- succeeded, rolled back or failed (log);
- couldn't check.

**The confirm dialog:** the version, the live-call warning, the backup note, and a password field. Scheduling takes a `datetime-local` value read in the super admin's zone, sent as UTC.

- [ ] Tests for each state, the confirm dialog's words, the password error under the field, and the zone conversion. The audit wording comes from the action labels.
- [ ] Commit `feat(updates): an Updates section on System health`.

### Task 8: Tell super admins on the dashboard

**Files:** the backend part of the alert strip (`backend/services/dashboard_status.py` or wherever the super-admin issues come from), `frontend/src/features/dashboard/AlertStrip.tsx`; tests next to them.

- [ ] When the last check found a newer release, super admins get "Keevah 1.5.0 is available." with a link to `/system#updates`. Never for admins or viewers.
- [ ] Commit `feat(updates): tell super admins when a release is out`.

### Task 9: Docs and the full check

- [ ] README: the manual update (release tags) and Updating from the dashboard. Also the admin guide and CHANGELOG `[Unreleased]`.
- [ ] Full backend suite (only the two known agent-office failures), the full frontend check, and `npm run build`.
- [ ] End to end in `keevah-systemd-test`, if time allows: install from a local tag, request a newer tag through the path unit, see `status.json` say succeeded. Then make the installer fail and see it roll back.
- [ ] Commit `docs(updates): ...`.
