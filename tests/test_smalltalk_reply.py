"""Small talk answers itself; everything else reaches the planner."""

from morpheus.cli import _smalltalk_reply


def test_greetings_are_replied_not_executed():
    for text in ("hello", "Hello there", "hi", "hey morpheus", "thank you!", "bye", "how are you?"):
        reply = _smalltalk_reply(text)
        assert reply, f"expected a reply for {text!r}"


def test_replies_differ_by_kind():
    assert "Hello" in _smalltalk_reply("hello")
    assert "welcome" in _smalltalk_reply("thanks")
    assert "Goodbye" in _smalltalk_reply("bye")
    assert "green" in _smalltalk_reply("how are you")


def test_real_tasks_are_not_swallowed():
    for text in ("open the Downloads folder", "hello world", "history", "type hi", "say hello to bob"):
        assert _smalltalk_reply(text) is None, f"{text!r} must reach the planner"
