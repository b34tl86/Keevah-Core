"""Staff calling in from their extension: who they are, and the saved contacts they may ask Keevah to dial.

The caller ID is only a hint (it can be faked from outside lines): it decides how the receptionist greets the
caller, never what they may do. Dialling out takes any recognition, because the person's PIN, which the backend
checks, gates it. Starting a meeting by phone (#57) is stricter than dialling out, because it rings colleagues without
a PIN: it is offered and accepted only on an exact caller ID (the extension itself, or it after a known prefix:
`exact`), never on a number's last digits or the caller ID name. An exact caller ID can still be spoofed, so
colleagues can be rung into a meeting by whoever fakes one; the PIN is still the only protection for outside numbers.

Phone systems send the same extension in many shapes: "1023", "<sip:1023@10.0.0.5>", '"John" <1023>',
"PJSIP/1023-0000002a", "+971 4 234 1023", or with a ring group's prefix in front. Both sides are reduced to digits
before they're compared, and each organisation can say how its PBX dresses an extension up (Settings → Staff
directory → Staff recognition): prefixes to take off, the extension length to read a full number's last digits by,
and whether the caller ID name may name the person when the number doesn't. The backend's "Test recognition" calls
`match` too, so what the dashboard shows is what a call does.
"""
import re
from dataclasses import dataclass, field

RECOGNISED = "recognised"
AMBIGUOUS = "ambiguous"  # two or more people share the extension: the receptionist asks which of them it is
NOT_RECOGNISED = "not_recognised"
UNAVAILABLE = "unavailable"  # the call came without a staff list: nobody could be recognised
# How a match was made, for the call log and the test tool.
BY_EXTENSION, BY_PREFIX, BY_LAST_DIGITS, BY_NAME = "extension", "prefix", "last_digits", "name"

# What a phone system sends when it has no number to show.
_NO_NUMBER = {"unknown", "anonymous", "restricted", "private", "unavailable", "withheld", "none"}
_SCHEME = re.compile(r"^(?:sips?|pjsip|tel)\s*:\s*", re.IGNORECASE)
_CHANNEL = re.compile(r"^(?:pjsip|sip|iax2|local|dahdi)/([^-@;/]+)", re.IGNORECASE)
_QUOTED = re.compile(r'"[^"]*"')
_ANGLED = re.compile(r"<([^<>]*)>")
_NOT_LETTERS = re.compile(r"[\W\d_]+")
MAX_PREFIXES = 10


def digits(text: str | None) -> str:
    return "".join(ch for ch in text or "" if ch.isdigit())


def caller_digits(raw: str | None) -> str:
    """The number in a caller ID as digits only, whatever the phone system wrapped it in; "" when there is none.

    '"John Smith" <sip:+1023@pbx.local;user=phone>' -> "1023", "PJSIP/1023-0000002a" -> "1023",
    "+971 4-234 1023" -> "97142341023", "unknown" -> ""."""
    text = (raw or "").strip()
    angled = _ANGLED.findall(text)
    text = angled[-1] if angled else _QUOTED.sub(" ", text)  # the address, not the display name around it
    text = _SCHEME.sub("", text.strip())
    if channel := _CHANNEL.match(text):
        text = channel.group(1)  # a channel name: the endpoint, not the channel's own counter after the dash
    text = re.split(r"[@;?]", text, maxsplit=1)[0].strip()
    if text.lower() in _NO_NUMBER:
        return ""
    return digits(text)


def _name_key(name: str | None) -> str:
    """A name as the caller ID name hint compares it: letters only, in any case, single spaces."""
    return " ".join(_NOT_LETTERS.sub(" ", name or "").casefold().split())


