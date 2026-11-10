import asyncio
import contextlib
import logging
from datetime import timedelta
from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import (
    KnowledgeChunk,
    KnowledgePage,
    KnowledgeQuestion,
    KnowledgeSource,
    User,
)
from backend.schemas.knowledge import (
    AskIn,
    AskOut,
    AskSourceOut,
    KnowledgeOut,
    LinkIn,
    NoteIn,
    NoteOut,
    NoteUpdate,
    PageOut,
    PageTextOut,
    QuestionOut,
    SourceOut,
    SummaryOut,
)
from backend.permissions import Cap
from backend.services import ai_models, audit_service
from backend.services.knowledge import ask, providers, questions, storage
from backend.services.knowledge.crawl import normalise
from backend.services.knowledge.extract import (
    TooLargeUnpacked,
    UnreadableFile,
    check_upload,
)
from backend.services.knowledge.index import TIMEOUTS, has_knowledge, index_source
from backend.services.knowledge.index import _fail as index_fail
from backend.services.knowledge.jobs import index_document_job, read_link_job
from backend.services.scope import OrgScope

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

MAX_UPLOAD = 20 * 1024 * 1024
LIMITS = {"document": 50, "link": 10, "note": 100}
ASK_LIMIT = "10/minute"
NOTE_DEADLINE_SECONDS = 14  # saving a note (its embed, and any retries) gives up before the page does
ASK_DEADLINE_SECONDS = 14  # the whole ask (question embed, search, answer): the page gives up at 15 s
STALE_AFTER = timedelta(minutes=10)  # a read that has shown no progress for this long was lost (restart, crash)
NOT_FOUND = "Not found."


# Reading knowledge (and asking Keevah) and changing it are separate capabilities: a Manager has both, Staff neither.
VIEW = org_scope(Cap.KNOWLEDGE_VIEW)
EDIT = org_scope(Cap.KNOWLEDGE_EDIT)


def _source(db: Session, scope: OrgScope, source_id: int, *kinds: str) -> KnowledgeSource:
    source = db.get(KnowledgeSource, source_id)
    if source is None or source.tenant_id != scope.tenant_id or (kinds and source.kind not in kinds):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return source


def _guard_not_reading(source: KnowledgeSource) -> None:
    if source.is_reading and source.updated_at > utcnow() - STALE_AFTER:
        raise HTTPException(status.HTTP_409_CONFLICT, "This link is still being read")


def _guard_count(db: Session, scope: OrgScope, kind: str, plural: str) -> None:
    count = db.scalar(select(func.count()).select_from(KnowledgeSource).where(
        KnowledgeSource.tenant_id == scope.tenant_id, KnowledgeSource.kind == kind))
    if count >= LIMITS[kind]:
        raise HTTPException(status.HTTP_409_CONFLICT, f"This organisation already has {LIMITS[kind]} {plural}")


def _same_link(url: str) -> str:
    try:
        return normalise(url)
    except ValueError:
        return url


def _guard_new_link(db: Session, scope: OrgScope, url: str) -> None:
    """One organisation can't add the same URL link twice (compared as the crawler would read it)."""
    wanted = _same_link(url)
    existing = db.scalars(select(KnowledgeSource.url).where(
        KnowledgeSource.tenant_id == scope.tenant_id, KnowledgeSource.kind == "link"))
    if any(_same_link(u or "") == wanted for u in existing):
        raise HTTPException(status.HTTP_409_CONFLICT, "That URL link is already in the list.")


def _names(db: Session, sources: list[KnowledgeSource]) -> dict[int, str]:
    ids = {s.added_by_user_id for s in sources if s.added_by_user_id}
    if not ids:
        return {}
    return {u.id: u.full_name for u in db.scalars(select(User).where(User.id.in_(ids)))}


def _source_out(source: KnowledgeSource, names: dict[int, str]) -> SourceOut:
    out = SourceOut.model_validate(source)
    out.added_by_name = names.get(source.added_by_user_id)
    return out


def _note_out(note: KnowledgeSource, names: dict[int, str]) -> NoteOut:
    return NoteOut(id=note.id, text=note.note_text or "", status=note.status, status_detail=note.status_detail,
                   added_by_name=names.get(note.added_by_user_id), created_at=note.created_at,
                   updated_at=note.updated_at)


def _audit(db: Session, scope: OrgScope, action: str, request: Request, target_type: str, target_id: int,
           details: dict | None = None):
    audit_service.record_in(db, scope, action, request=request,
                         target_type=target_type, target_id=target_id, details=details)


def _remove_files(source: KnowledgeSource) -> None:
    if source.kind == "document":
        path = storage.path_for(source.tenant_id, source.id, source.file_name or "")
        storage.delete(path)
        with contextlib.suppress(OSError):
            path.parent.rmdir()


