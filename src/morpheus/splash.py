"""MORPHEUS opening screen: a J.A.R.V.I.S-style arc reactor HUD.

Three pieces:

* ``show_splash()`` -- a short tkinter animation (concentric cyan rings,
  rotating arcs, a progress sweep and MORPHEUS in the centre) shown when
  the app opens.  Returns False immediately when tkinter or a display is
  unavailable.
* ``banner()``      -- a static ANSI arc reactor for terminals, so a plain
  CLI run still opens with the same look.
* ``opening()``     -- the gate.  Decides whether this invocation counts as
  opening the app and calls the two above.  It is a no-op under tests, on
  pipes (every subprocess test, the spawned background brain, MCP stdio),
  for sub-commands that must stay byte-clean (mcp, update, models --json),
  and whenever MORPHEUS_NO_SPLASH=1 is set.
"""

from __future__ import annotations

import os
import sys
import time

# Sub-commands that count as "opening the app". Everything else must never
# print a banner or open a window (mcp speaks JSON-RPC on stdout).
OPENING = {None, "run", "serve", "doctor"}

_STATUSES = (
    "INITIALIZING",
    "LINK ESTABLISHED",
    "SAFETY GATE ARMED",
    "SYSTEM ONLINE",
)


def _first_token(argv: list[str]) -> str | None:
    for tok in argv:
        if not tok.startswith("-"):
            return tok
    return None


def _gates_ok() -> bool:
    if os.environ.get("MORPHEUS_NO_SPLASH"):
        return False
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return False
    try:
        if not sys.stdout.isatty():
            return False
    except Exception:
        return False
    return True


def opening(argv: list[str] | None = None) -> None:
    """Called first thing from cli.main(). Shows the HUD if this looks like
    a human opening MORPHEUS in a terminal; otherwise does nothing."""
    tokens = list(sys.argv[1:] if argv is None else argv)
    if _first_token(tokens) not in OPENING:
        return
    if not _gates_ok():
        return
    show_splash()
    try:
        sys.stdout.write(banner())
        sys.stdout.flush()
    except Exception:
        pass


# --------------------------------------------------------------------------
# GUI splash
# --------------------------------------------------------------------------

_BG = "#04090F"
_RING_DIM = "#0D3B4D"
_TICK = "#1A5F73"
_TICK_MAJOR = "#00E5FF"
_ARC_MID = "#00A8CC"
_ARC_BRIGHT = "#00E5FF"
_TEXT = "#E9FBFF"
_SUB = "#4FD8F0"
_STATUS = "#35A5BC"
_LABEL = "#2B7D92"


def show_splash(seconds: float = 2.4) -> bool:
    """Open the arc-reactor window for `seconds`. True if it was shown."""
    if not _gates_ok():
        return False
    try:
        import tkinter as tk
    except Exception:
        return False
    try:
        root = tk.Tk()
    except Exception:
        return False
    try:
        _draw(root, seconds)
        return True
    except Exception:
        return False
    finally:
        try:
            root.destroy()
        except Exception:
            pass


