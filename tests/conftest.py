import functools
import os
from dataclasses import dataclass

from cryptography.fernet import Fernet

# Must run before any backend module is imported: backend.config builds its
# settings singleton at import time.
os.environ["KEEVAH_ENV_FILE"] = ""  # never read a .env: a developer's real secrets must not reach the tests
os.environ["BACKUP_DIR"] = ""  # backups stay off (no real data is copied anywhere); a backup test sets its own folder
os.environ.setdefault("GEMINI_API_KEY", "test-gemini-key")
os.environ.setdefault("JWT_SECRET_KEY", "test-jwt-secret-" + "x" * 32)
os.environ.setdefault("DB_ENCRYPT_KEY", Fernet.generate_key().decode())
os.environ.setdefault("INTERNAL_API_SECRET", "test-internal-secret-123")
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("INTERNAL_ALLOWED_CLIENTS", '["127.0.0.1", "::1", "testclient"]')
# A live phone service may run on this computer (FastAGI 4573, AudioSocket 9092): the System page's telephony check
# and the alert monitor probe these, so every test points at port 1, where nothing listens. Not setdefault: a
# developer's shell must not redirect the suite to the real ports. A test that needs a listener sets its own port.
for _service in ("FASTAGI", "AUDIOSOCKET"):
    os.environ[f"{_service}_HOST"] = "127.0.0.1"
    os.environ[f"{_service}_PORT"] = "1"

import pytest  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from backend.database import Base, get_engine  # noqa: E402
from backend.models import Tenant, User  # noqa: E402


LIVE_PORTS = (8000, 8002, 4573, 9092, 5038)  # a live system runs here: no test may reach it


