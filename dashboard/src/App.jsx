import { useCallback, useEffect, useState } from "react";
import Header from "./components/Header.jsx";
import LeftPanel from "./components/LeftPanel.jsx";
import Hologram from "./components/Hologram.jsx";
import RightPanel from "./components/RightPanel.jsx";
import BottomBar from "./components/BottomBar.jsx";
import { conversation, replies } from "./data/mock.js";

async function api(path, options) {
  const res = await fetch(path, options);
  return res.ok ? res.json() : null;
}

export default function App() {
  const [messages, setMessages] = useState(conversation);
  const [tasks, setTasks] = useState([]);
  const [runningId, setRunningId] = useState(null);
  const [taskError, setTaskError] = useState(null);
  const [apiUp, setApiUp] = useState(false);

  const refreshTasks = useCallback(async () => {
    try {
      const data = await api("/api/tasks");
      if (!data) return;
      setTasks(data.tasks);
      setRunningId(data.running);
      setTaskError(data.error);
      setApiUp(true);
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

  const send = (text) => {
    setMessages((m) => [...m, { from: "You", text }]);
    setTimeout(() => {
      const reply = replies[Math.floor(Math.random() * replies.length)];
      setMessages((m) => [...m, { from: "MORPHEUS", text: reply }]);
    }, 700);
  };

  return (
    <div className="relative min-h-screen md:h-screen md:overflow-hidden">
      <div className="pointer-events-none absolute inset-0 bg-grid opacity-60" />
      <div className="relative z-10 flex min-h-screen flex-col gap-2 p-3 md:h-full md:min-h-0 md:gap-3 md:p-4">
        <Header />
        <main className="grid min-h-0 flex-1 grid-cols-1 gap-2 md:grid-cols-[240px_1fr_280px] md:gap-3 xl:grid-cols-[300px_1fr_360px]">
          <LeftPanel />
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
