import SectionTitle from "./SectionTitle.jsx";
import Workflows from "./Workflows.jsx";
import { systemStats, aiConfig } from "../data/mock.js";

function greeting() {
  const h = new Date().getHours();
  if (h < 12) return "Good Morning";
  if (h < 18) return "Good Afternoon";
  return "Good Evening";
}

export default function LeftPanel({
  stats,
  config,
  providerError,
  onChangeProvider,
  workflows,
  workflowError,
  onRunWorkflow,
  onSaveWorkflow,
  onDismissOffer,
}) {
  // Mock values render until the sidecar's /api/stats and /api/config land.
  const live = stats != null && stats.available !== false;
  const bars = live
    ? [
        { label: "CPU", value: Math.round(stats.cpu) },
        { label: "RAM", value: Math.round(stats.ram) },
        ...(stats.battery == null ? [] : [{ label: "Battery", value: Math.round(stats.battery) }]),
      ]
    : systemStats;
  const network = live
    ? `${stats.online ? "Connected" : "Disconnected"}${stats.net_mbps == null ? "" : ` · ↓${stats.net_mbps} Mbps`}`
    : "Connected";
  const temperature = live ? (stats.temp_c == null ? null : `${stats.temp_c}°C`) : "38°C";
  const rows = config?.rows ?? aiConfig;

  return (
    <div className="flex min-h-0 flex-col gap-2.5 overflow-y-auto pr-1">
      <section className="panel p-3.5">
        <p className="text-xl font-medium">{greeting()}, Sir</p>
        <p className="mt-1 text-sm text-white/50 [@media(max-height:760px)]:hidden">
          How can I help you today?
        </p>
      </section>

      <Workflows
        data={workflows}
        error={workflowError}
        onRun={onRunWorkflow}
        onSave={onSaveWorkflow}
        onDismiss={onDismissOffer}
      />

      <section className="panel p-3.5">
        <SectionTitle>System Status</SectionTitle>
        <div className="space-y-2">
          <div className="grid grid-cols-1 gap-x-4 gap-y-2 [@media(max-height:760px)]:grid-cols-2">
            {bars.map((s) => (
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
              <span
                className={
                  live && !stats.online ? "text-red-400" : "text-emerald-400"
                }
              >
                {network}
              </span>
            </div>
            {temperature != null && (
              <div className="flex justify-between">
                <span className="text-white/50">Temperature</span>
                <span>{temperature}</span>
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="panel p-3.5">
        <SectionTitle>AI Configuration</SectionTitle>
        <dl className="space-y-1.5 text-[13px]">
          {rows.map((r) =>
            r.label === "Provider" && config?.choices ? (
              <div key={r.label} className="space-y-1">
                <div className="flex items-center justify-between gap-3">
                  <dt className="text-white/50">{r.label}</dt>
                  <dd className="min-w-0 flex-1">
                    <select
                      aria-label="Provider"
                      className="w-full rounded border border-white/15 bg-black/60 px-1.5 py-0.5 text-xs text-white/90 outline-none focus:border-hud"
                      style={{ colorScheme: "dark" }}
                      value={r.value}
                      onChange={(e) => onChangeProvider?.(e.target.value)}
                    >
                      {config.choices.map((c) => (
                        <option key={c.value} value={c.value}>
                          {c.label}
                        </option>
                      ))}
                      {!config.choices.some((c) => c.value === r.value) && (
                        <option value={r.value}>{r.value}</option>
                      )}
                    </select>
                  </dd>
                </div>
                {config.key_env && (
                  <p className={config.key_ok ? "text-xs text-emerald-400" : "text-xs text-amber-400"}>
                    {config.key_ok
                      ? `${config.key_env} set`
                      : `${config.key_env} missing — add it to .env, restart the dashboard`}
                  </p>
                )}
                {providerError && <p className="text-xs text-red-400">{providerError}</p>}
              </div>
            ) : (
              <div key={r.label} className="flex justify-between gap-3">
                <dt className="text-white/50">{r.label}</dt>
                <dd className="text-right text-white/90">{r.value}</dd>
              </div>
            ),
          )}
        </dl>
      </section>
    </div>
  );
}
