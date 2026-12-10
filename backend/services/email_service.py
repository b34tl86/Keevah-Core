import asyncio
import html
import logging
import re
import smtplib
import ssl
import unicodedata
from dataclasses import dataclass
from datetime import UTC
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.config import settings
from backend.database import SessionLocal
from backend.models import CallLog, Disposition, Membership, Tenant, User
from backend.services import audit_service, local_time
from backend.services.branding import DEFAULT_LINK_COLOR, EmailBrand, InlineImage, email_brand
from backend.services.email_settings import (
    get_decrypted_smtp_password,
    get_raw_email_settings,
)
from backend.services.public_links import public_url

log = logging.getLogger(__name__)

NO_SERVER = "No email server is set up. A super admin can add one on the System page."
NO_RECIPIENT = ("This organisation has no address for call summaries. Add one in Reception settings → Email "
                "notifications, under Send call summaries to.")
NO_NOTES_ADDRESS = "Notes not sent: the department has no notes address"
NO_TLS = ("The email server isn't set to use encryption, so the call wasn't sent. A super admin can turn on TLS on "
          "the System page.")


def is_encrypted(config: "SmtpConfig") -> bool:
    """Port 465 is TLS from the start; any other port needs STARTTLS switched on."""
    return config.port == 465 or config.use_tls


@dataclass
class SmtpConfig:
    host: str
    port: int
    username: str | None
    password: str | None
    from_email: str
    use_tls: bool


def resolve_smtp_config(db: Session, tenant: Tenant | None = None) -> SmtpConfig | None:
    """The platform's email server: the one saved on the System page, else SMTP_* in .env, else None.

    Without a From address, an organisation's emails come from no-reply@<subdomain>.keevah.ai.
    """
    raw = get_raw_email_settings(db)
    if raw.get("smtp_host"):
        host, port, username = raw["smtp_host"].strip(), raw.get("smtp_port") or 587, raw.get("smtp_username")
        password, from_email, use_tls = get_decrypted_smtp_password(raw), raw.get("smtp_from_email"), raw.get("smtp_use_tls", True)
    elif settings.smtp_host and settings.smtp_host.strip():
        host, port = settings.smtp_host.strip(), settings.smtp_port
        username = settings.smtp_username.strip() if settings.smtp_username else None
        password, from_email, use_tls = settings.smtp_password, settings.smtp_from_email, settings.smtp_use_tls
    else:
        return None
    default_from = f"no-reply@{tenant.subdomain}.keevah.ai" if tenant else "no-reply@keevah.ai"
    return SmtpConfig(host=host, port=port, username=username, password=password,
                      from_email=(from_email or "").strip() or default_from, use_tls=bool(use_tls))


@dataclass(frozen=True)
class Attachment:
    filename: str
    content_type: str
    path: Path


ATTACHMENT_NAME = re.compile(r"[a-z0-9-]+-\d{8}-\d{6}\.(csv|xlsx|pdf)")  # fullmatch: a "$" lets a trailing newline by
ATTACHMENT_TYPES = frozenset({"text/csv", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                              "application/pdf"})
_LINE_BREAKS = dict.fromkeys(map(ord, "\t\r\n\x0b\x0c\x85\u2028\u2029"), " ")
_REMOVED = {"Cc", "Cf", "Cs", "Zl", "Zp"}


def clean_subject(value: str) -> str:
    """One line, no control or direction-changing characters: a subject can't add headers or reorder itself."""
    kept = "".join(c for c in value.translate(_LINE_BREAKS) if unicodedata.category(c) not in _REMOVED)
    return " ".join(kept.split())


