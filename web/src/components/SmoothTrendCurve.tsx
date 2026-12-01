import { useId, useState } from "react";
import type { BaselineTimelinePoint, ExploreComparisonResponse } from "../types";

function buildSmoothSvgPath(coords: { x: number; y: number }[]): string {
  if (coords.length === 0) return "";
  if (coords.length === 1) return `M ${coords[0].x} ${coords[0].y}`;
  let d = `M ${coords[0].x.toFixed(1)} ${coords[0].y.toFixed(1)}`;
  for (let i = 0; i < coords.length - 1; i++) {
    const p0 = coords[i];
    const p1 = coords[i + 1];
    const cx = ((p0.x + p1.x) / 2).toFixed(1);
    d += ` C ${cx} ${p0.y.toFixed(1)}, ${cx} ${p1.y.toFixed(1)}, ${p1.x.toFixed(1)} ${p1.y.toFixed(1)}`;
  }
  return d;
}

/**
 * Google-Trends "Trending Now" style compact 24h smooth area curve.
 */
export function MiniAreaCurve({
  timeline,
  color = "#10b981",
  muted = false,
  width = 132,
  height = 38,
}: {
  timeline?: BaselineTimelinePoint[];
  color?: string;
  muted?: boolean;
  width?: number;
  height?: number;
}) {
  const gradId = useId();
  const pts = timeline || [];
  if (pts.length === 0) {
    return <div style={{ width, height }} className="rounded bg-white/[0.02]" />;
  }

  const maxVal = Math.max(0.25, ...pts.map((p) => p.share_pct));
  const padX = 3;
  const padTop = 5;
  const padBot = 4;
  const plotW = width - padX * 2;
  const plotH = height - padTop - padBot;

  const coords = pts.map((p, idx) => ({
    x: padX + (idx / Math.max(1, pts.length - 1)) * plotW,
    y: padTop + plotH - (p.share_pct / maxVal) * plotH,
  }));

  const linePath = buildSmoothSvgPath(coords);
  const areaPath = `${linePath} L ${coords[coords.length - 1].x.toFixed(1)} ${(height - 2).toFixed(
    1
  )} L ${coords[0].x.toFixed(1)} ${(height - 2).toFixed(1)} Z`;

  const strokeColor = muted ? "#71717a" : color;

  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="overflow-visible shrink-0">
      <defs>
        <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={strokeColor} stopOpacity={muted ? 0.14 : 0.28} />
          <stop offset="100%" stopColor={strokeColor} stopOpacity={0.0} />
        </linearGradient>
      </defs>
      <path d={areaPath} fill={`url(#${gradId})`} />
      <path d={linePath} fill="none" stroke={strokeColor} strokeWidth={2} strokeLinecap="round" />
    </svg>
  );
}

/**
 * Google-Trends "Explore" multi-series interactive time-series chart
 * with left-side Average bar comparison and hover crosshair.
 */
