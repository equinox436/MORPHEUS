// Verbal confirmation for voice commands: an utterance may end with a spoken
// "do it" (or one of its siblings) to fire immediately — the phrase is
// stripped and only the command travels. A bare phrase ("do it" on its own)
// confirms whatever text is already on screen. Whole-utterance matching only
// for the bare case, so "undo it" or "how do I do it" stay ordinary text.

const PHRASE =
  "(?:please\\s+)?(?:do\\s+it|go\\s+ahead|send\\s*(?:it|that)?|submit|confirm|" +
  "yes(?:\\s+please)?|that'?s\\s+(?:it|good)|looks?\\s+good)";

const TRAILING = new RegExp(`^(.*?)(?:,\\s*|\\s+)${PHRASE}(?:\\s+morpheus)?[.!?]*$`, "i");
const BARE = new RegExp(`^${PHRASE}(?:\\s+morpheus)?[.!?]*$`, "i");

/** Split an utterance into { body, confirm }: confirm=true means the phrase
 *  was present; body is the command left after stripping it. */
export function splitConfirm(said) {
  const text = String(said || "").trim();
  if (BARE.test(text)) return { body: "", confirm: true };
  const m = TRAILING.exec(text);
  if (!m) return { body: text, confirm: false };
  const body = m[1]
    .replace(/[,;:]+$/, "")
    .replace(/^morpheus(?:[,\s]+|$)/i, "")
    .trim();
  // "type do it" would strip to a dangling command verb — not a confirmation.
  if (/^(?:type|press|click|say|write|scroll|hold)$/i.test(body)) {
    return { body: text, confirm: false };
  }
  // "how do I do it" ends in the phrase too, but it is a question.
  if (/^(?:how|what|why|when|where|who|which|whose|do|does|did|is|are|was|were|am|has|have|had)\b/i.test(body)) {
    return { body: text, confirm: false };
  }
  return { body, confirm: true };
}
