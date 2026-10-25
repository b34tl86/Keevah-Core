from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints

from backend.schemas.common import STRICT_INPUT, JsonDatetime, ShortText

LiveStatus = Literal["answered", "in_progress", "transferring", "voicemail", "ending", "ended"]


class TelephonyConfig(BaseModel):
    tenant_id: int
    tenant_name: str
    ai_persona_prompt: str
    ai_voice: str = "Aoede"
    receptionist_name: str | None = None
    noise_reduction: bool = True
    time_zone: str = "UTC"
    opening_hours: dict[str, list[list[str]]] | None = None
    ai_fallback_extension: str
    department_extensions: dict[str, str]
    ring_seconds: int = 25
    max_call_minutes: int = 30
    silence_prompt_seconds: int = 15
    silence_hangup_seconds: int = 30
    # Platform-wide, chosen on the System page; sent with every call so a change applies to the next call.
    live_model: str
    summary_model: str
    summary_fallback_model: str | None = None
    has_knowledge: bool = False


class LiveCallUpdate(BaseModel):
    model_config = STRICT_INPUT

    call_uuid: Annotated[str, StringConstraints(min_length=36, max_length=36)]
    tenant_id: int
    caller_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    caller_name: ShortText | None = None
    caller_company: ShortText | None = None
    intent: Annotated[str, StringConstraints(max_length=50)] | None = None
    department: Annotated[str, StringConstraints(max_length=50)] | None = None
    status: LiveStatus | None = None
    started_at: JsonDatetime | None = None
