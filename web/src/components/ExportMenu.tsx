import { Popover } from "@base-ui/react/popover";
import { Code2, Copy, Database, Download, FileSpreadsheet, FileText, Radio } from "lucide-react";
import { toast } from "sonner";
import { api, buildPanelExportUrl, buildUtterancesExportUrl } from "../api";

export function ExportMenu({
  queries = [],
  missionIds = [],
  hoursBack = 24,
  basketId,
  countries,
  languages,
  compact = false,
  label = "Export",
  onExportMarkdownDossier,
}: {
  queries?: string[];
  missionIds?: string[];
  hoursBack?: number;
  basketId?: string;
  countries?: string;
  languages?: string;
  compact?: boolean;
  label?: string;
  onExportMarkdownDossier?: () => void;
}) {
  const panelUrl = (format: "parquet" | "csv" | "ndjson") =>
    buildPanelExportUrl({ queries, hoursBack, basketId, countries, languages, format });
  const quotesUrl = (format: "parquet" | "csv" | "ndjson") =>
    buildUtterancesExportUrl({ missionIds, hoursBack: Math.max(hoursBack, 168), format });

  const triggerDownload = (url: string, downloadName?: string) => {
    const a = document.createElement("a");
    a.href = url;
    a.rel = "noopener";
    if (downloadName) a.download = downloadName;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  const copyText = (text: string, msg: string) => {
    navigator.clipboard.writeText(text);
    toast.success(msg);
  };

  const downloadCodebook = async () => {
    const cb = await api.getCodebook(queries);
    const url = URL.createObjectURL(new Blob([JSON.stringify(cb, null, 2)], { type: "application/json;charset=utf-8" }));
    triggerDownload(url, "subcarrier_codebook.json");
    URL.revokeObjectURL(url);
  };

  const sections = [
    {
      title: "Time-Series Panel (Denominated)",
      items: [
        { icon: Database, color: "text-emerald-400", label: "Download Parquet", ext: ".parquet", onClick: () => triggerDownload(panelUrl("parquet")) },
        { icon: FileSpreadsheet, color: "text-sky-400", label: "Download Tidy CSV", ext: ".csv", onClick: () => triggerDownload(panelUrl("csv")) },
      ],
    },
    {
      title: "Coded Quotes Corpus (NLP / Survey)",
      items: [
        { icon: Database, color: "text-emerald-400", label: "Quotes Corpus (Parquet)", ext: ".parquet", onClick: () => triggerDownload(quotesUrl("parquet")) },
        { icon: FileSpreadsheet, color: "text-sky-400", label: "Quotes Corpus (Tidy CSV)", ext: ".csv", onClick: () => triggerDownload(quotesUrl("csv")) },
        { icon: Code2, color: "text-zinc-400", label: "Streaming NDJSON", ext: ".ndjson", onClick: () => triggerDownload(quotesUrl("ndjson")) },
      ],
    },
    {
      title: "Codebook & Live Connectors",
      items: [
        {
          icon: Copy,
          color: "text-zinc-400",
          label: "Copy Python (Polars) Loader",
          onClick: () =>
            copyText(
              `import polars as pl\npanel = pl.read_parquet("${panelUrl("parquet")}")\nquotes = pl.read_parquet("${quotesUrl("parquet")}")\nprint(panel.head())`,
              "Copied Python (Polars / Parquet) loader"
            ),
        },
        {
          icon: Copy,
          color: "text-zinc-400",
          label: "Copy R (arrow) Loader",
          onClick: () =>
            copyText(
              `library(arrow)\nlibrary(dplyr)\npanel <- read_parquet("${panelUrl("parquet")}")\nquotes <- read_parquet("${quotesUrl("parquet")}")`,
              "Copied R (arrow / tidyverse) loader"
            ),
        },
        {
          icon: Radio,
          color: "text-emerald-400",
          label: "Copy Live SSE Stream URL",
          onClick: () =>
            copyText(
              `${window.location.origin}/api/events/stream${missionIds.length === 1 ? `?watch_id=${encodeURIComponent(missionIds[0])}` : ""}`,
              "Copied live resumable SSE stream URL"
            ),
        },
        { icon: FileText, color: "text-zinc-400", label: "Download Variable Codebook", ext: ".json", onClick: downloadCodebook },
        ...(onExportMarkdownDossier
          ? [{ icon: FileText, color: "text-amber-300", label: "Executive Brief Dossier", ext: ".md", onClick: onExportMarkdownDossier }]
          : []),
      ],
    },
  ];

  return (
    <Popover.Root>
      <Popover.Trigger
        onClick={(e) => e.stopPropagation()}
        title="Export statistical datasets & live streams"
        className={
          compact
            ? "inline-flex items-center justify-center rounded-lg p-1.5 text-zinc-400 transition hover:bg-white/[0.07] hover:text-white"
            : "inline-flex items-center gap-1.5 rounded-full border border-white/[0.1] bg-white/[0.04] px-3.5 py-1.5 text-xs font-medium text-zinc-200 transition hover:border-white/[0.18] hover:bg-white/[0.08] hover:text-white"
        }
      >
        <Download className="h-3.5 w-3.5" />
        {!compact && <span>{label}</span>}
      </Popover.Trigger>

      <Popover.Portal>
        <Popover.Positioner sideOffset={6} align="end" className="z-50">
          <Popover.Popup
            onClick={(e) => e.stopPropagation()}
            className="w-72 rounded-2xl border border-white/[0.11] bg-[#17171d] p-1.5 text-xs text-zinc-200 shadow-2xl shadow-black/80 outline-none"
          >
            {sections.map((sec, sIdx) => (
              <div key={sec.title}>
                {sIdx > 0 && <div className="my-1 border-t border-white/[0.06]" />}
                <div className="px-2.5 py-1.5 text-[11px] font-medium text-zinc-500">{sec.title}</div>
                {sec.items.map((it) => {
                  const Icon = it.icon;
                  return (
                    <button
                      key={it.label}
                      type="button"
                      onClick={it.onClick}
                      className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
                    >
                      <span className="flex items-center gap-2">
                        <Icon className={`h-3.5 w-3.5 ${it.color}`} />
                        <span>{it.label}</span>
                      </span>
                      {it.ext && <span className="font-mono text-[10px] text-zinc-500">{it.ext}</span>}
                    </button>
                  );
                })}
              </div>
            ))}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
