"""Report downloads: the ReportResult the screen shows, as a CSV, an Excel workbook or a PDF."""
import csv
import io
import math
import re
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, date, datetime
from functools import cache, cached_property, partial
from itertools import chain, groupby
from typing import BinaryIO, Literal, TextIO
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

import arabic_reshaper
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter
from reportlab.graphics.shapes import Drawing, PolyLine, Rect, String
from reportlab.graphics.shapes import Line as RuleLine
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, LETTER, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    LayoutError,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from backend.config import PROJECT_DIR
from backend.schemas.report_builder import DateFormat, DurationFormat, Formats
from backend.schemas.reports import (
    Column,
    GroupBlock,
    Heatmap,
    LineChart,
    ReportResult,
    StackedBars,
)
from backend.schemas.reports import Table as ReportTable
from backend.services import local_time
from backend.services.csv_export import csv_safe
from backend.services.reports.filters import duration_text, round_half_up

EXPORT_ROW_LIMIT = 100_000  # a download stops at this many rows of its long table, and says so
PDF_ROW_LIMIT = 5_000  # a PDF's long table stops here and points to Excel or CSV for the rest


def truncated_note(cap: int) -> str:
    return f"This download stops at {cap:,} rows. Narrow the filters to get the rest."


TRUNCATED = truncated_note(EXPORT_ROW_LIMIT)  # for the immediate path; the writers below read the limit when used


def _local(value: datetime | str, zone: ZoneInfo) -> datetime:
    """A stored time (naive UTC, or its ISO text) on the organisation's clock, without a zone."""
    moment = datetime.fromisoformat(value) if isinstance(value, str) else value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.astimezone(zone).replace(tzinfo=None)


def _is_iso_time(column: Column, value: str) -> bool:
    """A time column's value that is ISO text, which is read as a time."""
    if column.kind != "datetime":
        return False
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return False
    return True


