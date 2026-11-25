"""Call summaries survive a busy, retired or hung Gemini model (a real call lost its summary to a 503)."""
import asyncio
import json

import pytest

from telephony.summary import resilient_generator, summarize_call

TRANSCRIPT = [{"speaker": "caller", "text": "Hi, I was charged twice on invoice 4471."}]
GOOD = '{"summary": "Caller reports a double charge.", "action_items": ["Check invoice 4471"]}'


class Busy(Exception):
    code = 503


def fake(responses: dict[str, list]):
    """call(model, prompt) that plays back per-model outcomes: a string, an exception, or 'hang'."""
    calls: list[str] = []

    async def call(model: str, _prompt: str) -> str:
        calls.append(model)
        outcome = responses[model].pop(0)
        if outcome == "hang":
            await asyncio.Event().wait()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    call.calls = calls
    return call


async def test_the_main_model_is_used_when_it_answers():
    call = fake({"main": [GOOD]})
    summary, items = await summarize_call(resilient_generator(call, "main", "backup"), TRANSCRIPT, {})
    assert summary == "Caller reports a double charge." and items == ["Check invoice 4471"]
    assert call.calls == ["main"]


async def test_a_busy_main_model_falls_back_to_the_backup():
    call = fake({"main": [Busy()], "backup": [GOOD]})
    summary, _ = await summarize_call(resilient_generator(call, "main", "backup", retry_delay=0), TRANSCRIPT, {})
    assert summary == "Caller reports a double charge."
    assert call.calls == ["main", "backup"]


async def test_a_hung_main_model_falls_back_in_time():
    call = fake({"main": ["hang"], "backup": [GOOD]})
    generate = resilient_generator(call, "main", "backup", attempt_timeout=0.05, retry_delay=0)
    summary, _ = await asyncio.wait_for(summarize_call(generate, TRANSCRIPT, {}), 1)
    assert summary == "Caller reports a double charge."


async def test_without_a_backup_the_main_model_is_tried_twice():
    call = fake({"main": [Busy(), GOOD]})
    summary, _ = await summarize_call(resilient_generator(call, "main", None, retry_delay=0), TRANSCRIPT, {})
    assert summary == "Caller reports a double charge."
    assert call.calls == ["main", "main"]


async def test_when_every_attempt_fails_the_call_is_still_stored_without_a_summary():
    call = fake({"main": [Busy()], "backup": [Busy()]})
    assert await summarize_call(resilient_generator(call, "main", "backup", retry_delay=0), TRANSCRIPT, {}) == (None, [])


def test_attempts_fit_inside_the_call_sessions_summary_budget():
    # CallSession gives up on the summary after Timing.summary_timeout; both attempts must fit.
    from telephony.call_session import Timing
    from telephony.summary import ATTEMPT_TIMEOUT, RETRY_DELAY

    assert 2 * ATTEMPT_TIMEOUT + RETRY_DELAY < Timing().summary_timeout


@pytest.mark.parametrize("fallback", ["", None, "main"])
async def test_an_empty_or_identical_backup_means_retrying_the_main_model(fallback):
    call = fake({"main": [Busy(), GOOD]})
    await summarize_call(resilient_generator(call, "main", fallback, retry_delay=0), TRANSCRIPT, {})
    assert call.calls == ["main", "main"]


async def test_the_summary_picks_a_department_from_the_list():
    prompts = []

    async def generate(prompt):
        prompts.append(prompt)
        return '{"summary": "Double charge.", "action_items": [], "department": "billing"}'

    notes = await summarize_call(generate, TRANSCRIPT, {}, departments=["billing", "sales"])
    assert notes.department == "billing" and "departments the call was about: billing, sales" in prompts[0]
    summary, items = notes  # still a pair
    assert (summary, items) == ("Double charge.", [])


@pytest.mark.parametrize("departments, picked", [(["billing", "sales"], "marketing"), ([], "billing"),
                                                 (["billing"], "")])
async def test_a_department_not_on_the_list_is_dropped(departments, picked):
    async def generate(prompt):
        return json.dumps({"summary": "x", "action_items": [], "department": picked})

    assert (await summarize_call(generate, TRANSCRIPT, {}, departments=departments)).department is None


async def test_without_departments_the_prompt_doesnt_ask_for_one():
    prompts = []

    async def generate(prompt):
        prompts.append(prompt)
        return GOOD

    assert (await summarize_call(generate, TRANSCRIPT, {})).department is None
    assert '"department"' not in prompts[0]
