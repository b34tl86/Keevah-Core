"""Links that leave the app (in emails, alerts): built from PUBLIC_BASE_URL, so they only exist when it is set."""
from backend.config import settings


def public_url(path: str) -> str | None:
    base = (settings.public_base_url or "").strip().rstrip("/")
    if not base:
        return None
    return f"{base}/{path.lstrip('/')}"
