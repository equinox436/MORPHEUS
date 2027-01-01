"""Web dashboard backend: the thin sidecar behind `morpheus dashboard`.

Serves the built dashboard (dashboard/dist) plus a small API on 127.0.0.1,
backed by the same SQLite store the brain reads:

    GET    /api/tasks               tasks + runner state (+ pending commands)
    POST   /api/tasks               {"text": ..., "track": bool} queue a task
    POST   /api/tasks/{id}/run      queue an existing task again
    POST   /api/tasks/{id}/status   {"status": queued|done}
    DELETE /api/tasks/{id}          remove a task
    POST   /api/tasks/clear         {"status": queued|done} bulk remove
    GET    /api/stats               CPU/RAM/battery/network/temperature
    GET    /api/config              provider/decider/stt rows for the UI
    POST   /api/config              {"provider": "gemini:model"} switch planner
    GET    /api/routines            saved workflows + brain state + offer
    POST   /api/routines            {"name", "plan"} save one (validated)
    POST   /api/routines/run        {"name"} replay one through the brain
    POST   /api/pattern/dismiss     drop the pending "automate this" offer
    GET    /api/conversation        the live run transcript
    POST   /api/stt                 raw PCM -> {"text"} (the orb's ears)

Tasks added through the API run one at a time in a background thread by
spawning

    morpheus run --text <title> --live --yes-live

the CLI's live mode. `--yes-live` skips the typed "live" gate and deny
rules still apply. stdin is a pipe rather than the null device so the
gate's own confirmation prompt reaches the dashboard (TaskRunner._ask)
instead of reading EOF — sending, deleting, paying or entering
credentials asks here exactly as on a terminal. `morpheus dashboard
--dry-run` spawns the same run with --dry-run instead — plans only,
nothing is injected.

Workflows are the exception: a saved routine replays through the brain's
own session, not through a `morpheus run` child, because only that
session holds the app's element table (see _brain_call).

Commands posted with track=false (the command bar and the mic) take the
same path but never book a row: the transcript alone lands in the
conversation, so Reminders only ever holds Task Planning tasks.

The run's stdout is read line by line: `say:` lines, plan steps (`cmd
...`), the result line and errors become messages in the conversation
ring the UI polls, so the Conversation panel shows what the brain
actually did while it runs.

Only ids queued through this API are executed: a backlog already in the
store is shown in the UI but never run at startup. A failed run is
reported in the API (`error`) and the drain moves on to the next task.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from contextlib import contextmanager
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .config import CONFIG_PATHS, save_provider, split_spec
from .first_model import LOCAL_DEFAULT, default_model
from .providers import VENDORS
from .tasks import TaskStore
from .tasks.routines import name_key
from .tasks.routines_store import RoutineStore

try:  # dashboard-only dependency: without it the API works, stats answer off
    import psutil
except ImportError:  # pragma: no cover
    psutil = None

MAX_TITLE = 2000


@contextmanager
def _store(db_path: Path):
    store = TaskStore(db_path)
    try:
        yield store
    finally:
        store.close()


def _set_status(store: TaskStore, task_id: int, status: str) -> None:
    store.db.execute("UPDATE tasks SET status=?, updated=? WHERE id=?", (status, time.time(), task_id))
    store.db.commit()
    store.log("task_status", status, task_id)


def _task_json(task) -> dict:
    return {"id": task.id, "title": task.title, "status": task.status}


class Conversation:
    """Thread-safe ring of conversation messages for the UI to poll."""

    def __init__(self, cap: int = 300) -> None:
        self._msgs: deque[dict] = deque(maxlen=cap)
        self._lock = threading.Lock()

    def add(self, sender: str, text: str) -> None:
        with self._lock:
            self._msgs.append({"from": sender, "text": text})

    def list(self) -> list[dict]:
        with self._lock:
            return list(self._msgs)


_TIMING = re.compile(r"^\[\s*[\d.]+\]\s*(.*)$")
_CMD = re.compile(r"^cmd \S+\s+(.+)$")
_TURNS = re.compile(r"after (\d+) turn\(s\), (\d+) command\(s\)")


def _result_line(body: str) -> str:
    """A `result:` body as one human line the panel shows and the voice reads.

    Developer statuses ("max_turns after 10 turn(s), ...") are rewritten for
    the user; unknown statuses keep the legacy detail-after-colon form.
    """
    if body.startswith("done"):
        summary = body.rsplit(": ", 1)[-1] if ": " in body else body
        return "✓ " + summary
    status = body.split(" ", 1)[0]
    m = _TURNS.search(body)
    turns, commands = (m.group(1), m.group(2)) if m else ("?", "?")
    if status == "max_turns":
        return (
            f"⚠ stopped at the {turns}-round limit after {commands} commands "
            "without finishing — run it again to continue"
        )
    if status == "timeout":
        return (
            f"⚠ timed out after {turns} rounds ({commands} commands) "
            "without finishing — say continue to keep going"
        )
    if status == "stopped":
        return "⚠ stopped — say continue to resume"
    if status == "stuck":
        return "⚠ no progress"
    if status == "asked":
        return "⚠ waiting for your confirmation"
    if status == "unverified":
        claimed = body.split("model claimed: ", 1)[-1] if "model claimed: " in body else body
        return f"⚠ finished but unverified — I said: {claimed}"
    return "⚠ " + (body.rsplit(": ", 1)[-1] if ": " in body else body)


def _conversation_line(line: str) -> tuple[str, str] | None:
    """Map one `morpheus run` output line to a chat message; None = noise."""
    s = line.rstrip("\r\n")
    m = _TIMING.match(s)
    if m:
        s = m.group(1)
    m = _CMD.match(s)
    if m:
        return ("MORPHEUS", "▸ " + m.group(1).strip())
    if s.startswith('say: "'):
        text = s[len('say: "') :]
        return ("MORPHEUS", text[:-1] if text.endswith('"') else text)
    if s.startswith("result: "):
        return ("MORPHEUS", _result_line(s[len("result: ") :]))
    if s.startswith("error"):
        return ("MORPHEUS", "✗ " + s.removeprefix("error").lstrip(": "))
    return None


_BACKCHANNEL = {
    "mm",
    "mmm",
    "mhm",
    "mmhmm",
    "mm hmm",
    "hm",
    "hmm",
    "hmmm",
    "uh",
    "um",
    "er",
    "erm",
    "ah",
    "eh",
    "huh",
    "thanks",
    "thank you",
    "ty",
    "np",
    "no problem",
    "lol",
    "lmao",
    "haha",
    "hehe",
    "wow",
    "oof",
    "yikes",
    "bruh",
}


def _is_backchannel(text: str) -> bool:
    """True for pure filler: an acknowledgment that is never an instruction.

    The mic hears everything, and a stray "Mm." used to reach the planner,
    which dutifully clicked and typed it into whatever was on screen.
    Confirmations and answers ("yes", "continue", "ok") deliberately stay
    out of the set — they are content for the run that asked.
    """
    s = re.sub(r"\s+", " ", re.sub(r"[.!?…]+$", "", text.lower().strip())).strip()
    return s in _BACKCHANNEL


# What `terminal_confirm` writes when the gate wants an answer. The prompt
# ends mid-line — `input(prompt)` emits no newline — so it needs its own
# detection rather than arriving as a finished line.
_CONFIRM_TAG = "[confirm]"
_CONFIRM_END = "[y/N]"


def _chars(stream):
    """Characters off a run's stdout, so a prompt that ends mid-line is seen.

    A reader waiting for a newline would block on that prompt forever while
    the run blocks waiting for us. Sources that only offer whole lines — the
    runner's test doubles — are expanded instead.
    """
    read = getattr(stream, "read", None)
    if read is None:
        # Line-only sources (the runner's test doubles) yield logical lines
        # with no terminator; put it back, or expanding them into characters
        # would erase every boundary and run the lines together.
        for line in stream:
            yield from line
            if not line.endswith("\n"):
                yield "\n"
        return
    while True:
        ch = read(1)
        if not ch:
            return
        yield ch


class TaskRunner:
    """Executes dashboard-queued tasks one at a time, in a daemon thread."""

    def __init__(
        self,
        db_path: Path,
        conversation: Conversation,
        dry_run: bool = False,
        *,
        confirm_timeout: float = 55.0,
    ) -> None:
        self.db_path = db_path
        self.conversation = conversation
        self.dry_run = dry_run
        self.running_id: int | None = None
        self.last_error: str | None = None
        # Queue entries are ("task", id) from Task Planning or ("cmd", title)
        # from the command bar/mic — commands run conversation-only, no row.
        self._queue: deque[tuple[str, object]] = deque()
        self._pending_cmds: set[str] = set()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        # A gate confirmation handed to the UI: the prompt text while it
        # waits, the answer once the user clicks. The run is blocked in
        # input() for that whole window, so nothing else is being produced.
        self._confirm_prompt: str | None = None
        self._confirm_answer: str | None = None
        # The gate times out at 60s and refuses; answer a little before that
        # so the run never reaches its deadline first.
        self._confirm_timeout = confirm_timeout

    @property
    def pending_count(self) -> int:
        """Conversation-only commands queued or running right now."""
        with self._lock:
            return len(self._pending_cmds)

    @property
    def confirm(self) -> str | None:
        """The gate's confirmation prompt waiting for a click, if any."""
        with self._lock:
            return self._confirm_prompt

    def answer_confirm(self, answer: str) -> bool:
        """Resolve the open prompt. False when none is waiting, or when the
        answer is not one the gate would accept — a click that lands late
        must never silently approve a prompt that has already gone."""
        if answer not in {"y", "n"}:
            return False
        with self._lock:
            if self._confirm_prompt is None:
                return False
            self._confirm_answer = answer
        return True

    def enqueue(self, task_id: int) -> threading.Thread:
        with self._lock:
            self._queue.append(("task", task_id))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._drain, name="dashboard-runner", daemon=True)
                self._thread.start()
            return self._thread

    def enqueue_cmd(self, title: str) -> bool:
        """Queue a conversation-only command; False when it would duplicate.

        Blocked while the same text is already queued/running as a command,
        or while a tracked task with the same text hasn't finished — that is
        the command-bar re-queue loop, now guarded where it actually runs.
        """
        with self._lock:
            if title in self._pending_cmds:
                return False
            with _store(self.db_path) as store:
                live = store.db.execute(
                    "SELECT 1 FROM tasks WHERE title=? AND status!='done' LIMIT 1",
                    (title,),
                ).fetchone()
                if live:
                    return False
                self._pending_cmds.add(title)
                self._queue.append(("cmd", title))
                if self._thread is None or not self._thread.is_alive():
                    self._thread = threading.Thread(target=self._drain, name="dashboard-runner", daemon=True)
                    self._thread.start()
        return True

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self.running_id = None
                    self._thread = None
                    return
                kind, value = self._queue.popleft()
                self.running_id = value if kind == "task" else None
            if kind == "task":
                self._run_one(value)  # type: ignore[arg-type]
            else:
                self._run_cmd(str(value))

    def _cmd_for(self, text: str) -> list[str]:
        cmd = [sys.executable, "-m", "morpheus", "run", "--text", text]
        # Recent conversation rides along so small talk can carry the thread.
        # Machine steps (▸) and failures (✗) are noise for a chat reply.
        recent = [
            f'{m["from"]}: {m["text"][:300]}'
            for m in self.conversation.list()[-12:]
            if not m["text"].startswith(("▸", "✗"))
        ]
        if recent:
            cmd += ["--history", "\n".join(recent)]
        # Deliberately no --no-confirm: the gate's own prompt is answered from
        # the dashboard (see _stream), so sending, deleting, paying or
        # entering credentials still asks here exactly as on a terminal.
        return cmd + (["--dry-run"] if self.dry_run else ["--live", "--yes-live"])

    def _absorb(self, line: str) -> bool:
        """One output line into the conversation; True for a result line."""
        msg = _conversation_line(line)
        if not msg:
            return False
        self.conversation.add(*msg)
        return msg[1].startswith(("✓ ", "⚠ "))

    def _ask(self, prompt: str, proc: subprocess.Popen[str]) -> None:
        """Show the gate's prompt in the dashboard and write back the answer.

        Silence is "no": the wait ends at _confirm_timeout, a little under
        the gate's own 60s, so the run gets a real refusal rather than
        reaching its deadline while we are still asking.
        """
        with self._lock:
            self._confirm_prompt = prompt.strip()
            self._confirm_answer = None
        deadline = time.monotonic() + self._confirm_timeout
        answer = "n"
        while time.monotonic() < deadline:
            with self._lock:
                got = self._confirm_answer
            if got:
                answer = got
                break
            time.sleep(0.1)
        with self._lock:
            self._confirm_prompt = None
            self._confirm_answer = None
        stdin = getattr(proc, "stdin", None)
        try:
            if stdin is not None:
                stdin.write(answer + "\n")
                stdin.flush()
        except (BrokenPipeError, OSError):
            pass  # the run gave up on the prompt before we answered

    def _stream(self, cmd: list[str]) -> tuple[int, bool]:
        """Spawn a run and feed its transcript into the conversation live.

        stdin is a pipe rather than DEVNULL: the gate's confirmation is
        answered from the dashboard instead of reading EOF and refusing.
        The only prompt a run can reach is `terminal_confirm`'s — `--yes-live`
        covers the CLI's other `ask_line` — and it ends mid-line, so the
        stream is read a character at a time (see `_chars`).

        Unbuffered UTF-8 stdout: lines reach the conversation as they print,
        not in one block at exit. Returns (exit code, whether a result line
        was seen).
        """
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        saw_result = False
        assert proc.stdout is not None
        pending = ""
        for ch in _chars(proc.stdout):
            pending += ch
            if ch == "\n":
                saw_result = self._absorb(pending) or saw_result
                pending = ""
            elif pending.startswith(_CONFIRM_TAG) and pending.rstrip().endswith(_CONFIRM_END):
                # The run is inside input() now: it writes nothing until we
                # answer, so pausing the drain here cannot back up the pipe.
                self._ask(pending, proc)
                pending = ""
        if pending:
            saw_result = self._absorb(pending) or saw_result
        return proc.wait(), saw_result

    def _run_one(self, task_id: int) -> None:
        try:
            with _store(self.db_path) as store:
                task = store.get(task_id)
                if task is None or task.status == "done":
                    return
                store.activate(task_id)
                started = time.time()
                code, saw_result = self._stream(self._cmd_for(task.title))
                # The run books its own row for the same text; drop it so one
                # dashboard task stays one row in Reminders.
                dupes = store.db.execute(
                    "DELETE FROM tasks WHERE title=? AND id!=? AND created>=?",
                    (task.title, task_id, started),
                ).rowcount
                store.db.commit()
                if dupes:
                    store.log("task_dedupe", str(dupes), task_id)
                if code == 0:
                    store.done(task_id)
                    self.last_error = None
                else:
                    self.last_error = f"task #{task_id} exited with code {code}"
            if code != 0 and not saw_result:
                self.conversation.add("MORPHEUS", f"✗ task #{task_id} exited with code {code}")
        except Exception as exc:  # a dead drain would fail every later task silently
            self.last_error = f"task #{task_id}: {exc}"
            self.conversation.add("MORPHEUS", f"✗ task #{task_id}: {exc}")

    def _run_cmd(self, title: str) -> None:
        """Run a conversation-only command: transcript into chat, no row."""
        try:
            started = time.time()
            code, saw_result = self._stream(self._cmd_for(title))
            with _store(self.db_path) as store:
                # The run books its own row for the same text; a command must
                # never surface in Reminders, so drop it (smalltalk books none).
                dupes = store.db.execute(
                    "DELETE FROM tasks WHERE title=? AND created>=?",
                    (title, started),
                ).rowcount
                store.db.commit()
                if dupes:
                    store.log("cmd_dedupe", str(dupes))
            if code == 0:
                self.last_error = None
            else:
                self.last_error = f"command exited with code {code}"
                if not saw_result:
                    self.conversation.add("MORPHEUS", f"✗ command exited with code {code}")
        except Exception as exc:
            self.last_error = f"command: {exc}"
            self.conversation.add("MORPHEUS", f"✗ {exc}")
        finally:
            with self._lock:
                self._pending_cmds.discard(title)


