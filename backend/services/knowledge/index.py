"""Chunking, embedding, indexing and cosine search over an organisation's knowledge."""
import asyncio
import logging
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass
from typing import Any

import httpx
import numpy as np
from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database import utcnow
from backend.models import KnowledgeChunk, KnowledgePage, KnowledgeSource
from backend.services.knowledge import storage
from backend.services.knowledge.extract import (
    TooLargeUnpacked,
    UnreadableFile,
    extract_pages,
)

try:  # google-genai can run on httpx2 instead of httpx
    import httpx2
except ImportError:
    httpx2 = None
try:  # ...or on aiohttp, when that is installed
    import aiohttp
except ImportError:
    aiohttp = None

log = logging.getLogger(__name__)

Embedder = Callable[[list[str]], Awaitable[list[list[float]]]]
BATCH_SIZE = 32
EMBED_TIMEOUT_MS = 10_000  # a stuck call to Gemini must not hold a request open for ever
EMBED_DIMENSIONS = 768
# Gemini embeds what is searched and what is asked differently; each side must say which it is.
DOCUMENT_TASK = "RETRIEVAL_DOCUMENT"  # chunks and notes
QUESTION_TASK = "RETRIEVAL_QUERY"  # a caller's or an admin's question


def embedding_tag() -> str:
    """What a chunk's vector is comparable with: the model and the size it was made at."""
    return f"{settings.gemini_embedding_model}@{EMBED_DIMENSIONS}"


def gemini_embedder(api_key: str, model: str, task_type: str) -> Embedder:
    client = genai.Client(api_key=api_key, http_options=genai_types.HttpOptions(timeout=EMBED_TIMEOUT_MS))
    config = genai_types.EmbedContentConfig(task_type=task_type, output_dimensionality=EMBED_DIMENSIONS)

    async def embed(texts: list[str]) -> list[list[float]]:
        response = await client.aio.models.embed_content(model=model, contents=texts, config=config)
        return [list(e.values) for e in response.embeddings]

    return embed


def chunk_text(text: str, *, target_words: int = 400, overlap_words: int = 40) -> list[str]:
    words = text.split()
    if not words:
        return []
    step = max(target_words - overlap_words, 1)
    chunks = []
    for start in range(0, len(words), step):
        chunks.append(" ".join(words[start:start + target_words]))
        if start + target_words >= len(words):
            break
    return chunks


# Indexing a large document is many batches; one passing hiccup must not fail the lot. (A live call's question is
# never retried: it has to fit the call's 2.5 s.)
EMBED_ATTEMPTS = 3
EMBED_BACKOFF_SECONDS = (1, 3)  # before the second and the third attempt
_sleep = asyncio.sleep  # tests replace it
TIMEOUTS = (TimeoutError, httpx.TimeoutException) + ((httpx2.TimeoutException,) if httpx2 else ())
# A connection that couldn't be made, or dropped before the answer came back.
CONNECTION_ERRORS = (
    (ConnectionError, httpx.NetworkError, httpx.RemoteProtocolError)
    + ((httpx2.NetworkError, httpx2.RemoteProtocolError) if httpx2 else ())
    + ((aiohttp.ClientConnectionError,) if aiohttp else ())
)


def _transient(exc: BaseException) -> bool:
    """A timeout, a dropped connection, or Gemini busy (429) or failing on its side (5xx): worth another try."""
    if isinstance(exc, genai_errors.APIError):
        return exc.code == 429 or 500 <= (exc.code or 0) < 600
    return isinstance(exc, TIMEOUTS + CONNECTION_ERRORS)


async def _embed_batch(embedder: Embedder, batch: list[str]) -> list[list[float]]:
    for attempt in range(EMBED_ATTEMPTS):
        try:
            return await embedder(batch)
        except Exception as exc:
            if attempt == EMBED_ATTEMPTS - 1 or not _transient(exc):
                raise
            log.warning("Embedding a batch failed (%s); trying again", type(exc).__name__)
            await _sleep(EMBED_BACKOFF_SECONDS[attempt])
    raise AssertionError("unreachable")


async def _embed_all(embedder: Embedder, texts: list[str]) -> list[list[float]]:
    vectors: list[list[float]] = []
    for start in range(0, len(texts), BATCH_SIZE):
        batch = texts[start:start + BATCH_SIZE]
        got = await _embed_batch(embedder, batch)
        if len(got) != len(batch):
            raise ValueError("embedder returned the wrong number of vectors")
        vectors.extend(got)
    return vectors


