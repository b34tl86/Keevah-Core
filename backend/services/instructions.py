"""The receptionist's instructions as Keeva hears them."""

OFF = "//"


def spoken_instructions(text: str) -> str:
    """The instructions without their switched-off lines: a line that starts with // (after any spaces) stays in
    Settings, for the organisation to switch back on, and is never sent to Keeva."""
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith(OFF))
