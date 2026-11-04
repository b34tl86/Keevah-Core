"""Keevah writes each organisation's Asterisk trunk and route from the dashboard's wiring."""
import pytest

from backend.config import settings
from backend.services import asterisk_config
from backend.services.crypto import decrypt_value, encrypt_value
from tests.conftest import make_tenant

H = {"X-CSRF-Token": "test-csrf-token"}
WIRING = {"sip_extension": "8000", "sip_password": "Ext8000-pa$$word"}


@pytest.fixture
def asterisk_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "asterisk_config_dir", str(tmp_path))
    return tmp_path


def _wire(db, tenant, password="Ext8000-pa$$word", **fields):
    values = {"asterisk_trunk": f"{tenant.subdomain}-pbx", "asterisk_context": f"from-{tenant.subdomain}",
              "sip_extension": "8000", "pbx_host": "192.168.7.20", **fields}
    for name, value in values.items():
        setattr(tenant, name, value)
    tenant.sip_password_enc = encrypt_value(password)
    db.commit()
    return tenant


def test_the_trunk_is_the_examples_with_the_organisations_values(db, tenant):
    text = asterisk_config.render_trunk(_wire(db, tenant), "Ext8000-pa$$word")
    assert "[test-pbx]\ntype=registration" in text
    assert "server_uri=sip:192.168.7.20\n" in text and "client_uri=sip:8000@192.168.7.20\n" in text
    assert "[test-pbx-auth]" in text and "username=8000\npassword=Ext8000-pa$$word\n" in text
    assert "context=from-test\n" in text and "match=192.168.7.20" in text
    assert "acme" not in text and "192.168.1.10" not in text and "CHANGE_ME" not in text


def test_the_route_is_the_examples_with_the_organisations_values(db, tenant):
    tenant.ai_fallback_extension = "201"
    text = asterisk_config.render_route(_wire(db, tenant))
    assert text.startswith("[from-test]\n")
    assert f" same => n,Set(TENANT_ID={tenant.id})\n" in text
    assert " same => n,Set(TENANT_TRUNK=test-pbx)\n" in text and " same => n,Set(FALLBACK_EXT=201)\n" in text
    assert "acme" not in text


def test_a_value_that_contains_a_placeholder_word_is_left_alone(db, tenant):
    """Placeholders are swapped before values, so an extension like 8000 or a host with "acme" in it stays whole."""
    text = asterisk_config.render_trunk(_wire(db, tenant, pbx_host="pbx.acme.example", sip_extension="18000"),
                                        "acme-pbx-8000")
    assert "server_uri=sip:pbx.acme.example\n" in text and "username=18000\npassword=acme-pbx-8000\n" in text


@pytest.mark.parametrize("field, value", [
    ("sip_password", "two\nlines"), ("sip_password", "semi;colon"), ("sip_password", "has space"),
    ("pbx_host", "10.0.0.1\n[evil]"), ("sip_extension", "80a0"), ("asterisk_trunk", "x]\n[y"),
])
def test_nothing_can_add_a_line_of_its_own(db, tenant, field, value):
    password = value if field == "sip_password" else "Ext8000-pa$$word"
    fields = {} if field == "sip_password" else {field: value}
    with pytest.raises(ValueError):
        asterisk_config.render_trunk(_wire(db, tenant, password=password, **fields), password)


def test_sync_writes_every_wired_organisation_and_asks_for_a_reload(db, tenant, asterisk_dir):
    _wire(db, tenant)
    other = make_tenant(db, name="Globex", subdomain="globex")
    _wire(db, other, sip_extension="8001", pbx_host="192.168.8.20")
    unwired = make_tenant(db, name="Initech", subdomain="initech")  # no SIP extension: left out
    off = _wire(db, make_tenant(db, name="Hooli", subdomain="hooli"), pbx_host="192.168.9.20")
    off.is_active = False
    db.commit()

    assert asterisk_config.sync(db) is None
    pjsip = (asterisk_dir / "pjsip.conf").read_text()
    dialplan = (asterisk_dir / "extensions.conf").read_text()
    assert pjsip.startswith(asterisk_config.HEADER) and dialplan.startswith(asterisk_config.HEADER)
    assert "[test-pbx]" in pjsip and "[globex-pbx]" in pjsip and "username=8001" in pjsip
    assert "[from-test]" in dialplan and "[from-globex]" in dialplan
    for name in (unwired.subdomain, off.subdomain):
        assert name not in pjsip and name not in dialplan
    assert oct((asterisk_dir / "pjsip.conf").stat().st_mode & 0o777) in ("0o640", "0o666")  # 666 where chmod is a no-op
    assert (asterisk_dir / "reload").is_file()


def test_sync_asks_for_a_reload_only_when_something_changed(db, tenant, asterisk_dir):
    _wire(db, tenant)
    asterisk_config.sync(db)
    (asterisk_dir / "reload").unlink()
    asterisk_config.sync(db)
    assert not (asterisk_dir / "reload").exists()


