"""What a report is built with, and which reports there are."""
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

from sqlalchemy.orm import Session

from backend.schemas.reports import ReportRequest, ReportResult
from backend.services.scope import OrgScope


@dataclass(frozen=True)
class ReportContext:
    """Who a report is for and how it reads, worked out once per request."""

    organisation: str
    generated_by: str
    time_zone: str
    today: date
    department_labels: dict[str, str]
    # The department keys the viewer can see, never "none"; an operator on every organisation gets them all.
    # Drives "Departments: all (N)"; empty gives "Departments: all".
    departments: tuple[str, ...]
    organisation_count: int | None = None  # None for a member (no Organisation chip); an operator's organisations
    for_export: bool = False


@dataclass(frozen=True)
class ReportDef:
    key: str
    title: str
    description: str
    build: Callable[[Session, OrgScope, ReportRequest, ReportContext], ReportResult]