def _delete_source(db: Session, scope: OrgScope, source: KnowledgeSource) -> None:
    db.query(KnowledgeChunk).filter_by(source_id=source.id).delete()
    db.query(KnowledgePage).filter_by(source_id=source.id).delete()
    db.query(KnowledgeQuestion).filter_by(answered_by_source_id=source.id).update({"answered_by_source_id": None})
    _remove_files(source)
    db.delete(source)


@router.get("", response_model=KnowledgeOut)
def overview(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    rows = list(db.scalars(select(KnowledgeSource).where(KnowledgeSource.tenant_id == scope.tenant_id)
                           .order_by(KnowledgeSource.created_at.desc(), KnowledgeSource.id.desc())))
    names = _names(db, rows)
    files = [s for s in rows if s.kind != "note"]
    notes = [s for s in rows if s.kind == "note"]
    links = [s for s in rows if s.kind == "link"]
    return KnowledgeOut(
        summary=SummaryOut(
            documents=sum(s.kind == "document" for s in rows), pages=sum(s.pages_read for s in links),
            links=len(links), notes=len(notes), last_change_at=max((s.updated_at for s in rows), default=None)),
        sources=[_source_out(s, names) for s in sorted(files, key=lambda s: (s.kind != "document", -s.id))],
        notes=[_note_out(n, names) for n in notes],
        questions=[QuestionOut(id=q.id, text=q.display_text, times_asked=q.times_asked,
                               last_asked_at=q.last_asked_at, last_outcome=q.last_outcome)
                   for q in questions.open_questions(db, scope.tenant_id)],
        has_knowledge=has_knowledge(db, scope.tenant_id),
    )


@router.post("/documents", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
async def upload_document(request: Request, file: UploadFile, background_tasks: BackgroundTasks,
                          db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    name = Path((file.filename or "").replace("\\", "/")).name
    if Path(name).suffix.lower() not in (".pdf", ".docx"):
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF or Word (.docx) file.")
    suffix = Path(name).suffix.lower()
    name = Path(name).stem[:255 - len(suffix)] + suffix  # long names are cut, never their extension
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Documents can be up to 20 MB.")
    try:
        await asyncio.to_thread(check_upload, data, suffix)  # listing a large zip's members is blocking work
    except TooLargeUnpacked:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "This document is too large to read.") from None
    except UnreadableFile:  # not what its name says: an executable called .pdf, a zip that isn't Word
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Upload a PDF or Word (.docx) file.") from None
    _guard_count(db, scope, "document", "documents")
    source = KnowledgeSource(tenant_id=scope.tenant_id, kind="document", title=name, file_name=name,
                             bytes=len(data), status="reading", is_reading=True, added_by_user_id=scope.user.id)
    db.add(source)
    db.flush()
    storage.save(scope.tenant_id, source.id, source.file_name, data)
    _audit(db, scope, "knowledge.document_added", request, "knowledge_source", source.id, {"title": source.title})
    db.commit()
    background_tasks.add_task(index_document_job, source.id, db.get_bind())
    return _source_out(source, {scope.user.id: scope.user.full_name})


@router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_source(source_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    source = _source(db, scope, source_id, "document", "link")
    if source.kind == "link":
        _guard_not_reading(source)
    action = "knowledge.document_removed" if source.kind == "document" else "knowledge.link_removed"
    details = {"title": source.title} if source.kind == "document" else {"url": source.url}
    _audit(db, scope, action, request, "knowledge_source", source.id, details)
    _delete_source(db, scope, source)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/sources/{source_id}/pages", response_model=list[PageOut])
def source_pages(source_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    source = _source(db, scope, source_id, "document", "link")
    # The text itself is left in the database (encrypted, and up to 200 pages of it): View text reads one page.
    rows = db.execute(
        select(KnowledgePage.id, KnowledgePage.locator, KnowledgePage.title, KnowledgePage.status, KnowledgePage.reason,
               KnowledgePage.warning, KnowledgePage.text.is_not(None).label("has_text"))
        .where(KnowledgePage.source_id == source.id).order_by(KnowledgePage.id))
    return [PageOut(**row._mapping) for row in rows]


@router.get("/sources/{source_id}/pages/{page_id}/text", response_model=PageTextOut)
def page_text(source_id: int, page_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    """View text: what Keevah read from one page, as it was indexed."""
    source = _source(db, scope, source_id, "document", "link")
    page = db.get(KnowledgePage, page_id)
    if page is None or page.source_id != source.id or page.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return PageTextOut(locator=page.locator, title=page.title, text=page.text)


@router.post("/links", response_model=SourceOut, status_code=status.HTTP_201_CREATED)
def add_link(payload: LinkIn, request: Request, background_tasks: BackgroundTasks,
             db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    _guard_new_link(db, scope, payload.url)
    _guard_count(db, scope, "link", "links")
    shown = payload.url.split("://", 1)[1]
    source = KnowledgeSource(tenant_id=scope.tenant_id, kind="link", title=shown[:255], url=payload.url,
                             status="reading", is_reading=True, added_by_user_id=scope.user.id)
    db.add(source)
    db.flush()
    _audit(db, scope, "knowledge.link_added", request, "knowledge_source", source.id, {"url": source.url})
    db.commit()
    background_tasks.add_task(read_link_job, source.id, db.get_bind())
    return _source_out(source, {scope.user.id: scope.user.full_name})


@router.post("/links/{source_id}/update", status_code=status.HTTP_202_ACCEPTED)
def update_link(source_id: int, request: Request, background_tasks: BackgroundTasks,
                db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    source = _source(db, scope, source_id, "link")
    _guard_not_reading(source)
    # A link with content keeps its status (and stays searchable) while it is re-read.
    if source.status not in ("ready", "partial"):
        source.status, source.status_detail = "reading", None
    else:
        source.status_detail = "Updating…"
    source.is_reading = True
    _audit(db, scope, "knowledge.link_updated", request, "knowledge_source", source.id, {"url": source.url})
    db.commit()
    background_tasks.add_task(read_link_job, source.id, db.get_bind())
    return {"status": "reading"}


async def _save_note(db: Session, scope: OrgScope, note: KnowledgeSource, text: str,
                     question: KnowledgeQuestion | None = None) -> None:
    """Index a new or edited note. A new note that can't be indexed is kept as failed. An edit that can't is
    undone (old text and chunk stay) and answered with a 503, so the admin knows to try again."""
    editing = note.read_at is not None
    note.note_text = text
    if not editing:
        note.status, note.status_detail = "reading", None
        db.commit()
    try:
        ok = await asyncio.wait_for(
            index_source(db, note.id, providers.document_embedder(), keep_on_failure=editing),
            NOTE_DEADLINE_SECONDS)
    except TimeoutError:  # Gemini isn't answering: give up now rather than hold the request open
        log.warning("Saving a note timed out")
        db.rollback()
        ok = False
        if not editing:
            index_fail(db, note.id, "Couldn't save in time: edit the note to try again")
    if not ok and editing:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Couldn't save the change: try again.")
    db.refresh(note)
    if question is not None and note.status in ("ready", "partial"):
        question.answered_by_source_id = note.id
        db.commit()


@router.post("/notes", response_model=NoteOut, status_code=status.HTTP_201_CREATED)
async def add_note(payload: NoteIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    _guard_count(db, scope, "note", "notes")
    question = None
    if payload.question_id is not None:
        question = db.get(KnowledgeQuestion, payload.question_id)
        if question is None or question.tenant_id != scope.tenant_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    # The title is fixed: the text is encrypted at rest and must not leak into a plain column.
    note = KnowledgeSource(tenant_id=scope.tenant_id, kind="note", title="Note",
                           note_text=payload.text, status="reading", added_by_user_id=scope.user.id)
    db.add(note)
    db.flush()
    _audit(db, scope, "knowledge.note_added", request, "knowledge_source", note.id)
    await _save_note(db, scope, note, payload.text, question)
    return _note_out(note, {scope.user.id: scope.user.full_name})


@router.put("/notes/{source_id}", response_model=NoteOut)
async def edit_note(source_id: int, payload: NoteUpdate, request: Request,
                    db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    note = _source(db, scope, source_id, "note")
    _audit(db, scope, "knowledge.note_edited", request, "knowledge_source", note.id)
    await _save_note(db, scope, note, payload.text)
    return _note_out(note, _names(db, [note]))


@router.delete("/notes/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(source_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    note = _source(db, scope, source_id, "note")
    _audit(db, scope, "knowledge.note_removed", request, "knowledge_source", note.id)
    _delete_source(db, scope, note)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/questions/{question_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
def dismiss_question(question_id: int, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    question = db.get(KnowledgeQuestion, question_id)
    if question is None or question.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    question.dismissed_at = utcnow()
    _audit(db, scope, "knowledge.question_dismissed", request, "knowledge_question", question.id)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/ask", response_model=AskOut)
@limiter.limit(ASK_LIMIT, key_func=lambda request: f"user:{getattr(request.state, 'user_id', 'anonymous')}")
async def ask_keevah(request: Request, payload: AskIn, db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    try:
        result = await asyncio.wait_for(ask.answer(
            db, scope.tenant_id, payload.question, providers.question_embedder(),
            providers.answerer(ai_models.get_models(db).summary_model)), ASK_DEADLINE_SECONDS)
    except TIMEOUTS:  # the deadline, or the embed's or the answer's own timeout
        log.warning("Ask Keevah timed out")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Couldn't get an answer: try again.") from None
    except Exception:
        log.exception("Ask Keevah failed")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Couldn't answer just now. Try again in a moment.") from None
    # Every passage the answer was given from, best first (notes lead), with where it came from.
    sources = [AskSourceOut(title=p.source_title, locator=p.locator, kind=p.kind, text=p.text) for p in result.sources]
    return AskOut(answer=result.answer, sources=sources, found=result.found, ms=result.ms)
