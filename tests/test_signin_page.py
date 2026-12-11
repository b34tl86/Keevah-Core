"""Each organisation's sign-in page (#22 part 2): /o/<short name>/theme.css, look.json, the logo and the uploaded font,
public and rate-limited, and the stylesheet link in index.html for first paint. An unknown name, an inactive
organisation, one without branding allowed and one with nothing set all answer the same, so the page never tells
anyone which organisations exist, and nothing an owner sets can break out of CSS or HTML."""
import hashlib
import re
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from sqlalchemy import event

import backend.spa
from backend.models import BrandFont, BrandLogo
from backend.services import brand_logos, branding, signin_page
from backend.services.org_look import look_css
from tests.conftest import SPA_INDEX, make_tenant, set_cookie

PLAIN_JSON = {"branded": False, "welcome": None, "logo_light_url": None, "logo_dark_url": None, "font": None}
NOT_FOUND = b'{"detail":"Not Found"}'
IMMUTABLE = "public, max-age=31536000, immutable"
LIGHT_PNG = b"\x89PNG\r\n\x1a\nacme-light"
DARK_PNG = b"\x89PNG\r\n\x1a\nacme-dark"
FONT = b"wOF2acme-regular"
LINK = '<link rel="stylesheet" href="/o/acme/theme.css" data-org-signin>'


def _tag(body: bytes) -> str:
    return f'"{hashlib.sha256(body).hexdigest()[:16]}"'


@pytest.fixture(autouse=True)
def _forgotten():
    signin_page.forget()
    yield
    signin_page.forget()


@pytest.fixture
def acme(world, db):
    """Harbourline Logistics, reached by the short name "acme", with branding allowed and nothing set."""
    t = world.tenant_a
    t.subdomain = "acme"
    t.branding_allowed = True
    db.commit()
    return t


@pytest.fixture
def warm(client):
    """A visitor who already has the CSRF cookie, so no response sets one (it's random, and would differ)."""
    set_cookie(client, "csrf_token", "test-csrf-token")
    return client


def _logo(db, tenant, variant="light", data=LIGHT_PNG):
    db.add(BrandLogo(tenant_id=tenant.id, variant=variant, content_type="image/png", data=data))
    db.commit()


def _font(db, tenant, slot="400", data=FONT):
    db.add(BrandFont(tenant_id=tenant.id, slot=slot, data=data, sha256=hashlib.sha256(data).hexdigest(),
                     weight_min=int(slot), weight_max=int(slot), filename="Acme Sans.woff2"))
    db.commit()


def _branded(db, tenant, name):
    """Everything an owner can set: a theme, a colour, a typeface, a welcome line and a logo."""
    tenant.theme, tenant.brand_color, tenant.font = "sand", "#1a5fb4", "inter"
    tenant.signin_welcome = f"Welcome to {name}"
    db.commit()
    _logo(db, tenant)


def _headers(resp) -> dict:
    return {k: v for k, v in resp.headers.items() if k != "date"}


@contextmanager
def _statements(engine):
    """Every SQL statement sent while the block runs, as text (the values are bound apart, so not in it)."""
    seen: list[str] = []

    def keep(_conn, _cursor, statement, *_args):
        seen.append(statement)

    event.listen(engine, "before_cursor_execute", keep)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", keep)


def _table(statement: str) -> str:
    return statement.split("FROM", 1)[1].split()[0] if "FROM" in statement else statement


def test_short_name_and_link_tag():
    assert signin_page.short_name("ACME") == "acme"
    assert signin_page.short_name("acme-1") == "acme-1"
    for bad in ("", "bad_name!", "-acme", "acme-", "a" * 64, "acme\n", "ac me", "acme/x", "../acme", "ac.me"):
        assert signin_page.short_name(bad) is None, bad
    assert signin_page.short_name("a" * 63) == "a" * 63
    assert signin_page.link_tag("acme") == LINK


def test_look_for_refuses_a_name_that_was_never_checked(acme, db):
    acme.theme = "slate"
    db.commit()
    assert signin_page.look_for(db, "acme").branded
    assert signin_page.look_for(db, "ACME") is signin_page.PLAIN
    assert signin_page.look_for(db, "acme)}body{x") is signin_page.PLAIN
    assert "ACME" not in signin_page._cache


def test_branded_theme_css(warm, acme, db):
    acme.theme, acme.brand_color = "sand", "#1a5fb4"
    db.commit()
    resp = warm.get("/o/acme/theme.css")
    assert resp.status_code == 200
    assert resp.text == look_css(brand_logos.public(db, acme)) != ""
    assert "--background:" in resp.text and "--primary:" in resp.text
    assert resp.headers["content-type"] == "text/css; charset=utf-8"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["etag"] == _tag(resp.content)
    assert acme.name not in resp.text and "Harbourline" not in resp.text


