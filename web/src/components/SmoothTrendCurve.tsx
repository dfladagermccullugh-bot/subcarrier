import { ChevronLeft, ChevronRight } from "lucide-react";
import { useState } from "react";
import type { BaselineMovement, BaselineTimelinePoint, ExploreComparisonResponse } from "../types";

/**
 * Fritsch–Carlson monotone cubic spline path builder.
 * Guarantees curves never overshoot data bounds [minY, maxY] or invent phantom peaks.
 */
function buildMonotonePath(coords: { x: number; y: number }[]): string {
  const n = coords.length;
  if (n === 0) return "";
  if (n === 1) return `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  if (n === 2) {
    return `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)} L ${coords[1].x.toFixed(1)} ${coords[1].y.toFixed(1)}`;
  }

  const dx: number[] = [];
  const dy: number[] = [];
  const m: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    const dxi = coords[i + 1].x - coords[i].x || 1;
    const dyi = coords[i + 1].y - coords[i].y;
    dx.push(dxi);
    dy.push(dyi);
    m.push(dyi / dxi);
  }

  const t: number[] = new Array(n).fill(0);
  t[0] = m[0];
  t[n - 1] = m[n - 2];
  for (let i = 1; i < n - 1; i++) {
    if (m[i - 1] * m[i] <= 0) {
      t[i] = 0;
    } else {
      const w1 = 2 * dx[i] + dx[i - 1];
      const w2 = dx[i] + 2 * dx[i - 1];
      t[i] = (w1 + w2) / (w1 / m[i - 1] + w2 / m[i]);
    }
  }

  let d = `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) {
    const step = dx[i] / 3;
    const c1x = coords[i].x + step;
    const c1y = coords[i].y + t[i] * step;
    const c2x = coords[i + 1].x - step;
    const c2y = coords[i + 1].y - t[i + 1] * step;
    d += ` C ${c1x.toFixed(1)} ${c1y.toFixed(1)}, ${c2x.toFixed(1)} ${c2y.toFixed(1)}, ${coords[i + 1].x.toFixed(1)} ${coords[i + 1].y.toFixed(1)}`;
  }
  return d;
}

export function Pager({
  page,
  pageSize,
  total,
  onChange,
  compact = false,
}: {
  page: number;
  pageSize: number;
  total: number;
  onChange: (next: number) => void;
  compact?: boolean;
}) {
  if (total <= pageSize) return null;
  const maxPage = Math.max(1, Math.ceil(total / pageSize));
  const safe = Math.min(page, maxPage - 1);
  const label = `${safe * pageSize + 1}–${Math.min(total, (safe + 1) * pageSize)} of ${total}`;
  return (
    <div className={`flex items-center ${compact ? "gap-2" : "justify-center gap-4 pt-4"} type-mono text-[#59636a]`}>
      <button
        type="button"
        aria-label="Previous page"
        disabled={safe === 0}
        onClick={() => onChange(Math.max(0, safe - 1))}
        className="pressable inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#e3e8ec] bg-white text-[#1b2024] hover:bg-[#edf1f3] disabled:opacity-35 cursor-pointer"
      >
        <ChevronLeft className="h-4 w-4" />
      </button>
      <span>{compact ? label : `Showing ${label}`}</span>
      <button
        type="button"
        aria-label="Next page"
        disabled={safe >= maxPage - 1}
        onClick={() => onChange(Math.min(maxPage - 1, safe + 1))}
        className="pressable inline-flex h-8 w-8 items-center justify-center rounded-lg border border-[#e3e8ec] bg-white text-[#1b2024] hover:bg-[#edf1f3] disabled:opacity-35 cursor-pointer"
      >
        <ChevronRight className="h-4 w-4" />
      </button>
    </div>
  );
}

