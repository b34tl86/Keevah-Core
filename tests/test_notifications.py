from backend.models import UserRole
from backend.services import email_service
from backend.services.notifications import Notice, notify_operators
from tests.conftest import make_user


def _smtp():
    return email_service.SmtpConfig("smtp.test", 587, None, None, "from@test", True)


def test_notify_operators_emails_active_super_admins_only(db, tenant, monkeypatch):
    on = make_user(db, "on@test.ae", UserRole.super_admin)
    make_user(db, "off@test.ae", UserRole.super_admin, is_active=False)
    make_user(db, "admin@test.ae", UserRole.admin, tenant)
    sent = []
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: _smtp())
    monkeypatch.setattr(email_service, "send_email_sync",
                        lambda cfg, to, subject, text, html: sent.append((to, subject, text)) or (True, "ok"))
    results = notify_operators(db, Notice("Phone service is down", ["Since 09:00."], "critical",
                                          link="https://x.test/system"))
    assert [(r.email, ok) for r, ok, _ in results] == [(on.email, True)]
    assert [s[0] for s in sent] == ["on@test.ae"]
    assert sent[0][1] == "Phone service is down" and "https://x.test/system" in sent[0][2]


def test_notify_without_email_server_reports_not_sent(db, monkeypatch):
    make_user(db, "on@test.ae", UserRole.super_admin)
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: None)
    [(recipient, ok, detail)] = notify_operators(db, Notice("x", []))
    assert (recipient.email, ok, detail) == ("on@test.ae", False, "No email server is set up")