def _sync_send_email(
    config: SmtpConfig,
    to_email: str,
    subject: str,
    text_content: str,
    html_content: str,
    timeout: int = 12,
    attachments: list[Attachment] | None = None,
    inline_images: list[InlineImage] | None = None,
) -> tuple[bool, str]:
    """Synchronously send an email using Python's standard smtplib. A message that can't be built fails here,
    before any connection is opened, and never raises."""
    try:
        msg = EmailMessage()
        msg["Subject"] = clean_subject(subject)
        msg["From"] = config.from_email
        msg["To"] = to_email
        msg.set_content(text_content)
        msg.add_alternative(html_content, subtype="html")
        for image in inline_images or []:
            maintype, subtype = image.content_type.split("/", 1)
            msg.get_payload()[1].add_related(image.data, maintype, subtype, cid=f"<{image.cid}>")
        for attachment in attachments or []:
            if (not ATTACHMENT_NAME.fullmatch(attachment.filename)
                    or attachment.content_type not in ATTACHMENT_TYPES):
                return False, "Couldn't build the email: unexpected attachment"
            maintype, subtype = attachment.content_type.split("/", 1)
            msg.add_attachment(attachment.path.read_bytes(), maintype=maintype, subtype=subtype,
                               filename=attachment.filename)
    except Exception as exc:
        return False, f"Couldn't build the email: {exc}"

    try:
        context = ssl.create_default_context()
        if config.port == 465:
            # Direct SSL
            with smtplib.SMTP_SSL(config.host, config.port, context=context, timeout=timeout) as server:
                if config.username and config.password:
                    server.login(config.username, config.password)
                server.send_message(msg)
        else:
            # Standard SMTP with STARTTLS if enabled
            with smtplib.SMTP(config.host, config.port, timeout=timeout) as server:
                if config.use_tls:
                    server.starttls(context=context)
                if config.username and config.password:
                    server.login(config.username, config.password)
                server.send_message(msg)
        return True, "Email sent successfully"
    except smtplib.SMTPAuthenticationError as exc:
        return False, f"Authentication failed: {exc.smtp_error.decode(errors='replace') if isinstance(exc.smtp_error, bytes) else exc.smtp_error}"
    except (smtplib.SMTPConnectError, TimeoutError) as exc:
        return False, f"Connection to {config.host}:{config.port} timed out or failed: {exc}"
    except smtplib.SMTPException as exc:
        return False, f"SMTP error: {exc}"
    except OSError as exc:
        return False, f"Network error connecting to {config.host}:{config.port} ({exc})"
    except Exception as exc:
        return False, f"Unexpected error sending email: {exc}"


def send_email_sync(config: SmtpConfig, to_email: str, subject: str, text_content: str, html_content: str,
                    attachments: list[Attachment] | None = None) -> tuple[bool, str]:
    """For callers already off the event loop (sync routes, background tasks)."""
    if attachments:
        return _sync_send_email(config, to_email, subject, text_content, html_content, attachments=attachments)
    return _sync_send_email(config, to_email, subject, text_content, html_content)


async def send_email(
    config: SmtpConfig,
    to_email: str,
    subject: str,
    text_content: str,
    html_content: str,
) -> tuple[bool, str]:
    """Asynchronously send email in thread pool."""
    return await asyncio.to_thread(
        _sync_send_email, config, to_email, subject, text_content, html_content
    )


