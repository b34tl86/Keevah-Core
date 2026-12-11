"""Each organisation's sign-in page (#22 part 2): /o/<short name>/theme.css, look.json, and its logo and font files.

Public by design, so they live outside /api (where every route refuses a signed-out request), are left out of the API
schema, and are limited per address. A name without a usable look gets PLAIN's answers, the same bytes and headers
whatever the reason, and every miss for a file is the same 404 (services/signin_page.py)."""
import json
from hashlib import sha256

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.dependencies import get_db
from backend.middleware.rate_limit import limiter
from backend.services import brand_fonts, signin_page

# Per address, per route, whatever the name: a shared limit with the route's own scope, because @limiter.limit counts
# each URL on its own (the limiter's key_style is "url"), which would give every made-up name a fresh 120.
SIGNIN_PAGE_LIMIT = "120/minute"
# The look: asked again on every load (an owner's change shows straight away), and answered 304 while unchanged.
LOOK_HEADERS = {"Cache-Control": "no-cache", "Cross-Origin-Resource-Policy": "same-origin"}
# A file: kept a year (a changed file is a new URL). The headers middleware adds X-Content-Type-Options: nosniff.
FILE_HEADERS = {"Cache-Control": "public, max-age=31536000, immutable", "Cross-Origin-Resource-Policy": "same-origin"}

router = APIRouter(prefix="/o", include_in_schema=False)


def _look(db: Session, raw: str) -> signin_page.SigninLook:
    short = signin_page.short_name(raw)
    return signin_page.PLAIN if short is None else signin_page.look_for(db, short)


def _matches(if_none_match: str | None, etag: str) -> bool:
    """If-None-Match as a list of tags, compared weakly: a proxy that compresses the answer (nginx's gzip) makes our
    tag weak, so the browser sends it back as W/"…"."""
    return any(tag.strip().removeprefix("W/") == etag for tag in (if_none_match or "").split(","))


def _revalidated(request: Request, body: bytes, media_type: str) -> Response:
    etag = f'"{sha256(body).hexdigest()[:16]}"'
    headers = {**LOOK_HEADERS, "ETag": etag}
    if _matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=headers)
    return Response(content=body, media_type=media_type, headers=headers)


def _file(data: bytes | None, media_type: str) -> Response:
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")
    return Response(content=data, media_type=media_type, headers=FILE_HEADERS)


@router.get("/{short}/theme.css", include_in_schema=False)
@limiter.shared_limit(SIGNIN_PAGE_LIMIT, scope="signin_page:theme.css")
def theme_css(short: str, request: Request, db: Session = Depends(get_db)) -> Response:
    """The organisation's look as CSS; empty for every name without one."""
    return _revalidated(request, _look(db, short).css.encode(), "text/css; charset=utf-8")


@router.get("/{short}/look.json", include_in_schema=False)
@limiter.shared_limit(SIGNIN_PAGE_LIMIT, scope="signin_page:look.json")
def look_json(short: str, request: Request, db: Session = Depends(get_db)) -> Response:
    """What the sign-in page shows besides the CSS: the logo addresses, the welcome line and a bundled font."""
    look = _look(db, short)
    body = {"branded": look.branded, "welcome": look.welcome, "logo_light_url": look.logo_light_url,
            "logo_dark_url": look.logo_dark_url, "font": look.font}
    return _revalidated(request, json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode(),
                        "application/json")


@router.get("/{short}/logo/{name}", include_in_schema=False)
@limiter.shared_limit(SIGNIN_PAGE_LIMIT, scope="signin_page:logo")
def logo(short: str, name: str, request: Request, db: Session = Depends(get_db)) -> Response:
    """/o/<short>/logo/<light|dark>.<hash>.png, as look.json names it."""
    checked, match = signin_page.short_name(short), signin_page.LOGO_NAME.fullmatch(name)
    data = None if checked is None or match is None else signin_page.logo_file(db, checked, match[1], match[2])
    return _file(data, "image/png")


@router.get("/{short}/font/{name}", include_in_schema=False)
@limiter.shared_limit(SIGNIN_PAGE_LIMIT, scope="signin_page:font")
def font(short: str, name: str, request: Request, db: Session = Depends(get_db)) -> Response:
    """/o/<short>/font/<slot>.<hash>.woff2, as theme.css names it, only while the uploaded font is the typeface."""
    checked, match = signin_page.short_name(short), brand_fonts.URL_NAME.fullmatch(name)
    data = None if checked is None or match is None else signin_page.font_file(db, checked, match[1], match[2])
    return _file(data, "font/woff2")
