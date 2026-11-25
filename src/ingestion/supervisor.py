from __future__ import annotations

import asyncio
import logging
import os
import shutil
import subprocess
import sys
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from ..agents.embeddings import EmbeddingClient
from ..asr.router import ASRRouter
from ..config import Settings, get_settings
from ..core.bus import EventBus, get_event_bus
from ..storage.catalog import pick_scoped_infill_standby
from ..storage.models import (
    Channel,
    HourlyChannelRollup,
    TranscriptPulse,
    get_engine,
    get_session,
    run_db,
)
from .vad_chunker import (
    BYTES_PER_SAMPLE,
    SAMPLE_RATE,
    SpeechChunk,
    StreamVADChunker,
    compute_speech_metrics,
    dedupe_boundary_overlap,
    init_clip_ring_buffer,
    is_hallucinated_or_junk,
    pcm_to_wav_bytes,
    save_proof_clip,
)

logger = logging.getLogger(__name__)

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def resolve_ffmpeg_binary() -> str:
    """
    Resolves the real `ffmpeg` executable path, bypassing Chocolatey's shim wrapper
    (`C:\\ProgramData\\chocolatey\\bin\\ffmpeg.exe`) on Windows so child `ffmpeg.exe`
    processes are never orphaned holding stdout pipes open.
    """
    which_ffmpeg = shutil.which("ffmpeg")
    env_choco = os.environ.get("ChocolateyInstall", "").strip()

    is_choco_shim = False
    wp: Optional[Path] = None
    if which_ffmpeg:
        wp = Path(which_ffmpeg)
        if wp.parent.name.lower() == "bin":
            parent_root = wp.parent.parent
            if parent_root.name.lower() == "chocolatey" or (
                env_choco and str(parent_root).lower() == str(Path(env_choco)).lower()
            ):
                is_choco_shim = True

    if is_choco_shim or (sys.platform == "win32" and which_ffmpeg is None):
        choco_roots: list[Path] = []
        if wp is not None and wp.parent.name.lower() == "bin":
            choco_roots.append(wp.parent.parent)
        if env_choco:
            choco_roots.append(Path(env_choco))
        choco_roots.append(Path(r"C:\ProgramData\chocolatey"))

        seen_roots: set[str] = set()
        for root in choco_roots:
            root_key = str(root).lower()
            if root_key in seen_roots:
                continue
            seen_roots.add(root_key)

            direct_candidates = (
                root / "lib" / "ffmpeg" / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
                root / "lib" / "ffmpeg-full" / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe",
            )
            for cand in direct_candidates:
                if cand.is_file():
                    return str(cand)

            lib_dir = root / "lib"
            if lib_dir.is_dir():
                for cand in sorted(lib_dir.glob("ffmpeg*/tools/**/ffmpeg.exe")):
                    if cand.is_file():
                        return str(cand)

    return which_ffmpeg or "ffmpeg"


def _kill_process_safe(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            if sys.platform == "win32" and getattr(proc, "pid", None):
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        stdin=subprocess.DEVNULL,
                        timeout=5.0,
                        check=False,
                        creationflags=creationflags,
                    )
                except Exception:
                    pass
            if proc.poll() is None:
                proc.kill()
            try:
                proc.wait(timeout=1.0)
            except Exception:
                pass
    except Exception:
        pass

    for pipe in (
        getattr(proc, "stdout", None),
        getattr(proc, "stderr", None),
        getattr(proc, "stdin", None),
    ):
        if pipe is not None:
            try:
                pipe.close()
            except Exception:
                pass


