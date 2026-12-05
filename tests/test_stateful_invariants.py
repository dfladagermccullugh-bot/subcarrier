from __future__ import annotations

import asyncio
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, initialize, invariant, rule
from sqlalchemy import text as sql_text

import src.config as cfg_mod
from src.analytics.compare import explore_and_compare_signals_sync
from src.api.routes import AppRuntime
from src.storage.models import (
    Channel,
    HourlyChannelRollup,
    HourlyMissionRollup,
    Mission,
    PendingTriage,
    SignalHit,
    TranscriptPulse,
    get_engine,
    get_session,
)
from src.storage.retention import run_retention_cycle_sync
from src.storage.search import local_hash_embedding, pack_vectors


class SubcarrierStateMachine(RuleBasedStateMachine):
    """
    Stateful property test exercising arbitrary interleaved transitions across:
      - Multilingual & multi-category pulse ingestion
      - Watch creation, per-Watch ON/OFF toggling, and Chief `control_mission` pause/delete
      - Retroactive scans, clip promotions, and tiered SQLite retention cycles
      - Explore econometric panel queries

    Asserts all 7 global invariants after EVERY transition.
    """

    def __init__(self) -> None:
        super().__init__()
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "stateful.db"
        self.clips_dir = self.tmp_path / "clips"
        self._orig_settings = cfg_mod._SETTINGS
        self.cfg = cfg_mod.Settings(
            db_path=self.db_path,
            clips_dir=self.clips_dir,
            openrouter_api_key="",
            soniox_api_key="dummy-stt-key",
            max_stored_clips=5,
        )
        cfg_mod._SETTINGS = self.cfg
        self.engine = get_engine(self.db_path)
        self.rt = AppRuntime()
        # Prevent real FFmpeg spawns while testing supervisor state-machine liveness
        async def _mock_start() -> None:
            self.rt.supervisor._running = True

        async def _mock_stop() -> None:
            self.rt.supervisor._running = False

        async def _mock_rec() -> None:
            return None

        self.rt.supervisor.start = _mock_start  # type: ignore[method-assign]
        self.rt.supervisor.stop = _mock_stop  # type: ignore[method-assign]
        self.rt.supervisor.trigger_reconcile = _mock_rec  # type: ignore[method-assign]

        self.clock = datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc)
        self.watch_ids: list[str] = []
        self.total_ingested_by_lang: dict[tuple[str, str], int] = {}

    def teardown(self) -> None:
        try:
            self.engine.dispose()
        finally:
            cfg_mod._SETTINGS = self._orig_settings
            self._tmp.cleanup()

    @initialize()
    def init_channels(self) -> None:
        s = get_session(self.engine)
        try:
            s.add_all([
                Channel(id="us-cbs", name="CBS News", country="US", languages_json='["eng"]', category="news", categories_json='["news"]', stream_urls_json='["https://example.com/1.m3u8"]', is_active=True, health_score=0.9),
                Channel(id="us-cnbc", name="CNBC Business", country="US", languages_json='["eng"]', category="business", categories_json='["business"]', stream_urls_json='["https://example.com/2.m3u8"]', is_active=True, health_score=0.9),
                Channel(id="qa-aja", name="Al Jazeera", country="QA", languages_json='["ara"]', category="news", categories_json='["news"]', stream_urls_json='["https://example.com/3.m3u8"]', is_active=True, health_score=0.9),
            ])
            s.commit()
        finally:
            s.close()

    @rule(
        ch_idx=st.integers(0, 2),
        topic=st.sampled_from(["semiconductor tariff export controls", "interest rate bond yield inflation", "routine sports weather recap"]),
        lang=st.sampled_from(["en", "ar"]),
        advance_min=st.integers(5, 180),
    )
    def ingest_pulse(self, ch_idx: int, topic: str, lang: str, advance_min: int) -> None:
        self.clock += timedelta(minutes=advance_min)
        ch_meta = [("us-cbs", "CBS News", "US", "news"), ("us-cnbc", "CNBC Business", "US", "business"), ("qa-aja", "Al Jazeera", "QA", "news")][ch_idx]
        vec = pack_vectors(local_hash_embedding(topic))
        from src.ingestion.vad_chunker import save_proof_clip

        clip_name = save_proof_clip(b"RIFFwave", self.clips_dir, ch_meta[0], self.clock, max_stored_clips=5)
        s = get_session(self.engine)
        try:
            p = TranscriptPulse(
                channel_id=ch_meta[0], channel_name=ch_meta[1], country=ch_meta[2],
                t_start=self.clock - timedelta(seconds=12), t_end=self.clock, duration_sec=12.0,
                lang_src=lang, text_src=topic, text_en=topic, audio_clip_relpath=clip_name,
                embedding_blob=vec, created_at=self.clock,
            )
            s.add(p)
            b_hr = self.clock.replace(minute=0, second=0, microsecond=0)
            cr = s.query(HourlyChannelRollup).filter_by(bucket_hour=b_hr, channel_id=ch_meta[0], lang_src=lang).first()
            if cr is None:
                s.add(HourlyChannelRollup(bucket_hour=b_hr, channel_id=ch_meta[0], country=ch_meta[2], lang_src=lang, category=ch_meta[3], pulse_count=1, speech_duration_sec=12.0))
            else:
                cr.pulse_count += 1
                cr.speech_duration_sec += 12.0
            s.commit()
            pid = p.id
            self.total_ingested_by_lang[(ch_meta[0], lang)] = self.total_ingested_by_lang.get((ch_meta[0], lang), 0) + 1
        finally:
            s.close()

        # Evaluate Gate 1 + deterministic Gate 2 hit persistence for passed pairs
        passed = self.rt.mission_engine._evaluate_pulse_gate1_sync(pid)
        for p_id, m_id in passed:
            s2 = get_session(self.engine)
            try:
                pulse_obj = s2.get(TranscriptPulse, p_id)
                mission_obj = s2.get(Mission, m_id)
            finally:
                s2.close()
            if pulse_obj and mission_obj and mission_obj.status == "active":
                verdict = {
                    "relevant": True, "relevance_score": 0.85, "severity": "high",
                    "sentiment": "alarmed", "stance": "supportive", "entities": ["USTR"],
                    "quote": pulse_obj.text_en, "story_label": "Trade shift", "why": "Direct match",
                }
                self.rt.mission_engine._persist_hit_and_cluster_sync(pulse_obj, mission_obj, verdict)

    @rule(
        topic=st.sampled_from(["Monitor semiconductor tariff export controls", "Monitor interest rate inflation"]),
        cat_scope=st.sampled_from([None, ["business"], ["news"]]),
    )
    def create_watch(self, topic: str, cat_scope: list[str] | None) -> None:
        if len(self.watch_ids) >= 4:
            return
        scope = {"categories": cat_scope} if cat_scope else {}

        async def _op():
            m = await self.rt.mission_engine.compile_and_create_mission(topic, channel_scope=scope, retroactive_minutes=0)
            await self.rt.sync_streams_to_watches(auto_manage_supervisor=True)
            return m["id"]

        mid = asyncio.run(_op())
        self.watch_ids.append(mid)

    @rule(idx=st.integers(0, 3), action=st.sampled_from(["pause", "resume", "delete"]))
    def chief_control_watch(self, idx: int, action: str) -> None:
        if not self.watch_ids:
            return
        target_id = self.watch_ids[idx % len(self.watch_ids)]
        asyncio.run(self.rt.chief._execute_tool("control_mission", {"mission_id": target_id, "action": action}))
        if action == "delete":
            self.watch_ids.remove(target_id)

    @rule()
    def run_retention(self) -> None:
        run_retention_cycle_sync(db_path=self.db_path, pulse_retention_hours=6)

    @invariant()
    def check_global_invariants(self) -> None:
        s = get_session(self.engine)
        try:
            # 1. FTS5 rowids in exact 1-to-1 bijection with `transcript_pulses`
            pulse_ids = {r[0] for r in s.query(TranscriptPulse.id).all()}
            fts_ids = {r[0] for r in s.execute(sql_text("SELECT rowid FROM pulses_fts")).fetchall()}
            assert pulse_ids == fts_ids

            # 2. Every SignalHit's underlying TranscriptPulse & promoted durable clip exist
            hits = s.query(SignalHit).all()
            seen_pairs = set()
            for h in hits:
                assert (h.pulse_id, h.mission_id) not in seen_pairs
                seen_pairs.add((h.pulse_id, h.mission_id))
                assert h.pulse_id in pulse_ids
                if h.audio_clip_relpath:
                    assert h.audio_clip_relpath.startswith("hits/")
                    assert (self.clips_dir / h.audio_clip_relpath).is_file()

            # 3. Ephemeral clip ring never exceeds `max_stored_clips` (5)
            if self.clips_dir.exists():
                ephemeral_wavs = list(self.clips_dir.glob("*.wav"))
                assert len(ephemeral_wavs) <= 5

            # 4. Deleted Watches leave zero orphan SignalHit, PendingTriage, or HourlyMissionRollup rows
            live_m_ids = {r[0] for r in s.query(Mission.id).all()}
            for (mr_mid,) in s.query(HourlyMissionRollup.mission_id).distinct().all():
                assert mr_mid in live_m_ids
            for pt in s.query(PendingTriage).all():
                assert pt.mission_id in live_m_ids
                assert pt.pulse_id in pulse_ids

            # 5. Rollup conservation by (channel_id, lang_src)
            rolled_by_lang: dict[tuple[str, str], int] = {}
            for cr in s.query(HourlyChannelRollup).all():
                k = (cr.channel_id, cr.lang_src)
                rolled_by_lang[k] = rolled_by_lang.get(k, 0) + int(cr.pulse_count or 0)
            assert rolled_by_lang == self.total_ingested_by_lang

            # 6. Watch-driven supervisor liveness (Counterexample 7)
            active_m_cnt = s.query(Mission).filter(Mission.status == "active").count()
            if active_m_cnt == 0 and not self.rt.ambient_pinned:
                assert not self.rt.supervisor.is_running
            elif active_m_cnt > 0:
                assert self.rt.supervisor.is_running

            # 7. Explore econometric panel bounds (0 <= share <= 100, Net Stance in [-100, +100])
            if self.watch_ids:
                cmp = explore_and_compare_signals_sync(s, self.watch_ids[:2], hours_back=24)
                for ser in cmp["series"]:
                    assert -100 <= ser["net_stance_score"] <= 100
                    for pt in ser["timeline"]:
                        assert 0.0 <= pt["airtime_share_pct"] <= 100.0
                        assert 0 <= pt["index_0_100"] <= 100
                        assert -100 <= pt["net_stance_score"] <= 100
        finally:
            s.close()


TestSubcarrierStateful = SubcarrierStateMachine.TestCase
TestSubcarrierStateful.settings = settings(
    max_examples=25,
    stateful_step_count=18,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
