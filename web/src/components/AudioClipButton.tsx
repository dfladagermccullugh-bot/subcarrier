import { Pause, Volume2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

export function AudioClipButton({ url, label = "Play Proof" }: { url: string | null; label?: string }) {
  const [playing, setPlaying] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    return () => {
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current = null;
      }
    };
  }, []);

  if (!url) return null;

  const toggle = () => {
    if (!audioRef.current) {
      const a = new Audio(url);
      a.onended = () => setPlaying(false);
      a.onerror = () => setPlaying(false);
      audioRef.current = a;
    }
    if (playing) {
      audioRef.current.pause();
      audioRef.current.currentTime = 0;
      setPlaying(false);
    } else {
      audioRef.current.play().then(() => setPlaying(true)).catch(() => setPlaying(false));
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
