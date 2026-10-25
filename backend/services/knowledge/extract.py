"""Plain text out of uploaded PDF and Word files, one entry per page."""
import zipfile
from io import BytesIO
from pathlib import Path
from typing import NamedTuple

import docx
import pypdf

# A Word file is a zip: a small upload can unpack to gigabytes. These are what its directory may declare.
# (zipfile never unpacks a member past its declared size, so the directory is enough to go on.)
DOCX_MAX_UNPACKED = 150 * 1024 * 1024  # everything, pictures included
DOCX_MAX_UNPACKED_TEXT = 30 * 1024 * 1024  # everything outside word/media/
DOCX_MAX_MEMBERS = 2_000


class UnsupportedFile(ValueError):
    pass


class UnreadableFile(ValueError):
    """The file is corrupt, empty, or not really the type its name says."""


class TooLargeUnpacked(UnreadableFile):
    """A Word file that would unpack to more than we read."""


def check_docx(data: bytes) -> list[zipfile.ZipInfo]:
    """Refuse a Word file whose zip directory declares too much, without unpacking anything. Returns the members."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, ValueError, EOFError) as exc:
        raise UnreadableFile("This Word file could not be read") from exc
    total = sum(m.file_size for m in members)
    text = sum(m.file_size for m in members if not m.filename.startswith("word/media/"))
    if len(members) > DOCX_MAX_MEMBERS or total > DOCX_MAX_UNPACKED or text > DOCX_MAX_UNPACKED_TEXT:
        raise TooLargeUnpacked("This Word file is too large once unpacked")
    return members


def check_upload(data: bytes, suffix: str) -> None:
    """Refuse an upload that isn't what its name says (UnreadableFile), or a Word file too large once unpacked
    (TooLargeUnpacked): a PDF has %PDF- within its first 1,024 bytes; a Word file is a zip with word/document.xml."""
    if suffix == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise UnreadableFile("This isn't a PDF")
    elif suffix == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise UnreadableFile("This isn't a Word file")
        if "word/document.xml" not in {m.filename for m in check_docx(data)}:
            raise UnreadableFile("This isn't a Word file")
    else:
        raise UnsupportedFile(f"Cannot read {suffix or 'this'} files; use PDF or Word (.docx)")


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
    check_docx(data)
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
