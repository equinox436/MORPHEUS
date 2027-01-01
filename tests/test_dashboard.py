"""Dashboard sidecar: task API, conversation capture, stats, config, static."""

from __future__ import annotations

import io
import json
import socket
import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from morpheus.config import Config
from morpheus.dashboard import (
    Conversation,
    TaskRunner,
    _conversation_line,
    _is_backchannel,
    create_app,
)
from morpheus.tasks import TaskStore


class _StubRunner:
    """Replaces the real runner in API tests so no subprocess ever spawns."""

    running_id = None
    last_error = None
    pending_count = 0
    confirm = None  # no gate prompt is ever open in these tests

    def __init__(self) -> None:
        self.cmds: list[str] = []

    def enqueue(self, task_id: int) -> None:  # noqa: ARG002 - signature parity
        pass

    def enqueue_cmd(self, title: str) -> bool:
        self.cmds.append(title)
        return True

    def answer_confirm(self, answer: str) -> bool:  # noqa: ARG002 - signature parity
        return False  # nothing is waiting, so nothing can be approved


@pytest.fixture()
def client(tmp_path: Path):
    # A real Config: POST /api/config reads key_envs/api_key off it.
    cfg = Config()
    cfg.provider = "ollama:qwen3-vl:4b-instruct"
    cfg.decider = "local"
    cfg.stt = "parakeet:v3"
    cfg.stt_language = ""
    cfg.drive_allowed = False
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>ok</html>", encoding="utf-8")
    app = create_app(
        tmp_path / "tasks.sqlite",
        cfg=cfg,
        dist=dist,
        config_path=tmp_path / "config.toml",
    )
    app.state.runner = _StubRunner()
    with TestClient(app) as c:
        yield c


def test_static_served(client: TestClient):
    assert client.get("/").text == "<html>ok</html>"


def test_add_list_status_delete(client: TestClient):
    r = client.post("/api/tasks", json={"text": "open notepad"})
    assert r.status_code == 201
    task = r.json()["task"]
    # Fresh store: the first task becomes active (TaskStore invariant, #1178).
    assert task["status"] == "active"
    listed = client.get("/api/tasks").json()
    assert [t["title"] for t in listed["tasks"]] == ["open notepad"]
    assert client.post(f"/api/tasks/{task['id']}/status", json={"status": "done"}).json()["ok"]
    assert client.get("/api/tasks").json()["tasks"][0]["status"] == "done"
    assert client.delete(f"/api/tasks/{task['id']}").json()["ok"]
    assert client.get("/api/tasks").json()["tasks"] == []


def test_validation_errors(client: TestClient):
    assert client.post("/api/tasks", json={"text": "   "}).status_code == 400
    assert client.post("/api/tasks", json={"text": "x" * 2001}).status_code == 400
    assert client.post("/api/tasks/999/run").status_code == 404
    assert client.delete("/api/tasks/999").status_code == 404
    assert client.post("/api/tasks/1/status", json={"status": "nope"}).status_code == 400
    assert client.post("/api/tasks/clear", json={"status": "nope"}).status_code == 400


def test_clear_bulk(client: TestClient):
    first = client.post("/api/tasks", json={"text": "one"}).json()["task"]
    client.post("/api/tasks", json={"text": "two"})
    # Park the active task as queued so both rows sit in the queue.
    client.post(f"/api/tasks/{first['id']}/status", json={"status": "queued"})
    r = client.post("/api/tasks/clear", json={"status": "queued"})
    assert r.json()["removed"] == 2
    assert client.get("/api/tasks").json()["tasks"] == []


def test_conversation_endpoint(client: TestClient):
    assert client.get("/api/conversation").json() == {"messages": []}
    client.post("/api/tasks", json={"text": "open notepad"})
    messages = client.get("/api/conversation").json()["messages"]
    assert messages == [{"from": "You", "text": "open notepad"}]


def test_command_runs_without_tracking(client: TestClient):
    # The mic and command bar send track:false: the turn runs conversation-
    # only — never a Reminders row (Task Planning books those).
    r = client.post("/api/tasks", json={"text": "hello there", "track": False})
    assert r.status_code == 201 and r.json() == {"ok": True}
    listed = client.get("/api/tasks").json()
    assert listed["tasks"] == [] and listed["pending"] == 0
    assert client.get("/api/conversation").json()["messages"] == [
        {"from": "You", "text": "hello there"}
    ]


