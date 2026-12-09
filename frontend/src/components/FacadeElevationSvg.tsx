import type { Facade, Operation } from "../lib/facade";
import { cn } from "../lib/utils";

/** One pane's result as saved with a designer elevation (`summary.glass`). Bay and pane indexes start at 1. */
export interface SavedPane {
  bay_index: number; pane_index: number; mark: string; operation: Operation; infill?: string;
  glass_width_mm: number; glass_height_mm: number; weight_kg: number; utilisation: number; pass: boolean;
}

const OP_SHORT: Partial<Record<Operation, string>> = { casement: "Casement", top_hung: "Top-hung", tilt_turn: "Tilt & turn", door: "Door" };

/** Static elevation of a designer facade, viewed from inside, with sliding arrows and glass sizes. */
export default function FacadeElevationSvg({ f, panes, className }: { f: Facade; panes?: SavedPane[]; className?: string }) {
  const W = f.width_mm, H = f.height_mm;
  const pad = Math.max(W, H) * 0.09;
  const fs = Math.max(W, H) * 0.028;
  const byKey = new Map((panes ?? []).map((p) => [`${p.bay_index}-${p.pane_index}`, p]));
  let x = 0;
  const bays = f.bays.map((b, i) => {
    const box = { b, i, x, w: b.width_mm };
    x += b.width_mm;
    return box;
  });
  return (
    <svg viewBox={`${-pad} ${-pad} ${W + pad * 2} ${H + pad * 1.6}`} className={cn("w-full", className)} role="img" aria-label={`${f.elevation_id}: ${W} by ${H} mm`}>
      <rect x={0} y={0} width={W} height={H} className="fill-slate-300 stroke-slate-600 dark:fill-slate-600 dark:stroke-slate-300" strokeWidth={fs * 0.12} />
      {bays.map(({ b, i, x: bx, w }) => {
        let y = 0;
        return b.panes.map((p, k) => {
          const py = y;
          y += p.height_mm;
          const l = i === 0 ? f.frame_mm : f.mullion_mm / 2, r = i === f.bays.length - 1 ? f.frame_mm : f.mullion_mm / 2;
          const t = k === 0 ? f.frame_mm : f.transom_mm / 2, btm = k === b.panes.length - 1 ? f.frame_mm : f.transom_mm / 2;
          const gx = bx + l, gy = py + t, gw = Math.max(1, w - l - r), gh = Math.max(1, p.height_mm - t - btm);
          const cx = gx + gw / 2, cy = gy + gh / 2, len = Math.min(gw * 0.5, fs * 6), h = len * 0.25;
          const res = byKey.get(`${i + 1}-${k + 1}`);
          const dir = p.operation === "sliding_right" ? 1 : p.operation === "sliding_left" ? -1 : 0;
          const glass = p.infill === "glass";
          return (
            <g key={p.id}>
              <rect x={gx} y={gy} width={gw} height={gh} strokeWidth={fs * 0.06}
                className={glass ? (res && !res.pass ? "fill-rose-200/90 stroke-rose-600 dark:fill-rose-950" : "fill-sky-200/90 stroke-sky-700 dark:fill-sky-900/80 dark:stroke-sky-400") : "fill-slate-400 stroke-slate-600 dark:fill-slate-700"} />
              {dir !== 0 && <path d={`M${cx - (dir * len) / 2},${cy} L${cx + (dir * len) / 2},${cy} M${cx + (dir * len) / 2 - dir * h},${cy - h} L${cx + (dir * len) / 2},${cy} L${cx + (dir * len) / 2 - dir * h},${cy + h}`}
                fill="none" className="stroke-brand-700 dark:stroke-brand-300" strokeWidth={fs * 0.15} strokeLinecap="round" strokeLinejoin="round" />}
              {OP_SHORT[p.operation] && <text x={cx} y={cy} textAnchor="middle" fontSize={fs * 0.8} className="fill-brand-700 dark:fill-brand-300">{OP_SHORT[p.operation]}</text>}
              {dir === 0 && !OP_SHORT[p.operation] && <text x={cx} y={cy} textAnchor="middle" fontSize={fs * 0.8} className="fill-slate-500">{glass ? "Fixed" : p.infill}</text>}
              <text x={cx} y={gy + gh * 0.28} textAnchor="middle" fontSize={fs} fontWeight={600} className="fill-slate-800 dark:fill-slate-100">{res?.mark ?? ""}</text>
              {res && glass && <text x={cx} y={gy + gh * 0.72} textAnchor="middle" fontSize={fs * 0.75} className="fill-slate-700 dark:fill-slate-300">Glass {res.glass_width_mm}×{res.glass_height_mm}</text>}
            </g>
          );
        });
      })}
      <g className="text-slate-500 dark:text-slate-400" stroke="currentColor" strokeWidth={fs * 0.05}>
        <line x1={0} y1={-pad * 0.55} x2={W} y2={-pad * 0.55} />
        <line x1={W + pad * 0.55} y1={0} x2={W + pad * 0.55} y2={H} />
        {bays.map(({ b, x: bx, w }) => <line key={b.id} x1={bx} y1={H + pad * 0.5} x2={bx + w} y2={H + pad * 0.5} strokeDasharray={`${fs * 0.15}`} />)}
      </g>
      <text x={W / 2} y={-pad * 0.55 - fs * 0.45} textAnchor="middle" fontSize={fs} className="fill-slate-700 dark:fill-slate-200">{W} mm ({(W / 304.8).toFixed(2)} ft)</text>
      <text x={W + pad * 0.55 + fs * 0.5} y={H / 2} fontSize={fs} textAnchor="middle" transform={`rotate(90 ${W + pad * 0.55 + fs * 0.5} ${H / 2})`} className="fill-slate-700 dark:fill-slate-200">{H} mm ({(H / 304.8).toFixed(2)} ft)</text>
      {bays.map(({ b, x: bx, w }) => <text key={b.id} x={bx + w / 2} y={H + pad * 0.5 - fs * 0.3} textAnchor="middle" fontSize={fs * 0.75} className="fill-slate-600 dark:fill-slate-300">{w}</text>)}
    </svg>
  );
}
