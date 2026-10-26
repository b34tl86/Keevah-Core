"""CSV output shared by every export."""
import csv
import io
from collections.abc import Iterable, Iterator, Sequence

# A cell a spreadsheet may run as a formula starts with one of these, once leading spaces are dropped (spreadsheets
# drop them too); the full-width forms are read as formulas as well.
FORMULA_START = ("=", "+", "-", "@", "\uff1d", "\uff0b", "\uff0d", "\uff20")


def csv_safe(value) -> str:
    if value is None:
        return ""
    text = "; ".join(value) if isinstance(value, list) else str(value)
    # Spreadsheet formula injection: neutralise cells that start like a formula.
    starts_like_formula = text[:1] in ("\t", "\r") or text.lstrip()[:1] in FORMULA_START
    return "'" + text if starts_like_formula else text


def csv_lines(header: list[str], rows: Iterable[Sequence]) -> Iterator[str]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    for row in [header, *rows]:
        writer.writerow(row)
        yield buffer.getvalue()
        buffer.seek(0)
        buffer.truncate(0)
