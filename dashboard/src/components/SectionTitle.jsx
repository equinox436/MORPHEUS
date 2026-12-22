export default function SectionTitle({ children, action }) {
  return (
    <div className="mb-2.5 flex items-center justify-between gap-2">
      <div className="flex min-w-0 items-center gap-2">
        <span className="h-1.5 w-1.5 shrink-0 rotate-45 bg-hud" />
        <h2 className="truncate text-[11px] font-semibold tracking-[0.3em] text-white/50 uppercase">
          {children}
        </h2>
      </div>
      {action}
    </div>
  );
}
