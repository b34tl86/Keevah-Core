"""The first-start move into memberships (backend/services/membership_backfill.py).

Every test starts from people in the old shape, as a v1.1.0 database holds them: accounts with role admin or viewer
and a tenant_id, and no memberships. Nobody may gain a permission on the way across, and no Owner is invented where
nobody could run the organisation today.
"""
import logging
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.database import Base, get_engine
from backend.models import (
    AuditEvent,
    MemberRole,
    Membership,
    SystemSetting,
    Tenant,
    User,
    UserRole,
    VerificationCode,
)
from backend.routers.tenants import tenant_out
from backend.services import membership_backfill, verification_codes
from backend.services.membership_backfill import (
    FLAG_V1,
    FLAG_V2,
    BackfillReport,
    backfill,
)
from tests.conftest import (
    _hash,
    add_membership,
    authenticate,
    code_in,
    csrf_headers,
    login,
    make_tenant,
)

DAY = timedelta(days=1)
START = datetime(2026, 1, 5, 9, 0)


def old_user(db, email, role, tenant=None, *, created=START, is_active=True, invited=False, failed=False) -> User:
    """An account as v1.1.0 wrote it: role and tenant_id on the account, no membership."""
    user = User(email=email, hashed_password=_hash("C0rrect!Horse99"), full_name=email.split("@")[0].title(),
                role=role, tenant_id=tenant.id if tenant else None, is_active=is_active, created_at=created,
                invite_sent_at=created if invited else None, invite_failed=failed)
    db.add(user)
    db.commit()
    return user


@pytest.fixture
def old_shape(db):
    """Harbourline: ada (admin, the oldest), ben (admin) and val (viewer). Bluebay: viewers only, one of them switched
    off. And an operator."""
    harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
    bluebay = make_tenant(db, "Bluebay Clinic", "bluebay")
    return SimpleNamespace(
        harbourline=harbourline, bluebay=bluebay,
        root=old_user(db, "root@keevah.test", UserRole.super_admin, created=START - 30 * DAY),
        ada=old_user(db, "ada@harbourline.test", UserRole.admin, harbourline, created=START),
        ben=old_user(db, "ben@harbourline.test", UserRole.admin, harbourline, created=START + DAY),
        val=old_user(db, "val@harbourline.test", UserRole.viewer, harbourline, created=START - DAY),
        cy=old_user(db, "cy@bluebay.test", UserRole.viewer, bluebay, created=START - 9 * DAY),
        off=old_user(db, "off@bluebay.test", UserRole.viewer, bluebay, created=START - 8 * DAY, is_active=False),
    )


@pytest.fixture
def old_shape_off(db, old_shape):
    """old_shape's switched-off viewer, at an address the sign-in form takes (it refuses special-use domains such
    as .test)."""
    old_shape.off.email = "off@bluebay.example.com"
    db.commit()
    return old_shape.off


@pytest.fixture
def old_shape_pending_oldest(db):
    """The oldest admin is still invited; the next oldest has accepted."""
    harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
    old_user(db, "ada@harbourline.test", UserRole.admin, harbourline, created=START, invited=True)
    old_user(db, "ben@harbourline.test", UserRole.admin, harbourline, created=START + DAY)
    old_user(db, "cal@harbourline.test", UserRole.admin, harbourline, created=START + 2 * DAY)
    return harbourline


@pytest.fixture
def old_invite(db):
    """Harbourline's only admin, invited and not yet accepted, with a live link from before the upgrade (no
    organisation on it; its token kept here, as their inbox would); and a password reset code of theirs, which isn't
    an invite."""
    harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
    ana = old_user(db, "ana@harbourline.test", UserRole.admin, harbourline, invited=True)
    token = verification_codes.issue_link(db, ana, verification_codes.INVITE, verification_codes.INVITE_TTL)
    db.add(VerificationCode(user_id=ana.id, purpose=verification_codes.PASSWORD_RESET, code_hash="0" * 64,
                            expires_at=datetime(2030, 1, 1)))
    db.commit()
    return SimpleNamespace(user=ana, token=token)


@pytest.fixture
def invited_admin(old_invite):
    return old_invite.user


