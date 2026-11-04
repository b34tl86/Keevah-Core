"""Keevah's own Asterisk, configured from the dashboard: each organisation's trunk to its PBX and the route its calls
arrive on.

With ASTERISK_CONFIG_DIR set (the installer sets /etc/asterisk/keevah), every active organisation with its wiring
(Settings > Reception settings > PBX: the trunk and route names, the AI receptionist's SIP extension and password)
gets a trunk in <dir>/pjsip.conf and a route in <dir>/extensions.conf, made from asterisk/pjsip.conf.example and
asterisk/extensions.conf.example so they stay what this release's dialplan expects. Asterisk's own pjsip.conf and
extensions.conf #include them. Both are rewritten whole after every change, then <dir>/reload is written: the
installer's keevah-asterisk-reload.path unit sees it and reloads Asterisk as root, so the backend needs no Asterisk
privilege beyond writing that folder.

Every value written is one the schemas already restrict to safe characters (names, digits, a host name, a SIP
password without ";" or spaces); this module checks again, so no value can add a line of its own.
"""
import logging
import os
import re
from pathlib import Path

from cryptography.fernet import InvalidToken
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.config import PROJECT_DIR, settings
from backend.database import utcnow
from backend.models import Tenant
from backend.services.crypto import decrypt_value

log = logging.getLogger(__name__)
EXAMPLES = PROJECT_DIR / "asterisk"
HEADER = "; Written by Keevah from the dashboard (Settings > Reception settings > PBX). Changes here are overwritten.\n"
PJSIP_FILE, DIALPLAN_FILE, RELOAD_FILE = "pjsip.conf", "extensions.conf", "reload"

_NAME = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_SAFE = {
    "trunk": _NAME,
    "route": _NAME,
    "subdomain": re.compile(r"^[a-z0-9-]{1,63}$"),
    "host": re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.\-:]{0,253}[A-Za-z0-9])?$"),
    "extension": re.compile(r"^[0-9]{1,15}$"),
    "fallback": re.compile(r"^[0-9]{1,32}$"),
    "tenant_id": re.compile(r"^[0-9]{1,10}$"),
    "password": re.compile(r"^[!-:<-~]{1,128}$"),
}


class ExampleChanged(RuntimeError):
    """An asterisk/*.example no longer has what this module fills in: the module needs updating to match."""


def enabled() -> bool:
    return bool(settings.asterisk_config_dir.strip())


def _fill(text: str, *pairs: tuple[str, str]) -> str:
    for old, new in pairs:
        text = text.replace(old, new)
    return text


def _check(**values: str | None) -> None:
    for name, value in values.items():
        if value is None or not _SAFE[name].fullmatch(value):
            raise ValueError(f"The {name} can't be written into Asterisk's configuration")


def _trunk_template() -> str:
    """The example's tenant part: from its "; ---- Tenant" line to the end."""
    text = (EXAMPLES / "pjsip.conf.example").read_text(encoding="utf-8")
    start = re.search(r"^; -+ Tenant", text, re.MULTILINE)
    if start is None:
        raise ExampleChanged("asterisk/pjsip.conf.example has no '; ---- Tenant' section")
    return text[start.start():].rstrip() + "\n"


def _route_template() -> str:
    """The example's [from-acme] context: from its heading to the first empty line."""
    text = (EXAMPLES / "extensions.conf.example").read_text(encoding="utf-8")
    found = re.search(r"^\[from-acme\]\n(?:.+\n)+", text, re.MULTILINE)
    if found is None:
        raise ExampleChanged("asterisk/extensions.conf.example has no [from-acme] context")
    return found.group(0)


def render_trunk(tenant: Tenant, password: str) -> str:
    _check(subdomain=tenant.subdomain, trunk=tenant.asterisk_trunk, route=tenant.asterisk_context,
           host=tenant.pbx_host, extension=tenant.sip_extension, password=password)
    # Placeholders first, then values, so a value that happens to contain "acme" or "8000" is left alone.
    text = _fill(_trunk_template(), ("CHANGE_ME_EXTENSION_8000_PASSWORD", "@@PASSWORD@@"),
                 ("192.168.1.10", "@@HOST@@"), ("8000", "@@EXTENSION@@"), ("acme-pbx", "@@TRUNK@@"),
                 ("from-acme", "@@ROUTE@@"), ('Tenant "acme"', 'Tenant "@@NAME@@"'))
    if not all(mark in text for mark in ("[@@TRUNK@@]", "@@PASSWORD@@", "context=@@ROUTE@@", "@@HOST@@")):
        raise ExampleChanged("asterisk/pjsip.conf.example has changed: asterisk_config.py needs updating to match")
    return _fill(text, ("@@HOST@@", tenant.pbx_host), ("@@EXTENSION@@", tenant.sip_extension),
                 ("@@TRUNK@@", tenant.asterisk_trunk), ("@@ROUTE@@", tenant.asterisk_context),
                 ("@@NAME@@", tenant.subdomain), ("@@PASSWORD@@", password))


