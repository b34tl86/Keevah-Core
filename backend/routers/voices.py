from fastapi import APIRouter, Depends, HTTPException, Response, status

from backend.dependencies import ALL_ROLES, require_role
from backend.models import User
from backend.services.voice_service import SUPPORTED_VOICES, get_voice_preview

router = APIRouter(prefix="/api/voices", tags=["voices"])


@router.get("")
def list_voices(_user: User = Depends(require_role(ALL_ROLES))):
    """List all available Gemini prebuilt voices with tone and gender metadata."""
    return list(SUPPORTED_VOICES.values())


@router.get("/{voice_name}/preview")
async def voice_preview(voice_name: str, _user: User = Depends(require_role(ALL_ROLES))):
    """Return a cached or synthesized WAV audio sample for the requested voice."""
    try:
        audio_data = await get_voice_preview(voice_name)
    except ValueError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from None

    return Response(
        content=audio_data,
        media_type="audio/wav",
        headers={
            "Cache-Control": "public, max-age=86400",
            "Content-Disposition": f'inline; filename="{voice_name}.wav"',
        },
    )

