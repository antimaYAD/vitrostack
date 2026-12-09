import { useState } from "react";
import { Link } from "react-router-dom";
import { toast } from "sonner";
import { AlertTriangle, Info, LayoutPanelLeft, PenTool, Printer, Wind } from "lucide-react";
import { api, type Project } from "../lib/api";
import { type Facade, hydrateFacade } from "../lib/facade";
import { cn, num, pct, timeAgo, useApi } from "../lib/utils";
import FacadeElevationSvg, { type SavedPane } from "./FacadeElevationSvg";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, Segmented, Skeleton, UtilBar } from "./ui";

interface ShutterItem {
  index: number; track: number; slide: -1 | 0 | 1; width_mm: number; height_mm: number;
  glass_width_mm: number; glass_height_mm: number; x_mm: number; y_mm: number; glass_x_mm: number; glass_y_mm: number;
}
interface WindowDesign {
  panel_id: number; tag: string; width_mm: number; height_mm: number; quantity: number;
  shutters: 2 | 3 | 4; auto_shutters: number; saved: boolean; tracks: number; layout_label: string;
  shutter_width_mm: number; shutter_height_mm: number; glass_width_mm: number; glass_height_mm: number;
  glass_weight_kg: number; pass: boolean; warnings: string[]; glass_pieces: number; glass_area_m2: number;
  check: { utilisation: number; max_stress_mpa: number; allowable_stress_mpa: number; max_deflection_mm: number; allowable_deflection_mm: number; governing: string; pass: boolean };
  items: ShutterItem[];
  options: Record<string, { shutter_width_mm: number; glass_width_mm: number }>;
}
/** A designer elevation saved against one of the project's windows. */
interface CustomDesign { id: string; name: string; project_id: string | null; data: Facade; summary: { pass?: boolean | null; glass?: SavedPane[] } | null; updated_at: string }

export interface DesignsResponse {
  design_pressure_kpa: number; glass_label: string; windows: WindowDesign[]; all_pass: boolean;
  total_glass_pieces: number; total_glass_area_m2: number; assumptions: string[];
}

const MM_PER_FT = 304.8;
const ft = (mm: number) => (mm / MM_PER_FT).toFixed(2);

