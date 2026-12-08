"""A by-hand check that no page is wider than a 360 px phone. Never run in CI (it protects the Actions storage quota).

It seeds a throwaway SQLite database with long names (a 70-character organisation, an email with no break points,
a 40-character member name, a long department, a 120-character message reason, a suggested contact name and an
appointment with a long type), serves the built dashboard, signs in as a member (an Owner) and as an operator
(a super admin) in a 360 x 780 touch Chromium, and visits every route. A page whose
document.documentElement.scrollWidth is over 360 is TOO WIDE, and the script exits 1.

Usage:  python -m scripts.phone_check [--base URL] [--out DIR]
  --base  check a server that is already running. Set PHONE_CHECK_MEMBER and PHONE_CHECK_OPERATOR to "email:password"
          (a persona with none set is skipped) and PHONE_CHECK_MESSAGE_ID to the id of a message to open as a call.
          With no --base, a server is started on port 8765 over the seeded database.
  --out   where screenshots go (default logs/phone-check; logs/ is gitignored).

To run it (this PC has no local Python, so it runs in the keevah-py container):
  1. In frontend, with Node 24: npm run build
  2. MSYS_NO_PATHCONV=1 docker exec keevah-py sh -c "rsync -a --delete --exclude .git --exclude frontend --exclude logs --exclude data --exclude .claude /src/.worktrees/phone3/ /pphone3/ && mkdir -p /pphone3/frontend/src/lib /pphone3/frontend/dist && rsync -a /src/.worktrees/phone3/frontend/src/lib/role-caps.json /pphone3/frontend/src/lib/ && rsync -a --delete /src/.worktrees/phone3/frontend/dist/ /pphone3/frontend/dist/ && cd /pphone3 && pip install -q playwright==1.49.1 && python -m playwright install chromium && python -m scripts.phone_check"
  3. docker cp keevah-py:/pphone3/logs/phone-check G:/Projects/Keeva/.worktrees/phone3/logs/   (to look at the screenshots)
"""
import argparse
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

PORT = 8765
WIDTH, HEIGHT = 360, 780
DB_PATH = "/tmp/phone-check.db"
PASSWORD = "C0rrect!Horse99"
LONG_ORG = "Harbourline Maritime Logistics and Freight Forwarding Group Limited Intl"  # 70
LONG_EMAIL = "a" * 41 + "@" + "b" * 12 + ".example.com"  # 60, no break points
LONG_MEMBER = "Bartholomew Maximilian Featherstonehaugh"  # 40
LONG_DEPT = "Customer Relations and After-Sales Support"
LONG_REASON = ("Wants to discuss the delayed shipment of forty pallets and the revised customs paperwork "
               "before Friday's deadline")  # about 110-120
MEMBER_EMAIL = "owner@harbourline.example.com"
OPERATOR_EMAIL = "operator@example.com"

JS_OFFENDERS = """() => Array.from(document.querySelectorAll('body *'))
  .filter(e => e.getBoundingClientRect().right > 360.5 && e.getBoundingClientRect().width > 0)
  .slice(0, 5)
  .map(e => `<${e.tagName.toLowerCase()}> class="${String(e.getAttribute('class') || '').slice(0, 80)}" ${(e.textContent || '').trim().slice(0, 40)}`)"""

JS_SMALL = """() => { const all = Array.from(document.querySelectorAll('main a, main button, main [role=button], main input, main [role=combobox], nav a, nav button'))
  .filter(e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.height < 43.5; });
  return { n: all.length, items: all.slice(0, 10).map(e => `<${e.tagName.toLowerCase()}> ${Math.round(e.getBoundingClientRect().height)}px ${(e.textContent || e.getAttribute('aria-label') || '').trim().slice(0, 30)}`) }; }"""

JS_SMALL_DIALOG = JS_SMALL.replace("main a, main button, main [role=button], main input, main [role=combobox], nav a, nav button", "[role=dialog] a, [role=dialog] button, [role=dialog] input, [role=dialog] [role=combobox]")


