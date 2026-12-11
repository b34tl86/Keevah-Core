"""Finding the manuals' sections for a question (#62): the help chat's retrieval step.

Words. The question and each section are folded the same way (compatibility forms made plain, case folded, accents
dropped: "ＰÁSSWORD" is "password"), apostrophes dropped ("can't" is "cant"), spellings that span words made one word
(PHRASES: "log in", "sign-in" and "login" are "signin"; "e-mail" is "email"), split on anything that is not a letter or
a digit, stop words and bare numbers dropped, a few spellings made one (SYNONYMS), and given a light suffix strip, so
"blocking", "blocked" and "blocks" are all "block". A question word the manuals never use is matched
loosely, at FUZZY_WEIGHT: a word of 5+ letters to a word one edit away with the same first letter ("emial" is "email",
"pasword" is "password"; a swap of two letters is one edit), and a word of 3+ letters to the words it starts ("cal" is
"call", "caller", …).

Score, from 0 to 1. Each question word adds HEADING_WEIGHT when it is in the section's title, times the share of the
title's words the question has (HEADING_FOCUS: "Reports" is all about reports, "Opening a report" only half about
opening), and up to BODY_WEIGHT for its count in the body, damped and scaled by the body's length (BM25's
term-frequency curve, K1 and B): an 18,000-character section mentions nearly everything, and must not win on bulk over
a 200-character one. A word counts by how rare it is across the sections (its idf), and the sum is divided by the most
the question could score, so the score is normalised by the question's length and a word found nowhere pulls it down.
Below MIN_SCORE the manuals don't cover the question: no model is asked, and the chat names the closest section instead.

Chapters. A chapter's opening shorter than SHORT_INTRO characters only introduces its subsections: "Emailing a call to a
colleague" says what it is in two sentences, the steps are in "Send a call" under it. So each subsection scores at least
INTRO_SHARE of its opening's score, and subsections lifted to that floor come in the manual's order, the steps first.
That never puts one above its opening, and with a share under 1 a subsection only reaches MIN_SCORE this way when its
opening is itself well above it. The administrators' "Where things live in the dashboard" opens most of that manual
with a long text of its own, so it is not a doorway. (A section's own title words count, not its chapter's: scoring the
chapter's title put "Other ways to share a call", which says "colleague" once, above the steps.)

Budget. rank() keeps the best `limit` sections and fits them into `token_budget` (CHARS_PER_TOKEN characters a token).
Each hit's `excerpt` is what the prompt carries in place of the section's text: the heading line ("## Your account >
Changing your password") and the text, whole when it fits its share. The shares are fair: small sections take what
they need and the rest is split evenly. A section over its share keeps only its most relevant parts, in their original
order, with "…" where text was left out. Parts are the paragraphs (split on blank lines), and in a list or a table each
item (with its sub-items) or row (a table keeps its header rows). The most relevant part has the most of the question's
rarer words that aren't in the section's title, then the most mentions of them; the opening paragraph is added for
context when there is room.

Ties go to the earlier section in `sections` (load() gives the administrators' manual first), and nothing depends on
set or dict order, so the same question always gives the same hits.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

from backend.services.guide_corpus import Section

MIN_SCORE = 0.09  # tuned against tests/test_guide_search.py's how-to and off-topic tables; see its MARGIN
HEADING_WEIGHT = 3.0  # a word in the section's title
BODY_WEIGHT = 1.0  # the most a word in the body adds
HEADING_FOCUS = 1.0  # a title match counts by the share of the title's words the question has, to this power
FUZZY_WEIGHT = 0.75  # a word matched by a typo or a prefix counts for this much of an exact one
K1 = 1.2  # how fast repeating a word in the body stops adding (BM25)
B = 0.75  # how much a long body is marked down (BM25)
TYPO_MIN_LETTERS = 5  # shorter words are not guessed at by edit distance
PREFIX_MIN_LETTERS = 3  # a word this long or longer can stand for the words it starts
SHORT_INTRO = 1000  # characters: a chapter's opening shorter than this is a doorway to its subsections
INTRO_SHARE = 0.5  # each of them scores at least this share of the opening's score
MAX_SECTIONS = 6  # rank() never sends more, whatever `limit` asks for
CHARS_PER_TOKEN = 4
MIN_SHARE = 800  # characters: below this a section's share is too small to be useful, so fewer sections are sent

STOP_WORDS = frozenset("""
a about above after again against all also am an and any anyone anything are as at be because been before being
below between both but by can cannot could did do does doing done during each either else even ever every everyone
everything few for from further get gets getting go goes going got had has have having he her here hers herself him
himself his how i if in into is it its itself just let lets like me might more most much must my myself need neither
no nor not now of on once only or other others our ours ourselves over please same she should so some somebody someone
something such than that the their theirs them themselves then there these they this those through to too under until
very via want wants was way we were what whatever when where whether which while who whom whose why will with within
would yet you your yours yourself yourselves
hi hello hey thanks thank ok okay pls guys tell explain know help mean means meaning
whats wheres hows whos whys im ive id ill youre youve theyre thats theres heres dont doesnt didnt cant couldnt wont
wouldnt shouldnt isnt arent wasnt werent havent hasnt
""".split())

# Spellings of one thing that span words, made one word before the text is split. The manuals say "sign in" and
# "sign-in"; people also type "log in", "login", "logged in". ("logs in" is left alone: "call logs in …".)
PHRASES = (
    (re.compile(r"\b(?:sign(?:s|ed|ing)?|log(?:ged|ging)?)(?:\s+|-)?in\b"), "signin"),
    (re.compile(r"\b(?:sign(?:s|ed|ing)?|log(?:ged|ging)?)(?:\s+|-)?(?:out|off)\b"), "signout"),
    (re.compile(r"\be(?:\s+|-)mail"), "email"),  # "e-mail", "e mail", "e-mailing"
)

# Words people type for what the manuals call something else; applied after PHRASES, before stemming.
SYNONYMS = {
    "color": "colour", "colors": "colours",
    "organization": "organisation", "organizations": "organisations",
    "recognize": "recognise", "recognized": "recognised",
    "logon": "signin", "logoff": "signout",
    "2fa": "two step signin", "mfa": "two step signin",
    "employee": "staff", "employees": "staff",
    "coworker": "colleague", "coworkers": "colleagues",
    # The dashboard says both "Search calls" and "find box" for the same thing; the headings say "Finding", "Find".
    "search": "find", "searching": "find", "searches": "find",
}

_WORD = re.compile(r"[^\W_]+")
_APOSTROPHE = re.compile(r"['’]")
_ITEM = re.compile(r"^(?:[-*+]|\d+\.)\s")  # a list item's first line
_TABLE_RULE = re.compile(r"^\|?\s*:?-{2,}")  # |---|:-:| under a table's header


@dataclass(frozen=True)
class Hit:
    section: Section
    score: float
    excerpt: str  # what the prompt carries for this section: its heading line and its text, or the best of it


def _stem(word: str) -> str:
    if len(word) <= 3:
        return word
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    if word.endswith("s") and not word.endswith("ss"):
        word = word[:-1]
    for suffix in ("ing", "ed"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            word = word[: -len(suffix)]
            if len(word) > 4 and word[-1] == word[-2] and word[-1] not in "lsfz":  # transferred -> transfer
                word = word[:-1]
            break
    if word.endswith("e") and len(word) > 3:
        word = word[:-1]
    return word


def _fold(text: str) -> str:
    """One form for what reads the same: compatibility forms made plain (fullwidth "ｐａｓｓ", the "ﬁ" ligature),
    case folded ("İ", "ß"), and accents dropped ("émail", "pásword")."""
    text = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text).casefold())
    return "".join(c for c in text if not unicodedata.combining(c))


def _typed(text: str) -> list[str]:
    """The text's words as written (folded, apostrophes dropped, PHRASES and SYNONYMS swapped in), without stop words
    or bare numbers ("2." in a list of steps says nothing about the topic)."""
    text = _APOSTROPHE.sub("", _fold(text))
    for pattern, word in PHRASES:
        text = pattern.sub(word, text)
    out = []
    for word in _WORD.findall(text):
        out += [w for w in _WORD.findall(SYNONYMS.get(word, word)) if w not in STOP_WORDS and not w.isdigit()]
    return out


def _words(text: str) -> list[str]:
    """The text's words, stemmed, in order."""
    return [_stem(w) for w in _typed(text)]