def _hms(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    return f"{hours}:{rest // 60:02}:{rest % 60:02}"


# A custom report's value formats: each a fixed pair, (the text rule, the Excel number format), so the screen
# (cells.ts formatCell), CSV, PDF and Excel agree. A datetime adds " HH:MM" to the text and " hh:mm" to the format.
DATE_FORMATS: dict[DateFormat, tuple[Callable[[date], str], str]] = {
    "d mmm yyyy": (lambda d: f"{d.day} {d:%b %Y}", "d mmm yyyy"),
    "dd/mm/yyyy": (lambda d: f"{d:%d/%m/%Y}", "dd/mm/yyyy"),
    "yyyy-mm-dd": (lambda d: f"{d:%Y-%m-%d}", "yyyy-mm-dd"),
}
# (the text rule, the Excel format for a value). "seconds" keeps the value whole seconds in Excel too.
DURATION_FORMATS: dict[DurationFormat, tuple[Callable[[int], str], Callable[[int], str]]] = {
    "m:ss": (duration_text, lambda s: "m:ss" if s < 3600 else "[h]:mm:ss"),  # today's behaviour
    "h:mm:ss": (_hms, lambda s: "[h]:mm:ss"),
    "seconds": (lambda s: str(int(s)), lambda s: "0"),
}
_PHASE_ONE = Formats(date="yyyy-mm-dd", duration="m:ss")  # a ready-made report's downloads, unchanged


def _is_count(value) -> bool:
    """A number, not a True/False: what a subtotal or total row holds in a Yes/No column (how many calls are Yes)."""
    return isinstance(value, int | float) and not isinstance(value, bool)


def cell_text(column: Column, value, zone: ZoneInfo, formats: Formats | None = None, *,
              summary: bool = False) -> str:
    """A cell as the screen writes it; the one display rule for CSV and PDF. `formats`: a custom report's.
    `summary`: a subtotal or total row, where a number in a Yes/No column is a count, written as the number."""
    formats = formats or _PHASE_ONE
    if isinstance(value, str) and not _is_iso_time(column, value):
        return value  # text is text, whatever the column's kind
    if column.kind == "duration":
        return "—" if value is None else DURATION_FORMATS[formats.duration][0](value)  # "—" for none, as on screen
    if value is None:
        return ""
    if column.kind == "percent":
        return f"{round_half_up(value * 100)}%"
    if column.kind == "bool":
        return str(value) if summary and _is_count(value) else "Yes" if value else "No"
    if column.kind == "datetime":
        moment = _local(value, zone)
        return f"{DATE_FORMATS[formats.date][0](moment)} {moment:%H:%M}"
    return str(value)  # int (no separators, so a spreadsheet reads a number) and text


# --- A table as lines: its rows with a custom report's group headings, subtotals and the total in place
LineKind = Literal["heading", "row", "subtotal", "total"]
Line = tuple[LineKind, dict | str]  # a heading's value is its label; every other line's is a row dict


def _items(table: ReportTable) -> list[dict | Line]:
    """The table's own rows, each block of `groups` with its heading before and its subtotal after."""
    out: list[dict | Line] = []
    at = 0
    for block in table.groups:
        out += table.rows[at:block.start]  # rows outside any block (none in practice)
        out.append(("heading", block.label))
        out += table.rows[max(at, block.start):block.start + block.count]
        if block.subtotal is not None:
            out.append(("subtotal", block.subtotal))
        at = max(at, block.start + block.count)
    out += table.rows[at:]
    return out


def table_lines(table: ReportTable, chunks: Iterable[list[dict | Line]] | None = None) -> Iterator[Line]:
    """Every line a download writes after the header, then the total. Without `chunks`, from the table itself. With
    them (a streamed file, where table.rows is []), each item as it comes, a plain dict being a row, so the Call
    detail and Messages streams pass through unchanged."""
    for chunk in [_items(table)] if chunks is None else chunks:
        for item in chunk:
            yield ("row", item) if isinstance(item, dict) else item
    if table.total is not None:
        yield "total", table.total


def lines_to_table(table: ReportTable, chunks: Iterable[list[dict | Line]]) -> ReportTable:
    """The streamed head `table` with its rows and groups rebuilt from the stream's chunks, for the PDF, which draws
    a whole table. A heading opens a block, a subtotal closes it; the head's total is kept, and a "total" line, if
    any, replaces it. Reads every chunk, so a caller counting rows as they pass counts them all."""
    rows: list[dict] = []
    groups: list[GroupBlock] = []
    total = table.total
    open_block: GroupBlock | None = None
    for kind, value in table_lines(table.model_copy(update={"total": None}), chunks):
        if kind == "heading":
            open_block = GroupBlock(label=value, start=len(rows), count=0)
            groups.append(open_block)
        elif kind == "row":
            rows.append(value)
            if open_block is not None:
                open_block.count += 1
        elif kind == "subtotal":
            if open_block is not None:
                open_block.subtotal = value
            open_block = None
        else:
            total = value
    return table.model_copy(update={"rows": rows, "groups": groups, "total": total})


# --- CSV
def _csv_rows(result: ReportResult, chunks: Iterable[list[dict | Line]] | None, row_cap: int) -> Iterator[list[str]]:
    """The header, then the main table's lines (rows from `chunks`, or the table's own when None), its total row
    and, when truncated, the note: as cells. A group heading is one cell."""
    if not result.tables:
        yield [neutralise(result.title)]
        return
    table = result.tables[0]
    zone = local_time.zone(result.time_zone)

    def cell(column: Column, value, summary: bool) -> str:
        text = cell_text(column, value, zone, result.formats, summary=summary)
        return neutralise(text) if isinstance(value, str) else text  # a number like -12 stays a number

    yield [neutralise(c.label) for c in table.columns]
    for kind, value in table_lines(table, chunks):
        if kind == "heading":
            yield [neutralise(value)]
        else:
            yield [cell(c, value.get(c.key), kind != "row") for c in table.columns]
    if result.truncated:
        yield [neutralise(truncated_note(row_cap))]


def _immediate_cap(result: ReportResult) -> int:
    """The row cap an immediate download names: the report's own when it has one (a custom report with summaries)."""
    return result.download_limit or EXPORT_ROW_LIMIT


def to_csv(result: ReportResult) -> Iterator[str]:
    """The report's main table as shown, formula-safe, with a byte-order mark so Excel reads Arabic names."""
    yield "\N{BYTE ORDER MARK}"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for cells in _csv_rows(result, None, _immediate_cap(result)):
        writer.writerow(cells)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)


def write_csv(result: ReportResult, out: TextIO, chunks: Iterable[list[dict | Line]] | None, row_cap: int) -> None:
    """The same file as to_csv, written to `out` as the rows arrive; the main table's lines come from `chunks`
    (plain row dicts, or a custom stream's Lines), or from the table itself when None."""
    out.write("\N{BYTE ORDER MARK}")
    writer = csv.writer(out)
    for cells in _csv_rows(result, chunks, row_cap):
        writer.writerow(cells)


# --- Excel
_SHEET_NAME_BAD = re.compile(r"[\[\]:*?/\\]")
_SHEET_NAME_MAX = 31
_COLUMN_WIDTH_MAX = 50
# What an XML file can't hold: openpyxl's ILLEGAL_CHARACTERS_RE (control characters), the noncharacters U+FFFE and
# U+FFFF, and lone surrogates. A caller id is decoded with errors="replace", so any of them can reach a cell.
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def neutralise(value: str) -> str:
    """Text a spreadsheet will not run as a formula: control characters out first, then csv_safe's prefix."""
    return csv_safe(_NOT_XML.sub("", value))


def _sheet_title(title: str, taken: set[str]) -> str:
    """A name Excel accepts: none of []:*?/\\ or control characters, at most 31 characters, no quote at either end,
    and unique (Excel ignores case)."""
    cleaned = _SHEET_NAME_BAD.sub("-", _NOT_XML.sub("", title))
    base = cleaned[:_SHEET_NAME_MAX].strip("'") or "Report"
    name, n = base, 1
    while name.casefold() in taken:
        n += 1
        suffix = f" ({n})"
        name = base[:_SHEET_NAME_MAX - len(suffix)] + suffix
    taken.add(name.casefold())
    return name