@dataclass(frozen=True)
class Rules:
    """How an organisation's phone system shows a staff extension (Settings → Staff directory → Staff recognition)."""
    extension_length: int | None = None  # a longer number matches by its last this-many digits
    strip_prefixes: tuple[str, ...] = ()  # digits a PBX may put before the extension
    match_name: bool = False  # the caller ID name may name the person when the number matches nobody

    @classmethod
    def of(cls, config: dict | None) -> "Rules":
        config = config or {}
        length = config.get("staff_extension_length")
        prefixes = {digits(str(p)) for p in config.get("staff_strip_prefixes") or [] if digits(str(p))}
        return cls(extension_length=length if isinstance(length, int) and length > 0 else None,
                   strip_prefixes=tuple(sorted(prefixes, key=lambda p: (-len(p), p)))[:MAX_PREFIXES],
                   match_name=bool(config.get("staff_match_caller_name")))


@dataclass(frozen=True)
class Match:
    """Who a call's caller ID belongs to on the staff list, and how that was decided."""
    status: str
    people: list[dict] = field(default_factory=list)
    rule: str | None = None  # BY_EXTENSION, BY_PREFIX, BY_LAST_DIGITS or BY_NAME when somebody matched
    number: str = ""  # the caller ID as digits

    @property
    def names(self) -> list[str]:
        return [p["name"] for p in self.people]

    def describe(self) -> str:
        """For the log: "recognised as John Smith (prefix)", "not recognised", ..."""
        if self.status == UNAVAILABLE:
            return "staff list not loaded"
        if not self.people:
            return "not recognised"
        return f"{'recognised as' if self.status == RECOGNISED else 'shared by'} {' and '.join(self.names)} ({self.rule})"


def exact(found: Match) -> bool:
    """Somebody matched on the caller ID's number itself: the extension, or it after one of the organisation's prefixes.
    Not a longer number's last digits (an outside caller's number can end in any extension), nor the caller ID name."""
    return bool(found.people) and found.rule in (BY_EXTENSION, BY_PREFIX)


def _found(people: list[dict], rule: str, number: str) -> Match:
    return Match(RECOGNISED if len(people) == 1 else AMBIGUOUS, people, rule, number)


def match(staff: list[dict] | None, caller_number: str | None, caller_name: str | None = None,
          rules: Rules = Rules()) -> Match:
    """Who on `staff` the caller ID belongs to. The exact extension first; then the extension after one of the
    prefixes; then a longer number's last digits (with an extension length set); then, only when allowed, the caller
    ID name. A rule that finds two people stops there: they share the extension, and the receptionist asks."""
    number = caller_digits(caller_number)
    if staff is None:
        return Match(UNAVAILABLE, number=number)
    people = [(digits(p.get("extension")), p) for p in staff if isinstance(p, dict) and p.get("name")]
    people = [(ext, p) for ext, p in people if ext]

    def with_extension(extension: str) -> list[dict]:
        return [p for ext, p in people if ext == extension]

    if number:
        if found := with_extension(number):
            return _found(found, BY_EXTENSION, number)
        for prefix in rules.strip_prefixes:  # longest first, so "9714" is tried before "9"
            if len(number) > len(prefix) and number.startswith(prefix) and (found := with_extension(number[len(prefix):])):
                return _found(found, BY_PREFIX, number)
        length = rules.extension_length
        if length and len(number) > length and (found := with_extension(number[-length:])):
            return _found(found, BY_LAST_DIGITS, number)
    if rules.match_name and (wanted := _name_key(caller_name)):
        # The whole name, or the name at the end (a ring group or queue may put its own name in front).
        found = [p for _, p in people
                 if (key := _name_key(p["name"])) and (wanted == key or wanted.endswith(f" {key}"))]
        if found:
            return _found(found, BY_NAME, number)
    return Match(NOT_RECOGNISED, number=number)


def match_call(config: dict | None, caller_number: str | None, caller_name: str | None = None) -> Match:
    """A call's match against its organisation's settings (the telephony config). A config without a staff list at
    all (not an empty one) is UNAVAILABLE, so a list that didn't arrive never passes for "not recognised"."""
    config = config or {}
    staff = config.get("staff_directory")
    return match(staff if isinstance(staff, list) else None, caller_number, caller_name, Rules.of(config))


