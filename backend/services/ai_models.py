"""The Gemini models every call uses, chosen by a super admin on the System page.

Until one is saved, the GEMINI_*_MODEL values in .env apply. The telephony service is sent these with each
call's settings, so a change applies to the next call without a restart. The API key stays in .env.
"""
import logging
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, ValidationError
from sqlalchemy.orm import Session

from backend.config import settings
from backend.models import SystemSetting, User

log = logging.getLogger(__name__)
KEY = "ai_models"

# Google's model ids: lowercase letters, digits, dots and hyphens ("gemini-3.8-live").
ModelName = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.\-]{1,79}$")]


class AiModels(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    live_model: ModelName
    summary_model: ModelName
    summary_fallback_model: ModelName | None = None


class AiModelsUpdate(AiModels):
    """Saving replaces all three, so every field is required (the backup may be null: none)."""

    summary_fallback_model: ModelName | None


def defaults() -> AiModels:
    return AiModels(live_model=settings.gemini_live_model, summary_model=settings.gemini_summary_model,
                    summary_fallback_model=settings.gemini_summary_fallback_model or None)


def get_models(db: Session) -> AiModels:
    row = db.get(SystemSetting, KEY)
    if row is None:
        return defaults()
    try:
        return AiModels.model_validate({**defaults().model_dump(), **row.value})
    except ValidationError:
        log.warning("Stored AI models are invalid; using the .env values")
        return defaults()


def save_models(db: Session, models: AiModels, actor: User) -> AiModels:
    """Stores the models and returns the previous ones; the caller audits and commits."""
    previous = get_models(db)
    row = db.get(SystemSetting, KEY)
    if row is None:
        db.add(SystemSetting(key=KEY, value=models.model_dump(), updated_by=actor.id))
    else:
        row.value = models.model_dump()
        row.updated_by = actor.id
    return previous
