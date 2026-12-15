"""The sign-in page's settings (#22 part 2, task 3): the welcome line, the link, the audit, a save showing on the public
page at once, and invites that link to the organisation's own set-password page."""
from hashlib import sha256

import pytest
from sqlalchemy import select

from backend.config import settings
from backend.models import AuditEvent
from backend.routers import invites
from backend.schemas.branding import BAD_WELCOME
from backend.services import brand_fonts, security_mail, signin_page, verification_codes
from backend.services.verification_codes import INVITE, INVITE_TTL

H = {"X-CSRF-Token": "test-csrf-token"}
BASE = "https://k.example"
PLAIN = {"branded": False, "welcome": None, "logo_light_url": None, "logo_dark_url": None, "font": None}


@pytest.fixture(autouse=True)
def _forgotten():
    signin_page.forget()
    yield
    signin_page.forget()


@pytest.fixture
def acme(db, tenant):
    tenant.subdomain = "acme"
    tenant.branding_allowed = True
    db.commit()
    return tenant


def url(t):
    return f"/api/tenants/{t.id}/branding"


def put(client, t, **extra):
    return client.put(url(t), headers=H, json={"brand_color": None, "email_footer": None, **extra})


def events(db, action):
    db.expire_all()
    return db.scalars(select(AuditEvent).where(AuditEvent.action == action).order_by(AuditEvent.id)).all()


def test_welcome_line_round_trips_with_the_link(owner_client, acme, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "")
    assert put(owner_client, acme, signin_welcome="  Welcome to Acme  ").status_code == 200
    got = owner_client.get(url(acme)).json()
    assert got["signin_welcome"] == "Welcome to Acme"
    assert got["signin_path"] == "/o/acme" and got["signin_url"] is None
    monkeypatch.setattr(settings, "public_base_url", BASE)
    assert owner_client.get(url(acme)).json()["signin_url"] == "https://k.example/o/acme"


def test_a_subdomain_that_cant_be_a_short_name_has_no_link(owner_client, db, acme):
    acme.subdomain = "Bad_Name!"
    db.commit()
    got = owner_client.get(url(acme)).json()
    assert got["signin_path"] is None and got["signin_url"] is None


@pytest.mark.parametrize("bad", ["x" * 121, "a\nb", "a\u2028b", "a\u202eb"])
def test_a_bad_welcome_line_is_refused(owner_client, acme, bad):
    resp = put(owner_client, acme, signin_welcome=bad)
    assert resp.status_code == 422
    assert BAD_WELCOME in resp.text


def test_a_body_without_the_welcome_line_leaves_it_and_blank_clears_it(owner_client, acme):
    put(owner_client, acme, signin_welcome="Hello")
    assert put(owner_client, acme).status_code == 200
    assert owner_client.get(url(acme)).json()["signin_welcome"] == "Hello"
    assert put(owner_client, acme, signin_welcome="").status_code == 200
    assert owner_client.get(url(acme)).json()["signin_welcome"] is None


def test_the_welcome_line_is_audited_once_and_only_when_changed(owner_client, db, acme):
    put(owner_client, acme, signin_welcome="Hello")
    put(owner_client, acme, signin_welcome="Hello")  # a no-op
    rows = events(db, "branding.signin_changed")
    assert len(rows) == 1
    assert rows[0].details == {"changes": {"signin_welcome": [None, "Hello"]}}
    assert events(db, "branding.theme_changed") == []


def test_a_save_of_theme_and_welcome_writes_both_audits(owner_client, db, acme):
    assert put(owner_client, acme, theme="sand", signin_welcome="Hi").status_code == 200
    assert len(events(db, "branding.theme_changed")) == 1
    assert len(events(db, "branding.signin_changed")) == 1


def test_a_save_shows_on_the_public_page_at_once(owner_client, client, acme):
    first = client.get("/o/acme/look.json")
    put(owner_client, acme, signin_welcome="Fresh line")
    second = client.get("/o/acme/look.json")
    assert second.json()["welcome"] == "Fresh line"
    assert second.headers["etag"] != first.headers["etag"]


