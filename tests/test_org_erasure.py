"""Clear an organisation's history, or remove the organisation for good (backend/services/org_erasure.py).

Both are permanent and super admin only. Every check here sets up two organisations with a row in every table and
their files on disk, so each test shows what goes, and that the other organisation keeps everything.
"""
import json
import uuid
from datetime import date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value
from sqlalchemy.pool import StaticPool

from backend.config import settings
from backend.database import Base, utcnow
from backend.models import (
    ApiToken,
    AuditEvent,
    BrandFont,
    BrandLogo,
    CallLog,
    CallTally,
    CallTallyBreakdown,
    CallBlockEntry,
    CallerOptOut,
    Contact,
    Disposition,
    Incident,
    OutboundCall,
    ReturnCallLink,
    KnowledgeChunk,
    KnowledgePage,
    KnowledgeQuestion,
    KnowledgeSource,
    LoginChallenge,
    MemberRole,
    Membership,
    NameSound,
    RecoveryCode,
    ReportSchedule,
    ReportScheduleRecipient,
    ReportScheduleRun,
    ReportTemplate,
    ReportTemplateShare,
    Role,
    Speaker,
    StaffPin,
    SystemSetting,
    Tenant,
    TestCall,
    Transcript,
    User,
    UserFactor,
    UserRole,
    UserSession,
    VerificationCode,
    WaitingAudioFile,
    Webhook,
    WebhookDelivery,
)
from backend.services import (
    activity,
    ai_models,
    ai_notice,
    audit_service,
    org_erasure,
    roles,
    system_status,
)
from backend.services.crypto import encrypt_value
from backend.services.knowledge import storage
from backend.services.knowledge.index import embedding_tag, has_knowledge
from backend.services.reports import exports
from tests.conftest import (
    add_membership,
    authenticate,
    make_call_log,
    make_tenant,
    make_user,
)
from tests.report_helpers import make_ready_export

H = {"X-CSRF-Token": "test-csrf-token"}
SECRET = {"X-Internal-Secret": settings.internal_api_secret}
WRONG_NAME = "Type the organisation's name exactly to confirm."
STILL_ON = "Switch the organisation off first."
FUTURE = datetime(2030, 1, 1)
# Words that only ever appear in call content: none of them may reach the audit log.
CALL_CONTENT = ("John Smith", "Asked about an invoice.", "my boiler is leaking", "ring me back about the boiler",
                "Is there parking")
# Tables that keep rows about a removed organisation on purpose: the audit trail must outlive what it describes.
# A backup's record describes a file in the backup location: it goes with that file.
KEPT_ON_PURPOSE = {"audit_events", "backup_records"}


def _tenant_tables():
    """Every mapped table with a tenant_id column, found from the models, so a future table is checked too."""
    return [t for t in Base.metadata.sorted_tables if "tenant_id" in t.c and t.name not in KEPT_ON_PURPOSE]


def _count(db, table, tenant_id) -> int:
    return db.scalar(select(func.count()).select_from(table).where(table.c.tenant_id == tenant_id))


def _counts(db, tenant_id) -> dict[str, int]:
    return {t.name: _count(db, t, tenant_id) for t in _tenant_tables()}


def _dead_letter(tenant_id: int) -> Path:
    folder = system_status.FAILED_INGEST_DIR
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{uuid.uuid4()}.json.enc"
    record = {"tenant_id": tenant_id, "payload": {"caller_name": "John Smith", "transcripts": []}}
    path.write_text(encrypt_value(json.dumps(record)), encoding="utf-8")
    return path


def _notice_audio(db, tenant) -> Path:
    notice = ai_notice.for_tenant(tenant, ai_models.get_models(db).live_model)
    path = ai_notice.path(notice.key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"\x10\x00" * 100)
    return path


