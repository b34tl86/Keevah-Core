"""Staff calling in from their extension: who they are, and the saved contacts they may ask Keevah to dial.

The caller ID is only a hint (it can be faked from outside lines): it decides how the receptionist greets the
caller, never what they may do. Dialling out also needs the person's PIN, which the backend checks.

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