@pytest.fixture(autouse=True)
def no_live_ports(monkeypatch):
    """Tests never reach the real system's ports. The restore script's default backend address is moved to a port
    nothing listens on, and a connection to a live port is refused (as if nothing listened) before it leaves the machine."""
    import socket

    from scripts import restore_backup

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free = s.getsockname()[1]
    monkeypatch.setattr(restore_backup, "DEFAULT_BACKEND_URL", f"http://127.0.0.1:{free}")

    def guarded(original):
        def wrapper(self, address, *args, **kwargs):
            if isinstance(address, tuple) and len(address) >= 2 and address[1] in LIVE_PORTS:
                # Refused like a port nothing listens on, so code that checks a service sees it as down.
                raise ConnectionRefusedError(f"A test tried to connect to {address[0]}:{address[1]}, a live port")
            return original(self, address, *args, **kwargs)
        return wrapper

    monkeypatch.setattr(socket.socket, "connect", guarded(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guarded(socket.socket.connect_ex))


SPA_INDEX = "<!doctype html><html><head><title>Keevah</title></head><body><div id=root></div></body></html>"


@pytest.fixture(scope="session")
def spa_build(tmp_path_factory):
    """A stand-in for frontend/dist, so the suite never needs Node or a real build."""
    dist = tmp_path_factory.mktemp("dist")
    (dist / "assets").mkdir()
    (dist / "index.html").write_text(SPA_INDEX)
    (dist / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (dist / "theme-init.js").write_text("// theme")
    (dist / "manifest.webmanifest").write_text("{}")
    (dist / "assets" / "index-abc123.js").write_text("console.log('app')")
    return dist


@pytest.fixture(autouse=True)
def _serve_stub_spa(spa_build, monkeypatch):
    import backend.spa

    monkeypatch.setattr(backend.spa, "DIST_DIR", spa_build)


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from backend.middleware.rate_limit import limiter

    limiter.reset()
    yield


@pytest.fixture(autouse=True)
def _ai_notice_offline(tmp_path_factory, monkeypatch):
    """The AI notice is recorded into a folder of the test's own, by a stand-in for Gemini: saving an organisation
    records it in the background, and tests never reach the network."""
    from backend.config import settings
    from backend.services import ai_notice

    async def fake_synthesize(text: str, voice: str, model: str) -> bytes:
        return b"\x10\x00" * 4800  # 0.2 s at 24 kHz

    monkeypatch.setattr(settings, "ai_notice_dir", str(tmp_path_factory.mktemp("ai-notice")))
    monkeypatch.setattr(ai_notice, "_synthesize", fake_synthesize)


@pytest.fixture(autouse=True)
def _data_folders_of_its_own(tmp_path_factory, monkeypatch):
    """Knowledge files and unsaved call records live in folders of the test's own: clearing or removing an
    organisation deletes its files there, and a test must never reach the real ones (data/knowledge,
    logs/failed_ingest)."""
    from backend.config import settings
    from backend.services import system_status

    monkeypatch.setattr(settings, "knowledge_dir", str(tmp_path_factory.mktemp("knowledge")))
    monkeypatch.setattr(settings, "waiting_audio_dir", str(tmp_path_factory.mktemp("waiting-audio")))
    monkeypatch.setattr(system_status, "FAILED_INGEST_DIR", tmp_path_factory.mktemp("failed-ingest"))


@pytest.fixture(autouse=True)
def _data_home_of_its_own(tmp_path_factory, monkeypatch):
    """This server's id, and restores from the dashboard, live in a data folder of the test's own."""
    from backend.services import identity

    home = tmp_path_factory.mktemp("data-home")
    monkeypatch.setattr(identity, "data_home", lambda: home)
    monkeypatch.setattr(identity, "_cached", None)


@pytest.fixture
def engine():
    eng = get_engine("sqlite://")
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine):
    with Session(engine) as session:
        yield session


def make_tenant(db, name="Test Corp", subdomain="test") -> Tenant:
    t = Tenant(
        name=name, subdomain=subdomain, pbx_host="127.0.0.1", ami_username="ami",
        ami_password_enc="enc", ai_persona_prompt="You are a receptionist.",
        ai_fallback_extension="100", department_extensions={"billing": "1001", "support": "1002"},
    )
    db.add(t)
    db.commit()
    db.refresh(t)
    return t


@pytest.fixture
def tenant(db):
    return make_tenant(db)


DEFAULT_PASSWORD = "C0rrect!Horse99"


@functools.lru_cache(maxsize=8)
def _hash(password: str) -> str:
    from backend.services.auth_service import hash_password

    return hash_password(password)


def make_user(db, email, role, tenant=None, password=DEFAULT_PASSWORD, is_active=True):
    """An old-style account, kept in step with its membership as the /api/users routes keep it: an admin is a
    Membership(admin), a viewer a Membership(staff, transcripts on, export off); accepted, on or off with the
    account. (Never the Owner: tests that need one use make_member or add_membership.)"""
    from backend.models import MemberRole, User, UserRole

    u = User(
        email=email, hashed_password=_hash(password), full_name=email.split("@")[0].title(),
        role=role, tenant_id=tenant.id if tenant else None, is_active=is_active,
    )
    db.add(u)
    db.commit()
    legacy = {UserRole.admin: MemberRole.admin, UserRole.viewer: MemberRole.staff}
    if tenant is not None and role in legacy:
        add_membership(db, u, tenant, legacy[role], is_active=is_active)
    db.refresh(u)
    return u


def make_member(db, tenant, email, role, *, password=DEFAULT_PASSWORD, is_active=True, accepted=True, **access):
    """A member account (User.role member) with one membership, in `tenant`. is_active switches the membership,
    not the account."""
    from backend.models import User, UserRole

    u = User(email=email, hashed_password=_hash(password), full_name=email.split("@")[0].title(),
             role=UserRole.member, tenant_id=tenant.id)
    db.add(u)
    db.commit()
    add_membership(db, u, tenant, role, is_active=is_active, accepted=accepted, **access)
    db.refresh(u)
    return u


def add_membership(db, user, tenant, role, *, is_active=True, accepted=True, **access):
    """`user` joins `tenant` as `role`: a MemberRole, a built-in's key ("receptionist") or a Role row. The switches
    default as for a new person (permissions.default_access): Owners, Admins and Managers read transcripts and
    export; Staff and Receptionists read transcripts and don't export; every department. Pass can_read_transcripts,
    can_export, departments or extension to change them. Not accepted: an invite still pending."""
    from backend.database import utcnow
    from backend.models import Membership, Role
    from backend.permissions import default_access
    from backend.services import roles

    row = role if isinstance(role, Role) else roles.builtin(db, getattr(role, "value", role))
    defaults = default_access(roles.spec(row))
    switches = {"can_read_transcripts": defaults.can_read_transcripts, "can_export": defaults.can_export,
                "departments": None, **access}
    now = utcnow()
    m = Membership(user_id=user.id, tenant_id=tenant.id, is_active=is_active,
                   accepted_at=now if accepted else None, invite_sent_at=None if accepted else now, **switches)
    roles.assign(m, row)
    db.add(m)
    db.commit()
    db.refresh(m)
    db.expire(user, ["memberships"])
    return m


@pytest.fixture
def app(engine):
    from sqlalchemy.orm import sessionmaker

    from backend.dependencies import get_db
    from backend.main import create_app

    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def _get_db():
        with TestSession() as session:
            yield session

    application = create_app()
    application.dependency_overrides[get_db] = _get_db
    return application


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    return TestClient(app)


def login(client, email, password=DEFAULT_PASSWORD):
    # Any response sets the CSRF cookie when it's missing; /auth/me is cheap and needs no build.
    csrf = client.get("/auth/me").cookies.get("csrf_token") or client.cookies.get("csrf_token")
    return client.post("/auth/login", json={"email": email, "password": password}, headers={"X-CSRF-Token": csrf})


def csrf_headers(client) -> dict:
    token = client.cookies.get("csrf_token")
    if not token:
        client.get("/auth/me")
        token = client.cookies.get("csrf_token")
    return {"X-CSRF-Token": token}


TEST_COOKIE_DOMAIN = "testserver.local"  # the domain TestClient's jar stores server cookies under


def set_cookie(client, name, value, path="/"):
    """Replace (not shadow) a cookie the server may already have set."""
    client.cookies.set(name, value, domain=TEST_COOKIE_DOMAIN, path=path)


def authenticate(client, user):
    """Give the client a valid session for `user` without spending login rate limit."""
    from sqlalchemy.orm import object_session

    from backend.services.auth_service import create_access_token
    from backend.services.session_service import start_session

    db = object_session(user)
    session = start_session(db, user)
    db.commit()
    claims = {"sub": str(user.id), "ver": user.session_version, "sid": session.id}
    set_cookie(client, "access_token", create_access_token(claims))
    set_cookie(client, "csrf_token", "test-csrf-token")
    return client


def make_call_log(db, tenant, **overrides):
    from datetime import datetime

    from backend.models import CallLog, Disposition

    fields = {
        "caller_id": "+15550001111", "caller_name": "John Smith", "caller_company": "Globex",
        "reference_number": "INV-1001", "intent_detected": "billing_inquiry",
        "disposition": Disposition.completed, "duration_seconds": 90,
        "started_at": datetime(2026, 10, 20, 9, 30), "ai_summary": "Asked about an invoice.",
        **overrides,
    }
    log = CallLog(tenant_id=tenant.id, **fields)
    db.add(log)
    db.commit()
    db.refresh(log)
    return log


@pytest.fixture
def super_admin(db):
    from backend.models import UserRole

    return make_user(db, "root@example.com", UserRole.super_admin)


@pytest.fixture
def admin(db, tenant):
    from backend.models import UserRole

    return make_user(db, "admin@test.com", UserRole.admin, tenant)


@pytest.fixture
def viewer(db, tenant):
    from backend.models import UserRole

    return make_user(db, "viewer@test.com", UserRole.viewer, tenant)


@pytest.fixture
def super_admin_client(app, super_admin):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), super_admin)


