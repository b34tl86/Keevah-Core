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

from backend.dependencies import ADMIN_ROLES, SUPER_ADMIN_ONLY, get_db, require_role
from backend.middleware.rate_limit import limiter
from backend.models import Tenant, User, UserRole
from backend.schemas.tenant import (
    SUPER_ADMIN_TENANT_FIELDS,
    AiNoticeOut,
    AiNoticePreview,
    ConfirmName,
    HistoryCleared,
    PbxTestRequest,
    TenantCreate,
    TenantOut,
    TenantUpdate,
    department_options_problem,
    staff_directory_problem,
)
from backend.services import (
    ai_models,
    ai_notice,
    asterisk_config,
    audit_service,
    memberships,
    org_erasure,
    setup_checklist,
    staff_pins,
)
from backend.services.ami_service import check_ami
from backend.services.crypto import decrypt_value, encrypt_value
from backend.services.voice_service import pcm_to_wav

PBX_TEST_LIMIT = "10/minute"
# Listening to the AI notice can cost a Gemini recording; per person, so one admin's clicking holds up nobody else.
NOTICE_PREVIEW_LIMIT = "10/minute"
# Clearing an organisation's history or removing it: as the other admin actions that act at once (connection tests,
# test alerts), per address. A mistyped name counts too.
ERASE_LIMIT = "10/minute"
WRONG_NAME = "Type the organisation's name exactly to confirm."
STILL_ON = "Switch the organisation off first."
# Audit details: passwords are noted as changed (never their values); long texts as edited (not copied).
CREDENTIAL_FIELDS = ("ami_password", "sip_password")
LONG_TEXT_FIELDS = ("ai_persona_prompt", "staff_directory")  # staff_directory: names stay out of the audit
# Phone wiring on Keevah's Asterisk: no two organisations may share a trunk or a route.
WIRING_FIELDS = {"asterisk_trunk": "trunk", "asterisk_context": "route"}


def _audit(db: Session, action: str, user: User, tenant: Tenant, request: Request, *, outcome: str = "success",
           details: dict | None = None) -> None:
    audit_service.record(db, action, actor=user, request=request, tenant_id=tenant.id, outcome=outcome,
                         target_type="tenant", target_id=tenant.id, details=details)

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


def get_tenant_in_scope(db: Session, user: User, tenant_id: int) -> Tenant:
    tenant = db.get(Tenant, tenant_id)
    # 404 (not 403) for other tenants so IDs can't be probed.
    if tenant is None or (user.role != UserRole.super_admin and tenant.id != user.tenant_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Tenant not found")
    return tenant


def tenant_out(db: Session, tenant: Tenant, owned: set[int] | None = None) -> TenantOut:
    """The organisation as the API shows it, with needs_owner: no active Owner. `owned`: the organisations that
    have one, when the caller already looked them up."""
    has_owner = tenant.id in owned if owned is not None else memberships.active_owner_count(db, tenant.id) > 0
    return TenantOut.model_validate(tenant).model_copy(
        update={"needs_owner": not has_owner, "has_sip_password": bool(tenant.sip_password_enc),
                "staff_with_pin": staff_pins.names_with_pin(db, tenant.id)})


@router.get("", response_model=list[TenantOut])
def list_tenants(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    owned = memberships.tenants_with_an_active_owner(db)
    return [tenant_out(db, t, owned) for t in db.scalars(select(Tenant).order_by(Tenant.name))]


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    body: TenantCreate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    tenant = Tenant(**body.model_dump(exclude={"ami_password"}), ami_password_enc=encrypt_value(body.ami_password),
                    id=org_erasure.next_tenant_id(db))  # never a removed organisation's id
    db.add(tenant)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Subdomain already in use") from None
    _audit(db, "tenant.created", user, tenant, request, details={"name": tenant.name, "subdomain": tenant.subdomain})
    db.commit()
    db.refresh(tenant)
    _record_notice(db, tenant, background)
    return tenant_out(db, tenant)


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(tenant_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES))):
    return tenant_out(db, get_tenant_in_scope(db, user, tenant_id))


NULLABLE_FIELDS = {"notification_email", "receptionist_name", "opening_hours", "retention_days", "ai_notice_template",
                   "sip_extension",
                   *WIRING_FIELDS}