def populate(db, tenant, tag: str) -> dict:
    """At least one row in every table that belongs to `tenant`, and its files on disk. Returns what was made."""
    staff = make_user(db, f"staff-{tag}@example.com", UserRole.admin, tenant)
    db.add_all([
        UserSession(id=uuid.uuid4().hex, user_id=staff.id, current_jti="jti", expires_at=FUTURE),
        UserFactor(user_id=staff.id, kind="totp", secret_enc="enc", confirmed_at=utcnow()),
        RecoveryCode(user_id=staff.id, code_hash=uuid.uuid4().hex),
        LoginChallenge(user_id=staff.id, token_hash=uuid.uuid4().hex, purpose="verify", expires_at=FUTURE),
        VerificationCode(user_id=staff.id, purpose="invite", code_hash=uuid.uuid4().hex, expires_at=FUTURE),
    ])
    call = make_call_log(db, tenant, call_uuid=str(uuid.uuid4()))
    voicemail = make_call_log(db, tenant, call_uuid=str(uuid.uuid4()), disposition=Disposition.voicemail,
                              voicemail_message="Please ring me back about the boiler.", callback_number="+15550002222")
    test_log = make_call_log(db, tenant, call_uuid=str(uuid.uuid4()), is_test=True)
    db.add_all([
        Transcript(call_log_id=call.id, speaker=Speaker.caller, text="Hello, my boiler is leaking.", timestamp_ms=0),
        Transcript(call_log_id=voicemail.id, speaker=Speaker.ai, text="Leave a message after the tone.",
                   timestamp_ms=0),
        TestCall(tenant_id=tenant.id, target="+15550003333", status="finished", token_hash=uuid.uuid4().hex,
                 call_uuid=test_log.call_uuid, call_log_id=test_log.id),
        CallTally(tenant_id=tenant.id, local_date=date(2026, 10, 20), hour=9, calls=2, seconds=150),
        CallTally(tenant_id=tenant.id, local_date=date(2026, 10, 21), hour=14, calls=1, seconds=40),
        CallTallyBreakdown(tenant_id=tenant.id, local_date=date(2026, 10, 20), kind="intent", key="billing_inquiry",
                           calls=2),
        Incident(key=f"line:{tenant.id}", tenant_id=tenant.id, title="Phone line down", closed_at=utcnow()),
        KnowledgeQuestion(tenant_id=tenant.id, normalised_text="is there parking", display_text="Is there parking?"),
        KnowledgeQuestion(tenant_id=tenant.id, normalised_text="do you open on sunday",
                          display_text="Do you open on Sunday?"),
        Contact(tenant_id=tenant.id, name="Ahmed at Emaar", number="+971501234567", created_by="John Smith"),
        NameSound(tenant_id=tenant.id, name="Siobhan", say_as="shiv-awn", created_by="John Smith"),  # #68
        StaffPin(tenant_id=tenant.id, name="John Smith", pin_hash="hash"),
        CallBlockEntry(tenant_id=tenant.id, list="block", kind="number", value="447700900123", label="+44 7700 900123"),
        CallerOptOut(tenant_id=tenant.id, number_hash=uuid.uuid4().hex),  # #37
        OutboundCall(tenant_id=tenant.id, extension="201", number_e164="+971501234567", started_at=utcnow(),
                     answered=False, pbx_call_id=f"1.{tag}"),  # #58
        ReturnCallLink(tenant_id=tenant.id, state="connected"),
        BrandLogo(tenant_id=tenant.id, variant="light", content_type="image/png", data=b"png-bytes"),  # #22
        BrandFont(tenant_id=tenant.id, slot="400", data=b"wOF2-bytes", sha256="ab" * 32, weight_min=400, weight_max=400,
                  filename="Brand.woff2"),  # #22: uploaded fonts
        WaitingAudioFile(tenant_id=tenant.id, kind="music", name="Jingle.wav", key="ab" * 32, duration_ms=2000,
                         rights_confirmed=True),
        AuditEvent(action="tenant.created", tenant_id=tenant.id, target_type="tenant", target_id=str(tenant.id),
                   details={"name": tenant.name}),
    ])
    # The organisation's own role, which someone has: it goes with the organisation, its people first.
    desk = Role(tenant_id=tenant.id, name=f"Front desk {tag}", caps=["calls.view"], is_builtin=False)
    db.add(desk)
    db.flush()
    roles.assign(staff.memberships[0], desk)
    weekly = ReportTemplate(tenant_id=tenant.id, owner_user_id=staff.id, owner_membership_id=staff.memberships[0].id,
                            name="Weekly", report_key="call_detail", filters={"caller_number": "+15550001111"},
                            shares=[ReportTemplateShare(department="billing")])
    db.add_all([weekly,
                ReportTemplate(tenant_id=tenant.id, owner_user_id=staff.id, owner_membership_id=staff.memberships[0].id,
                               name="Monthly", report_key="department_summary", filters={"range": "last_month"})])
    db.flush()
    schedule = ReportSchedule(tenant_id=tenant.id, template_id=weekly.id, owner_user_id=staff.id,
                              owner_membership_id=staff.memberships[0].id, every="week", at="07:00",
                              template_version=weekly.version, next_run_at=FUTURE)
    db.add(schedule)
    db.flush()
    db.add_all([ReportScheduleRecipient(tenant_id=tenant.id, schedule_id=schedule.id,
                                        membership_id=staff.memberships[0].id),
                ReportScheduleRun(tenant_id=tenant.id, schedule_id=schedule.id, period_first_day=date(2026, 11, 16),
                                  period_last_day=date(2026, 11, 22), intended_at=datetime(2026, 11, 23, 4),
                                  status="sent", sent=1)])
    report = make_ready_export(db, staff, tenant)  # a finished download, its file on disk
    # Appointment booking (issue #39): a connected calendar, a sign-in in progress, the settings and a booking.
    from backend.models import Appointment, BookingSettings, CalendarConnection, CalendarOAuthState

    calendar = CalendarConnection(tenant_id=tenant.id, provider="google", owner_kind="organisation",
                                  refresh_token_enc=encrypt_value("refresh"))
    db.add(calendar)
    db.flush()
    db.add_all([
        CalendarOAuthState(state=uuid.uuid4().hex, tenant_id=tenant.id, user_id=staff.id, session_id="s",
                           provider="google", owner_kind="organisation", code_verifier_enc=encrypt_value("v"),
                           redirect_uri="https://keevah.test/calendar/callback", expires_at=FUTURE),
        BookingSettings(tenant_id=tenant.id, value={"enabled": True}),
        Appointment(tenant_id=tenant.id, connection_id=calendar.id, provider="google", type_id="a1",
                    type_name="Consultation", start_at=FUTURE, end_at=FUTURE, time_zone="UTC",
                    caller_name="John Smith", caller_number="+15550001111", booking_key=uuid.uuid4().hex,
                    history=[]),
    ])
    source = KnowledgeSource(tenant_id=tenant.id, kind="document", title="Price list", file_name="prices.pdf",
                             status="ready")
    db.add(source)
    db.flush()
    db.add_all([
        KnowledgePage(source_id=source.id, tenant_id=tenant.id, locator="page 1", status="read"),
        KnowledgeChunk(source_id=source.id, tenant_id=tenant.id, ordinal=0, text="A call-out costs 80.",
                       locator="page 1", embedding=b"\x00" * 8, embedding_model=embedding_tag()),
    ])
    # Webhooks, what they sent about the calls, and an API token (#40).
    hook = Webhook(tenant_id=tenant.id, url="https://example.com/hook", events=["call.ended"], secret="whsec_x")
    db.add(hook)
    db.flush()
    db.add_all([
        WebhookDelivery(tenant_id=tenant.id, webhook_id=hook.id, event="call.ended", event_id=f"evt_{tag}",
                        payload={"data": {"caller_name": "John Smith"}}, status="delivered"),
        ApiToken(tenant_id=tenant.id, name="CRM", lookup=uuid.uuid4().hex[:12], token_hash="0" * 64,
                 scopes=["calls:read"]),
    ])
    db.commit()
    return {
        "staff": staff, "call_ids": [call.id, voicemail.id, test_log.id],
        "knowledge_file": storage.save(tenant.id, source.id, "prices.pdf", b"%PDF price list"),
        "dead_letter": _dead_letter(tenant.id), "notice_audio": _notice_audio(db, tenant),
        "report_file": exports.file_path(report),
    }


