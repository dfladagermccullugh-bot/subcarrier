from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func

from ..agents.baseline import compute_mission_baseline_movement
from ..agents.chief import ChiefAgent
from ..agents.discovery import (
    compute_global_discovery,
    compute_mission_coverage,
    compute_mission_suggestions,
    compute_watch_surface_summary,
)
from ..agents.embeddings import EmbeddingClient
from ..agents.mission_worker import MissionEngine
from ..analytics.compare import explore_and_compare_signals_sync
from ..analytics.exports import (
    build_codebook_payload,
    serialize_panel_export,
    serialize_utterances_export,
)
from ..asr.router import ASRRouter
from ..config import ROOT_DIR, Settings, get_settings
from ..core.bus import get_event_bus
from ..ingestion.supervisor import StreamSupervisor, probe_channel_stream
from .mcp_server import MCP_EXPOSED_CAPABILITIES, build_mcp_server
from .protocols import build_a2a_agent_card, handle_a2a_jsonrpc, stream_resumable_sse
from ..storage.catalog import (
    NON_OSINT_CATEGORIES,
    add_custom_channel,
    apply_basket,
    apply_stream_pack,
    channel_matches_languages,
    delete_custom_basket,
    expand_lang_variants,
    get_catalog_facets,
    list_baskets,
    list_stream_packs,
    preview_basket_spec,
    reconcile_watch_driven_channels,
    seed_catalog_if_empty,
    upsert_custom_basket,
)
from ..storage.models import (
    Channel,
    ChatMessage,
    Mission,
    SignalAlert,
    SignalCluster,
    SignalHit,
    StreamBasket,
    TranscriptPulse,
    get_engine,
    get_session,
    run_db,
)
from ..storage.retention import RetentionWorker, backfill_hourly_rollups_sync
from ..storage.search import hybrid_search_pulses

logger = logging.getLogger(__name__)


class AppRuntime:
    def __init__(self) -> None:
        self.settings: Settings = get_settings()
        self.bus = get_event_bus()
        self.embedder = EmbeddingClient(self.settings)
        self.asr_router = ASRRouter(self.settings)
        self.supervisor = StreamSupervisor(
            settings=self.settings,
            bus=self.bus,
            asr_router=self.asr_router,
            embedder=self.embedder,
        )
        self.mission_engine = MissionEngine(
            settings=self.settings,
            bus=self.bus,
            embedder=self.embedder,
            live_channel_checker=lambda ch_id: ch_id in self.supervisor.active_channel_ids,
        )
        self.retention_worker = RetentionWorker(self.settings)
        self.chief = ChiefAgent(
            mission_engine=self.mission_engine,
            supervisor=self.supervisor,
            embedder=self.embedder,
            settings=self.settings,
            bus=self.bus,
        )
        # True when operator explicitly leaves ambient streams running even with 0 ON Watches
        self.ambient_pinned: bool = False

    async def sync_streams_to_watches(self, auto_manage_supervisor: bool = True) -> dict[str, Any]:
        """
        Demand-driven stream reconciliation:
          - Unions Channel Buckets across all currently ON (`active`) Watches.
          - Auto-starts live stream listening when >=1 Watch is ON (if STT keys exist).
          - Auto-pauses stream listening when 0 Watches remain ON (unless `ambient_pinned` is True).
        """
        def _reconcile_db() -> dict[str, Any]:
            s = get_session(get_engine())
            try:
                return reconcile_watch_driven_channels(
                    s, max_active_streams=self.settings.max_active_streams
                )
            finally:
                s.close()

        rec = await run_db(_reconcile_db)
        if auto_manage_supervisor:
            if rec["active_watch_count"] > 0:
                if self.settings.configured_asr_providers():
                    if not self.supervisor.is_running:
                        await self.supervisor.start()
                    await self.supervisor.trigger_reconcile()
            elif not self.ambient_pinned:
                if self.supervisor.is_running:
                    await self.supervisor.stop()
        elif self.supervisor.is_running:
            await self.supervisor.trigger_reconcile()

        return {
            **rec,
            "ingestion_running": self.supervisor.is_running,
            "ambient_pinned": self.ambient_pinned,
        }

    def reload_settings(self) -> None:
        new_settings = get_settings(reload=True)
        self.settings = new_settings
        self.embedder.settings = new_settings
        self.asr_router.settings = new_settings
        self.supervisor.settings = new_settings
        self.mission_engine.settings = new_settings
        self.retention_worker.settings = new_settings
        self.chief.settings = new_settings


runtime = AppRuntime()
mcp_server = build_mcp_server(lambda: runtime)
mcp_http_app = mcp_server.http_app(path="/", stateless_http=True)


def _seed_startup_catalog() -> None:
    engine = get_engine()
    session = get_session(engine)
    try:
        seed_catalog_if_empty(session)
        backfill_hourly_rollups_sync(session)
    finally:
        session.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await run_db(_seed_startup_catalog)

    await runtime.mission_engine.start()
    await runtime.retention_worker.start()
    if runtime.settings.auto_start_ingestion and runtime.settings.configured_asr_providers():
        await runtime.supervisor.start()
    else:
        logger.info("StreamSupervisor standing by until engaged via UI or /api/ingestion/start.")

    try:
        async with mcp_http_app.lifespan(_app):
            yield
    finally:
        await runtime.supervisor.stop()
        await runtime.retention_worker.stop()
        await runtime.mission_engine.stop()
        await runtime.chief.close()
        await runtime.asr_router.close()
        await runtime.embedder.close()


