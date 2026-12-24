import { useEffect, useRef } from "react";
import type { OrbState } from "./machine";

// MORPHEUS look: black window, cyan particle ring around a glowing core.
// Each state changes hue, orbit speed and how much the particles wobble.

const HUE: Record<OrbState, string> = {
  idle: "#22d3ee",
  listening: "#67e8f9",
  thinking: "#a5f3fc",
  speaking: "#00e5ff",
  executing: "#38bdf8",
  error: "#f87171",
};

const SPEED: Record<OrbState, number> = {
  idle: 0.4,
  listening: 0.9,
  thinking: 2.0,
  speaking: 1.3,
  executing: 1.0,
  error: 0.5,
};

const SIZE = 200;
const COUNT = 90;

export default function Orb({ state }: { state: OrbState }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const stateRef = useRef(state);
  stateRef.current = state;

  useEffect(() => {
    const canvas = ref.current;
    const ctx = canvas?.getContext("2d");
    if (!canvas || !ctx) return undefined;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = SIZE * dpr;
    canvas.height = SIZE * dpr;
    ctx.scale(dpr, dpr);

    const parts = Array.from({ length: COUNT }, (_, i) => ({
      a: (i / COUNT) * Math.PI * 2,
      r: 60 + Math.random() * 16,
      s: 0.6 + Math.random() * 0.9,
      w: 0.6 + Math.random() * 1.6,
    }));

    let raf = 0;
    let t = 0;
    const draw = () => {
      const st = stateRef.current;
      const color = HUE[st];
      const speed = SPEED[st];
      t += 0.016 * speed;
      const cx = SIZE / 2;
      const cy = SIZE / 2;
      const pulse =
        st === "listening" || st === "speaking"
          ? 1 + Math.sin(t * 6) * 0.05
          : 1 + Math.sin(t * 2) * 0.02;

      ctx.clearRect(0, 0, SIZE, SIZE);

      // core glow
      const g = ctx.createRadialGradient(cx, cy, 4, cx, cy, 46 * pulse);
      g.addColorStop(0, color + "cc");
      g.addColorStop(0.5, color + "33");
      g.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(cx, cy, 46 * pulse, 0, Math.PI * 2);
      ctx.fill();

      // orbiting particles
      ctx.save();
      ctx.shadowColor = color;
      for (const p of parts) {
        const a = p.a + t * p.s;
        const wob = Math.sin(t * 3 + p.a * 5) * (st === "thinking" ? 8 : 3);
        const r = (p.r + wob) * pulse;
        ctx.globalAlpha = 0.3 + (wob + 8) / 24;
        ctx.shadowBlur = p.w * 4;
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(cx + Math.cos(a) * r, cy + Math.sin(a) * r, p.w, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // outer ring
      ctx.globalAlpha = 0.6;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.shadowColor = color;
      ctx.shadowBlur = 8;
      ctx.beginPath();
      ctx.arc(cx, cy, 74 * pulse, 0, Math.PI * 2);
      ctx.stroke();
      ctx.shadowBlur = 0;
      ctx.globalAlpha = 1;

      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, []);

  return <canvas ref={ref} className="orb-canvas" width={SIZE} height={SIZE} />;
}