def test_unknown_inactive_unallowed_and_plain_are_identical(warm, acme, db):
    gone = make_tenant(db, "Gone Ltd", "gone-co")
    gone.branding_allowed, gone.is_active = True, False
    hidden = make_tenant(db, "Hidden Ltd", "hidden-co")
    hidden.branding_allowed = False
    for t in (gone, hidden):
        _branded(db, t, t.name)
    plain = acme  # allowed, nothing set
    for path, body in (("theme.css", b""), ("look.json", None)):
        answers = [warm.get(f"/o/{name}/{path}") for name in ("nobody-here", "gone-co", "hidden-co", plain.subdomain)]
        first = answers[0]
        assert first.status_code == 200
        if body is not None:
            assert first.content == body
        else:
            assert first.json() == PLAIN_JSON
        for resp in answers[1:]:
            assert resp.status_code == first.status_code
            assert resp.content == first.content
            assert _headers(resp) == _headers(first), path
        assert len({r.headers["etag"] for r in answers}) == 1
    assert warm.get("/o/nobody-here/look.json").content == warm.get("/o/hidden-co/look.json").content


def test_every_lookup_does_the_same_work(acme, db, engine, monkeypatch):
    """The same three queries, word for word, and the same work after them (the colours and the CSS, on Keevah's own
    look when there's no usable organisation) for a name nobody has, an inactive or unallowed organisation, one
    allowed with nothing set, and a branded one."""
    gone = make_tenant(db, "Gone Ltd", "gone-co")
    gone.branding_allowed, gone.is_active = True, False
    hidden = make_tenant(db, "Hidden Ltd", "hidden-co")
    plain = make_tenant(db, "Plain Ltd", "plain-co")
    plain.branding_allowed = True
    db.commit()
    for t in (gone, hidden, acme):
        _branded(db, t, t.name)
    _font(db, acme)
    calls: list[str] = []
    real_css, real_colours = signin_page.look_css, branding.colours
    monkeypatch.setattr(signin_page, "look_css", lambda out: calls.append("look_css") or real_css(out))
    monkeypatch.setattr(branding, "colours", lambda org: calls.append("colours") or real_colours(org))
    shapes = {}
    with _statements(engine) as seen:
        for name in ("nobody-here", "gone-co", "hidden-co", "plain-co", "acme"):
            db.expire_all()
            seen.clear()
            calls.clear()
            signin_page.look_for(db, name)
            shapes[name] = (list(seen), list(calls))
    for name, shape in shapes.items():
        assert shape == shapes["acme"], name
    assert [_table(s) for s in shapes["acme"][0]] == ["tenants", "brand_logos", "brand_fonts"]
    assert shapes["acme"][1] == ["colours", "look_css"]
    assert signin_page.look_for(db, "acme").branded


def test_public_lookups_read_only_the_columns_they_need(acme, db, engine):
    """The look and the files read a few columns of the organisation, never its staff directory, its PBX password or
    the rest of the row: nothing is loaded or decoded for a public page that it doesn't show."""
    _branded(db, acme, "Acme")
    acme.font = "uploaded"
    db.commit()
    _font(db, acme)
    with _statements(engine) as seen:
        look = signin_page.look_for(db, "acme")
        assert signin_page.logo_file(db, "acme", "light", look.logo_light_url.split(".")[1]) == LIGHT_PNG
        assert signin_page.font_file(db, "acme", "400", hashlib.sha256(FONT).hexdigest()[:16]) == FONT
    reads = [s for s in seen if "tenants" in s]
    assert len(reads) == 3, seen
    for statement in reads:
        for column in ("staff_directory", "ami_password_enc", "ai_persona_prompt", "tenants.name"):
            assert column not in statement, (column, statement)


def test_every_file_lookup_does_the_same_work(acme, db, engine):
    """A logo or font request runs the same query for a name nobody has, an inactive or unallowed organisation, one
    allowed with nothing set, and a branded one."""
    gone = make_tenant(db, "Gone Ltd", "gone-co")
    gone.branding_allowed, gone.is_active = True, False
    hidden = make_tenant(db, "Hidden Ltd", "hidden-co")
    plain = make_tenant(db, "Plain Ltd", "plain-co")
    plain.branding_allowed = True
    db.commit()
    for t in (gone, hidden, acme):
        _branded(db, t, t.name)
        t.font = "uploaded"
        db.commit()
        _font(db, t)
    for fetch in (lambda name: signin_page.logo_file(db, name, "light", "0" * 16),
                  lambda name: signin_page.font_file(db, name, "400", "0" * 16)):
        shapes = {}
        with _statements(engine) as seen:
            for name in ("nobody-here", "gone-co", "hidden-co", "plain-co", "acme"):
                db.expire_all()
                seen.clear()
                assert fetch(name) is None  # a wrong hash for every name
                shapes[name] = list(seen)
        for name, shape in shapes.items():
            assert shape == shapes["acme"], name
        assert len(shapes["acme"]) == 1


