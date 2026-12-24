import functools
import shutil

import anyio.from_thread
from cryptography.fernet import InvalidToken
from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    Request,
    Response,
    status,
)
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope, platform_operator
from backend.middleware.rate_limit import limiter
from backend.models import Tenant, User
from backend.permissions import TENANT_FIELD_CAPS, Cap
from backend.schemas.member import MemberInvite
from backend.schemas.tenant import (
    StaffEntry,

    AiNoticeOut,
    AiNoticePreview,
    ConfirmName,
    DepartmentOptions,
    HistoryCleared,
    NotesToSort,
    PbxTestRequest,
    RecognitionTest,
    RecognitionTestOut,
    ReturnCallStatusOut,
    TenantCreate,
    TenantOut,
    TenantUpdate,
    department_options_problem,
    share_mode,
    staff_directory_problem,
    staff_notes_problem,
)
from backend.services import (
    ai_models,
    ai_notice,
    ami_events,
    asterisk_config,
    audit_service,
    call_recording,
    memberships,
    org_erasure,
    platform_defaults,
    return_call_listener,
    setup_checklist,
    signin_page,
    staff_pins,
    transfer_audio,
    transfer_notes,
    waiting_audio,
)
from backend.services.ami_service import check_ami
from backend.services.crypto import decrypt_secret, encrypt_value
from backend.services.errors import field_error
from backend.services.reports import schedules, templates
from backend.services.scope import ORG_NOT_FOUND, OrgScope, resolve_scope
from backend.services.voice_service import pcm_to_wav
from telephony.staff_calls import Rules, match

PBX_TEST_LIMIT = "10/minute"
# Listening to the AI notice can cost a Gemini recording; per person, so one admin's clicking holds up nobody else.
NOTICE_PREVIEW_LIMIT = "10/minute"
# Clearing an organisation's history or removing it: as the other admin actions that act at once (connection tests,
# test alerts), per address. A mistyped name counts too.
ERASE_LIMIT = "10/minute"
WRONG_NAME = "Type the organisation's name exactly to confirm."
STILL_ON = "Switch the organisation off first."
STAFF_TRANSCRIPTS_NEED_TRANSCRIPTS = "You can't read transcripts, so you can't let them be sent to the staff directory"
# Audit details: passwords are noted as changed (never their values); long texts as edited (not copied).
CREDENTIAL_FIELDS = ("ami_password", "sip_password")
LONG_TEXT_FIELDS = ("ai_persona_prompt", "staff_directory")  # staff_directory: names stay out of the audit
# Phone wiring on Keevah's Asterisk: no two organisations may share a trunk or a route.
RETURN_CALL_CREDENTIAL_FIELDS = ("pbx_host", "pbx_port", "ami_username")  # a change here restarts a stopped link
STORED_PASSWORD_UNREADABLE = "The stored manager password could not be read. Enter it again."
WIRING_FIELDS = {"asterisk_trunk": "trunk", "asterisk_context": "route"}


OPERATOR_ONLY_FIELDS = "Only a super-admin can change name, subdomain, status, server status or phone wiring"


def _secret_differs(stored_enc: str, given: str) -> bool:
    """Whether a password in a save is not the one already stored (one that can't be read counts as different)."""
    try:
        return decrypt_secret(stored_enc) != given
    except InvalidToken:
        return True


def _audit(db: Session, action: str, who: OrgScope | User, tenant: Tenant, request: Request, *,
           outcome: str = "success", details: dict | None = None) -> None:
    """A line in the organisation's log. `who` is the scope of an organisation route, or the operator on a
    platform route."""
    actor, role = (who.user, who.actor_role) if isinstance(who, OrgScope) else (who, "super_admin")
    audit_service.record(db, action, tenant_id=tenant.id, actor=actor, actor_role=role, request=request,
                         outcome=outcome, target_type="tenant", target_id=tenant.id, details=details)

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


def _platform_tenant(db: Session, tenant_id: int) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, ORG_NOT_FOUND)
    return tenant


def _text(value: object) -> object:
    """Text compared as saved: trimmed, and blank the same as none."""
    if isinstance(value, str):
        return value.strip() or None
    return value


def _hours(value: dict | None) -> dict:
    """Opening hours in one spelling: days in any order, each day's periods sorted, a closed day the same as one
    left out, and none the same as no days."""
    return {day: sorted(list(p) for p in periods) for day, periods in (value or {}).items() if periods}


