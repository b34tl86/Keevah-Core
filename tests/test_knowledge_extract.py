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