def roles(db, subdomain) -> dict[str, tuple]:
    rows = db.execute(select(User.email, Membership.role, Membership.can_read_transcripts, Membership.can_export,
                             Membership.departments)
                      .join(User, User.id == Membership.user_id).join(Tenant, Tenant.id == Membership.tenant_id)
                      .where(Tenant.subdomain == subdomain))
    return {email: (role.value, transcripts, export, departments)
            for email, role, transcripts, export, departments in rows}


def owner_of(db, tenant) -> tuple[str, bool] | None:
    rows = db.execute(select(User.email, Membership.is_active).join(User, User.id == Membership.user_id)
                      .where(Membership.tenant_id == tenant.id, Membership.role == MemberRole.owner)).all()
    assert len(rows) <= 1, rows  # never more than one Owner made
    return tuple(rows[0]) if rows else None


def membership(db, user) -> Membership:
    db.expire_all()
    return db.scalars(select(Membership).where(Membership.user_id == user.id)).one()


def audit(db, action) -> AuditEvent:
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action)).one()


def link_row(db, user) -> VerificationCode:
    return db.scalars(select(VerificationCode).where(VerificationCode.user_id == user.id,
                                                     VerificationCode.purpose == verification_codes.INVITE)).one()


def snapshot(db) -> dict:
    db.expire_all()
    table = Membership.__table__
    return {
        "memberships": sorted(tuple(r) for r in db.execute(select(table)).all()),
        "users": sorted(tuple(r) for r in db.execute(text("SELECT id, role, tenant_id, is_active, needs_password, "
                                                          "invite_sent_at, invite_failed FROM users")).all()),
        "codes": sorted(tuple(r) for r in db.execute(text("SELECT id, purpose, target FROM verification_codes"))),
        "audit": sorted(tuple(r) for r in db.execute(text("SELECT id, action, tenant_id FROM audit_events"))),
        "settings": sorted(db.scalars(select(SystemSetting.key)).all()),
    }


def boom(*_args, **_kwargs):
    raise RuntimeError("the disk filled up halfway")


def test_people_become_members_with_their_roles(db, old_shape):
    report = backfill(db)
    assert report.ran and report.memberships == 5 and report.owners == 1
    assert roles(db, "harbourline") == {"ada@harbourline.test": ("owner", True, True, None),
                                        "ben@harbourline.test": ("admin", True, True, None),
                                        "val@harbourline.test": ("staff", True, False, None)}
    # Viewers become Staff with transcripts and without export, as today: nobody gains a permission.
    assert roles(db, "bluebay") == {"cy@bluebay.test": ("staff", True, False, None),
                                    "off@bluebay.test": ("staff", True, False, None)}
    ada = membership(db, old_shape.ada)
    assert (ada.created_at, ada.accepted_at, ada.invite_status) == (START, START, None)  # accepted as they joined
    assert db.get(User, old_shape.ada.id).role == UserRole.admin  # the account itself is left as it was


def test_running_twice_changes_nothing(db, old_shape):
    backfill(db)
    before = snapshot(db)
    assert backfill(db) == BackfillReport(False, 0, 0, ()) and snapshot(db) == before


def test_owner_is_the_oldest_switched_on_accepted_admin(db, old_shape_pending_oldest):
    harbourline = old_shape_pending_oldest
    backfill(db)  # the oldest admin is still invited; the next oldest has accepted
    assert owner_of(db, harbourline) == ("ben@harbourline.test", True)
    assert roles(db, "harbourline")["ada@harbourline.test"][0] == "admin"


def test_owner_falls_back_to_a_pending_admin_then_a_switched_off_one(db):
    # organisation p: a pending admin and an older switched-off admin; organisation t: only a switched-off admin
    p = make_tenant(db, "Harbourline Logistics", "harbourline")
    t = make_tenant(db, "Bluebay Clinic", "bluebay")
    old_user(db, "older-off@harbourline.test", UserRole.admin, p, created=START - DAY, is_active=False)
    old_user(db, "pending@harbourline.test", UserRole.admin, p, created=START + DAY, invited=True)
    old_user(db, "off@harbourline.test", UserRole.admin, t, created=START, is_active=False)
    old_user(db, "staff@bluebay.test", UserRole.viewer, t, created=START - 9 * DAY)
    backfill(db)
    assert owner_of(db, p)[0] == "pending@harbourline.test"
    assert owner_of(db, t) == ("off@harbourline.test", False) and tenant_out(db, t).needs_owner is True
    assert tenant_out(db, p).needs_owner is True  # a pending Owner isn't an active one yet