def _options(value: dict | None) -> dict:
    """Department options with their defaults filled in, as the schema fills them for what's sent. A department's
    notes address from before #74 isn't one of them (the API never writes it): left out of the comparison."""
    out = {}
    for name, option in (value or {}).items():
        option = transfer_notes.without_legacy(dict(option))
        try:
            out[name] = DepartmentOptions.model_validate(option).model_dump()
        except ValueError:
            out[name] = option  # stored before a rule tightened: compared as it is
    return out


def _address(value: object) -> object:
    """An email address as saved: trimmed, with its domain in lower case (the part before the @ keeps its case)."""
    value = _text(value)
    if isinstance(value, str) and "@" in value:
        local, _, domain = value.rpartition("@")
        return f"{local}@{domain.lower()}"
    return value


def _people(value: list | None) -> list:
    """Staff as saved: text trimmed, an email with its domain lower-cased, and a missing email the same as none."""
    return [{"email": None, "send_notes": "never",
             **{k: _address(v) if k == "email" else _text(v) for k, v in dict(person).items()}}
            for person in value or []]


def _once(value: list | None) -> list | None:
    """A list without repeats, in the order first given."""
    return None if value is None else list(dict.fromkeys(value))


_NORMALISE = {"call_recording_excluded_departments": _once, "opening_hours": _hours, "department_options": _options, "staff_directory": _people,
              "ai_notice_template": ai_notice.normalise, "waiting_audio": waiting_audio.normalise,
              # As the organisation reads it: a stored value the API never writes reads "off", so "off" sent back
              # as shown is no change. null stays null, and is refused.
              "staff_share_mode": lambda v: None if v is None else share_mode(v)}


def changed_fields(tenant: Tenant, changes: dict) -> set[str]:
    """The fields this request would actually change. The form sends every field, and some come back spelt
    differently from how they were saved (blank or null, untrimmed text, opening-hours days in another order,
    department options without their defaults): those aren't changes, so they need no capability. A password
    counts whenever one is given."""
    changed = set()
    for field, value in changes.items():
        if field in CREDENTIAL_FIELDS:
            if value:
                changed.add(field)
            continue
        normalise = _NORMALISE.get(field, _text)
        if normalise(value) != normalise(getattr(tenant, field, None)):
            changed.add(field)
    return changed


ONLY_FULL_ACCESS_DOMAINS = "Only an Owner or Admin can change the allowed email domains."


def _check_fields(scope: OrgScope, tenant: Tenant, changes: dict) -> None:
    """Each changed field needs its capability (TENANT_FIELD_CAPS). Operators-only fields say so; a field missing
    from the map is refused (fail closed)."""
    for field in sorted(changed_fields(tenant, changes)):
        if field not in TENANT_FIELD_CAPS:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient permissions")
        cap = TENANT_FIELD_CAPS[field]
        if cap is None:
            if not scope.is_operator:
                raise HTTPException(status.HTTP_403_FORBIDDEN, OPERATOR_ONLY_FIELDS)
        else:
            allowed = cap if isinstance(cap, tuple) else (cap,)  # a tuple: any one of them
            if not any(scope.can(c) for c in allowed):
                scope.require(allowed[0])
        if field == "report_attachment_domains" and not (scope.is_operator or scope.role.full_access):
            raise HTTPException(status.HTTP_403_FORBIDDEN, ONLY_FULL_ACCESS_DOMAINS)


def tenant_out(db: Session, tenant: Tenant, owned: set[int] | None = None, pins: bool = True) -> TenantOut:
    """The organisation as the API shows it, with needs_owner: no active Owner. `owned`: the organisations that
    have one, when the caller already looked them up. pins: show who has a dial-out PIN."""
    has_owner = tenant.id in owned if owned is not None else memberships.active_owner_count(db, tenant.id) > 0
    return TenantOut.model_validate(tenant).model_copy(
        update={"needs_owner": not has_owner, "has_sip_password": bool(tenant.sip_password_enc),
                "staff_with_pin": staff_pins.names_with_pin(db, tenant.id) if pins else [],
                "notes_to_sort": [NotesToSort(**row) for row in transfer_notes.unsorted(tenant)]})


