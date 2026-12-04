"use client";
import { useEffect, useRef } from "react";

type Series = Record<string, { t: number[]; m: number[]; name: string }>;

/** Drum-recorder style seismogram: one channel per watched pool.
 *  Trace amplitude = drawdown magnitude vs the trailing 1-hour high (log2). */
export default function Seismograph({ series, mc }: { series: Series; mc: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const cv = ref.current; if (!cv) return;
    const entries = Object.entries(series).slice(0, 10);
    const dpr = window.devicePixelRatio || 1;
    const W = cv.clientWidth, rowH = 46, H = Math.max(1, entries.length) * rowH + 26;
    cv.width = W * dpr; cv.height = H * dpr; cv.style.height = `${H}px`;
    const ctx = cv.getContext("2d")!; ctx.scale(dpr, dpr);
    let frame = 0, raf = 0;
    const tMax = Math.max(...entries.flatMap(([, s]) => s.t), 0);
    const tMin = tMax - 24 * 3600;
    const left = 150, right = 14;
    const x = (t: number) => left + ((t - tMin) / (tMax - tMin)) * (W - left - right);
    const draw = () => {
      frame++;
      ctx.clearRect(0, 0, W, H);
      ctx.fillStyle = "#fbfaf7"; ctx.fillRect(0, 0, W, H);
      // hour grid
      ctx.strokeStyle = "#ebe7de"; ctx.lineWidth = 1;
      for (let h = 0; h <= 24; h += 2) {
        const gx = x(tMin + h * 3600); ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H - 20); ctx.stroke();
      }
      ctx.fillStyle = "#8a8a84"; ctx.font = "10px var(--mono), monospace";
      for (let h = 0; h <= 24; h += 4) ctx.fillText(h === 24 ? "now" : `-${24 - h}h`, x(tMin + h * 3600) - 10, H - 6);
      entries.forEach(([addr, s], i) => {
        const base = 30 + i * rowH;
        ctx.fillStyle = "#161616"; ctx.font = "500 11px var(--sans), sans-serif";
        ctx.fillText(s.name.slice(0, 20), 10, base + 2);
        ctx.fillStyle = "#8a8a84"; ctx.font = "10px var(--mono), monospace";
        ctx.fillText(addr.slice(0, 4) + "…" + addr.slice(-4), 10, base + 15);
        ctx.strokeStyle = "#e0dcd2"; ctx.beginPath(); ctx.moveTo(left, base); ctx.lineTo(W - right, base); ctx.stroke();
        // trace: symmetric wiggle, amplitude ~ magnitude, with deterministic jitter so flat periods still "breathe"
        ctx.lineWidth = 1.1; ctx.beginPath();
        let started = false;
        s.t.forEach((t, k) => {
          if (t < tMin) return;
          const m = s.m[k];
          const amp = Math.min(20, 2 + m * 14);
          const phase = Math.sin(k * 2.3 + frame * 0.04) * 0.6 + Math.sin(k * 0.9) * 0.4;
          const px = x(t), py = base + amp * phase * (m > 0.05 ? 1 : 0.18);
          if (!started) { ctx.moveTo(px, py); started = true; } else ctx.lineTo(px, py);
        });
        ctx.strokeStyle = "#161616"; ctx.stroke();
        // quake markers
        s.t.forEach((t, k) => {
          if (t >= tMin && s.m[k] >= mc) {
            ctx.fillStyle = "#c8302b"; ctx.fillRect(x(t) - 1, base - 21, 2, 42);
          }
        });
      });
      if (!entries.length) {
        ctx.fillStyle = "#8a8a84"; ctx.font = "12px var(--sans), sans-serif";
        ctx.fillText("Waiting for the live monitor…", 16, 30);
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [series, mc]);
  return <canvas ref={ref} style={{ width: "100%", display: "block" }} />;
}
