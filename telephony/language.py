"""The language of a call, owned by code rather than guessed per fragment.

The call starts in the default language (English). It changes only when the
caller keeps speaking another language for several full turns. No network, no
dependencies. Logs carry language codes only, never transcript text.
"""

import logging
import re

logger = logging.getLogger(__name__)

# (low, high, code) letter ranges for scripts that decide the language by themselves.
_SCRIPTS = (
    (0x0900, 0x097F, "hi"),
    (0x0980, 0x09FF, "bn"),
    (0x0B80, 0x0BFF, "ta"),
    (0x0C00, 0x0C7F, "te"),
    (0x0D00, 0x0D7F, "ml"),
    (0x0E00, 0x0E7F, "th"),
    (0x0400, 0x052F, "ru"),
    (0x1100, 0x11FF, "ko"),
    (0x3130, 0x318F, "ko"),
    (0xAC00, 0xD7AF, "ko"),
    (0x4E00, 0x9FFF, "zh"),
    (0x3400, 0x4DBF, "zh"),
    (0x0600, 0x06FF, "arabic"),
    (0x0750, 0x077F, "arabic"),
    (0xFB50, 0xFDFF, "arabic"),
    (0xFE70, 0xFEFF, "arabic"),
)
_URDU_ONLY = set("ٹڈڑںےھہۂۃ")
_PERSIAN_ONLY = set("پچژگکی")

_STOP_WORDS = {
    "en": "the and is are you to of in it that this for with have not what can i me my your would like please do we "
    "on be at me hello thanks".split(),
    "fr": "le la les un une des et est je vous nous de du pour avec que qui pas ce cette bonjour voudrais merci "
    "rendez suis ai mon ma sur au aux".split(),
    "tl": "ang ng sa na mga ako ikaw ka po ba ay kayo ito hindi gusto salamat opo naman magandang ko mo namin natin "
    "kung at si ni kay".split(),
    "es": "el la los las un una y es yo usted nosotros de del para con que por no este esta hola quiero gracias "
    "cita mañana mi tu en se lo".split(),
}
_STOP_SETS = {code: set(words) for code, words in _STOP_WORDS.items()}
_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)


def _script_of(ch: str) -> str | None:
    cp = ord(ch)
    for lo, hi, code in _SCRIPTS:
        if lo <= cp <= hi:
            return code
    if ch.isalpha() and cp < 0x250:
        return "latin"
    return None


def detect(text: str) -> str | None:
    """Language code of the text, or None when unsure (never a guess)."""
    if not text:
        return None
    counts: dict[str, int] = {}
    for ch in text:
        if ch.isalpha():
            script = _script_of(ch)
            if script:
                counts[script] = counts.get(script, 0) + 1
    if not counts:
        return None
    script, n = max(counts.items(), key=lambda kv: kv[1])
    if script == "arabic":
        letters = set(text)
        if letters & _URDU_ONLY:
            return "ur"
        if letters & _PERSIAN_ONLY:
            return "fa"
        return "ar"
    if script != "latin":
        return script
    words = [w.lower() for w in _WORD.findall(text)]
    scores = {code: sum(1 for w in words if w in stops) for code, stops in _STOP_SETS.items()}
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
    best, best_n = ranked[0]
    second_n = ranked[1][1]
    if best_n < 2 or best_n <= second_n:
        return None
    return best


class LanguageTracker:
    """Holds the language of one call; one fragment never changes it."""

    def __init__(self, default: str = "en", *, switch_after: int = 2, min_chars: int = 12):
        self._established = default
        self._switch_after = switch_after
        self._min_chars = min_chars
        self._pending: dict[str, int] = {}
        self._recent_caller: str | None = None  # language of the caller's latest long turn
        self.flips = 0

    @property
    def established(self) -> str:
        return self._established

    def _caller_lang(self, text: str) -> str | None:
        if len((text or "").strip()) < self._min_chars:
            return None
        return detect(text)

    def observe_caller(self, text: str) -> None:
        lang = self._caller_lang(text)
        if lang is None:
            return
        self._recent_caller = lang
        if lang == self._established:
            self._pending.clear()
            return
        self._pending[lang] = self._pending.get(lang, 0) + 1
        if self._pending[lang] >= self._switch_after:
            self._established = lang
            self._pending.clear()

    def observe_ai(self, text: str) -> bool:
        """True when the AI spoke a language other than the call's, and the caller did not just do so."""
        lang = self._caller_lang(text)
        if lang is None or lang == self._established:
            return False
        if lang == self._recent_caller:
            return False
        self.flips += 1
        logger.info("language_flip established=%s spoke=%s", self._established, lang)
        return True
