// The orb's six states and the events that move between them. Pure table —
// side effects (mic, TTS, fetches) live in App.
//
//   idle → click/shortcut → listening → transcript → thinking
//   thinking → executing (queue busy) → reply → speaking → spoken/settle → idle
//   any fetch failure → error (click → idle, shortcut → listening)

export type OrbState =
  | "idle"
  | "listening"
  | "thinking"
  | "speaking"
  | "executing"
  | "error";

export type OrbEvent =
  | "click" // orb pressed
  | "shortcut" // Ctrl+Shift+Space
  | "transcript" // utterance captured, being transcribed
  | "executing" // sidecar queue busy
  | "reply" // fresh MORPHEUS message arrived
  | "spoken" // TTS finished, turn over
  | "settle" // turn over without speech (or nothing pending)
  | "fail"; // a fetch failed

const TABLE: Record<OrbState, Partial<Record<OrbEvent, OrbState>>> = {
  idle: { click: "listening", shortcut: "listening", executing: "executing", reply: "speaking" },
  listening: { transcript: "thinking", click: "idle", reply: "speaking", fail: "error" },
  thinking: {
    executing: "executing",
    reply: "speaking",
    settle: "idle",
    click: "listening",
    fail: "error",
  },
  executing: { reply: "speaking", settle: "idle", click: "listening", fail: "error" },
  speaking: {
    click: "listening", // click interrupts the reply and re-listens
    spoken: "idle",
    executing: "executing",
    settle: "idle",
    fail: "error",
  },
  error: { click: "idle", shortcut: "listening" },
};

export function transition(state: OrbState, event: OrbEvent): OrbState {
  return TABLE[state][event] ?? state;
}