app = FastAPI(
    title="Subcarrier — Global Broadcast Intelligence",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

CLIPS_DIR = get_settings().clips_dir
CLIPS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/clips", StaticFiles(directory=str(CLIPS_DIR)), name="clips")
app.mount("/mcp", mcp_http_app, name="mcp")


# --- Request Schemas ---


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"


class CreateMissionRequest(BaseModel):
    objective_prompt: str
    title: Optional[str] = None
    basket_id: Optional[str] = None
    countries: Optional[list[str]] = None
    channel_ids: Optional[list[str]] = None
    languages: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    auto_start_streams: bool = False


class UpdateMissionRequest(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = None
    objective_prompt: Optional[str] = None
    channel_scope: Optional[dict[str, Any]] = None
    basket_id: Optional[str] = None
    bm25_keywords: Optional[list[str]] = None
    exemplar_phrases: Optional[list[str]] = None
    rescan_minutes: int = 0
    sync_streams: bool = False


class ToggleWatchRequest(BaseModel):
    enabled: bool
    auto_manage_streams: bool = True


class RecompileMissionRequest(BaseModel):
    objective_prompt: Optional[str] = None
    rescan_minutes: int = 90


class UpsertBasketRequest(BaseModel):
    id: Optional[str] = None
    name: str
    description: str = ""
    countries: Optional[list[str]] = None
    languages: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    excluded_categories: Optional[list[str]] = None
    search_query: str = ""
    manual_channel_ids: Optional[list[str]] = None
    excluded_channel_ids: Optional[list[str]] = None
    max_channels: int = 25
    auto_infill: Optional[bool] = None
    activate_now: bool = True


class PreviewBasketRequest(BaseModel):
    countries: Optional[list[str]] = None
    languages: Optional[list[str]] = None
    categories: Optional[list[str]] = None
    excluded_categories: Optional[list[str]] = None
    search_query: str = ""
    manual_channel_ids: Optional[list[str]] = None
    excluded_channel_ids: Optional[list[str]] = None
    limit: int = 25


class AckAlertsRequest(BaseModel):
    alert_id: Optional[int] = None
    mission_id: Optional[str] = None
    acknowledge_all: bool = False


class UpdateChannelRequest(BaseModel):
    is_active: Optional[bool] = None
    is_pinned_rt: Optional[bool] = None


class AddCustomChannelRequest(BaseModel):
    name: str
    stream_url: str
    country: str = "US"
    language: str = "eng"
    category: str = "custom"
    region: Optional[str] = None


class ApplyPackRequest(BaseModel):
    replace_existing: bool = True
    limit: Optional[int] = None


class ProbeChannelsRequest(BaseModel):
    channel_ids: Optional[list[str]] = None
    probe_sec: float = 5.0
    timeout_sec: float = 10.0
    auto_bench_dead: bool = False


class SynthesizeMissionRequest(BaseModel):
    rescan_minutes: int = 0


class UpdateKeysRequest(BaseModel):
    openrouter_api_key: Optional[str] = None
    soniox_api_key: Optional[str] = None
    groq_api_key: Optional[str] = None
    deepgram_api_key: Optional[str] = None
    elevenlabs_api_key: Optional[str] = None
    chief_model: Optional[str] = None
    synthesis_model: Optional[str] = None
    triage_model: Optional[str] = None
    decision_model: Optional[str] = None
    embedding_model: Optional[str] = None
    enable_jev_gate: Optional[bool] = None
    max_active_streams: Optional[int] = None
    auto_infill_benched: Optional[bool] = None
    alert_webhook_url: Optional[str] = None
    pulse_retention_hours: Optional[int] = None


# --- Endpoints ---


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": "2.0.0"}


@app.get("/api/status")
def system_status() -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        now = datetime.now(timezone.utc)
        since_60m = now - timedelta(minutes=60)
        since_5m = now - timedelta(minutes=5)

        total_channels = session.query(func.count(Channel.id)).scalar() or 0
        active_channels = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0
        pulses_total = session.query(func.count(TranscriptPulse.id)).scalar() or 0
        pulses_60m = (
            session.query(func.count(TranscriptPulse.id))
            .filter(TranscriptPulse.created_at >= since_60m)
            .scalar()
            or 0
        )
        pulses_5m = (
            session.query(func.count(TranscriptPulse.id))
            .filter(TranscriptPulse.created_at >= since_5m)
            .scalar()
            or 0
        )
        active_missions = (
            session.query(func.count(Mission.id)).filter(Mission.status == "active").scalar() or 0
        )
        total_hits = session.query(func.count(SignalHit.id)).scalar() or 0
        unacked_alerts = (
            session.query(func.count(SignalAlert.id))
            .filter(SignalAlert.acknowledged.is_(False))
            .scalar()
            or 0
        )
        active_basket_row = (
            session.query(StreamBasket)
            .filter(StreamBasket.is_active_basket.is_(True))
            .first()
        )

        sup = runtime.supervisor.status_snapshot()
        return {
            "ingestion_running": sup["running"],
            "ambient_pinned": runtime.ambient_pinned,
            "active_workers": sup["active_workers"],
            "max_active_streams": sup["max_active_streams"],
            "auto_infill_benched": runtime.settings.auto_infill_benched,
            "active_basket": active_basket_row.to_dict() if active_basket_row else None,
            "active_channels_count": int(active_channels),
            "catalog_channels_count": int(total_channels),
            "pulses_total": int(pulses_total),
            "pulses_last_60m": int(pulses_60m),
            "pulses_per_min": round(int(pulses_5m) / 5.0, 2),
            "active_missions_count": int(active_missions),
            "total_hits_count": int(total_hits),
            "unacknowledged_alerts_count": int(unacked_alerts),
            "llm_configured": bool(runtime.settings.openrouter_api_key),
            "chief_model": runtime.settings.chief_model,
            "triage_model": runtime.settings.triage_model,
            "asr": sup["asr"],
            "retention": runtime.retention_worker.status_snapshot(),
            "stream_states": sup["streams"],
        }
    finally:
        session.close()


@app.post("/api/ingestion/start")
async def start_ingestion(pin_ambient: bool = True) -> dict[str, Any]:
    if not runtime.settings.configured_asr_providers():
        raise HTTPException(
            status_code=400,
            detail="Configure at least one STT API key (Soniox, Groq, Deepgram, ElevenLabs, or OpenRouter) before starting live ingestion.",
        )
    if pin_ambient:
        runtime.ambient_pinned = True
    await runtime.supervisor.start()
    await runtime.supervisor.trigger_reconcile()
    return {
        "status": "started",
        "ambient_pinned": runtime.ambient_pinned,
        "snapshot": runtime.supervisor.status_snapshot(),
    }


@app.post("/api/ingestion/stop")
async def stop_ingestion() -> dict[str, Any]:
    runtime.ambient_pinned = False
    await runtime.supervisor.stop()
    return {"status": "stopped", "ambient_pinned": False}


@app.get("/api/channels")
def list_channels(
    active_only: bool = False,
    country: Optional[str] = None,
    countries: Optional[str] = None,
    language: Optional[str] = None,
    languages: Optional[str] = None,
    category: Optional[str] = None,
    categories: Optional[str] = None,
    exclude_non_osint: bool = False,
    search: Optional[str] = None,
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(Channel)
        if active_only:
            q = q.filter(Channel.is_active.is_(True))

        country_list = [
            c.strip().upper()
            for raw in (countries or country or "").split(",")
            for c in [raw]
            if c.strip()
        ]
        if len(country_list) == 1:
            q = q.filter(Channel.country == country_list[0])
        elif len(country_list) > 1:
            q = q.filter(Channel.country.in_(country_list))

        if exclude_non_osint:
            q = q.filter(~Channel.category.in_(list(NON_OSINT_CATEGORIES)))

        if search:
            pat = f"%{search.strip()}%"
            q = q.filter(
                (Channel.name.ilike(pat))
                | (Channel.region.ilike(pat))
                | (Channel.country.ilike(pat))
                | (Channel.network.ilike(pat))
            )

        lang_list = [
            l.strip().lower()
            for raw in (languages or language or "").split(",")
            for l in [raw]
            if l.strip()
        ]
        cat_list = {
            c.strip().lower()
            for raw in (categories or category or "").split(",")
            for c in [raw]
            if c.strip()
        }

        if not lang_list and not cat_list:
            total = q.count()
            rows = (
                q.order_by(
                    Channel.is_active.desc(),
                    Channel.is_pinned_rt.desc(),
                    Channel.health_score.desc(),
                    Channel.name.asc(),
                )
                .offset(offset)
                .limit(limit)
                .all()
            )
        else:
            candidates = (
                q.order_by(
                    Channel.is_active.desc(),
                    Channel.is_pinned_rt.desc(),
                    Channel.health_score.desc(),
                    Channel.name.asc(),
                )
                .all()
            )
            filtered = []
            for ch in candidates:
                if lang_list and not channel_matches_languages(ch.languages, lang_list):
                    continue
                if cat_list and not ({c.lower() for c in ch.categories} & cat_list):
                    continue
                filtered.append(ch)
            total = len(filtered)
            rows = filtered[offset : offset + limit]

        live_states = runtime.supervisor.status_snapshot()["streams"]
        items = []
        for r in rows:
            d = r.to_dict()
            st = live_states.get(r.id)
            d["runtime_state"] = st["state"] if st else ("idle" if r.is_active else "off")
            items.append(d)

        return {"total": total, "items": items}
    finally:
        session.close()


@app.get("/api/channels/facets")
def get_channel_facets_endpoint() -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        return get_catalog_facets(session)
    finally:
        session.close()


@app.get("/api/channels/baskets")
def get_baskets_endpoint() -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        return {"items": list_baskets(session)}
    finally:
        session.close()


@app.post("/api/channels/baskets/preview")
def preview_basket_endpoint(req: PreviewBasketRequest) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        return preview_basket_spec(
            session=session,
            countries=req.countries,
            languages=req.languages,
            categories=req.categories,
            excluded_categories=req.excluded_categories,
            search_query=req.search_query,
            manual_channel_ids=req.manual_channel_ids,
            excluded_channel_ids=req.excluded_channel_ids,
            limit=max(1, min(100, req.limit)),
        )
    finally:
        session.close()


@app.post("/api/channels/baskets")
async def save_basket_endpoint(req: UpsertBasketRequest) -> dict[str, Any]:
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="Basket name cannot be empty")

    def _save_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            basket = upsert_custom_basket(
                session=session,
                name=req.name,
                description=req.description,
                basket_id=req.id,
                countries=req.countries,
                languages=req.languages,
                categories=req.categories,
                excluded_categories=req.excluded_categories,
                search_query=req.search_query,
                manual_channel_ids=req.manual_channel_ids,
                excluded_channel_ids=req.excluded_channel_ids,
                max_channels=req.max_channels,
                auto_infill=req.auto_infill,
            )
            if req.activate_now:
                applied = apply_basket(
                    session=session,
                    basket_id=basket.id,
                    limit_override=basket.max_channels,
                    replace_existing=True,
                )
                return {"basket": basket.to_dict(), "applied": applied}
            return {"basket": basket.to_dict(), "applied": None}
        finally:
            session.close()

    res = await run_db(_save_sync)
    if req.activate_now:
        await runtime.supervisor.trigger_reconcile()
    return res


@app.post("/api/channels/baskets/{basket_id}/apply")
async def apply_basket_endpoint(
    basket_id: str,
    req: Optional[ApplyPackRequest] = None,
) -> dict[str, Any]:
    limit = req.limit if (req and req.limit) else None
    replace_existing = req.replace_existing if req is not None else True

    def _apply_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            return apply_basket(
                session=session,
                basket_id=basket_id,
                limit_override=limit,
                replace_existing=replace_existing,
            )
        finally:
            session.close()

    try:
        out = await run_db(_apply_sync)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))

    await runtime.supervisor.trigger_reconcile()
    return out


