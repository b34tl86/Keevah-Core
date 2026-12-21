"""Branded call emails (#22): the organisation's colour, logo (inline) and footer line, only when branding is allowed."""
import base64
from email import message_from_bytes, policy

import pytest

from backend.config import settings
from backend.models import BrandLogo
from backend.services import email_service
from backend.services.branding import EmailBrand, InlineImage, email_brand, for_white_text
from backend.services.email_service import SmtpConfig, _sync_send_email, deliver_call_summary, format_call_email
from backend.services.themes import THEMES
from tests.conftest import make_call_log, make_member

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
CONFIG = SmtpConfig(host="smtp.example.com", port=587, username="u", password="p",
                    from_email="calls@example.com", use_tls=True)


@pytest.fixture(autouse=True)
def _no_server_from_env(monkeypatch):
    monkeypatch.setattr(settings, "smtp_host", None)


def brand_tenant(db, tenant, *, allowed=True, color="#ff8800", footer="Acme Ltd, 1 High St", logo=True):
    tenant.branding_allowed, tenant.brand_color, tenant.email_footer = allowed, color, footer
    if logo:
        db.add(BrandLogo(tenant_id=tenant.id, variant="light", content_type="image/png", data=PNG))
    db.commit()
    return tenant


def test_a_brand_puts_its_colour_logo_and_footer_in_the_html(db, tenant):
    brand_tenant(db, tenant)
    brand = email_brand(db, tenant)
    assert brand.logo == InlineImage("brand-logo", PNG, "image/png")
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert f"background: {for_white_text('#ff8800')}" in html
    assert 'src="cid:brand-logo"' in html and f'alt="{tenant.name}"' in html
    assert tenant.name in html and "Acme Ltd, 1 High St" in html


def test_the_built_message_carries_the_logo_as_a_related_png(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, *a, **k): ...
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def starttls(self, **k): ...
        def login(self, *a): ...
        def send_message(self, msg): sent.append(msg)

    monkeypatch.setattr(email_service.smtplib, "SMTP", FakeSMTP)
    ok, why = _sync_send_email(CONFIG, "ann@x.test", "Hi", "t", '<img src="cid:brand-logo">',
                               inline_images=[InlineImage("brand-logo", PNG, "image/png")])
    assert ok, why
    msg = message_from_bytes(sent[0].as_bytes(), policy=policy.default)
    images = [p for p in msg.walk() if p.get_content_type() == "image/png"]
    assert len(images) == 1 and images[0]["Content-ID"] == "<brand-logo>"
    assert images[0].get_content() == PNG
    assert msg.get_body(("html",)).get_content().strip() == '<img src="cid:brand-logo">'


def test_without_branding_the_html_is_what_it_always_was(db, tenant):
    call = make_call_log(db, tenant)
    plain = format_call_email(tenant, call)
    assert format_call_email(tenant, call, brand=None) == plain
    assert "background: #0f172a" in plain[2] and "cid:" not in plain[2]


def test_no_brand_when_branding_is_not_allowed_even_with_stored_values(db, tenant):
    brand_tenant(db, tenant, allowed=False)
    assert email_brand(db, tenant) is None


def test_no_brand_when_nothing_is_set(db, tenant):
    brand_tenant(db, tenant, color=None, footer=None, logo=False)
    assert email_brand(db, tenant) is None


def test_a_footer_alone_still_brands_the_email_in_the_default_colour(db, tenant):
    brand_tenant(db, tenant, color=None, logo=False)
    brand = email_brand(db, tenant)
    assert brand == EmailBrand(color="#0f172a", footer="Acme Ltd, 1 High St", logo=None)
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert "cid:" not in html and "Acme Ltd, 1 High St" in html


def test_a_footer_with_markup_is_escaped(db, tenant):
    brand_tenant(db, tenant, footer="<script>alert(1)</script>")
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=email_brand(db, tenant))
    assert "<script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_an_organisation_name_with_quotes_stays_inside_the_alt_attribute(db, tenant):
    brand_tenant(db, tenant)
    tenant.name = 'Acme" onerror="x'
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=email_brand(db, tenant))
    assert 'alt="Acme&quot; onerror=&quot;x"' in html


# ------------------------------------------------------------ every sender passes the brand on