def test_no_owner_is_invented_for_an_organisation_with_only_viewers(db, old_shape, caplog):
    caplog.set_level(logging.WARNING, logger=membership_backfill.__name__)
    report = backfill(db)
    bluebay = old_shape.bluebay
    assert report.owner_missing == (bluebay.id,) and owner_of(db, bluebay) is None
    assert audit(db, "tenant.owner_missing").tenant_id == bluebay.id and "Bluebay Clinic" in caplog.text
    assert audit(db, "tenant.owner_missing").details == {"name": "Bluebay Clinic"}
    assert str(bluebay.id) in caplog.text
    assert tenant_out(db, bluebay).needs_owner is True
    assert tenant_out(db, old_shape.harbourline).needs_owner is False


def test_pending_invites_stay_pending(db, invited_admin):
    backfill(db)
    m = membership(db, invited_admin)
    assert (m.accepted_at, m.invite_status, invited_admin.needs_password) == (None, "pending", True)
    assert m.invite_sent_at == invited_admin.invite_sent_at and m.role == MemberRole.owner  # the only admin


def test_a_failed_invite_stays_failed(db):
    harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
    bo = old_user(db, "bo@harbourline.test", UserRole.viewer, harbourline, failed=True)
    backfill(db)
    m = membership(db, bo)
    assert (m.accepted_at, m.invite_status, bo.needs_password) == (None, "failed", True)


def test_live_invite_links_are_rekeyed_to_their_organisation(db, invited_admin):
    backfill(db)
    assert link_row(db, invited_admin).target == str(invited_admin.tenant_id)
    reset = db.scalars(select(VerificationCode).where(VerificationCode.purpose == verification_codes.PASSWORD_RESET))
    assert [r.target for r in reset] == [None]  # only invite links are re-keyed


def test_operators_get_no_membership(db, old_shape):
    backfill(db)
    root = old_shape.root
    assert db.query(Membership).filter_by(user_id=root.id).count() == 0
    assert db.get(User, root.id).needs_password is False


def test_switched_off_people_get_switched_off_memberships(db, old_shape):
    backfill(db)
    assert membership(db, old_shape.off).is_active is False


def test_backfilled_line_has_counts_and_no_organisation(db, old_shape):
    backfill(db)
    e = audit(db, "membership.backfilled")
    assert e.tenant_id is None and e.details == {"memberships": 5, "owners": 1, "owner_missing": 1}


def test_a_failure_halfway_leaves_nothing_behind(db, old_shape, monkeypatch):
    monkeypatch.setattr(membership_backfill, "_promote_owners", boom)
    with pytest.raises(RuntimeError):
        backfill(db)
    assert db.query(Membership).count() == 0 and db.get(SystemSetting, FLAG_V1) is None
    assert db.scalars(select(AuditEvent.action)).all() == []
    monkeypatch.undo()
    assert backfill(db).ran  # and the next start tries again from the beginning


# ------------------------------------------------------------------ v2: the switch-off lives on the membership


def test_v2_switches_accounts_on_but_a_switched_off_person_still_cannot_sign_in(db, client, old_shape_off):
    off = old_shape_off
    backfill(db)
    assert db.get(User, off.id).is_active is True and login(client, off.email).status_code == 401
    assert membership(db, off).is_active is False  # where the switch-off lives now
    assert db.get(SystemSetting, FLAG_V2) is not None


def test_v2_runs_once(db, old_shape):
    val = old_shape.val
    backfill(db)
    db.get(User, val.id).is_active = False
    db.commit()
    backfill(db)
    assert db.get(User, val.id).is_active is False  # an operator's switch-off after v2 stays


def test_v2_never_runs_before_v1(db, old_shape, monkeypatch):
    """Were accounts switched on first, v1 would copy "on" into the memberships of people who were switched off."""
    monkeypatch.setattr(membership_backfill, "_promote_owners", boom)
    with pytest.raises(RuntimeError):
        backfill(db)
    db.expire_all()
    assert db.get(User, old_shape.off.id).is_active is False and db.get(SystemSetting, FLAG_V2) is None