@app.delete("/api/channels/baskets/{basket_id}")
async def delete_basket_endpoint(basket_id: str) -> dict[str, Any]:
    def _del_sync() -> bool:
        session = get_session(get_engine())
        try:
            return delete_custom_basket(session, basket_id)
        finally:
            session.close()

    ok = await run_db(_del_sync)
    if not ok:
        raise HTTPException(status_code=404, detail="Custom basket not found (built-in presets cannot be deleted)")
    return {"status": "deleted", "id": basket_id}


@app.patch("/api/channels/{channel_id}")
async def update_channel(channel_id: str, req: UpdateChannelRequest) -> dict[str, Any]:
    def _update_sync() -> Optional[dict[str, Any]]:
        session = get_session(get_engine())
        try:
            ch = session.get(Channel, channel_id)
            if not ch:
                return None
            if req.is_active is not None:
                ch.is_active = req.is_active
                if req.is_active:
                    ch.consecutive_failures = 0
                else:
                    ch.is_pinned_rt = False
            if req.is_pinned_rt is not None:
                ch.is_pinned_rt = req.is_pinned_rt
                if req.is_pinned_rt:
                    ch.is_active = True
            session.commit()
            return ch.to_dict()
        finally:
            session.close()

    out = await run_db(_update_sync)
    if out is None:
        raise HTTPException(status_code=404, detail="Channel not found")

    await runtime.supervisor.trigger_reconcile()
    return out


