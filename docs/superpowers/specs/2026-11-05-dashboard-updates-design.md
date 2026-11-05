# Updating Keevah from the dashboard

**Status:** draft for review, 2026-11-05. The user chose: **tagged releases only**, and **update now or at a date and time they schedule**. Everything else below is proposed and open to change.

Today a server is updated by hand over SSH: `sudo -u keevah git -C /opt/keevah pull`, then `sudo bash scripts/install.sh`. This adds an **Updates** section to System health, so a super admin can see that a new release is out, read what's in it, and install it now or at a time they choose.

## Goals

1. **See what's installed and what's available.** System health → **Updates** shows:
   - the installed version (from `pyproject.toml`, as the Version row does today);
   - the newest release on GitHub newer than it (tags `vX.Y.Z`; pre-releases such as `v1.5.0-rc.1` are never offered);
   - what's new: the CHANGELOG sections of every release between the two, read from the release's own `CHANGELOG.md`.

   Keevah checks once a day, and **Check now** checks at once. When a release is available, super admins see one line on the dashboard's alert strip: "Keevah 1.5.0 is available. Update in System health."
2. **Update now.** A confirm dialog names the version and says how many calls are live: "2 calls are in progress. They get 20 seconds to finish, then go to the fallback extension." The super admin's password is asked for, as for other changes with this reach.
3. **Or schedule it.** Pick a date and time, shown in the super admin's time zone and stored in UTC; it must be in the future and within 30 days. One update can be pending at a time. It can be changed or cancelled until it starts. At that time it runs whatever the call count, so choose a quiet hour. If the server was off at that time, it doesn't run late: it shows as missed, and it's recorded in the audit log.
4. **Watch it happen.** While it runs, the section shows its steps (getting the release · backing up · installing · restarting · done) and the last lines of its log. The dashboard is unreachable for a minute or two while the services restart; the page waits, reconnects and shows the result: "Updated to 1.5.0" or "The update failed at installing. Keevah is back on 1.4.0." with the log.
5. **A failed update puts the old version back.** If the installer fails, the updater checks out the version that was running and runs the installer again. Database changes are only ever additions (`_ensure_column`), so the old version runs on the newer database.
6. **A backup first.** When backups are set up (System health → Backups), one is taken before installing. Without backups the confirm dialog says so.
7. **Audit log:** update scheduled, changed, cancelled, started, finished or failed, with the from and to versions and who asked.
8. **Only where it can work.** Updates show only on servers installed with `scripts/install.sh` (Linux with systemd), where the installer has set up the updater. In the Windows, macOS and Linux packages and in development, the section says "Update this installation by downloading the new package" (or nothing in development).

## Non-goals

- Going back to an older version from the dashboard, or choosing which version to install: it's always the newest release.
- Updating with nobody asking (automatic updates).
- Updating the downloadable packages (Windows, macOS, Linux zip).
- Updates for organisation admins or viewers: only super admins see the section.
- Waiting automatically for a moment with no calls: the user chose now or a scheduled time.

## Design

### How the update runs (privilege)

The backend runs as the `keevah` user and can't run the installer, which needs root. The installer already solves this for Asterisk reloads: the backend writes a file, and a systemd path unit starts a root service. Updates use the same pattern.

- **Installed by `install.sh`:**
  - `/usr/local/lib/keevah/keevah-update`: the updater, a root-owned copy of `scripts/update.sh`, refreshed on every install.
  - `keevah-update.path`, watching `/var/lib/keevah-update/request/update.json`. The folder `/var/lib/keevah-update` belongs to root and holds the status and log; only its `request/` subfolder belongs to `keevah`.
  - `keevah-update.service`: a root oneshot that runs the updater.
- **Asking:** the backend writes `request/update.json` as JSON: `{"tag": "v1.5.0", "requested_by": <user id>, "at": "<UTC>"}`. A scheduled update is written by the backend's scheduler (`backend/services/scheduler.py`) at its time.
- **The updater:**
  1. Reads the tag and checks it matches `^v\d+\.\d+\.\d+$` and is newer than the installed version.
  2. As `keevah`: `git fetch --tags origin`. It checks the working tree has no local changes, then runs `git checkout --detach <tag>`. Git runs with hooks off (`-c core.hooksPath=/dev/null`).
  3. As root: `bash /opt/keevah/scripts/install.sh < /dev/null`.
  4. On failure, it checks out the previous commit, runs the installer again, and records the failure.

  The backup is taken by the backend before it writes the request. A failed backup stops the update.
- **Progress:** the updater writes `/var/lib/keevah-update/status.json` (step, versions, started, finished, outcome) and `update.log`. The backend reads them. The backend restarts during step 4, and the page polls until it answers again.
- **The clone afterwards** sits on a release tag (detached), not on `master`. The README's manual update becomes `sudo -u keevah git -C /opt/keevah fetch --tags && sudo -u keevah git -C /opt/keevah checkout vX.Y.Z`, then the installer, or the dashboard.

### Checking for releases

The backend runs `git ls-remote --tags origin` as `keevah`, using the clone's existing access to the private repository, with a 20-second timeout. To show what's new, it fetches the tag and reads `git show <tag>:CHANGELOG.md`. Fetching tags never changes the running code. A failed check is shown as "Couldn't reach GitHub", with the time of the last good check.

### API (super admin only)

- `GET /api/system/updates`: the installed version, the latest release and what's new. Also any pending schedule, the running or last update's status, and whether updates are available here.
- `POST /api/system/updates/check`
- `POST /api/system/updates`: `{current_password, at?: UTC datetime}`. Without `at` it starts now. A new request replaces a pending schedule. It's refused while an update is preparing or running (409). A wrong password gets the same error as on My account (400, under the password field).
- `DELETE /api/system/updates/scheduled`: cancels the pending update.

### Security (to review)

- Only super admins can ask, and only with their password. The request names a tag; the updater re-checks it and only ever installs a release tag from `origin`.
- **The remaining risk, stated plainly:** `/opt/keevah` belongs to `keevah`, and the installer runs as root from it. That's already true of today's manual update. Someone who can run code as `keevah` (a hole in the backend) can change the installer so that the next update runs their code as root. The button means they no longer have to wait for an admin to update. The updater narrows this (a fixed root-owned script, only release tags, git hooks off, the tree checked for local changes) but doesn't close it. Closing it means a root-owned copy of the code, which changes how the server is laid out; that isn't planned here.

## Before this can be used

0. **Release v1.4.0:** the staff directory is on `master` but still says 1.3.0 and has no tag. Per CONTRIBUTING.md, bump the version, move the changelog's Unreleased section, write the showcase's public notes, and tag.
1. The release that adds the updater (say v1.5.0) has to be installed the old way, once. From then on, updates come from the dashboard.

## Testing

- **Backend:** version comparison and pre-release filtering, parsing the changelog sections between two versions, the API's permissions and password check, a schedule (future only, at most 30 days, one at a time, cancel, missed when the server was off), and audit entries. git and the request file are faked.
- **The updater (`scripts/update.sh`):** run end to end in the `keevah-systemd-test` container. Update from one tag to a newer one; refuse a bad or older tag; refuse local changes; roll back when the installer fails; write the status file at each step.
- **Dashboard:** the Updates section in each state (up to date, available, scheduled, running, done, failed, couldn't check, not available here), the confirm dialog with live calls, the scheduled time in the super admin's zone, and reconnecting after the restart.
