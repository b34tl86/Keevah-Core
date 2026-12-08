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
from backend.services.themes import FONT_KEYS, THEME_KEYS

MANAGE = org_scope(Cap.BRANDING_MANAGE)
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."
NO_FONT_YET = "Upload a font file first."
Variant = Literal["light", "dark"]
BRAND_FIELDS = ("brand_color", "email_footer")  # part 1's rule: a missing one clears it
THEME_FIELDS = ("theme", "accent_color", "sidebar_color", "font")  # changed only when sent

router = APIRouter(prefix="/api", tags=["branding"])


def _settings(db: Session, tenant: Tenant) -> BrandingSettingsOut:
    logos = brand_logos.urls(db, tenant.id)
    c = branding.colours(tenant)
    return BrandingSettingsOut(
        allowed=tenant.branding_allowed, brand_color=branding.safe_hex(tenant.brand_color),
        color_light=c.color_light, color_dark=c.color_dark, color_sidebar=c.color_sidebar,
        email_footer=tenant.email_footer, logo_light_url=logos["light"], logo_dark_url=logos["dark"],
        theme=tenant.theme if tenant.theme in THEME_KEYS else "keevah",
        accent_color=branding.safe_hex(tenant.accent_color), sidebar_color=branding.safe_hex(tenant.sidebar_color),
        accent_light=c.accent_light, accent_dark=c.accent_dark,
        font=tenant.font if tenant.font in FONT_KEYS else "fira_sans",
        fonts=[], fonts_total_bytes=0)  # task 4 lists the uploaded font files


def _has_uploaded_font(db: Session, tenant: Tenant) -> bool:
    """Whether the organisation has an uploaded font file. Font files arrive in task 4, so none yet."""
    return False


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
    if body.font == "uploaded" and not _has_uploaded_font(db, tenant):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NO_FONT_YET)
    new = {f: getattr(body, f) for f in BRAND_FIELDS}  # a missing one clears it
    new.update({f: getattr(body, f) for f in THEME_FIELDS if f in body.model_fields_set})  # only those sent
    brand = {f: [getattr(tenant, f), v] for f, v in new.items() if f in BRAND_FIELDS and getattr(tenant, f) != v}
    theme = {f: [getattr(tenant, f), v] for f, v in new.items() if f in THEME_FIELDS and getattr(tenant, f) != v}
    for field, (_old, value) in (brand | theme).items():
        setattr(tenant, field, value)
    if brand:
        audit_service.record_in(db, scope, "tenant.branding_updated", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": brand})
    if theme:
        audit_service.record_in(db, scope, "branding.theme_changed", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": theme})
    if brand or theme:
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