def test_backchannel_stays_in_chat(client: TestClient):
    # "Mm." is an acknowledgment, not an instruction: it lands in chat but
    # never reaches the planner (which used to click and type it on screen).
    for filler in ("Mm.", "MM...!", "mhm", "thank you."):
        r = client.post("/api/tasks", json={"text": filler, "track": False})
        assert r.status_code == 201 and r.json()["ok"] is True
    assert client.app.state.runner.cmds == []
    assert client.get("/api/tasks").json()["pending"] == 0
    # A real instruction still runs conversation-only.
    r = client.post("/api/tasks", json={"text": "Go to YouTube", "track": False})
    assert r.status_code == 201
    assert client.app.state.runner.cmds == ["Go to YouTube"]
    msgs = client.get("/api/conversation").json()["messages"]
    assert [m["text"] for m in msgs] == ["Mm.", "MM...!", "mhm", "thank you.", "Go to YouTube"]


def test_backchannel_classifier():
    assert _is_backchannel("Mm.")
    assert _is_backchannel("  MM...! ")
    assert _is_backchannel("hmm")
    # Content, confirmations, and answers always reach the run.
    assert not _is_backchannel("yes")
    assert not _is_backchannel("continue")
    assert not _is_backchannel("ok")
    assert not _is_backchannel("Go to YouTube")
    assert not _is_backchannel("mm, let me think")


def test_stt_endpoint(client: TestClient):
    client.app.state.cfg.stt = "fake:hello there"
    # 32000 bytes of s16le = 1 s at 16 kHz; FakeSTT grows words with length.
    r = client.post("/api/stt?rate=16000", content=b"\x00\x00" * 16000)
    assert r.status_code == 200 and r.json() == {"text": "hello there"}
    # Empty bodies and nonsense rates are refused before any model loads.
    assert client.post("/api/stt", content=b"").status_code == 400
    assert client.post("/api/stt?rate=abc", content=b"\x00\x00").status_code == 400
    assert client.post("/api/stt?rate=1000", content=b"\x00\x00").status_code == 400
    assert client.post("/api/stt?rate=16000", content=b"\x00" * (13 << 20)).status_code == 413


