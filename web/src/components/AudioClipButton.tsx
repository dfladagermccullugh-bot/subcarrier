import { Pause, Volume2, VolumeX } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function AudioClipButton({ url, label = "Play Proof" }: { url: string | null; label?: string }) {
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
        title="Ephemeral audio clip rotated out of ring buffer"
        className="inline-flex items-center gap-1 rounded-md border border-zinc-800 bg-zinc-900/50 px-2 py-0.5 text-[11px] text-zinc-500"
      >
        <VolumeX className="h-3 w-3" />
        <span>Clip Rotated</span>
      </span>
    );
  }

  const toggle = () => {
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
      className={`inline-flex items-center gap-1.5 rounded-md border px-2 py-0.5 text-xs font-medium transition ${
        playing
          ? "border-emerald-500/60 bg-emerald-500/20 text-emerald-300"
          : "border-zinc-700/80 bg-zinc-900/90 text-zinc-300 hover:border-zinc-500 hover:text-white"
      }`}
    >
      {playing ? <Pause className="h-3 w-3" /> : <Volume2 className="h-3 w-3 text-emerald-400" />}
      <span>{playing ? "Playing..." : label}</span>
    </button>
  );
}
