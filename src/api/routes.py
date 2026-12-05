from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..agents.chief import ChiefAgent
from ..agents.discovery import compute_global_discovery, hydrate_watches_batch
from ..agents.embeddings import EmbeddingClient
from ..agents.mission_worker import MissionEngine
from ..analytics.compare import explore_and_compare_signals_sync
from ..analytics.exports import build_codebook_payload, serialize_panel_export, serialize_utterances_export
from ..asr.router import ASRRouter
from ..config import ROOT_DIR, Settings, get_settings
from ..core.bus import get_event_bus
from ..ingestion.supervisor import StreamSupervisor, probe_channel_stream
from ..storage.catalog import (
    NON_OSINT_CATEGORIES, add_custom_channel, apply_basket, apply_stream_pack,
    channel_matches_languages, delete_custom_basket, get_catalog_facets, get_catalog_index,
    invalidate_catalog_index, list_baskets, list_stream_packs, preview_basket_spec,
    reconcile_watch_driven_channels, seed_catalog_if_empty, upsert_custom_basket,
)
from ..storage.models import (
    Channel, ChatMessage, Mission, SignalAlert, SignalHit, StreamBasket,
    TranscriptPulse, db_session, get_engine, run_db, utcnow,
)
from ..storage.retention import RetentionWorker, backfill_hourly_rollups_sync
from ..storage.search import hybrid_search_pulses
from .mcp_server import MCP_EXPOSED_CAPABILITIES, build_mcp_server
from .protocols import build_a2a_agent_card, handle_a2a_jsonrpc, stream_resumable_sse

logger = logging.getLogger(__name__)


async def _db(fn: Any) -> Any:
    def _run() -> Any:
        with db_session(get_engine()) as s:
            return fn(s)
    return await run_db(_run)


class AppRuntime:
    def __init__(self) -> None:
        self.settings: Settings = get_settings()
        self.bus = get_event_bus()
        self.embedder = EmbeddingClient(self.settings)
        self.asr_router = ASRRouter(self.settings)
        self.supervisor = StreamSupervisor(self.settings, self.bus, self.asr_router, self.embedder)
        self.mission_engine = MissionEngine(
            self.settings, self.bus, self.embedder,
            live_channel_checker=lambda ch_id: ch_id in self.supervisor.active_channel_ids,
        )
        self.retention_worker = RetentionWorker(self.settings)
        self.chief = ChiefAgent(
            self.mission_engine, self.supervisor, self.embedder, self.settings, self.bus,
            sync_streams_callback=lambda: self.sync_streams_to_watches(auto_manage_supervisor=True),
        )
        self.ambient_pinned: bool = False

    async def sync_streams_to_watches(self, auto_manage_supervisor: bool = True) -> dict[str, Any]:
        rec = await _db(lambda s: reconcile_watch_driven_channels(s, max_active_streams=self.settings.max_active_streams))
        if auto_manage_supervisor:
            if rec["active_watch_count"] > 0:
                if self.settings.configured_asr_providers():
                    if not self.supervisor.is_running:
                        await self.supervisor.start()
                    await self.supervisor.trigger_reconcile()
            elif not self.ambient_pinned and self.supervisor.is_running:
                await self.supervisor.stop()
        elif self.supervisor.is_running:
            await self.supervisor.trigger_reconcile()
        return {**rec, "ingestion_running": self.supervisor.is_running, "ambient_pinned": self.ambient_pinned}

    def reload_settings(self) -> None:
        new_settings = get_settings(reload=True)
        self.settings = new_settings
        for comp in (self.embedder, self.asr_router, self.supervisor, self.mission_engine, self.retention_worker, self.chief):
            comp.settings = new_settings


runtime = AppRuntime()
mcp_server = build_mcp_server(lambda: runtime)
mcp_http_app = mcp_server.http_app(path="/", stateless_http=True)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await _db(lambda s: (seed_catalog_if_empty(s), backfill_hourly_rollups_sync(s)))
    await runtime.mission_engine.start()
    await runtime.retention_worker.start()
    if runtime.settings.auto_start_ingestion and runtime.settings.configured_asr_providers():
        await runtime.supervisor.start()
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


app = FastAPI(title="Subcarrier — Global Broadcast Intelligence", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])

CLIPS_DIR = get_settings().clips_dir
CLIPS_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/clips", StaticFiles(directory=str(CLIPS_DIR)), name="clips")
app.mount("/mcp", mcp_http_app, name="mcp")


# --- Request Schemas ---


