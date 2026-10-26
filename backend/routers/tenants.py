from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.dependencies import ADMIN_ROLES, SUPER_ADMIN_ONLY, get_db, require_role
from backend.middleware.rate_limit import limiter
from backend.models import Tenant, User, UserRole
from backend.schemas.tenant import (
    SUPER_ADMIN_TENANT_FIELDS,
    PbxTestRequest,
    TenantCreate,
    TenantOut,
    TenantUpdate,
)
from backend.services import audit_service, setup_checklist
from backend.services.ami_service import check_ami
from backend.services.crypto import decrypt_value, encrypt_value

PBX_TEST_LIMIT = "10/minute"
# Audit details: passwords are noted as changed (never their values); long texts as edited (not copied).
CREDENTIAL_FIELDS = ("ami_password",)
LONG_TEXT_FIELDS = ("ai_persona_prompt",)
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


@router.get("", response_model=list[TenantOut])
def list_tenants(db: Session = Depends(get_db), _user: User = Depends(require_role(SUPER_ADMIN_ONLY))):
    return db.scalars(select(Tenant).order_by(Tenant.name)).all()


@router.post("", response_model=TenantOut, status_code=status.HTTP_201_CREATED)
def create_tenant(
    body: TenantCreate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(SUPER_ADMIN_ONLY)),
):
    tenant = Tenant(**body.model_dump(exclude={"ami_password"}), ami_password_enc=encrypt_value(body.ami_password))
    db.add(tenant)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Subdomain already in use") from None
    _audit(db, "tenant.created", user, tenant, request, details={"name": tenant.name, "subdomain": tenant.subdomain})
    db.commit()
    db.refresh(tenant)
    return tenant


@router.get("/{tenant_id}", response_model=TenantOut)
def get_tenant(tenant_id: int, db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES))):
    return get_tenant_in_scope(db, user, tenant_id)


NULLABLE_FIELDS = {"notification_email", "receptionist_name", "opening_hours", "retention_days", *WIRING_FIELDS}


def _wiring_clash(db: Session, tenant_id: int, changes: dict) -> str | None:
    """Why these wiring names can't be saved: another organisation already uses one."""
    for field, word in WIRING_FIELDS.items():
        value = changes.get(field)
        if value and db.scalar(select(Tenant.id).where(getattr(Tenant, field) == value, Tenant.id != tenant_id)):
            return f"Another organisation already uses this {word}."
    return None


@router.put("/{tenant_id}", response_model=TenantOut)
def update_tenant(
    tenant_id: int, body: TenantUpdate, request: Request,
    db: Session = Depends(get_db), user: User = Depends(require_role(ADMIN_ROLES)),
):
    tenant = get_tenant_in_scope(db, user, tenant_id)
    changes = body.model_dump(exclude_unset=True)
    if user.role != UserRole.super_admin and SUPER_ADMIN_TENANT_FIELDS & changes.keys():
        raise HTTPException(status.HTTP_403_FORBIDDEN,
                            "Only a super-admin can change name, subdomain, status, server status or phone wiring")
    if clash := _wiring_clash(db, tenant.id, changes):
        raise HTTPException(status.HTTP_409_CONFLICT, clash)
    credentials_updated = [f for f in CREDENTIAL_FIELDS if changes.get(f) is not None]
    before = {f: getattr(tenant, f) for f in changes if f not in CREDENTIAL_FIELDS and hasattr(tenant, f)}
    if "ami_password" in changes:
        tenant.ami_password_enc = encrypt_value(changes.pop("ami_password"))

    for field, value in changes.items():
        if value is None and field not in NULLABLE_FIELDS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"{field} cannot be null")
        setattr(tenant, field, value)

    changed = {f: old for f, old in before.items() if getattr(tenant, f) != old}
    transcript_changed = "email_include_transcript" in changed
    changed.pop("email_include_transcript", None)  # audited on its own below
    wiring = {f: [changed.pop(f), getattr(tenant, f)] for f in WIRING_FIELDS if f in changed}  # and this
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
    if details:
        _audit(db, "tenant.updated", user, tenant, request, details=details)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()  # e.g. two organisations given the same trunk at the same moment
        raise HTTPException(status.HTTP_409_CONFLICT,
                            _wiring_clash(db, tenant.id, changes) or "Subdomain already in use") from None
    db.refresh(tenant)
    return tenant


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
    return Response(status_code=status.HTTP_204_NO_CONTENT)
