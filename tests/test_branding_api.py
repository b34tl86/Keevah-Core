"""Branding per organisation (#22), task 3: the settings API, logo upload and serving, and branding in /auth/me."""
import time
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import select

from backend.models import AuditEvent, BrandLogo
from backend.services import brand_logos, branding
from tests.conftest import add_membership, authenticate, make_member, make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."


def image(fmt="PNG", size=(40, 20), colour=(200, 30, 30)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, colour).save(out, format=fmt)
    return out.getvalue()


def audit(db, action="tenant.branding_updated") -> AuditEvent | None:
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id.desc())).first()


@pytest.fixture
def allowed(db, tenant):
    tenant.branding_allowed = True
    db.commit()
    return tenant


def url(tenant, path=""):
    return f"/api/tenants/{tenant.id}/branding{path}"


def upload(client, tenant, variant, data, name="logo.png", mime="image/png"):
    return client.put(url(tenant, f"/logo/{variant}"), headers=H, files={"file": (name, data, mime)})


def test_a_colour_and_footer_round_trip_with_both_theme_colours_computed(owner_client, allowed):
    resp = owner_client.put(url(allowed), headers=H, json={"brand_color": "#FFCC00", "email_footer": "  Thanks!  "})
    assert resp.status_code == 200, resp.text
    got = owner_client.get(url(allowed)).json()
    assert got["allowed"] is True
    assert got["brand_color"] == "#ffcc00" and got["email_footer"] == "Thanks!"
    assert got["color_light"] == branding.for_white_text("#ffcc00") != "#ffcc00"
    assert got["color_dark"] == branding.for_dark_text("#ffcc00")
    assert got["logo_light_url"] is None and got["logo_dark_url"] is None


def test_a_short_colour_is_stored_in_full_and_blank_clears(owner_client, allowed, db):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#369", "email_footer": "x"})
    db.refresh(allowed)
    assert allowed.brand_color == "#336699"
    owner_client.put(url(allowed), headers=H, json={"brand_color": "", "email_footer": ""})
    db.refresh(allowed)
    assert (allowed.brand_color, allowed.email_footer) == (None, None)


@pytest.mark.parametrize("body", [
    {"brand_color": "red"}, {"brand_color": "#12345"}, {"brand_color": "#gggggg"},
    {"email_footer": "two\nlines"}, {"email_footer": "tab\there"}, {"email_footer": "x" * 201},
    {"email_footer": "Acme ‮evil"}, {"email_footer": "Acme ⁦x⁩"},
    {"surprise": 1},
])
def test_a_bad_colour_or_footer_is_refused(owner_client, allowed, body):
    assert owner_client.put(url(allowed), headers=H, json=body).status_code == 422


def test_a_footer_of_200_characters_is_fine(owner_client, allowed):
    assert owner_client.put(url(allowed), headers=H, json={"email_footer": "x" * 200}).status_code == 200


def test_not_allowed_refuses_every_change_but_keeps_what_is_stored(owner_client, db, tenant):
    tenant.branding_allowed, tenant.brand_color, tenant.email_footer = True, "#336699", "Hello"
    db.commit()
    assert upload(owner_client, tenant, "light", image()).status_code == 200
    tenant.branding_allowed = False
    db.commit()

    for resp in (owner_client.put(url(tenant), headers=H, json={"brand_color": "#000000"}),
                 upload(owner_client, tenant, "dark", image()),
                 owner_client.delete(url(tenant, "/logo/light"), headers=H)):
        assert resp.status_code == 403 and resp.json()["detail"] == NOT_ALLOWED
    me = owner_client.get("/auth/me").json()
    assert me["active"]["branding"] is None
    got = owner_client.get(url(tenant)).json()
    assert got["allowed"] is False and got["brand_color"] == "#336699" and got["email_footer"] == "Hello"
    assert got["logo_light_url"] is not None
    assert owner_client.get("/api/branding/logo/light").status_code == 404


def test_auth_me_carries_the_branding(owner_client, allowed):
    assert owner_client.get("/auth/me").json()["active"]["branding"] is None  # allowed, nothing set
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#ffcc00"})
    upload(owner_client, allowed, "light", image())
    brand = owner_client.get("/auth/me").json()["active"]["branding"]
    assert brand["color_light"] == branding.for_white_text("#ffcc00")
    assert brand["color_dark"] == branding.for_dark_text("#ffcc00")
    assert brand["logo_light_url"].startswith(f"/api/branding/logo/light?tenant_id={allowed.id}&v=")
    assert brand["logo_dark_url"] is None


