"""Plan once, execute many: one model call buys more than a handful of steps.

The planner prompt used to say "at most 6" and then stop for a fresh
screenshot, so a ten-step task cost ten model calls. The budget is now a
setting (Config.max_commands_per_turn, MORPHEUS_MAX_COMMANDS_PER_TURN) that
reaches the prompt through BrainConfig.

Raising the budget costs staleness, not safety: every line still runs the
safety gate, `_replan_watch` still ends a reply the screen has outgrown, and
the drawing limit stays code (MAX_STROKES_PER_TURN), never this number.
Unit tests only, no Drive run on a real desktop.
"""

import asyncio

from morpheus.brain.loop import BrainConfig
from morpheus.brain.prompt import system_prompt
from morpheus.commands import MAX_STROKE_POINTS, MAX_STROKES_PER_TURN
from morpheus.config import Config
from morpheus.decide.fake import FakeDecider
from test_brain import _clicks, _live, _screen_moves_after_each_action


def _plan(n):
    """n distinct, on-screen clicks: distinct so the duplicate cap never bites."""
    return "".join(f"click {100 + 10 * i} 200\n" for i in range(n))


def _run(plan, **cfg):
    brain, provider, backend, _ = _live(
        [plan, 'done "ok"\n'],
        decider=FakeDecider({"risk": 0, "step_done": 0.9}),
        early_done_threshold=None,
        **cfg,
    )
    _screen_moves_after_each_action(brain)
    return brain, provider, backend, asyncio.run(brain.run("click all of them"))


# ------------------------------------------------------------- the prompt


def test_the_prompt_asks_for_the_configured_budget_not_six():
    assert "(at most 6), then stop" in system_prompt(platform="windows", commands=6)
    assert "(at most 16), then stop" in system_prompt(platform="windows", commands=16)
    assert "(at most 6), then stop" not in system_prompt(platform="windows", commands=16)


def test_the_drawing_line_keeps_its_own_six_stroke_number():
    """The budget replace must not reach the drawing section: its number is
    the code limit, and the spec test asserts it verbatim."""
    for n in (6, 16, 40):
        prompt = system_prompt(platform="windows", app_client=True, commands=n)
        assert f"at most {MAX_STROKES_PER_TURN} strokes and {MAX_STROKE_POINTS} move points" in prompt


def test_the_brain_passes_its_configured_budget_to_the_prompt():
    brain, provider, _, _ = _run(_plan(2), max_commands_per_turn=24)
    system = provider.calls[0]["messages"][0].content
    assert "(at most 24), then stop" in system


def test_the_app_config_and_the_brain_config_default_to_the_same_budget():
    """cli.py and server/session.py copy Config into BrainConfig; if one
    default drifts the prompt silently asks for the other number."""
    assert Config().max_commands_per_turn == BrainConfig().max_commands_per_turn
    assert BrainConfig().max_commands_per_turn > 6


# ------------------------------------------------------- one call, many lines


def test_sixteen_confident_lines_run_in_one_turn():
    """The claim: a plan this size used to need three planner turns (6+6+4)."""
    _, provider, backend, result = _run(_plan(16))
    assert result.status == "done"
    assert _clicks(backend) == 16
    assert len(provider.calls) == 2  # the plan, then the done that ends it


def test_the_budget_is_not_a_cap_the_code_enforces_behind_the_prompt():
    """A reply larger than the configured budget still runs: the budget is
    advice to the model, while the enforced limits are strokes and types."""
    _, _, backend, result = _run(_plan(20), max_commands_per_turn=6)
    assert result.status == "done"
    assert _clicks(backend) == 20


def test_a_short_plan_is_unchanged_by_a_large_budget():
    """The budget only raises the ceiling: a one-line reply behaves as before."""
    _, provider, backend, result = _run("click 746 519\n")
    assert result.status == "done" and _clicks(backend) == 1
    assert len(provider.calls) == 2
