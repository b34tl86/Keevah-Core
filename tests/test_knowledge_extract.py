import functools
from io import BytesIO

import pytest
from docx import Document

from backend.models import (
    KnowledgeChunk,
    KnowledgePage,
    KnowledgeQuestion,
    KnowledgeSource,
)
from backend.services.knowledge import extract, storage
from tests.conftest import make_tenant


def _pdf_with_text_and_blank_page() -> bytes:
    """A hand-written two-page PDF: page 1 has text, page 2 is blank (like a scanned image page)."""
    stream = b"BT /F1 12 Tf 72 700 Td (Stainless steel option) Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 6 0 R] /Count 2 >>",
        (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
         b"/Resources << /Font << /F1 5 0 R >> >> >>"),
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref_at)
    return out


def test_pdf_pages_come_out_in_order_with_blank_image_pages_empty():
    pages = extract.extract_pages(_pdf_with_text_and_blank_page(), "Brochure.PDF")
    assert [(p.number, p.text) for p in pages] == [(1, "Stainless steel option"), (2, "")]


def test_docx_paragraphs_join_into_one_page():
    doc = Document()
    doc.add_paragraph("Warranty is two years")
    buf = BytesIO()
    doc.save(buf)
    pages = extract.extract_pages(buf.getvalue(), "terms.docx")
    assert [(p.number, p.text) for p in pages] == [(1, "Warranty is two years")]


def test_corrupt_pdf_is_unreadable():
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(b"%PDF-1.4 garbage", "broken.pdf")


def test_empty_file_is_unreadable():
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(b"", "empty.pdf")
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(b"", "empty.docx")


def test_a_zip_that_is_not_a_word_file_is_unreadable():
    import zipfile

    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(buf.getvalue(), "fake.docx")
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(b"not a zip at all", "fake.docx")


def test_docx_merged_table_cells_appear_once():
    doc = Document()
    table = doc.add_table(rows=1, cols=3)
    merged = table.cell(0, 0).merge(table.cell(0, 1))
    merged.text = "Delivery within ten days"
    table.cell(0, 2).text = "Free"
    buf = BytesIO()
    doc.save(buf)
    (page,) = extract.extract_pages(buf.getvalue(), "terms.docx")
    assert page.text.count("Delivery within ten days") == 1
    assert "Free" in page.text


def test_unsupported_extension_is_refused():
    with pytest.raises(extract.UnsupportedFile):
        extract.extract_pages(b"data", "prices.xlsx")


def test_files_are_stored_encrypted_and_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(storage.settings, "knowledge_dir", str(tmp_path))
    plain = b"Our secret price list"
    path = storage.save(3, 7, "../prices.pdf", plain)
    assert path.is_file() and tmp_path in path.parents
    assert plain not in path.read_bytes()
    assert storage.load(path) == plain
    storage.delete(path)
    assert not path.exists()
    storage.delete(path)  # deleting twice is harmless


def test_models_cascade_from_the_organisation(db):
    tenant = make_tenant(db)
    source = KnowledgeSource(tenant_id=tenant.id, kind="document", title="Brochure", bytes=10, status="ready")
    db.add(source)
    db.commit()
    db.add_all([
        KnowledgePage(source_id=source.id, tenant_id=tenant.id, locator="page 1", status="read"),
        KnowledgeChunk(source_id=source.id, tenant_id=tenant.id, ordinal=0, text="Stainless", locator="page 1"),
        KnowledgeQuestion(tenant_id=tenant.id, normalised_text="do you do steel", display_text="Do you do steel?",
                          answered_by_source_id=source.id),
    ])
    db.commit()
    db.delete(tenant)
    db.commit()
    for model in (KnowledgeSource, KnowledgePage, KnowledgeChunk, KnowledgeQuestion):
        assert db.query(model).count() == 0


# ---- final fix pass B ----------------------------------------------------

MB = 1024 * 1024


