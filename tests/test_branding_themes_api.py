"""Themes per organisation (#22), part 1 task 3: theme, accent, sidebar and typeface saved and sent with /auth/me."""
import pytest
from sqlalchemy import select

from backend.models import AuditEvent
from backend.services import branding
from backend.services.branding import contrast
from tests.conftest import make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
NOT_ALLOWED = "A super admin needs to allow branding for this organisation."


def url(tenant):
    return f"/api/tenants/{tenant.id}/branding"


def events(db, action):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def me_branding(client):
    return client.get("/auth/me").json()["active"]["branding"]


@pytest.fixture
def allowed(db, tenant):
    tenant.branding_allowed = True
    db.commit()
    return tenant


def test_the_new_columns_default_to_the_keevah_theme_with_no_overrides(db):
    t = make_tenant(db, "Fresh", "fresh")
    db.refresh(t)
    assert (t.theme, t.accent_color, t.sidebar_color, t.font, t.signin_welcome) == ("keevah", None, None, "fira_sans", None)


def test_colours_read_the_real_columns(db, allowed):
    """A real Tenant row, so a misspelt column name in colours() fails here."""
    allowed.brand_color, allowed.accent_color, allowed.sidebar_color = "#ffd200", "#112233", "#445566"
    allowed.theme = "high_contrast"
    db.commit()
    c = branding.colours(allowed)
    assert c.color_light == branding.for_white_text("#ffd200", "high_contrast")
    assert c.color_sidebar == branding.for_sidebar("#445566", "high_contrast")
    assert c.accent_light == branding.accent_light("#112233", "high_contrast")
    assert c.accent_dark == branding.accent_dark("#112233", "high_contrast")


def test_theme_accent_sidebar_and_font_round_trip_with_the_adjusted_colours(owner_client, allowed):
    body = {"brand_color": "#ffcc00", "email_footer": None, "theme": "emerald", "accent_color": "#FFEE88",
            "sidebar_color": "#abc", "font": "inter"}
    resp = owner_client.put(url(allowed), headers=H, json=body)
    assert resp.status_code == 200, resp.text
    got = owner_client.get(url(allowed)).json()
    assert (got["theme"], got["accent_color"], got["sidebar_color"], got["font"]) == ("emerald", "#ffee88", "#aabbcc", "inter")
    assert got["accent_light"] == branding.accent_light("#ffee88", "emerald")
    assert got["accent_dark"] == branding.accent_dark("#ffee88", "emerald")
    assert got["color_light"] == branding.for_white_text("#ffcc00", "emerald")
    assert got["color_sidebar"] == branding.for_sidebar("#aabbcc", "emerald")
    assert got["fonts"] == [] and got["fonts_total_bytes"] == 0


def test_auth_me_carries_the_theme_font_and_adjusted_colours(owner_client, allowed):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#ffcc00", "theme": "slate", "accent_color": "#ffee88",
                                                     "font": "noto_sans"})
    b = me_branding(owner_client)
    assert b["theme"] == "slate" and b["font"] == "noto_sans" and b["font_faces"] == []
    assert b["color_light"] == branding.for_white_text("#ffcc00", "slate")
    assert b["color_dark"] == branding.for_dark_text("#ffcc00", "slate")
    assert b["accent_light"] == branding.accent_light("#ffee88", "slate")
    assert b["accent_dark"] == branding.accent_dark("#ffee88", "slate")


def test_a_v1_21_0_organisation_sees_no_change(owner_client, db, allowed):
    allowed.brand_color = "#ffd200"
    db.commit()
    b = me_branding(owner_client)
    assert b["color_light"] == branding.for_white_text("#ffd200")
    assert b["color_dark"] == branding.for_dark_text("#ffd200")
    assert b["color_sidebar"] == branding.for_sidebar("#ffd200")
    assert b["theme"] == "keevah" and b["font"] == "fira_sans"
    assert b["accent_light"] is None and b["accent_dark"] is None and b["font_faces"] == []
    settings = owner_client.get(url(allowed)).json()
    assert settings["color_light"] == b["color_light"] and settings["theme"] == "keevah" and settings["accent_color"] is None


def test_a_theme_change_recomputes_the_colours_for_the_new_surfaces(owner_client, allowed):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#ffd200"})
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#ffd200", "theme": "high_contrast"})
    light = me_branding(owner_client)["color_light"]
    assert light == branding.for_white_text("#ffd200", "high_contrast")
    assert contrast(light, "#ffffff") >= 7


def test_an_old_clients_body_leaves_theme_accent_sidebar_and_font_alone(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"theme": "sand", "accent_color": "#336699", "sidebar_color": "#223344",
                                                     "font": "ibm_plex_sans"})
    resp = owner_client.put(url(allowed), headers=H, json={"brand_color": "#123456", "email_footer": None})
    assert resp.status_code == 200
    db.refresh(allowed)
    assert (allowed.theme, allowed.accent_color, allowed.sidebar_color, allowed.font) == (
        "sand", "#336699", "#223344", "ibm_plex_sans")
    assert allowed.brand_color == "#123456"
    owner_client.put(url(allowed), headers=H, json={"theme": "emerald"})  # brand still follows part 1's rule
    db.refresh(allowed)
    assert allowed.brand_color is None and allowed.theme == "emerald"
    assert (allowed.accent_color, allowed.sidebar_color, allowed.font) == ("#336699", "#223344", "ibm_plex_sans")