def _question_words(question: str) -> list[tuple[str, str]]:
    """(the word as typed, its stem), each stem once, in the question's order."""
    seen, out = set(), []
    for w in _typed(question):
        stem = _stem(w)
        if stem not in seen:
            seen.add(stem)
            out.append((w, stem))
    return out


def _one_edit(a: str, b: str) -> bool:
    """a and b start with the same letter and differ by one letter added, removed, changed, or two neighbours swapped
    ("night" is not a typo for "light": people rarely mistype the first letter)."""
    if a == b or abs(len(a) - len(b)) > 1 or a[:1] != b[:1]:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1
                                  and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    i = 0
    while i < len(short) and short[i] == long_[i]:
        i += 1
    return short[i:] == long_[i + 1:]


@dataclass(frozen=True)
class _Indexed:
    heading: frozenset[str]  # its title's words
    body: Counter  # its text's words, with their counts
    length: int  # how many words its text has


@dataclass(frozen=True)
class _Index:
    sections: tuple[Section, ...]
    entries: tuple[_Indexed, ...]
    vocabulary: tuple[str, ...]  # every word the sections use, sorted (searched in this order for guesses)
    known: frozenset[str]  # the same words, for lookups
    average: float  # words in a section's text
    intro: tuple[int | None, ...]  # for each section, the short chapter opening it is under (SHORT_INTRO), if any


