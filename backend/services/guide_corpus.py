"""The guide's two manuals, split into sections (#62): what the help chat answers from, and what the reading view
shows at /about/guide/<anchor>.

docs/admin-and-settings.md is for administrators, docs/using-keevah.md for receptionists and staff. Each starts with
its `#` title and is split at its `##` and `###` headings. A `####` heading stays inside its section, so a topic of its
own needs a `###`. A heading inside a fenced block (``` or ~~~, closed only by a fence of the same character at least
as long; one never closed is refused) is text. The text between the `#` title and the first `##` is a section of its
own, titled with the manual's title; text before the `#` title is refused. A heading with no text of its own before
the next one is not a section, but it is still in its children's path.

A section's title is its heading without a leading number ("3. ", "3.1. "), an issue reference ("(issue #16)",
"(#52, #53)", "(#7 and #8)") or Markdown marks (backticks, asterisks).

Anchors come from the titles: the manual's name and the title as a slug ("admin-staff"; apostrophes dropped, so
"can't" is "cant"), with "-2", "-3" for a title used again. The help chat's source links and the reading view's
addresses use them, so renaming a heading changes its anchor and breaks the links people already have:
tests/test_guide_corpus.py pins the ones that matter.

In the package the manuals are in the bundle (packaging/keevah.spec puts them under docs/), so they are read from
sys._MEIPASS there, as the launcher finds the dashboard; from source, from the project folder.
"""
from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Literal

# The project folder, found as backend/config.py and system_status find it (not imported from config, so reading the
# manuals never needs the app's settings: the evaluation script and the self-check can load them on their own).
PROJECT_DIR = Path(__file__).resolve().parents[2]

Manual = Literal["admin", "using"]
MANUALS: tuple[tuple[Manual, str], ...] = (
    ("admin", "docs/admin-and-settings.md"),
    ("using", "docs/using-keevah.md"),
)
FEATURES = "backend/guide/features.json"

_HEADING = re.compile(r"^(#{1,3})\s+(.+?)(?:\s+#+)?\s*$")  # "## Title ##" closes with hashes after a space
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_NUMBER = re.compile(r"^\d+(?:\.\d+)*\.\s+")  # "3. ", "3.1. "; not "24 hours"
_ISSUES = re.compile(r"\s*\((?:issues?\s+)?#\d+(?:\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)#\d+)*\)", re.IGNORECASE)
_MARKS = re.compile(r"`|\*+")


@dataclass(frozen=True)
class Section:
    manual: Manual
    title: str
    path: tuple[str, ...]  # the heading trail: ("Where things live in the dashboard", "Staff")
    anchor: str  # unique across both manuals
    text: str  # the section's Markdown, without its heading


def base_dir() -> Path:
    """The folder that holds docs/ and backend/guide/: the bundle when packaged, the project folder otherwise."""
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS)
    return PROJECT_DIR


def clean_title(heading: str) -> str:
    title = _ISSUES.sub("", _NUMBER.sub("", heading.strip()))
    return _MARKS.sub("", title).strip()


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’]", "", title.lower())).strip("-") or "section"


def split(manual: Manual, markdown: str, taken: set[str] | None = None) -> list[Section]:
    """One manual's sections, in order. `taken` holds the anchors already used (by the other manual), and gets these.
    Raises ValueError for text before the first heading (it would belong to no section) and for a fence never closed
    (it would swallow every heading after it)."""
    taken = set() if taken is None else taken
    sections: list[Section] = []
    path: tuple[str, ...] = ()
    chapter: str | None = None  # the ## heading above
    lines: list[str] = []
    fence: str | None = None  # the open fence's marks: "```", "~~~~"

    def close() -> None:
        text = "\n".join(lines).strip()
        if text and not path:
            raise ValueError(f"The {manual} manual has text before the first heading: {text[:60]!r}")
        if text:
            base = f"{manual}-{_slug(path[-1])}"
            anchor, n = base, 2
            while anchor in taken:
                anchor, n = f"{base}-{n}", n + 1
            taken.add(anchor)
            sections.append(Section(manual, path[-1], path, anchor, text))
        lines.clear()

    for line in markdown.splitlines():
        marks = _FENCE.match(line)
        if fence is not None:
            # Closed only by the same character, at least as many, and nothing after it.
            if marks and marks.group(1)[0] == fence[0] and len(marks.group(1)) >= len(fence) and not marks.group(2).strip():
                fence = None
            lines.append(line)
            continue
        if marks and not (marks.group(1)[0] == "`" and "`" in marks.group(2)):  # a backtick fence's info has none
            fence = marks.group(1)
            lines.append(line)
            continue
        match = _HEADING.match(line)
        if match is None:
            lines.append(line)
            continue
        close()
        level, title = len(match.group(1)), clean_title(match.group(2))
        if level < 3:
            chapter = title if level == 2 else None
            path = (title,)
        else:
            path = (chapter, title) if chapter else (title,)
    if fence is not None:
        raise ValueError(f"The {manual} manual has a {fence} fence that is never closed")
    close()
    return sections


@lru_cache(maxsize=1)
def load() -> tuple[Section, ...]:
    """Both manuals' sections, the administrators' manual first. Read once; a byte-order mark is allowed."""
    base, taken, sections = base_dir(), set(), []
    for manual, relative in MANUALS:
        sections += split(manual, (base / relative).read_text(encoding="utf-8-sig"), taken)
    return tuple(sections)


def get(anchor: str) -> Section | None:
    return next((s for s in load() if s.anchor == anchor), None)


def index() -> list[dict]:
    """Every section's anchor, title, manual and path, in manual order (for the reading view's contents)."""
    return [{"anchor": s.anchor, "title": s.title, "manual": s.manual, "path": list(s.path)} for s in load()]