def format_call_email(tenant: Tenant, log: CallLog, *, details: bool = True, summary: bool = True,
                      transcript: bool | None = None, sent_by: str | None = None,
                      brand: EmailBrand | None = None, link: bool = True) -> tuple[str, str, str]:
    """Generate (subject, plain_text, html) for a finished call.

    details: who called (name, company, number, callback number, reference). summary: the intent, AI summary, action
    items and voicemail. transcript: None follows the organisation's setting. sent_by: a member sent it by hand.
    brand: the organisation's colour, logo and footer line (#22); None leaves the email as it always was.
    link: False leaves out "View in Keevah", for someone with no account to sign in with.
    The time, length and outcome of the call are always there."""
    caller_disp = log.caller_name or "Unknown caller"
    if log.caller_company:
        caller_disp += f" ({log.caller_company})"
    caller_phone = log.caller_id or "Anonymous"

    disposition_map = {
        Disposition.completed: "Completed",
        Disposition.transferred: f"Transferred (Ext {log.transferred_to_extension or 'Unknown'})",
        Disposition.voicemail: "Voicemail recorded",
        Disposition.abandoned: "Caller hung up",
        Disposition.blocked: "Blocked",
    }
    disp_text = disposition_map.get(log.disposition, str(log.disposition))

    started = None
    if log.started_at:
        local = log.started_at.replace(tzinfo=UTC).astimezone(local_time.zone(tenant.time_zone or "UTC"))
        started = f"{local:%d %b %Y, %H:%M} {local.tzname()}"
    if details:
        subject = f"[{tenant.name}] Call from {caller_phone} ({caller_disp}) - {disp_text}"
    else:
        subject = f"[{tenant.name}] Call on {started or 'an unknown date'} - {disp_text}"
    if log.is_test:
        subject = f"[Test call] {subject}"
    reference = log.reference_number if details else None
    callback = log.callback_number if details else None
    intent = log.intent_detected if summary else None
    action_items = log.action_items if summary else None
    voicemail = log.voicemail_message if summary else None

    # Plain text version
    lines = [
        "KEEVAH AI RECEPTIONIST CALL SUMMARY",
        f"Organisation: {tenant.name}",
        *([f"Caller: {caller_disp} <{caller_phone}>"] if details else []),
        f"Started: {started or 'N/A'}",
        f"Duration: {log.duration_seconds}s",
        f"Disposition: {disp_text}",
    ]
    if reference:
        lines.append(f"Reference Number: {reference}")
    if intent:
        lines.append(f"Detected Intent: {intent}")
    if callback:
        lines.append(f"Callback Number: {callback}")

    if summary:
        lines.append("")
        lines.append("--- AI SUMMARY ---")
        lines.append(log.ai_summary or "No summary available.")

    if action_items:
        lines.append("")
        lines.append("--- ACTION ITEMS ---")
        for item in action_items:
            lines.append(f"• {item}")

    if voicemail:
        lines.append("")
        lines.append("--- VOICEMAIL MESSAGE ---")
        lines.append(voicemail)

    wanted = bool(tenant.email_include_transcript) if transcript is None else transcript
    include_transcript = wanted and bool(log.transcripts)
    call_link = public_url(f"/call-logs/{log.id}") if link and log.id else None
    if call_link:
        lines.append("")
        lines.append(f"View in Keevah: {call_link}")

    if include_transcript:
        lines.append("")
        lines.append("--- CONVERSATION TRANSCRIPT ---")
        for t in log.transcripts:
            speaker_label = "AI" if str(t.speaker).endswith("ai") else "Caller"
            lines.append(f"[{speaker_label}] {t.text}")

    footer = (f"Sent by {sent_by} from Keevah for {tenant.name}. Don't forward it outside {tenant.name}."
              if sent_by else f"Sent automatically by Keevah AI Receptionist for {tenant.name}.")
    if brand and brand.footer:  # the organisation's line, above Keevah's own
        lines.append("")
        lines.append(brand.footer)
    if sent_by:
        lines.append("")
        lines.append(footer)
    plain_text = "\n".join(lines)

    # HTML version with elegant, email-client friendly styling
    action_items_html = ""
    if action_items:
        items_li = "".join(f"<li style='margin-bottom: 6px;'>{html.escape(str(item))}</li>" for item in action_items)
        action_items_html = f"""
        <div style="margin-top: 20px; padding: 14px 16px; background: #fefce8; border-left: 4px solid #eab308; border-radius: 6px;">
            <h3 style="margin: 0 0 8px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px; color: #854d0e;">Action Items</h3>
            <ul style="margin: 0; padding-left: 18px; color: #713f12; font-size: 14px; line-height: 1.5;">{items_li}</ul>
        </div>
        """

    voicemail_html = ""
    if voicemail:
        voicemail_html = f"""
        <div style="margin-top: 20px; padding: 14px 16px; background: #eff6ff; border-left: 4px solid #3b82f6; border-radius: 6px;">
            <h3 style="margin: 0 0 8px 0; font-size: 14px; text-transform: uppercase; letter-spacing: 0.5px; color: #1e40af;">Voicemail Message</h3>
            <p style="margin: 0; color: #1e3a8a; font-size: 14px; line-height: 1.5; font-style: italic;">&ldquo;{html.escape(voicemail)}&rdquo;</p>
        </div>
        """

    link_html = ""
    if call_link:
        link_html = f"""
        <p style="margin: 20px 0 0 0; font-size: 14px;"><a href="{html.escape(call_link, quote=True)}" style="color: {brand.link_color if brand else DEFAULT_LINK_COLOR};">View in Keevah</a></p>
        """

    transcripts_html = ""
    if include_transcript:
        dialog_rows = []
        for t in log.transcripts:
            is_ai = str(t.speaker).endswith("ai")
            speaker_badge = (
                "<span style='display:inline-block; padding: 2px 6px; font-size: 11px; font-weight: 600; background: #e0e7ff; color: #3730a3; border-radius: 4px; margin-right: 8px;'>AI</span>"
                if is_ai
                else "<span style='display:inline-block; padding: 2px 6px; font-size: 11px; font-weight: 600; background: #f3f4f6; color: #374151; border-radius: 4px; margin-right: 8px;'>Caller</span>"
            )
            dialog_rows.append(
                f"<div style='margin-bottom: 8px; font-size: 13px; line-height: 1.5;'>{speaker_badge}<span style='color: #1f2937;'>{html.escape(t.text)}</span></div>"
            )
        dialog_content = "".join(dialog_rows)
        transcripts_html = f"""
        <div style="margin-top: 24px; border-top: 1px solid #e5e7eb; pt-16; padding-top: 16px;">
            <h3 style="margin: 0 0 12px 0; font-size: 13px; text-transform: uppercase; letter-spacing: 0.5px; color: #6b7280;">Full Conversation Transcript</h3>
            <div style="background: #fafafa; border: 1px solid #f3f4f6; border-radius: 8px; padding: 14px;">{dialog_content}</div>
        </div>
        """

    caller_row_html = "" if not details else f"""<tr>
                            <td style="padding: 6px 0; color: #6b7280; width: 140px;">Caller:</td>
                            <td style="padding: 6px 0; font-weight: 600; color: #111827;">{html.escape(caller_disp)} <span style="font-weight: normal; color: #6b7280;">({html.escape(caller_phone)})</span></td>
                        </tr>"""
    summary_html = "" if not summary else f"""<div style="background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px;">
                        <h3 style="margin: 0 0 8px 0; font-size: 13px; text-transform: uppercase; letter-spacing: 0.5px; color: #475569;">Summary</h3>
                        <p style="margin: 0; font-size: 14px; line-height: 1.6; color: #1e293b;">{html.escape(log.ai_summary or "No summary available.")}</p>
                    </div>"""

    header_cell_html = f"""<td style="padding: 20px 24px; background: #0f172a; color: #ffffff;">
                    <div style="font-size: 12px; font-weight: 600; letter-spacing: 1px; text-transform: uppercase; color: #94a3b8;">Keevah AI Receptionist</div>
                    <div style="font-size: 18px; font-weight: 700; margin-top: 4px;">{html.escape(tenant.name)}</div>
                </td>"""
    brand_footer_html = ""
    if brand:
        if brand.logo:  # the logo replaces the "Keevah AI Receptionist" label
            plate = "background: #ffffff; border-radius: 6px; padding: 4px; " if brand.logo_on_plate else ""
            top_html = (f'<img src="cid:{brand.logo.cid}" alt="{html.escape(tenant.name, quote=True)}" height="40" '
                        f'style="display: block; height: 40px; max-width: 200px; width: auto; {plate}border: 0;">')
        else:
            top_html = ('<div style="font-size: 12px; font-weight: 600; letter-spacing: 1px; text-transform: uppercase; '
                        'color: #ffffff;">Keevah AI Receptionist</div>')
        header_cell_html = f"""<td bgcolor="{brand.color}" style="padding: 20px 24px; background: {brand.color}; color: #ffffff;">
                    {top_html}
                    <div style="font-size: 18px; font-weight: 700; margin-top: {10 if brand.logo else 4}px;">{html.escape(tenant.name)}</div>
                </td>"""
        if brand.footer:  # above Keevah's own footer line
            brand_footer_html = f'<div style="margin-bottom: 8px; color: #64748b;">{html.escape(brand.footer)}</div>'

    html_content = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f9fafb; margin: 0; padding: 24px; color: #111827;">
        <table width="100%" border="0" cellspacing="0" cellpadding="0" style="max-width: 600px; margin: 0 auto; background: #ffffff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; box-shadow: 0 1px 3px rgba(0,0,0,0.05);">
            <tr>
                {header_cell_html}
            </tr>
            <tr>
                <td style="padding: 24px;">
                    <table width="100%" border="0" cellspacing="0" cellpadding="0" style="margin-bottom: 20px; font-size: 14px; border-collapse: collapse;">
                        {caller_row_html}
                        <tr>
                            <td style="padding: 6px 0; color: #6b7280; width: 140px;">Disposition:</td>
                            <td style="padding: 6px 0; font-weight: 600; color: #111827;">{html.escape(disp_text)}</td>
                        </tr>
                        <tr>
                            <td style="padding: 6px 0; color: #6b7280;">Time:</td>
                            <td style="padding: 6px 0; color: #374151;">{html.escape(started or 'N/A')} ({log.duration_seconds}s)</td>
                        </tr>
                        {f"<tr><td style='padding: 6px 0; color: #6b7280;'>Reference #:</td><td style='padding: 6px 0; font-family: monospace; color: #111827;'>{html.escape(reference)}</td></tr>" if reference else ""}
                        {f"<tr><td style='padding: 6px 0; color: #6b7280;'>Intent:</td><td style='padding: 6px 0; color: #374151;'>{html.escape(intent)}</td></tr>" if intent else ""}
                        {f"<tr><td style='padding: 6px 0; color: #6b7280;'>Callback:</td><td style='padding: 6px 0; font-weight: 600; color: #111827;'>{html.escape(callback)}</td></tr>" if callback else ""}
                    </table>

                    {summary_html}

                    {action_items_html}
                    {voicemail_html}
                    {link_html}
                    {transcripts_html}
                </td>
            </tr>
            <tr>
                <td style="padding: 16px 24px; background: #f8fafc; border-top: 1px solid #e5e7eb; font-size: 12px; color: #94a3b8; text-align: center;">
                    {brand_footer_html}{html.escape(footer)}
                </td>
            </tr>
        </table>
    </body>
    </html>
    """

    return subject, plain_text, html_content


def _send_call_email(config: SmtpConfig, to: str, subject: str, plain_text: str, html_content: str,
                     brand: EmailBrand | None) -> tuple[bool, str]:
    """Sends a call email, with the organisation's logo inline when it has one."""
    if brand and brand.logo:
        return _sync_send_email(config, to, subject, plain_text, html_content, inline_images=[brand.logo])
    return _sync_send_email(config, to, subject, plain_text, html_content)