def test_v2_runs_on_a_start_after_v1_ran_in_an_earlier_release(db, old_shape):
    backfill(db)
    db.delete(db.get(SystemSetting, FLAG_V2))  # as the release before this one left it: v1 done, v2 not yet
    db.get(User, old_shape.off.id).is_active = False
    db.commit()
    assert backfill(db) == BackfillReport(False, 0, 0, ())  # v1 doesn't run again
    db.expire_all()
    assert db.get(User, old_shape.off.id).is_active is True and membership(db, old_shape.off).is_active is False


def test_v2_leaves_operators_and_accounts_without_a_membership_alone(db, old_shape):
    old_shape.root.is_active = False  # a switched-off operator: their account is all they have
    db.commit()
    lost = old_user(db, "lost@harbourline.test", UserRole.viewer, old_shape.harbourline, is_active=False)
    db.execute(text("UPDATE users SET tenant_id = NULL WHERE id = :id"), {"id": lost.id})  # v1 can't move them
    db.commit()
    backfill(db)
    db.expire_all()
    assert (db.get(User, old_shape.root.id).is_active, db.get(User, lost.id).is_active) == (False, False)


def test_migrations_add_needs_password_to_an_old_database(tmp_path):
    from sqlalchemy import create_engine

    from backend.database import run_migrations

    eng = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with eng.begin() as conn:
        conn.execute(text("CREATE TABLE tenants (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR)"))
        conn.execute(text("INSERT INTO users (id, email) VALUES (1, 'old@test.com')"))
    run_migrations(eng)
    run_migrations(eng)  # idempotent
    with eng.connect() as conn:
        assert conn.execute(text("SELECT needs_password FROM users WHERE id = 1")).one() == (0,)


def test_the_first_start_moves_an_old_database_across_once(tmp_path, monkeypatch):
    """A file database in the v1.1.0 shape (no memberships table, no users.needs_password), started twice through
    the app's own lifespan: everyone moves across on the first start, and the second changes nothing."""
    from fastapi.testclient import TestClient

    from backend import main
    from backend.services.scheduler import Scheduler

    engine = get_engine(f"sqlite:///{tmp_path / 'keevah.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
        old_user(db, "ada@harbourline.test", UserRole.admin, harbourline, created=START)
        old_user(db, "val@harbourline.test", UserRole.viewer, harbourline, created=START + DAY, invited=True)
        old_user(db, "root@keevah.test", UserRole.super_admin)
    with engine.begin() as conn:  # back to v1.1.0's schema
        conn.execute(text("DROP TABLE memberships"))
        conn.execute(text("ALTER TABLE users DROP COLUMN needs_password"))

    sched = Scheduler(sessionmaker(bind=engine), lock_path=tmp_path / "s.lock")

    async def not_this_process() -> bool:  # no timed job may run here
        return False

    monkeypatch.setattr(sched, "start", not_this_process)
    monkeypatch.setattr(main, "scheduler", sched)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(main, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))

    with TestClient(main.create_app()):
        pass
    with Session(engine) as db:
        first = snapshot(db)
        assert roles(db, "harbourline") == {"ada@harbourline.test": ("owner", True, True, None),
                                            "val@harbourline.test": ("staff", True, False, None)}
        assert db.get(SystemSetting, FLAG_V1) is not None
        assert [u.needs_password for u in db.scalars(select(User).order_by(User.email))] == [False, False, True]
    with TestClient(main.create_app()):
        pass
    with Session(engine) as db:
        assert snapshot(db) == first
    engine.dispose()


# ------------------------------------------------------------------ after the move: choosing a password


def _needs_password(db, user) -> bool:
    db.expire_all()
    return db.get(User, user.id).needs_password


def test_a_migrated_invitee_who_accepts_no_longer_needs_a_password(db, old_invite, client):
    backfill(db)  # their link from before the upgrade still works
    resp = client.post("/auth/invite/accept", json={"token": old_invite.token, "password": "Fresh!Passw0rd-26"},
                       headers=csrf_headers(client))
    assert resp.status_code == 204
    assert _needs_password(db, old_invite.user) is False
    assert membership(db, old_invite.user).invite_status is None


def test_a_migrated_invitee_given_a_password_by_an_operator_no_longer_needs_one(db, invited_admin,
                                                                                 super_admin_client):
    backfill(db)
    resp = super_admin_client.put(f"/api/tenants/{invited_admin.tenant_id}/members/{invited_admin.id}/account",
                                  json={"password": "Br4nd!NewPassw0rd"}, headers={"X-CSRF-Token": "test-csrf-token"})
    assert resp.status_code == 200
    assert _needs_password(db, invited_admin) is False