@pytest.fixture
def admin_client(app, admin):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), admin)


@pytest.fixture
def viewer_client(app, viewer):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), viewer)


# ------------------------------------------------------------------ people by membership role (members of `tenant`)

@pytest.fixture
def owner(db, tenant):
    from backend.models import MemberRole

    return make_member(db, tenant, "owner@test.com", MemberRole.owner)


@pytest.fixture
def manager(db, tenant):
    from backend.models import MemberRole

    return make_member(db, tenant, "manager@test.com", MemberRole.manager)


@pytest.fixture
def lead(db, tenant):
    """A Manager who sees only support."""
    from backend.models import MemberRole

    return make_member(db, tenant, "lead@test.com", MemberRole.manager, departments=["support"])


@pytest.fixture
def billing_lead(db, tenant):
    """A Manager who sees only billing."""
    from backend.models import MemberRole

    return make_member(db, tenant, "billing@test.com", MemberRole.manager, departments=["billing"])


@pytest.fixture
def staff(db, tenant):
    from backend.models import MemberRole

    return make_member(db, tenant, "staff@test.com", MemberRole.staff)


@pytest.fixture
def staff_limited(db, tenant):
    """Staff who see only the support department."""
    from backend.models import MemberRole

    return make_member(db, tenant, "limited@test.com", MemberRole.staff, departments=["support"])