def tenant_view(db: Session, scope: OrgScope) -> TenantOut:
    """The organisation for this caller. Someone with settings.view sees all of it. Without it, they see who on the
    staff list a call can be emailed to (the Staff page shows it to everyone who can open the page), and someone with
    settings.staff the staff list and the department names it needs; nothing else: an allowlist, so a field added to
    TenantOut later stays hidden from them until it is added here. Every other field is blank or its default (the
    dashboard only sends back the fields a person may change, so blanks are never written)."""
    tenant = scope.tenant
    pins = scope.can(Cap.DIAL_OUT_MANAGE)
    if scope.can(Cap.SETTINGS_VIEW):
        return tenant_out(db, tenant, pins=pins)
    staff = scope.can(Cap.SETTINGS_STAFF)  # else settings.sharing alone: the setting, not the list
    return TenantOut(
        id=tenant.id, name=tenant.name, is_active=tenant.is_active, created_at=tenant.created_at,
        subdomain="", pbx_host="", pbx_port=0, ami_username="", ai_persona_prompt="", ai_fallback_extension="",
        department_extensions=dict(tenant.department_extensions or {}) if staff else {},
        staff_directory=[StaffEntry(**person) for person in tenant.staff_directory or []] if staff else [],
        staff_share_mode=tenant.staff_share_mode, staff_transcripts=tenant.staff_transcripts)


@router.get("", response_model=list[TenantOut])
def list_tenants(db: Session = Depends(get_db), _user: User = Depends(platform_operator)):
    owned = memberships.tenants_with_an_active_owner(db)
    return [tenant_out(db, t, owned) for t in db.scalars(select(Tenant).order_by(Tenant.name))]


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    body: TenantCreate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """A new organisation, with its first Owner invited (or added) when `owner` is given: one transaction, so an
    owner that can't be added leaves no organisation behind."""
    fields = body.model_dump(exclude={"ami_password", "owner"})
    if fields["appointments_enabled"] is None:
        fields["appointments_enabled"] = platform_defaults.get(db).appointments_enabled
    tenant = Tenant(**fields,
                    ami_password_enc=encrypt_value(body.ami_password),
                    id=org_erasure.next_tenant_id(db))  # never a removed organisation's id
    db.add(tenant)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Subdomain already in use") from None
    _audit(db, "tenant.created", user, tenant, request, details={"name": tenant.name, "subdomain": tenant.subdomain})
    if body.owner is not None:
        first = MemberInvite(email=body.owner.email, full_name=body.owner.full_name, role="owner",
                             invite=body.owner.invite, password=body.owner.password)
        try:
            memberships.add_member(db, resolve_scope(db, user, tenant.id), background, first, request)  # commits
        except HTTPException:
            db.rollback()
            raise
    db.commit()
    db.refresh(tenant)
    _record_notice(db, tenant, background)
    return tenant_out(db, tenant)


# Who reads and saves the organisation: settings.view, or a page of it without the rest (tenant_view). Each changed
# field still needs its own capability (TENANT_FIELD_CAPS).
TENANT_READERS = (Cap.SETTINGS_VIEW, Cap.SETTINGS_STAFF, Cap.SETTINGS_SHARING)


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(
    db: Session = Depends(get_db),
    scope: OrgScope = Depends(org_scope(any_of=TENANT_READERS)),
):
    return tenant_view(db, scope)


NULLABLE_FIELDS = {"notification_email", "receptionist_name", "opening_hours", "retention_days", "activity_view_days", "ai_notice_template",
                   "sip_extension", "staff_extension_length", "waiting_audio", "call_recording_keep_days",
                   *WIRING_FIELDS}
RECORDING_FIELDS = ("call_recording_enabled", "call_recording_keep_days", "call_recording_excluded_departments",
                    "call_recording_in_backups")
UNKNOWN_RECORDING_DEPARTMENT = "Choose departments this organisation has."


def _record_notice(db: Session, tenant: Tenant, background: BackgroundTasks) -> None:
    """Record the organisation's AI notice after the response when what it sounds like has changed (its key, made
    from the wording, receptionist name, organisation name, voice and live model, has no recording yet)."""
    if not tenant.is_active or not tenant.ai_notice_enabled:
        return
    notice = ai_notice.for_tenant(tenant, ai_models.get_models(db).live_model)
    if not ai_notice.audio_ready(notice.key):
        background.add_task(ai_notice.ensure_audio, notice.text, notice.voice, notice.model)


def _record_waiting_messages(db: Session, tenant: Tenant, background: BackgroundTasks) -> None:
    """Record the typed waiting messages not yet recorded in the receptionist's current voice, after the response."""
    if not tenant.is_active or not tenant.waiting_audio:
        return
    missing = [n for n in waiting_audio.spoken(tenant, ai_models.get_models(db).live_model)
               if not ai_notice.audio_ready(n.key)]
    if missing:
        background.add_task(transfer_audio.record_then_write, missing, db.get_bind())


