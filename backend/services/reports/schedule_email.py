"""The scheduled report email: the template's name, the period, a row count and a sign-in link. Never caller data (S8).

The body names the owner and how to stop (T20). With an allowed attachment domain the file rides along; the file name
is built from the report key and run time, never from the template's name."""
import html
from datetime import date, datetime
from pathlib import Path

from backend.services.email_service import ATTACHMENT_NAME, ATTACHMENT_TYPES, Attachment, clean_subject
from backend.services.public_links import public_url
from backend.services.reports.export_jobs import FORMAT_NAMES

_CONTENT_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
    "pdf": "application/pdf",
}
_SUBJECT_PART = 80  # a long name must not make a long subject; the body keeps it whole


def _short(value: str) -> str:
    value = clean_subject(value)
    return value if len(value) <= _SUBJECT_PART else value[:_SUBJECT_PART - 1].rstrip() + "…"


def report_attachment(fmt: str, path: Path, report_key: str, intended: datetime) -> Attachment:
    """The built file as an attachment, named from the report key and the INTENDED run time (not the build time).
    KeyError for a format that isn't xlsx, csv or pdf; ValueError for anything the name check refuses."""
    content_type = _CONTENT_TYPES[fmt]
    if content_type not in ATTACHMENT_TYPES:
        raise ValueError("Attachment type not allowed")
    filename = f"{report_key.replace('_', '-')}-{intended:%Y%m%d-%H%M%S}.{fmt}"
    if not ATTACHMENT_NAME.fullmatch(filename):
        raise ValueError("Attachment name not allowed")
    return Attachment(filename=filename, content_type=content_type, path=path)


def format_report_email(*, organisation: str, template_name: str, template_id: int, tenant_id: int,
                        period_label: str, first: date, last: date, rows: int, truncated: bool, owner_name: str,
                        attachment_format: str | None) -> tuple[str, str, str]:
    """(subject, text, html). The link holds integers and dates only (T16)."""
    subject = clean_subject(f"[{_short(organisation)}] {_short(template_name)} – {_short(period_label)}")
    link = public_url(f"/reports/t/{int(template_id)}?tenant_id={int(tenant_id)}&range=custom"
                      f"&date_from={first:%Y-%m-%d}&date_to={last:%Y-%m-%d}")
    count = (f"More than {rows:,} rows" if truncated else f"{rows:,} row" + ("" if rows == 1 else "s"))
    paragraphs = [template_name, period_label, f"{count}, from the calls you can see."]
    paragraphs.append(f"Open it in Keevah: {link}" if link else "Open Reports in Keevah to see it.")
    if attachment_format:
        paragraphs.append(f"The report is attached as {FORMAT_NAMES[attachment_format]}.")
    paragraphs.append(f"{owner_name} set this up for you. To stop getting it, open My account in Keevah, "
                      "then Reports emailed to me.")
    text = "\n\n".join(paragraphs) + "\n"
    e = html.escape
    parts = [f"<p>{e(p)}</p>" for p in paragraphs]
    if link:
        parts[3] = f'<p><a href="{e(link, quote=True)}">Open it in Keevah</a></p>'
    return subject, text, "".join(parts)
