"""Uploaded fonts for branding (#22): one variable font, or up to four weights (400, 500, 600, 700), per organisation.

Each upload is checked and re-encoded by font_check in a child process with a time and memory limit (fontTools isn't
built for hostile input), stored as WOFF2 in brand_fonts, and served by the first 16 characters of its sha256, so a
changed file is a new URL and each URL can be cached for a year.

At most CONCURRENT_CHECKS children run at once. An upload waits for its turn on the event loop, holding no thread,
for up to QUEUE_SECONDS, and is then told to try again (FontsBusy)."""
import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from contextlib import suppress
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
MAX_OUTPUT = MAX_FILE + 4 * 1024  # what the child may write: its answer line and a WOFF2 of at most MAX_FILE
DECODE_SECONDS = 20  # one check, in its child; a 120 KB font that ties fontTools up for 40 seconds ends here
CONCURRENT_CHECKS = 2  # children at once, so a burst of uploads can't take the server's memory
QUEUE_SECONDS = 5.0  # how long an upload waits for a turn before it is told to try again
TOO_MUCH = "Fonts can use 1.5 MB in all. Remove a weight first."
NO_LICENCE = "Confirm you have the right to use this font."
BUSY = "Another font is being checked. Try again in a moment."
UNAVAILABLE = "Fonts can't be checked on this server right now. Try again later."
CONFLICT = "Another change to the fonts was saved at the same moment. Try again."
# A missing weight uses the nearest file, in this order, so the browser never fakes bold (part 2 decision 6).
NEAREST = {"400": ("400", "500", "600", "700"), "500": ("500", "400", "600", "700"),
           "600": ("600", "700", "500", "400"), "700": ("700", "600", "500", "400")}
URL_NAME = re.compile(r"(400|500|600|700|variable)\.([0-9a-f]{16})\.woff2")  # fullmatch; the route's {name}
# What the child keeps of the server's environment: enough for Python to start (Windows needs SYSTEMROOT), and none
# of Keevah's settings or secrets.
CHILD_ENV = frozenset({"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE"})

log = logging.getLogger(__name__)
_turns: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None


class FontsBusy(Exception):
    """CONCURRENT_CHECKS checks are running and none ended within QUEUE_SECONDS."""


class CheckUnavailable(Exception):
    """The server couldn't start the child (out of processes or memory, or no program to run): its fault, not the
    file's."""


def _command(slot: str) -> list[str]:
    """The packaged app has no Python to run, only the `keevah` program: the launcher's `_fontcheck` command runs
    font_check.main. From source, Python in isolated mode (-I: imports from site-packages only, never from the
    checker's folder or PYTHONPATH) and without writing .pyc files (-B)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "_fontcheck", slot]
    return [sys.executable, "-I", "-B", font_check.__file__, slot]


def _child_env() -> dict[str, str]:
    return {key: value for key, value in os.environ.items() if key.upper() in CHILD_ENV}


def _run(command: list[str], data: bytes) -> tuple[int, bytes]:
    """(exit code, standard output) of the child given `data` on standard input. Ends it and raises FontProblem when
    it runs past DECODE_SECONDS or writes more than MAX_OUTPUT; CheckUnavailable when it can't be started."""
    try:
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env=_child_env(), cwd=tempfile.gettempdir())
    except OSError as exc:
        log.warning("Couldn't start the font check (%s)", exc.strerror or exc)
        raise CheckUnavailable(UNAVAILABLE) from None
    deadline = time.monotonic() + DECODE_SECONDS
    output = bytearray()

    def feed() -> None:
        with suppress(OSError, ValueError):  # the child ended or stopped reading, or was ended (the pipe closed)
            child.stdin.write(data)
            child.stdin.close()

    def drain() -> None:
        while len(output) <= MAX_OUTPUT:
            chunk = child.stdout.read1(64 * 1024)
            if not chunk:
                return
            output.extend(chunk)

    reader = threading.Thread(target=drain, name="font-check-output", daemon=True)
    threading.Thread(target=feed, name="font-check-input", daemon=True).start()
    reader.start()
    try:
        reader.join(DECODE_SECONDS)
        if reader.is_alive():
            log.info("A font upload took over %s seconds to check, and was refused", DECODE_SECONDS)
            raise FontProblem(BAD_FILE)
        if len(output) > MAX_OUTPUT:
            log.warning("The font check wrote more than %s bytes, and was ended", MAX_OUTPUT)
            raise FontProblem(BAD_FILE)
        try:
            code = child.wait(max(0.1, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            log.info("A font upload took over %s seconds to check, and was refused", DECODE_SECONDS)
            raise FontProblem(BAD_FILE) from None
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        reader.join(1)  # its output ends with the child
        for stream in (child.stdin, child.stdout):
            with suppress(OSError, ValueError):
                stream.close()
    return code, bytes(output)


def _usable(slot: str, low: object, high: object, woff2: bytes) -> bool:
    """The child's answer, checked again here: a WOFF2 that passes the same precheck as an upload (its size included),
    and weights that fit the slot (a single weight is its slot; a variable font's range lies within 100 to 900,
    lowest first)."""
    least, most = font_check.WEIGHT_RANGE
    if not all(type(w) is int and least <= w <= most for w in (low, high)):
        return False
    if low > high or (slot != "variable" and not low == high == int(slot)):
        return False
    if woff2[:4] != b"wOF2":
        return False
    try:
        font_check.precheck(woff2)
    except FontProblem:
        return False
    return True


def reencode(data: bytes, slot: str) -> tuple[bytes, int, int]:
    """font_check.reencode in a child process: (the WOFF2 bytes, weight_min, weight_max), or FontProblem, or
    CheckUnavailable. Blocking; check() runs it in a worker thread. The size, signature and declared sizes are
    checked here first, so a file that fails them never reaches fontTools at all."""
    font_check.precheck(data)
    code, output = _run(_command(slot), data)
    head, _, woff2 = output.partition(b"\n")
    try:
        answer = json.loads(head)
    except ValueError:
        answer = None
    answer = answer if isinstance(answer, dict) else {}
    problem = answer.get("problem")
    if code == font_check.PROBLEM_EXIT and isinstance(problem, str) and problem in font_check.MESSAGES:
        raise FontProblem(problem)
    low, high = answer.get("weight_min"), answer.get("weight_max")
    if code != 0 or not _usable(slot, low, high, woff2):
        # The checker answers every bad file with PROBLEM_EXIT and one of its messages: anything else is a fault.
        log.warning("The font check ended without a usable answer (exit %s)", code)
        raise FontProblem(BAD_FILE)
    return woff2, low, high


def _turns_here() -> asyncio.Semaphore:
    """The semaphore for the running event loop: the server has one; each test client has its own."""
    global _turns
    loop = asyncio.get_running_loop()
    if _turns is None or _turns[0] is not loop:
        _turns = (loop, asyncio.Semaphore(CONCURRENT_CHECKS))
    return _turns[1]


async def check(data: bytes, slot: str) -> tuple[bytes, int, int]:
    """reencode in a worker thread, at most CONCURRENT_CHECKS at once. Waiting for a turn holds no thread; after
    QUEUE_SECONDS it raises FontsBusy. A turn ends when its thread does, even if the request is cancelled first."""
    turns = _turns_here()
    try:
        await asyncio.wait_for(turns.acquire(), QUEUE_SECONDS)
    except TimeoutError:
        raise FontsBusy(BUSY) from None
    def finished(done: asyncio.Future) -> None:
        turns.release()
        if not done.cancelled():
            done.exception()  # seen, so a request cancelled meanwhile leaves no "never retrieved" warning

    work = asyncio.ensure_future(asyncio.to_thread(reencode, data, slot))
    work.add_done_callback(finished)
    return await asyncio.shield(work)


def font_of(db: Session, tenant_id: int, slot: str) -> BrandFont | None:
    return db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant_id, BrandFont.slot == slot)).first()