@app.post("/api/channels/custom")
async def create_custom_channel(req: AddCustomChannelRequest) -> dict[str, Any]:
    def _create_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            ch = add_custom_channel(
                session=session,
                name=req.name,
                stream_url=req.stream_url,
                country=req.country,
                language=req.language,
                category=req.category,
                region=req.region,
                activate=True,
            )
            return ch.to_dict()
        finally:
            session.close()

    out = await run_db(_create_sync)
    await runtime.supervisor.trigger_reconcile()
    return out


@app.get("/api/channels/packs")
def get_channel_packs() -> dict[str, Any]:
    return {"items": list_stream_packs()}


@app.post("/api/channels/packs/{pack_id}")
async def activate_channel_pack(
    pack_id: str,
    req: Optional[ApplyPackRequest] = None,
) -> dict[str, Any]:
    limit = (req.limit if req and req.limit else None) or runtime.settings.max_active_streams
    replace_existing = req.replace_existing if req is not None else True

    def _apply_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            return apply_stream_pack(
                session=session,
                pack_id=pack_id,
                limit=limit,
                replace_existing=replace_existing,
            )
        finally:
            session.close()

    try:
        result = await run_db(_apply_sync)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    await runtime.supervisor.trigger_reconcile()
    return result


@app.post("/api/channels/probe")
async def probe_channels_endpoint(req: Optional[ProbeChannelsRequest] = None) -> dict[str, Any]:
    cfg = req or ProbeChannelsRequest()
    probe_sec = max(2.0, min(10.0, cfg.probe_sec))
    timeout_sec = max(4.0, min(20.0, cfg.timeout_sec))

    def _load_targets_sync() -> list[tuple[str, str, str, list[str], list[str]]]:
        session = get_session(get_engine())
        try:
            q = session.query(Channel)
            if cfg.channel_ids:
                q = q.filter(Channel.id.in_(cfg.channel_ids))
            else:
                q = q.filter(Channel.is_active.is_(True))
            rows = (
                q.order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc())
                .limit(35)
                .all()
            )
            return [(r.id, r.name, r.country, r.stream_urls, r.languages) for r in rows]
        finally:
            session.close()

    targets = await run_db(_load_targets_sync)
    if not targets:
        return {"probed_count": 0, "live_count": 0, "dead_count": 0, "benched_count": 0, "results": []}

    sem = asyncio.Semaphore(8)

    async def _guarded_probe(spec: tuple[str, str, str, list[str], list[str]]) -> dict[str, Any]:
        async with sem:
            return await probe_channel_stream(
                ch_id=spec[0],
                ch_name=spec[1],
                country=spec[2],
                urls=spec[3],
                langs=spec[4],
                probe_sec=probe_sec,
                timeout_sec=timeout_sec,
            )

    results = list(await asyncio.gather(*(_guarded_probe(t) for t in targets)))
    by_id = {r["id"]: r for r in results}

    def _save_probe_results_sync() -> int:
        session = get_session(get_engine())
        benched = 0
        now = datetime.now(timezone.utc)
        try:
            rows = session.query(Channel).filter(Channel.id.in_(list(by_id.keys()))).all()
            for row in rows:
                res = by_id[row.id]
                if res["ok"]:
                    row.consecutive_failures = 0
                    row.health_score = min(1.0, round(0.70 + 0.30 * float(res["speech_ratio"]), 3))
                    row.last_ok_at = now
                    row.last_error = None
                else:
                    row.consecutive_failures = (row.consecutive_failures or 0) + 1
                    row.health_score = max(0.05, round(row.health_score * 0.6, 3))
                    row.last_error = res.get("error") or "Probe failed"
                    if cfg.auto_bench_dead and row.is_active and not row.is_pinned_rt:
                        row.is_active = False
                        benched += 1
            session.commit()
            return benched
        finally:
            session.close()

    benched_count = await run_db(_save_probe_results_sync)
    if benched_count > 0:
        await runtime.supervisor.trigger_reconcile()

    live_count = sum(1 for r in results if r["ok"])
    return {
        "probed_count": len(results),
        "live_count": live_count,
        "dead_count": len(results) - live_count,
        "benched_count": benched_count,
        "results": results,
    }


