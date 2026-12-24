"""Model-backed small talk: history in, spoken words out, canned fallback.

`_smalltalk_chat` only ever chats — no screenshot, no commands. Anything
that goes wrong (no history, a scripted provider, a dead call) must land
back on the canned `_smalltalk_reply` path, which `tests/test_smalltalk_
reply.py` keeps covered.
"""

from __future__ import annotations

import asyncio

from morpheus.cli import _CHAT_SYSTEM, _smalltalk_chat, _spoken_reply


class FakeProvider:
    """A scripted provider with the real `stream()` shape (async generator)."""

    def __init__(self, reply: str = "", fail: bool = False, name: str = "test:chat"):
        self.name = name
        self._reply = reply
        self._fail = fail
        self.seen = None  # the messages the chat actually sent

    async def stream(self, msgs, max_tokens: int = 0):
        self.seen = msgs
        if self._fail:
            raise RuntimeError("provider down")
        yield self._reply


def run(coro):
    return asyncio.run(coro)


def test_no_history_stays_canned():
    p = FakeProvider("Hello from the model")
    assert run(_smalltalk_chat(p, None, "hello")) is None
    assert p.seen is None  # never called: no thread to carry


def test_scripted_providers_are_excluded():
    p = FakeProvider("canned echo", name="fake:echo")
    assert run(_smalltalk_chat(p, "You: hi", "hello")) is None
    assert p.seen is None


def test_chat_reply_with_history_in_mind():
    p = FakeProvider("All green here.")
    history = "You: open youtube\nMORPHEUS: done\nYou: how are you"
    out = run(_smalltalk_chat(p, history, "how are you"))
    assert out == "All green here."

    msgs = p.seen
    assert msgs[0].role == "system"
    assert msgs[0].content == _CHAT_SYSTEM
    # History parses into alternating roles; the sidecar's copy of this
    # very utterance is dropped so the model doesn't see it twice.
    assert [(m.role, m.content) for m in msgs[1:]] == [
        ("user", "open youtube"),
        ("assistant", "done"),
        ("user", "how are you"),
    ]


def test_say_prefix_is_not_spoken():
    p = FakeProvider('say "Just chilling."')
    assert run(_smalltalk_chat(p, "You: hi", "hello")) == "Just chilling."


def test_provider_failure_falls_back_to_canned():
    p = FakeProvider(fail=True)
    assert run(_smalltalk_chat(p, "You: hi", "hello")) is None


def test_empty_reply_falls_back_to_canned():
    p = FakeProvider("   ")
    assert run(_smalltalk_chat(p, "You: hi", "hello")) is None


def test_spoken_reply_strips_glyphs_and_say():
    assert _spoken_reply('say "Just chilling."') == "Just chilling."
    assert _spoken_reply("  ✓ All good  ") == "All good"
    assert _spoken_reply("▸ type x") == "type x"
    assert _spoken_reply("") is None
    assert _spoken_reply(None) is None
