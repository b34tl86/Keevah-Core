"""Plain text out of uploaded PDF and Word files, one entry per page."""
import posixpath
import zipfile
from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote
from xml.etree import ElementTree

import docx
import pypdf

# A Word file is a zip: a small upload can unpack to gigabytes. These are what its directory may declare.
# (zipfile never unpacks a member past its declared size, so the directory is enough to go on.)
DOCX_MAX_UNPACKED = 150 * 1024 * 1024  # everything, pictures included
DOCX_MAX_UNPACKED_TEXT = 30 * 1024 * 1024  # everything outside word/media/
DOCX_MAX_MEMBERS = 2_000
PACKAGE_RELS = "_rels/.rels"
PACKAGE_RELS_MAX = 1024 * 1024  # the package relationships are a few hundred bytes; never read more than this
CONTENT_TYPES = "[Content_Types].xml"
WORD_MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
OFFICE_DOCUMENT = "/officeDocument"  # the end of the relationship type that names the main document part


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


def main_part(data: bytes) -> str | None:
    """The name of a Word file's main document part, found from the package relationships (_rels/.rels, the
    officeDocument one), as Word does: it is word/document.xml in most files, but not all. None when the file names
    none, one that isn't in the zip, or one that isn't a Word document (by [Content_Types].xml). Call after check_docx."""
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            names = set(archive.namelist())
            info = archive.getinfo(PACKAGE_RELS)
            if info.file_size > PACKAGE_RELS_MAX:
                return None
            root = ElementTree.fromstring(archive.read(info))
            types_info = archive.getinfo(CONTENT_TYPES)
            if types_info.file_size > PACKAGE_RELS_MAX * 4:
                return None
            types = ElementTree.fromstring(archive.read(types_info))
    except (KeyError, zipfile.BadZipFile, ElementTree.ParseError, OSError, ValueError, EOFError):
        return None
    for rel in root:
        if (rel.tag.rpartition("}")[2] != "Relationship" or rel.get("TargetMode") == "External"
                or not (rel.get("Type") or "").endswith(OFFICE_DOCUMENT)):
            continue
        # A target is relative to the package root, or absolute from it.
        target = posixpath.normpath(unquote(rel.get("Target") or "").lstrip("/"))
        if target in names and _content_type(types, target) == WORD_MAIN_TYPE:
            return target
    return None


def _content_type(types: ElementTree.Element, part: str) -> str | None:
    """What [Content_Types].xml says `part` is: its Override, else the Default for its extension."""
    default = None
    for item in types:
        kind = item.tag.rpartition("}")[2]
        if kind == "Override" and (item.get("PartName") or "").lstrip("/") == part:
            return item.get("ContentType")
        if kind == "Default" and (item.get("Extension") or "").lower() == part.rpartition(".")[2].lower():
            default = item.get("ContentType")
    return default


def check_upload(data: bytes, suffix: str) -> None:
    """Refuse an upload that isn't what its name says (UnreadableFile), or a Word file too large once unpacked
    (TooLargeUnpacked): a PDF has %PDF- within its first 1,024 bytes; a Word file is a zip whose package relationships name a main document part that is in it."""
    if suffix == ".pdf":
        if b"%PDF-" not in data[:1024]:
            raise UnreadableFile("This isn't a PDF")
    elif suffix == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise UnreadableFile("This isn't a Word file")
        check_docx(data)
        if main_part(data) is None:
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
