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
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from ..agents.embeddings import EmbeddingClient
from ..asr.router import ASRRouter
from ..config import Settings, get_settings
from ..core.bus import EventBus, get_event_bus
from ..storage.catalog import get_catalog_index, pick_scoped_infill_standby
from ..storage.models import Channel, HourlyChannelRollup, TranscriptPulse, db_call, db_session, get_engine, run_db, utcnow
from .vad_chunker import (
    BYTES_PER_SAMPLE, SAMPLE_RATE, SpeechChunk, StreamVADChunker, compute_speech_metrics,
    dedupe_boundary_overlap, init_clip_ring_buffer, is_hallucinated_or_junk, pcm_to_wav_bytes, save_proof_clip,
)

logger = logging.getLogger(__name__)
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


async def _sup_db(fn: Any) -> Any:
    def _run() -> Any:
        with db_session(get_engine()) as s:
            return fn(s)
    return await run_db(_run)


def resolve_ffmpeg_binary() -> str:
    which_ff = shutil.which("ffmpeg")
    env_choco = os.environ.get("ChocolateyInstall", "").strip()
    wp = Path(which_ff) if which_ff else None
    is_shim = bool(
        wp and wp.parent.name.lower() == "bin"
        and (wp.parent.parent.name.lower() == "chocolatey" or (env_choco and str(wp.parent.parent).lower() == str(Path(env_choco)).lower()))
    )
    if is_shim or (sys.platform == "win32" and which_ff is None):
        roots = [*( [wp.parent.parent] if (wp and wp.parent.name.lower() == "bin") else [] ), *( [Path(env_choco)] if env_choco else [] ), Path(r"C:\ProgramData\chocolatey")]
        seen: set[str] = set()
        for root in roots:
            rk = str(root).lower()
            if rk in seen:
                continue
            seen.add(rk)
            for pkg in ("ffmpeg", "ffmpeg-full"):
                cand = root / "lib" / pkg / "tools" / "ffmpeg" / "bin" / "ffmpeg.exe"
                if cand.is_file():
                    return str(cand)
            if (root / "lib").is_dir():
                for cand in sorted((root / "lib").glob("ffmpeg*/tools/**/ffmpeg.exe")):
                    if cand.is_file():
                        return str(cand)
    return which_ff or "ffmpeg"


def _kill_process_safe(proc: Optional[subprocess.Popen]) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            if sys.platform == "win32" and getattr(proc, "pid", None):
                try:
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                        timeout=5.0, check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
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
    for pipe in (getattr(proc, "stdout", None), getattr(proc, "stderr", None), getattr(proc, "stdin", None)):
        if pipe is not None:
            try:
                pipe.close()
            except Exception:
                pass