@pytest.fixture
def outbox(monkeypatch):
    sent = []

    def fake_send(config, to, subject, text, html, timeout=12, attachments=None, inline_images=None):
        sent.append({"to": to, "html": html, "images": inline_images})
        return True, ""

    monkeypatch.setattr(email_service, "_sync_send_email", fake_send)
    monkeypatch.setattr(email_service, "resolve_smtp_config", lambda db, tenant=None: CONFIG)
    return sent


def test_the_summary_email_is_branded_and_sends_the_logo(db, tenant, outbox):
    brand_tenant(db, tenant)
    tenant.notification_email = "desk@x.test"
    db.commit()
    assert deliver_call_summary(db, tenant, make_call_log(db, tenant))[0]
    assert outbox[0]["images"] == [InlineImage("brand-logo", PNG, "image/png")]
    assert "cid:brand-logo" in outbox[0]["html"]


def test_a_member_share_is_branded(db, tenant, outbox):
    brand_tenant(db, tenant)
    ok, _ = email_service.send_call_to_member(db, tenant, make_call_log(db, tenant), CONFIG, "m@x.test", "Ann",
                                              details=True, summary=True, transcript=False,
                                              intended={"type": "member", "id": 1, "name": "Ann"})
    assert ok and "Acme Ltd, 1 High St" in outbox[0]["html"] and outbox[0]["images"]


def test_department_notes_are_branded(db, tenant, outbox):
    brand_tenant(db, tenant)
    tenant.department_options = {"billing": {"notes_email": "bill@x.test", "send_notes": "always"}}  # before #74
    call = make_call_log(db, tenant)
    db.commit()
    email_service.send_transfer_notes_job(tenant.id, call.id, [("billing", None, False)], db_engine=db.get_bind())
    assert outbox and "cid:brand-logo" in outbox[0]["html"] and outbox[0]["images"]


def test_the_return_call_message_is_branded(db, tenant, outbox):
    brand_tenant(db, tenant)
    make_member(db, tenant, "a@example.com", "staff", extension="201")
    call = make_call_log(db, tenant, return_call={"extension": "201", "outcome": "message"})
    email_service.send_return_call_message_job(tenant.id, call.id, db_engine=db.get_bind())
    assert outbox and "cid:brand-logo" in outbox[0]["html"] and outbox[0]["images"]


def test_an_unbranded_organisation_sends_no_images(db, tenant, outbox):
    tenant.notification_email = "desk@x.test"
    db.commit()
    deliver_call_summary(db, tenant, make_call_log(db, tenant))
    assert outbox[0]["images"] is None and "cid:" not in outbox[0]["html"]


# ------------------------------------------------------------ final review: dark header band, spec-literal layout

DARK_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNgYGD4DwABBAEAwS2OUAAAAABJRU5ErkJggg==")


def test_the_header_band_uses_the_dark_background_logo_when_there_is_one(db, tenant):
    brand_tenant(db, tenant)
    db.add(BrandLogo(tenant_id=tenant.id, variant="dark", content_type="image/png", data=DARK_PNG))
    db.commit()
    brand = email_brand(db, tenant)
    assert brand.logo == InlineImage("brand-logo", DARK_PNG, "image/png") and not brand.logo_on_plate
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert "background: #ffffff; border-radius" not in html


def test_a_light_logo_alone_sits_on_a_white_plate_in_the_header_band(db, tenant):
    brand_tenant(db, tenant)
    brand = email_brand(db, tenant)
    assert brand.logo_on_plate
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert 'src="cid:brand-logo"' in html and "background: #ffffff; border-radius: 6px" in html


def test_the_logo_replaces_the_keevah_label_and_the_band_has_bgcolor_for_outlook(db, tenant):
    brand_tenant(db, tenant)
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=email_brand(db, tenant))
    header = html[html.index("<td bgcolor="):html.index("</td>", html.index("<td bgcolor="))]
    assert f'bgcolor="{for_white_text("#ff8800")}"' in header
    assert "Keevah AI Receptionist" not in header and "cid:brand-logo" in header


def test_without_a_logo_the_branded_header_keeps_the_label(db, tenant):
    brand_tenant(db, tenant, logo=False)
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=email_brand(db, tenant))
    assert ">Keevah AI Receptionist</div>" in html


def test_the_unbranded_header_is_byte_for_byte_the_old_one(db, tenant):
    _, _, html = format_call_email(tenant, make_call_log(db, tenant))
    assert 'color: #94a3b8;">Keevah AI Receptionist</div>' in html and "bgcolor" not in html


