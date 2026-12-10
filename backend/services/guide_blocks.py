"""A manual section's Markdown as blocks for the reading view (#62), which the dashboard renders as elements, never as
HTML. No Markdown library: only what the manuals use is understood, and anything else stays text.

Blocks: {"type": "heading", "level", "text"} for a heading inside a section (#### and below: ## and ### start sections
of their own); {"type": "paragraph", "inlines"}; {"type": "list", "ordered", "depth", "items", "start"} where each item
is a list of inlines, "start" (ordered lists only) is the first item's number as written and "depth" is 0 for a list,
1 for one under an item of it, and so on; {"type": "table", "header", "rows"}, each cell a list of inlines;
{"type": "code", "text"} for a fenced block, kept as it is.

A list under an item is a block of its own, right after the item it belongs to, and the outer list carries on in
another block whose "start" keeps the numbering: "1. 2. (bullets under 2) 3." is a list starting at 1, a list at depth
1, and a list starting at 3. So the steps keep the manual's numbers.

Inlines: {"text"} with "bold": true, "code": true or "href" only when they apply. *Emphasis* is plain text. A link
keeps its address only when it is a page of the dashboard ("/settings/staff"; never "//elsewhere" or "/\\elsewhere",
which browsers read as another site) or an https:// address; "javascript:", "http:", "mailto:" and the rest are the
link's words alone. Raw HTML is text: "<img onerror=…>" reaches the page as those characters, never as markup.
"""
from __future__ import annotations

import re

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_ITEM = re.compile(r"^( *)([-*+]|\d{1,9}[.)])[ \t]+(\S.*)$")
_TABLE_RULE = re.compile(r"^ *\|? *:?-+:? *(?:\| *:?-+:? *)*\|? *$")
_PUNCTUATION = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_LOCAL_HREF = re.compile(r"/(?![/\\])[^\s<>\"'`\\]*")
_WEB_HREF = re.compile(r"https://[A-Za-z0-9.-]+(?::\d{1,5})?(?:[/?#][^\s<>\"'`\\]*)?")


def safe_href(href: str) -> bool:
    return bool(_LOCAL_HREF.fullmatch(href) or _WEB_HREF.fullmatch(href))


def parse(markdown: str) -> list[dict]:
    """The section's blocks, in order."""
    lines = markdown.replace("\r\n", "\n").split("\n")
    blocks: list[dict] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
        elif fence := _FENCE.match(line):
            i = _code(lines, i, fence.group(1), blocks)
        elif heading := _HEADING.match(line):
            blocks.append({"type": "heading", "level": len(heading.group(1)), "text": plain(heading.group(2))})
            i += 1
        elif _table_at(lines, i):
            i = _table(lines, i, blocks)
        elif _ITEM.match(line):
            i = _list(lines, i, blocks)
        else:
            i = _paragraph(lines, i, blocks)
    return blocks


def plain(text: str) -> str:
    return "".join(run["text"] for run in inlines(text))


def _code(lines: list[str], i: int, mark: str, blocks: list[dict]) -> int:
    body: list[str] = []
    i += 1
    while i < len(lines):
        close = _FENCE.match(lines[i])
        i += 1
        if close and close.group(1)[0] == mark[0] and len(close.group(1)) >= len(mark) and not close.group(2).strip():
            break
        body.append(lines[i - 1])
    blocks.append({"type": "code", "text": "\n".join(body)})
    return i


def _table_at(lines: list[str], i: int) -> bool:
    return (lines[i].lstrip().startswith("|") and i + 1 < len(lines) and "-" in lines[i + 1]
            and _TABLE_RULE.match(lines[i + 1]) is not None)


def _cells(line: str) -> list[str]:
    """A table row's cells, split on the pipes that aren't escaped ("\\|" is a pipe in a cell)."""
    row = line.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    cells, cell, k = [], [], 0
    while k < len(row):
        if row.startswith("\\|", k):
            cell.append("|")
            k += 2
            continue
        if row[k] == "|":
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(row[k])
        k += 1
    cells.append("".join(cell).strip())
    return cells


def _table(lines: list[str], i: int, blocks: list[dict]) -> int:
    header = _cells(lines[i])
    rows = []
    i += 2
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        cells = (_cells(lines[i]) + [""] * len(header))[: len(header)]  # as many cells as the header has
        rows.append([inlines(c) for c in cells])
        i += 1
    blocks.append({"type": "table", "header": [inlines(c) for c in header], "rows": rows})
    return i


def _interrupts(line: str) -> bool:
    """Whether a line ends the paragraph above it: a heading, a fence, a bullet, or a numbered list starting at 1
    (a line that happens to start "2024. " is the paragraph's)."""
    if _FENCE.match(line) or _HEADING.match(line):
        return True
    item = _ITEM.match(line)
    return item is not None and (not item.group(2)[0].isdigit() or int(item.group(2)[:-1]) == 1)


def _paragraph(lines: list[str], i: int, blocks: list[dict]) -> int:
    text = [lines[i].strip()]
    i += 1
    while i < len(lines) and lines[i].strip() and not _interrupts(lines[i]) and not _table_at(lines, i):
        text.append(lines[i].strip())
        i += 1
    blocks.append({"type": "paragraph", "inlines": inlines(" ".join(text))})
    return i