def _xlsx_text(ws, value: str, bold: Font | None = None) -> WriteOnlyCell:
    """A text cell, typed as a string: Excel never runs one, so a leading "=" stays text and the name stays readable."""
    cell = WriteOnlyCell(ws, value=_NOT_XML.sub("", value))
    cell.data_type = "s"
    if bold:
        cell.font = bold
    return cell


def _xlsx_cell(ws, column: Column, value, zone: ZoneInfo, bold: Font | None,
               formats: Formats | None = None, summary: bool = False) -> WriteOnlyCell:
    formats = formats or _PHASE_ONE
    if summary and column.kind == "bool" and _is_count(value):
        value = int(value)  # a subtotal's or total's count of Yes calls: a number cell
        column = column.model_copy(update={"kind": "int"})
    if isinstance(value, str) and not _is_iso_time(column, value):
        return _xlsx_text(ws, value, bold)
    if column.kind in ("int", "percent", "duration") and not (value is None or isinstance(value, int | float)):
        return _xlsx_text(ws, str(value), bold)
    if column.kind == "text" and value is not None:
        return _xlsx_text(ws, str(value), bold)
    fmt = None
    if value is None:
        pass
    elif column.kind == "percent":
        fmt = "0%"
    elif column.kind == "duration":
        fmt = DURATION_FORMATS[formats.duration][1](value)
        if formats.duration != "seconds":
            value = value / 86400  # Excel keeps a length as a fraction of a day
    elif column.kind == "datetime":
        value, fmt = _local(value, zone), f"{DATE_FORMATS[formats.date][1]} hh:mm"
    elif column.kind == "bool":
        value = "Yes" if value else "No"
    elif column.kind != "int":
        return _xlsx_text(ws, str(value), bold)
    cell = WriteOnlyCell(ws, value=value)
    if fmt:
        cell.number_format = fmt
    if bold:
        cell.font = bold
    return cell


def _write_sheet(ws, table: ReportTable, zone: ZoneInfo, truncated: bool, chunks: Iterable[list[dict | Line]] | None,
                 row_cap: int, formats: Formats | None = None) -> None:
    """The table, its lines taken from `chunks` (or the table's own when None). Widths come from the first chunk's
    rows and subtotals and the total row; a group heading is left out, so a long one doesn't widen column A."""
    bold = Font(bold=True)
    rest = iter([_items(table)] if chunks is None else chunks)
    first = next(rest, [])
    measured = [line for line in table_lines(table, [first]) if line[0] != "heading"]  # the total included
    # Widths go in before the rows: a write-only sheet writes its columns' settings first.
    for i, c in enumerate(table.columns, start=1):
        longest = max((len(cell_text(c, row.get(c.key), zone, formats, summary=kind != "row"))
                       for kind, row in measured), default=0)
        ws.column_dimensions[get_column_letter(i)].width = min(max(longest, len(c.label)) + 2, _COLUMN_WIDTH_MAX)
    ws.freeze_panes = "A2"
    ws.append([_xlsx_text(ws, c.label, bold) for c in table.columns])
    for kind, value in table_lines(table, chain([first], rest)):
        if kind == "heading":
            ws.append([_xlsx_text(ws, value, bold)])
        else:
            summary = kind != "row"
            ws.append([_xlsx_cell(ws, c, value.get(c.key), zone, bold if summary else None, formats, summary)
                       for c in table.columns])
    if truncated:
        ws.append([])
        ws.append([_xlsx_text(ws, truncated_note(row_cap))])


def write_xlsx(result: ReportResult, out: BinaryIO, chunks: Iterable[list[dict | Line]] | None, row_cap: int) -> None:
    """One sheet per table, numbers as numbers and text as text, saved to the open file `out`. Write-only keeps a big
    file light; the first table's lines come from `chunks` (or itself when None), every other table's from itself.
    Sheet titles are the fixed table titles, never a label someone typed."""
    wb = Workbook(write_only=True)
    zone = local_time.zone(result.time_zone)
    taken = {"history"}  # Excel reserves this name
    if not result.tables:
        ws = wb.create_sheet(_sheet_title("Report", taken))
        ws.append([_xlsx_text(ws, result.title)])
    for i, table in enumerate(result.tables):
        _write_sheet(wb.create_sheet(_sheet_title(table.title, taken)), table, zone, result.truncated and i == 0,
                     chunks if i == 0 else None, row_cap, result.formats)
    wb.save(out)


def to_xlsx(result: ReportResult) -> bytes:
    out = io.BytesIO()
    write_xlsx(result, out, None, _immediate_cap(result))
    return out.getvalue()


# --- PDF: the dashboard's colours (frontend/src/index.css)
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
HEAT = ["#eceee9", "#c4d9f6", "#90b7ea", "#5792de", "#286ec3", "#174c8d"]
_INK = colors.HexColor("#16191d")
_MUTED = colors.HexColor("#565d66")
_BORDER = colors.HexColor("#dcdfd8")
_STRIPE = colors.HexColor("#f3f4f1")


