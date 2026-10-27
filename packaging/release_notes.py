"""Release notes for .github/workflows/release.yml.

    python packaging/release_notes.py section CHANGELOG.md 1.0.1 --out notes.md
        this repository's release: the version's section of CHANGELOG.md (private; it may name customers)
    python packaging/release_notes.py showcase showcase-CHANGELOG.md 1.0.1 --out notes.md
        the public showcase's release: the version's section of the showcase's OWN CHANGELOG.md, fetched from
        b34tl86/Keevah. The private CHANGELOG and the private release's notes are never used for it.

Either one fails, and writes nothing, when the section is missing; the showcase's notes also fail if they link into
the private repository.
"""
import argparse
import re
import sys
from pathlib import Path

SHOWCASE_REPO = "b34tl86/Keevah"
_PRIVATE_LINK = re.compile(r"https://github\.com/b34tl86/Keevah-Core\b[^\s)\]>\"']*")


class NotesError(Exception):
    pass


def section(changelog: str, version: str, source: str = "CHANGELOG.md",
            fix: str = "move the Unreleased notes into one") -> str:
    """The text under `## [version]`, up to the next `## [` heading."""
    found = re.search(rf"^## \[{re.escape(version)}\][^\n]*$", changelog, re.MULTILINE)
    if found is None:
        raise NotesError(f"{source} has no '## [{version}]' section; {fix}")
    rest = changelog[found.end():]
    following = re.search(r"^## \[", rest, re.MULTILINE)
    body = (rest[:following.start()] if following else rest).strip()
    if not body:
        raise NotesError(f"{source}'s '## [{version}]' section is empty")
    return body


def showcase_section(changelog: str, version: str) -> str:
    """The showcase release's notes, from the showcase's own CHANGELOG.md, which is written for the public."""
    body = section(changelog, version, source=f"The showcase's CHANGELOG.md ({SHOWCASE_REPO})",
                   fix="add the version's public notes to it there, then run the mirror again")
    if private := [link.rstrip(".,;:") for link in _PRIVATE_LINK.findall(body)]:
        raise NotesError(f"The showcase's '## [{version}]' section links into the private repository: "
                         + ", ".join(private))
    return body


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("section", "showcase"):
        command = commands.add_parser(name)
        command.add_argument("changelog", type=Path)
        command.add_argument("version")
        command.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    pick = section if args.command == "section" else showcase_section
    try:
        text = pick(args.changelog.read_text(encoding="utf-8"), args.version)
    except NotesError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        return 1
    args.out.write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