def _draw(root, seconds: float) -> None:
    import tkinter as tk

    size = 460
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=_BG)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry(f"{size}x{size}+{(sw - size) // 2}+{(sh - size) // 2}")

    c = tk.Canvas(root, width=size, height=size, bg=_BG, highlightthickness=0, bd=0)
    c.pack(fill="both", expand=True)

    cx = cy = size / 2

    # depth discs
    for r, col in ((212, "#061019"), (186, "#071421"), (150, "#081A2A")):
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=col, outline="")

    # outer frame + progress sweep (completes exactly when the window closes)
    c.create_oval(cx - 214, cy - 214, cx + 214, cy + 214, outline=_RING_DIM, width=2)
    progress = c.create_arc(
        cx - 218, cy - 218, cx + 218, cy + 218,
        start=90, extent=0, style="arc", outline=_ARC_BRIGHT, width=2,
    )

    # tick ring: 60 ticks, every 5th longer and brighter
    import math

    for i in range(60):
        ang = math.radians(i * 6)
        major = i % 5 == 0
        r0, r1 = (190, 206) if major else (196, 204)
        col = _TICK_MAJOR if major else _TICK
        c.create_line(
            cx + r0 * math.cos(ang), cy + r0 * math.sin(ang),
            cx + r1 * math.cos(ang), cy + r1 * math.sin(ang),
            fill=col, width=2 if major else 1,
        )

    # rotating arc groups
    arcs_a = [
        c.create_arc(cx - 176, cy - 176, cx + 176, cy + 176,
                     start=-(i * 120), extent=44, style="arc",
                     outline=_ARC_MID, width=4)
        for i in range(3)
    ]
    arcs_b = [
        c.create_arc(cx - 162, cy - 162, cx + 162, cy + 162,
                     start=-(i * 180 + 30), extent=70, style="arc",
                     outline=_ARC_BRIGHT, width=2, dash=(5, 7))
        for i in range(2)
    ]

    # dashed circle + inner glow rings
    c.create_oval(cx - 140, cy - 140, cx + 140, cy + 140,
                  outline="#17586B", width=1, dash=(2, 6))
    c.create_oval(cx - 116, cy - 116, cx + 116, cy + 116,
                  outline=_ARC_BRIGHT, width=2)
    c.create_oval(cx - 111, cy - 111, cx + 111, cy + 111,
                  outline="#0A3D4D", width=1)

    # corner brackets
    for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
        x0 = cx + sx * 224
        y0 = cy + sy * 224
        c.create_line(x0, y0, x0 - sx * 34, y0, fill="#0F4A5E", width=1)
        c.create_line(x0, y0, x0, y0 - sy * 34, fill="#0F4A5E", width=1)

    # centre text: glow underlay + main + subtitle
    word = "M O R P H E U S"
    c.create_text(cx + 1, cy - 1, text=word, fill="#12708A",
                  font=("Consolas", 20, "bold"))
    c.create_text(cx, cy, text=word, fill=_TEXT, font=("Consolas", 19, "bold"))
    c.create_text(cx, cy + 40, text="D E S K T O P   A S S I S T A N T",
                  fill=_SUB, font=("Consolas", 9))

    # labels + status ticker
    from . import __version__

    c.create_text(cx, 34, text=f"v {__version__}", fill=_LABEL, font=("Consolas", 9))
    status = c.create_text(cx, size - 30, text=_STATUSES[0],
                           fill=_STATUS, font=("Consolas", 9))

    root.update()

    t0 = time.monotonic()
    frames = {"a": 0.0, "b": 0.0, "i": 0}

    def tick_status(i: int) -> None:
        c.itemconfigure(status, text=_STATUSES[min(i, len(_STATUSES) - 1)])
        if i < len(_STATUSES) - 1:
            root.after(550, tick_status, i + 1)

    def frame() -> None:
        frac = min(1.0, (time.monotonic() - t0) / seconds)
        c.itemconfigure(progress, extent=-360 * frac)
        frames["a"] = (frames["a"] + 1.6) % 360
        frames["b"] = (frames["b"] - 2.4) % 360
        for i, iid in enumerate(arcs_a):
            c.itemconfigure(iid, start=-(frames["a"] + i * 120))
        for i, iid in enumerate(arcs_b):
            c.itemconfigure(iid, start=-(frames["b"] + i * 180 + 30))
        if frac >= 1.0:
            root.quit()
            return
        root.after(33, frame)

    root.after(550, tick_status, 1)
    root.after(33, frame)
    root.after(int(seconds * 1000) + 120, root.quit)
    # click anywhere on the window to skip
    root.bind("<ButtonPress>", lambda _e: root.quit())
    root.bind("<Escape>", lambda _e: root.quit())
    root.mainloop()


# --------------------------------------------------------------------------
# Terminal banner
# --------------------------------------------------------------------------

_CY = "\033[96m"   # bright cyan
_DIM = "\033[2;36m"  # dim cyan
_WHT = "\033[1;97m"  # bold white
_RST = "\033[0m"


def banner() -> str:
    """A static arc reactor for the terminal (only ever written to a TTY)."""
    try:
        from . import __version__

        version = __version__
    except Exception:
        version = ""
    # Every boxed line is exactly 44 visible characters: 6 leading spaces +
    # a 44-wide reactor frame.  Dots fill the 40-char content row exactly.
    dots = "·  " * 13 + "·"
    word = "M O R P H E U S".center(38)
    lines = [
        f"{_CY}      ╭{'─' * 42}╮{_RST}",
        f"{_CY}      │ {_DIM}{dots}{_RST}{_CY} │{_RST}",
        f"{_CY}      │ {_DIM}╭{'─' * 38}╮{_RST}{_CY} │{_RST}",
        f"{_CY}      │ {_DIM}│{_RST}{_WHT}{word}{_RST}{_DIM}│{_RST}{_CY} │{_RST}",
        f"{_CY}      │ {_DIM}╰{'─' * 38}╯{_RST}{_CY} │{_RST}",
        f"{_CY}      │ {_DIM}{dots}{_RST}{_CY} │{_RST}",
        f"{_CY}      ╰{'─' * 42}╯{_RST}",
        f"{_DIM}   D E S K T O P   A S S I S T A N T   ·   v {version}{_RST}",
    ]
    return "\n".join(lines) + "\n"
