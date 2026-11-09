"""Account emails: codes that prove you control an address, and notices that something changed on your account."""
import html
import logging

from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from backend.services import email_service
from backend.services.email_service import SmtpConfig, resolve_smtp_config

log = logging.getLogger(__name__)

_CODE_PURPOSES = {
    "password_reset": ("Your Keevah password reset code",
                       "Use this code to choose a new password for your Keevah account."),
    "email_change": ("Confirm your new Keevah email address",
                     "Use this code to confirm this address for your Keevah account."),
}
_FOOTER = "If this wasn't you, ignore this email and tell your administrator."


def _send(config: SmtpConfig, to: str, subject: str, lines: list[str], *, link: str | None = None) -> bool:
    """One paragraph per line. The line that is exactly `link` is a clickable link in the HTML part."""
    text = "\n\n".join(lines)
    body = "".join(f"<p><a href=\"{html.escape(line)}\">{html.escape(line)}</a></p>" if line == link
                   else f"<p>{html.escape(line)}</p>" for line in lines)
    ok, detail = email_service.send_email_sync(config, to, subject, text, f"<div style=\"font-family:sans-serif\">{body}</div>")
    if not ok:
        log.warning("Account email to a user failed: %s", detail)
    return ok


def send_code(config: SmtpConfig, to: str, purpose: str, code: str) -> bool:
    subject, intro = _CODE_PURPOSES[purpose]
    return _send(config, to, subject, [intro, f"Your code: {code}", "It works for 15 minutes.", _FOOTER])


INVITE_SUBJECT = "You're invited to Keevah"


def send_invite(config: SmtpConfig, to: str, link: str, organisation: str | None, *, joining: bool = False) -> bool:
    """The link to join an organisation (and choose a password, for a new account). Its token sits after "#", so
    opening it never puts it in a server's logs. `joining`: they already have a Keevah account, so there's no
    password to choose."""
    where = f"{organisation} on Keevah" if organisation else "Keevah"
    if joining:
        return _send(config, to, f"You've been added to {organisation or 'an organisation'} on Keevah", [
            f"You've been added to {where}. Open this link to join, with the account you already have:",
            link,
            "The link works once, for 72 hours. If it has expired, ask your administrator to send a new one.",
            "If you weren't expecting this, you can ignore this email.",
        ], link=link)
    return _send(config, to, INVITE_SUBJECT, [
        f"You've been invited to join {where}. Choose a password to set up your account:",
        link,
        "The link works once, for 72 hours. If it has expired, ask your administrator to send a new one.",
        "If you weren't expecting this, you can ignore this email.",
    ], link=link)


def send_notice(config: SmtpConfig, to: str, subject: str, message: str) -> bool:
    """"Your email address was changed", "Your password was reset" and the like: best effort."""
    return _send(config, to, subject, [message, _FOOTER])


PASSWORD_CHANGED = ("Your Keevah password was changed",
                    "The password for your Keevah account was just changed. Other devices were signed out.")
PASSWORD_RESET_BY_EMAIL = ("Your Keevah password was reset",
                           ("The password for your Keevah account was just reset using a code sent to this address. "
                            "You were signed out everywhere."))
PASSWORD_RESET_BY_ADMIN = ("Your Keevah password was reset",
                           "An administrator reset the password for your Keevah account and signed you out everywhere.")
TWO_STEP_ON = ("Two-step sign-in is on for your Keevah account",
               ("Two-step sign-in was turned on for your Keevah account. From now on you'll need a code from your "
                "authenticator app when you sign in."))
TWO_STEP_OFF = ("Two-step sign-in is off for your Keevah account",
                "Two-step sign-in was turned off for your Keevah account. Signing in now needs only your password.")
TWO_STEP_RESET = ("Your Keevah two-step sign-in was reset",
                  ("Two-step sign-in was turned off for your Keevah account by an administrator, and you were signed "
                   "out everywhere. If it's required for your role, you'll set it up again at your next sign-in."))
NEW_RECOVERY_CODES = ("New recovery codes for your Keevah account",
                      "New recovery codes were made for your Keevah account. The old ones no longer work.")


def email_changed(new_email: str) -> tuple[str, str]:
    """Sent to the old address."""
    return ("Your Keevah email address was changed",
            f"The email address for your Keevah account was changed to {new_email}. Other devices were signed out.")


def notify(db: Session, background: BackgroundTasks | None, to: str, notice: tuple[str, str]) -> None:
    """Tell someone about a change to their account's security, when an email server is set up. Sent after the
    response (or straight away without `background`, as from a server command); a failed send is only logged."""
    config = resolve_smtp_config(db)
    if config is None:
        return
    subject, message = notice
    if background is None:
        send_notice(config, to, subject, message)
    else:
        background.add_task(send_notice, config, to, subject, message)
