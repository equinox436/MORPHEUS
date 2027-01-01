import { useCallback, useEffect, useRef, useState } from "react";
import Header from "./components/Header.jsx";
import LeftPanel from "./components/LeftPanel.jsx";
import Hologram from "./components/Hologram.jsx";
import RightPanel from "./components/RightPanel.jsx";
import BottomBar from "./components/BottomBar.jsx";
import ConfirmBar from "./components/ConfirmBar.jsx";
import { cleanSpeech, pickVoice } from "./voice/speak.js";

async function api(path, options) {
  const res = await fetch(path, options);
  return res.ok ? res.json() : null;
}

// A POST whose failure matters: the sidecar answers workflow refusals in
// {error} (the brain's own words), and api() drops non-2xx bodies.
async function post(path, body) {
  try {
    const res = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body ?? {}),
    });
    const data = await res.json().catch(() => null);
    return { ok: res.ok && !!data?.ok, data };
  } catch {
    return { ok: false, data: { error: "sidecar unreachable" } };
  }
}

export default function App() {
  const [messages, setMessages] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [runningId, setRunningId] = useState(null);
  const [taskError, setTaskError] = useState(null);
  const [confirm, setConfirm] = useState(null); // the gate's prompt, waiting for a click
  const [apiUp, setApiUp] = useState(false);
  const [stats, setStats] = useState(null);
  const [config, setConfig] = useState(null);
  const [providerError, setProviderError] = useState(null);
  const [workflows, setWorkflows] = useState(null); // /api/routines snapshot
  const [workflowError, setWorkflowError] = useState(null);
  const [voiceOn, setVoiceOn] = useState(() => {
    try {
      return localStorage.getItem("morpheus.voice") !== "0";
    } catch {
      return true;
    }
  });
  const voicesRef = useRef([]);
  const spokenRef = useRef(0);
  const convSeenRef = useRef(false);
  const busyRef = useRef(false);
  const speakingTextRef = useRef(""); // the reply the room is hearing right now

  const refreshTasks = useCallback(async () => {
    try {
      const data = await api("/api/tasks");
      if (!data) return;
      setTasks(data.tasks);
      setRunningId(data.running);
      setTaskError(data.error);
      setConfirm(data.confirm); // null unless the gate is waiting on a click
      setApiUp(true);
      busyRef.current =
        !!data.running || (data.pending > 0) || data.tasks.some((t) => t.status !== "done");
      const conv = await api("/api/conversation");
      if (conv) {
        // The first snapshot is history — never replay it aloud on load.
        if (!convSeenRef.current) {
          convSeenRef.current = true;
          spokenRef.current = conv.messages.length;
        }
        setMessages(conv.messages);
      }
    } catch {
      // No sidecar (vite-only dev): keep the last snapshot, show API offline.
      setApiUp(false);
    }
  }, []);

  const answerConfirm = useCallback(async (answer) => {
    // 409 when the prompt has already gone, so a click that lands late
    // approves nothing and the banner stays up only until the poll clears it.
    const data = await api("/api/confirm", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answer }),
    });
    if (data && data.ok) setConfirm(null);
  }, []);

  // Conversation lines stream while a runner is active: poll fast while busy
  // so a reply shows up as soon as it lands, idle cadence otherwise.
  useEffect(() => {
    let stopped = false;
    let t;
    const tick = async () => {
      await refreshTasks();
      if (stopped) return;
      t = setTimeout(tick, busyRef.current ? 500 : 2500);
    };
    tick();
    return () => {
      stopped = true;
      clearTimeout(t);
    };
  }, [refreshTasks]);

  const refreshStats = useCallback(async () => {
    try {
      const data = await api("/api/stats");
      if (data) setStats(data);
      // Config rides the same poll: a fetch missed while the sidecar was
      // restarting heals on the next tick instead of staying mock forever.
      const cfgData = await api("/api/config");
      if (cfgData) setConfig(cfgData);
    } catch {
      // Sidecar gone: keep the last snapshot.
    }
  }, []);

  useEffect(() => {
    refreshStats();
    const t = setInterval(refreshStats, 4000);
    return () => clearInterval(t);
  }, [refreshStats]);

  // Saved workflows plus the brain's state: two round trips on the sidecar's
  // side, so its own cadence — Run needs to know whether a brain is there
  // before the click, not after.
  const refreshWorkflows = useCallback(async () => {
    try {
      const data = await api("/api/routines");
      if (data) setWorkflows(data);
    } catch {
      // Sidecar gone: keep the last snapshot.
    }
  }, []);

  useEffect(() => {
    refreshWorkflows();
    const t = setInterval(refreshWorkflows, 4000);
    return () => clearInterval(t);
  }, [refreshWorkflows]);

  // Run one saved workflow: the sidecar sends its plan to the brain, which
  // replays it through the same session the app uses — gate, acting lock and
  // private-capture check included. A refusal comes back in chat and here.
  const runWorkflow = useCallback(
    async (name) => {
      setWorkflowError(null);
      const { ok, data } = await post("/api/routines/run", { name });
      if (!ok) setWorkflowError(data?.error || "the brain did not take it");
      refreshTasks(); // the transcript echo lands in the conversation
      refreshWorkflows();
    },
    [refreshTasks, refreshWorkflows],
  );

  // Accept the pattern observer's offer: same validation as a registration
  // (Routine.read on the sidecar), then the offer is dropped so the card
  // does not come back on the next poll.
  const saveWorkflow = useCallback(
    async (name, plan) => {
      setWorkflowError(null);
      const saved = await post("/api/routines", { name, plan });
      if (!saved.ok) {
        setWorkflowError(saved.data?.error || "could not save that workflow");
        return;
      }
      await post("/api/pattern/dismiss");
      refreshWorkflows();
    },
    [refreshWorkflows],
  );

  const dismissOffer = useCallback(async () => {
    setWorkflowError(null);
    await post("/api/pattern/dismiss");
    refreshWorkflows();
  }, [refreshWorkflows]);

  // Voice replies: browser TTS, no network. Voices arrive async.
  useEffect(() => {
    const syn = window.speechSynthesis;
    if (!syn) return undefined;
    const load = () => {
      voicesRef.current = syn.getVoices() || [];
    };
    load();
    syn.addEventListener?.("voiceschanged", load);
    return () => syn.removeEventListener?.("voiceschanged", load);
  }, []);

  useEffect(() => {
    if (!voiceOn) window.speechSynthesis?.cancel();
    try {
      localStorage.setItem("morpheus.voice", voiceOn ? "1" : "0");
    } catch {
      /* storage unavailable: the default stands */
    }
  }, [voiceOn]);

  // Speak every MORPHEUS reply that lands after the baseline (text still
  // shows in the panel either way). "▸" lines are machine steps and "✗"
  // lines are failures — shown, not read aloud.
  useEffect(() => {
    const fresh = messages.slice(spokenRef.current);
    if (fresh.length === 0) return;
    spokenRef.current = messages.length;
    const syn = window.speechSynthesis;
    if (!syn) return;
    if (fresh.some((m) => m.from === "You")) syn.cancel(); // new turn: flush stale replies
    speakingTextRef.current = ""; // nothing queued yet, so nothing is being heard
    if (!voiceOn) return;
    const queued = [];
    for (const m of fresh) {
      if (m.from !== "MORPHEUS" || m.text.startsWith("▸") || m.text.startsWith("✗")) continue;
      const line = cleanSpeech(m.text);
      queued.push(line);
      const utter = new SpeechSynthesisUtterance(line);
      const voice = pickVoice(voicesRef.current);
      if (voice) {
        utter.voice = voice;
        utter.lang = voice.lang;
      }
      utter.pitch = 0.8; // deeper cadence for the assistant
      syn.speak(utter);
    }
    // Barge-in needs to tell this voice from the room's copy of it: a mic
    // left open while MORPHEUS speaks hears the reply come back out loud.
    speakingTextRef.current = queued.join(" ");
  }, [messages, voiceOn]);

  const addTask = useCallback(
    async (text) => {
      const data = await api("/api/tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }),
      });
      refreshTasks();
      return !!data;
    },
    [refreshTasks],
  );

  const setTaskStatus = useCallback(
    async (id, status) => {
      await api(`/api/tasks/${id}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      refreshTasks();
    },
    [refreshTasks],
  );

  const runTask = useCallback(
    async (id) => {
      await api(`/api/tasks/${id}/run`, { method: "POST" });
      refreshTasks();
    },
    [refreshTasks],
  );

  const deleteTask = useCallback(
    async (id) => {
      await api(`/api/tasks/${id}`, { method: "DELETE" });
      refreshTasks();
    },
    [refreshTasks],
  );

  const clearTasks = useCallback(
    async (status) => {
      await api("/api/tasks/clear", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      refreshTasks();
    },
    [refreshTasks],
  );

  // Switch the planner (the provider dropdown): the sidecar validates the
  // key, writes provider to the config file and points future runs at it —
  // no restart. A rejected switch keeps config as it is, so the controlled
  // dropdown snaps back and the error line says why.
  const changeProvider = useCallback(async (value) => {
    setProviderError(null);
    try {
      const res = await fetch("/api/config", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: value }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok || !data?.ok) {
        setProviderError(data?.error || "could not switch provider");
        return;
      }
      setConfig(data.config);
    } catch {
      setProviderError("sidecar unreachable");
    }
  }, []);

  // The command bar (typed or spoken) is conversation-only: the sidecar
  // runs it and the transcript lands in /api/conversation, but no Reminders
  // row is booked — only Task Planning creates those. While the same text is
  // still queued or running the sidecar drops the duplicate, which is what
  // used to let a live run re-queue itself through Return. Refresh either
  // way: a refusal (409 — no brain, unknown workflow) is written into the
  // transcript too, and waiting for the next idle tick made it appear late.
  const send = async (text) => {
    await api("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, track: false }),
    });
    // Refresh so the pending count flips polling to the fast cadence.
    refreshTasks();
  };

  return (
    <div className="relative min-h-screen md:h-screen md:overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-grid opacity-60" />
      <div className="relative z-10 flex min-h-screen flex-col gap-2 p-3 md:h-full md:min-h-0 md:gap-3 md:p-4">
        <Header />
        <main className="grid min-h-0 flex-1 grid-cols-1 gap-2 md:grid-cols-[240px_1fr_280px] md:gap-3 xl:grid-cols-[300px_1fr_360px]">
          <LeftPanel
            stats={stats}
            config={config}
            providerError={providerError}
            onChangeProvider={changeProvider}
            workflows={workflows}
            workflowError={workflowError}
            onRunWorkflow={runWorkflow}
            onSaveWorkflow={saveWorkflow}
            onDismissOffer={dismissOffer}
          />
          <div className="relative min-h-[280px] min-w-0 md:min-h-0">
            <Hologram />
          </div>
          <RightPanel
            messages={messages}
            tasks={tasks}
            runningId={runningId}
            onStatus={setTaskStatus}
            onRun={runTask}
            onDelete={deleteTask}
            onClear={clearTasks}
            voiceOn={voiceOn}
            onToggleVoice={() => setVoiceOn((v) => !v)}
          />
        </main>
        {confirm && <ConfirmBar prompt={confirm} onAnswer={answerConfirm} />}
        <BottomBar
          onSend={send}
          onAddTask={addTask}
          tasks={tasks}
          runningId={runningId}
          taskError={taskError}
          apiUp={apiUp}
          speakingTextRef={speakingTextRef}
        />
      </div>
    </div>
  );
}
