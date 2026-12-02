from __future__ import annotations

import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _bench_ms(fn, iters: int = 5) -> float:
    samples = []
    for _ in range(iters):
        t0 = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - t0) * 1000.0)
    return statistics.median(samples)


def main() -> None:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db_path = Path(tmp) / "bench.db"
        os.environ["OPENROUTER_API_KEY"] = ""
        from fastapi.testclient import TestClient

        import src.config as cfg_mod
        import src.storage.models as sm
        from src.agents.mission_worker import MissionEngine
        from src.analytics.compare import explore_and_compare_signals_sync
        from src.api import routes
        from src.config import Settings
        from src.ingestion.vad_chunker import SAMPLE_RATE, StreamVADChunker
        from src.storage.catalog import seed_catalog_if_empty
        from src.storage.models import Mission, SignalCluster, SignalHit, TranscriptPulse, get_engine, get_session
        from src.storage.retention import run_retention_cycle_sync
        from src.storage.search import hybrid_search_pulses, local_hash_embedding, pack_vectors

        settings = Settings(db_path=db_path, clips_dir=Path(tmp) / "clips", openrouter_api_key="")
        cfg_mod._SETTINGS = settings
        routes.runtime.settings = settings
        routes.runtime.mission_engine.settings = settings
        engine = get_engine(db_path)

        s = get_session(engine)
        n_ch = seed_catalog_if_empty(s)
        s.close()

        # 1. Warm startup catalog check
        def _warm_boot():
            s2 = get_session(engine)
            try:
                seed_catalog_if_empty(s2)
            finally:
                s2.close()

        warm_boot_ms = _bench_ms(_warm_boot, iters=3)

        # Seed 1,000 pulses + 12 bucket-bound active Watches + 180 hits
        s = get_session(engine)
        ch_rows = s.query(routes.Channel).filter(routes.Channel.is_active.is_(True)).limit(20).all()
        now = datetime.now(timezone.utc)
        topics = [
            "semiconductor export controls lithography tariff retaliation",
            "central bank interest rate inflation bond yields",
            "maritime shipping lane blockade energy lng tankers",
            "housing zoning reform municipal transit legislature",
        ]
        vecs = [pack_vectors(local_hash_embedding(t)) for t in topics]
        pulses = []
        for i in range(1000):
            ch = ch_rows[i % len(ch_rows)]
            ts = now - timedelta(seconds=(1000 - i) * 30)
            txt = f"Live report {i}: {topics[i % len(topics)]} discussed on {ch.name}."
            pulses.append(
                TranscriptPulse(
                    channel_id=ch.id,
                    channel_name=ch.name,
                    country=ch.country,
                    t_start=ts - timedelta(seconds=12),
                    t_end=ts,
                    duration_sec=12.0,
                    lang_src="en",
                    text_src=txt,
                    text_en=txt,
                    embedding_blob=vecs[i % len(vecs)],
                    created_at=ts,
                )
            )
        s.add_all(pulses)
        s.commit()

        baskets = ["global_english", "multilingual_osint", "us_national_civic", "global_markets"]
        missions = []
        for m_idx in range(12):
            m_id = f"msn-bench-{m_idx:02d}"
            t = topics[m_idx % len(topics)]
            missions.append(
                Mission(
                    id=m_id,
                    title=f"Bench Watch {m_idx}",
                    objective_prompt=f"Monitor {t}",
                    status="active",
                    channel_scope_json=f'{{"basket_id": "{baskets[m_idx % len(baskets)]}"}}',
                    bm25_keywords_json='["semiconductor", "export controls", "tariff", "inflation"]',
                    exemplar_phrases_json=f'["{t}"]',
                    exemplar_embeddings_blob=vecs[m_idx % len(vecs)],
                    hit_count=15,
                    cluster_count=2,
                    created_at=now - timedelta(hours=12),
                    updated_at=now,
                )
            )
        s.add_all(missions)
        s.commit()

        all_pulse_ids = [r[0] for r in s.query(TranscriptPulse.id).order_by(TranscriptPulse.id.desc()).limit(200).all()]
        for h_idx in range(180):
            m = missions[h_idx % len(missions)]
            ch = ch_rows[h_idx % len(ch_rows)]
            cid = f"cls-{m.id}-{h_idx % 2}"
            if h_idx < 24 and not s.get(SignalCluster, cid):
                s.add(
                    SignalCluster(
                        id=cid,
                        mission_id=m.id,
                        cluster_title=f"Angle {h_idx}",
                        cluster_summary="Summary",
                        first_seen_channel_id=ch.id,
                        first_seen_channel_name=ch.name,
                        first_seen_at=now - timedelta(hours=3),
                        last_seen_at=now,
                        hit_count=5,
                        unique_channels_json=f'["{ch.name}"]',
                    )
                )
            s.add(
                SignalHit(
                    mission_id=m.id,
                    cluster_id=cid,
                    pulse_id=all_pulse_ids[h_idx],
                    channel_id=ch.id,
                    channel_name=ch.name,
                    country=ch.country,
                    lang_src="en",
                    relevance_score=0.85,
                    severity="high",
                    sentiment="negative" if h_idx % 2 == 0 else "positive",
                    stance="critical" if h_idx % 2 == 0 else "supportive",
                    verified_quote="semiconductor export controls lithography tariff retaliation",
                    created_at=now - timedelta(minutes=h_idx * 4),
                )
            )
        s.commit()
        s.close()

        me = MissionEngine(settings=settings)
        target_pids = all_pulse_ids[:20]

        # 2. Gate 1 across 20 pulses x 12 bucket-bound Watches (= 240 evaluations)
        gate1_20_ms = _bench_ms(lambda: [me._evaluate_pulse_gate1_sync(pid) for pid in target_pids], iters=3)

        # 3. Hybrid vector + FTS5 search over 1,000 pulses
        q_vec = vecs[0]

        def _search():
            s3 = get_session(engine)
            try:
                hybrid_search_pulses(s3, "semiconductor lithography tariff", query_vec_blob=q_vec, limit=25)
            finally:
                s3.close()

        search_ms = _bench_ms(_search, iters=7)

        # 4. GET /api/missions (12 Watches hydration)
        client = TestClient(routes.app, raise_server_exceptions=True)
        missions_api_ms = _bench_ms(lambda: client.get("/api/missions"), iters=5)

        # 5. Explore 4-series comparison (2 Watches + 2 ad-hoc terms)
        def _explore():
            s4 = get_session(engine)
            try:
                explore_and_compare_signals_sync(
                    s4,
                    queries=["msn-bench-00", "msn-bench-01", "lithography", "inflation"],
                    hours_back=24,
                    basket_id="global_english",
                    query_vectors={"lithography": vecs[0], "inflation": vecs[1]},
                )
            finally:
                s4.close()

        explore_ms = _bench_ms(_explore, iters=5)

        # 6. Retention & rollup cycle
        retention_ms = _bench_ms(lambda: run_retention_cycle_sync(db_path=db_path), iters=3)

        # 7. Streaming VAD over 48s of continuous mid-sentence speech (1s chunks)
        rng = np.random.default_rng(42)
        t_axis = np.linspace(0, 1.0, SAMPLE_RATE, endpoint=False)
        # Modulated multi-harmonic speech-band signal so Silero VAD detects active speech & exercises mid-sentence rechecks
        env = 0.5 + 0.45 * np.sin(2 * np.pi * 4.5 * t_axis)
        voiced = env * (
            0.4 * np.sin(2 * np.pi * 165 * t_axis)
            + 0.3 * np.sin(2 * np.pi * 495 * t_axis)
            + 0.2 * np.sin(2 * np.pi * 1150 * t_axis)
            + 0.06 * rng.standard_normal(SAMPLE_RATE)
        )
        pcm_1s = np.clip(voiced * 32767, -32768, 32767).astype(np.int16).tobytes()

        def _vad_stream():
            chkr = StreamVADChunker("bench-ch")
            t_cur = now
            for _ in range(48):
                t_cur += timedelta(seconds=1)
                chkr.feed_pcm(pcm_1s, now=t_cur)

        vad_ms = _bench_ms(_vad_stream, iters=3)

        print(f"Seeded channels: {n_ch}")
        print(f"1. warm_boot_catalog_ms      : {warm_boot_ms:8.2f} ms")
        print(f"2. gate1_20pulses_x12watches : {gate1_20_ms:8.2f} ms ({gate1_20_ms / 20.0:.2f} ms/pulse)")
        print(f"3. hybrid_search_1000_pulses : {search_ms:8.2f} ms")
        print(f"4. get_api_missions_12watches: {missions_api_ms:8.2f} ms")
        print(f"5. explore_4series_24h_ms    : {explore_ms:8.2f} ms")
        print(f"6. retention_rollup_cycle_ms : {retention_ms:8.2f} ms")
        print(f"7. vad_48s_stream_ms         : {vad_ms:8.2f} ms")
        engine.dispose()


if __name__ == "__main__":
    main()