def _transcripts(db, call_ids) -> int:
    return db.scalar(select(func.count()).select_from(Transcript).where(Transcript.call_log_id.in_(call_ids)))


def _settings_of(db, tenant_id) -> dict:
    row = db.execute(select(Tenant.__table__).where(Tenant.id == tenant_id)).mappings().one()
    return dict(row)


@pytest.fixture
def two_orgs(db, tenant):
    """The organisation under test ("Test Corp") and another one, each with a row in every table and its files."""
    other = make_tenant(db, "Other Ltd", "other")
    return tenant, populate(db, tenant, "a"), other, populate(db, other, "b")


def _switch_off(db, tenant) -> None:
    tenant.is_active = False
    db.commit()


def _clear(client, tenant_id, name="Test Corp"):
    return client.post(f"/api/tenants/{tenant_id}/clear-history", json={"confirm_name": name}, headers=H)


def _remove(client, tenant_id, name="Test Corp"):
    return client.post(f"/api/tenants/{tenant_id}/remove", json={"confirm_name": name}, headers=H)


# ------------------------------------------------------------------ clear history


def test_clear_history_erases_calls_questions_usage_tests_and_dead_letters_only(super_admin_client, db, two_orgs):
    org, made, _other, _ = two_orgs
    settings_before = _settings_of(db, org.id)
    assert has_knowledge(db, org.id)

    resp = _clear(super_admin_client, org.id)

    assert resp.status_code == 200
    assert resp.json() == {"erased": {"calls": 3, "questions": 2, "usage_hours": 2, "test_calls": 1,
                                      "dead_letters": 1, "report_templates": 1, "report_downloads": 1}}
    db.expire_all()
    counts = _counts(db, org.id)
    for table in ("call_logs", "knowledge_questions", "call_tallies", "call_tally_breakdowns", "test_calls",
                  "webhook_deliveries", "report_exports", "outbound_calls"):
        assert counts[table] == 0, table
    assert _transcripts(db, made["call_ids"]) == 0
    assert not made["dead_letter"].exists() and not made["report_file"].exists()
    # Kept: the organisation and its settings, its people, what it taught the receptionist, its incidents.
    # (its report epoch moves on, so no download built before the clear is ever served)
    assert _settings_of(db, org.id) == {**settings_before, "report_epoch": settings_before["report_epoch"] + 1}
    for table in ("users", "knowledge_sources", "knowledge_pages", "knowledge_chunks", "incidents", "webhooks",
                  "api_tokens"):
        assert counts[table] >= 1, table
    assert db.scalar(select(func.count()).select_from(UserSession).where(UserSession.user_id == made["staff"].id)) == 1
    assert has_knowledge(db, org.id)
    assert made["knowledge_file"].is_file() and made["notice_audio"].is_file()