# `morpheus serve` publishes one control channel per run at
# ~/.morpheus/control-<port>.json (server/__init__.socket_path): a loopback
# port and a fresh random token, and every request must carry that token. A
# stale file names a port nobody listens on any more, which the connect
# below simply fails on.
_CONTROL_GLOB = "control-*.json"
_CONTROL_TIMEOUT = 1.0
_CONTROL_MAX = 3


def _control_endpoints() -> list[tuple[int, str]]:
    """(port, token) for the control channels running brains have published."""
    out: list[tuple[int, str]] = []
    for path in sorted((Path.home() / ".morpheus").glob(_CONTROL_GLOB))[:_CONTROL_MAX]:
        try:
            info = json.loads(path.read_text(encoding="utf-8"))
            port, token = info["port"], info["token"]
        except (OSError, ValueError, KeyError, TypeError):
            continue  # half-written, or not the shape a brain writes
        if type(port) is int and isinstance(token, str):
            out.append((port, token))
    return out


async def _brain_call(op: str, **args) -> dict:
    """Run `op` on the brain's local control channel.

    Answers {"value": ...} when the brain took it and {"error": ...} when it
    did not, so a refusal reaches the UI in the brain's own words rather
    than as a generic failure. The channel is the app's: run_task there is
    marked user=False on purpose (an MCP client is not the user), which is
    why a workflow asks for run_routine and sends its plan along with it.
    """
    endpoints = _control_endpoints()
    if not endpoints:
        return {"error": "the brain is not running; start `morpheus serve`"}
    last = "the brain is not running; start `morpheus serve`"
    for port, token in endpoints:
        writer = None
        try:
            # Phase one: get a connection. A dead port refuses — Windows
            # surfaces that after its own retry, past our deadline, so a
            # timeout lands in the same place — while a listening brain
            # accepts at once. asyncio.timeout, not wait_for:
            # tests/test_no_wait_for.py.
            async with asyncio.timeout(_CONTROL_TIMEOUT):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
        except (OSError, TimeoutError):
            last = "the brain is not running; start `morpheus serve`"
            continue
        try:
            # Phase two: it took the connection, so now it must answer.
            async with asyncio.timeout(_CONTROL_TIMEOUT):
                writer.write((json.dumps({"token": token, "op": op, **args}) + "\n").encode())
                await writer.drain()
                line = await reader.readline()
        except (OSError, TimeoutError):
            last = "the brain did not answer"  # listening, but not replying
            continue
        finally:
            writer.close()
        try:
            reply = json.loads(line)
        except ValueError:
            reply = None
        if not isinstance(reply, dict):
            last = "the brain sent an answer this build cannot read"
            continue
        if reply.get("offline"):
            return {"error": "the MORPHEUS app is not connected to the brain"}
        return reply
    return {"error": last}


