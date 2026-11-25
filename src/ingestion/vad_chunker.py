from __future__ import annotations

import io
import logging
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

logger = logging.getLogger(__name__)

SAMPLE_RATE = 16000
BYTES_PER_SAMPLE = 2  # s16le

# Common non-speech hallucinations emitted by Whisper-family & streaming ASR on silence / ad bumpers
_HALLUCINATION_EXACT_OR_SUBSTR: tuple[str, ...] = (
    "thank you for watching",
    "thanks for watching",
    "subtitles by amara",
    "amara.org",
    "please subscribe",
    "like and subscribe",
    "transcribed by",
    "captioned by",
    "all rights reserved",
    "copyright",
    "mbcニュース",
    "ご視聴ありがとうございました",
    "اشترك في القناة",
)

_SINGLE_FILLER_SET: set[str] = {
    "you",
    "yeah",
    "yes",
    "mm-hmm",
    "mm hmm",
    "mm",
    "mhm",
    "uh-huh",
    "uh huh",
    "amen",
    "bye",
    "oh",
    "ah",
    "hmm",
    "music",
    "applause",
}

_WORD_CLEAN_RE = re.compile(r"[^\w']+", re.UNICODE)


@dataclass
class SpeechChunk:
    channel_id: str
    wav_bytes: bytes
    pcm_s16le: bytes
    t_start: datetime
    t_end: datetime
    duration_sec: float
    speech_ratio: float


def pcm_to_wav_bytes(pcm_s16le: bytes, sample_rate: int = SAMPLE_RATE) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(BYTES_PER_SAMPLE)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_s16le)
    return buf.getvalue()


def compute_speech_metrics(
    pcm_s16le: bytes,
    threshold: float = 0.35,
    sample_rate: int = SAMPLE_RATE,
) -> tuple[float, float]:
    """
    Returns (speech_ratio, trailing_silence_sec) using bundled ONNX Silero VAD.
    Runs in ~1-3ms per 13s chunk on CPU.
    """
    if len(pcm_s16le) < sample_rate * BYTES_PER_SAMPLE // 2:
        return 0.0, 0.0

    audio_f32 = np.frombuffer(pcm_s16le, dtype=np.int16).astype(np.float32) / 32768.0
    total_samples = audio_f32.shape[0]
    opts = VadOptions(
        threshold=threshold,
        min_speech_duration_ms=250,
        min_silence_duration_ms=300,
        speech_pad_ms=150,
    )
    spans = get_speech_timestamps(audio_f32, vad_options=opts, sampling_rate=sample_rate)
    if not spans:
        return 0.0, total_samples / sample_rate

    speech_samples = sum(max(0, s["end"] - s["start"]) for s in spans)
    speech_ratio = min(1.0, speech_samples / max(1, total_samples))
    trailing_silence_sec = max(0.0, (total_samples - spans[-1]["end"]) / sample_rate)
    return speech_ratio, trailing_silence_sec


