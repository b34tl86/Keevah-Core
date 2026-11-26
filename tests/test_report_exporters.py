import csv
import io
import time
import unicodedata
import zipfile
from datetime import datetime, timedelta
from datetime import time as clock
from zoneinfo import ZoneInfo

import arabic_reshaper
from openpyxl import load_workbook
from pypdf import PdfReader

from backend.schemas.reports import (
    BarRow,
    Card,
    Column,
    Heatmap,
    ReportResult,
    Series,
    StackedBars,
    Table,
)
from backend.services.reports import exporters
from backend.services.reports.exporters import (
    TRUNCATED,
    cell_text,
    font_runs,
    has_glyph,
    heat_step,
    neutralise,
    to_csv,
    to_pdf,
    to_xlsx,
    visual,
)

DUBAI = ZoneInfo("Asia/Dubai")
COLUMNS = [Column(key="department", label="Department", kind="text"), Column(key="calls", label="Calls", kind="int"),
           Column(key="rate", label="Put-through rate", kind="percent"),
           Column(key="avg", label="Average length", kind="duration"),
           Column(key="started", label="Started", kind="datetime"), Column(key="returned", label="Returned", kind="bool")]
HEADER = ["Department", "Calls", "Put-through rate", "Average length", "Started", "Returned"]
ROWS = [{"department": "Billing", "calls": 5, "rate": 0.4, "avg": 95, "started": datetime(2026, 11, 23, 5, 30),
         "returned": True},
        {"department": '=HYPERLINK("http://x")', "calls": 3, "rate": 0.5, "avg": 3725, "started": None,
         "returned": False}]
# Exactly what Task 4's filter_chips writes for the default filters (R8 wording).
CHIPS = ["Date: last 7 days", "Departments: all (2)", "Person: any", "Excludes test calls"]


def table(title="Departments", rows=None) -> Table:
    rows = ROWS if rows is None else rows
    return Table(key="departments", title=title, columns=COLUMNS, rows=rows,
                 total={"department": "Total", "calls": 8, "rate": 0.4375, "avg": 1234},
                 total_rows=len(rows), page=1, page_size=max(len(rows), 1))


def sample(rows=None, truncated=False, tables=None) -> ReportResult:
    return ReportResult(
        key="department_summary", title="Department summary", subtitle="Calls and outcomes by department",
        period_label="18–24 Nov 2026", organisation="Harbourline Logistics", generated_by="Dana",
        generated_at=datetime(2026, 11, 24, 6, 0), time_zone="Asia/Dubai", chips=CHIPS,
        cards=[Card(key="total", label="Total calls", value=42, display="42", note="↑ 20% on the 7 days before",
                    tone="neutral")],
        bars=StackedBars(title="Outcomes by department",
                         series=[Series(key="completed", label="Answered by Keeva"),
                                 Series(key="transferred", label="Put through")],
                         rows=[BarRow(label="Billing", values=[3, 2], total=5)]),
        heatmap=Heatmap(title="Peak hours", rows=["Mon", "Tue"], columns=["09:00", "10:00"], values=[[1, 4], [0, 2]]),
        tables=[table(rows=rows)] if tables is None else tables, truncated=truncated)


def csv_rows(result) -> list[list[str]]:
    return list(csv.reader(io.StringIO("".join(to_csv(result)).removeprefix("\N{BYTE ORDER MARK}"))))


def pdf_text(pdf: bytes) -> str:
    return "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)


def test_cell_text_is_the_one_display_rule():
    col = {c.key: c for c in COLUMNS}
    assert [cell_text(col["avg"], s, DUBAI) for s in (14, 222, 3725)] == ["0:14", "3:42", "1:02:05"]  # R9
    assert cell_text(col["started"], "2026-11-23T05:30:00", DUBAI) == "2026-11-23 09:30"  # stored UTC, read in Dubai
    assert cell_text(col["calls"], 12345, DUBAI) == "12345"  # no separators, so spreadsheets read a number
    assert cell_text(col["rate"], 0.4375, DUBAI) == "44%"
    assert [cell_text(col["returned"], v, DUBAI) for v in (True, False, None)] == ["Yes", "No", ""]


