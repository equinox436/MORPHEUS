import { useState } from "react";
import SectionTitle from "./SectionTitle.jsx";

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

function Chip({ label, value, accent = false }) {
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className="text-[10px] tracking-[0.2em] text-white/40 uppercase">
        {label}
      </span>
      <span
        className={`font-display text-xs ${accent ? "text-hud" : "text-white/85"}`}
      >
        {value}
      </span>
    </div>
  );
}

export default function BottomBar({ onSend }) {
  const [text, setText] = useState("");

  const submit = (e) => {
    e.preventDefault();
    const t = text.trim();
    if (!t) return;
    onSend(t);
    setText("");
  };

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
        onSubmit={submit}
        className="flex items-center gap-3 rounded-full border border-white/12 bg-white/5 px-4 py-2"
      >
        <svg
          viewBox="0 0 24 24"
          className="h-4 w-4 shrink-0 text-hud"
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
        <input
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Type your command…"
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

      <div className="panel flex items-center justify-around px-4 py-3">
        <Chip label="Battery" value="87%" />
        <Chip label="Temp" value="45°C" />
        <Chip label="Network" value="Active" accent />
      </div>
    </footer>
  );
}