def test_a_migrated_invitee_who_resets_their_password_no_longer_needs_one(db, invited_admin, client, mail_server):
    invited_admin.email = "ana@example.com"  # the reset form refuses special-use domains such as .test
    verification_codes.discard(db, invited_admin, verification_codes.PASSWORD_RESET)  # the fixture's stand-in code
    db.commit()
    backfill(db)
    asked = client.post("/auth/password-reset/request", json={"email": invited_admin.email},
                        headers=csrf_headers(client))
    assert asked.status_code == 202
    done = client.post("/auth/password-reset/confirm",
                       json={"email": invited_admin.email, "code": code_in(mail_server[-1]),
                             "new_password": "Reset!Passw0rd-26"}, headers=csrf_headers(client))
    assert done.status_code == 200
    assert _needs_password(db, invited_admin) is False


def test_a_migrated_invitee_has_no_session_to_change_their_own_password_with(db, invited_admin, app):
    """Still invited, they belong nowhere yet: a session of theirs is refused, so the only ways to a password are the
    link, a reset or an administrator, and each of those accepts the invite."""
    from fastapi.testclient import TestClient

    backfill(db)  # a session from before the upgrade (their account has a password they know)
    person = authenticate(TestClient(app), db.get(User, invited_admin.id))
    resp = person.post("/auth/password", json={"current_password": "C0rrect!Horse99",
                                               "new_password": "Ch0sen!Passw0rd-26"},
                       headers={"X-CSRF-Token": "test-csrf-token"})
    assert resp.status_code == 401, resp.text
    assert _needs_password(db, invited_admin) is True and membership(db, invited_admin).invite_status == "pending"


# ------------------------------------------------------------------ a row the insert can't take


def test_an_account_the_insert_skips_is_reported_and_logged(caplog):
    """INSERT OR IGNORE skips a row that breaks a constraint without a word. An older schema let users.created_at be
    empty, and a membership needs one: that person must be reported, not silently left behind."""
    from sqlalchemy.schema import CreateTable

    caplog.set_level(logging.ERROR, logger=membership_backfill.__name__)
    engine = get_engine("sqlite://")
    Base.metadata.create_all(engine)
    ddl = str(CreateTable(User.__table__).compile(engine))
    assert ddl.count("created_at DATETIME NOT NULL") == 1
    with engine.begin() as conn:  # the users table as an older schema had it
        conn.execute(text("DROP TABLE users"))
        conn.execute(text(ddl.replace("created_at DATETIME NOT NULL", "created_at DATETIME")))
    with Session(engine) as db:
        harbourline = make_tenant(db, "Harbourline Logistics", "harbourline")
        ada = old_user(db, "ada@harbourline.test", UserRole.admin, harbourline)
        db.execute(text("INSERT INTO users (email, hashed_password, full_name, role, tenant_id, is_active, "
                        "session_version, invite_failed, needs_password, created_at) "
                        "VALUES ('odd@harbourline.test', 'x', 'Odd', 'viewer', :t, 1, 0, 0, 0, NULL)"),
                   {"t": harbourline.id})
        db.commit()
        odd_id = db.scalar(select(User.id).where(User.email == "odd@harbourline.test"))

        report = backfill(db)

        assert (report.memberships, report.skipped) == (1, (odd_id,))
        assert roles(db, "harbourline") == {"ada@harbourline.test": ("owner", True, True, None)}
        assert ada.id != odd_id
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1 and str(odd_id) in errors[0].getMessage()
    engine.dispose()


def test_nothing_skipped_is_reported_as_nothing(db, old_shape):
    assert backfill(db).skipped == ()


def test_v2_wants_the_membership_in_the_accounts_own_organisation(db, old_shape):
    """A membership elsewhere doesn't hold the switch-off of the organisation the account names: that stays on the
    login."""
    backfill(db)
    db.delete(db.get(SystemSetting, FLAG_V2))  # v1 done, v2 still to run (as the release before this one left it)
    stray = old_user(db, "stray@harbourline.test", UserRole.viewer, old_shape.harbourline, is_active=False)
    add_membership(db, stray, old_shape.bluebay, MemberRole.staff)  # a membership, but not in Harbourline
    db.commit()
    backfill(db)
    db.expire_all()
    assert db.get(User, stray.id).is_active is False