def test_a_footer_alone_shows_nothing_on_the_dashboard(owner_client, allowed):
    owner_client.put(url(allowed), headers=H, json={"email_footer": "Hello"})
    assert owner_client.get("/auth/me").json()["active"]["branding"] is None


@pytest.mark.parametrize(("fmt", "mime"), [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_png_jpeg_and_webp_are_stored_as_png(owner_client, allowed, db, fmt, mime):
    assert upload(owner_client, allowed, "light", image(fmt), "logo.bin", mime).status_code == 200
    stored = db.scalars(select(BrandLogo).where(BrandLogo.tenant_id == allowed.id)).one()
    assert stored.content_type == "image/png" and stored.data.startswith(b"\x89PNG")
    reread = Image.open(BytesIO(stored.data))
    assert reread.format == "PNG" and reread.mode == "RGBA" and reread.size == (40, 20)
    served = owner_client.get("/api/branding/logo/light")
    assert served.status_code == 200 and served.content == stored.data
    assert served.headers["content-type"] == "image/png"
    assert served.headers["cache-control"] == "private, max-age=86400"
    assert served.headers["x-content-type-options"] == "nosniff"


def test_metadata_is_dropped(owner_client, allowed, db):
    out = BytesIO()
    meta = Image.Image.getexif(Image.new("RGB", (4, 4)))
    meta[270] = "secret description"
    Image.new("RGB", (4, 4)).save(out, format="JPEG", exif=meta)
    assert upload(owner_client, allowed, "light", out.getvalue(), mime="image/jpeg").status_code == 200
    stored = db.scalars(select(BrandLogo)).one()
    assert b"secret description" not in stored.data and not Image.open(BytesIO(stored.data)).getexif()


SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><rect width="10" height="10"/></svg>'


@pytest.mark.parametrize(("name", "data", "mime"), [
    ("logo.svg", SVG, "image/svg+xml"),
    ("logo.png", SVG, "image/png"),  # named and typed as a PNG, but it is SVG
    ("logo.png", b"not an image at all", "image/png"),
    ("logo.png", b"", "image/png"),
    ("logo.png", image("PNG")[:40], "image/png"),  # cut short
    ("logo.gif", image("GIF"), "image/gif"),
    ("logo.png", image("PNG", size=(2500, 10)), "image/png"),  # too wide
    ("logo.png", image("PNG", size=(10, 2001)), "image/png"),
])
def test_an_unusable_file_is_refused(owner_client, allowed, db, name, data, mime):
    assert upload(owner_client, allowed, "light", data, name, mime).status_code == 422
    assert db.scalars(select(BrandLogo)).all() == []


def test_a_300_kb_file_is_refused(owner_client, allowed):
    big = image("PNG") + b"\0" * (300 * 1024)
    resp = upload(owner_client, allowed, "light", big)
    assert resp.status_code == 422 and "256 KB" in resp.json()["detail"]


def test_exactly_2000_pixels_is_fine(owner_client, allowed):
    assert upload(owner_client, allowed, "dark", image("PNG", size=(2000, 4))).status_code == 200


def test_the_version_in_the_url_changes_after_a_re_upload(owner_client, allowed):
    first = upload(owner_client, allowed, "light", image()).json()["logo_light_url"]
    time.sleep(0.01)
    second = upload(owner_client, allowed, "light", image()).json()["logo_light_url"]
    assert first != second and first.split("?")[0] == second.split("?")[0]
    assert owner_client.get("/auth/me").json()["active"]["branding"]["logo_light_url"] == second


def test_one_logo_per_variant_and_delete_removes_it(owner_client, allowed, db):
    upload(owner_client, allowed, "light", image())
    upload(owner_client, allowed, "light", image(colour=(0, 0, 255)))
    upload(owner_client, allowed, "dark", image())
    assert len(db.scalars(select(BrandLogo)).all()) == 2
    resp = owner_client.delete(url(allowed, "/logo/light"), headers=H)
    assert resp.status_code == 200 and resp.json()["logo_light_url"] is None and resp.json()["logo_dark_url"]
    assert owner_client.get("/api/branding/logo/light").status_code == 404
    assert owner_client.get("/api/branding/logo/dark").status_code == 200
    assert owner_client.delete(url(allowed, "/logo/light"), headers=H).status_code == 200  # nothing left: no harm


def test_an_unknown_variant_is_refused(owner_client, allowed):
    assert upload(owner_client, allowed, "sepia", image()).status_code == 422
    assert owner_client.get("/api/branding/logo/sepia").status_code == 422


def test_no_logo_is_a_404(owner_client, allowed):
    assert owner_client.get("/api/branding/logo/light").status_code == 404


def _two_orgs(db, allowed):
    """`allowed` (A) and a second allowed organisation (B), each with a differently coloured light logo."""
    other = make_tenant(db, "Other Org", "other")
    other.branding_allowed = True
    db.commit()
    for org, colour in ((allowed, (200, 0, 0)), (other, (0, 0, 200))):
        db.add(BrandLogo(tenant_id=org.id, variant="light", content_type="image/png",
                         data=brand_logos.reencode(image(colour=colour))))
    db.commit()
    return other


def _my_logo_url(client, tenant_id):
    return client.get(f"/auth/me?tenant_id={tenant_id}").json()["active"]["branding"]["logo_light_url"]


def test_the_logo_url_from_auth_me_serves_the_active_organisations_logo(db, app, allowed):
    other = _two_orgs(db, allowed)
    person = make_member(db, allowed, "dana@test.com", "owner")
    add_membership(db, person, other, "staff")
    mine = authenticate(TestClient(app), person)
    for org in (allowed, other):
        link = _my_logo_url(mine, org.id)
        assert f"tenant_id={org.id}" in link
        assert mine.get(link).content == brand_logos.logo_of(db, org.id, "light").data
    assert mine.get(_my_logo_url(mine, other.id)).content != mine.get(_my_logo_url(mine, allowed.id)).content


def test_a_member_of_one_organisation_gets_404_for_anothers_logo_url(db, app, allowed):
    other = _two_orgs(db, allowed)
    person = make_member(db, allowed, "dana@test.com", "owner")
    mine = authenticate(TestClient(app), person)
    foreign = f"/api/branding/logo/light?tenant_id={other.id}&v=1"
    missing = mine.get("/api/branding/logo/light?tenant_id=99999&v=1")
    assert mine.get(foreign).status_code == 404 and missing.status_code == 404
    assert mine.get(foreign).json() == missing.json()


def test_an_operator_with_an_organisation_active_gets_its_logo(db, super_admin_client, allowed):
    other = _two_orgs(db, allowed)
    link = _my_logo_url(super_admin_client, other.id)
    assert super_admin_client.get(link).content == brand_logos.logo_of(db, other.id, "light").data
    assert super_admin_client.get("/api/branding/logo/light").status_code == 404  # none named


def test_a_manager_without_the_capability_gets_403(manager_client, allowed):
    assert manager_client.get(url(allowed)).status_code == 403
    assert manager_client.put(url(allowed), headers=H, json={"brand_color": "#336699"}).status_code == 403
    assert upload(manager_client, allowed, "light", image()).status_code == 403
    assert manager_client.delete(url(allowed, "/logo/light"), headers=H).status_code == 403


def test_an_admin_and_an_operator_can_manage(admin_client, super_admin_client, allowed):
    assert admin_client.put(url(allowed), headers=H, json={"brand_color": "#336699"}).status_code == 200
    assert super_admin_client.put(url(allowed), headers=H, json={"brand_color": "#663399"}).status_code == 200
    assert super_admin_client.get(url(allowed)).json()["brand_color"] == "#663399"


def test_a_manager_given_the_capability_can_manage(app, db, allowed, owner_client):
    person = make_member(db, allowed, "brander@test.com", "manager")
    owner_client.put(f"/api/tenants/{allowed.id}/members/{person.id}", headers=H,
                     json={"extra_caps": ["branding.manage"]})
    assert authenticate(TestClient(app), person).get(url(allowed)).status_code == 200


def test_colour_and_footer_changes_are_audited_once_and_only_when_changed(owner_client, allowed, db):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "email_footer": "Hello"})
    event = audit(db)
    assert event.details["changes"] == {"brand_color": [None, "#336699"], "email_footer": [None, "Hello"]}
    assert event.target_id == str(allowed.id) and event.tenant_id == allowed.id
    count = len(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.branding_updated")).all())
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "email_footer": "Hello"})
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.branding_updated")).all()) == count
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "email_footer": "Bye"})
    assert audit(db).details["changes"] == {"email_footer": ["Hello", "Bye"]}