def test_sync_is_off_without_a_folder(db, tenant, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "asterisk_config_dir", "")
    _wire(db, tenant)
    assert asterisk_config.sync(db) is None
    assert list(tmp_path.iterdir()) == []


def test_sync_says_when_it_cant_write(db, tenant, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "asterisk_config_dir", str(tmp_path / "missing"))
    _wire(db, tenant)
    assert "couldn't update Asterisk" in asterisk_config.sync(db)


def test_saving_the_ai_extension_wires_the_organisation(super_admin_client, db, tenant, asterisk_dir):
    response = super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["sip_extension"] == "8000" and body["has_sip_password"] is True
    assert "sip_password" not in body and "sip_password_enc" not in body
    # Keevah writes the configuration, so it names the trunk and route itself (the subdomain's names).
    assert (body["asterisk_trunk"], body["asterisk_context"]) == ("test-pbx", "from-test")
    db.refresh(tenant)
    assert decrypt_value(tenant.sip_password_enc) == "Ext8000-pa$$word"
    assert "[test-pbx]" in (asterisk_dir / "pjsip.conf").read_text()
    assert "[from-test]" in (asterisk_dir / "extensions.conf").read_text()


def test_names_already_chosen_are_kept(super_admin_client, db, tenant, asterisk_dir):
    tenant.asterisk_trunk, tenant.asterisk_context = "acme-line", "incoming-acme"
    db.commit()
    body = super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H).json()
    assert (body["asterisk_trunk"], body["asterisk_context"]) == ("acme-line", "incoming-acme")


def test_leaving_the_password_out_keeps_it(super_admin_client, db, tenant, asterisk_dir):
    super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H)
    body = super_admin_client.put(f"/api/tenants/{tenant.id}", json={"sip_extension": "8100"}, headers=H).json()
    assert body["has_sip_password"] is True
    assert "username=8100\npassword=Ext8000-pa$$word" in (asterisk_dir / "pjsip.conf").read_text()


def test_switching_an_organisation_off_takes_its_trunk_out(super_admin_client, db, tenant, asterisk_dir):
    super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H)
    assert super_admin_client.delete(f"/api/tenants/{tenant.id}", headers=H).status_code == 204
    assert "[test-pbx]" not in (asterisk_dir / "pjsip.conf").read_text()


def test_only_a_super_admin_sets_the_sip_login(admin_client, tenant, asterisk_dir):
    assert admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H).status_code == 403


def test_a_password_asterisk_cant_hold_is_refused(super_admin_client, tenant, asterisk_dir):
    for bad in ("semi;colon", "has space", "line\nbreak", ""):
        response = super_admin_client.put(f"/api/tenants/{tenant.id}", json={"sip_password": bad}, headers=H)
        assert response.status_code == 422, bad


def test_the_setup_checklist_wants_the_sip_login_when_keevah_writes_asterisk(super_admin_client, db, tenant,
                                                                            asterisk_dir):
    tenant.asterisk_trunk, tenant.asterisk_context = "test-pbx", "from-test"
    db.commit()

    def wiring_done() -> bool:
        items = super_admin_client.get(f"/api/tenants/{tenant.id}/setup").json()["items"]
        return next(i for i in items if i["key"] == "wiring")["done"]

    assert wiring_done() is False
    super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H)
    assert wiring_done() is True


def test_an_admin_cant_take_another_organisations_pbx_address(super_admin_client, admin_client, db, tenant,
                                                              asterisk_dir):
    """Asterisk tells organisations apart by their PBX's address, and organisation admins may change theirs: one
    taking another's would be handed that organisation's calls."""
    other = _wire(db, make_tenant(db, name="Globex", subdomain="globex"), pbx_host="10.9.9.9")
    super_admin_client.put(f"/api/tenants/{tenant.id}", json=WIRING, headers=H)
    response = admin_client.put(f"/api/tenants/{tenant.id}", json={"pbx_host": "10.9.9.9"}, headers=H)
    assert response.status_code == 409
    assert response.json()["detail"] == asterisk_config.HOST_CLASH
    db.refresh(tenant)
    assert tenant.pbx_host != "10.9.9.9"
    assert (asterisk_dir / "pjsip.conf").read_text().count("match=10.9.9.9") == 1
    assert other.subdomain in (asterisk_dir / "pjsip.conf").read_text()


def test_two_organisations_on_one_address_never_both_reach_asterisk(db, tenant, asterisk_dir):
    """Whatever the database says (an older install, a restore), only the first is written."""
    _wire(db, tenant, pbx_host="10.9.9.9")
    second = _wire(db, make_tenant(db, name="Globex", subdomain="globex"), pbx_host="10.9.9.9")
    asterisk_config.sync(db)
    pjsip = (asterisk_dir / "pjsip.conf").read_text()
    assert "[test-pbx]" in pjsip and f"[{second.subdomain}-pbx]" not in pjsip
