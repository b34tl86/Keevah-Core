"""Background work for documents and links. Each job opens its own session: the request's is long closed."""
import logging
from typing import Any

from sqlalchemy.orm import Session

from backend.models import KnowledgePage, KnowledgeSource
from backend.services.knowledge import providers
from backend.services.knowledge.crawl import CrawlError, crawl
from backend.services.knowledge.index import index_source

log = logging.getLogger(__name__)
COMMIT_EVERY = 3  # calls to on_progress between commits


async def index_document_job(source_id: int, engine: Any) -> None:
    with Session(engine) as db:
        await index_source(db, source_id, providers.embedder())


def _mark_failed(db: Session, source_id: int, detail: str) -> None:
    source = db.get(KnowledgeSource, source_id)
    if source is not None:
        source.status, source.status_detail = "failed", detail
        db.commit()


async def read_link_job(source_id: int, engine: Any) -> None:
    with Session(engine) as db:
        source = db.get(KnowledgeSource, source_id)
        if source is None or not source.url:
            return
        url = source.url
        ticks = 0

        def progress(read: int, discovered: int) -> None:
            nonlocal ticks
            current = db.get(KnowledgeSource, source_id)
            if current is None:
                return
            current.pages_read = read
            current.status_detail = f"Reading… {read} of about {max(discovered, read)} pages"
            ticks += 1
            if ticks % COMMIT_EVERY == 0:
                db.commit()

        try:
            result = await crawl(url, providers.fetcher(), on_progress=progress)
        except CrawlError as exc:
            db.rollback()
            _mark_failed(db, source_id, str(exc))
            return
        except Exception:
            log.exception("Reading link %s failed", source_id)
            db.rollback()
            _mark_failed(db, source_id, "Couldn't reach it")
            return
        db.commit()

        await index_source(db, source_id, providers.embedder(),
                           pages=[(p.url, p.text) for p in result.pages])
        source = db.get(KnowledgeSource, source_id)
        if source is None:
            return
        titles = {p.url: p.title for p in result.pages}
        for page in db.query(KnowledgePage).filter_by(source_id=source_id):
            page.title = (titles.get(page.locator) or None)
            if page.title:
                page.title = page.title[:255]
        for skipped_url, reason in result.skipped:
            db.add(KnowledgePage(source_id=source_id, tenant_id=source.tenant_id, locator=skipped_url[:2048],
                                 status="skipped", reason=reason[:500]))
        source.pages_skipped += len(result.skipped)
        if source.status == "ready":
            detail = f"Read {source.pages_read} page{'' if source.pages_read == 1 else 's'}"
            if source.pages_skipped:
                detail += f" · {source.pages_skipped} skipped"
            source.status_detail = detail
        db.commit()
