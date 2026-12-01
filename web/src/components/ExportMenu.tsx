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
  const triggerDownload = (url: string) => {
    const a = document.createElement("a");
    a.href = url;
    a.rel = "noopener";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
  };

  const copyPythonSnippet = () => {
    const panelUrl = buildPanelExportUrl({
      queries,
      hoursBack,
      basketId,
      countries,
      languages,
      format: "parquet",
    });
    const quotesUrl = buildUtterancesExportUrl({
      missionIds,
      hoursBack: Math.max(hoursBack, 168),
      format: "parquet",
    });
    const code = [
      "import polars as pl",
      `panel = pl.read_parquet("${panelUrl}")`,
      `quotes = pl.read_parquet("${quotesUrl}")`,
      "print(panel.head())",
    ].join("\n");
    navigator.clipboard.writeText(code);
    toast.success("Copied Python (Polars / Parquet) loader");
  };

  const copyRSnippet = () => {
    const panelUrl = buildPanelExportUrl({
      queries,
      hoursBack,
      basketId,
      countries,
      languages,
      format: "parquet",
    });
    const quotesUrl = buildUtterancesExportUrl({
      missionIds,
      hoursBack: Math.max(hoursBack, 168),
      format: "parquet",
    });
    const code = [
      "library(arrow)",
      "library(dplyr)",
      `panel <- read_parquet("${panelUrl}")`,
      `quotes <- read_parquet("${quotesUrl}")`,
    ].join("\n");
    navigator.clipboard.writeText(code);
    toast.success("Copied R (arrow / tidyverse) loader");
  };

  const copySseUrl = () => {
    const watchFilter = missionIds.length === 1 ? `?watch_id=${encodeURIComponent(missionIds[0])}` : "";
    const url = `${window.location.origin}/api/events/stream${watchFilter}`;
    navigator.clipboard.writeText(url);
    toast.success("Copied live resumable SSE stream URL");
  };

  const downloadCodebook = async () => {
    const cb = await api.getCodebook(queries);
    const blob = new Blob([JSON.stringify(cb, null, 2)], {
      type: "application/json;charset=utf-8",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "subcarrier_codebook.json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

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
            <div className="px-2.5 py-1.5 text-[11px] font-medium text-zinc-500">
              Time-Series Panel (Denominated)
            </div>
            <button
              type="button"
              onClick={() =>
                triggerDownload(
                  buildPanelExportUrl({
                    queries,
                    hoursBack,
                    basketId,
                    countries,
                    languages,
                    format: "parquet",
                  })
                )
              }
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Database className="h-3.5 w-3.5 text-emerald-400" />
                <span>Download Parquet</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.parquet</span>
            </button>

            <button
              type="button"
              onClick={() =>
                triggerDownload(
                  buildPanelExportUrl({
                    queries,
                    hoursBack,
                    basketId,
                    countries,
                    languages,
                    format: "csv",
                  })
                )
              }
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <FileSpreadsheet className="h-3.5 w-3.5 text-sky-400" />
                <span>Download Tidy CSV</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.csv</span>
            </button>

            <div className="my-1 border-t border-white/[0.06]" />
            <div className="px-2.5 py-1.5 text-[11px] font-medium text-zinc-500">
              Coded Quotes Corpus (NLP / Survey)
            </div>

            <button
              type="button"
              onClick={() =>
                triggerDownload(
                  buildUtterancesExportUrl({
                    missionIds,
                    hoursBack: Math.max(hoursBack, 168),
                    format: "parquet",
                  })
                )
              }
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Database className="h-3.5 w-3.5 text-emerald-400" />
                <span>Quotes Corpus (Parquet)</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.parquet</span>
            </button>

            <button
              type="button"
              onClick={() =>
                triggerDownload(
                  buildUtterancesExportUrl({
                    missionIds,
                    hoursBack: Math.max(hoursBack, 168),
                    format: "csv",
                  })
                )
              }
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <FileSpreadsheet className="h-3.5 w-3.5 text-sky-400" />
                <span>Quotes Corpus (Tidy CSV)</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.csv</span>
            </button>

            <button
              type="button"
              onClick={() =>
                triggerDownload(
                  buildUtterancesExportUrl({
                    missionIds,
                    hoursBack: Math.max(hoursBack, 168),
                    format: "ndjson",
                  })
                )
              }
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Code2 className="h-3.5 w-3.5 text-zinc-400" />
                <span>Streaming NDJSON</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.ndjson</span>
            </button>

            <div className="my-1 border-t border-white/[0.06]" />
            <div className="px-2.5 py-1.5 text-[11px] font-medium text-zinc-500">
              Codebook & Live Connectors
            </div>

            <button
              type="button"
              onClick={copyPythonSnippet}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Copy className="h-3.5 w-3.5 text-zinc-400" />
                <span>Copy Python (Polars) Loader</span>
              </span>
            </button>

            <button
              type="button"
              onClick={copyRSnippet}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Copy className="h-3.5 w-3.5 text-zinc-400" />
                <span>Copy R (arrow) Loader</span>
              </span>
            </button>

            <button
              type="button"
              onClick={copySseUrl}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <Radio className="h-3.5 w-3.5 text-emerald-400" />
                <span>Copy Live SSE Stream URL</span>
              </span>
            </button>

            <button
              type="button"
              onClick={downloadCodebook}
              className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
            >
              <span className="flex items-center gap-2">
                <FileText className="h-3.5 w-3.5 text-zinc-400" />
                <span>Download Variable Codebook</span>
              </span>
              <span className="font-mono text-[10px] text-zinc-500">.json</span>
            </button>

            {onExportMarkdownDossier && (
              <button
                type="button"
                onClick={onExportMarkdownDossier}
                className="flex w-full items-center justify-between rounded-lg px-2.5 py-2 text-left transition hover:bg-white/[0.07]"
              >
                <span className="flex items-center gap-2">
                  <FileText className="h-3.5 w-3.5 text-amber-300" />
                  <span>Executive Brief Dossier</span>
                </span>
                <span className="font-mono text-[10px] text-zinc-500">.md</span>
              </button>
            )}
          </Popover.Popup>
        </Popover.Positioner>
      </Popover.Portal>
    </Popover.Root>
  );
}
