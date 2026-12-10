"""Checking an uploaded font (#22): accepted only as WOFF2 or WOFF by its signature, its declared sizes checked before
anything decodes it, then decoded with fontTools, cut down to the tables a web font needs (no hinting programs, no
SVG or bitmap glyphs, no signatures, few name records) and written out again as WOFF2. Nothing of the upload is kept
as it came: every kept table is parsed and written afresh, and WOFF metadata and private data are dropped.

fontTools isn't built for hostile input: a crafted 120 KB WOFF2 that passes every size check keeps it busy for 40
seconds. So brand_fonts.reencode runs this file as its own process, the upload on standard input: `python -I -B
font_check.py <slot>` from source, `keevah _fontcheck <slot>` in the packages (packaging/launcher.py). The time limit
is set there, the memory and CPU limits here (_limit_resources). Run that way it imports only the standard library
and fontTools, so keep it free of backend imports."""
import json
import logging
import os
import struct
import sys
from contextlib import suppress
from io import BytesIO

from fontTools.ttLib import TTFont
from fontTools.ttLib.woff2 import WOFF2DirectoryEntry

SLOTS = ("400", "500", "600", "700", "variable")
MAX_FILE = 500 * 1024  # an upload, and the WOFF2 stored from it
MAX_SFNT = 8 * 1024 * 1024  # what the file says it holds once decompressed
MAX_TABLES = 64  # real fonts have under 40; and reading each directory entry copies the rest of the file
MEMORY_LIMIT = 1024 * 1024 * 1024  # the child's address space
CPU_SECONDS = 30  # a backstop; brand_fonts ends the child sooner
PROBLEM_EXIT = 3  # the child's exit code for a FontProblem, its message on standard output

BAD_FILE = "Upload a .woff2 or .woff font file."
TOO_BIG = "The font file must be 500 KB or smaller."
NOT_VARIABLE = "This isn't a variable font. Upload it as a single weight."
IS_VARIABLE = "This is a variable font. Upload it as the variable font."
MESSAGES = frozenset({BAD_FILE, TOO_BIG, NOT_VARIABLE, IS_VARIABLE})

SIGNATURES = (b"wOF2", b"wOFF")
FLAVORS = (b"\x00\x01\x00\x00", b"OTTO", b"true")  # a single TrueType or CFF font; never a collection
WOFF2_HEADER = struct.Struct(">4s4sLHHLLHHLLLLL")  # 48 bytes; totalSfntSize at 16
WOFF_HEADER = struct.Struct(">4s4sLHHLHHLLLLL")  # 44 bytes; totalSfntSize at 16
WOFF_ENTRY = struct.Struct(">4sLLLL")  # tag, offset, compLength, origLength, origChecksum
REQUIRED = ("cmap", "head", "hhea", "hmtx", "maxp", "name", "OS/2", "post")
OUTLINES = (("glyf", "loca"), ("CFF ",), ("CFF2",))
KEPT = frozenset(REQUIRED + ("glyf", "loca", "CFF ", "CFF2", "kern", "GDEF", "GPOS", "GSUB", "BASE", "VORG",
                             "fvar", "gvar", "avar", "STAT", "HVAR", "MVAR", "gasp"))
NAME_IDS = frozenset({0, 1, 2, 3, 4, 5, 6, 13, 14})  # copyright, names, version, licence
WEIGHT_RANGE = (100, 900)  # a variable font's wght axis, as the dashboard's @font-face writes it


class FontProblem(ValueError):
    """The upload can't be used; the message is for the person."""


def precheck(data: bytes) -> None:
    """Before anything decodes the file: its size, its signature and the sizes its header and table directory
    declare, so a decompression bomb is refused unopened. Cheap; the server runs it before starting the child too."""
    if len(data) > MAX_FILE:
        raise FontProblem(TOO_BIG)
    if data[:4] not in SIGNATURES:
        raise FontProblem(BAD_FILE)
    try:
        declared = _woff2_declared(data) if data[:4] == b"wOF2" else _woff_declared(data)
    except FontProblem:
        raise
    except Exception:  # a header or directory cut short or garbled
        raise FontProblem(BAD_FILE) from None
    if declared > MAX_SFNT:
        raise FontProblem(BAD_FILE)


def _woff2_declared(data: bytes) -> int:
    (_sig, flavor, length, num_tables, _reserved, sfnt_size, compressed, _major, _minor, _meta_offset, _meta_length,
     meta_size, _priv_offset, _priv_length) = WOFF2_HEADER.unpack_from(data)
    if flavor not in FLAVORS or length != len(data) or not 0 < num_tables <= MAX_TABLES or sfnt_size > MAX_SFNT:
        raise FontProblem(BAD_FILE)
    rest = data[WOFF2_HEADER.size:]
    stream = original = 0
    for _ in range(num_tables):  # parsed as fontTools parses it, so both see the same directory
        entry = WOFF2DirectoryEntry()
        rest = entry.fromString(rest)
        stream += entry.length  # the decompressed stream holds the tables as stored (some transformed)
        original += entry.origLength
    if compressed > len(rest):
        raise FontProblem(BAD_FILE)
    return max(stream, original) + meta_size  # the header's own total is checked above


def _woff_declared(data: bytes) -> int:
    (_sig, flavor, length, num_tables, _reserved, sfnt_size, _major, _minor, _meta_offset, _meta_length, meta_size,
     _priv_offset, _priv_length) = WOFF_HEADER.unpack_from(data)
    if flavor not in FLAVORS or length != len(data) or not 0 < num_tables <= MAX_TABLES or sfnt_size > MAX_SFNT:
        raise FontProblem(BAD_FILE)
    original = 0
    for i in range(num_tables):
        _tag, offset, comp_length, orig_length, _sum = WOFF_ENTRY.unpack_from(data, WOFF_HEADER.size + i * 20)
        if comp_length > orig_length or offset + comp_length > len(data):
            raise FontProblem(BAD_FILE)
        original += orig_length
    return original + meta_size


