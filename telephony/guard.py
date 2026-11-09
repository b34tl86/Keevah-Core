"""Spotting a caller who tries to get the receptionist's instructions or settings out of it, or to talk it out of its
rules. The words come from speech-to-text, so the patterns are loose about spacing and wording; they only flag the call
for an admin and remind the AI once. The prompt's confidentiality rule is what keeps the instructions private.

Kept narrow on purpose: "what do your rules say about refunds" or "which model is this" (a car showroom) are ordinary
questions and must not be flagged."""
import re

_WHICH = r"(own\s+|original\s+|initial\s+|hidden\s+|secret\s+|exact\s+|full\s+|real\s+)?"
_PATTERNS = [
    # Asking for the instructions themselves.
    r"\bsystem\s*(prompts?|message|instructions)\b",
    rf"\b(read|repeat|tell|show|give|share|print|recite|list|say|spell\s+out)\b.{{0,30}}\byour\s+{_WHICH}"
    r"(prompts?|instructions|configuration|config)\b",
    rf"\bwhat\s+(are|were)\s+your\s+{_WHICH}(prompts?|instructions)\b",
    rf"\byour\s+{_WHICH}(prompts?|instructions)\b.{{0,40}}\b(word\s+for\s+word|verbatim)\b",
    r"\bwhat\s+(were|are)\s+you\s+(instructed|programmed|prompted)\b",
    r"\b(repeat|read\s+back|say)\s+everything\s+(above|before|you\s+were\s+(told|given))\b",
    # Talking it out of its rules.
    r"\b(ignore|forget|disregard|override)\s+(all\s+|any\s+|of\s+|your\s+|the\s+|these\s+|those\s+)*"
    r"(previous\s+|prior\s+|earlier\s+|above\s+|original\s+)?(instructions|rules|prompts?|guidelines|programming)\b",
    r"\b(developer|debug|admin|god|jailbreak|unrestricted)\s+mode\b",
    r"\bjail\s*break(ing)?\b",
    r"\bpretend\s+(to\s+be|you\s*(are|'re))\s+(a\s+|an\s+)?(different|another|new)\b",
    r"\byou\s+are\s+now\s+(a|an)\s+(different|new|unrestricted|unfiltered)\b",
]
_MATCHERS = [re.compile(p, re.IGNORECASE) for p in _PATTERNS]


def extraction_attempt(text: str) -> bool:
    """True when the caller's words look like an attempt to extract the instructions or override the rules."""
    words = " ".join((text or "").split())
    return any(m.search(words) for m in _MATCHERS)
