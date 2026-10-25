import asyncio
import hashlib
import re
from io import BytesIO

import numpy as np
import pytest
from docx import Document
from sqlalchemy import select

from backend.config import settings
from backend.models import KnowledgeChunk, KnowledgePage, KnowledgeSource
from backend.services.knowledge import index, storage
from backend.services.knowledge.extract import PageText
from tests.conftest import make_tenant

DIM = 64


def vector(text: str) -> list[float]:
    v = [0.0] * DIM
    for word in re.findall(r"[a-z]+", text.lower()):
        v[int(hashlib.md5(word.encode()).hexdigest(), 16) % DIM] += 1.0
    return v


async def fake(texts):
    return [vector(t) for t in texts]


async def broken(texts):
    raise RuntimeError("embedding service down")


def add_source(db, tenant, **kw):
    kw.setdefault("kind", "note")
    kw.setdefault("title", "Source")
    source = KnowledgeSource(tenant_id=tenant.id, **kw)
    db.add(source)
    db.commit()
    return source


def add_chunk(db, source, text, locator="page 1", model=None):
    db.add(KnowledgeChunk(
        source_id=source.id, tenant_id=source.tenant_id, ordinal=0, text=text, locator=locator,
        embedding=np.asarray(vector(text), dtype=np.float32).tobytes(),
        embedding_model=model or index.embedding_tag(),
    ))
    db.commit()


def test_chunks_respect_target_and_overlap():
    words = [f"w{i}" for i in range(1000)]
    chunks = index.chunk_text(" ".join(words))
    assert len(chunks) == 3
    first, second = chunks[0].split(), chunks[1].split()
    assert len(first) == 400
    assert first[-40:] == second[:40]
    assert index.chunk_text("   ") == []
    assert index.chunk_text("just a few words") == ["just a few words"]


async def test_indexing_a_document_writes_chunks_and_pages(db, tmp_path, monkeypatch):
    monkeypatch.setattr(storage.settings, "knowledge_dir", str(tmp_path))
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", title="Terms", file_name="terms.docx", status="reading")
    doc = Document()
    doc.add_paragraph("Warranty is two years")
    buf = BytesIO()
    doc.save(buf)
    storage.save(tenant.id, source.id, "terms.docx", buf.getvalue())

    await index.index_source(db, source.id, fake)

    db.refresh(source)
    assert source.status == "ready" and source.pages_read == 1 and source.pages_skipped == 0
    assert source.read_at is not None
    chunks = db.query(KnowledgeChunk).filter_by(source_id=source.id).all()
    assert [c.locator for c in chunks] == ["page 1"]
    assert chunks[0].embedding_model == index.embedding_tag()
    assert len(np.frombuffer(chunks[0].embedding, dtype=np.float32)) == DIM
    assert db.query(KnowledgePage).filter_by(source_id=source.id, status="read").count() == 1