/** Elevation drawing of a sliding window, viewed from inside the room. */
export function SlidingElevation({ w, className }: { w: WindowDesign; className?: string }) {
  const W = w.width_mm, H = w.height_mm;
  const pad = Math.max(W, H) * 0.09;
  const fs = Math.max(W, H) * 0.028; // font size in mm units
  const dimY = -pad * 0.55, dimX = W + pad * 0.55, botY = H + pad * 0.55, row = fs * 1.6;
  const bottom = botY + (w.tracks - 1) * row + fs * 0.8; // one dimension row per track under the frame
  // Back tracks first so the front shutters' interlocks sit on top.
  const order = [...w.items].sort((a, b) => b.track - a.track);
  const arrow = (cx: number, cy: number, dir: number, len: number) => {
    const h = len * 0.25;
    if (dir === 0) return `M${cx - len / 2 + h},${cy - h} L${cx - len / 2},${cy} L${cx - len / 2 + h},${cy + h} M${cx - len / 2},${cy} L${cx + len / 2},${cy} M${cx + len / 2 - h},${cy - h} L${cx + len / 2},${cy} L${cx + len / 2 - h},${cy + h}`;
    const x1 = cx - (dir * len) / 2, x2 = cx + (dir * len) / 2;
    return `M${x1},${cy} L${x2},${cy} M${x2 - dir * h},${cy - h} L${x2},${cy} L${x2 - dir * h},${cy + h}`;
  };
  return (
    <svg viewBox={`${-pad} ${-pad} ${W + pad * 2} ${bottom + pad}`} className={cn("w-full", className)} role="img"
      aria-label={`${w.tag}: ${w.shutters}-shutter sliding window, ${W} by ${H} mm`}>
      <defs>
        <marker id="dimtick" viewBox="0 0 10 10" refX="5" refY="5" markerWidth="6" markerHeight="6" orient="auto"><path d="M2,8 L8,2" stroke="currentColor" strokeWidth="1.5" /></marker>
      </defs>
      {/* Outer frame */}
      <rect x={0} y={0} width={W} height={H} className="fill-slate-300 stroke-slate-600 dark:fill-slate-600 dark:stroke-slate-300" strokeWidth={fs * 0.12} />
      <rect x={w.items[0].x_mm} y={w.items[0].y_mm} width={W - 2 * w.items[0].x_mm} height={w.shutter_height_mm} className="fill-slate-500/40" />
      {order.map((s) => (
        <g key={s.index}>
          <rect x={s.x_mm} y={s.y_mm} width={s.width_mm} height={s.height_mm}
            className={s.track === 0 ? "fill-slate-200 stroke-slate-700 dark:fill-slate-500 dark:stroke-slate-200" : "fill-slate-400 stroke-slate-700 dark:fill-slate-700 dark:stroke-slate-300"} strokeWidth={fs * 0.1} />
          <rect x={s.glass_x_mm} y={s.glass_y_mm} width={s.glass_width_mm} height={s.glass_height_mm}
            className={s.track === 0 ? "fill-sky-200/90 stroke-sky-700 dark:fill-sky-900/80 dark:stroke-sky-400" : "fill-sky-300/80 stroke-sky-700 dark:fill-sky-950 dark:stroke-sky-500"} strokeWidth={fs * 0.06} />
          {/* glass reflection */}
          <path d={`M${s.glass_x_mm + s.glass_width_mm * 0.15},${s.glass_y_mm + s.glass_height_mm * 0.35} L${s.glass_x_mm + s.glass_width_mm * 0.35},${s.glass_y_mm + s.glass_height_mm * 0.12}`} className="stroke-white/70" strokeWidth={fs * 0.12} />
          <text x={s.glass_x_mm + s.glass_width_mm / 2} y={s.glass_y_mm + s.glass_height_mm * 0.3} textAnchor="middle" fontSize={fs * 1.1} fontWeight={600} className="fill-slate-800 dark:fill-slate-100">S{s.index}</text>
          <path d={arrow(s.glass_x_mm + s.glass_width_mm / 2, s.glass_y_mm + s.glass_height_mm * 0.5, s.slide, Math.min(s.glass_width_mm * 0.5, fs * 6))}
            fill="none" className="stroke-brand-700 dark:stroke-brand-300" strokeWidth={fs * 0.15} strokeLinecap="round" strokeLinejoin="round" />
          <text x={s.glass_x_mm + s.glass_width_mm / 2} y={s.glass_y_mm + s.glass_height_mm * 0.72} textAnchor="middle" fontSize={fs * 0.8} className="fill-slate-700 dark:fill-slate-300">
            Glass {s.glass_width_mm}×{s.glass_height_mm}
          </text>
          <text x={s.glass_x_mm + s.glass_width_mm / 2} y={s.glass_y_mm + s.glass_height_mm * 0.72 + fs * 1.1} textAnchor="middle" fontSize={fs * 0.7} className="fill-slate-500 dark:fill-slate-400">
            Track {s.track + 1}
          </text>
        </g>
      ))}
      {/* Dimensions */}
      <g className="text-slate-500 dark:text-slate-400" stroke="currentColor" strokeWidth={fs * 0.05}>
        <line x1={0} y1={dimY} x2={W} y2={dimY} markerStart="url(#dimtick)" markerEnd="url(#dimtick)" />
        <line x1={0} y1={dimY - fs * 0.4} x2={0} y2={0} strokeDasharray={`${fs * 0.2}`} />
        <line x1={W} y1={dimY - fs * 0.4} x2={W} y2={0} strokeDasharray={`${fs * 0.2}`} />
        <line x1={dimX} y1={0} x2={dimX} y2={H} markerStart="url(#dimtick)" markerEnd="url(#dimtick)" />
        <line x1={W} y1={0} x2={dimX + fs * 0.4} y2={0} strokeDasharray={`${fs * 0.2}`} />
        <line x1={W} y1={H} x2={dimX + fs * 0.4} y2={H} strokeDasharray={`${fs * 0.2}`} />
        {w.items.map((s) => (
          <line key={s.index} x1={s.x_mm} y1={botY + s.track * row} x2={s.x_mm + s.width_mm} y2={botY + s.track * row} markerStart="url(#dimtick)" markerEnd="url(#dimtick)" />
        ))}
      </g>
      <text x={W / 2} y={dimY - fs * 0.45} textAnchor="middle" fontSize={fs} className="fill-slate-700 dark:fill-slate-200">{W} mm ({ft(W)} ft)</text>
      <text x={dimX + fs * 0.5} y={H / 2} fontSize={fs} className="fill-slate-700 dark:fill-slate-200" transform={`rotate(90 ${dimX + fs * 0.5} ${H / 2})`} textAnchor="middle">{H} mm ({ft(H)} ft)</text>
      {w.items.map((s) => (
        <text key={s.index} x={s.x_mm + s.width_mm / 2} y={botY + s.track * row - fs * 0.3} textAnchor="middle" fontSize={fs * 0.75} className="fill-slate-600 dark:fill-slate-300">{s.width_mm}</text>
      ))}
    </svg>
  );
}

