"""Checks that a release package holds no source maps, debug symbols or development files.

    python packaging/check_release_artifact.py build/keevah-1.15.0-linux.zip [more.zip | a folder ...]

Fails (exit 1, listing each problem) when a package or folder holds:
- a source map (*.map), or a script or stylesheet that points to one (sourceMappingURL);
- Windows debug symbols (*.pdb);
- a __pycache__ folder, a .env file, a .git folder or node_modules: development files, never needed to run Keevah.

The release workflow runs it on the built dashboard and on every package before it is uploaded. Standard library only.
"""
import argparse
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

WEB_FILES = {".js", ".mjs", ".cjs", ".css", ".html", ".htm"}
MARKER = b"sourceMappingURL"
DEV_FOLDERS = {"__pycache__": "a Python cache folder", ".git": "a git folder", "node_modules": "node_modules"}


def _problems(name: str, read) -> Iterator[str]:
    """What is wrong with one file, given its path inside the package (with /) and a way to read it."""
    path = PurePosixPath(name)
    for part in path.parts[:-1]:
        if part in DEV_FOLDERS:
            yield f"{name}: {DEV_FOLDERS[part]}"
            return
    suffix = path.suffix.lower()
    if suffix == ".map":
        yield f"{name}: a source map"
    elif suffix == ".pdb":
        yield f"{name}: debug symbols"
    elif path.name == ".env":
        yield f"{name}: a .env file"
    elif suffix in WEB_FILES and MARKER in read():
        yield f"{name}: points to a source map (sourceMappingURL)"


def check_zip(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return [problem for info in archive.infolist() if not info.is_dir()
                for problem in _problems(info.filename, lambda info=info: archive.read(info))]


def check_folder(path: Path) -> list[str]:
    return [problem for file in sorted(path.rglob("*")) if file.is_file()
            for problem in _problems(file.relative_to(path).as_posix(), file.read_bytes)]


def check(path: Path) -> list[str]:
    if path.is_dir():
        return check_folder(path)
    if zipfile.is_zipfile(path):
        return check_zip(path)
    raise ValueError(f"{path} is neither a folder nor a zip file")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("paths", nargs="+", type=Path, help="zip files or folders to check")
    args = parser.parse_args(argv)
    failed = False
    for path in args.paths:
        try:
            problems = check(path)
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            print(f"::error::{path}: {exc}", file=sys.stderr)
            failed = True
            continue
        if problems:
            failed = True
            print(f"::error::{path} holds files a release must not ship:", file=sys.stderr)
            for problem in problems:
                print(f"  {problem}", file=sys.stderr)
        else:
            print(f"{path}: no source maps, debug symbols or development files")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