async def test_image_only_pages_are_reported(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.pdf")
    await index.index_source(db, source.id, fake, pages=[(1, "text about steel"), (2, "")])
    db.refresh(source)
    assert source.status == "partial"
    assert source.status_detail == "Couldn't read page 2 (an image)"
    assert (source.pages_read, source.pages_skipped) == (1, 1)
    failed = db.query(KnowledgePage).filter_by(source_id=source.id, status="failed").one()
    assert failed.locator == "page 2" and failed.reason == "an image"


async def test_several_image_pages_are_listed(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.pdf")
    pages = [(1, "a"), (2, ""), (3, "b"), (4, "")]
    await index.index_source(db, source.id, fake, pages=[PageText(*p) for p in pages])
    db.refresh(source)
    assert source.status_detail == "Couldn't read pages 2, 4 (images)"


async def test_all_images_is_failed_with_no_chunks(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.pdf")
    await index.index_source(db, source.id, fake, pages=[(1, ""), (2, "")])
    db.refresh(source)
    assert source.status == "failed"
    assert source.status_detail == "Couldn't read any page (images only)"
    assert db.query(KnowledgeChunk).filter_by(source_id=source.id).count() == 0


async def test_an_unreadable_file_is_marked_failed(db, tmp_path, monkeypatch):
    monkeypatch.setattr(storage.settings, "knowledge_dir", str(tmp_path))
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="bad.pdf")
    storage.save(tenant.id, source.id, "bad.pdf", b"%PDF-1.4 garbage")
    await index.index_source(db, source.id, fake)
    db.refresh(source)
    assert source.status == "failed" and source.status_detail == "Couldn't read this file"


async def test_a_note_is_one_chunk_and_a_link_uses_its_locators(db):
    tenant = make_tenant(db)
    note = add_source(db, tenant, note_text="We close on Fridays")
    await index.index_source(db, note.id, fake)
    chunk = db.query(KnowledgeChunk).filter_by(source_id=note.id).one()
    assert chunk.locator == "note" and chunk.text == "We close on Fridays"
    db.refresh(note)
    assert note.status == "ready"

    link = add_source(db, tenant, kind="link", url="https://example.com")
    await index.index_source(db, link.id, fake, pages=[("https://example.com/a", "Page a text")])
    assert db.query(KnowledgeChunk).filter_by(source_id=link.id).one().locator == "https://example.com/a"


async def test_embedding_is_batched_in_32s(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.pdf")
    sizes = []

    async def spy(texts):
        sizes.append(len(texts))
        return await fake(texts)

    pages = [(n, f"word{n} " * 5) for n in range(1, 71)]
    await index.index_source(db, source.id, spy, pages=pages)
    assert sizes == [32, 32, 6]


async def test_search_returns_notes_first_then_best_matches(db):
    tenant = make_tenant(db)
    doc = add_source(db, tenant, kind="document", title="Brochure")
    note = add_source(db, tenant, title="Steel note")
    add_chunk(db, doc, "stainless steel finish options", "page 1")
    add_chunk(db, doc, "stainless steel stainless steel", "page 2")
    add_chunk(db, note, "we offer stainless on request and other things too", "note")
    results = await index.search(db, tenant.id, "stainless steel", fake, floor=0.2)
    assert results[0].kind == "note"
    assert {r.locator for r in results} == {"note", "page 1", "page 2"}
    rest = [r.score for r in results[1:]]
    assert rest == sorted(rest, reverse=True)
    assert results[0].source_title == "Steel note" and results[0].source_id == note.id
    assert len(await index.search(db, tenant.id, "stainless steel", fake, k=2, floor=0.2)) == 2


async def test_search_returns_nothing_below_the_floor(db):
    tenant = make_tenant(db)
    doc = add_source(db, tenant, kind="document")
    add_chunk(db, doc, "stainless steel finish options")
    assert await index.search(db, tenant.id, "parking", fake) == []


async def test_search_never_crosses_organisations(db):
    mine, other = make_tenant(db), make_tenant(db, "Other", "other")
    add_chunk(db, add_source(db, other, title="Theirs"), "stainless steel")
    assert await index.search(db, mine.id, "stainless steel", fake) == []
    assert len(await index.search(db, other.id, "stainless steel", fake)) == 1


async def test_search_ignores_chunks_from_another_embedding_model(db):
    tenant = make_tenant(db)
    add_chunk(db, add_source(db, tenant), "stainless steel", model="old-model")
    assert await index.search(db, tenant.id, "stainless steel", fake) == []


def test_has_knowledge_means_search_would_find_something(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, status="reading")
    assert index.has_knowledge(db, tenant.id) is False
    add_chunk(db, source, "old model", model="some-other-model")
    assert index.has_knowledge(db, tenant.id) is False
    add_chunk(db, source, "current model")
    assert index.has_knowledge(db, tenant.id) is True
    assert index.has_knowledge(db, make_tenant(db, "Other", "other").id) is False


async def test_a_link_with_only_empty_pages_is_not_called_images(db):
    tenant = make_tenant(db)
    link = add_source(db, tenant, kind="link", url="https://example.com")
    await index.index_source(db, link.id, fake, pages=[("page one", "")])
    db.refresh(link)
    assert link.status_detail == "Couldn't read any page"


async def test_documents_are_parsed_off_the_event_loop(db, tmp_path, monkeypatch):
    import threading

    monkeypatch.setattr(storage.settings, "knowledge_dir", str(tmp_path))
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.docx")
    storage.save(tenant.id, source.id, "a.docx", b"anything")
    seen = []

    def spy(data, name):
        seen.append(threading.current_thread())
        return [PageText(1, "steel")]

    monkeypatch.setattr(index, "extract_pages", spy)
    await index.index_source(db, source.id, fake)
    assert seen and seen[0] is not threading.main_thread()


async def test_a_failed_reindex_keeps_no_chunks(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, note_text="Old and good", status="ready")
    add_chunk(db, source, "Old and good", "note")
    await index.index_source(db, source.id, broken)
    db.refresh(source)
    assert source.status == "failed"
    assert db.query(KnowledgeChunk).filter_by(source_id=source.id).count() == 0
    assert db.query(KnowledgePage).filter_by(source_id=source.id).count() == 0


async def test_run_in_background_logs_errors_and_keeps_a_reference(caplog):
    async def boom():
        raise RuntimeError("kaboom")

    task = index.run_in_background(boom())
    assert task in index._background_tasks
    await __import__("asyncio").wait([task])
    await __import__("asyncio").sleep(0)
    assert task not in index._background_tasks
    assert "kaboom" in caplog.text


async def test_a_source_deleted_during_indexing_is_left_alone(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant, note_text="Gone soon")
    source_id = source.id

    async def delete_then_fail(texts):
        db.delete(db.get(KnowledgeSource, source_id))
        db.commit()
        raise RuntimeError("embedding service down")

    await index.index_source(db, source_id, delete_then_fail)
    assert db.get(KnowledgeSource, source_id) is None


async def test_link_status_never_mentions_images(db):
    tenant = make_tenant(db)
    link = add_source(db, tenant, kind="link", url="https://example.com")
    await index.index_source(db, link.id, fake, pages=[("https://example.com/a", "text"), ("https://example.com/b", "")])
    db.refresh(link)
    assert link.status == "partial" and link.status_detail == "Couldn't read 1 page"

    other = add_source(db, tenant, kind="link", url="https://example.org")
    await index.index_source(db, other.id, fake, pages=[("https://example.org/a", ""), ("https://example.org/b", "")])
    db.refresh(other)
    assert other.status == "failed" and other.status_detail == "Couldn't read any page"


async def test_a_link_page_with_no_text_says_so(db):
    tenant = make_tenant(db)
    link = add_source(db, tenant, kind="link", url="https://example.com")
    await index.index_source(db, link.id, fake, pages=[
        ("https://example.com", "Opening hours are nine to five"), ("https://example.com/app", ""),
    ])
    db.refresh(link)
    assert link.status == "partial" and link.status_detail == "Couldn't read 1 page"
    failed = db.query(KnowledgePage).filter_by(source_id=link.id, status="failed").one()
    assert failed.locator == "https://example.com/app" and failed.reason == "no text on the page"


# ---- final fix pass B ----------------------------------------------------


def _on_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _old_search(db, tenant_id, q, *, k, floor):
    """The search as it was before the scan was split from loading text: the reference for same-results."""
    rows = db.execute(
        select(KnowledgeChunk, KnowledgeSource)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(KnowledgeChunk.tenant_id == tenant_id, KnowledgeSource.tenant_id == tenant_id,
               KnowledgeChunk.embedding_model == index.embedding_tag(), KnowledgeChunk.embedding.is_not(None))
    ).all()
    if not rows:
        return []
    matrix = np.stack([np.frombuffer(chunk.embedding, dtype=np.float32) for chunk, _ in rows])
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0
    scores = matrix @ q / (norms * np.linalg.norm(q))
    found = [index.Passage(chunk.text, source.id, source.title, source.kind, chunk.locator, float(score))
             for (chunk, source), score in zip(rows, scores) if score >= floor]
    found.sort(key=lambda p: p.score, reverse=True)
    found.sort(key=lambda p: p.kind != "note")
    return found[:k]


async def test_search_gives_the_same_results_as_before(db):
    tenant = make_tenant(db)
    doc = add_source(db, tenant, kind="document", title="Brochure")
    link = add_source(db, tenant, kind="link", title="acme.example")
    note = add_source(db, tenant, title="Note")
    for i, text in enumerate([
        "stainless steel finish options", "stainless steel stainless steel", "warranty is two years on steel",
        "delivery to dubai takes two days", "opening hours nine to five", "steel pump sizes and steel flanges",
    ]):
        add_chunk(db, doc, text, f"page {i + 1}")
    add_chunk(db, link, "free delivery across the emirates", "https://acme.example/delivery")
    add_chunk(db, link, "stainless pumps for food plants", "https://acme.example/food")
    add_chunk(db, note, "we offer stainless on request", "note")
    add_chunk(db, note, "warranty is three years from october", "note")
    for question in ("stainless steel", "warranty years", "delivery dubai", "parking", "steel"):
        for k, floor in ((5, 0.2), (2, 0.2), (5, 0.5), (10, 0.0)):
            q = np.asarray(vector(question), dtype=np.float32)
            if not np.linalg.norm(q):
                continue
            got = await index.search(db, tenant.id, question, fake, k=k, floor=floor)
            assert got == _old_search(db, tenant.id, q, k=k, floor=floor), (question, k, floor)


async def test_search_decrypts_only_the_passages_it_returns(db, monkeypatch):
    from backend.models import types as model_types

    tenant = make_tenant(db)
    doc = add_source(db, tenant, kind="document", title="Brochure")
    for i in range(8):
        add_chunk(db, doc, f"stainless steel option {i}", f"page {i + 1}")
    decrypted = []
    real = model_types.decrypt_value
    monkeypatch.setattr(model_types, "decrypt_value", lambda value: decrypted.append(value) or real(value))
    results = await index.search(db, tenant.id, "stainless steel", fake, k=2, floor=0.2)
    assert [r.text[:22] for r in results] == ["stainless steel option"] * 2
    assert len(decrypted) == 2


async def test_the_search_scan_runs_off_the_event_loop_in_its_own_session(db, monkeypatch):
    tenant = make_tenant(db)
    add_chunk(db, add_source(db, tenant), "stainless steel")
    seen = []
    original = index.search_with_vector

    def spy(session, *args, **kwargs):
        seen.append((_on_event_loop(), session is db))
        return original(session, *args, **kwargs)

    monkeypatch.setattr(index, "search_with_vector", spy)
    results = await index.search(db, tenant.id, "stainless steel", fake, floor=0.2)
    assert seen == [(False, False)] and len(results) == 1


async def test_the_gemini_embedder_asks_for_its_task_type_at_768_dimensions(monkeypatch):
    from types import SimpleNamespace

    built, calls = [], []

    class Models:
        async def embed_content(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[0.5, 0.25]) for _ in kwargs["contents"]])

    class Client:
        def __init__(self, **kwargs):
            built.append(kwargs)
            self.aio = SimpleNamespace(models=Models())

    monkeypatch.setattr(index.genai, "Client", Client)
    embed = index.gemini_embedder("key", "gemini-embedding-001", "RETRIEVAL_DOCUMENT")
    assert await embed(["a", "b"]) == [[0.5, 0.25], [0.5, 0.25]]
    (call,) = calls
    assert call["model"] == "gemini-embedding-001" and call["contents"] == ["a", "b"]
    assert call["config"].task_type == "RETRIEVAL_DOCUMENT"
    assert call["config"].output_dimensionality == 768 == index.EMBED_DIMENSIONS
    assert built[0]["http_options"].timeout == index.EMBED_TIMEOUT_MS
    await index.gemini_embedder("key", "gemini-embedding-001", "RETRIEVAL_QUERY")(["q"])
    assert calls[1]["config"].task_type == "RETRIEVAL_QUERY"


def test_documents_and_questions_each_have_one_embedder_per_key_and_model(monkeypatch):
    from backend.services.knowledge import providers

    built = []
    monkeypatch.setattr(index, "gemini_embedder", lambda key, model, task: built.append((model, task)) or object())
    monkeypatch.setattr(providers, "_embedders", {})
    assert providers.document_embedder() is providers.document_embedder()
    assert providers.question_embedder() is providers.question_embedder()
    assert providers.document_embedder() is not providers.question_embedder()
    model = settings.gemini_embedding_model
    assert built == [(model, "RETRIEVAL_DOCUMENT"), (model, "RETRIEVAL_QUERY")]


async def test_chunks_are_tagged_with_the_model_and_size_that_made_them(db, monkeypatch):
    monkeypatch.setattr(settings, "gemini_embedding_model", "gemini-embedding-001")
    assert index.embedding_tag() == "gemini-embedding-001@768"
    tenant = make_tenant(db)
    note = add_source(db, tenant, note_text="We close on Fridays")
    await index.index_source(db, note.id, fake)
    assert db.query(KnowledgeChunk).filter_by(source_id=note.id).one().embedding_model == "gemini-embedding-001@768"


async def test_chunks_from_before_the_768_tag_are_ignored(db):
    tenant = make_tenant(db)
    source = add_source(db, tenant)
    add_chunk(db, source, "stainless steel", model=settings.gemini_embedding_model)  # the old scheme's tag
    assert index.has_knowledge(db, tenant.id) is False
    assert await index.search(db, tenant.id, "stainless steel", fake, floor=0.0) == []
    q = np.asarray(vector("stainless steel"), dtype=np.float32)
    assert index.search_with_vector(db, tenant.id, q, floor=0.0) == []


async def test_the_floor_comes_from_the_setting(db, monkeypatch):
    tenant = make_tenant(db)
    add_chunk(db, add_source(db, tenant, kind="document"), "stainless steel finish options")  # scores about 0.71
    q = np.asarray(vector("stainless steel"), dtype=np.float32)
    monkeypatch.setattr(settings, "knowledge_relevance_floor", 0.8)
    assert await index.search(db, tenant.id, "stainless steel", fake) == []
    assert index.search_with_vector(db, tenant.id, q) == []
    monkeypatch.setattr(settings, "knowledge_relevance_floor", 0.6)
    assert len(await index.search(db, tenant.id, "stainless steel", fake)) == 1
    assert len(index.search_with_vector(db, tenant.id, q)) == 1


async def test_a_word_zip_bomb_saved_before_the_check_fails_plainly(db, tmp_path, monkeypatch):
    from tests.test_knowledge_extract import hunters_bomb

    monkeypatch.setattr(storage.settings, "knowledge_dir", str(tmp_path))
    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="bomb.docx", status="reading")
    storage.save(tenant.id, source.id, "bomb.docx", hunters_bomb())
    assert await index.index_source(db, source.id, fake) is False
    db.refresh(source)
    assert source.status == "failed" and source.status_detail == "Couldn't read: too large once unpacked"
    assert db.query(KnowledgeChunk).filter_by(source_id=source.id).count() == 0


