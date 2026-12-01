import type { BaselineMovement } from "../types";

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

  const w = size === "lg" ? 268 : 116;
  const h = size === "lg" ? 54 : 26;
  const gap = size === "lg" ? 3 : 2;
  const maxVal = Math.max(
    0.4,
    baseline.share_baseline_pct * 1.45,
    ...pts.map((p) => p.share_pct)
  );
  const baseY =
    h - Math.min(h - 3, Math.max(2, (baseline.share_baseline_pct / maxVal) * (h - 5)));
  const barW = Math.max(3, Math.floor((w - (pts.length - 1) * gap) / pts.length));

  const svg = (
    <svg
      width={w}
      height={h}
      viewBox={`0 0 ${w} ${h}`}
      className="overflow-visible shrink-0"
      aria-label="12-hour airtime share trend"
    >
      <line
        x1={0}
        y1={baseY}
        x2={w}
        y2={baseY}
        stroke="rgba(255,255,255,0.16)"
        strokeWidth={1}
        strokeDasharray="2 2"
      />
      {pts.map((pt, idx) => {
        const barH = pt.share_pct > 0 ? Math.max(3, (pt.share_pct / maxVal) * (h - 4)) : 1.5;
        const x = idx * (barW + gap);
        const y = h - barH;
        const aboveBase = pt.share_pct > baseline.share_baseline_pct * 1.35 && pt.hits > 0;
        const fill =
          pt.hits === 0
            ? "rgba(255,255,255,0.10)"
            : aboveBase
            ? "#34d399"
            : "#94a3b8";
        return (
          <rect
            key={pt.hour}
            x={x}
            y={y}
            width={barW}
            height={barH}
            rx={1.5}
            fill={fill}
          >
            <title>
              {new Date(pt.hour).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} ·{" "}
              {pt.share_pct}% airtime ({pt.hits} mentions / {pt.pulses} segments)
            </title>
          </rect>
        );
      })}
    </svg>
  );

  if (!onClick) return svg;

  return (
    <button
      type="button"
      onClick={onClick}
      title="Open 24h baseline math in Inspector (⌘I)"
      className="group inline-flex items-center gap-2 rounded-lg px-2 py-1 transition hover:bg-white/[0.05]"
    >
      {svg}
    </button>
  );
}
