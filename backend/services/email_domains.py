"""Email domains anyone can get an address at. An organisation can't vouch for an address at one of these by
having a member there, so a call is never emailed to a staff-directory person at one (invite them as a member)."""

PUBLIC_EMAIL_DOMAINS: frozenset[str] = frozenset({
    # Google, Microsoft
    "gmail.com", "googlemail.com",
    "outlook.com", "hotmail.com", "live.com", "msn.com", "passport.com", "hotmail.co.uk", "hotmail.fr", "hotmail.de",
    "hotmail.it", "hotmail.es", "live.co.uk", "live.fr", "outlook.sa",
    # Yahoo, AOL, Apple
    "yahoo.com", "yahoo.co.uk", "yahoo.fr", "yahoo.de", "yahoo.co.in", "ymail.com", "rocketmail.com",
    "aol.com", "aim.com",
    "icloud.com", "me.com", "mac.com",
    # Private and independent mail
    "proton.me", "protonmail.com", "protonmail.ch", "pm.me",
    "tutanota.com", "tuta.io", "tuta.com",
    "fastmail.com", "hey.com",
    "zoho.com", "zohomail.com",
    "gmx.com", "gmx.net", "gmx.de", "web.de",
    "mail.com", "email.com",
    # Russia, China, Korea, India
    "yandex.com", "yandex.ru", "ya.ru",
    "mail.ru", "inbox.ru", "list.ru", "bk.ru",
    "qq.com", "163.com", "126.com", "sina.com",
    "naver.com", "daum.net", "hanmail.net",
    "rediffmail.com",
    # UAE
    "emirates.net.ae", "eim.ae",
})
