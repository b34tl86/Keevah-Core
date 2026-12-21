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

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.config import settings
from backend.database import SessionLocal
from backend.models import CallLog, Disposition, Membership, Tenant, User
from backend.services import audit_service, deliveries, local_time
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
        if call_log.kind == "meeting" and (call_log.meeting or {}).get("notes"):
            # Its summary, action items and transcript are the room's: they go only to the person who asked, over an
            # encrypted connection (send_meeting_notes_job), never to the organisation's recipient.
            return
        # A test call's summary always goes: it proves email delivery too.
        if not call_log.is_test and not should_send_email_for_call(tenant.email_trigger or "all", call_log):
            log.info("Call %s skipped email notification (trigger=%s)", call_log_id, tenant.email_trigger)
            return

        deliver_call_summary(db, tenant, call_log)


def _call_parts(tenant: Tenant) -> list[str]:
    """What format_call_email puts in with no choices made: the details and summary, and the transcript if the
    organisation's settings say so."""
    return ["details", "summary"] + (["transcript"] if tenant.email_include_transcript else [])


def deliver_call_summary(db: Session, tenant: Tenant, call_log: CallLog, *, kind: str = "summary",
                         actor: User | None = None, actor_role: str | None = None,
                         request: Request | None = None) -> tuple[bool, str]:
    """Emails the call's summary to the organisation's recipient now, whatever the email trigger says. The audit log
    gets one line for it, sent, failed or not sent (kind "resend", and who pressed it, when a person asked). Returns (sent, why
    not)."""
    to = tenant.notification_email
    if not to:
        return False, NO_RECIPIENT
    parts = _call_parts(tenant)
    who = {"actor": actor, "actor_role": actor_role, "request": request}
    intended = deliveries.org(tenant)
    config = resolve_smtp_config(db, tenant)
    if not config:
        deliveries.record(db, tenant.id, call_log.id, kind=kind, result=deliveries.FAILED, to=to, intended=intended,
                          parts=parts, reason=NO_SERVER, **who)
        return False, NO_SERVER
    if call_log.kind == "meeting" and (call_log.meeting or {}).get("notes") and not is_encrypted(config):
        # the room's notes only ever go over an encrypted connection
        deliveries.record(db, tenant.id, call_log.id, kind=kind, result=deliveries.NOT_SENT, to=to, intended=intended,
                          parts=parts, reason="no_tls", **who)
        return False, NO_TLS
    brand = email_brand(db, tenant)
    subject, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
    ok, msg = _send_call_email(config, to, subject, plain_text, html_content, brand)
    if ok:
        log.info("Sent call summary email for call %s to %s", call_log.id, to)
        deliveries.record(db, tenant.id, call_log.id, kind=kind, result=deliveries.SENT, to=to, intended=intended,
                          parts=parts, **who)
        return True, ""
    deliveries.record(db, tenant.id, call_log.id, kind=kind, result=deliveries.FAILED, to=to, intended=intended,
                      parts=parts, reason=msg, **who)
    return False, msg


def send_call_to_member(db: Session, tenant: Tenant, call_log: CallLog, config: SmtpConfig, to: str, sent_by: str, *,
                        details: bool, summary: bool, transcript: bool, link: bool = True, intended: dict,
                        actor: User | None = None, actor_role: str | None = None,
                        request: Request | None = None) -> tuple[bool, str]:
    """Emails the chosen parts of a call to one person, over an encrypted connection only (the caller checks with
    is_encrypted first). link=False leaves out "View in Keevah", for a staff-directory person with no account.
    intended says who the address is for. The audit log gets one line, sent or failed. Returns (sent, why not)."""
    brand = email_brand(db, tenant)
    subject, plain_text, html_content = format_call_email(
        tenant, call_log, details=details, summary=summary, transcript=transcript, sent_by=sent_by, brand=brand,
        link=link)
    ok, msg = _send_call_email(config, to, subject, plain_text, html_content, brand)
    parts = [p for p, on in (("details", details), ("summary", summary), ("transcript", transcript)) if on]
    result = deliveries.SENT if ok else deliveries.FAILED
    deliveries.record(db, tenant.id, call_log.id, kind="share", result=result, to=to, intended=intended, parts=parts,
                      reason="" if ok else msg, actor=actor, actor_role=actor_role, request=request)
    if ok:
        log.info("Emailed call %s to %s", call_log.id, to)
        return True, ""
    return False, msg


