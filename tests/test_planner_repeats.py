"""Repeat detection also applies to failed completion checks and app sessions (#95)."""

import asyncio

import pytest

from morpheus.config import Config
from morpheus.providers.fake import FakeProvider
from morpheus.server.session import Session
from morpheus.types import Frame
from test_brain import _clicks, _live, _screen_moves_after_each_action


@pytest.mark.parametrize("limit", [3, 6])
def test_a_failed_done_check_does_not_reset_repeated_clicks(limit):
    brain, provider, backend, _ = _live('click 746 519\ndone "opened"\n', max_turns=limit)
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "stuck" and result.turns == 3
    assert _clicks(backend) == 2 and len(provider.calls) == 3
    assert "click 746 519" in result.error
    feedback = provider.calls[2]["messages"][1].content
    # The click changed nothing, so done was refused before the verifier (public #624).
    assert "changed nothing on screen" in feedback and "exactly the same actions" in feedback


def test_a_failed_verifier_check_does_not_reset_repeated_actions():
    """Typing is outside the no-change check: the verifier refuses the done."""
    brain, provider, backend, _ = _live('type "video"\ndone "opened"\n', max_turns=6)
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "stuck" and result.turns == 3 and len(provider.calls) == 3
    feedback = provider.calls[2]["messages"][1].content
    assert "Verifier thinks" in feedback and "exactly the same actions" in feedback


def test_shorter_third_attempt_reports_only_the_skipped_prefix():
    pair = "click 1 1\nclick 20 20\n"
    brain, _, backend, _ = _live([pair, pair, "click 1 1\n"])
    result = asyncio.run(brain.run("select"))
    # Turn 1 ran; turn 2's verbatim copy and turn 3's prefix were both
    # skipped, so only turn 1's two clicks ever reached the backend.
    assert result.status == "stuck" and _clicks(backend) == 2
    assert "third attempt" in result.error and "click 1 1" in result.error and "click 20 20" not in result.error


def test_a_verbatim_re_plan_is_blocked_on_its_second_copy():
    """A weak planner re-emitted its whole plan byte-for-byte the next turn:
    the second copy must never execute — the task used to run twice."""
    pair = "click 1 1\nclick 20 20\n"
    brain, provider, backend, _ = _live([pair, pair, pair], max_turns=3)
    result = asyncio.run(brain.run("select the button"))
    assert result.status == "stuck" and result.turns == 3
    assert _clicks(backend) == 2  # only turn 1's copy ran; copies 2 and 3 were skipped
    # The model was told its restart was skipped before it planned turn 3...
    assert "this copy was skipped" in provider.calls[2]["messages"][1].content
    # ...and turn 2 already warns against starting the sequence over at all.
    assert "do not start their sequence over" in provider.calls[1]["messages"][1].content


def test_retries_with_a_changed_screen_can_make_progress():
    brain, _, backend, _ = _live('click 746 519\ndone "finished"\n', max_turns=4)
    _screen_moves_after_each_action(brain)
    result = asyncio.run(brain.run("finish the setup wizard"))
    assert result.status == "unverified" and _clicks(backend) == 4


def test_a_failed_done_check_does_not_settle_twice():
    brain, _, _, _ = _live('click 746 519\ndone "opened"\n', max_turns=2)
    calls = []

    async def settle():
        calls.append(True)

    brain._settle = settle
    result = asyncio.run(brain.run("open the video"))
    assert result.status == "unverified" and len(calls) == 2


@pytest.mark.parametrize("verb", ["type", "write"])
def test_stuck_error_omits_typed_text(verb):
    # Regression suggested by @5aranx in #274. Keep comparison on the original lines.
    brain, _, _, _ = _live(f'click 1 1\n{verb} "sample message"\n')
    result = asyncio.run(brain.run("fill the box"))
    assert result.status == "stuck" and "click 1 1" in result.error
    assert "type [redacted]" in result.error and "sample message" not in result.error


def test_different_text_after_two_attempts_is_still_a_new_action():
    brain, _, backend, _ = _live(['type "one"\n', 'type "one"\n', 'type "two"\n'], max_turns=3)
    asyncio.run(brain.run("fill the box"))
    assert [e.text for e in backend.posted if e.kind == "unicode"] == ["one", "one", "two"]


@pytest.mark.parametrize("rest", ["", 'click 30 10\ndone "selected"\n'])
def test_app_skips_just_the_repeated_line_and_finishes_the_check(rest):
    async def run():
        s = Session(Config(provider="fake", decider="fake"))
        s.local = False
        s.ring.push(Frame(b"test", 80, 60, 0))
        sent, started, finished = [], [], []

        async def emit(kind, **data):
            if kind == "computer.safety.started":
                started.append(data["cmd_id"])
            if kind == "computer.safety.finished":
                finished.append((data["cmd_id"], data["outcome"]))

        async def request(key, kind, timeout, *, cmds):
            sent.append(cmds[0]["line"])
            return {"ok": True}

        s.emit, s.request = emit, request
        try:
            click = "click 1 1\n"
            brain = s.brain(model=FakeProvider(script=[click, click, click + rest]))
            result = await brain.run("select the button")
            assert result.status == ("done" if rest else "stuck")
            assert sent == ["click 1 1", "click 1 1", *rest.splitlines()]
            assert [cmd_id for cmd_id, _ in finished] == started
            assert finished[2][1] == "block"
            assert not brain.killswitch.stopped
        finally:
            await s.close()

    asyncio.run(run())


def test_a_plan_keeps_at_most_two_copies_of_any_line():
    """The local planner wrote 19-28 lines of one `click 500 500`/`wait 2000`
    pair into a single reply and the run timed out on its own waits."""
    script = (
        "click 500 500\nwait 50\nclick 500 500\nwait 50\nclick 500 500\n"
        "wait 50\nclick 500 500\n"
    )
    brain, _, backend, _ = _live(script, max_turns=1)
    result = asyncio.run(brain.run("click the button"))
    assert result.status == "max_turns" and result.turns == 1
    assert _clicks(backend) == 2  # two copies ran; the rest were dropped
    assert result.commands == 4  # click, wait, click, wait


def test_a_repeated_plan_is_told_what_it_dropped():
    scripts = ["click 1 1\nclick 1 1\nclick 1 1\n", "click 20 20\n"]
    brain, provider, backend, _ = _live(scripts, max_turns=2)
    result = asyncio.run(brain.run("select"))
    # Two copies of the line ran in turn 1, the third was dropped; turn 2
    # clicked elsewhere.
    assert result.status == "max_turns" and _clicks(backend) == 3
    told = provider.calls[1]["messages"][1].content
    assert "repeated itself" in told and "click 1 1" in told
