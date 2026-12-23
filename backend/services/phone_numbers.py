"""UAE numbers that staff may ask Keevah to dial: mobiles and landlines only.

Premium (900), free-phone (800), short and emergency numbers, and every international number, are refused: a call
Keevah places is paid for by the organisation, and "please connect me to this number" is a well-known way to run up
a phone bill. The telephony service uses the same rule before it asks for a PIN.
"""
import re
from typing import Literal

from telephony.staff_calls import caller_digits

LineType = Literal["mobile", "landline", "international", "withheld"]

_SEPARATORS = re.compile(r"[\s\-().]")
# After the country code and without the trunk 0: a mobile is 5 + 8 digits; a landline is an area code (2, 3, 4,
# 6, 7 or 9) + 7 digits. 9 is Fujairah's area code, so the premium 900 range is excluded by hand.
_MOBILE_OR_LANDLINE = re.compile(r"5[0-9]{8}|(?!900)[234679][0-9]{7}")


def uae_number(text: str | None) -> str | None:
    """The number as E.164 (+971…), or None when it isn't a UAE mobile or landline."""
    digits = _SEPARATORS.sub("", text or "")
    for prefix in ("+971", "00971", "0"):
        if digits.startswith(prefix):
            rest = digits[len(prefix):]
            break
    else:
        return None
    if prefix == "0" and rest.startswith("0"):  # 00…, another country
        return None
    return f"+971{rest}" if _MOBILE_OR_LANDLINE.fullmatch(rest) else None


def dial_string(e164: str, prefix: str = "") -> str:
    """What the PBX is asked to dial: the outside-line prefix, then the number as dialled within the UAE."""
    return f"{prefix}0{e164.removeprefix('+971')}"


def national(e164: str) -> str:
    """"+971501234567" -> "050 123 4567"; "+97142345678" -> "04 234 5678"."""
    rest = e164.removeprefix("+971")
    if rest.startswith("5"):
        return f"0{rest[:2]} {rest[2:5]} {rest[5:]}"
    return f"0{rest[:1]} {rest[1:4]} {rest[4:]}"


# Any caller's number, for recognising a returning caller (issue #41): a calling code is 1-3 digits, and E.164 allows
# at most 15 digits in all. Shorter than 7 digits is an extension or a short code, never a caller to remember.
_PLUS = re.compile(r"\+\s*\d")
DEFAULT_COUNTRY_CODE = "971"
COUNTRY_CODE = re.compile(r"[1-9][0-9]{0,2}")


def e164(text: str | None, country_code: str | None = DEFAULT_COUNTRY_CODE) -> str | None:
    """A caller ID or a typed number as E.164, so "0501234567", "+971 50 123 4567", "00971501234567" and
    '"Sam" <sip:971501234567@pbx>' all come out as "+971501234567". A local number (a trunk 0, or no prefix and at most
    10 digits) takes `country_code`. None for an extension, a withheld number or anything else that isn't a number."""
    code = country_code if country_code and COUNTRY_CODE.fullmatch(country_code) else DEFAULT_COUNTRY_CODE
    raw = text or ""
    digits = caller_digits(raw)
    if len(digits) < 7:
        return None
    if digits.startswith("00"):
        digits = digits[2:]
    elif _PLUS.search(raw):
        pass  # written with its country code
    elif digits.startswith("0"):
        digits = code + digits[1:]
    elif not (digits.startswith(code) and len(digits) - len(code) >= 7) and len(digits) <= 10:
        digits = code + digits
    return f"+{digits}" if 8 <= len(digits) <= 15 and digits[0] != "0" else None


def readable(number: str) -> str:
    """A UAE number as dialled inside the country ("050 123 4567"); any other number as stored."""
    return national(number) if uae_number(number) == number else number


def tail(number: str) -> str:
    """The last nine digits, found in every form a caller ID is stored in (0…, +971…, 971…), so a "contains" search
    on them finds the same caller's calls."""
    return "".join(ch for ch in number if ch.isdigit())[-9:]


def line_type(text: str | None, country_code: str | None = DEFAULT_COUNTRY_CODE) -> LineType:
    """Classify a caller ID as mobile, landline, international, or withheld (#80)."""
    num = e164(text, country_code)
    if num is None:
        return "withheld"
    if num.startswith("+971"):
        rest = num.removeprefix("+971")
        if rest.startswith("5") and len(rest) == 9:
            return "mobile"
        return "landline"
    code = country_code if country_code and COUNTRY_CODE.fullmatch(country_code) else DEFAULT_COUNTRY_CODE
    if code != DEFAULT_COUNTRY_CODE and num.startswith(f"+{code}"):
        return "mobile"
    return "international"
