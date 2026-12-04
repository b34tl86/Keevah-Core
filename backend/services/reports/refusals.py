"""Why a report won't run, and the words for it. A leaf module: registry re-exports these, and the builders can raise
Refused without importing the registry (which imports every builder)."""

REPORT_NOT_FOUND = "Report not found"
ONE_ORGANISATION = "Choose one organisation for this report."
ONE_ORGANISATION_LIST = "Choose one organisation to use a list of caller numbers."
NOTHING_READABLE = "None of these are phone numbers."
NEED_NUMBER = "Enter the caller's phone number."
PREPARING = "Caller numbers are still being prepared. Try again in a few minutes."
LIST_TOO_BIG_TO_QUEUE = "A download with a list of caller numbers can be up to 5,000 rows. Choose fewer dates or numbers."


class Refused(Exception):
    """A report this person can't run as asked. Routes answer HTTPException(status, detail)."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
CALLER_GROUP_NEEDS = "Grouping by caller needs access to call logs."
NO_VISIBLE_COLUMNS = "None of this report's columns are open to you."
ONLY_CUSTOM = "Only a custom report takes columns."


class CustomRefused(Refused):
    """A custom report this person can't run as defined: a 422 with `detail`. One argument, so it pickles across the
    worker's process boundary (an exception unpickles as cls(*args), and args is (detail,))."""

    def __init__(self, detail: str) -> None:
        super().__init__(422, detail)


class NoVisibleColumns(CustomRefused):
    """A table whose every column needs a capability this person lacks."""


class CallerGroupRefused(CustomRefused):
    """Grouping by caller without View call logs (CALLER_GROUP_NEEDS) or across every organisation
    (ONE_ORGANISATION), as Top and repeat callers."""