def test_csv_is_the_main_table_as_shown_and_formula_safe():
    assert "".join(to_csv(sample())).startswith("\N{BYTE ORDER MARK}")  # so Excel reads Arabic names
    rows = csv_rows(sample())
    assert rows[0] == HEADER
    assert rows[1] == ["Billing", "5", "40%", "1:35", "2026-11-23 09:30", "Yes"]
    assert rows[2] == ["'=HYPERLINK(\"http://x\")", "3", "50%", "1:02:05", "", "No"]
    assert rows[3][:4] == ["Total", "8", "44%", "20:34"] and len(rows) == 4


def test_csv_says_when_it_stopped_at_the_limit():
    assert csv_rows(sample(truncated=True))[-1] == [TRUNCATED]


def test_xlsx_keeps_numbers_as_numbers_and_text_as_text():
    ws = load_workbook(io.BytesIO(to_xlsx(sample())))["Departments"]
    assert [c.value for c in ws[1]] == HEADER and ws.freeze_panes == "A2"
    assert (ws["B2"].value, ws["B2"].data_type) == (5, "n")
    assert (ws["C2"].value, ws["C2"].number_format) == (0.4, "0%")
    # A length is a fraction of a day under a time format; openpyxl reads it back as a time, or a timedelta for [h].
    assert ws["D2"].value == clock(0, 1, 35) and ws["D2"].number_format == "m:ss"
    assert ws["D3"].value == timedelta(seconds=3725) and ws["D3"].number_format == "[h]:mm:ss"
    assert ws["E2"].value == datetime(2026, 11, 23, 9, 30) and ws["E2"].is_date
    assert (ws["A3"].value, ws["A3"].data_type) == ('=HYPERLINK("http://x")', "s")  # never a formula
    assert ws["A4"].value == "Total" and ws["A4"].font.b


def test_xlsx_has_one_sheet_per_table_with_valid_unique_names():
    long = "Calls put through by person: warm/cold [all]"
    wb = load_workbook(io.BytesIO(to_xlsx(sample(tables=[table(), table(), table(long)]))))
    assert wb.sheetnames == ["Departments", "Departments (2)", "Calls put through by person- wa"]  # 31 max, no []:*?/\
    assert load_workbook(io.BytesIO(to_xlsx(sample(tables=[])))).sheetnames == ["Report"]


def test_xlsx_says_when_it_stopped_at_the_limit():
    ws = load_workbook(io.BytesIO(to_xlsx(sample(truncated=True))))["Departments"]
    assert ws.cell(row=ws.max_row, column=1).value == TRUNCATED


def test_pdf_has_the_header_chips_cards_charts_and_page_numbers():
    pdf = to_pdf(sample())
    text = pdf_text(pdf)
    assert pdf[:4] == b"%PDF"
    for expected in ("Department summary", "18–24 Nov 2026", "Harbourline Logistics",
                     "Generated by Dana on 24 Nov 2026, 10:00", "Asia/Dubai", "Date: last 7 days",
                     "Excludes test calls", "Total calls", "Outcomes by department", "Answered by Keeva",
                     "Peak hours", "Billing", "1:35", "1:02:05", "Page 1 of 1"):
        assert expected in text, expected


def test_visual_shapes_arabic_and_lays_it_right_to_left():
    assert visual("Billing 2") == "Billing 2"
    assert visual("Call from أحمد") == "Call from " + arabic_reshaper.reshape("أحمد")[::-1]
    assert visual("أحمد علي") == arabic_reshaper.reshape("أحمد علي")[::-1]


def test_every_character_goes_to_a_font_that_has_it():
    text = visual("↑ 20% · ↓ 3 calls – •••101 — café أحمد الحربي")
    runs = font_runs(text)
    assert "".join(run for _, run in runs) == text
    for font, run in runs:
        assert all(has_glyph(font, ch) for ch in run if not ch.isspace()), (font, run)