async def _brain_status() -> dict:
    """Whether a brain is reachable, without asking it to do anything.

    `tasks` is the cheapest op the channel has — it lists tasks and starts
    none — and the hub answers {"offline": true} when no app is connected.
    """
    reply = await _brain_call("tasks")
    if "error" in reply:
        return {"connected": False, "reason": reply["error"]}
    return {"connected": True, "reason": ""}


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except Exception:
        return {}
    return body if isinstance(body, dict) else {}


async def api_tasks(request: Request) -> JSONResponse:
    with _store(request.app.state.db_path) as store:
        tasks = [_task_json(t) for t in store.list()]
    runner: TaskRunner = request.app.state.runner
    return JSONResponse(
        {
            "tasks": tasks,
            "running": runner.running_id,
            "error": runner.last_error,
            "pending": runner.pending_count,
            "confirm": runner.confirm,
        }
    )


async def api_confirm(request: Request) -> JSONResponse:
    """Answer the gate's open prompt. 409 when none is waiting, so a click
    that lands after the gate timed out can never approve anything."""
    body = await _json_body(request)
    answer = str(body.get("answer") or "").strip().lower()
    runner: TaskRunner = request.app.state.runner
    ok = runner.answer_confirm(answer)
    return JSONResponse({"ok": ok}, status_code=200 if ok else 409)


