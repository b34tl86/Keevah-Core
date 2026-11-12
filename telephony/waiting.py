"""What a caller hears while they wait: during a warm transfer's check with a colleague, and while the fallback
extension (#16) or a receptionist's own phone (#17) rings. Each organisation chooses it (Settings -> Waiting audio), and
each department may choose its own; the backend sends the choice with the call's settings, already resolved:

    {"default": choice, "departments": {"sales": choice, ...}}
    choice = {"source": "tone" | "music" | "custom" | "silence", "track": "calm-piano" | None,
              "file": "<key of an upload>" | None, "messages": [{"spoken": key} | {"upload": key}], "every": seconds,
              "moh": "<Asterisk music on hold class>" | ""}   (moh only when the backend writes Asterisk's configuration)

Once Asterisk has the caller (a cold transfer, press 0, the fallback), Asterisk plays it: transfer_class() picks the
class the backend wrote for it (backend/services/transfer_audio.py), which the transferer sets on the channel.

Uploads are already phone-ready (8 kHz 16-bit mono PCM, evened out, a seamless loop) in WAITING_AUDIO_DIR/<tenant id>/
<key>.pcm; spoken messages are recordings in AI_NOTICE_DIR named by key, as the AI notice is (telephony/notice.py).
Anything missing or unreadable falls back: the music to the hold tone, a message is left out. Never a path from the
settings: only keys, checked, under the folders this service was given.
"""
import logging
import re
import threading
from collections import OrderedDict
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from telephony import notice
from telephony.audio import FRAME_BYTES, FRAME_MS, SAMPLE_WIDTH, hold_tone_pcm
from telephony.hold_music import TRACKS, track_pcm

log = logging.getLogger(__name__)

FADE_FRAMES = 200 // FRAME_MS  # 200 ms: music fades in and out over this, so it never starts or stops with a click
FRAME_SAMPLES = FRAME_BYTES // SAMPLE_WIDTH
DEFAULT_EVERY = 45.0
MAX_UPLOAD_BYTES = 8000 * SAMPLE_WIDTH * 605  # ten minutes at 8 kHz, and a little over
CACHE_SIZE = 16
_KEY = re.compile(r"[0-9a-f]{64}")
_cache: "OrderedDict[tuple[str, int, str], bytes]" = OrderedDict()
_lock = threading.Lock()


