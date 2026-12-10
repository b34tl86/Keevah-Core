"""The guide's manuals, split into sections (#62): what the help chat answers from and the reading view shows."""
import shutil
import sys
from pathlib import Path

import pytest

from backend.services import guide_corpus

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _fresh_cache():
    guide_corpus.load.cache_clear()
    yield
    guide_corpus.load.cache_clear()


def test_sections_split_on_headings_with_unique_anchors():
    sections = guide_corpus.load()
    anchors = [s.anchor for s in sections]
    assert len(anchors) == len(set(anchors))
    for s in sections:
        assert s.anchor.startswith(f"{s.manual}-")
        assert all(c.isalnum() or c == "-" for c in s.anchor) and s.anchor == s.anchor.lower()
        assert s.path[-1] == s.title and 1 <= len(s.path) <= 2
    by_anchor = {s.anchor: s for s in sections}
    # A ### section carries its ## heading in its path.
    staff = by_anchor["admin-staff"]
    assert staff.path == ("Where things live in the dashboard", "Staff")
    assert "Up to 200 people" in staff.text
    # Issue numbers and section numbers are not part of a title.
    assert by_anchor["admin-sending-a-live-call-to-the-fallback"].title == "Sending a live call to the fallback"
    assert by_anchor["admin-what-the-app-is"].path == ("What the app is",)
    # Neither the heading itself nor the next section's text is in a section's text.
    assert "### " not in staff.text and "## " not in staff.text
    assert "Find, filter and sort" not in staff.text


def test_split_handles_duplicate_titles_empty_sections_and_code(tmp_path):
    text = ("# A manual\n\nWhat it is.\n\n## Calls\n\n### Find\n\nFind calls.\n\n## Messages\n\n### Find\n\n"
            "Find messages.\n\n```\n## not a heading\n```\n\n#### Detail\n\nMore.\n")
    sections = guide_corpus.split("using", text)
    assert [(s.anchor, s.path) for s in sections] == [
        ("using-a-manual", ("A manual",)),
        ("using-find", ("Calls", "Find")),
        ("using-find-2", ("Messages", "Find")),
    ]
    assert "## not a heading" in sections[2].text and "#### Detail" in sections[2].text  # #### stays inside


def test_tilde_and_longer_fences_keep_their_headings_as_text():
    text = ("# Manual\n\nIntro.\n\n## One\n\n~~~\n## tilde code\n```\n## still tilde code\n~~~\n\n"
            "````markdown\n```\n## inside a longer fence\n```\n## still inside\n```` not a close\n````\n\n"
            "  ~~~~\n## indented fence\n~~~\n## shorter close does not count\n~~~~\n\n## Two\n\nText.\n")
    sections = guide_corpus.split("using", text)
    assert [s.title for s in sections] == ["Manual", "One", "Two"]
    one = sections[1].text
    for line in ("## tilde code", "## still tilde code", "## inside a longer fence", "## still inside",
                 "## indented fence", "## shorter close does not count"):
        assert line in one


def test_a_fence_left_open_is_refused():
    """An unclosed fence would swallow every heading after it, so the rest of the manual would vanish into one section."""
    with pytest.raises(ValueError, match="fence"):
        guide_corpus.split("using", "# Manual\n\n## One\n\n```\ncode\n\n## Two\n\nText.\n")
    with pytest.raises(ValueError, match="fence"):
        guide_corpus.split("using", "# Manual\n\n## One\n\n````\n```\n````` with words after it\n```\n")


def test_text_before_the_first_heading_is_refused():
    with pytest.raises(ValueError, match="before the first heading"):
        guide_corpus.split("using", "Stray words.\n\n# Manual\n\n## One\n\nText.\n")
    # Blank lines first are fine.
    assert [s.title for s in guide_corpus.split("using", "\n\n# Manual\n\n## One\n\nText.\n")] == ["One"]


@pytest.mark.parametrize(("heading", "title"), [
    ("3. Where things live in the dashboard", "Where things live in the dashboard"),
    ("3.1. A sub-section", "A sub-section"),
    ("24 hours of calls", "24 hours of calls"),
    ("2026 in review", "2026 in review"),
    ("Sending a live call to the fallback (issue #16)", "Sending a live call to the fallback"),
    ("Find, filter and sort long lists (#52, #53)", "Find, filter and sort long lists"),
    ("Roles (issues #1, #2)", "Roles"),
    ("Imports (#7 and #8)", "Imports"),
    ("Second round (2026-10-24)", "Second round (2026-10-24)"),
    ("Messages (`calls.mark_returned`)", "Messages (calls.mark_returned)"),
    ("**Bold** words and *more*", "Bold words and more"),
])
def test_clean_title(heading, title):
    assert guide_corpus.clean_title(heading) == title


