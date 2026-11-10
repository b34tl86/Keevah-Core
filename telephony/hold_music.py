"""Keevah's built-in hold music, and the levels every piece of waiting audio is brought to.

The four tracks are generated here, note by note: they are not recordings, so there is nothing to license and nothing to
download. Each is rendered once per process, at the phone line's 8 kHz, from fixed note lists, so it is the same every
time. Notes are placed on a circle the length of the loop: a note still ringing at the end carries on at the start, so
the loop has no seam to hear. Partials above 3.5 kHz are left out (a phone line carries up to about 3.4 kHz).

Levels: music sits at about the hold tone's level, well below speech (MUSIC_RMS, MUSIC_PEAK); a spoken message a little
below speech (MESSAGE_RMS). even_out() brings uploads to them too (backend/services/waiting_audio.py).
"""
import functools
import math

import numpy as np

from telephony.audio import ASTERISK_RATE

RATE = ASTERISK_RATE
TOP_PARTIAL_HZ = 3500.0
MUSIC_RMS = 0.03  # of full scale: about -30 dBFS, near the hold tone's (-26 dBFS in its pulse), well below speech
MUSIC_PEAK = 0.12  # about -18 dBFS: never louder than this
MESSAGE_RMS = 0.07  # about -23 dBFS: a spoken message, a little below the receptionist's speech
MESSAGE_PEAK = 0.5
EVEN_WINDOW_SECONDS = 0.4  # loudness is measured over windows this long
EVEN_RANGE_DB = 6.0  # a quiet or loud passage is moved this far towards the level at most: evened, not flattened
QUIET_DB = -50.0  # windows quieter than this (below the file's own loudness) aren't measured
NOTE_RELEASE_SECONDS = 0.05  # every note ends with a short fade: never a click

# id -> name, in the order the dashboard offers them.
TRACKS: dict[str, str] = {
    "calm-piano": "Calm piano",
    "soft-acoustic": "Soft acoustic",
    "light-corporate": "Light corporate",
    "ambient": "Ambient",
}

_SEMITONES = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def hz(note: str) -> float:
    """"A4" -> 440.0; sharps (#) and flats (b) allowed: "F#3", "Bb2"."""
    name, rest = note[0], note[1:]
    shift = 0
    while rest and rest[0] in "#b":
        shift += 1 if rest[0] == "#" else -1
        rest = rest[1:]
    midi = 12 * (int(rest) + 1) + _SEMITONES[name] + shift
    return 440.0 * 2 ** ((midi - 69) / 12)


# ------------------------------------------------------------------ levels


def to_pcm(samples: np.ndarray) -> bytes:
    """Floats in -1..1 as 16-bit little-endian PCM."""
    return np.clip(np.rint(samples * 32767), -32768, 32767).astype("<i2").tobytes()


def from_pcm(pcm: bytes) -> np.ndarray:
    pcm = pcm[:len(pcm) - len(pcm) % 2]
    return np.frombuffer(pcm, "<i2").astype(np.float64) / 32768


def limit(samples: np.ndarray, peak: float) -> np.ndarray:
    """Peaks over 80% of `peak` are rounded off smoothly (never past `peak`), the rest left exactly as they are."""
    knee = 0.8 * peak
    over = np.abs(samples) > knee
    if not over.any():
        return samples
    out = samples.copy()
    mag = np.abs(samples[over])
    out[over] = np.sign(samples[over]) * (knee + (peak - knee) * np.tanh((mag - knee) / (peak - knee)))
    return out


