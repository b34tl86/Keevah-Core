"""Background-noise reduction for a caller's phone audio (8 kHz, 16-bit mono), before it reaches Gemini."""
import numpy as np


class NoiseSuppressor:
    """Streaming spectral noise reduction: a Wiener gain per frequency band over short overlapping frames.

    The noise level in each band is the running minimum of the band's (smoothed) power, allowed to
    creep up 5 dB a second, so it follows steady sounds (air conditioning, fans, line hiss) but not
    speech, which comes and goes. Bands well above that level, where the voice is, pass unchanged;
    bands at the noise level are turned down by up to MAX_REDUCTION_DB. The cap matters: suppressing
    harder leaves "watery" artefacts that confuse speech recognition more than the noise did.

    One instance per call; state carries across chunks, so any chunking gives the same output. Exact
    digital silence (the echo gate's zeros) is passed through without disturbing the noise estimate.
    Output lags input by DELAY_SAMPLES; the silent start-up samples are dropped rather than sent, so
    output sample n lines up with input sample n.
    """

    FRAME = 256  # 32 ms at 8 kHz
    HOP = 128  # 50% overlap
    DELAY_SAMPLES = FRAME - HOP  # 16 ms
    MAX_REDUCTION_DB = 12.0
    _ALPHA = 0.98  # decision-directed smoothing of the a-priori SNR; lower values sound "musical"
    _SMOOTH = 0.7  # power smoothing before minimum tracking
    _RISE = 10 ** (5 / 10 / (8000 / HOP))  # per hop: the noise estimate may rise 5 dB a second
    # Listen for 0.5 s of audio before reducing anything: the first sound may be the caller talking, and
    # learning that as "noise" would turn their first words down. The quiet moments in between set the level.
    _WARMUP_HOPS = 32

    def __init__(self) -> None:
        # Periodic sqrt-Hann for analysis and synthesis: their product overlap-adds to exactly 1.
        self._window = np.sqrt(np.hanning(self.FRAME + 1)[:-1])
        self._floor = 10 ** (-self.MAX_REDUCTION_DB / 20)
        self._frame = np.zeros(self.FRAME)
        self._overlap = np.zeros(self.FRAME)
        self._pending = np.zeros(0)
        self._odd_byte = b""
        self._to_skip = self.DELAY_SAMPLES  # start-up output that only holds the empty history
        self._smoothed: np.ndarray | None = None
        self._noise: np.ndarray | None = None
        self._prev_clean = np.zeros(self.FRAME // 2 + 1)
        self._heard = 0  # hops of real (not digitally silent) audio so far

    def process(self, pcm: bytes) -> bytes:
        """Returns the cleaned audio available so far (whole hops; the rest waits for the next chunk)."""
        pcm = self._odd_byte + pcm
        whole = len(pcm) - len(pcm) % 2
        self._odd_byte = pcm[whole:]
        samples = np.concatenate((self._pending, np.frombuffer(pcm[:whole], "<i2").astype(np.float64)))
        hops = len(samples) // self.HOP
        self._pending = samples[hops * self.HOP:]
        out = np.empty(hops * self.HOP)
        for h in range(hops):
            out[h * self.HOP:(h + 1) * self.HOP] = self._hop(samples[h * self.HOP:(h + 1) * self.HOP])
        skip = min(self._to_skip, len(out))
        self._to_skip -= skip
        return np.clip(np.rint(out[skip:]), -32768, 32767).astype("<i2").tobytes()

    def _hop(self, new: np.ndarray) -> np.ndarray:
        self._frame = np.concatenate((self._frame[self.HOP:], new))
        spectrum = np.fft.rfft(self._frame * self._window)
        power = spectrum.real**2 + spectrum.imag**2
        gain = self._gain(power) if np.count_nonzero(self._frame) > 0.75 * self.FRAME else 1.0
        self._overlap += np.fft.irfft(spectrum * gain, self.FRAME) * self._window
        out = self._overlap[:self.HOP].copy()
        self._overlap = np.concatenate((self._overlap[self.HOP:], np.zeros(self.HOP)))
        return out

    def _gain(self, power: np.ndarray) -> np.ndarray:
        if self._smoothed is None:
            self._smoothed = power
        else:
            self._smoothed = self._SMOOTH * self._smoothed + (1 - self._SMOOTH) * power
        if self._noise is None:
            self._noise = self._smoothed.copy()
        else:
            self._noise = np.minimum(self._smoothed, self._noise * self._RISE)
        post = power / np.maximum(self._noise, 1e-6)
        self._heard += 1
        if self._heard <= self._WARMUP_HOPS:
            self._prev_clean = post  # as if passed unchanged, so the gain starts from the right place
            return np.ones_like(post)
        prio = self._ALPHA * self._prev_clean + (1 - self._ALPHA) * np.maximum(post - 1, 0)
        gain = np.maximum(prio / (1 + prio), self._floor)
        self._prev_clean = gain**2 * post
        return gain