def test_look_json_for_a_branded_org(warm, acme, db):
    acme.signin_welcome = "  Welcome to Acme's reception dashboard  "
    acme.font = "inter"
    db.commit()
    _logo(db, acme)
    resp = warm.get("/o/acme/look.json")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/json"
    assert resp.headers["cache-control"] == "no-cache"
    assert resp.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp.headers["etag"] == _tag(resp.content)
    look = resp.json()
    assert list(look) == ["branded", "welcome", "logo_light_url", "logo_dark_url", "font"]
    assert look["branded"] is True
    assert look["welcome"] == "Welcome to Acme's reception dashboard"
    assert re.fullmatch(r"/o/acme/logo/light\.[0-9a-f]{16}\.png", look["logo_light_url"])
    assert look["logo_light_url"] == f"/o/acme/logo/light.{hashlib.sha256(LIGHT_PNG).hexdigest()[:16]}.png"
    assert look["logo_dark_url"] is None
    assert look["font"] == "inter"
    assert str(acme.id) not in resp.text.replace(look["logo_light_url"], "")

    acme.font = "uploaded"
    db.commit()
    _font(db, acme)
    signin_page.forget()
    assert warm.get("/o/acme/look.json").json()["font"] is None
    css = warm.get("/o/acme/theme.css").text
    assert "@font-face" in css and "/api/" not in css
    assert re.search(r"src:url\(/o/acme/font/400\.[0-9a-f]{16}\.woff2\)", css)
    assert f"/o/acme/font/400.{hashlib.sha256(FONT).hexdigest()[:16]}.woff2" in css


def test_welcome_line_alone_is_branded_and_blank_is_not(warm, acme, db):
    acme.signin_welcome = "   "
    db.commit()
    assert warm.get("/o/acme/look.json").json() == PLAIN_JSON
    acme.signin_welcome = "Hello"
    db.commit()
    signin_page.forget()
    assert warm.get("/o/acme/look.json").json() == {**PLAIN_JSON, "branded": True, "welcome": "Hello"}


def test_if_none_match_gives_304(warm, acme, db):
    acme.theme, acme.signin_welcome = "emerald", "Hi"
    db.commit()
    for path in ("theme.css", "look.json"):
        first = warm.get(f"/o/acme/{path}")
        tag = first.headers["etag"]
        again = warm.get(f"/o/acme/{path}", headers={"If-None-Match": tag})
        assert again.status_code == 304 and again.content == b""
        assert again.headers["etag"] == tag
        assert again.headers["cache-control"] == "no-cache"
        assert again.headers["cross-origin-resource-policy"] == "same-origin"
        assert warm.get(f"/o/acme/{path}", headers={"If-None-Match": '"0000000000000000"'}).status_code == 200
    plain = warm.get("/o/nobody-here/theme.css")
    assert warm.get("/o/nobody-here/theme.css",
                    headers={"If-None-Match": plain.headers["etag"]}).status_code == 304


def test_if_none_match_takes_weak_tags_and_lists(warm, acme, db):
    """A proxy that compresses the answer (nginx's gzip) makes the tag weak, so the browser sends back W/"…"; and
    the header may list several tags."""
    acme.theme, acme.signin_welcome = "emerald", "Hi"
    db.commit()
    other = '"0000000000000000"'
    for path in ("theme.css", "look.json"):
        tag = warm.get(f"/o/acme/{path}").headers["etag"]
        for header in (f"W/{tag}", f"{other}, {tag}", f"W/{other},W/{tag}", f"{tag} ,{other}"):
            again = warm.get(f"/o/acme/{path}", headers={"If-None-Match": header})
            assert again.status_code == 304, header
            assert again.content == b"" and again.headers["etag"] == tag
        for header in (f'{other}, W/"1111111111111111"', tag.strip('"'), f"{tag}x", f"w/{tag}", ""):
            assert warm.get(f"/o/acme/{path}", headers={"If-None-Match": header}).status_code == 200, header