def seed() -> int:
    """Create the tables and the long-named data; returns the id of the seeded message (a voicemail call)."""
    os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH}"
    Path(DB_PATH).unlink(missing_ok=True)
    from datetime import datetime, timedelta

    from tests.conftest import make_call_log, make_member, make_tenant, make_user  # first: it sets the environment
    from backend import models  # noqa: F401
    from backend.database import Base, SessionLocal, engine, run_migrations, utcnow
    from backend.models import (Appointment, CalendarConnection, Contact, Disposition, MemberRole, UserRole)
    from backend.services.crypto import encrypt_value

    Base.metadata.create_all(engine)
    run_migrations(engine)
    with SessionLocal() as db:
        tenant = make_tenant(db, name=LONG_ORG, subdomain="harbourline")
        tenant.department_extensions = {"billing": "1001", "support": "1002", LONG_DEPT: "1003"}
        tenant.staff_directory = [
            {"name": "Aisha Rahman", "extension": "201", "department": "billing", "email": None},
            {"name": LONG_MEMBER, "extension": "202", "department": LONG_DEPT, "email": LONG_EMAIL},
        ]
        db.commit()
        owner = make_member(db, tenant, MEMBER_EMAIL, MemberRole.owner)
        owner.full_name = "Olivia Owner"
        long_member = make_member(db, tenant, LONG_EMAIL, MemberRole.staff)
        long_member.full_name = LONG_MEMBER
        db.commit()
        make_user(db, OPERATOR_EMAIL, UserRole.super_admin)

        make_call_log(db, tenant, call_uuid="00000000-0000-0000-0000-000000000001",
                      started_at=utcnow() - timedelta(hours=2))
        make_call_log(db, tenant, call_uuid="00000000-0000-0000-0000-000000000002", caller_name=LONG_MEMBER,
                      caller_company=LONG_ORG, disposition=Disposition.transferred, transferred_to_extension="1003",
                      started_at=utcnow() - timedelta(hours=3))
        message = make_call_log(
            db, tenant, call_uuid="00000000-0000-0000-0000-000000000003", caller_name=LONG_MEMBER,
            disposition=Disposition.voicemail, voicemail_message=LONG_REASON, intent_detected=LONG_REASON,
            ai_summary=LONG_REASON, callback_number="+15550002222", started_at=utcnow() - timedelta(hours=1),
        )
        db.add(Contact(tenant_id=tenant.id, name="Ahmed at Emaar", number="+971501234567",
                       suggested_name=LONG_MEMBER, source="call"))
        calendar = CalendarConnection(tenant_id=tenant.id, provider="google", owner_kind="organisation",
                                      refresh_token_enc=encrypt_value("refresh"))
        db.add(calendar)
        db.flush()
        later = datetime.utcnow() + timedelta(days=1)
        db.add(Appointment(tenant_id=tenant.id, connection_id=calendar.id, provider="google", type_id="a1",
                           type_name="Initial consultation and site survey for a new customer",
                           start_at=later, end_at=later + timedelta(hours=1), time_zone="UTC",
                           caller_name=LONG_MEMBER, caller_number="+15550001111", booking_key="phonecheck1",
                           history=[]))
        db.commit()
        return message.id


def start_server():
    base = f"http://127.0.0.1:{PORT}"
    try:
        urllib.request.urlopen(base + "/login", timeout=1)
    except Exception:
        pass
    else:
        raise SystemExit(f"Port {PORT} already answers; stop that server first, so a stale one is not checked.")
    log = open("/tmp/phone-check-server.log", "w")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--port", str(PORT), "--log-level", "warning"],
        env=os.environ.copy(), stdout=log, stderr=subprocess.STDOUT,
    )
    for _ in range(60):
        try:
            urllib.request.urlopen(base + "/login", timeout=1)
            return proc, base
        except Exception:
            if proc.poll() is not None:
                break
            time.sleep(0.5)
    proc.terminate()
    raise SystemExit("The server did not start; see /tmp/phone-check-server.log")


def settle(page):
    """networkidle, but the live-calls stream (SSE) keeps one request open for ever, so give it 4 s, then a beat."""
    try:
        page.wait_for_load_state("networkidle", timeout=4000)
    except Exception:
        pass
    page.wait_for_timeout(500)


def slug(route: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", route.lower()).strip("-") or "home"


RESIGNED = []


def sign_in(page, base, persona, email, password, out_dir):
    page.goto(base + "/login")
    page.get_by_label("Work email").fill(email)
    page.get_by_label("Password", exact=True).fill(password)
    page.get_by_role("button", name="Sign in").click()
    try:
        page.wait_for_url(lambda url: "/login" not in url, timeout=15000)
    except Exception:
        out_dir.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(out_dir / f"{persona}-sign-in-failed.png"))
        raise SystemExit(f"{persona} could not sign in. The page says: {page.inner_text('body')[:300]!r}")
    settle(page)