def test_pdf_prints_arrows_and_arabic_names():
    text = unicodedata.normalize("NFKC", pdf_text(to_pdf(sample(rows=[{"department": "أحمد", "calls": 1}]))))
    assert "↑ 20%" in text
    assert "أحمد" in text or "أحمد"[::-1] in text  # shaped forms fold back under NFKC; laid out right to left


def test_pdf_numbers_every_page_and_survives_markup_in_data():
    rows = [{"department": f"<b>Smith & Co {i}", "calls": i} for i in range(150)]
    reader = PdfReader(io.BytesIO(to_pdf(sample(rows=rows, truncated=True))))
    n = len(reader.pages)
    assert n > 1 and f"Page {n} of {n}" in reader.pages[-1].extract_text()
    text = "\n".join(p.extract_text() for p in reader.pages)
    assert "<b>Smith & Co 149" in text and TRUNCATED in text


def test_a_pdf_table_stops_at_the_pdf_limit_and_points_to_excel_or_csv(monkeypatch):
    monkeypatch.setattr(exporters, "PDF_ROW_LIMIT", 3)
    text = pdf_text(to_pdf(sample(rows=[{"department": f"Row {i}", "calls": i} for i in range(5)])))
    assert "Row 2" in text and "Row 3" not in text
    assert "This PDF shows the first 3 rows. Download Excel or CSV for all of them." in text


def test_a_pdf_at_the_pdf_limit_renders_within_a_request():
    rows = [{**ROWS[0], "department": f"Caller {i} for Harbourline Logistics"} for i in range(5_000)]
    started = time.monotonic()
    to_pdf(sample(rows=rows))
    assert time.monotonic() - started < 30


def test_heat_step_matches_the_dashboard():
    assert [heat_step(c, 10) for c in (0, 1, 2, 8, 10)] == [0, 1, 1, 4, 5] and heat_step(3, 0) == 0


def test_a_wide_table_is_laid_out_by_its_content_on_landscape_pages():
    """Call detail's 22 columns: widths come from what's in them, so no header word or date breaks mid-word, and the
    summaries take the room that's left."""
    from backend.services.reports.call_detail import COLUMNS as CALL_COLUMNS
    from backend.services.reports.call_detail import SUMMARY_COLUMNS
    columns = [*CALL_COLUMNS, *SUMMARY_COLUMNS]
    rows = [{"started_at": datetime(2026, 11, 24, 10, 5), "caller_id": "•••101", "caller_name": "أحمد الحربي",
             "caller_company": "Harbourline Logistics", "disposition": "Put through", "duration_seconds": 125,
             "department": "Billing", "transfer_warm": True, "returned_at": datetime(2026, 11, 24, 11, 0),
             "ai_summary": "The caller asked where their parcel was and was put through to billing. " * 4,
             "action_items": "Call back; Check the order"} for _ in range(3)]
    wide = Table(key="calls", title="Calls", columns=columns, rows=rows, total_rows=3, page=1, page_size=3)
    reader = PdfReader(io.BytesIO(to_pdf(sample(tables=[wide]))))
    box = reader.pages[0].mediabox
    assert box.width > box.height  # landscape
    text = "\n".join(page.extract_text() for page in reader.pages)
    assert text.count("2026-11-24 14:05") == 3 and text.count("2026-11-24 15:00") == 3  # Dubai time, unbroken
    words = set(text.split())
    for column in columns:
        assert all(word in words for word in column.label.split()), column.label


def test_a_row_taller_than_a_page_splits_across_pages():
    rows = [{"department": "Billing " + "word " * 3_000 + "the end", "calls": 1}]
    text = pdf_text(to_pdf(sample(rows=rows)))
    assert "the end" in text and "Page 2 of" in text


def test_numbers_keep_their_order_and_their_space_in_arabic_text():
    name, word = arabic_reshaper.reshape("أحمد")[::-1], arabic_reshaper.reshape("رقم")[::-1]
    assert visual("أحمد 12") == "12 " + name  # read right to left: the name, a space, then 12
    assert visual("رقم ١٢٣") == "١٢٣ " + word  # Arabic-Indic digits too


