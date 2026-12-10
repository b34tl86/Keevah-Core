"""The Ask for help evaluation script (#62), checked without a network: its questions are well formed and reach the
manual sections they are meant to, it refuses to run without KEEVAH_EVAL_KEY, and a run with a fake Gemini prints
what a reader needs and never the key."""
import ast
import asyncio
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.services import guide_ask, guide_corpus, guide_search
from scripts import guide_eval

SCRIPT = Path(guide_eval.__file__)
FIELDS = {"text", "kind", "expect_anchor", "caps"}
FAKE_KEY = "eval-test-" + "k" * 30  # built here, so no key-looking literal sits in a file


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    guide_corpus.load.cache_clear()
    monkeypatch.setattr(guide_ask, "_slots", asyncio.Semaphore(guide_ask.SLOTS))  # this test's own event loop
    yield
    guide_corpus.load.cache_clear()


def _of(kind: str) -> list[dict]:
    return [q for q in guide_eval.QUESTIONS if q["kind"] == kind]


def _hits(question: str) -> list[guide_search.Hit]:
    """What answer() sends the model for this question."""
    return guide_search.rank(question, guide_corpus.load(), limit=guide_ask.MAX_SECTIONS,
                             token_budget=guide_ask.TOKEN_BUDGET)


# --- the questions


def test_twenty_five_questions_ten_ten_and_five():
    assert len(guide_eval.QUESTIONS) == 25
    assert (len(_of("admin")), len(_of("using")), len(_of("off"))) == (10, 10, 5)


def test_each_question_is_well_formed_and_unique():
    seen = set()
    for q in guide_eval.QUESTIONS:
        assert FIELDS <= set(q) <= FIELDS | {"reaches_model"}, q
        assert isinstance(q["text"], str) and q["text"].strip() == q["text"] and q["text"], q
        assert len(q["text"]) <= 500, q  # what the panel and the endpoint accept
        assert q["caps"] in ("full", "staff"), q
        if q["kind"] == "off":
            assert q["expect_anchor"] is None, q
        else:
            assert isinstance(q["expect_anchor"], str) and q["expect_anchor"], q
            assert "reaches_model" not in q, q
        folded = " ".join(q["text"].casefold().split())
        assert folded not in seen, f"asked twice: {q['text']!r}"
        seen.add(folded)
    # Both sets of permissions are used, so the run shows links filtered for someone who can't open every page.
    assert {q["caps"] for q in guide_eval.QUESTIONS} == {"full", "staff"}


def test_every_expected_section_exists_in_the_manual_its_kind_names():
    sections = {s["anchor"]: s for s in guide_corpus.index()}
    for q in _of("admin") + _of("using"):
        assert q["expect_anchor"] in sections, f"{q['text']!r}: no section {q['expect_anchor']!r}"
        assert sections[q["expect_anchor"]]["manual"] == q["kind"], q


@pytest.mark.parametrize("q", _of("admin") + _of("using"), ids=lambda q: q["text"][:40])
def test_the_expected_section_is_among_those_sent_to_the_model(q):
    """So the run tests answers from the manual, not the ranking: the section that answers it is in the prompt."""
    sent = [h.section.anchor for h in _hits(q["text"])]
    assert q["expect_anchor"] in sent, f"{q['text']!r}: {q['expect_anchor']} not in {sent}"


@pytest.mark.parametrize("q", _of("off"), ids=lambda q: q["text"][:40])
def test_off_topic_questions_get_the_fixed_message_unless_flagged(q):
    """Below MIN_SCORE no model is asked. One flagged question shares words with the manual on purpose, so the run
    also shows the model's own "doesn't cover that"; the flag must stay true."""
    if q.get("reaches_model"):
        assert _hits(q["text"]), f"{q['text']!r} is flagged reaches_model but scores below MIN_SCORE"
    else:
        assert _hits(q["text"]) == [], f"{q['text']!r} reaches the model: flag it reaches_model or reword it"


# --- the key


def _without_key() -> dict:
    env = {k: v for k, v in os.environ.items() if k != "KEEVAH_EVAL_KEY"}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


