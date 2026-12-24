// Accumulates Web Speech results into one stable transcript.
//
// Chrome can replace or reset `ev.results` mid-session (internal recognition
// restarts, an empty final after silence). Rebuilding the string from the
// live list on every event therefore erased words that had already been
// heard — the box wiped itself. We keep our own copy: finals are appended
// once (from `resultIndex` on) and only ever grow, interim text is recomputed
// from the live list so a result that just became final is not counted twice.
// An event carrying nothing can never clear what we hold.

export function createTranscriber() {
  const finals = [];
  let interim = "";

  const text = () =>
    [...finals, interim]
      .map((s) => s.trim())
      .filter(Boolean)
      .join(" ");

  return {
    /** Feed one SpeechRecognitionResultEvent; returns the merged transcript. */
    feed(results, resultIndex = 0) {
      const from = Number.isFinite(resultIndex) && resultIndex > 0 ? resultIndex : 0;
      for (let i = from; i < results.length; i += 1) {
        const r = results[i];
        if (r && r.isFinal) finals.push(r[0] ? r[0].transcript || "" : "");
      }
      // The full session list is re-scanned every event: superseded interim
      // fragments drop out as soon as their result turns final.
      let live = "";
      for (let i = 0; i < results.length; i += 1) {
        const r = results[i];
        if (r && !r.isFinal) live += r[0] ? r[0].transcript || "" : "";
      }
      interim = live;
      return text();
    },
    text,
  };
}