def test_the_reshaper_builds_its_ligature_pattern_once(monkeypatch):
    expected = arabic_reshaper.reshape("أحمد")
    original = arabic_reshaper.ArabicReshaper._ligatures_re
    built = []
    monkeypatch.setattr(arabic_reshaper.ArabicReshaper, "_ligatures_re",
                        property(lambda self: built.append(1) or original.fget(self)))
    reshaper = exporters._Reshaper()
    assert reshaper.reshape("أحمد") == reshaper.reshape("أحمد") == expected
    assert len(built) == 1


def test_a_full_day_heatmap_fits_the_page():
    hours = [f"{h:02}:00" for h in range(24)]
    heatmap = Heatmap(title="Peak hours", rows=["Mon"], columns=hours, values=[list(range(24))])
    frame = exporters.landscape(exporters.A4)[0] - 2 * exporters._MARGIN  # the PDF's frame width
    assert sum(exporters._heatmap(heatmap, frame)._colWidths) <= frame
    text = pdf_text(to_pdf(sample().model_copy(update={"heatmap": heatmap})))
    assert "00:00" in text and "23:00" in text


def test_xlsx_drops_characters_excel_cant_hold():
    """Caller ids are decoded with errors="replace", so a noncharacter or a lone surrogate can reach a cell."""
    rows = [{**ROWS[0], "department": "a\ufffeb\uffffc\ud800d\x01e"}]
    ws = load_workbook(io.BytesIO(to_xlsx(sample(rows=rows))))["Departments"]
    assert ws["A2"].value == "abcde"


def test_a_pdf_renders_an_unbroken_word_of_thousands_of_characters():
    """A pasted blob in a summary: the word breaks across lines and every other column keeps its width."""
    from backend.services.reports.call_detail import COLUMNS as CALL_COLUMNS
    from backend.services.reports.call_detail import SUMMARY_COLUMNS
    columns = [*CALL_COLUMNS, *SUMMARY_COLUMNS]
    rows = [{"started_at": datetime(2026, 11, 24, 10, 5), "caller_id": "•••101", "disposition": "Put through",
             "ai_summary": "See " + "x" * 3_000, "caller_company": "y" * 1_000}]
    wide = Table(key="calls", title="Calls", columns=columns, rows=rows, total_rows=1, page=1, page_size=1)
    text = pdf_text(to_pdf(sample(tables=[wide])))
    assert "2026-11-24 14:05" in text  # the date column kept its width: it didn't break
    assert text.count("x") >= 3_000


EVIL = ["=1+1", "+cmd", "@SUM(A1)", "\x01x", "-2+3"]


def formulas(xlsx: bytes) -> list[str]:
    """Sheets that hold a formula element anywhere."""
    with zipfile.ZipFile(io.BytesIO(xlsx)) as z:
        return [n for n in z.namelist() if n.startswith("xl/worksheets/") and b"<f>" in z.read(n)]


def test_neutralise_makes_text_formula_safe_and_drops_control_characters():
    assert [neutralise(v) for v in ("=1+1", "+cmd", "@SUM(A1)", "\x01=x", "-2+3", "\t=1", "Billing", "a￾b")] \
        == ["'=1+1", "'+cmd", "'@SUM(A1)", "'=x", "'-2+3", "'\t=1", "Billing", "ab"]


def test_xlsx_header_and_title_never_formulas():
    columns = [Column(key=f"c{i}", label=label, kind="text") for i, label in enumerate(EVIL)]
    evil = Table(key="t", title="=1+1", columns=columns, rows=[{"c0": "x"}], total_rows=1, page=1, page_size=1)
    xlsx = to_xlsx(sample(tables=[evil], truncated=True))
    ws = load_workbook(io.BytesIO(xlsx)).worksheets[0]
    assert [(c.value, c.data_type) for c in ws[1]] == \
        [("=1+1", "s"), ("+cmd", "s"), ("@SUM(A1)", "s"), ("x", "s"), ("-2+3", "s")]
    assert ws.title == "=1+1" and ws.cell(row=ws.max_row, column=1).data_type == "s"
    bare = to_xlsx(sample(tables=[]).model_copy(update={"title": "=1+1"}))
    assert load_workbook(io.BytesIO(bare)).active["A1"].data_type == "s"
    assert formulas(xlsx) == formulas(bare) == []


