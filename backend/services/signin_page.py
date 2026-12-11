"""Each organisation's own sign-in page (#22 part 2): its look at /o/<short name>/theme.css and look.json, and its logo
and uploaded font, named by short name and content hash (routers/signin_page.py serves them).

All of it is public, so it shows only what the owner chose to show and never tells anyone which organisations exist:
- an unknown name, an inactive organisation, one without branding allowed and one with nothing set all get PLAIN,
  after the same work: the same three queries (the usable organisation by short name, then logos and font files for
  its id, or for NO_TENANT when there is none), then the colours and the CSS, on NOBODY's defaults when there is
  none. Whether the organisation is active with branding allowed is asked in SQL, so an unusable one and an
  unknown name take one path; a file is one query joined to its organisation, asked the same way;
- only the columns the look needs are read (_Org), never the organisation's secrets, staff directory or other settings;
- files are named by short name and hash, never by tenant id, and nothing carries the organisation's name;
- the CSS is org_look.look_css, which keeps only colours, known themes and known font URLs.

Each name's look is kept in this process for TTL_SECONDS, at most MAX_CACHED names; forget() drops them all, and is
called on every branding write and organisation update."""
import re
import threading
import time
from dataclasses import dataclass, fields
from hashlib import sha256

from sqlalchemy import ColumnElement, func, select
from sqlalchemy.orm import Session

from backend.models import BrandFont, BrandLogo, Tenant
from backend.schemas.branding import BrandingOut
from backend.services import brand_fonts, brand_logos, branding
from backend.services.org_look import BUNDLED_FONTS, look_css
from backend.services.themes import FONT_KEYS, THEME_KEYS

SHORT = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")  # backend/schemas/common.py Subdomain; fullmatch
LOGO_NAME = re.compile(r"(light|dark)\.([0-9a-f]{16})\.png")  # fullmatch; the logo route's {name}
TTL_SECONDS = 30
MAX_CACHED = 512
NO_TENANT = -1  # the id the logo and font queries use when there is no usable organisation: no rows, the same work


@dataclass(frozen=True)
class SigninLook:
    css: str
    branded: bool
    welcome: str | None
    logo_light_url: str | None
    logo_dark_url: str | None
    font: str | None  # a key of org_look.BUNDLED_FONTS, else None (Fira Sans, or the uploaded font in the CSS)


PLAIN = SigninLook("", False, None, None, None, None)


@dataclass(frozen=True)
class _Org:
    """What the look reads of an organisation (the columns of the same names), as branding.colours and
    brand_fonts.faces read a Tenant."""
    id: int
    theme: str | None
    font: str | None
    brand_color: str | None
    sidebar_color: str | None
    accent_color: str | None
    signin_welcome: str | None


NOBODY = _Org(NO_TENANT, None, None, None, None, None, None)  # no usable organisation: Keevah's look, so PLAIN
# _Org's columns as one aggregate row: the organisation's values, or NOBODY's (NO_TENANT and NULLs) when none matches.
_ORG_COLUMNS = (func.coalesce(func.max(Tenant.id), NO_TENANT),
                *(func.max(getattr(Tenant, f.name)) for f in fields(_Org)[1:]))

_cache: dict[str, tuple[float, SigninLook]] = {}  # short name -> (expires, look)
_generation = 0  # moved on by forget(), so a lookup that started before it is never cached after it
_lock = threading.Lock()


def short_name(raw: str) -> str | None:
    """A path segment as a short name: lower-cased, then checked against SHORT. None when it can't be one."""
    lowered = raw.lower()
    return lowered if SHORT.fullmatch(lowered) else None


def link_tag(short: str) -> str:
    """The stylesheet link index.html gets for a sign-in page path; `short` is one short_name() gave."""
    return f'<link rel="stylesheet" href="/o/{short}/theme.css" data-org-signin>'


def forget() -> None:
    global _generation
    with _lock:
        _cache.clear()
        _generation += 1


