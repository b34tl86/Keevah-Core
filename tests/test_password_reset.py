"""Forgot password: an emailed code, then a new password. Never reveals which addresses have accounts."""
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.models import AuditEvent, Membership, VerificationCode
from tests.conftest import code_in, csrf_headers, enrol_two_step, login

NEW_PASSWORD = "Fresh!Passw0rd-26"


def _request(client, email):
    return client.post("/auth/password-reset/request", json={"email": email}, headers=csrf_headers(client))


def _confirm(client, email, code, password=NEW_PASSWORD):
    return client.post("/auth/password-reset/confirm", json={"email": email, "code": code, "new_password": password},
                       headers=csrf_headers(client))


def test_the_sign_in_page_offers_it_only_with_an_email_server(client, no_mail_server):
    assert client.get("/auth/options").json().items() >= {"password_reset": False, "invites": False}.items()


def test_the_sign_in_page_offers_it_with_an_email_server(client, mail_server):
    assert client.get("/auth/options").json().items() >= {"password_reset": True, "invites": False}.items()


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


def test_someone_switched_off_in_their_only_organisation_gets_no_email(client, admin, mail_server, db):
    (membership,) = db.scalars(select(Membership).where(Membership.user_id == admin.id))
    membership.is_active = False
    db.commit()
    assert _request(client, admin.email).status_code == 202
    assert mail_server == []


def test_someone_whose_only_organisation_is_off_gets_no_email(client, admin, tenant, mail_server, db):
    tenant.is_active = False
    db.commit()
    assert _request(client, admin.email).status_code == 202
    assert mail_server == []


def test_requests_and_resets_are_audited(client, admin, mail_server, db):
    _request(client, admin.email)
    _confirm(client, admin.email, code_in(mail_server[0]))
    db.expire_all()
    actions = [e.action for e in db.query(AuditEvent).filter(AuditEvent.action.like("auth.password_reset%"))]
    assert actions == ["auth.password_reset_requested", "auth.password_reset_completed"]


def test_two_resets_with_one_code_at_the_same_moment_only_one_wins(tmp_path, monkeypatch):
    """Two sessions both find the live code before either spends it (a file database: two real connections)."""
    from sqlalchemy import create_engine, select
    from sqlalchemy.orm import sessionmaker

    from backend.database import Base
    from backend.dependencies import get_db
    from backend.main import create_app
    from backend.models import UserRole
    from backend.routers import password_reset
    from backend.services import verification_codes
    from backend.services.auth_service import verify_password
    from tests.conftest import make_tenant, make_user

    engine = create_engine(f"sqlite:///{tmp_path / 'race.db'}", connect_args={"timeout": 10})
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with sessions() as setup:
        user = make_user(setup, "admin@test.com", UserRole.admin, make_tenant(setup))
        code = verification_codes.issue(setup, user, verification_codes.PASSWORD_RESET)
        setup.commit()

    def get_session():
        with sessions() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db] = get_session
    first, second = TestClient(app), TestClient(app)
    real_verify, replies = password_reset.verification_codes.verify, {}

    def verify_then_let_the_other_reset(db, who, purpose, given):
        found = real_verify(db, who, purpose, given)
        if "begun" not in replies:
            replies["begun"] = True
            replies["second"] = _confirm(second, "admin@test.com", code, "Second!Passw0rd-22")
        return found

    monkeypatch.setattr(password_reset.verification_codes, "verify", verify_then_let_the_other_reset)

    replies["first"] = _confirm(first, "admin@test.com", code, "First!Passw0rd-11")

    outcomes = [replies["first"], replies["second"]]
    assert sorted(r.status_code for r in outcomes) == [200, 400]
    winner = "First!Passw0rd-11" if replies["first"].status_code == 200 else "Second!Passw0rd-22"
    with sessions() as check:
        from backend.models import User

        assert verify_password(winner, check.scalars(select(User)).one().hashed_password)
        done = check.scalars(select(AuditEvent).where(AuditEvent.action == "auth.password_reset_completed")).all()
        assert len(done) == 1


def test_the_password_is_hashed_before_the_code_or_link_is_spent(client, admin, mail_server, monkeypatch):
    """Hashing takes a quarter of a second: not while the database's write lock is held for the spend."""
    from backend.routers import password_reset
    from backend.services import verification_codes

    order = []
    real_hash, real_spend = password_reset.hash_password, verification_codes.spend
    monkeypatch.setattr(password_reset, "hash_password", lambda p: order.append("hash") or real_hash(p))
    monkeypatch.setattr(verification_codes, "spend", lambda db, row: order.append("spend") or real_spend(db, row))
    _request(client, admin.email)

    assert _confirm(client, admin.email, code_in(mail_server[0])).status_code == 200

    assert order == ["hash", "spend"]
