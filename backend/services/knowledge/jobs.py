"""Background work for documents and links. Each job opens its own session: the request's is long closed.

A link that already has content (status `ready` or `partial`) is re-read without leaving `ready`/`partial`: its status
stays, `is_reading` is true, and progress shows in `status_detail` ("Updating… 3 of about 6 pages"). If the
re-read fails, the previous pages and chunks stay and the detail says so; `failed` is only for a first read.
"""
import asyncio
import logging
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.models import KnowledgePage, KnowledgeSource
from backend.services.knowledge import providers, storage
from backend.services.knowledge.crawl import CrawlError, CrawlResult, crawl
from backend.services.knowledge.index import index_source

log = logging.getLogger(__name__)

START_PAGE_PROBLEMS = {
    "PDF link": "That's a PDF link: upload it as a document",
    "too large": "That page is too large to read",
    "not a web page": "That isn't a web page",
}

# A skipped page's reason, as the link's status line counts it: (one, several).
SKIP_LABELS = {
    "PDF link": ("PDF link", "PDF links"),
    "not a web page": ("not a web page", "not web pages"),
    "robots.txt": ("robots.txt", "robots.txt"),
    "too large": ("too large", "too large"),
    "took too long": ("took too long", "took too long"),
    "couldn't reach it": ("unreachable", "unreachable"),
    "couldn't be found": ("unreachable", "unreachable"),
}
BLOCKED = ("blocked", "blocked")  # an unsafe address, too many redirects


def _exists(db: Session, source_id: int) -> bool:
    return db.scalar(select(KnowledgeSource.id).where(KnowledgeSource.id == source_id)) is not None


def _finish(db: Session, source_id: int) -> None:
    """The job is over, whatever happened: the source is no longer being read."""
    try:
        db.rollback()
        db.expire_all()
        source = db.get(KnowledgeSource, source_id)
        if source is not None and source.is_reading:
            source.is_reading = False
            db.commit()
    except SQLAlchemyError:
        db.rollback()  # deleted while we ran: nothing left to update


def _fail(db: Session, source_id: int, reason: str) -> None:
    """A first read becomes failed; a source with earlier content keeps it and says the update failed."""
    db.rollback()
    db.expire_all()
    source = db.get(KnowledgeSource, source_id)
    if source is None:
        return
    if source.status not in ("ready", "partial"):
        source.status, source.status_detail = "failed", reason
    else:
        n = source.pages_read
        source.status_detail = (
            f"Couldn't update: {reason[:1].lower()}{reason[1:]} · still using the {n} page{'' if n == 1 else 's'} read before")
    db.commit()


async def index_document_job(source_id: int, engine: Any) -> None:
    with Session(engine) as db:
        try:
            await index_source(db, source_id, providers.document_embedder())
        finally:
            _finish(db, source_id)


async def read_link_job(source_id: int, engine: Any) -> None:
    with Session(engine) as db:
        try:
            await _read_link(db, source_id)
        except CrawlError as exc:
            _fail(db, source_id, str(exc))
        except Exception:
            log.exception("Reading link %s failed", source_id)
            _fail(db, source_id, "Couldn't read this link")
        finally:
            _finish(db, source_id)


async def _read_link(db: Session, source_id: int) -> None:
    source = db.get(KnowledgeSource, source_id)
    if source is None or not source.url:
        return
    url, updating = source.url, source.status in ("ready", "partial")
    verb = "Updating" if updating else "Reading"

    def progress(read: int, discovered: int) -> None:
        if not _exists(db, source_id):
            return
        current = db.get(KnowledgeSource, source_id)
        if not updating:
            current.pages_read = read
        current.status_detail = f"{verb}… {read} of about {max(discovered, read)} pages"
        db.commit()

    result = await crawl(url, providers.fetcher(), on_progress=progress)
    db.expire_all()
    if not _exists(db, source_id):
        return
    if not result.pages:
        reason = next((START_PAGE_PROBLEMS[r] for _, r in result.skipped if r in START_PAGE_PROBLEMS), None)
        raise CrawlError(reason or "Couldn't read any page")

    done = await index_source(db, source_id, providers.document_embedder(), pages=[(p.url, p.text) for p in result.pages],
                              keep_on_failure=updating)
    if not done and updating:
        return
    db.expire_all()
    source = db.get(KnowledgeSource, source_id)
    if source is not None:
        _record_pages(db, source, result)