@lru_cache(maxsize=8)
def _index(sections: tuple[Section, ...]) -> _Index:
    """The sections' words, worked out once for each set of sections (load() is cached, so once in all)."""
    entries, vocabulary = [], set()
    for s in sections:
        body, title = _words(s.text), _words(s.title)
        entries.append(_Indexed(frozenset(title), Counter(body), len(body)))
        vocabulary.update(title, body)
    average = sum(e.length for e in entries) / len(entries) if entries else 0.0
    opening = {(s.manual, s.path): i for i, s in enumerate(sections) if len(s.text) < SHORT_INTRO}
    intro = tuple(opening.get((s.manual, s.path[:-1])) if len(s.path) > 1 else None for s in sections)
    return _Index(sections, tuple(entries), tuple(sorted(vocabulary)), frozenset(vocabulary), max(average, 1.0),
                  intro)


@dataclass(frozen=True)
class _Term:
    stems: tuple[str, ...]  # the manual's words it stands for, sorted; empty when it matches nothing
    weight: float  # 1, or FUZZY_WEIGHT for a guess
    idf: float


def _terms(question: str, index: _Index) -> list[_Term]:
    n = len(index.sections)
    terms = []
    for typed, stem in _question_words(question):
        if stem in index.known:
            stems, weight = (stem,), 1.0
        else:
            guesses = set()
            if len(typed) >= TYPO_MIN_LETTERS:
                guesses.update(v for v in index.vocabulary if _one_edit(stem, v))
            if len(stem) >= PREFIX_MIN_LETTERS:
                guesses.update(v for v in index.vocabulary if v.startswith(stem))
            stems, weight = tuple(sorted(guesses)), FUZZY_WEIGHT
        df = sum(1 for e in index.entries if any(st in e.heading or st in e.body for st in stems))
        terms.append(_Term(stems, weight, math.log(1 + (n - df + 0.5) / (df + 0.5))))
    return terms