def heat_step(calls: int, busiest: int) -> int:
    """The shade (0 to 5) for an hour's calls: 0 is none; 1 to 5 split the busiest hour in fifths. The dashboard's
    heatStep."""
    if calls <= 0 or busiest <= 0:
        return 0
    return min(5, max(1, math.ceil(5 * calls / busiest - 1e-9)))


# --- PDF: fonts. Embedded, so names in any script print the same everywhere.
FONTS_DIR = PROJECT_DIR / "backend" / "assets" / "fonts"
# A character is drawn in the first of these that has it. Noto Sans has no arrows (↑ ↓); Noto Sans Math does, and
# has no bold, so its regular stands in.
FONTS = ("NotoSans", "NotoSansArabic", "NotoSansMath")
_FONT_FILES = {"NotoSans": ("NotoSans-Regular.ttf", "NotoSans-Bold.ttf"),
               "NotoSansArabic": ("NotoSansArabic-Regular.ttf", "NotoSansArabic-Bold.ttf"),
               "NotoSansMath": ("NotoSansMath-Regular.ttf", "NotoSansMath-Regular.ttf")}


@cache
def _register() -> None:
    for family in FONTS:
        regular, bold = _FONT_FILES[family]
        pdfmetrics.registerFont(TTFont(family, str(FONTS_DIR / regular)))
        pdfmetrics.registerFont(TTFont(f"{family}-Bold", str(FONTS_DIR / bold)))
        pdfmetrics.registerFontFamily(family, normal=family, bold=f"{family}-Bold", italic=family,
                                      boldItalic=f"{family}-Bold")


def has_glyph(font: str, ch: str) -> bool:
    _register()
    return ord(ch) in pdfmetrics.getFont(font).face.charToGlyph


# Arabic, Arabic Supplement, and the two blocks of Arabic presentation forms (the shaped letters), less the two sets of
# Arabic-Indic digits (U+0660-0669, U+06F0-06F9): numbers read left to right, so they stay out of the reversed runs.
_ARABIC = "".join(f"{chr(first)}-{chr(last)}" for first, last in
                  ((0x0600, 0x065F), (0x066A, 0x06EF), (0x06FA, 0x06FF), (0x0750, 0x077F), (0xFB50, 0xFDFF),
                   (0xFE70, 0xFEFF)))
_ARABIC_LETTER = re.compile(f"[{_ARABIC}]")
_ARABIC_RUN = re.compile(f"([{_ARABIC}](?:[{_ARABIC} ]*[{_ARABIC}])?)")  # Arabic letters and the spaces between
_EDGE_SPACES = re.compile(r"^(\s*)(.*?)(\s*)$", re.DOTALL)


class _Reshaper(arabic_reshaper.ArabicReshaper):
    """arabic_reshaper 3.0.0 means to build its ligature pattern once, but its check misses the mangled name it
    stores it under, so it builds it on every call (2 ms a name)."""

    @cached_property
    def _ligatures_re(self):
        return super()._ligatures_re


_RESHAPER = _Reshaper()


def visual(text: str) -> str:
    """Text in the order a PDF draws it, left to right: Arabic shaped into its joined letter forms and each Arabic run
    reversed; when the text starts in Arabic, the runs too, each other run keeping its own order (numbers) with the
    spaces at its edges swapped. Enough for names and short notes; not full bidi."""
    text = _NOT_XML.sub("", text)
    if not _ARABIC_LETTER.search(text):
        return text
    shaped = _RESHAPER.reshape(text)
    parts = [(bool(i % 2), part) for i, part in enumerate(_ARABIC_RUN.split(shaped)) if part]
    if not _ARABIC_LETTER.match(next((ch for ch in shaped if ch.isalpha()), "")):
        return "".join(part[::-1] if arabic else part for arabic, part in parts)
    return "".join(part[::-1] if arabic else _swap_edges(part) for arabic, part in reversed(parts))


def _swap_edges(part: str) -> str:
    before, middle, after = _EDGE_SPACES.fullmatch(part).groups()
    return after + middle + before


@cache
def _font_for(ch: str) -> str:
    return next((font for font in FONTS if has_glyph(font, ch)), FONTS[0])


def font_runs(text: str) -> list[tuple[str, str]]:
    """The text split where the font that draws it changes: (font, characters)."""
    return [(font, "".join(chars)) for font, chars in groupby(text, _font_for)]


def pdf_text(value: str) -> str:
    """Text for inside paragraph markup: control characters dropped, then escaped, so data is never markup."""
    return escape(_NOT_XML.sub("", value))


def _para(text: str, style: ParagraphStyle) -> Paragraph:
    """A paragraph of someone's text: shaped, each run in a font that has it, and escaped, so data is never markup."""
    bold = "-Bold" if style.fontName.endswith("-Bold") else ""
    return Paragraph("".join(f'<font name="{font}{bold}">{pdf_text(run)}</font>'
                             for font, run in font_runs(visual(text))), style)


def _placed(text: str, size: float) -> list[tuple[str, str, float]]:
    """Text to draw outside a paragraph: (font, characters, x from the start)."""
    out, x = [], 0.0
    for font, run in font_runs(visual(text)):
        out.append((font, run, x))
        x += pdfmetrics.stringWidth(run, font, size)
    return out


