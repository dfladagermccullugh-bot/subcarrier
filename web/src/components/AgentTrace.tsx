import { ChevronRight, Cpu, Loader2 } from "lucide-react";
import { useState } from "react";
import type { ToolEvent } from "../types";

function friendlyToolName(tool: string): string {
  switch (tool) {
    case "spawn_mission":
      return "Created Watch";
    case "search_live_transcripts":
      return "Searched live transcripts";
    case "get_mission_dossier":
      return "Read Watch dossier";
    case "list_missions":
      return "Checked active Watches";
    case "manage_streams":
      return "Updated TV channels";
    case "control_mission":
      return "Updated Watch state";
    case "get_system_pulse":
      return "Checked airwave status";
    default:
      return tool.replace(/_/g, " ");
  }
}

export function AgentTrace({
  events,
  liveStep,
}: {
  events?: ToolEvent[];
  liveStep?: ToolEvent | null;
}) {
  const [expanded, setExpanded] = useState(false);
  const completed = events || [];

  if (liveStep) {
    return (
      <div className="inline-flex items-center gap-2 rounded-lg border border-white/[0.07] bg-white/[0.03] px-3 py-1.5 text-xs text-zinc-300">
        <Loader2 className="h-3.5 w-3.5 animate-spin text-emerald-400" />
        <span>{friendlyToolName(liveStep.tool)}…</span>
      </div>
    );
  }

  if (completed.length === 0) return null;

  const summary =
    completed.length === 1
      ? completed[0].result_preview || friendlyToolName(completed[0].tool)
      : `${completed.length} agent actions · ${
          completed[completed.length - 1].result_preview ||
          friendlyToolName(completed[completed.length - 1].tool)
        }`;

  return (
    <div className="rounded-lg border border-white/[0.06] bg-white/[0.02] text-xs">
      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-zinc-400 transition hover:text-zinc-200"
      >
        <span className="inline-flex items-center gap-1.5 truncate">
          <Cpu className="h-3.5 w-3.5 shrink-0 text-emerald-400/80" />
          <span className="truncate">{summary}</span>
        </span>
        <ChevronRight
          className={`h-3.5 w-3.5 shrink-0 transition-transform ${expanded ? "rotate-90" : ""}`}
        />
      </button>

      {expanded && (
        <div className="border-t border-white/[0.06] px-3 py-2 space-y-1.5">
          {completed.map((ev, i) => (
            <div key={i} className="flex items-start justify-between gap-3 text-[11px] text-zinc-400">
              <div className="min-w-0">
                <span className="font-medium text-zinc-200">{friendlyToolName(ev.tool)}</span>
                {ev.result_preview && (
                  <span className="ml-1.5 text-zinc-400">— {ev.result_preview}</span>
                )}
              </div>
              <span className="shrink-0 font-mono text-[11px] text-zinc-500">{ev.tool}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