def _docx_bytes(text="Warranty is two years") -> bytes:
    doc = Document()
    doc.add_paragraph(text)
    buf = BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _rezip(base: bytes, replace: dict[str, bytes] | None = None, declare: dict[str, int] | None = None) -> bytes:
    """A copy of a zip with members replaced or added, and with sizes the central directory claims (declare)."""
    import zipfile

    replace, declare = replace or {}, declare or {}
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(base)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            dst.writestr(info.filename, replace.pop(info.filename, src.read(info.filename)))
        for name, data in replace.items():
            dst.writestr(name, data)
        for info in dst.infolist():
            if info.filename in declare:
                info.file_size = declare[info.filename]  # written to the central directory on close
    return out.getvalue()


@functools.cache
def hunters_bomb() -> bytes:
    """Hunter's case: a small .docx whose word/document.xml is 50 MB of zeros once unpacked."""
    return _rezip(_docx_bytes(), replace={"word/document.xml": b"\0" * (50 * 1000 * 1000)})


def test_zipfile_never_unpacks_a_member_past_its_declared_size():
    """The size check trusts the zip's directory, so this must hold: a member that claims to be small but whose
    stream inflates far more is stopped at its claimed size (and fails its checksum), never expanded."""
    import zipfile

    data = _rezip(_docx_bytes(), replace={"word/document.xml": b"\0" * (10 * MB)},
                  declare={"word/document.xml": 1000})
    with zipfile.ZipFile(BytesIO(data)) as z:
        assert z.getinfo("word/document.xml").file_size == 1000
        got = 0
        with pytest.raises(zipfile.BadZipFile), z.open("word/document.xml") as member:
            while chunk := member.read(64 * 1024):
                got += len(chunk)
        assert got <= 1000
    with pytest.raises(extract.UnreadableFile):
        extract.extract_pages(data, "liar.docx")


def test_a_word_file_that_unpacks_too_large_is_refused_before_it_is_read(monkeypatch):
    bomb = hunters_bomb()
    assert len(bomb) < 200 * 1024
    monkeypatch.setattr(extract.docx, "Document", lambda *_: pytest.fail("python-docx must not open it"))
    with pytest.raises(extract.TooLargeUnpacked):
        extract.check_docx(bomb)
    with pytest.raises(extract.TooLargeUnpacked):
        extract.extract_pages(bomb, "bomb.docx")
    assert issubclass(extract.TooLargeUnpacked, extract.UnreadableFile)


def test_the_word_unpacked_limits_are_150_mb_in_all_30_mb_outside_media_and_2000_members():
    import zipfile

    base = _rezip(_docx_bytes(), replace={"word/media/image1.png": b"png"})
    with zipfile.ZipFile(BytesIO(base)) as z:
        members = z.infolist()
    total = sum(m.file_size for m in members)
    outside = sum(m.file_size for m in members if not m.filename.startswith("word/media/"))
    document = next(m.file_size for m in members if m.filename == "word/document.xml")

    def refused(**kw) -> bool:
        try:
            extract.check_docx(_rezip(base, **kw))
        except extract.TooLargeUnpacked:
            return True
        return False

    image = "word/media/image1.png"
    assert not refused(declare={image: 150 * MB - (total - 3)})  # exactly 150 MB in all
    assert refused(declare={image: 150 * MB - (total - 3) + 1})
    assert not refused(declare={"word/document.xml": 30 * MB - (outside - document)})  # exactly 30 MB outside media
    assert refused(declare={"word/document.xml": 30 * MB - (outside - document) + 1})
    assert not refused(replace={f"word/extra{i}.xml": b"x" for i in range(2000 - len(members))})  # 2,000 members
    assert refused(replace={f"word/extra{i}.xml": b"x" for i in range(2001 - len(members))})


def test_a_normal_word_file_passes_the_check_and_reads():
    data = _docx_bytes()
    extract.check_docx(data)
    assert [p.text for p in extract.extract_pages(data, "terms.docx")] == ["Warranty is two years"]


