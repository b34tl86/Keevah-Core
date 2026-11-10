"""An organisation's waiting audio uploads (Settings -> Waiting audio): music to play while callers wait, or a
recorded message to play between it. The audio itself is a file named by `key` under WAITING_AUDIO_DIR/<tenant id>/
(backend/services/waiting_audio.py); this row says what it is, who uploaded it, and that they confirmed the rights."""
from datetime import datetime

from sqlalchemy import Boolean, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base, utcnow


class WaitingAudioFile(Base):
    __tablename__ = "waiting_audio_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(16))  # "music" | "message"
    name: Mapped[str] = mapped_column(String(120))  # the file's name as uploaded, tidied
    key: Mapped[str] = mapped_column(String(64))  # sha256 of the phone-ready audio: its file name
    duration_ms: Mapped[int] = mapped_column(Integer)
    # "I have the rights to use this audio on calls", ticked when it was uploaded (an upload without it is refused).
    rights_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_by: Mapped[str | None] = mapped_column(String(254), default=None)  # the person's email, as audit lines
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