class StreamVADChunker:
    """
    Accumulates live 16kHz mono s16le PCM from a single broadcast stream,
    gates out non-speech/music breaks via Silero VAD, slices at natural pauses
    between [min_sec, max_sec], and retains an overlap tail so words at boundaries
    aren't clipped.
    """

    def __init__(
        self,
        channel_id: str,
        min_sec: float = 8.0,
        target_sec: float = 13.0,
        max_sec: float = 16.0,
        overlap_sec: float = 1.5,
        vad_threshold: float = 0.35,
        min_speech_ratio: float = 0.14,
        recheck_interval_sec: float = 1.5,
    ):
        self.channel_id = channel_id
        self.min_sec = min_sec
        self.target_sec = target_sec
        self.max_sec = max_sec
        self.overlap_sec = overlap_sec
        self.vad_threshold = vad_threshold
        self.min_speech_ratio = min_speech_ratio
        self.recheck_interval_sec = max(0.25, recheck_interval_sec)

        self._buffer = bytearray()
        self._buffer_start_time: Optional[datetime] = None
        self._next_vad_check_sec: float = self.target_sec
        self.vad_eval_count: int = 0

    @property
    def buffered_seconds(self) -> float:
        return len(self._buffer) / (SAMPLE_RATE * BYTES_PER_SAMPLE)

    def feed_pcm(self, pcm_bytes: bytes, now: Optional[datetime] = None) -> list[SpeechChunk]:
        if not pcm_bytes:
            return []
        ts_now = now or datetime.now(timezone.utc)
        if self._buffer_start_time is None:
            self._buffer_start_time = ts_now - timedelta(
                seconds=len(pcm_bytes) / (SAMPLE_RATE * BYTES_PER_SAMPLE)
            )

        self._buffer.extend(pcm_bytes)
        emitted: list[SpeechChunk] = []

        while self.buffered_seconds >= max(self.target_sec, self._next_vad_check_sec):
            max_bytes = int(self.max_sec * SAMPLE_RATE * BYTES_PER_SAMPLE)
            # Align to 2-byte sample boundary
            max_bytes -= max_bytes % BYTES_PER_SAMPLE
            window_bytes = bytes(self._buffer[:max_bytes])
            window_sec = len(window_bytes) / (SAMPLE_RATE * BYTES_PER_SAMPLE)

            self.vad_eval_count += 1
            speech_ratio, trailing_silence = compute_speech_metrics(
                window_bytes, threshold=self.vad_threshold
            )

            # Wait briefly up to max_sec if speaker is mid-sentence, throttling VAD re-checks
            if window_sec < self.max_sec and trailing_silence < 0.28 and speech_ratio >= self.min_speech_ratio:
                self._next_vad_check_sec = min(self.max_sec, window_sec + self.recheck_interval_sec)
                break

            self._next_vad_check_sec = self.target_sec
            t_start = self._buffer_start_time or (ts_now - timedelta(seconds=window_sec))
            t_end = t_start + timedelta(seconds=window_sec)

            # Retain overlap tail if this window contained speech; otherwise drop cleanly
            overlap_bytes = int(self.overlap_sec * SAMPLE_RATE * BYTES_PER_SAMPLE)
            overlap_bytes -= overlap_bytes % BYTES_PER_SAMPLE

            if speech_ratio >= self.min_speech_ratio:
                emitted.append(
                    SpeechChunk(
                        channel_id=self.channel_id,
                        wav_bytes=pcm_to_wav_bytes(window_bytes),
                        pcm_s16le=window_bytes,
                        t_start=t_start,
                        t_end=t_end,
                        duration_sec=window_sec,
                        speech_ratio=speech_ratio,
                    )
                )
                advance_bytes = max(BYTES_PER_SAMPLE, len(window_bytes) - overlap_bytes)
            else:
                advance_bytes = len(window_bytes)

            del self._buffer[:advance_bytes]
            if not self._buffer:
                self._buffer_start_time = None
            else:
                next_start = t_start + timedelta(
                    seconds=advance_bytes / (SAMPLE_RATE * BYTES_PER_SAMPLE)
                )
                ideal_start = ts_now - timedelta(seconds=self.buffered_seconds)
                if self.buffered_seconds <= self.max_sec and abs((next_start - ideal_start).total_seconds()) > 5.0:
                    self._buffer_start_time = ideal_start
                else:
                    self._buffer_start_time = next_start

        return emitted


def dedupe_boundary_overlap(prev_text: str, curr_text: str, max_overlap_words: int = 10) -> str:
    """Removes duplicated word sequences caused by the 1.5s audio overlap window."""
    if not prev_text or not curr_text:
        return curr_text.strip()

    prev_words = prev_text.strip().split()
    curr_words = curr_text.strip().split()
    if not prev_words or not curr_words:
        return curr_text.strip()

    def _norm(tokens: list[str]) -> list[str]:
        return [_WORD_CLEAN_RE.sub("", w).lower() for w in tokens]

    prev_tail = _norm(prev_words[-max_overlap_words:])
    curr_head = _norm(curr_words[:max_overlap_words])

    best_k = 0
    limit = min(len(prev_tail), len(curr_head))
    for k in range(limit, 1, -1):
        if prev_tail[-k:] == curr_head[:k]:
            best_k = k
            break

    if best_k > 0:
        trimmed = " ".join(curr_words[best_k:]).strip()
        return trimmed
    return curr_text.strip()


