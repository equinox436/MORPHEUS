"""The pattern observer is pure: no screen, no model, no input.

An offer is data for the client to show. Nothing here acts, saves or replays,
and an offer is always one `routines.set` would accept (tasks/patterns.py).
"""

import asyncio
from dataclasses import replace

from morpheus.providers.fake import FakeProvider
from morpheus.tasks.patterns import MAX_SEEN, OBSERVE_AFTER, Offer, PatternObserver
from morpheus.tasks.routines import Recording, Routine, Step
from test_routine_steps import BUTTON, FIELD, SEND, command, search
from test_routines import app


def finished(request: str = "search for Jev") -> Routine:
    """The routine `search()` records, reworded: the same task, said differently."""
    routine = search().candidate("done")
    assert routine is not None
    return routine if request == routine.request else replace(routine, request=request)


def other() -> Routine:
    """A different shape: two presses, no typed word."""
    recording = Recording("press the buttons", "FixtureApp")
    recording.acknowledge(command("press #2", BUTTON))
    recording.acknowledge(command("press #3", SEND))
    routine = recording.candidate("done")
    assert routine is not None
    return routine


def distinct(index: int) -> Routine:
    """A shape nothing else matches: its buttons are named for the index."""
    recording = Recording(f"press button {index}", "FixtureApp")
    recording.acknowledge(command("press #2", dict(BUTTON, title=f"Button {index}")))
    recording.acknowledge(command("press #3", dict(SEND, title=f"Send {index}")))
    routine = recording.candidate("done")
    assert routine is not None
    return routine


def test_the_fourth_run_of_the_same_sequence_is_offered_once():
    observer = PatternObserver()
    offers = [observer.observe(finished()) for _ in range(OBSERVE_AFTER + 3)]
    assert offers[: OBSERVE_AFTER - 1] == [None] * (OBSERVE_AFTER - 1)
    offer = offers[OBSERVE_AFTER - 1]
    assert isinstance(offer, Offer)
    assert offer.count == OBSERVE_AFTER
    assert offer.routine.steps == finished().steps
    # Offered once: the fifth run does not ask again.
    assert all(o is None for o in offers[OBSERVE_AFTER:])


def test_how_the_user_words_it_does_not_split_the_sequence():
    observer = PatternObserver()
    wordings = ["search for Jev", "look up Jev today", "find the Jev report", "search for Jev"]
    offers = [observer.observe(finished(w)) for w in wordings]
    assert offers[:3] == [None, None, None]
    assert offers[3] is not None and offers[3].count == OBSERVE_AFTER


def test_a_different_sequence_counts_on_its_own():
    observer = PatternObserver()
    for _ in range(OBSERVE_AFTER):
        observer.observe(finished())
    # `other` has different steps, so it starts at one rather than borrowing four.
    assert observer.observe(other()) is None
    assert observer.observe(other()) is None


def test_one_action_is_not_a_workflow():
    recording = Recording("just press", "FixtureApp")
    recording.acknowledge(command("press #2", BUTTON))
    routine = recording.candidate("done")
    assert routine is not None and len(routine.steps) == 1
    observer = PatternObserver()
    assert all(observer.observe(routine) is None for _ in range(OBSERVE_AFTER + 2))


def test_steps_that_name_no_element_are_not_offered():
    # Bare plan steps: nothing a routine could aim at.
    routine = Routine("scroll down the page", "FixtureApp", (Step("plan"), Step("plan")))
    observer = PatternObserver()
    assert all(observer.observe(routine) is None for _ in range(OBSERVE_AFTER + 2))


def test_an_offer_names_a_routine_that_can_be_saved():
    observer = PatternObserver()
    offer = None
    for _ in range(OBSERVE_AFTER):
        offer = observer.observe(finished())
    assert offer is not None
    payload = offer.payload()
    assert payload["count"] == OBSERVE_AFTER
    saved = Routine.read(payload["routine"])  # exactly what routines.set does with it
    assert saved.steps == offer.routine.steps
    assert saved.request == offer.routine.request


def test_a_long_session_does_not_grow_without_bound():
    observer = PatternObserver()
    for i in range(MAX_SEEN + 12):
        observer.observe(distinct(i))
    assert len(observer._seen) <= MAX_SEEN


def test_offers_are_bounded_too():
    observer = PatternObserver()
    for i in range(MAX_SEEN + 12):
        for _ in range(OBSERVE_AFTER):
            observer.observe(distinct(i))
    assert len(observer._offered) <= MAX_SEEN


def test_the_offer_reaches_the_client_on_task_updated(tmp_path, monkeypatch):
    """After four identical tasks, task.updated carries `pattern` beside `routine`."""

    async def run():
        async with app(tmp_path, monkeypatch) as client:
            script = 'type #1 "Jev"\npress #2\ndone "searched"\n'
            monkeypatch.setattr(
                "morpheus.server.session.get_provider", lambda *_: FakeProvider(script=[script])
            )
            updates = []
            for _ in range(OBSERVE_AFTER):
                client.frame(FIELD, BUTTON, SEND)
                updates.append(await client.ask("search for Jev"))
            assert all("pattern" not in u for u in updates[: OBSERVE_AFTER - 1])
            offer = updates[-1]["pattern"]
            assert offer["count"] == OBSERVE_AFTER
            assert offer["routine"] == search().candidate("done").payload()
            assert "routine" in updates[-1]  # the offer rides the routine's event

    asyncio.run(run())


def test_the_dashboard_asks_the_brain_for_the_offer_and_can_drop_it(tmp_path, monkeypatch):
    """The dashboard never sees task.updated: it asks this session over the
    control channel (op "pattern") and gets exactly the offer the app was
    shown. Reading it never acts, and dismiss drops it — no save, no run."""

    async def run():
        async with app(tmp_path, monkeypatch) as client:
            script = 'type #1 "Jev"\npress #2\ndone "searched"\n'
            monkeypatch.setattr(
                "morpheus.server.session.get_provider", lambda *_: FakeProvider(script=[script])
            )
            for _ in range(OBSERVE_AFTER):
                client.frame(FIELD, BUTTON, SEND)
                await client.ask("search for Jev")
            offer = await client.session.call("pattern")
            assert offer["count"] == OBSERVE_AFTER
            assert offer["routine"] == search().candidate("done").payload()
            assert await client.session.call("pattern", dismiss=True) is None
            assert await client.session.call("pattern") is None

    asyncio.run(run())
