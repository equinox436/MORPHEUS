// The gate's confirmation, surfaced.
//
// When the safety gate wants a human — a send, a delete, a payment, a
// credential — `terminal_confirm` would otherwise print its y/N to a terminal
// nobody is watching. The run is blocked in input() for as long as this bar
// is on screen, so answering here is exactly the answer the terminal would
// have read. Ignore it and the gate's own timeout refuses.

/** `[confirm] Delete report 12  (deletes a file). Run it? [y/N]` → what matters. */
function pretty(prompt) {
  return String(prompt || "")
    .replace(/^\[confirm\]\s*/, "")
    .replace(/\s*Run it\?\s*\[y\/N\]\s*$/, "")
    .trim();
}

export default function ConfirmBar({ prompt, onAnswer }) {
  const what = pretty(prompt);
  return (
    <div
      role="alertdialog"
      aria-label="Confirmation required"
      className="mx-4 mb-3 flex flex-wrap items-center gap-3 rounded-[14px] border border-[#00e5ff66] bg-[#00e5ff12] p-3"
    >
      <div className="min-w-0 flex-1">
        <div className="text-[9px] font-semibold tracking-[0.2em] text-hud uppercase">
          Approval required
        </div>
        <p className="mt-1 text-sm break-words text-white/85">{what || prompt}</p>
      </div>
      <div className="flex shrink-0 gap-2">
        <button
          type="button"
          onClick={() => onAnswer("y")}
          aria-label="Approve this action"
          className="cursor-pointer rounded-md border border-hud/70 bg-[#00e5ff1f] px-4 py-2 text-[11px] font-semibold tracking-wider text-hud uppercase transition-colors hover:bg-[#00e5ff3d]"
        >
          Approve
        </button>
        <button
          type="button"
          onClick={() => onAnswer("n")}
          aria-label="Reject this action"
          className="cursor-pointer rounded-md border border-white/25 px-4 py-2 text-[11px] font-semibold tracking-wider text-white/60 uppercase transition-colors hover:border-white/50 hover:text-white"
        >
          Reject
        </button>
      </div>
    </div>
  );
}
