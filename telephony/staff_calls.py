"""Staff calling in from their extension: who they are, and the saved contacts they may ask Keevah to dial.

The caller ID is only a hint (it can be faked from outside lines): it decides how the receptionist greets the
caller, never what they may do. Dialling out also needs the person's PIN, which the backend checks.
"""


def digits(text: str | None) -> str:
    return "".join(ch for ch in text or "" if ch.isdigit())


def recognise(staff: list[dict] | None, caller_number: str | None) -> list[dict]:
    """The people on the staff list whose extension is the caller ID, exactly (two may share one)."""
    number = digits(caller_number)
    if not number:
        return []
    return [p for p in staff or [] if digits(p.get("extension")) == number]


def find_contact(contacts: list[dict] | None, name: str | None) -> dict | None:
    """A saved contact by its name as listed (the AI is given them exactly), ignoring case and extra spaces."""
    wanted = " ".join((name or "").split()).lower()
    return next((c for c in contacts or [] if " ".join(c.get("name", "").split()).lower() == wanted), None) \
        if wanted else None