def recognise(staff: list[dict] | None, caller_number: str | None, caller_name: str | None = None,
              rules: Rules = Rules()) -> list[dict]:
    """The people on the staff list the caller ID belongs to (two may share one extension)."""
    return match(staff, caller_number, caller_name, rules).people


def find_contact(contacts: list[dict] | None, name: str | None) -> dict | None:
    """A saved contact by its name as listed (the AI is given them exactly), ignoring case and extra spaces."""
    wanted = " ".join((name or "").split()).lower()
    return next((c for c in contacts or [] if " ".join(c.get("name", "").split()).lower() == wanted), None) \
        if wanted else None


# Someone a member of staff asked Keeva to bring into a meeting by phone (#57): what they said, as a number when it is
# only digits once "extension"/"number" and a number's usual separators are taken out.
_SAID_AS_NUMBER = re.compile(r"(?i)\b(?:extension|ext|number|no)\b\.?|[\s\-().]")
_A_NUMBER = re.compile(r"\+?[0-9]{1,20}")
_DIALLABLE = re.compile(r"[0-9]{1,15}")  # an extension as the dialplan takes it (telephony/control.py's _EXTENSION)


def resolve_target(config: dict | None, spoken: str | None):
    """Who `spoken` names, as a telephony.meetings.Target to ring, or None when it names nobody for certain (unknown, or
    two people with that first name): the receptionist reads it back and rings nobody. In this order: an extension on
    the staff list or a department's, then a UAE mobile or landline (an "outside" Target whose dial carries the
    organisation's outside-line prefix); else a staff name (in full, or a first name only one person has), a department
    (as listed, or with spaces for underscores) or a saved contact. What was said never becomes the dial itself: an
    extension comes from the organisation's own settings, an outside number from uae_number's E.164. Whether an outside
    number may be rung at all (dialling out, the PIN) is the caller's to check."""
    # Imported here: backend.services.phone_numbers imports this module, and telephony.meetings the Gemini bridge.
    from backend.services.phone_numbers import dial_string, national, uae_number
    from telephony.meetings import Target

    config = config or {}
    said = " ".join(str(spoken or "").split())[:80]
    if not said:
        return None
    staff = [p for p in config.get("staff_directory") or [] if isinstance(p, dict) and p.get("name")]
    departments = {k: str(v).strip() for k, v in (config.get("department_extensions") or {}).items() if v}

    def person(p: dict):
        extension = str(p.get("extension") or "").strip()
        return Target("staff", extension, " ".join(p["name"].split())[:80]) if _DIALLABLE.fullmatch(extension) else None

    def department(key: str):
        return Target("department", departments[key], key.replace("_", " ")[:80]) \
            if _DIALLABLE.fullmatch(departments[key]) else None

    def outside(text: str, label: str | None = None):
        number = uae_number(text)
        if number is None:
            return None
        return Target("outside", dial_string(number, str(config.get("outside_line_prefix") or "")),
                      label or national(number), number)

    compact = _SAID_AS_NUMBER.sub("", said)
    if _A_NUMBER.fullmatch(compact):
        wanted = digits(compact)
        on_list = [p for p in staff if str(p.get("extension") or "").strip() == wanted]
        if len(on_list) == 1:
            return person(on_list[0])
        if on_list:  # a shared extension: it rings whoever answers it
            return Target("staff", wanted, f"extension {wanted}") if _DIALLABLE.fullmatch(wanted) else None
        if key := next((k for k, v in departments.items() if v == wanted), None):
            return department(key)
        return outside(compact)
    key = _name_key(said)
    if not key:
        return None
    found = [p for p in staff if _name_key(p["name"]) == key]
    if not found:
        found = [p for p in staff if (_name_key(p["name"]).split() or [""])[0] == key]
    if len(found) == 1:
        return person(found[0])
    if found:
        return None  # two people with that name: ask which
    if name := next((k for k in departments if _name_key(k) == key), None):
        return department(name)
    contact = find_contact(config.get("contacts"), said)
    if contact is not None:
        return outside(str(contact.get("number") or ""), " ".join(str(contact.get("name") or "").split())[:80] or None)
    return None