async def api_add(request: Request) -> JSONResponse:
    body = await _json_body(request)
    text = str(body.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "text is required"}, status_code=400)
    if len(text) > MAX_TITLE:
        return JSONResponse({"error": f"task text is too long ({MAX_TITLE} max)"}, status_code=400)
    runner: TaskRunner = request.app.state.runner
    # track=false: the command bar and the mic are conversation-only — the
    # turn runs and shows up in chat, but only Task Planning books a
    # Reminders row.
    if not bool(body.get("track", True)):
        if _is_backchannel(text):
            # An acknowledgment is not an instruction: keep it in chat and
            # never hand it to the planner (it used to type "Mm." on screen).
            request.app.state.conversation.add("You", text)
            return JSONResponse({"ok": True, "backchannel": True}, status_code=201)
        saved = request.app.state.routines.find(text)
        if saved is not None:
            # "run <name>": a saved workflow, replayed through the brain's
            # session instead of planned again. Same match the app makes for
            # text typed there, so a name means one thing on both surfaces.
            request.app.state.conversation.add("You", text)
            reply = await _brain_call("run_routine", plan=saved[1].payload())
            if "error" in reply:
                request.app.state.conversation.add("MORPHEUS", f"✗ {reply['error']}")
                return JSONResponse({"ok": False, "error": reply["error"]}, status_code=409)
            request.app.state.conversation.add("MORPHEUS", f"▸ running {saved[0]}")
            return JSONResponse({"ok": True, "routine": saved[0]}, status_code=201)
        if not runner.enqueue_cmd(text):
            return JSONResponse({"ok": True, "duplicate": True})
        request.app.state.conversation.add("You", text)
        return JSONResponse({"ok": True}, status_code=201)
    with _store(request.app.state.db_path) as store:
        task = store.add(text)
    request.app.state.conversation.add("You", text)
    runner.enqueue(task.id)
    return JSONResponse({"task": _task_json(task)}, status_code=201)


