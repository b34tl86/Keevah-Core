# Contributing to Keevah (internal)

This repository is private. Nothing from it goes into the public showcase, `b34tl86/Keevah`, except the release
packages that `release.yml` mirrors there. The showcase's release notes come from the showcase's own `CHANGELOG.md`,
never from this repository: our CHANGELOG and release notes may name customers and internal steps.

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
python3 packaging/check_release_artifact.py dist/keevah   # no source maps, debug symbols or development files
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
3. In the showcase, `b34tl86/Keevah`, add a `## [1.0.1] - YYYY-MM-DD` section to its `CHANGELOG.md`, written for the
   public: no customer or organisation names, no internal process, no links into this repository. It becomes the
   showcase release's notes.

   In the same commit, bring the showcase's **README features, roadmap and changed screenshots** up to date with
   the release: the *Key features* list and the "New in" line, the roadmap table in `README.md`, `ROADMAP.md` and
   `brand/roadmap-light.svg` / `roadmap-dark.svg` (with their alt text), and any screenshot whose screen changed,
   retaken with demo data at the same size. The same rules apply: nothing internal, no links into this repository.
4. Tag the merge on `master` and push the tag:

   ```bash
   git switch master && git pull
   git tag v1.0.1 && git push origin v1.0.1
   ```

5. `release.yml` takes it from there:
   - it checks that the tag and `pyproject.toml` say the same version, and that both CHANGELOGs (this one and the
     showcase's) have the version's section. If not, it stops in its first minute, before any package is built;
   - it builds and smoke-tests the packages on Linux, macOS and Windows, and zips them as
     `keevah-1.0.1-linux.zip`, `keevah-1.0.1-macos.zip` and `keevah-1.0.1-windows.zip`, with `SHA256SUMS.txt`.
     It stops if the dashboard or a package holds a source map, debug symbols (`.pdb`) or development files
     (`packaging/check_release_artifact.py`);
   - it creates the release here, with the notes from CHANGELOG's `## [1.0.1]` section. If you created the release
     yourself first, with hand-written notes, it only adds the files and keeps your notes. Publish such a release
     before you tag: if it is still a draft, the run stops with an error and nothing is published or mirrored;
   - it mirrors the release to `b34tl86/Keevah`, tagged on that repository's `main` and marked as the latest
     release. The files are the three packages and `SHA256SUMS.txt` exactly as published here, checked against the
     checksums first. The notes are the `## [1.0.1]` section of the showcase's own `CHANGELOG.md`, fetched from
     `b34tl86/Keevah`; if it has none, or it links into this repository, the mirror stops and uploads nothing.

A tag with a pre-release part, such as `v1.1.0-rc.1` (and `version = "1.1.0-rc.1"` in `pyproject.toml`), is
published as a pre-release here and on the showcase, and is never marked the latest release.

To run it again for a tag whose build failed before anything was published, open **Actions → Release → Run
workflow** and give the tag. A run never replaces packages that are already published: if the release here has
them, it stops. For a release that is published here but wasn't mirrored, see *A missed mirror*. Release runs are
never cancelled by a newer push, and neither are CI runs on `master`.

### The showcase token

The mirror needs a repository secret named `SHOWCASE_TOKEN` in this repository: a fine-grained personal access token
limited to `b34tl86/Keevah`, with **Contents: Read and write**. Only the steps that read the showcase's CHANGELOG
or write its release are given it. Without it the mirror only prints a notice; mirror by hand as below.

### A missed mirror

If the release is published here but the mirror didn't run or stopped (no token, or no section in the showcase's
CHANGELOG), mirror it by hand, from the repository's folder. Don't run the workflow again: it would build the
packages again, and rebuilt files never match the published ones byte for byte.

```bash
TAG=v1.0.1 VERSION=1.0.1
# The packages exactly as published here, checked: every line must say OK.
gh release download "$TAG" --repo b34tl86/Keevah-Core --dir mirror --pattern "keevah-$VERSION-*.zip" --pattern SHA256SUMS.txt
(cd mirror && shasum -a 256 -c SHA256SUMS.txt)          # sha256sum -c on Linux
# The notes, from the showcase's own CHANGELOG only.
gh api repos/b34tl86/Keevah/contents/CHANGELOG.md -H 'Accept: application/vnd.github.raw' > mirror/showcase-CHANGELOG.md
python3 packaging/release_notes.py showcase mirror/showcase-CHANGELOG.md "$VERSION" --out mirror/showcase-notes.md
gh release create "$TAG" mirror/keevah-"$VERSION"-*.zip mirror/SHA256SUMS.txt --repo b34tl86/Keevah \
  --target main --latest --title "Keevah $VERSION" --notes-file mirror/showcase-notes.md
```

For a pre-release, use `--prerelease --latest=false` instead of `--latest`. If the showcase release exists already,
add the files to it instead:
`gh release upload "$TAG" mirror/keevah-"$VERSION"-*.zip mirror/SHA256SUMS.txt --clobber --repo b34tl86/Keevah`.
Then delete the `mirror` folder.
