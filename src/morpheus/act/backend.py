"""Choose the OS input backend: dry-run records events, live posts them."""

from __future__ import annotations

from .events import OSEvent


class DryRunBackend:
    """Records events instead of posting them. Injects nothing."""

    name = "dry-run"

    def __init__(self) -> None:
        self.posted: list[OSEvent] = []

    def post(self, e: OSEvent) -> None:
        self.posted.append(e)


def live_backend():
    from .windows import WindowsBackend

    return WindowsBackend()


def make_input_backend(live: bool):
    return live_backend() if live else DryRunBackend()