async def api_run(request: Request) -> JSONResponse:
    task_id = int(request.path_params["id"])
    with _store(request.app.state.db_path) as store:
        task = store.get(task_id)
        if task is None:
            return JSONResponse({"error": "unknown task"}, status_code=404)
        if task.status == "done":
            _set_status(store, task_id, "queued")
    request.app.state.conversation.add("You", task.title)
    request.app.state.runner.enqueue(task_id)
    return JSONResponse({"ok": True})


async def api_status(request: Request) -> JSONResponse:
    task_id = int(request.path_params["id"])
    body = await _json_body(request)
    status = body.get("status")
    if status not in {"queued", "done"}:
        return JSONResponse({"error": "status must be queued or done"}, status_code=400)
    with _store(request.app.state.db_path) as store:
        if store.get(task_id) is None:
            return JSONResponse({"error": "unknown task"}, status_code=404)
        if status == "done":
            store.done(task_id)
        else:
            _set_status(store, task_id, "queued")
    return JSONResponse({"ok": True})


async def api_delete(request: Request) -> JSONResponse:
    task_id = int(request.path_params["id"])
    with _store(request.app.state.db_path) as store:
        if store.get(task_id) is None:
            return JSONResponse({"error": "unknown task"}, status_code=404)
        store.db.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        store.db.commit()
        store.log("task_delete", "", task_id)
    return JSONResponse({"ok": True})


async def api_clear(request: Request) -> JSONResponse:
    body = await _json_body(request)
    status = body.get("status")
    if status not in {"queued", "done"}:
        return JSONResponse({"error": "status must be queued or done"}, status_code=400)
    with _store(request.app.state.db_path) as store:
        cur = store.db.execute("DELETE FROM tasks WHERE status=?", (status,))
        store.db.commit()
        store.log("task_clear", f"{status}:{cur.rowcount}", None)
        removed = cur.rowcount
    return JSONResponse({"ok": True, "removed": removed})