def test_logo_and_font_serving(warm, acme, db):
    _logo(db, acme)
    _logo(db, acme, "dark", DARK_PNG)
    acme.font = "uploaded"
    db.commit()
    _font(db, acme)
    look = warm.get("/o/acme/look.json").json()
    resp = warm.get(look["logo_light_url"])
    assert resp.status_code == 200 and resp.content == LIGHT_PNG
    assert resp.headers["content-type"] == "image/png"
    assert resp.headers["cache-control"] == IMMUTABLE
    assert resp.headers["cross-origin-resource-policy"] == "same-origin"
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert warm.get(look["logo_dark_url"]).content == DARK_PNG

    light = hashlib.sha256(LIGHT_PNG).hexdigest()[:16]
    font = f"400.{hashlib.sha256(FONT).hexdigest()[:16]}.woff2"
    css = warm.get("/o/acme/theme.css").text
    assert f"/o/acme/font/{font}" in css
    served = warm.get(f"/o/acme/font/{font}")
    assert served.status_code == 200 and served.content == FONT
    assert served.headers["content-type"] == "font/woff2"
    assert served.headers["cache-control"] == IMMUTABLE
    assert served.headers["cross-origin-resource-policy"] == "same-origin"

    misses = [
        f"/o/acme/logo/light.{'0' * 16}.png",  # a wrong hash
        f"/o/acme/logo/dark.{light}.png",  # the other variant
        f"/o/acme/logo/light.{light.upper()}.png",
        "/o/acme/logo/light.png",
        f"/o/acme/logo/light.{light}.jpg",
        f"/o/nobody-here/logo/light.{light}.png",  # an unknown name
        f"/o/bad_name!/logo/light.{light}.png",
        f"/o/acme/font/{font.replace('400', '700')}",
        f"/o/acme/font/400.{'0' * 16}.woff2",
        f"/o/nobody-here/font/{font}",
    ]

    def assert_misses(paths):
        for path in paths:
            miss = warm.get(path)
            assert miss.status_code == 404, path
            assert miss.content == NOT_FOUND, path
            assert miss.headers["content-type"] == "application/json", path

    assert_misses(misses)
    acme.is_active = False  # inactive
    db.commit()
    assert_misses([look["logo_light_url"], f"/o/acme/font/{font}"])
    acme.is_active, acme.branding_allowed = True, False  # not allowed
    db.commit()
    assert_misses([look["logo_light_url"], f"/o/acme/font/{font}"])
    acme.branding_allowed = True
    db.commit()
    assert warm.get(look["logo_light_url"]).status_code == 200
    assert warm.get(f"/o/acme/font/{font}").status_code == 200
    acme.font = "inter"  # the file is kept, but it isn't the typeface any more
    db.commit()
    assert_misses([f"/o/acme/font/{font}"])


def test_short_names_are_lower_cased_and_checked(warm, acme, db):
    acme.theme = "slate"
    db.commit()
    upper = warm.get("/o/ACME/theme.css")
    lower = warm.get("/o/acme/theme.css")
    assert upper.status_code == lower.status_code == 200
    assert upper.text == lower.text != ""
    assert upper.headers["etag"] == lower.headers["etag"]
    assert warm.get("/o/Acme/look.json").json()["branded"] is True
    plain = warm.get("/o/nobody-here/theme.css")
    for bad in ("bad_name!", "-acme", "a" * 64):
        resp = warm.get(f"/o/{bad}/theme.css")
        assert resp.status_code == 200 and resp.content == b""
        assert _headers(resp) == _headers(plain)
        assert warm.get(f"/o/{bad}/look.json").json() == PLAIN_JSON


@pytest.mark.parametrize(("path", "short"), [
    ("/o/acme", "acme"), ("/o/ACME/", "acme"), ("/O/ACME/", "acme"), ("/o/acme/forgot-password", "acme"),
    ("/o/acme/set-password?token=x", "acme"), ("/o/nobody-here", "nobody-here"),
])
def test_page_gets_the_stylesheet_link(client, acme, path, short):
    resp = client.get(path, follow_redirects=False)
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")
    assert resp.headers["cache-control"] == "no-cache"
    link = f'<link rel="stylesheet" href="/o/{short}/theme.css" data-org-signin>'
    assert resp.text == SPA_INDEX.replace("</head>", link + "</head>", 1)


@pytest.mark.parametrize("path", ["/o/bad_name!", "/o/", "/o", "/login", "/", "/settings/o/acme", "/oo/acme"])
def test_other_pages_get_no_link(client, path):
    resp = client.get(path, follow_redirects=False)
    assert resp.status_code == 200
    assert "data-org-signin" not in resp.text
    assert resp.text == SPA_INDEX