def _pdf_with_compressed_page(padding: int) -> bytes:
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(300, 300)
    font = writer._add_object(DictionaryObject({
        NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica")}))
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    content = DecodedStreamObject()
    content.set_data(b"BT /F1 12 Tf 10 10 Td (Warranty is two years) Tj ET\n" + b" " * padding)
    page[NameObject("/Contents")] = writer._add_object(content.flate_encode())
    buf = BytesIO()
    writer.write(buf)
    return buf.getvalue()


def test_a_pdf_page_that_inflates_past_pypdfs_cap_is_refused_not_expanded():
    import pypdf

    assert pypdf.get_configuration().zlib_maximum_output_length == 75_000_000  # the installed per-stream cap
    data = _pdf_with_compressed_page(200_000)  # a 1 KB file whose page inflates to about 200 KB
    assert len(data) < 2048
    assert [p.text for p in extract.extract_pages(data, "fine.pdf")] == ["Warranty is two years"]
    with pypdf.apply_configuration(zlib_maximum_output_length=10_000), pytest.raises(extract.UnreadableFile):
        extract.extract_pages(data, "bomb.pdf")


def _main_part_moved(new_name: str, *, absolute: bool = False, text: str = "Warranty is two years") -> bytes:
    """A Word file whose main document part isn't word/document.xml, as some generators write them: the package
    relationships (_rels/.rels) name where it is."""
    import zipfile

    base = _docx_bytes(text)
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(base)) as src, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            data = src.read(info.filename)
            name = info.filename
            if name == "word/document.xml":
                name = new_name
            elif name == "word/_rels/document.xml.rels":
                name = new_name.replace("word/", "word/_rels/") + ".rels"
            elif name == "_rels/.rels":
                data = data.replace(b'Target="word/document.xml"',
                                    b'Target="%s"' % (b"/" + new_name.encode() if absolute else new_name.encode()))
            elif name == "[Content_Types].xml":
                data = data.replace(b"/word/document.xml", b"/" + new_name.encode())
            dst.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("absolute", [False, True])
def test_a_word_file_whose_main_part_is_elsewhere_is_accepted_and_read(absolute):
    data = _main_part_moved("word/main-document.xml", absolute=absolute)

    extract.check_upload(data, ".docx")

    assert [(p.number, p.text) for p in extract.extract_pages(data, "moved.docx")] == [(1, "Warranty is two years")]


def test_a_word_file_whose_relationships_name_no_such_part_is_refused():
    import zipfile

    data = _main_part_moved("word/main-document.xml")
    out = BytesIO()
    with zipfile.ZipFile(BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            body = src.read(info.filename)
            if info.filename == "_rels/.rels":
                body = body.replace(b"word/main-document.xml", b"word/nothing-here.xml")
            dst.writestr(info.filename, body)
    for bad in (out.getvalue(), _rezip(_docx_bytes(), replace={"_rels/.rels": b"<Relationships/>"}),
                _rezip(_docx_bytes(), replace={"_rels/.rels": b"not xml"})):
        with pytest.raises(extract.UnreadableFile):
            extract.check_upload(bad, ".docx")


def test_a_moved_main_part_does_not_get_around_the_size_checks():
    data = _rezip(_main_part_moved("word/main-document.xml"), declare={"word/main-document.xml": 50 * MB})

    with pytest.raises(extract.TooLargeUnpacked):
        extract.check_upload(data, ".docx")


def _other_package(main: str, content_type: str) -> bytes:
    """An Office package that isn't a Word file (a spreadsheet, a slide deck), or one that says its main part is
    something else entirely."""
    import zipfile

    out = BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("_rels/.rels", '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   f'relationships/officeDocument" Target="{main}"/></Relationships>')
        z.writestr("[Content_Types].xml", '<Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   f'content-types"><Override PartName="/{main}" ContentType="{content_type}"/></Types>')
        z.writestr(main, b"<x/>") if main != "[Content_Types].xml" else None
    return out.getvalue()


@pytest.mark.parametrize("main, content_type", [
    ("xl/workbook.xml", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"),
    ("ppt/presentation.xml", "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"),
    ("word/document.xml", "application/vnd.ms-word.document.macroEnabled.main+xml"),
    ("[Content_Types].xml", "application/xml"),
])
def test_a_package_that_is_not_a_word_document_is_refused(main, content_type):
    with pytest.raises(extract.UnreadableFile):
        extract.check_upload(_other_package(main, content_type), ".docx")