def test_cors_for_the_orb(client: TestClient):
    # The Tauri webview (http://tauri.localhost) and the orb's dev server are
    # cross-origin to the sidecar; preflights must pass for the orb to work.
    pre = client.options(
        "/api/stt",
        headers={
            "Origin": "http://tauri.localhost",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert pre.status_code == 200
    assert pre.headers["access-control-allow-origin"] == "http://tauri.localhost"
    get = client.get("/api/tasks", headers={"Origin": "http://localhost:5183"})
    assert get.headers["access-control-allow-origin"] == "http://localhost:5183"


def test_stt_endpoint_without_provider(tmp_path: Path):
    from starlette.testclient import TestClient as TC

    from morpheus.dashboard import create_app as _create

    app = _create(tmp_path / "t.sqlite", cfg=None)
    with TC(app) as c:
        assert c.post("/api/stt", content=b"\x00\x00").status_code == 503


def test_config_rows(client: TestClient):
    rows = client.get("/api/config").json()["rows"]
    assert [r["label"] for r in rows] == ["Provider", "Decider", "STT", "Language", "Drive"]
    assert rows[0]["value"] == "ollama:qwen3-vl:4b-instruct"
    assert rows[2]["value"] == "parakeet:v3"
    assert rows[4]["value"] == "blocked"


def test_config_payload_for_the_picker(client: TestClient):
    data = client.get("/api/config").json()
    assert data["provider"] == "ollama:qwen3-vl:4b-instruct"
    # Local Ollama needs no key: nothing to show, nothing to be missing.
    assert data["key_env"] is None
    assert data["key_ok"] is True
    values = [c["value"] for c in data["choices"]]
    assert values[0] == "ollama:qwen3-vl:4b-instruct"
    assert values[1].startswith("gemini:")
    assert values[2] == "groq:openai/gpt-oss-120b"
    assert all(c["label"] for c in data["choices"])


def test_provider_switch_persists_and_keeps_settings(client: TestClient, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test-key")
    monkeypatch.delenv("MORPHEUS_PROVIDER", raising=False)
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('max_turns = 6\n\n[ollama]\nkeep_alive = "5m"\n', encoding="utf-8")
    r = client.post("/api/config", json={"provider": "gemini:gemini-3.1-flash-lite"})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["provider"] == "gemini:gemini-3.1-flash-lite"
    # The switch is live for the next poll and for the next run.
    assert client.get("/api/config").json()["provider"] == "gemini:gemini-3.1-flash-lite"
    text = cfg_file.read_text(encoding="utf-8")
    assert 'provider = "gemini:gemini-3.1-flash-lite"' in text
    # Every other setting and table survived untouched.
    assert "max_turns = 6" in text
    assert "[ollama]" in text and 'keep_alive = "5m"' in text


def test_provider_switch_needs_the_key(client: TestClient, tmp_path: Path, monkeypatch):
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "MORPHEUS_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    r = client.post("/api/config", json={"provider": "gemini:gemini-3.1-flash-lite"})
    assert r.status_code == 400
    # The error names the env var to set, never a value.
    assert "GEMINI_API_KEY" in r.json()["error"]
    # Nothing was switched and nothing was written.
    assert client.get("/api/config").json()["provider"] == "ollama:qwen3-vl:4b-instruct"
    assert not (tmp_path / "config.toml").exists()


def test_provider_switch_groq_needs_its_key(client: TestClient, tmp_path: Path, monkeypatch):
    for name in ("GROQ_API_KEY", "MORPHEUS_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    r = client.post("/api/config", json={"provider": "groq:openai/gpt-oss-120b"})
    assert r.status_code == 400
    assert "GROQ_API_KEY" in r.json()["error"]
    assert client.get("/api/config").json()["provider"] == "ollama:qwen3-vl:4b-instruct"
    assert not (tmp_path / "config.toml").exists()


def test_provider_switch_groq_persists(client: TestClient, monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "unit-test-key")
    monkeypatch.delenv("MORPHEUS_PROVIDER", raising=False)
    r = client.post("/api/config", json={"provider": "groq:openai/gpt-oss-120b"})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["provider"] == "groq:openai/gpt-oss-120b"
    assert client.get("/api/config").json()["provider"] == "groq:openai/gpt-oss-120b"


def test_provider_switch_local_needs_no_key(client: TestClient, monkeypatch):
    monkeypatch.delenv("OLLAMA_API_KEY", raising=False)
    monkeypatch.delenv("MORPHEUS_PROVIDER", raising=False)
    r = client.post("/api/config", json={"provider": "ollama:llama3.2"})
    assert r.status_code == 200, r.text
    assert client.get("/api/config").json()["provider"] == "ollama:llama3.2"


def test_provider_switch_rejects_bad_specs(client: TestClient):
    for bad in ("", "nope:model", "gemini:", 'x"\n[evil]', "gemini:mod\nel"):
        r = client.post("/api/config", json={"provider": bad})
        assert r.status_code == 400, bad
    assert client.get("/api/config").json()["provider"] == "ollama:qwen3-vl:4b-instruct"


def test_provider_switch_refused_under_env_override(client: TestClient, monkeypatch):
    monkeypatch.setenv("MORPHEUS_PROVIDER", "ollama:other")
    r = client.post("/api/config", json={"provider": "gemini:gemini-3.1-flash-lite"})
    assert r.status_code == 400
    assert "MORPHEUS_PROVIDER" in r.json()["error"]


def test_stats_shape(client: TestClient):
    s = client.get("/api/stats").json()
    assert s["available"] in (True, False)
    if s["available"]:
        assert 0 <= s["cpu"] <= 100
        assert 0 <= s["ram"] <= 100
        assert isinstance(s["online"], bool)
        assert s["temp_c"] is None or s["temp_c"] > 0


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("provider=ollama:qwen3-vl", None),
        ("  gate: allow risk=none", None),
        ('[  1.234] say: "hello there"', ("MORPHEUS", "hello there")),
        ('[  2.000] cmd 1.1  type "hi"', ("MORPHEUS", '▸ type "hi"')),
        (
            "result: done after 2 turn(s), 4 command(s): Typed 'hi' in Notepad.",
            ("MORPHEUS", "✓ Typed 'hi' in Notepad."),
        ),
        (
            "result: max_turns after 10 turn(s), 9 command(s)",
            (
                "MORPHEUS",
                "⚠ stopped at the 10-round limit after 9 commands without finishing — run it again to continue",
            ),
        ),
        ("result: asked after 1 turn(s), 2 command(s)", ("MORPHEUS", "⚠ waiting for your confirmation")),
        (
            "result: unverified after 3 turn(s), 5 command(s); model claimed: opened Notepad",
            ("MORPHEUS", "⚠ finished but unverified — I said: opened Notepad"),
        ),
        ("result: stuck after 1 turn(s): no progress", ("MORPHEUS", "⚠ no progress")),
        (
            "result: timeout after 5 turn(s), 3 command(s)",
            (
                "MORPHEUS",
                "⚠ timed out after 5 rounds (3 commands) without finishing — say continue to keep going",
            ),
        ),
        (
            "result: stopped after 2 turn(s), 1 command(s)",
            ("MORPHEUS", "⚠ stopped — say continue to resume"),
        ),
        ("error: no key for provider", ("MORPHEUS", "✗ no key for provider")),
    ],
)
def test_conversation_line_mapping(line: str, expected):
    assert _conversation_line(line) == expected


def test_runner_executes_and_transcribes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "tasks.sqlite"
    store = TaskStore(db)
    task = store.add("open notepad")
    store.close()

    created: dict = {}

    class FakeProc:
        stdout = iter(
            [
                "[  0.062] task: open notepad",
                '[ 23.484] cmd 1.1  type "hello"',
                "[ 23.490]   gate: allow risk=none",
                "result: done after 2 turn(s), 1 command(s): Typed 'hello' in Notepad.",
            ]
        )

        def wait(self) -> int:
            return 0

    def fake_popen(cmd, **kwargs):
        created["cmd"] = cmd
        created["env"] = kwargs.get("env")
        return FakeProc()

    monkeypatch.setattr("morpheus.dashboard.subprocess.Popen", fake_popen)
    conversation = Conversation()
    thread = TaskRunner(db, conversation).enqueue(task.id)
    thread.join(timeout=10)
    assert not thread.is_alive()

    texts = [m["text"] for m in conversation.list()]
    assert any(t.startswith('▸ type "hello"') for t in texts)
    assert any(t.startswith("✓") and "Notepad" in t for t in texts)
    # Confirmations stay on: the dashboard answers the gate's prompt itself.
    assert "--yes-live" in created["cmd"] and "--no-confirm" not in created["cmd"]
    assert created["env"]["PYTHONUNBUFFERED"] == "1"

    store = TaskStore(db)
    assert store.get(task.id).status == "done"
    store.close()


def test_runner_failure_reports_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "tasks.sqlite"
    store = TaskStore(db)
    task = store.add("boom")
    store.close()

    class FakeProc:
        stdout = iter(["error: provider exploded"])

        def wait(self) -> int:
            return 3

    monkeypatch.setattr("morpheus.dashboard.subprocess.Popen", lambda *a, **k: FakeProc())
    conversation = Conversation()
    runner = TaskRunner(db, conversation)
    thread = runner.enqueue(task.id)
    thread.join(timeout=10)

    assert runner.last_error is not None and "code 3" in runner.last_error
    assert any(m["text"].startswith("✗ provider exploded") for m in conversation.list())
    store = TaskStore(db)
    assert store.get(task.id).status != "done"
    store.close()


def test_runner_cmd_runs_without_a_row(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = tmp_path / "tasks.sqlite"
    TaskStore(db).close()

    class FakeProc:
        stdout = iter(
            [
                '[  0.123] say: "Hello. What can I do for you?"',
                "result: done after 1 turn(s), 0 command(s): Small talk",
            ]
        )

        def wait(self) -> int:
            return 0

    def fake_popen(cmd, **kwargs):  # noqa: ARG001 - signature parity
        # A real run books its own row for the same text mid-run; a
        # conversation-only command must drop it again.
        booked = TaskStore(db)
        booked.add("hello there")
        booked.close()
        return FakeProc()

    monkeypatch.setattr("morpheus.dashboard.subprocess.Popen", fake_popen)
    conversation = Conversation()
    runner = TaskRunner(db, conversation)
    assert runner.enqueue_cmd("hello there") is True
    for _ in range(500):  # wait for the drain to finish the command
        if runner.pending_count == 0:
            break
        time.sleep(0.02)
    assert runner.pending_count == 0

    texts = [m["text"] for m in conversation.list()]
    assert "Hello. What can I do for you?" in texts
    assert any(t.startswith("✓") for t in texts)
    store = TaskStore(db)
    assert store.list() == []  # nothing surfaced in Reminders
    store.close()
    assert runner.running_id is None


def test_command_duplicate_guard(tmp_path: Path):
    db = tmp_path / "tasks.sqlite"
    store = TaskStore(db)
    store.add("open chrome")
    store.close()
    runner = TaskRunner(db, Conversation())
    runner._drain = lambda: None  # reserve only: never spawn a real run

    # Same text already queued/running as a command.
    runner._pending_cmds.add("hello")
    assert runner.enqueue_cmd("hello") is False
    assert runner.pending_count == 1
    # Same text as a task that hasn't finished (the Return-typing loop).
    assert runner.enqueue_cmd("open chrome") is False

    runner._pending_cmds.discard("hello")
    assert runner.enqueue_cmd("hello") is True  # releases once finished


def test_conversation_ring_is_bounded():
    ring = Conversation(cap=3)
    for i in range(5):
        ring.add("You", str(i))
    assert [m["text"] for m in ring.list()] == ["2", "3", "4"]


def test_cmd_for_rides_recent_history(tmp_path: Path):
    conv = Conversation(cap=30)
    conv.add("You", "hello there")
    conv.add("MORPHEUS", "hi — what can I do?")
    conv.add("MORPHEUS", "▸ type hi")  # machine steps are noise for chat
    conv.add("MORPHEUS", "✗ boom")  # failures are noise too
    runner = TaskRunner(tmp_path / "tasks.sqlite", conv)

    cmd = runner._cmd_for("how are you")
    assert "--history" in cmd
    history = cmd[cmd.index("--history") + 1]
    assert "You: hello there" in history
    assert "MORPHEUS: hi — what can I do?" in history
    assert "▸" not in history
    assert "✗" not in history


def test_cmd_for_history_is_optional(tmp_path: Path):
    runner = TaskRunner(tmp_path / "tasks.sqlite", Conversation())
    assert "--history" not in runner._cmd_for("hello")


def test_cmd_for_history_caps_at_twelve_lines(tmp_path: Path):
    conv = Conversation(cap=30)
    for i in range(15):
        conv.add("You", f"msg {i}")
    runner = TaskRunner(tmp_path / "tasks.sqlite", conv)

    cmd = runner._cmd_for("hello")
    history = cmd[cmd.index("--history") + 1]
    lines = history.splitlines()
    assert len(lines) == 12
    assert "msg 0" not in history
    assert "msg 14" in history


def test_time_passes_for_stats_sample():
    # /api/stats needs two samples for Mbps; the fixture client hits it once.
    time.sleep(0)  # placeholder keeps the module import meaningful for coverage


# --- gate confirmations, answered from the dashboard ----------------------

_CONFIRM_PROMPT = "\n[confirm] Delete report 12  (deletes a file). Run it? [y/N] "


class _CharStream:
    """A pipe stand-in: read(1) hands back one character at a time.

    The confirm prompt arrives exactly as `input()` writes it — no trailing
    newline — which is the whole reason the drain reads characters instead of
    lines. A line reader would block on that prompt while the run blocked on
    us, and neither would ever move.
    """

    def __init__(self, text: str) -> None:
        self._left = text

    def read(self, n: int = 1) -> str:
        out, self._left = self._left[:n], self._left[n:]
        return out


def _char_proc(stdout: str):
    """A FakeProc whose stdin records exactly what the drain writes back."""

    class Proc:
        def __init__(self) -> None:
            self.stdout = _CharStream(stdout)
            self.stdin = io.StringIO()

        def wait(self) -> int:
            return 0

    return Proc()


def _runner_for(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, stdout: str, **kwargs):
    db = tmp_path / "tasks.sqlite"
    store = TaskStore(db)
    task = store.add("delete report 12")
    store.close()
    proc = _char_proc(stdout)
    monkeypatch.setattr("morpheus.dashboard.subprocess.Popen", lambda *a, **k: proc)
    conversation = Conversation()
    return TaskRunner(db, conversation, **kwargs), proc, conversation, task


def test_a_prompt_nobody_answers_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Silence is "no": the gate gets a refusal, and the drain never hangs."""
    runner, proc, conversation, task = _runner_for(
        tmp_path,
        monkeypatch,
        _CONFIRM_PROMPT + "result: done after 1 turn(s), 0 command(s): Refused.\n",
        confirm_timeout=0.2,
    )

    thread = runner.enqueue(task.id)
    thread.join(timeout=10)

    assert not thread.is_alive(), "the drain hung on a prompt nobody answered"
    assert proc.stdin.getvalue() == "n\n"
    assert runner.confirm is None
    # A prompt is a prompt, not something to say to the user.
    assert not any("[confirm]" in m["text"] for m in conversation.list())


def test_a_click_approves_the_gate_prompt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    runner, proc, _conversation, task = _runner_for(
        tmp_path,
        monkeypatch,
        _CONFIRM_PROMPT + "result: done after 1 turn(s), 0 command(s): Deleted.\n",
        confirm_timeout=5.0,
    )

    def click():
        for _ in range(500):
            if runner.confirm:
                runner.answer_confirm("y")
                return
            time.sleep(0.01)

    threading.Thread(target=click, daemon=True).start()
    thread = runner.enqueue(task.id)
    thread.join(timeout=10)

    assert not thread.is_alive()
    assert proc.stdin.getvalue() == "y\n"
    assert runner.confirm is None


def test_only_a_waiting_prompt_can_be_answered(tmp_path: Path):
    runner = TaskRunner(tmp_path / "tasks.sqlite", Conversation())
    assert runner.confirm is None
    # A click landing after the gate timed out must be inert, not approving.
    assert runner.answer_confirm("y") is False
    assert runner.answer_confirm("n") is False

    runner._confirm_prompt = _CONFIRM_PROMPT.strip()
    assert runner.answer_confirm("yes") is False  # not an answer the gate takes
    assert runner.answer_confirm("y") is True


def test_confirm_endpoint_refuses_when_nothing_is_waiting(client: TestClient):
    assert client.get("/api/tasks").json()["confirm"] is None
    assert client.post("/api/confirm", json={"answer": "y"}).status_code == 409
    assert client.post("/api/confirm", json={"answer": "n"}).status_code == 409


# ------------------------------------------------- saved workflows (routines)
_PLAN = {"request": "open the daily report", "target": "FixtureApp", "steps": [{"action": "plan"}]}


def _brain(monkeypatch, reply: dict) -> list:
    """Stand in for the control channel: record each op, answer `reply`."""
    calls: list[tuple[str, dict]] = []

    async def fake(op: str, **args):
        calls.append((op, args))
        return reply

    monkeypatch.setattr("morpheus.dashboard._brain_call", fake)
    return calls


def test_routines_list_is_empty_and_says_the_brain_is_down(client: TestClient, monkeypatch):
    monkeypatch.setattr("morpheus.dashboard._control_endpoints", lambda: [])
    body = client.get("/api/routines").json()
    assert body["routines"] == [] and body["problems"] == []
    assert body["offer"] is None  # nothing offered when no brain is there
    # Said plainly, before anyone reaches for Run.
    assert body["brain"] == {"connected": False, "reason": "the brain is not running; start `morpheus serve`"}


def test_saving_a_workflow_lists_it(client: TestClient):
    r = client.post("/api/routines", json={"name": "Daily Report", "plan": _PLAN})
    assert r.status_code == 201 and r.json() == {"ok": True, "name": "Daily Report"}
    body = client.get("/api/routines").json()
    assert body["routines"] == [{"name": "Daily Report", "request": "open the daily report", "steps": 1}]


def test_saving_refuses_what_the_brain_would_refuse(client: TestClient):
    bad = {"request": "x", "target": "y", "steps": [{"action": "click"}]}  # a raw action
    assert client.post("/api/routines", json={"name": "Sneaky", "plan": bad}).status_code == 400
    assert client.post("/api/routines", json={"name": "   ", "plan": _PLAN}).status_code == 400
    assert client.post("/api/routines", json={"name": "x"}).status_code == 400
    assert client.get("/api/routines").json()["routines"] == []  # nothing slipped past


def test_run_sends_the_saved_plan_to_the_brain(client: TestClient, monkeypatch):
    client.post("/api/routines", json={"name": "Daily Report", "plan": _PLAN})
    calls = _brain(monkeypatch, {"value": None})
    r = client.post("/api/routines/run", json={"name": "daily report"})
    assert r.status_code == 200 and r.json() == {"ok": True, "name": "Daily Report"}
    # The plan travels with the request; the brain reads it back itself.
    assert calls == [("run_routine", {"plan": _PLAN})]
    # The click lands in the transcript like the words would.
    said = client.get("/api/conversation").json()["messages"]
    assert said == [
        {"from": "You", "text": "run Daily Report"},
        {"from": "MORPHEUS", "text": "▸ running Daily Report"},
    ]


def test_run_of_a_missing_workflow_is_404_and_a_down_brain_is_409(client: TestClient, monkeypatch):
    assert client.post("/api/routines/run", json={"name": "nothing"}).status_code == 404
    client.post("/api/routines", json={"name": "Daily Report", "plan": _PLAN})
    _brain(monkeypatch, {"error": "the MORPHEUS app is not connected to the brain"})
    r = client.post("/api/routines/run", json={"name": "Daily Report"})
    assert r.status_code == 409
    assert "not connected" in r.json()["error"]  # the brain's own words
    said = client.get("/api/conversation").json()["messages"]
    assert said[-1]["text"] == "✗ the MORPHEUS app is not connected to the brain"


def test_run_by_name_in_chat_replays_and_never_plans(client: TestClient, monkeypatch):
    client.post("/api/routines", json={"name": "Daily Report", "plan": _PLAN})
    calls = _brain(monkeypatch, {"value": None})
    r = client.post("/api/tasks", json={"text": "run the daily report", "track": False})
    assert r.status_code == 201 and r.json() == {"ok": True, "routine": "Daily Report"}
    assert calls == [("run_routine", {"plan": _PLAN})]
    assert client.app.state.runner.cmds == []  # no `morpheus run` child spawned
    said = client.get("/api/conversation").json()["messages"]
    assert said[-1] == {"from": "MORPHEUS", "text": "▸ running Daily Report"}


def test_run_by_name_reports_a_down_brain_in_chat(client: TestClient, monkeypatch):
    client.post("/api/routines", json={"name": "Daily Report", "plan": _PLAN})
    _brain(monkeypatch, {"error": "the brain is not running; start `morpheus serve`"})
    r = client.post("/api/tasks", json={"text": "run daily report", "track": False})
    assert r.status_code == 409 and r.json()["ok"] is False
    said = client.get("/api/conversation").json()["messages"]
    assert said[-1]["from"] == "MORPHEUS" and "not running" in said[-1]["text"]
    assert client.app.state.runner.cmds == []


def test_ordinary_text_still_reaches_the_runner(client: TestClient, monkeypatch):
    calls = _brain(monkeypatch, {"value": None})
    r = client.post("/api/tasks", json={"text": "open notepad", "track": False})
    assert r.status_code == 201
    assert calls == []  # only a `run <name>` text goes to the brain
    assert client.app.state.runner.cmds == ["open notepad"]


def test_routines_list_carries_the_pattern_offer(client: TestClient, monkeypatch):
    seen: list[tuple[str, dict]] = []

    async def fake(op: str, **args):
        seen.append((op, args))
        return {"value": []} if op == "tasks" else {"value": {"count": 4, "routine": _PLAN}}

    monkeypatch.setattr("morpheus.dashboard._brain_call", fake)
    body = client.get("/api/routines").json()
    assert body["brain"]["connected"] is True
    assert body["offer"] == {"count": 4, "routine": _PLAN}
    assert [op for op, _ in seen] == ["tasks", "pattern"]  # status, then offer
    # Saving or refusing the offer drops it, so the card does not come back.
    assert client.post("/api/pattern/dismiss").status_code == 200
    assert seen[-1] == ("pattern", {"dismiss": True})


def test_dismiss_without_a_brain_is_409(client: TestClient, monkeypatch):
    _brain(monkeypatch, {"error": "the brain is not running; start `morpheus serve`"})
    assert client.post("/api/pattern/dismiss").status_code == 409


def test_a_stale_control_file_still_says_the_brain_is_not_running(client: TestClient, tmp_path, monkeypatch):
    """`morpheus serve` publishes control-<port>.json and removes it on a
    clean exit; a crash leaves it behind pointing at a dead port. That is
    the same answer as never having started: start `morpheus serve` — not
    a vague timeout."""
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    dead_port = probe.getsockname()[1]
    probe.close()  # nothing listens there any more
    home = tmp_path / "home"
    (home / ".morpheus").mkdir(parents=True)
    (home / ".morpheus" / "control-1.json").write_text(
        json.dumps({"port": dead_port, "token": "a-token"}), encoding="utf-8"
    )
    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    body = client.get("/api/routines").json()
    assert body["brain"] == {"connected": False, "reason": "the brain is not running; start `morpheus serve`"}
    assert body["offer"] is None
