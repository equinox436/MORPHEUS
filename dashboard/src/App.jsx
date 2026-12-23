import { useCallback, useEffect, useState } from "react";
import Header from "./components/Header.jsx";
import LeftPanel from "./components/LeftPanel.jsx";
import Hologram from "./components/Hologram.jsx";
import RightPanel from "./components/RightPanel.jsx";
import BottomBar from "./components/BottomBar.jsx";

async function api(path, options) {
  const res = await fetch(path, options);
  return res.ok ? res.json() : null;
}

export default function App() {
  const [messages, setMessages] = useState([]);
  const [tasks, setTasks] = useState([]);
  const [runningId, setRunningId] = useState(null);
  const [taskError, setTaskError] = useState(null);
  const [apiUp, setApiUp] = useState(false);
  const [stats, setStats] = useState(null);
  const [configRows, setConfigRows] = useState(null);

  const refreshTasks = useCallback(async () => {
    try {
      const data = await api("/api/tasks");
      if (!data) return;
      setTasks(data.tasks);
      setRunningId(data.running);
      setTaskError(data.error);
      setApiUp(true);
      const conv = await api("/api/conversation");
      if (conv) setMessages(conv.messages);
    } catch {
      // No sidecar (vite-only dev): keep the last snapshot, show API offline.
      setApiUp(false);
    }
  }, []);

  useEffect(() => {
    refreshTasks();
    const t = setInterval(refreshTasks, 2500);
    return () => clearInterval(t);
  }, [refreshTasks]);

  const refreshStats = useCallback(async () => {
    try {
      const data = await api("/api/stats");
      if (data) setStats(data);
      // Config rides the same poll: a fetch missed while the sidecar was
      // restarting heals on the next tick instead of staying mock forever.
      const cfgData = await api("/api/config");
      if (cfgData) setConfigRows(cfgData.rows);
    } catch {
      // Sidecar gone: keep the last snapshot.
    }
  }, []);

  useEffect(() => {
    refreshStats();
    const t = setInterval(refreshStats, 4000);
    return () => clearInterval(t);
  }, [refreshStats]);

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

  // The command bar queues the command as a task; the runner executes it
  // and the transcript lands in the conversation via /api/conversation.
  const send = (text) => {
    addTask(text);
  };

  return (
    <div className="relative min-h-screen md:h-screen md:overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-grid opacity-60" />
      <div className="relative z-10 flex min-h-screen flex-col gap-2 p-3 md:h-full md:min-h-0 md:gap-3 md:p-4">
        <Header />
        <main className="grid min-h-0 flex-1 grid-cols-1 gap-2 md:grid-cols-[240px_1fr_280px] md:gap-3 xl:grid-cols-[300px_1fr_360px]">
          <LeftPanel stats={stats} configRows={configRows} />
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
          />
        </main>
        <BottomBar
          onSend={send}
          onAddTask={addTask}
          tasks={tasks}
          runningId={runningId}
          taskError={taskError}
          apiUp={apiUp}
        />
      </div>
    </div>
  );
}
