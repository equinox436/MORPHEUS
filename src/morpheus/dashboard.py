"""Web dashboard backend: the thin sidecar behind `morpheus dashboard`.

Serves the built dashboard (dashboard/dist) plus a small API on 127.0.0.1,
backed by the same SQLite store the brain reads:

    GET    /api/tasks               tasks + runner state
    POST   /api/tasks               {"text": ...} queue a task
    POST   /api/tasks/{id}/run      queue an existing task again
    POST   /api/tasks/{id}/status   {"status": queued|done}
    DELETE /api/tasks/{id}          remove a task
    POST   /api/tasks/clear         {"status": queued|done} bulk remove
    GET    /api/stats               CPU/RAM/battery/network/temperature
    GET    /api/config              provider/decider/stt rows for the UI
    GET    /api/conversation        the live run transcript

Tasks added through the API run one at a time in a background thread by
spawning

    morpheus run --text <title> --live --yes-live --no-confirm

the CLI's non-interactive live mode: stdin is the null device so no prompt
can hang (quit/close shortcuts read EOF and are refused), deny rules still
apply, and `--yes-live` skips the typed "live" gate. `morpheus dashboard
--dry-run` spawns the same run with --dry-run instead — plans only,
nothing is injected.

The run's stdout is read line by line: `say:` lines, plan steps (`cmd
...`), the result line and errors become messages in the conversation
ring the UI polls, so the Conversation panel shows what the brain
actually did while it runs.

Only ids queued through this API are executed: a backlog already in the
store is shown in the UI but never run at startup. A failed run is
reported in the API (`error`) and the drain moves on to the next task.
"""

from __future__ import annotations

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
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .tasks import TaskStore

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


class TaskRunner:
    """Executes dashboard-queued tasks one at a time, in a daemon thread."""

    def __init__(self, db_path: Path, conversation: Conversation, dry_run: bool = False) -> None:
        self.db_path = db_path
        self.conversation = conversation
        self.dry_run = dry_run
        self.running_id: int | None = None
        self.last_error: str | None = None
        self._queue: deque[int] = deque()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def enqueue(self, task_id: int) -> threading.Thread:
        with self._lock:
            self._queue.append(task_id)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._drain, name="dashboard-runner", daemon=True)
                self._thread.start()
            return self._thread

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._queue:
                    self.running_id = None
                    self._thread = None
                    return
                task_id = self._queue.popleft()
                self.running_id = task_id
            self._run_one(task_id)

    def _run_one(self, task_id: int) -> None:
        try:
            with _store(self.db_path) as store:
                task = store.get(task_id)
                if task is None or task.status == "done":
                    return
                store.activate(task_id)
                cmd = [sys.executable, "-m", "morpheus", "run", "--text", task.title]
                cmd += ["--dry-run"] if self.dry_run else ["--live", "--yes-live", "--no-confirm"]
                # Null stdin: a prompt that still asks (quit/close shortcuts)
                # reads EOF and is refused instead of hanging the drain.
                # Unbuffered UTF-8 stdout: the transcript reaches the
                # conversation live instead of arriving in one block at exit.
                env = os.environ.copy()
                env["PYTHONIOENCODING"] = "utf-8"
                env["PYTHONUNBUFFERED"] = "1"
                started = time.time()
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.DEVNULL,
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
                for line in proc.stdout:
                    msg = _conversation_line(line)
                    if msg:
                        saw_result = saw_result or msg[1].startswith(("✓ ", "⚠ "))
                        self.conversation.add(*msg)
                code = proc.wait()
                if code != 0 and not saw_result:
                    self.conversation.add("MORPHEUS", f"✗ task #{task_id} exited with code {code}")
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
        except Exception as exc:  # a dead drain would fail every later task silently
            self.last_error = f"task #{task_id}: {exc}"
            self.conversation.add("MORPHEUS", f"✗ task #{task_id}: {exc}")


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
    return JSONResponse({"tasks": tasks, "running": runner.running_id, "error": runner.last_error})


async def api_add(request: Request) -> JSONResponse:
    body = await _json_body(request)
    text = str(body.get("text") or "").strip()
    if not text:
        return JSONResponse({"error": "text is required"}, status_code=400)
    if len(text) > MAX_TITLE:
        return JSONResponse({"error": f"task text is too long ({MAX_TITLE} max)"}, status_code=400)
    with _store(request.app.state.db_path) as store:
        task = store.add(text)
    request.app.state.conversation.add("You", text)
    request.app.state.runner.enqueue(task.id)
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


async def api_config(request: Request) -> JSONResponse:
    cfg = request.app.state.cfg
    return JSONResponse(
        {
            "rows": [
                {"label": "Provider", "value": str(cfg.provider)},
                {"label": "Decider", "value": str(cfg.decider)},
                {"label": "STT", "value": str(cfg.stt or "off")},
                {"label": "Language", "value": str(cfg.stt_language or "auto")},
                {"label": "Drive", "value": "allowed" if getattr(cfg, "drive_allowed", False) else "blocked"},
            ]
        }
    )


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


def create_app(db_path: Path, *, cfg=None, dist: Path | None = None, dry_run: bool = False) -> Starlette:
    routes = [
        Route("/api/tasks", api_tasks, methods=["GET"]),
        Route("/api/tasks", api_add, methods=["POST"]),
        Route("/api/tasks/clear", api_clear, methods=["POST"]),
        Route("/api/tasks/{id:int}/run", api_run, methods=["POST"]),
        Route("/api/tasks/{id:int}/status", api_status, methods=["POST"]),
        Route("/api/tasks/{id:int}", api_delete, methods=["DELETE"]),
        Route("/api/stats", api_stats, methods=["GET"]),
        Route("/api/config", api_config, methods=["GET"]),
        Route("/api/conversation", api_conversation, methods=["GET"]),
    ]
    if dist is not None:
        routes.append(Mount("/", StaticFiles(directory=str(dist), html=True), name="dashboard"))
    app = Starlette(routes=routes)
    app.state.db_path = db_path
    app.state.cfg = cfg
    app.state.conversation = Conversation()
    app.state.net_lock = threading.Lock()
    app.state.net_sample = None
    app.state.runner = TaskRunner(db_path, app.state.conversation, dry_run=dry_run)
    return app


def serve_dashboard(cfg, *, port: int, open_browser: bool, dist: str | None, dry_run: bool) -> int:
    import uvicorn

    db_path = Path(cfg.data_dir) / "tasks.sqlite"
    built = _find_dist(dist)
    app = create_app(db_path, cfg=cfg, dist=built, dry_run=dry_run)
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