def _usable(short: str) -> tuple[ColumnElement[bool], ...]:
    """The organisation with this short name, while it is active with branding allowed: asked in SQL, so an unknown
    name and an unusable organisation both find nothing, and go on the same way."""
    return Tenant.subdomain == short, Tenant.is_active.is_(True), Tenant.branding_allowed.is_(True)


def _org(db: Session, short: str) -> _Org:
    """The usable organisation's columns, or NOBODY's. Always exactly one row (max() over at most one, the short name
    being unique, and NULL over none), so finding it and finding nothing take the same steps."""
    return _Org(*db.execute(select(*_ORG_COLUMNS).where(*_usable(short))).one())


def _face_url(short: str):
    def url(_tenant_id: int, slot: str, digest: str) -> str:
        return f"/o/{short}/font/{slot}.{digest[:16]}.woff2"
    return url


def _lookup(db: Session, short: str) -> SigninLook:
    org = _org(db, short)  # NOBODY when there's no usable organisation: then the same work on its defaults, so PLAIN
    stored = dict(db.execute(select(BrandLogo.variant, BrandLogo.data).where(BrandLogo.tenant_id == org.id)).all())
    faces = brand_fonts.faces(db, org, _face_url(short))
    # As brand_logos.public() resolves them for /auth/me, with the public file names.
    c = branding.colours(org)
    theme = org.theme if org.theme in THEME_KEYS else "keevah"
    font = org.font if org.font in FONT_KEYS else "fira_sans"
    if font == "uploaded" and not faces:  # no files left: Fira Sans, as /auth/me says
        font = "fira_sans"
    logo = {v: f"/o/{short}/logo/{v}.{sha256(stored[v]).hexdigest()[:16]}.png" if v in stored else None
            for v in brand_logos.VARIANTS}
    css = look_css(BrandingOut(
        color_light=c.color_light, color_dark=c.color_dark, color_sidebar=c.color_sidebar,
        logo_light_url=logo["light"], logo_dark_url=logo["dark"], theme=theme,
        accent_light=c.accent_light, accent_dark=c.accent_dark, font=font,
        font_faces=faces if font == "uploaded" else []))
    welcome = (org.signin_welcome or "").strip() or None
    if not (css or logo["light"] or logo["dark"] or welcome):
        return PLAIN
    return SigninLook(css, True, welcome, logo["light"], logo["dark"], font if font in BUNDLED_FONTS else None)


def look_for(db: Session, short: str) -> SigninLook:
    """The look for a short name short_name() gave: PLAIN unless the organisation is active, with branding allowed,
    and has something to show. From the cache while it's under TTL_SECONDS old."""
    if not SHORT.fullmatch(short):  # never a cache key or a URL
        return PLAIN
    now = time.monotonic()
    with _lock:
        hit = _cache.get(short)
        generation = _generation
    if hit is not None and hit[0] > now:
        return hit[1]
    look = _lookup(db, short)
    with _lock:
        if generation == _generation:
            if len(_cache) >= MAX_CACHED:
                _cache.clear()
            _cache[short] = (now + TTL_SECONDS, look)
    return look


def logo_file(db: Session, short: str, variant: str, digest16: str) -> bytes | None:
    """The logo's PNG under its current hash, while the organisation is active with branding allowed; else None.
    One query, the same for every name."""
    data = db.scalar(select(BrandLogo.data).join(Tenant, Tenant.id == BrandLogo.tenant_id)
                     .where(*_usable(short), BrandLogo.variant == variant))
    if data is None or sha256(data).hexdigest()[:16] != digest16:
        return None
    return data


def font_file(db: Session, short: str, slot: str, digest16: str) -> bytes | None:
    """The uploaded font's file under its current hash, while the organisation is active with branding allowed and
    the uploaded font is its typeface; else None. One query, the same for every name."""
    row = db.execute(select(BrandFont.sha256, BrandFont.data).join(Tenant, Tenant.id == BrandFont.tenant_id)
                     .where(*_usable(short), Tenant.font == "uploaded", BrandFont.slot == slot)).first()
    if row is None or row.sha256[:16] != digest16:
        return None
    return row.data