async def api_conversation(request: Request) -> JSONResponse:
    return JSONResponse({"messages": request.app.state.conversation.list()})


# ~100 s of 48 kHz mono s16le; the orb records far shorter utterances.
MAX_PCM = 12 << 20


async def api_stt(request: Request) -> JSONResponse:
    """Transcribe raw PCM with the configured STT provider — the orb's ears.

    Body: little-endian mono PCM s16le; `?rate=` its sample rate (16000).
    Returns {"text": ...}; an empty text means the provider heard nothing.
    """
    cfg = request.app.state.cfg
    spec = getattr(cfg, "stt", "") if cfg is not None else ""
    if not spec:
        return JSONResponse({"error": "no STT provider configured"}, status_code=503)
    pcm = await request.body()
    if not pcm:
        return JSONResponse({"error": "audio body is required"}, status_code=400)
    if len(pcm) > MAX_PCM:
        return JSONResponse({"error": "audio too long"}, status_code=413)
    try:
        rate = int(request.query_params.get("rate", "16000"))
    except ValueError:
        return JSONResponse({"error": "rate must be an integer"}, status_code=400)
    if not 8_000 <= rate <= 48_000:
        return JSONResponse({"error": "rate must be between 8000 and 48000"}, status_code=400)
    from .audio.stt import AudioTooLong, MissingSTTKey, make_stt  # lazy: keeps boot light

    try:
        text = await make_stt(spec, cfg).transcribe(pcm, rate)
    except MissingSTTKey as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except AudioTooLong as exc:
        return JSONResponse({"error": str(exc)}, status_code=413)
    except Exception as exc:
        return JSONResponse({"error": str(exc)}, status_code=502)
    return JSONResponse({"text": text})


def _cpu_temp() -> float | None:
    try:
        for entries in psutil.sensors_temperatures().values():
            for entry in entries:
                if entry.current:
                    return round(entry.current, 1)
    except Exception:
        pass  # Windows and macOS expose no psutil temperature sensor
    return None


def api_stats(request: Request) -> JSONResponse:
    """CPU/RAM/battery/network; sync so psutil's short sample runs off-loop."""
    if psutil is None:
        return JSONResponse({"available": False})
    cpu = psutil.cpu_percent(interval=0.05)
    mem = psutil.virtual_memory()
    battery = psutil.sensors_battery()
    counters = psutil.net_io_counters()
    state = request.app.state
    with state.net_lock:
        now = time.time()
        previous, state.net_sample = state.net_sample, (now, counters.bytes_recv, counters.bytes_sent)
    mbps = None
    if previous is not None:
        elapsed = now - previous[0]
        if 0.2 < elapsed < 60:
            moved = (counters.bytes_recv - previous[1]) + (counters.bytes_sent - previous[2])
            mbps = round(moved * 8 / elapsed / 1_000_000, 1)
    online = any(i.isup for i in psutil.net_if_stats().values())
    return JSONResponse(
        {
            "available": True,
            "cpu": cpu,
            "ram": mem.percent,
            "battery": None if battery is None else round(battery.percent),
            "charging": None if battery is None else battery.power_plugged,
            "online": online,
            "net_mbps": mbps,
            "temp_c": _cpu_temp(),
        }
    )


# Vendors whose key is optional (local gateways): switching to one never
# needs a key in the environment.
_OPTIONAL_KEY = frozenset({"ollama", "lmstudio", "vllm", "openai-compatible"})
# A provider spec reaches the config file as a quoted TOML string: only the
# characters models actually use are allowed (no quotes, no newlines).
_PROVIDER_SPEC = re.compile(r"^[A-Za-z0-9._/:+\- ]+$")


def _provider_choices(cfg) -> list[dict[str, str]]:
    """The selectable providers: the local default and the free cloud tier.

    Built from first_model so the picker offers exactly what automatic
    picking would choose; anything else (a model named by hand) is appended
    so the running provider is always selectable.
    """
    choices = [
        {"value": f"ollama:{LOCAL_DEFAULT}", "label": "Ollama · local · free"},
        {"value": f"gemini:{default_model('gemini')}", "label": "Gemini · free tier"},
        # Groq's flagship open-weight model: the benchmark has no pick for
        # Groq (STATIC_DEFAULTS is the app's Settings order), so the choice
        # names the model itself.
        {"value": "groq:openai/gpt-oss-120b", "label": "Groq · free tier"},
    ]
    current = str(cfg.provider)
    if current not in {c["value"] for c in choices}:
        choices.append({"value": current, "label": current})
    return choices


def _key_status(cfg, vendor: str) -> tuple[str | None, bool]:
    """(env var name the vendor reads, whether a key is present).

    Local gateways need no key: no name to show, nothing to be missing.
    """
    if vendor not in cfg.key_envs or vendor in _OPTIONAL_KEY:
        return None, True
    names = cfg.key_envs[vendor]
    return (names[0] if names else None), cfg.api_key(vendor) is not None