def _score(terms: list[_Term], entry: _Indexed, average: float) -> float:
    total = 0.0
    most = (HEADING_WEIGHT + BODY_WEIGHT) * sum(t.idf for t in terms)
    # The share of the title's words the question has (HEADING_FOCUS).
    covered = {st for t in terms for st in t.stems if st in entry.heading}
    focus = (len(covered) / len(entry.heading)) ** HEADING_FOCUS if entry.heading else 0.0
    for t in terms:
        if not t.stems:
            continue
        in_heading = any(st in entry.heading for st in t.stems)
        tf = sum(entry.body[st] for st in t.stems)
        body = tf / (tf + K1 * (1 - B + B * entry.length / average)) if tf else 0.0
        total += t.idf * t.weight * (HEADING_WEIGHT * in_heading * focus + BODY_WEIGHT * body)
    return total / most if most else 0.0


def _scored(question: str, sections: Sequence[Section]) -> tuple[list[_Term], list[tuple[Section, float]]]:
    index = _index(tuple(sections))
    terms = _terms(question or "", index)
    if not terms:
        return terms, []
    own = [_score(terms, e, index.average) for e in index.entries]
    # A short chapter opening brings its subsections with it (SHORT_INTRO, INTRO_SHARE). Never above the opening, so the
    # best score, and with it the MIN_SCORE line, is the same as without.
    scored = [(i, max(sc, INTRO_SHARE * own[index.intro[i]] if index.intro[i] is not None else 0.0))
              for i, sc in enumerate(own)]
    scored = [(i, sc) for i, sc in scored if sc > 0]
    scored.sort(key=lambda pair: (-pair[1], pair[0]))
    return terms, [(index.sections[i], sc) for i, sc in scored]


def plain_words(text: str) -> list[str]:
    """The text's words folded as the ranker folds them, apostrophes dropped, stop words kept ("That's" is "thats")."""
    return _WORD.findall(_APOSTROPHE.sub("", _fold(text)))


def unknown_words(question: str, sections: Sequence[Section]) -> tuple[int, list[str]]:
    """How many words the question has besides stop words (each once), and those of them the sections never use
    exactly: a typo or prefix guess ("sing" for "single") counts as unknown here, though it ranks."""
    words = _question_words(question)
    terms = _terms(question, _index(tuple(sections)))
    return len(words), [typed for (typed, _), t in zip(words, terms) if not t.stems or t.weight < 1]


def scores(question: str, sections: Sequence[Section]) -> list[tuple[Section, float]]:
    """Every section that matches the question at all, with its score, best first (ties in `sections` order)."""
    return _scored(question, sections)[1]


def closest(question: str, sections: Sequence[Section]) -> Section | None:
    """The best section even below MIN_SCORE, for "The guide doesn't cover that. The closest section is …"; None when
    no section shares a word with the question."""
    found = scores(question, sections)
    return found[0][0] if found else None


