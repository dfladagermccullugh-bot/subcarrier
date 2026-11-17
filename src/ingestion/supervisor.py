from __future__ import annotations

import asyncio
import logging
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Optional

from ..agents.embeddings import EmbeddingClient
from ..asr.router import ASRRouter
from ..config import Settings, get_settings
from ..core.bus import EventBus, get_event_bus
from ..storage.models import Channel, TranscriptPulse, get_engine, get_session
from .vad_chunker import (
    BYTES_PER_SAMPLE,
    SAMPLE_RATE,
    SpeechChunk,
    StreamVADChunker,
    dedupe_boundary_overlap,
    is_hallucinated_or_junk,
    save_proof_clip,
)

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _kill_process_safe(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass
    try:
        if proc.stdout:
            proc.stdout.close()
    except Exception:
        pass


def build_ffmpeg_cmd(stream_url: str, rw_timeout_sec: float = 15.0) -> list[str]:
    ffmpeg_bin = shutil.which("ffmpeg") or "ffmpeg"
    rw_us = str(int(rw_timeout_sec * 1_000_000))
    return [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-user_agent",
        USER_AGENT,
        "-rw_timeout",
        rw_us,
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_delay_max",
        "4",
        "-i",
        stream_url,
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]


class StreamSupervisor:
    """
    Supervises concurrent FFmpeg HLS audio workers across active global TV channels,
    gates speech through Silero VAD, routes chunks through ASR + translation cascade,
    persists TranscriptPulses (with FTS5 + embeddings), and emits real-time events.
    """

    def __init__(
        self,
        settings: Optional[Settings] = None,
        bus: Optional[EventBus] = None,
        asr_router: Optional[ASRRouter] = None,
        embedder: Optional[EmbeddingClient] = None,
    ):
        self.settings = settings or get_settings()
        self.bus = bus or get_event_bus()
        self.asr = asr_router or ASRRouter(self.settings)
        self.embedder = embedder or EmbeddingClient(self.settings)

        self._running = False
        self._reconcile_task: Optional[asyncio.Task] = None
        self._workers: dict[str, asyncio.Task] = {}
        self._procs: dict[str, subprocess.Popen] = {}
        self._last_text_by_channel: dict[str, str] = {}
        self._asr_semaphore = asyncio.Semaphore(16)
        self._runtime_state: dict[str, dict[str, Any]] = {}
        self._io_pool = ThreadPoolExecutor(max_workers=64, thread_name_prefix="ffmpeg-io")

    @property
    def is_running(self) -> bool:
        return self._running

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "active_workers": len(self._workers),
            "max_active_streams": self.settings.max_active_streams,
            "asr": self.asr.status_summary(),
            "streams": dict(self._runtime_state),
        }

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._reconcile_task = asyncio.create_task(self._reconcile_loop(), name="supervisor-reconcile")
        await self.bus.publish("system_status", {"running": True})
        logger.info("StreamSupervisor started (max_active_streams=%d)", self.settings.max_active_streams)

    async def stop(self) -> None:
        self._running = False
        if self._reconcile_task:
            self._reconcile_task.cancel()
            try:
                await self._reconcile_task
            except asyncio.CancelledError:
                pass
            self._reconcile_task = None

        for ch_id, proc in list(self._procs.items()):
            _kill_process_safe(proc)
        self._procs.clear()

        tasks = list(self._workers.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._workers.clear()
        self._runtime_state.clear()
        await self.bus.publish("system_status", {"running": False})
        logger.info("StreamSupervisor stopped")

    async def trigger_reconcile(self) -> None:
        if self._running:
            await self._sync_workers_once()

    async def _reconcile_loop(self) -> None:
        while self._running:
            try:
                await self._sync_workers_once()
            except Exception:
                logger.exception("Error reconciling active stream workers")
            await asyncio.sleep(6.0)

    async def _sync_workers_once(self) -> None:
        session = get_session(get_engine())
        try:
            active_channels = (
                session.query(Channel)
                .filter(Channel.is_active.is_(True))
                .order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc())
                .limit(self.settings.max_active_streams)
                .all()
            )
            desired_map = {ch.id: ch for ch in active_channels}
        finally:
            session.close()

        # Stop workers no longer active
        for ch_id in list(self._workers.keys()):
            if ch_id not in desired_map:
                _kill_process_safe(self._procs.pop(ch_id, None))
                task = self._workers.pop(ch_id, None)
                if task:
                    task.cancel()
                self._runtime_state.pop(ch_id, None)

        # Spawn workers for newly activated channels
        for ch_id, ch in desired_map.items():
            existing_task = self._workers.get(ch_id)
            if existing_task is None or existing_task.done():
                self._workers[ch_id] = asyncio.create_task(
                    self._channel_worker(ch_id),
                    name=f"stream-{ch_id}",
                )

    async def _channel_worker(self, channel_id: str) -> None:
        backoff = 2.0
        url_idx = 0

        while self._running:
            session = get_session(get_engine())
            try:
                ch = session.get(Channel, channel_id)
                if not ch or not ch.is_active:
                    return
                urls = ch.stream_urls
                ch_name = ch.name
                country = ch.country
                langs = ch.languages
                pinned_rt = ch.is_pinned_rt
            finally:
                session.close()

            if not urls:
                return

            stream_url = urls[url_idx % len(urls)]
            url_idx += 1

            self._runtime_state[channel_id] = {
                "channel_id": channel_id,
                "channel_name": ch_name,
                "country": country,
                "state": "connecting",
                "pinned_rt": pinned_rt,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            await self.bus.publish("stream_health", self._runtime_state[channel_id])

            chunker = StreamVADChunker(
                channel_id=channel_id,
                min_sec=self.settings.chunk_min_sec,
                target_sec=self.settings.chunk_target_sec,
                max_sec=self.settings.chunk_max_sec,
                overlap_sec=self.settings.chunk_overlap_sec,
                vad_threshold=self.settings.vad_speech_threshold,
            )

            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            cmd = build_ffmpeg_cmd(stream_url, rw_timeout_sec=self.settings.stream_stall_timeout_sec)
            proc: Optional[subprocess.Popen] = None

            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL,
                    bufsize=SAMPLE_RATE * BYTES_PER_SAMPLE * 2,
                    creationflags=creationflags,
                )
                self._procs[channel_id] = proc
                read_size = SAMPLE_RATE * BYTES_PER_SAMPLE  # 1.0s of 16kHz s16le = 32,000 bytes
                got_any_audio = False
                loop = asyncio.get_running_loop()

                while self._running:
                    assert proc.stdout is not None
                    try:
                        pcm = await asyncio.wait_for(
                            loop.run_in_executor(self._io_pool, proc.stdout.read, read_size),
                            timeout=self.settings.stream_stall_timeout_sec + 5.0,
                        )
                    except asyncio.TimeoutError:
                        raise TimeoutError(
                            f"FFmpeg stdout stalled >{self.settings.stream_stall_timeout_sec}s"
                        )

                    if not pcm:
                        break

                    if not got_any_audio:
                        got_any_audio = True
                        backoff = 2.0
                        self._mark_channel_health(channel_id, ok=True)
                        self._runtime_state[channel_id] = {
                            "channel_id": channel_id,
                            "channel_name": ch_name,
                            "country": country,
                            "state": "streaming",
                            "pinned_rt": pinned_rt,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        }
                        await self.bus.publish("stream_health", self._runtime_state[channel_id])

                    chunks = chunker.feed_pcm(pcm)
                    for speech_chunk in chunks:
                        asyncio.create_task(
                            self._process_speech_chunk(
                                speech_chunk=speech_chunk,
                                channel_name=ch_name,
                                country=country,
                                language_hints=langs,
                                pinned_rt=pinned_rt,
                            )
                        )

                if not got_any_audio:
                    raise RuntimeError("Stream closed before yielding audio")

            except asyncio.CancelledError:
                _kill_process_safe(proc)
                raise
            except Exception as exc:
                err_msg = str(exc)[:240]
                logger.debug("Stream %s (%s) interrupted: %s", ch_name, channel_id, err_msg)
                auto_disabled = self._mark_channel_health(channel_id, ok=False, error=err_msg)
                self._runtime_state[channel_id] = {
                    "channel_id": channel_id,
                    "channel_name": ch_name,
                    "country": country,
                    "state": "benched" if auto_disabled else "reconnecting",
                    "error": err_msg,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                await self.bus.publish("stream_health", self._runtime_state[channel_id])
                if auto_disabled:
                    return
            finally:
                self._procs.pop(channel_id, None)
                _kill_process_safe(proc)

            await asyncio.sleep(backoff)
            backoff = min(45.0, backoff * 1.8)

    def _mark_channel_health(
        self,
        channel_id: str,
        ok: bool,
        error: Optional[str] = None,
        verified_lang: Optional[str] = None,
        increment_pulse: bool = False,
    ) -> bool:
        """Updates channel health score. Returns True if channel was auto-benched after repeated failures."""
        session = get_session(get_engine())
        try:
            ch = session.get(Channel, channel_id)
            if not ch:
                return False
            if ok:
                ch.consecutive_failures = 0
                ch.health_score = min(1.0, ch.health_score * 0.8 + 0.2)
                ch.last_ok_at = datetime.now(timezone.utc)
                ch.last_error = None
                if verified_lang:
                    ch.verified_lang = verified_lang
                if increment_pulse:
                    ch.total_pulses = (ch.total_pulses or 0) + 1
                session.commit()
                return False
            else:
                ch.consecutive_failures = (ch.consecutive_failures or 0) + 1
                ch.health_score = max(0.05, ch.health_score * 0.75)
                ch.last_error = error
                benched = False
                if ch.consecutive_failures >= 6 and not ch.is_pinned_rt:
                    ch.is_active = False
                    benched = True
                    logger.info("Auto-benched chronically failing channel: %s", ch.name)
                session.commit()
                return benched
        finally:
            session.close()

    async def _process_speech_chunk(
        self,
        speech_chunk: SpeechChunk,
        channel_name: str,
        country: str,
        language_hints: list[str],
        pinned_rt: bool,
    ) -> None:
        async with self._asr_semaphore:
            tx = await self.asr.transcribe_chunk(
                wav_bytes=speech_chunk.wav_bytes,
                pcm_s16le=speech_chunk.pcm_s16le,
                channel_id=speech_chunk.channel_id,
                channel_name=channel_name,
                language_hints=language_hints,
                pinned_realtime=pinned_rt,
            )

        if tx is None:
            return

        asr_res, text_en_raw = tx
        prev_tail = self._last_text_by_channel.get(speech_chunk.channel_id, "")
        text_src = dedupe_boundary_overlap(prev_tail, asr_res.text)
        self._last_text_by_channel[speech_chunk.channel_id] = asr_res.text

        if is_hallucinated_or_junk(text_src):
            return

        if asr_res.language.startswith("en"):
            text_en = text_src
        else:
            text_en = text_en_raw.strip() or text_src

        clip_rel = save_proof_clip(
            wav_bytes=speech_chunk.wav_bytes,
            clips_dir=self.settings.clips_dir,
            channel_id=speech_chunk.channel_id,
            ts=speech_chunk.t_start,
            max_stored_clips=self.settings.max_stored_clips,
        )

        embed_input = text_en if asr_res.language.startswith("en") else f"{text_en}\n{text_src}"
        emb_blob = await self.embedder.embed_one(embed_input, is_query=False)

        session = get_session(get_engine())
        try:
            pulse = TranscriptPulse(
                channel_id=speech_chunk.channel_id,
                channel_name=channel_name,
                country=country,
                t_start=speech_chunk.t_start,
                t_end=speech_chunk.t_end,
                duration_sec=speech_chunk.duration_sec,
                lang_src=asr_res.language,
                lang_conf=asr_res.language_probability,
                asr_provider=asr_res.provider,
                text_src=text_src,
                text_en=text_en,
                audio_clip_relpath=clip_rel,
                embedding_blob=emb_blob,
            )
            session.add(pulse)
            session.commit()
            pulse_dict = pulse.to_dict()
            pulse_id = pulse.id
        finally:
            session.close()

        self._mark_channel_health(
            speech_chunk.channel_id,
            ok=True,
            verified_lang=asr_res.language,
            increment_pulse=True,
        )

        await self.bus.publish("pulse", {**pulse_dict, "pulse_id": pulse_id})