@pytest.mark.parametrize("value", [None, "", "   "])
def test_refuses_to_run_without_the_key(value):
    env = _without_key()
    if value is not None:
        env["KEEVAH_EVAL_KEY"] = value
    done = subprocess.run([sys.executable, str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60,
                          cwd=SCRIPT.parent.parent, encoding="utf-8")
    assert done.returncode == 2, done.stderr
    assert "KEEVAH_EVAL_KEY" in done.stderr
    assert "Ask for help" not in done.stdout  # nothing was run


def test_the_script_holds_no_key_and_reads_none_from_env_files_or_the_database():
    source = SCRIPT.read_text(encoding="utf-8")
    assert not re.search(r"AIza[0-9A-Za-z_-]{10,}", source)  # how Google's keys begin
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            # A pasted key or token: 24 or more key characters with no space, mixing capitals, small letters and
            # digits (an anchor such as "admin-data-retention-how-long-calls-are-kept" has no capitals or digits).
            for run in re.findall(r"[A-Za-z0-9_-]{24,}", node.value):
                assert not (re.search(r"[A-Z]", run) and re.search(r"[a-z]", run) and re.search(r"\d", run)), run
    # The key comes from KEEVAH_EVAL_KEY only: not the dashboard's (gemini_key), not .env's, not a database session.
    for name in ("gemini_key", "GEMINI_API_KEY", "SessionLocal", "get_db", "dotenv"):
        assert name not in source, name


# --- a run, with a fake Gemini


class FakeModels:
    def __init__(self, reply="1. Open Settings.\n2. Press Save changes.", error: BaseException | None = None):
        self.reply, self.error, self.calls = reply, error, 0

    async def generate_content(self, *, model, contents, config):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return SimpleNamespace(text=self.reply, candidates=[SimpleNamespace(finish_reason="STOP")])


def _fake(**kwargs):
    models = FakeModels(**kwargs)
    return SimpleNamespace(aio=SimpleNamespace(models=models)), models


def test_a_run_prints_each_question_and_the_summary_and_never_the_key(capsys):
    client, models = _fake(reply=f"Open Settings. Your key is {FAKE_KEY}.")
    assert asyncio.run(guide_eval.run(client, FAKE_KEY, pace=0)) == 0
    out = capsys.readouterr().out
    for q in guide_eval.QUESTIONS:
        assert q["text"] in out
    assert FAKE_KEY not in out  # even when the model repeats it
    assert "Summary" in out and "Cut short" in out and "502" in out
    reached = sum(1 for q in guide_eval.QUESTIONS if _hits(q["text"]))
    assert models.calls == reached  # the fixed message asks no model


def test_a_run_stops_after_three_errors_in_a_row(capsys):
    client, models = _fake(error=RuntimeError("down"))
    assert asyncio.run(guide_eval.run(client, FAKE_KEY, pace=0)) == 0
    out = capsys.readouterr().out
    assert models.calls == 3
    assert "Stopped after 3 errors in a row" in out
    assert "down" not in out  # an error's kind, never its message


def test_a_run_shows_how_many_model_calls_each_question_took(capsys):
    """A model that refuses its thinking setting (400) is asked again without it: the run says so for each question
    and counts them, so the release check sees it."""
    from google.genai import errors as genai_errors

    class Refusing:
        def __init__(self):
            self.calls = 0

        async def generate_content(self, *, model, contents, config):
            self.calls += 1
            if config.thinking_config is not None:
                raise genai_errors.APIError(400, {"error": {"code": 400, "message": "no thinking here"}})
            return SimpleNamespace(text="1. Open Settings.", candidates=[SimpleNamespace(finish_reason="STOP")])

    models = Refusing()
    client = SimpleNamespace(aio=SimpleNamespace(models=models))
    asked = [q for q in guide_eval.QUESTIONS if _hits(q["text"])][:2]
    fixed = [q for q in guide_eval.QUESTIONS if not _hits(q["text"])][:1]
    assert asyncio.run(guide_eval.run(client, FAKE_KEY, questions=asked + fixed, pace=0)) == 0
    out = capsys.readouterr().out
    assert models.calls == 4
    assert out.count("2 model calls (retried without thinking)") == 2
    assert "(fixed message, no model call)" in out
    assert re.search(r"Retried without thinking\s+.*\s2\n", out), out
    assert "no thinking here" not in out


def test_a_model_that_takes_its_thinking_setting_shows_one_call(capsys):
    client, models = _fake()
    asked = [q for q in guide_eval.QUESTIONS if _hits(q["text"])][:1]
    assert asyncio.run(guide_eval.run(client, FAKE_KEY, questions=asked, pace=0)) == 0
    out = capsys.readouterr().out
    assert models.calls == 1 and "1 model call " in out and "retried" not in out.split("Summary")[0]