def _width(text: str, size: float) -> float:
    return sum(pdfmetrics.stringWidth(run, font, size) for font, run in font_runs(visual(text)))


CLIP_CHARS = 200  # a label is never measured past this many characters


def _clip(text: str, width: float, size: float) -> str:
    if len(text) <= CLIP_CHARS and _width(text, size) <= width:
        return text
    low, high = 0, min(len(text), CLIP_CHARS)  # the longest prefix that fits with "…"
    while low < high:
        mid = (low + high + 1) // 2
        if _width(text[:mid] + "…", size) <= width:
            low = mid
        else:
            high = mid - 1
    return text[:low] + "…"


# --- PDF: the page
_MARGIN = 15 * mm
_PAD = 2  # a table cell's padding, left and right
_CELL_SIZE = 7
_CELL_SIZES = (_CELL_SIZE, 6.5, 6)  # a wide table steps down until no header word or date has to break


def _styles() -> dict[str, ParagraphStyle]:
    base = ParagraphStyle("body", fontName="NotoSans", fontSize=9, leading=12, textColor=_INK)
    return {
        "title": ParagraphStyle("title", base, fontName="NotoSans-Bold", fontSize=18, leading=23),
        "subtitle": ParagraphStyle("subtitle", base, fontSize=11, leading=15, textColor=_MUTED),
        "body": base,
        "meta": ParagraphStyle("meta", base, textColor=_MUTED),
        "heading": ParagraphStyle("heading", base, fontName="NotoSans-Bold", fontSize=12, leading=16, spaceBefore=12,
                                  spaceAfter=5),
        "card_label": ParagraphStyle("card_label", base, fontSize=8, leading=10, textColor=_MUTED),
        "card_value": ParagraphStyle("card_value", base, fontName="NotoSans-Bold", fontSize=16, leading=21),
        "card_note": ParagraphStyle("card_note", base, fontSize=7.5, leading=9.5, textColor=_MUTED),
    }


def _cell_styles(size: float) -> tuple[ParagraphStyle, ParagraphStyle, ParagraphStyle]:
    """A table's cells, its total row, and its header, which wraps between words only."""
    cell = ParagraphStyle("cell", fontName=FONTS[0], fontSize=size, leading=size + 2, textColor=_INK)
    bold = ParagraphStyle("cell_bold", cell, fontName="NotoSans-Bold")
    return cell, bold, ParagraphStyle("head", bold, splitLongWords=0)


def _cards(result: ReportResult, s: dict[str, ParagraphStyle], width: float) -> Table:
    cells = [[_para(c.label, s["card_label"]), _para(c.display, s["card_value"]),
              *([_para(c.note, s["card_note"])] if c.note else [])] for c in result.cards]
    return Table([cells], colWidths=[width / len(cells)] * len(cells), hAlign="LEFT", style=TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, _BORDER), ("INNERGRID", (0, 0), (-1, -1), 0.5, _BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6)]))


_BAR_SIZE = 8  # font size
_BAR_LABEL = 150  # the label column's width
_BAR_NUMBER = 40  # room for the total after the longest bar
_BAR_ROW = 16
_BAR_HEIGHT = 10
_BARS_PER_DRAWING = 20  # a drawing can't break across pages, so a long chart is several


def _text_shapes(text: str, x: float, y: float, size: float) -> list[String]:
    return [String(x + dx, y, run, fontName=font, fontSize=size, fillColor=_INK)
            for font, run, dx in _placed(text, size)]


def _legend(bars: StackedBars, width: float) -> Drawing:
    d = Drawing(width, 16)
    x = 0.0
    for i, series in enumerate(bars.series):
        d.add(Rect(x, 4, 8, 8, fillColor=colors.HexColor(SERIES[i % len(SERIES)]), strokeColor=None))
        for shape in _text_shapes(series.label, x + 12, 5, _BAR_SIZE):
            d.add(shape)
        x += 12 + _width(series.label, _BAR_SIZE) + 16
    return d


def _bars(bars: StackedBars, width: float) -> list[Drawing]:
    busiest = max(row.total for row in bars.rows)
    room = width - _BAR_LABEL - _BAR_NUMBER
    drawings = [_legend(bars, width)]
    for start in range(0, len(bars.rows), _BARS_PER_DRAWING):
        chunk = bars.rows[start:start + _BARS_PER_DRAWING]
        d = Drawing(width, len(chunk) * _BAR_ROW)
        for i, row in enumerate(chunk):
            y = d.height - (i + 1) * _BAR_ROW + (_BAR_ROW - _BAR_HEIGHT) / 2
            for shape in _text_shapes(_clip(row.label, _BAR_LABEL - 8, _BAR_SIZE), 0, y + 2, _BAR_SIZE):
                d.add(shape)
            x = float(_BAR_LABEL)
            for j, value in enumerate(row.values):
                if busiest > 0 and value > 0:
                    segment = value / busiest * room
                    d.add(Rect(x, y, segment, _BAR_HEIGHT, fillColor=colors.HexColor(SERIES[j % len(SERIES)]),
                               strokeColor=None))
                    x += segment
            d.add(String(x + 4, y + 2, f"{row.total:,}", fontName=FONTS[0], fontSize=_BAR_SIZE, fillColor=_MUTED))
        drawings.append(d)
    return drawings