def _config_payload(cfg) -> dict:
    vendor, _ = split_spec(str(cfg.provider))
    key_env, key_ok = _key_status(cfg, vendor)
    return {
        "rows": [
            {"label": "Provider", "value": str(cfg.provider)},
            {"label": "Decider", "value": str(cfg.decider)},
            {"label": "STT", "value": str(cfg.stt or "off")},
            {"label": "Language", "value": str(cfg.stt_language or "auto")},
            {"label": "Drive", "value": "allowed" if getattr(cfg, "drive_allowed", False) else "blocked"},
        ],
        "provider": str(cfg.provider),
        "key_env": key_env,
        "key_ok": key_ok,
        "choices": _provider_choices(cfg),
    }


async def api_config(request: Request) -> JSONResponse:
    return JSONResponse(_config_payload(request.app.state.cfg))


async def api_config_set(request: Request) -> JSONResponse:
    """Switch the planner: validate, require its key, persist, take effect.

    Tasks run as `morpheus run` subprocesses with the sidecar's environment
    and a fresh load_config(), so the file written here is what the next
    task reads — no sidecar restart. MORPHEUS_PROVIDER (the environment)
    still wins over the file, so an override is refused here instead of
    silently ignored.
    """
    cfg = request.app.state.cfg
    if cfg is None:
        return JSONResponse({"ok": False, "error": "no config loaded"}, status_code=503)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    spec = str((body or {}).get("provider", "")).strip()
    if not _PROVIDER_SPEC.fullmatch(spec):
        return JSONResponse({"ok": False, "error": "invalid provider spec"}, status_code=400)
    vendor, rest = split_spec(spec)
    if vendor not in VENDORS:
        return JSONResponse({"ok": False, "error": f"unknown provider {vendor!r}"}, status_code=400)
    if not rest:
        return JSONResponse({"ok": False, "error": "a model is required: vendor:model"}, status_code=400)
    if os.environ.get("MORPHEUS_PROVIDER"):
        return JSONResponse(
            {
                "ok": False,
                "error": "MORPHEUS_PROVIDER is set in the environment and overrides the config; unset it to switch here",
            },
            status_code=400,
        )
    key_env, key_ok = _key_status(cfg, vendor)
    if key_env and not key_ok:
        return JSONResponse(
            {
                "ok": False,
                "error": f"{key_env} is not set — put it in .env and restart the dashboard",
            },
            status_code=400,
        )
    try:
        save_provider(spec, getattr(request.app.state, "config_path", None))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    except OSError as exc:
        return JSONResponse({"ok": False, "error": f"cannot write config: {exc}"}, status_code=500)
    cfg.provider = spec
    return JSONResponse({"ok": True, "config": _config_payload(cfg)})


async def api_routines(request: Request) -> JSONResponse:
    """Saved workflows, whether a brain is there to run one, and any offer.

    The list is a file read; `brain` and `offer` are two cheap round trips
    to the control channel, so the UI can say the app is not connected
    before the user reaches for Run rather than after the click — and can
    show the observer's "you've done this N times" offer, which exists
    only inside the app's session.
    """
    store: RoutineStore = request.app.state.routines
    kept, bad = store.entries()
    brain = await _brain_status()
    offer = None
    if brain["connected"]:
        reply = await _brain_call("pattern")
        if "value" in reply:
            offer = reply["value"]
    return JSONResponse(
        {
            "routines": [
                {"name": name, "request": routine.request, "steps": len(routine.steps)}
                for name, routine in sorted(kept, key=lambda item: name_key(item[0]))
            ],
            "problems": bad,
            "brain": brain,
            "offer": offer,
        }
    )


async def api_pattern_dismiss(request: Request) -> JSONResponse:
    """Drop the pending pattern offer — it was saved, or it was refused."""
    reply = await _brain_call("pattern", dismiss=True)
    if "error" in reply:
        return JSONResponse({"error": reply["error"]}, status_code=409)
    return JSONResponse({"ok": True})


async def api_routine_save(request: Request) -> JSONResponse:
    """Save one workflow.

    The plan is not trusted here: Routine.read refuses it exactly as
    routines.set would, so what is stored is only ever something the brain
    can replay — nothing secret, no element outside a routine's reach, no
    field the plan did not declare.
    """
    body = await _json_body(request)
    name, plan = body.get("name"), body.get("plan")
    if not isinstance(name, str) or not name.strip():
        return JSONResponse({"error": "a workflow needs a name"}, status_code=400)
    if not isinstance(plan, dict):
        return JSONResponse({"error": "a workflow needs a plan"}, status_code=400)
    store: RoutineStore = request.app.state.routines
    try:
        stored = store.save(name, plan)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, "name": stored}, status_code=201)