def test_the_footer_line_goes_above_keevahs_footer_in_html_and_plain_text(db, tenant):
    brand_tenant(db, tenant)
    call = make_call_log(db, tenant)
    _, text, html = format_call_email(tenant, call, brand=email_brand(db, tenant), sent_by="Ann")
    assert html.index("Acme Ltd, 1 High St") < html.index("Sent by Ann from Keevah")
    assert "Acme Ltd, 1 High St" in text and text.index("Acme Ltd, 1 High St") < text.index("Sent by Ann from Keevah")


def test_a_corrupt_stored_colour_does_not_break_the_email(db, tenant):
    brand_tenant(db, tenant, color="not-a-colour")
    brand = email_brand(db, tenant)
    assert brand.color == "#0f172a" and brand.logo is not None
    format_call_email(tenant, make_call_log(db, tenant), brand=brand)


# ------------------------------------------------------------ themes (#22): call emails take the theme's colours

def test_a_theme_without_a_brand_colour_heads_the_email_in_the_theme_primary(db, tenant, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://k.example.com")
    brand_tenant(db, tenant, color=None, footer=None, logo=False)
    tenant.theme = "emerald"
    db.commit()
    primary = THEMES["emerald"]["light"]["primary"]
    brand = email_brand(db, tenant)
    assert brand.color == primary and brand.link_color == primary
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert f"background: {primary}" in html and f'style="color: {primary};">View in Keevah' in html


def test_a_brand_colour_on_high_contrast_is_adjusted_for_that_theme(db, tenant):
    brand_tenant(db, tenant)
    tenant.theme = "high_contrast"
    db.commit()
    brand = email_brand(db, tenant)
    expected = for_white_text("#ff8800", "high_contrast")
    assert brand.color == expected and brand.link_color == expected
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert f"background: {expected}" in html


def test_keevah_theme_with_only_a_brand_colour_is_the_v1_21_email(db, tenant, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://k.example.com")
    brand_tenant(db, tenant, footer=None, logo=False)
    tenant.theme = "keevah"
    db.commit()
    brand = email_brand(db, tenant)
    assert brand.color == for_white_text("#ff8800") and brand.link_color == "#1d4ed8"
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    assert f"background: {for_white_text('#ff8800')}" in html and 'style="color: #1d4ed8;">View in Keevah' in html


def test_keevah_theme_with_nothing_set_is_an_unbranded_email(db, tenant):
    brand_tenant(db, tenant, color=None, footer=None, logo=False)
    tenant.theme = "keevah"
    db.commit()
    assert email_brand(db, tenant) is None
    call = make_call_log(db, tenant)
    assert format_call_email(tenant, call, brand=email_brand(db, tenant)) == format_call_email(tenant, call)


@pytest.mark.parametrize("theme", ["keevah", "emerald", "high_contrast"])
def test_no_brand_when_not_allowed_whatever_the_theme(db, tenant, theme):
    brand_tenant(db, tenant, allowed=False)
    tenant.theme = theme
    db.commit()
    assert email_brand(db, tenant) is None


def test_a_brand_colour_beats_the_theme_primary_in_header_and_link(db, tenant, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://k.example.com")
    brand_tenant(db, tenant, footer=None, logo=False)
    tenant.theme = "emerald"
    db.commit()
    expected = for_white_text("#ff8800", "emerald")
    assert expected != THEMES["emerald"]["light"]["primary"]
    brand = email_branding = email_brand(db, tenant)
    assert brand.color == expected and brand.link_color == expected
    _, _, html = format_call_email(tenant, make_call_log(db, tenant), brand=email_branding)
    assert f"background: {expected}" in html and f'style="color: {expected};">View in Keevah' in html


@pytest.mark.parametrize("theme", ["no_such_theme", ""])
def test_an_unknown_theme_behaves_like_keevah(db, tenant, theme, monkeypatch):
    monkeypatch.setattr(settings, "public_base_url", "https://k.example.com")
    brand_tenant(db, tenant, footer=None, logo=False)
    tenant.theme = theme
    db.commit()
    brand = email_brand(db, tenant)
    assert brand.color == for_white_text("#ff8800") and brand.link_color == "#1d4ed8"
    format_call_email(tenant, make_call_log(db, tenant), brand=brand)
    brand_tenant(db, tenant, color=None, footer=None, logo=False)
    assert email_brand(db, tenant) is None
