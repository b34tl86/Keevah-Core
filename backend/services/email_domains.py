"""Email domains anyone can get an address at: the common public email providers, internet providers' mailboxes, and
relay and alias services (which forward to any address behind them). An organisation can't vouch for an address at
one of these by having a member there, so a call is never emailed to a staff-directory person at one (invite them as
a member). The list covers the common ones; it can't cover every provider."""

PUBLIC_EMAIL_DOMAINS: frozenset[str] = frozenset({
    # Google, Microsoft
    "gmail.com", "googlemail.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com", "hotmail.co.uk", "hotmail.fr", "hotmail.de",
    "hotmail.it", "hotmail.es", "live.co.uk", "live.fr", "outlook.sa",
    "outlook.fr", "outlook.de", "outlook.es", "outlook.it", "outlook.jp", "hotmail.ca", "hotmail.com.au", "hotmail.nl",
    "live.ca", "live.com.au", "live.nl", "live.de", "live.it",
    # Yahoo, AOL, Apple
    "yahoo.com", "yahoo.co.uk", "yahoo.fr", "yahoo.de", "yahoo.co.in", "ymail.com", "rocketmail.com",
    "yahoo.ca", "yahoo.com.au", "yahoo.es", "yahoo.it", "yahoo.co.jp", "yahoo.com.br",
    "aol.com", "aim.com",
    "icloud.com", "me.com", "mac.com",
    # Private and independent mail
    "proton.me", "protonmail.com", "protonmail.ch", "pm.me",
    "tutanota.com", "tuta.io", "tuta.com",
    "fastmail.com", "hey.com",
    "zoho.com", "zohomail.com",
    "gmx.com", "gmx.net", "gmx.de", "gmx.at", "gmx.ch", "gmx.us", "web.de",
    "mail.com", "email.com",
    # Russia, China, Korea, India
    "yandex.com", "yandex.ru", "ya.ru",
    "mail.ru", "inbox.ru", "list.ru", "bk.ru",
    "qq.com", "163.com", "126.com", "sina.com",
    "naver.com", "daum.net", "hanmail.net",
    "rediffmail.com",
    # UAE
    "emirates.net.ae", "eim.ae",
    # Internet providers' mailboxes
    "btinternet.com", "sky.com", "virginmedia.com",
    "comcast.net", "att.net", "sbcglobal.net", "verizon.net", "cox.net",
    "orange.fr", "free.fr", "wanadoo.fr", "laposte.net",
    "t-online.de", "libero.it", "bigpond.com", "shaw.ca", "rogers.com",
    # Relay and alias services
    "duck.com", "privaterelay.appleid.com", "simplelogin.com", "addy.io", "anonaddy.me", "mailbox.org", "posteo.de",
})


def is_public_domain(domain: str) -> bool:
    """A listed domain, or any part of one (x.gmail.com); never one that merely ends the same way (notgmail.com)."""
    domain = domain.lower()
    return domain in PUBLIC_EMAIL_DOMAINS or any(domain.endswith(f".{d}") for d in PUBLIC_EMAIL_DOMAINS)