export function MultiSeriesExploreChart({
  comparison,
  metric = "index",
}: {
  comparison: ExploreComparisonResponse;
  metric?: "index" | "share";
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const buckets = comparison.buckets_utc || [];
  const series = comparison.series || [];

  if (buckets.length === 0 || series.length === 0) {
    return (
      <div className="py-16 text-center text-sm text-zinc-500">
        Add a Watch or search term above to visualize live broadcast trends.
      </div>
    );
  }

  const maxY =
    metric === "index"
      ? 100
      : Math.max(0.5, comparison.peak_share_pct * 1.15);

  const svgW = 760;
  const svgH = 240;
  const padL = 44;
  const padR = 16;
  const padT = 16;
  const padB = 30;
  const plotW = svgW - padL - padR;
  const plotH = svgH - padT - padB;

  const gridTicks = [0, 0.25, 0.5, 0.75, 1];
  const maxAvg = Math.max(
    1,
    ...series.map((s) => (metric === "index" ? s.average_index : s.average_share_pct))
  );

  const formatBucketLabel = (iso: string) => {
    const d = new Date(iso);
    if (comparison.hours_back <= 24) {
      return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    }
    return d.toLocaleDateString([], { month: "short", day: "numeric" });
  };

  return (
    <div className="flex flex-col gap-6 md:flex-row md:items-end">
      {/* Left Average Bar Comparison (exact Google Trends Explore affordance) */}
      {series.length >= 1 && (
        <div className="flex shrink-0 flex-col items-center justify-end md:w-28 md:pb-6">
          <div className="flex h-36 items-end justify-center gap-2.5 px-3">
            {series.map((s) => {
              const val = metric === "index" ? s.average_index : s.average_share_pct;
              const barPct = Math.max(4, (val / maxAvg) * 100);
              return (
                <div key={s.id} className="flex flex-col items-center gap-1">
                  <span className="font-mono text-[11px] tabular-nums text-zinc-300">
                    {metric === "index" ? val : `${val}%`}
                  </span>
                  <div className="flex h-28 w-5 items-end rounded-t bg-white/[0.04]">
                    <div
                      style={{ height: `${barPct}%`, backgroundColor: s.color }}
                      className="w-full rounded-t transition-all"
                      title={`${s.label}: Average ${metric === "index" ? val : `${val}%`}`}
                    />
                  </div>
                </div>
              );
            })}
          </div>
          <span className="mt-2 text-[11px] text-zinc-500">Average</span>
        </div>
      )}

      {/* Main Multi-Series Curve */}
      <div className="relative flex-1 min-w-0">
        <svg
          viewBox={`0 0 ${svgW} ${svgH}`}
          className="w-full h-auto overflow-visible select-none"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Horizontal Reference Hairlines */}
          {gridTicks.map((t) => {
            const y = padT + plotH - t * plotH;
            const labelVal =
              metric === "index"
                ? Math.round(t * 100)
                : `${(t * maxY).toFixed(maxY < 2 ? 2 : 1)}%`;
            return (
              <g key={t}>
                <line
                  x1={padL}
                  y1={y}
                  x2={svgW - padR}
                  y2={y}
                  stroke="rgba(255,255,255,0.07)"
                  strokeWidth={1}
                />
                <text
                  x={padL - 8}
                  y={y + 3.5}
                  textAnchor="end"
                  className="fill-zinc-500 text-[10px] font-mono"
                >
                  {labelVal}
                </text>
              </g>
            );
          })}

          {/* X-Axis Labels (Start, Mid, End) */}
          {[0, Math.floor((buckets.length - 1) / 2), buckets.length - 1].map((bIdx) => {
            const x = padL + (bIdx / Math.max(1, buckets.length - 1)) * plotW;
            return (
              <text
                key={bIdx}
                x={x}
                y={svgH - 6}
                textAnchor={bIdx === 0 ? "start" : bIdx === buckets.length - 1 ? "end" : "middle"}
                className="fill-zinc-500 text-[10px]"
              >
                {formatBucketLabel(buckets[bIdx])}
              </text>
            );
          })}

          {/* Series Lines */}
          {series.map((s) => {
            const coords = s.timeline.map((pt, idx) => {
              const rawVal = metric === "index" ? pt.index_0_100 : pt.airtime_share_pct;
              return {
                x: padL + (idx / Math.max(1, buckets.length - 1)) * plotW,
                y: padT + plotH - (Math.min(maxY, rawVal) / maxY) * plotH,
              };
            });
            const d = buildSmoothSvgPath(coords);
            return (
              <g key={s.id}>
                <path
                  d={d}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={2.5}
                  strokeLinecap="round"
                />
                {hoverIdx !== null && coords[hoverIdx] && (
                  <circle
                    cx={coords[hoverIdx].x}
                    cy={coords[hoverIdx].y}
                    r={4.5}
                    fill={s.color}
                    stroke="#0d0d10"
                    strokeWidth={2}
                  />
                )}
              </g>
            );
          })}

          {/* Hover Crosshair Line */}
          {hoverIdx !== null && (
            <line
              x1={padL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW}
              y1={padT}
              x2={padL + (hoverIdx / Math.max(1, buckets.length - 1)) * plotW}
              y2={padT + plotH}
              stroke="rgba(255,255,255,0.22)"
              strokeDasharray="3 3"
              strokeWidth={1}
            />
          )}

          {/* Invisible Hover Hit Slices */}
          {buckets.map((bIso, idx) => {
            const sliceW = plotW / Math.max(1, buckets.length);
            const x = padL + idx * sliceW - sliceW / 2;
            return (
              <rect
                key={bIso}
                x={Math.max(padL, x)}
                y={padT}
                width={sliceW}
                height={plotH}
                fill="transparent"
                onMouseEnter={() => setHoverIdx(idx)}
              />
            );
          })}
        </svg>

        {/* Floating Tooltip Card on Hover */}
        {hoverIdx !== null && buckets[hoverIdx] && (
          <div className="pointer-events-none absolute right-3 top-2 rounded-xl border border-white/[0.12] bg-[#18181f]/95 px-3.5 py-2.5 text-xs shadow-xl backdrop-blur-md">
            <div className="mb-1.5 font-medium text-zinc-300">
              {formatBucketLabel(buckets[hoverIdx])} ·{" "}
              <span className="text-zinc-500">
                N={series[0]?.timeline[hoverIdx]?.segments_n ?? 0} TV segments
              </span>
            </div>
            <div className="space-y-1">
              {series.map((s) => {
                const pt = s.timeline[hoverIdx];
                if (!pt) return null;
                return (
                  <div key={s.id} className="flex items-center justify-between gap-4">
                    <span className="flex items-center gap-1.5 truncate text-zinc-200">
                      <span
                        className="h-2 w-2 rounded-full"
                        style={{ backgroundColor: s.color }}
                      />
                      <span className="max-w-[150px] truncate">{s.label}</span>
                    </span>
                    <span className="font-mono font-semibold text-white tabular-nums">
                      {metric === "index"
                        ? `${pt.index_0_100}`
                        : `${pt.airtime_share_pct}%`}{" "}
                      <span className="font-normal text-zinc-500">({pt.hits_k})</span>
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