def _wiring_clash(db: Session, tenant_id: int, changes: dict) -> str | None:
    """Why these wiring names can't be saved: another organisation already uses one."""
    for field, word in WIRING_FIELDS.items():
        value = changes.get(field)
        if value and db.scalar(select(Tenant.id).where(getattr(Tenant, field) == value, Tenant.id != tenant_id)):
            return f"Another organisation already uses this {word}."
    return None


@router.put("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    body: TenantUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(any_of=TENANT_READERS)),
):
    """Saves what changed. Each changed field needs its capability (a Manager may save the whole form with only
    departments or hours changed); values sent as they already are change nothing and need none."""
    tenant = scope.tenant
    changes = body.model_dump(exclude_unset=True)
    stop_notes = changes.pop("stop_department_notes", None) or []  # not a column: unsorted addresses to stop (#74)
    if stop_notes:
        scope.require(Cap.SETTINGS_DEPARTMENTS)
    if "ai_notice_template" in changes:
        changes["ai_notice_template"] = ai_notice.normalise(changes["ai_notice_template"])  # empty: the default
    if "waiting_audio" in changes:
        changes["waiting_audio"] = waiting_audio.normalise(changes["waiting_audio"])  # nothing chosen: the hold tone
    _check_fields(scope, tenant, changes)
    changed_now = changed_fields(tenant, changes)
    changes = {f: v for f, v in changes.items() if f in changed_now}  # the rest is already saved as sent
    # A staff list on its own touches no call, notice or phone wiring: no recordings, no Asterisk rewrite. Nor does
    # who on it a call can be emailed to.
    if changes.get("staff_transcripts") is True and not scope.can(Cap.CALLS_TRANSCRIPTS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, STAFF_TRANSCRIPTS_NEED_TRANSCRIPTS)
    side_effects = bool(set(changes) - {"staff_directory", "staff_share_mode", "staff_transcripts",
                                        "wait_amber_seconds", "wait_red_seconds"})
    if "wait_amber_seconds" in changes or "wait_red_seconds" in changes:
        amber = changes.get("wait_amber_seconds", tenant.wait_amber_seconds)
        red = changes.get("wait_red_seconds", tenant.wait_red_seconds)
        if amber is None or red is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The waiting times need a number of seconds.")
        if red <= amber:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The red time must be longer than the amber time.")
    if clash := _wiring_clash(db, tenant.id, changes):
        raise HTTPException(status.HTTP_409_CONFLICT, clash)
    if changes.get("call_recording_excluded_departments") is not None:
        changes["call_recording_excluded_departments"] = _once(changes["call_recording_excluded_departments"])
    if changes.get("department_extensions") is not None:
        # A department that is left out of recording must not lose that by being renamed or removed.
        still_excluded = changes.get("call_recording_excluded_departments", tenant.call_recording_excluded_departments)
        if lost := [n for n in still_excluded or [] if n in (tenant.department_extensions or {})
                    and n not in changes["department_extensions"]]:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                                f"Take '{lost[0]}' off the call recording exclusions before renaming or removing it.")
    if changes.get("department_options") is not None:
        changes["department_options"] = transfer_notes.keep_legacy(
            {name: dict(option) for name, option in changes["department_options"].items()}, tenant.department_options)
        if problem := department_options_problem(
                changes["department_options"], changes.get("department_extensions", tenant.department_extensions) or {},
                changes.get("ai_fallback_extension", tenant.ai_fallback_extension)):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    if "department_extensions" in changes and changes["department_extensions"] is not None:
        # Renamed or deleted departments take their options with them, so a name coming back starts fresh.
        kept = changes.get("department_options", tenant.department_options) or {}
        changes["department_options"] = {n: o for n, o in kept.items() if n in changes["department_extensions"]}
        # And their own waiting audio.
        waiting = changes.get("waiting_audio", tenant.waiting_audio)
        if (pruned := waiting_audio.without_departments(waiting, changes["department_extensions"])) != waiting:
            changes["waiting_audio"] = pruned
        if (after_dept := changes.get("after_hours_press_zero_department", tenant.after_hours_press_zero_department)):
            if after_dept not in changes["department_extensions"]:
                changes["after_hours_press_zero_department"] = None
    elif (after_dept := changes.get("after_hours_press_zero_department")):
        depts = changes.get("department_extensions", tenant.department_extensions) or {}
        if after_dept not in depts:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"There's no department called {after_dept}.")
    if changes.get("staff_directory") is not None:
        changes["staff_directory"] = [dict(person) for person in changes["staff_directory"]]
        if problem := staff_directory_problem(
                changes["staff_directory"], changes.get("department_extensions", tenant.department_extensions) or {}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    elif changes.get("department_extensions") is not None:
        # A deleted department leaves its people without one.
        changes["staff_directory"] = [
            {**person, "department": person["department"] if person["department"] in changes["department_extensions"]
             else None} for person in tenant.staff_directory or []]
    if "staff_directory" in changes or "department_options" in changes:
        if problem := staff_notes_problem(changes.get("staff_directory", tenant.staff_directory) or [],
                                          changes.get("department_options", tenant.department_options) or {}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    notes_before = {transfer_notes.person_key(p.get("name")): transfer_notes.mode(p.get("send_notes"))
                    for p in tenant.staff_directory or [] if isinstance(p, dict)}
    password_changed = changes.get("ami_password") is not None and _secret_differs(
        tenant.ami_password_enc, changes["ami_password"])
    if changes.get("ami_password") is not None and not password_changed:
        changes.pop("ami_password")  # the same password: a fresh token would restart a connected link for nothing
    credentials_updated = [f for f in CREDENTIAL_FIELDS if changes.get(f) is not None]
    before = {f: getattr(tenant, f) for f in changes if f not in CREDENTIAL_FIELDS and hasattr(tenant, f)}
    credentials_changed = password_changed or any(f in changes for f in RETURN_CALL_CREDENTIAL_FIELDS)
    if "ami_password" in changes:
        tenant.ami_password_enc = encrypt_value(changes.pop("ami_password"))
    if "sip_password" in changes:
        sip_password = changes.pop("sip_password")
        if sip_password is not None:
            tenant.sip_password_enc = encrypt_value(sip_password)

    for field, value in changes.items():
        if value is None and field not in NULLABLE_FIELDS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} cannot be null")
        setattr(tenant, field, value)
    # Call notes (#74): an unsorted department address now on someone's staff entry moves to them; one an admin stops
    # goes. Each person's Send notes change is audited on its own, with their name, as the PIN changes are.
    moved = transfer_notes.adopt(tenant) if {"staff_directory", "department_options"} & set(changes) else []
    stopped = transfer_notes.stop(tenant, stop_notes)
    notes_after = [p for p in tenant.staff_directory or [] if isinstance(p, dict)]
    moved_from = {m["person"]: m["department"] for m in moved}
    for person in notes_after:
        was = notes_before.get(transfer_notes.person_key(person.get("name")), "never")
        if (now := transfer_notes.mode(person.get("send_notes"))) != was:
            details = {"person": person["name"], "from": was, "to": now}
            if person["name"] in moved_from:
                details["note"] = f"moved from the {moved_from[person['name']]} department"
            _audit(db, "staff.send_notes_changed", scope, tenant, request, details=details)
    for department in stopped:
        _audit(db, "department.notes_stopped", scope, tenant, request, details={"department": department})
    # Keevah writes Asterisk's configuration itself, so the trunk and route names are its own to choose: the first
    # time the AI's extension is set, the subdomain's names are used unless another organisation already has them.
    if (asterisk_config.enabled() and changes.get("sip_extension")
            and not (tenant.asterisk_trunk or tenant.asterisk_context)):
        suggested = {"asterisk_trunk": f"{tenant.subdomain}-pbx", "asterisk_context": f"from-{tenant.subdomain}"}
        if all(len(name) <= 64 for name in suggested.values()) and not _wiring_clash(db, tenant.id, suggested):
            for field, name in suggested.items():
                before.setdefault(field, getattr(tenant, field))
                setattr(tenant, field, name)
    if asterisk_config.enabled() and (clash := asterisk_config.host_clash(db, tenant)):
        raise HTTPException(status.HTTP_409_CONFLICT, clash)
    # Checked with this request's other changes applied (a new organisation name counts towards its length). Nothing
    # is saved when it fails: the session is never committed.
    if changes.get("ai_notice_template") and (problem := ai_notice.validate(tenant.ai_notice_template, tenant)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    if changes.get("waiting_audio") and (problem := waiting_audio.problem(db, tenant, tenant.waiting_audio)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    if changes.get("call_recording_excluded_departments") and (
            set(tenant.call_recording_excluded_departments) - set(tenant.department_extensions or {})):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, UNKNOWN_RECORDING_DEPARTMENT)
    # Recording is never on without the caller being told: judged on every save while it is on, on the state after
    # this update, so one request may turn recording off and reword the notice, or turn it on with its new wording.
    # Clearing the receptionist name a wording needs, or a rename that makes it too long, makes callers hear the
    # standard notice, which says only "transcribed": refused too. Switching it on is judged just below.
    if (tenant.call_recording_enabled and changes.get("call_recording_enabled") is not True
            and not ai_notice.tells_recorded(tenant)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT,
                            call_recording.KEEP_NOTICE if {"ai_notice_template", "ai_notice_enabled"} & set(changes)
                            else call_recording.KEEP_NOTICE_DEFAULT)
    if changes.get("call_recording_enabled") is True and (
            problem := call_recording.problem(tenant, shutil.which("ffmpeg") is not None)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    # Switching return calls on signs in once first, so a wrong password shows here and not as a silent stop. The
    # check is async: this route runs in a worker thread, so it is handed to the event loop.
    switched_on = changes.get("return_calls_enabled") is True and before.get("return_calls_enabled") is False
    if switched_on:
        try:
            secret = decrypt_secret(tenant.ami_password_enc)
        except InvalidToken:
            raise field_error("return_calls_enabled", STORED_PASSWORD_UNREADABLE, status.HTTP_422_UNPROCESSABLE_CONTENT) from None
        ok, message = anyio.from_thread.run(functools.partial(
            ami_events.check_cdr_login, tenant.pbx_host, tenant.pbx_port, tenant.ami_username, secret))
        if not ok:
            raise field_error("return_calls_enabled", message, status.HTTP_422_UNPROCESSABLE_CONTENT)
    if credentials_changed or switched_on:
        return_call_listener.clear_stop(db, tenant.id)  # a new password or address deserves one fresh try

    # Someone renamed or removed takes their dial-out PIN with them: a PIN belongs to a person, not a name.
    if "staff_directory" in changes:
        for name in staff_pins.prune(db, tenant):
            _audit(db, "staff.pin_removed", scope, tenant, request, details={"person": name, "why": "left the staff list"})
    if changes.get("department_extensions") is not None:
        dropped = set(before.get("department_extensions") or {}) - set(changes["department_extensions"])
        if n := templates.prune_department_shares(db, tenant.id, set(changes["department_extensions"])):
            _audit(db, "reports.template_shares_removed", scope, tenant, request,
                   details={"departments": sorted(dropped), "shares": n})
    changed = {f: old for f, old in before.items() if getattr(tenant, f) != old}
    if "time_zone" in changed:
        schedules.replan_tenant(db, tenant, utcnow())
    transcript_changed = "email_include_transcript" in changed
    changed.pop("email_include_transcript", None)  # audited on its own below
    domains_changed = "report_attachment_domains" in changed
    domains_before = changed.pop("report_attachment_domains", None)  # audited on its own below, as domain names only
    branding_changed = "branding_allowed" in changed
    changed.pop("branding_allowed", None)  # audited on its own below
    notice_changed = "ai_notice_template" in changed
    notice_before = changed.pop("ai_notice_template", None)  # and this
    waiting_changed = "waiting_audio" in changed
    waiting_before = changed.pop("waiting_audio", None)  # and this, as what was chosen
    share_mode_changed = "staff_share_mode" in changed
    share_mode_before = changed.pop("staff_share_mode", None)  # and who calls can be emailed to
    staff_transcripts_changed = changed.pop("staff_transcripts", None) is not None  # and whether with the transcript
    recording_changed = sorted(f for f in RECORDING_FIELDS if f in changed)  # audited on its own: names, not values
    for f in recording_changed:
        changed.pop(f)
    wiring = {f: [changed.pop(f), getattr(tenant, f)] for f in (*WIRING_FIELDS, "sip_extension") if f in changed}
    details: dict = {}
    if plain := {f: [old, getattr(tenant, f)] for f, old in changed.items() if f not in LONG_TEXT_FIELDS}:
        details["changes"] = plain
    if edited := [f for f in changed if f in LONG_TEXT_FIELDS]:
        details["edited"] = edited
    if credentials_updated:
        details["credentials_updated"] = credentials_updated
    if transcript_changed:
        _audit(db, "tenant.email_transcript_changed", scope, tenant, request,
               details={"include": tenant.email_include_transcript})
    if domains_changed:
        _audit(db, "tenant.report_attachment_domains_changed", scope, tenant, request,
               details={"before": list(domains_before or []), "after": list(tenant.report_attachment_domains)})
    if branding_changed:
        _audit(db, "tenant.branding_allowed", scope, tenant, request,
               details={"changes": {"branding_allowed": [not tenant.branding_allowed, tenant.branding_allowed]}})
    if wiring:
        _audit(db, "tenant.wiring_changed", scope, tenant, request, details={"changes": wiring})
    if notice_changed:
        _audit(db, "tenant.ai_notice_changed", scope, tenant, request,
               details={"before": notice_before, "after": tenant.ai_notice_template})
    if waiting_changed:
        _audit(db, "tenant.waiting_audio_changed", scope, tenant, request,
               details={"before": waiting_audio.summary(waiting_before),
                        "after": waiting_audio.summary(tenant.waiting_audio)})
    if recording_changed:
        _audit(db, "recording.settings_changed", scope, tenant, request, details={"fields": recording_changed})
    if share_mode_changed:
        _audit(db, "tenant.staff_share_mode_changed", scope, tenant, request,
               details={"field": "staff_share_mode", "from": share_mode_before, "to": tenant.staff_share_mode})
    if staff_transcripts_changed:
        _audit(db, "tenant.staff_transcripts_changed", scope, tenant, request,
               details={"include": tenant.staff_transcripts})
    if details:
        _audit(db, "tenant.updated", scope, tenant, request, details=details)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # e.g. two organisations given the same trunk at the same moment
        raise HTTPException(status.HTTP_409_CONFLICT,
                            _wiring_clash(db, tenant.id, changes) or "Subdomain already in use") from None
    signin_page.forget()  # after the commit: a renamed, switched-off or unallowed organisation's page changes at once
    db.refresh(tenant)
    if side_effects:
        _record_notice(db, tenant, background)
        _record_waiting_messages(db, tenant, background)
        asterisk_config.sync(db)  # its trunk and route follow the PBX address, wiring, fallback and on/off
    return tenant_view(db, scope)


@router.get("/{tenant_id}/ai-notice", response_model=AiNoticeOut)
def get_ai_notice(db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_VIEW))):
    """Whether the notice is on, what callers hear first, whether it is the default wording, and whether its
    recording is ready."""
    tenant = scope.tenant
    notice = ai_notice.for_tenant(tenant, ai_models.get_models(db).live_model)
    return AiNoticeOut(enabled=tenant.ai_notice_enabled, text=notice.text,
                       is_default=ai_notice.normalise(tenant.ai_notice_template) is None,
                       audio_ready=ai_notice.audio_ready(notice.key), problem=ai_notice.problem(tenant))




@router.post("/{tenant_id}/ai-notice/preview")
@limiter.limit(NOTICE_PREVIEW_LIMIT, key_func=lambda request: f"user:{getattr(request.state, 'user_id', 'anonymous')}")
async def preview_ai_notice(
    request: Request, body: AiNoticePreview | None = None,
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_AI_NOTICE)),
):
    """The notice spoken as callers would hear it with this wording (null or "": the default). Nothing is saved;
    the wording is checked first, with the same plain messages as saving it. Only the saved wording's or the
    default's recording is kept for calls; a draft is spoken for this request alone."""
    tenant = scope.tenant
    template = ai_notice.normalise(body.template if body else None)
    if template is not None and (problem := ai_notice.validate(template, tenant)):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    model = ai_models.get_models(db).live_model
    notice = ai_notice.draft(tenant, template, model)
    playable = {ai_notice.for_tenant(tenant, model).key, ai_notice.draft(tenant, None, model).key}
    db.close()  # give the pooled connection back: the recording can take seconds
    pcm = await ai_notice.listen(notice, keep=notice.key in playable)
    if not pcm:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The notice can't be played right now. Try again in a moment.")
    return Response(content=pcm_to_wav(pcm, 24000), media_type="audio/wav",
                    headers={"Cache-Control": "private, no-store",
                             "Content-Disposition": 'inline; filename="ai-notice.wav"'})


