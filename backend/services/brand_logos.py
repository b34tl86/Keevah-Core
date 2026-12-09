"""Logos for branding (#22): checked by what Pillow finds in the bytes, then stored as a display-size PNG with no
metadata."""
import warnings
from datetime import UTC
from io import BytesIO

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import BrandLogo, Tenant
from backend.schemas.branding import BrandingOut
from backend.services import brand_fonts, branding
from backend.services.themes import FONT_KEYS, THEME_KEYS

VARIANTS = ("light", "dark")
MAX_BYTES = 256 * 1024
MAX_SIDE = 2000
# Shown at up to 160 x 40; stored at twice that for sharp screens, so emails and the dashboard stay small.
STORED_BOX = (320, 80)
MAX_STORED_BYTES = 100 * 1024
ACCEPTED = ("PNG", "JPEG", "WEBP")
BAD_FILE = "Upload a PNG, JPEG or WebP image."
TOO_BIG = f"The logo must be {MAX_BYTES // 1024} KB or smaller."
TOO_WIDE = f"The logo must be {MAX_SIDE} pixels or fewer on each side."
TOO_DETAILED = "The logo is too detailed to store small enough for emails. Try a simpler image with fewer colours."


class LogoProblem(ValueError):
    """The upload can't be used; the message is for the person."""


def reencode(data: bytes) -> bytes:
    if len(data) > MAX_BYTES:
        raise LogoProblem(TOO_BIG)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            probe = Image.open(BytesIO(data), formats=ACCEPTED)  # no other parser ever sees the bytes
            if probe.format not in ACCEPTED:
                raise LogoProblem(BAD_FILE)
            if max(probe.size) > MAX_SIDE:
                raise LogoProblem(TOO_WIDE)
            probe.verify()
            img = Image.open(BytesIO(data), formats=ACCEPTED)  # verify() leaves the first one unusable
            rgba = img.convert("RGBA")
            rgba.thumbnail(STORED_BOX, Image.Resampling.LANCZOS)  # only ever shrinks; keeps the aspect ratio
            out = BytesIO()
            rgba.save(out, format="PNG", optimize=True)
    except LogoProblem:
        raise
    except Exception:  # Pillow raises many kinds for a damaged or hostile file
        raise LogoProblem(BAD_FILE) from None
    png = out.getvalue()
    if len(png) > MAX_STORED_BYTES:
        raise LogoProblem(TOO_DETAILED)
    return png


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
    """{"light": url | None, "dark": url | None}; the version in each URL changes with every upload. Reads only the
    variant and its time, never the image."""
    found = dict(db.execute(
        select(BrandLogo.variant, BrandLogo.updated_at).where(BrandLogo.tenant_id == tenant_id)).all())
    return {v: None if v not in found else
            f"/api/branding/logo/{v}?tenant_id={tenant_id}&v={int(found[v].replace(tzinfo=UTC).timestamp() * 1000)}"
            for v in VARIANTS}


def public(db: Session, tenant: Tenant) -> BrandingOut | None:
    """For /auth/me: None when branding isn't allowed or there is nothing to show. A stored colour that isn't one
    counts as no colour."""
    if not tenant.branding_allowed:
        return None
    logos = urls(db, tenant.id)
    c = branding.colours(tenant)
    theme = tenant.theme if tenant.theme in THEME_KEYS else "keevah"
    font = tenant.font if tenant.font in FONT_KEYS else "fira_sans"
    faces = brand_fonts.faces(db, tenant) if font == "uploaded" else []
    if not faces and font == "uploaded":  # no files left (removing the last one resets the font; a restore may not)
        font = "fira_sans"
    plain = (c.color_light is None and c.color_sidebar is None and not any(logos.values())
             and theme == "keevah" and c.accent_light is None and font == "fira_sans")
    if plain:
        return None
    return BrandingOut(color_light=c.color_light, color_dark=c.color_dark, color_sidebar=c.color_sidebar,
                       logo_light_url=logos["light"], logo_dark_url=logos["dark"], theme=theme,
                       accent_light=c.accent_light, accent_dark=c.accent_dark, font=font, font_faces=faces)