def has_any(db: Session, tenant_id: int) -> bool:
    return db.scalar(select(BrandFont.id).where(BrandFont.tenant_id == tenant_id).limit(1)) is not None


def save(db: Session, tenant_id: int, slot: str, woff2: bytes, wmin: int, wmax: int, filename: str) -> list[str]:
    """Store `woff2` in `slot`, and return the other slots it replaced: a variable font replaces every weight, and a
    weight replaces the variable font. FontProblem(TOO_MUCH), changing nothing, when the organisation's files would
    then pass MAX_TOTAL."""
    replaced = {slot, *(STATIC if slot == "variable" else ("variable",))}
    kept = db.scalar(select(func.coalesce(func.sum(func.length(BrandFont.data)), 0)).where(
        BrandFont.tenant_id == tenant_id, BrandFont.slot.not_in(replaced)))
    if kept + len(woff2) > MAX_TOTAL:
        raise FontProblem(TOO_MUCH)
    gone = []
    for row in db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant_id, BrandFont.slot.in_(replaced),
                                                  BrandFont.slot != slot)):
        gone.append(row.slot)
        db.delete(row)
    row = font_of(db, tenant_id, slot)
    if row is None:
        row = BrandFont(tenant_id=tenant_id, slot=slot)
        db.add(row)
    row.data, row.sha256 = woff2, sha256(woff2).hexdigest()
    row.weight_min, row.weight_max, row.filename, row.updated_at = wmin, wmax, filename, utcnow()
    db.flush()
    return sorted(gone, key=SLOTS.index)


def face_url(tenant_id: int, slot: str, digest: str) -> str:
    return f"/api/branding/font/{tenant_id}/{slot}.{digest[:16]}.woff2"


def _weight(slot: str, low: int, high: int) -> str:
    return f"{low} {high}" if slot == "variable" else slot


def files(db: Session, tenant_id: int, url: Callable[[int, str, str], str] = face_url) -> list[FontFileOut]:
    """The organisation's files in slot order. Reads their sizes, never their bytes. `url(tenant_id, slot, sha256)`
    names each file: the dashboard's route by default, or the public sign-in page's (services/signin_page.py)."""
    found = db.execute(select(BrandFont.slot, BrandFont.sha256, BrandFont.weight_min, BrandFont.weight_max,
                              func.length(BrandFont.data)).where(BrandFont.tenant_id == tenant_id)).all()
    found = sorted((row for row in found if row[0] in SLOTS), key=lambda row: SLOTS.index(row[0]))
    return [FontFileOut(slot=slot, bytes=size, weight=_weight(slot, low, high), url=url(tenant_id, slot, digest))
            for slot, digest, low, high, size in found]


def faces(db: Session, tenant: Tenant, url: Callable[[int, str, str], str] = face_url) -> list[FontFaceOut]:
    """The @font-face list for the organisation's files: one face with its weight range for a variable font, else
    one per weight from 400 to 700, each the nearest file there is. Empty without files. `url` as for files()."""
    found = {f.slot: f for f in files(db, tenant.id, url)}
    if "variable" in found:
        return [FontFaceOut(url=found["variable"].url, weight=found["variable"].weight)]
    if not found:
        return []
    return [FontFaceOut(url=found[next(s for s in NEAREST[weight] if s in found)].url, weight=weight)
            for weight in STATIC]