def test_clear_history_leaves_other_organisations_untouched(super_admin_client, db, two_orgs):
    org, _made, other, other_made = two_orgs
    before = _counts(db, other.id)

    assert _clear(super_admin_client, org.id).status_code == 200

    db.expire_all()
    assert _counts(db, org.id)["call_logs"] == 0  # this organisation's history did go
    assert _counts(db, other.id) == before
    assert _transcripts(db, other_made["call_ids"]) == 2
    assert other_made["dead_letter"].is_file() and other_made["report_file"].is_file()


def test_clear_history_deletes_templates_that_name_a_caller_number(super_admin_client, db, two_orgs):
    org, _made, other, _ = two_orgs

    def names(tenant_id):
        return sorted(db.scalars(select(ReportTemplate.name).where(ReportTemplate.tenant_id == tenant_id)))

    assert names(org.id) == ["Monthly", "Weekly"]
    assert _clear(super_admin_client, org.id).status_code == 200
    db.expire_all()
    assert names(org.id) == ["Monthly"]  # the caller-number one went
    assert names(other.id) == ["Monthly", "Weekly"]  # the other organisation's stay
    assert db.scalar(select(func.count()).select_from(ReportTemplateShare)) == 1  # its share went with it


def test_clear_history_works_while_the_organisation_is_switched_off(super_admin_client, db, two_orgs):
    org, *_ = two_orgs
    _switch_off(db, org)

    assert _clear(super_admin_client, org.id).json()["erased"]["calls"] == 3


def test_a_call_after_clear_history_is_stored_normally(client, super_admin_client, db, tenant):
    payload = {"call_uuid": "4f3c2a1e-8b7d-4c6e-9f0a-1b2c3d4e5f60", "caller_id": "+15550001234",
               "disposition": "completed", "duration_seconds": 60, "started_at": "2026-10-23T10:00:00",
               "transcripts": [{"speaker": "caller", "text": "What are your hours?", "timestamp_ms": 0}]}
    assert client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET).status_code == 201
    assert _clear(super_admin_client, tenant.id).status_code == 200

    # The same call sent again (a late retry) is a new record now, not a duplicate of an erased one.
    again = client.post(f"/internal/calls/ingest?tenant_id={tenant.id}", json=payload, headers=SECRET)

    assert again.status_code == 201
    db.expire_all()
    assert db.scalar(select(func.count()).select_from(CallLog).where(CallLog.tenant_id == tenant.id)) == 1
    assert db.scalar(select(func.sum(CallTally.calls)).where(CallTally.tenant_id == tenant.id)) == 1


# ------------------------------------------------------------------ remove


def test_remove_requires_switched_off(super_admin_client, db, two_orgs):
    org, *_ = two_orgs
    before = _counts(db, org.id)

    resp = _remove(super_admin_client, org.id)

    assert resp.status_code == 409 and resp.json()["detail"] == STILL_ON
    db.expire_all()
    assert db.get(Tenant, org.id) is not None and _counts(db, org.id) == before


def test_remove_refuses_an_organisation_switched_back_on_meanwhile(db, two_orgs, super_admin):
    """Read as off, but switched on by someone else before the removal ran: nothing is erased."""
    org, made, *_ = two_orgs
    _switch_off(db, org)
    db.execute(update(Tenant).where(Tenant.id == org.id).values(is_active=True))
    db.commit()
    set_committed_value(org, "is_active", False)  # the copy in hand still says "off"
    before = _counts(db, org.id)

    with pytest.raises(org_erasure.StillActive):
        org_erasure.remove(db, org, super_admin)

    db.expire_all()
    assert db.get(Tenant, org.id).is_active and _counts(db, org.id) == before
    assert made["knowledge_file"].is_file()