def should_send_email_for_call(trigger: str, log: CallLog) -> bool:
    """Determine if call log matches notification trigger criteria."""
    if trigger == "action_required":
        return bool(
            log.disposition in (Disposition.voicemail, Disposition.abandoned)
            or log.voicemail_message
            or (log.action_items and len(log.action_items) > 0)
        )
    return True


def send_call_summary_job(tenant_id: int, call_log_id: int, db_engine: Any = None) -> None:
    """Background task: email a finished call's summary to the organisation's recipient, if it has one."""
    session_factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
    with session_factory() as db:
        tenant = db.get(Tenant, tenant_id)
        if not tenant or not tenant.notification_email:
            return
        call_log = db.scalar(
            select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_log_id))
        if not call_log:
            return
        # A test call's summary always goes: it proves email delivery too.
        if not call_log.is_test and not should_send_email_for_call(tenant.email_trigger or "all", call_log):
            log.info("Call %s skipped email notification (trigger=%s)", call_log_id, tenant.email_trigger)
            return

        deliver_call_summary(db, tenant, call_log)


def deliver_call_summary(db: Session, tenant: Tenant, call_log: CallLog) -> tuple[bool, str]:
    """Emails the call's summary to the organisation's recipient now, whatever the email trigger says. A failure goes
    in the audit log, as after a call. Returns (sent, why not)."""
    to = tenant.notification_email
    if not to:
        return False, NO_RECIPIENT
    config = resolve_smtp_config(db, tenant)
    if not config:
        _record_failure(db, tenant, call_log.id, NO_SERVER, to=to)
        return False, NO_SERVER
    brand = email_brand(db, tenant)
    subject, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
    ok, msg = _send_call_email(config, to, subject, plain_text, html_content, brand)
    if ok:
        log.info("Sent call summary email for call %s to %s", call_log.id, to)
        return True, ""
    _record_failure(db, tenant, call_log.id, msg, to=to)
    return False, msg


