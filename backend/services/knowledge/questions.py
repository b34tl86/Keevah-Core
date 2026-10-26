"""Questions callers asked that the knowledge base could not answer: redacted, grouped and listed."""
import re
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import KnowledgeQuestion

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
LONG_NUMBER = re.compile(r"\d{4,}")
MAX_LENGTH = 500


def redact(text: str) -> str:
    """Names are the caller's to keep; numbers, emails and phone shapes that slip through become "…"."""
    for pattern in (EMAIL, PHONE, LONG_NUMBER):
        text = pattern.sub("…", text)
    return text


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def record(db: Session, tenant_id: int, text: str, outcome: str | None) -> KnowledgeQuestion | None:
    """Count one more ask of this question. The caller commits. None when nothing is left to show."""
    shown = redact(text).strip()[:MAX_LENGTH]
    key = normalise(shown)[:MAX_LENGTH]
    if not key:
        return None
    now = utcnow()
    question = db.scalar(select(KnowledgeQuestion).where(
        KnowledgeQuestion.tenant_id == tenant_id, KnowledgeQuestion.normalised_text == key))
    if question is None:
        question = KnowledgeQuestion(
            tenant_id=tenant_id, normalised_text=key, display_text=shown, times_asked=1,
            first_asked_at=now, last_asked_at=now, last_outcome=outcome)
        db.add(question)
    else:
        question.times_asked += 1
        question.last_asked_at = now
        question.last_outcome = outcome
        question.dismissed_at = None
        question.answered_by_source_id = None
    db.flush()
    return question


def open_questions(db: Session, tenant_id: int, days: int = 30) -> list[KnowledgeQuestion]:
    return list(db.scalars(
        select(KnowledgeQuestion)
        .where(
            KnowledgeQuestion.tenant_id == tenant_id,
            KnowledgeQuestion.dismissed_at.is_(None),
            KnowledgeQuestion.answered_by_source_id.is_(None),
            KnowledgeQuestion.last_asked_at >= utcnow() - timedelta(days=days),
        )
        .order_by(KnowledgeQuestion.times_asked.desc(), KnowledgeQuestion.last_asked_at.desc())
    ))
