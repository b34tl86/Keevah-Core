"""What an organisation has taught its receptionist: sources, the pages read from them, searchable chunks, and unanswered questions."""
from datetime import datetime

from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow
from backend.models.types import EncryptedText


class KnowledgeSource(Base):
    __tablename__ = "knowledge_sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # document | link | note
    title: Mapped[str] = mapped_column(String(255))
    url: Mapped[str | None] = mapped_column(String(2048))
    file_name: Mapped[str | None] = mapped_column(String(255))
    bytes: Mapped[int] = mapped_column(default=0)
    status: Mapped[str] = mapped_column(String(16), default="reading")  # ready | reading | failed | partial
    status_detail: Mapped[str | None] = mapped_column(String(500))
    # True while a job is reading this source, including a re-read of one that is still ready.
    is_reading: Mapped[bool] = mapped_column(default=False)
    pages_read: Mapped[int] = mapped_column(default=0)
    pages_skipped: Mapped[int] = mapped_column(default=0)
    note_text: Mapped[str | None] = mapped_column(EncryptedText)
    added_by_user_id: Mapped[int | None]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
    read_at: Mapped[datetime | None]


class KnowledgePage(Base):
    __tablename__ = "knowledge_pages"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(index=True)
    locator: Mapped[str] = mapped_column(String(2048))  # a URL, or "page N" for documents
    title: Mapped[str | None] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16))  # read | skipped | failed
    reason: Mapped[str | None] = mapped_column(String(500))
    # What was read from the page, as it was indexed: shown to admins by View text. Empty until it is read again.
    text: Mapped[str | None] = mapped_column(EncryptedText)
    # A page that looks built by JavaScript and gave little text (crawl.LITTLE_TEXT).
    warning: Mapped[str | None] = mapped_column(String(500))


class KnowledgeChunk(Base):
    __tablename__ = "knowledge_chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("knowledge_sources.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[int] = mapped_column(index=True)
    ordinal: Mapped[int]
    text: Mapped[str] = mapped_column(EncryptedText)
    locator: Mapped[str] = mapped_column(String(2048))
    embedding: Mapped[bytes | None] = mapped_column(LargeBinary)
    embedding_model: Mapped[str | None] = mapped_column(String(100))


class KnowledgeQuestion(Base):
    __tablename__ = "knowledge_questions"
    __table_args__ = (UniqueConstraint("tenant_id", "normalised_text"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    normalised_text: Mapped[str] = mapped_column(String(500))
    display_text: Mapped[str] = mapped_column(String(500))
    times_asked: Mapped[int] = mapped_column(default=1)
    first_asked_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_asked_at: Mapped[datetime] = mapped_column(default=utcnow)
    last_outcome: Mapped[str | None] = mapped_column(String(32))
    dismissed_at: Mapped[datetime | None]
    # Losing the source must not lose the question, so this is cleared rather than cascaded.
    answered_by_source_id: Mapped[int | None] = mapped_column(ForeignKey("knowledge_sources.id", ondelete="SET NULL"))
