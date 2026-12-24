// Speech replies for the orb — the dashboard's own voice rules reused from
// dashboard/src/voice/speak.js (deep male English voice via pickVoice, HUD
// glyphs stripped by cleanSpeech), driven through the Web Speech API with no
// network. The caller skips "▸" machine lines before handing text over.
// @ts-ignore — plain-JS module shared with the dashboard bundle
import { cleanSpeech, pickVoice } from "../../../dashboard/src/voice/speak.js";

let voices: SpeechSynthesisVoice[] = [];
let gen = 0; // a later say/cancel supersedes pending onEnd callbacks

export function initVoices(): void {
  const syn = window.speechSynthesis;
  if (!syn) return;
  const load = () => {
    voices = syn.getVoices() || [];
  };
  load();
  syn.addEventListener?.("voiceschanged", load);
}

/** Speak the replies in order; onEnd fires after the last one (immediately
 * when there is nothing to say). */
export function sayAll(texts: string[], onEnd: () => void): void {
  const syn = window.speechSynthesis;
  const clean = texts
    .map((t) => String((cleanSpeech as (t: string) => unknown)(t)))
    .filter(Boolean);
  if (!syn || clean.length === 0) {
    onEnd();
    return;
  }
  const my = ++gen;
  clean.forEach((text, i) => {
    const utter = new SpeechSynthesisUtterance(text);
    const voice = pickVoice(voices);
    if (voice) {
      utter.voice = voice;
      utter.lang = voice.lang;
    }
    utter.pitch = 0.8; // deeper cadence for the assistant
    if (i === clean.length - 1) {
      utter.onend = () => {
        if (my === gen) onEnd();
      };
      utter.onerror = () => {
        if (my === gen) onEnd();
      };
    }
    syn.speak(utter);
  });
}

/** Interrupt whatever is speaking (click during a reply). */
export function cancelSay(): void {
  gen += 1;
  window.speechSynthesis?.cancel();
}