def _busy() -> Exception:
    from google.genai import errors

    return errors.ClientError(429, {"error": {"code": 429, "message": "Resource exhausted", "status": "RESOURCE_EXHAUSTED"}})


def _unavailable() -> Exception:
    from google.genai import errors

    return errors.ServerError(503, {"error": {"code": 503, "message": "Unavailable", "status": "UNAVAILABLE"}})


def _failing(errors_first: list[Exception]):
    """An embedder that raises each of these in turn, then works. Counts its calls."""
    calls = []

    async def embed(texts):
        calls.append(len(texts))
        if len(calls) <= len(errors_first):
            raise errors_first[len(calls) - 1]
        return await fake(texts)

    return embed, calls


@pytest.fixture
def sleeps(monkeypatch):
    waited = []

    async def no_wait(seconds):
        waited.append(seconds)

    monkeypatch.setattr(index, "_sleep", no_wait)
    return waited


async def test_an_index_embed_retries_a_busy_or_unavailable_gemini(db, sleeps):
    tenant = make_tenant(db)
    source = add_source(db, tenant, note_text="We close on Fridays")
    embed, calls = _failing([_busy(), _unavailable()])
    assert await index.index_source(db, source.id, embed) is True
    db.refresh(source)
    assert source.status == "ready" and len(calls) == 3 and sleeps == [1, 3]
    assert db.query(KnowledgeChunk).filter_by(source_id=source.id).count() == 1


