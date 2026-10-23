"""Background-noise reduction for the caller's audio (8 kHz phone audio, before it reaches Gemini)."""
import numpy as np

from telephony.noise import NoiseSuppressor

RATE = 8000


def _pcm(x: np.ndarray) -> bytes:
    return np.clip(np.rint(x), -32768, 32767).astype("<i2").tobytes()


def _run(ns: NoiseSuppressor, pcm: bytes, chunk: int = 320) -> np.ndarray:
    out = b"".join(ns.process(pcm[i:i + chunk]) for i in range(0, len(pcm), chunk))
    return np.frombuffer(out, "<i2").astype(np.float64)


def _rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(x**2)))


def _noise(secs: float, level: float, seed: int = 0) -> np.ndarray:
    return np.random.default_rng(seed).normal(0, level, int(RATE * secs))


def _speechlike(secs: float, amp: float = 6000) -> np.ndarray:
    # Voiced-speech stand-in: a 150 Hz harmonic series, switched on and off like syllables.
    t = np.arange(int(RATE * secs)) / RATE
    tone = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 15))
    syllables = (np.sin(2 * np.pi * 3 * t) > -0.2).astype(float)
    return amp * tone / np.max(np.abs(tone)) * syllables


def test_steady_background_noise_is_reduced():
    noise = _noise(4, 800)
    out = _run(NoiseSuppressor(), _pcm(noise))
    settled = out[RATE * 2:]  # after it has learned the noise
    assert 20 * np.log10(_rms(settled) / _rms(noise[RATE * 2:])) < -8


def test_speech_keeps_its_level_over_the_noise():
    noise, speech = _noise(6, 400, seed=1), _speechlike(6)
    out = _run(NoiseSuppressor(), _pcm(noise + speech))
    window = slice(RATE * 3, RATE * 5)  # output lines up with input sample for sample
    assert abs(20 * np.log10(_rms(out[window]) / _rms(speech[window]))) < 1.5


def test_a_caller_who_talks_straight_away_is_not_turned_down():
    # The first audio it hears may be speech (e.g. right after the echo gate's silence); it must not be learnt as noise.
    noise, speech = _noise(3, 300, seed=3), _speechlike(3)
    out = _run(NoiseSuppressor(), _pcm(noise + speech))
    start = slice(0, RATE // 2)
    assert abs(20 * np.log10(_rms(out[start]) / _rms(speech[start]))) < 1.5


def test_output_starts_with_the_input_not_with_start_up_silence():
    tone = 3000 * np.sin(2 * np.pi * 440 * np.arange(RATE) / RATE)
    out = _run(NoiseSuppressor(), _pcm(tone))
    # Aligned from the first sample. (Only the first 10 ms: a steady tone is exactly what it then learns as noise.)
    assert np.max(np.abs(out[:80] - tone[:80])) < 0.02 * 3000


def test_attenuation_is_capped_so_speech_never_disappears():
    # Deep suppression makes "watery" artefacts that confuse speech recognition; never go below the floor.
    noise = _noise(4, 800)
    out = _run(NoiseSuppressor(), _pcm(noise))
    floor_db = 20 * np.log10(_rms(out[RATE * 2:]) / _rms(noise[RATE * 2:]))
    assert floor_db > -NoiseSuppressor.MAX_REDUCTION_DB - 3


def test_output_does_not_depend_on_how_the_input_is_chunked():
    pcm = _pcm(_noise(1, 600) + _speechlike(1))
    whole = _run(NoiseSuppressor(), pcm, chunk=len(pcm))
    for chunk in (2, 160, 320, 333, 1000):
        assert np.array_equal(_run(NoiseSuppressor(), pcm, chunk=chunk), whole)


def test_silence_in_gives_silence_out_and_the_output_keeps_pace():
    ns = NoiseSuppressor()
    out = _run(ns, bytes(RATE * 2))
    assert not out.any()
    # One second in, one second out, less the delay and at most one block still waiting for input.
    assert RATE - len(out) < NoiseSuppressor.DELAY_SAMPLES + NoiseSuppressor.HOP


def test_digital_silence_from_the_echo_gate_does_not_reset_the_noise_estimate():
    # The echo gate replaces caller audio with exact zeros while the AI talks; the noise level must survive that.
    noise = _noise(5, 800, seed=2)
    noise[RATE * 2:RATE * 3] = 0
    out = _run(NoiseSuppressor(), _pcm(noise))
    after = slice(RATE * 3 + 800, RATE * 4)
    assert 20 * np.log10(_rms(out[after]) / _rms(noise[after])) < -8
