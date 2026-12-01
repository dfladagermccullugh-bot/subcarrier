import { PreviewCard } from "@base-ui/react/preview-card";
import { Radio } from "lucide-react";
import { useMemo } from "react";
import { Streamdown } from "streamdown";
import type { SignalHit } from "../types";
import { formatTimeAgo, sentimentToneLabel } from "../utils/format";
import { AudioClipButton } from "./AudioClipButton";

export function EditorialBrief({
  markdown,
  hits = [],
}: {
  markdown: string;
  hits?: SignalHit[];
}) {
  // Group captured hits by outlet so readers can hover any cited source chip
  // to inspect verbatim proof + play audio inline without losing reading focus.
  const outletSources = useMemo(() => {
    const byChannel = new Map<
      string,
      { channelName: string; country: string; count: number; latestHit: SignalHit }
    >();
    for (const h of hits) {
      if (!h.channel_name) continue;
      const existing = byChannel.get(h.channel_name);
      if (!existing) {
        byChannel.set(h.channel_name, {
          channelName: h.channel_name,
          country: h.country,
          count: 1,
          latestHit: h,
        });
      } else {
        existing.count += 1;
      }
    }
    return Array.from(byChannel.values()).slice(0, 6);
  }, [hits]);

  if (!markdown) return null;

  return (
    <div className="space-y-4">
      <div className="editorial-prose">
        <Streamdown mode="static" controls={false}>
          {markdown}
        </Streamdown>
      </div>

      {outletSources.length > 0 && (
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          <span className="mr-1 text-[11px] font-medium text-zinc-500">Cited sources:</span>
          {outletSources.map((src) => {
            const tone = sentimentToneLabel(src.latestHit.sentiment, src.latestHit.stance);
            return (
              <PreviewCard.Root key={src.channelName}>
                <PreviewCard.Trigger
                  delay={120}
                  closeDelay={140}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-xs text-zinc-300 transition hover:border-emerald-400/40 hover:bg-white/[0.06] hover:text-white"
                >
                  <Radio className="h-3 w-3 text-emerald-400/80" />
                  <span>{src.channelName}</span>
                  {src.country && <span className="text-[11px] text-zinc-500">{src.country}</span>}
                  {src.count > 1 && (
                    <span className="rounded-full bg-white/[0.07] px-1.5 text-[11px] tabular-nums text-zinc-400">
                      {src.count}
                    </span>
                  )}
                </PreviewCard.Trigger>

                <PreviewCard.Portal>
                  <PreviewCard.Positioner sideOffset={8} className="z-50">
                    <PreviewCard.Popup className="w-80 rounded-xl border border-white/[0.11] bg-[#18181d] p-3.5 shadow-2xl shadow-black/70 outline-none">
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-1.5 font-medium text-white">
                          <span>{src.channelName}</span>
                          {src.country && (
                            <span className="rounded bg-white/[0.07] px-1.5 py-0.5 text-[11px] font-normal text-zinc-400">
                              {src.country}
                            </span>
                          )}
                        </div>
                        <span className="text-[11px] text-zinc-500">
                          {formatTimeAgo(src.latestHit.created_at)}
                        </span>
                      </div>

                      <p className="mt-2.5 border-l-2 border-emerald-400/60 pl-2.5 text-xs leading-relaxed text-zinc-200">
                        “{src.latestHit.verified_quote}”
                      </p>

                      <div className="mt-3 flex items-center justify-between gap-2 border-t border-white/[0.06] pt-2.5">
                        <span className={`text-[11px] ${tone.cls}`}>
                          {tone.label} · {src.count} quote{src.count === 1 ? "" : "s"}
                        </span>
                        <AudioClipButton url={src.latestHit.audio_url} label="Listen" />
                      </div>
                    </PreviewCard.Popup>
                  </PreviewCard.Positioner>
                </PreviewCard.Portal>
              </PreviewCard.Root>
            );
          })}
        </div>
      )}
    </div>
  );
}
