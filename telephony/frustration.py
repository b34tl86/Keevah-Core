"""Spotting a frustrated or stuck caller from the transcript (issue #42).

Keeva herself is the main judge: she hears the caller's tone, and her instructions ask her to call
`flag_needs_attention` when she notices the signs. These are the cheap signals Keevah can see without the model, from
speech-to-text, so they are kept narrow: a caller asking for a human rather than the AI, the same request said twice,
or Keeva saying twice that she can't help. A raised voice isn't measured: phone lines level the volume, so loudness
says little; the model hears the tone itself.

A caller asking for a department ("can I speak to billing") is ordinary routing, not a sign, and is never flagged."""
import re

# Asking for a human rather than the AI. "Someone" alone is too common ("I need someone to fix the AC").
_PERSON = (r"(?:real\s+|actual\s+|live\s+)?(?:person|human(?:\s+being)?|agent|manager|supervisor|operator|"
           r"representative)")
_ASKS_FOR_PERSON = [
    re.compile(p, re.IGNORECASE) for p in (
        rf"\b(?:speak|talk|chat)\s+(?:to|with)\s+(?:a\s+|an\s+|the\s+|your\s+|someone,?\s+a\s+)?{_PERSON}\b",
        rf"\b(?:put|transfer|connect|pass)\s+me\s+(?:through\s+)?(?:to|with)\s+(?:a\s+|an\s+|the\s+|your\s+)?{_PERSON}\b",
        rf"\b(?:get|give)\s+me\s+(?:a\s+|an\s+|the\s+|your\s+)?{_PERSON}\b",
        r"\b(?:real|actual|live)\s+(?:person|human|agent)\b",
        r"\bhuman\s+being\b",
        r"\bare\s+you\s+a\s+(?:robot|bot|machine)\b.{0,40}\b(?:person|human)\b",
    )
]
# Keeva saying she can't help.
_CANT_HELP = re.compile(
    r"\b(?:I\s+)?(?:don't|do\s+not|doesn't)\s+have\s+(?:that|this|any|the|those|these)?\s*(?:information|info|details)\b"
    r"|\bI'?m\s+(?:not\s+able|unable)\s+to\s+(?:help|answer|find)\b"
    r"|\bI\s+(?:can't|cannot|can\s+not)\s+(?:help\s+with|answer|find)\b",
    re.IGNORECASE)
REPEAT_MIN_WORDS = 4  # "yes", "no", "that's right" said twice are answers, not a request repeated
REPEAT_OVERLAP = 0.8  # share of words two turns have in common to count as the same request
CANT_HELP_TIMES = 2

ASKED_FOR_PERSON = "Asked for a person"
REPEATED = "Repeated the same request"
COULD_NOT_HELP = "Keeva couldn't help twice"


def asks_for_person(text: str) -> bool:
    words = " ".join((text or "").split())
    return any(m.search(words) for m in _ASKS_FOR_PERSON)


def cant_help(text: str) -> bool:
    return bool(_CANT_HELP.search(" ".join((text or "").replace("’", "'").split())))


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", (text or "").casefold()))


def _same_request(a: set[str], b: set[str]) -> bool:
    if len(a) < REPEAT_MIN_WORDS or len(b) < REPEAT_MIN_WORDS:
        return False
    return len(a & b) / len(a | b) >= REPEAT_OVERLAP


def signal(transcripts: list[dict], failed_lookups: int = 0) -> str | None:
    """The first sign the transcript shows, as a short reason for the dashboard; None when there is none.
    failed_lookups: knowledge searches on this call that found nothing, each a time Keeva couldn't help."""
    seen: list[set[str]] = []
    cant = 0
    for entry in transcripts:
        text = entry.get("text") or ""
        if entry.get("speaker") == "caller":
            if asks_for_person(text):
                return ASKED_FOR_PERSON
            words = _words(text)
            if any(_same_request(words, earlier) for earlier in seen):
                return REPEATED
            seen.append(words)
        elif entry.get("speaker") == "ai" and cant_help(text):
            cant += 1
    if max(cant, failed_lookups) >= CANT_HELP_TIMES:
        return COULD_NOT_HELP
    return None