def test_remove_erases_every_row_with_the_tenant_id(super_admin_client, db, two_orgs):
    org, made, other, other_made = two_orgs
    org_id = org.id
    found = {t.name for t in _tenant_tables()}
    assert {"users", "call_logs", "knowledge_sources", "knowledge_pages", "knowledge_chunks", "knowledge_questions",
            "test_calls", "incidents", "call_tallies", "call_tally_breakdowns"} <= found
    before = _counts(db, org_id)
    assert all(before.values()), f"give every table a row in populate(): {before}"  # never a vacuous zero
    other_before = _counts(db, other.id)
    super_admins = db.scalar(select(func.count()).select_from(User).where(User.tenant_id.is_(None)))
    platform_settings = db.scalar(select(func.count()).select_from(SystemSetting))
    _switch_off(db, org)
    _switch_off(db, other)  # switched off too: only the one named goes

    assert _remove(super_admin_client, org_id).status_code == 204

    db.expire_all()
    assert db.get(Tenant, org_id) is None
    assert _counts(db, org_id) == dict.fromkeys(found, 0)
    assert _transcripts(db, made["call_ids"]) == 0
    assert db.execute(text("PRAGMA foreign_key_check")).all() == []  # nothing left pointing at a removed row
    # The other organisation, the super admins and the platform's own settings are all still there.
    assert db.get(Tenant, other.id) is not None
    assert _counts(db, other.id) == other_before
    assert _transcripts(db, other_made["call_ids"]) == 2
    assert db.scalar(select(func.count()).select_from(User).where(User.tenant_id.is_(None))) == super_admins
    assert db.scalar(select(func.count()).select_from(SystemSetting)) == platform_settings


def test_remove_erases_users_and_their_sessions_codes_and_factors(super_admin_client, db, two_orgs):
    org, made, _other, other_made = two_orgs
    gone, kept = made["staff"].id, other_made["staff"].id
    _switch_off(db, org)

    assert _remove(super_admin_client, org.id).status_code == 204

    db.expire_all()
    for model in (UserSession, UserFactor, RecoveryCode, LoginChallenge, VerificationCode):
        assert db.scalar(select(func.count()).select_from(model).where(model.user_id == gone)) == 0, model
        assert db.scalar(select(func.count()).select_from(model).where(model.user_id == kept)) == 1, model
    assert db.get(User, gone) is None and db.get(User, kept) is not None


def test_removing_an_organisation_keeps_an_account_that_also_belongs_elsewhere(super_admin_client, db, two_orgs):
    org, made, other, _ = two_orgs
    shared = make_user(db, "shared@example.com", UserRole.viewer, org)  # also Staff of the other organisation
    add_membership(db, shared, other, MemberRole.staff)
    viewer = make_user(db, "viewer-a@example.com", UserRole.viewer, org)
    org_id, other_id, shared_id = org.id, other.id, shared.id
    sole_ids = [made["staff"].id, viewer.id]  # in this organisation only
    sole_count, membership_count = len(sole_ids), _count(db, Membership.__table__, org_id)
    assert membership_count == 3
    _switch_off(db, org)

    assert _remove(super_admin_client, org_id).status_code == 204

    db.expire_all()
    assert db.get(User, shared_id) is not None and all(db.get(User, i) is None for i in sole_ids)
    assert [m.tenant_id for m in db.get(User, shared_id).memberships] == [other_id]
    assert db.get(User, shared_id).tenant_id is None  # its old organisation is gone: nothing points at it
    assert db.execute(text("PRAGMA foreign_key_check")).all() == []
    erased = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.removed")).one().details["erased"]
    assert erased["users"] == sole_count and erased["memberships"] == membership_count


def test_removing_an_organisation_never_deletes_an_operator(db, tenant, super_admin):
    """An operator is in no organisation, even one whose id their account somehow carries."""
    stray = make_user(db, "stray@keevah.test", UserRole.super_admin)
    db.execute(update(User).where(User.id == stray.id).values(tenant_id=tenant.id))
    db.commit()
    stray_id = stray.id
    _switch_off(db, tenant)

    erased = org_erasure.remove(db, tenant, super_admin)

    db.expire_all()
    assert db.get(User, stray_id) is not None and db.get(User, stray_id).tenant_id is None
    assert erased["users"] == 0


def test_remove_deletes_knowledge_files_and_notice_audio_after_commit(super_admin_client, db, two_orgs):
    org, made, _other, other_made = two_orgs
    folder = made["knowledge_file"].parents[1]
    assert folder.name == str(org.id)
    _switch_off(db, org)

    assert _remove(super_admin_client, org.id).status_code == 204

    assert not folder.exists()
    assert not made["notice_audio"].exists()
    assert not made["dead_letter"].exists() and not made["report_file"].exists()
    assert other_made["knowledge_file"].is_file()
    assert other_made["notice_audio"].is_file()
    assert other_made["dead_letter"].is_file() and other_made["report_file"].is_file()


