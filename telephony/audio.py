"""16-bit mono PCM resampling (stdlib audioop; the audioop-lts backport on Python >= 3.13)."""
import functools
import math
import sys
import warnings
from array import array

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

SAMPLE_WIDTH = 2
ASTERISK_RATE = 8000
GEMINI_INPUT_RATE = 16000
GEMINI_OUTPUT_RATE = 24000
FRAME_MS = 20
FRAME_BYTES = ASTERISK_RATE * SAMPLE_WIDTH * FRAME_MS // 1000  # 320


class Resampler:
    """Keeps filter state between chunks so a stream converts without clicks at chunk edges."""

    def __init__(self, src_rate: int, dst_rate: int) -> None:
        self.src_rate = src_rate
        self.dst_rate = dst_rate
        self._state = None

    def convert(self, pcm: bytes) -> bytes:
        if not pcm:
            return b""
        if len(pcm) % SAMPLE_WIDTH:
            pcm = pcm[:-1]
        out, self._state = audioop.ratecv(pcm, SAMPLE_WIDTH, 1, self.src_rate, self.dst_rate, self._state)
        return out


def frame_rms(pcm: bytes) -> int:
    return audioop.rms(pcm, SAMPLE_WIDTH) if pcm else 0


@functools.cache
def ringback_pcm() -> bytes:
    """One 6 s cycle of North American ringback (440 + 480 Hz, 2 s on, 4 s off) at 8 kHz."""
    on_samples, total_samples = 2 * ASTERISK_RATE, 6 * ASTERISK_RATE
    amplitude = 0.12 * 32767
    tone = array("h", (
        int(amplitude * (math.sin(2 * math.pi * 440 * n / ASTERISK_RATE) + math.sin(2 * math.pi * 480 * n / ASTERISK_RATE)) / 2)
        for n in range(on_samples)
    ))
    tone.extend([0] * (total_samples - on_samples))
    if sys.byteorder != "little":
        tone.byteswap()
    return tone.tobytes()


def resample_8k_to_16k(pcm: bytes) -> bytes:
    return Resampler(ASTERISK_RATE, GEMINI_INPUT_RATE).convert(pcm)


def resample_24k_to_8k(pcm: bytes) -> bytes:
    return Resampler(GEMINI_OUTPUT_RATE, ASTERISK_RATE).convert(pcm)
