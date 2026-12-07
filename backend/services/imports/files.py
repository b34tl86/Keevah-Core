"""Reading and writing the list files (CSV or Excel) used to upload departments, staff and members.

Everything is read as text: a cell that looks like a formula stays the text it is and is never evaluated.
"""
import csv
import io
import zipfile
from typing import Literal

from openpyxl import Workbook, load_workbook

from backend.services.csv_export import FORMULA_START, csv_safe

MAX_BYTES = 1_048_576
MAX_ROWS = 1000
MAX_UNZIPPED = 20 * 1024 * 1024


class ImportFileError(ValueError):
    """The message is shown to the person who uploaded the file."""


def _key(name: str) -> str:
    return "".join(str(name).split()).lower()


def _unprefix(value: str) -> str:
    # csv_safe writes a ' before a value that starts like a formula; take it off again.
    if value.startswith("'") and value[1:].lstrip()[:1] in FORMULA_START:
        return value[1:]
    return value


def _cell_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _csv_rows(data: bytes):
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFileError("Save the file as CSV UTF-8 and try again.") from None
    reader = csv.reader(io.StringIO(text, newline=""))
    for row in reader:
        yield reader.line_num, row


def _xlsx_rows(data: bytes):
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if sum(i.file_size for i in z.infolist()) > MAX_UNZIPPED:
                raise ImportFileError("The file is too large to open.")
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except zipfile.BadZipFile:
        raise ImportFileError("The file could not be opened. Save it as .xlsx and try again.") from None
    try:
        ws = wb.worksheets[0]
        for index, cells in enumerate(ws.iter_rows(), start=1):
            line = next((c.row for c in cells if getattr(c, "row", None)), index)
            yield line, [_cell_text(c.value) for c in cells]
    finally:
        wb.close()


def read_table(filename: str, data: bytes, columns: list[str], required: set[str]) -> list[tuple[int, dict[str, str]]]:
    name = filename.lower()
    if not name.endswith((".csv", ".xlsx")):
        raise ImportFileError("Upload a .csv or .xlsx file.")
    if len(data) > MAX_BYTES:
        raise ImportFileError("The file is over 1 MB.")
    rows = _csv_rows(data) if name.endswith(".csv") else _xlsx_rows(data)

    wanted = {_key(c): c for c in columns}
    position: dict[str, int] = {}
    out: list[tuple[int, dict[str, str]]] = []
    header_seen = False
    for line, cells in rows:
        if not any(c.strip() for c in cells):
            continue
        if not header_seen:
            header_seen = True
            for i, h in enumerate(cells):
                column = wanted.get(_key(h))
                if column is not None:
                    position.setdefault(column, i)
            for column in columns:
                if column in required and column not in position:
                    raise ImportFileError(f"The file has no {column} column.")
            continue
        if len(out) >= MAX_ROWS:
            raise ImportFileError("Upload at most 1,000 rows at a time.")
        out.append((line, {
            column: _unprefix(cells[i].strip()) if i < len(cells) else ""
            for column, i in position.items()
        }))
    if not header_seen:
        for column in columns:
            if column in required:
                raise ImportFileError(f"The file has no {column} column.")
    return out


def write_table(columns: list[str], rows: list[list[str]], fmt: Literal["csv", "xlsx"]) -> bytes:
    table = [[csv_safe(c) for c in r] for r in [columns, *rows]]
    if fmt == "csv":
        buffer = io.StringIO()
        csv.writer(buffer).writerows(table)
        return buffer.getvalue().encode("utf-8-sig")
    wb = Workbook(write_only=True)
    ws = wb.create_sheet()
    for r in table:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
