import { Pause, Play, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function AudioClipButton({
  url,
  label = "Listen",
}: {
  url: string | null;
  label?: string;
}) {
  const [playing, setPlaying] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    setPlaying(false);
    setUnavailable(false);
    if (audioRef.current) {
      audioRef.current.pause();
      audioRef.current = null;
    }
    return () => {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
    };
  }, [url]);

  if (!url) return null;

  if (unavailable) {
    return (
      <span
        title="Audio clip rotated out of rolling buffer"
        className="inline-flex items-center gap-1 rounded-full border border-white/[0.06] bg-white/[0.02] px-2.5 py-0.5 text-[11px] text-zinc-500"
      >
        <VolumeX className="h-3 w-3" />
        <span>Clip expired</span>
      </span>
    );
  }

  const toggle = (e: React.MouseEvent) => {
    e.stopPropagation();
    if (!audioRef.current) {
      const a = new Audio(url);
      a.onended = () => setPlaying(false);
      a.onerror = () => {
        setPlaying(false);
        setUnavailable(true);
      };
      audioRef.current = a;
    }
    if (playing) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      setPlaying(false);
    } else {
      audioRef.current
        .play()
        .then(() => setPlaying(true))
        .catch(() => {
          setPlaying(false);
          setUnavailable(true);
        });
    }
  };

  return (
    <button
      type="button"
      onClick={toggle}
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
        playing
          ? "border-emerald-400/50 bg-emerald-500/20 text-emerald-200"
          : "border-white/[0.09] bg-white/[0.04] text-zinc-200 hover:border-white/[0.18] hover:bg-white/[0.08] hover:text-white"
      }`}
    >
      {playing ? (
        <Pause className="h-3 w-3" />
      ) : (
        <Play className="h-3 w-3 fill-current text-emerald-400" />
      )}
      <span>{playing ? "Playing…" : label}</span>
    </button>
  );
}