def send_call_to_member(db: Session, tenant: Tenant, call_log: CallLog, config: SmtpConfig, to: str, sent_by: str, *,
                        details: bool, summary: bool, transcript: bool, link: bool = True) -> tuple[bool, str]:
    """Emails the chosen parts of a call to one person, over an encrypted connection only (the caller checks with
    is_encrypted first). link=False leaves out "View in Keevah", for a staff-directory person with no account. A
    failure goes in the audit log. Returns (sent, why not)."""
    brand = email_brand(db, tenant)
    subject, plain_text, html_content = format_call_email(
        tenant, call_log, details=details, summary=summary, transcript=transcript, sent_by=sent_by, brand=brand,
        link=link)
    ok, msg = _send_call_email(config, to, subject, plain_text, html_content, brand)
    if ok:
        log.info("Emailed call %s to %s", call_log.id, to)
        return True, ""
    _record_failure(db, tenant, call_log.id, msg, to=to)
    return False, msg


def send_department_notes_job(tenant_id: int, call_log_id: int, department: str, db_engine: Any = None,
                               person: str | None = None) -> None:
    """Background task: email a call's notes to the department it was put through to (the subject names the person
    when the caller asked for one). The address is read now, from
    the organisation's saved options. If the department has lost its address since the call (or was renamed or
    removed), nothing is sent and the audit log says so; if its notes were switched to Never, nothing is sent.
    The department's address never goes in the logs: the audit entry keeps it."""
    session_factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
    with session_factory() as db:
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            return
        option = (tenant.department_options or {}).get(department) or {}
        address = option.get("notes_email")
        if not address:
            _record_failure(db, tenant, call_log_id, NO_NOTES_ADDRESS, to=None, department=department)
            return
        if option.get("send_notes", "never") == "never":  # switched off since the call: the organisation's choice
            return
        call_log = db.scalar(
            select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_log_id))
        if not call_log:
            return
        extra = {"department": department}
        config = resolve_smtp_config(db, tenant)
        if not config:
            _record_failure(db, tenant, call_log_id, NO_SERVER, to=address, **extra)
            return
        brand = email_brand(db, tenant)
        _, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
        named = person or department.replace("_", " ")  # as the dashboard shows it: "customer service"
        subject = f"Call notes: {call_log.caller_name or call_log.caller_id or 'Unknown caller'} for {named}"
        if call_log.is_test:  # from Setup's test call, as the summary email says too
            subject = f"[Test call] {subject}"
        ok, msg = _send_call_email(config, address, subject, plain_text, html_content, brand)
        if ok:
            log.info("Sent call notes for call %s to the %s department", call_log_id, department)
        else:
            _record_failure(db, tenant, call_log_id, msg, to=address, **extra)