class ChatRequest(BaseModel):
    message: str; session_id: str = "default"

class CreateMissionRequest(BaseModel):
    objective_prompt: str; title: Optional[str] = None; basket_id: Optional[str] = None
    countries: Optional[list[str]] = None; channel_ids: Optional[list[str]] = None
    languages: Optional[list[str]] = None; categories: Optional[list[str]] = None; auto_start_streams: bool = False

class UpdateMissionRequest(BaseModel):
    status: Optional[str] = None; title: Optional[str] = None; objective_prompt: Optional[str] = None
    channel_scope: Optional[dict[str, Any]] = None; basket_id: Optional[str] = None
    bm25_keywords: Optional[list[str]] = None; exemplar_phrases: Optional[list[str]] = None
    rescan_minutes: int = 0; sync_streams: bool = True

class ToggleWatchRequest(BaseModel):
    enabled: bool; auto_manage_streams: bool = True

class RecompileMissionRequest(BaseModel):
    objective_prompt: Optional[str] = None; rescan_minutes: int = 90

class UpsertBasketRequest(BaseModel):
    id: Optional[str] = None; name: str; description: str = ""
    countries: Optional[list[str]] = None; languages: Optional[list[str]] = None
    categories: Optional[list[str]] = None; excluded_categories: Optional[list[str]] = None
    search_query: str = ""; manual_channel_ids: Optional[list[str]] = None
    excluded_channel_ids: Optional[list[str]] = None; max_channels: int = 25
    auto_infill: Optional[bool] = None; activate_now: bool = True

class PreviewBasketRequest(BaseModel):
    countries: Optional[list[str]] = None; languages: Optional[list[str]] = None
    categories: Optional[list[str]] = None; excluded_categories: Optional[list[str]] = None
    search_query: str = ""; manual_channel_ids: Optional[list[str]] = None
    excluded_channel_ids: Optional[list[str]] = None; limit: int = 25

class AckAlertsRequest(BaseModel):
    alert_id: Optional[int] = None; mission_id: Optional[str] = None; acknowledge_all: bool = False

class UpdateChannelRequest(BaseModel):
    is_active: Optional[bool] = None; is_pinned_rt: Optional[bool] = None

class AddCustomChannelRequest(BaseModel):
    name: str; stream_url: str; country: str = "US"; language: str = "eng"; category: str = "custom"; region: Optional[str] = None

class ApplyPackRequest(BaseModel):
    replace_existing: bool = True; limit: Optional[int] = None

class ProbeChannelsRequest(BaseModel):
    channel_ids: Optional[list[str]] = None; probe_sec: float = 5.0; timeout_sec: float = 10.0; auto_bench_dead: bool = False

class SynthesizeMissionRequest(BaseModel):
    rescan_minutes: int = 0

class UpdateKeysRequest(BaseModel):
    openrouter_api_key: Optional[str] = None; soniox_api_key: Optional[str] = None; groq_api_key: Optional[str] = None
    deepgram_api_key: Optional[str] = None; elevenlabs_api_key: Optional[str] = None; chief_model: Optional[str] = None
    synthesis_model: Optional[str] = None; triage_model: Optional[str] = None; decision_model: Optional[str] = None
    embedding_model: Optional[str] = None; enable_jev_gate: Optional[bool] = None; max_active_streams: Optional[int] = None
    auto_infill_benched: Optional[bool] = None; alert_webhook_url: Optional[str] = None; pulse_retention_hours: Optional[int] = None


def _system_status_sync(session: Session) -> dict[str, Any]:
    now = utcnow()
    idx = get_catalog_index(session)
    pulses_total = session.query(func.count(TranscriptPulse.id)).scalar() or 0
    pulses_60m = session.query(func.count(TranscriptPulse.id)).filter(TranscriptPulse.created_at >= now - timedelta(minutes=60)).scalar() or 0
    pulses_5m = session.query(func.count(TranscriptPulse.id)).filter(TranscriptPulse.created_at >= now - timedelta(minutes=5)).scalar() or 0
    active_missions = session.query(func.count(Mission.id)).filter(Mission.status == "active").scalar() or 0
    total_hits = session.query(func.count(SignalHit.id)).scalar() or 0
    unacked_alerts = session.query(func.count(SignalAlert.id)).filter(SignalAlert.acknowledged.is_(False)).scalar() or 0
    active_basket_row = session.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
    sup = runtime.supervisor.status_snapshot()
    return {
        "ingestion_running": sup["running"],
        "ambient_pinned": runtime.ambient_pinned,
        "active_workers": sup["active_workers"],
        "max_active_streams": sup["max_active_streams"],
        "auto_infill_benched": runtime.settings.auto_infill_benched,
        "active_basket": active_basket_row.to_dict() if active_basket_row else None,
        "active_channels_count": sum(1 for s in idx.snaps if s.is_active),
        "catalog_channels_count": len(idx.snaps),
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


def _mission_detail_sync(session: Session, mission_id: str) -> Optional[dict[str, Any]]:
    m = session.get(Mission, mission_id)
    return hydrate_watches_batch(session, [m], runtime.supervisor.is_running, cluster_limit=15, hit_limit=40)[0] if m else None


# --- Endpoints ---


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "version": "2.0.0"}


