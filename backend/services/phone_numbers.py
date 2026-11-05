"""UAE numbers that staff may ask Keevah to dial: mobiles and landlines only.

Premium (900), free-phone (800), short and emergency numbers, and every international number, are refused: a call
Keevah places is paid for by the organisation, and "please connect me to this number" is a well-known way to run up
a phone bill. The telephony service uses the same rule before it asks for a PIN.
"""
import re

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
