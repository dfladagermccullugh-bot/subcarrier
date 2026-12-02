import { ChevronLeft, ChevronRight } from "lucide-react";
import { useId, useState } from "react";
import type { BaselineMovement, BaselineTimelinePoint, ExploreComparisonResponse } from "../types";

function buildSmoothSvgPath(coords: { x: number; y: number }[]): string {
  if (coords.length === 0) return "";
  if (coords.length === 1) return `M ${coords[0].x} ${coords[0].y}`;
  let d = `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < coords.length - 1; i++) {
    const p0 = coords[i], p1 = coords[i + 1], cx = ((p0.x + p1.x) / 2).toFixed(1);
    d += ` C ${cx} ${p0.y.toFixed(1)}, ${cx} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

export function Pager({ page, pageSize, total, onChange, compact = false }: { page: number; pageSize: number; total: number; onChange: (next: number) => void; compact?: boolean }) {
  if (total <= pageSize) return null;
  const maxPage = Math.max(1, Math.ceil(total / pageSize));
  const safe = Math.min(page, maxPage - 1);
  const label = `${safe * pageSize + 1}–${Math.min(total, (safe + 1) * pageSize)} of ${total}`;
  return compact ? (
    <div className="flex items-center gap-1.5 text-zinc-400">
      <span>{label}</span>
      <button type="button" disabled={safe === 0} onClick={() => onChange(Math.max(0, safe - 1))} className="rounded p-0.5 hover:bg-white/[0.07] disabled:opacity-30"><ChevronLeft className="h-3.5 w-3.5" /></button>
      <button type="button" disabled={safe >= maxPage - 1} onClick={() => onChange(Math.min(maxPage - 1, safe + 1))} className="rounded p-0.5 hover:bg-white/[0.07] disabled:opacity-30"><ChevronRight className="h-3.5 w-3.5" /></button>
    </div>
  ) : (
    <div className="flex items-center justify-center gap-3 pt-2 text-xs text-zinc-500">
      <button type="button" disabled={safe === 0} onClick={() => onChange(Math.max(0, safe - 1))} className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
      <span>Showing {label}</span>
      <button type="button" disabled={safe >= maxPage - 1} onClick={() => onChange(Math.min(maxPage - 1, safe + 1))} className="rounded p-1 hover:bg-white/[0.07] disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
    </div>
  );
}

export function BaselineSparkline({ baseline, size = "sm", onClick }: { baseline?: BaselineMovement; size?: "sm" | "lg"; onClick?: () => void }) {
  const pts = baseline?.timeline || [];
  if (!baseline || pts.length === 0) return null;
  const w = size === "lg" ? 268 : 116, h = size === "lg" ? 54 : 26, gap = size === "lg" ? 3 : 2;
  const maxVal = Math.max(0.4, baseline.share_baseline_pct * 1.45, ...pts.map((p) => p.share_pct));
  const baseY = h - Math.min(h - 3, Math.max(2, (baseline.share_baseline_pct / maxVal) * (h - 5)));
  const barW = Math.max(3, Math.floor((w - (pts.length - 1) * gap) / pts.length));

  const svg = (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="overflow-visible shrink-0" aria-label="12-hour airtime share trend">
      <line x1={0} y1={baseY} x2={w} y2={baseY} stroke="rgba(255,255,255,0.16)" strokeWidth={1} strokeDasharray="2 2" />
      {pts.map((pt, idx) => {
        const barH = pt.share_pct > 0 ? Math.max(3, (pt.share_pct / maxVal) * (h - 4)) : 1.5;
        const fill = pt.hits === 0 ? "rgba(255,255,255,0.10)" : pt.share_pct > baseline.share_baseline_pct * 1.35 ? "#34d399" : "#94a3b8";
        return (
          <rect key={pt.hour} x={idx * (barW + gap)} y={h - barH} width={barW} height={barH} rx={1.5} fill={fill}>
            <title>{new Date(pt.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {pt.share_pct}% airtime ({pt.hits} mentions / {pt.pulses} segments)</title>
          </rect>
        );
      })}
    </svg>
  );
  return onClick ? <button type="button" onClick={onClick} title="Open 24h baseline math in Inspector (⌘I)" className="group inline-flex items-center gap-2 rounded-lg px-2 py-1 transition hover:bg-white/[0.05]">{svg}</button> : svg;
}

export function MiniAreaCurve({ timeline, color = "#10b981", muted = false, width = 132, height = 38 }: { timeline?: BaselineTimelinePoint[]; color?: string; muted?: boolean; width?: number; height?: number }) {
  const gradId = useId();
  const pts = timeline || [];
  if (pts.length === 0) return <div style={{ width, height }} className="rounded bg-white/[0.02]" />;
  const maxVal = Math.max(0.25, ...pts.map((p) => p.share_pct));
  const plotW = width - 6, plotH = height - 9;
  const coords = pts.map((p, idx) => ({ x: 3 + (idx / Math.max(1, pts.length - 1)) * plotW, y: 5 + plotH - (p.share_pct / maxVal) * plotH }));
  const linePath = buildSmoothSvgPath(coords);
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(height - 2).toFixed(1)} L ${coords[0].x.toFixed(1)} ${(height - 2).toFixed(1)} Z`;
  const strokeColor = muted ? "#71717a" : color;

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="overflow-visible shrink-0">
      <defs><linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={strokeColor} stopOpacity={muted ? 0.14 : 0.28} /><stop offset="100%" stopColor={strokeColor} stopOpacity={0.0} /></linearGradient></defs>
      <path d={areaPath} fill={`url(#${gradId})`} />
      <path d={linePath} fill="none" stroke={strokeColor} strokeWidth={2} strokeLinecap="round" />
    </svg>
  );
}

export function MultiSeriesExploreChart({ comparison, metric = "index" }: { comparison: ExploreComparisonResponse; metric?: "index" | "share" }) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const buckets = comparison.buckets_utc || [], series = comparison.series || [];
  if (buckets.length === 0 || series.length === 0) return <div className="py-16 text-center text-sm text-zinc-500">Add a Watch or search term above to visualize live broadcast trends.</div>;

  const maxY = metric === "index" ? 100 : Math.max(0.5, comparison.peak_share_pct * 1.15);
  const svgW = 760, svgH = 240, padL = 44, padR = 16, padT = 16, padB = 30, plotW = svgW - padL - padR, plotH = svgH - padT - padB;
  const maxAvg = Math.max(1, ...series.map((s) => (metric === "index" ? s.average_index : s.average_share_pct)));
  const fmtLbl = (iso: string) => { const d = new Date(iso); return comparison.hours_back <= 24 ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleDateString([], { month: "short", day: "numeric" }); };

  return (
    <div className="flex flex-col gap-6 md:flex-row md:items-end">
      <div className="flex shrink-0 flex-col items-center justify-end md:w-28 md:pb-6">
        <div className="flex h-36 items-end justify-center gap-2.5 px-3">
          {series.map((s) => {
            const val = metric === "index" ? s.average_index : s.average_share_pct;
            return (
              <div key={s.id} className="flex flex-col items-center gap-1">
                <span className="font-mono text-[11px] tabular-nums text-zinc-300">{metric === "index" ? val : `${val}%`}</span>
                <div className="flex h-28 w-5 items-end rounded-t bg-white/[0.04]"><div style={{ height: `${Math.max(4, (val / maxAvg) * 100)}%`, backgroundColor: s.color }} className="w-full rounded-t transition-all" /></div>
              </div>
            );
          })}
        </div>
        <span className="mt-2 text-[11px] text-zinc-500">Average</span>
      </div>

      <div className="relative flex-1 min-w-0">
        <svg viewBox={`0 0 ${svgW} ${svgH}`} className="w-full h-auto overflow-visible select-none" onMouseLeave={() => setHoverIdx(null)}>
          {[0, 0.25, 0.5, 0.75, 1].map((t) => {
            const y = padT + plotH - t * plotH;
            return (
              <g key={t}>
                <line x1={padL} y1={y} x2={svgW - padR} y2={y} stroke="rgba(255,255,255,0.07)" strokeWidth={1} />
                <text x={padL - 8} y={y + 3.5} textAnchor="end" className="fill-zinc-500 text-[10px] font-mono">{metric === "index" ? Math.round(t * 100) : `${(t * maxY).toFixed(maxY < 2 ? 2 : 1)}%`}</text>
              </g>
            );
          })}
          {[0, Math.floor((buckets.length - 1) / 2), buckets.length - 1].map((bIdx) => (
            <text key={bIdx} x={padL + (bIdx / Math.max(1, buckets.length - 1)) * plotW} y={svgH - 6} textAnchor={bIdx === 0 ? "start" : bIdx === buckets.length - 1 ? "end" : "middle"} className="fill-zinc-500 text-[10px]">{fmtLbl(buckets[bIdx])}</text>
          ))}
          {series.map((s) => {
            const coords = s.timeline.map((pt, idx) => ({ x: padL + (idx / Math.max(1, buckets.length - 1)) * plotW, y: padT + plotH - (Math.min(maxY, metric === "index" ? pt.index_0_100 : pt.airtime_share_pct) / maxY) * plotH }));
            return (
              <g key={s.id}>
                <path d={buildSmoothSvgPath(coords)} fill="none" stroke={s.color} strokeWidth={2.5} strokeLinecap="round" />
                {hoverIdx !== null && coords[hoverIdx] && <circle cx={coords[hoverIdx].x} cy={coords[hoverIdx].y} r={4.5} fill={s.color} stroke="#0d0d10" strokeWidth={2} />}
              </g>
            );
          })}
          {hoverIdx !== null && <line x1={padL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW} y1={padT} x2={padL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW} y2={padT + plotH} stroke="rgba(255,255,255,0.22)" strokeDasharray="3 3" strokeWidth={1} />}
          {buckets.map((bIso, idx) => {
            const sliceW = plotW / Math.max(1, buckets.length);
            return <rect key={bIso} x={Math.max(padL, padL + idx * sliceW - sliceW / 2)} y={padT} width={sliceW} height={plotH} fill="transparent" onMouseEnter={() => setHoverIdx(idx)} />;
          })}
        </svg>

        {hoverIdx !== null && buckets[hoverIdx] && (
          <div className="pointer-events-none absolute right-3 top-2 rounded-xl border border-white/[0.12] bg-[#18181f]/95 px-3.5 py-2.5 text-xs shadow-xl backdrop-blur-md">
            <div className="mb-1.5 font-medium text-zinc-300">{fmtLbl(buckets[hoverIdx])} · <span className="text-zinc-500">N={series[0]?.timeline[hoverIdx]?.segments_n ?? 0} TV segments</span></div>
            <div className="space-y-1">
              {series.map((s) => {
                const pt = s.timeline[hoverIdx];
                return pt ? (
                  <div key={s.id} className="flex items-center justify-between gap-4">
                    <span className="flex items-center gap-1.5 truncate text-zinc-200"><span className="h-2 w-2 rounded-full" style={{ backgroundColor: s.color }} /><span className="max-w-[150px] truncate">{s.label}</span></span>
                    <span className="font-mono font-semibold text-white tabular-nums">{metric === "index" ? `${pt.index_0_100}` : `${pt.airtime_share_pct}%`} <span className="font-normal text-zinc-500">({pt.hits_k})</span></span>
                  </div>
                ) : null;
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
