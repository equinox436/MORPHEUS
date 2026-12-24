// The orb is a thin client of the existing sidecar — no second brain.
export const BASE = "http://127.0.0.1:8766";

export interface TasksState {
  tasks: unknown[];
  running: { id: number; title: string } | null;
  pending: number;
  error: string | null;
}

export interface ChatMessage {
  from: string;
  text: string;
}

/** JSON fetch against the sidecar; null = network/server failure (→ error state). */
export async function api<T>(path: string, init?: RequestInit): Promise<T | null> {
  try {
    const res = await fetch(BASE + path, init);
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  }
}