@app.get("/api/status")
async def system_status() -> dict[str, Any]:
    return await _db(_system_status_sync)


def _asr_scoreboard_sync(session: Session, hours_back: int = 24) -> dict[str, Any]:
    since = utcnow() - timedelta(hours=max(1, min(720, int(hours_back or 24))))
    hist_rows = (
        session.query(
            TranscriptPulse.asr_provider,
            TranscriptPulse.lang_src,
            TranscriptPulse.lang_conf,
            TranscriptPulse.asr_latency_ms,
        )
        .filter(TranscriptPulse.created_at >= since, TranscriptPulse.created_at < runtime.asr_router.started_at)
        .all()
    )
    board = runtime.asr_router.scoreboard_summary(db_rows=hist_rows)
    return {"generated_at_utc": utcnow().isoformat(), "hours_back": hours_back, **board}


@app.get("/api/asr/scoreboard")
async def get_asr_scoreboard(
    hours_back: int = Query(24, ge=1, le=720),
    format: str = Query("json"),
):
    board = await _db(lambda s: _asr_scoreboard_sync(s, hours_back=hours_back))
    if format.strip().lower() == "csv":
        buf = io.StringIO()
        cols = ["provider", "language", "calls", "ok", "err", "junk_drops", "success_rate_pct", "wilson_lb_pct", "p50_ms", "p95_ms", "avg_conf", "quality_score", "healthy"]
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(board["by_language"] or [{**r, "language": "all"} for r in board["providers"]])
        stamp = utcnow().strftime("%Y%m%d_%H%M%S")
        return Response(
            content=buf.getvalue().encode("utf-8"),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="subcarrier_asr_scoreboard_{stamp}.csv"'},
        )
    return board


@app.post("/api/ingestion/start")
async def start_ingestion(pin_ambient: bool = True) -> dict[str, Any]:
    if not runtime.settings.configured_asr_providers():
        raise HTTPException(status_code=400, detail="Configure at least one STT API key before starting live ingestion.")
    if pin_ambient:
        runtime.ambient_pinned = True
    await runtime.supervisor.start()
    await runtime.supervisor.trigger_reconcile()
    return {"status": "started", "ambient_pinned": runtime.ambient_pinned, "snapshot": runtime.supervisor.status_snapshot()}


@app.post("/api/ingestion/stop")
async def stop_ingestion() -> dict[str, Any]:
    runtime.ambient_pinned = False
    await runtime.supervisor.stop()
    return {"status": "stopped", "ambient_pinned": False}


