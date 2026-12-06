"""Branding per organisation (#22): the colour, email footer and logos an organisation sets once a super admin has
allowed it (Tenant.branding_allowed, PUT /api/tenants/{id}). Everything here needs branding.manage; the logo itself is
served to anyone using the organisation."""
import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from backend.dependencies import get_current_user, get_db, org_scope
from backend.models import Tenant, User
from backend.permissions import Cap
from backend.schemas.common import Blankable
from backend.schemas.branding import BrandingIn, BrandingSettingsOut
from backend.services import audit_service, brand_logos, branding
from backend.services.scope import OrgScope, me_scope, resolve_scope

MANAGE = org_scope(Cap.BRANDING_MANAGE)
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."
Variant = Literal["light", "dark"]

router = APIRouter(prefix="/api", tags=["branding"])


def _settings(db: Session, tenant: Tenant) -> BrandingSettingsOut:
    logos = brand_logos.urls(db, tenant.id)
    colour = tenant.brand_color
    return BrandingSettingsOut(
        allowed=tenant.branding_allowed, brand_color=colour,
        color_light=None if colour is None else branding.for_white_text(colour),
        color_dark=None if colour is None else branding.for_dark_text(colour),
        email_footer=tenant.email_footer, logo_light_url=logos["light"], logo_dark_url=logos["dark"])


def _allowed(scope: OrgScope) -> Tenant:
    if not scope.tenant.branding_allowed:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED)
    return scope.tenant


@router.get("/tenants/{tenant_id}/branding", response_model=BrandingSettingsOut)
def get_branding(db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    return _settings(db, scope.tenant)


@router.put("/tenants/{tenant_id}/branding", response_model=BrandingSettingsOut)
def put_branding(body: BrandingIn, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    tenant = _allowed(scope)
    changes = {f: [getattr(tenant, f), new] for f, new in body.model_dump().items() if getattr(tenant, f) != new}
    if changes:
        for field, (_old, new) in changes.items():
            setattr(tenant, field, new)
        audit_service.record_in(db, scope, "tenant.branding_updated", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": changes})
        db.commit()
    return _settings(db, tenant)


@router.put("/tenants/{tenant_id}/branding/logo/{variant}", response_model=BrandingSettingsOut)
async def upload_logo(variant: Variant, file: UploadFile, request: Request, db: Session = Depends(get_db),
                      scope: OrgScope = Depends(MANAGE)):
    """A PNG, JPEG or WebP (by its content), up to 256 KB and 2000 px, stored as PNG."""
    tenant = _allowed(scope)
    data = await file.read(brand_logos.MAX_BYTES + 1)
    try:
        png = await asyncio.to_thread(brand_logos.reencode, data)
    except brand_logos.LogoProblem as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    brand_logos.save(db, tenant.id, variant, png)
    audit_service.record_in(db, scope, "tenant.branding_updated", request=request, target_type="tenant",
                            target_id=tenant.id, details={"changes": {f"logo_{variant}": "changed"}})
    db.commit()
    return _settings(db, tenant)


@router.delete("/tenants/{tenant_id}/branding/logo/{variant}", response_model=BrandingSettingsOut)
def delete_logo(variant: Variant, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    tenant = _allowed(scope)
    row = brand_logos.logo_of(db, tenant.id, variant)
    if row is not None:
        db.delete(row)
        audit_service.record_in(db, scope, "tenant.branding_updated", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": {f"logo_{variant}": "removed"}})
        db.commit()
    return _settings(db, tenant)


@router.get("/branding/logo/{variant}")
def serve_logo(variant: Variant, tenant_id: Annotated[int | None, Blankable] = None,
               user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """The logo of the organisation in use, named by ?tenant_id= (the URLs from /auth/me carry it), else chosen as /auth/me chooses it. 404 for anything else, so a missing logo
    and an organisation that isn't theirs look the same."""
    if tenant_id is None:
        scope = me_scope(db, user, None)
    else:  # the URL names the organisation: a member of it or an operator, else the same 404 as no logo
        try:
            scope = resolve_scope(db, user, tenant_id)
        except HTTPException:
            scope = None
    tenant = None if scope is None else scope.tenant
    row = None if tenant is None or not tenant.branding_allowed else brand_logos.logo_of(db, tenant.id, variant)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No logo")
    return Response(content=row.data, media_type=row.content_type,
                    headers={"Cache-Control": "private, max-age=86400", "X-Content-Type-Options": "nosniff"})
