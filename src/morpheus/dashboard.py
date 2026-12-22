"""Web dashboard backend: the thin sidecar behind `morpheus dashboard`.

Serves the built dashboard (dashboard/dist) plus a small task API on
127.0.0.1, backed by the same SQLite store the brain reads:

    GET    /api/tasks               tasks + runner state
    POST   /api/tasks               {"text": ...} queue a task
    POST   /api/tasks/{id}/run      queue an existing task again
    POST   /api/tasks/{id}/status   {"status": queued|done}
    DELETE /api/tasks/{id}          remove a task
    POST   /api/tasks/clear         {"status": queued|done} bulk remove

Tasks added through the API run one at a time in a background thread by
spawning

    morpheus run --text <title> --live --yes-live --no-confirm

the CLI's non-interactive live mode: stdin is the null device so no prompt
can hang (quit/close shortcuts read EOF and are refused), deny rules still
apply, and `--yes-live` skips the typed "live" gate. `morpheus dashboard
--dry-run` spawns the same run with --dry-run instead — plans only,
nothing is injected.

Only ids queued through this API are executed: a backlog already in the
store is shown in the UI but never run at startup. A failed run is
reported in the API (`error`) and the drain moves on to the next task.
"""

from __future__ import annotations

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


class TaskRunner:
    """Executes dashboard-queued tasks one at a time, in a daemon thread."""

    def __init__(self, db_path: Path, dry_run: bool = False) -> None:
        self.db_path = db_path
        self.dry_run = dry_run
        self.running_id: int | None = None
        self.last_error: str | None = None
        self._queue: deque[int] = deque()
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None

    def enqueue(self, task_id: int) -> None:
        with self._lock:
            self._queue.append(task_id)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._drain, name="dashboard-runner", daemon=True)
                self._thread.start()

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
                started = time.time()
                code = subprocess.call(cmd, stdin=subprocess.DEVNULL)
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


def create_app(db_path: Path, *, dist: Path | None = None, dry_run: bool = False) -> Starlette:
    routes = [
        Route("/api/tasks", api_tasks, methods=["GET"]),
        Route("/api/tasks", api_add, methods=["POST"]),
        Route("/api/tasks/clear", api_clear, methods=["POST"]),
        Route("/api/tasks/{id:int}/run", api_run, methods=["POST"]),
        Route("/api/tasks/{id:int}/status", api_status, methods=["POST"]),
        Route("/api/tasks/{id:int}", api_delete, methods=["DELETE"]),
    ]
    if dist is not None:
        routes.append(Mount("/", StaticFiles(directory=str(dist), html=True), name="dashboard"))
    app = Starlette(routes=routes)
    app.state.db_path = db_path
    app.state.runner = TaskRunner(db_path, dry_run=dry_run)
    return app


def serve_dashboard(cfg, *, port: int, open_browser: bool, dist: str | None, dry_run: bool) -> int:
    import uvicorn

    db_path = Path(cfg.data_dir) / "tasks.sqlite"
    built = _find_dist(dist)
    app = create_app(db_path, dist=built, dry_run=dry_run)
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
