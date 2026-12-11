"""Branding per organisation (#22): the colour, email footer, logos, theme and fonts an organisation sets once a super
admin has allowed it (Tenant.branding_allowed, PUT /api/tenants/{id}). Everything here needs branding.manage; the logo
and the font files themselves are served to anyone using the organisation."""
import asyncio
import hashlib
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.dependencies import get_current_user, get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import Tenant, User
from backend.permissions import Cap
from backend.schemas.branding import BIDI_CONTROLS, BrandingIn, BrandingSettingsOut
from backend.schemas.common import Blankable
from backend.services import audit_service, brand_fonts, brand_logos, branding, signin_page
from backend.services.public_links import public_url
from backend.services.scope import OrgScope, me_scope, resolve_scope
from backend.services.themes import FONT_KEYS, THEME_KEYS

MANAGE = org_scope(Cap.BRANDING_MANAGE)
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."
NO_FONT_YET = "Upload a font file first."
Variant = Literal["light", "dark"]
FontSlot = Literal["400", "500", "600", "700", "variable"]  # brand_fonts.SLOTS
FILENAME_MAX = 100
FONT_UPLOAD_LIMIT = "20/hour"  # per person: each check is a child process's work, as waiting audio's conversions are
# A served font: kept a year (a changed file is a new URL), never sniffed as anything else, for this origin only.
FONT_HEADERS = {"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin"}
BRAND_FIELDS = ("brand_color", "email_footer")  # part 1's rule: a missing one clears it
THEME_FIELDS = ("theme", "accent_color", "sidebar_color", "font")  # changed only when sent
SIGNIN_FIELDS = ("signin_welcome",)  # changed only when sent

router = APIRouter(prefix="/api", tags=["branding"])


def _settings(db: Session, tenant: Tenant) -> BrandingSettingsOut:
    logos = brand_logos.urls(db, tenant.id)
    fonts = brand_fonts.files(db, tenant.id)
    c = branding.colours(tenant)
    short = signin_page.short_name(tenant.subdomain or "")
    path = None if short is None else f"/o/{short}"
    font = tenant.font if tenant.font in FONT_KEYS else "fira_sans"
    if font == "uploaded" and not fonts:  # no files (a restore, a hand edit): Fira Sans, as /auth/me says (public())
        font = "fira_sans"
    return BrandingSettingsOut(
        allowed=tenant.branding_allowed, brand_color=branding.safe_hex(tenant.brand_color),
        color_light=c.color_light, color_dark=c.color_dark, color_sidebar=c.color_sidebar,
        email_footer=tenant.email_footer, logo_light_url=logos["light"], logo_dark_url=logos["dark"],
        theme=tenant.theme if tenant.theme in THEME_KEYS else "keevah",
        accent_color=branding.safe_hex(tenant.accent_color), sidebar_color=branding.safe_hex(tenant.sidebar_color),
        accent_light=c.accent_light, accent_dark=c.accent_dark,
        font=font, fonts=fonts, fonts_total_bytes=sum(f.bytes for f in fonts), signin_welcome=tenant.signin_welcome,
        signin_path=path, signin_url=None if path is None else public_url(path))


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
    # Only a change to the uploaded font needs a file: a save that leaves it as stored goes through.
    if body.font == "uploaded" and tenant.font != "uploaded" and not brand_fonts.has_any(db, tenant.id):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NO_FONT_YET)
    new = {f: getattr(body, f) for f in BRAND_FIELDS}  # a missing one clears it
    new.update({f: getattr(body, f) for f in THEME_FIELDS + SIGNIN_FIELDS if f in body.model_fields_set})  # only those sent
    brand = {f: [getattr(tenant, f), v] for f, v in new.items() if f in BRAND_FIELDS and getattr(tenant, f) != v}
    theme = {f: [getattr(tenant, f), v] for f, v in new.items() if f in THEME_FIELDS and getattr(tenant, f) != v}
    signin = {f: [getattr(tenant, f), v] for f, v in new.items() if f in SIGNIN_FIELDS and getattr(tenant, f) != v}
    for field, (_old, value) in (brand | theme | signin).items():
        setattr(tenant, field, value)
    if brand:
        audit_service.record_in(db, scope, "tenant.branding_updated", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": brand})
    if theme:
        audit_service.record_in(db, scope, "branding.theme_changed", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": theme})
    if signin:
        audit_service.record_in(db, scope, "branding.signin_changed", request=request, target_type="tenant",
                                target_id=tenant.id, details={"changes": signin})
    if brand or theme or signin:
        db.commit()
        signin_page.forget()  # after the commit, so a lookup in between can't cache the old row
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
    signin_page.forget()  # after the commit, so a lookup in between can't cache the old row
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
        signin_page.forget()  # after the commit, so a lookup in between can't cache the old row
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


def _clean_filename(name: str | None) -> str:
    """The uploaded file's name for the audit log and the settings page: no control or direction characters, at most
    FILENAME_MAX characters."""
    kept = "".join(c for c in name or "" if not (ord(c) < 32 or 127 <= ord(c) < 160 or c in BIDI_CONTROLS))
    return kept.strip()[:FILENAME_MAX]


def _per_person(request: Request) -> str:
    return f"user:{getattr(request.state, 'user_id', 'anonymous')}"


def _saved_at_the_same_moment(exc: Exception) -> bool:
    """Another upload to the slot got there first (the unique row), or SQLite was busy with one."""
    return isinstance(exc, IntegrityError) or "locked" in str(getattr(exc, "orig", exc)).lower()


@router.put("/tenants/{tenant_id}/branding/font/{slot}", response_model=BrandingSettingsOut)
@limiter.limit(FONT_UPLOAD_LIMIT, key_func=_per_person)
async def upload_font(slot: FontSlot, file: UploadFile, request: Request,
                      licence_confirmed: Annotated[bool, Form()] = False, db: Session = Depends(get_db),
                      scope: OrgScope = Depends(MANAGE)):
    """A WOFF2 or WOFF (by its signature), up to 500 KB, checked and stored as WOFF2 (brand_fonts.check). A
    variable font replaces the weights, and a weight replaces the variable font."""
    tenant = _allowed(scope)
    if not licence_confirmed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, brand_fonts.NO_LICENCE)
    data = await file.read(brand_fonts.MAX_FILE + 1)
    try:
        woff2, low, high = await brand_fonts.check(data, slot)
    except brand_fonts.FontProblem as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except brand_fonts.FontsBusy:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, brand_fonts.BUSY) from None
    except brand_fonts.CheckUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, brand_fonts.UNAVAILABLE) from None
    filename = _clean_filename(file.filename)
    try:
        replaced = brand_fonts.save(db, tenant.id, slot, woff2, low, high, filename)
        audit_service.record_in(db, scope, "branding.font_uploaded", request=request, target_type="tenant",
                                target_id=tenant.id, details={"slot": slot, "bytes": len(woff2),
                                                              "sha256": hashlib.sha256(woff2).hexdigest(),
                                                              "filename": filename, "licence_confirmed": True,
                                                              "replaced": replaced})
        db.commit()
        signin_page.forget()  # after the commit, so a lookup in between can't cache the old row
    except brand_fonts.FontProblem as exc:
        db.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    except (IntegrityError, OperationalError) as exc:
        db.rollback()
        if not _saved_at_the_same_moment(exc):
            raise
        raise HTTPException(status.HTTP_409_CONFLICT, brand_fonts.CONFLICT) from None
    return _settings(db, tenant)