def build_ffmpeg_cmd(stream_url: str, rw_timeout_sec: float = 15.0, realtime_pace: bool = True) -> list[str]:
    cmd = [
        resolve_ffmpeg_binary(), "-hide_banner", "-loglevel", "error", "-nostdin",
        "-user_agent", USER_AGENT, "-rw_timeout", str(int(rw_timeout_sec * 1_000_000)),
        "-reconnect", "1", "-reconnect_streamed", "1", "-reconnect_delay_max", "4",
    ]
    if realtime_pace:
        cmd.append("-re")
    if ".m3u8" in stream_url.lower():
        cmd.extend(["-live_start_index", "-2"])
    cmd.extend(["-i", stream_url, "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "s16le", "pipe:1"])
    return cmd


async def probe_channel_stream(
    ch_id: str, ch_name: str, country: str, urls: list[str], langs: list[str],
    probe_sec: float = 6.0, timeout_sec: float = 12.0, asr: Optional[ASRRouter] = None,
) -> dict[str, Any]:
    t0 = time.monotonic()
    target_bytes = int(probe_sec * SAMPLE_RATE * BYTES_PER_SAMPLE)
    cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    last_err = "No playable audio yielded"

    for url in urls[:2]:
        proc: Optional[subprocess.Popen] = None
        try:
            proc = subprocess.Popen(
                build_ffmpeg_cmd(url, rw_timeout_sec=timeout_sec, realtime_pace=False),
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, creationflags=cflags,
            )
            assert proc.stdout is not None
            pcm = await asyncio.wait_for(asyncio.to_thread(proc.stdout.read, target_bytes), timeout=timeout_sec)
            if len(pcm) < SAMPLE_RATE * BYTES_PER_SAMPLE * 2:
                last_err = f"Short audio buffer ({len(pcm)} bytes)"
                continue
            speech_ratio, _ = await asyncio.to_thread(compute_speech_metrics, pcm)
            v_lang, preview = None, ""
            if asr is not None and speech_ratio >= 0.12:
                tx = await asr.transcribe_chunk(pcm_to_wav_bytes(pcm), pcm, ch_id, ch_name, langs)
                if tx:
                    v_lang, preview = tx[0].language, tx[1][:100]
            return {"id": ch_id, "name": ch_name, "country": country, "ok": True, "elapsed_sec": round(time.monotonic() - t0, 2), "speech_ratio": round(speech_ratio, 3), "verified_lang": v_lang, "preview": preview, "error": None}
        except asyncio.TimeoutError:
            last_err = f"Timed out >{timeout_sec:.0f}s"
        except Exception as exc:
            last_err = str(exc)[:180]
        finally:
            if proc is not None:
                await asyncio.to_thread(_kill_process_safe, proc)

    return {"id": ch_id, "name": ch_name, "country": country, "ok": False, "elapsed_sec": round(time.monotonic() - t0, 2), "speech_ratio": 0.0, "verified_lang": None, "preview": "", "error": last_err}


class StreamSupervisor:
    def __init__(self, settings: Optional[Settings] = None, bus: Optional[EventBus] = None, asr_router: Optional[ASRRouter] = None, embedder: Optional[EmbeddingClient] = None):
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
        return {ch_id for ch_id, st in self._runtime_state.items() if st.get("state") == "streaming"} if self._running else set()

    def status_snapshot(self) -> dict[str, Any]:
        return {
            "running": self._running, "active_workers": len(self._workers),
            "max_active_streams": self.settings.max_active_streams, "auto_infill_benched": self.settings.auto_infill_benched,
            "asr": self.asr.status_summary(), "streams": dict(self._runtime_state),
        }

    async def start(self) -> None:
        if self._running:
            return
        self._asr_semaphore = asyncio.Semaphore(16)
        self._channel_asr_locks.clear()
        self._channel_pending_chunks.clear()
        self._channel_recent_en.clear()
        await asyncio.get_running_loop().run_in_executor(self._vad_pool, init_clip_ring_buffer, self.settings.clips_dir, self.settings.max_stored_clips)
        self._running = True
        self._reconcile_task = asyncio.create_task(self._reconcile_loop(), name="supervisor-reconcile")
        await self.bus.publish("system_status", {"running": True})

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
            await asyncio.gather(*(loop.run_in_executor(self._vad_pool, _kill_process_safe, p) for p in procs), return_exceptions=True)

        tasks = list(self._workers.values())
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self._workers.clear()
        self._runtime_state.clear()
        await self.bus.publish("system_status", {"running": False})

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
        desired_ids = await _sup_db(lambda s: [
            x.id for x in sorted([ sn for sn in get_catalog_index(s).snaps if sn.is_active ], key=lambda sn: (not sn.is_pinned_rt, -sn.health_score, sn.name))[: self.settings.max_active_streams]
        ])
        desired_set = set(desired_ids)
        procs_to_kill: list[subprocess.Popen] = []
        for ch_id in list(self._workers):
            if ch_id not in desired_set:
                if (p := self._procs.pop(ch_id, None)) is not None:
                    procs_to_kill.append(p)
                if (t := self._workers.pop(ch_id, None)) is not None:
                    t.cancel()
                self._runtime_state.pop(ch_id, None)
        if procs_to_kill:
            loop = asyncio.get_running_loop()
            await asyncio.gather(*(loop.run_in_executor(self._vad_pool, _kill_process_safe, p) for p in procs_to_kill), return_exceptions=True)

        for ch_id in desired_ids:
            if (ex := self._workers.get(ch_id)) is None or ex.done():
                self._workers[ch_id] = asyncio.create_task(self._channel_worker(ch_id), name=f"stream-{ch_id}")

    async def _channel_worker(self, channel_id: str) -> None:
        backoff, url_idx, loop = 2.0, 0, asyncio.get_running_loop()
        while self._running:
            spec = await _sup_db(lambda s: (lambda c: {"urls": c.stream_urls, "name": c.name, "country": c.country, "languages": c.languages, "pinned_rt": c.is_pinned_rt} if (c and c.is_active) else None)(s.get(Channel, channel_id)))
            if not spec or not spec["urls"]:
                return
            urls, ch_name, country, langs, pinned_rt = spec["urls"], spec["name"], spec["country"], spec["languages"], spec["pinned_rt"]
            stream_url = urls[url_idx % len(urls)]
            url_idx += 1

            self._runtime_state[channel_id] = {"channel_id": channel_id, "channel_name": ch_name, "country": country, "state": "connecting", "pinned_rt": pinned_rt, "updated_at": utcnow().isoformat()}
            await self.bus.publish("stream_health", self._runtime_state[channel_id])

            chunker = StreamVADChunker(channel_id, self.settings.chunk_min_sec, self.settings.chunk_target_sec, self.settings.chunk_max_sec, self.settings.chunk_overlap_sec, self.settings.vad_speech_threshold)
            proc: Optional[subprocess.Popen] = None
            try:
                proc = subprocess.Popen(
                    build_ffmpeg_cmd(stream_url, rw_timeout_sec=self.settings.stream_stall_timeout_sec),
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                    bufsize=SAMPLE_RATE * BYTES_PER_SAMPLE * 2,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
                )
                self._procs[channel_id] = proc
                got_audio, last_speech = False, time.monotonic()

                while self._running:
                    assert proc.stdout is not None
                    try:
                        pcm = await asyncio.wait_for(loop.run_in_executor(self._io_pool, proc.stdout.read, SAMPLE_RATE * BYTES_PER_SAMPLE), timeout=self.settings.stream_stall_timeout_sec + 5.0)
                    except asyncio.TimeoutError:
                        raise TimeoutError(f"FFmpeg stdout stalled >{self.settings.stream_stall_timeout_sec}s")
                    if not pcm:
                        break
                    if not got_audio:
                        got_audio = True
                        self._runtime_state[channel_id] = {"channel_id": channel_id, "channel_name": ch_name, "country": country, "state": "streaming", "pinned_rt": pinned_rt, "updated_at": utcnow().isoformat()}
                        await self.bus.publish("stream_health", self._runtime_state[channel_id])

                    chunks = await loop.run_in_executor(self._vad_pool, chunker.feed_pcm, pcm)
                    if chunks:
                        last_speech, backoff = time.monotonic(), 2.0
                    elif self.settings.silent_stream_timeout_sec > 0 and (time.monotonic() - last_speech) > self.settings.silent_stream_timeout_sec:
                        raise TimeoutError(f"Silent zombie stream >{self.settings.silent_stream_timeout_sec:.0f}s")

                    for sc in chunks:
                        pend = self._channel_pending_chunks.get(channel_id, 0)
                        if pend < 2:
                            self._channel_pending_chunks[channel_id] = pend + 1
                            asyncio.create_task(self._run_tracked_speech_chunk(sc, ch_name, country, langs, pinned_rt))

                if not got_audio:
                    raise RuntimeError("Stream closed before yielding audio")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                err = str(exc)[:240]
                benched = await run_db(self._mark_channel_health, channel_id, False, err)
                self._runtime_state[channel_id] = {"channel_id": channel_id, "channel_name": ch_name, "country": country, "state": "benched" if benched else "reconnecting", "error": err, "updated_at": utcnow().isoformat()}
                await self.bus.publish("stream_health", self._runtime_state[channel_id])
                if benched:
                    infill = await _sup_db(lambda s: pick_scoped_infill_standby(s, channel_id, self.settings.auto_infill_benched, self.settings.max_active_streams))
                    if infill is not None:
                        await self.bus.publish("stream_infill", infill)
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

    def _mark_channel_health(self, channel_id: str, ok: bool, error: Optional[str] = None, verified_lang: Optional[str] = None, increment_pulse: bool = False) -> bool:
        with db_session(get_engine()) as session:
            ch = session.get(Channel, channel_id)
            if not ch:
                return False
            if ok:
                ch.consecutive_failures, ch.last_ok_at, ch.last_error = 0, utcnow(), None
                ch.health_score = min(1.0, ch.health_score * 0.8 + 0.2)
                if verified_lang:
                    ch.verified_lang = verified_lang
                if increment_pulse:
                    ch.total_pulses = (ch.total_pulses or 0) + 1
                session.commit()
                return False
            ch.consecutive_failures = (ch.consecutive_failures or 0) + 1
            ch.health_score = max(0.05, ch.health_score * 0.75)
            ch.last_error = error
            benched = ch.consecutive_failures >= 6 and not ch.is_pinned_rt
            if benched:
                ch.is_active = False
            session.commit()
            return benched

    def _insert_pulse(
        self, speech_chunk: SpeechChunk, channel_name: str, country: str, asr_language: str,
        asr_lang_prob: float, asr_provider: str, text_src: str, text_en: str, clip_rel: str, emb_blob: Optional[bytes],
        asr_latency_ms: Optional[float] = None,
    ) -> tuple[dict[str, Any], int]:
        with db_session(get_engine()) as session:
            now_utc = utcnow()
            lang_clean = (asr_language or "en").strip().lower()[:16] or "en"
            pulse = TranscriptPulse(
                channel_id=speech_chunk.channel_id, channel_name=channel_name, country=country,
                t_start=speech_chunk.t_start, t_end=speech_chunk.t_end, duration_sec=speech_chunk.duration_sec,
                lang_src=lang_clean, lang_conf=asr_lang_prob, asr_provider=asr_provider, asr_latency_ms=asr_latency_ms,
                text_src=text_src, text_en=text_en, audio_clip_relpath=clip_rel, embedding_blob=emb_blob, created_at=now_utc,
            )
            session.add(pulse)
            b_hr = now_utc.replace(minute=0, second=0, microsecond=0)
            snap = get_catalog_index(session).by_id.get(speech_chunk.channel_id)
            rollup = session.query(HourlyChannelRollup).filter(
                HourlyChannelRollup.bucket_hour == b_hr, HourlyChannelRollup.channel_id == speech_chunk.channel_id, HourlyChannelRollup.lang_src == lang_clean,
            ).first()
            if rollup is None:
                session.add(HourlyChannelRollup(bucket_hour=b_hr, channel_id=speech_chunk.channel_id, country=country, lang_src=lang_clean, category=snap.category if snap else "news", pulse_count=1, speech_duration_sec=float(speech_chunk.duration_sec or 0.0)))
            else:
                rollup.pulse_count = (rollup.pulse_count or 0) + 1
                rollup.speech_duration_sec = float(rollup.speech_duration_sec or 0.0) + float(speech_chunk.duration_sec or 0.0)
            session.commit()
            return pulse.to_dict(), pulse.id

    async def _run_tracked_speech_chunk(self, speech_chunk: SpeechChunk, channel_name: str, country: str, language_hints: list[str], pinned_rt: bool) -> None:
        ch_id = speech_chunk.channel_id
        try:
            await self._process_speech_chunk(speech_chunk, channel_name, country, language_hints, pinned_rt)
        finally:
            rem = max(0, self._channel_pending_chunks.get(ch_id, 1) - 1)
            if rem == 0:
                self._channel_pending_chunks.pop(ch_id, None)
            else:
                self._channel_pending_chunks[ch_id] = rem

    async def _process_speech_chunk(self, speech_chunk: SpeechChunk, channel_name: str, country: str, language_hints: list[str], pinned_rt: bool) -> None:
        ch_lock = self._channel_asr_locks.setdefault(speech_chunk.channel_id, asyncio.Lock())
        async with ch_lock:
            async with self._asr_semaphore:
                tx = await self.asr.transcribe_chunk(
                    wav_bytes=speech_chunk.wav_bytes, pcm_s16le=speech_chunk.pcm_s16le,
                    channel_id=speech_chunk.channel_id, channel_name=channel_name,
                    language_hints=language_hints, pinned_realtime=pinned_rt,
                )
            if tx is None:
                return
            asr_res, text_en_raw = tx
            text_src = dedupe_boundary_overlap(self._last_text_by_channel.get(speech_chunk.channel_id, ""), asr_res.text)
            self._last_text_by_channel[speech_chunk.channel_id] = asr_res.text

        if is_hallucinated_or_junk(text_src):
            self.asr.record_junk_drop(asr_res.provider, asr_res.language)
            return
        text_en = text_src if asr_res.language.startswith("en") else (text_en_raw.strip() or text_src)
        clip_rel = await asyncio.get_running_loop().run_in_executor(self._vad_pool, save_proof_clip, speech_chunk.wav_bytes, self.settings.clips_dir, speech_chunk.channel_id, speech_chunk.t_start, self.settings.max_stored_clips)

        recent_q = self._channel_recent_en.setdefault(speech_chunk.channel_id, deque(maxlen=3))
        cutoff_ts = speech_chunk.t_start - timedelta(seconds=75)
        while recent_q and recent_q[0][0] < cutoff_ts:
            recent_q.popleft()
        prior_ctx = " ".join(seg_txt for _, seg_txt in recent_q).strip()
        recent_q.append((speech_chunk.t_end, text_en))

        core_text = text_en if asr_res.language.startswith("en") else f"{text_en}\n{text_src}"
        embed_input = f"[Broadcast: {channel_name} ({country}) | Preceding context: {prior_ctx[-500:]}]\nFocus segment: {core_text}" if prior_ctx else f"[Broadcast: {channel_name} ({country})]\n{core_text}"
        emb_blob = await self.embedder.embed_one(embed_input, is_query=False)
        pulse_dict, pulse_id = await run_db(self._insert_pulse, speech_chunk, channel_name, country, asr_res.language, asr_res.language_probability, asr_res.provider, text_src, text_en, clip_rel, emb_blob, asr_res.latency_ms)
        await run_db(self._mark_channel_health, speech_chunk.channel_id, True, None, asr_res.language, True)
        await self.bus.publish("pulse", {**pulse_dict, "pulse_id": pulse_id})