def test_a_failed_commit_leaves_the_rows_and_files_in_place(db, two_orgs, super_admin, monkeypatch):
    org, made, *_ = two_orgs
    _switch_off(db, org)
    before = _counts(db, org.id)

    def failing_commit():
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "commit", failing_commit)
    with pytest.raises(RuntimeError, match="disk full"):
        org_erasure.remove(db, org, super_admin)
    monkeypatch.undo()

    db.expire_all()
    assert db.get(Tenant, org.id) is not None and _counts(db, org.id) == before
    assert made["knowledge_file"].is_file()
    assert made["notice_audio"].is_file()
    assert made["dead_letter"].is_file()


def test_a_failed_commit_while_clearing_history_leaves_the_dead_letters(db, two_orgs, super_admin, monkeypatch):
    org, made, *_ = two_orgs

    def failing_commit():
        raise RuntimeError("disk full")

    monkeypatch.setattr(db, "commit", failing_commit)
    with pytest.raises(RuntimeError, match="disk full"):
        org_erasure.clear_history(db, org, super_admin)
    monkeypatch.undo()

    db.expire_all()
    assert _counts(db, org.id)["call_logs"] == 3
    assert made["dead_letter"].is_file()


def test_remove_keeps_notice_audio_another_organisation_still_plays(super_admin_client, db, tenant):
    namesake = make_tenant(db, "Test Corp", "test-two")  # same name and voice: the same notice, the same file
    audio = _notice_audio(db, tenant)
    assert _notice_audio(db, namesake) == audio
    _switch_off(db, tenant)

    assert _remove(super_admin_client, tenant.id).status_code == 204

    assert audio.is_file()


def test_dead_letters_of_others_and_unreadable_ones_are_left_alone(db, tenant, super_admin):
    mine, theirs = _dead_letter(tenant.id), _dead_letter(tenant.id + 1)
    unreadable = system_status.FAILED_INGEST_DIR / f"{uuid.uuid4()}.json.enc"
    unreadable.write_text("not a sealed record", encoding="utf-8")
    flagged = system_status.FAILED_INGEST_DIR / f"{uuid.uuid4()}.json.enc"  # true == 1 in Python, not tenant 1
    flagged.write_text(encrypt_value(json.dumps({"tenant_id": True, "payload": {}})), encoding="utf-8")

    erased = org_erasure.clear_history(db, tenant, super_admin)

    assert erased["dead_letters"] == 1
    assert not mine.exists()
    assert theirs.is_file() and unreadable.is_file() and flagged.is_file()


def test_erasure_refuses_a_connection_without_foreign_keys():
    """Without SQLite's foreign keys, deleting a call would leave its transcript behind: nothing is erased then."""
    bare = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(bare)
    with Session(bare) as db:
        org = make_tenant(db, "Bare Corp", "bare")
        make_call_log(db, org)
        org.is_active = False
        db.commit()
        actor = make_user(db, "root@bare.example", UserRole.super_admin)
        assert db.execute(text("PRAGMA foreign_keys")).scalar() == 0

        with pytest.raises(RuntimeError, match="foreign keys"):
            org_erasure.clear_history(db, org, actor)
        with pytest.raises(RuntimeError, match="foreign keys"):
            org_erasure.remove(db, org, actor)

        db.expire_all()
        assert db.get(Tenant, org.id) is not None
        assert db.scalar(select(func.count()).select_from(CallLog)) == 1
    bare.dispose()


# ------------------------------------------------------------------ both: confirmation, roles, audit, limits


@pytest.mark.parametrize("route", ["clear-history", "remove"])
def test_wrong_name_refused(super_admin_client, db, two_orgs, route):
    org, *_ = two_orgs
    _switch_off(db, org)
    before = _counts(db, org.id)

    for wrong in ("test corp", "Test Corp.", "Test", ""):
        resp = super_admin_client.post(f"/api/tenants/{org.id}/{route}", json={"confirm_name": wrong}, headers=H)
        assert resp.status_code == 422, wrong
        assert resp.json()["detail"] == WRONG_NAME

    db.expire_all()
    assert db.get(Tenant, org.id) is not None and _counts(db, org.id) == before
    # Spaces around the name don't matter; its case does (above).
    resp = super_admin_client.post(f"/api/tenants/{org.id}/{route}", json={"confirm_name": "  Test Corp "}, headers=H)
    assert resp.status_code in (200, 204)