function CustomWindowCard({ w, c, projectId, readOnly, onUnlink }: { w: WindowDesign; c: CustomDesign; projectId: string; readOnly: boolean; onUnlink: () => void }) {
  const f = hydrateFacade(c.data);
  const glass = (c.summary?.glass ?? []).filter((g) => (g.infill ?? "glass") === "glass");
  const pass = c.summary?.pass ?? glass.every((g) => g.pass);
  const mismatch = [f.width_mm !== w.width_mm || f.height_mm !== w.height_mm ? `size ${f.width_mm} × ${f.height_mm} mm (schedule: ${w.width_mm} × ${w.height_mm})` : null,
    f.quantity !== w.quantity ? `Nos ${f.quantity} (schedule: ${w.quantity})` : null].filter(Boolean);
  const worst = glass.reduce((a, g) => Math.max(a, g.utilisation), 0);
  return (
    <Card className="break-inside-avoid overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
        <div>
          <p className="flex items-center gap-2 font-semibold">{w.tag}
            {pass ? <Badge tone="emerald">Pass</Badge> : <Badge tone="rose">Check</Badge>}
            <Badge tone="brand">Custom design</Badge>
          </p>
          <p className="text-xs text-slate-500">{w.width_mm} × {w.height_mm} mm · {ft(w.width_mm)} × {ft(w.height_mm)} ft · Nos {w.quantity} · edited in the Designer {timeAgo(c.updated_at)}</p>
        </div>
        {!readOnly && <Link to={`/designer?project=${projectId}&window=${encodeURIComponent(w.tag)}`} className="print:hidden"><Button size="sm" variant="secondary" icon={<PenTool className="h-3.5 w-3.5" />}>Edit in Designer</Button></Link>}
      </div>
      <div className="bg-slate-50 px-3 py-2 dark:bg-slate-950/40"><FacadeElevationSvg f={f} panes={c.summary?.glass} className="max-h-[340px]" /></div>
      {mismatch.length > 0 && <p className="flex gap-1.5 border-t border-amber-100 bg-amber-50 px-4 py-2 text-xs text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-300"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />The design differs from the schedule: {mismatch.join(", ")}. Update one of them so they match.</p>}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-[11px] text-slate-500"><tr><th className="px-4 py-2 text-left font-normal">Pane</th><th className="px-2 py-2 text-left font-normal">Glass (mm)</th><th className="px-2 py-2 text-right font-normal">Weight</th><th className="min-w-[140px] px-4 py-2 text-left font-normal">IS 875</th></tr></thead>
          <tbody>
            {glass.map((g) => (
              <tr key={g.mark} className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-4 py-1.5 font-medium">{g.mark}<span className="ml-1.5 text-xs font-normal text-slate-500">{g.operation.replace("_", " ")}</span></td>
                <td className="px-2 py-1.5 tabular-nums">{g.glass_width_mm} × {g.glass_height_mm}</td>
                <td className="px-2 py-1.5 text-right tabular-nums">{g.weight_kg} kg</td>
                <td className="px-4 py-1.5"><UtilBar value={g.utilisation} /></td>
              </tr>
            ))}
          </tbody>
        </table>
        {glass.length === 0 && <p className="px-4 py-3 text-xs text-slate-500">Open it in the Designer and save again to show glass sizes here.</p>}
      </div>
      <div className="flex items-center justify-between border-t border-slate-100 px-4 py-2 text-[11px] text-slate-500 dark:border-slate-800">
        <span>{glass.length} glass pane{glass.length === 1 ? "" : "s"} × Nos {w.quantity} · max {pct(worst)} · glass sizes from the Designer engine</span>
        {!readOnly && <button type="button" onClick={onUnlink} className="text-brand-600 hover:underline print:hidden">Use standard {w.shutters}-shutter layout</button>}
      </div>
    </Card>
  );
}

