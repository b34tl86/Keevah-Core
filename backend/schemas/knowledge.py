from datetime import datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

from backend.schemas.common import STRICT_INPUT

NoteText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class LinkIn(BaseModel):
    model_config = STRICT_INPUT

    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2048)]

    @field_validator("url")
    @classmethod
    def web_address(cls, value: str) -> str:
        try:
            parts = urlsplit(value)
            _ = parts.port
        except ValueError:
            raise ValueError("Enter a web address starting with http:// or https://") from None
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("Enter a web address starting with http:// or https://")
        return value


class NoteIn(BaseModel):
    model_config = STRICT_INPUT

    text: NoteText
    question_id: int | None = None


class NoteUpdate(BaseModel):
    model_config = STRICT_INPUT

    text: NoteText


class AskIn(BaseModel):
    model_config = STRICT_INPUT

    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SourceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    title: str
    url: str | None
    file_name: str | None
    bytes: int
    status: str
    status_detail: str | None
    is_reading: bool
    pages_read: int
    pages_skipped: int
    added_by_name: str | None = None
    created_at: datetime
    updated_at: datetime
    read_at: datetime | None


class NoteOut(BaseModel):
    id: int
    text: str
    status: str
    status_detail: str | None
    added_by_name: str | None
    created_at: datetime
    updated_at: datetime


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    locator: str
    title: str | None
    status: str
    reason: str | None
    warning: str | None = None
    has_text: bool = False  # View text has something to show


class PageTextOut(BaseModel):
    locator: str
    title: str | None
    text: str | None  # None for a page read before View text existed: reading the link again fills it


class QuestionOut(BaseModel):
    id: int
    text: str
    times_asked: int
    last_asked_at: datetime
    last_outcome: str | None


class SummaryOut(BaseModel):
    documents: int
    pages: int
    links: int
    notes: int
    last_change_at: datetime | None


class KnowledgeOut(BaseModel):
    summary: SummaryOut
    sources: list[SourceOut]
    notes: list[NoteOut]
    questions: list[QuestionOut]
    has_knowledge: bool


class AskSourceOut(BaseModel):
    title: str
    locator: str
    kind: str
    text: str  # the passage the answer was given from


class AskOut(BaseModel):
    answer: str
    sources: list[AskSourceOut]
    found: bool
    ms: int