@app.get("/api/channels")
async def list_channels(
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
    def _q(s: Session) -> dict[str, Any]:
        idx = get_catalog_index(s)
        c_set = {c.strip().upper() for c in (countries or country or "").split(",") if c.strip()}
        l_list = [l.strip().lower() for l in (languages or language or "").split(",") if l.strip()]
        cat_set = {c.strip().lower() for c in (categories or category or "").split(",") if c.strip()}
        s_clean = search.strip().lower() if search and search.strip() else ""
        matched = [
            sn for sn in idx.snaps
            if (not active_only or sn.is_active)
            and (not c_set or sn.country in c_set)
            and (not exclude_non_osint or sn.category not in NON_OSINT_CATEGORIES)
            and (not s_clean or s_clean in sn.haystack)
            and (not l_list or channel_matches_languages(sn.languages, l_list))
            and (not cat_set or bool(sn.categories & cat_set))
        ]
        matched.sort(key=lambda x: (not x.is_active, not x.is_pinned_rt, -x.health_score, x.name))
        page_ids = [x.id for x in matched[offset : offset + limit]]
        rows = {c.id: c for c in s.query(Channel).filter(Channel.id.in_(page_ids)).all()} if page_ids else {}
        live_st = runtime.supervisor.status_snapshot()["streams"]
        items = []
        for cid in page_ids:
            if cid in rows:
                d = rows[cid].to_dict()
                st = live_st.get(cid)
                d["runtime_state"] = st["state"] if st else ("idle" if rows[cid].is_active else "off")
                items.append(d)
        return {"total": len(matched), "items": items}

    return await _db(_q)


@app.get("/api/channels/facets")
async def get_channel_facets_endpoint() -> dict[str, Any]:
    return await _db(get_catalog_facets)


@app.get("/api/channels/baskets")
async def get_baskets_endpoint() -> dict[str, Any]:
    return await _db(lambda s: {"items": list_baskets(s)})


@app.post("/api/channels/baskets/preview")
async def preview_basket_endpoint(req: PreviewBasketRequest) -> dict[str, Any]:
    return await _db(lambda s: preview_basket_spec(
        s, req.countries, req.languages, req.categories, req.excluded_categories,
        req.search_query, req.manual_channel_ids, req.excluded_channel_ids, max(1, min(100, req.limit)),
    ))


@app.post("/api/channels/baskets")
async def save_basket_endpoint(req: UpsertBasketRequest) -> dict[str, Any]:
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="Basket name cannot be empty")

    def _save(s: Session) -> dict[str, Any]:
        b = upsert_custom_basket(
            s, req.name, req.description, req.id, req.countries, req.languages,
            req.categories, req.excluded_categories, req.search_query,
            req.manual_channel_ids, req.excluded_channel_ids, req.max_channels, req.auto_infill,
        )
        applied = apply_basket(s, b.id, limit_override=b.max_channels, replace_existing=True) if req.activate_now else None
        return {"basket": b.to_dict(), "applied": applied}

    res = await _db(_save)
    if req.activate_now:
        await runtime.supervisor.trigger_reconcile()
    return res


@app.post("/api/channels/baskets/{basket_id}/apply")
async def apply_basket_endpoint(basket_id: str, req: Optional[ApplyPackRequest] = None) -> dict[str, Any]:
    limit = req.limit if (req and req.limit) else None
    replace = req.replace_existing if req is not None else True
    try:
        out = await _db(lambda s: apply_basket(s, basket_id=basket_id, limit_override=limit, replace_existing=replace))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    await runtime.supervisor.trigger_reconcile()
    return out


@app.delete("/api/channels/baskets/{basket_id}")
async def delete_basket_endpoint(basket_id: str) -> dict[str, Any]:
    if not await _db(lambda s: delete_custom_basket(s, basket_id)):
        raise HTTPException(status_code=404, detail="Custom basket not found (built-in presets cannot be deleted)")
    return {"status": "deleted", "id": basket_id}


@app.patch("/api/channels/{channel_id}")
async def update_channel(channel_id: str, req: UpdateChannelRequest) -> dict[str, Any]:
    def _patch(s: Session) -> Optional[dict[str, Any]]:
        ch = s.get(Channel, channel_id)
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
        s.commit()
        invalidate_catalog_index(s)
        return ch.to_dict()

    out = await _db(_patch)
    if out is None:
        raise HTTPException(status_code=404, detail="Channel not found")
    await runtime.supervisor.trigger_reconcile()
    return out


@app.post("/api/channels/custom")
async def create_custom_channel(req: AddCustomChannelRequest) -> dict[str, Any]:
    if not req.stream_url.strip().lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="stream_url must use http:// or https://")
    out = await _db(lambda s: add_custom_channel(s, req.name, req.stream_url, req.country, req.language, req.category, req.region, True).to_dict())
    await runtime.supervisor.trigger_reconcile()
    return out


@app.get("/api/channels/packs")
def get_channel_packs() -> dict[str, Any]:
    return {"items": list_stream_packs()}


@app.post("/api/channels/packs/{pack_id}")
async def activate_channel_pack(pack_id: str, req: Optional[ApplyPackRequest] = None) -> dict[str, Any]:
    limit = (req.limit if req and req.limit else None) or runtime.settings.max_active_streams
    replace = req.replace_existing if req is not None else True
    try:
        res = await _db(lambda s: apply_stream_pack(s, pack_id=pack_id, limit=limit, replace_existing=replace))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await runtime.supervisor.trigger_reconcile()
    return res


