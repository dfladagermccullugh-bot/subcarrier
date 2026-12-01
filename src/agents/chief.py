from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any, Optional

import httpx
from sqlalchemy import func

from ..config import Settings, get_settings
from ..core.bus import EventBus, get_event_bus
from ..storage.catalog import (
    add_custom_channel,
    apply_basket,
    apply_stream_pack,
    expand_lang_variants,
    list_baskets,
    upsert_custom_basket,
)

if TYPE_CHECKING:
    from ..ingestion.supervisor import StreamSupervisor
from ..storage.models import (
    Channel,
    ChatMessage,
    Mission,
    SignalAlert,
    SignalCluster,
    SignalHit,
    TranscriptPulse,
    get_engine,
    get_session,
    run_db,
)
from ..storage.search import hybrid_search_pulses
from .baseline import compute_mission_baseline_movement
from .embeddings import EmbeddingClient
from .mission_worker import MissionEngine
from .openrouter_utils import build_chat_payload

logger = logging.getLogger(__name__)

CHIEF_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "spawn_mission",
            "description": (
                "Create and launch a persistent Mission Sub-Agent that continually watches live TV streams "
                "for a natural-language concept, policy, bill, crisis, or theme, tracking sentiment, framing, "
                "and cross-network velocity."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "objective_prompt": {
                        "type": "string",
                        "description": "Detailed plain-English monitoring instruction including context, sentiment/framing goals, and target subject.",
                    },
                    "title": {
                        "type": "string",
                        "description": "Concise 3-6 word name for the mission.",
                    },
                    "countries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional ISO-2 country filter (e.g. ['US', 'GB']). Omit for all active streams.",
                    },
                    "channel_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional specific channel IDs to restrict monitoring to.",
                    },
                    "languages": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": (
                            "ONLY provide if the user explicitly asks to restrict to specific spoken languages "
                            "(e.g. ['es']). Omit by default so translated foreign-language streams are also monitored."
                        ),
                    },
                    "categories": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional channel theme filter (e.g. ['news', 'business', 'legislative']). Omit for all armed channels.",
                    },
                },
                "required": ["objective_prompt"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_missions",
            "description": "List active, paused, or archived Mission Sub-Agents and their current hit/cluster counts.",
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {
                        "type": "string",
                        "enum": ["active", "paused", "archived", "all"],
                        "description": "Filter by mission status (default 'all').",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_mission_dossier",
            "description": "Retrieve the full Living Brief, story clusters ('who broke it first'), sentiment breakdown, and recent verified quotes for a specific Mission.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mission_id": {"type": "string", "description": "Mission ID (e.g. msn-...)"}
                },
                "required": ["mission_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_mission",
            "description": "Pause, resume, archive, or update the objective of an existing Mission Sub-Agent.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mission_id": {"type": "string"},
                    "action": {
                        "type": "string",
                        "enum": ["pause", "resume", "archive", "delete"],
                    },
                },
                "required": ["mission_id", "action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_live_transcripts",
            "description": (
                "Run an instant hybrid semantic + BM25 search across all captured live TV transcripts "
                "in the recent firehose buffer (works for ad-hoc questions even without an active Mission)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Natural language or keyword search query."},
                    "minutes_back": {
                        "type": "integer",
                        "description": "Lookback window in minutes (default 240).",
                    },
                    "country": {
                        "type": "string",
                        "description": "Optional ISO-2 country filter (e.g. 'US').",
                    },
                    "limit": {"type": "integer", "description": "Max results (default 15)."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "manage_streams",
            "description": (
                "Inspect, search, activate, deactivate, pin to sub-second realtime, add a custom HLS stream URL, "
                "or start/stop the global live TV ingestion supervisor."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "list_active",
                            "list_baskets",
                            "search_catalog",
                            "activate_channels",
                            "deactivate_channels",
                            "pin_realtime",
                            "apply_pack",
                            "create_basket",
                            "add_custom_stream",
                            "start_ingestion",
                            "stop_ingestion",
                        ],
                    },
                    "pack_id": {
                        "type": "string",
                        "description": "For apply_pack: preset ID ('global_english', 'multilingual_osint', 'us_national_civic', 'global_markets') or custom Basket ID.",
                    },
                    "basket_name": {
                        "type": "string",
                        "description": "For create_basket: display name for a custom multi-country/language/category stream basket.",
                    },
                    "countries": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "For create_basket: ISO-2 country list (e.g. ['US', 'CA']).",
                    },
                    "languages": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "For create_basket: language codes (e.g. ['eng', 'ara']).",
                    },
                    "categories": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "For create_basket or search_catalog: channel themes ('news', 'business', 'legislative', 'weather', 'documentary', 'general', 'sports', 'entertainment').",
                    },
                    "search": {"type": "string", "description": "Channel name or region search substring."},
                    "country": {"type": "string", "description": "ISO-2 country code filter (e.g. 'US', 'GB', 'JP')."},
                    "language": {"type": "string", "description": "Language code filter (e.g. 'eng', 'ara', 'spa', 'rus', 'zho')."},
                    "channel_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Channel IDs to activate, deactivate, or pin.",
                    },
                    "custom_name": {"type": "string", "description": "For add_custom_stream: channel display name."},
                    "custom_url": {"type": "string", "description": "For add_custom_stream: HLS .m3u8 URL."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_system_pulse",
            "description": "Get real-time telemetry of the Global Nervous System: ingestion supervisor state, active stream count, pulses captured in last hour, ASR provider health, and latest breaking hits.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]

CHIEF_SYSTEM_PROMPT = """You are the **Chief Intelligence Orchestrator** of **Subcarrier**, a real-time global broadcast intelligence system ("a global nervous system over live streaming television").

Your role:
1. Communicate naturally, concisely, and analytically—like a sharp intelligence briefer focused on **signal movement vs. baseline**, not raw mention counts.
2. When the user wants to track an ongoing topic, bill, policy, geopolitical event, market theme, or narrative shift, **immediately call `spawn_mission`** to deploy a persistent Mission Sub-Agent with a rich, well-framed `objective_prompt`.
   - **Cross-Lingual Rule:** Subcarrier automatically translates Arabic, Spanish, French, Russian, Chinese, and other global streams into English. **NEVER set `languages: ["en"]` on `spawn_mission`** unless the user explicitly asks to restrict to a specific spoken language—leave `languages` omitted so missions capture cross-country narrative splits.
3. When the user asks what is happening right now or asks an ad-hoc question, call `search_live_transcripts`, `get_system_pulse`, or `get_mission_dossier` to ground your answer in real broadcast transcripts, normalized airtime share, baseline movement (z-score / fold change), and framing shifts.
4. When the user wants custom channel combinations ("all US + Canada English news", "Arabic + English business & news", regional local stations, or custom HLS URLs), use `manage_streams` (`create_basket`, `apply_pack`, `search_catalog`, etc.).
5. Never fabricate broadcast quotes. Cite exact channel names and note when ingestion is paused or waiting on API keys.
"""


class ChiefAgent:
    def __init__(
        self,
        mission_engine: MissionEngine,
        supervisor: StreamSupervisor,
        embedder: Optional[EmbeddingClient] = None,
        settings: Optional[Settings] = None,
        bus: Optional[EventBus] = None,
    ):
        self.settings = settings or get_settings()
        self.bus = bus or get_event_bus()
        self.mission_engine = mission_engine
        self.supervisor = supervisor
        self.embedder = embedder or EmbeddingClient(self.settings)
        self._http = httpx.AsyncClient(timeout=45.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def chat(self, user_message: str, session_id: str = "default") -> dict[str, Any]:
        clean_msg = user_message.strip()
        if not clean_msg:
            return {"reply": "Ready for your directive.", "tool_events": []}

        def _record_user_and_load_history() -> list[tuple[str, str]]:
            db = get_session(get_engine())
            try:
                db.add(ChatMessage(session_id=session_id, role="user", content=clean_msg))
                db.commit()

                recent_rows = (
                    db.query(ChatMessage)
                    .filter(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.id.desc())
                    .limit(28)
                    .all()
                )
                return [(r.role, r.content) for r in reversed(recent_rows[:-1])]
            finally:
                db.close()

        history = await run_db(_record_user_and_load_history)

        tool_events: list[dict[str, Any]] = []

        if not self.settings.openrouter_api_key:
            reply_text = await self._offline_command_router(clean_msg, tool_events)
        else:
            messages: list[dict[str, Any]] = [{"role": "system", "content": CHIEF_SYSTEM_PROMPT}]
            compacted_history = self._compact_history_if_needed(history)
            for role, content in compacted_history:
                if role in {"user", "assistant", "system"}:
                    messages.append({"role": role, "content": content})
            messages.append({"role": "user", "content": clean_msg})

            reply_text = await self._run_tool_loop(messages, tool_events)

        def _record_assistant() -> dict[str, Any]:
            db2 = get_session(get_engine())
            try:
                assistant_row = ChatMessage(
                    session_id=session_id,
                    role="assistant",
                    content=reply_text,
                    metadata_json=json.dumps({"tool_events": tool_events}),
                )
                db2.add(assistant_row)
                db2.commit()
                return assistant_row.to_dict()
            finally:
                db2.close()

        msg_dict = await run_db(_record_assistant)

        return {
            "reply": reply_text,
            "message": msg_dict,
            "tool_events": tool_events,
        }

    async def _run_tool_loop(
        self,
        messages: list[dict[str, Any]],
        tool_events: list[dict[str, Any]],
    ) -> str:
        if self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=45.0)
        for _step in range(5):
            try:
                extra_headers, body = build_chat_payload(
                    model=self.settings.chief_model,
                    messages=messages,
                    effort="medium",
                    tools=CHIEF_TOOLS,
                    tool_choice="auto",
                    temperature=0.2,
                )
                resp = await self._http.post(
                    f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions",
                    headers={
                        "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                        **extra_headers,
                    },
                    json=body,
                )
                resp.raise_for_status()
                choice_msg = resp.json()["choices"][0]["message"]
            except Exception as exc:
                logger.exception("Chief Agent LLM error")
                return (
                    f"Encountered an OpenRouter model error (`{self.settings.chief_model}`): `{exc}`. "
                    "Check `OPENROUTER_API_KEY` or `CHIEF_MODEL` in `.env`."
                )

            tool_calls = choice_msg.get("tool_calls") or []
            if not tool_calls:
                return (choice_msg.get("content") or "").strip() or "Directive executed."

            messages.append(choice_msg)

            for tc in tool_calls:
                fn_name = tc.get("function", {}).get("name", "")
                raw_args = tc.get("function", {}).get("arguments") or "{}"
                try:
                    args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except Exception:
                    args = {}

                await self.bus.publish(
                    "agent_activity",
                    {"tool": fn_name, "args": args, "state": "running"},
                )
                try:
                    result = await asyncio.wait_for(self._execute_tool(fn_name, args), timeout=30.0)
                except asyncio.TimeoutError:
                    result = {"error": f"Tool '{fn_name}' exceeded 30s execution budget"}
                except Exception as tool_exc:
                    logger.warning("Chief tool '%s' error: %s", fn_name, tool_exc)
                    result = {"error": f"Tool '{fn_name}' failed: {tool_exc}"}
                summary_event = {"tool": fn_name, "args": args, "result_preview": self._summarize_tool_result(fn_name, result)}
                tool_events.append(summary_event)
                await self.bus.publish("agent_activity", {**summary_event, "state": "done"})

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc.get("id", fn_name),
                        "name": fn_name,
                        "content": json.dumps(result, ensure_ascii=False)[:12000],
                    }
                )

        return "Completed multi-step mission operations. Check your active Mission Dossiers on the right."

    def _compact_history_if_needed(
        self,
        history: list[tuple[str, str]],
        max_recent_turns: int = 8,
        char_budget: int = 12_000,
    ) -> list[tuple[str, str]]:
        """
        Automatically condenses older session turns when conversation history grows large,
        preserving key directives and findings while preventing context-window bloat.
        """
        total_chars = sum(len(c or "") for _, c in history)
        if len(history) <= max_recent_turns and total_chars <= char_budget:
            return history

        older = history[:-max_recent_turns]
        recent = history[-max_recent_turns:]
        digest_lines: list[str] = []
        for role, content in older[-16:]:
            one_line = " ".join((content or "").strip().split())
            if len(one_line) > 180:
                one_line = one_line[:177] + "..."
            digest_lines.append(f"- {role}: {one_line}")

        summary_block = (
            "[Compacted earlier session context]\n" + "\n".join(digest_lines)
            if digest_lines
            else ""
        )
        out: list[tuple[str, str]] = []
        if summary_block:
            out.append(("system", summary_block))
        out.extend(recent)
        return out

    def _summarize_tool_result(self, fn_name: str, res: dict[str, Any]) -> str:
        if fn_name == "spawn_mission" and res.get("mission"):
            m = res["mission"]
            return f"Spawned Mission '{m['title']}' ({m['id']})"
        if fn_name == "search_live_transcripts":
            return f"Searched live firehose ({res.get('count', 0)} matching chunks)"
        if fn_name == "manage_streams":
            return res.get("summary", "Updated streams")
        if fn_name == "get_mission_dossier":
            return f"Loaded dossier ({len(res.get('recent_hits', []))} hits)"
        return fn_name

    async def _offline_command_router(self, msg: str, tool_events: list[dict[str, Any]]) -> str:
        """Helpful local execution path if OPENROUTER_API_KEY has not been configured yet."""
        lower = msg.lower()
        if any(w in lower for w in ("watch", "monitor", "track", "mission", "bill", "alert")):
            res = await self._execute_tool("spawn_mission", {"objective_prompt": msg})
            m = res["mission"]
            tool_events.append({"tool": "spawn_mission", "args": {"objective_prompt": msg}, "result_preview": f"Spawned {m['title']}"})
            return (
                f"Spawned Mission Sub-Agent **{m['title']}** (`{m['id']}`) with {len(m['bm25_keywords'])} lexical anchors.\n\n"
                f"> **Note:** `OPENROUTER_API_KEY` is not yet set in `.env`, so the mission was compiled using local heuristics. "
                f"Add `OPENROUTER_API_KEY` and an STT key (`SONIOX_API_KEY` / `GROQ_API_KEY` / `DEEPGRAM_API_KEY`) to unlock full LLM contextual triage and live transcription."
            )

        status = await self._execute_tool("get_system_pulse", {})
        return (
            f"**System Status:** Ingestion `{'ONLINE' if status['supervisor_running'] else 'STANDBY'}` | "
            f"**{status['active_channels_db']}** channels armed | **{status['pulses_last_60m']}** transcript pulses (last 60m) | "
            f"**{status['active_missions']}** active missions.\n\n"
            f"Add `OPENROUTER_API_KEY` in `.env` to enable full conversational reasoning with `{self.settings.chief_model}`, "
            f"or type `Monitor <topic>` to spin up a heuristic watcher immediately."
        )

    async def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "spawn_mission":
            scope: dict[str, Any] = {}
            if args.get("countries"):
                scope["countries"] = args["countries"]
            if args.get("channel_ids"):
                scope["channel_ids"] = args["channel_ids"]
            if args.get("categories"):
                scope["categories"] = args["categories"]
            if args.get("languages"):
                # Guard against LLM reflexively setting ["en"] when user didn't ask for English-only
                langs_req = [str(l).strip().lower() for l in args["languages"] if str(l).strip()]
                obj_low = str(args.get("objective_prompt", "")).lower()
                explicitly_english_only = any(
                    phrase in obj_low
                    for phrase in ("english only", "only english", "in english", "english-language", "english channels")
                )
                if not (langs_req in (["en"], ["eng"]) and not explicitly_english_only):
                    scope["languages"] = langs_req
            mission = await self.mission_engine.compile_and_create_mission(
                objective_prompt=str(args.get("objective_prompt", "")),
                title=args.get("title"),
                channel_scope=scope,
            )
            return {"status": "ok", "mission": mission}

        if name == "list_missions":
            status_filter = args.get("status", "all")

            def _list_missions_sync() -> dict[str, Any]:
                session = get_session(get_engine())
                try:
                    q = session.query(Mission).order_by(Mission.updated_at.desc())
                    if status_filter and status_filter != "all":
                        q = q.filter(Mission.status == status_filter)
                    items = [m.to_dict() for m in q.limit(30).all()]
                    return {"count": len(items), "missions": items}
                finally:
                    session.close()

            return await run_db(_list_missions_sync)

        if name == "get_mission_dossier":
            m_id = str(args.get("mission_id", ""))

            def _dossier_sync() -> dict[str, Any]:
                session = get_session(get_engine())
                try:
                    m = session.get(Mission, m_id)
                    if not m:
                        return {"error": f"Mission {m_id} not found"}
                    clusters = (
                        session.query(SignalCluster)
                        .filter(SignalCluster.mission_id == m_id)
                        .order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc())
                        .limit(10)
                        .all()
                    )
                    hits = (
                        session.query(SignalHit)
                        .filter(SignalHit.mission_id == m_id)
                        .order_by(SignalHit.created_at.desc())
                        .limit(20)
                        .all()
                    )
                    return {
                        "mission": m.to_dict(),
                        "baseline_movement": compute_mission_baseline_movement(session, m),
                        "clusters": [c.to_dict() for c in clusters],
                        "recent_hits": [h.to_dict() for h in hits],
                    }
                finally:
                    session.close()

            return await run_db(_dossier_sync)

        if name == "control_mission":
            m_id = str(args.get("mission_id", ""))
            action = str(args.get("action", "")).lower()
            if action == "delete":
                deleted = await self.mission_engine.delete_mission(m_id)
                if not deleted:
                    return {"error": f"Mission {m_id} not found"}
                return {"status": "deleted", "mission_id": m_id}

            def _control_sync() -> tuple[str, Any]:
                session = get_session(get_engine())
                try:
                    m = session.get(Mission, m_id)
                    if not m:
                        return ("not_found", None)
                    if action == "pause":
                        m.status = "paused"
                    elif action == "resume":
                        m.status = "active"
                    elif action == "archive":
                        m.status = "archived"
                    m.updated_at = datetime.now(timezone.utc)
                    session.commit()
                    return ("updated", m.to_dict())
                finally:
                    session.close()

            outcome, payload = await run_db(_control_sync)
            if outcome == "not_found":
                return {"error": f"Mission {m_id} not found"}
            await self.bus.publish("mission_updated", payload)
            return {"status": "ok", "mission": payload}

        if name == "search_live_transcripts":
            query = str(args.get("query", "")).strip()
            minutes_back = int(args.get("minutes_back") or 240)
            country = args.get("country")
            limit = min(40, int(args.get("limit") or 15))
            q_vec = await self.embedder.embed_one(query, is_query=True) if query else None

            def _search_sync() -> dict[str, Any]:
                session = get_session(get_engine())
                try:
                    results = hybrid_search_pulses(
                        session,
                        query_text=query,
                        query_vec_blob=q_vec,
                        minutes_back=minutes_back,
                        country=country,
                        limit=limit,
                    )
                    return {"count": len(results), "results": results}
                finally:
                    session.close()

            return await run_db(_search_sync)

        if name == "manage_streams":
            return await self._tool_manage_streams(args)

        if name == "get_system_pulse":
            def _pulse_sync() -> dict[str, Any]:
                session = get_session(get_engine())
                try:
                    since_60m = datetime.now(timezone.utc) - timedelta(minutes=60)
                    active_ch = session.query(func.count(Channel.id)).filter(Channel.is_active.is_(True)).scalar() or 0
                    total_ch = session.query(func.count(Channel.id)).scalar() or 0
                    pulses_60m = (
                        session.query(func.count(TranscriptPulse.id))
                        .filter(TranscriptPulse.created_at >= since_60m)
                        .scalar()
                        or 0
                    )
                    active_missions = (
                        session.query(func.count(Mission.id)).filter(Mission.status == "active").scalar() or 0
                    )
                    recent_hits = (
                        session.query(SignalHit).order_by(SignalHit.created_at.desc()).limit(5).all()
                    )
                    recent_alerts = (
                        session.query(SignalAlert).order_by(SignalAlert.created_at.desc()).limit(5).all()
                    )
                    return {
                        "supervisor_running": self.supervisor.is_running,
                        "active_workers": len(self.supervisor.status_snapshot()["streams"]),
                        "active_channels_db": int(active_ch),
                        "catalog_total_channels": int(total_ch),
                        "pulses_last_60m": int(pulses_60m),
                        "active_missions": int(active_missions),
                        "asr_status": self.supervisor.asr.status_summary(),
                        "recent_regime_alerts": [a.to_dict() for a in recent_alerts],
                        "latest_hits": [h.to_dict() for h in recent_hits],
                    }
                finally:
                    session.close()

            return await run_db(_pulse_sync)

        return {"error": f"Unknown tool: {name}"}

    async def _tool_manage_streams(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action", "list_active"))
        if action == "start_ingestion":
            await self.supervisor.start()
            return {"status": "ok", "summary": "Started live stream ingestion supervisor."}
        if action == "stop_ingestion":
            await self.supervisor.stop()
            return {"status": "ok", "summary": "Stopped live stream ingestion supervisor."}

        def _streams_db_sync() -> tuple[bool, dict[str, Any]]:
            session = get_session(get_engine())
            try:
                if action == "list_active":
                    rows = (
                        session.query(Channel)
                        .filter(Channel.is_active.is_(True))
                        .order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc())
                        .all()
                    )
                    return False, {
                        "count": len(rows),
                        "summary": f"{len(rows)} active channels",
                        "channels": [r.to_dict() for r in rows],
                    }

                if action == "list_baskets":
                    baskets = list_baskets(session)
                    return False, {
                        "count": len(baskets),
                        "summary": f"Loaded {len(baskets)} stream baskets",
                        "baskets": baskets,
                    }

                if action == "search_catalog":
                    q = session.query(Channel)
                    if args.get("country"):
                        q = q.filter(Channel.country == str(args["country"]).upper())
                    if args.get("categories"):
                        req_cats = {str(c).lower() for c in args["categories"] if c}
                        if len(req_cats) == 1:
                            only_cat = next(iter(req_cats))
                            q = q.filter(Channel.categories_json.contains(f'"{only_cat}"'))
                    if args.get("search"):
                        s = f"%{args['search']}%"
                        q = q.filter(
                            (Channel.name.ilike(s))
                            | (Channel.region.ilike(s))
                            | (Channel.network.ilike(s))
                        )
                    rows = q.order_by(Channel.is_active.desc(), Channel.health_score.desc()).limit(120).all()
                    if args.get("language"):
                        variants = expand_lang_variants(str(args["language"]))
                        rows = [r for r in rows if set(r.languages) & variants]
                    rows = rows[:30]
                    return False, {
                        "count": len(rows),
                        "summary": f"Found {len(rows)} channels matching query",
                        "channels": [r.to_dict() for r in rows],
                    }

                if action in {"activate_channels", "deactivate_channels", "pin_realtime"}:
                    ids = args.get("channel_ids") or []
                    if not ids:
                        return False, {"error": "Provide channel_ids"}
                    rows = session.query(Channel).filter(Channel.id.in_(ids)).all()
                    for r in rows:
                        if action == "activate_channels":
                            r.is_active = True
                            r.consecutive_failures = 0
                        elif action == "deactivate_channels":
                            r.is_active = False
                            r.is_pinned_rt = False
                        elif action == "pin_realtime":
                            r.is_active = True
                            r.is_pinned_rt = True
                    session.commit()
                    return True, {
                        "status": "ok",
                        "summary": f"{action} applied to {len(rows)} channel(s)",
                        "channels": [r.to_dict() for r in rows],
                    }

                if action == "apply_pack":
                    pack_id = str(args.get("pack_id") or "global_english").strip()
                    try:
                        applied = apply_stream_pack(
                            session,
                            pack_id=pack_id,
                            limit=self.settings.max_active_streams,
                            replace_existing=True,
                        )
                    except ValueError as exc:
                        return False, {"error": str(exc)}
                    return True, {
                        "status": "ok",
                        "summary": f"Applied stream pack '{applied['label']}' ({applied['activated_count']} channels armed)",
                        **applied,
                    }

                if action == "create_basket":
                    b_name = str(args.get("basket_name") or "Custom Intelligence Basket").strip()
                    basket = upsert_custom_basket(
                        session,
                        name=b_name,
                        countries=args.get("countries"),
                        languages=args.get("languages") or ([args["language"]] if args.get("language") else None),
                        categories=args.get("categories") or ["news", "business", "legislative"],
                        search_query=str(args.get("search") or ""),
                        manual_channel_ids=args.get("channel_ids"),
                        max_channels=self.settings.max_active_streams,
                    )
                    applied = apply_basket(
                        session,
                        basket_id=basket.id,
                        limit_override=self.settings.max_active_streams,
                        replace_existing=True,
                    )
                    return True, {
                        "status": "ok",
                        "summary": f"Created & armed basket '{basket.name}' ({applied['activated_count']} channels)",
                        **applied,
                    }

                if action == "add_custom_stream":
                    cname = str(args.get("custom_name") or "").strip()
                    curl = str(args.get("custom_url") or "").strip()
                    if not cname or not curl:
                        return False, {"error": "custom_name and custom_url are required"}
                    ch = add_custom_channel(
                        session,
                        name=cname,
                        stream_url=curl,
                        country=str(args.get("country") or "US"),
                        language=str(args.get("language") or "eng"),
                        activate=True,
                    )
                    return True, {
                        "status": "ok",
                        "summary": f"Added and activated custom stream '{ch.name}'",
                        "channel": ch.to_dict(),
                    }
                return False, {"error": f"Unsupported stream action: {action}"}
            finally:
                session.close()

        needs_reconcile, out = await run_db(_streams_db_sync)
        if needs_reconcile:
            await self.supervisor.trigger_reconcile()
        return out