def is_hallucinated_or_junk(text: str) -> bool:
    """Detects classic ASR hallucinations on music beds, silence, and decoder loops."""
    cleaned = text.strip()
    if not cleaned or len(cleaned) < 4:
        return True

    lower = cleaned.lower()
    stripped_punct = _WORD_CLEAN_RE.sub(" ", lower).strip()
    if not stripped_punct:
        return True

    if stripped_punct in _SINGLE_FILLER_SET:
        return True

    for phrase in _HALLUCINATION_EXACT_OR_SUBSTR:
        if phrase in lower and len(lower) < len(phrase) + 25:
            return True

    # Detect repetitive n-gram loops (e.g. "thank you thank you thank you" or single repeated CJK phrase)
    words = stripped_punct.split()
    if len(words) >= 6:
        unique_ratio = len(set(words)) / len(words)
        if unique_ratio < 0.25:
            return True

    # Character repetition check for non-space scripts (Chinese/Japanese)
    if len(cleaned) >= 18:
        trigrams = [cleaned[i : i + 3] for i in range(len(cleaned) - 2)]
        if trigrams and (len(set(trigrams)) / len(trigrams)) < 0.22:
            return True

    return False


_CLIP_RING_LOCK = threading.Lock()
_CLIP_RING_BUFFERS: dict[Path, deque[Path]] = {}


def _scan_existing_wavs_sorted(clips_dir: Path) -> list[Path]:
    entries: list[tuple[float, Path]] = []
    for p in clips_dir.glob("*.wav"):
        try:
            entries.append((p.stat().st_mtime, p))
        except OSError:
            continue
    entries.sort(key=lambda item: item[0])
    return [p for _, p in entries]


def init_clip_ring_buffer(clips_dir: Path, max_stored_clips: int = 500) -> int:
    """
    One-time startup initialization of the O(1) in-memory proof-clip ring buffer.
    Scans existing `.wav` files once, prunes any initial excess over `max_stored_clips`,
    and caches the ordered `deque` for O(1) steady-state eviction.
    """
    clips_dir.mkdir(parents=True, exist_ok=True)
    key = clips_dir.resolve()
    wavs = _scan_existing_wavs_sorted(clips_dir)

    evict: list[Path] = []
    if max_stored_clips > 0 and len(wavs) > max_stored_clips:
        excess = len(wavs) - max_stored_clips
        evict = wavs[:excess]
        wavs = wavs[excess:]

    for old in evict:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass

    with _CLIP_RING_LOCK:
        _CLIP_RING_BUFFERS[key] = deque(wavs)
        return len(_CLIP_RING_BUFFERS[key])


def save_proof_clip(
    wav_bytes: bytes,
    clips_dir: Path,
    channel_id: str,
    ts: datetime,
    max_stored_clips: int = 500,
) -> str:
    key = clips_dir.resolve()
    with _CLIP_RING_LOCK:
        initialized = key in _CLIP_RING_BUFFERS
    if not initialized:
        init_clip_ring_buffer(clips_dir, max_stored_clips=max_stored_clips)

    safe_ch = re.sub(r"[^a-zA-Z0-9_-]+", "_", channel_id)[:40]
    stamp = ts.strftime("%Y%m%d_%H%M%S_%f")[:19]
    filename = f"{safe_ch}_{stamp}.wav"
    target = clips_dir / filename
    target.write_bytes(wav_bytes)

    evict: list[Path] = []
    with _CLIP_RING_LOCK:
        ring = _CLIP_RING_BUFFERS.setdefault(key, deque())
        if not ring or ring[-1] != target:
            ring.append(target)
        if max_stored_clips > 0:
            while len(ring) > max_stored_clips:
                evict.append(ring.popleft())

    for old in evict:
        try:
            old.unlink(missing_ok=True)
        except OSError:
            pass

    return filename


def promote_hit_clip(clips_dir: Path, audio_clip_relpath: Optional[str]) -> Optional[str]:
    """
    Promotes a verified SignalHit's proof clip into `clips_dir/hits/` so it is protected
    from the 500-clip ephemeral firehose ring buffer.
    """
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
    dst_name = Path(rel).name
    dst = hits_dir / dst_name
    try:
        if not dst.exists():
            shutil.copy2(src, dst)
        return f"hits/{dst_name}"
    except OSError:
        return audio_clip_relpath