function WindowCard({ w, projectId, readOnly, onChange }: { w: WindowDesign; projectId: string; readOnly: boolean; onChange: (n: number | null) => Promise<void> }) {
  const [saving, setSaving] = useState(false);
  const pick = async (v: string) => {
    if (Number(v) === w.shutters) return;
    setSaving(true);
    try { await onChange(Number(v)); } finally { setSaving(false); }
  };
  return (
    <Card className="break-inside-avoid overflow-hidden">
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 px-4 py-3 dark:border-slate-800">
        <div>
          <p className="flex items-center gap-2 font-semibold">{w.tag}
            {w.pass ? <Badge tone="emerald">Pass</Badge> : <Badge tone="rose">Check</Badge>}
          </p>
          <p className="text-xs text-slate-500">{w.width_mm} × {w.height_mm} mm · {ft(w.width_mm)} × {ft(w.height_mm)} ft · Nos {w.quantity} · {w.layout_label}</p>
        </div>
        <div className={cn("flex flex-wrap items-center gap-2 print:hidden", saving && "pointer-events-none opacity-60")}>
          {readOnly ? <Badge>{w.shutters} shutters</Badge> : (<>
            <Segmented size="sm" value={String(w.shutters)} onChange={pick}
              options={["2", "3", "4"].map((k) => ({ value: k, label: <>{k} shutter{w.auto_shutters === Number(k) && <span className="text-[10px] text-brand-600"> ★</span>}</> }))} />
            <Link to={`/designer?project=${projectId}&window=${encodeURIComponent(w.tag)}`} title="Unequal shutters, fixed panels, top lights…">
              <Button size="sm" variant="secondary" icon={<PenTool className="h-3.5 w-3.5" />}>Edit in Designer</Button>
            </Link>
          </>)}
        </div>
      </div>
      <div className="bg-slate-50 px-3 py-2 dark:bg-slate-950/40"><SlidingElevation w={w} className="max-h-[340px]" /></div>
      <div className="grid grid-cols-2 gap-x-6 gap-y-3 px-4 py-3 text-sm sm:grid-cols-4">
        <div><p className="text-[11px] text-slate-500">Shutter size</p><p className="font-medium tabular-nums">{w.shutter_width_mm} × {w.shutter_height_mm}</p></div>
        <div><p className="text-[11px] text-slate-500">Glass per shutter</p><p className="font-medium tabular-nums">{w.glass_width_mm} × {w.glass_height_mm}</p></div>
        <div><p className="text-[11px] text-slate-500">Glass pieces</p><p className="font-medium tabular-nums">{w.shutters} × {w.quantity} = {num(w.glass_pieces)}</p></div>
        <div><p className="text-[11px] text-slate-500">Glass weight / shutter</p><p className="font-medium tabular-nums">{w.glass_weight_kg} kg</p></div>
      </div>
      <div className="border-t border-slate-100 px-4 py-3 dark:border-slate-800">
        <div className="flex items-center justify-between text-[11px] text-slate-500"><span>IS 875 check on shutter glass ({w.check.governing} governs)</span><span>{w.check.max_stress_mpa}/{w.check.allowable_stress_mpa} MPa · {w.check.max_deflection_mm}/{w.check.allowable_deflection_mm} mm</span></div>
        <UtilBar value={w.check.utilisation} className="mt-1" />
        {w.warnings.map((m) => <p key={m} className="mt-2 flex gap-1.5 text-xs text-amber-700 dark:text-amber-400"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />{m}</p>)}
        {!readOnly && w.saved && w.shutters !== w.auto_shutters && (
          <button type="button" className="mt-2 text-xs text-brand-600 hover:underline print:hidden" onClick={() => onChange(null)}>Use suggested ({w.auto_shutters} shutters)</button>
        )}
      </div>
    </Card>
  );
}