def test_logo_changes_are_audited(owner_client, allowed, db):
    upload(owner_client, allowed, "dark", image())
    assert audit(db).details["changes"] == {"logo_dark": "changed"}
    owner_client.delete(url(allowed, "/logo/dark"), headers=H)
    assert audit(db).details["changes"] == {"logo_dark": "removed"}
    count = len(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.branding_updated")).all())
    owner_client.delete(url(allowed, "/logo/dark"), headers=H)  # nothing to remove: nothing to record
    assert len(db.scalars(select(AuditEvent).where(AuditEvent.action == "tenant.branding_updated")).all()) == count


# ------------------------------------------------------------ final review fixes

def test_auth_me_and_settings_carry_the_sidebar_colour(owner_client, allowed):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#ffd200"})
    brand = owner_client.get("/auth/me").json()["active"]["branding"]
    assert brand["color_sidebar"] == branding.for_sidebar("#ffd200") == "#695500"
    assert owner_client.get(url(allowed)).json()["color_sidebar"] == "#695500"


def test_a_large_photo_is_stored_downscaled_to_fit_320_by_80(owner_client, allowed, db):
    # photo-like: soft detail everywhere, which a lossless full-size PNG would blow up to megabytes
    photo = Image.effect_noise((120, 90), 60).convert("RGB").resize((2000, 1500), Image.Resampling.BICUBIC)
    out = BytesIO()
    photo.save(out, format="JPEG", quality=50)  # about 205 KB; about 1.3 MB as a full-size PNG
    assert len(out.getvalue()) <= brand_logos.MAX_BYTES  # the input itself is accepted
    assert upload(owner_client, allowed, "light", out.getvalue(), mime="image/jpeg").status_code == 200
    stored = db.scalars(select(BrandLogo)).one()
    img = Image.open(BytesIO(stored.data))
    assert img.size[0] <= 320 and img.size[1] <= 80
    assert abs(img.size[0] / img.size[1] - 2000 / 1500) < 0.05  # aspect kept
    assert len(stored.data) <= brand_logos.MAX_STORED_BYTES


def test_a_small_logo_is_not_enlarged(owner_client, allowed, db):
    assert upload(owner_client, allowed, "light", image(size=(40, 20))).status_code == 200
    assert Image.open(BytesIO(db.scalars(select(BrandLogo)).one().data)).size == (40, 20)


def test_a_logo_still_too_big_once_downscaled_is_refused_clearly(owner_client, allowed, db, monkeypatch):
    monkeypatch.setattr(brand_logos, "MAX_STORED_BYTES", 50)
    resp = upload(owner_client, allowed, "light", image(size=(400, 100)))
    assert resp.status_code == 422 and resp.json()["detail"] == brand_logos.TOO_DETAILED
    assert db.scalars(select(BrandLogo)).all() == []


def test_logo_urls_never_read_the_image_bytes(owner_client, allowed, db):
    from sqlalchemy import event
    upload(owner_client, allowed, "light", image())
    seen = []
    engine = db.get_bind()
    listener = lambda conn, cursor, statement, *a: seen.append(statement)  # noqa: E731
    event.listen(engine, "before_cursor_execute", listener)
    try:
        assert brand_logos.urls(db, allowed.id)["light"] is not None
    finally:
        event.remove(engine, "before_cursor_execute", listener)
    selects = [s for s in seen if "brand_logos" in s]
    assert selects and all("brand_logos.data" not in s for s in selects)


def test_a_corrupt_stored_colour_does_not_break_auth_me(owner_client, allowed, db):
    upload(owner_client, allowed, "light", image())
    allowed.brand_color = "red;}x"
    db.commit()
    resp = owner_client.get("/auth/me")
    assert resp.status_code == 200
    brand = resp.json()["active"]["branding"]
    assert brand["color_light"] is None and brand["color_sidebar"] is None and brand["logo_light_url"]
    got = owner_client.get(url(allowed))
    assert got.status_code == 200 and got.json()["color_light"] is None
