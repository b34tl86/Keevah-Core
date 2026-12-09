"""Uploaded fonts for branding (#22): one variable font, or up to four weights (400, 500, 600, 700), per organisation.

Each upload is checked and re-encoded by font_check in a child process with a time and memory limit (fontTools isn't
built for hostile input), stored as WOFF2 in brand_fonts, and served by the first 16 characters of its sha256, so a
changed file is a new URL and each URL can be cached for a year."""
import json
import logging
import re
import subprocess
import sys
import threading
from hashlib import sha256

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.models import BrandFont, Tenant
from backend.schemas.branding import FontFaceOut, FontFileOut
from backend.services import font_check
from backend.services.font_check import BAD_FILE, MAX_FILE, MAX_SFNT, SLOTS, TOO_BIG, FontProblem  # noqa: F401

STATIC = SLOTS[:4]  # the weights; SLOTS[4] is the variable font
MAX_TOTAL = 1536 * 1024  # all of an organisation's stored files
MAX_BODY = MAX_FILE + 64 * 1024  # a whole upload request, checked by BodyLimit before the form is parsed
DECODE_SECONDS = 20  # one check, in its child; a 120 KB font that ties fontTools up for 40 seconds ends here
TOO_MUCH = "Fonts can use 1.5 MB in all. Remove a weight first."
NO_LICENCE = "Confirm you have the right to use this font."
# A missing weight uses the nearest file, in this order, so the browser never fakes bold (part 2 decision 6).
NEAREST = {"400": ("400", "500", "600", "700"), "500": ("500", "400", "600", "700"),
           "600": ("600", "700", "500", "400"), "700": ("700", "600", "500", "400")}
URL_NAME = re.compile(r"(400|500|600|700|variable)\.([0-9a-f]{16})\.woff2")  # fullmatch; the route's {name}
_CHECKS = threading.BoundedSemaphore(2)  # children at once, so a burst of uploads can't take the server's memory

log = logging.getLogger(__name__)


def _command(slot: str) -> list[str]:
    """-I: the child's imports come from site-packages, never from a folder anyone wrote to; -B: no .pyc files."""
    return [sys.executable, "-I", "-B", font_check.__file__, slot]


def reencode(data: bytes, slot: str) -> tuple[bytes, int, int]:
    """font_check.reencode in a child process: (the WOFF2 bytes, weight_min, weight_max), or FontProblem. Blocking;
    run it in a worker thread. The size, signature and declared sizes are checked here first, so a file that fails
    them never reaches fontTools at all."""
    font_check.precheck(data)
    with _CHECKS:
        try:
            done = subprocess.run(_command(slot), input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=DECODE_SECONDS, check=False)
        except subprocess.TimeoutExpired:  # run() has ended the child
            log.info("A font upload took over %s seconds to check, and was refused", DECODE_SECONDS)
            raise FontProblem(BAD_FILE) from None
    head, _, woff2 = done.stdout.partition(b"\n")
    try:
        answer = json.loads(head)
    except ValueError:
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    if done.returncode == font_check.PROBLEM_EXIT and answer.get("problem") in font_check.MESSAGES:
        raise FontProblem(answer["problem"])
    low, high = answer.get("weight_min"), answer.get("weight_max")
    weights_ok = all(type(w) is int and 1 <= w <= 1000 for w in (low, high))
    if done.returncode != 0 or not weights_ok or not woff2.startswith(b"wOF2") or len(woff2) > MAX_FILE:
        log.info("A font check ended without a usable answer (exit %s)", done.returncode)
        raise FontProblem(BAD_FILE)
    return woff2, low, high


def font_of(db: Session, tenant_id: int, slot: str) -> BrandFont | None:
    return db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant_id, BrandFont.slot == slot)).first()


def has_any(db: Session, tenant_id: int) -> bool:
    return db.scalar(select(BrandFont.id).where(BrandFont.tenant_id == tenant_id).limit(1)) is not None


def save(db: Session, tenant_id: int, slot: str, woff2: bytes, wmin: int, wmax: int, filename: str) -> None:
    """Store `woff2` in `slot`. A variable font replaces every weight, and a weight replaces the variable font.
    FontProblem(TOO_MUCH), changing nothing, when the organisation's files would then pass MAX_TOTAL."""
    replaced = {slot, *(STATIC if slot == "variable" else ("variable",))}
    kept = db.scalar(select(func.coalesce(func.sum(func.length(BrandFont.data)), 0)).where(
        BrandFont.tenant_id == tenant_id, BrandFont.slot.not_in(replaced)))
    if kept + len(woff2) > MAX_TOTAL:
        raise FontProblem(TOO_MUCH)
    for row in db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant_id, BrandFont.slot.in_(replaced),
                                                  BrandFont.slot != slot)):
        db.delete(row)
    row = font_of(db, tenant_id, slot)
    if row is None:
        row = BrandFont(tenant_id=tenant_id, slot=slot)
        db.add(row)
    row.data, row.sha256 = woff2, sha256(woff2).hexdigest()
    row.weight_min, row.weight_max, row.filename, row.updated_at = wmin, wmax, filename, utcnow()
    db.flush()


def face_url(tenant_id: int, slot: str, digest: str) -> str:
    return f"/api/branding/font/{tenant_id}/{slot}.{digest[:16]}.woff2"


def _weight(slot: str, low: int, high: int) -> str:
    return f"{low} {high}" if slot == "variable" else slot


def files(db: Session, tenant_id: int) -> list[FontFileOut]:
    """The organisation's files in slot order. Reads their sizes, never their bytes."""
    found = db.execute(select(BrandFont.slot, BrandFont.sha256, BrandFont.weight_min, BrandFont.weight_max,
                              func.length(BrandFont.data)).where(BrandFont.tenant_id == tenant_id)).all()
    found = sorted((row for row in found if row[0] in SLOTS), key=lambda row: SLOTS.index(row[0]))
    return [FontFileOut(slot=slot, bytes=size, weight=_weight(slot, low, high), url=face_url(tenant_id, slot, digest))
            for slot, digest, low, high, size in found]


def faces(db: Session, tenant: Tenant) -> list[FontFaceOut]:
    """The @font-face list for the organisation's files: one face with its weight range for a variable font, else
    one per weight from 400 to 700, each the nearest file there is. Empty without files."""
    found = {f.slot: f for f in files(db, tenant.id)}
    if "variable" in found:
        return [FontFaceOut(url=found["variable"].url, weight=found["variable"].weight)]
    if not found:
        return []
    return [FontFaceOut(url=found[next(s for s in NEAREST[weight] if s in found)].url, weight=weight)
            for weight in STATIC]