def _locator(page: Any) -> str:
    return f"page {page}" if isinstance(page, int) else str(page)


def _skipped_detail(skipped: list[str], is_link: bool) -> str:
    if is_link:
        return f"Couldn't read {len(skipped)} page{'' if len(skipped) == 1 else 's'}"
    numbers = [loc.removeprefix("page ") for loc in skipped]
    if len(numbers) == 1:
        return f"Couldn't read page {numbers[0]} (an image)"
    return f"Couldn't read pages {', '.join(numbers)} (images)"


async def index_source(db: Session, source_id: int, embedder: Embedder, *, pages: list[tuple] | None = None,
                        keep_on_failure: bool = False) -> bool:
    """(Re)build a source's pages and chunks. `pages` is (page number or locator, text) and is supplied for links.

    Returns whether it worked. With `keep_on_failure`, a failure at any step (finding no text included) rolls
    everything back and leaves the earlier chunks, pages, status and read_at as they were (links also say the
    update failed).
    """
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        return False
    try:
        if pages is None:
            if source.kind == "note":
                pages = [("note", source.note_text or "")]
            else:
                path = storage.path_for(source.tenant_id, source.id, source.file_name or "")
                # Reading and parsing are blocking work (pypdf is pure Python): keep them off the event loop.
                data = await asyncio.to_thread(storage.load, path)
                pages = [tuple(p) for p in await asyncio.to_thread(extract_pages, data, source.file_name or "")]

        is_link = source.kind == "link"
        entries = [(_locator(loc), (text or "").strip()) for loc, text in pages]
        pieces = [(loc, piece) for loc, text in entries for piece in chunk_text(text)]
        skipped = [loc for loc, text in entries if not text]
        if not pieces and keep_on_failure:
            # An update that found no text must not wipe what was read before.
            db.rollback()
            _keep_old(db, source_id, "couldn't read any page")
            return False
        vectors = await _embed_all(embedder, [piece for _, piece in pieces])

        _clear(db, source.id)
        no_text = "no text on the page" if is_link else "an image"
        for loc, text in entries:
            db.add(KnowledgePage(
                source_id=source.id, tenant_id=source.tenant_id, locator=loc,
                status="read" if text else "failed", reason=None if text else no_text, text=text or None,
            ))
        for ordinal, ((loc, piece), vector) in enumerate(zip(pieces, vectors)):
            db.add(KnowledgeChunk(
                source_id=source.id, tenant_id=source.tenant_id, ordinal=ordinal, text=piece, locator=loc,
                embedding=np.asarray(vector, dtype=np.float32).tobytes(),
                embedding_model=embedding_tag(),
            ))
        source.pages_read = len(entries) - len(skipped)
        source.pages_skipped = len(skipped)
        if not pieces:
            source.status = "failed"
            source.status_detail = "Couldn't read any page" if is_link else "Couldn't read any page (images only)"
        elif skipped:
            source.status, source.status_detail = "partial", _skipped_detail(skipped, is_link)
        else:
            source.status, source.status_detail = "ready", None
        source.read_at = utcnow()
        db.commit()
        return True
    except Exception as exc:
        db.rollback()
        if not isinstance(exc, UnreadableFile):
            log.exception("Indexing knowledge source %s failed", source_id)
        if keep_on_failure:
            _keep_old(db, source_id)
            return False
        _fail(db, source_id, _failure_detail(exc))
        return False


def _failure_detail(exc: Exception) -> str:
    if isinstance(exc, TooLargeUnpacked):
        return "Couldn't read: too large once unpacked"
    if isinstance(exc, UnreadableFile):
        return "Couldn't read this file"
    return "Couldn't index this source"


def _keep_old(db: Session, source_id: int, reason: str = "couldn't index the new pages") -> None:
    db.expire_all()
    source = db.get(KnowledgeSource, source_id)
    if source is None or source.kind != "link":
        return
    n = source.pages_read
    source.status_detail = (
        f"Couldn't update: {reason} · still using the {n} page{'' if n == 1 else 's'} read before")
    source.is_reading = False
    db.commit()


def _clear(db: Session, source_id: int) -> None:
    db.query(KnowledgeChunk).filter_by(source_id=source_id).delete()
    db.query(KnowledgePage).filter_by(source_id=source_id).delete()


def _fail(db: Session, source_id: int, detail: str) -> None:
    _clear(db, source_id)
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        return
    source.status, source.status_detail = "failed", detail
    source.pages_read = source.pages_skipped = 0
    db.commit()