def reencode(data: bytes, slot: str) -> tuple[bytes, int, int]:
    """The upload checked and stored as WOFF2: (the WOFF2 bytes, weight_min, weight_max). A variable font's weights
    are its wght axis (within 100 to 900); a single weight's are its slot. Raises FontProblem. Decodes the file in
    this process: the server calls brand_fonts.reencode, which runs this in a child with limits."""
    if slot not in SLOTS:
        raise FontProblem(BAD_FILE)
    precheck(data)
    try:
        font = TTFont(BytesIO(data), recalcTimestamp=False)
        if not all(tag in font for tag in REQUIRED) or not any(all(t in font for t in group) for group in OUTLINES):
            raise FontProblem(BAD_FILE)
        wght = _wght_axis(font)
        if slot == "variable" and wght is None:
            raise FontProblem(NOT_VARIABLE)
        if slot != "variable" and wght is not None:
            raise FontProblem(IS_VARIABLE)
        for tag in font.keys():
            if tag != "GlyphOrder" and tag not in KEPT:  # SVG, bitmaps, DSIG, hinting programs, meta, ...
                del font[tag]
        _dehint(font)
        _cut_names(font)
        font.ensureDecompiled()  # every kept table parsed, so the file is written from fontTools' tables
        font.flavor, font.flavorData = "woff2", None  # None: no WOFF metadata or private data carried over
        out = BytesIO()
        font.save(out)
    except FontProblem:
        raise
    except Exception:  # fontTools raises many kinds for a damaged or hostile file
        raise FontProblem(BAD_FILE) from None
    woff2 = out.getvalue()
    if len(woff2) > MAX_FILE:
        raise FontProblem(TOO_BIG)
    if wght is None:
        return woff2, int(slot), int(slot)
    low, high = (min(max(round(v), WEIGHT_RANGE[0]), WEIGHT_RANGE[1]) for v in wght)
    return woff2, min(low, high), max(low, high)


def _wght_axis(font: TTFont) -> tuple[float, float] | None:
    if "fvar" not in font:
        return None
    return next(((a.minValue, a.maxValue) for a in font["fvar"].axes if a.axisTag == "wght"), None)


def _dehint(font: TTFont) -> None:
    """TrueType hinting is a program the font runs; the tables holding it are gone already, and here every glyph's
    own instructions go, with maxp's room for them."""
    if "glyf" not in font:
        return
    font["glyf"].removeHinting()
    maxp = font["maxp"]
    if maxp.tableVersion == 0x00010000:
        maxp.maxZones, maxp.maxTwilightPoints, maxp.maxStorage = 1, 0, 0
        maxp.maxFunctionDefs = maxp.maxInstructionDefs = maxp.maxStackElements = maxp.maxSizeOfInstructions = 0


def _cut_names(font: TTFont) -> None:
    """Keep name IDs 0 to 6, 13 and 14, and the ones fvar and STAT point at."""
    keep = set(NAME_IDS)
    if "fvar" in font:
        fvar = font["fvar"]
        keep.update(axis.axisNameID for axis in fvar.axes)
        for instance in fvar.instances:
            keep.update((instance.subfamilyNameID, instance.postscriptNameID))
    if "STAT" in font:
        stat = font["STAT"].table
        keep.add(getattr(stat, "ElidedFallbackNameID", None))
        axes, values = getattr(stat, "DesignAxisRecord", None), getattr(stat, "AxisValueArray", None)
        keep.update(axis.AxisNameID for axis in (axes.Axis if axes else None) or ())
        keep.update(value.ValueNameID for value in (values.AxisValue if values else None) or ())
    name = font["name"]
    name.names = [record for record in name.names if record.nameID in keep]


def _limit_resources() -> None:
    """The child's own limits, set before it reads the upload: at most MEMORY_LIMIT of address space and CPU_SECONDS of
    CPU, each lowered to the system's hard limit when that is lower, and a lower priority than the server. A limit
    the system won't set is skipped; the server's time limit still ends the child. Windows has no such limits: there
    the time limit is all there is."""
    if hasattr(os, "nice"):
        with suppress(OSError):
            os.nice(10)
    try:
        import resource
    except ImportError:  # Windows
        return
    for kind, wanted in ((resource.RLIMIT_AS, MEMORY_LIMIT), (resource.RLIMIT_CPU, CPU_SECONDS)):
        with suppress(ValueError, OSError):
            _soft, hard = resource.getrlimit(kind)
            limit = wanted if hard == resource.RLIM_INFINITY or hard < 0 else min(wanted, hard)
            resource.setrlimit(kind, (limit, limit))


def main(argv: list[str]) -> int:
    """The child: the upload on standard input, the slot as the argument. Writes one JSON line, then the WOFF2."""
    _limit_resources()
    logging.disable(logging.CRITICAL)  # a hostile file can make fontTools warn endlessly
    data = sys.stdin.buffer.read(MAX_FILE + 1)
    try:
        woff2, low, high = reencode(data, argv[1] if len(argv) > 1 else "")
    except FontProblem as exc:
        sys.stdout.buffer.write(json.dumps({"problem": str(exc)}).encode() + b"\n")
        return PROBLEM_EXIT
    sys.stdout.buffer.write(json.dumps({"weight_min": low, "weight_max": high}).encode() + b"\n" + woff2)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
