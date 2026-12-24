"""Turns that queue no line which could change the screen used to burn the
whole run: the local planner looped 10 empty turns (20261224-201528-1cd9b1)
and the run ended as max_turns with nothing done. After IDLE_TURNS_LIMIT such
turns in a row a run now stops as stuck, with feedback after each idle turn.

A say-only turn still ends as asked; a turn that acts, points, inspects or is
refused resets the count. No TCP, model or OS input: a fake planner.
"""

import asyncio

from morpheus.brain.loop import IDLE_TURNS_LIMIT
from test_brain import _clicks, _live


def test_wait_and_say_turns_stop_the_run_as_stuck():
    idle = 'wait 50\nsay "waiting for you"\n'
    brain, provider, _, _ = _live([idle] * 3)
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "stuck" and result.turns == IDLE_TURNS_LIMIT
    assert "no commands" in result.error
    # The model was told after its first idle turn, before the stop.
    assert "change the screen" in provider.calls[1]["messages"][1].content


def test_prose_only_turns_stop_the_run_as_stuck():
    brain, provider, _, _ = _live(["I am not sure what to do.\n", "Let me think.\n", "Hmm.\n"])
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "stuck" and result.turns == IDLE_TURNS_LIMIT
    assert "no commands" in result.error


def test_a_turn_that_acts_resets_the_count():
    scripts = [
        'wait 50\nsay "one"\n',
        'wait 50\nsay "two"\n',
        "click 10 10\n",
        'wait 50\nsay "three"\n',
        'wait 50\nsay "four"\n',
        'wait 50\nsay "five"\n',
    ]
    brain, _, backend, _ = _live(scripts, max_turns=6)
    result = asyncio.run(brain.run("open the video"))
    # Two idle turns, a click that resets the count, then three more idle
    # turns: the run stops on the third one after the click, at turn 6.
    assert result.status == "stuck" and result.turns == 6
    assert _clicks(backend) == 1


def test_a_say_only_turn_still_ends_as_asked():
    # The idle guard must not turn a question to the user into a stuck stop.
    brain, _, _, _ = _live(['say "which one do you mean?"\n'])
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "asked" and result.summary == "which one do you mean?"
