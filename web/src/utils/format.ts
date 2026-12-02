import type { BaselineMovement } from "../types";

export function formatTimeAgo(iso: string | null | undefined): string {
  if (!iso) return "";
  const ts = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : `${iso}Z`).getTime();
  if (Number.isNaN(ts)) return "";
  const s = Math.max(0, Math.floor((Date.now() - ts) / 1000));
  if (s < 20) return "just now";
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export function regimeMeta(b?: BaselineMovement): {
  label: string;
  shortLabel: string;
  dotClass: string;
  pillClass: string;
  direction: "up" | "down" | "flat";
} {
  if (!b) return { label: "Calibrating", shortLabel: "Calibrating", dotClass: "bg-zinc-600", pillClass: "text-zinc-400 bg-white/[0.04] border-white/[0.07]", direction: "flat" };
  const fc = b.fold_change;
  const map = {
    breakout: { label: `Breakout · ${fc}× usual`, shortLabel: "Breakout", dotClass: "bg-amber-400", pillClass: "text-amber-200 bg-amber-500/15 border-amber-400/30", direction: "up" as const },
    surging: { label: `Surging · ${fc}× usual`, shortLabel: "Surging", dotClass: "bg-amber-400", pillClass: "text-amber-200 bg-amber-500/12 border-amber-400/25", direction: "up" as const },
    elevated: { label: `Elevated · ${fc}× usual`, shortLabel: "Elevated", dotClass: "bg-emerald-400", pillClass: "text-emerald-300 bg-emerald-500/12 border-emerald-400/25", direction: "up" as const },
    cooling: { label: "Cooling", shortLabel: "Cooling", dotClass: "bg-sky-400", pillClass: "text-sky-300 bg-sky-500/10 border-sky-400/20", direction: "down" as const },
    steady: { label: "Steady", shortLabel: "Steady", dotClass: "bg-emerald-400/80", pillClass: "text-zinc-300 bg-white/[0.04] border-white/[0.08]", direction: "flat" as const },
    quiet: { label: "Quiet", shortLabel: "Quiet", dotClass: "bg-zinc-600", pillClass: "text-zinc-400 bg-white/[0.03] border-white/[0.06]", direction: "flat" as const },
  };
  return map[b.regime_state] || map.quiet;
}

export function sentimentToneLabel(sentiment: string, stance: string): { label: string; cls: string } {
  const s = (sentiment || "").toLowerCase(), st = (stance || "").toLowerCase();
  if (st === "supportive") return { label: "Supportive", cls: "text-emerald-300/90" };
  if (st === "critical") return { label: "Critical", cls: "text-amber-300/90" };
  if (st === "skeptical") return { label: "Skeptical", cls: "text-amber-200/80" };
  if (s === "positive") return { label: "Supportive", cls: "text-emerald-300/90" };
  if (s === "negative" || s === "alarmed") return { label: "Critical", cls: "text-amber-300/90" };
  return { label: "Neutral", cls: "text-zinc-400" };
}