@app.post("/api/channels/probe")
async def probe_channels_endpoint(req: Optional[ProbeChannelsRequest] = None) -> dict[str, Any]:
    cfg = req or ProbeChannelsRequest()
    probe_sec, timeout_sec = max(2.0, min(10.0, cfg.probe_sec)), max(4.0, min(20.0, cfg.timeout_sec))
    targets = await _db(lambda s: [
        (r.id, r.name, r.country, r.stream_urls, r.languages)
        for r in s.query(Channel).filter(Channel.id.in_(cfg.channel_ids) if cfg.channel_ids else Channel.is_active.is_(True))
        .order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc()).limit(40).all()
    ])
    if not targets:
        return {"probed_count": 0, "live_count": 0, "dead_count": 0, "benched_count": 0, "results": []}

    sem = asyncio.Semaphore(8)

    async def _one(t: tuple) -> dict[str, Any]:
        async with sem:
            return await probe_channel_stream(*t, probe_sec=probe_sec, timeout_sec=timeout_sec)

    results = list(await asyncio.gather(*(_one(t) for t in targets)))

    def _save(s: Session) -> int:
        benched = 0
        for res in results:
            row = s.get(Channel, res["id"])
            if not row:
                continue
            if res["ok"]:
                row.consecutive_failures, row.last_ok_at, row.last_error = 0, utcnow(), None
                row.health_score = min(1.0, row.health_score * 0.7 + 0.3)
            else:
                row.consecutive_failures = (row.consecutive_failures or 0) + 1
                row.health_score = max(0.05, row.health_score * 0.65)
                row.last_error = res.get("error") or "Probe failed"
                if cfg.auto_bench_dead and row.is_active and not row.is_pinned_rt:
                    row.is_active = False
                    benched += 1
        s.commit()
        invalidate_catalog_index(s)
        return benched

    benched_count = await _db(_save)
    if benched_count > 0:
        await runtime.supervisor.trigger_reconcile()
    live_count = sum(1 for r in results if r["ok"])
    return {"probed_count": len(results), "live_count": live_count, "dead_count": len(results) - live_count, "benched_count": benched_count, "results": results}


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

    def _q(s: Session) -> dict[str, Any]:
        if q_clean:
            items = hybrid_search_pulses(s, q_clean, q_vec, minutes_back, country, channel_id, limit)
            return {"total": len(items), "items": items}
        qy = s.query(TranscriptPulse).filter(TranscriptPulse.created_at >= utcnow() - timedelta(minutes=minutes_back))
        if channel_id:
            qy = qy.filter(TranscriptPulse.channel_id == channel_id)
        if country:
            qy = qy.filter(TranscriptPulse.country == country.upper().strip())
        rows = qy.order_by(TranscriptPulse.id.desc()).limit(limit).all()
        return {"total": len(rows), "items": [r.to_dict() for r in rows]}

    return await _db(_q)


@app.get("/api/missions")
async def list_missions(status: Optional[str] = None) -> dict[str, Any]:
    def _q(s: Session) -> dict[str, Any]:
        qy = s.query(Mission).order_by(Mission.updated_at.desc())
        if status and status != "all":
            qy = qy.filter(Mission.status == status)
        items = hydrate_watches_batch(s, qy.all(), runtime.supervisor.is_running, cluster_limit=8, hit_limit=12)
        return {"total": len(items), "items": items}

    return await _db(_q)


@app.post("/api/missions")
async def create_mission(req: CreateMissionRequest) -> dict[str, Any]:
    if not req.objective_prompt.strip():
        raise HTTPException(status_code=400, detail="objective_prompt cannot be empty")
    scope = {k: getattr(req, k) for k in ("countries", "channel_ids", "languages", "categories") if getattr(req, k)}
    if req.basket_id and req.basket_id.strip():
        scope["basket_id"] = req.basket_id.strip()
    mission = await runtime.mission_engine.compile_and_create_mission(req.objective_prompt, req.title, scope)
    await runtime.sync_streams_to_watches(auto_manage_supervisor=req.auto_start_streams)
    return (await _db(lambda s: _mission_detail_sync(s, mission["id"]))) or mission


@app.get("/api/missions/{mission_id}")
async def get_mission_detail(mission_id: str) -> dict[str, Any]:
    detail = await _db(lambda s: _mission_detail_sync(s, mission_id))
    if detail is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return detail