_LINE_HEIGHT = 170  # the line chart's drawing
_LINE_AXIS = 36  # room left of the plot for the tick labels
_LINE_BELOW = 16  # room under the plot for the x labels
_LINE_MAX_STEPS = 5
_LINE_MAX_LABELS = 12


def chart_scale(most: float) -> tuple[int, list[int]]:
    """The y axis from 0 that reaches `most`: (top, ticks), whole numbers on a 1, 2 or 5 × 10ⁿ step, 3 to 6 ticks.
    The dashboard's chartScale (scale.ts)."""
    most = max(0, math.ceil(most)) if math.isfinite(most) else 0
    power = 1
    while True:
        for m in (1, 2, 5):
            step = m * power
            steps = max(2, math.ceil(most / step))
            if steps <= _LINE_MAX_STEPS:
                return steps * step, [i * step for i in range(steps + 1)]
        power *= 10


def x_label_points(count: int, most: int = _LINE_MAX_LABELS) -> list[int]:
    """Which of `count` points get an x label: all of them up to `most`, else `most` evenly picked, first and last
    included."""
    if count <= most:
        return list(range(count))
    return [int(i * (count - 1) / (most - 1) + 0.5) for i in range(most)]


def _line(chart: LineChart, width: float) -> Drawing:
    """The line chart: a PolyLine in the first series colour over the gridlines of a 1-2-5 axis."""
    d = Drawing(width, _LINE_HEIGHT)
    top, ticks = chart_scale(max(p.value for p in chart.points))
    left, bottom = float(_LINE_AXIS), float(_LINE_BELOW)
    plot_w, plot_h = width - left - 4, _LINE_HEIGHT - bottom - 6
    for tick in ticks:
        y = bottom + tick / top * plot_h
        d.add(RuleLine(left, y, left + plot_w, y, strokeColor=_INK if tick == 0 else _BORDER, strokeWidth=0.5))
        label = f"{tick:,}"
        d.add(String(left - 4 - pdfmetrics.stringWidth(label, FONTS[0], _BAR_SIZE), y - 3, label,
                     fontName=FONTS[0], fontSize=_BAR_SIZE, fillColor=_MUTED))
    n = len(chart.points)
    xs = [left + plot_w / 2] if n == 1 else [left + i * plot_w / (n - 1) for i in range(n)]
    ys = [bottom + p.value / top * plot_h for p in chart.points]
    colour = colors.HexColor(SERIES[0])
    if n > 1:
        d.add(PolyLine([v for xy in zip(xs, ys) for v in xy], strokeColor=colour, strokeWidth=1.5))
    else:
        d.add(Rect(xs[0] - 2, ys[0] - 2, 4, 4, fillColor=colour, strokeColor=None))
    picked = x_label_points(n)
    room = plot_w / max(len(picked) - 1, 1) - 4 if len(picked) > 1 else plot_w
    for i in picked:
        text = _clip(chart.points[i].label, room, _BAR_SIZE)
        x = min(max(xs[i] - _width(text, _BAR_SIZE) / 2, 0.0), width - _width(text, _BAR_SIZE))
        for shape in _text_shapes(text, x, 2, _BAR_SIZE):
            shape.fillColor = _MUTED
            d.add(shape)
    return d


def _heatmap(h: Heatmap, width: float) -> Table:
    busiest = max((v for row in h.values for v in row), default=0)
    commands = [("FONT", (0, 0), (-1, -1), FONTS[0], _CELL_SIZE, _CELL_SIZE + 2),
                ("ALIGN", (1, 0), (-1, -1), "CENTER"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), _PAD), ("RIGHTPADDING", (0, 0), (-1, -1), _PAD),
                ("TEXTCOLOR", (0, 0), (-1, -1), _INK), ("TEXTCOLOR", (0, 0), (-1, 0), _MUTED),
                ("TEXTCOLOR", (0, 0), (0, -1), _MUTED)]
    for r, row in enumerate(h.values, start=1):
        for c, calls in enumerate(row, start=1):
            step = heat_step(calls, busiest)
            commands += [("BACKGROUND", (c, r), (c, r), colors.HexColor(HEAT[step])),
                         ("LINEABOVE", (c, r), (c, r), 1, colors.white),
                         ("LINEBEFORE", (c, r), (c, r), 1, colors.white)]
            if step >= 4:
                commands.append(("TEXTCOLOR", (c, r), (c, r), colors.white))
    data = [["", *(_NOT_XML.sub("", c) for c in h.columns)],
            *([_NOT_XML.sub("", label), *(str(v) for v in values)] for label, values in zip(h.rows, h.values))]
    hour = min(32, (width - 36) / len(h.columns))  # 24 hours fit the page
    return Table(data, colWidths=[36] + [hour] * len(h.columns), hAlign="LEFT", style=TableStyle(commands))


