from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from backend.dependencies import get_current_user, get_db, org_scope
from backend.middleware.rate_limit import limiter
from backend.models import User
from backend.permissions import Cap
from backend.services import ai_models
from backend.services.scope import OrgScope
from backend.services.voice_service import PreviewUnavailable, get_voice_preview
from backend.voice_catalog import catalogue

router = APIRouter(prefix="/api/voices", tags=["voices"])
# A sample not yet cached costs a Gemini session, so keep clicking through voices cheap but bounded.
PREVIEW_LIMIT = "10/minute"


@router.get("")
def list_voices(_user: User = Depends(get_current_user)):
    """The voices an organisation can choose from, with Google's tone description and gender."""
    return catalogue()


@router.get("/{voice_name}/preview")
@limiter.limit(PREVIEW_LIMIT)
async def voice_preview(request: Request, voice_name: str, db: Session = Depends(get_db),
                        _scope: OrgScope = Depends(org_scope(Cap.SETTINGS_RECEPTION, allow_platform=True))):
    """A short WAV sample spoken in this voice. Choosing the voice is a reception setting, so only people who can
    change it need samples; operators hear them without naming an organisation (the page plays a plain URL)."""
    try:
        audio = await get_voice_preview(voice_name, ai_models.get_models(db).live_model)
    except ValueError:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Unknown voice") from None
    except PreviewUnavailable:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Voice samples are unavailable right now. Try again in a moment.") from None
    return Response(
        content=audio,
        media_type="audio/wav",
        headers={"Cache-Control": "private, max-age=86400",
                 "Content-Disposition": f'inline; filename="{voice_name}.wav"'},
    )