def skipped_summary(reasons: list[str]) -> str:
    """The skips for the link's status line, largest first and at most three reasons.

    One reason: `2 skipped (PDF links)`. Several: `5 skipped (3 PDF links, 1 robots.txt, 1 too large)`.
    """
    counts = Counter(SKIP_LABELS.get(r.split(" (", 1)[0], BLOCKED) for r in reasons)
    ranked = sorted(counts.items(), key=lambda item: -item[1])  # stable: ties keep the order they were met
    if len(ranked) == 1:
        parts = [ranked[0][0][1]]
    else:
        parts = [f"{n} {one if n == 1 else several}" for (one, several), n in ranked[:3]]
        if len(ranked) > 3:
            parts.append("…")
    return f"{len(reasons)} skipped ({', '.join(parts)})"


def little_text_summary(n: int) -> str:
    """The link's status line for pages that look built by JavaScript: `2 pages may need JavaScript`."""
    return f"{n} page{'' if n == 1 else 's'} may need JavaScript (little text read)"


def _record_pages(db: Session, source: KnowledgeSource, result: CrawlResult) -> None:
    titles = {p.url: p.title for p in result.pages}
    warnings = {p.url: p.warning for p in result.pages if p.warning}
    for page in db.query(KnowledgePage).filter_by(source_id=source.id):
        page.title = (titles.get(page.locator) or None)
        if page.title:
            page.title = page.title[:255]
        page.warning = warnings.get(page.locator)
    for skipped_url, reason in result.skipped:
        db.add(KnowledgePage(source_id=source.id, tenant_id=source.tenant_id, locator=skipped_url[:2048],
                             status="skipped", reason=reason[:500]))
    source.pages_skipped += len(result.skipped)
    if source.status == "ready":
        detail = f"Read {source.pages_read} page{'' if source.pages_read == 1 else 's'}"
        if result.skipped:
            detail += f" · {skipped_summary([reason for _, reason in result.skipped])}"
        source.status_detail = detail
    if warnings:
        source.status_detail = " · ".join(filter(None, (source.status_detail, little_text_summary(len(warnings)))))[:500]
    db.commit()


# ------------------------------------------------------------------ reads the last run left unfinished

RESTARTED = "Reading stopped when Keevah restarted: update the link to read it again"
FILE_LOST = "Couldn't read this file"
READING_AGAIN = "Reading again after a restart"
READ_TWICE = "Reading stopped twice. Remove it and upload it again, or try a smaller file."
NOTE_LOST = "Edit the note to try again."
_resumed: set[asyncio.Task] = set()  # tasks are only weakly held by the loop


def sweep_interrupted(engine: Any) -> list[int]:
    """Settle what a server that stopped mid-read left behind, and return the documents to read again.

    A document still "Reading…" is read again, once, when its file is on disk (it is marked READING_AGAIN; if the
    next start-up finds it still reading, reading it stopped the server twice and it is failed, so a file that
    crashes the process can't do it at every start). A document whose file is missing is failed. A link still being
    read is released so it can be updated: a first read becomes failed, and a re-read keeps its earlier pages and
    says the update didn't finish. A note still saving is failed. Run once at start-up, by the one process that
    runs the timed jobs: no read is running yet, so every source still marked as reading was interrupted."""
    again: list[int] = []
    with Session(engine) as db:
        stuck = db.scalars(select(KnowledgeSource).where(
            (KnowledgeSource.is_reading.is_(True)) | (KnowledgeSource.status == "reading"))).all()
        for source in stuck:
            if source.kind == "document":
                if source.status_detail == READING_AGAIN:
                    source.status, source.status_detail, source.is_reading = "failed", READ_TWICE, False
                elif storage.path_for(source.tenant_id, source.id, source.file_name or "").is_file():
                    source.status_detail = READING_AGAIN
                    again.append(source.id)
                else:
                    source.status, source.status_detail, source.is_reading = "failed", FILE_LOST, False
            elif source.kind == "note":
                source.status, source.status_detail, source.is_reading = "failed", NOTE_LOST, False
            elif source.status in ("ready", "partial"):
                n = source.pages_read
                source.status_detail = ("Couldn't update: it stopped when Keevah restarted · "
                                        f"still using the {n} page{'' if n == 1 else 's'} read before")
                source.is_reading = False
            else:
                source.status, source.status_detail, source.is_reading = "failed", RESTARTED, False
        db.commit()
    return again


async def _read_in_turn(source_ids: list[int], engine: Any) -> None:
    for source_id in source_ids:  # one at a time: a big file that ran the server out of memory mustn't have company
        try:
            await index_document_job(source_id, engine)
        except Exception:
            log.exception("Reading document %s again failed", source_id)


def resume_interrupted(engine: Any) -> list[asyncio.Task]:
    """sweep_interrupted, then read each document again in one background task (needs a running loop)."""
    ids = sweep_interrupted(engine)
    if not ids:
        return []
    log.info("Knowledge: reading %d interrupted document(s) again, one at a time", len(ids))
    task = asyncio.ensure_future(_read_in_turn(ids, engine))
    _resumed.add(task)
    task.add_done_callback(_resumed.discard)
    return [task]