export default function SlidingDesignsTab({ p, readOnly, onValidate, validating }: { p: Project; readOnly: boolean; onValidate: () => void; validating: boolean }) {
  const { data, setData, error, loading, reload } = useApi<DesignsResponse>(p.wind ? `/projects/${p.id}/designs` : null, [p.wind, p.panels]);
  const { data: saved, reload: reloadSaved } = useApi<CustomDesign[]>(p.wind ? `/designs?kind=facade&project_id=${p.id}` : null, [p.id, p.wind]);
  if (!p.wind) return (
    <Card><EmptyState icon={<LayoutPanelLeft className="h-6 w-6" />} title="Run the IS 875 check first"
      body="Each window's sliding design (2, 3 or 4 shutters) is checked at the IS 875 design pressure."
      action={!readOnly && <Button onClick={onValidate} loading={validating} icon={<Wind className="h-4 w-4" />}>Run IS 875 check</Button>} /></Card>
  );
  if (error) return <ErrorState message={error} onRetry={() => reload()} />;
  if (loading || !data) return <div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-96" /><Skeleton className="h-96" /></div>;

  const setShutters = async (panelId: number, shutters: number | null) => {
    try {
      setData(await api.patch<DesignsResponse>(`/projects/${p.id}/panels/${panelId}/shutters`, { shutters }));
    } catch (e) {
      toast.error((e as Error).message);
    }
  };
  // Newest saved design per window tag (the list comes newest first).
  const custom = new Map<string, CustomDesign>();
  for (const r of saved ?? []) if (r.data?.window_tag && !custom.has(r.data.window_tag)) custom.set(r.data.window_tag, r);
  const unlink = async (c: CustomDesign) => {
    try {
      await api.put(`/designs/${c.id}`, { name: c.name, project_id: c.project_id, data: { ...c.data, window_tag: null }, summary: c.summary });
      toast.success("Back to the standard layout", { description: "The custom design stays in the Designer's library." });
      reloadSaved();
    } catch (e) { toast.error((e as Error).message); }
  };
  // Totals and pass/fail use the custom design where a window has one.
  const rows = data.windows.map((w) => {
    const c = custom.get(w.tag);
    if (!c) return { tag: w.tag, pass: w.pass, pieces: w.glass_pieces, area: w.glass_area_m2, util: w.check.utilisation };
    const g = (c.summary?.glass ?? []).filter((x) => (x.infill ?? "glass") === "glass");
    return { tag: w.tag, pass: c.summary?.pass ?? g.every((x) => x.pass), pieces: g.length * w.quantity,
      area: g.reduce((a, x) => a + (x.glass_width_mm * x.glass_height_mm) / 1e6, 0) * w.quantity, util: g.reduce((a, x) => Math.max(a, x.utilisation), 0) };
  });
  const failing = rows.filter((r) => !r.pass).map((r) => r.tag);
  const totalPieces = rows.reduce((a, r) => a + r.pieces, 0), totalArea = rows.reduce((a, r) => a + r.area, 0);

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader title="Sliding window designs" icon={<LayoutPanelLeft className="h-4 w-4" />}
          subtitle={`${data.glass_label} · ${data.design_pressure_kpa} kPa design pressure · ★ = suggested shutter count`}
          action={<Button variant="secondary" size="sm" icon={<Printer className="h-3.5 w-3.5" />} onClick={() => window.print()}>Print</Button>} />
        <div className="grid grid-cols-2 gap-6 px-5 py-4 sm:grid-cols-4">
          <div><p className="text-[11px] text-slate-500">Window types</p><p className="text-lg font-semibold tabular-nums">{data.windows.length}</p></div>
          <div><p className="text-[11px] text-slate-500">Shutter glass pieces</p><p className="text-lg font-semibold tabular-nums">{num(totalPieces)}</p></div>
          <div><p className="text-[11px] text-slate-500">Shutter glass area</p><p className="text-lg font-semibold tabular-nums">{num(totalArea, 1)} m²</p><p className="text-[11px] text-slate-500">{num(totalArea * 10.7639, 1)} sq ft</p></div>
          <div><p className="text-[11px] text-slate-500">Shutter glass check</p><p className={cn("text-lg font-semibold", !failing.length ? "text-emerald-600" : "text-rose-600")}>{!failing.length ? "All pass" : `${failing.length} to check`}</p>{failing.length > 0 && <p className="text-[11px] text-slate-500">{failing.join(", ")}</p>}</div>
        </div>
      </Card>
      <div className="grid gap-4 xl:grid-cols-2">
        {data.windows.map((w) => {
          const c = custom.get(w.tag);
          return c ? <CustomWindowCard key={w.panel_id} w={w} c={c} projectId={p.id} readOnly={readOnly} onUnlink={() => unlink(c)} />
            : <WindowCard key={w.panel_id} w={w} projectId={p.id} readOnly={readOnly} onChange={(n) => setShutters(w.panel_id, n)} />;
        })}
      </div>
      <p className="flex gap-1.5 text-xs text-slate-500"><Info className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        <span>Viewed from inside. Arrows show which way each shutter slides. {data.assumptions.join(" ")} Max utilisation shown: {pct(Math.max(...rows.map((r) => r.util)))}. Windows edited in the Designer use its glass sizes.</span>
      </p>
    </div>
  );
}
