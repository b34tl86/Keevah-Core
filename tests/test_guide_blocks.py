"""A manual section as blocks for the reading view (#62): what the dashboard renders as elements, never as HTML."""
import pytest

from backend.services import guide_corpus
from backend.services.guide_blocks import inlines, parse


def test_paragraphs_join_their_lines_and_blank_lines_split_them():
    assert parse("One line\nand the next.\n\nA second paragraph.") == [
        {"type": "paragraph", "inlines": [{"text": "One line and the next."}]},
        {"type": "paragraph", "inlines": [{"text": "A second paragraph."}]},
    ]


def test_bold_code_and_emphasis():
    assert inlines("Press **Save** or `settings.view`, *then* wait.") == [
        {"text": "Press "}, {"text": "Save", "bold": True}, {"text": " or "},
        {"text": "settings.view", "code": True}, {"text": ", then wait."},
    ]
    assert inlines("**Open `Settings` now**") == [
        {"text": "Open ", "bold": True}, {"text": "Settings", "bold": True, "code": True},
        {"text": " now", "bold": True}]


def test_marks_that_dont_close_and_escapes_are_text():
    assert inlines("a ** b and `c and 2 * 3 * 4") == [{"text": "a ** b and `c and 2 * 3 * 4"}]
    assert inlines(r"\*not emphasis\* and \`x\`") == [{"text": "*not emphasis* and `x`"}]
    assert inlines("`a ** b`") == [{"text": "a ** b", "code": True}]
    assert inlines("snake_case_name stays") == [{"text": "snake_case_name stays"}]


def test_links_keep_only_dashboard_and_https_addresses():
    assert inlines("See [Branding](/settings/branding) and [Google](https://console.cloud.google.com/).") == [
        {"text": "See "}, {"text": "Branding", "href": "/settings/branding"}, {"text": " and "},
        {"text": "Google", "href": "https://console.cloud.google.com/"}, {"text": "."}]
    assert inlines("[**Bold** link](/x)") == [{"text": "Bold", "bold": True, "href": "/x"},
                                             {"text": " link", "href": "/x"}]


@pytest.mark.parametrize("href", ["javascript:alert(1)", "JavaScript:alert(1)", "http://example.com", "//evil.example",
                                  "/\\evil.example", "mailto:a@b.c", "data:text/html,<b>x</b>", "settings/branding",
                                  "https://", "https://evil.example/\" onmouseover=x", " /x"])
def test_any_other_link_is_its_words_alone(href):
    assert inlines(f"Go [here]({href}) now") in ([{"text": "Go here now"}], [{"text": f"Go [here]({href}) now"}])
    assert not any("href" in i for i in inlines(f"Go [here]({href}) now"))


def test_raw_html_is_text_never_markup():
    html = 'Press <img src=x onerror="alert(1)"> and <script>alert(2)</script> <a href="javascript:x">y</a>'
    assert parse(html) == [{"type": "paragraph", "inlines": [{"text": html}]}]
    assert parse("<!-- a comment -->") == [{"type": "paragraph", "inlines": [{"text": "<!-- a comment -->"}]}]


def test_headings_inside_a_section():
    assert parse("#### Before you start\nText.") == [
        {"type": "heading", "level": 4, "text": "Before you start"},
        {"type": "paragraph", "inlines": [{"text": "Text."}]}]
    assert parse("##### The **bold** one ##") == [{"type": "heading", "level": 5, "text": "The bold one"}]
    assert parse("#hashtag")[0]["type"] == "paragraph"


def test_a_numbered_list_with_bullets_under_a_step_keeps_its_numbers():
    text = ("1. Open the call in **Call logs**.\n"
            "2. Under **Include**, tick what to send:\n"
            "   - **Summary**: what the call was about.\n"
            "   - **Transcript**: everything\n"
            "     said on the call.\n"
            "3. Press **Send email**. It goes to **Staff\n"
            "   directory** people too.\n")
    assert parse(text) == [
        {"type": "list", "ordered": True, "start": 1, "depth": 0, "items": [
            [{"text": "Open the call in "}, {"text": "Call logs", "bold": True}, {"text": "."}],
            [{"text": "Under "}, {"text": "Include", "bold": True}, {"text": ", tick what to send:"}]]},
        {"type": "list", "ordered": False, "depth": 1, "items": [
            [{"text": "Summary", "bold": True}, {"text": ": what the call was about."}],
            [{"text": "Transcript", "bold": True}, {"text": ": everything said on the call."}]]},
        {"type": "list", "ordered": True, "start": 3, "depth": 0, "items": [
            [{"text": "Press "}, {"text": "Send email", "bold": True}, {"text": ". It goes to "},
             {"text": "Staff directory", "bold": True}, {"text": " people too."}]]},
    ]


def test_a_list_with_blank_lines_between_items_is_one_list_and_a_paragraph_after_it_is_not_in_it():
    assert parse("- one\n\n- two\n\n  more of two\n\nAfter.") == [
        {"type": "list", "ordered": False, "depth": 0, "items": [[{"text": "one"}], [{"text": "two more of two"}]]},
        {"type": "paragraph", "inlines": [{"text": "After."}]}]


def test_a_paragraph_is_interrupted_by_a_bullet_but_not_by_a_number_other_than_one():
    assert [b["type"] for b in parse("Text\n- item")] == ["paragraph", "list"]
    assert parse("Paid in\n2024. Then more.") == [
        {"type": "paragraph", "inlines": [{"text": "Paid in 2024. Then more."}]}]


def test_tables_with_inlines_in_cells():
    text = ("Before.\n\n| Role | What it **includes** |\n|---|:--|\n| Owner | `everything` |\n| Staff | a \\| b |\n"
            "| Short |\n")
    assert parse(text) == [
        {"type": "paragraph", "inlines": [{"text": "Before."}]},
        {"type": "table",
         "header": [[{"text": "Role"}], [{"text": "What it "}, {"text": "includes", "bold": True}]],
         "rows": [[[{"text": "Owner"}], [{"text": "everything", "code": True}]],
                  [[{"text": "Staff"}], [{"text": "a | b"}]],
                  [[{"text": "Short"}], []]]},
    ]


def test_fenced_code_is_kept_as_it_is():
    assert parse("```sh\nrm -rf <dir> **x**\n\n# not a heading\n```\nAfter.") == [
        {"type": "code", "text": "rm -rf <dir> **x**\n\n# not a heading"},
        {"type": "paragraph", "inlines": [{"text": "After."}]}]


def test_every_section_of_both_manuals_parses_into_blocks_with_safe_links_only():
    for section in guide_corpus.load():
        blocks = parse(section.text)
        assert blocks, section.anchor
        for block in blocks:
            assert block["type"] in {"heading", "paragraph", "list", "table", "code"}, section.anchor
            runs = ([block.get("inlines", [])] + block.get("items", []) + block.get("header", [])
                    + [cell for row in block.get("rows", []) for cell in row])
            for run in runs:
                for inline in run:
                    assert inline["text"], (section.anchor, block)
                    href = inline.get("href")
                    assert href is None or href.startswith("https://") or (href.startswith("/")
                                                                          and href[1:2] not in ("/", "\\"))


def test_the_words_of_a_real_section_survive():
    section = guide_corpus.get("using-send-a-call")
    blocks = parse(section.text)
    words = " ".join("".join(i["text"] for i in item) for b in blocks for item in b.get("items", []))
    assert "Press Email to a member. The dialog Email this call to a member opens." in words
    assert [b["type"] for b in blocks] == ["list", "list", "list"]
    assert [b.get("start") for b in blocks] == [1, None, 5]
