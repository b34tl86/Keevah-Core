"""The email channel: the platform's own email server (System page, else SMTP_* in .env)."""
import html

from sqlalchemy.orm import Session

from backend.services import email_service
from backend.services.notifications import Notice, Recipient


class EmailChannel:
    name = "email"

    def configured(self, db: Session) -> bool:
        return email_service.resolve_smtp_config(db) is not None

    def send(self, db: Session, to: Recipient, notice: Notice) -> tuple[bool, str]:
        config = email_service.resolve_smtp_config(db)
        if config is None:
            return False, "No email server is set up"
        if not to.email:
            return False, "No email address"
        lines = [*notice.lines, *([notice.link] if notice.link else [])]
        text = "\n\n".join(lines)
        paragraphs = "".join(f"<p>{html.escape(line)}</p>" for line in notice.lines)
        if notice.link:
            href = html.escape(notice.link, quote=True)
            paragraphs += f'<p><a href="{href}">{html.escape(notice.link)}</a></p>'
        body = f'<div style="font-family:sans-serif">{paragraphs}</div>'
        return email_service.send_email_sync(config, to.email, notice.subject, text, body)