RETURN_CALL_SUBJECT = "Message from a caller returning your call"


def send_return_call_message_job(tenant_id: int, call_log_id: int, db_engine: Any = None) -> None:
    """Background task (#58): a caller who rang back a colleague left a message instead of being put through, so the
    colleague gets it too. It goes to every active member of the organisation with that extension. The organisation's
    usual summary email and Call logs carry the message whether or not anyone matches."""
    session_factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
    with session_factory() as db:
        tenant = db.get(Tenant, tenant_id)
        call_log = db.scalar(
            select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_log_id))
        if not tenant or not call_log or (call_log.return_call or {}).get("outcome") != "message":
            return
        extension = (call_log.return_call or {}).get("extension")
        if not extension:
            return
        addresses = list(dict.fromkeys(db.scalars(
            select(User.email).join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == tenant.id, Membership.is_active.is_(True),
                   Membership.accepted_at.is_not(None), User.is_active.is_(True),
                   Membership.extension == extension, User.email.is_not(None), User.email != "")
            .order_by(Membership.id))))
        if not addresses:
            return
        config = resolve_smtp_config(db, tenant)
        if not config:
            for address in addresses:
                _record_failure(db, tenant, call_log_id, NO_SERVER, to=address)
            return
        brand = email_brand(db, tenant)
        _, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
        subject = f"[Test call] {RETURN_CALL_SUBJECT}" if call_log.is_test else RETURN_CALL_SUBJECT
        for address in addresses:
            ok, msg = _send_call_email(config, address, subject, plain_text, html_content, brand)
            if ok:
                log.info("Sent a return call message for call %s to a colleague", call_log_id)
            else:
                _record_failure(db, tenant, call_log_id, msg, to=address)


