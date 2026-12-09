"""Uploaded fonts (#22, themes part 1, task 4): accepted by signature and declared size only, decoded in a child process
with a time and memory limit, stripped and stored as WOFF2, and served by content hash to the organisation alone.
Every font here is made in the test (tests/font_fixtures.py), and so is every hostile one."""
import asyncio
import hashlib
import random
import struct
import sys
import time
import zlib
from io import BytesIO

import brotli
import pytest
from fastapi.testclient import TestClient
from fontTools.ttLib import TTFont
from fontTools.ttLib.sfnt import WOFFFlavorData
from fontTools.ttLib.woff2 import WOFF2DirectoryEntry
from sqlalchemy import select

from backend.models import AuditEvent, BrandFont, Tenant
from backend.services import brand_fonts, font_check
from backend.services.font_check import FontProblem
from tests.conftest import authenticate, make_member, make_tenant
from tests.font_fixtures import FIXED_TIME, SECRET_NAME, SVG_DOC, make_font

H = {"X-CSRF-Token": "test-csrf-token"}
BAD_FILE = "Upload a .woff2 or .woff font file."
TOO_BIG = "The font file must be 500 KB or smaller."
TOO_MUCH = "Fonts can use 1.5 MB in all. Remove a weight first."
NOT_VARIABLE = "This isn't a variable font. Upload it as a single weight."
IS_VARIABLE = "This is a variable font. Upload it as the variable font."
NO_LICENCE = "Confirm you have the right to use this font."
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."
IMMUTABLE = "private, max-age=31536000, immutable"
KEPT_NAMES = {0, 1, 2, 3, 4, 5, 6, 13, 14}


@pytest.fixture
def allowed(db, tenant):
    tenant.branding_allowed = True
    db.commit()
    return tenant


def font_url(tenant, slot="400"):
    return f"/api/tenants/{tenant.id}/branding/font/{slot}"


def upload(client, tenant, slot="400", data=None, *, name="Brand Sans.woff2", licence="true"):
    data = make_font() if data is None else data
    form = {} if licence is None else {"licence_confirmed": licence}
    return client.put(font_url(tenant, slot), headers=H, files={"file": (name, data, "font/woff2")}, data=form)


def rows(db, tenant) -> dict[str, BrandFont]:
    db.expire_all()
    return {r.slot: r for r in db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant.id))}


def events(db, action) -> list[AuditEvent]:
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def me(client, tenant_id=None):
    query = "" if tenant_id is None else f"?tenant_id={tenant_id}"
    return client.get(f"/auth/me{query}").json()["active"]["branding"]


def use_uploaded(client, tenant):
    resp = client.put(f"/api/tenants/{tenant.id}/branding", headers=H, json={"font": "uploaded"})
    assert resp.status_code == 200, resp.text
    return resp


def refused(resp, detail):
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == detail


# ------------------------------------------------------------------ hostile files, made here

def with_sfnt_size(data: bytes, size: int) -> bytes:
    """The header's totalSfntSize (offset 16 in WOFF2 and WOFF) replaced."""
    out = bytearray(data)
    struct.pack_into(">L", out, 16, size)
    return bytes(out)


def woff2_parts(data: bytes) -> tuple[bytes, list[WOFF2DirectoryEntry], bytes]:
    """(header, directory entries, compressed stream and anything after it)."""
    rest = data[48:]
    entries = []
    for _ in range(struct.unpack_from(">H", data, 12)[0]):
        entry = WOFF2DirectoryEntry()
        rest = entry.fromString(rest)
        entries.append(entry)
    return data[:48], entries, rest


def woff2_from(header: bytes, entries, stream: bytes) -> bytes:
    """A WOFF2 put back together, its length and compressed size made to match."""
    directory = b"".join(e.toString() for e in entries)
    out = bytearray(header + directory + stream)
    struct.pack_into(">L", out, 8, len(out))
    struct.pack_into(">L", out, 20, len(stream))
    return bytes(out)


def woff2_brotli_bomb() -> bytes:
    """Honest-looking sizes in the header and directory, and a stream that inflates to 64 MB of zeros."""
    header, entries, _stream = woff2_parts(make_font())
    return woff2_from(header, entries, brotli.compress(bytes(64 << 20), quality=1))