@router.delete("/tenants/{tenant_id}/branding/font/{slot}", response_model=BrandingSettingsOut)
def delete_font(slot: FontSlot, request: Request, db: Session = Depends(get_db), scope: OrgScope = Depends(MANAGE)):
    """Removing the last file while the uploaded font is the typeface switches the typeface to Fira Sans."""
    tenant = _allowed(scope)
    row = brand_fonts.font_of(db, tenant.id, slot)
    if row is not None:
        db.delete(row)
        db.flush()
        details: dict = {"slot": slot}
        if tenant.font == "uploaded" and not brand_fonts.has_any(db, tenant.id):
            tenant.font = "fira_sans"
            details["font"] = ["uploaded", "fira_sans"]
        audit_service.record_in(db, scope, "branding.font_removed", request=request, target_type="tenant",
                                target_id=tenant.id, details=details)
        db.commit()
        signin_page.forget()  # after the commit, so a lookup in between can't cache the old row
    return _settings(db, tenant)


@router.get("/branding/font/{tenant_id}/{name}")
def serve_font(tenant_id: str, name: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """An organisation's font file, named as /auth/me names it: /api/branding/font/<organisation>/<slot>.<hash>.woff2.
    Only to its members and operators, with branding allowed, and only under the file's current hash; anything else
    gets the 404 of a path that isn't there, so nobody learns which organisations have fonts."""
    match = brand_fonts.URL_NAME.fullmatch(name)
    tenant = None
    if match and tenant_id.isascii() and tenant_id.isdigit() and len(tenant_id) <= 18:
        try:
            tenant = resolve_scope(db, user, int(tenant_id)).tenant
        except HTTPException:
            tenant = None
    row = None if tenant is None or not tenant.branding_allowed else brand_fonts.font_of(db, tenant.id, match[1])
    if row is None or row.sha256[:16] != match[2]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return Response(content=row.data, media_type="font/woff2", headers=FONT_HEADERS)