@router.post("/{tenant_id}/staff-recognition/test", response_model=RecognitionTestOut)
def test_staff_recognition(
    body: RecognitionTest,
    scope: OrgScope = Depends(org_scope(Cap.SETTINGS_VIEW, Cap.SETTINGS_DEPARTMENTS)),
):
    """Who a call from this caller ID would be greeted as, by the telephony service's own match. Only the greeting:
    dialling out always needs the person's PIN. Nothing is saved or audited."""
    tenant, sent = scope.tenant, body.model_fields_set
    staff = [p.model_dump() for p in body.staff_directory] if body.staff_directory is not None \
        else list(tenant.staff_directory or [])
    rules = Rules.of({
        "staff_extension_length": body.staff_extension_length if "staff_extension_length" in sent
        else tenant.staff_extension_length,
        "staff_strip_prefixes": body.staff_strip_prefixes if body.staff_strip_prefixes is not None
        else tenant.staff_strip_prefixes,
        "staff_match_caller_name": body.staff_match_caller_name if body.staff_match_caller_name is not None
        else tenant.staff_match_caller_name,
    })
    found = match(staff, body.caller_id, body.caller_name, rules)
    return RecognitionTestOut(status=found.status, names=found.names, rule=found.rule, digits=found.number)


@router.get("/{tenant_id}/setup", response_model=setup_checklist.Setup)
def get_setup(
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETUP_RUN)),
):
    return setup_checklist.build(db, scope.tenant)