async def api_routine_run(request: Request) -> JSONResponse:
    """Replay one saved workflow through the brain's own session.

    The plan travels with the request and is read back by the brain through
    Routine.read, so what replays is exactly what was saved. The brain
    answers in its own words — no app connected, Private mode off, the
    routine's target is not the one in front — and that is what the UI shows.
    """
    body = await _json_body(request)
    name = body.get("name")
    if not isinstance(name, str) or not name_key(name):
        return JSONResponse({"error": "which workflow?"}, status_code=400)
    store: RoutineStore = request.app.state.routines
    kept, _ = store.entries()
    hit = next(((n, r) for n, r in kept if name_key(n) == name_key(name)), None)
    if hit is None:
        return JSONResponse({"error": "unknown workflow"}, status_code=404)
    # The click is the same act as typing "run <name>" in the bar, so it
    # lands in the transcript the same way — including the refusal.
    conversation = request.app.state.conversation
    conversation.add("You", f"run {hit[0]}")
    reply = await _brain_call("run_routine", plan=hit[1].payload())
    if "error" in reply:
        conversation.add("MORPHEUS", f"✗ {reply['error']}")
        return JSONResponse({"error": reply["error"]}, status_code=409)
    conversation.add("MORPHEUS", f"▸ running {hit[0]}")
    return JSONResponse({"ok": True, "name": hit[0]})


def _find_dist(explicit: str | None) -> Path | None:
    candidates = [Path(explicit)] if explicit else []
    candidates += [
        Path.cwd() / "dashboard" / "dist",
        Path(__file__).resolve().parents[2] / "dashboard" / "dist",
    ]
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def create_app(
    db_path: Path,
    *,
    cfg=None,
    dist: Path | None = None,
    dry_run: bool = False,
    config_path: str | Path | None = None,
) -> Starlette:
    routes = [
        Route("/api/tasks", api_tasks, methods=["GET"]),
        Route("/api/tasks", api_add, methods=["POST"]),
        Route("/api/tasks/clear", api_clear, methods=["POST"]),
        Route("/api/confirm", api_confirm, methods=["POST"]),
        Route("/api/tasks/{id:int}/run", api_run, methods=["POST"]),
        Route("/api/tasks/{id:int}/status", api_status, methods=["POST"]),
        Route("/api/tasks/{id:int}", api_delete, methods=["DELETE"]),
        Route("/api/stats", api_stats, methods=["GET"]),
        Route("/api/config", api_config, methods=["GET"]),
        Route("/api/config", api_config_set, methods=["POST"]),
        Route("/api/conversation", api_conversation, methods=["GET"]),
        Route("/api/routines", api_routines, methods=["GET"]),
        Route("/api/routines", api_routine_save, methods=["POST"]),
        Route("/api/routines/run", api_routine_run, methods=["POST"]),
        Route("/api/pattern/dismiss", api_pattern_dismiss, methods=["POST"]),
        Route("/api/stt", api_stt, methods=["POST"]),
    ]
    if dist is not None:
        routes.append(Mount("/", StaticFiles(directory=str(dist), html=True), name="dashboard"))
    app = Starlette(routes=routes)
    # The desktop orb (Tauri webview) and its dev server are separate
    # origins; the dashboard itself is same-origin and unaffected.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://tauri.localhost",
            "http://localhost:5183",
            "http://127.0.0.1:5183",
        ],
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["content-type"],
    )
    app.state.db_path = db_path
    app.state.cfg = cfg
    # Saved workflows live next to the store they are planned from, so a
    # dashboard pointed at a different data folder keeps its own routines.
    app.state.routines = RoutineStore.in_data_dir(db_path.parent)
    # Where POST /api/config writes the chosen provider (the --config path
    # when one was given, else the default user config).
    app.state.config_path = Path(config_path).expanduser() if config_path else CONFIG_PATHS[0]
    app.state.conversation = Conversation()
    app.state.net_lock = threading.Lock()
    app.state.net_sample = None
    app.state.runner = TaskRunner(db_path, app.state.conversation, dry_run=dry_run)
    return app


def serve_dashboard(
    cfg,
    *,
    port: int,
    open_browser: bool,
    dist: str | None,
    dry_run: bool,
    config_path: str | Path | None = None,
) -> int:
    import uvicorn

    db_path = Path(cfg.data_dir) / "tasks.sqlite"
    built = _find_dist(dist)
    app = create_app(db_path, cfg=cfg, dist=built, dry_run=dry_run, config_path=config_path)
    url = f"http://127.0.0.1:{port}"
    print(f"MORPHEUS dashboard: {url}")
    if built is None:
        print(
            "  dashboard/dist not found: serving the API only. "
            "Build it with `npm run build` in dashboard/ (or run `npm run dev` there and use its URL)."
        )
    if dry_run:
        print("  dry-run: tasks are planned, nothing is injected")
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")
    except OSError as exc:
        print(f"error: cannot listen on port {port}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print()
    return 0
