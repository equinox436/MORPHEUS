"""Offer to automate a sequence the user has asked for more than once.

Observation only: this never acts, never saves and never replays. It returns a
payload for the client to show, and the routine it names is checked against
`Routine.read` first, so an offer is always one `routines.set` would accept -
nothing can be offered that could not be saved.

A task started from an existing routine is not observed (server/session.py
passes `routine=None` only when the model planned the work): the automation
already exists, so counting it would offer to automate the automation.

The shape of a sequence is its steps, never its request: the user words the
same task differently every time ("send the report", "send that report now").
"""

from __future__ import annotations

from dataclasses import dataclass

from .routines import Routine, RoutineError

# A single action is not a workflow.
MIN_STEPS = 2
# Completed runs of the same shape before the offer is made.
OBSERVE_AFTER = 4
# Distinct shapes remembered, so a long session cannot grow without bound.
MAX_SEEN = 64


def _shape(routine: Routine) -> tuple:
    """Two runs are the same sequence when their steps are the same."""
    return tuple((s.action, s.role, s.label, s.word) for s in routine.steps)


@dataclass(frozen=True)
class Offer:
    """A sequence worth naming. Pure data - nothing here acts."""

    count: int
    routine: Routine

    def payload(self) -> dict:
        return {"count": self.count, "routine": self.routine.payload()}


class PatternObserver:
    """Remembers the shape of finished tasks and offers the repeats."""

    def __init__(self, after: int = OBSERVE_AFTER) -> None:
        self._after = after
        self._seen: dict[tuple, int] = {}  # shape -> completed runs, oldest first
        self._offered: dict[tuple, bool] = {}  # shapes already offered, oldest first

    def observe(self, routine: Routine) -> Offer | None:
        """Record one finished sequence. An `Offer` the first time this shape
        reaches `after` runs, None every other time - never twice for a shape."""
        if len(routine.steps) < MIN_STEPS:
            return None
        if not any(s.role for s in routine.steps):
            return None  # bare plan steps only: no element a routine could aim at
        try:
            Routine.read(routine.payload())  # only offer what routines.set accepts
        except RoutineError:
            return None
        shape = _shape(routine)
        if shape in self._offered:
            return None
        # Re-insert so the shape counts as most recently seen and the eviction
        # below drops the shape that has waited longest.
        self._seen[shape] = self._seen.pop(shape, 0) + 1
        count = self._seen[shape]
        self._evict(self._seen, shape)
        if count < self._after:
            return None
        self._offered[shape] = True
        self._evict(self._offered, shape)
        return Offer(count, routine)

    @staticmethod
    def _evict(store: dict, keep) -> None:
        """Dicts keep insertion order, so the least recently seen entry goes
        first; the entry just used is always kept - it is the one being read."""
        while len(store) > MAX_SEEN:
            oldest = next((key for key in store if key != keep), None)
            if oldest is None:
                return
            del store[oldest]
