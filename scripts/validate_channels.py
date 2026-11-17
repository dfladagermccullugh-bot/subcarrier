"""
Concurrent HLS Stream Pool Validator.

Probes candidate TV channels via isolated FFmpeg subprocesses + Silero VAD,
measures time-to-first-audio and speech ratio, and activates the fastest,
cleanest streams in `data/tv_garden.db` (without burning paid STT credits unless `--verify-asr` is passed).

Usage:
  python scripts/validate_channels.py --lang eng --target 30
"""
from __future__ import annotations

import argparse
import asyncio
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.asr.router import ASRRouter
from src.config import get_settings
from src.ingestion.supervisor import _kill_process_safe, build_ffmpeg_cmd
from src.ingestion.vad_chunker import (
    BYTES_PER_SAMPLE,
    SAMPLE_RATE,
    compute_speech_metrics,
    pcm_to_wav_bytes,
)
from src.storage.catalog import MISLABELED_ENG_EXCLUSIONS, seed_catalog_if_empty
from src.storage.models import Channel, get_engine, get_session


async def probe_single_channel(
    ch_id: str,
    ch_name: str,
    country: str,
    urls: list[str],
    langs: list[str],
    probe_sec: float = 8.0,
    timeout_sec: float = 14.0,
    asr: ASRRouter | None = None,
) -> dict:
    t0 = time.monotonic()
    target_bytes = int(probe_sec * SAMPLE_RATE * BYTES_PER_SAMPLE)
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0

    for url in urls[:2]:
        proc = None
        try:
            cmd = build_ffmpeg_cmd(url, rw_timeout_sec=timeout_sec)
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
                continue

            speech_ratio, _ = compute_speech_metrics(pcm)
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
            }
        except Exception:
            continue
        finally:
            _kill_process_safe(proc)

    return {
        "id": ch_id,
        "name": ch_name,
        "country": country,
        "ok": False,
        "elapsed_sec": round(time.monotonic() - t0, 2),
        "speech_ratio": 0.0,
    }


async def run_validation(
    lang: str,
    target_active: int,
    concurrency: int,
    verify_asr: bool,
    news_only: bool,
) -> None:
    engine = get_engine()
    session = get_session(engine)
    try:
        seed_catalog_if_empty(session)
        q = session.query(Channel).filter(
            Channel.is_geo_blocked.is_(False),
            Channel.languages_json.contains(lang.lower()),
        )
        if news_only:
            q = q.filter(Channel.category.in_(["news", "business"]))
        candidates = [
            ch
            for ch in q.all()
            if not (
                lang.lower().startswith("en")
                and any(ex in ch.name.lower() for ex in MISLABELED_ENG_EXCLUSIONS)
            )
        ]
        candidate_specs = [(c.id, c.name, c.country, c.stream_urls, c.languages) for c in candidates]
    finally:
        session.close()

    print(f"Probing {len(candidate_specs)} '{lang}' channels (concurrency={concurrency}, verify_asr={verify_asr})...")
    sem = asyncio.Semaphore(concurrency)
    asr = ASRRouter(get_settings()) if verify_asr else None

    async def _guarded(spec):
        async with sem:
            return await probe_single_channel(*spec, asr=asr)

    try:
        tasks = [asyncio.create_task(_guarded(s)) for s in candidate_specs]
        healthy: list[dict] = []
        done_count = 0

        for coro in asyncio.as_completed(tasks):
            r = await coro
            done_count += 1
            status = "LIVE" if r["ok"] else "DEAD"
            print(
                f"  [{done_count:3d}/{len(tasks)}] {status:4s} | {r['name'][:34]:34s} "
                f"({r['country']:2s}) | {r['elapsed_sec']:5.1f}s | vad={r['speech_ratio']:.2f}"
                + (f" | [{r['verified_lang']}] {r['preview']}" if r.get("verified_lang") else "")
            )
            if r["ok"]:
                if verify_asr and lang.lower().startswith("en") and r.get("verified_lang") not in {None, "en"}:
                    continue
                healthy.append(r)
    finally:
        if asr:
            await asr.close()

    # Rank by speech presence + fast connection speed
    healthy.sort(key=lambda x: (-(1 if x["speech_ratio"] >= 0.15 else 0), x["elapsed_sec"]))
    chosen_ids = {h["id"] for h in healthy[:target_active]}
    healthy_map = {h["id"]: h for h in healthy}

    session2 = get_session(engine)
    try:
        all_rows = session2.query(Channel).all()
        now = datetime.now(timezone.utc)
        for row in all_rows:
            if row.id in chosen_ids:
                h = healthy_map[row.id]
                row.is_active = True
                row.health_score = min(1.0, 0.75 + 0.25 * h["speech_ratio"])
                row.consecutive_failures = 0
                row.last_ok_at = now
                if h.get("verified_lang"):
                    row.verified_lang = h["verified_lang"]
            elif row.id in {s[0] for s in candidate_specs}:
                row.is_active = False
                if row.id not in healthy_map:
                    row.health_score = 0.15
        session2.commit()
    finally:
        session2.close()

    print(f"\nValidation complete: {len(healthy)} live streams found -> activated top {len(chosen_ids)} channels.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Validate live HLS TV streams and seed active pool")
    ap.add_argument("--lang", default="eng", help="Language code to probe (default: eng)")
    ap.add_argument("--target", type=int, default=30, help="Target active channels to enable (default: 30)")
    ap.add_argument("--concurrency", type=int, default=10, help="Parallel FFmpeg probes (default: 10)")
    ap.add_argument("--verify-asr", action="store_true", help="Also verify spoken language with configured ASR")
    ap.add_argument("--all-categories", action="store_true", help="Include non-news channels")
    args = ap.parse_args()

    asyncio.run(
        run_validation(
            lang=args.lang,
            target_active=args.target,
            concurrency=args.concurrency,
            verify_asr=args.verify_asr,
            news_only=not args.all_categories,
        )
    )


if __name__ == "__main__":
    main()
