import { useEffect, useRef, useState } from "react";
import SectionTitle from "./SectionTitle.jsx";
import { createTranscriber } from "../voice/transcriber.js";
import { splitConfirm } from "../voice/confirm.js";

// A speaker's own reply comes back through the microphone, so a transcript
// that is mostly what was just said is the room rather than the user. That
// must not count as an interruption, or MORPHEUS would cut itself off
// mid-sentence every time it spoke with the mic open.
function isOwnEcho(heard, spoken) {
  const words = (s) => new Set(String(s || "").toLowerCase().split(/[^a-z0-9']+/).filter(Boolean));
  const said = words(heard);
  const playing = words(spoken);
  if (!said.size || !playing.size) return false;
  return [...said].filter((w) => playing.has(w)).length / said.size >= 0.75;
}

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
  speakingTextRef,
}) {
  const [text, setText] = useState("");
  const [taskText, setTaskText] = useState("");
  const [listening, setListening] = useState(false);
  const [confirming, setConfirming] = useState(false); // review window open
  const recRef = useRef(null);
  const transRef = useRef(null);
  const inputRef = useRef(null);
  const textRef = useRef("");
  const lastHeardRef = useRef(0);
  const manualRef = useRef(false); // the user closed the mic by hand
  const discardRef = useRef(false); // Esc: throw the utterance away
  const sessionDeadRef = useRef(false); // no more sessions this round
  const graceAtRef = useRef(0); // 0 = not reviewing yet
  const editedRef = useRef(false); // the user took the box over
  const graceTimerRef = useRef(0); // review-window countdown → auto-send
  const lastMergedRef = useRef(""); // last transcript actually heard

  // Chrome closes an utterance after its own short pause; a pause this long
  // on top of that lands at ~2.5–3 s of silence, so a thinking gap mid-
  // sentence no longer cuts the speaker off.
  const PAUSE_MS = 1800;
  // The confirmation step: after a pause the words sit visible for review —
  // say "do it", press Enter, or let the window close and they fire.
  const GRACE_MS = 3500;

  const updateText = (v) => {
    textRef.current = v;
    setText(v);
  };

  const killSession = () => {
    sessionDeadRef.current = true;
    try {
      recRef.current?.stop();
    } catch {
      /* already ended */
    }
  };

  const resetVoice = () => {
    killSession();
    window.clearTimeout(graceTimerRef.current);
    graceTimerRef.current = 0;
    graceAtRef.current = 0;
    manualRef.current = false;
    discardRef.current = false;
    editedRef.current = false;
    setListening(false);
    setConfirming(false);
  };

  const sendText = (t) => {
    killSession();
    if (!t) {
      resetVoice();
      return;
    }
    if (!apiUp) {
      // No sidecar yet: keep the words on screen, wait for a manual Send.
      setListening(false);
      setConfirming(true);
      return;
    }
    onSend(t);
    updateText("");
    resetVoice();
  };

  const finishSpeaking = (discard = false) => {
    manualRef.current = true;
    discardRef.current = discard;
    try {
      recRef.current?.stop();
    } catch {
      /* already ended — onend decides */
    }
  };

  const sendCommand = (e) => {
    e.preventDefault();
    if (confirming) {
      sendText(textRef.current.trim()); // Enter during review sends right away
      return;
    }
    if (listening) {
      finishSpeaking(); // Enter while speaking = finish speaking
      return;
    }
    const t = text.trim();
    if (!t) return;
    onSend(t);
    updateText("");
  };

  const onBarKeyDown = (e) => {
    if (e.key !== "Escape") return;
    if (listening) {
      e.preventDefault();
      finishSpeaking(true); // cancel: drop what was heard
    } else if (confirming) {
      e.preventDefault();
      updateText("");
      setConfirming(false);
      graceAtRef.current = 0;
      editedRef.current = false;
    }
  };

  const addTask = async (e) => {
    e.preventDefault();
    const t = taskText.trim();
    if (!t) return;
    const ok = await onAddTask(t);
    if (ok) setTaskText("");
  };

  // Voice lives on the command bar only: one click opens the mic and the
  // words stream into the box as they are heard. Say "do it" to fire the
  // command, click the mic or press Enter to finish early (optional), or
  // just pause — the transcript gets a short review window and then goes
  // on its own. The Task Planning card is typing-only.
  const toggleMic = () => {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) return;
    if (listening) {
      finishSpeaking(); // click = finish speaking now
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
    sessionDeadRef.current = false;
    window.clearTimeout(graceTimerRef.current);
    graceTimerRef.current = 0;
    graceAtRef.current = 0;
    manualRef.current = false;
    discardRef.current = false;
    editedRef.current = false;
    setConfirming(false);
    lastHeardRef.current = Date.now();
    lastMergedRef.current = "";

    const closeGrace = (said) => {
      // The review window is over: fire it unless the user typed over it.
      // Focus alone is not a takeover — clicking the box to read it still
      // auto-sends; typing sets `editedRef` and keeps the words manual.
      if (editedRef.current) {
        sessionDeadRef.current = true; // manual from here: Enter sends, Esc drops
        setListening(false);
        return;
      }
      sendText(said);
    };

    // The window closes on a real timer: Chrome's next `onend` can lag
    // seconds or never come, which left the transcript waiting for a Send
    // click. Words heard during the window re-arm it, so a late "do it"
    // is never cut off by the countdown.
    const armGrace = () => {
      window.clearTimeout(graceTimerRef.current);
      graceTimerRef.current = window.setTimeout(() => {
        graceTimerRef.current = 0;
        finalize();
      }, GRACE_MS);
    };

    const finalize = () => {
      if (sessionDeadRef.current) return;
      const said = (transRef.current?.text() || "").trim();
      if (discardRef.current) {
        updateText("");
        resetVoice();
        return;
      }
      if (!said) {
        resetVoice();
        return;
      }
      const { body, confirm } = splitConfirm(said);
      if (confirm) {
        // Verbal confirmation: "…do it" fires now — the phrase never travels.
        sendText(body || textRef.current.trim());
        return;
      }
      updateText(said);
      if (graceAtRef.current > 0) {
        closeGrace(said); // the window ran out (or the user closed the mic)
        return;
      }
      if (manualRef.current) {
        sendText(said); // manual finish: fire right away, like a Send click
        return;
      }
      // First pause: the confirmation step opens — the words stay visible
      // and the mic keeps listening for a spoken "do it". Silence closes
      // the window on the timer and the transcript fires by itself.
      setConfirming(true);
      graceAtRef.current = Date.now() + GRACE_MS;
      armGrace();
      try {
        rec.start();
      } catch {
        closeGrace(said);
      }
    };

    rec.onresult = (ev) => {
      const merged = heard.feed(ev.results, ev.resultIndex);
      // Chrome re-fires the result list unchanged — internal restarts and
      // the empty final after silence carry no new words. Only speech may
      // move the review deadline: duplicate deliveries kept re-arming the
      // countdown, so the window never closed and the box sat unsent.
      if (!merged || merged === lastMergedRef.current) return;
      lastMergedRef.current = merged;
      lastHeardRef.current = Date.now();
      // Barge-in: real words cut the speaker off at once. Only the speaker
      // stops — the transcript runs on untouched, so what was said stays
      // readable and sendable. The mic hears the reply out loud as well, so
      // words that are mostly that reply are the room, not a user, and must
      // not make MORPHEUS interrupt itself mid-sentence.
      const syn = window.speechSynthesis;
      if (syn?.speaking && !isOwnEcho(merged, speakingTextRef?.current)) syn.cancel();
      updateText(merged);
      if (graceAtRef.current > 0 && !sessionDeadRef.current) {
        // Still talking while reviewing: the window follows the words.
        graceAtRef.current = Date.now() + GRACE_MS;
        armGrace();
      }
    };
    rec.onend = () => {
      if (sessionDeadRef.current) return;
      const now = Date.now();
      if (
        !manualRef.current &&
        (now - lastHeardRef.current < PAUSE_MS || now < graceAtRef.current)
      ) {
        // A pause mid-speech, or the review window is still open: keep going.
        try {
          rec.start();
        } catch {
          setTimeout(() => {
            if (sessionDeadRef.current) return;
            if (manualRef.current) {
              finalize();
              return;
            }
            try {
              rec.start();
            } catch {
              finalize();
            }
          }, 350);
        }
        return;
      }
      finalize();
    };
    rec.onerror = (ev) => {
      const err = ev && ev.error;
      if (err === "not-allowed" || err === "service-not-allowed" || err === "audio-capture") {
        manualRef.current = true; // the mic is unusable: end the round
      }
      // "no-speech"/"aborted" fall through to onend, which decides.
    };
    recRef.current = rec;
    try {
      rec.start();
      setListening(true);
    } catch {
      setListening(false);
    }
  };

  // Enter/Esc work even when the box is not focused: Enter sends during the
  // review window (or finishes speaking), Esc drops whatever is pending.
  useEffect(() => {
    if (!listening && !confirming) return undefined;
    const onKey = (e) => {
      const tag = e.target && e.target.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA") return; // the box handles its own keys
      if (e.key === "Enter") {
        e.preventDefault();
        if (confirming) sendText(textRef.current.trim());
        else finishSpeaking();
      } else if (e.key === "Escape") {
        e.preventDefault();
        if (listening) finishSpeaking(true);
        else {
          updateText("");
          setConfirming(false);
          graceAtRef.current = 0;
          editedRef.current = false;
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [listening, confirming, apiUp]); // eslint-disable-line react-hooks/exhaustive-deps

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
          aria-label={listening ? "Finish speaking" : "Speak a command"}
          title={
            listening
              ? "Finish speaking — or just say “do it” (Enter also works)"
              : "Speak a command"
          }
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
            {listening ? (
              <rect x="7" y="7" width="10" height="10" rx="2" />
            ) : (
              <>
                <rect x="9" y="3" width="6" height="11" rx="3" />
                <path d="M5 11a7 7 0 0 0 14 0" />
                <path d="M12 18v3" />
              </>
            )}
          </svg>
        </button>
        <input
          ref={inputRef}
          value={text}
          onChange={(e) => {
            updateText(e.target.value);
            if (confirming) editedRef.current = true; // the user took over: no auto-send
          }}
          onKeyDown={onBarKeyDown}
          placeholder={
            confirming
              ? "Transcribed — say “do it” to send · Enter sends · Esc discards"
              : listening
                ? "Listening… say “do it” when done · click mic or Enter to finish"
                : "Type your command…"
          }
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