def test_xlsx_string_in_numeric_column_is_text():
    row = {key: "=1+1" for key in ("department", "calls", "rate", "avg", "started", "returned")}
    result = sample(rows=[row, {"department": "Billing", "started": "2026-11-23T05:30:00"}])
    xlsx = to_xlsx(result)
    ws = load_workbook(io.BytesIO(xlsx))["Departments"]
    assert [(c.value, c.data_type) for c in ws[2]] == [("=1+1", "s")] * 6
    assert ws["E3"].value == datetime(2026, 11, 23, 9, 30) and ws["E3"].is_date  # ISO text stays a time
    assert formulas(xlsx) == []
    assert csv_rows(result)[1] == ["'=1+1"] * 6
    assert to_pdf(result)[:4] == b"%PDF"  # drawn as text, never a crash


def test_csv_header_and_title_neutralised_and_numbers_stay_numbers():
    columns = [Column(key="name", label="=1+1", kind="text"), Column(key="change", label="\x01@x", kind="int")]
    t = Table(key="t", title="T", columns=columns, rows=[{"name": "-12", "change": -12}], total_rows=1, page=1,
              page_size=1)
    rows = csv_rows(sample(tables=[t]))
    assert rows[0] == ["'=1+1", "'@x"]
    assert rows[1] == ["'-12", "-12"]  # a caller's text is neutralised; a number stays a number
    assert csv_rows(sample(tables=[]).model_copy(update={"title": "+cmd"}))[0] == ["'+cmd"]


def test_sheet_names_drop_control_characters_edge_quotes_and_history():
    wb = load_workbook(io.BytesIO(to_xlsx(sample(tables=[table("'Quoted'"), table("a\x01b"), table("History")]))))
    assert wb.sheetnames == ["Quoted", "ab", "History (2)"]


MARKUP = '<b>x</b> & </para><font name="Bogus">'


def test_pdf_text_escapes_markup_and_drops_control_characters():
    assert exporters.pdf_text('<b>x</b> & "q"\x01￿') == '&lt;b&gt;x&lt;/b&gt; &amp; "q"'


def test_pdf_draws_markup_and_control_characters_as_text_everywhere():
    evil = MARKUP + "\x01￿"
    column = Column(key="name", label=evil, kind="text")
    t = Table(key="t", title=evil, columns=[column], rows=[{"name": evil}], total_rows=1, page=1, page_size=1)
    result = sample(tables=[t]).model_copy(update={
        "title": evil, "subtitle": evil, "organisation": evil, "generated_by": evil, "period_label": evil,
        "chips": [evil], "cards": [Card(key="c", label=evil, value=1, display="1", note=evil)],
        "bars": StackedBars(title=evil, series=[Series(key="s", label=evil)],
                            rows=[BarRow(label=evil, values=[1], total=1)]),
        "heatmap": Heatmap(title=evil, rows=[evil], columns=["09:00"], values=[[1]])})
    text = pdf_text(to_pdf(result))
    assert text.count("<b>x</b> &") >= 8  # drawn as text in the title, headings, chips, cards, labels and cells
    assert "&lt;" not in text and "&amp;" not in text  # escaped once, never shown escaped


def test_a_long_bar_label_clips_quickly():
    started = time.monotonic()
    clipped = exporters._clip("x" * 5_000, 142, 8)
    assert time.monotonic() - started < 0.2
    assert clipped.endswith("…") and exporters._width(clipped, 8) <= 142
    assert exporters._clip("Billing", 142, 8) == "Billing"
