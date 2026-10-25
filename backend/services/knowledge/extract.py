"""Plain text out of uploaded PDF and Word files, one entry per page."""
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

import docx
import pypdf


class UnsupportedFile(ValueError):
    pass


class PageText(NamedTuple):
    number: int
    text: str  # "" for a page with no text layer (a scan), so the caller can say it was skipped


def extract_pages(data: bytes, file_name: str) -> list[PageText]:
    suffix = Path(file_name).suffix.lower()
    if suffix == ".pdf":
        return _pdf(data)
    if suffix == ".docx":
        return _docx(data)
    raise UnsupportedFile(f"Cannot read {suffix or 'this'} files; use PDF or Word (.docx)")


def _pdf(data: bytes) -> list[PageText]:
    reader = pypdf.PdfReader(BytesIO(data))
    return [PageText(n, (page.extract_text() or "").strip()) for n, page in enumerate(reader.pages, start=1)]


def _docx(data: bytes) -> list[PageText]:
    # Word has no fixed pages, so the whole document is page 1.
    document = docx.Document(BytesIO(data))
    lines = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            lines.extend(cell.text for cell in row.cells)
    return [PageText(1, "\n".join(line for line in lines if line.strip()).strip())]