def test_apostrophes_leave_no_gap_in_an_anchor():
    text = "# Manual\n\n## What the list can't do\n\nA.\n\n## What it won’t do\n\nB.\n"
    assert [s.anchor for s in guide_corpus.split("using", text)] == [
        "using-what-the-list-cant-do", "using-what-it-wont-do"]


def test_source_links_keep_working():
    """Anchors come from the headings: the help chat's source links and the reading view's addresses use them. Renaming
    one of these headings breaks links people already have, so it must be a choice, made here as well."""
    pinned = {
        "admin-staff": "Staff",
        "admin-appointment-booking": "Appointment booking",
        "admin-settings-calendar-apps": "Settings → Calendar apps",
        "admin-settings-branding": "Settings → Branding",
        "admin-settings-appointments": "Settings → Appointments",
        "admin-appointments-on-a-call": "Appointments on a call",
        "using-using-keevah-day-to-day": "Using Keevah day to day",
        "using-returning-a-message": "Returning a message",
        "using-what-the-list-cant-do": "What the list can't do",
        "using-block-or-allow-a-number-yourself": "Block or allow a number yourself",
    }
    for anchor, title in pinned.items():
        section = guide_corpus.get(anchor)
        assert section is not None and section.title == title, anchor


def test_each_topic_is_its_own_section():
    """Branding sat under a #### heading inside Appointment booking; it is a section of its own now."""
    booking = guide_corpus.get("admin-appointment-booking").text
    branding = guide_corpus.get("admin-settings-branding").text
    assert "Typeface" in branding and "Typeface" not in booking
    assert "Google Cloud console" in guide_corpus.get("admin-settings-calendar-apps").text
    assert "Let Keevah book appointments on calls" in guide_corpus.get("admin-settings-appointments").text
    assert "Google Cloud console" not in booking and "Connect a calendar" not in booking


def test_every_section_has_text_and_a_title():
    for s in guide_corpus.load():
        assert s.title.strip() and s.text.strip(), s.anchor
        assert s.title == s.title.strip() and "(issue #" not in s.title and "`" not in s.title


def test_both_manuals_are_loaded():
    sections = guide_corpus.load()
    manuals = {s.manual for s in sections}
    assert manuals == {"admin", "using"}
    assert len(sections) > 10
    using = [s.title for s in sections if s.manual == "using"]
    for title in ("Answering and returning messages", "Reading the call logs", "Taking over a live call",
                  "Appointments", "Reports", "Finding someone in the staff directory",
                  "Emailing a call to a colleague", "Blocking a number", "Your account"):
        assert any(s.manual == "using" and s.path[0] == title for s in sections), title
    assert using.index("Answering and returning messages") < using.index("Your account")  # manual order


def test_get_and_index():
    first = guide_corpus.load()[0]
    assert guide_corpus.get(first.anchor) == first
    index = guide_corpus.index()
    assert [row["anchor"] for row in index] == [s.anchor for s in guide_corpus.load()]
    assert index[0] == {"anchor": first.anchor, "title": first.title, "manual": first.manual,
                        "path": list(first.path)}


def test_get_unknown_anchor_is_none():
    assert guide_corpus.get("admin-no-such-section") is None
    assert guide_corpus.get("") is None


def test_load_is_cached():
    assert guide_corpus.load() is guide_corpus.load()


def test_frozen_layout_finds_the_manuals(tmp_path, monkeypatch):
    """In the package the manuals are in the bundle (sys._MEIPASS), as packaging/keevah.spec puts them."""
    for name in ("admin-and-settings.md", "using-keevah.md"):
        (tmp_path / "docs").mkdir(exist_ok=True)
        shutil.copy(ROOT / "docs" / name, tmp_path / "docs" / name)
    # Saved by an editor that writes a byte-order mark: the title is still a heading.
    (tmp_path / "docs" / "using-keevah.md").write_text(
        "# Using\n\nWhat it is.\n\n## Only in the bundle\n\nBundled text.\n", encoding="utf-8-sig")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert guide_corpus.base_dir() == tmp_path
    section = guide_corpus.get("using-only-in-the-bundle")
    assert section is not None and section.text == "Bundled text."
    preface = guide_corpus.get("using-using")
    assert preface is not None and preface.title == "Using" and preface.text == "What it is."


def test_from_source_the_base_is_the_project_folder(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert guide_corpus.base_dir() == ROOT


def test_the_package_carries_the_manuals_and_the_features():
    spec = (ROOT / "packaging" / "keevah.spec").read_text(encoding="utf-8")
    for source, target in (('"docs" / "admin-and-settings.md"', '"docs"'), ('"docs" / "using-keevah.md"', '"docs"'),
                           ('"backend" / "guide"', '"backend/guide"')):
        assert f"{source}), {target})" in spec, source
