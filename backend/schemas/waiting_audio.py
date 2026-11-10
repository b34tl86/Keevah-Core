"""Waiting audio: what callers hear while they wait (backend/services/waiting_audio.py, telephony/waiting.py)."""
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from backend.schemas.common import STRICT_INPUT, DepartmentKey
from telephony.hold_music import TRACKS

WaitingSource = Literal["tone", "music", "custom", "silence"]
MESSAGE_TEXT_MAX = 200
MAX_MESSAGES = 5
EVERY_MIN, EVERY_MAX, EVERY_DEFAULT = 15, 300, 45

CHOOSE_TRACK = "Choose a built-in track."
CHOOSE_UPLOAD = "Choose an upload, or upload a file first."
ONE_MESSAGE = "Type a message or choose a recording, not both."
ONE_LINE = "A message must fit on one line."


class WaitingMessage(BaseModel):
    """One message played between the music: typed (spoken in the receptionist's voice) or an uploaded recording."""
    model_config = STRICT_INPUT

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MESSAGE_TEXT_MAX)] | None \
        = None
    file_id: int | None = None

    @field_validator("text")
    @classmethod
    def _one_line(cls, v: str | None) -> str | None:
        if v is not None and len(v.splitlines()) > 1:
            raise ValueError(ONE_LINE)
        return " ".join(v.split()) if v is not None else None

    @model_validator(mode="after")
    def _one_kind(self) -> "WaitingMessage":
        if (self.text is None) == (self.file_id is None):
            raise ValueError(ONE_MESSAGE)
        return self


class _Audio(BaseModel):
    """The audio part of a choice. What doesn't apply to the source is cleared, so a choice has one spelling."""
    model_config = STRICT_INPUT

    source: WaitingSource = "tone"
    track: str | None = None
    file_id: int | None = None

    @model_validator(mode="after")
    def _complete(self):
        if self.source == "music":
            if self.track not in TRACKS:
                raise ValueError(CHOOSE_TRACK)
        else:
            self.track = None
        if self.source == "custom":
            if self.file_id is None:
                raise ValueError(CHOOSE_UPLOAD)
        else:
            self.file_id = None
        return self


class WaitingChoice(_Audio):
    """The organisation's waiting audio, and its messages."""
    messages: Annotated[list[WaitingMessage], Field(max_length=MAX_MESSAGES)] = Field(default_factory=list)
    message_every: Annotated[int, Field(ge=EVERY_MIN, le=EVERY_MAX)] = EVERY_DEFAULT


class DepartmentWaiting(_Audio):
    """A department's own waiting audio. messages: whether the organisation's messages play between it."""
    messages: bool = True


class WaitingAudioSettings(BaseModel):
    """Tenant.waiting_audio. A department not listed uses the organisation's."""
    model_config = STRICT_INPUT

    default: WaitingChoice = Field(default_factory=WaitingChoice)
    departments: Annotated[dict[DepartmentKey, DepartmentWaiting], Field(max_length=50)] = Field(default_factory=dict)


class WaitingFileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: Literal["music", "message"]
    name: str
    duration_ms: int
    rights_confirmed: bool
    uploaded_by: str | None = None
    created_at: datetime
    in_use: bool = False  # chosen somewhere: it can't be deleted until something else is


class WaitingTrackOut(BaseModel):
    id: str
    name: str


class WaitingAudioOut(BaseModel):
    """Settings -> Waiting audio: the uploads, the built-in tracks, and what this server can take."""
    files: list[WaitingFileOut]
    tracks: list[WaitingTrackOut]
    formats: list[str]  # the file types this server can convert now: always WAV; MP3, M4A and OGG with ffmpeg
    max_bytes: int
    max_seconds: int
    message_max_seconds: int
    # Typed messages not recorded yet in the receptionist's voice (they're left out of calls until they are).
    unrecorded: list[str] = Field(default_factory=list)


class MessagePreview(BaseModel):
    model_config = STRICT_INPUT

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MESSAGE_TEXT_MAX)]


class WaitingTestRequest(BaseModel):
    __test__ = False
    model_config = STRICT_INPUT

    target: Annotated[str, StringConstraints(max_length=32)]
    department: DepartmentKey | None = None
