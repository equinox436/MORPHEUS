// Voice replies for the conversation panel (Web Speech API, no network).
//
// `pickVoice` leans towards a deep male English voice for the assistant's
// cadence; every preference falls back to the default en voice so a machine
// with only system voices still speaks.

const PREFERRED = [
  /google uk english male/i,
  /\bmale\b/i,
  /\bdaniel\b/i,
  /\bdavid\b/i,
  /\bmark\b/i,
  /\bryan\b/i,
  /\bgeorge\b/i,
  /\balex\b/i,
];

export function pickVoice(voices) {
  const list = Array.isArray(voices) ? voices : [];
  const en = list.filter((v) => v && /^en(-|_|$)/i.test(v.lang || ""));
  if (en.length === 0) return null;
  for (const p of PREFERRED) {
    const hit = en.find((v) => p.test(v.name || ""));
    if (hit) return hit;
  }
  return en.find((v) => /^en-US/i.test(v.lang || "")) || en[0];
}

/** Strip HUD glyphs speech would read out loud ("✓ done" → "done"). */
export function cleanSpeech(text) {
  return String(text || "").replace(/^[▸✓⚠✗]\s*/, "").trim();
}