def _record_notice(db: Session, tenant: Tenant, background: BackgroundTasks) -> None:
    """Record the organisation's AI notice after the response when what it sounds like has changed (its key, made
    from the wording, receptionist name, organisation name, voice and live model, has no recording yet)."""
    if not tenant.is_active or not tenant.ai_notice_enabled:
        return
    notice = ai_notice.for_tenant(tenant, ai_models.get_models(db).live_model)
    if not ai_notice.audio_ready(notice.key):
        background.add_task(ai_notice.ensure_audio, notice.text, notice.voice, notice.model)


def _wiring_clash(db: Session, tenant_id: int, changes: dict) -> str | None:
    """Why these wiring names can't be saved: another organisation already uses one."""
    for field, word in WIRING_FIELDS.items():
        value = changes.get(field)
        if value and db.scalar(select(Tenant.id).where(getattr(Tenant, field) == value, Tenant.id != tenant_id)):
            return f"Another organisation already uses this {word}."
    return None


@router.put("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: int, body: TenantUpdate, request: Request, background: BackgroundTasks,
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    changes = body.model_dump(exclude_unset=True)
    if "ai_notice_template" in changes:
        changes["ai_notice_template"] = ai_notice.normalise(changes["ai_notice_template"])  # empty: the default
    if user.role != UserRole.super_admin and SUPER_ADMIN_TENANT_FIELDS & changes.keys():
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Only a super-admin can change name, subdomain, status, server status or phone wiring")
    if clash := _wiring_clash(db, tenant.id, changes):
        raise HTTPException(status.HTTP_409_CONFLICT, clash)
    if changes.get("department_options") is not None:
        changes["department_options"] = {name: dict(option) for name, option in changes["department_options"].items()}
        if problem := department_options_problem(
                changes["department_options"], changes.get("department_extensions", tenant.department_extensions) or {}):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    if "department_extensions" in changes and changes["department_extensions"] is not None:
        # Renamed or deleted departments take their options with them, so a name coming back starts fresh.
        kept = changes.get("department_options", tenant.department_options) or {}
        changes["department_options"] = {n: o for n, o in kept.items() if n in changes["department_extensions"]}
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
    credentials_updated = [f for f in CREDENTIAL_FIELDS if changes.get(f) is not None]
    before = {f: getattr(tenant, f) for f in changes if f not in CREDENTIAL_FIELDS and hasattr(tenant, f)}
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

    # Someone renamed or removed takes their dial-out PIN with them: a PIN belongs to a person, not a name.
    if "staff_directory" in changes:
        for name in staff_pins.prune(db, tenant):
            _audit(db, "staff.pin_removed", user, tenant, request, details={"person": name, "why": "left the staff list"})
    changed = {f: old for f, old in before.items() if getattr(tenant, f) != old}
    transcript_changed = "email_include_transcript" in changed
    changed.pop("email_include_transcript", None)  # audited on its own below
    notice_changed = "ai_notice_template" in changed
    notice_before = changed.pop("ai_notice_template", None)  # and this
    wiring = {f: [changed.pop(f), getattr(tenant, f)] for f in (*WIRING_FIELDS, "sip_extension") if f in changed}
    details: dict = {}
    if plain := {f: [old, getattr(tenant, f)] for f, old in changed.items() if f not in LONG_TEXT_FIELDS}:
        details["changes"] = plain
    if edited := [f for f in changed if f in LONG_TEXT_FIELDS]:
        details["edited"] = edited
    if credentials_updated:
        details["credentials_updated"] = credentials_updated
    if transcript_changed:
        _audit(db, "tenant.email_transcript_changed", user, tenant, request,
               details={"include": tenant.email_include_transcript})
    if wiring:
        _audit(db, "tenant.wiring_changed", user, tenant, request, details={"changes": wiring})
    if notice_changed:
        _audit(db, "tenant.ai_notice_changed", user, tenant, request,
               details={"before": notice_before, "after": tenant.ai_notice_template})
    if details:
        _audit(db, "tenant.updated", user, tenant, request, details=details)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # e.g. two organisations given the same trunk at the same moment
        raise HTTPException(status.HTTP_409_CONFLICT,
                            _wiring_clash(db, tenant.id, changes) or "Subdomain already in use") from None
    db.refresh(tenant)
    _record_notice(db, tenant, background)
    asterisk_config.sync(db)  # its trunk and route follow the PBX address, wiring, fallback and on/off
    return tenant_out(db, tenant)


@router.get("/{tenant_id}/ai-notice", response_model=AiNoticeOut)
def get_ai_notice(tenant_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES))):
    """Whether the notice is on, what callers hear first, whether it is the default wording, and whether its
    recording is ready."""
    tenant = get_tenant_in_scope(db, user, tenant_id)
    notice = ai_notice.for_tenant(tenant, ai_models.get_models(db).live_model)
    return AiNoticeOut(enabled=tenant.ai_notice_enabled, text=notice.text,
                       is_default=ai_notice.normalise(tenant.ai_notice_template) is None,
                       audio_ready=ai_notice.audio_ready(notice.key), problem=ai_notice.problem(tenant))


