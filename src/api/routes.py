from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import func

from ..agents.chief import ChiefAgent
from ..agents.embeddings import EmbeddingClient
from ..agents.mission_worker import MissionEngine
from ..asr.router import ASRRouter
from ..config import ROOT_DIR, Settings, get_settings
from ..core.bus import get_event_bus
from ..ingestion.supervisor import StreamSupervisor
from ..storage.catalog import add_custom_channel, seed_catalog_if_empty
from ..storage.models import (
    Channel,
    ChatMessage,
    Mission,
    SignalCluster,
    SignalHit,
    TranscriptPulse,
    get_engine,
    get_session,
)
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
        )
        self.chief = ChiefAgent(
            mission_engine=self.mission_engine,
            supervisor=self.supervisor,
            embedder=self.embedder,
            settings=self.settings,
            bus=self.bus,
        )

    def reload_settings(self) -> None:
        new_settings = get_settings(reload=True)
        self.settings = new_settings
        self.embedder.settings = new_settings
        self.asr_router.settings = new_settings
        self.supervisor.settings = new_settings
        self.mission_engine.settings = new_settings
        self.chief.settings = new_settings


runtime = AppRuntime()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    engine = get_engine()
    session = get_session(engine)
    try:
        seed_catalog_if_empty(session)
    finally:
        session.close()

    await runtime.mission_engine.start()
    if runtime.settings.auto_start_ingestion and runtime.settings.configured_asr_providers():
        await runtime.supervisor.start()
    else:
        logger.info("StreamSupervisor standing by until engaged via UI or /api/ingestion/start.")

    try:
        yield
    finally:
        await runtime.supervisor.stop()
        await runtime.mission_engine.stop()
        await runtime.chief.close()
        await runtime.asr_router.close()
        await runtime.embedder.close()


