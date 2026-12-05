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
  primary = false,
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
  primary?: boolean;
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
        { icon: Database, label: "Download Parquet", ext: ".parquet", onClick: () => triggerDownload(panelUrl("parquet")) },
        { icon: FileSpreadsheet, label: "Download Tidy CSV", ext: ".csv", onClick: () => triggerDownload(panelUrl("csv")) },
      ],
    },
    {
      title: "Coded Quotes Corpus",
      items: [
        { icon: Database, label: "Quotes Corpus (Parquet)", ext: ".parquet", onClick: () => triggerDownload(quotesUrl("parquet")) },
        { icon: FileSpreadsheet, label: "Quotes Corpus (Tidy CSV)", ext: ".csv", onClick: () => triggerDownload(quotesUrl("csv")) },
        { icon: Code2, label: "Streaming NDJSON", ext: ".ndjson", onClick: () => triggerDownload(quotesUrl("ndjson")) },
      ],
    },
    {
      title: "Codebook & Live Connectors",
      items: [
        {
          icon: Copy,
          label: "Copy Python (Polars) Loader",
          onClick: () =>
            copyText(
              `import polars as pl\npanel = pl.read_parquet("${panelUrl("parquet")}")\nquotes = pl.read_parquet("${quotesUrl("parquet")}")\nprint(panel.head())`,
              "Copied Python (Polars / Parquet) loader"
            ),
        },
        {
          icon: Copy,
          label: "Copy R (arrow) Loader",
          onClick: () =>
            copyText(
              `library(arrow)\nlibrary(dplyr)\npanel <- read_parquet("${panelUrl("parquet")}")\nquotes <- read_parquet("${quotesUrl("parquet")}")`,
              "Copied R (arrow / tidyverse) loader"
            ),
        },
        {
          icon: Radio,
          label: "Copy Live SSE Stream URL",
          onClick: () =>
            copyText(
              `${window.location.origin}/api/events/stream${missionIds.length === 1 ? `?watch_id=${encodeURIComponent(missionIds[0])}` : ""}`,
              "Copied live resumable SSE stream URL"
            ),
        },
        { icon: FileText, label: "Download Variable Codebook", ext: ".json", onClick: downloadCodebook },
        ...(onExportMarkdownDossier
          ? [{ icon: FileText, label: "Executive Brief Dossier", ext: ".md", onClick: onExportMarkdownDossier }]
          : []),
      ],
    },
  ];

  const triggerCls = compact
    ? "pressable inline-flex h-8 w-8 items-center justify-center rounded-lg text-[#59636a] hover:bg-[#edf1f3] hover:text-[#1b2024] cursor-pointer"
    : primary
      ? "pressable inline-flex h-10 items-center gap-2 rounded-lg bg-[#0b7c76] px-4 type-meta font-semibold text-white hover:bg-[#086560] cursor-pointer"
      : "pressable inline-flex h-10 items-center gap-2 rounded-lg border border-[#c5ced4] bg-white px-4 type-meta text-[#1b2024] hover:bg-[#edf1f3] hover:border-[#8d98a0] cursor-pointer";

  return (
    <Popover.Root>
      <Popover.Trigger onClick={(e) => e.stopPropagation()} title="Export statistical datasets & live streams" className={triggerCls}>
        <Download className="h-4 w-4" aria-hidden="true" />
        {!compact && <span>{label}</span>}
      </Popover.Trigger>

      <Popover.Portal>
        <Popover.Positioner sideOffset={8} align="end" className="z-50">
          <Popover.Popup
            onClick={(e) => e.stopPropagation()}
            style={{ boxShadow: "var(--shadow-overlay)" }}
            className="w-80 rounded-xl border border-[#e3e8ec] bg-white p-2 type-meta text-[#1b2024] outline-none"
          >
            {sections.map((sec, sIdx) => (
              <div key={sec.title}>
                {sIdx > 0 && <div className="my-2 border-t border-[#e3e8ec]" />}
                <div className="px-3 py-2 type-meta font-semibold text-[#59636a]">{sec.title}</div>
                {sec.items.map((it) => {
                  const Icon = it.icon;
                  return (
                    <button
                      key={it.label}
                      type="button"
                      onClick={it.onClick}
                      className="pressable flex w-full items-center justify-between rounded-lg px-3 py-2 text-left text-[#1b2024] hover:bg-[#f6f8f9] cursor-pointer"
                    >
                      <span className="flex items-center gap-2">
                        <Icon className="h-4 w-4 text-[#0b7c76]" aria-hidden="true" />
                        <span>{it.label}</span>
                      </span>
                      {it.ext && <span className="type-mono text-[#59636a]">{it.ext}</span>}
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