def _window_rms(samples: np.ndarray, size: int) -> np.ndarray:
    count = max(1, len(samples) // size)
    trimmed = samples[:count * size] if len(samples) >= size else np.pad(samples, (0, size - len(samples)))
    return np.sqrt(np.mean(trimmed.reshape(count, size) ** 2, axis=1))


def even_out(samples: np.ndarray, rms: float, peak: float, *, evened: bool = True) -> np.ndarray:
    """Bring `samples` to `rms` (measured where there is sound), with its quiet and loud passages moved up to
    EVEN_RANGE_DB towards it (evened=False: one gain for the whole), then its peaks limited to `peak`. All-silent
    audio comes back as it is."""
    size = max(1, int(EVEN_WINDOW_SECONDS * RATE))
    levels = _window_rms(samples, size)
    loudest = levels.max(initial=0.0)
    if loudest <= 1e-6:
        return samples
    heard = levels > loudest * 10 ** (QUIET_DB / 20)
    overall = rms / math.sqrt(np.mean(levels[heard] ** 2))
    if not evened or len(levels) < 2:
        return limit(samples * overall, peak)
    spread = 10 ** (EVEN_RANGE_DB / 20)
    gains = np.where(heard, np.clip(rms / np.maximum(levels, 1e-9), overall / spread, overall * spread), overall)
    centres = (np.arange(len(gains)) + 0.5) * size
    return limit(samples * np.interp(np.arange(len(samples)), centres, gains), peak)


def trim_silence(samples: np.ndarray, *, below_db: float = -40.0, keep_seconds: float = 0.05) -> np.ndarray:
    """Without the silence at the start and the end: anything more than `below_db` under the loudest 10 ms (or below
    -60 dBFS), keeping `keep_seconds` either side of the sound."""
    size = RATE // 100
    if len(samples) < size:
        return samples
    levels = _window_rms(samples, size)
    floor = max(levels.max() * 10 ** (below_db / 20), 10 ** (-60 / 20))
    loud = np.flatnonzero(levels > floor)
    if not len(loud):
        return samples[:0]
    keep = int(keep_seconds * RATE)
    return samples[max(0, loud[0] * size - keep):min(len(samples), (loud[-1] + 1) * size + keep)]


def seamless(samples: np.ndarray, *, fade_seconds: float = 0.5) -> np.ndarray:
    """A loop of `samples` with no seam: the last `fade_seconds` are crossfaded (equal power) into the start, so the
    end runs straight on into the beginning without a click or a gap. A little shorter than what it was given."""
    fade = min(int(fade_seconds * RATE), len(samples) // 4)
    if fade < 2:
        return samples
    t = np.linspace(0.0, 1.0, fade, endpoint=False)
    out = samples[:-fade].copy()
    out[:fade] = samples[:fade] * np.sin(t * math.pi / 2) + samples[-fade:] * np.cos(t * math.pi / 2)
    return out


# ------------------------------------------------------------------ instruments


def _tone(freq: float, seconds: float, partials: list[tuple[float, float, float]], attack: float) -> np.ndarray:
    """A note: (ratio to `freq`, amplitude, decay time in seconds) per partial, a short attack and a short release."""
    t = np.arange(int(seconds * RATE)) / RATE
    out = np.zeros(len(t))
    for ratio, amp, decay in partials:
        f = freq * ratio
        if f >= TOP_PARTIAL_HZ:
            continue
        out += amp * np.exp(-t / decay) * np.sin(2 * math.pi * f * t)
    out *= np.minimum(1.0, t / attack)
    release = min(int(NOTE_RELEASE_SECONDS * RATE), len(out))
    out[len(out) - release:] *= 0.5 + 0.5 * np.cos(np.linspace(0, math.pi, release))
    return out


def piano(freq: float, seconds: float = 2.6) -> np.ndarray:
    # Slightly stretched partials, the higher ones dying away first: a soft felt piano.
    partials = [(n * math.sqrt(1 + 0.0004 * n * n), 1 / n ** 1.5, 1.6 / (1 + 0.6 * (n - 1))) for n in range(1, 8)]
    return _tone(freq, seconds, partials, attack=0.006)


def pluck(freq: float, seconds: float = 2.0) -> np.ndarray:
    # A string plucked near its end: the harmonics a guitar's fingerpicking gives, fading fast.
    partials = [(n, abs(math.sin(n * math.pi * 0.18)) / n ** 1.2, 1.1 / (1 + 0.9 * (n - 1))) for n in range(1, 10)]
    return _tone(freq, seconds, partials, attack=0.003)


def mallet(freq: float, seconds: float = 0.7) -> np.ndarray:
    return _tone(freq, seconds, [(1, 1.0, 0.45), (3.9, 0.22, 0.1), (9.2, 0.05, 0.04)], attack=0.004)


def bell(freq: float, seconds: float = 3.0) -> np.ndarray:
    return _tone(freq, seconds, [(1, 1.0, 1.8), (2.76, 0.3, 0.7), (5.4, 0.1, 0.35)], attack=0.004)


def pad(freq: float, seconds: float, swell: float) -> np.ndarray:
    """A held note that swells in and out over `swell` seconds: two voices a hair apart, so it breathes."""
    t = np.arange(int(seconds * RATE)) / RATE
    out = np.zeros(len(t))
    for detune in (0.9975, 1.0025):
        for n in range(1, 5):
            f = freq * detune * n
            if f < TOP_PARTIAL_HZ:
                out += 0.5 / n ** 1.6 * np.sin(2 * math.pi * f * t + n)
    edge = min(int(swell * RATE), len(out) // 2)
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0, math.pi, edge))
    out[:edge] *= ramp
    out[len(out) - edge:] *= ramp[::-1]
    return out


def _place(loop: np.ndarray, at_seconds: float, sound: np.ndarray, gain: float) -> None:
    """Add `sound` to the loop at `at_seconds`, wrapping past the end back to the start."""
    sound = sound[:len(loop)]
    start = int(round(at_seconds * RATE)) % len(loop)
    index = (start + np.arange(len(sound))) % len(loop)
    loop[index] += gain * sound


# ------------------------------------------------------------------ the tracks


def _calm_piano() -> np.ndarray:
    beat = 60 / 66
    chords = [("C4", "E4", "G4", "C5", "E5"), ("A3", "C4", "E4", "A4", "C5"),
              ("F3", "A3", "C4", "F4", "A4"), ("G3", "B3", "D4", "G4", "B4")]
    melody = [("G5", "E5", "D5", "E5"), ("E5", "C5", "B4", "C5"), ("A4", "C5", "D5", "C5"), ("B4", "D5", "G5", "F5")]
    arpeggios = ((0, 1, 2, 3, 4, 3, 2, 1), (0, 2, 3, 4, 3, 2, 1, 2))
    loop = np.zeros(int(len(chords) * 8 * beat * RATE))
    for c, chord in enumerate(chords):
        start = c * 8 * beat
        _place(loop, start, piano(hz(chord[0]) / 2, 4.0), 0.55)
        for bar, pattern in enumerate(arpeggios):
            for step, index in enumerate(pattern):
                _place(loop, start + bar * 4 * beat + step * beat / 2, piano(hz(chord[index])), 0.32)
        for note, at in zip(melody[c], (0, 3, 4, 6)):
            _place(loop, start + at * beat, piano(hz(note), 3.0), 0.38)
    return loop


def _soft_acoustic() -> np.ndarray:
    beat = 60 / 84
    chords = [(("G2", "D3"), ("B3", "D4", "G4")), (("D3", "A3"), ("A3", "D4", "F#4")),
              (("E2", "B2"), ("G3", "B3", "E4")), (("C3", "G3"), ("G3", "C4", "E4"))]
    # Each bar's eight picks: b = the bass string, u = an upper string.
    picks = (("b", 0), ("u", 0), ("u", 1), ("u", 2), ("b", 1), ("u", 1), ("u", 2), ("u", 0))
    loop = np.zeros(int(len(chords) * 8 * beat * RATE))
    for c, (bass, upper) in enumerate(chords):
        for bar in range(2):
            start = (c * 2 + bar) * 4 * beat
            for step, (string, index) in enumerate(picks):
                note, gain = (bass[index], 0.6) if string == "b" else (upper[index], 0.42 if step % 2 else 0.5)
                _place(loop, start + step * beat / 2, pluck(hz(note)), gain)
    return loop


def _light_corporate() -> np.ndarray:
    beat = 60 / 100
    chords = [("D4", "F#4", "A4"), ("A3", "C#4", "E4"), ("B3", "D4", "F#4"), ("G3", "B3", "D4")]
    pulse = (0, 2, 1, 2, 0, 2, 1, 2)  # which chord note each eighth's mallet plays, an octave up
    loop = np.zeros(int(2 * len(chords) * 4 * beat * RATE))
    for bar in range(2 * len(chords)):
        chord = chords[bar % len(chords)]
        start = bar * 4 * beat
        for note in chord:
            _place(loop, start, pad(hz(note), 4 * beat + 0.6, 0.6), 0.16)
        _place(loop, start, pluck(hz(chord[0]) / 2, 1.2), 0.55)
        _place(loop, start + 2 * beat, pluck(hz(chord[0]) / 2, 1.2), 0.45)
        for step, index in enumerate(pulse):
            freq = hz(chord[index]) * 2
            if bar >= len(chords) and step >= 6:
                freq *= 2 ** (2 / 12)  # the second time round, each bar ends a step higher
            _place(loop, start + step * beat / 2, mallet(freq), 0.3)
    return loop


def _ambient() -> np.ndarray:
    span = 8.0
    chords = [("C4", "E4", "G4", "B4"), ("A3", "C4", "E4", "G4"), ("F3", "A3", "C4", "E4"), ("G3", "B3", "D4", "E4")]
    bells = ("E5", "G5", "A5", "C6", "D5", "G5", "E5", "C6")
    loop = np.zeros(int(len(chords) * span * RATE))
    for c, chord in enumerate(chords):
        for note in chord:
            _place(loop, c * span - 1.5, pad(hz(note), span + 3.0, 3.0), 0.2)
    for b, note in enumerate(bells):
        _place(loop, b * span / 2 + 1.0, bell(hz(note)), 0.22)
    return loop


_RENDER = {"calm-piano": _calm_piano, "soft-acoustic": _soft_acoustic, "light-corporate": _light_corporate,
           "ambient": _ambient}


@functools.cache
def track_pcm(track: str) -> bytes:
    """One loop of a built-in track at 8 kHz, 16-bit mono, at the music level. Rendered on first use, then kept.
    One gain for the whole loop, so it joins end to start exactly. KeyError for a track that isn't one."""
    samples = _RENDER[track]()
    return to_pcm(even_out(samples, MUSIC_RMS, MUSIC_PEAK, evened=False))
