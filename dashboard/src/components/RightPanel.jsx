import { useEffect, useRef } from "react";
import SectionTitle from "./SectionTitle.jsx";
import { events } from "../data/mock.js";

function TaskRow({ task, running, onStatus, onRun, onDelete }) {
  const done = task.status === "done";
  return (
    <li className="group flex items-center gap-3 text-sm">
      <button
        type="button"
        onClick={() => onStatus(task.id, done ? "queued" : "done")}
        aria-label={done ? "Mark as left" : "Mark as done"}
        className={`flex h-4 w-4 shrink-0 items-center justify-center rounded border text-[10px] transition-colors ${
          done
            ? "border-hud bg-hud/20 text-hud"
            : "border-white/30 text-transparent hover:border-hud/60"
        }`}
      >
        ✓
      </button>
      <span
        className={`min-w-0 flex-1 truncate ${
          done ? "text-white/40 line-through" : "text-white/85"
        }`}
        title={task.title}
      >
        {task.title}
      </span>
      <span className="flex shrink-0 items-center gap-2">
        {running && (
          <span className="animate-pulse text-[9px] tracking-widest text-hud">
            RUNNING
          </span>
        )}
        {!running && !done && (
          <button
            type="button"
            onClick={() => onRun(task.id)}
            aria-label="Run now"
            className="text-[10px] text-white/30 opacity-0 transition-opacity group-hover:opacity-100 hover:text-hud"
          >
            ▶
          </button>
        )}
        <button
          type="button"
          onClick={() => onDelete(task.id)}
          aria-label="Delete task"
          className="text-xs text-white/30 opacity-0 transition-opacity group-hover:opacity-100 hover:text-white"
        >
          ×
        </button>
      </span>
    </li>
  );
}

export default function RightPanel({
  messages,
  tasks,
  runningId,
  onStatus,
  onRun,
  onDelete,
  onClear,
  voiceOn,
  onToggleVoice,
}) {
  const listRef = useRef(null);

  useEffect(() => {
    const el = listRef.current;
    if (!el) return;
    // Follow new lines only while the reader is at the bottom. The poll hands
    // in a fresh array every cadence, so this effect fires even when nothing
    // changed — snapping unconditionally made the list yank back down and
    // made scrolling up impossible.
    const nearBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
    if (nearBottom) el.scrollTop = el.scrollHeight;
  }, [messages]);

  const pending = tasks.filter((t) => t.status !== "done");
  const done = tasks.filter((t) => t.status === "done");
  const ordered = [
    ...pending.filter((t) => t.id === runningId),
    ...pending.filter((t) => t.id !== runningId),
    ...done,
  ];
  const hasQueued = tasks.some((t) => t.status === "queued");

  return (
    <div className="flex min-h-0 flex-col gap-3">
      <section className="panel flex min-h-0 flex-1 flex-col p-4">
        <SectionTitle
          action={
            <button
              type="button"
              onClick={onToggleVoice}
              aria-label={voiceOn ? "Voice replies on" : "Voice replies off"}
              aria-pressed={voiceOn}
              className="text-[9px] tracking-wider text-white/35 uppercase transition-colors hover:text-hud"
            >
              {voiceOn ? "voice on" : "voice off"}
            </button>
          }
        >
          Conversation
        </SectionTitle>
        <div ref={listRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto pr-1">
          {messages.length === 0 && (
            <p className="text-sm text-white/40">
              Send or speak a command below — the exchange appears here.
            </p>
          )}
          {messages.map((m, i) => {
            const mine = m.from === "You";
            return (
              <div key={i} className={`max-w-[88%] ${mine ? "ml-auto" : ""}`}>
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
        <SectionTitle
          action={
            <span className="flex shrink-0 gap-2">
              {hasQueued && (
                <button
                  type="button"
                  onClick={() => onClear("queued")}
                  className="text-[9px] tracking-wider text-white/35 uppercase transition-colors hover:text-hud"
                >
                  clear queued
                </button>
              )}
              {done.length > 0 && (
                <button
                  type="button"
                  onClick={() => onClear("done")}
                  className="text-[9px] tracking-wider text-white/35 uppercase transition-colors hover:text-hud"
                >
                  clear done
                </button>
              )}
            </span>
          }
        >
          Reminders
        </SectionTitle>
        {ordered.length === 0 ? (
          <p className="text-sm text-white/40">
            No tasks yet — plan one on the bottom right.
          </p>
        ) : (
          <ul className="max-h-[184px] space-y-2.5 overflow-y-auto pr-1">
            {ordered.map((t) => (
              <TaskRow
                key={t.id}
                task={t}
                running={t.id === runningId}
                onStatus={onStatus}
                onRun={onRun}
                onDelete={onDelete}
              />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