@app.patch("/api/missions/{mission_id}")
async def update_mission(mission_id: str, req: UpdateMissionRequest) -> dict[str, Any]:
    merged_scope = req.channel_scope
    if req.basket_id is not None:
        def _merge(s: Session) -> Optional[dict[str, Any]]:
            m = s.get(Mission, mission_id)
            if not m:
                return None
            sc = dict(req.channel_scope if req.channel_scope is not None else (m.channel_scope or {}))
            if req.basket_id and req.basket_id.strip() and req.basket_id != "default":
                sc["basket_id"] = req.basket_id.strip()
            else:
                sc.pop("basket_id", None)
            return sc

        merged_scope = await _db(_merge)
        if merged_scope is None:
            raise HTTPException(status_code=404, detail="Mission not found")

    out = await runtime.mission_engine.update_mission_harness(
        mission_id, status=req.status, title=req.title, objective_prompt=req.objective_prompt,
        channel_scope=merged_scope, bm25_keywords=req.bm25_keywords,
        exemplar_phrases=req.exemplar_phrases, rescan_minutes=req.rescan_minutes,
    )
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    await runtime.sync_streams_to_watches(auto_manage_supervisor=req.sync_streams)
    return (await _db(lambda s: _mission_detail_sync(s, mission_id))) or out


@app.post("/api/missions/{mission_id}/toggle")
async def toggle_watch_endpoint(mission_id: str, req: ToggleWatchRequest) -> dict[str, Any]:
    out = await runtime.mission_engine.update_mission_harness(mission_id, status="active" if req.enabled else "paused")
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    streams = await runtime.sync_streams_to_watches(auto_manage_supervisor=req.auto_manage_streams)
    return {"watch": (await _db(lambda s: _mission_detail_sync(s, mission_id))) or out, "streams": streams}


@app.post("/api/missions/{mission_id}/recompile")
async def recompile_mission_endpoint(mission_id: str, req: Optional[RecompileMissionRequest] = None) -> dict[str, Any]:
    cfg = req or RecompileMissionRequest()
    out = await runtime.mission_engine.recompile_mission_anchors(mission_id, cfg.objective_prompt, cfg.rescan_minutes)
    if out is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return (await _db(lambda s: _mission_detail_sync(s, mission_id))) or out


@app.delete("/api/missions/{mission_id}")
async def delete_mission(mission_id: str) -> dict[str, Any]:
    if not await runtime.mission_engine.delete_mission(mission_id):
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
    queries = [x.strip() for x in (q or "").split(",") if x.strip()][:5]
    c_list = [c.strip().upper() for c in (countries or "").split(",") if c.strip()] or None
    l_list = [l.strip().lower() for l in (languages or "").split(",") if l.strip()] or None
    q_vecs = {qi: await runtime.embedder.embed_one(qi, is_query=True) for qi in queries if not qi.startswith("msn-")}
    return await _db(lambda s: explore_and_compare_signals_sync(s, queries, hours_back=hours_back, basket_id=basket_id, countries=c_list, languages=l_list, query_vectors=q_vecs))


