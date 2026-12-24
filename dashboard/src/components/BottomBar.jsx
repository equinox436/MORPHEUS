import { useRef, useState } from "react";
import SectionTitle from "./SectionTitle.jsx";
import { createTranscriber } from "../voice/transcriber.js";

function HandSkeleton() {
  return (
    <svg
      viewBox="0 0 160 120"
      className="h-14 w-20 xl:h-16 xl:w-28"
      style={{ filter: "drop-shadow(0 0 5px rgba(0,229,255,0.6))" }}
      aria-hidden
    >
      <g
        stroke="#00e5ff"
        strokeWidth="2"
        fill="none"
        strokeLinecap="round"
        strokeLinejoin="round"
        opacity="0.9"
      >
        <polyline points="80,108 66,96 54,86 46,76" />
        <polyline points="72,78 68,58 66,42" />
        <polyline points="80,74 80,52 80,34" />
        <polyline points="88,77 92,56 95,40" />
        <polyline points="96,86 104,70 109,57" />
        <polyline points="66,96 72,78 80,74 88,77 96,86" />
        <polyline points="66,96 80,108 96,86" />
      </g>
      <g fill="#00e5ff">
        {[
          [80, 108],
          [66, 96],
          [54, 86],
          [46, 76],
          [72, 78],
          [68, 58],
          [66, 42],
          [80, 74],
          [80, 52],
          [80, 34],
          [88, 77],
          [92, 56],
          [95, 40],
          [96, 86],
          [104, 70],
          [109, 57],
        ].map(([cx, cy]) => (
          <circle key={`${cx}-${cy}`} cx={cx} cy={cy} r="2.5" />
        ))}
      </g>
    </svg>
  );
}

export default function BottomBar({
  onSend,
  onAddTask,
  tasks,
  runningId,
  taskError,
  apiUp,
}) {
  const [text, setText] = useState("");
  const [taskText, setTaskText] = useState("");
  const [listening, setListening] = useState(false);
  const recRef = useRef(null);
  const transRef = useRef(null);

  const sendCommand = (e) => {
    e.preventDefault();
    const t = text.trim();
    if (!t) return;
    onSend(t);
    setText("");
  };

  const addTask = async (e) => {
    e.preventDefault();
    const t = taskText.trim();
    if (!t) return;
    const ok = await onAddTask(t);
    if (ok) setTaskText("");
  };

  // Voice lives on the command bar only: one click is one turn — speak, and
  // the transcript is sent on its own when Chrome closes the utterance.
  // The Task Planning card is typing-only.
  const toggleMic = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return;
    if (listening) {
      recRef.current?.stop();
      return;
    }
    const rec = new SR();
    rec.lang = "en-US";
    rec.interimResults = true;
    rec.continuous = false;
    // Chrome may reset its live result list mid-session; rebuilding the box
    // from that list erased what had already been heard. The transcriber keeps
    // its own copy, so heard words only ever grow and empty events never wipe.
    const heard = createTranscriber();
    transRef.current = heard;
    rec.onresult = (ev) => {
      const merged = heard.feed(ev.results, ev.resultIndex);
      if (merged) setText(merged);
    };
    rec.onend = () => {
      setListening(false);
      const said = heard.text();
      if (!said) return;
      if (apiUp) {
        // Turn complete: queue it without a manual Send click.
        onSend(said);
        setText("");
      } else {
        // No sidecar: keep the words visible instead of losing them.
        setText(said);
      }
    };
    rec.onerror = () => setListening(false);
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      setListening(false);
    }
  };

  const running = tasks.find((t) => t.id === runningId);
  // Everything not done and not currently running still waits its turn —
  // the store's first task sits "active" before the runner picks it up.
  const waiting = tasks.filter((t) => t.status !== "done" && t.id !== runningId).length;

  return (
    <footer className="grid grid-cols-1 items-end gap-2 md:grid-cols-[240px_1fr_280px] md:gap-3 xl:grid-cols-[300px_1fr_360px]">
      <section className="panel p-2.5">
        <SectionTitle>Hand Recognition</SectionTitle>
        <div className="flex items-center gap-3">
          <div className="rounded-lg border border-white/10 bg-black/40 p-1">
            <HandSkeleton />
          </div>
          <div className="text-[9px] leading-relaxed tracking-[0.15em] text-white/40 uppercase xl:text-[10px]">
            Camera feed
            <br />
            Phase 3 · MediaPipe
          </div>
        </div>
      </section>

      <form
        onSubmit={sendCommand}
        className="flex items-center gap-3 rounded-full border border-white/12 bg-white/5 px-4 py-2"
      >
        <button
          type="button"
          onClick={toggleMic}
          aria-label="Speak a command"
          className={`flex shrink-0 transition-colors ${
            listening ? "animate-pulse text-hud" : "text-hud/80 hover:text-hud"
          }`}
        >
          <svg
            viewBox="0 0 24 24"
            className="h-4 w-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinecap="round"
            aria-hidden
          >
            <rect x="9" y="3" width="6" height="11" rx="3" />
            <path d="M5 11a7 7 0 0 0 14 0" />
            <path d="M12 18v3" />
          </svg>
        </button>
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={listening ? "Listening…" : "Type your command…"}
          className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-white/30"
        />
        <button
          type="submit"
          aria-label="Send"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-hud/15 text-hud transition-colors hover:bg-hud/30"
        >
          <svg
            viewBox="0 0 24 24"
            className="h-4 w-4"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.8"
            strokeLinejoin="round"
            aria-hidden
          >
            <path d="M22 2 11 13" />
            <path d="M22 2 15 22 11 13 2 9Z" />
          </svg>
        </button>
      </form>

      <section className="panel p-2.5">
        <SectionTitle>Task Planning</SectionTitle>
        <form onSubmit={addTask} className="flex items-center gap-2">
          <input
            value={taskText}
            onChange={(e) => setTaskText(e.target.value)}
            placeholder="Add a task…"
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-white/30"
          />
          <button
            type="submit"
            aria-label="Queue task"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-hud/15 text-hud transition-colors hover:bg-hud/30"
          >
            <svg
              viewBox="0 0 24 24"
              className="h-4 w-4"
              fill="none"
              stroke="currentColor"
              strokeWidth="2"
              strokeLinecap="round"
              aria-hidden
            >
              <path d="M12 5v14M5 12h14" />
            </svg>
          </button>
        </form>
        <div className="mt-1.5 flex items-center gap-1.5 overflow-hidden text-[10px] leading-tight">
          {!apiUp && (
            <span className="truncate text-white/35">
              API offline — run morpheus dashboard
            </span>
          )}
          {apiUp && running && (
            <>
              <span className="h-1.5 w-1.5 shrink-0 animate-pulse rounded-full bg-hud" />
              <span className="truncate text-hud">RUNNING · {running.title}</span>
            </>
          )}
          {apiUp && !running && taskError && (
            <span className="truncate text-amber-400">⚠ {taskError}</span>
          )}
          {apiUp && !running && !taskError && (
            <span className="truncate text-white/40">
              {waiting} waiting · type a task to queue one
            </span>
          )}
        </div>
      </section>
    </footer>
  );
}
