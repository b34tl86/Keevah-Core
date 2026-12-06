"""Logos for branding (#22): checked by what Pillow finds in the bytes, then stored as PNG with no metadata."""
import warnings
from datetime import UTC
from io import BytesIO

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import BrandLogo, Tenant
from backend.schemas.branding import BrandingOut
from backend.services import branding

VARIANTS = ("light", "dark")
MAX_BYTES = 256 * 1024
MAX_SIDE = 2000
ACCEPTED = {"PNG", "JPEG", "WEBP"}
BAD_FILE = "Upload a PNG, JPEG or WebP image."
TOO_BIG = f"The logo must be {MAX_BYTES // 1024} KB or smaller."
TOO_WIDE = f"The logo must be {MAX_SIDE} pixels or fewer on each side."


class LogoProblem(ValueError):
    """The upload can't be used; the message is for the person."""


def reencode(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise LogoProblem(TOO_BIG)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(BytesIO(data))
            if probe.format not in ACCEPTED:
                raise LogoProblem(BAD_FILE)
            if max(probe.size) > MAX_SIDE:
                raise LogoProblem(TOO_WIDE)
            probe.verify()
            img = Image.open(BytesIO(data))  # verify() leaves the first one unusable
            rgba = img.convert("RGBA")
            out = BytesIO()
            rgba.save(out, format="PNG", optimize=True)
    except LogoProblem:
        raise
    except Exception:  # Pillow raises many kinds for a damaged or hostile file
        raise LogoProblem(BAD_FILE) from None
    return out.getvalue()


def logo_of(db: Session, tenant_id: int, variant: str) -> BrandLogo | None:
    return db.scalars(select(BrandLogo).where(BrandLogo.tenant_id == tenant_id, BrandLogo.variant == variant)).first()


def save(db: Session, tenant_id: int, variant: str, png: bytes) -> None:
    row = logo_of(db, tenant_id, variant)
    if row is None:
        row = BrandLogo(tenant_id=tenant_id, variant=variant, content_type="image/png", data=png)
        db.add(row)
    row.data, row.content_type, row.updated_at = png, "image/png", utcnow()  # a new version even for the same bytes
    db.flush()


def urls(db: Session, tenant_id: int) -> dict[str, str | None]:
    """{"light": url | None, "dark": url | None}; the version in each URL changes with every upload."""
    found = {r.variant: r for r in db.scalars(select(BrandLogo).where(BrandLogo.tenant_id == tenant_id))}
    return {v: None if v not in found else
            f"/api/branding/logo/{v}?tenant_id={tenant_id}&v={int(found[v].updated_at.replace(tzinfo=UTC).timestamp() * 1000)}"
            for v in VARIANTS}


def public(db: Session, tenant: Tenant) -> BrandingOut | None:
    """For /auth/me: None when branding isn't allowed or there is nothing to show."""
    if not tenant.branding_allowed:
        return None
    logos = urls(db, tenant.id)
    if tenant.brand_color is None and not any(logos.values()):
        return None
    return BrandingOut(
        color_light=None if tenant.brand_color is None else branding.for_white_text(tenant.brand_color),
        color_dark=None if tenant.brand_color is None else branding.for_dark_text(tenant.brand_color),
        logo_light_url=logos["light"], logo_dark_url=logos["dark"])
