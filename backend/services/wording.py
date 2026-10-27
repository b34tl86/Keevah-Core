"""Small helpers for the words Keevah says and shows."""


def possessive(name: str) -> str:
    """`name` made possessive, the same way on the server and in the dashboard: a name ending in "s" or "S" takes
    only an apostrophe ("Inkas Armored Vehicles'"); any other name takes "'s" ("Acme's"). Trailing spaces are
    trimmed first. A name that already ends in "'s" or "’s" ("Lloyd's") is returned as it is."""
    name = name.strip()
    if name.endswith(("'s", "\u2019s", "'S", "\u2019S")):
        return name
    return name + ("'" if name.endswith(("s", "S")) else "'s")
