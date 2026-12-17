"""Play, download and delete a call's recording (#32).

A recording is the words of the call, so it follows the transcript rule: someone who may not read this call's
transcript may not hear it. Another organisation's or department's call, a call with no recording and a recording
whose file is gone all answer the same 404. The audio is decrypted once per request, never logged, and never cached.
"""
import logging
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import utcnow
from backend.dependencies import get_db, org_scope
from backend.models import AuditEvent, CallLog
from backend.permissions import Cap
from backend.services import audit_service, call_recording
from backend.services.call_service import CALL_NOT_FOUND, get_call_log
from backend.services.scope import OrgScope

logger = logging.getLogger(__name__)
PLAYED_WINDOW = timedelta(minutes=10)
router = APIRouter(prefix="/api/call-logs", tags=["recordings"])

NO_RECORDING = "There is no recording for this call"
NO_TRANSCRIPT_RIGHT = "You can't hear the recording of a call whose words you can't read"
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _recorded_call(db: Session, scope: OrgScope, call_id: int, *, needs_words: bool) -> CallLog:
    call = get_call_log(db, scope, call_id, CALL_NOT_FOUND)  # out of scope looks exactly like missing
    # Before "no recording", so someone who can see the call gets 403 whether or not it was recorded.
    if needs_words and not scope.can(Cap.CALLS_TRANSCRIPTS):
        raise HTTPException(status.HTTP_403_FORBIDDEN, NO_TRANSCRIPT_RIGHT)
    if not call.recording_name:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_RECORDING)
    return call


def _heard_lately(db: Session, scope: OrgScope, call: CallLog) -> bool:
    """Whether this person's listening to this call is already in the audit log from the last few minutes."""
    return db.scalar(select(AuditEvent.id).where(
        AuditEvent.action == "recording.played", AuditEvent.actor_id == scope.user.id,
        AuditEvent.tenant_id == call.tenant_id, AuditEvent.target_type == "call_log",
        AuditEvent.target_id == str(call.id), AuditEvent.created_at >= utcnow() - PLAYED_WINDOW).limit(1)) is not None


def _audio(call: CallLog) -> bytes:
    data = call_recording.read(call.tenant_id, call.recording_name)
    if data is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NO_RECORDING)
    return data


def _slice(header: str, size: int) -> tuple[int, int] | None:
    """The (first, last) byte of a single Range, or None when the header isn't a single range we understand (the
    whole body is sent). Raises 416 when the range lies outside the audio."""
    match = _RANGE.match(header.strip())
    if not match or (match[1] == "" and match[2] == ""):
        return None
    unsatisfiable = HTTPException(status.HTTP_416_RANGE_NOT_SATISFIABLE, "That part of the recording doesn't exist",
                                  headers={"Content-Range": f"bytes */{size}"})
    if match[1] == "":  # bytes=-n: the last n bytes
        n = int(match[2])
        if n == 0 or size == 0:
            raise unsatisfiable
        return max(size - n, 0), size - 1
    first = int(match[1])
    last = min(int(match[2]), size - 1) if match[2] else size - 1
    if first >= size or last < first:
        raise unsatisfiable
    return first, last


@router.get("/{call_id}/recording")
def play_recording(call_id: int, request: Request, db: Session = Depends(get_db),
                   scope: OrgScope = Depends(org_scope(Cap.RECORDINGS_LISTEN))):
    call = _recorded_call(db, scope, call_id, needs_words=True)
    data = _audio(call)
    size = len(data)
    headers = {"Accept-Ranges": "bytes", "Cache-Control": "no-store"}
    span = _slice(request.headers.get("range", ""), size) if "range" in request.headers else None
    if span is None:
        body, code = data, status.HTTP_200_OK
    else:
        first, last = span
        body, code = data[first:last + 1], status.HTTP_206_PARTIAL_CONTENT
        headers["Content-Range"] = f"bytes {first}-{last}/{size}"
    # Every request that returns audio is audited, but seeking in the player doesn't flood the log: a listen by the
    # same person to the same call is one line per window.
    if not _heard_lately(db, scope, call):
        audit_service.record_in(db, scope, "recording.played", request=request,
                                target_type="call_log", target_id=call.id)
        db.commit()
    return Response(body, status_code=code, media_type="audio/ogg", headers=headers)


@router.get("/{call_id}/recording/download")
def download_recording(call_id: int, request: Request, db: Session = Depends(get_db),
                       scope: OrgScope = Depends(org_scope(Cap.RECORDINGS_DOWNLOAD))):
    call = _recorded_call(db, scope, call_id, needs_words=True)
    data = _audio(call)
    audit_service.record_in(db, scope, "recording.downloaded", request=request,
                            target_type="call_log", target_id=call.id)
    db.commit()
    return Response(data, media_type="audio/ogg", headers={
        "Content-Disposition": f'attachment; filename="call-{call.id}.opus"', "Cache-Control": "no-store"})


@router.delete("/{call_id}/recording", status_code=status.HTTP_204_NO_CONTENT)
def delete_recording(call_id: int, request: Request, db: Session = Depends(get_db),
                     scope: OrgScope = Depends(org_scope(Cap.RECORDINGS_DELETE))):
    call = _recorded_call(db, scope, call_id, needs_words=False)
    name, tenant_id = call.recording_name, call.tenant_id
    call.recording_name = call.recording_seconds = call.recording_note = None
    audit_service.record_in(db, scope, "recording.deleted", request=request,
                            target_type="call_log", target_id=call.id)
    db.commit()
    try:  # after the commit: a failed commit never leaves a row pointing at nothing
        call_recording.delete(tenant_id, name)
    except Exception:  # the row is cleared; a leftover file is for the retention sweep
        logger.exception("Couldn't remove the file of a deleted recording (call %s)", call.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