export function BaselineSparkline({
  baseline,
  size = "sm",
  onClick,
}: {
  baseline?: BaselineMovement;
  size?: "sm" | "lg";
  onClick?: () => void;
}) {
  const pts = baseline?.timeline || [];
  if (!baseline || pts.length === 0) return null;
  const w = size === "lg" ? 304 : 120;
  const h = size === "lg" ? 64 : 28;
  const gap = size === "lg" ? 4 : 2;
  const maxVal = Math.max(0.4, baseline.share_baseline_pct * 1.45, ...pts.map((p) => p.share_pct));
  const baseY = h - Math.min(h - 4, Math.max(2, (baseline.share_baseline_pct / maxVal) * (h - 6)));
  const barW = Math.max(4, Math.floor((w - (pts.length - 1) * gap) / pts.length));

  const svg = (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="overflow-visible shrink-0" aria-label="12-hour airtime share trend">
      <line x1={0} y1={h} x2={w} y2={h} stroke="#e3e8ec" strokeWidth={1} />
      <line x1={0} y1={baseY} x2={w} y2={baseY} stroke="#59636a" strokeWidth={1} strokeDasharray="3 3" />
      {pts.map((pt, idx) => {
        const barH = pt.share_pct > 0 ? Math.max(3, (pt.share_pct / maxVal) * (h - 4)) : 2;
        const fill =
          pt.hits === 0 ? "#e3e8ec" : pt.share_pct > baseline.share_baseline_pct * 1.35 ? "#0fa89f" : "#637381";
        return (
          <rect key={pt.hour} x={idx * (barW + gap)} y={h - barH} width={barW} height={barH} rx={2} fill={fill}>
            <title>
              {new Date(pt.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · {pt.share_pct}% airtime ({pt.hits} mentions / {pt.pulses} segments)
            </title>
          </rect>
        );
      })}
    </svg>
  );
  return onClick ? (
    <button type="button" onClick={onClick} title="Open 24h baseline math in Inspector (⌘I)" className="pressable inline-flex items-center rounded-lg p-1 hover:bg-[#edf1f3] cursor-pointer">
      {svg}
    </button>
  ) : (
    svg
  );
}

/**
 * Clean monotone signal waveform over a crisp architectural baseline — zero area gradient clutter.
 */
export function MiniAreaCurve({
  timeline,
  color = "#12b3aa",
  muted = false,
  width = 136,
  height = 40,
}: {
  timeline?: BaselineTimelinePoint[];
  color?: string;
  muted?: boolean;
  width?: number;
  height?: number;
}) {
  const pts = timeline || [];
  if (pts.length === 0) return <div style={{ width, height }} className="border-b border-[#e3e8ec]" />;
  const maxVal = Math.max(0.25, ...pts.map((p) => p.share_pct));
  const padX = 2;
  const padT = 6;
  const padB = 4;
  const plotW = width - padX * 2;
  const plotH = height - padT - padB;
  const baselineY = height - padB;
  const coords = pts.map((p, idx) => ({
    x: padX + (idx / Math.max(1, pts.length - 1)) * plotW,
    y: padT + plotH - (p.share_pct / maxVal) * plotH,
  }));
  const linePath = buildMonotonePath(coords);
  const strokeColor = muted ? "#8d98a0" : color;

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="overflow-visible shrink-0" aria-hidden="true">
      <line x1={padX} y1={baselineY} x2={width - padX} y2={baselineY} stroke="#d6dde2" strokeWidth={1} />
      <path d={linePath} fill="none" stroke={strokeColor} strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

export function MultiSeriesExploreChart({
  comparison,
  metric = "index",
  selectedBucketIdx = null,
  onSelectBucket,
}: {
  comparison: ExploreComparisonResponse;
  metric?: "index" | "share" | "stance";
  selectedBucketIdx?: number | null;
  onSelectBucket?: (idx: number | null) => void;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const buckets = comparison.buckets_utc || [];
  const series = comparison.series || [];
  if (buckets.length === 0 || series.length === 0) {
    return <div className="py-16 text-center type-meta text-[#59636a]">Add a Watch or search term above to plot broadcast attention.</div>;
  }

  const isStance = metric === "stance";
  const maxY = metric === "index" ? 100 : isStance ? 100 : Math.max(0.5, comparison.peak_share_pct * 1.15);
  const minY = isStance ? -100 : 0;
  const rangeY = maxY - minY;

  // Single unified SVG coordinate space so Left Average Bars & Right Time Series share the EXACT pixel baseline!
  const svgW = 860;
  const svgH = 264;
  const padT = 24;
  const padB = 36;
  const plotH = svgH - padT - padB;
  const avgAreaW = 104;
  const plotL = avgAreaW + 56;
  const plotR = 16;
  const plotW = svgW - plotL - plotR;
  const baselineY = padT + plotH;
  const zeroY = padT + ((maxY - 0) / rangeY) * plotH;

  const avgVals = series.map((s) => (metric === "index" ? s.average_index : isStance ? s.net_stance_score : s.average_share_pct));
  const maxAvgAbs = Math.max(1, ...avgVals.map((v) => Math.abs(v)));

  const fmtLbl = (iso: string) => {
    const d = new Date(iso);
    return comparison.hours_back <= 24
      ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })
      : d.toLocaleDateString([], { month: "short", day: "numeric" });
  };

  const yTicks = isStance ? [-100, -50, 0, 50, 100] : [0, 0.25, 0.5, 0.75, 1].map((t) => t * maxY);
  const activeIdx = hoverIdx !== null ? hoverIdx : selectedBucketIdx;
  const barSlotW = Math.min(24, Math.floor((avgAreaW - 16) / Math.max(1, series.length)));
  const barGap = 8;
  const barsTotalW = series.length * barSlotW + Math.max(0, series.length - 1) * barGap;
  const barsStartX = Math.max(0, (avgAreaW - barsTotalW) / 2);

  return (
    <div className="relative w-full">
      <svg
        viewBox={`0 0 ${svgW} ${svgH}`}
        className="w-full h-auto overflow-visible select-none"
        role="img"
        aria-label="Multi-series broadcast attention timeline"
        onMouseLeave={() => setHoverIdx(null)}
      >
        {/* Left Average Summary Bars — optically locked to exact chart y=0 baseline */}
        <line x1={0} y1={zeroY} x2={avgAreaW} y2={zeroY} stroke="#c5ced4" strokeWidth={1} />
        {series.map((s, sIdx) => {
          const val = avgVals[sIdx];
          const x = barsStartX + sIdx * (barSlotW + barGap);
          let barY = baselineY;
          let barH = 4;
          if (isStance) {
            const halfH = plotH / 2;
            barH = Math.max(4, (Math.abs(val) / 100) * halfH);
            barY = val >= 0 ? zeroY - barH : zeroY;
          } else {
            barH = Math.max(4, (val / maxAvgAbs) * (plotH - 24));
            barY = baselineY - barH;
          }
          const lbl = metric === "index" ? String(val) : isStance ? `${val > 0 ? "+" : ""}${val}` : `${val}%`;
          return (
            <g key={`avg-${s.id}`}>
              {!isStance && <rect x={x} y={padT + 24} width={barSlotW} height={plotH - 24} rx={4} fill="#f6f8f9" />}
              <rect x={x} y={barY} width={barSlotW} height={barH} rx={4} fill={s.color} />
              <text
                x={x + barSlotW / 2}
                y={isStance && val < 0 ? barY + barH + 14 : barY - 8}
                textAnchor="middle"
                fill="#1b2024"
                fontSize={12}
                fontFamily="IBM Plex Mono, monospace"
                fontWeight={500}
              >
                {lbl}
              </text>
            </g>
          );
        })}
        <text x={avgAreaW / 2} y={svgH - 8} textAnchor="middle" fill="#59636a" fontSize={12} fontWeight={500}>
          {isStance ? "Net Avg" : "Average"}
        </text>

        {/* Gridlines & Y-Axis Ticks */}
        {yTicks.map((val) => {
          const y = padT + ((maxY - val) / rangeY) * plotH;
          const isZero = Math.abs(val) < 1e-6;
          const tickLbl =
            metric === "index"
              ? String(Math.round(val))
              : isStance
                ? `${val > 0 ? "+" : ""}${Math.round(val)}`
                : `${val.toFixed(maxY < 2 ? 2 : 1)}%`;
          return (
            <g key={`tick-${val}`}>
              <line
                x1={plotL}
                y1={y}
                x2={svgW - plotR}
                y2={y}
                stroke={isZero ? "#c5ced4" : "#e3e8ec"}
                strokeWidth={1}
              />
              <text
                x={plotL - 12}
                y={y + 4}
                textAnchor="end"
                fill="#59636a"
                fontSize={12}
                fontFamily="IBM Plex Mono, monospace"
              >
                {tickLbl}
              </text>
            </g>
          );
        })}

        {/* X-Axis Labels */}
        {[0, Math.floor((buckets.length - 1) / 2), buckets.length - 1].map((bIdx) => (
          <text
            key={`x-${bIdx}`}
            x={plotL + (bIdx / Math.max(1, buckets.length - 1)) * plotW}
            y={svgH - 8}
            textAnchor={bIdx === 0 ? "start" : bIdx === buckets.length - 1 ? "end" : "middle"}
            fill="#59636a"
            fontSize={12}
          >
            {fmtLbl(buckets[bIdx])}
          </text>
        ))}

        {/* Pinned Selection Column Wash */}
        {selectedBucketIdx !== null && buckets[selectedBucketIdx] && (
          <g>
            <rect
              x={
                plotL +
                (selectedBucketIdx / Math.max(1, buckets.length - 1)) * plotW -
                Math.max(8, plotW / Math.max(2, buckets.length) / 2)
              }
              y={padT}
              width={Math.max(16, plotW / Math.max(2, buckets.length))}
              height={plotH}
              fill="#e8f8f7"
            />
            <line
              x1={plotL + (selectedBucketIdx / Math.max(1, buckets.length - 1)) * plotW}
              y1={padT}
              x2={plotL + (selectedBucketIdx / Math.max(1, buckets.length - 1)) * plotW}
              y2={baselineY}
              stroke="#0b7c76"
              strokeWidth={1.5}
            />
          </g>
        )}

        {/* Monotone Series Curves */}
        {series.map((s) => {
          const coords = s.timeline.map((pt, idx) => {
            const rawVal =
              metric === "index" ? pt.index_0_100 : isStance ? pt.net_stance_score : pt.airtime_share_pct;
            const clamped = Math.max(minY, Math.min(maxY, rawVal));
            return {
              x: plotL + (idx / Math.max(1, buckets.length - 1)) * plotW,
              y: padT + ((maxY - clamped) / rangeY) * plotH,
            };
          });
          return (
            <g key={s.id}>
              <path
                d={buildMonotonePath(coords)}
                fill="none"
                stroke={s.color}
                strokeWidth={2.5}
                strokeLinecap="round"
                strokeLinejoin="round"
              />
              {activeIdx !== null && coords[activeIdx] && (
                <circle
                  cx={coords[activeIdx].x}
                  cy={coords[activeIdx].y}
                  r={5}
                  fill={s.color}
                  stroke="#ffffff"
                  strokeWidth={2}
                />
              )}
            </g>
          );
        })}

        {/* Hover Vertical Hairline */}
        {hoverIdx !== null && hoverIdx !== selectedBucketIdx && (
          <line
            x1={plotL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW}
            y1={padT}
            x2={plotL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW}
            y2={baselineY}
            stroke="#8d98a0"
            strokeDasharray="3 3"
            strokeWidth={1}
          />
        )}

        {/* Interactive Clickable Hit Slices */}
        {buckets.map((bIso, idx) => {
          const sliceW = plotW / Math.max(1, buckets.length);
          const cx = plotL + (idx / Math.max(1, buckets.length - 1)) * plotW;
          return (
            <rect
              key={bIso}
              x={Math.max(plotL, cx - sliceW / 2)}
              y={padT}
              width={sliceW}
              height={plotH}
              fill="transparent"
              className="cursor-pointer"
              onMouseEnter={() => setHoverIdx(idx)}
              onClick={() => onSelectBucket?.(selectedBucketIdx === idx ? null : idx)}
            />
          );
        })}
      </svg>

      {/* Clean Floating Readout */}
      {hoverIdx !== null && buckets[hoverIdx] && (
        <div
          style={{ boxShadow: "var(--shadow-overlay)" }}
          className="pointer-events-none absolute right-2 top-0 rounded-xl border border-[#e3e8ec] bg-white px-4 py-3 type-meta space-y-2"
        >
          <div className="flex items-center justify-between gap-4 text-[#1b2024] font-semibold">
            <span>{fmtLbl(buckets[hoverIdx])}</span>
            <span className="type-mono font-normal text-[#59636a]">
              N={series[0]?.timeline[hoverIdx]?.segments_n ?? 0}
            </span>
          </div>
          <div className="space-y-1">
            {series.map((s) => {
              const pt = s.timeline[hoverIdx];
              if (!pt) return null;
              const valStr =
                metric === "index"
                  ? `${pt.index_0_100}`
                  : isStance
                    ? `${pt.net_stance_score > 0 ? "+" : ""}${pt.net_stance_score}`
                    : `${pt.airtime_share_pct}%`;
              return (
                <div key={s.id} className="flex items-center justify-between gap-6">
                  <span className="flex items-center gap-2 truncate text-[#40494f]">
                    <span className="h-2 w-2 rounded-full shrink-0" style={{ backgroundColor: s.color }} />
                    <span className="max-w-[160px] truncate">{s.label}</span>
                  </span>
                  <span className="type-mono font-semibold text-[#1b2024]">
                    {valStr} <span className="font-normal text-[#59636a]">({pt.hits_k})</span>
                  </span>
                </div>
              );
            })}
          </div>
          {onSelectBucket && <div className="pt-1 text-[#59636a]">Click bucket to filter quotes</div>}
        </div>
      )}
    </div>
  );
}
