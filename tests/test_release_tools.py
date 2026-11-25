"""The release workflow's helpers: packaging/release_notes.py and packaging/third_party_notices.py."""
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"keevah_{name}", ROOT / "packaging" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


notes = _load("release_notes")
notices = _load("third_party_notices")

CHANGELOG = """# Changelog

## [Unreleased]

## [1.0.1] - 2026-10-27

Packages for Windows, macOS and Linux.

### Added
- The `keevah` launcher.

## [1.0.0] - 2026-10-26

The knowledge base.
"""


# ------------------------------------------------------------------ release notes


def test_the_notes_are_the_versions_changelog_section():
    assert notes.section(CHANGELOG, "1.0.1") == ("Packages for Windows, macOS and Linux.\n\n### Added\n"
                                                 "- The `keevah` launcher.")
    assert notes.section(CHANGELOG, "1.0.0") == "The knowledge base."


def test_the_real_changelog_has_a_section_for_the_current_version():
    import tomllib

    version = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert notes.section((ROOT / "CHANGELOG.md").read_text(), version)


def test_a_version_without_a_section_is_an_error():
    with pytest.raises(notes.NotesError, match=r"## \[2.0.0\]"):
        notes.section(CHANGELOG, "2.0.0")
    with pytest.raises(notes.NotesError):
        notes.section(CHANGELOG, "1.0")  # never matches 1.0.0 or 1.0.1


# The public showcase's own CHANGELOG.md: written for the public, and the only source of the showcase's notes.
SHOWCASE_CHANGELOG = """# Changelog

## [1.0.1] - 2026-10-27

Packages for Windows, macOS and Linux (Preview).

## [1.0.0] - 2026-10-26

The knowledge base.
"""