def send_transfer_notes_job(tenant_id: int, call_log_id: int, due: list[tuple[str | None, str | None, bool]],
                            db_engine: Any = None) -> None:
    """Background task (#74): email a call's notes after its transfers. due: (department, person, yes) for each
    transfer whose notes were due, yes being the colleague's answer when they were asked. Who gets them is read now,
    from the staff directory (services/transfer_notes.py): the person the caller asked for, or the department's people
    set to get them. Nobody gets the same call's notes twice. A person the organisation's "who calls can be emailed
    to" setting doesn't allow, or one with no address, gets nothing, and the audit log says so. Addresses never go in
    the logs: the audit entry keeps them. One audit line per recipient (kind "transfer_notes"): sent, failed, or not sent
    (a person or department with nobody to send to)."""
    from backend.routers.call_logs import _StaffGate, _members  # call_logs imports this module
    from backend.services import transfer_notes

    session_factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
    with session_factory() as db:
        tenant = db.get(Tenant, tenant_id)
        if not tenant:
            return
        gate = None
        parts = _call_parts(tenant)
        # address (any case) -> (address, the subject's "for", who the address is for)
        sends: dict[str, tuple[str, str | None, dict]] = {}
        for department, person, yes in due:
            found, problem = transfer_notes.recipients(tenant, department, person, yes)
            where = {"department": department or ""} | ({"person": person} if person else {})
            said = (department or "").replace("_", " ")
            if problem:
                deliveries.record(db, tenant.id, call_log_id, kind="transfer_notes", result=deliveries.NOT_SENT,
                                  to=None, intended=deliveries.staff(person) if person else deliveries.department(said),
                                  parts=parts, reason=problem, extra=where)
            for recipient in found:
                address = recipient.address
                if person and recipient.person is not None:  # the caller asked for this person
                    intended = deliveries.staff(recipient.person["name"])
                elif person and not recipient.department:  # an address from before #74, for a person with no department
                    intended = deliveries.staff(recipient.named)
                else:
                    intended = deliveries.department((recipient.department or recipient.named).replace("_", " "))
                if recipient.person is not None:
                    gate = gate or _StaffGate(db, _members(db, tenant.id), tenant.staff_share_mode)
                    reason = gate.reason(recipient.person)
                    address = gate.address(recipient.person) if reason in (None, "member") else None
                    if address is None:
                        deliveries.record(db, tenant.id, call_log_id, kind="transfer_notes",
                                          result=deliveries.NOT_SENT, to=None, intended=intended, parts=parts,
                                          reason=transfer_notes.NOT_ALLOWED,
                                          extra=where | {"person": recipient.person["name"]})
                        continue
                sends.setdefault(address.casefold(), (address, recipient.named, intended))
        if not sends:
            return
        call_log = db.scalar(
            select(CallLog).options(selectinload(CallLog.transcripts)).where(CallLog.id == call_log_id))
        if not call_log:
            return
        config = resolve_smtp_config(db, tenant)
        if not config:
            for address, _, intended in sends.values():
                deliveries.record(db, tenant.id, call_log_id, kind="transfer_notes", result=deliveries.FAILED,
                                  to=address, intended=intended, parts=parts, reason=NO_SERVER, quiet=True)
            return
        brand = email_brand(db, tenant)
        _, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
        caller = call_log.caller_name or call_log.caller_id or "Unknown caller"
        for address, named, intended in sends.values():
            subject = f"Call notes: {caller} for {named}"
            if call_log.is_test:  # from Setup's test call, as the summary email says too
                subject = f"[Test call] {subject}"
            ok, msg = _send_call_email(config, address, subject, plain_text, html_content, brand)
            if ok:
                log.info("Sent call notes for call %s", call_log_id)
            deliveries.record(db, tenant.id, call_log_id, kind="transfer_notes",
                              result=deliveries.SENT if ok else deliveries.FAILED, to=address, intended=intended,
                              parts=parts, reason="" if ok else msg, quiet=True)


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
        colleagues: dict[str, User] = {}  # one per address, in membership order
        for user in db.scalars(
                select(User).join(Membership, Membership.user_id == User.id)
                .where(Membership.tenant_id == tenant.id, Membership.is_active.is_(True),
                       Membership.accepted_at.is_not(None), User.is_active.is_(True),
                       Membership.extension == extension, User.email.is_not(None), User.email != "")
                .order_by(Membership.id)):
            colleagues.setdefault(user.email, user)
        if not colleagues:
            return
        parts = _call_parts(tenant)
        config = resolve_smtp_config(db, tenant)
        if not config:
            for address, user in colleagues.items():
                deliveries.record(db, tenant.id, call_log_id, kind="return_call", result=deliveries.FAILED,
                                  to=address, intended=deliveries.member(user), parts=parts, reason=NO_SERVER)
            return
        brand = email_brand(db, tenant)
        _, plain_text, html_content = format_call_email(tenant, call_log, brand=brand)
        subject = f"[Test call] {RETURN_CALL_SUBJECT}" if call_log.is_test else RETURN_CALL_SUBJECT
        for address, user in colleagues.items():
            ok, msg = _send_call_email(config, address, subject, plain_text, html_content, brand)
            if ok:
                log.info("Sent a return call message for call %s to a colleague", call_log_id)
            deliveries.record(db, tenant.id, call_log_id, kind="return_call",
                              result=deliveries.SENT if ok else deliveries.FAILED, to=address,
                              intended=deliveries.member(user), parts=parts, reason="" if ok else msg)