def test_a_logo_upload_and_removal_show_at_once(owner_client, client, acme):
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "PNG")
    assert client.get("/o/acme/look.json").json()["logo_light_url"] is None
    r = owner_client.put(f"{url(acme)}/logo/light", headers=H, files={"file": ("l.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200, r.text
    assert client.get("/o/acme/look.json").json()["logo_light_url"].startswith("/o/acme/logo/light.")
    assert owner_client.delete(f"{url(acme)}/logo/light", headers=H).status_code == 200
    assert client.get("/o/acme/look.json").json()["logo_light_url"] is None


def test_a_super_admin_turning_branding_off_shows_at_once(owner_client, super_admin_client, client, acme):
    put(owner_client, acme, signin_welcome="Hi")
    assert client.get("/o/acme/look.json").json()["welcome"] == "Hi"
    r = super_admin_client.put(f"/api/tenants/{acme.id}", headers=H, json={"branding_allowed": False})
    assert r.status_code == 200, r.text
    assert client.get("/o/acme/look.json").json() == PLAIN


def test_a_super_admin_switching_the_organisation_off_shows_at_once(owner_client, super_admin_client, client, acme):
    put(owner_client, acme, theme="sand", signin_welcome="Hi")
    assert client.get("/o/acme/look.json").json()["welcome"] == "Hi"
    assert client.get("/o/acme/theme.css").content != b""
    assert super_admin_client.delete(f"/api/tenants/{acme.id}", headers=H).status_code == 204
    assert client.get("/o/acme/look.json").json() == PLAIN
    assert client.get("/o/acme/theme.css").content == b""


def test_a_font_upload_and_removal_show_at_once(owner_client, client, acme, monkeypatch):
    """A new file in the typeface's slot is a new address on the page at once; removing the last one drops it."""
    checked = iter([b"wOF2first-file", b"wOF2second-file"])
    monkeypatch.setattr(brand_fonts, "reencode", lambda data, slot: (next(checked), 400, 400))

    def upload():
        r = owner_client.put(f"{url(acme)}/font/400", headers=H, data={"licence_confirmed": "true"},
                             files={"file": ("Acme Sans.woff2", b"wOF2anything", "font/woff2")})
        assert r.status_code == 200, r.text

    def address(data):
        return f"/o/acme/font/400.{sha256(data).hexdigest()[:16]}.woff2"

    upload()
    assert put(owner_client, acme, font="uploaded").status_code == 200
    assert address(b"wOF2first-file") in client.get("/o/acme/theme.css").text
    upload()
    css = client.get("/o/acme/theme.css").text
    assert address(b"wOF2second-file") in css and address(b"wOF2first-file") not in css
    assert owner_client.delete(f"{url(acme)}/font/400", headers=H).status_code == 200
    assert "@font-face" not in client.get("/o/acme/theme.css").text


def test_a_renamed_short_name_shows_at_once(owner_client, super_admin_client, client, acme):
    put(owner_client, acme, signin_welcome="Hi")
    assert client.get("/o/acme/look.json").json()["welcome"] == "Hi"
    r = super_admin_client.put(f"/api/tenants/{acme.id}", headers=H, json={"subdomain": "acme2"})
    assert r.status_code == 200, r.text
    assert client.get("/o/acme/look.json").json()["welcome"] is None
    assert client.get("/o/acme2/look.json").json()["welcome"] == "Hi"


def test_a_manager_without_branding_manage_gets_403(manager_client, acme):
    assert put(manager_client, acme, signin_welcome="Hi").status_code == 403


def _invite_link(db, user, tenant, monkeypatch):
    token = verification_codes.issue_link(db, user, INVITE, INVITE_TTL, target=str(tenant.id))
    db.commit()
    sent = []
    monkeypatch.setattr(security_mail, "send_invite", lambda config, to, link, *a, **k: sent.append(link) or True)
    invites.deliver(db.get_bind(), token)
    return sent, token


@pytest.mark.parametrize("allowed, active, page", [(True, True, "/o/acme/set-password"),
                                                  (False, True, "/set-password"),
                                                  (True, False, "/set-password")])
def test_an_invite_links_to_the_organisations_own_page_only_while_branded(db, owner, acme, invites_on, monkeypatch,
                                                                         allowed, active, page):
    monkeypatch.setattr(settings, "public_base_url", BASE)
    acme.branding_allowed, acme.is_active = allowed, active
    db.commit()
    sent, token = _invite_link(db, owner, acme, monkeypatch)
    assert sent == [f"{BASE}{page}#token={token}"]