def measure_filter_sheet(page, small):
    """On a list page with a Filter button: open the sheet and measure it, choose the first non-default option of its first
    select, close it, and measure the page again so the chips show. Best effort: a page without one is left as it is."""
    try:
        button = page.get_by_role("button", name=re.compile(r"^Filter")).first
        if not button.is_visible():
            return small
        button.click()
        page.wait_for_timeout(400)
        extra = page.evaluate(JS_SMALL_DIALOG)
        combo = page.get_by_role("dialog").get_by_role("combobox").first
        if combo.count():
            combo.click()
            page.get_by_role("option").nth(1).click()
        page.get_by_role("dialog").get_by_role("button", name=re.compile(r"^Show ")).click()
        page.wait_for_timeout(600)
        after = page.evaluate(JS_SMALL)
        merged = {"n": small["n"] + extra["n"] + after["n"], "items": (small["items"] + extra["items"] + after["items"])}
        merged["items"] = merged["items"][:10]
        return merged
    except Exception:
        page.keyboard.press("Escape")
        return small


def check_persona(playwright, base, persona, email, password, routes, out_dir):
    browser = playwright.chromium.launch()
    context = browser.new_context(viewport={"width": WIDTH, "height": HEIGHT}, is_mobile=True, has_touch=True,
                                  device_scale_factor=2)
    page = context.new_page()
    if os.environ.get("PHONE_CHECK_DEBUG"):
        page.on("response", lambda r: print("   ", r.status, r.url) if r.status in (401, 403) else None)
    sign_in(page, base, persona, email, password, out_dir)

    found = list(routes)
    for source in ("/more", "/settings"):
        page.goto(base + source)
        settle(page)
        for href in page.eval_on_selector_all('a[href^="/"]', "els => els.map(e => e.getAttribute('href'))"):
            href = href.split("#")[0]
            if href and href not in found:
                found.append(href)

    shots = out_dir / persona
    shots.mkdir(parents=True, exist_ok=True)
    rows = []
    for route in found:
        try:
            page.goto(base + route)
            settle(page)
            if "/login" in page.url:  # the session ended part-way (its refresh was refused): sign in again
                print(f"re-signed in at {route}")
                RESIGNED.append((persona, route))
                sign_in(page, base, persona, email, password, out_dir)
                page.goto(base + route)
                settle(page)
            width = page.evaluate("document.documentElement.scrollWidth")
            offenders = page.evaluate(JS_OFFENDERS) if width > WIDTH else []
            small = page.evaluate(JS_SMALL)
            small = measure_filter_sheet(page, small)
            page.screenshot(path=str(shots / f"{slug(route)}.png"), full_page=True)
            rows.append((persona, route, width, offenders, small))
        except Exception as exc:  # a page that fails to load is a finding too
            rows.append((persona, route, -1, [f"error: {exc}"], {"n": 0, "items": []}))
    browser.close()
    return rows


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default=None)
    parser.add_argument("--out", default="logs/phone-check")
    args = parser.parse_args()
    out_dir = Path(args.out)

    proc = None
    if args.base:
        base = args.base.rstrip("/")
        creds = {p: os.environ.get(f"PHONE_CHECK_{p.upper()}", "").split(":", 1) for p in ("member", "operator")}
        message_id = int(os.environ.get("PHONE_CHECK_MESSAGE_ID", "1"))
        personas = [(p, c[0], c[1]) for p, c in creds.items() if len(c) == 2]
    else:
        message_id = seed()
        proc, base = start_server()
        personas = [("member", MEMBER_EMAIL, PASSWORD), ("operator", OPERATOR_EMAIL, PASSWORD)]

    routes = ["/", "/call-logs", f"/call-logs/{message_id}", "/messages", "/more", "/settings", "/account"]
    rows = []
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            for persona, email, password in personas:
                rows += check_persona(playwright, base, persona, email, password, routes, out_dir)
    finally:
        if proc:
            proc.terminate()

    print(f"{'persona':<9} {'route':<42} {'width':>6}  result")
    for persona, route, width, _, _ in rows:
        result = "ERROR" if width < 0 else "OK" if width <= WIDTH else "TOO WIDE"
        print(f"{persona:<9} {route:<42} {width:>6}  {result}")
    wide = [r for r in rows if r[2] > WIDTH]
    errors = [r for r in rows if r[2] < 0]
    for persona, route, width, offenders, _ in wide:
        print(f"\n{persona} {route} (scrollWidth {width}):")
        for line in offenders:
            print("   ", line)
    for persona, route, _, offenders, _ in errors:
        print(f"\n{persona} {route} ERROR: {offenders[0]}")
    small = [r for r in rows if r[4]["n"]]
    if small:
        print("\nControls under 44 px high (for information):")
        for persona, route, _, _, items in small:
            print(f"  {persona} {route} ({items['n']} controls, first {len(items['items'])})")
            for line in items["items"]:
                print("     ", line)
    print(f"\n{len(rows)} routes, {len(wide)} too wide, {len(errors)} errors, {len(RESIGNED)} re-sign-ins. "
          f"Screenshots in {out_dir}/")
    return 1 if wide or errors else 0


if __name__ == "__main__":
    sys.exit(main())
