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
  dotColor: string;
  textClass: string;
  isAnomaly: boolean;
  direction: "up" | "down" | "flat";
} {
  if (!b) {
    return {
      label: "Calibrating",
      shortLabel: "Calibrating",
      dotColor: "#c5ced4",
      textClass: "text-[#59636a]",
      isAnomaly: false,
      direction: "flat",
    };
  }
  const fc = b.fold_change;
  const map = {
    breakout: {
      label: `Breakout · ${fc}× usual`,
      shortLabel: "Breakout",
      dotColor: "#b45309",
      textClass: "text-[#b45309] font-semibold",
      isAnomaly: true,
      direction: "up" as const,
    },
    surging: {
      label: `Surging · ${fc}× usual`,
      shortLabel: "Surging",
      dotColor: "#b45309",
      textClass: "text-[#b45309] font-semibold",
      isAnomaly: true,
      direction: "up" as const,
    },
    elevated: {
      label: `Elevated · ${fc}× usual`,
      shortLabel: "Elevated",
      dotColor: "#0b7c76",
      textClass: "text-[#0b7c76] font-semibold",
      isAnomaly: true,
      direction: "up" as const,
    },
    cooling: {
      label: "Cooling",
      shortLabel: "Cooling",
      dotColor: "#637381",
      textClass: "text-[#59636a]",
      isAnomaly: false,
      direction: "down" as const,
    },
    steady: {
      label: "Steady",
      shortLabel: "Steady",
      dotColor: "#8d98a0",
      textClass: "text-[#59636a]",
      isAnomaly: false,
      direction: "flat" as const,
    },
    quiet: {
      label: "Quiet",
      shortLabel: "Quiet",
      dotColor: "#c5ced4",
      textClass: "text-[#59636a]",
      isAnomaly: false,
      direction: "flat" as const,
    },
  };
  return map[b.regime_state] || map.quiet;
}

export function sentimentToneLabel(sentiment: string, stance: string): { label: string; cls: string } {
  const s = (sentiment || "").toLowerCase();
  const st = (stance || "").toLowerCase();
  if (st === "supportive") return { label: "Supportive", cls: "text-[#0b7c76]" };
  if (st === "critical") return { label: "Critical", cls: "text-[#b45309]" };
  if (st === "skeptical") return { label: "Skeptical", cls: "text-[#b45309]" };
  if (s === "positive") return { label: "Supportive", cls: "text-[#0b7c76]" };
  if (s === "negative" || s === "alarmed") return { label: "Critical", cls: "text-[#b45309]" };
  return { label: "Neutral", cls: "text-[#59636a]" };
}
