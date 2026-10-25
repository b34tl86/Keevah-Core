"""Forgot password: an emailed code, then a new password. Never reveals which addresses have accounts."""
from fastapi.testclient import TestClient

from backend.models import AuditEvent, VerificationCode
from tests.conftest import code_in, csrf_headers, enrol_two_step, login

NEW_PASSWORD = "Fresh!Passw0rd-26"


def _request(client, email):
    return client.post("/auth/password-reset/request", json={"email": email}, headers=csrf_headers(client))


def _confirm(client, email, code, password=NEW_PASSWORD):
    return client.post("/auth/password-reset/confirm", json={"email": email, "code": code, "new_password": password},
                       headers=csrf_headers(client))


def test_the_sign_in_page_offers_it_only_with_an_email_server(client, no_mail_server):
    assert client.get("/auth/options").json() == {"password_reset": False, "invites": False}


def test_the_sign_in_page_offers_it_with_an_email_server(client, mail_server):
    assert client.get("/auth/options").json() == {"password_reset": True, "invites": False}


def test_known_and_unknown_addresses_get_the_same_answer(client, admin, mail_server):
    known, unknown = _request(client, admin.email), _request(client, "nobody@example.com")
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert [m["to"] for m in mail_server] == [admin.email]


def test_without_an_email_server_it_says_so(client, admin, no_mail_server):
    assert _request(client, admin.email).status_code == 503


def test_a_code_resets_the_password_and_signs_out_every_device(app, client, admin, mail_server):
    phone = TestClient(app)
    login(phone, admin.email)
    _request(client, admin.email.upper())
    resp = _confirm(client, admin.email, code_in(mail_server[0]))
    assert resp.status_code == 200
    assert phone.get("/auth/me").status_code == 401
    assert login(TestClient(app), admin.email, NEW_PASSWORD).json()["status"] == "signed_in"
    assert mail_server[-1]["subject"] == "Your Keevah password was reset"


def test_a_weak_password_is_refused_without_spending_the_code(client, admin, mail_server):
    _request(client, admin.email)
    code = code_in(mail_server[0])
    weak = _confirm(client, admin.email, code, "short")
    assert weak.status_code == 422 and weak.json()["detail"][0]["loc"] == ["body", "new_password"]
    assert _confirm(client, admin.email, code).status_code == 200


def test_wrong_codes_are_capped_and_all_failures_look_the_same(client, admin, mail_server, db):
    _request(client, admin.email)
    code = code_in(mail_server[0])
    wrong = "000000" if code != "000000" else "111111"
    answers = [_confirm(client, admin.email, wrong) for _ in range(5)]
    assert {a.status_code for a in answers} == {400} and all(a.json() == answers[0].json() for a in answers)
    assert answers[0].json()["detail"][0]["loc"] == ["body", "code"]  # shown under the code field
    assert _confirm(client, admin.email, code).status_code == 400  # the fifth wrong try burned it
    assert _confirm(client, "nobody@example.com", code).json() == answers[0].json()
    db.expire_all()
    assert db.query(VerificationCode).count() == 0


def test_asking_again_within_a_minute_keeps_the_first_code(client, admin, mail_server):
    _request(client, admin.email)
    _request(client, admin.email)
    assert len(mail_server) == 1


def test_two_step_sign_in_still_applies_afterwards(app, client, admin, mail_server, db):
    enrol_two_step(db, admin)
    _request(client, admin.email)
    _confirm(client, admin.email, code_in(mail_server[0]))
    assert login(TestClient(app), admin.email, NEW_PASSWORD).json()["status"] == "two_step_required"


def test_deactivated_accounts_get_no_email(client, admin, mail_server, db):
    admin.is_active = False
    db.commit()
    assert _request(client, admin.email).status_code == 202
    assert mail_server == []


def test_requests_and_resets_are_audited(client, admin, mail_server, db):
    _request(client, admin.email)
    _confirm(client, admin.email, code_in(mail_server[0]))
    db.expire_all()
    actions = [e.action for e in db.query(AuditEvent).filter(AuditEvent.action.like("auth.password_reset%"))]
    assert actions == ["auth.password_reset_requested", "auth.password_reset_completed"]
