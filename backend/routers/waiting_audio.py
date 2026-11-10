"""Settings -> Waiting audio: uploads, previews and the test call (backend/services/waiting_audio.py).

The choice itself is saved with the organisation's other settings (Tenant.waiting_audio, PUT /api/tenants/{id}). Seeing
the uploads needs settings.view (the Departments page lists them); everything here that changes, plays or rings needs
settings.reception ("Edit reception settings").
"""
import asyncio
from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.dependencies import get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import TestCall, WaitingAudioFile
from backend.permissions import Cap
from backend.routers.test_calls import TestCallOut
from backend.schemas.waiting_audio import (
    MessagePreview,
    WaitingAudioOut,
    WaitingFileOut,
    WaitingTestRequest,
    WaitingTrackOut,
)
from backend.services import ai_models, ai_notice, audit_service, test_calls, waiting_audio
from backend.services.scope import OrgScope
from backend.services.voice_service import pcm_to_wav
from telephony.audio import ASTERISK_RATE, hold_tone_pcm
from telephony.hold_music import TRACKS, track_pcm

VIEW = org_scope(Cap.SETTINGS_VIEW)
EDIT = org_scope(Cap.SETTINGS_RECEPTION, allow_platform=True)
MAX_FILES = 20
PREVIEW_LIMIT = "10/minute"  # a typed message's preview can cost a Gemini recording
UPLOAD_LIMIT = "20/hour"  # converting is heavy work
TOO_MANY = f"Up to {MAX_FILES} uploads. Delete one you don't use first."
NOT_FOUND = "Upload not found"
NO_DEPARTMENT = "There's no department called {}."
TONE = "tone"  # the hold tone, previewed like a track

router = APIRouter(prefix="/api/tenants", tags=["waiting-audio"])


def _per_person(request: Request) -> str:
    return f"user:{getattr(request.state, 'user_id', 'anonymous')}"


def _wav(pcm: bytes, name: str) -> Response:
    return Response(content=pcm_to_wav(pcm, ASTERISK_RATE), media_type="audio/wav",
                    headers={"Cache-Control": "private, no-store", "Content-Disposition": f'inline; filename="{name}"'})


def _file(db: Session, scope: OrgScope, file_id: int) -> WaitingAudioFile:
    found = db.get(WaitingAudioFile, file_id)
    if found is None or found.tenant_id != scope.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    return found


def _out(found: WaitingAudioFile, used: set[int]) -> WaitingFileOut:
    return WaitingFileOut.model_validate(found).model_copy(update={"in_use": found.id in used})


@router.get("/{tenant_id}/waiting-audio", response_model=WaitingAudioOut)
def get_waiting_audio(db: Session = Depends(get_db), scope: OrgScope = Depends(VIEW)):
    tenant = scope.tenant
    used = waiting_audio.used_file_ids(tenant.waiting_audio)
    files = db.scalars(select(WaitingAudioFile).where(WaitingAudioFile.tenant_id == tenant.id)
                       .order_by(WaitingAudioFile.created_at, WaitingAudioFile.id))
    return WaitingAudioOut(
        files=[_out(f, used) for f in files],
        tracks=[WaitingTrackOut(id=track, name=name) for track, name in TRACKS.items()],
        formats=waiting_audio.formats(), max_bytes=waiting_audio.MAX_BYTES, max_seconds=waiting_audio.MAX_SECONDS,
        message_max_seconds=waiting_audio.MESSAGE_MAX_SECONDS,
        unrecorded=waiting_audio.unrecorded(tenant, ai_models.get_models(db).live_model),
    )


@router.post("/{tenant_id}/waiting-audio/files", response_model=WaitingFileOut, status_code=status.HTTP_201_CREATED)
@limiter.limit(UPLOAD_LIMIT, key_func=_per_person)
async def upload_waiting_audio(
    request: Request, file: UploadFile,
    kind: Annotated[Literal["music", "message"], Form()] = "music",
    rights_confirmed: Annotated[bool, Form()] = False,
    db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT),
):
    """An MP3, WAV, M4A or OGG file (by its content), up to 20 MB and 10 minutes (a message, a minute), converted for
    phone lines. Refused without the rights confirmation."""
    if not rights_confirmed:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, waiting_audio.NEEDS_RIGHTS)
    count = db.scalar(select(func.count(WaitingAudioFile.id)).where(WaitingAudioFile.tenant_id == scope.tenant_id))
    if (count or 0) >= MAX_FILES:
        raise HTTPException(status.HTTP_409_CONFLICT, TOO_MANY)
    data = await file.read(waiting_audio.MAX_BYTES + 1)
    if len(data) > waiting_audio.MAX_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, waiting_audio.TOO_BIG)
    try:
        converted = await asyncio.to_thread(waiting_audio.convert, data, kind)
    except waiting_audio.UploadProblem as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    try:
        await asyncio.to_thread(waiting_audio.save, scope.tenant_id, converted)
    except OSError:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The upload couldn't be saved on the server. Try again, or ask the operator to check "
                            "the disk.") from None
    found = WaitingAudioFile(tenant_id=scope.tenant_id, kind=kind, name=waiting_audio.tidy_name(file.filename),
                             key=converted.key, duration_ms=converted.duration_ms, rights_confirmed=True,
                             uploaded_by=scope.user.email)
    db.add(found)
    db.flush()
    audit_service.record_in(db, scope, "waiting_audio.uploaded", request=request, target_type="waiting_audio",
                            target_id=found.id, details={"name": found.name, "kind": kind,
                                                         "seconds": round(found.duration_ms / 1000, 1),
                                                         "rights_confirmed": True})
    db.commit()
    db.refresh(found)
    return _out(found, set())


