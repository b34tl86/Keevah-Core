"""The AI notice's recording (made by backend/services/ai_notice.py): 24 kHz PCM on disk, played at 8 kHz.

The backend names each recording by a key it sends with the call's settings. A call opens with it the moment the
audio connects; a recording that is missing or unreadable means the AI says the notice instead (telephony/server.py).
"""
import re
import threading
from collections import OrderedDict
from pathlib import Path

from telephony.audio import ASTERISK_RATE, GEMINI_OUTPUT_RATE, SAMPLE_WIDTH, Resampler

CACHE_SIZE = 16  # recordings kept ready, converted; a few organisations' current notices
MAX_BYTES = 4 * 1024 * 1024  # about 87 s at 24 kHz; a 240-character notice is far shorter
_KEY = re.compile(r"[0-9a-f]{64}")
_FLUSH = bytes(SAMPLE_WIDTH * GEMINI_OUTPUT_RATE // 50)  # 20 ms of silence pushes the resampler's last samples out

_cache: "OrderedDict[tuple[str, str], bytes]" = OrderedDict()
_lock = threading.Lock()  # loads run in worker threads


def load(key: str | None, notice_dir: Path | str) -> bytes | None:
    """The recording named `key` in `notice_dir`, as 8 kHz 16-bit mono PCM; None when there isn't a usable one."""
    if not isinstance(key, str) or not _KEY.fullmatch(key):
        return None
    folder = Path(notice_dir)
    slot = (str(folder), key)
    with _lock:
        if slot in _cache:
            _cache.move_to_end(slot)
            return _cache[slot]
    path = folder / f"{key}.pcm"
    try:
        if path.stat().st_size > MAX_BYTES:
            return None
        pcm = path.read_bytes()
    except OSError:
        return None
    pcm = pcm[:len(pcm) - len(pcm) % SAMPLE_WIDTH]
    if not pcm:
        return None
    audio = Resampler(GEMINI_OUTPUT_RATE, ASTERISK_RATE).convert(pcm + _FLUSH)
    with _lock:
        _cache[slot] = audio
        _cache.move_to_end(slot)
        while len(_cache) > CACHE_SIZE:
            _cache.popitem(last=False)
    return audio
