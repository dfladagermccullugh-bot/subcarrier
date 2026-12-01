import { ArrowUpRight, Compass, GitCompare, History, PlusCircle, Radio } from "lucide-react";
import type { DiscoverySuggestion } from "../types";

function iconForKind(kind: DiscoverySuggestion["kind"]) {
  switch (kind) {
    case "framing":
      return <GitCompare className="h-3.5 w-3.5 text-emerald-400/90" />;
    case "spinoff":
      return <PlusCircle className="h-3.5 w-3.5 text-sky-400/90" />;
    case "rescan":
      return <History className="h-3.5 w-3.5 text-amber-300/90" />;
    case "coverage":
      return <Radio className="h-3.5 w-3.5 text-emerald-400/90" />;
    default:
      return <Compass className="h-3.5 w-3.5 text-zinc-300" />;
  }
}

export function DiscoveryPills({
  suggestions,
  busy,
  onSelect,
}: {
  suggestions?: DiscoverySuggestion[];
  busy?: boolean;
  onSelect: (suggestion: DiscoverySuggestion) => void;
}) {
  if (!suggestions || suggestions.length === 0) return null;

  return (
    <div className="space-y-2">
      <div className="text-xs font-medium text-zinc-500">Explore next</div>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        {suggestions.slice(0, 4).map((s) => (
          <button
            key={s.id}
            type="button"
            disabled={busy}
            onClick={() => onSelect(s)}
            className="group flex items-start justify-between gap-3 rounded-xl border border-white/[0.07] bg-white/[0.02] px-3.5 py-2.5 text-left transition hover:border-white/[0.15] hover:bg-white/[0.045] disabled:opacity-50"
          >
            <div className="flex items-start gap-2.5 min-w-0">
              <span className="mt-0.5 shrink-0">{iconForKind(s.kind)}</span>
              <div className="min-w-0">
                <div className="truncate text-xs font-medium text-zinc-100 group-hover:text-white">
                  {s.label}
                </div>
                <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-zinc-400">
                  {s.description}
                </p>
              </div>
            </div>
            <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-600 transition group-hover:text-zinc-300" />
          </button>
        ))}
      </div>
    </div>
  );
}
