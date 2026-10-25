"""Plain text out of uploaded PDF and Word files, one entry per page."""
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

import docx
import pypdf


class UnsupportedFile(ValueError):
    pass


class UnreadableFile(ValueError):
    """The file is corrupt, empty, or not really the type its name says."""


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
    try:
        reader = pypdf.PdfReader(BytesIO(data))
        return [PageText(n, (page.extract_text() or "").strip()) for n, page in enumerate(reader.pages, start=1)]
    except Exception as exc:  # pypdf raises many types for damaged input
        raise UnreadableFile("This PDF could not be read") from exc


def _docx(data: bytes) -> list[PageText]:
    # Word has no fixed pages, so the whole document is page 1.
    try:
        document = docx.Document(BytesIO(data))
        lines = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                previous = None
                for cell in row.cells:
                    # A merged cell is repeated in row.cells; keep it once.
                    if cell._tc is not previous:
                        lines.append(cell.text)
                    previous = cell._tc
    except Exception as exc:  # zipfile/KeyError/XML errors for damaged or foreign files
        raise UnreadableFile("This Word file could not be read") from exc
    return [PageText(1, "\n".join(line for line in lines if line.strip()).strip())]
