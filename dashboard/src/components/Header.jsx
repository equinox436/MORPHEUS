import { useEffect, useState } from "react";
import { weather } from "../data/mock.js";

export default function Header() {
  const [now, setNow] = useState(new Date());

  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);

  const time = now.toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
  const date = now.toLocaleDateString([], {
    weekday: "long",
    day: "numeric",
    month: "long",
    year: "numeric",
  });

  return (
    <header className="flex flex-wrap items-center justify-between gap-y-1 px-2">
      <div className="flex items-center gap-3">
        <svg viewBox="0 0 40 40" className="h-9 w-9">
          <polygon
            points="20,3 34.7,11.5 34.7,28.5 20,37 5.3,28.5 5.3,11.5"
            fill="none"
            stroke="#00e5ff"
            strokeWidth="1.5"
            opacity="0.9"
          />
          <polygon
            points="20,8 30.4,14 30.4,26 20,32 9.6,26 9.6,14"
            fill="rgba(0,229,255,0.08)"
            stroke="rgba(0,229,255,0.35)"
            strokeWidth="1"
          />
          <text
            x="20"
            y="25.5"
            textAnchor="middle"
            fill="#fff"
            fontSize="13"
            fontFamily="Orbitron, sans-serif"
            fontWeight="700"
          >
            M
          </text>
        </svg>
        <span className="font-display text-xl tracking-[0.35em] glow">
          MORPHEUS
        </span>
      </div>

      <div className="flex items-center gap-2.5">
        <span className="relative flex h-2.5 w-2.5">
          <span className="absolute h-full w-full animate-ping rounded-full bg-emerald-400 opacity-75" />
          <span className="relative h-2.5 w-2.5 rounded-full bg-emerald-400" />
        </span>
        <span className="text-xs font-semibold tracking-[0.3em] text-white/70">
          ONLINE
        </span>
      </div>

      <div className="flex items-center gap-5 text-sm text-white/80">
        <span className="font-display text-base">{time}</span>
        <span className="text-white/45">{date}</span>
        <span className="flex items-center gap-1.5">
          <span aria-hidden>{weather.icon}</span>
          <span>{weather.temp}°C</span>
          <span className="text-white/45">{weather.label}</span>
        </span>
      </div>
    </header>
  );
}