@app.get("/api/pulses")
async def get_pulses(
    query: Optional[str] = None,
    channel_id: Optional[str] = None,
    country: Optional[str] = None,
    minutes_back: int = Query(180, ge=5, le=10080),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    q_clean = query.strip() if query and query.strip() else None
    q_vec = await runtime.embedder.embed_one(q_clean, is_query=True) if q_clean else None

    def _query_pulses_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            if q_clean:
                items = hybrid_search_pulses(
                    session,
                    query_text=q_clean,
                    query_vec_blob=q_vec,
                    minutes_back=minutes_back,
                    country=country,
                    channel_id=channel_id,
                    limit=limit,
                )
                return {"total": len(items), "items": items}

            since = datetime.now(timezone.utc) - timedelta(minutes=minutes_back)
            q = session.query(TranscriptPulse).filter(TranscriptPulse.created_at >= since)
            if channel_id:
                q = q.filter(TranscriptPulse.channel_id == channel_id)
            if country:
                q = q.filter(TranscriptPulse.country == country.upper().strip())
            rows = q.order_by(TranscriptPulse.id.desc()).limit(limit).all()
            return {"total": len(rows), "items": [r.to_dict() for r in rows]}
        finally:
            session.close()

    return await run_db(_query_pulses_sync)


@app.get("/api/missions")
def list_missions(status: Optional[str] = None) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(Mission).order_by(Mission.updated_at.desc())
        if status and status != "all":
            q = q.filter(Mission.status == status)
        missions = q.all()
        ing_running = runtime.supervisor.is_running

        result_items = []
        for m in missions:
            d = m.to_dict()
            clusters = (
                session.query(SignalCluster)
                .filter(SignalCluster.mission_id == m.id)
                .order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc())
                .limit(8)
                .all()
            )
            recent_hits = (
                session.query(SignalHit)
                .filter(SignalHit.mission_id == m.id)
                .order_by(SignalHit.created_at.desc())
                .limit(12)
                .all()
            )
            baseline = compute_mission_baseline_movement(session, m)
            coverage = compute_mission_coverage(session, m, ingestion_running=ing_running)
            surface = compute_watch_surface_summary(m, baseline, clusters, recent_hits)
            suggestions = compute_mission_suggestions(
                session, m, baseline, clusters, recent_hits, coverage
            )
            d["baseline"] = baseline
            d["coverage"] = coverage
            d["surface"] = surface
            d["suggestions"] = suggestions
            d["clusters"] = [c.to_dict() for c in clusters]
            d["recent_hits"] = [h.to_dict() for h in recent_hits]
            result_items.append(d)

        return {"total": len(result_items), "items": result_items}
    finally:
        session.close()


@app.post("/api/missions")
async def create_mission(req: CreateMissionRequest) -> dict[str, Any]:
    if not req.objective_prompt.strip():
        raise HTTPException(status_code=400, detail="objective_prompt cannot be empty")
    scope: dict[str, Any] = {}
    if req.basket_id and req.basket_id.strip():
        scope["basket_id"] = req.basket_id.strip()
    if req.countries:
        scope["countries"] = req.countries
    if req.channel_ids:
        scope["channel_ids"] = req.channel_ids
    if req.languages:
        scope["languages"] = req.languages
    if req.categories:
        scope["categories"] = req.categories
    mission = await runtime.mission_engine.compile_and_create_mission(
        objective_prompt=req.objective_prompt,
        title=req.title,
        channel_scope=scope,
    )
    await runtime.sync_streams_to_watches(auto_manage_supervisor=req.auto_start_streams)
    return await run_db(get_mission_detail, mission["id"])


@app.get("/api/missions/{mission_id}")
def get_mission_detail(mission_id: str) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        m = session.get(Mission, mission_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mission not found")
        clusters = (
            session.query(SignalCluster)
            .filter(SignalCluster.mission_id == mission_id)
            .order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc())
            .limit(15)
            .all()
        )
        hits = (
            session.query(SignalHit)
            .filter(SignalHit.mission_id == mission_id)
            .order_by(SignalHit.created_at.desc())
            .limit(40)
            .all()
        )
        baseline = compute_mission_baseline_movement(session, m)
        coverage = compute_mission_coverage(session, m, ingestion_running=runtime.supervisor.is_running)
        surface = compute_watch_surface_summary(m, baseline, clusters, hits)
        suggestions = compute_mission_suggestions(session, m, baseline, clusters, hits, coverage)
        d = m.to_dict()
        d["baseline"] = baseline
        d["coverage"] = coverage
        d["surface"] = surface
        d["suggestions"] = suggestions
        d["clusters"] = [c.to_dict() for c in clusters]
        d["recent_hits"] = [h.to_dict() for h in hits]
        return d
    finally:
        session.close()