def build_ffmpeg_cmd(
    stream_url: str,
    rw_timeout_sec: float = 15.0,
    realtime_pace: bool = True,
) -> list[str]:
    ffmpeg_bin = resolve_ffmpeg_binary()
    rw_us = str(int(rw_timeout_sec * 1_000_000))
    cmd = [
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
    ]
    if realtime_pace:
        # Pace DVR/VOD-backed streams at 1.0x real-time so multi-hour DVR windows never burst
        cmd.append("-re")
    if ".m3u8" in stream_url.lower():
        # Anchor HLS DVR sliding-window playlists to the live broadcast edge
        cmd.extend(["-live_start_index", "-2"])

    cmd.extend(
        [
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
    )
    return cmd


async def probe_channel_stream(
    ch_id: str,
    ch_name: str,
    country: str,
    urls: list[str],
    langs: list[str],
    probe_sec: float = 6.0,
    timeout_sec: float = 12.0,
    asr: Optional[ASRRouter] = None,
) -> dict[str, Any]:
    """
    Probes an HLS/live TV channel via isolated FFmpeg + Silero VAD at the live edge
    (without burning paid STT credits unless `asr` is explicitly passed).
    """
    t0 = time.monotonic()
    target_bytes = int(probe_sec * SAMPLE_RATE * BYTES_PER_SAMPLE)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    last_err = "No playable audio yielded"

    for url in urls[:2]:
        proc: Optional[subprocess.Popen] = None
        try:
            cmd = build_ffmpeg_cmd(url, rw_timeout_sec=timeout_sec, realtime_pace=False)
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            assert proc.stdout is not None
            pcm = await asyncio.wait_for(
                asyncio.to_thread(proc.stdout.read, target_bytes),
                timeout=timeout_sec,
            )
            elapsed = round(time.monotonic() - t0, 2)
            if len(pcm) < SAMPLE_RATE * BYTES_PER_SAMPLE * 2:
                last_err = f"Short audio buffer ({len(pcm)} bytes)"
                continue

            speech_ratio, _ = await asyncio.to_thread(compute_speech_metrics, pcm)
            verified_lang = None
            preview = ""

            if asr is not None and speech_ratio >= 0.12:
                wav = pcm_to_wav_bytes(pcm)
                tx = await asr.transcribe_chunk(
                    wav_bytes=wav,
                    pcm_s16le=pcm,
                    channel_id=ch_id,
                    channel_name=ch_name,
                    language_hints=langs,
                )
                if tx:
                    res, text_en = tx
                    verified_lang = res.language
                    preview = text_en[:100]

            return {
                "id": ch_id,
                "name": ch_name,
                "country": country,
                "ok": True,
                "elapsed_sec": elapsed,
                "speech_ratio": round(speech_ratio, 3),
                "verified_lang": verified_lang,
                "preview": preview,
                "error": None,
            }
        except asyncio.TimeoutError:
            last_err = f"Timed out >{timeout_sec:.0f}s"
        except Exception as exc:
            last_err = str(exc)[:180]
        finally:
            if proc is not None:
                await asyncio.to_thread(_kill_process_safe, proc)

    return {
        "id": ch_id,
        "name": ch_name,
        "country": country,
        "ok": False,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "speech_ratio": 0.0,
        "verified_lang": None,
        "preview": "",
        "error": last_err,
    }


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
        self._channel_recent_en: dict[str, deque[tuple[datetime, str]]] = {}
        self._channel_asr_locks: dict[str, asyncio.Lock] = {}
        self._channel_pending_chunks: dict[str, int] = {}
        self._asr_semaphore = asyncio.Semaphore(16)
        self._runtime_state: dict[str, dict[str, Any]] = {}
        self._io_pool = ThreadPoolExecutor(max_workers=64, thread_name_prefix="ffmpeg-io")
        self._vad_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="vad-clip")

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def active_channel_ids(self) -> set[str]:
        if not self._running:
            return set()
        return {
            ch_id
            for ch_id, st in self._runtime_state.items()
            if st.get("state") == "streaming"
        }

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "active_workers": len(self._workers),
            "max_active_streams": self.settings.max_active_streams,
            "auto_infill_benched": self.settings.auto_infill_benched,
            "asr": self.asr.status_summary(),
            "streams": dict(self._runtime_state),
        }

    async def start(self) -> None:
        if self._running:
            return
        self._asr_semaphore = asyncio.Semaphore(16)
        self._channel_asr_locks.clear()
        self._channel_pending_chunks.clear()
        self._channel_recent_en.clear()
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(
            self._vad_pool,
            init_clip_ring_buffer,
            self.settings.clips_dir,
            self.settings.max_stored_clips,
        )
        self._running = True
        self._reconcile_task = asyncio.create_task(self._reconcile_loop(), name="supervisor-reconcile")
        await self.bus.publish("system_status", {"running": True})
        logger.info(
            "StreamSupervisor started (max_active_streams=%d, ffmpeg=%s)",
            self.settings.max_active_streams,
            resolve_ffmpeg_binary(),
        )

    async def stop(self) -> None:
        self._running = False
        if self._reconcile_task:
            self._reconcile_task.cancel()
            try:
                await self._reconcile_task
            except asyncio.CancelledError:
                pass
            self._reconcile_task = None

        procs = list(self._procs.values())
        self._procs.clear()
        if procs:
            loop = asyncio.get_running_loop()
            await asyncio.gather(
                *(loop.run_in_executor(self._vad_pool, _kill_process_safe, p) for p in procs),
                return_exceptions=True,
            )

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

    def _get_desired_channel_ids(self) -> list[str]:
        session = get_session(get_engine())
        try:
            active_channels = (
                session.query(Channel.id)
                .filter(Channel.is_active.is_(True))
                .order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc())
                .limit(self.settings.max_active_streams)
                .all()
            )
            return [row[0] for row in active_channels]
        finally:
            session.close()

    def _load_channel_spec(self, channel_id: str) -> Optional[dict[str, Any]]:
        session = get_session(get_engine())
        try:
            ch = session.get(Channel, channel_id)
            if not ch or not ch.is_active:
                return None
            return {
                "urls": ch.stream_urls,
                "name": ch.name,
                "country": ch.country,
                "languages": ch.languages,
                "pinned_rt": ch.is_pinned_rt,
            }
        finally:
            session.close()

    async def _sync_workers_once(self) -> None:
        desired_ids = await run_db(self._get_desired_channel_ids)
        desired_set = set(desired_ids)

        # Stop workers no longer active
        procs_to_kill: list[subprocess.Popen] = []
        for ch_id in list(self._workers.keys()):
            if ch_id not in desired_set:
                proc = self._procs.pop(ch_id, None)
                if proc is not None:
                    procs_to_kill.append(proc)
                task = self._workers.pop(ch_id, None)
                if task:
                    task.cancel()
                self._runtime_state.pop(ch_id, None)

        if procs_to_kill:
            loop = asyncio.get_running_loop()
            await asyncio.gather(
                *(loop.run_in_executor(self._vad_pool, _kill_process_safe, p) for p in procs_to_kill),
                return_exceptions=True,
            )

        # Spawn workers for newly activated channels
        for ch_id in desired_ids:
            existing_task = self._workers.get(ch_id)
            if existing_task is None or existing_task.done():
                self._workers[ch_id] = asyncio.create_task(
                    self._channel_worker(ch_id),
                    name=f"stream-{ch_id}",
                )

    async def _channel_worker(self, channel_id: str) -> None:
        backoff = 2.0
        url_idx = 0
        loop = asyncio.get_running_loop()

        while self._running:
            spec = await run_db(self._load_channel_spec, channel_id)
            if not spec:
                return
            urls = spec["urls"]
            ch_name = spec["name"]
            country = spec["country"]
            langs = spec["languages"]
            pinned_rt = spec["pinned_rt"]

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
                last_speech_mono = time.monotonic()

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
                        self._runtime_state[channel_id] = {
                            "channel_id": channel_id,
                            "channel_name": ch_name,
                            "country": country,
                            "state": "streaming",
                            "pinned_rt": pinned_rt,
                            "updated_at": datetime.now(timezone.utc).isoformat(),
                        }
                        await self.bus.publish("stream_health", self._runtime_state[channel_id])

                    chunks = await loop.run_in_executor(self._vad_pool, chunker.feed_pcm, pcm)
                    if chunks:
                        last_speech_mono = time.monotonic()
                        backoff = 2.0
                    elif (
                        self.settings.silent_stream_timeout_sec > 0
                        and (time.monotonic() - last_speech_mono) > self.settings.silent_stream_timeout_sec
                    ):
                        raise TimeoutError(
                            f"Silent zombie stream >{self.settings.silent_stream_timeout_sec:.0f}s without human speech"
                        )

                    for speech_chunk in chunks:
                        pending = self._channel_pending_chunks.get(channel_id, 0)
                        if pending >= 2:
                            logger.debug("Dropping backlogged speech chunk for %s (pending=%d)", ch_name, pending)
                            continue
                        self._channel_pending_chunks[channel_id] = pending + 1
                        asyncio.create_task(
                            self._run_tracked_speech_chunk(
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
                raise
            except Exception as exc:
                err_msg = str(exc)[:240]
                logger.debug("Stream %s (%s) interrupted: %s", ch_name, channel_id, err_msg)
                auto_disabled = await run_db(self._mark_channel_health, channel_id, False, err_msg)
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
                    infill_info = await run_db(self._try_scoped_infill, channel_id)
                    if infill_info is not None:
                        await self.bus.publish("stream_infill", infill_info)
                        asyncio.create_task(self.trigger_reconcile())
                    return
            finally:
                self._procs.pop(channel_id, None)
                if proc is not None:
                    try:
                        await loop.run_in_executor(self._vad_pool, _kill_process_safe, proc)
                    except Exception:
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

    def _try_scoped_infill(self, benched_channel_id: str) -> Optional[dict[str, Any]]:
        session = get_session(get_engine())
        try:
            return pick_scoped_infill_standby(
                session=session,
                benched_channel_id=benched_channel_id,
                global_auto_infill=self.settings.auto_infill_benched,
                max_active_streams=self.settings.max_active_streams,
            )
        finally:
            session.close()

    def _insert_pulse(
        self,
        speech_chunk: SpeechChunk,
        channel_name: str,
        country: str,
        asr_language: str,
        asr_lang_prob: float,
        asr_provider: str,
        text_src: str,
        text_en: str,
        clip_rel: str,
        emb_blob: Optional[bytes],
    ) -> tuple[dict[str, Any], int]:
        session = get_session(get_engine())
        try:
            now_utc = datetime.now(timezone.utc)
            pulse = TranscriptPulse(
                channel_id=speech_chunk.channel_id,
                channel_name=channel_name,
                country=country,
                t_start=speech_chunk.t_start,
                t_end=speech_chunk.t_end,
                duration_sec=speech_chunk.duration_sec,
                lang_src=asr_language,
                lang_conf=asr_lang_prob,
                asr_provider=asr_provider,
                text_src=text_src,
                text_en=text_en,
                audio_clip_relpath=clip_rel,
                embedding_blob=emb_blob,
                created_at=now_utc,
            )
            session.add(pulse)

            # Update compact hourly airtime denominator rollup in the same transaction
            bucket_hr = now_utc.replace(minute=0, second=0, microsecond=0)
            ch_obj = session.get(Channel, speech_chunk.channel_id)
            ch_cat = ch_obj.category if ch_obj else "news"
            rollup = (
                session.query(HourlyChannelRollup)
                .filter(
                    HourlyChannelRollup.bucket_hour == bucket_hr,
                    HourlyChannelRollup.channel_id == speech_chunk.channel_id,
                )
                .first()
            )
            if rollup is None:
                session.add(
                    HourlyChannelRollup(
                        bucket_hour=bucket_hr,
                        channel_id=speech_chunk.channel_id,
                        country=country,
                        lang_src=asr_language,
                        category=ch_cat,
                        pulse_count=1,
                        speech_duration_sec=float(speech_chunk.duration_sec or 0.0),
                    )
                )
            else:
                rollup.pulse_count = (rollup.pulse_count or 0) + 1
                rollup.speech_duration_sec = float(rollup.speech_duration_sec or 0.0) + float(
                    speech_chunk.duration_sec or 0.0
                )

            session.commit()
            return pulse.to_dict(), pulse.id
        finally:
            session.close()

    async def _run_tracked_speech_chunk(
        self,
        speech_chunk: SpeechChunk,
        channel_name: str,
        country: str,
        language_hints: list[str],
        pinned_rt: bool,
    ) -> None:
        ch_id = speech_chunk.channel_id
        try:
            await self._process_speech_chunk(
                speech_chunk=speech_chunk,
                channel_name=channel_name,
                country=country,
                language_hints=language_hints,
                pinned_rt=pinned_rt,
            )
        finally:
            rem = max(0, self._channel_pending_chunks.get(ch_id, 1) - 1)
            if rem == 0:
                self._channel_pending_chunks.pop(ch_id, None)
            else:
                self._channel_pending_chunks[ch_id] = rem

    async def _process_speech_chunk(
        self,
        speech_chunk: SpeechChunk,
        channel_name: str,
        country: str,
        language_hints: list[str],
        pinned_rt: bool,
    ) -> None:
        ch_lock = self._channel_asr_locks.setdefault(speech_chunk.channel_id, asyncio.Lock())
        async with ch_lock:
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

        loop = asyncio.get_running_loop()
        clip_rel = await loop.run_in_executor(
            self._vad_pool,
            save_proof_clip,
            speech_chunk.wav_bytes,
            self.settings.clips_dir,
            speech_chunk.channel_id,
            speech_chunk.t_start,
            self.settings.max_stored_clips,
        )

        # Contextual Retrieval / Late-Chunking representation: situate the current 13s clip inside
        # the preceding ~45-75s rolling segment window on the same channel while keeping stored text_en verbatim.
        recent_q = self._channel_recent_en.setdefault(speech_chunk.channel_id, deque(maxlen=3))
        cutoff_ts = speech_chunk.t_start - timedelta(seconds=75)
        while recent_q and recent_q[0][0] < cutoff_ts:
            recent_q.popleft()

        prior_ctx = " ".join(seg_txt for _, seg_txt in recent_q).strip()
        recent_q.append((speech_chunk.t_end, text_en))

        core_text = text_en if asr_res.language.startswith("en") else f"{text_en}\n{text_src}"
        if prior_ctx:
            embed_input = (
                f"[Broadcast: {channel_name} ({country}) | Preceding context: {prior_ctx[-500:]}]\n"
                f"Focus segment: {core_text}"
            )
        else:
            embed_input = f"[Broadcast: {channel_name} ({country})]\n{core_text}"
        emb_blob = await self.embedder.embed_one(embed_input, is_query=False)

        pulse_dict, pulse_id = await run_db(
            self._insert_pulse,
            speech_chunk=speech_chunk,
            channel_name=channel_name,
            country=country,
            asr_language=asr_res.language,
            asr_lang_prob=asr_res.language_probability,
            asr_provider=asr_res.provider,
            text_src=text_src,
            text_en=text_en,
            clip_rel=clip_rel,
            emb_blob=emb_blob,
        )

        await run_db(
            self._mark_channel_health,
            speech_chunk.channel_id,
            ok=True,
            verified_lang=asr_res.language,
            increment_pulse=True,
        )

        await self.bus.publish("pulse", {**pulse_dict, "pulse_id": pulse_id})
