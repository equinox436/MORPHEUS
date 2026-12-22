export default function SectionTitle({ children }) {
  return (
    <div className="mb-2.5 flex items-center gap-2">
      <span className="h-1.5 w-1.5 rotate-45 bg-hud" />
      <h2 className="text-[11px] font-semibold tracking-[0.3em] text-white/50 uppercase">
        {children}
      </h2>
    </div>
  );
}