@pytest.fixture
def outsider(db, bluebay):
    """An Admin of another organisation (Bluebay)."""
    from backend.models import MemberRole

    return make_member(db, bluebay, "outsider@bluebay.test", MemberRole.admin)


@pytest.fixture
def owner_client(app, owner):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), owner)


@pytest.fixture
def manager_client(app, manager):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), manager)


@pytest.fixture
def staff_client(app, staff):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), staff)


@pytest.fixture
def staff_limited_client(app, staff_limited):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), staff_limited)


@pytest.fixture
def outsider_client(app, outsider):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), outsider)


@pytest.fixture
def clients(super_admin_client, owner_client, admin_client, manager_client, staff_client) -> dict:
    """The clients of `tenant`'s people by role, and an operator's."""
    return {"super_admin": super_admin_client, "owner": owner_client, "admin": admin_client,
            "manager": manager_client, "staff": staff_client}


@pytest.fixture
def other_admin(db, tenant):
    """A second Admin of `tenant`."""
    from backend.models import MemberRole

    return make_member(db, tenant, "other.admin@test.com", MemberRole.admin)


@pytest.fixture
def shared_staff(db, tenant, bluebay):
    """Staff of `tenant` and of Bluebay: an account that belongs to more than one organisation."""
    from backend.models import MemberRole

    person = make_member(db, tenant, "shared@test.com", MemberRole.staff)
    add_membership(db, person, bluebay, MemberRole.staff)
    return person


@pytest.fixture
def pending(db, tenant):
    """Staff of `tenant`, invited and not yet joined: a new account, still without a password."""
    from backend.models import MemberRole

    person = make_member(db, tenant, "pending@test.com", MemberRole.staff, accepted=False)
    person.needs_password = True
    db.commit()
    return person


@pytest.fixture
def switched_off(db, tenant):
    """Staff of `tenant` whose membership is switched off."""
    from backend.models import MemberRole

    return make_member(db, tenant, "off@test.com", MemberRole.staff, is_active=False)


# ------------------------------------------------------------------ account security helpers

def enrol_two_step(db, user) -> str:
    """Turn two-step sign-in on for `user` directly; returns the authenticator secret."""
    from backend.database import utcnow
    from backend.models import UserFactor
    from backend.services import totp
    from backend.services.crypto import encrypt_value

    secret = totp.new_secret()
    db.add(UserFactor(user_id=user.id, kind="totp", secret_enc=encrypt_value(secret), confirmed_at=utcnow()))
    db.commit()
    db.expire(user, ["factors"])
    return secret


def totp_code(secret: str, steps_ahead: int = 0) -> str:
    """The app's code now (or a step later: each step works once)."""
    from backend.services import totp

    return totp.code_at(secret, totp.current_step() + steps_ahead)


@pytest.fixture
def mail_server(monkeypatch):
    """An email server is set up; returns the outbox of everything sent."""
    from backend.config import settings
    from backend.services import email_service

    sent: list[dict] = []

    def fake_send(config, to_email, subject, text_content, html_content, timeout=12):
        sent.append({"to": to_email, "subject": subject, "text": text_content})
        return True, "sent"

    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    return sent


@pytest.fixture
def no_mail_server(monkeypatch):
    from backend.config import settings

    monkeypatch.setattr(settings, "smtp_host", None)


PUBLIC_BASE = "https://app.keevah.test"


@pytest.fixture
def invites_on(mail_server, monkeypatch):
    """An email server and a public address: invites are available. Returns the outbox."""
    from backend.config import settings

    monkeypatch.setattr(settings, "public_base_url", PUBLIC_BASE)
    return mail_server


