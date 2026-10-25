"""Alerts to the people who run the platform. A channel is a way of reaching someone (email today); a notice is
what to say. Later channels (SMS, chat) plug in by adding to `channels()`."""
import logging
from dataclasses import dataclass, field
from typing import Literal, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

log = logging.getLogger(__name__)


@dataclass
class Notice:
    subject: str
    lines: list[str] = field(default_factory=list)
    severity: Literal["info", "warning", "critical"] = "info"
    link: str | None = None


@dataclass
class Recipient:
    name: str
    email: str | None
    phone: str | None = None


class Channel(Protocol):
    name: str

    def configured(self, db: Session) -> bool: ...

    def send(self, db: Session, to: Recipient, notice: Notice) -> tuple[bool, str]: ...


def channels() -> list[Channel]:
    from backend.services.notifications.email import EmailChannel

    return [EmailChannel()]


def notify_operators(db: Session, notice: Notice) -> list[tuple[Recipient, bool, str]]:
    """Send a notice to every active super admin over every configured channel.

    One result per recipient and channel. With no channel set up, each recipient gets one not-sent result."""
    from backend.models import User, UserRole

    operators = db.scalars(select(User).where(User.role == UserRole.super_admin, User.is_active.is_(True))
                           .order_by(User.id)).all()
    recipients = [Recipient(name=u.full_name, email=u.email) for u in operators]
    active = [c for c in channels() if c.configured(db)]
    results: list[tuple[Recipient, bool, str]] = []
    for recipient in recipients:
        if not active:
            results.append((recipient, False, "No email server is set up"))
            continue
        for channel in active:
            try:
                ok, detail = channel.send(db, recipient, notice)
            except Exception as exc:  # one broken channel must not stop the others
                log.exception("Alert over %s failed", channel.name)
                ok, detail = False, f"Couldn't send: {exc}"
            results.append((recipient, ok, detail))
    return results