@app.patch("/api/missions/{mission_id}")
async def update_mission(mission_id: str, req: UpdateMissionRequest) -> dict[str, Any]:
    merged_scope = req.channel_scope
    if req.basket_id is not None:
        def _merge_basket() -> Optional[dict[str, Any]]:
            s = get_session(get_engine())
            try:
                m = s.get(Mission, mission_id)
                if not m:
                    return None
                base_sc = dict(req.channel_scope if req.channel_scope is not None else (m.channel_scope or {}))
                if req.basket_id and req.basket_id.strip() and req.basket_id != "default":
                    base_sc["basket_id"] = req.basket_id.strip()
                else:
                    base_sc.pop("basket_id", None)
                return base_sc
            finally:
                s.close()

        merged_scope = await run_db(_merge_basket)
        if merged_scope is None:
            raise HTTPException(status_code=404, detail="Mission not found")

    out = await runtime.mission_engine.update_mission_harness(
        mission_id,
        status=req.status,
        title=req.title,
        objective_prompt=req.objective_prompt,
        channel_scope=merged_scope,
        bm25_keywords=req.bm25_keywords,
        exemplar_phrases=req.exemplar_phrases,
        rescan_minutes=req.rescan_minutes,
    )
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")

    await runtime.sync_streams_to_watches(auto_manage_supervisor=req.sync_streams)
    return await run_db(get_mission_detail, mission_id)


@app.post("/api/missions/{mission_id}/toggle")
async def toggle_watch_endpoint(mission_id: str, req: ToggleWatchRequest) -> dict[str, Any]:
    next_status = "active" if req.enabled else "paused"
    out = await runtime.mission_engine.update_mission_harness(mission_id, status=next_status)
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    streams = await runtime.sync_streams_to_watches(auto_manage_supervisor=req.auto_manage_streams)
    detail = await run_db(get_mission_detail, mission_id)
    return {"watch": detail, "streams": streams}


@app.post("/api/missions/{mission_id}/recompile")
async def recompile_mission_endpoint(
    mission_id: str,
    req: Optional[RecompileMissionRequest] = None,
) -> dict[str, Any]:
    cfg = req or RecompileMissionRequest()
    out = await runtime.mission_engine.recompile_mission_anchors(
        mission_id,
        objective_prompt_override=cfg.objective_prompt,
        rescan_minutes=cfg.rescan_minutes,
    )
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return await run_db(get_mission_detail, mission_id)


