// Saved workflows, and the offer worth saving one from.
//
// A workflow replays through the brain's own session (dashboard.py), so the
// brain has to be there: `morpheus serve` running with the MORPHEUS app
// connected to it. When it is not, Run is disabled with the reason the brain
// itself would give rather than failing on the click. The "you've done this
// N times" card is the pattern observer's offer (tasks/patterns.py) — saved
// here through the same Routine.read a registration goes through, so nothing
// is stored the brain could not replay.

import { useEffect, useState } from "react";
import SectionTitle from "./SectionTitle.jsx";

export default function Workflows({ data, error, onRun, onSave, onDismiss }) {
  const routines = data?.routines ?? [];
  const problems = data?.problems ?? [];
  const brain = data?.brain ?? { connected: false, reason: "the sidecar is not answering" };
  const offer = data?.offer ?? null;
  const ready = brain.connected === true;
  const [name, setName] = useState("");

  // The offer carries the words the user used for the task — the obvious
  // name. Keyed on the text, not the object: the poll hands in a fresh
  // object every cadence, which would wipe a name being typed.
  const offerText = offer?.routine?.request ?? "";
  useEffect(() => {
    setName(offerText);
  }, [offerText]);

  return (
    <section className="panel p-3.5">
      <SectionTitle
        action={
          <span
            className={`text-[9px] tracking-wider uppercase ${
              ready ? "text-emerald-400" : "text-amber-400"
            }`}
            title={ready ? "the brain is reachable" : brain.reason}
          >
            {ready ? "brain ready" : "brain offline"}
          </span>
        }
      >
        Workflows
      </SectionTitle>

      {!ready && (
        <p className="mb-2 text-xs leading-relaxed text-amber-400/90">{brain.reason}</p>
      )}

      {offer && (
        <div className="mb-2.5 rounded-md border border-hud/40 bg-hud/5 p-2.5">
          <p className="text-xs leading-relaxed text-white/75">
            You've asked for this {offer.count} times — save it as a workflow?
          </p>
          <input
            aria-label="Workflow name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={80}
            placeholder="workflow name"
            className="mt-2 w-full rounded border border-white/15 bg-black/60 px-2 py-1 text-xs text-white/90 outline-none focus:border-hud"
            style={{ colorScheme: "dark" }}
          />
          <div className="mt-2 flex gap-2">
            <button
              type="button"
              onClick={() => onSave(name, offer.routine)}
              disabled={!name.trim()}
              className="cursor-pointer rounded-md border border-hud/70 bg-[#00e5ff1f] px-3 py-1.5 text-[10px] font-semibold tracking-wider text-hud uppercase transition-colors hover:bg-[#00e5ff3d] disabled:cursor-not-allowed disabled:border-white/15 disabled:bg-transparent disabled:text-white/30"
            >
              Save
            </button>
            <button
              type="button"
              onClick={onDismiss}
              className="cursor-pointer rounded-md border border-white/25 px-3 py-1.5 text-[10px] font-semibold tracking-wider text-white/60 uppercase transition-colors hover:border-white/50 hover:text-white"
            >
              Not now
            </button>
          </div>
        </div>
      )}

      {routines.length === 0 ? (
        <p className="text-xs leading-relaxed text-white/40">
          None saved yet. The same sequence a few times over and MORPHEUS offers
          to make it one — then{" "}
          <span className="text-white/70">run &lt;name&gt;</span> in the bar runs it
          again.
        </p>
      ) : (
        <ul className="space-y-1.5">
          {routines.map((r) => (
            <li key={r.name} className="group flex items-center gap-2">
              <span className="min-w-0 flex-1 truncate text-sm text-white/85" title={r.request}>
                {r.name}
              </span>
              <span className="shrink-0 text-[9px] tracking-wider text-white/30">
                {r.steps} {r.steps === 1 ? "step" : "steps"}
              </span>
              <button
                type="button"
                onClick={() => onRun(r.name)}
                disabled={!ready}
                aria-label={`Run ${r.name}`}
                title={ready ? `Run ${r.name}` : brain.reason}
                className="shrink-0 cursor-pointer text-xs text-white/30 transition-colors hover:text-hud disabled:cursor-not-allowed disabled:text-white/20"
              >
                ▶
              </button>
            </li>
          ))}
        </ul>
      )}

      {problems.map((p, i) => (
        <p key={`${i}-${p}`} className="mt-1.5 text-[11px] leading-snug text-amber-400/90">
          {p}
        </p>
      ))}
      {error && <p className="mt-2 text-xs leading-snug text-red-400">{error}</p>}
    </section>
  );
}