MEETING_TEXT_MAX, MEETING_NAME_MAX, MEETING_ITEM_MAX, MEETING_ITEMS_MAX = 5000, 80, 500, 30


def _meeting_time(value: Any, zone: Any) -> Any:
    """A stored meeting time (ISO text, UTC when it has no zone) in the organisation's time zone; None if unreadable."""
    from datetime import datetime
    try:
        moment = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None
    if moment is None:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(zone)


def _minutes(seconds: float) -> str:
    return f"{max(1, round(seconds / 60))} min" if seconds >= 30 else f"{max(0, round(seconds))} sec"


def _meeting_text(value: Any, limit: int) -> str:
    """Untrusted speech turned into text: no control or direction characters, one capped string. Line breaks in a
    summary become spaces here; the email escapes the rest (HTML) or shows it as plain text."""
    return clean_subject(value)[:limit] if isinstance(value, str) else ""


def format_meeting_email(tenant: Tenant, log: CallLog, *, link: bool = True) -> tuple[str, str, str]:
    """(subject, plain_text, html) of a meeting's notes (#57): the summary, action items, each person with when they
    joined and left and how long they stayed, the whole meeting's length, and a link to its Call logs row. Everything
    from the meeting is untrusted text: cleaned, capped, and HTML-escaped in the HTML part."""
    meeting = log.meeting or {}
    zone = local_time.zone(tenant.time_zone or "UTC")
    started = _meeting_time(meeting.get("started_at"), zone)
    ended = _meeting_time(meeting.get("ended_at"), zone)
    total = _minutes((ended - started).total_seconds()) if started and ended else None
    when = f"{started:%d %b %Y, %H:%M} {started.tzname()}" if started else "an unknown time"
    subject = f"[{tenant.name}] Meeting notes: {when}"
    if log.is_test:
        subject = f"[Test call] {subject}"
    subject = clean_subject(subject)[:200]

    summary = clean_subject(log.ai_summary or "")[:MEETING_TEXT_MAX] if log.ai_summary else ""
    items = [i for i in (_meeting_text(a, MEETING_ITEM_MAX) for a in (log.action_items or [])[:MEETING_ITEMS_MAX]) if i]
    rows = []
    for p in (meeting.get("people") or [])[:30]:
        if not isinstance(p, dict) or p.get("outcome") != "joined" or p.get("kind") == "keeva":
            continue
        joined, left = _meeting_time(p.get("joined_at"), zone), _meeting_time(p.get("left_at"), zone)
        stayed = _minutes((left - joined).total_seconds()) if joined and left else None
        rows.append((_meeting_text(p.get("label"), MEETING_NAME_MAX) or "Someone",
                     f"{joined:%H:%M}" if joined else "?", f"{left:%H:%M}" if left else "?", stayed))
    early = meeting.get("notes_ended_reason") in ("limit", "failed")
    early_line = ("Keeva's notes ended early: the time limit for notes was reached, so the end of the meeting isn't "
                  "covered." if meeting.get("notes_ended_reason") == "limit" else
                  "Keeva's notes ended early because of a fault, so the end of the meeting may not be covered.")
    call_link = public_url(f"/call-logs/{log.id}") if link and log.id else None

    lines = [f"Meeting notes, {when}", f"Asked for by {_meeting_text(meeting.get('asked_by'), MEETING_NAME_MAX) or 'a colleague'}."]
    if total:
        lines.append(f"Length: {total}")
    if early:
        lines += ["", early_line]
    lines += ["", "SUMMARY", summary or "No summary was made."]
    if items:
        lines += ["", "ACTION ITEMS", *[f"• {i}" for i in items]]
    if rows:
        lines += ["", "WHO WAS THERE"]
        lines += [f"• {n}: joined {j}, left {l}" + (f", stayed {d}" if d else "") for n, j, l, d in rows]
    if call_link:
        lines += ["", f"View in Keevah: {call_link}"]
    lines += ["", f"Sent automatically by Keevah AI Receptionist for {tenant.name}. Don't forward it outside {tenant.name}."]
    e = html.escape
    body = [f"<h2 style=\"margin:0 0 4px 0;\">Meeting notes</h2><p style=\"margin:0 0 12px 0;color:#475569;\">{e(when)}"
            + (f" &middot; {e(total)}" if total else "") + "</p>"]
    if early:
        body.append(f"<p style=\"color:#b45309;\">{e(early_line)}</p>")
    body.append(f"<h3>Summary</h3><p>{e(summary or 'No summary was made.')}</p>")
    if items:
        body.append("<h3>Action items</h3><ul>" + "".join(f"<li>{e(i)}</li>" for i in items) + "</ul>")
    if rows:
        body.append("<h3>Who was there</h3><ul>" + "".join(
            f"<li>{e(n)}: joined {e(j)}, left {e(l)}" + (f", stayed {e(d)}" if d else "") + "</li>"
            for n, j, l, d in rows) + "</ul>")
    if call_link:
        body.append(f"<p><a href=\"{e(call_link, quote=True)}\" style=\"color: {DEFAULT_LINK_COLOR};\">View in Keevah</a></p>")
    body.append(f"<p style=\"color:#64748b;font-size:12px;\">Sent automatically by Keevah AI Receptionist for "
                f"{e(tenant.name)}. Don't forward it outside {e(tenant.name)}.</p>")
    page = ("<html><body style=\"font-family: sans-serif; color:#111827; max-width:600px;\">" + "".join(body)
            + "</body></html>")
    return subject, "\n".join(lines), page


