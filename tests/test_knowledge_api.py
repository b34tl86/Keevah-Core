import hashlib
import re
from io import BytesIO

import pytest
from docx import Document

from backend.config import settings
from backend.models import (
    AuditEvent,
    KnowledgeChunk,
    KnowledgeQuestion,
    KnowledgeSource,
)
from backend.services.knowledge import crawl as crawl_module
from backend.services.knowledge import providers, questions
from backend.services.knowledge.crawl import FetchResult
from tests.conftest import make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
DIM = 64


def vector(text):
    v = [0.0] * DIM
    for word in re.findall(r"[a-z0-9]+", text.lower()):
        v[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
    return v


async def fake_embedder(texts):
    return [vector(t) for t in texts]


async def fake_answerer(question, passages):
    return "Yes: " + passages[0].text[:40]


def site_fetcher():
    html = "text/html"

    def page(body, title):
        return f"<html><head><title>{title}</title></head><body>{body}</body></html>".encode()

    pages = {
        "http://acme.example/docs": page('Stainless steel X-200 <a href="/docs/a">more</a>', "Docs"),
        "http://acme.example/docs/a": page("The X-200 ships in two days", "Shipping"),
    }

    async def fetch(url):
        if url in pages:
            return FetchResult(200, html, pages[url], url)
        return FetchResult(404, html, b"", url)

    return fetch


@pytest.fixture(autouse=True)
def fakes(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "knowledge_dir", str(tmp_path))
    monkeypatch.setattr(providers, "embedder", lambda: fake_embedder)
    monkeypatch.setattr(providers, "answerer", lambda model: fake_answerer)
    monkeypatch.setattr(providers, "fetcher", site_fetcher)
    monkeypatch.setattr(crawl_module, "_system_resolver", lambda host: ["93.184.216.34"])


def docx_bytes(text="The X-200 comes in stainless steel."):
    buf = BytesIO()
    doc = Document()
    doc.add_paragraph(text)
    doc.save(buf)
    return buf.getvalue()


def upload(client, name="catalogue.docx", data=None, **params):
    data = docx_bytes() if data is None else data
    return client.post("/api/knowledge/documents", files={"file": (name, data, "application/octet-stream")},
                       headers=H, params=params)


def add_sources(db, tenant, kind, count):
    for i in range(count):
        db.add(KnowledgeSource(tenant_id=tenant.id, kind=kind, title=f"{kind} {i}", url=f"http://x/{i}", status="ready"))
    db.commit()


def test_admin_uploads_a_document_and_sees_it_ready(admin_client, db, tenant):
    response = upload(admin_client)
    assert response.status_code == 201
    assert response.json()["status"] == "reading"
    body = admin_client.get("/api/knowledge").json()
    (doc,) = body["sources"]
    assert doc["title"] == "catalogue.docx" and doc["status"] == "ready" and doc["pages_read"] == 1
    assert body["summary"]["documents"] == 1 and body["summary"]["last_change_at"]
    assert body["has_knowledge"] is True
    pages = admin_client.get(f"/api/knowledge/sources/{doc['id']}/pages").json()
    assert pages[0]["locator"] == "page 1"
    assert admin_client.delete(f"/api/knowledge/sources/{doc['id']}", headers=H).status_code == 204
    assert admin_client.get("/api/knowledge").json()["sources"] == []
    assert db.query(KnowledgeChunk).count() == 0


def test_too_large_wrong_type_and_too_many_documents_are_refused(admin_client, db, tenant):
    too_big = upload(admin_client, data=b"0" * (20 * 1024 * 1024 + 1))
    assert too_big.status_code == 413 and too_big.json()["detail"] == "Documents can be up to 20 MB."
    wrong = upload(admin_client, name="notes.txt", data=b"hello")
    assert wrong.status_code == 415 and wrong.json()["detail"] == "Upload a PDF or Word (.docx) file."
    add_sources(db, tenant, "document", 50)
    full = upload(admin_client)
    assert full.status_code == 409 and full.json()["detail"] == "This organisation already has 50 documents"


def test_viewers_are_refused(viewer_client):
    assert viewer_client.get("/api/knowledge").status_code == 403
    assert viewer_client.post("/api/knowledge/ask", json={"question": "hi"}, headers=H).status_code == 403


def test_another_organisations_source_is_not_found(admin_client, db, tenant):
    other = make_tenant(db, "Other", "other")
    source = KnowledgeSource(tenant_id=other.id, kind="document", title="theirs.pdf", status="ready")
    note = KnowledgeSource(tenant_id=other.id, kind="note", title="theirs", note_text="secret")
    question = KnowledgeQuestion(tenant_id=other.id, normalised_text="q", display_text="q")
    db.add_all([source, note, question])
    db.commit()
    assert admin_client.delete(f"/api/knowledge/sources/{source.id}", headers=H).status_code == 404
    assert admin_client.get(f"/api/knowledge/sources/{source.id}/pages").status_code == 404
    assert admin_client.post(f"/api/knowledge/links/{source.id}/update", headers=H).status_code == 404
    assert admin_client.put(f"/api/knowledge/notes/{note.id}", json={"text": "x"}, headers=H).status_code == 404
    assert admin_client.delete(f"/api/knowledge/notes/{note.id}", headers=H).status_code == 404
    assert admin_client.post(f"/api/knowledge/questions/{question.id}/dismiss", headers=H).status_code == 404
    mine = admin_client.post("/api/knowledge/notes", json={"text": "mine", "question_id": question.id}, headers=H)
    assert mine.status_code == 404
    assert db.get(KnowledgeSource, source.id) is not None
    # an admin's tenant_id parameter is ignored
    assert admin_client.get("/api/knowledge", params={"tenant_id": other.id}).json()["sources"] == []


def test_super_admin_scopes_with_tenant_id(super_admin_client, db, tenant):
    other = make_tenant(db, "Other", "other")
    add_sources(db, other, "document", 1)
    assert super_admin_client.get("/api/knowledge").status_code == 422
    assert super_admin_client.get("/api/knowledge", params={"tenant_id": 9999}).status_code == 404
    assert super_admin_client.get("/api/knowledge", params={"tenant_id": tenant.id}).json()["sources"] == []
    assert len(super_admin_client.get("/api/knowledge", params={"tenant_id": other.id}).json()["sources"]) == 1
    created = upload(super_admin_client, tenant_id=other.id)
    assert created.status_code == 201
    assert db.get(KnowledgeSource, created.json()["id"]).tenant_id == other.id


def test_adding_a_link_reads_it_in_the_background(admin_client, db, tenant):
    bad = admin_client.post("/api/knowledge/links", json={"url": "ftp://acme.example/"}, headers=H)
    assert bad.status_code == 422
    response = admin_client.post("/api/knowledge/links", json={"url": "http://acme.example/docs"}, headers=H)
    assert response.status_code == 201 and response.json()["status"] == "reading"
    (link,) = admin_client.get("/api/knowledge").json()["sources"]
    assert link["status"] == "ready" and link["pages_read"] == 2
    assert link["status_detail"] == "Read 2 pages"
    pages = admin_client.get(f"/api/knowledge/sources/{link['id']}/pages").json()
    assert {p["title"] for p in pages if p["status"] == "read"} == {"Docs", "Shipping"}
    assert admin_client.get("/api/knowledge").json()["summary"]["pages"] == 2
    assert admin_client.post(f"/api/knowledge/links/{link['id']}/update", headers=H).status_code == 202
    assert admin_client.get("/api/knowledge").json()["sources"][0]["pages_read"] == 2
    assert db.query(KnowledgeChunk).filter_by(source_id=link["id"]).count() == 2


def test_an_unreachable_link_is_marked_failed_and_links_are_capped(admin_client, db, tenant):
    admin_client.post("/api/knowledge/links", json={"url": "http://acme.example/missing"}, headers=H)
    (link,) = admin_client.get("/api/knowledge").json()["sources"]
    assert link["status"] == "failed" and link["status_detail"] == "Couldn't reach it"
    add_sources(db, tenant, "link", 9)
    full = admin_client.post("/api/knowledge/links", json={"url": "http://acme.example/docs"}, headers=H)
    assert full.status_code == 409 and full.json()["detail"] == "This organisation already has 10 links"


def test_notes_are_indexed_at_once_and_can_answer_a_question(admin_client, db, tenant):
    q = questions.record(db, tenant.id, "Does the X-200 come in stainless steel?", "voicemail")
    db.commit()
    assert [x["id"] for x in admin_client.get("/api/knowledge").json()["questions"]] == [q.id]
    response = admin_client.post(
        "/api/knowledge/notes", json={"text": "The X-200 comes in stainless steel.", "question_id": q.id}, headers=H)
    assert response.status_code == 201
    note = response.json()
    body = admin_client.get("/api/knowledge").json()
    assert body["questions"] == [] and [n["id"] for n in body["notes"]] == [note["id"]]
    assert body["summary"]["notes"] == 1 and body["has_knowledge"] is True
    db.expire_all()
    assert db.get(KnowledgeQuestion, q.id).answered_by_source_id == note["id"]
    asked = admin_client.post("/api/knowledge/ask", json={"question": "X-200 stainless steel"}, headers=H).json()
    assert asked["found"] is True and asked["answer"].startswith("Yes")
    assert asked["sources"][0]["kind"] == "note"
    edited = admin_client.put(f"/api/knowledge/notes/{note['id']}", json={"text": "Now only in black."}, headers=H)
    assert edited.status_code == 200 and edited.json()["text"] == "Now only in black."
    assert admin_client.delete(f"/api/knowledge/notes/{note['id']}", headers=H).status_code == 204
    assert admin_client.get("/api/knowledge").json()["notes"] == []


def test_note_limits(admin_client, db, tenant):
    assert admin_client.post("/api/knowledge/notes", json={"text": "x" * 1001}, headers=H).status_code == 422
    assert admin_client.post("/api/knowledge/notes", json={"text": "  "}, headers=H).status_code == 422
    add_sources(db, tenant, "note", 100)
    full = admin_client.post("/api/knowledge/notes", json={"text": "one more"}, headers=H)
    assert full.status_code == 409 and full.json()["detail"] == "This organisation already has 100 notes"


def test_dismiss_hides_a_question_until_it_is_asked_again(admin_client, db, tenant):
    q = questions.record(db, tenant.id, "What is the warranty?", "completed")
    db.commit()
    assert admin_client.post(f"/api/knowledge/questions/{q.id}/dismiss", headers=H).status_code == 204
    assert admin_client.get("/api/knowledge").json()["questions"] == []
    db.expire_all()
    questions.record(db, tenant.id, "what is the warranty", "completed")
    db.commit()
    (shown,) = admin_client.get("/api/knowledge").json()["questions"]
    assert shown["times_asked"] == 2


def test_ask_says_when_nothing_matches(admin_client):
    asked = admin_client.post("/api/knowledge/ask", json={"question": "What is the warranty?"}, headers=H)
    assert asked.status_code == 200
    body = asked.json()
    assert body["found"] is False and body["sources"] == [] and isinstance(body["ms"], int)


def test_ask_is_rate_limited(admin_client):
    codes = [admin_client.post("/api/knowledge/ask", json={"question": "warranty?"}, headers=H).status_code
             for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_every_change_is_audited(admin_client, db, tenant):
    doc = upload(admin_client).json()
    admin_client.delete(f"/api/knowledge/sources/{doc['id']}", headers=H)
    link = admin_client.post("/api/knowledge/links", json={"url": "http://acme.example/docs"}, headers=H).json()
    admin_client.post(f"/api/knowledge/links/{link['id']}/update", headers=H)
    admin_client.delete(f"/api/knowledge/sources/{link['id']}", headers=H)
    note = admin_client.post("/api/knowledge/notes", json={"text": "Secret price list"}, headers=H).json()
    admin_client.put(f"/api/knowledge/notes/{note['id']}", json={"text": "Secret price list v2"}, headers=H)
    admin_client.delete(f"/api/knowledge/notes/{note['id']}", headers=H)
    q = questions.record(db, tenant.id, "Where are you?", "completed")
    db.commit()
    admin_client.post(f"/api/knowledge/questions/{q.id}/dismiss", headers=H)
    db.expire_all()
    events = {e.action: e for e in db.query(AuditEvent).filter(AuditEvent.action.like("knowledge.%"))}
    assert set(events) == {
        "knowledge.document_added", "knowledge.document_removed", "knowledge.link_added",
        "knowledge.link_updated", "knowledge.link_removed", "knowledge.note_added",
        "knowledge.note_edited", "knowledge.note_removed", "knowledge.question_dismissed",
    }
    assert events["knowledge.document_added"].details == {"title": "catalogue.docx"}
    assert events["knowledge.link_added"].details == {"url": "http://acme.example/docs"}
    assert all(e.tenant_id == tenant.id for e in events.values())
    assert "Secret" not in str([e.details for e in events.values()])


def test_questions_are_redacted_grouped_and_listed_most_asked_first(db, tenant):
    assert questions.redact("Is order 4471 from jo@x.com, +971 50 123 4567 shipped?") == "Is order … from …, … shipped?"
    assert questions.normalise("  Does it   fit, really?! ") == "does it fit really"
    a = questions.record(db, tenant.id, "Where is order 4471?", "completed")
    questions.record(db, tenant.id, "where is order 9982", "completed")
    questions.record(db, tenant.id, "Opening hours?", "completed")
    db.commit()
    assert a.display_text == "Where is order …?" and a.times_asked == 2
    assert [q.display_text for q in questions.open_questions(db, tenant.id)] == ["Where is order …?", "Opening hours?"]
