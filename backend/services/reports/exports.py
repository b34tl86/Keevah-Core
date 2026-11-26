"""Background report downloads (#49): the private folder their files live in, and the one rule for whose they are.

The folder is never served statically and never goes into a backup (services.backup.archive keeps it out)."""
import logging
import secrets
from collections.abc import Iterable
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from backend.models import ReportExport
from backend.permissions import Cap
from backend.services import identity
from backend.services.crypto import keyed_digest
from backend.services.scope import OrgScope

log = logging.getLogger(__name__)

PENDING, RUNNING, READY, FAILED, EXPIRED = "pending", "running", "ready", "failed", "expired"
ACTIVE = (PENDING, RUNNING)
FOLDER = "report-exports"  # the same name as backup.archive.REPORT_EXPORTS_FOLDER
NOT_FOUND = "Download not found"


class ExportStorageError(Exception):
    """The downloads folder can't be used (a symbolic link or a file is in the way)."""


def _private_folder(path: Path) -> Path:
    if path.is_symlink() or (path.exists() and not path.is_dir()):
        raise ExportStorageError(f"{path} isn't a folder; move it away first.")
    path.mkdir(mode=0o700, exist_ok=True)
    return path


def exports_root() -> Path:
    home = identity.data_home()
    home.mkdir(parents=True, exist_ok=True)
    return _private_folder(home / FOLDER)


def exports_dir(tenant_id: int) -> Path:
    return _private_folder(exports_root() / str(tenant_id))


def file_path(export: ReportExport) -> Path | None:
    return exports_dir(export.tenant_id) / export.file_name if export.file_name else None


def new_public_id() -> str:
    return secrets.token_urlsafe(16)


def owned_by(scope: OrgScope) -> list[ColumnElement[bool]]:
    """The one rule for whose a download is: the organisation, the person and the membership they asked through.
    Nothing else decides this (EX-16: one operator never sees another's)."""
    return [ReportExport.tenant_id == scope.tenant_id, ReportExport.user_id == scope.user.id,
            ReportExport.membership_id.is_(None) if scope.membership_id is None
            else ReportExport.membership_id == scope.membership_id]


def scope_fingerprint(scope: OrgScope) -> str:
    """The access that shapes a file. If it changes before the file is built, the download is refused (it never widens)."""
    departments = "*" if scope.departments is None else ",".join(sorted(scope.departments))
    return keyed_digest("report-export-access", scope.tenant_id, scope.user.id, scope.membership_id, departments,
                        Cap.CALLS_VIEW in scope.caps)


def own_export(db: Session, scope: OrgScope, public_id: str) -> ReportExport:
    """The download `public_id` if it is this person's in this organisation; otherwise a 404, saying nothing more."""
    export = db.scalar(select(ReportExport).where(ReportExport.public_id == public_id, *owned_by(scope)))
    if export is None:
        raise HTTPException(404, NOT_FOUND)
    return export


def unlink_files(paths: Iterable[Path]) -> None:
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("Couldn't delete the download file %s (%s)", path.name, exc.strerror or type(exc).__name__)


def remove_tenant_exports(tenant_id: int) -> None:
    import shutil

    try:
        folder = exports_root() / str(tenant_id)
        if folder.is_symlink():
            folder.unlink()
        elif folder.exists():
            shutil.rmtree(folder)
    except (OSError, ExportStorageError) as exc:
        log.warning("Couldn't delete an organisation's download files in %s (%s)", FOLDER,
                    getattr(exc, "strerror", None) or type(exc).__name__)
