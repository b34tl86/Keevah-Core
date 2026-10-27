"""Release notes for .github/workflows/release.yml.

    python packaging/release_notes.py section CHANGELOG.md 1.0.1 --out notes.md
        the version's section of CHANGELOG.md, for a release that doesn't exist yet
    python packaging/release_notes.py showcase notes.md --out showcase.md
        the same notes for the public showcase, b34tl86/Keevah: links to the private CHANGELOG go to the
        showcase's own, and any other link into the private repository is reported (it would be a 404 there)
"""
import argparse
import re
import sys
from pathlib import Path

PUBLIC_CHANGELOG = "https://github.com/b34tl86/Keevah/blob/main/CHANGELOG.md"
_PRIVATE_CHANGELOG = re.compile(r"https://github\.com/b34tl86/Keevah-Core/blob/[^/\s)\]#]+/CHANGELOG\.md")
_PRIVATE_LINK = re.compile(r"https://github\.com/b34tl86/Keevah-Core/[^\s)\]>\"']*")


class NotesError(Exception):
    pass


def section(changelog: str, version: str) -> str:
    """The text under `## [version]`, up to the next `## [` heading."""
    found = re.search(rf"^## \[{re.escape(version)}\][^\n]*$", changelog, re.MULTILINE)
    if found is None:
        raise NotesError(f"CHANGELOG.md has no '## [{version}]' section; move the Unreleased notes into one")
    rest = changelog[found.end():]
    following = re.search(r"^## \[", rest, re.MULTILINE)
    body = (rest[:following.start()] if following else rest).strip()
    if not body:
        raise NotesError(f"CHANGELOG.md's '## [{version}]' section is empty")
    return body


def for_showcase(notes: str) -> tuple[str, list[str]]:
    """The notes with private CHANGELOG links made public, and the private links that are left."""
    public = _PRIVATE_CHANGELOG.sub(PUBLIC_CHANGELOG, notes)
    return public, [link.rstrip(".,;:") for link in _PRIVATE_LINK.findall(public)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    pick = commands.add_parser("section")
    pick.add_argument("changelog", type=Path)
    pick.add_argument("version")
    pick.add_argument("--out", type=Path, required=True)
    showcase = commands.add_parser("showcase")
    showcase.add_argument("notes", type=Path)
    showcase.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        if args.command == "section":
            text = section(args.changelog.read_text(encoding="utf-8"), args.version)
        else:
            text, leftover = for_showcase(args.notes.read_text(encoding="utf-8"))
            for link in leftover:
                print(f"::warning::The showcase notes link into the private repository: {link}")
    except NotesError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