def test_the_showcase_notes_are_the_versions_section_of_the_showcases_own_changelog(tmp_path):
    changelog, out = tmp_path / "showcase-CHANGELOG.md", tmp_path / "showcase-notes.md"
    changelog.write_text(SHOWCASE_CHANGELOG, encoding="utf-8")
    assert notes.main(["showcase", str(changelog), "1.0.1", "--out", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == "Packages for Windows, macOS and Linux (Preview).\n"


def test_without_its_section_in_the_showcase_changelog_nothing_is_written(tmp_path, capsys):
    """The mirror then stops before it uploads anything: the private notes are never a fallback."""
    changelog, out = tmp_path / "showcase-CHANGELOG.md", tmp_path / "showcase-notes.md"
    changelog.write_text(SHOWCASE_CHANGELOG, encoding="utf-8")
    assert notes.main(["showcase", str(changelog), "1.0.2", "--out", str(out)]) == 1
    assert not out.exists()
    error = capsys.readouterr().err
    assert "::error::" in error and "showcase" in error and "## [1.0.2]" in error


def test_a_link_into_the_private_repository_stops_the_showcase_notes():
    changelog = SHOWCASE_CHANGELOG.replace("(Preview).", "(Preview). See https://github.com/b34tl86/Keevah-Core/pull/1.")
    with pytest.raises(notes.NotesError, match="Keevah-Core/pull/1"):
        notes.showcase_section(changelog, "1.0.1")


# ------------------------------------------------------------------ the release workflow

def _workflow() -> dict:
    yaml = pytest.importorskip("yaml")  # comes with uvicorn[standard]
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8"))


def _runs(job: str) -> str:
    return "\n".join(step.get("run", "") for step in _workflow()["jobs"][job]["steps"])


def test_the_mirror_takes_its_notes_only_from_the_showcases_own_changelog():
    """The private release's notes come from the private CHANGELOG, which names customers and internal steps."""
    mirror = _runs("mirror")
    assert "--json body" not in mirror and "private-notes" not in mirror
    assert 'repos/$SHOWCASE_REPO/contents/CHANGELOG.md' in mirror
    assert 'release_notes.py showcase showcase-CHANGELOG.md "$VERSION" --out showcase-notes.md' in mirror
    assert mirror.count("--notes-file") == 1 and "--notes-file showcase-notes.md" in mirror


def test_the_showcase_token_is_given_only_to_the_steps_that_need_it():
    workflow = _workflow()
    assert "SHOWCASE_TOKEN" not in str(workflow.get("env"))
    for name, job in workflow["jobs"].items():
        assert "SHOWCASE_TOKEN" not in str(job.get("env")), name


def test_the_mirror_uploads_only_checked_packages():
    mirror = _runs("mirror")
    assert "--pattern \"keevah-$VERSION-*.zip\" --pattern SHA256SUMS.txt" in mirror
    assert "sha256sum -c" in mirror
    assert mirror.index("sha256sum -c") < mirror.index("gh release create")
    assert mirror.index("sha256sum -c") < mirror.index("gh release upload")
    assert "assets/*" not in mirror


# ------------------------------------------------------------------ the workflow's steps, run against a stand-in gh
#
# Publishing and mirroring only happen for a tag, so no CI run reaches them before a release. These run each step's own
# script with bash, as the runner does, against a gh that records what it was asked and answers from a scenario.

FAKE_GH = r"""
import fnmatch, json, os, shutil, sys
from pathlib import Path

args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
repo = args[args.index("--repo") + 1] if "--repo" in args else None
release = json.loads(os.environ.get("FAKE_GH_RELEASES", "{}")).get(repo)  # {"draft": bool, "assets": [names]}
if args[:2] == ["release", "view"]:
    if release is None:
        print("release not found", file=sys.stderr)
        sys.exit(1)
    field = args[args.index("--json") + 1] if "--json" in args else None
    if field == "isDraft":
        print("true" if release["draft"] else "false")
    elif field == "assets":  # what the step's --jq counts: the packages and their checksums
        print(sum(1 for name in release["assets"] if name.startswith("keevah-") or name == "SHA256SUMS.txt"))
    elif field == "url":
        print(f"https://github.com/{repo}/releases/tag/{args[2]}")
elif args[:2] == ["release", "download"]:
    target = Path(args[args.index("--dir") + 1])
    target.mkdir(parents=True, exist_ok=True)
    patterns = [args[i + 1] for i, arg in enumerate(args) if arg == "--pattern"]
    for source in Path(os.environ["FAKE_GH_ASSETS"]).iterdir():
        if any(fnmatch.fnmatch(source.name, pattern) for pattern in patterns):
            shutil.copy(source, target / source.name)
elif args[0] == "api":
    sys.stdout.write(Path(os.environ["FAKE_GH_SHOWCASE_CHANGELOG"]).read_text(encoding="utf-8"))
"""

PRIVATE_CHANGELOG = CHANGELOG.replace("Packages for Windows", "PRIVATE-ONLY: a customer's name. Packages for Windows")
PACKAGES = ["keevah-1.0.1-linux.zip", "keevah-1.0.1-macos.zip", "keevah-1.0.1-windows.zip"]


class Runner:
    def __init__(self, root: Path):
        self.root, self.work = root, root / "work"
        (self.work / "packaging").mkdir(parents=True)
        shutil.copy(ROOT / "packaging" / "release_notes.py", self.work / "packaging" / "release_notes.py")
        (self.work / "CHANGELOG.md").write_text(PRIVATE_CHANGELOG, encoding="utf-8")
        (self.work / "pyproject.toml").write_text('[project]\nversion = "1.0.1"\n')
        # The private release's files, and the same files as the publish job has them.
        self.release_files = root / "release-files"
        (self.work / "assets").mkdir()
        self.release_files.mkdir()
        sums = []
        for name in PACKAGES:
            for folder in (self.release_files, self.work / "assets"):
                (folder / name).write_bytes(name.encode())
            sums.append(f"{hashlib.sha256(name.encode()).hexdigest()}  {name}\n")
        for folder in (self.release_files, self.work / "assets"):
            (folder / "SHA256SUMS.txt").write_text("".join(sums))
        (self.release_files / "keevah-1.0.1-internal-notes.txt").write_text("not for the public")
        self.showcase_changelog = root / "showcase-CHANGELOG.md"
        self.showcase_changelog.write_text(SHOWCASE_CHANGELOG, encoding="utf-8")
        bin_dir = root / "bin"
        bin_dir.mkdir()
        (bin_dir / "gh").write_text(f"#!{sys.executable}\n{FAKE_GH}")
        (bin_dir / "gh").chmod(0o755)
        self.log, self.output = root / "gh.log", root / "output.txt"
        (root / "runner-temp").mkdir()
        self.env = {
            "PATH": os.pathsep.join([str(bin_dir), str(Path(sys.executable).parent), os.environ["PATH"]]),
            "HOME": str(root), "GH_TOKEN": "token", "GITHUB_REPOSITORY": "b34tl86/Keevah-Core",
            "SHOWCASE_REPO": "b34tl86/Keevah", "TAG": "v1.0.1", "VERSION": "1.0.1", "PRERELEASE": "false",
            "GITHUB_OUTPUT": str(self.output), "GITHUB_STEP_SUMMARY": str(root / "summary.md"),
            "RUNNER_TEMP": str(root / "runner-temp"), "FAKE_GH_LOG": str(self.log), "FAKE_GH_ASSETS": str(self.release_files),
            "FAKE_GH_SHOWCASE_CHANGELOG": str(self.showcase_changelog), "FAKE_GH_RELEASES": "{}",
        }

    def run(self, job: str, step: str, **env: str):
        [script] = [s["run"] for s in _workflow()["jobs"][job]["steps"] if s.get("name") == step]
        assert "${{" not in script, "expressions go through env:, never into the script itself"
        return subprocess.run(["bash", "-e", "-c", script], cwd=self.work, env={**self.env, **env},
                              capture_output=True, text=True, timeout=60, check=False)

    @staticmethod
    def releases(private: dict | None = None, showcase: dict | None = None) -> str:
        """What exists already: {"draft": bool, "assets": [names]} for this repository and for the showcase."""
        found = {"b34tl86/Keevah-Core": private, "b34tl86/Keevah": showcase}
        return json.dumps({repo: state for repo, state in found.items() if state is not None})

    def calls(self, *kinds: str) -> list[list[str]]:
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        return [args for args in map(json.loads, lines) if not kinds or args[:2] in [k.split() for k in kinds]]

    def outputs(self) -> dict[str, str]:
        return dict(line.split("=", 1) for line in self.output.read_text().splitlines())


@pytest.fixture
def runner(tmp_path):
    if shutil.which("bash") is None or shutil.which("sha256sum") is None:
        pytest.skip("needs bash and sha256sum, as on the runner")
    return Runner(tmp_path)


PUBLISHED = {"draft": False, "assets": PACKAGES + ["SHA256SUMS.txt"]}
WRITES = ("release create", "release upload", "release edit", "release delete")


@pytest.mark.parametrize("tag, prerelease", [("v1.0.1", "false"), ("v1.1.0-rc.1", "true"),
                                             ("v1.0.1+build-5", "false"), ("v1.1.0-rc.1+build.5", "true")])
def test_a_tag_with_a_dash_before_any_build_metadata_is_a_prerelease(runner, tag, prerelease):
    (runner.work / "pyproject.toml").write_text(f'[project]\nversion = "{tag[1:]}"\n')
    done = runner.run("version", "Version from the tag, checked against pyproject.toml",
                      EVENT="push", REF_TYPE="tag", REF_NAME=tag, INPUT_TAG="")
    assert done.returncode == 0, done.stderr
    assert runner.outputs() | {"ref": ""} == {"version": tag[1:], "tag": tag, "publish": "true",
                                              "prerelease": prerelease, "ref": ""}


def test_a_branch_push_builds_only(runner):
    done = runner.run("version", "Version from the tag, checked against pyproject.toml",
                      EVENT="push", REF_TYPE="branch", REF_NAME="ci/v1.0.1-rc", INPUT_TAG="")
    assert done.returncode == 0, done.stderr
    assert runner.outputs()["publish"] == "false" and runner.outputs()["prerelease"] == "false"


def test_both_changelogs_are_checked_before_the_builds(runner):
    """A missing section must stop a tag run in its first minute, not after ~35 minutes of package builds."""
    version = {s.get("name"): s for s in _workflow()["jobs"]["version"]["steps"]}
    for step in ("Release notes in this repository's CHANGELOG", "Release notes in the showcase's CHANGELOG"):
        assert version[step]["if"] == "steps.pick.outputs.publish == 'true'"
        assert runner.run("version", step).returncode == 0
    for job in ("dashboard", "package"):
        assert "version" in _workflow()["jobs"][job]["needs"]

    (runner.work / "CHANGELOG.md").write_text(CHANGELOG.replace("## [1.0.1] - 2026-10-27", "## [1.0.2] - 2026-10-28"))
    missing = runner.run("version", "Release notes in this repository's CHANGELOG")
    assert missing.returncode != 0 and "## [1.0.1]" in missing.stderr
    runner.showcase_changelog.write_text(SHOWCASE_CHANGELOG.replace("[1.0.1]", "[1.0.2]"))
    missing = runner.run("version", "Release notes in the showcase's CHANGELOG")
    assert missing.returncode != 0 and "showcase" in missing.stderr


def test_without_the_showcase_token_the_early_showcase_check_only_says_so(runner):
    done = runner.run("version", "Release notes in the showcase's CHANGELOG", GH_TOKEN="")
    assert done.returncode == 0 and "SHOWCASE_TOKEN" in done.stdout
    assert runner.calls() == []


def test_a_new_release_here_gets_the_private_changelog_notes(runner):
    done = runner.run("publish", "Release in this repository")
    assert done.returncode == 0, done.stderr
    [create] = runner.calls("release create")
    assert "--prerelease" not in create
    assert sorted(a for a in create if a.startswith("assets/")) == sorted(f"assets/{n}" for n in PACKAGES + ["SHA256SUMS.txt"])
    assert (runner.work / create[create.index("--notes-file") + 1]).read_text().startswith("PRIVATE-ONLY")


def test_a_prerelease_is_never_marked_latest_here(runner):
    assert runner.run("publish", "Release in this repository", PRERELEASE="true").returncode == 0
    [create] = runner.calls("release create")
    assert "--prerelease" in create and "--latest=false" in create and "--latest" not in create


def test_a_draft_release_here_stops_the_publish(runner):
    """Left a draft, it would stay unpublished while the mirror made the showcase's release public."""
    done = runner.run("publish", "Release in this repository",
                      FAKE_GH_RELEASES=runner.releases(private={"draft": True, "assets": []}))
    assert done.returncode != 0 and "draft" in done.stdout + done.stderr
    assert runner.calls(*WRITES) == []


def test_published_packages_are_never_replaced(runner):
    """A run for a tag that is already published (say, to retry the mirror) must not swap in rebuilt files."""
    done = runner.run("publish", "Release in this repository", FAKE_GH_RELEASES=runner.releases(private=PUBLISHED))
    assert done.returncode != 0 and "A missed mirror" in done.stdout + done.stderr
    assert runner.calls(*WRITES) == []


def test_a_release_made_by_hand_keeps_its_notes_and_gets_the_packages(runner):
    done = runner.run("publish", "Release in this repository", PRERELEASE="true",
                      FAKE_GH_RELEASES=runner.releases(private={"draft": False, "assets": []}))
    assert done.returncode == 0, done.stderr
    [upload] = runner.calls("release upload")
    assert "--clobber" not in upload and len([a for a in upload if a.startswith("assets/")]) == 4
    assert runner.calls("release create") == []
    [edit] = runner.calls("release edit")
    assert "--prerelease" in edit and "--latest=false" in edit


def test_the_mirror_takes_the_showcase_section_and_stops_without_one(runner):
    done = runner.run("mirror", "Notes from the showcase's own CHANGELOG")
    assert done.returncode == 0, done.stderr
    assert (runner.work / "showcase-notes.md").read_text() == "Packages for Windows, macOS and Linux (Preview).\n"
    [api] = runner.calls("api repos/b34tl86/Keevah/contents/CHANGELOG.md")
    assert "application/vnd.github.raw" in " ".join(api)

    (runner.work / "showcase-notes.md").unlink()
    runner.showcase_changelog.write_text(SHOWCASE_CHANGELOG.replace("[1.0.1]", "[1.0.2]"))
    assert runner.run("mirror", "Notes from the showcase's own CHANGELOG").returncode != 0
    assert not (runner.work / "showcase-notes.md").exists()


def test_the_mirror_downloads_only_the_packages_and_checks_them(runner):
    shutil.rmtree(runner.work / "assets")
    done = runner.run("mirror", "The packages, from this repository's release, checked")
    assert done.returncode == 0, done.stderr
    assert sorted(p.name for p in (runner.work / "assets").iterdir()) == sorted(PACKAGES + ["SHA256SUMS.txt"])

    shutil.rmtree(runner.work / "assets")
    (runner.release_files / "keevah-1.0.1-macos.zip").write_bytes(b"not what was published")
    assert runner.run("mirror", "The packages, from this repository's release, checked").returncode != 0


@pytest.mark.parametrize("prerelease", ["false", "true"])
def test_the_showcase_release_has_the_checked_files_and_the_public_notes(runner, prerelease):
    (runner.work / "showcase-notes.md").write_text("Public notes.\n")
    done = runner.run("mirror", "Release in the showcase", PRERELEASE=prerelease)
    assert done.returncode == 0, done.stderr
    [create] = runner.calls("release create")
    assert create[create.index("--repo") + 1] == "b34tl86/Keevah"
    assert create[create.index("--title") + 1] == "Keevah 1.0.1"
    assert create[create.index("--notes-file") + 1] == "showcase-notes.md"
    assert sorted(a for a in create if a.startswith("assets/")) == sorted(f"assets/{n}" for n in PACKAGES + ["SHA256SUMS.txt"])
    if prerelease == "true":
        assert "--prerelease" in create and "--latest=false" in create and "--latest" not in create
    else:
        assert "--latest" in create and "--prerelease" not in create


def test_a_draft_showcase_release_stops_the_mirror(runner):
    (runner.work / "showcase-notes.md").write_text("Public notes.\n")
    done = runner.run("mirror", "Release in the showcase",
                      FAKE_GH_RELEASES=runner.releases(showcase={"draft": True, "assets": []}))
    assert done.returncode != 0 and "draft" in done.stdout + done.stderr
    assert runner.calls(*WRITES) == []


def test_tag_runs_keep_their_artifacts_for_a_week():
    """A failed package or publish job can then be re-run days later; ci/ builds keep theirs a day (storage)."""
    uploads = [step for job in _workflow()["jobs"].values() for step in job["steps"]
               if step.get("uses", "").startswith("actions/upload-artifact")]
    assert len(uploads) == 2
    for step in uploads:
        assert step["with"]["retention-days"] == "${{ needs.version.outputs.publish == 'true' && 7 || 1 }}"


def test_runs_on_master_and_release_runs_are_never_cancelled():
    yaml = pytest.importorskip("yaml")
    ci = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    assert ci["concurrency"]["cancel-in-progress"] == "${{ github.ref != 'refs/heads/master' }}"
    release = _workflow()["concurrency"]["cancel-in-progress"]
    assert release == "${{ github.event_name == 'push' && startsWith(github.ref, 'refs/heads/ci/') }}"


# ------------------------------------------------------------------ third-party notices


def _package(root: Path, path: str, license_text: str | None, **manifest) -> None:
    folder = root / path
    folder.mkdir(parents=True)
    (folder / "package.json").write_text(json.dumps(manifest))
    if license_text is not None:
        (folder / "LICENSE").write_text(license_text)


def test_npm_notices_cover_production_packages_only(tmp_path):
    modules = tmp_path / "node_modules"
    _package(tmp_path, "node_modules/react", "MIT Licence text for react", name="react", version="19.3.1",
             license="MIT")
    _package(tmp_path, "node_modules/react/node_modules/scheduler", "scheduler licence text", name="scheduler",
             version="0.27.0", license="MIT")
    _package(tmp_path, "node_modules/vitest", "vitest licence text", name="vitest", version="5.0.5", license="MIT")
    _package(tmp_path, "node_modules/@fontsource/fira-sans", None, name="@fontsource/fira-sans", version="5.2.7",
             license="OFL-1.1")
    lock = {"lockfileVersion": 3, "packages": {
        "": {"name": "keevah-dashboard"},
        "node_modules/react": {"version": "19.3.1", "license": "MIT"},
        "node_modules/react/node_modules/scheduler": {"version": "0.27.0", "license": "MIT"},
        "node_modules/vitest": {"version": "5.0.5", "dev": True, "license": "MIT"},
        "node_modules/@fontsource/fira-sans": {"version": "5.2.7", "license": "OFL-1.1"},
    }}
    (tmp_path / "package-lock.json").write_text(json.dumps(lock))

    text = notices.npm_notices(tmp_path / "package-lock.json", modules)
    assert "react 19.3.1 (MIT)" in text and "MIT Licence text for react" in text
    assert "scheduler 0.27.0 (MIT)" in text and "scheduler licence text" in text
    assert "@fontsource/fira-sans 5.2.7 (OFL-1.1)" in text
    assert "vitest" not in text


def test_python_notices_cover_the_installed_packages_with_their_licence_texts():
    text = notices.python_notices()
    assert "Python " in text and "PYTHON SOFTWARE FOUNDATION LICENSE" in text.upper()
    assert "\nfastapi " in text
    assert "\nstarlette " in text
    fastapi_part = text.split("\nfastapi ", 1)[1].split("\n" + notices.RULE, 1)[0]
    assert "Permission is hereby granted" in fastapi_part  # its MIT licence text, not just the name


def test_python_notices_list_what_a_package_compiled_in_from_its_sbom():
    """pyrage is Rust compiled into one file: the crates inside it are listed from the SBOM in its wheel."""
    text = notices.python_notices()
    pyrage_part = text.split("\npyrage ", 1)[1].split("\n" + notices.RULE, 1)[0]
    assert "licence not stated" not in pyrage_part.split("\n", 1)[0]
    assert "Compiled into it (from its SBOM):" in pyrage_part
    assert "\n  age " in pyrage_part  # the age crate itself


def test_notices_name_the_report_fonts_and_their_licence():
    text = notices.font_notices()
    assert "Noto Sans Arabic" in text and "SIL OPEN FONT LICENSE Version 1.1" in text
