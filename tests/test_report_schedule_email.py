import re
from datetime import date, datetime

import pytest

from backend.config import settings
from backend.services.email_service import ATTACHMENT_NAME, ATTACHMENT_TYPES, clean_subject
from backend.services.reports import export_jobs
from backend.services.reports import schedule_email
from backend.services.reports.schedule_email import format_report_email, report_attachment

ARGS = dict(organisation="Harbourline", template_name="Weekly calls", template_id=7, tenant_id=3,
            period_label="16–22 Nov 2026", first=date(2026, 11, 16), last=date(2026, 11, 22), rows=42,
            truncated=False, owner_name="Ann Lee", attachment_format=None)
LINK = "https://app.keevah.test/reports/t/7?tenant_id=3&range=custom&date_from=2026-11-16&date_to=2026-11-22"


@pytest.fixture(autouse=True)
def _base(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://app.keevah.test")


def test_report_email_has_no_caller_data():
    subject, text, html = format_report_email(**ARGS)
    assert subject == "[Harbourline] Weekly calls – 16–22 Nov 2026"
    assert "42 rows, from the calls you can see." in text and "+971" not in text + html and "token" not in text + html
    assert f"Open it in Keevah: {LINK}" in text
    assert "Ann Lee set this up for you. To stop getting it, open My account in Keevah, then Reports emailed to me." in text
    assert "attached" not in text


def test_report_email_link_uses_public_base_url_only(monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "")
    _, text, html = format_report_email(**ARGS)
    assert "Open Reports in Keevah to see it." in text and "href" not in html and "http" not in text


def test_row_wording():
    assert "1 row, from" in format_report_email(**{**ARGS, "rows": 1})[1]
    assert "1,234 rows, from" in format_report_email(**{**ARGS, "rows": 1234})[1]
    assert "More than 5,000 rows, from the calls you can see." in format_report_email(
        **{**ARGS, "rows": 5000, "truncated": True})[1]


def test_report_emails_escape_user_text():
    evil = '<a href="//evil">x</a>'
    _, _, html = format_report_email(**{**ARGS, "template_name": evil, "owner_name": evil, "organisation": evil,
                                        "period_label": evil})
    assert "<a href=\"//evil\">" not in html and "&lt;a href=&quot;//evil&quot;&gt;" in html
    assert all(h.startswith("https://app.keevah.test/") for h in re.findall(r'href="([^"]+)"', html))
    assert "&amp;range=custom" in html  # the link's ampersands are escaped too


def test_subject_has_no_control_characters():
    for field in ("template_name", "organisation", "period_label"):
        subject, _, _ = format_report_email(**{**ARGS, field: "Calls\r\nBcc: x@evil.test‮"})
        assert not re.search(r"[\r\n‮]", subject) and subject == clean_subject(subject)


def test_very_long_names_keep_the_subject_short_and_the_body_whole():
    long = "x" * 5000
    subject, text, html = format_report_email(**{**ARGS, "template_name": long, "organisation": long,
                                                 "owner_name": long})
    assert len(subject) < 300
    assert long in text and long in html  # the body is not cut, only the subject
    assert LINK in text


def test_attachment_mode_names_the_format_and_keeps_the_link():
    for fmt, name in (("pdf", "PDF"), ("xlsx", "Excel"), ("csv", "CSV")):
        _, text, html = format_report_email(**{**ARGS, "attachment_format": fmt})
        assert f"The report is attached as {name}." in text and f"The report is attached as {name}." in html
        assert LINK in text


def test_format_names_are_the_download_ones():
    assert schedule_email.FORMAT_NAMES is export_jobs.FORMAT_NAMES


@pytest.mark.parametrize("fmt,ctype", [
    ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ("csv", "text/csv"), ("pdf", "application/pdf")])
def test_attachment_per_format(tmp_path, fmt, ctype):
    path = tmp_path / f"anything-{fmt}"
    att = report_attachment(fmt, path, "call_log", datetime(2026, 11, 22, 9, 5, 7))
    assert att.content_type == ctype and ctype in ATTACHMENT_TYPES and att.path == path
    assert att.filename == f"call-log-20261122-090507.{fmt}" and ATTACHMENT_NAME.fullmatch(att.filename)


def test_attachment_uses_the_intended_time_and_report_key(tmp_path):
    att = report_attachment("pdf", tmp_path / "x", "weekly_calls", datetime(2026, 11, 16, 8, 0, 0))
    assert att.filename == "weekly-calls-20261116-080000.pdf"


def test_attachment_rejects_unknown_format(tmp_path):
    with pytest.raises(KeyError):
        report_attachment("exe", tmp_path / "x", "call_log", datetime(2026, 1, 1))


def test_attachment_rejects_unsafe_report_key(tmp_path):
    for key in ("../../etc/passwd", "Calls\r\nBcc: x", "", "a.b"):
        with pytest.raises(ValueError):
            report_attachment("pdf", tmp_path / "x", key, datetime(2026, 1, 1))