async def test_an_index_embed_retries_a_timeout_and_each_batch_on_its_own(db, sleeps):
    import httpx

    tenant = make_tenant(db)
    source = add_source(db, tenant, kind="document", file_name="a.pdf")
    pages = [(n, f"word{n} " * 5) for n in range(1, 41)]  # two batches: 32 and 8
    calls = []

    async def embed(texts):
        calls.append(len(texts))
        if len(calls) in (1, 3):  # the first try of each batch times out
            raise httpx.ReadTimeout("timed out")
        return await fake(texts)

    assert await index.index_source(db, source.id, embed, pages=pages) is True
    assert calls == [32, 32, 8, 8] and sleeps == [1, 1]


async def test_an_index_embed_gives_up_after_three_attempts(db, sleeps):
    tenant = make_tenant(db)
    source = add_source(db, tenant, note_text="We close on Fridays")
    embed, calls = _failing([_unavailable()] * 10)
    assert await index.index_source(db, source.id, embed) is False
    db.refresh(source)
    assert source.status == "failed" and len(calls) == 3 and sleeps == [1, 3]


async def test_an_error_that_is_not_transient_is_not_retried(db, sleeps):
    from google.genai import errors

    tenant = make_tenant(db)
    for error in (errors.ClientError(400, {"error": {"code": 400, "message": "Bad", "status": "INVALID_ARGUMENT"}}),
                  RuntimeError("bug")):
        source = add_source(db, tenant, note_text="We close on Fridays")
        embed, calls = _failing([error])
        assert await index.index_source(db, source.id, embed) is False
        assert len(calls) == 1
    assert sleeps == []


async def test_a_calls_question_embed_is_never_retried(sleeps):
    embed, calls = _failing([_unavailable()])
    with pytest.raises(Exception, match="503"):
        await index.embed_question(embed, "Do you close on Fridays?")
    assert len(calls) == 1 and sleeps == []


def _connection_errors() -> list[Exception]:
    import httpx
    import httpx2

    return [httpx.ConnectError("refused"), httpx.ReadError("reset"), httpx.RemoteProtocolError("closed"),
            httpx2.ConnectError("refused"), httpx2.ReadError("reset"), ConnectionResetError("reset by peer")]


@pytest.mark.parametrize("error", _connection_errors(), ids=lambda e: f"{type(e).__module__}.{type(e).__name__}")
async def test_an_index_embed_retries_a_dropped_connection(db, sleeps, error):
    tenant = make_tenant(db)
    source = add_source(db, tenant, note_text="We close on Fridays")
    embed, calls = _failing([error, error])
    assert await index.index_source(db, source.id, embed) is True
    db.refresh(source)
    assert source.status == "ready" and len(calls) == 3 and sleeps == [1, 3]