def test_admin_and_viewer_forbidden(admin_client, viewer_client, db, two_orgs):
    org, *_ = two_orgs  # left on: an organisation's own staff can't sign in once it is switched off
    before = _counts(db, org.id)

    for client in (admin_client, viewer_client):
        assert _clear(client, org.id).status_code == 403
        assert _remove(client, org.id).status_code == 403

    db.expire_all()
    assert db.get(Tenant, org.id) is not None and _counts(db, org.id) == before


def test_unknown_organisation_is_404(super_admin_client):
    assert _clear(super_admin_client, 999).status_code == 404
    assert _remove(super_admin_client, 999).status_code == 404


def test_audit_line_survives_removal(super_admin_client, db, two_orgs):
    org, made, *_ = two_orgs
    org_id = org.id
    audit_service.record(db, "auth.login", tenant_id=org_id, actor=made["staff"])  # a line by one of its own people
    db.commit()
    _clear(super_admin_client, org_id)
    _switch_off(db, org)

    assert _remove(super_admin_client, org_id).status_code == 204

    db.expire_all()
    events = {e.action: e for e in db.scalars(select(AuditEvent).where(AuditEvent.tenant_id == org_id))}
    assert {"tenant.created", "tenant.history_cleared", "tenant.removed"} <= events.keys()  # earlier lines stay
    cleared, removed = events["tenant.history_cleared"], events["tenant.removed"]
    assert cleared.details == {} and cleared.actor_email == "root@example.com"  # their details blanked by Remove
    assert removed.details["name"] == "Test Corp" and removed.details["id"] == org_id
    assert removed.details["erased"]["users"] == 1 and removed.details["erased"]["calls"] == 0
    assert removed.actor_email == "root@example.com"
    # Their own lines stay too, with their email; the account they point at is gone (actor_id clears itself).
    assert events["auth.login"].actor_email == "staff-a@example.com" and events["auth.login"].actor_id is None
    for event in (cleared, removed):
        written = json.dumps(event.details)
        assert not any(words in written for words in CALL_CONTENT), written


def test_remove_blanks_the_details_of_the_organisations_earlier_audit_lines(super_admin_client, db, two_orgs,
                                                                           super_admin):
    org, made, other, theirs = two_orgs
    org_id, other_id = org.id, other.id
    audit_service.record(db, "user.updated", actor=made["staff"], tenant_id=org_id, target_type="user",
                         target_id=made["staff"].id, details={"email": "staff-a@example.com",
                                                               "changes": {"phone": ["+971501111111", None]}})
    audit_service.record(db, "auth.login_failed", tenant_id=org_id, subject="staff-a@example.com",
                         details={"reason": "bad_password"}, outcome="failure")
    audit_service.record(db, "user.updated", actor=theirs["staff"], tenant_id=other_id, target_type="user",
                         target_id=theirs["staff"].id, details={"email": "staff-b@example.com"})
    audit_service.record(db, "backup.failed", actor=super_admin, tenant_id=None, details={"detail": "disk full"})
    db.commit()

    def lines(tenant_id):
        db.expire_all()
        query = select(AuditEvent).where(AuditEvent.tenant_id.is_(None) if tenant_id is None
                                         else AuditEvent.tenant_id == tenant_id)
        return {e.id: e for e in db.scalars(query.order_by(AuditEvent.id))}

    def kept(event):  # what a blanked line still says: what happened, who did it, when, and to what
        return (event.action, event.outcome, event.actor_email, event.created_at, event.target_type, event.target_id,
                event.subject)

    earlier = {i: kept(e) for i, e in lines(org_id).items()}
    others_before = {i: (kept(e), e.details) for i, e in lines(other_id).items()}
    platform_before = {i: (kept(e), e.details) for i, e in lines(None).items()}
    assert len(earlier) >= 3 and sum(bool(e.details) for e in lines(org_id).values()) >= 2
    _switch_off(db, org)

    assert _remove(super_admin_client, org_id).status_code == 204

    after = lines(org_id)
    removal = [e for e in after.values() if e.action == "tenant.removed"]
    assert [e.id for e in removal] == [max(after)]  # the removal's own line, written last ...
    assert removal[0].details["name"] == "Test Corp" and removal[0].details["id"] == org_id  # ... keeps its details
    assert removal[0].details["erased"]["users"] == 1
    blanked = {i: e for i, e in after.items() if i != removal[0].id}
    assert blanked.keys() == earlier.keys()
    assert all(e.details == {} for e in blanked.values())  # nothing they said is left ...
    assert {i: kept(e) for i, e in blanked.items()} == earlier  # ... but what, who, when and to what are
    assert {i: (kept(e), e.details) for i, e in lines(other_id).items()} == others_before  # others untouched
    assert {i: (kept(e), e.details) for i, e in lines(None).items() if i in platform_before} == platform_before


