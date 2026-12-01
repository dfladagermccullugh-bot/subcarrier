import type { BaselineMovement } from "../types";

export function formatTimeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const normalized = iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`;
  const ts = new Date(normalized).getTime();
  if (Number.isNaN(ts)) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (diffSec < 20) return "just now";
  if (diffSec < 60) return `${diffSec}s ago`;
  if (diffSec < 3600) return `${Math.floor(diffSec / 60)}m ago`;
  if (diffSec < 86400) return `${Math.floor(diffSec / 3600)}h ago`;
  return `${Math.floor(diffSec / 86400)}d ago`;
}

export function regimeMeta(b?: BaselineMovement): {
  label: string;
  shortLabel: string;
  dotClass: string;
  pillClass: string;
  direction: "up" | "down" | "flat";
} {
  if (!b) {
    return {
      label: "Calibrating",
      shortLabel: "Calibrating",
      dotClass: "bg-zinc-600",
      pillClass: "text-zinc-400 bg-white/[0.04] border-white/[0.07]",
      direction: "flat",
    };
  }
  switch (b.regime_state) {
    case "breakout":
      return {
        label: `Breakout · ${b.fold_change}× usual`,
        shortLabel: "Breakout",
        dotClass: "bg-amber-400",
        pillClass: "text-amber-200 bg-amber-500/15 border-amber-400/30",
        direction: "up",
      };
    case "surging":
      return {
        label: `Surging · ${b.fold_change}× usual`,
        shortLabel: "Surging",
        dotClass: "bg-amber-400",
        pillClass: "text-amber-200 bg-amber-500/12 border-amber-400/25",
        direction: "up",
      };
    case "elevated":
      return {
        label: `Elevated · ${b.fold_change}× usual`,
        shortLabel: "Elevated",
        dotClass: "bg-emerald-400",
        pillClass: "text-emerald-300 bg-emerald-500/12 border-emerald-400/25",
        direction: "up",
      };
    case "cooling":
      return {
        label: "Cooling",
        shortLabel: "Cooling",
        dotClass: "bg-sky-400",
        pillClass: "text-sky-300 bg-sky-500/10 border-sky-400/20",
        direction: "down",
      };
    case "steady":
      return {
        label: "Steady",
        shortLabel: "Steady",
        dotClass: "bg-emerald-400/80",
        pillClass: "text-zinc-300 bg-white/[0.04] border-white/[0.08]",
        direction: "flat",
      };
    default:
      return {
        label: "Quiet",
        shortLabel: "Quiet",
        dotClass: "bg-zinc-600",
        pillClass: "text-zinc-400 bg-white/[0.03] border-white/[0.06]",
        direction: "flat",
      };
  }
}

export function plainMovementSentence(b?: BaselineMovement, hitCount = 0): string {
  if (!b) {
    return hitCount > 0
      ? `${hitCount} verified mention${hitCount === 1 ? "" : "s"} captured`
      : "Listening for matching segments";
  }
  const windowPhrase = b.window_mode === "live_1h" ? "in the past hour" : "in the latest active hour";
  if (b.hits_1h === 0) {
    if (hitCount > 0) {
      return `Quiet ${windowPhrase} · ${hitCount} total mention${hitCount === 1 ? "" : "s"} on record`;
    }
    return b.pulses_1h > 0
      ? `No mentions across ${b.pulses_1h.toLocaleString()} broadcast segments ${windowPhrase}`
      : "Standing by for live broadcast segments";
  }
  const netWord = b.unique_channels_1h === 1 ? "1 network" : `${b.unique_channels_1h} networks`;
  return `${b.hits_1h} mention${b.hits_1h === 1 ? "" : "s"} across ${netWord} ${windowPhrase} (${b.share_1h_pct}% of airtime)`;
}

export function sentimentToneLabel(sentiment: string, stance: string): {
  label: string;
  cls: string;
} {
  const s = (sentiment || "").toLowerCase();
  const st = (stance || "").toLowerCase();
  if (st === "critical" || s === "negative" || s === "alarmed") {
    return { label: "Critical", cls: "text-amber-300/90" };
  }
  if (st === "skeptical") {
    return { label: "Skeptical", cls: "text-amber-200/80" };
  }
  if (st === "supportive" || s === "positive") {
    return { label: "Supportive", cls: "text-emerald-300/90" };
  }
  return { label: "Neutral", cls: "text-zinc-400" };
}
