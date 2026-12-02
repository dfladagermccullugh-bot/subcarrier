from __future__ import annotations

import io
import re
import shutil
import threading
import wave
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2

_HALLUCINATIONS = (
    "thank you for watching", "thanks for watching", "subtitles by amara", "amara.org",
    "please subscribe", "like and subscribe", "transcribed by", "captioned by",
    "all rights reserved", "copyright", "mbcニュース", "ご視聴ありがとうございました", "اشترك في القناة",
)
_FILLERS = frozenset({"you", "yeah", "yes", "mm-hmm", "mm hmm", "mm", "mhm", "uh-huh", "uh huh", "amen", "bye", "oh", "ah", "hmm", "music", "applause"})
_WORD_CLEAN_RE = re.compile(r"[^\w']+", re.UNICODE)
_CJK_RE = re.compile(r"[\u4E00-\u9FFF\u3040-\u30FF\uAC00-\uD7AF]")
_VAD_OPTS_CACHE: dict[float, VadOptions] = {}


@dataclass
class SpeechChunk:
    channel_id: str; wav_bytes: bytes; pcm_s16le: bytes
    t_start: datetime; t_end: datetime; duration_sec: float; speech_ratio: float


def pcm_to_wav_bytes(pcm_s16le: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(BYTES_PER_SAMPLE); wf.setframerate(sample_rate); wf.writeframes(pcm_s16le)
    return buf.getvalue()


def compute_speech_metrics(pcm_s16le: bytes, threshold: float = 0.35, sample_rate: int = SAMPLE_RATE) -> tuple[float, float]:
    even_len = len(pcm_s16le) - (len(pcm_s16le) % BYTES_PER_SAMPLE)
    if even_len < sample_rate * BYTES_PER_SAMPLE // 2:
        return 0.0, 0.0
    audio_f32 = np.frombuffer(memoryview(pcm_s16le)[:even_len], dtype=np.int16).astype(np.float32) * (1.0 / 32768.0)
    total = audio_f32.shape[0]
    opts = _VAD_OPTS_CACHE.get(threshold)
    if opts is None:
        opts = VadOptions(threshold=threshold, min_speech_duration_ms=250, min_silence_duration_ms=300, speech_pad_ms=150)
        _VAD_OPTS_CACHE[threshold] = opts
    spans = get_speech_timestamps(audio_f32, vad_options=opts, sampling_rate=sample_rate)
    if not spans:
        return 0.0, total / sample_rate
    speech = sum(max(0, s["end"] - s["start"]) for s in spans)
    return min(1.0, speech / max(1, total)), max(0.0, (total - spans[-1]["end"]) / sample_rate)


class StreamVADChunker:
    def __init__(
        self, channel_id: str, min_sec: float = 8.0, target_sec: float = 13.0, max_sec: float = 16.0,
        overlap_sec: float = 1.5, vad_threshold: float = 0.35, min_speech_ratio: float = 0.14, recheck_interval_sec: float = 1.5,
    ):
        self.channel_id = channel_id
        self.min_sec, self.target_sec, self.max_sec, self.overlap_sec = min_sec, target_sec, max_sec, overlap_sec
        self.vad_threshold, self.min_speech_ratio, self.recheck_interval_sec = vad_threshold, min_speech_ratio, max(0.25, recheck_interval_sec)
        self._carry_byte = bytearray()
        self._buffer = bytearray()
        self._buffer_start_time: Optional[datetime] = None
        self._last_emitted_start: Optional[datetime] = None
        self._next_vad_check_sec = self.target_sec
        self._scanned_samples = 0
        self._speech_samples = 0.0
        self._trailing_silence = 0.0
        self.vad_eval_count = 0

    @property
    def buffered_seconds(self) -> float:
        return len(self._buffer) / (SAMPLE_RATE * BYTES_PER_SAMPLE)

    def _scan_incremental_vad(self, target_samples: int) -> tuple[float, float]:
        if target_samples < SAMPLE_RATE // 2:
            return 0.0, 0.0
        if self._scanned_samples < target_samples:
            prev = self._scanned_samples
            new_n = target_samples - prev
            start_s = prev - (min(prev, int(0.35 * SAMPLE_RATE)) if prev > 0 else 0)
            tail_ratio, tail_sil = compute_speech_metrics(bytes(self._buffer[start_s * 2 : target_samples * 2]), threshold=self.vad_threshold)
            self.vad_eval_count += 1
            if prev == 0:
                self._speech_samples, self._trailing_silence = tail_ratio * target_samples, tail_sil
            else:
                self._speech_samples += tail_ratio * new_n
                self._trailing_silence = tail_sil if tail_ratio > 0.0 else (self._trailing_silence + new_n / SAMPLE_RATE)
            self._scanned_samples = target_samples
        return min(1.0, self._speech_samples / max(1, target_samples)), self._trailing_silence

    def feed_pcm(self, pcm_bytes: bytes, now: Optional[datetime] = None) -> list[SpeechChunk]:
        if not pcm_bytes:
            return []
        ts_now = now or datetime.now(timezone.utc)
        if ts_now.tzinfo is None:
            ts_now = ts_now.replace(tzinfo=timezone.utc)

        if self._carry_byte:
            pcm_bytes = bytes(self._carry_byte) + pcm_bytes
            self._carry_byte.clear()
        if len(pcm_bytes) % BYTES_PER_SAMPLE != 0:
            self._carry_byte.append(pcm_bytes[-1])
            pcm_bytes = pcm_bytes[:-1]
            if not pcm_bytes:
                return []

        if self._buffer_start_time is None:
            cand = ts_now - timedelta(seconds=len(pcm_bytes) / (SAMPLE_RATE * BYTES_PER_SAMPLE))
            self._buffer_start_time = max(cand, self._last_emitted_start + timedelta(milliseconds=1)) if self._last_emitted_start else cand

        self._buffer.extend(pcm_bytes)
        emitted: list[SpeechChunk] = []
        max_samples = int(self.max_sec * SAMPLE_RATE)
        overlap_bytes = int(self.overlap_sec * SAMPLE_RATE) * BYTES_PER_SAMPLE

        while self.buffered_seconds >= max(self.target_sec, self._next_vad_check_sec):
            win_samples = min(len(self._buffer) // BYTES_PER_SAMPLE, max_samples)
            win_bytes_len = win_samples * BYTES_PER_SAMPLE
            win_sec = win_samples / SAMPLE_RATE

            s_ratio, trail_sil = self._scan_incremental_vad(win_samples)
            if win_sec < self.max_sec and trail_sil < 0.28 and s_ratio >= self.min_speech_ratio:
                self._next_vad_check_sec = min(self.max_sec, win_sec + self.recheck_interval_sec)
                break

            self._next_vad_check_sec = self.target_sec
            t_start = self._buffer_start_time or (ts_now - timedelta(seconds=win_sec))
            if self._last_emitted_start is not None and t_start <= self._last_emitted_start:
                t_start = self._last_emitted_start + timedelta(milliseconds=1)

            if s_ratio >= self.min_speech_ratio:
                w_bytes = bytes(self._buffer[:win_bytes_len])
                emitted.append(SpeechChunk(self.channel_id, pcm_to_wav_bytes(w_bytes), w_bytes, t_start, t_start + timedelta(seconds=win_sec), win_sec, s_ratio))
                self._last_emitted_start = t_start
                adv = max(BYTES_PER_SAMPLE, win_bytes_len - overlap_bytes)
            else:
                adv = win_bytes_len

            del self._buffer[:adv]
            rem_s = len(self._buffer) // BYTES_PER_SAMPLE
            if rem_s > 0 and s_ratio >= self.min_speech_ratio and adv < win_bytes_len:
                self._scanned_samples = min(rem_s, win_samples - adv // BYTES_PER_SAMPLE)
                self._speech_samples = self._scanned_samples * s_ratio
                self._trailing_silence = min(trail_sil, self._scanned_samples / SAMPLE_RATE)
            else:
                self._scanned_samples, self._speech_samples, self._trailing_silence = 0, 0.0, 0.0

            if not self._buffer:
                self._buffer_start_time = None
            else:
                nxt = t_start + timedelta(seconds=adv / (SAMPLE_RATE * BYTES_PER_SAMPLE))
                ideal = ts_now - timedelta(seconds=self.buffered_seconds)
                if self.buffered_seconds <= self.max_sec and abs((nxt - ideal).total_seconds()) > 5.0:
                    self._buffer_start_time = max((self._last_emitted_start + timedelta(milliseconds=1)) if self._last_emitted_start else ideal, ideal)
                else:
                    self._buffer_start_time = nxt
        return emitted


def dedupe_boundary_overlap(prev_text: str, curr_text: str, max_overlap_words: int = 10) -> str:
    if not prev_text or not curr_text:
        return (curr_text or "").strip()
    p_cl, c_cl = prev_text.strip(), curr_text.strip()
    if not p_cl or not c_cl:
        return c_cl
    if " " not in c_cl and _CJK_RE.search(c_cl):
        for n in range(min(len(p_cl), len(c_cl), 24), 2, -1):
            if p_cl[-n:] == c_cl[:n]:
                return c_cl[n:].strip()
        return c_cl

    pw, cw = p_cl.split(), c_cl.split()
    pt = [_WORD_CLEAN_RE.sub("", w).lower() for w in pw[-max_overlap_words:]]
    ch = [_WORD_CLEAN_RE.sub("", w).lower() for w in cw[:max_overlap_words]]
    for k in range(min(len(pt), len(ch)), 0, -1):
        cand = pt[-k:]
        if cand == ch[:k]:
            real = [w for w in cand if w]
            if len(real) >= 2 or (k == 1 and len(real) == 1 and len(real[0]) >= 5):
                return " ".join(cw[k:]).strip()
    return c_cl


def is_hallucinated_or_junk(text: str) -> bool:
    cl = (text or "").strip()
    if len(cl) < 4:
        return True
    low = cl.lower()
    sp = _WORD_CLEAN_RE.sub(" ", low).strip()
    if not sp or sp in _FILLERS or any(p in low and len(low) < len(p) + 25 for p in _HALLUCINATIONS):
        return True
    words = sp.split()
    if len(words) >= 6 and (len(set(words)) / len(words)) < 0.25:
        return True
    if len(cl) >= 18:
        tri = [cl[i : i + 3] for i in range(len(cl) - 2)]
        if tri and (len(set(tri)) / len(tri)) < 0.22:
            return True
    return False


_CLIP_RING_LOCK = threading.Lock()
_CLIP_RING_BUFFERS: dict[Path, deque[Path]] = {}


def init_clip_ring_buffer(clips_dir: Path, max_stored_clips: int = 500) -> int:
    clips_dir.mkdir(parents=True, exist_ok=True)
    key = clips_dir.resolve()
    entries: list[tuple[float, Path]] = []
    for p in clips_dir.glob("*.wav"):
        try:
            entries.append((p.stat().st_mtime, p))
        except OSError:
            pass
    entries.sort(key=lambda x: x[0])
    wavs = [p for _, p in entries]
    if max_stored_clips > 0 and len(wavs) > max_stored_clips:
        for old in wavs[: len(wavs) - max_stored_clips]:
            old.unlink(missing_ok=True)
        wavs = wavs[len(wavs) - max_stored_clips :]
    with _CLIP_RING_LOCK:
        _CLIP_RING_BUFFERS[key] = deque(wavs)
        return len(wavs)


def save_proof_clip(wav_bytes: bytes, clips_dir: Path, channel_id: str, ts: datetime, max_stored_clips: int = 500) -> str:
    key = clips_dir.resolve()
    with _CLIP_RING_LOCK:
        inited = key in _CLIP_RING_BUFFERS
    if not inited:
        init_clip_ring_buffer(clips_dir, max_stored_clips)
    fname = f"{re.sub(r'[^a-zA-Z0-9_-]+', '_', channel_id)[:40]}_{ts.strftime('%Y%m%d_%H%M%S_%f')[:19]}.wav"
    target = clips_dir / fname
    target.write_bytes(wav_bytes)
    evict: list[Path] = []
    with _CLIP_RING_LOCK:
        ring = _CLIP_RING_BUFFERS.setdefault(key, deque())
        if not ring or ring[-1] != target:
            ring.append(target)
        while max_stored_clips > 0 and len(ring) > max_stored_clips:
            evict.append(ring.popleft())
    for old in evict:
        old.unlink(missing_ok=True)
    return fname


def promote_hit_clip(clips_dir: Path, audio_clip_relpath: Optional[str]) -> Optional[str]:
    if not audio_clip_relpath:
        return None
    rel = audio_clip_relpath.replace("\\", "/").lstrip("/")
    if rel.startswith("hits/"):
        return rel
    src = clips_dir / rel
    if not src.is_file():
        return audio_clip_relpath
    hits_dir = clips_dir / "hits"
    hits_dir.mkdir(parents=True, exist_ok=True)
    dst = hits_dir / Path(rel).name
    try:
        if not dst.exists():
            shutil.copy2(src, dst)
        return f"hits/{dst.name}"
    except OSError:
        return audio_clip_relpath