def render_route(tenant: Tenant) -> str:
    _check(trunk=tenant.asterisk_trunk, route=tenant.asterisk_context, tenant_id=str(tenant.id),
           fallback=tenant.ai_fallback_extension)
    text = _fill(_route_template(), ("from-acme", "@@ROUTE@@"), ("acme-pbx", "@@TRUNK@@"),
                 ("Set(TENANT_ID=1)", "Set(TENANT_ID=@@TENANT@@)"),
                 ("Set(FALLBACK_EXT=100)", "Set(FALLBACK_EXT=@@FALLBACK@@)"))
    marks = ("[@@ROUTE@@]", "TENANT_ID=@@TENANT@@", "FALLBACK_EXT=@@FALLBACK@@", "@@TRUNK@@")
    if not all(mark in text for mark in marks):
        raise ExampleChanged("asterisk/extensions.conf.example has changed: asterisk_config.py needs updating to match")
    return _fill(text, ("@@ROUTE@@", tenant.asterisk_context), ("@@TRUNK@@", tenant.asterisk_trunk),
                 ("@@TENANT@@", str(tenant.id)), ("@@FALLBACK@@", tenant.ai_fallback_extension))


def is_wired(tenant: Tenant) -> bool:
    """Has everything its trunk and route need. Switched-off organisations get neither: their calls aren't answered."""
    return bool(tenant.is_active and tenant.asterisk_trunk and tenant.asterisk_context and tenant.sip_extension
                and tenant.sip_password_enc and tenant.pbx_host)


HOST_CLASH = "Another organisation's PBX already has this address."


def _host(tenant: Tenant) -> str:
    return (tenant.pbx_host or "").strip().lower()


def host_clash(db: Session, tenant: Tenant) -> str | None:
    """Asterisk tells organisations apart by the address their calls come from (each trunk's identify match), so two
    with a SIP extension can't share a PBX address: the second would be handed the first's calls. Organisation
    admins may change the PBX address, so this is what keeps one from claiming another's calls. None: no clash."""
    if not (tenant.is_active and tenant.sip_extension):
        return None
    others = db.scalars(select(Tenant).where(Tenant.id != tenant.id, Tenant.is_active.is_(True),
                                             Tenant.sip_extension.is_not(None)))
    return HOST_CLASH if any(_host(other) == _host(tenant) for other in others) else None


def render(db: Session) -> tuple[str, str]:
    """The two files' text: every wired organisation, in id order. One that can't be written (a password that no
    longer decrypts, or a PBX address an earlier organisation has) is left out, with a log line, rather than stopping
    everyone else's."""
    trunks, routes, hosts = [HEADER], [HEADER], set()
    for tenant in db.scalars(select(Tenant).order_by(Tenant.id)):
        if not is_wired(tenant):
            continue
        if _host(tenant) in hosts:  # refused when saved (host_clash); never written, whatever the database says
            log.warning("Organisation %s left out of Asterisk's configuration: another has its PBX address", tenant.id)
            continue
        try:
            password = decrypt_value(tenant.sip_password_enc)
            trunk, route = render_trunk(tenant, password), render_route(tenant)
        except (InvalidToken, ValueError) as exc:
            log.warning("Organisation %s left out of Asterisk's configuration: %s", tenant.id, exc)
            continue
        trunks.append("\n" + trunk)
        routes.append("\n" + route)
        hosts.add(_host(tenant))
    return "".join(trunks), "".join(routes)


def _write(path: Path, text: str) -> None:
    """Whole or not at all: a temporary file renamed over the old one. 640: Asterisk's group reads it (the folder is
    setgid asterisk), nobody else does; the trunks hold SIP passwords."""
    tmp = path.with_name(f".{path.name}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)
    os.chmod(tmp, 0o640)
    os.replace(tmp, path)


def sync(db: Session) -> str | None:
    """Rewrites both files from the database and asks for a reload when either changed. Returns why it couldn't (a
    plain sentence, also logged), or None. Off (None) without ASTERISK_CONFIG_DIR."""
    if not enabled():
        return None
    folder = Path(settings.asterisk_config_dir)
    try:
        pjsip, dialplan = render(db)
        changed = False
        for name, text in ((PJSIP_FILE, pjsip), (DIALPLAN_FILE, dialplan)):
            path = folder / name
            if not path.is_file() or path.read_text(encoding="utf-8") != text:
                _write(path, text)
                changed = True
        if changed:
            (folder / RELOAD_FILE).write_text(utcnow().isoformat() + "\n", encoding="utf-8")
    except (OSError, ExampleChanged) as exc:
        log.error("Couldn't write Asterisk's configuration in %s: %s", folder, exc)
        return f"Keevah couldn't update Asterisk's configuration in {folder}."
    if changed:
        log.info("Asterisk's configuration in %s rewritten; reload requested", folder)
    return None
