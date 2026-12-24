import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { register } from "@tauri-apps/plugin-global-shortcut";
import { useEffect, useRef, useState } from "react";
import Orb from "./Orb";
import { api, type ChatMessage, type TasksState } from "./backend";
import { transition, type OrbEvent, type OrbState } from "./machine";
import { listen } from "./voice/mic";
import { cancelSay, initVoices, sayAll } from "./voice/say";

const LABEL: Record<OrbState, string> = {
  idle: "MORPHEUS",
  listening: "listening…",
  thinking: "thinking…",
  speaking: "speaking…",
  executing: "working…",
  error: "offline",
};

const FAST_MS = 350; // poll cadence while a turn is in flight
const SLOW_MS = 1500;
const NO_REPLY_MS = 90_000; // turn alive but silent this long → error

export default function App() {
  const [state, setState] = useState<OrbState>("idle");
  const stateRef = useRef<OrbState>("idle");
  const [menu, setMenu] = useState(false);

  const micRef = useRef<{ stop: () => void } | null>(null);
  const spokenRef = useRef(0); // conversation messages already processed
  const turnAtRef = useRef(0); // last sign of life from the current turn
  const lastTasksRef = useRef<TasksState | null>(null);
  const timerRef = useRef(0);
  const dragRef = useRef({ down: false, moved: false, x: 0, y: 0 });

  const apply = (ev: OrbEvent) => {
    const from = stateRef.current;
    const to = transition(from, ev);
    if (to === from) return;
    stateRef.current = to;
    setState(to);
    if (from === "listening" && to !== "listening") {
      micRef.current?.stop(); // leaving listening always releases the mic
      micRef.current = null;
    }
  };

  const refreshTasks = async (): Promise<TasksState | null> => {
    const t = await api<TasksState>("/api/tasks");
    if (t) lastTasksRef.current = t;
    return t;
  };

  const submit = async (pcm: Int16Array, rate: number) => {
    const stt = await api<{ text?: string }>(`/api/stt?rate=${rate}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: pcm.buffer as ArrayBuffer,
    });
    if (!stt) {
      apply("fail");
      return;
    }
    const text = (stt.text || "").trim();
    if (!text) {
      apply("settle"); // silence transcribed to nothing: back to idle
      return;
    }
    const added = await api<{ ok: boolean }>("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, track: false }), // conversation-only: never a Reminders row
    });
    if (!added) {
      apply("fail");
      return;
    }
    turnAtRef.current = Date.now();
    void refreshTasks(); // flip polling to the fast cadence
  };

  const startMic = () => {
    micRef.current?.stop();
    micRef.current = listen({
      onEnd: (pcm, rate) => {
        micRef.current = null;
        apply("transcript");
        void submit(pcm, rate);
      },
      onError: () => {
        micRef.current = null;
        apply("fail");
      },
    });
  };

  const press = (ev: "click" | "shortcut") => {
    setMenu(false);
    if (stateRef.current === "speaking") cancelSay(); // interrupt the reply
    const was = stateRef.current;
    apply(ev);
    if (stateRef.current === "listening" && was !== "listening") startMic();
  };

  // Poll the sidecar: surface replies (speak the non-▸ ones), track whether
  // the queue is busy, and fail if a turn goes dark for too long.
  useEffect(() => {
    initVoices();
    let alive = true;

    const tick = async () => {
      if (!alive) return;
      const [tasks, conv] = await Promise.all([
        api<TasksState>("/api/tasks"),
        api<{ messages: ChatMessage[] }>("/api/conversation"),
      ]);
      if (!alive) return;
      if (!tasks || !conv) {
        apply("fail");
        timerRef.current = window.setTimeout(tick, SLOW_MS);
        return;
      }
      lastTasksRef.current = tasks;

      const msgs = conv.messages || [];
      const fresh = msgs.slice(spokenRef.current);
      if (fresh.length > 0) {
        spokenRef.current = msgs.length;
        turnAtRef.current = Date.now(); // the turn is alive
        const replies = fresh.filter((m) => m.from !== "You" && !m.text.startsWith("▸"));
        if (replies.length > 0) {
          apply("reply");
          sayAll(
            replies.map((m) => m.text),
            () => {
              const t = lastTasksRef.current;
              apply(t && (t.pending > 0 || t.running) ? "executing" : "spoken");
            },
          );
        }
      }

      const busy = tasks.pending > 0 || !!tasks.running;
      const s = stateRef.current;
      if (s === "thinking" && busy) apply("executing");
      if (s === "executing" && !busy) apply("settle");
      if (
        (s === "thinking" || s === "executing") &&
        turnAtRef.current > 0 &&
        Date.now() - turnAtRef.current > NO_REPLY_MS
      ) {
        apply("fail");
      }

      timerRef.current = window.setTimeout(
        tick,
        stateRef.current === "thinking" || stateRef.current === "executing" ? FAST_MS : SLOW_MS,
      );
    };

    timerRef.current = window.setTimeout(tick, 400);
    return () => {
      alive = false;
      window.clearTimeout(timerRef.current);
    };
  }, []);

  // Global shortcut: show the window if hidden, then treat as a press.
  useEffect(() => {
    let alive = true;
    void (async () => {
      try {
        await register("CommandOrControl+Shift+Space", async () => {
          if (!alive) return;
          const win = getCurrentWindow();
          try {
            if (!(await win.isVisible())) {
              await win.show();
              await win.setFocus();
            }
          } catch {
            /* visibility check unavailable — press anyway */
          }
          press("shortcut");
        });
      } catch {
        /* already registered (dev reload) or plugin unavailable */
      }
    })();
    return () => {
      alive = false;
    };
  }, []);

  // Drag to reposition (persists via tauri-plugin-window-state); a press
  // without movement counts as a click.
  const onPointerDown = (e: React.PointerEvent) => {
    if (e.button !== 0) return; // right-click only opens the menu
    setMenu(false);
    dragRef.current = { down: true, moved: false, x: e.clientX, y: e.clientY };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const d = dragRef.current;
    if (!d.down || d.moved) return;
    if (Math.abs(e.clientX - d.x) + Math.abs(e.clientY - d.y) > 4) {
      d.moved = true;
      void getCurrentWindow().startDragging();
    }
  };
  const onPointerUp = (e: React.PointerEvent) => {
    if (e.button !== 0) return;
    const d = dragRef.current;
    if (!d.down) return;
    d.down = false;
    if (!d.moved) press("click");
  };

  return (
    <div
      className="orb-root"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onContextMenu={(e) => {
        e.preventDefault();
        setMenu(true);
      }}
    >
      <Orb state={state} />
      <div className={`orb-label state-${state}`}>{LABEL[state]}</div>
      {menu && (
        <div className="orb-menu" onPointerDown={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => {
              setMenu(false);
              void getCurrentWindow().hide();
            }}
          >
            hide
          </button>
          <button type="button" onClick={() => void invoke("quit")}>
            quit
          </button>
        </div>
      )}
    </div>
  );
}
