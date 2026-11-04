"""The dashboard's first visit creates the first super admin: once, and only for someone with the setup code."""
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent, User, UserRole
from backend.services.bootstrap import may_create_first_admin, needs_first_admin
from tests.conftest import DEFAULT_PASSWORD, csrf_headers, login, make_user

CODE = "K7QF-M2XA-9PLD"


def _body(**overrides):
    return {"setup_code": CODE, "full_name": "Rana Haddad", "email": "Rana@Example.com", "password": DEFAULT_PASSWORD,
            **overrides}


def _create(client, **overrides):
    return client.post("/auth/first-run", json=_body(**overrides), headers=csrf_headers(client))


def test_the_sign_in_page_is_told_to_send_people_to_the_welcome_page(client, db, monkeypatch):
    monkeypatch.setattr(settings, "setup_code", CODE)
    options = client.get("/auth/options").json()
    assert options["first_run"] is True and options["setup_code_required"] is True

    make_user(db, "boss@example.com", UserRole.super_admin)
    options = client.get("/auth/options").json()
    assert options["first_run"] is False and options["setup_code_required"] is False


def test_the_code_creates_the_first_super_admin_who_then_signs_in_as_usual(client, db, monkeypatch):
    monkeypatch.setattr(settings, "setup_code", CODE)
    response = _create(client, setup_code="k7qf m2xa 9pld")  # dashes, spaces and case don't matter
    assert response.status_code == 201, response.text
    assert response.json() == {"email": "rana@example.com"}

    user = db.scalar(select(User).where(User.email == "rana@example.com"))
    assert user.role == UserRole.super_admin and user.tenant_id is None and user.full_name == "Rana Haddad"
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "setup.first_admin_created")) is not None
    assert not needs_first_admin(db)
    assert login(client, "rana@example.com").status_code == 200


def test_a_wrong_code_creates_nobody(client, db, monkeypatch):
    monkeypatch.setattr(settings, "setup_code", CODE)
    response = _create(client, setup_code="AAAA-BBBB-CCCC")
    assert response.status_code == 403
    assert response.json()["detail"][0]["loc"] == ["body", "setup_code"]
    assert _create(client, setup_code="").status_code == 403
    assert needs_first_admin(db)


def test_it_answers_only_once(client, db, monkeypatch):
    """A used code is worth nothing: once there is a super admin, nobody can make another this way."""
    monkeypatch.setattr(settings, "setup_code", CODE)
    assert _create(client).status_code == 201
    second = _create(client, email="someone.else@example.com")
    assert second.status_code == 409
    assert db.scalar(select(User).where(User.email == "someone.else@example.com")) is None


def test_the_password_rules_apply(client, db, monkeypatch):
    monkeypatch.setattr(settings, "setup_code", CODE)
    response = _create(client, password="short")
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "password"]
    assert needs_first_admin(db)


def test_without_a_setup_code_only_this_computer_may():
    """No SETUP_CODE (the packaged app, a developer): a visitor on 127.0.0.1 may, nobody else on the network."""
    assert may_create_first_admin("", "127.0.0.1")
    assert may_create_first_admin("", "::1")
    assert not may_create_first_admin("", "192.168.1.40")
    assert not may_create_first_admin("", None)


def test_without_a_setup_code_a_visitor_from_elsewhere_is_refused(client, db, monkeypatch):
    monkeypatch.setattr(settings, "setup_code", "")
    response = _create(client, setup_code="")  # TestClient's address is "testclient", not loopback
    assert response.status_code == 403
    assert "127.0.0.1" in response.json()["detail"]
    assert needs_first_admin(db)


def test_with_a_setup_code_set_the_code_is_needed_even_on_this_computer(monkeypatch):
    monkeypatch.setattr(settings, "setup_code", CODE)
    assert not may_create_first_admin("", "127.0.0.1")
    assert may_create_first_admin(CODE, "203.0.113.9")