def _per_person(request: Request, user: User = Depends(require_role(ADMIN_ROLES))) -> User:
    request.state.user_id = user.id  # the preview's rate limit is per person, not per address
    return user


@router.post("/{tenant_id}/ai-notice/preview")
@limiter.limit(NOTICE_PREVIEW_LIMIT, key_func=lambda request: f"user:{getattr(request.state, 'user_id', 'anonymous')}")
async def preview_ai_notice(
    tenant_id: int, request: Request, body: AiNoticePreview | None = None,
    db: Session = Depends(get_db), user: User = Depends(_per_person),
):
    """The notice spoken as callers would hear it with this wording (null or "": the default). Nothing is saved;
    the wording is checked first, with the same plain messages as saving it. Only the saved wording's or the
    default's recording is kept for calls; a draft is spoken for this request alone."""
    tenant = get_tenant_in_scope(db, user, tenant_id)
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


@router.get("/{tenant_id}/setup", response_model=setup_checklist.Setup)
def get_setup(
    tenant_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    return setup_checklist.build(db, get_tenant_in_scope(db, user, tenant_id))


@router.post("/{tenant_id}/test-pbx")
@limiter.limit(PBX_TEST_LIMIT)
async def test_pbx_connection(
    tenant_id: int, request: Request,
    body: PbxTestRequest | None = None,
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)

    host = body.pbx_host.strip() if (body and body.pbx_host and body.pbx_host.strip()) else tenant.pbx_host
    port = body.pbx_port if (body and body.pbx_port is not None) else tenant.pbx_port
    username = body.ami_username.strip() if (body and body.ami_username and body.ami_username.strip()) else tenant.ami_username

    if body and body.ami_password and body.ami_password.strip():
        secret = body.ami_password.strip()
    else:
        try:
            secret = decrypt_value(tenant.ami_password_enc)
        except InvalidToken:
            return {"ok": False, "detail": "The stored AMI password could not be decrypted. Enter it again to test."}

    ok, detail = await check_ami(host, port, username, secret)
    _audit(
        db, "tenant.pbx_tested", user, tenant, request, outcome="success" if ok else "failure",
        details={"detail": detail},
    )
    db.commit()
    return {"ok": ok, "detail": detail}


@router.post("/{tenant_id}/test-smtp")
@limiter.limit(PBX_TEST_LIMIT)
async def test_smtp_endpoint(
    tenant_id: int, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    from backend.services.email_service import test_smtp_connection
    ok, detail = await test_smtp_connection(tenant, db)
    _audit(db, "tenant.smtp_tested", user, tenant, request, outcome="success" if ok else "failure",
           details={"detail": detail})
    db.commit()
    return {"ok": ok, "detail": detail}


@router.delete("/{tenant_id}", status_code=status.HTTP_204_NO_CONTENT)
def deactivate_tenant(
    tenant_id: int, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    if tenant.is_active:
        tenant.is_active = False
        _audit(db, "tenant.deactivated", user, tenant, request)
    db.commit()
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
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    """Erase the organisation's calls, transcripts, messages, Couldn't answer questions, usage and test calls, for
    good. Its settings, users, knowledge and incidents stay. On or off."""
    tenant = get_tenant_in_scope(db, user, tenant_id)
    _confirmed(body, tenant)
    return HistoryCleared(erased=org_erasure.clear_history(db, tenant, user, request=request))


@router.post("/{tenant_id}/remove", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit(ERASE_LIMIT)
def remove_tenant(
    tenant_id: int, body: ConfirmName, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    """Erase the organisation and everything about it, for good; only once it is switched off. (DELETE on the
    organisation still means "switch off".)"""
    tenant = get_tenant_in_scope(db, user, tenant_id)
    if tenant.is_active:
        raise HTTPException(status.HTTP_409_CONFLICT, STILL_ON)
    _confirmed(body, tenant)
    try:
        org_erasure.remove(db, tenant, user, request=request)
    except org_erasure.StillActive:  # switched back on since it was read
        raise HTTPException(status.HTTP_409_CONFLICT, STILL_ON) from None
    return Response(status_code=status.HTTP_204_NO_CONTENT)