def code_in(mail: dict) -> str:
    import re

    return re.search(r"Your code: (\d{6})", mail["text"]).group(1)


# ------------------------------------------------------------------ the permission matrix's world

@dataclass
class World:
    """Two organisations with a row behind every id a route can name, and the people who may ask for them."""
    tenant_a: Tenant
    tenant_b: Tenant
    ids: dict[str, int | str]  # path values by name
    people: dict[str, User]  # person -> account


@pytest.fixture
def harbourline(db) -> Tenant:
    t = make_tenant(db, "Harbourline Logistics", "harbourline")
    t.time_zone = "Asia/Dubai"
    db.commit()
    return t


@pytest.fixture
def bluebay(db) -> Tenant:
    t = make_tenant(db, "Bluebay Clinic", "bluebay")
    t.time_zone = "Europe/London"
    db.commit()
    return t


@pytest.fixture
def two_org_person(db, harbourline, bluebay) -> User:
    """dana@harbourline.test: Owner of Harbourline, Staff of Bluebay."""
    from backend.models import MemberRole

    dana = make_member(db, harbourline, "dana@harbourline.test", MemberRole.owner)
    add_membership(db, dana, bluebay, MemberRole.staff)
    return dana


@pytest.fixture
def two_org_client(app, two_org_person):
    from fastapi.testclient import TestClient

    return authenticate(TestClient(app), two_org_person)


