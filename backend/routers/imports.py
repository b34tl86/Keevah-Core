"""Uploading lists from a CSV or Excel file: departments, staff and members.

Preview reads the file and says what each row would do, storing nothing. Apply reads the same file again with a mode
and saves the valid rows. The template and current list download as CSV or Excel.

Preview and apply run the service in a worker thread: a members Apply hashes, commits and invites per row, which
would otherwise hold the event loop (and every other request) for the whole file. The request's session is only
used by one thread at a time, as in a plain `def` route.
"""
import asyncio
from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.permissions import Cap
from backend.services.imports import departments as department_import
from backend.services.imports import members as member_import
from backend.services.imports import staff as staff_import
from backend.services.imports.departments import normalise_department  # noqa: F401  (staff and members reuse it)
from backend.services.imports.files import MAX_BYTES, ImportFileError, read_table, write_table
from backend.services.scope import OrgScope

UPLOAD_LIMIT = "20/hour"
TOO_BIG = "The file is over 1 MB."
MAX_BODY = MAX_BYTES + 64 * 1024  # the whole request, checked by BodyLimit before the form is parsed
MEDIA = {"csv": "text/csv; charset=utf-8",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}

DEPARTMENTS = org_scope(Cap.SETTINGS_DEPARTMENTS)
STAFF = org_scope(any_of=(Cap.SETTINGS_DEPARTMENTS, Cap.SETTINGS_STAFF))  # the staff list: either right, never PINs
# The current list and the preview show members and roles, so view is needed too. Updating an existing member also
# needs members.change_role, per row.
INVITE = org_scope(Cap.MEMBERS_INVITE, Cap.MEMBERS_VIEW)

router = APIRouter(prefix="/api/tenants", tags=["imports"])


def _per_person(request: Request) -> str:
    return f"user:{getattr(request.state, 'user_id', 'anonymous')}"


async def _read_upload(file: UploadFile) -> tuple[str, bytes]:
    """The file's name and bytes; 413 when it is over the size limit."""
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, TOO_BIG)
    return file.filename or "", data


async def _table(file: UploadFile, columns: list[str], required: set[str]):
    name, data = await _read_upload(file)
    try:
        rows = await asyncio.to_thread(read_table, name, data, columns, required)
    except ImportFileError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    return name, rows


def _download(columns: list[str], rows: list[list[str]], fmt: str, stem: str) -> Response:
    return Response(content=write_table(columns, rows, fmt), media_type=MEDIA[fmt],
                    headers={"Content-Disposition": f'attachment; filename="{stem}.{fmt}"',
                             "Cache-Control": "private, no-store"})


@router.post("/{tenant_id}/imports/departments/preview")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def preview_departments(request: Request, file: UploadFile, scope: OrgScope = Depends(DEPARTMENTS)):
    _, rows = await _table(file, department_import.READ_COLUMNS, {"Name", "Extension"})
    return await asyncio.to_thread(department_import.preview, scope.tenant, rows)


@router.post("/{tenant_id}/imports/departments/apply")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def apply_departments(
    request: Request, file: UploadFile, mode: Annotated[Literal["add", "add_update"], Form()],
    db: Session = Depends(get_db), scope: OrgScope = Depends(DEPARTMENTS),
):
    name, rows = await _table(file, department_import.READ_COLUMNS, {"Name", "Extension"})
    return await asyncio.to_thread(department_import.apply, db, scope, rows, mode, name, request)


@router.get("/{tenant_id}/imports/departments/template")
def departments_template(format: Literal["csv", "xlsx"] = "csv", scope: OrgScope = Depends(DEPARTMENTS)):
    return _download(department_import.COLUMNS, [], format, "departments")


@router.get("/{tenant_id}/imports/departments/current")
def departments_current(format: Literal["csv", "xlsx"] = "csv", scope: OrgScope = Depends(DEPARTMENTS)):
    return _download(department_import.COLUMNS, department_import.current_rows(scope.tenant), format, "departments")


@router.post("/{tenant_id}/imports/staff/preview")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def preview_staff(request: Request, file: UploadFile, scope: OrgScope = Depends(STAFF)):
    _, rows = await _table(file, staff_import.COLUMNS, {"Name", "Extension"})
    return await asyncio.to_thread(staff_import.preview, scope.tenant, rows)


@router.post("/{tenant_id}/imports/staff/apply")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def apply_staff(
    request: Request, file: UploadFile, mode: Annotated[Literal["add", "add_update"], Form()],
    db: Session = Depends(get_db), scope: OrgScope = Depends(STAFF),
):
    name, rows = await _table(file, staff_import.COLUMNS, {"Name", "Extension"})
    return await asyncio.to_thread(staff_import.apply, db, scope, rows, mode, name, request)


@router.get("/{tenant_id}/imports/staff/template")
def staff_template(format: Literal["csv", "xlsx"] = "csv", scope: OrgScope = Depends(STAFF)):
    return _download(staff_import.COLUMNS, [], format, "staff")


@router.get("/{tenant_id}/imports/staff/current")
def staff_current(format: Literal["csv", "xlsx"] = "csv", scope: OrgScope = Depends(STAFF)):
    return _download(staff_import.COLUMNS, staff_import.current_rows(scope.tenant), format, "staff")


@router.post("/{tenant_id}/imports/members/preview")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def preview_members(request: Request, file: UploadFile, db: Session = Depends(get_db),
                          scope: OrgScope = Depends(INVITE)):
    _, rows = await _table(file, member_import.COLUMNS, member_import.REQUIRED)
    return await asyncio.to_thread(member_import.preview, db, scope, rows)


@router.post("/{tenant_id}/imports/members/apply")
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def apply_members(
    request: Request, file: UploadFile, mode: Annotated[Literal["add", "add_update"], Form()],
    background: BackgroundTasks, db: Session = Depends(get_db), scope: OrgScope = Depends(INVITE),
):
    """Each row through the members rules (invite, role ceiling, change_role for updates); one row's refusal doesn't
    stop the rest."""
    name, rows = await _table(file, member_import.COLUMNS, member_import.REQUIRED)
    return await asyncio.to_thread(member_import.apply, db, scope, background, rows, mode, name, request)


@router.get("/{tenant_id}/imports/members/template")
def members_template(format: Literal["csv", "xlsx"] = "csv", scope: OrgScope = Depends(INVITE)):
    return _download(member_import.COLUMNS, [], format, "members")


@router.get("/{tenant_id}/imports/members/current")
def members_current(format: Literal["csv", "xlsx"] = "csv", db: Session = Depends(get_db),
                    scope: OrgScope = Depends(INVITE)):
    return _download(member_import.COLUMNS, member_import.current_rows(db, scope.tenant_id), format, "members")