def test_late_ingest_after_removal_is_refused_cleanly(client, super_admin_client, db, tenant):
    tenant_id = tenant.id
    _switch_off(db, tenant)
    assert _remove(super_admin_client, tenant_id).status_code == 204
    db.expire_all()
    assert db.get(Tenant, tenant_id) is None

    payload = {"call_uuid": str(uuid.uuid4()), "caller_id": "+15550001234", "disposition": "completed",
               "duration_seconds": 60, "started_at": "2026-10-23T10:00:00", "transcripts": []}
    resp = client.post(f"/internal/calls/ingest?tenant_id={tenant_id}", json=payload, headers=SECRET)

    assert resp.status_code == 404 and resp.json()["detail"] == "Tenant not found or inactive"
    assert client.get(f"/internal/config/{tenant_id}", headers=SECRET).status_code == 404
    assert db.scalar(select(func.count()).select_from(CallLog)) == 0


def test_erase_routes_are_rate_limited(super_admin_client, tenant):
    for _ in range(10):
        assert _clear(super_admin_client, tenant.id, "wrong").status_code == 422
    assert _clear(super_admin_client, tenant.id, "wrong").status_code == 429


# ------------------------------------------------------------------ a removed organisation's ids are never reused


def test_a_new_organisation_never_gets_a_removed_organisations_id(super_admin_client, db, two_orgs, app):
    """Its audit trail, phone routes (TENANT_ID) and late call records still carry the id: a new organisation that
    took it over would inherit them."""
    _org, _made, other, _ = two_orgs  # "other" has the highest id
    removed_id = other.id
    _switch_off(db, other)
    assert _remove(super_admin_client, removed_id, "Other Ltd").status_code == 204

    resp = super_admin_client.post("/api/tenants", headers=H, json={
        "name": "New Corp", "subdomain": "newcorp", "pbx_host": "10.0.0.5", "ami_username": "admin",
        "ami_password": "pbx-pass", "ai_persona_prompt": "You are New Corp's receptionist.",
        "ai_fallback_extension": "0", "department_extensions": {}})

    assert resp.status_code == 201
    new_id = resp.json()["id"]
    assert new_id > removed_id
    newcomer = make_user(db, "admin@newcorp.example", UserRole.admin, db.get(Tenant, new_id))
    trail = authenticate(TestClient(app), newcomer).get("/api/audit-events").json()["items"]
    assert all(e["details"].get("name") != "Other Ltd" for e in trail)


def test_a_new_user_given_a_removed_users_id_sees_none_of_their_activity(super_admin_client, db, tenant, super_admin):
    staff = make_user(db, "staff@test.com", UserRole.admin, tenant)  # the highest user id
    audit_service.record(db, "user.password_reset", tenant_id=tenant.id, actor=super_admin, target_type="user",
                         target_id=staff.id)
    db.commit()
    old_id = staff.id
    _switch_off(db, tenant)
    assert _remove(super_admin_client, tenant.id).status_code == 204
    db.expire_all()

    newcomer = make_user(db, "someone.else@example.com", UserRole.super_admin)

    assert newcomer.id == old_id  # SQLite hands out the highest id again once its row is gone
    assert activity.feed(db, newcomer) == []


def test_clear_history_removes_a_starts_with_caller_template_and_audits_the_count(super_admin_client, db, tenant, owner):
    from tests.report_helpers import make_template
    prefix = make_template(db, owner, tenant, filters={"caller_number": "+971501", "caller_match": "starts_with"})
    prefix_id = prefix.id
    private = make_template(db, owner, tenant, name="No caller", filters={})
    private_id = private.id
    resp = _clear(super_admin_client, tenant.id)
    assert resp.status_code == 200 and resp.json()["erased"]["report_templates"] == 1
    db.expire_all()
    assert db.get(ReportTemplate, prefix_id) is None and db.get(ReportTemplate, private_id) is not None
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.history_cleared")).one()
    assert line.details["erased"]["report_templates"] == 1


def test_removing_an_organisation_blanks_its_delivery_lines(super_admin_client, db, two_orgs):
    org, *_ = two_orgs
    org_id = org.id
    audit_service.record(db, "call_logs.email_sent", tenant_id=org_id, target_type="call_log", target_id="1",
                         details={"kind": "summary", "to": "front-desk@acme.example.com", "parts": ["summary"],
                                  "result": "sent"})
    db.commit()
    _switch_off(db, org)

    assert _remove(super_admin_client, org_id).status_code == 204

    db.expire_all()
    line = db.scalars(select(AuditEvent).where(AuditEvent.action == "call_logs.email_sent",
                                               AuditEvent.tenant_id == org_id)).one()
    assert line.details == {} and line.target_id == "1"
