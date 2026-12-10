"""Small fonts made in the tests (#22): no font files are checked in. `make_font` builds a real font with fontTools'
FontBuilder, as WOFF2, WOFF or a plain TrueType file, and can add what an upload must lose: an SVG or DSIG table,
hinting programs, and name records beyond the ones kept."""
from array import array
from io import BytesIO

from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import newTable
from fontTools.ttLib.tables import ttProgram
from fontTools.ttLib.tables._g_l_y_f import Glyph

GLYPHS = (".notdef", "space", "A", "B")
SECRET_NAME = "Designer notes that never leave the upload"  # name ID 9, which the upload drops
FIXED_TIME = 3_900_000_000  # head.created and head.modified (seconds since 1904), so a font is the same every time
SVG_DOC = '<svg xmlns="http://www.w3.org/2000/svg" id="glyph2"><script>alert(1)</script></svg>'


def _box(x0=50, y0=0, x1=450, y1=700) -> Glyph:
    pen = TTGlyphPen(None)
    pen.moveTo((x0, y0))
    pen.lineTo((x0, y1))
    pen.lineTo((x1, y1))
    pen.lineTo((x1, y0))
    pen.closePath()
    return pen.glyph()


def _program(*assembly: str) -> ttProgram.Program:
    program = ttProgram.Program()
    program.fromAssembly(list(assembly))
    return program


def make_font(*, flavor: str | None = "woff2", weight: int = 400, variable: bool = False,
              extra_tables: tuple[str, ...] = (), hinted: bool = False) -> bytes:
    """A four-glyph font. `flavor` is "woff2", "woff" or None (a plain TrueType file). `variable` adds an fvar `wght`
    axis from 100 to 900 and a STAT table, whose names are records past ID 255. `extra_tables` takes "SVG " and "DSIG". `hinted` adds fpgm, prep and
    cvt tables and an instruction program to every outline glyph."""
    fb = FontBuilder(unitsPerEm=1000, isTTF=True)
    fb.setupGlyphOrder(list(GLYPHS))
    fb.setupCharacterMap({0x20: "space", 0x41: "A", 0x42: "B"})
    empty = TTGlyphPen(None).glyph()
    fb.setupGlyf({".notdef": _box(), "space": empty, "A": _box(), "B": _box(100, 0, 400, 650)})
    fb.setupHorizontalMetrics({name: (500, 0 if name == "space" else 50) for name in GLYPHS})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Upload Test", "styleName": "Regular", "designer": SECRET_NAME,
                       "licenseDescription": "Licensed for this test only."})
    fb.setupOS2(usWeightClass=weight, sTypoAscender=800, sTypoDescender=-200, usWinAscent=800, usWinDescent=200)
    fb.setupPost()
    if variable:
        fb.setupFvar(axes=[("wght", 100, 400, 900, "Weight")], instances=[])
        fb.setupStat([{"tag": "wght", "name": "Weight", "values": [
            {"value": 400, "name": "Regular", "flags": 0x2}, {"value": 700, "name": "Bold"}]}])
    if hinted:
        fpgm = fb.font["fpgm"] = newTable("fpgm")
        fpgm.program = _program("PUSHB[ ]", "0", "FDEF[ ]", "POP[ ]", "ENDF[ ]")
        prep = fb.font["prep"] = newTable("prep")
        prep.program = _program("PUSHB[ ]", "1", "POP[ ]")
        cvt = fb.font["cvt "] = newTable("cvt ")
        cvt.values = array("h", [0, 10, 20])
        for name in ("A", "B", ".notdef"):
            fb.font["glyf"][name].program = _program("PUSHB[ ]", "1", "POP[ ]")
        maxp = fb.font["maxp"]
        maxp.maxFunctionDefs, maxp.maxStackElements, maxp.maxSizeOfInstructions = 1, 4, 8
    for tag in extra_tables:
        if tag == "SVG ":
            svg = fb.font["SVG "] = newTable("SVG ")
            svg.docList = [(SVG_DOC, 2, 2)]
        elif tag == "DSIG":
            dsig = fb.font["DSIG"] = newTable("DSIG")
            dsig.ulVersion, dsig.usFlag, dsig.usNumSigs, dsig.signatureRecords = 1, 0, 0, []
        else:
            raise ValueError(tag)
    fb.font["head"].created = fb.font["head"].modified = FIXED_TIME  # the same arguments, the same bytes
    fb.font.recalcTimestamp = False
    fb.font.flavor = flavor
    out = BytesIO()
    fb.font.save(out)
    return out.getvalue()