def woff2_lying_directory() -> bytes:
    """A small header size, and a directory that says the name table alone holds 100 MB."""
    header, entries, stream = woff2_parts(make_font())
    for entry in entries:
        if entry.tag == "name":
            entry.origLength = 100 << 20
    return woff2_from(header, entries, stream)


def woff_from(tables: dict[bytes, tuple[bytes, int]]) -> bytes:
    """A WOFF file around raw tables: {tag: (the bytes stored, the declared original length)}."""
    offset = 44 + 20 * len(tables)
    entries, body = b"", b""
    for tag, (stored, orig) in sorted(tables.items()):
        entries += struct.pack(">4sLLLL", tag, offset + len(body), len(stored), orig, 0)
        body += stored + bytes(-len(stored) % 4)
    sfnt_size = 12 + 16 * len(tables) + sum(-(-orig // 4) * 4 for _stored, orig in tables.values())
    header = struct.pack(">4s4sLHHLHHLLLLL", b"wOFF", b"\x00\x01\x00\x00", 44 + len(entries) + len(body),
                         len(tables), 0, sfnt_size, 1, 0, 0, 0, 0, 0, 0)
    return header + entries + body


def plain_tables() -> dict[bytes, bytes]:
    font = TTFont(BytesIO(make_font(flavor=None)))
    return {tag.encode("latin-1"): font.reader[tag] for tag in font.reader.keys()}


def woff_zlib_bomb() -> bytes:
    """The post table says it is about 1 MB; its zlib data inflates to 32 MB."""
    tables = {tag: (raw, len(raw)) for tag, raw in plain_tables().items()}
    tables[b"post"] = (zlib.compress(bytes(32 << 20), 9), 1_000_000)
    return woff_from(tables)


def woff_declaring_200_mb() -> bytes:
    tables = {tag: (raw, len(raw)) for tag, raw in plain_tables().items()}
    tables[b"post"] = (zlib.compress(tables[b"post"][0]), 200 << 20)
    return woff_from(tables)


SVG_TEXT = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


# ------------------------------------------------------------------ what is stored

@pytest.mark.parametrize("flavor", ["woff2", "woff"])
def test_woff2_and_woff_are_both_stored_as_woff2_with_their_hash(owner_client, db, allowed, flavor):
    resp = upload(owner_client, allowed, "400", make_font(flavor=flavor), name=f"Brand.{flavor}")
    assert resp.status_code == 200, resp.text
    row = rows(db, allowed)["400"]
    assert row.data[:4] == b"wOF2"
    assert row.sha256 == hashlib.sha256(row.data).hexdigest()
    assert (row.weight_min, row.weight_max) == (400, 400)
    assert TTFont(BytesIO(row.data)).flavor == "woff2"
    assert resp.json()["fonts"] == [{"slot": "400", "bytes": len(row.data), "weight": "400",
                                     "url": f"/api/branding/font/{allowed.id}/400.{row.sha256[:16]}.woff2"}]
    assert resp.json()["fonts_total_bytes"] == len(row.data)


@pytest.mark.parametrize("flavor", ["woff2", "woff"])
def test_svg_dsig_hinting_and_extra_names_are_stripped(owner_client, db, allowed, flavor):
    data = make_font(flavor=flavor, extra_tables=("SVG ", "DSIG"), hinted=True)
    original = TTFont(BytesIO(data))
    # the fixture has them to lose (fontTools never writes DSIG into a WOFF2, so the WOFF carries it)
    assert {"SVG ", "fpgm", "prep", "cvt "} <= set(original.keys()) and ("DSIG" in original) == (flavor == "woff")
    assert any(getattr(original["glyf"][n], "program", None) for n in original.getGlyphOrder())
    assert 9 in {r.nameID for r in original["name"].names}

    resp = upload(owner_client, allowed, "400", data)
    assert resp.status_code == 200, resp.text
    font = TTFont(BytesIO(rows(db, allowed)["400"].data))
    for tag in ("SVG ", "DSIG", "fpgm", "prep", "cvt "):
        assert tag not in font, tag
    assert not any(getattr(font["glyf"][n], "program", None) for n in font.getGlyphOrder())
    assert font["maxp"].maxFunctionDefs == 0 and font["maxp"].maxSizeOfInstructions == 0
    assert {r.nameID for r in font["name"].names} <= KEPT_NAMES
    assert all(SECRET_NAME not in r.toUnicode() for r in font["name"].names)
    assert font["name"].getDebugName(1) == "Upload Test"  # the family name stays
    assert SVG_DOC.encode() not in rows(db, allowed)["400"].data


def test_a_variable_font_keeps_the_names_its_axes_use(owner_client, db, allowed):
    assert upload(owner_client, allowed, "variable", make_font(variable=True)).status_code == 200
    row = rows(db, allowed)["variable"]
    font = TTFont(BytesIO(row.data))
    assert [a.axisTag for a in font["fvar"].axes] == ["wght"]
    assert font["name"].getDebugName(font["fvar"].axes[0].axisNameID) == "Weight"
    stat = font["STAT"].table
    assert [font["name"].getDebugName(v.ValueNameID) for v in stat.AxisValueArray.AxisValue] == ["Regular", "Bold"]
    assert font["name"].getDebugName(stat.DesignAxisRecord.Axis[0].AxisNameID) == "Weight"
    assert {r.nameID for r in font["name"].names} - KEPT_NAMES  # the records past 255 that fvar and STAT use
    assert (row.weight_min, row.weight_max) == (100, 900)


def test_woff_metadata_and_private_data_are_dropped(owner_client, db, allowed):
    font = TTFont(BytesIO(make_font(flavor=None)))
    font.flavor = "woff"
    font.flavorData = WOFFFlavorData()
    font.flavorData.metaData = b'<?xml version="1.0"?><metadata version="1.0"><credits>secret</credits></metadata>'
    font.flavorData.privData = b"private-bytes-from-the-upload"
    out = BytesIO()
    font.save(out)
    assert upload(owner_client, allowed, "400", out.getvalue(), name="Brand.woff").status_code == 200
    stored = TTFont(BytesIO(rows(db, allowed)["400"].data))
    assert stored.flavorData.metaData is None and stored.flavorData.privData is None


def test_the_same_upload_stores_the_same_bytes(owner_client, db, allowed):
    """No timestamp written in: the hash, and so the URL, only change when the font does."""
    data = make_font()
    upload(owner_client, allowed, "400", data)
    first = rows(db, allowed)["400"].sha256
    upload(owner_client, allowed, "400", data)
    assert rows(db, allowed)["400"].sha256 == first
    assert TTFont(BytesIO(rows(db, allowed)["400"].data))["head"].modified == FIXED_TIME  # the upload's own


# ------------------------------------------------------------------ what is refused

@pytest.mark.parametrize(("name", "data"), [
    pytest.param("x.woff2", make_font(flavor=None), id="a raw TTF"),
    pytest.param("x.woff2", SVG_TEXT, id="SVG text named .woff2"),
    pytest.param("x.woff2", make_font()[:200], id="a WOFF2 cut short"),
    pytest.param("x.woff2", with_sfnt_size(make_font(), 9 * 1024 * 1024), id="a WOFF2 claiming 9 MB"),
    pytest.param("x.woff", with_sfnt_size(make_font(flavor="woff"), 9 * 1024 * 1024), id="a WOFF claiming 9 MB"),
    pytest.param("x.woff2", woff2_lying_directory(), id="a WOFF2 whose directory claims 100 MB"),
    pytest.param("x.woff", woff_declaring_200_mb(), id="a WOFF whose table claims 200 MB"),
    pytest.param("x.woff2", woff2_brotli_bomb(), id="a WOFF2 brotli bomb"),
    pytest.param("x.woff", woff_zlib_bomb(), id="a WOFF zlib bomb"),
    pytest.param("x.woff2", b"", id="empty"),
    pytest.param("x.woff2", b"wOF2", id="a signature alone"),
    pytest.param("x.woff2", b"wOF2" + bytes(range(256)) * 4, id="a signature then junk"),
    pytest.param("x.woff2", make_font()[:4] + b"ttcf" + make_font()[8:], id="a WOFF2 collection"),
])
def test_anything_but_a_whole_woff2_or_woff_is_refused(owner_client, db, allowed, name, data):
    started = time.monotonic()
    refused(upload(owner_client, allowed, "400", data, name=name), BAD_FILE)
    assert time.monotonic() - started < 10
    assert rows(db, allowed) == {}


@pytest.mark.parametrize("data", [woff2_lying_directory(), woff_declaring_200_mb(),
                                  with_sfnt_size(make_font(), 9 * 1024 * 1024)])
def test_declared_sizes_are_refused_before_anything_decodes_them(monkeypatch, data):
    monkeypatch.setattr(brand_fonts, "_command", lambda slot: pytest.fail("the child was started"))
    with pytest.raises(FontProblem, match="Upload a .woff2 or .woff font file."):
        brand_fonts.reencode(data, "400")


@pytest.mark.parametrize("data", [
    b"wOFX" + make_font(flavor="woff")[4:],  # a whole WOFF but for its signature
    b"wOF3" + make_font()[4:],
    b"\x00\x01\x00\x00" + make_font(flavor="woff")[4:],
])
def test_the_signature_decides(data):
    with pytest.raises(FontProblem, match="Upload a .woff2 or .woff font file."):
        font_check.precheck(data)


def test_a_directory_of_65535_tables_is_refused_at_once():
    """Read on the server, before the child: each directory entry must not cost a copy of the whole file."""
    entries = b"\x00\x01" * 65535  # cmap, one byte long, over and over
    body = entries + bytes(300 * 1024)  # 430 KB in all: under the upload limit
    header = struct.pack(">4s4sLHHLLHHLLLLL", b"wOF2", b"\x00\x01\x00\x00", 48 + len(body), 65535, 0, 65535, 1024,
                         1, 0, 0, 0, 0, 0, 0)
    started = time.monotonic()
    with pytest.raises(FontProblem, match="Upload a .woff2 or .woff font file."):
        font_check.precheck(header + body)
    assert time.monotonic() - started < 0.5


def test_a_501_kb_upload_is_refused(owner_client, db, allowed):
    font = make_font()
    refused(upload(owner_client, allowed, "400", font + bytes(501 * 1024 - len(font))), TOO_BIG)
    assert rows(db, allowed) == {}


def test_an_upload_far_over_the_limit_is_refused_by_its_declared_length(owner_client, allowed):
    """Before the form is read: the declared length decides (BodyLimit), as for list uploads."""
    big = BytesIO(bytes(2 * 1024 * 1024))
    resp = owner_client.put(font_url(allowed), headers=H, files={"file": ("big.woff2", big, "font/woff2")},
                            data={"licence_confirmed": "true"})
    assert (resp.status_code, resp.json()["detail"]) == (413, TOO_BIG)


def test_the_organisations_fonts_have_a_total_limit(owner_client, db, allowed, monkeypatch):
    assert upload(owner_client, allowed, "400").status_code == 200
    first = len(rows(db, allowed)["400"].data)
    monkeypatch.setattr(brand_fonts, "MAX_TOTAL", first + 10)
    refused(upload(owner_client, allowed, "700", make_font(weight=700)), TOO_MUCH)
    assert set(rows(db, allowed)) == {"400"}
    assert upload(owner_client, allowed, "400", make_font(weight=500)).status_code == 200  # a replacement fits


def test_a_static_font_in_the_variable_slot_and_a_variable_font_in_a_weight_are_refused(owner_client, db, allowed):
    refused(upload(owner_client, allowed, "variable", make_font()), NOT_VARIABLE)
    refused(upload(owner_client, allowed, "500", make_font(variable=True)), IS_VARIABLE)
    assert rows(db, allowed) == {}


@pytest.mark.parametrize("licence", [None, "false", ""])
def test_the_licence_must_be_confirmed(owner_client, db, allowed, licence):
    refused(upload(owner_client, allowed, "400", licence=licence), NO_LICENCE)
    assert rows(db, allowed) == {} and events(db, "branding.font_uploaded") == []


def test_an_unknown_slot_is_refused(owner_client, allowed):
    assert upload(owner_client, allowed, "800").status_code == 422
    assert owner_client.delete(font_url(allowed, "bold"), headers=H).status_code == 422


# ------------------------------------------------------------------ hostile input never costs more than a 422

def _mutations(base: bytes, count: int, seed: int):
    rng = random.Random(seed)
    for _ in range(count):
        data = bytearray(base)
        roll = rng.random()
        if roll < 0.6:
            for _ in range(rng.randint(1, 8)):
                data[rng.randrange(len(data))] = rng.randrange(256)
        elif roll < 0.8:
            data = data[:rng.randrange(4, len(data))]
        else:
            at = rng.randrange(4, len(data))
            data[at:at] = bytes(rng.randrange(256) for _ in range(rng.randint(1, 64)))
        yield bytes(data)


@pytest.mark.parametrize("flavor", ["woff2", "woff"])
def test_fuzzed_fonts_are_stored_or_refused_cleanly(flavor):
    """In this process, where a stray exception would show: each one is stored or refused, nothing else."""
    for i, data in enumerate(_mutations(make_font(flavor=flavor, hinted=True), 300, seed=22)):
        try:
            woff2, low, high = font_check.reencode(data, "400")
        except FontProblem as exc:
            assert str(exc) in font_check.MESSAGES, (i, exc)
        else:
            assert woff2[:4] == b"wOF2" and (low, high) == (400, 400), i


def test_fuzzed_uploads_get_200_or_422(owner_client, allowed):
    for data in _mutations(make_font(), 8, seed=7):
        assert upload(owner_client, allowed, "400", data).status_code in (200, 422)


def test_a_check_that_runs_too_long_is_ended_and_refused(owner_client, db, allowed, monkeypatch):
    monkeypatch.setattr(brand_fonts, "_command", lambda slot: [sys.executable, "-c", "import time; time.sleep(30)"])
    monkeypatch.setattr(brand_fonts, "DECODE_SECONDS", 0.5)
    started = time.monotonic()
    refused(upload(owner_client, allowed), BAD_FILE)
    assert time.monotonic() - started < 10
    assert rows(db, allowed) == {}


@pytest.mark.parametrize("child", [
    "print('not an answer')",
    "import sys; sys.exit(3)",
    "import sys; print('{\"problem\": \"<b>anything</b>\"}'); sys.exit(3)",  # only the checker's own messages
    "import sys; sys.stdout.buffer.write(b'{\"weight_min\": 400, \"weight_max\": 400}\\n<html>'); sys.exit(0)",
    "import os; os.abort()",
])
def test_a_child_that_answers_wrongly_or_dies_is_a_refusal(owner_client, db, allowed, monkeypatch, child):
    monkeypatch.setattr(brand_fonts, "_command", lambda slot: [sys.executable, "-c", child])
    refused(upload(owner_client, allowed), BAD_FILE)
    assert rows(db, allowed) == {}


def test_the_child_cannot_use_more_than_its_memory_limit():
    import subprocess

    probe = ("import runpy, sys; checker = runpy.run_path(sys.argv[1]); checker['_limit_resources']()\n"
             "try:\n    block = bytearray(2 * 1024 ** 3)\nexcept MemoryError:\n    sys.exit(7)\n")
    done = subprocess.run([sys.executable, "-I", "-B", "-c", probe, font_check.__file__], capture_output=True,
                          timeout=30, check=False)
    assert done.returncode == 7, done.stderr


def test_the_check_runs_off_the_event_loop(owner_client, allowed, monkeypatch):
    real, seen = brand_fonts.reencode, []

    def watched(data, slot):
        try:
            asyncio.get_running_loop()
            seen.append("on the event loop")
        except RuntimeError:
            seen.append("in a worker thread")
        return real(data, slot)

    monkeypatch.setattr(brand_fonts, "reencode", watched)
    assert upload(owner_client, allowed).status_code == 200
    assert seen == ["in a worker thread"]


# ------------------------------------------------------------------ slots

def test_a_variable_upload_replaces_the_weights_and_a_weight_replaces_the_variable(owner_client, db, allowed):
    upload(owner_client, allowed, "400")
    upload(owner_client, allowed, "700", make_font(weight=700))
    assert set(rows(db, allowed)) == {"400", "700"}
    assert upload(owner_client, allowed, "variable", make_font(variable=True)).status_code == 200
    assert set(rows(db, allowed)) == {"variable"}
    resp = upload(owner_client, allowed, "600", make_font(weight=600))
    assert set(rows(db, allowed)) == {"600"}
    assert [f["slot"] for f in resp.json()["fonts"]] == ["600"]


def _store(db, tenant, slot, low=None, high=None):
    weight = 400 if slot == "variable" else int(slot)
    data = f"wOF2 font for {slot}".encode()
    brand_fonts.save(db, tenant.id, slot, data, low or weight, high or weight, f"{slot}.woff2")
    db.commit()
    return f"/api/branding/font/{tenant.id}/{slot}.{hashlib.sha256(data).hexdigest()[:16]}.woff2"


def test_a_missing_weight_uses_the_nearest_file(db, allowed):
    regular, bold = _store(db, allowed, "400"), _store(db, allowed, "700")
    faces = [(f.weight, f.url) for f in brand_fonts.faces(db, allowed)]
    assert faces == [("400", regular), ("500", regular), ("600", bold), ("700", bold)]


@pytest.mark.parametrize(("stored", "used"), [
    # 400 -> [400, 500, 600, 700]; 500 -> [500, 400, 600, 700]; 600 -> [600, 700, 500, 400]; 700 -> [700, 600, 500, 400]
    (("400", "600"), ("400", "400", "600", "600")),
    (("500", "700"), ("500", "500", "700", "700")),
    (("400", "500"), ("400", "500", "500", "500")),
    (("600", "700"), ("600", "600", "600", "700")),
    (("500", "600"), ("500", "500", "600", "600")),
])
def test_each_weight_falls_back_in_its_own_order(db, allowed, stored, used):
    urls = {slot: _store(db, allowed, slot) for slot in stored}
    assert [f.url for f in brand_fonts.faces(db, allowed)] == [urls[slot] for slot in used]


def test_one_weight_serves_all_four(db, allowed):
    only = _store(db, allowed, "600")
    assert [(f.weight, f.url) for f in brand_fonts.faces(db, allowed)] == [(w, only) for w in ("400", "500", "600", "700")]


def test_a_variable_font_is_one_face_with_its_range(db, allowed):
    url = _store(db, allowed, "variable", 300, 800)
    assert [(f.weight, f.url) for f in brand_fonts.faces(db, allowed)] == [("300 800", url)]
    assert brand_fonts.files(db, allowed.id)[0].weight == "300 800"


def test_no_files_no_faces(db, allowed):
    assert brand_fonts.faces(db, allowed) == [] and brand_fonts.files(db, allowed.id) == []


# ------------------------------------------------------------------ choosing it, and /auth/me

def test_after_an_upload_the_uploaded_font_can_be_chosen(owner_client, db, allowed):
    """Task 3 refused it while no file could exist; now there is one."""
    assert upload(owner_client, allowed, "400").status_code == 200
    resp = use_uploaded(owner_client, allowed)
    assert resp.json()["font"] == "uploaded"
    got = owner_client.get(f"/api/tenants/{allowed.id}/branding").json()
    assert [f["slot"] for f in got["fonts"]] == ["400"] and got["fonts_total_bytes"] > 0
    assert got["fonts_total_bytes"] == len(rows(db, allowed)["400"].data)
    branding = me(owner_client)
    assert branding["font"] == "uploaded"
    assert [f["weight"] for f in branding["font_faces"]] == ["400", "500", "600", "700"]
    for face in branding["font_faces"]:
        served = owner_client.get(face["url"])
        assert served.status_code == 200 and served.headers["content-type"] == "font/woff2"


def test_the_url_from_auth_me_serves_the_font_with_long_private_caching(owner_client, db, allowed):
    upload(owner_client, allowed, "400")
    use_uploaded(owner_client, allowed)
    face = me(owner_client)["font_faces"][0]
    served = owner_client.get(face["url"])
    assert served.status_code == 200
    assert served.content == rows(db, allowed)["400"].data
    assert served.headers["content-type"] == "font/woff2"
    assert served.headers["cache-control"] == IMMUTABLE
    assert served.headers["x-content-type-options"] == "nosniff"
    assert served.headers["cross-origin-resource-policy"] == "same-origin"


def test_an_uploaded_font_with_no_files_left_shows_as_fira_sans(owner_client, db, allowed):
    """A stale state (say, a restore without the files): /auth/me never points at faces that don't exist."""
    upload(owner_client, allowed, "400")
    use_uploaded(owner_client, allowed)
    for row in rows(db, allowed).values():
        db.delete(row)
    db.commit()
    branding = me(owner_client)
    assert branding is None or (branding["font"], branding["font_faces"]) == ("fira_sans", [])


# ------------------------------------------------------------------ serving: only to the organisation

def _a_font_url(owner_client, allowed):
    upload(owner_client, allowed, "400")
    use_uploaded(owner_client, allowed)
    return me(owner_client)["font_faces"][0]["url"]


def test_a_wrong_or_stale_hash_and_a_malformed_name_are_404(owner_client, db, allowed):
    link = _a_font_url(owner_client, allowed)
    head, _, _ = link.rpartition("/")
    missing = owner_client.get(f"{head}/400.0000000000000000.woff2")
    assert missing.status_code == 404
    for name in ("400.ABCDEF0123456789.woff2", "800.0123456789abcdef.woff2", "400.0123456789abcde.woff2",
                 "400.0123456789abcdef.woff", "400.0123456789abcdef.woff2.css", "..%2F..%2Fx"):
        resp = owner_client.get(f"{head}/{name}")
        assert resp.status_code == 404 and resp.json() == missing.json(), name
    for tenant_part in ("abc", "-1", "٣", "99999999999999999999999"):
        resp = owner_client.get(f"/api/branding/font/{tenant_part}/{link.rsplit('/', 1)[1]}")
        assert resp.status_code == 404 and resp.json() == missing.json(), tenant_part
    upload(owner_client, allowed, "400", make_font(weight=500))  # new bytes, new hash
    assert owner_client.get(link).status_code == 404
    assert owner_client.get(me(owner_client)["font_faces"][0]["url"]).status_code == 200


def test_a_member_of_one_organisation_gets_404_for_anothers_font(db, app, owner_client, allowed):
    other = make_tenant(db, "Other Org", "other")
    other.branding_allowed = True
    db.commit()
    foreign = _store(db, other, "400")
    assert owner_client.get(foreign).status_code == 404
    assert owner_client.get(foreign).json() == owner_client.get(
        foreign.replace(f"/font/{other.id}/", "/font/99999/")).json()
    person = make_member(db, other, "dana@test.com", "staff")
    assert authenticate(TestClient(app), person).get(foreign).status_code == 200  # its own people do get it


def test_an_operator_gets_any_organisations_font(super_admin_client, db, allowed):
    link = _store(db, allowed, "400")
    assert super_admin_client.get(link).status_code == 200


def test_with_branding_not_allowed_the_font_is_404(owner_client, db, allowed):
    link = _a_font_url(owner_client, allowed)
    allowed.branding_allowed = False
    db.commit()
    assert owner_client.get(link).status_code == 404


def test_signed_out_gets_401(client, db, allowed):
    link = _store(db, allowed, "400")
    assert client.get(link).status_code == 401


# ------------------------------------------------------------------ removing

def test_removing_the_last_file_while_in_use_switches_to_fira_sans(owner_client, db, allowed):
    upload(owner_client, allowed, "400")
    upload(owner_client, allowed, "700", make_font(weight=700))
    use_uploaded(owner_client, allowed)
    resp = owner_client.delete(font_url(allowed, "700"), headers=H)
    assert resp.status_code == 200 and resp.json()["font"] == "uploaded"
    assert [f["slot"] for f in resp.json()["fonts"]] == ["400"]
    resp = owner_client.delete(font_url(allowed, "400"), headers=H)
    assert resp.status_code == 200 and resp.json()["font"] == "fira_sans" and resp.json()["fonts"] == []
    db.refresh(allowed)
    assert allowed.font == "fira_sans"
    branding = me(owner_client)
    assert branding is None or branding["font_faces"] == []
    removed = events(db, "branding.font_removed")
    assert [e.details for e in removed] == [{"slot": "700"}, {"slot": "400", "font": ["uploaded", "fira_sans"]}]


def test_removing_the_last_file_while_another_font_is_chosen_keeps_it(owner_client, db, allowed):
    upload(owner_client, allowed, "400")
    owner_client.put(f"/api/tenants/{allowed.id}/branding", headers=H, json={"font": "inter"})
    owner_client.delete(font_url(allowed, "400"), headers=H)
    db.refresh(allowed)
    assert allowed.font == "inter"
    assert events(db, "branding.font_removed")[0].details == {"slot": "400"}


def test_removing_a_slot_with_no_file_records_nothing(owner_client, db, allowed):
    resp = owner_client.delete(font_url(allowed, "500"), headers=H)
    assert resp.status_code == 200 and events(db, "branding.font_removed") == []


# ------------------------------------------------------------------ audit, permissions, tenancy

def test_an_upload_is_audited_with_the_licence_confirmation_and_the_hash(owner_client, db, allowed):
    name = "Brand‮ Sans " + "x" * 200 + ".woff2"
    assert upload(owner_client, allowed, "400", name=name).status_code == 200
    row = rows(db, allowed)["400"]
    (event,) = events(db, "branding.font_uploaded")
    assert event.details["slot"] == "400" and event.details["licence_confirmed"] is True
    assert event.details["sha256"] == row.sha256 and event.details["bytes"] == len(row.data)
    filename = event.details["filename"]
    assert len(filename) == 100 and filename.startswith("Brand Sans xxx") and row.filename == filename
    assert event.target_type == "tenant" and event.target_id == str(allowed.id) and event.tenant_id == allowed.id


def test_the_filename_loses_control_and_direction_characters():
    from backend.routers.branding import _clean_filename

    assert _clean_filename("Brand\x07\x1b Sans‮\n\x85.woff2 ") == "Brand Sans.woff2"
    assert _clean_filename(None) == "" and len(_clean_filename("x" * 300)) == 100


def test_a_refused_upload_is_not_audited(owner_client, db, allowed):
    upload(owner_client, allowed, "400", SVG_TEXT)
    assert events(db, "branding.font_uploaded") == []


def test_not_allowed_refuses_upload_and_removal(owner_client, db, allowed):
    upload(owner_client, allowed, "400")
    allowed.branding_allowed = False
    db.commit()
    for resp in (upload(owner_client, allowed, "700", make_font(weight=700)),
                 owner_client.delete(font_url(allowed, "400"), headers=H)):
        assert resp.status_code == 403 and resp.json()["detail"] == NOT_ALLOWED
    assert set(rows(db, allowed)) == {"400"}


def test_a_manager_without_the_capability_gets_403(manager_client, db, allowed):
    assert upload(manager_client, allowed, "400").status_code == 403
    assert manager_client.delete(font_url(allowed, "400"), headers=H).status_code == 403
    assert rows(db, allowed) == {}


def test_an_admin_of_another_organisation_gets_404(outsider_client, db, allowed):
    assert upload(outsider_client, allowed, "400").status_code == 404
    assert rows(db, allowed) == {}


def test_deleting_an_organisation_removes_its_fonts(db, allowed):
    _store(db, allowed, "400")
    tenant_id = allowed.id
    db.delete(allowed)
    db.commit()
    assert db.scalars(select(BrandFont).where(BrandFont.tenant_id == tenant_id)).all() == []
    assert db.get(Tenant, tenant_id) is None


def test_settings_never_read_the_font_bytes(owner_client, db, allowed):
    from sqlalchemy import event

    upload(owner_client, allowed, "400")
    seen = []
    engine = db.get_bind()
    listener = lambda conn, cursor, statement, *a: seen.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert brand_fonts.files(db, allowed.id) and brand_fonts.faces(db, allowed)
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    selects = [s for s in seen if "brand_fonts" in s]
    assert selects and all("brand_fonts.data" not in s.replace("length(brand_fonts.data)", "") for s in selects)