def _pdf_cell(text: str, width: float, style: ParagraphStyle) -> str | Paragraph:
    """A plain string when the text is all Noto Sans and fits on one line, which keeps 5,000 rows fast; else a
    paragraph, which wraps and draws Arabic."""
    text = _NOT_XML.sub("", text)
    runs = font_runs(text)
    if len(runs) <= 1 and (not runs or runs[0][0] == FONTS[0]) and \
            pdfmetrics.stringWidth(text, style.fontName, style.fontSize) <= width - 2 * _PAD:
        return text
    return _para(text, style)


_TYPICAL = 0.9  # a column's usual width is this percentile of its cells' widths
_FREE_TEXT = 150  # a text column whose usual cell is wider than this is free text (a summary): it takes what's left
_FREE_MIN = 80
_LONGEST_WORD = _FREE_MIN / _CELL_SIZE  # at 1 pt: a longer word (a pasted blob) breaks rather than widen its column


def _text_width(text: str, font: str, size: float) -> float:
    return pdfmetrics.stringWidth(text, font, size) if text.isascii() else _width(text, size)


def _layout(columns: list[Column], lines: list[tuple[list[str], str]], frame: float) -> tuple[float, list[float]]:
    """A table's cell font size and column widths, from what the columns hold.

    Each column is at least its longest header word, and for numbers, lengths, dates and times its longest cell, so
    none of those breaks mid-word; a wide table steps its font down until those floors fit. Otherwise a column is
    as wide as its usual cell; free text (a summary) gets the room that's left and wraps. When the columns are too
    wide together, each gives up its room above its floor in proportion."""
    def usual(widths: list[float]) -> float:
        return sorted(widths)[int(len(widths) * _TYPICAL)] if widths else 0.0

    unbroken, typical = [], []
    for i, column in enumerate(columns):
        cells = [_text_width(texts[i], font, 1) for texts, font in lines]  # at 1 pt; widths scale with the size
        typical.append(usual(cells))
        if column.kind == "text":  # wraps between words: its usual longest word, and breaks a longer one than this
            least = min(usual([max((_text_width(word, font, 1) for word in texts[i].split()), default=0.0)
                               for texts, font in lines]), _LONGEST_WORD)
        else:  # a number, length, date or time never breaks
            least = max(cells, default=0.0)
        header = max((_text_width(word, "NotoSans-Bold", 1) for word in column.label.split()), default=0.0)
        unbroken.append(max(header, least))
    edge = 2 * _PAD + 1  # the padding, and 1 pt to spare for rounding
    for size in _CELL_SIZES:
        floors = [size * width + edge for width in unbroken]
        if sum(floors) <= frame:
            break
    else:  # too many columns even then: every one gives up its room above the padding in proportion
        return size, [edge + (f - edge) * (frame - edge * len(floors)) / (sum(floors) - edge * len(floors))
                      for f in floors]
    naturals = [max(floor, size * common + edge) for floor, common in zip(floors, typical)]
    free = [column.kind == "text" and natural > _FREE_TEXT for column, natural in zip(columns, naturals)]
    widths = [max(floor, _FREE_MIN) if is_free else natural for floor, natural, is_free in zip(floors, naturals, free)]
    room = frame - sum(widths)
    if room < 0:  # the floors fit, so the room above them covers this
        spare = [w - f for w, f in zip(widths, floors)]
        return size, [w + room * s / sum(spare) for w, s in zip(widths, spare)]
    grow = [i for i, is_free in enumerate(free) if is_free] or range(len(columns))
    share = sum(naturals[i] for i in grow)
    for i in grow:
        widths[i] += room * naturals[i] / share
    return size, widths


def _pdf_lines(table: ReportTable, zone: ZoneInfo, formats: Formats | None,
               limit: int) -> tuple[list[tuple[LineKind, str | list[str]]], bool]:
    """The table's lines as text, at most `limit` rows, and whether rows were cut. A group the cut crosses loses its
    subtotal, and the groups after it go; the total stays."""
    out: list[tuple[LineKind, str | list[str]]] = []
    rows, cut = 0, False
    for kind, value in table_lines(table):
        if kind == "row":
            if rows >= limit:
                cut = True
                continue
            rows += 1
        elif kind != "total" and (cut or (kind == "heading" and rows >= limit)):
            continue
        out.append((kind, value if kind == "heading" else
                    [cell_text(c, value.get(c.key), zone, formats, summary=kind != "row") for c in table.columns]))
    return out, cut