def _record_failure(db: Session, tenant: Tenant, call_log_id: int, reason: str, *, to: str | None,
                    **details: str) -> None:
    """A summary or department's notes nobody receives must not fail silently: it goes in the organisation's audit log
    (with the address, if there was one), and the System page counts them. A department's notes are logged by
    department and call only: a refused recipient's error names the address."""
    if "department" in details:
        log.error("Call notes for call %s to the %s department not sent; see the audit log", call_log_id,
                  details["department"])
    else:
        log.error("Call email for call %s to %s not sent: %s", call_log_id, to, reason)
    audit_service.record(db, "call_logs.email_failed", tenant_id=tenant.id, outcome="failure",
                         target_type="call_log", target_id=call_log_id,
                         details={**({"to": to} if to else {}), "reason": reason[:300], **details})
    db.commit()


async def send_test_email(config: SmtpConfig, recipient: str, organisation: str | None = None) -> tuple[bool, str]:
    who = html.escape(organisation) if organisation else "Keevah"
    subject = f"[{organisation or 'Keevah'}] Test email from Keevah"
    text = f"This test email shows that call summaries for {organisation or 'Keevah'} can be delivered to this address."
    html_msg = f"""
    <div style="font-family: sans-serif; padding: 20px; max-width: 500px; border: 1px solid #e5e7eb; border-radius: 8px;">
        <h2 style="color: #0f172a; margin-top: 0;">Email is working</h2>
        <p style="color: #334155; line-height: 1.5;">Call summaries for <strong>{who}</strong> can be delivered to this address.</p>
        <p style="color: #64748b; font-size: 12px; margin-bottom: 0;">Sent via {html.escape(config.host)}:{config.port}</p>
    </div>
    """
    ok, msg = await send_email(config, recipient, subject, text, html_msg)
    return (True, f"Test email sent to {recipient}") if ok else (False, msg)


async def test_system_smtp(db: Session, recipient: str) -> tuple[bool, str]:
    """System page: send a test email through the platform server to the super admin who asked."""
    config = resolve_smtp_config(db)
    if not config:
        return False, NO_SERVER
    return await send_test_email(config, recipient)


async def test_smtp_connection(tenant: Tenant, db: Session) -> tuple[bool, str]:
    """Reception settings: send a test email to the organisation's saved recipient through the platform server."""
    config = resolve_smtp_config(db, tenant)
    if not config:
        return False, NO_SERVER
    if not tenant.notification_email:
        return False, "Add a recipient and save first; the test email goes to the saved address."
    return await send_test_email(config, tenant.notification_email, tenant.name)
