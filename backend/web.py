from datetime import datetime
from pathlib import Path

from fastapi.templating import Jinja2Templates

BASE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = BASE_DIR.parent
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR = PROJECT_DIR / "static"


def format_duration(seconds: int | None) -> str:
    if not seconds:
        return "0s"
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_datetime(value: datetime | None) -> str:
    return value.strftime("%Y-%m-%d %H:%M") if value else "—"


def humanize(value: str | None) -> str:
    return value.replace("_", " ").capitalize() if value else "—"


def dict_merge(base: dict, **updates) -> dict:
    return {**base, **updates}


templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["dict_merge"] = dict_merge
templates.env.globals["app_name"] = "NextGen Receptionist"
templates.env.filters["duration"] = format_duration
templates.env.filters["dt"] = format_datetime
templates.env.filters["humanize"] = humanize