@app.delete("/api/missions/{mission_id}")
async def delete_mission(mission_id: str) -> dict[str, Any]:
    deleted = await runtime.mission_engine.delete_mission(mission_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Mission not found")
    await runtime.sync_streams_to_watches(auto_manage_supervisor=False)
    return {"status": "deleted", "id": mission_id}


@app.get("/api/explore")
async def explore_signals_endpoint(
    q: Optional[str] = None,
    hours_back: int = Query(24, ge=1, le=336),
    basket_id: Optional[str] = None,
    countries: Optional[str] = None,
    languages: Optional[str] = None,
) -> dict[str, Any]:
    queries = [item.strip() for item in (q or "").split(",") if item.strip()][:5]
    country_list = [c.strip().upper() for c in (countries or "").split(",") if c.strip()] or None
    lang_list = [l.strip().lower() for l in (languages or "").split(",") if l.strip()] or None

    query_vecs: dict[str, Optional[bytes]] = {}
    for q_item in queries:
        if not q_item.startswith("msn-"):
            query_vecs[q_item] = await runtime.embedder.embed_one(q_item, is_query=True)

    def _run_sync() -> dict[str, Any]:
        session = get_session(get_engine())
        try:
            return explore_and_compare_signals_sync(
                session,
                queries=queries,
                hours_back=hours_back,
                basket_id=basket_id,
                countries=country_list,
                languages=lang_list,
                query_vectors=query_vecs,
            )
        finally:
            session.close()

    return await run_db(_run_sync)


@app.get("/api/exports/panel")
async def export_panel_endpoint(
    q: Optional[str] = None,
    hours_back: int = Query(24, ge=1, le=336),
    basket_id: Optional[str] = None,
    countries: Optional[str] = None,
    languages: Optional[str] = None,
    format: str = Query("parquet"),
):
    comparison = await explore_signals_endpoint(
        q=q,
        hours_back=hours_back,
        basket_id=basket_id,
        countries=countries,
        languages=languages,
    )
    payload_bytes, media_type, filename = serialize_panel_export(comparison, fmt=format)
    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/exports/utterances")
async def export_utterances_endpoint(
    mission_ids: Optional[str] = None,
    hours_back: int = Query(168, ge=1, le=2160),
    format: str = Query("parquet"),
    limit: int = Query(5000, ge=1, le=20000),
):
    m_ids = [x.strip() for x in (mission_ids or "").split(",") if x.strip()] or None

    def _exp_sync() -> tuple[bytes, str, str]:
        session = get_session(get_engine())
        try:
            return serialize_utterances_export(
                session,
                mission_ids=m_ids,
                hours_back=hours_back,
                fmt=format,
                limit=limit,
            )
        finally:
            session.close()

    payload_bytes, media_type, filename = await run_db(_exp_sync)
    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/exports/codebook")
def export_codebook_endpoint(request: Request, q: Optional[str] = None) -> dict[str, Any]:
    base_url = str(request.base_url).rstrip("/")
    return build_codebook_payload(base_url, sample_query=q or "")


@app.get("/.well-known/agent.json")
@app.get("/.well-known/agent-card.json")
def get_a2a_agent_card(request: Request) -> dict[str, Any]:
    return build_a2a_agent_card(str(request.base_url).rstrip("/"))


@app.post("/a2a")
async def a2a_jsonrpc_endpoint(req: Request) -> dict[str, Any]:
    body = await req.json()
    return await handle_a2a_jsonrpc(body, runtime)


@app.get("/api/events/stream")
async def sse_events_endpoint(
    watch_id: Optional[str] = None,
    once: bool = False,
    last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID"),
):
    return StreamingResponse(
        stream_resumable_sse(
            runtime,
            watch_id=watch_id,
            last_event_id=last_event_id,
            once_for_test=once,
        ),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.post("/api/missions/{mission_id}/synthesize")
async def synthesize_mission_brief(
    mission_id: str,
    req: Optional[SynthesizeMissionRequest] = None,
) -> dict[str, Any]:
    rescan = req.rescan_minutes if req is not None else 0
    updated = await runtime.mission_engine.synthesize_brief_now(mission_id, rescan_minutes=rescan)
    if updated is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return await run_db(get_mission_detail, mission_id)


@app.get("/api/missions/{mission_id}/export")
async def export_mission_dossier(mission_id: str, raw: bool = False):
    exported = await runtime.mission_engine.export_dossier_markdown(mission_id)
    if exported is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    filename, markdown_body = exported
    if raw:
        return PlainTextResponse(
            content=markdown_body,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"filename": filename, "markdown": markdown_body}


@app.get("/api/alerts")
def list_signal_alerts(
    mission_id: Optional[str] = None,
    unacknowledged_only: bool = False,
    limit: int = Query(30, ge=1, le=100),
) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(SignalAlert).order_by(SignalAlert.created_at.desc())
        if mission_id:
            q = q.filter(SignalAlert.mission_id == mission_id)
        if unacknowledged_only:
            q = q.filter(SignalAlert.acknowledged.is_(False))
        rows = q.limit(limit).all()
        return {"total": len(rows), "items": [r.to_dict() for r in rows]}
    finally:
        session.close()


@app.post("/api/alerts/ack")
async def acknowledge_signal_alerts(req: AckAlertsRequest) -> dict[str, Any]:
    def _ack_sync() -> int:
        session = get_session(get_engine())
        try:
            q = session.query(SignalAlert).filter(SignalAlert.acknowledged.is_(False))
            if req.alert_id is not None:
                q = q.filter(SignalAlert.id == req.alert_id)
            elif req.mission_id:
                q = q.filter(SignalAlert.mission_id == req.mission_id)
            elif not req.acknowledge_all:
                return 0
            updated = q.update({SignalAlert.acknowledged: True}, synchronize_session=False)
            session.commit()
            return int(updated or 0)
        finally:
            session.close()

    count = await run_db(_ack_sync)
    return {"status": "ok", "acknowledged_count": count}


@app.post("/api/storage/compact")
async def trigger_storage_compaction() -> dict[str, Any]:
    return await runtime.retention_worker.run_once()


@app.get("/api/discovery")
def get_discovery_endpoint() -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        return compute_global_discovery(session, ingestion_running=runtime.supervisor.is_running)
    finally:
        session.close()


@app.get("/api/mcp/info")
def get_mcp_info_endpoint() -> dict[str, Any]:
    host_port = runtime.settings.api_port
    http_url = f"http://localhost:{host_port}/mcp/"
    stdio_script = str((ROOT_DIR / "mcp_stdio.py").resolve())
    return {
        **MCP_EXPOSED_CAPABILITIES,
        "http_url": http_url,
        "stdio_script": stdio_script,
        "client_configs": {
            "streamable_http": {
                "mcpServers": {
                    "subcarrier": {
                        "url": http_url,
                    }
                }
            },
            "stdio": {
                "mcpServers": {
                    "subcarrier": {
                        "command": "python",
                        "args": [stdio_script],
                    }
                }
            },
        },
    }


@app.get("/api/hits")
def list_recent_hits(
    mission_id: Optional[str] = None,
    limit: int = Query(40, ge=1, le=200),
) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(SignalHit).order_by(SignalHit.created_at.desc())
        if mission_id:
            q = q.filter(SignalHit.mission_id == mission_id)
        rows = q.limit(limit).all()
        return {"total": len(rows), "items": [r.to_dict() for r in rows]}
    finally:
        session.close()


@app.get("/api/chat/history")
def get_chat_history(session_id: str = "default", limit: int = 50) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        rows = (
            session.query(ChatMessage)
            .filter(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.id.desc())
            .limit(limit)
            .all()
        )
        return {"items": [r.to_dict() for r in reversed(rows)]}
    finally:
        session.close()


@app.delete("/api/chat/history")
def clear_chat_history(session_id: str = "default") -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        session.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
        session.commit()
        return {"status": "cleared"}
    finally:
        session.close()


@app.post("/api/chat")
async def chat_with_chief(req: ChatRequest) -> dict[str, Any]:
    return await runtime.chief.chat(req.message, session_id=req.session_id)


def _mask_secret(val: str) -> dict[str, Any]:
    if not val:
        return {"configured": False, "hint": ""}
    if len(val) <= 6:
        return {"configured": True, "hint": "••••"}
    return {"configured": True, "hint": f"••••{val[-4:]}"}


@app.get("/api/settings/keys")
def get_keys_status() -> dict[str, Any]:
    s = runtime.settings
    return {
        "openrouter_api_key": _mask_secret(s.openrouter_api_key),
        "soniox_api_key": _mask_secret(s.soniox_api_key),
        "groq_api_key": _mask_secret(s.groq_api_key),
        "deepgram_api_key": _mask_secret(s.deepgram_api_key),
        "elevenlabs_api_key": _mask_secret(s.elevenlabs_api_key),
        "chief_model": s.chief_model,
        "synthesis_model": s.synthesis_model,
        "triage_model": s.triage_model,
        "decision_model": s.decision_model,
        "embedding_model": s.embedding_model,
        "enable_jev_gate": s.enable_jev_gate,
        "max_active_streams": s.max_active_streams,
        "auto_infill_benched": s.auto_infill_benched,
        "alert_webhook_url": _mask_secret(s.alert_webhook_url),
        "pulse_retention_hours": s.pulse_retention_hours,
    }


@app.post("/api/settings/keys")
def update_keys(req: UpdateKeysRequest) -> dict[str, Any]:
    env_path = ROOT_DIR / ".env"
    existing_lines: list[str] = []
    if env_path.exists():
        existing_lines = env_path.read_text(encoding="utf-8").splitlines()

    updates: dict[str, str] = {}
    if req.openrouter_api_key is not None and req.openrouter_api_key.strip():
        updates["OPENROUTER_API_KEY"] = req.openrouter_api_key.strip()
    if req.soniox_api_key is not None and req.soniox_api_key.strip():
        updates["SONIOX_API_KEY"] = req.soniox_api_key.strip()
    if req.groq_api_key is not None and req.groq_api_key.strip():
        updates["GROQ_API_KEY"] = req.groq_api_key.strip()
    if req.deepgram_api_key is not None and req.deepgram_api_key.strip():
        updates["DEEPGRAM_API_KEY"] = req.deepgram_api_key.strip()
    if req.elevenlabs_api_key is not None and req.elevenlabs_api_key.strip():
        updates["ELEVENLABS_API_KEY"] = req.elevenlabs_api_key.strip()
    if req.chief_model is not None and req.chief_model.strip():
        updates["CHIEF_MODEL"] = req.chief_model.strip()
    if req.synthesis_model is not None and req.synthesis_model.strip():
        updates["SYNTHESIS_MODEL"] = req.synthesis_model.strip()
    if req.triage_model is not None and req.triage_model.strip():
        updates["TRIAGE_MODEL"] = req.triage_model.strip()
    if req.decision_model is not None and req.decision_model.strip():
        updates["DECISION_MODEL"] = req.decision_model.strip()
    if req.embedding_model is not None and req.embedding_model.strip():
        updates["EMBEDDING_MODEL"] = req.embedding_model.strip()
    if req.enable_jev_gate is not None:
        updates["ENABLE_JEV_GATE"] = "true" if req.enable_jev_gate else "false"
    if req.max_active_streams is not None and req.max_active_streams > 0:
        updates["MAX_ACTIVE_STREAMS"] = str(req.max_active_streams)
    if req.auto_infill_benched is not None:
        updates["AUTO_INFILL_BENCHED"] = "true" if req.auto_infill_benched else "false"
    if req.alert_webhook_url is not None:
        # Allow clearing webhook URL by passing "clear" or setting a valid http(s) URL
        w_clean = req.alert_webhook_url.strip()
        if w_clean.lower() == "clear":
            updates["ALERT_WEBHOOK_URL"] = ""
        elif w_clean:
            updates["ALERT_WEBHOOK_URL"] = w_clean
    if req.pulse_retention_hours is not None and req.pulse_retention_hours >= 1:
        updates["PULSE_RETENTION_HOURS"] = str(req.pulse_retention_hours)

    import os

    for k, v in updates.items():
        os.environ[k] = v

    seen_keys: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        stripped = line.strip()
        if "=" in stripped and not stripped.startswith("#"):
            k = stripped.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen_keys.add(k)
                continue
        new_lines.append(line)

    for k, v in updates.items():
        if k not in seen_keys:
            new_lines.append(f"{k}={v}")

    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    runtime.reload_settings()
    return get_keys_status()


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket) -> None:
    await ws.accept()
    q = runtime.bus.subscribe_queue()
    try:
        status_payload = await run_db(system_status)
        await ws.send_json({"type": "connected", "data": status_payload})
        while True:
            try:
                envelope = await asyncio.wait_for(q.get(), timeout=20.0)
                await ws.send_json(envelope)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "heartbeat", "ts": datetime.now(timezone.utc).isoformat()})
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        runtime.bus.unsubscribe_queue(q)


# Serve built React SPA (`web/dist`) automatically if compiled
WEB_DIST = ROOT_DIR / "web" / "dist"
if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIST / "assets")), name="web-assets")


@app.get("/{full_path:path}")
def serve_spa_fallback(full_path: str):
    if full_path in {"mcp", "a2a"} or full_path.startswith(
        ("api/", "clips/", "ws/", "mcp/", ".well-known/")
    ):
        raise HTTPException(status_code=404, detail="Not found")
    if full_path == "favicon.svg" and (WEB_DIST / "favicon.svg").exists():
        return FileResponse(str(WEB_DIST / "favicon.svg"), media_type="image/svg+xml")
    index_file = WEB_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {
        "name": "Subcarrier API",
        "ui_hint": "Frontend not built yet. Run `cd web && npm run dev` for dev UI or `npm run build` to serve from FastAPI.",
    }