def _table(table: ReportTable, zone: ZoneInfo, s: dict[str, ParagraphStyle], width: float, split_rows: bool,
           formats: Formats | None = None) -> list:
    limit = PDF_ROW_LIMIT  # read at call time
    lines, cut = _pdf_lines(table, zone, formats, limit)
    # A heading spans the row, so it is left out of the column widths; subtotals and the total are measured in bold.
    measured = [(texts, FONTS[0] if kind == "row" else "NotoSans-Bold") for kind, texts in lines if kind != "heading"]
    size, widths = _layout(table.columns, measured, width)
    cell, bold, head = _cell_styles(size)

    def line(cells: list[str], style: ParagraphStyle) -> list:
        return [_pdf_cell(text, w, style) for text, w in zip(cells, widths)]

    data = [[_para(c.label, head) for c in table.columns]]
    commands = [("FONT", (0, 0), (-1, -1), FONTS[0], size, size + 2),
                ("TEXTCOLOR", (0, 0), (-1, -1), _INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), _PAD), ("RIGHTPADDING", (0, 0), (-1, -1), _PAD),
                ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
                ("LINEBELOW", (0, 0), (-1, 0), 0.75, _INK),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _STRIPE])]
    for kind, value in lines:
        r = len(data)
        if kind == "heading":
            data.append([_para(value, bold), *[""] * (len(table.columns) - 1)])
            commands.append(("SPAN", (0, r), (-1, r)))
        elif kind == "row":
            data.append(line(value, cell))
        else:
            data.append(line(value, bold))
            commands.append(("FONT", (0, r), (-1, r), "NotoSans-Bold", size, size + 2))
            if kind == "subtotal":
                commands.append(("LINEABOVE", (0, r), (-1, r), 0.5, _INK))
            else:
                commands += [("LINEABOVE", (0, r), (-1, r), 0.75, _INK),
                             ("BACKGROUND", (0, r), (-1, r), colors.white)]
    out = [_para(table.title, s["heading"]),
           LongTable(data, colWidths=widths, repeatRows=1, splitInRow=int(split_rows), style=TableStyle(commands))]
    if cut:
        out += [Spacer(1, 4),
                _para(f"This PDF shows the first {limit:,} rows. Download Excel or CSV for all of them.", s["body"])]
    return out


class _NumberedCanvas(canvas.Canvas):
    """Holds every page back until the end, so each footer can say "Page N of M"."""

    def __init__(self, *args, footer: str = "", **kwargs):
        super().__init__(*args, **kwargs)
        self._footer_text = footer
        self._held: list[dict] = []

    def showPage(self):  # reportlab's name
        self._held.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        count = len(self._held)
        for number, state in enumerate(self._held, start=1):
            self.__dict__.update(state)
            self.setFillColor(_MUTED)
            for font, run, dx in _placed(self._footer_text, 7.5):
                self.setFont(font, 7.5)
                self.drawString(_MARGIN + dx, 8 * mm, run)
            self.setFont(FONTS[0], 7.5)
            self.drawRightString(self._pagesize[0] - _MARGIN, 8 * mm, f"Page {number} of {count}")
            super().showPage()
        super().save()


PAPER = {"a4": A4, "letter": LETTER}


def to_pdf(result: ReportResult, row_cap: int | None = None) -> bytes:
    """The report as the screen shows it: header, filters, cards, charts and tables, on the report's page (landscape
    A4 unless a custom report says otherwise). `row_cap`: the streamed writer's cap, which the truncation line names;
    else the report's own download limit or the usual one. A streamed table comes in through lines_to_table."""
    _register()
    try:
        return _pdf(result, split_rows=False, row_cap=row_cap)
    except LayoutError:  # a row taller than a page (a very long summary): again, letting rows split across pages
        return _pdf(result, split_rows=True, row_cap=row_cap)  # which is slower, so only when it's needed


def _pdf(result: ReportResult, *, split_rows: bool, row_cap: int | None) -> bytes:
    s = _styles()
    zone = local_time.zone(result.time_zone)
    out = io.BytesIO()
    paper = PAPER[result.page.paper]
    doc = SimpleDocTemplate(out, pagesize=landscape(paper) if result.page.orientation == "landscape" else paper,
                            leftMargin=_MARGIN, rightMargin=_MARGIN,
                            topMargin=_MARGIN, bottomMargin=_MARGIN, title=result.title, initialFontName=FONTS[0])
    at = _local(result.generated_at, zone)
    story = [_para(result.title, s["title"]), _para(result.subtitle, s["subtitle"]),
             _para(result.period_label, s["body"]), Spacer(1, 4),
             _para(f"{result.organisation} · Generated by {result.generated_by} on {at.day} {at:%b %Y, %H:%M} · "
                   f"{result.time_zone}", s["meta"]),
             _para(" · ".join(result.chips), s["meta"]), Spacer(1, 10)]
    if result.cards:
        story.append(_cards(result, s, doc.width))
    if result.bars is not None and result.bars.rows:
        story += [_para(result.bars.title, s["heading"]), *_bars(result.bars, doc.width)]
    if result.line is not None and result.line.points:
        story += [_para(result.line.title, s["heading"]), _line(result.line, doc.width)]
    if result.heatmap is not None:
        story += [_para(result.heatmap.title, s["heading"]), _heatmap(result.heatmap, doc.width)]
    for table in result.tables:
        story += _table(table, zone, s, doc.width, split_rows, result.formats)
    if result.truncated:
        story += [Spacer(1, 6), _para(truncated_note(row_cap or _immediate_cap(result)), s["body"])]
    doc.build(story, canvasmaker=partial(_NumberedCanvas, footer=f"{result.organisation} · {result.title}"))
    return out.getvalue()