def test_index_without_a_head_is_served_unchanged(client, monkeypatch, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>Keevah</title><div id=root></div>")
    monkeypatch.setattr(backend.spa, "DIST_DIR", tmp_path)
    resp = client.get("/o/acme")
    assert resp.status_code == 200
    assert resp.text == "<!doctype html><title>Keevah</title><div id=root></div>"


def test_rate_limited_per_address(warm, acme):
    for i in range(120):
        resp = warm.get(f"/o/{'acme' if i % 2 else f'name-{i}'}/theme.css")
        assert resp.status_code == 200, i
    for name in ("acme", "someone-else", "bad_name!"):
        resp = warm.get(f"/o/{name}/theme.css")
        assert resp.status_code == 429, name
        assert int(resp.headers["retry-after"]) > 0
    assert warm.get("/o/acme/look.json").status_code == 200  # each route counts on its own


@pytest.mark.parametrize(("route", "other"), [("logo/light.0000000000000000.png", "font/400.0000000000000000.woff2"),
                                              ("font/400.0000000000000000.woff2", "logo/light.0000000000000000.png")])
def test_file_routes_are_rate_limited_per_address(warm, acme, route, other):
    """The logo and the font route: 120 a minute per address, shared across every name, whatever the answer."""
    for i in range(120):
        resp = warm.get(f"/o/{'acme' if i % 2 else f'name-{i}'}/{route}")
        assert resp.status_code == 404, i
    for name in ("acme", "someone-else", "bad_name!"):
        resp = warm.get(f"/o/{name}/{route}")
        assert resp.status_code == 429, name
        assert int(resp.headers["retry-after"]) > 0
    assert warm.get(f"/o/acme/{other}").status_code == 404  # each route counts on its own


def test_injection_attempts_stay_inert(warm, acme, db):
    acme.brand_color = "#fff;}</style><script>"
    acme.theme = "x</style>"
    acme.font = "x</style>"
    acme.accent_color = "#1a5fb4"  # one real colour, so there is CSS to look at
    acme.signin_welcome = 'Hi</script><script>alert(1)</script>"\\'
    db.commit()
    css = warm.get("/o/acme/theme.css").text
    assert css != "" and "<" not in css and "script" not in css and "\\" not in css
    look = warm.get("/o/acme/look.json").json()
    assert look["welcome"] == 'Hi</script><script>alert(1)</script>"\\'
    assert look["font"] is None


def test_cached_then_forgotten(warm, acme, db):
    acme.signin_welcome = "Old line"
    db.commit()
    first = warm.get("/o/acme/look.json")
    assert first.json()["welcome"] == "Old line"
    acme.signin_welcome = "New line"
    db.commit()
    assert warm.get("/o/acme/look.json").json()["welcome"] == "Old line"
    signin_page.forget()
    second = warm.get("/o/acme/look.json")
    assert second.json()["welcome"] == "New line"
    assert second.headers["etag"] != first.headers["etag"]


def test_a_lookup_overtaken_by_a_save_is_not_cached(acme, db, monkeypatch):
    """A save that lands (and calls forget()) while a lookup is reading: that lookup's answer may be the old row, so
    it is given to its own request but never kept."""
    acme.signin_welcome = "Old line"
    db.commit()
    real = signin_page._lookup

    def overtaken(session, short):
        look = real(session, short)
        signin_page.forget()  # the save committed while this lookup was reading
        return look

    monkeypatch.setattr(signin_page, "_lookup", overtaken)
    assert signin_page.look_for(db, "acme").welcome == "Old line"
    assert "acme" not in signin_page._cache
    monkeypatch.setattr(signin_page, "_lookup", real)
    signin_page.look_for(db, "acme")
    assert "acme" in signin_page._cache  # an undisturbed lookup is kept


def test_cache_expires_and_never_grows_past_its_limit(acme, db, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(signin_page, "time", SimpleNamespace(monotonic=lambda: now[0]))
    acme.signin_welcome = "Old line"
    db.commit()
    assert signin_page.look_for(db, "acme").welcome == "Old line"
    acme.signin_welcome = "New line"
    db.commit()
    now[0] += signin_page.TTL_SECONDS - 1
    assert signin_page.look_for(db, "acme").welcome == "Old line"
    now[0] += 2
    assert signin_page.look_for(db, "acme").welcome == "New line"
    for i in range(signin_page.MAX_CACHED + 5):
        signin_page.look_for(db, f"name-{i}")
        assert len(signin_page._cache) <= signin_page.MAX_CACHED


def test_public_routes_are_not_in_the_api_schema(app):
    assert not any(path.startswith("/o/") for path in app.openapi()["paths"])
