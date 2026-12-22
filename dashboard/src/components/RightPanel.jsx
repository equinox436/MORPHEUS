import { useEffect, useRef, useState } from "react";
import SectionTitle from "./SectionTitle.jsx";
import { events, reminders } from "../data/mock.js";

export default function RightPanel({ messages }) {
  const listRef = useRef(null);
  const [items, setItems] = useState(reminders);

  useEffect(() => {
    const el = listRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages]);

  const toggle = (id) =>
    setItems((prev) =>
      prev.map((r) => (r.id === id ? { ...r, done: !r.done } : r)),
    );

  return (
    <div className="flex min-h-0 flex-col gap-3">
      <section className="panel flex min-h-0 flex-1 flex-col p-4">
        <SectionTitle>Conversation</SectionTitle>
        <div ref={listRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.map((m, i) => {
            const mine = m.from === "You";
            return (
              <div
                key={i}
                className={`max-w-[88%] ${mine ? "ml-auto" : ""}`}
              >
                <div
                  className={`mb-1 text-[10px] font-semibold tracking-[0.2em] ${
                    mine ? "text-right text-white/40" : "text-hud"
                  }`}
                >
                  {m.from}
                </div>
                <div
                  className={`px-3 py-2 text-sm leading-snug ${
                    mine
                      ? "rounded-lg bg-white/8 text-white/70"
                      : "rounded-lg border-l-2 border-hud bg-hud/8 text-white/85"
                  }`}
                >
                  {m.text}
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section className="panel p-4">
        <SectionTitle>Today's Events</SectionTitle>
        <ul className="space-y-2.5">
          {events.map((e) => (
            <li key={e.time} className="flex items-center gap-3 text-sm">
              <span
                className="h-2 w-2 shrink-0 rounded-full"
                style={{ background: e.color, boxShadow: `0 0 8px ${e.color}` }}
              />
              <span className="font-display w-12 text-xs text-white/60">
                {e.time}
              </span>
              <span className="text-white/85">{e.title}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="panel p-4">
        <SectionTitle>Reminders</SectionTitle>
        <ul className="space-y-2.5">
          {items.map((r) => (
            <li key={r.id}>
              <button
                type="button"
                onClick={() => toggle(r.id)}
                className="flex w-full items-center gap-3 text-left text-sm"
              >
                <span
                  className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] ${
                    r.done
                      ? "border-hud bg-hud/20 text-hud"
                      : "border-white/30 text-transparent"
                  }`}
                >
                  ✓
                </span>
                <span
                  className={
                    r.done ? "text-white/40 line-through" : "text-white/85"
                  }
                >
                  {r.text}
                </span>
              </button>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