def _list(lines: list[str], i: int, blocks: list[dict]) -> int:
    """Items and the lines that continue them, across blank lines while the next line is an item or indented."""
    items: list[tuple[int, str, list[str]]] = []  # (indent, marker, lines of text)
    while i < len(lines):
        line = lines[i]
        if item := _ITEM.match(line):
            items.append((len(item.group(1)), item.group(2), [item.group(3).strip()]))
        elif line.strip():
            if not line.startswith(" ") and (_FENCE.match(line) or _HEADING.match(line) or _table_at(lines, i)):
                break
            items[-1][2].append(line.strip())  # indented, or a lazy continuation of the item above
        else:
            after = next((j for j in range(i, len(lines)) if lines[j].strip()), len(lines))
            if after == len(lines) or not (_ITEM.match(lines[after]) or lines[after].startswith("  ")):
                break
            i = after
            continue
        i += 1
    _lists(items, blocks)
    return i


def _lists(items: list[tuple[int, str, list[str]]], blocks: list[dict]) -> None:
    """One list block for each run of items at the same depth and of the same kind."""
    indents: list[int] = []
    current: dict | None = None
    for indent, marker, text in items:
        while indents and indent < indents[-1]:
            indents.pop()
        if not indents or indent > indents[-1]:
            indents.append(indent)
        depth, ordered = len(indents) - 1, marker[0].isdigit()
        if current is None or current["depth"] != depth or current["ordered"] != ordered:
            current = {"type": "list", "ordered": ordered, "depth": depth, "items": []}
            if ordered:
                current["start"] = int(marker[:-1])
            blocks.append(current)
        current["items"].append(inlines(" ".join(text)))


def inlines(text: str) -> list[dict]:
    """The text's runs: plain, bold, code and links, next runs with the same marks joined."""
    runs: list[dict] = []
    _scan(text, {}, runs)
    merged: list[dict] = []
    for run in runs:
        if not run["text"]:
            continue
        if merged and _marks(merged[-1]) == _marks(run):
            merged[-1]["text"] += run["text"]
        else:
            merged.append(dict(run))
    return merged


def _marks(run: dict) -> dict:
    return {k: v for k, v in run.items() if k != "text"}


def _scan(text: str, marks: dict, out: list[dict]) -> None:
    plain_text: list[str] = []

    def flush() -> None:
        if plain_text:
            out.append({"text": "".join(plain_text), **marks})
            plain_text.clear()

    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n and text[i + 1] in _PUNCTUATION:
            plain_text.append(text[i + 1])
            i += 2
            continue
        if c == "`":
            run = len(text[i:]) - len(text[i:].lstrip("`"))
            end = _code_end(text, i + run, run)
            if end < 0:
                plain_text.append("`" * run)
                i += run
                continue
            flush()
            code = text[i + run:end]
            if len(code) > 2 and code[0] == code[-1] == " " and code.strip():
                code = code[1:-1]
            out.append({"text": code, **marks, "code": True})
            i = end + run
            continue
        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end > i + 2 and not text[i + 2].isspace() and not text[end - 1].isspace():
                flush()
                _scan(text[i + 2:end], {**marks, "bold": True}, out)
                i = end + 2
                continue
            plain_text.append("**")
            i += 2
            continue
        if c == "*" and i + 1 < n and not text[i + 1].isspace():
            end = _emphasis_end(text, i + 1)
            if end > 0:
                flush()
                _scan(text[i + 1:end], marks, out)  # emphasis has no mark of its own: its words, as they are
                i = end + 1
                continue
        if c == "[" and (link := _link(text, i)):
            label, href, i = link
            flush()
            _scan(label, {**marks, "href": href} if safe_href(href) else marks, out)
            continue
        plain_text.append(c)
        i += 1
    flush()


def _code_end(text: str, start: int, run: int) -> int:
    """Where the backtick run of exactly `run` that closes a code span starts, or -1."""
    k = start
    while (k := text.find("`" * run, k)) >= 0:
        end = k + run
        while end < len(text) and text[end] == "`":
            end += 1
        if end - k == run:
            return k
        k = end
    return -1


def _emphasis_end(text: str, start: int) -> int:
    """The single * that closes emphasis opened before `start`: not after a space, not part of **."""
    k = start
    while (k := text.find("*", k)) >= 0:
        if text.startswith("**", k):
            k += 2
            continue
        if not text[k - 1].isspace() and k > start:
            return k
        k += 1
    return -1


def _link(text: str, i: int) -> tuple[str, str, int] | None:
    """[label](address) at i: the label, the address and where the link ends. Parentheses in the address are fine
    when they balance ("javascript:alert(1)"); a space ends it, and an optional "title" after it is ignored."""
    close = text.find("]", i + 1)
    if close < 0 or "[" in text[i + 1:close] or "\n" in text[i + 1:close] or not text.startswith("(", close + 1):
        return None
    k, depth = close + 2, 0
    while k < len(text) and not text[k].isspace():
        if text[k] == "(":
            depth += 1
        elif text[k] == ")":
            if depth == 0:
                break
            depth -= 1
        k += 1
    href = text[close + 2:k]
    title = re.compile(r"[ \t]+\"[^\"\n]*\"[ \t]*").match(text, k)
    if title:
        k = title.end()
    if k >= len(text) or text[k] != ")":
        return None
    return text[i + 1:close], href, k + 1
