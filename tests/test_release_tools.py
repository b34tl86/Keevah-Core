"""The release workflow's helpers: packaging/release_notes.py and packaging/third_party_notices.py."""
import importlib.util
import json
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