@router.post("/{tenant_id}/test-pbx")
@limiter.limit(PBX_TEST_LIMIT)
async def test_pbx_connection(
    request: Request,
    body: PbxTestRequest | None = None,
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION)),
):
    tenant = scope.tenant

    host = body.pbx_host.strip() if (body and body.pbx_host and body.pbx_host.strip()) else tenant.pbx_host
    port = body.pbx_port if (body and body.pbx_port is not None) else tenant.pbx_port
    username = body.ami_username.strip() if (body and body.ami_username and body.ami_username.strip()) else tenant.ami_username

    if body and body.ami_password and body.ami_password.strip():
        secret = body.ami_password.strip()
    else:
        try:
            secret = decrypt_secret(tenant.ami_password_enc)
        except InvalidToken:
            return {"ok": False, "detail": "The stored AMI password could not be decrypted. Enter it again to test."}

    ok, detail = await check_ami(host, port, username, secret)
    _audit(
        db, "tenant.pbx_tested", scope, tenant, request, outcome="success" if ok else "failure",
        details={"detail": detail},
    )
    db.commit()
    return {"ok": ok, "detail": detail}


@router.get("/{tenant_id}/return-calls", response_model=ReturnCallStatusOut)
def get_return_calls(db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION))):
    return return_call_listener.status(db, scope.tenant)


