# Contributing to Keevah (internal)

This repository is private. Nothing from it goes into the public showcase, `b34tl86/Keevah-AI`, except the release
packages and release notes that `release.yml` mirrors there.

## Branches

- `master` is what has been released. Every push to master is a release: it gets a version tag and release notes
  (see *Releasing* below).
- Work on a branch named for what it is: `feat/…`, `fix/…`, `docs/…`, or `ci/…` for the workflows and packaging.
- Open a pull request into `master`. The checks (`.github/workflows/ci.yml`) must pass, and `CODEOWNERS` asks the
  owner for a review.
- A push to a `ci/…` branch also builds the three packages (`release.yml`) without publishing anything. macOS build
  minutes count ten times on the private plan, so push `ci/…` branches only when the packages need checking.

## The tests to run

Before every pull request:

```bash
python -m pytest -q                      # backend and telephony
cd frontend
npx vitest run                           # dashboard tests
npx tsc -b --noEmit                      # type check
npm run lint
npm run build                            # also checks the bundle budget and that no script is inline
```

`tests/conftest.py` sets `KEEVAH_ENV_FILE` to empty, so the suite never reads your `.env`, and it gives every secret
a test value. Nothing in it needs the network.

A change to `packaging/`, to what the app reads or writes at run time, or to its dependencies, needs the package
checked as well. Build it in a separate virtual environment, never in the development one:

```bash
python3.13 -m venv /tmp/keevah-build
/tmp/keevah-build/bin/pip install -r requirements.txt -r packaging/requirements-build.txt
(cd frontend && npm ci && npm run build)
/tmp/keevah-build/bin/pyinstaller --noconfirm --clean packaging/keevah.spec
/tmp/keevah-build/bin/python packaging/smoke_test.py dist/keevah/keevah
```

The smoke test picks a free port, gives the telephony listeners free ports of their own, and uses a temporary data
folder that it deletes afterwards. It never touches a Keevah already running on the machine.

## Commits

- Start the subject with what kind of change it is: `feat:`, `fix:`, `docs:`, `ci:`, or `release: vX.Y.Z`. Then
  say what changes for the person using Keevah, in plain words.
- Small steps: one change a commit, each one with its tests.
- Commits written with an AI assistant end with its trailer, on a line of its own after a blank line:

  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  ```

- Add what changed to `CHANGELOG.md` under `## [Unreleased]` in the same pull request.

## Releasing

1. On a branch, set the new version in `pyproject.toml` and in the dashboard:

   ```bash
   cd frontend && npm version 1.0.1 --no-git-tag-version   # package.json and package-lock.json together
   ```

2. In `CHANGELOG.md`, move everything under `## [Unreleased]` into a new section, `## [1.0.1] - YYYY-MM-DD`, and
   leave `## [Unreleased]` empty above it. Commit as `release: v1.0.1`, and merge into `master`.
3. Tag the merge on `master` and push the tag:

   ```bash
   git switch master && git pull
   git tag v1.0.1 && git push origin v1.0.1
   ```

4. `release.yml` takes it from there:
   - it checks that the tag and `pyproject.toml` say the same version, and stops if they don't;
   - it builds and smoke-tests the packages on Linux, macOS and Windows, and zips them as
     `keevah-1.0.1-linux.zip`, `keevah-1.0.1-macos.zip` and `keevah-1.0.1-windows.zip`, with `SHA256SUMS.txt`;
   - it creates the release here, with the notes from CHANGELOG's `## [1.0.1]` section. If you created the release
     yourself first, with hand-written notes, it only adds the files and keeps your notes;
   - it mirrors the release and its files to `b34tl86/Keevah-AI`, tagged on that repository's `main` and marked as the
     latest release. Links to this repository's CHANGELOG become links to the showcase's own; any other link into
     this repository is flagged in the run's log, since the public can't open it.

To run it again for a tag that already exists (a failed build, or a release made before the mirror was set up), open
**Actions → Release → Run workflow** and give the tag. It replaces the files and keeps the notes.

### The showcase token

The mirror needs a repository secret named `SHOWCASE_TOKEN` in this repository: a fine-grained personal access token
limited to `b34tl86/Keevah-AI`, with **Contents: Read and write**. Without it the mirror step only prints a notice,
and the release can be mirrored by hand:

```bash
gh release download v1.0.1 --repo b34tl86/Keevah --dir release-files
gh release create v1.0.1 release-files/* --repo b34tl86/Keevah-AI --target main --latest \
  --title "Keevah 1.0.1" --notes-file showcase-notes.md
```

Write `showcase-notes.md` with `python packaging/release_notes.py showcase notes.md --out showcase-notes.md`,
starting from the private release's notes.