@pytest.fixture
def world(db, harbourline, bluebay) -> World:
    from backend.models import (
        Contact,
        Disposition,
        KnowledgePage,
        KnowledgeQuestion,
        KnowledgeSource,
        MemberRole,
        Role,
        TestCall,
        UserRole,
        WaitingAudioFile,
    )

    a, b = harbourline, bluebay
    for tenant in (a, b):
        tenant.pbx_port = 1
    a.show_server_status = True
    db.commit()

    billing = make_call_log(
        db, a, call_uuid="00000000-0000-0000-0000-00000000000a", disposition=Disposition.transferred,
        transferred_to_extension="1001",
        transfer_attempts=[{"department": "billing", "style": "cold", "outcome": "put_through", "notes_due": False}],
    )
    support = make_call_log(
        db, a, call_uuid="00000000-0000-0000-0000-00000000000b", disposition=Disposition.transferred,
        transferred_to_extension="1002",
        transfer_attempts=[{"department": "support", "style": "cold", "outcome": "put_through", "notes_due": False}],
    )
    voicemail = make_call_log(
        db, a, call_uuid="00000000-0000-0000-0000-00000000000c", disposition=Disposition.voicemail,
        voicemail_message="Please ring me back.", callback_number="+15550002222",
    )
    test_log = make_call_log(db, a, call_uuid="00000000-0000-0000-0000-00000000000d", is_test=True)
    link = KnowledgeSource(tenant_id=a.id, kind="link", title="FAQ", url="https://harbourline.test/faq",
                           status="reading", is_reading=True)
    note = KnowledgeSource(tenant_id=a.id, kind="note", title="Parking", note_text="Parking is free after 6 pm.",
                           status="ready")
    question = KnowledgeQuestion(tenant_id=a.id, normalised_text="is there parking", display_text="Is there parking?")
    test = TestCall(tenant_id=a.id, target="+15550003333", status="finished", token_hash="0" * 64,
                    call_uuid=test_log.call_uuid, call_log_id=test_log.id)
    contact = Contact(tenant_id=a.id, name="Ahmed at Emaar", number="+971501234567")
    jingle = WaitingAudioFile(tenant_id=a.id, kind="music", name="Jingle.wav", key="ab" * 32, duration_ms=2000,
                              rights_confirmed=True)
    from datetime import timedelta

    from backend.database import utcnow

    long_ago = utcnow() - timedelta(days=1)  # never counted towards the hourly limit of test calls
    waiting_test = TestCall(tenant_id=a.id, target="201", status="finished", purpose="waiting_audio",
                            created_at=long_ago, updated_at=long_ago)
    db.add_all([link, note, question, test, contact, jingle, waiting_test])
    db.commit()
    from backend.models import CallBlockEntry  # spam blocking (issue #35): one of Harbourline's, one platform-wide

    blocked = CallBlockEntry(tenant_id=a.id, list="block", kind="number", value="447700900123", label="+44 7700 900123")
    platform_blocked = CallBlockEntry(tenant_id=None, list="block", kind="prefix", value="882", label="+882")
    db.add_all([blocked, platform_blocked])
    db.commit()
    page = KnowledgePage(source_id=link.id, tenant_id=a.id, locator="https://harbourline.test/faq", title="FAQ",
                         status="read", text="Parking is free after 6 pm.")
    db.add(page)
    db.commit()
    from backend.services import waiting_audio

    waiting_audio.folder(a.id).mkdir(parents=True, exist_ok=True)
    waiting_audio.audio_path(a.id, jingle.key).write_bytes(bytes(32000))  # 2 s of silence, as converted

    people = {
        "super_admin": make_user(db, "operator@keevah.test", UserRole.super_admin),
        "owner": make_member(db, a, "owner@harbourline.test", MemberRole.owner),
        "admin": make_user(db, "admin@harbourline.test", UserRole.admin, a),
        "manager": make_member(db, a, "manager@harbourline.test", MemberRole.manager),
        "receptionist": make_member(db, a, "reception@harbourline.test", "receptionist"),
        "staff": make_member(db, a, "staff@harbourline.test", MemberRole.staff),
        "staff_limited": make_member(db, a, "limited@harbourline.test", MemberRole.staff, departments=["support"]),
        "manager_no_export": make_member(db, a, "quiet@harbourline.test", MemberRole.manager, can_export=False),
        "manager_limited": make_member(db, a, "lead@harbourline.test", MemberRole.manager, departments=["billing"]),
        "outsider": make_user(db, "admin@bluebay.test", UserRole.admin, b),
    }
    from tests.report_helpers import make_export

    running = make_export(db, people["manager"], a, status="running")  # the manager's download, still being built
    member = make_member(db, a, "member@harbourline.test", MemberRole.staff)
    desk = Role(tenant_id=a.id, name="Front desk", description="", caps=["calls.view"], is_builtin=False)
    db.add(desk)
    db.commit()
    from backend.models import ApiToken, Webhook, WebhookDelivery

    hook = Webhook(tenant_id=a.id, url="https://crm.harbourline.test/hooks", events=["call.ended"], secret="whsec_x")
    db.add(hook)
    db.commit()
    delivery = WebhookDelivery(tenant_id=a.id, webhook_id=hook.id, event="call.ended", event_id="evt_1",
                               payload={"event": "call.ended"}, status="delivered", attempts=1)
    api_token = ApiToken(tenant_id=a.id, name="CRM", lookup="0123456789ab", token_hash="0" * 64, scopes=["calls:read"])
    db.add_all([delivery, api_token])
    db.commit()
    ids = {
        "tenant_id": a.id, "call_id": billing.id, "support_call_id": support.id, "voicemail_id": voicemail.id,
        "source_id": link.id, "note_id": note.id, "page_id": page.id, "question_id": question.id, "test_id": test.id,
        "user_id": member.id, "voice_name": "Aoede", "target": "asterisk", "contact_id": contact.id, "name": "Nobody",
        "call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f99",  # a call in progress, put in the live registry by tests
        "person_id": "0a1b2c3d",  # a person in a meeting on that call (the routes answer before they look)
        "role_id": desk.id,  # Harbourline's own role, which nobody has
        "file_id": jingle.id, "track": "calm-piano", "waiting_test_id": waiting_test.id,
        "entry_id": blocked.id, "platform_entry_id": platform_blocked.id,
        "webhook_id": hook.id, "delivery_id": delivery.id, "token_id": api_token.id,  # webhooks and API tokens (#40)
        "report_key": "department_summary", "custom_key": "custom",  # reports (#49) and the custom report (P5)
        "export_id": running.public_id,
    }
    return World(tenant_a=a, tenant_b=b, ids=ids, people=people)


@pytest.fixture
async def cdr_ami():
    """A fake S-Series AMI server that streams Cdr events (#58); no test connects to a real phone system."""
    from tests.ami_cdr_server import CdrAmi

    server = CdrAmi()
    await server.start()
    yield server
    await server.stop()
