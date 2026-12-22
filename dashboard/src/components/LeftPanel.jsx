import SectionTitle from "./SectionTitle.jsx";
import { systemStats, aiConfig } from "../data/mock.js";

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good Morning";
  if (h < 18) return "Good Afternoon";
  return "Good Evening";
}

export default function LeftPanel() {
  return (
    <div className="flex min-h-0 flex-col gap-2.5 overflow-y-auto pr-1">
      <section className="panel p-3.5">
        <p className="text-xl font-medium">{greeting()}, Sir</p>
        <p className="mt-1 text-sm text-white/50 [@media(max-height:760px)]:hidden">
          How can I help you today?
        </p>
      </section>

      <section className="panel p-3.5">
        <SectionTitle>System Status</SectionTitle>
        <div className="space-y-2">
          <div className="grid grid-cols-1 gap-x-4 gap-y-2 [@media(max-height:760px)]:grid-cols-2">
            {systemStats.map((s) => (
              <div key={s.label}>
                <div className="mb-0.5 flex justify-between text-[13px]">
                  <span className="text-white/70">{s.label}</span>
                  <span className="font-display text-xs text-hud">
                    {s.value}%
                  </span>
                </div>
                <div className="h-1 overflow-hidden rounded-full bg-white/10">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-hud to-emerald-300"
                    style={{ width: `${s.value}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
          <div className="space-y-1 border-t border-white/10 pt-2 text-[13px]">
            <div className="flex justify-between">
              <span className="text-white/50">Network</span>
              <span className="text-emerald-400">Connected</span>
            </div>
            <div className="flex justify-between">
              <span className="text-white/50">Temperature</span>
              <span>38°C</span>
            </div>
          </div>
        </div>
      </section>

      <section className="panel p-3.5">
        <SectionTitle>AI Configuration</SectionTitle>
        <dl className="space-y-1.5 text-[13px]">
          {aiConfig.map((r) => (
            <div key={r.label} className="flex justify-between gap-3">
              <dt className="text-white/50">{r.label}</dt>
              <dd className="text-right text-white/90">{r.value}</dd>
            </div>
          ))}
        </dl>
      </section>
    </div>
  );
}
