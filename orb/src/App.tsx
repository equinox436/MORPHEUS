import { invoke } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { register } from "@tauri-apps/plugin-global-shortcut";
import { useEffect, useRef, useState } from "react";
import Orb from "./Orb";
import { api, type ChatMessage, type TasksState } from "./backend";
import { transition, type OrbEvent, type OrbState } from "./machine";
import { listen, type MicHandle } from "./voice/mic";
import { cancelSay, initVoices, sayAll } from "./voice/say";
// @ts-ignore — plain-JS module shared with the dashboard bundle
import { splitConfirm } from "../../dashboard/src/voice/confirm.js";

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
const GRACE_MS = 3500; // confirmation window: say "do it" — or stay silent and
// the window closes on its own and the transcript sends itself

export default function App() {
  const [state, setState] = useState<OrbState>("idle");
  const stateRef = useRef<OrbState>("idle");
  const [menu, setMenu] = useState(false);

  const micRef = useRef<MicHandle | null>(null);
  const spokenRef = useRef(0); // conversation messages already processed
  const turnAtRef = useRef(0); // last sign of life from the current turn
  const lastTasksRef = useRef<TasksState | null>(null);
  const timerRef = useRef(0);
  const dragRef = useRef({ down: false, moved: false, x: 0, y: 0 });
  const [caption, setCaption] = useState(""); // live transcription
  const [pending, setPendingState] = useState<string | null>(null); // awaiting confirmation
  const pendingRef = useRef<string | null>(null);
  const [orbVoice, setOrbVoiceState] = useState<boolean>(() => {
    try {
      return localStorage.getItem("morpheus-orb.voice") === "1";
    } catch {
      return false;
    }
  });
  const orbVoiceRef = useRef(orbVoice);
  const partialBusyRef = useRef(false); // one rolling STT at a time
  const partialSeqRef = useRef(0); // drops STT results that arrive late
  const graceAtRef = useRef(0); // 0 = no confirm window open

  const setPending = (v: string | null) => {
    pendingRef.current = v;
    setPendingState(v);
  };
  const setOrbVoice = (on: boolean) => {
    orbVoiceRef.current = on;
    setOrbVoiceState(on);
    try {
      localStorage.setItem("morpheus-orb.voice", on ? "1" : "0");
    } catch {
      /* private mode */
    }
  };

  const apply = (ev: OrbEvent) => {
    const from = stateRef.current;
    const to = transition(from, ev);
    if (to === from) return;
    stateRef.current = to;
    setState(to);
    if (from === "listening" && to !== "listening") {
      micRef.current?.stop(); // leaving listening always releases the mic
      micRef.current = null;
      partialSeqRef.current += 1; // drop any STT still in flight
      setCaption("");
    }
  };

  const refreshTasks = async (): Promise<TasksState | null> => {
    const t = await api<TasksState>("/api/tasks");
    if (t) lastTasksRef.current = t;
    return t;
  };

  const queue = async (text: string): Promise<boolean> => {
    const added = await api<{ ok: boolean }>("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, track: false }), // conversation-only: never a Reminders row
    });
    if (!added) {
      apply("fail");
      return false;
    }
    turnAtRef.current = Date.now();
    void refreshTasks(); // flip polling to the fast cadence
    return true;
  };

  const killConfirmMic = () => {
    micRef.current?.stop();
    micRef.current = null;
    partialSeqRef.current += 1; // drop any STT still in flight
    setCaption("");
  };

  const closeConfirm = (send = false) => {
    // The window is over. With nothing said the transcript sends itself
    // (send=true); a dead mic keeps the box up so its buttons take over,
    // and Esc — which clears `pending` first — just settles the turn.
    graceAtRef.current = 0;
    killConfirmMic();
    if (send && pendingRef.current) {
      void sendNow(pendingRef.current);
      return;
    }
    apply("settle");
  };

  const sendNow = async (text: string) => {
    if (!text) return;
    graceAtRef.current = 0;
    killConfirmMic();
    const ok = await queue(text);
    if (ok) setPending(null);
  };

  const handlePartial = (pcm: Int16Array, rate: number) => {
    if (partialBusyRef.current) return;
    partialBusyRef.current = true;
    const seq = ++partialSeqRef.current;
    void api<{ text?: string }>(`/api/stt?rate=${rate}`, {
      method: "POST",
      headers: { "Content-Type": "application/octet-stream" },
      body: pcm.buffer as ArrayBuffer,
    }).then((r) => {
      partialBusyRef.current = false;
      if (seq !== partialSeqRef.current) return; // superseded
      const t = (r?.text || "").trim();
      if (t) setCaption(t);
    });
  };

  const armConfirm = () => {
    // Confirmation step: the words sit on screen and the mic re-opens for a
    // spoken "do it" — Enter/click on the box also send, Esc drops it.
    graceAtRef.current = Date.now() + GRACE_MS;
    micRef.current?.stop();
    micRef.current = listen({
      noSpeechMs: Math.max(700, graceAtRef.current - Date.now()),
      onPartial: handlePartial,
      onEnd: confirmEnd,
      onError: () => {
        micRef.current = null;
        closeConfirm(); // no mic for the window: the buttons take over
      },
    });
  };

  const confirmEnd = async (pcm: Int16Array, rate: number) => {
    micRef.current = null;
    partialSeqRef.current += 1;
    setCaption("");
    if (pcm.length < Math.floor(rate * 0.15)) {
      closeConfirm(true); // window closed on silence: the command goes by itself
      return;
    }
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
      closeConfirm(true); // window closed on room tone: nothing was said
      return;
    }
    const { body, confirm } = splitConfirm(text);
    if (confirm) {
      const payload = body || pendingRef.current || "";
      if (!payload) {
        closeConfirm();
        return;
      }
      await sendNow(payload);
      return;
    }
    // A new thought instead of a confirmation: it replaces the transcript
    // and the window re-opens around it.
    setPending(text);
    armConfirm();
  };

  const transcribe = async (pcm: Int16Array, rate: number) => {
    if (pcm.length < Math.floor(rate * 0.2)) {
      apply("settle"); // too short to be words
      return;
    }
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
    const { body, confirm } = splitConfirm(text);
    if (confirm) {
      // Spoken confirmation right away: "…do it" fires, the phrase never travels.
      if (!body) {
        apply("settle"); // bare "do it" with nothing pending
        return;
      }
      const ok = await queue(body);
      if (ok) setPending(null);
      return;
    }
    setPending(text); // confirmation step: shown, then the window opens
    armConfirm();
  };

  const startMic = () => {
    micRef.current?.stop();
    setCaption("");
    setPending(null); // a fresh recording replaces any pending transcript
    graceAtRef.current = 0;
    micRef.current = listen({
      onPartial: handlePartial,
      onEnd: (pcm, rate) => {
        micRef.current = null;
        partialSeqRef.current += 1;
        setCaption("");
        apply("transcript");
        void transcribe(pcm, rate);
      },
      onError: () => {
        micRef.current = null;
        setCaption("");
        apply("fail");
      },
    });
  };

  const press = (ev: "click" | "shortcut") => {
    setMenu(false);
    if (stateRef.current === "speaking") cancelSay(); // interrupt the reply
    if (pendingRef.current !== null) {
      // The transcript waits for confirmation: a press re-records from scratch.
      setPending(null);
      graceAtRef.current = 0;
      micRef.current?.stop(); // kills any window mic too
      apply("click"); // thinking → listening
      if (stateRef.current === "listening") startMic();
      return;
    }
    if (stateRef.current === "listening" && ev === "click") {
      micRef.current?.finish(); // manual completion (optional — "do it" works too)
      return;
    }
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
        // A new user line means a new turn: stop any reply still talking.
        if (fresh.some((m) => m.from === "You")) cancelSay();
        // ✗ lines are already visible in the conversation — never speak them.
        const replies = fresh.filter(
          (m) => m.from !== "You" && !m.text.startsWith("▸") && !m.text.startsWith("✗"),
        );
        if (replies.length > 0) {
          apply("reply");
          const after = () => {
            const t = lastTasksRef.current;
            apply(t && (t.pending > 0 || t.running) ? "executing" : "spoken");
          };
          if (orbVoiceRef.current) sayAll(replies.map((m) => m.text), after);
          else after(); // voice off: the words are already on screen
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

  // Enter sends the pending transcript, Esc drops it — no clicking required.
  useEffect(() => {
    if (pending === null) return undefined;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Enter") {
        e.preventDefault();
        void sendNow(pendingRef.current || "");
      } else if (e.key === "Escape") {
        e.preventDefault();
        setPending(null);
        closeConfirm();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [pending]); // eslint-disable-line react-hooks/exhaustive-deps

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
        if (stateRef.current === "listening") apply("click"); // cancel the utterance
        else killConfirmMic(); // don't leave the window mic running behind a menu
        setMenu(true);
      }}
    >
      <Orb state={state} />
      <div className={`orb-label state-${state}`}>{LABEL[state]}</div>
      {state === "listening" && caption && <div className="orb-caption">{caption}</div>}
      {pending !== null && (
        <div className="orb-confirm" onPointerDown={(e) => e.stopPropagation()}>
          <div className="orb-confirm-text">
            {caption ? `${pending} ${caption}` : pending}
          </div>
          <div className="orb-confirm-row">
            <button type="button" onClick={() => void sendNow(pendingRef.current || "")}>
              send ⏎
            </button>
            <button
              type="button"
              onClick={() => {
                setPending(null);
                closeConfirm();
              }}
            >
              discard esc
            </button>
          </div>
        </div>
      )}
      {menu && (
        <div className="orb-menu" onPointerDown={(e) => e.stopPropagation()}>
          <button
            type="button"
            onClick={() => {
              setMenu(false);
              setOrbVoice(!orbVoice);
            }}
          >
            voice: {orbVoice ? "on" : "off"}
          </button>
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