@app.get("/api/exports/panel")
async def export_panel_endpoint(
    q: Optional[str] = None,
    hours_back: int = Query(24, ge=1, le=336),
    basket_id: Optional[str] = None,
    countries: Optional[str] = None,
    languages: Optional[str] = None,
    format: str = Query("parquet"),
):
    cmp = await explore_signals_endpoint(q=q, hours_back=hours_back, basket_id=basket_id, countries=countries, languages=languages)
    body, media, fname = serialize_panel_export(cmp, fmt=format)
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.get("/api/exports/utterances")
async def export_utterances_endpoint(
    mission_ids: Optional[str] = None,
    hours_back: int = Query(168, ge=1, le=2160),
    format: str = Query("parquet"),
    limit: int = Query(5000, ge=1, le=20000),
):
    m_ids = [x.strip() for x in (mission_ids or "").split(",") if x.strip()] or None
    body, media, fname = await _db(lambda s: serialize_utterances_export(s, mission_ids=m_ids, hours_back=hours_back, fmt=format, limit=limit))
    return Response(content=body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@app.get("/api/exports/codebook")
def export_codebook_endpoint(request: Request, q: Optional[str] = None) -> dict[str, Any]:
    return build_codebook_payload(str(request.base_url).rstrip("/"), sample_query=q or "")


@app.get("/.well-known/agent.json")
@app.get("/.well-known/agent-card.json")
def get_a2a_agent_card(request: Request) -> dict[str, Any]:
    return build_a2a_agent_card(str(request.base_url).rstrip("/"))


@app.post("/a2a")
async def a2a_jsonrpc_endpoint(req: Request) -> dict[str, Any]:
    return await handle_a2a_jsonrpc(await req.json(), runtime)


@app.get("/api/events/stream")
async def sse_events_endpoint(watch_id: Optional[str] = None, once: bool = False, last_event_id: Optional[str] = Header(default=None, alias="Last-Event-ID")):
    return StreamingResponse(
        stream_resumable_sse(runtime, watch_id=watch_id, last_event_id=last_event_id, once_for_test=once),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@app.post("/api/missions/{mission_id}/synthesize")
async def synthesize_mission_brief(mission_id: str, req: Optional[SynthesizeMissionRequest] = None) -> dict[str, Any]:
    updated = await runtime.mission_engine.synthesize_brief_now(mission_id, rescan_minutes=(req.rescan_minutes if req else 0))
    if updated is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    return (await _db(lambda s: _mission_detail_sync(s, mission_id))) or updated


@app.get("/api/missions/{mission_id}/export")
async def export_mission_dossier(mission_id: str, raw: bool = False):
    exported = await runtime.mission_engine.export_dossier_markdown(mission_id)
    if exported is None:
        raise HTTPException(status_code=404, detail="Mission not found")
    filename, md = exported
    return PlainTextResponse(content=md, headers={"Content-Disposition": f'attachment; filename="{filename}"'}) if raw else {"filename": filename, "markdown": md}


@app.get("/api/alerts")
async def list_signal_alerts(mission_id: Optional[str] = None, unacknowledged_only: bool = False, limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
    def _q(s: Session) -> dict[str, Any]:
        qy = s.query(SignalAlert).order_by(SignalAlert.created_at.desc())
        if mission_id:
            qy = qy.filter(SignalAlert.mission_id == mission_id)
        if unacknowledged_only:
            qy = qy.filter(SignalAlert.acknowledged.is_(False))
        rows = qy.limit(limit).all()
        return {"total": len(rows), "items": [r.to_dict() for r in rows]}

    return await _db(_q)


@app.post("/api/alerts/ack")
async def acknowledge_signal_alerts(req: AckAlertsRequest) -> dict[str, Any]:
    def _ack(s: Session) -> int:
        qy = s.query(SignalAlert).filter(SignalAlert.acknowledged.is_(False))
        if req.alert_id is not None:
            qy = qy.filter(SignalAlert.id == req.alert_id)
        elif req.mission_id:
            qy = qy.filter(SignalAlert.mission_id == req.mission_id)
        elif not req.acknowledge_all:
            return 0
        cnt = int(qy.update({SignalAlert.acknowledged: True}, synchronize_session=False) or 0)
        s.commit()
        return cnt

    return {"status": "ok", "acknowledged_count": await _db(_ack)}


@app.post("/api/storage/compact")
async def trigger_storage_compaction() -> dict[str, Any]:
    return await runtime.retention_worker.run_once()


@app.get("/api/discovery")
async def get_discovery_endpoint() -> dict[str, Any]:
    return await _db(lambda s: compute_global_discovery(s, ingestion_running=runtime.supervisor.is_running))


@app.get("/api/mcp/info")
def get_mcp_info_endpoint() -> dict[str, Any]:
    http_url = f"http://localhost:{runtime.settings.api_port}/mcp/"
    stdio_script = str((ROOT_DIR / "mcp_stdio.py").resolve())
    return {
        **MCP_EXPOSED_CAPABILITIES,
        "http_url": http_url,
        "stdio_script": stdio_script,
        "client_configs": {
            "streamable_http": {"mcpServers": {"subcarrier": {"url": http_url}}},
            "stdio": {"mcpServers": {"subcarrier": {"command": "python", "args": [stdio_script]}}},
        },
    }


@app.get("/api/hits")
async def list_recent_hits(mission_id: Optional[str] = None, limit: int = Query(40, ge=1, le=200)) -> dict[str, Any]:
    def _q(s: Session) -> dict[str, Any]:
        qy = s.query(SignalHit).order_by(SignalHit.created_at.desc())
        if mission_id:
            qy = qy.filter(SignalHit.mission_id == mission_id)
        rows = qy.limit(limit).all()
        return {"total": len(rows), "items": [r.to_dict() for r in rows]}

    return await _db(_q)


@app.get("/api/chat/history")
async def get_chat_history(session_id: str = "default", limit: int = 50) -> dict[str, Any]:
    return await _db(lambda s: {"items": [r.to_dict() for r in reversed(s.query(ChatMessage).filter(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(limit).all())]})


@app.delete("/api/chat/history")
async def clear_chat_history(session_id: str = "default") -> dict[str, Any]:
    def _clr(s: Session) -> dict[str, Any]:
        s.query(ChatMessage).filter(ChatMessage.session_id == session_id).delete()
        s.commit()
        return {"status": "cleared"}

    return await _db(_clr)


@app.post("/api/chat")
async def chat_with_chief(req: ChatRequest) -> dict[str, Any]:
    return await runtime.chief.chat(req.message, session_id=req.session_id)


def _mask_secret(val: str) -> dict[str, Any]:
    return {"configured": True, "hint": "••••" if len(val) <= 6 else f"••••{val[-4:]}"} if val else {"configured": False, "hint": ""}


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


_ENV_KEY_MAP = (
    ("openrouter_api_key", "OPENROUTER_API_KEY"), ("soniox_api_key", "SONIOX_API_KEY"),
    ("groq_api_key", "GROQ_API_KEY"), ("deepgram_api_key", "DEEPGRAM_API_KEY"),
    ("elevenlabs_api_key", "ELEVENLABS_API_KEY"), ("chief_model", "CHIEF_MODEL"),
    ("synthesis_model", "SYNTHESIS_MODEL"), ("triage_model", "TRIAGE_MODEL"),
    ("decision_model", "DECISION_MODEL"), ("embedding_model", "EMBEDDING_MODEL"),
)


@app.post("/api/settings/keys")
def update_keys(req: UpdateKeysRequest) -> dict[str, Any]:
    env_path = ROOT_DIR / ".env"
    existing_lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    updates: dict[str, str] = {env_k: getattr(req, attr).strip() for attr, env_k in _ENV_KEY_MAP if getattr(req, attr) and getattr(req, attr).strip()}
    if req.enable_jev_gate is not None:
        updates["ENABLE_JEV_GATE"] = "true" if req.enable_jev_gate else "false"
    if req.max_active_streams is not None and req.max_active_streams > 0:
        updates["MAX_ACTIVE_STREAMS"] = str(req.max_active_streams)
    if req.auto_infill_benched is not None:
        updates["AUTO_INFILL_BENCHED"] = "true" if req.auto_infill_benched else "false"
    if req.alert_webhook_url is not None:
        w = req.alert_webhook_url.strip()
        if w.lower() == "clear":
            updates["ALERT_WEBHOOK_URL"] = ""
        elif w.lower().startswith(("http://", "https://")):
            updates["ALERT_WEBHOOK_URL"] = w
    if req.pulse_retention_hours is not None and req.pulse_retention_hours >= 1:
        updates["PULSE_RETENTION_HOURS"] = str(req.pulse_retention_hours)

    for k, v in updates.items():
        os.environ[k] = v

    seen: set[str] = set()
    new_lines: list[str] = []
    for line in existing_lines:
        st = line.strip()
        if "=" in st and not st.startswith("#"):
            k = st.split("=", 1)[0].strip()
            if k in updates:
                new_lines.append(f"{k}={updates[k]}")
                seen.add(k)
                continue
        new_lines.append(line)
    new_lines.extend(f"{k}={v}" for k, v in updates.items() if k not in seen)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    runtime.reload_settings()
    return get_keys_status()


@app.websocket("/ws/live")
async def websocket_live(ws: WebSocket) -> None:
    await ws.accept()
    q = runtime.bus.subscribe_queue()
    try:
        await ws.send_json({"type": "connected", "data": await _db(_system_status_sync)})
        while True:
            try:
                await ws.send_json(await asyncio.wait_for(q.get(), timeout=20.0))
            except asyncio.TimeoutError:
                await ws.send_json({"type": "heartbeat", "ts": utcnow().isoformat()})
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        runtime.bus.unsubscribe_queue(q)


WEB_DIST = ROOT_DIR / "web" / "dist"
if (WEB_DIST / "assets").exists():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIST / "assets")), name="web-assets")


@app.get("/{full_path:path}")
def serve_spa_fallback(full_path: str):
    if full_path in {"mcp", "a2a"} or full_path.startswith(("api/", "clips/", "ws/", "mcp/", ".well-known/")):
        raise HTTPException(status_code=404, detail="Not found")
    if full_path == "favicon.svg" and (WEB_DIST / "favicon.svg").exists():
        return FileResponse(str(WEB_DIST / "favicon.svg"), media_type="image/svg+xml")
    index_file = WEB_DIST / "index.html"
    return FileResponse(str(index_file)) if index_file.exists() else {"name": "Subcarrier API", "ui_hint": "Run `cd web && npm run build`."}
