export function StanceBalanceBar({
  supportive,
  neutral,
  critical,
  netScore,
  compact = false,
}: {
  supportive: number;
  neutral: number;
  critical: number;
  netScore: number;
  compact?: boolean;
}) {
  const total = supportive + neutral + critical;
  if (total === 0) {
    return <span className="text-xs text-zinc-500">No coded quotes</span>;
  }

  const critPct = (critical / total) * 100;
  const neuPct = (neutral / total) * 100;
  const supPct = (supportive / total) * 100;

  const scoreLabel =
    netScore <= -20
      ? `Critical (${netScore})`
      : netScore >= 20
      ? `Supportive (+${netScore})`
      : `Balanced (${netScore > 0 ? `+${netScore}` : netScore})`;

  const scoreCls =
    netScore <= -20
      ? "text-amber-300"
      : netScore >= 20
      ? "text-emerald-300"
      : "text-zinc-300";

  if (compact) {
    return (
      <div className="space-y-1 min-w-[116px]">
        <div className={`text-xs font-medium tabular-nums ${scoreCls}`}>{scoreLabel}</div>
        <div className="flex h-1.5 w-28 overflow-hidden rounded-full bg-white/[0.06]">
          <div style={{ width: `${critPct}%` }} className="bg-amber-400/85" />
          <div style={{ width: `${neuPct}%` }} className="bg-zinc-500/80" />
          <div style={{ width: `${supPct}%` }} className="bg-emerald-400/85" />
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center justify-between text-xs">
        <span className="text-zinc-400">Net Broadcast Stance (−100 to +100)</span>
        <span className={`font-semibold tabular-nums ${scoreCls}`}>{scoreLabel}</span>
      </div>

      <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-white/[0.06]">
        <div
          style={{ width: `${critPct}%` }}
          className="bg-amber-400/85 transition-all"
          title={`Critical / Skeptical: ${critical} (${Math.round(critPct)}%)`}
        />
        <div
          style={{ width: `${neuPct}%` }}
          className="bg-zinc-500/80 transition-all"
          title={`Neutral Reporting: ${neutral} (${Math.round(neuPct)}%)`}
        />
        <div
          style={{ width: `${supPct}%` }}
          className="bg-emerald-400/85 transition-all"
          title={`Supportive: ${supportive} (${Math.round(supPct)}%)`}
        />
      </div>

      <div className="flex justify-between text-[11px] text-zinc-500 tabular-nums">
        <span>Critical {Math.round(critPct)}%</span>
        <span>Neutral {Math.round(neuPct)}%</span>
        <span>Supportive {Math.round(supPct)}%</span>
      </div>
    </div>
  );
}
