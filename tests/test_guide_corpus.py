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
    # A ### section carries its ## heading in its path; a #### heading stays inside its ### section.
    staff = by_anchor["admin-staff"]
    assert staff.path == ("Where things live in the dashboard", "Staff")
    assert "Up to 200 people" in staff.text
    booking = by_anchor["admin-appointment-booking"]
    assert "Settings → Calendar apps" in booking.text and "Let Keevah book appointments on calls" in booking.text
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
    assert "## not a heading" in sections[2].text and "#### Detail" in sections[2].text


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
    (tmp_path / "docs" / "using-keevah.md").write_text("# Using\n\n## Only in the bundle\n\nBundled text.\n",
                                                     encoding="utf-8")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert guide_corpus.base_dir() == tmp_path
    section = guide_corpus.get("using-only-in-the-bundle")
    assert section is not None and section.text == "Bundled text."


def test_from_source_the_base_is_the_project_folder(monkeypatch):
    monkeypatch.delattr(sys, "frozen", raising=False)
    assert guide_corpus.base_dir() == ROOT


def test_the_package_carries_the_manuals_and_the_features():
    spec = (ROOT / "packaging" / "keevah.spec").read_text(encoding="utf-8")
    for source, target in (('"docs" / "admin-and-settings.md"', '"docs"'), ('"docs" / "using-keevah.md"', '"docs"'),
                           ('"backend" / "guide"', '"backend/guide"')):
        assert f"{source}), {target})" in spec, source