app = FastAPI(
    title="TV Garden — Global Broadcast Intelligence",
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


# --- Request Schemas ---


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"


class CreateMissionRequest(BaseModel):
    objective_prompt: str
    title: Optional[str] = None
    countries: Optional[list[str]] = None
    channel_ids: Optional[list[str]] = None
    languages: Optional[list[str]] = None


class UpdateMissionRequest(BaseModel):
    status: Optional[str] = None
    title: Optional[str] = None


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

        sup = runtime.supervisor.status_snapshot()
        return {
            "ingestion_running": sup["running"],
            "active_workers": sup["active_workers"],
            "max_active_streams": sup["max_active_streams"],
            "active_channels_count": int(active_channels),
            "catalog_channels_count": int(total_channels),
            "pulses_total": int(pulses_total),
            "pulses_last_60m": int(pulses_60m),
            "pulses_per_min": round(int(pulses_5m) / 5.0, 2),
            "active_missions_count": int(active_missions),
            "total_hits_count": int(total_hits),
            "llm_configured": bool(runtime.settings.openrouter_api_key),
            "chief_model": runtime.settings.chief_model,
            "triage_model": runtime.settings.triage_model,
            "asr": sup["asr"],
            "stream_states": sup["streams"],
        }
    finally:
        session.close()


@app.post("/api/ingestion/start")
async def start_ingestion() -> dict[str, Any]:
    if not runtime.settings.configured_asr_providers():
        raise HTTPException(
            status_code=400,
            detail="Configure at least one STT API key (Soniox, Groq, Deepgram, ElevenLabs, or OpenRouter) before starting live ingestion.",
        )
    await runtime.supervisor.start()
    await runtime.supervisor.trigger_reconcile()
    return {"status": "started", "snapshot": runtime.supervisor.status_snapshot()}


@app.post("/api/ingestion/stop")
async def stop_ingestion() -> dict[str, Any]:
    await runtime.supervisor.stop()
    return {"status": "stopped"}


@app.get("/api/channels")
def list_channels(
    active_only: bool = False,
    country: Optional[str] = None,
    language: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    limit: int = Query(60, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(Channel)
        if active_only:
            q = q.filter(Channel.is_active.is_(True))
        if country:
            q = q.filter(Channel.country == country.upper().strip())
        if language:
            q = q.filter(Channel.languages_json.contains(language.lower().strip()))
        if category:
            q = q.filter(Channel.category == category.lower().strip())
        if search:
            pat = f"%{search.strip()}%"
            q = q.filter((Channel.name.ilike(pat)) | (Channel.region.ilike(pat)) | (Channel.country.ilike(pat)))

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


@app.patch("/api/channels/{channel_id}")
async def update_channel(channel_id: str, req: UpdateChannelRequest) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        ch = session.get(Channel, channel_id)
        if not ch:
            raise HTTPException(status_code=404, detail="Channel not found")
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
        out = ch.to_dict()
    finally:
        session.close()

    await runtime.supervisor.trigger_reconcile()
    return out


@app.post("/api/channels/custom")
async def create_custom_channel(req: AddCustomChannelRequest) -> dict[str, Any]:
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
        out = ch.to_dict()
    finally:
        session.close()

    await runtime.supervisor.trigger_reconcile()
    return out


@app.get("/api/pulses")
async def get_pulses(
    query: Optional[str] = None,
    channel_id: Optional[str] = None,
    country: Optional[str] = None,
    minutes_back: int = Query(180, ge=5, le=10080),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        if query and query.strip():
            q_vec = await runtime.embedder.embed_one(query.strip(), is_query=True)
            items = hybrid_search_pulses(
                session,
                query_text=query.strip(),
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


@app.get("/api/missions")
def list_missions(status: Optional[str] = None) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        q = session.query(Mission).order_by(Mission.updated_at.desc())
        if status and status != "all":
            q = q.filter(Mission.status == status)
        missions = q.all()

        result_items = []
        for m in missions:
            d = m.to_dict()
            clusters = (
                session.query(SignalCluster)
                .filter(SignalCluster.mission_id == m.id)
                .order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc())
                .limit(5)
                .all()
            )
            recent_hits = (
                session.query(SignalHit)
                .filter(SignalHit.mission_id == m.id)
                .order_by(SignalHit.created_at.desc())
                .limit(6)
                .all()
            )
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
    if req.countries:
        scope["countries"] = req.countries
    if req.channel_ids:
        scope["channel_ids"] = req.channel_ids
    if req.languages:
        scope["languages"] = req.languages
    mission = await runtime.mission_engine.compile_and_create_mission(
        objective_prompt=req.objective_prompt,
        title=req.title,
        channel_scope=scope,
    )
    return mission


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
        d = m.to_dict()
        d["clusters"] = [c.to_dict() for c in clusters]
        d["recent_hits"] = [h.to_dict() for h in hits]
        return d
    finally:
        session.close()


@app.patch("/api/missions/{mission_id}")
async def update_mission(mission_id: str, req: UpdateMissionRequest) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        m = session.get(Mission, mission_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mission not found")
        if req.status in {"active", "paused", "archived"}:
            m.status = req.status
        if req.title and req.title.strip():
            m.title = req.title.strip()[:120]
        m.updated_at = datetime.now(timezone.utc)
        session.commit()
        out = m.to_dict()
    finally:
        session.close()

    await runtime.bus.publish("mission_updated", out)
    return out


@app.delete("/api/missions/{mission_id}")
async def delete_mission(mission_id: str) -> dict[str, Any]:
    session = get_session(get_engine())
    try:
        m = session.get(Mission, mission_id)
        if not m:
            raise HTTPException(status_code=404, detail="Mission not found")
        session.query(SignalHit).filter(SignalHit.mission_id == mission_id).delete()
        session.query(SignalCluster).filter(SignalCluster.mission_id == mission_id).delete()
        session.delete(m)
        session.commit()
    finally:
        session.close()

    await runtime.bus.publish("mission_deleted", {"id": mission_id})
    return {"status": "deleted", "id": mission_id}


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
        await ws.send_json({"type": "connected", "data": system_status()})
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
    if full_path.startswith(("api/", "clips/", "ws/")):
        raise HTTPException(status_code=404, detail="Not found")
    index_file = WEB_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {
        "name": "TV Garden v2 API",
        "ui_hint": "Frontend not built yet. Run `cd web && npm run dev` for dev UI or `npm run build` to serve from FastAPI.",
    }