@router.post("/{tenant_id}/return-calls/reconnect", response_model=ReturnCallStatusOut)
@limiter.limit(PBX_TEST_LIMIT)
def reconnect_return_calls(
    request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION)),
):
    """Lets a stopped link try again. The process that runs the timed jobs starts the listener on its next round."""
    tenant = scope.tenant
    return_call_listener.clear_stop(db, tenant.id)
    _audit(db, "return_calls.reconnected", scope, tenant, request)
    db.commit()
    return return_call_listener.status(db, tenant)


@router.post("/{tenant_id}/test-smtp")
@limiter.limit(PBX_TEST_LIMIT)
async def test_smtp_endpoint(
    request: Request,
    db: Session = Depends(get_db), scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION)),
):
    tenant = scope.tenant
    from backend.services.email_service import test_smtp_connection
    ok, detail = await test_smtp_connection(tenant, db)
    _audit(db, "tenant.smtp_tested", scope, tenant, request, outcome="success" if ok else "failure",
           details={"detail": detail})
    db.commit()
    return {"ok": ok, "detail": detail}


@router.delete("/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_tenant(
    tenant_id: int, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    tenant = _platform_tenant(db, tenant_id)
    if tenant.is_active:
        tenant.is_active = False
        _audit(db, "tenant.deactivated", user, tenant, request)
    db.commit()
    signin_page.forget()
    asterisk_config.sync(db)  # a switched-off organisation's trunk and route come out
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _confirmed(body: ConfirmName, tenant: Tenant) -> None:
    """The organisation's exact name, typed to confirm: case counts, spaces around it don't."""
    if body.confirm_name.strip() != tenant.name.strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, WRONG_NAME)


@router.post("/{tenant_id}/clear-history", response_model=HistoryCleared)
@limiter.limit(ERASE_LIMIT)
def clear_history(
    tenant_id: int, body: ConfirmName, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Erase the organisation's calls, transcripts, messages, Couldn't answer questions, usage and test calls, for
    good. Its settings, users, knowledge and incidents stay. On or off."""
    tenant = _platform_tenant(db, tenant_id)
    _confirmed(body, tenant)
    return HistoryCleared(erased=org_erasure.clear_history(db, tenant, user, request=request))


@router.post("/{tenant_id}/remove", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(ERASE_LIMIT)
def remove_tenant(
    tenant_id: int, body: ConfirmName, request: Request,
    db: Session = Depends(get_db), user: User = Depends(platform_operator),
):
    """Erase the organisation and everything about it, for good; only once it is switched off. (DELETE on the
    organisation still means "switch off".)"""
    tenant = _platform_tenant(db, tenant_id)
    if tenant.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, STILL_ON)
    _confirmed(body, tenant)
    try:
        org_erasure.remove(db, tenant, user, request=request)
        signin_page.forget()
    except org_erasure.StillActive:  # switched back on since it was read
        raise HTTPException(status.HTTP_409_CONFLICT, STILL_ON) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
