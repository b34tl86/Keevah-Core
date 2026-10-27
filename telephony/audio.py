"""16-bit mono PCM resampling (a filtered polyphase resampler on numpy) and small audio helpers."""
import functools
import math
import sys
import warnings
from array import array

import numpy as np

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

SAMPLE_WIDTH = 2
ASTERISK_RATE = 8000
GEMINI_INPUT_RATE = 16000
GEMINI_OUTPUT_RATE = 24000
FRAME_MS = 20
FRAME_BYTES = ASTERISK_RATE * SAMPLE_WIDTH * FRAME_MS // 1000  # 320

# Resampling filter, as fractions of the lower rate's Nyquist frequency (4 kHz for phone audio):
# speech passes untouched up to PASS_EDGE (3.4 kHz) and is cut by STOPBAND_DB from STOP_EDGE (4 kHz).
PASS_EDGE, STOP_EDGE, STOPBAND_DB = 0.85, 1.0, 80.0
_BLOCK = 2048  # outputs computed at a time, to bound memory when converting long buffers in one call


@functools.cache
def _polyphase_filter(up: int, down: int, src_rate: int) -> np.ndarray:
    """Windowed-sinc low-pass for resampling by up/down, split into `up` phases of equal length.

    The cut-off sits below the lower rate's Nyquist frequency so nothing the new rate can't carry
    survives: without it, the 4-12 kHz part of a voice folds back into the phone band as a harsh,
    buzzy edge (downsampling), or mirror images appear above the original band (upsampling).
    """
    high_rate = src_rate * up
    nyquist = min(src_rate, src_rate * up / down) / 2
    cutoff, transition = (PASS_EDGE + STOP_EDGE) / 2 * nyquist, (STOP_EDGE - PASS_EDGE) * nyquist
    beta = 0.1102 * (STOPBAND_DB - 8.7)
    taps = math.ceil((STOPBAND_DB - 8) / (2.285 * 2 * math.pi * transition / high_rate)) + 1
    taps += -taps % up  # whole number of taps per phase
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * cutoff / high_rate * np.sinc(2 * cutoff / high_rate * n) * np.kaiser(taps, beta)
    h *= up / h.sum()  # unity gain after inserting up-1 zeros between samples
    phases = h.reshape(-1, up).T.copy()  # [phase, tap]: phase p uses h[p], h[p + up], h[p + 2*up], ...
    phases.flags.writeable = False  # shared by every Resampler with this ratio
    return phases


class Resampler:
    """Streaming resampler for 16-bit little-endian mono PCM.

    How it works: resampling by up/down is "insert up-1 zeros between samples, low-pass, keep every
    down-th sample". Only the kept samples are computed, and the zeros are skipped by using one
    phase of the filter per output, so each output is a short dot product over recent input.

    State is kept between chunks, so a stream split into any chunk sizes (even mid-sample) converts
    to exactly the same output as converting it in one go, with no clicks at chunk edges. Output
    is produced as soon as its input arrives; the filter delays the audio by about 4 ms.
    """

    def __init__(self, src_rate: int, dst_rate: int) -> None:
        self.src_rate = src_rate
        self.dst_rate = dst_rate
        g = math.gcd(src_rate, dst_rate)
        self._up, self._down = dst_rate // g, src_rate // g
        self._phases = _polyphase_filter(self._up, self._down, src_rate)
        self._taps = self._phases.shape[1]
        self._history = np.zeros(self._taps - 1)  # the last taps-1 input samples
        self._consumed = 0  # input samples seen so far
        self._produced = 0  # output samples produced so far
        self._odd_byte = b""

    def convert(self, pcm: bytes) -> bytes:
        pcm = self._odd_byte + pcm
        whole = len(pcm) - len(pcm) % SAMPLE_WIDTH
        self._odd_byte = pcm[whole:]
        if not whole:
            return b""
        samples = np.frombuffer(pcm[:whole], "<i2").astype(np.float64)
        signal = np.concatenate((self._history, samples))

        start = self._consumed
        self._consumed += len(samples)
        # Output k needs input up to sample (k * down) // up, so everything below this is ready now.
        ready = -(-self._consumed * self._up // self._down)  # ceiling division, exact for any call length
        first, self._produced = self._produced, ready
        self._history = signal[-(self._taps - 1):]

        out = np.empty(ready - first)
        back = np.arange(self._taps)
        for block in range(first, ready, _BLOCK):
            k = np.arange(block, min(block + _BLOCK, ready))
            newest = (k * self._down) // self._up - start + self._taps - 1  # index into `signal`
            windows = signal[newest[:, None] - back]
            out[block - first:block - first + len(k)] = np.einsum(
                "kt,kt->k", windows, self._phases[(k * self._down) % self._up])
        return np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()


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


HOLD_TONE_HZ = 523.25  # C5: clear on a phone line, and unlike the 440 + 480 Hz of ringback
HOLD_PULSE_SECONDS = 0.5
HOLD_FADE_SECONDS = 0.1  # raised-cosine fade in and out: a soft swell, never a click or a beep
HOLD_CYCLE_SECONDS = 3.0
HOLD_PEAK = 0.07  # of full scale: about -23 dBFS at its peak, well below speech


@functools.cache
def hold_tone_pcm() -> bytes:
    """One cycle of the hold tone the caller hears while Keeva checks with a colleague, at 8 kHz: a soft 0.5 s pulse
    every 3 s. Generated, not a recording, and plain on purpose: a gentle sign the line is still open, not music.
    Whole 20 ms frames long, so it loops without a seam."""
    pulse, total = int(HOLD_PULSE_SECONDS * ASTERISK_RATE), int(HOLD_CYCLE_SECONDS * ASTERISK_RATE)
    n = np.arange(pulse)
    fade = int(HOLD_FADE_SECONDS * ASTERISK_RATE)
    envelope = np.ones(pulse)
    ramp = 0.5 - 0.5 * np.cos(np.pi * np.arange(fade) / fade)
    envelope[:fade], envelope[-fade:] = ramp, ramp[::-1]
    tone = HOLD_PEAK * 32767 * envelope * np.sin(2 * np.pi * HOLD_TONE_HZ * n / ASTERISK_RATE)
    pcm = np.zeros(total)
    pcm[:pulse] = tone
    return np.rint(pcm).astype("<i2").tobytes()