def _meeting_recipient(db: Session, tenant: Tenant, meeting: dict) -> tuple[str | None, bool, str | None, dict | None]:
    """(address, is a member, why not, who it is for) for the one person who asked. The address of a person the staff
    gate refuses is still given with why not, for the audit line. A dashboard request is that member's own account
    email, if they are an active member of this organisation; a phone request is the staff-list entry whose extension
    is the caller's own (set by the telephony service), if the staff gate allows it. Never anything from the
    transcript, the summary or a request."""
    if meeting.get("via") == "phone":
        from backend.routers.call_logs import _StaffGate, _members  # call_logs imports this module
        extension = str(meeting.get("asked_by_extension") or "").strip()
        if extension:  # a member's own extension first: exactly one active member of this organisation has it
            users = list({u.email: u for u in db.scalars(
                select(User).join(Membership, Membership.user_id == User.id)
                .where(Membership.tenant_id == tenant.id, Membership.is_active.is_(True),
                       Membership.accepted_at.is_not(None), User.is_active.is_(True),
                       Membership.extension == extension, User.email.is_not(None), User.email != ""))}.values())
            if len(users) == 1:
                return users[0].email, True, None, deliveries.member(users[0])
        found = [p for p in tenant.staff_directory or [] if isinstance(p, dict) and extension
                 and str(p.get("extension") or "").strip() == extension]
        if len(found) != 1:  # none, or an ambiguous extension: nobody to send to
            return None, False, "no_address", None
        entry = found[0]
        who = deliveries.staff(entry["name"]) if isinstance(entry.get("name"), str) and entry["name"] else None
        listed = entry.get("email").strip() if isinstance(entry.get("email"), str) and entry["email"].strip() else None
        gate = _StaffGate(db, _members(db, tenant.id), tenant.staff_share_mode)
        if gate.reason(entry):  # reason, not problem: an entry without a name is refused, not a KeyError
            return listed, False, "not_allowed", who
        address = gate.address(entry)
        return (address, False, None, who) if address else (listed, False, "not_allowed", who)
    user_id = meeting.get("asked_by_user_id")
    if not isinstance(user_id, int):
        return None, False, "no_address", None
    user = db.scalar(
        select(User).join(Membership, Membership.user_id == User.id)
        .where(User.id == user_id, Membership.tenant_id == tenant.id, Membership.is_active.is_(True),
               Membership.accepted_at.is_not(None), User.is_active.is_(True), User.email.is_not(None),
               User.email != ""))
    return (user.email, True, None, deliveries.member(user)) if user else (None, False, "no_address", None)