def test_a_blank_accent_or_sidebar_clears_it(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"accent_color": "#336699", "sidebar_color": "#223344"})
    owner_client.put(url(allowed), headers=H, json={"accent_color": "", "sidebar_color": None})
    db.refresh(allowed)
    assert allowed.accent_color is None and allowed.sidebar_color is None


@pytest.mark.parametrize("body", [
    {"theme": "neon"}, {"theme": None}, {"font": "comic_sans"}, {"font": None}, {"accent_color": "red"},
    {"sidebar_color": "#12345"}, {"theme": 3},
])
def test_a_bad_theme_font_or_colour_is_refused(owner_client, db, allowed, body):
    assert owner_client.put(url(allowed), headers=H, json=body).status_code == 422
    db.refresh(allowed)
    assert (allowed.theme, allowed.font, allowed.accent_color, allowed.sidebar_color) == ("keevah", "fira_sans", None, None)


def test_the_uploaded_font_needs_a_file_first(owner_client, db, allowed):
    resp = owner_client.put(url(allowed), headers=H, json={"font": "uploaded"})
    assert resp.status_code == 422 and "Upload a font file first." in resp.text
    db.refresh(allowed)
    assert allowed.font == "fira_sans"


def test_an_uploaded_font_with_no_files_reads_as_fira_sans_and_saves_as_it_is(owner_client, db, allowed):
    # A restored backup (or a hand edit) can leave font="uploaded" with no files: /auth/me already falls back.
    allowed.font = "uploaded"
    db.commit()
    got = owner_client.get(url(allowed)).json()
    assert got["font"] == "fira_sans" and got["fonts"] == []
    assert me_branding(owner_client) is None or me_branding(owner_client)["font"] == "fira_sans"
    # A save that leaves the typeface as stored isn't refused; only a change to the uploaded font needs a file.
    resp = owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "email_footer": None, "font": "uploaded"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["font"] == "fira_sans"
    db.refresh(allowed)
    assert allowed.brand_color == "#336699"


def test_not_allowed_refuses_the_change_and_keeps_the_stored_values(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "theme": "slate", "accent_color": "#ffee88"})
    allowed.branding_allowed = False
    db.commit()
    resp = owner_client.put(url(allowed), headers=H, json={"theme": "sand"})
    assert resp.status_code == 403 and resp.json()["detail"] == NOT_ALLOWED
    assert me_branding(owner_client) is None
    got = owner_client.get(url(allowed)).json()
    assert got["theme"] == "slate" and got["accent_color"] == "#ffee88"


def test_a_theme_only_organisation_gets_branding_in_auth_me(owner_client, allowed):
    assert me_branding(owner_client) is None
    owner_client.put(url(allowed), headers=H, json={"theme": "sand"})
    b = me_branding(owner_client)
    assert b is not None and b["theme"] == "sand" and b["color_light"] is None and b["logo_light_url"] is None


@pytest.mark.parametrize("body", [{"accent_color": "#336699"}, {"font": "inter"}])
def test_an_accent_only_or_font_only_organisation_gets_branding_too(owner_client, allowed, body):
    owner_client.put(url(allowed), headers=H, json=body)
    assert me_branding(owner_client) is not None


def test_theme_changes_are_audited_once_with_only_the_changed_fields(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"theme": "slate", "accent_color": "#336699"})
    (event,) = events(db, "branding.theme_changed")
    assert event.details["changes"] == {"theme": ["keevah", "slate"], "accent_color": [None, "#336699"]}
    assert events(db, "tenant.branding_updated") == []


def test_a_no_op_audits_nothing(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"theme": "keevah", "font": "fira_sans"})
    owner_client.put(url(allowed), headers=H, json={})
    assert events(db, "branding.theme_changed") == [] and events(db, "tenant.branding_updated") == []


def test_a_save_changing_the_brand_and_the_theme_writes_both_events(owner_client, db, allowed):
    owner_client.put(url(allowed), headers=H, json={"brand_color": "#336699", "theme": "sand"})
    (brand,) = events(db, "tenant.branding_updated")
    (theme,) = events(db, "branding.theme_changed")
    assert brand.details["changes"] == {"brand_color": [None, "#336699"]}
    assert theme.details["changes"] == {"theme": ["keevah", "sand"]}


def test_a_manager_without_the_capability_gets_403(manager_client, db, allowed):
    resp = manager_client.put(url(allowed), headers=H, json={"theme": "sand"})
    assert resp.status_code == 403
    db.refresh(allowed)
    assert allowed.theme == "keevah"