class WaitingPlayer:
    """Plays one wait, 20 ms at a time: the music on a loop, with a message every `every` seconds of music, in turn.

    frame(True) while the caller is waiting and nothing else is being said; frame(False) otherwise (the receptionist
    is speaking, or the wait is over): what was playing then fades out over FADE_FRAMES and stops. Music fades back in
    when the wait goes on. None: nothing to send this frame (silence)."""

    def __init__(self, music: bytes | None, messages: Sequence[bytes] = (), every: float = DEFAULT_EVERY, *,
                 fade_in: bool = True, name: str = "music") -> None:
        self.name = name
        self._music = music if music and len(music) >= SAMPLE_WIDTH else None
        self._messages = [m for m in messages if m]
        self._every = max(1, round(every * 1000 / FRAME_MS))
        self._pos = 0
        self._started = False  # nothing fades out before anything has played
        self._gain = 0.0 if fade_in else 1.0
        self._since = 0  # frames of waiting since the last message ended (or since the wait began)
        self._message: bytes | None = None
        self._message_pos = 0
        self._next_message = 0

    @property
    def sounding(self) -> bool:
        """Something is still to be heard: playing, or fading out."""
        return self._started and self._gain > 0 and (self._message is not None or self._music is not None)

    def _music_chunk(self) -> bytes:
        music = self._music
        assert music is not None
        chunk = (music[self._pos:self._pos + FRAME_BYTES] + music * (1 + FRAME_BYTES // len(music)))[:FRAME_BYTES]
        self._pos = (self._pos + FRAME_BYTES) % len(music)
        return chunk

    def _message_chunk(self) -> bytes:
        message = self._message
        assert message is not None
        chunk = message[self._message_pos:self._message_pos + FRAME_BYTES]
        self._message_pos += FRAME_BYTES
        if self._message_pos >= len(message):
            self._message = None  # the music fades back in from where it was
            self._gain = 0.0
            self._since = 0
        return chunk.ljust(FRAME_BYTES, b"\x00")

    def _ramp(self, chunk: bytes, target: float) -> bytes:
        start = self._gain
        step = 1.0 / FADE_FRAMES
        end = min(target, start + step) if target > start else max(target, start - step)
        if abs(end - target) < 1e-9:
            end = target  # tenths don't add up exactly in floating point: land on it
        self._gain = end
        if start == end == 1.0:
            return chunk
        samples = np.frombuffer(chunk, "<i2").astype(np.float64) * np.linspace(start, end, FRAME_SAMPLES)
        return np.rint(samples).astype("<i2").tobytes()

    def frame(self, playing: bool) -> bytes | None:
        if not playing:
            if not self._started or self._gain <= 0:
                return None
            if self._message is not None:
                return self._ramp(self._message_chunk(), 0.0)
            if self._music is None:
                self._gain = 0.0
                return None
            return self._ramp(self._music_chunk(), 0.0)
        self._started = True
        if self._message is None and self._messages and self._since >= self._every:
            if self._music is not None and self._gain > 0:
                return self._ramp(self._music_chunk(), 0.0)  # the music fades out first
            self._message = self._messages[self._next_message % len(self._messages)]
            self._message_pos, self._gain = 0, 1.0
            self._next_message += 1
        if self._message is not None:
            return self._ramp(self._message_chunk(), 1.0)
        self._since += 1
        if self._music is None:
            return None
        return self._ramp(self._music_chunk(), 1.0)


RING = ""  # AI_MOH_CLASS empty: the dialplan rings instead of playing music (Silence, staff dialling out)
_MOH_CLASS = re.compile(r"(?:keevah-[a-z0-9-]{1,72})?")


def transfer_class(config: dict, department: str | None = None) -> str | None:
    """What the caller hears once Asterisk has the call (a cold transfer, press 0, the fallback): the Asterisk music
    on hold class the backend wrote for the department's waiting audio, or the organisation's
    (backend/services/transfer_audio.py); RING for ringing. None: the backend doesn't write Asterisk's configuration,
    so the channel is left as the dialplan set it."""
    settings = config.get("waiting_audio")
    if not isinstance(settings, dict):
        return None
    departments = settings.get("departments") if isinstance(settings.get("departments"), dict) else {}
    choice = departments.get(department) if department else None
    if not isinstance(choice, dict) or "moh" not in choice:
        choice = settings.get("default")
    moh = choice.get("moh") if isinstance(choice, dict) else None
    return moh if isinstance(moh, str) and _MOH_CLASS.fullmatch(moh) else None


def mix(speech: bytes, under: bytes) -> bytes:
    """Two frames played together (a fading wait under the receptionist's first words)."""
    total = np.frombuffer(speech, "<i2").astype(np.int32) + np.frombuffer(under, "<i2").astype(np.int32)
    return np.clip(total, -32768, 32767).astype("<i2").tobytes()


def hold_tone_player() -> WaitingPlayer:
    # The tone's pulses swell in and out by themselves: no fade in.
    return WaitingPlayer(hold_tone_pcm(), fade_in=False, name="hold tone")


def load_upload(folder: Path | str | None, tenant_id: int, key: object) -> bytes | None:
    """An upload's phone-ready audio, by key, from the organisation's own folder; None when there isn't a usable
    one. Kept in memory once read."""
    if folder is None or not isinstance(key, str) or not _KEY.fullmatch(key):
        return None
    slot = (str(folder), int(tenant_id), key)
    with _lock:
        if slot in _cache:
            _cache.move_to_end(slot)
            return _cache[slot]
    path = Path(folder) / str(int(tenant_id)) / f"{key}.pcm"
    try:
        if path.stat().st_size > MAX_UPLOAD_BYTES:
            return None
        pcm = path.read_bytes()
    except OSError:
        return None
    pcm = pcm[:len(pcm) - len(pcm) % SAMPLE_WIDTH]
    if len(pcm) < FRAME_BYTES:
        return None
    with _lock:
        _cache[slot] = pcm
        _cache.move_to_end(slot)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return pcm


class WaitingAudio:
    """Makes each wait's player from the call's settings. The folders are where the backend keeps uploads
    (WAITING_AUDIO_DIR) and spoken recordings (AI_NOTICE_DIR). player() reads files: run it in a worker thread."""

    def __init__(self, waiting_dir: Path | str | None, notice_dir: Path | str | None) -> None:
        self.waiting_dir = waiting_dir
        self.notice_dir = notice_dir

    def player(self, config: dict, department: str | None = None, *, call: str = "") -> WaitingPlayer:
        settings = config.get("waiting_audio")
        if not isinstance(settings, dict):
            return hold_tone_player()
        departments = settings.get("departments") if isinstance(settings.get("departments"), dict) else {}
        choice = departments.get(department) if department else None
        if not isinstance(choice, dict):
            choice = settings.get("default")
        if not isinstance(choice, dict):
            return hold_tone_player()
        tenant_id = int(config.get("tenant_id") or 0)
        source = choice.get("source")
        music: bytes | None
        if source == "silence":
            music, name = None, "silence"
        elif source == "music" and choice.get("track") in TRACKS:
            music, name = track_pcm(choice["track"]), TRACKS[choice["track"]]
        elif source == "custom":
            music, name = load_upload(self.waiting_dir, tenant_id, choice.get("file")), "the organisation's upload"
            if music is None:
                log.warning("Call %s: the waiting audio upload can't be played; the caller hears the hold tone", call)
                return hold_tone_player()
        else:
            if source not in (None, "tone"):
                log.warning("Call %s: unknown waiting audio %r; the caller hears the hold tone", call, source)
            return WaitingPlayer(hold_tone_pcm(), self._messages(choice, tenant_id, call), self._every(choice),
                                 fade_in=False, name="hold tone")
        return WaitingPlayer(music, self._messages(choice, tenant_id, call), self._every(choice), name=name)

    @staticmethod
    def _every(choice: dict) -> float:
        every = choice.get("every")
        return float(every) if isinstance(every, (int, float)) and 10 <= every <= 600 else DEFAULT_EVERY

    def _messages(self, choice: dict, tenant_id: int, call: str) -> list[bytes]:
        found = []
        for message in choice.get("messages") or []:
            if not isinstance(message, dict):
                continue
            if "spoken" in message:
                audio = notice.load(message["spoken"], self.notice_dir) if self.notice_dir is not None else None
            else:
                audio = load_upload(self.waiting_dir, tenant_id, message.get("upload"))
            if audio is None:
                log.warning("Call %s: a waiting message isn't available; it's left out", call)
            else:
                found.append(audio)
        return found