def _set_meeting_email(db: Session, call_log: CallLog, state: str) -> None:
    call_log.meeting = {**(call_log.meeting or {}), "email": state}
    db.commit()


def send_meeting_notes_job(tenant_id: int, call_log_id: int, db_engine: Any = None) -> None:
    """Background task (#57): email a meeting's notes to the person who asked, and nobody else. The row's meeting.email
    says what came of it. A meeting without notes sends nothing. Never raises: it must not fail the ingest."""
    try:
        session_factory = (lambda: Session(db_engine)) if db_engine is not None else SessionLocal
        with session_factory() as db:
            tenant = db.get(Tenant, tenant_id)
            call_log = db.scalar(select(CallLog).where(CallLog.id == call_log_id, CallLog.tenant_id == tenant_id))
            meeting = call_log.meeting if call_log else None
            if not tenant or not meeting or call_log.kind != "meeting" or not meeting.get("notes"):
                return
            from backend.services import caller_data  # it imports more than this module needs at load time
            if caller_data.is_opted_out(db, tenant_id, call_log.caller_e164):
                return  # kept private (#37): nothing that was said is kept, so nothing is sent
            to, is_member, why, intended = _meeting_recipient(db, tenant, meeting)
            if intended is None:  # still the colleague who asked, by the name the meeting kept
                name = _meeting_text(meeting.get("asked_by"), MEETING_NAME_MAX)
                intended = {"type": "staff" if meeting.get("via") == "phone" else "member", "name": name} if name else None

            def delivery(result: str, reason: str = "") -> None:  # one line; addresses stay out of the server log
                deliveries.record(db, tenant.id, call_log.id, kind="meeting_notes", result=result, to=to,
                                  intended=intended, parts=["notes"], reason=reason, quiet=True)

            if not to or why:
                delivery(deliveries.NOT_SENT, why or "no_address")
                _set_meeting_email(db, call_log, why or "no_address")
                return
            config = resolve_smtp_config(db, tenant)
            if not config:
                delivery(deliveries.FAILED, NO_SERVER)
                _set_meeting_email(db, call_log, "failed")
                return
            if not is_encrypted(config):
                delivery(deliveries.NOT_SENT, "no_tls")
                _set_meeting_email(db, call_log, "no_tls")
                return
            subject, plain_text, html_content = format_meeting_email(tenant, call_log, link=is_member)
            ok, msg = _send_call_email(config, to, subject, plain_text, html_content, None)
            if not ok:
                delivery(deliveries.FAILED, msg)
                _set_meeting_email(db, call_log, "failed")
                return
            delivery(deliveries.SENT)
            audit_service.record(db, "meetings.notes_sent", tenant_id=tenant.id, target_type="call_log",
                                 target_id=call_log.id, details={"via": meeting.get("via")})
            _set_meeting_email(db, call_log, "sent")
            log.info("Sent the notes of meeting call %s to the person who asked", call_log_id)
    except Exception:
        log.exception("Couldn't email the notes of meeting call %s", call_log_id)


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
