import io
import zipfile

import pytest
from openpyxl import Workbook

from backend.services.imports import files
from backend.services.imports.files import ImportFileError, read_table, write_table

COLS = ["Name", "Email", "Notes email"]
REQ = {"Name", "Email"}


def xlsx(rows, extra_sheet=None):
    wb = Workbook()
    ws = wb.active
    for r in rows:
        ws.append(r)
    if extra_sheet:
        wb.create_sheet("Two").append(extra_sheet)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_csv_bom_and_arabic_round_trip():
    data = write_table(COLS, [["نور", "n@x.com", ""]], "csv")
    assert data.startswith(b"\xef\xbb\xbf")
    assert read_table("a.csv", data, COLS, REQ) == [(2, {"Name": "نور", "Email": "n@x.com", "Notes email": ""})]


def test_non_utf8_csv():
    with pytest.raises(ImportFileError, match="Save the file as CSV UTF-8 and try again."):
        read_table("a.csv", "Name,Email\né,x".encode("latin-1"), COLS, REQ)


def test_unknown_extension():
    with pytest.raises(ImportFileError, match=r"Upload a \.csv or \.xlsx file\."):
        read_table("a.txt", b"x", COLS, REQ)


def test_formula_text_stays_text_and_apostrophe_prefix_removed():
    data = b"Name,Email\n=1+1,'=1+1\n'O'Neil,+971\n"
    [(_, row), (_, row2)] = read_table("a.csv", data, COLS, REQ)
    assert row == {"Name": "=1+1", "Email": "=1+1"}
    assert row2 == {"Name": "'O'Neil", "Email": "+971"}


def test_xlsx_formula_reads_cached_value_as_text():
    raw = xlsx([["Name", "Email"], ["=1+1", "a@x.com"]])
    zin = zipfile.ZipFile(io.BytesIO(raw))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as zout:
        for item in zin.infolist():
            body = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                assert b"<f>1+1</f><v></v>" in body or b"<f>1+1</f><v />" in body
                body = body.replace(b"<f>1+1</f><v></v>", b"<f>1+1</f><v>2</v>").replace(
                    b"<f>1+1</f><v />", b"<f>1+1</f><v>2</v>"
                )
            zout.writestr(item, body)
    [(line, row)] = read_table("a.xlsx", out.getvalue(), COLS, REQ)
    assert (line, row["Name"]) == (2, "2")


def test_xlsx_text_cell_with_equals_stays_text_and_numbers_drop_point_zero():
    wb = Workbook()
    ws = wb.active
    ws.append(["Name", "Email"])
    ws.cell(2, 1).value = "=1+1"
    ws.cell(2, 1).data_type = "s"
    ws.cell(2, 2).value = 971.0
    out = io.BytesIO()
    wb.save(out)
    [(_, row)] = read_table("a.xlsx", out.getvalue(), COLS, REQ)
    assert row == {"Name": "=1+1", "Email": "971"}


def test_xlsx_reads_only_first_sheet():
    data = xlsx([["Name", "Email"], ["a", "b"]], extra_sheet=["Name", "Email"])
    assert len(read_table("a.xlsx", data, COLS, REQ)) == 1


def test_headers_match_ignoring_case_and_spaces():
    data = b"NAME, e mail ,notesemail\na,b,c\n"
    [(_, row)] = read_table("a.csv", data, COLS, REQ)
    assert row == {"Name": "a", "Email": "b", "Notes email": "c"}


def test_missing_required_column():
    with pytest.raises(ImportFileError, match="The file has no Email column."):
        read_table("a.csv", b"Name\na\n", COLS, REQ)


def test_row_limit():
    ok = "Name,Email\n" + "a,b\n" * 1000
    assert len(read_table("a.csv", ok.encode(), COLS, REQ)) == 1000
    with pytest.raises(ImportFileError, match="Upload at most 1,000 rows at a time."):
        read_table("a.csv", (ok + "a,b\n").encode(), COLS, REQ)


def test_over_1mb():
    with pytest.raises(ImportFileError, match="The file is over 1 MB."):
        read_table("a.csv", b"x" * (1_048_576 + 1), COLS, REQ)


def test_xlsx_over_20mb_unzipped():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/big.bin", b"\0" * (21 * 1024 * 1024))
    assert len(out.getvalue()) < files.MAX_BYTES
    with pytest.raises(ImportFileError, match="The file is too large to open."):
        read_table("a.xlsx", out.getvalue(), COLS, REQ)


def test_blank_rows_skipped_and_lines_match_spreadsheet():
    csv_data = b"Name,Email\na,b\n\n,\nc,d\n"
    assert [n for n, _ in read_table("a.csv", csv_data, COLS, REQ)] == [2, 5]
    data = xlsx([["Name", "Email"], ["a", "b"], [None, None], ["c", "d"]])
    assert [n for n, _ in read_table("a.xlsx", data, COLS, REQ)] == [2, 4]


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_write_table_neutralises_formulas(fmt):
    raw = write_table(["Name", "Email"], [["=x", "+971"], ["-1", "ok"]], fmt)
    if fmt == "csv":
        text = raw.decode("utf-8-sig")
        assert "'=x" in text and "'+971" in text and "'-1" in text
    else:
        from openpyxl import load_workbook

        ws = load_workbook(io.BytesIO(raw)).active
        assert [c.value for c in ws[2]] == ["'=x", "'+971"]
        assert ws["A3"].value == "'-1"
        assert ws["A2"].data_type == "s"


def test_xlsx_forged_dimension_is_bounded_and_fast():
    import re
    import time

    zin = zipfile.ZipFile(io.BytesIO(xlsx([["Name", "Email"], ["a", "b"]])))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            body = zin.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                body, n = re.subn(rb'<dimension ref="[^"]*"', b'<dimension ref="A1:XFD1048576"', body)
                assert n == 1
                body = body.replace(b'<row r="2"', b'<row r="1048576"').replace(b'r="A2"', b'r="A1048576"').replace(b'r="B2"', b'r="B1048576"')
            zout.writestr(item, body)
    start = time.monotonic()
    with pytest.raises(ImportFileError, match="The file is too large to open."):
        read_table("a.xlsx", out.getvalue(), COLS, REQ)
    assert time.monotonic() - start < 5


def test_zip_that_is_not_a_workbook():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(ImportFileError, match="The file could not be opened."):
        read_table("a.xlsx", out.getvalue(), COLS, REQ)


def test_csv_cell_too_long():
    data = b"Name,Email\n" + b"a" * 200_000 + b",b\n"
    with pytest.raises(ImportFileError, match="A cell in the file is too long."):
        read_table("a.csv", data, COLS, REQ)
