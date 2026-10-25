"""Background work for documents and links. Each job opens its own session: the request's is long closed.

A link that already has content (status `ready` or `partial`) is re-read without leaving `ready`/`partial`: its status
stays, `is_reading` is true, and progress shows in `status_detail` ("Updating… 3 of about 6 pages"). If the
re-read fails, the previous pages and chunks stay and the detail says so; `failed` is only for a first read.
"""
import logging
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from backend.models import KnowledgePage, KnowledgeSource
from backend.services.knowledge import providers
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


def _record_pages(db: Session, source: KnowledgeSource, result: CrawlResult) -> None:
    titles = {p.url: p.title for p in result.pages}
    for page in db.query(KnowledgePage).filter_by(source_id=source.id):
        page.title = (titles.get(page.locator) or None)
        if page.title:
            page.title = page.title[:255]
    for skipped_url, reason in result.skipped:
        db.add(KnowledgePage(source_id=source.id, tenant_id=source.tenant_id, locator=skipped_url[:2048],
                             status="skipped", reason=reason[:500]))
    source.pages_skipped += len(result.skipped)
    if source.status == "ready":
        detail = f"Read {source.pages_read} page{'' if source.pages_read == 1 else 's'}"
        if result.skipped:
            detail += f" · {skipped_summary([reason for _, reason in result.skipped])}"
        source.status_detail = detail
    db.commit()
