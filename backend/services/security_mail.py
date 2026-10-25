"""Account emails: codes that prove you control an address, and notices that something changed on your account."""
import html
import logging

from backend.services import email_service
from backend.services.email_service import SmtpConfig

log = logging.getLogger(__name__)

_CODE_PURPOSES = {
    "password_reset": ("Your Keevah password reset code",
                       "Use this code to choose a new password for your Keevah account."),
    "email_change": ("Confirm your new Keevah email address",
                     "Use this code to confirm this address for your Keevah account."),
}
_FOOTER = "If this wasn't you, ignore this email and tell your administrator."


def _send(config: SmtpConfig, to: str, subject: str, lines: list[str]) -> bool:
    text = "\n\n".join(lines)
    body = "".join(f"<p>{html.escape(line)}</p>" for line in lines)
    ok, detail = email_service.send_email_sync(config, to, subject, text, f"<div style=\"font-family:sans-serif\">{body}</div>")
    if not ok:
        log.warning("Account email to a user failed: %s", detail)
    return ok


def send_code(config: SmtpConfig, to: str, purpose: str, code: str) -> bool:
    subject, intro = _CODE_PURPOSES[purpose]
    return _send(config, to, subject, [intro, f"Your code: {code}", "It works for 15 minutes.", _FOOTER])


def send_notice(config: SmtpConfig, to: str, subject: str, message: str) -> bool:
    """"Your email address was changed", "Your password was reset" and the like: best effort."""
    return _send(config, to, subject, [message, _FOOTER])
