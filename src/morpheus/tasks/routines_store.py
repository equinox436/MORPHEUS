"""Saved workflows in the data folder: one owner-only JSON file.

A routine is the user's own — saved from an offer they accepted — and no
other client reads this file (protocol/README.md: a client owns its local
files). Nothing here trusts what is in it: every load runs each plan back
through `Routine.read`, so editing the file by hand cannot smuggle past the
validation that saved it a step, a secret, or an element a routine cannot
replay.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .routines import Routine, RoutineError, check_name, match, name_key

FILE_NAME = "routines.json"
# Windows: a reader (our own poll, another dashboard, a virus scan) can hold
# the file open for a moment, and os.replace refuses then. Same retry shape
# app_notes uses for the same reason.
_SHARE_RETRY = (0.001, 0.004, 0.016, 0.032, 0.064)


def _replace(src: str, dst: Path) -> None:
    """Move `src` over `dst`, retrying only when Windows says another program
    has it open; any other error is raised at once."""
    for delay in _SHARE_RETRY:
        try:
            os.replace(src, dst)
            return
        except PermissionError as exc:
            if getattr(exc, "winerror", None) not in (5, 32):
                raise
            time.sleep(delay)
    os.replace(src, dst)


class RoutineStore:
    """Named routines in one JSON file, written only by this dashboard."""

    def __init__(self, path: str | Path):
        self.path = Path(path).expanduser()
        # Reentrant: save() reads the current set while holding it.
        self._lock = threading.RLock()

    @classmethod
    def in_data_dir(cls, data_dir: str | Path) -> RoutineStore:
        return cls(Path(data_dir).expanduser() / FILE_NAME)

    # ------------------------------------------------------------------ read
    def entries(self) -> tuple[list[tuple[str, Routine]], list[str]]:
        """Every saved routine as (name, plan), plus the rows that could not
        be read.

        A row is refused here exactly as it was on the way in. A row that
        fails is named rather than dropped: a workflow that vanished without
        a reason is worse than one that says why.
        """
        with self._lock:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return [], []
            except (OSError, ValueError) as exc:
                return [], [f"cannot read {self.path.name}: {exc}"]
            rows = raw.get("routines") if isinstance(raw, dict) else None
            if not isinstance(rows, dict):
                return [], [f"{self.path.name}: no routines table"]
            kept: list[tuple[str, Routine]] = []
            seen: set[str] = set()
            bad: list[str] = []
            for name, plan in rows.items():
                try:
                    label = check_name(name)
                    if name_key(label) in seen:
                        raise RoutineError("the name is already used")
                    routine = Routine.read(plan, where=f"routine {name!r}")
                except (ValueError, TypeError, AttributeError) as exc:
                    bad.append(f"{name}: {exc}")
                    continue
                kept.append((label, routine))
                seen.add(name_key(label))
            return kept, bad

    def find(self, text: str) -> tuple[str, Routine] | None:
        """The routine `run <name>` in `text` names, as (name, plan), or None."""
        kept, _ = self.entries()
        hit = match({name_key(name): routine for name, routine in kept}, text)
        if hit is None:
            return None
        return next((name, routine) for name, routine in kept if routine is hit)

    # ----------------------------------------------------------------- write
    def save(self, name: str, plan: Any) -> str:
        """Store `plan` under `name`, replacing any routine of that name.

        Both halves are validated before anything is written — the name
        through `check_name`, the plan through `Routine.read`, the same
        validation `routines.set` applies — so nothing is saved that the
        brain would refuse to replay. Returns the name as kept.
        """
        label = check_name(name)
        routine = Routine.read(plan, where=f"routine {label!r}")
        with self._lock:
            kept, _ = self.entries()
            kept = [(n, r) for n, r in kept if name_key(n) != name_key(label)]
            kept.append((label, routine))
            self._write(kept)
        return label

    def remove(self, name: str) -> str | None:
        """Forget the routine `name` names; its stored name, or None when it
        had none."""
        if not name_key(name):
            return None
        with self._lock:
            kept, _ = self.entries()
            hit = next((n for n, _ in kept if name_key(n) == name_key(name)), None)
            if hit is None:
                return None
            self._write([(n, r) for n, r in kept if n != hit])
        return hit

    def _write(self, kept: list[tuple[str, Routine]]) -> None:
        """Replace the file atomically: a reader sees the old set or the new
        one, never half of either. Call with the lock held."""
        if not kept:
            try:
                self.path.unlink()
            except FileNotFoundError:
                pass
            return
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        payload = {"version": 1, "routines": {name: routine.payload() for name, routine in kept}}
        fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:  # mkstemp makes it 0600
                json.dump(payload, fh, ensure_ascii=False, indent=2, sort_keys=True)
                fh.write("\n")
            _replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