def rank(question: str, sections: Sequence[Section], limit: int = 6, token_budget: int = 6000) -> list[Hit]:
    """The sections that answer the question, best first: at most `limit` (and never more than MAX_SECTIONS), only
    those at or above MIN_SCORE, their excerpts together within `token_budget` tokens."""
    budget = token_budget * CHARS_PER_TOKEN
    limit = min(limit, MAX_SECTIONS)
    if limit <= 0 or budget <= 0:
        return []
    terms, found = _scored(question, sections)
    found = [(s, sc) for s, sc in found if sc >= MIN_SCORE][: max(1, min(limit, budget // MIN_SHARE))]
    if not found:
        return []
    wholes = [_heading_line(s) + "\n\n" + s.text for s, _ in found]
    shares = _shares([len(w) for w in wholes], budget)
    return [Hit(s, sc, whole if len(whole) <= share else _excerpt(s, terms, share))
            for (s, sc), whole, share in zip(found, wholes, shares)]


def _heading_line(section: Section) -> str:
    return "## " + " > ".join(section.path)


def _shares(sizes: list[int], budget: int) -> list[int]:
    """Fair shares of the budget: the smallest take what they need, the rest split what is left evenly."""
    shares = [0] * len(sizes)
    left, remaining = len(sizes), budget
    for i in sorted(range(len(sizes)), key=lambda i: (sizes[i], i)):
        shares[i] = min(sizes[i], remaining // left)
        remaining -= shares[i]
        left -= 1
    return shares


@dataclass(frozen=True)
class _Part:
    block: int  # which paragraph it is in
    text: str
    header: str | None  # a table row's header rows


def _parts(text: str) -> list[_Part]:
    """The text's paragraphs; a list is split into its items (with their own sub-items), a table into its rows."""
    parts = []
    for b, block in enumerate(re.split(r"\n[ \t]*\n", text.strip())):
        lines = block.split("\n")
        if len(lines) > 2 and lines[0].lstrip().startswith("|") and _TABLE_RULE.match(lines[1].strip()):
            header = "\n".join(lines[:2])
            parts += [_Part(b, row, header) for row in lines[2:]]
        elif _ITEM.match(lines[0]):
            items: list[list[str]] = []
            for line in lines:
                if _ITEM.match(line) or not items:
                    items.append([line])
                else:
                    items[-1].append(line)
            parts += [_Part(b, "\n".join(item), None) for item in items]
        else:
            parts.append(_Part(b, block, None))
    return parts


def _assemble(heading: str, parts: list[_Part], chosen: set[int]) -> str:
    """The heading line and the chosen parts in their original order, "…" where parts were left out."""
    out: list[str] = [heading]
    block, previous, tables = None, -1, set()
    for i in sorted(chosen):
        part = parts[i]
        if i != previous + 1:
            out.append("…")
            block = None
        if part.block == block:
            out[-1] += "\n" + part.text
        else:
            text = part.text
            if part.header is not None and part.block not in tables:
                text = part.header + "\n" + text
                tables.add(part.block)
            out.append(text)
            block = part.block
        previous = i
    if previous != len(parts) - 1:
        out.append("…")
    return "\n\n".join(out)


def _excerpt(section: Section, terms: list[_Term], share: int) -> str:
    """The section's most relevant parts that fit in `share` characters: first those with the most of the question's
    rarer words, then the most mentions of them. A word in the section's title only comes after that (in "Settings →
    Branding" every part is about branding, and the heading line is kept anyway)."""
    heading, parts = _heading_line(section), _parts(section.text)
    title = set(_words(section.title))
    in_title = [any(st in title for st in t.stems) for t in terms]

    def weight(part: _Part) -> tuple[float, float, int]:
        words = _words(part.text)
        found = set(words)
        other = titled = 0.0
        for t, titular in zip(terms, in_title):
            if any(st in found for st in t.stems):
                if titular:
                    titled += t.idf * t.weight
                else:
                    other += t.idf * t.weight
        mentions = sum(words.count(st) for t, titular in zip(terms, in_title) if not titular for st in t.stems)
        return other, titled, mentions

    weights = [weight(p) for p in parts]
    order = sorted((i for i in range(len(parts)) if weights[i][0] or weights[i][1]),
                   key=lambda i: (-weights[i][0], -weights[i][2], -weights[i][1], i))
    chosen: set[int] = set()
    for i in [*order, 0]:  # the most relevant first, then the opening paragraph for context, room allowing
        if i not in chosen and len(_assemble(heading, parts, chosen | {i})) <= share:
            chosen.add(i)
    if not chosen:  # even the best part is too long: its start, cut at a word
        best = order[0] if order else 0
        room = share - len(heading) - len("\n\n …\n\n…")
        cut = parts[best].text[: max(room, 0)].rsplit(" ", 1)[0] if room > 0 else ""
        return (heading + ("\n\n" + cut + " …" if cut else ""))[:share]
    return _assemble(heading, parts, chosen)