@dataclass
class Passage:
    text: str
    source_id: int
    source_title: str
    kind: str
    locator: str
    score: float


async def embed_question(embedder: Embedder, question: str) -> np.ndarray | None:
    """The question's vector, or None when it has no usable direction."""
    (query,) = await embedder([question])
    q = np.asarray(query, dtype=np.float32)
    return q if np.linalg.norm(q) > 0 else None


async def search(db: Session, tenant_id: int, question: str, embedder: Embedder, *,
                 k: int = 5, floor: float | None = None) -> list[Passage]:
    if not has_knowledge(db, tenant_id):
        return []
    vector = await embed_question(embedder, question)
    if vector is None:
        return []
    return await search_in_thread(db.get_bind(), tenant_id, vector, k=k, floor=floor)


async def search_in_thread(bind: Any, tenant_id: int, q: np.ndarray, *, k: int = 5,
                           floor: float | None = None) -> list[Passage]:
    """search_with_vector in a worker thread, with a session of its own: the scan is blocking work (every chunk's
    vector is read and scored), and a live call's lookup must not queue behind it on the event loop."""
    return await asyncio.to_thread(_search_in_own_session, bind, tenant_id, q, k, floor)


def _search_in_own_session(bind: Any, tenant_id: int, q: np.ndarray, k: int, floor: float | None) -> list[Passage]:
    with Session(bind) as db:
        return search_with_vector(db, tenant_id, q, k=k, floor=floor)


def search_with_vector(db: Session, tenant_id: int, q: np.ndarray, *, k: int = 5,
                       floor: float | None = None) -> list[Passage]:
    """Up to k passages scoring at least the floor (the KNOWLEDGE_RELEVANCE_FLOOR setting unless one is given),
    notes first and each group best first.

    Only ids, kinds and vectors are read to score; text (encrypted) is loaded and decrypted for the chosen few.
    """
    if floor is None:
        floor = settings.knowledge_relevance_floor
    rows = db.execute(
        select(KnowledgeChunk.id, KnowledgeSource.kind, KnowledgeChunk.embedding)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeSource.tenant_id == tenant_id,
            KnowledgeChunk.embedding_model == embedding_tag(),
            KnowledgeChunk.embedding.is_not(None),
        )
    ).all()
    if not rows:
        return []
    q_norm = np.linalg.norm(q)
    matrix = np.stack([np.frombuffer(embedding, dtype=np.float32) for _, _, embedding in rows])
    norms = np.linalg.norm(matrix, axis=1)
    norms[norms == 0] = 1.0
    scores = matrix @ q / (norms * q_norm)
    picked = [(chunk_id, kind, float(score)) for (chunk_id, kind, _), score in zip(rows, scores) if score >= floor]
    picked.sort(key=lambda p: p[2], reverse=True)
    picked.sort(key=lambda p: p[1] != "note")  # stable: notes first, each group by score
    picked = picked[:k]
    if not picked:
        return []
    details = {row.id: row for row in db.execute(
        select(KnowledgeChunk.id, KnowledgeChunk.text, KnowledgeChunk.locator, KnowledgeSource.id.label("source_id"),
               KnowledgeSource.title)
        .join(KnowledgeSource, KnowledgeSource.id == KnowledgeChunk.source_id)
        .where(
            KnowledgeChunk.id.in_([chunk_id for chunk_id, _, _ in picked]),
            KnowledgeChunk.tenant_id == tenant_id,
            KnowledgeSource.tenant_id == tenant_id,
        )
    )}
    # A chunk removed between the two reads (its source re-indexed or deleted) is simply left out.
    return [Passage(d.text, d.source_id, d.title, kind, d.locator, score)
            for chunk_id, kind, score in picked if (d := details.get(chunk_id)) is not None]


def has_knowledge(db: Session, tenant_id: int) -> bool:
    """True when search could find something: the same chunks it looks at, whatever a source's status says."""
    return db.query(KnowledgeChunk.id).filter(
        KnowledgeChunk.tenant_id == tenant_id,
        KnowledgeChunk.embedding_model == embedding_tag(),
        KnowledgeChunk.embedding.is_not(None),
    ).first() is not None


_background_tasks: set[asyncio.Task] = set()


def run_in_background(coro: Coroutine) -> asyncio.Task:
    task = asyncio.create_task(coro)
    _background_tasks.add(task)

    def done(t: asyncio.Task) -> None:
        _background_tasks.discard(t)
        if not t.cancelled() and t.exception() is not None:
            log.error("Background task failed", exc_info=t.exception())

    task.add_done_callback(done)
    return task
