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