@router.delete("/{tenant_id}/waiting-audio/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_waiting_audio(file_id: int, request: Request, db: Session = Depends(get_db),
                         scope: OrgScope = Depends(EDIT)):
    """Refused (409) while it's chosen anywhere: choose something else first."""
    found = _file(db, scope, file_id)
    if found.id in waiting_audio.used_file_ids(scope.tenant.waiting_audio):
        raise HTTPException(status.HTTP_409_CONFLICT, waiting_audio.IN_USE)
    key = found.key
    audit_service.record_in(db, scope, "waiting_audio.deleted", request=request, target_type="waiting_audio",
                            target_id=found.id, details={"name": found.name, "kind": found.kind})
    db.delete(found)
    db.commit()
    waiting_audio.remove_file(db, scope.tenant_id, key)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{tenant_id}/waiting-audio/files/{file_id}/audio")
def play_upload(file_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    """The upload as callers hear it (converted for the phone line), to play in the browser."""
    found = _file(db, scope, file_id)
    pcm = waiting_audio.read_audio(scope.tenant_id, found.key)
    if pcm is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This upload's audio is missing on the server. Upload it again.")
    return _wav(pcm, "waiting-audio.wav")


@router.get("/{tenant_id}/waiting-audio/tracks/{track}/audio")
def play_track(track: str, _scope: OrgScope = Depends(EDIT)):
    """A built-in track (or the hold tone, "tone"), as callers hear it. The tone repeats a few times: one cycle is
    a single short pulse."""
    if track == TONE:
        return _wav(hold_tone_pcm() * 4, "hold-tone.wav")
    if track not in TRACKS:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Track not found")
    return _wav(track_pcm(track), f"{track}.wav")


@router.post("/{tenant_id}/waiting-audio/message-preview")
@limiter.limit(PREVIEW_LIMIT, key_func=_per_person)
async def preview_message(request: Request, body: MessagePreview, db: Session = Depends(get_db),
                          scope: OrgScope = Depends(EDIT)):
    """A typed message spoken in the receptionist's voice, as callers would hear it. Kept for calls only when it's one
    of the saved messages; a draft is spoken for this request alone."""
    tenant = scope.tenant
    model = ai_models.get_models(db).live_model
    notice = ai_notice.Notice(" ".join(body.text.split()), tenant.ai_voice or ai_notice.DEFAULT_VOICE, model)
    saved = {n.key for n in waiting_audio.spoken(tenant, model)}
    db.close()  # give the pooled connection back: the recording can take seconds
    pcm = await ai_notice.listen(notice, keep=notice.key in saved)
    if not pcm:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "The message can't be played right now. Try again in a moment.")
    return Response(content=pcm_to_wav(pcm, 24000), media_type="audio/wav",
                    headers={"Cache-Control": "private, no-store",
                             "Content-Disposition": 'inline; filename="waiting-message.wav"'})


@router.post("/{tenant_id}/waiting-audio/test-call", response_model=TestCallOut,
             status_code=status.HTTP_202_ACCEPTED)
def test_waiting_audio(body: WaitingTestRequest, request: Request, background: BackgroundTasks,
                       db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    """Ring an extension (through the organisation's own line, as Setup's test call) and play it the saved waiting
    audio: the organisation's, or `department`'s. The same limits as Setup's test calls (one at a time, five an
    hour)."""
    if body.department is not None and body.department not in (scope.tenant.department_extensions or {}):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, NO_DEPARTMENT.format(body.department))
    test = test_calls.start(db, scope, body.target, request=request, purpose="waiting_audio",
                            department=body.department)
    background.add_task(test_calls.run, test.id, db.get_bind())
    return test


@router.get("/{tenant_id}/waiting-audio/test-call/{test_id}", response_model=TestCallOut)
def get_waiting_test(test_id: int, db: Session = Depends(get_db), scope: OrgScope = Depends(EDIT)):
    test = db.get(TestCall, test_id)
    if test is None or test.tenant_id != scope.tenant_id or test.purpose != "waiting_audio":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Test call not found")
    return test
