from __future__ import annotations

import asyncio
import json
import logging
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Callable, Coroutine, Optional

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..core.bus import EventBus, get_event_bus
from ..storage.catalog import (
    add_custom_channel, apply_basket, apply_stream_pack, expand_lang_variants,
    get_catalog_index, invalidate_catalog_index, list_baskets, upsert_custom_basket,
)
from ..storage.models import Channel, ChatMessage, Mission, SignalAlert, SignalHit, TranscriptPulse, db_call, utcnow
from ..storage.search import hybrid_search_pulses
from .discovery import hydrate_watches_batch
from .embeddings import EmbeddingClient
from .mission_worker import MissionEngine
from .openrouter_utils import build_chat_payload

if TYPE_CHECKING:
    from ..ingestion.supervisor import StreamSupervisor

logger = logging.getLogger(__name__)

_SA = {"type": "array", "items": {"type": "string"}}
_S = {"type": "string"}


def _tool(name: str, desc: str, props: dict[str, Any], req: list[str] | None = None) -> dict[str, Any]:
    params: dict[str, Any] = {"type": "object", "properties": props}
    if req:
        params["required"] = req
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": params}}


CHIEF_TOOLS = [
    _tool("spawn_mission", "Create and launch a persistent Watch Sub-Agent over live TV streams.",
          {"objective_prompt": _S, "title": _S, "countries": _SA, "channel_ids": _SA, "languages": _SA, "categories": _SA}, ["objective_prompt"]),
    _tool("list_missions", "List active, paused, or archived Mission Sub-Agents.",
          {"status": {"type": "string", "enum": ["active", "paused", "archived", "all"]}}),
    _tool("get_mission_dossier", "Retrieve Living Brief, baseline movement, story clusters, and verified quotes.",
          {"mission_id": _S}, ["mission_id"]),
    _tool("control_mission", "Pause, resume, archive, or delete an existing Mission Sub-Agent.",
          {"mission_id": _S, "action": {"type": "string", "enum": ["pause", "resume", "archive", "delete"]}}, ["mission_id", "action"]),
    _tool("search_live_transcripts", "Run hybrid semantic + BM25 search across captured live TV transcripts.",
          {"query": _S, "minutes_back": {"type": "integer"}, "country": _S, "limit": {"type": "integer"}}, ["query"]),
    _tool("manage_streams", "Inspect, search, activate, pin, create baskets, add custom HLS streams, or start/stop ingestion.",
          {"action": {"type": "string", "enum": ["list_active", "list_baskets", "search_catalog", "activate_channels", "deactivate_channels", "pin_realtime", "apply_pack", "create_basket", "add_custom_stream", "start_ingestion", "stop_ingestion"]},
           "pack_id": _S, "basket_name": _S, "countries": _SA, "languages": _SA, "categories": _SA,
           "search": _S, "country": _S, "language": _S, "channel_ids": _SA, "custom_name": _S, "custom_url": _S}, ["action"]),
    _tool("get_system_pulse", "Get real-time telemetry of stream ingestion, pulses, ASR health, and breaking hits.", {}),
]

CHIEF_SYSTEM_PROMPT = """You are the **Chief Intelligence Orchestrator** of **Subcarrier**, a real-time global broadcast intelligence system.
1. Communicate concisely and analytically, focusing on signal movement vs. baseline.
2. When tracking an ongoing topic, policy, or theme, call `spawn_mission`. NEVER set `languages: ["en"]` unless English-only is explicitly requested.
3. For ad-hoc questions, call `search_live_transcripts`, `get_system_pulse`, or `get_mission_dossier` to ground answers in verified broadcast quotes.
4. For channel selection or custom buckets, use `manage_streams`. Never fabricate broadcast quotes."""


class ChiefAgent:
    def __init__(
        self,
        mission_engine: MissionEngine,
        supervisor: StreamSupervisor,
        embedder: Optional[EmbeddingClient] = None,
        settings: Optional[Settings] = None,
        bus: Optional[EventBus] = None,
        sync_streams_callback: Optional[Callable[[], Coroutine[Any, Any, Any]]] = None,
    ):
        self.settings = settings or get_settings()
        self.bus = bus or get_event_bus()
        self.mission_engine = mission_engine
        self.supervisor = supervisor
        self.embedder = embedder or EmbeddingClient(self.settings)
        self.sync_streams_callback = sync_streams_callback
        self._http = httpx.AsyncClient(timeout=45.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def chat(self, user_message: str, session_id: str = "default") -> dict[str, Any]:
        clean_msg = user_message.strip()
        if not clean_msg:
            return {"reply": "Ready for your directive.", "tool_events": []}

        def _record_user(db: Session) -> list[tuple[str, str]]:
            db.add(ChatMessage(session_id=session_id, role="user", content=clean_msg))
            db.commit()
            rows = db.query(ChatMessage).filter(ChatMessage.session_id == session_id).order_by(ChatMessage.id.desc()).limit(28).all()
            return [(r.role, r.content) for r in reversed(rows[:-1])]

        history = await db_call(_record_user)
        tool_events: list[dict[str, Any]] = []

        if not self.settings.openrouter_api_key:
            reply_text = await self._offline_command_router(clean_msg, tool_events)
        else:
            messages = [{"role": "system", "content": CHIEF_SYSTEM_PROMPT}]
            messages.extend({"role": r, "content": c} for r, c in self._compact_history_if_needed(history) if r in {"user", "assistant", "system"})
            messages.append({"role": "user", "content": clean_msg})
            reply_text = await self._run_tool_loop(messages, tool_events)

        def _record_assistant(db: Session) -> dict[str, Any]:
            row = ChatMessage(session_id=session_id, role="assistant", content=reply_text, metadata_json=json.dumps({"tool_events": tool_events}))
            db.add(row)
            db.commit()
            return row.to_dict()

        return {"reply": reply_text, "message": await db_call(_record_assistant), "tool_events": tool_events}

    async def _run_tool_loop(self, messages: list[dict[str, Any]], tool_events: list[dict[str, Any]]) -> str:
        if self._http.is_closed:
            self._http = httpx.AsyncClient(timeout=45.0)
        for _ in range(5):
            try:
                extra_headers, body = build_chat_payload(
                    model=self.settings.chief_model, messages=messages, effort="medium",
                    tools=CHIEF_TOOLS, tool_choice="auto", temperature=0.2,
                )
                resp = await self._http.post(
                    f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions",
                    headers={"Authorization": f"Bearer {self.settings.openrouter_api_key}", **extra_headers}, json=body,
                )
                resp.raise_for_status()
                choice_msg = resp.json()["choices"][0]["message"]
            except Exception as exc:
                logger.exception("Chief Agent LLM error")
                return f"Encountered an OpenRouter model error (`{self.settings.chief_model}`): `{exc}`."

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

                await self.bus.publish("agent_activity", {"tool": fn_name, "args": args, "state": "running"})
                try:
                    result = await asyncio.wait_for(self._execute_tool(fn_name, args), timeout=30.0)
                except asyncio.TimeoutError:
                    result = {"error": f"Tool '{fn_name}' exceeded 30s execution budget"}
                except Exception as tool_exc:
                    result = {"error": f"Tool '{fn_name}' failed: {tool_exc}"}

                summary_ev = {"tool": fn_name, "args": args, "result_preview": self._summarize_tool_result(fn_name, result)}
                tool_events.append(summary_ev)
                await self.bus.publish("agent_activity", {**summary_ev, "state": "done"})
                messages.append({"role": "tool", "tool_call_id": tc.get("id", fn_name), "name": fn_name, "content": json.dumps(result, ensure_ascii=False)[:12000]})

        return "Completed multi-step mission operations. Check your active Mission Dossiers on the right."

    def _compact_history_if_needed(self, history: list[tuple[str, str]], max_recent_turns: int = 8, char_budget: int = 12_000) -> list[tuple[str, str]]:
        if len(history) <= max_recent_turns and sum(len(c or "") for _, c in history) <= char_budget:
            return history
        digest = [f"- {r}: {' '.join((c or '').strip().split())[:177]}" for r, c in history[:-max_recent_turns][-16:]]
        return ([("system", "[Compacted earlier session context]\n" + "\n".join(digest))] if digest else []) + history[-max_recent_turns:]

    def _summarize_tool_result(self, fn_name: str, res: dict[str, Any]) -> str:
        if fn_name == "spawn_mission" and res.get("mission"):
            return f"Spawned Mission '{res['mission']['title']}' ({res['mission']['id']})"
        if fn_name == "search_live_transcripts":
            return f"Searched live firehose ({res.get('count', 0)} matching chunks)"
        if fn_name == "manage_streams":
            return res.get("summary", "Updated streams")
        if fn_name == "get_mission_dossier":
            return f"Loaded dossier ({len(res.get('recent_hits', []))} hits)"
        return fn_name

    async def _offline_command_router(self, msg: str, tool_events: list[dict[str, Any]]) -> str:
        if any(w in msg.lower() for w in ("watch", "monitor", "track", "mission", "bill", "alert")):
            res = await self._execute_tool("spawn_mission", {"objective_prompt": msg})
            m = res["mission"]
            tool_events.append({"tool": "spawn_mission", "args": {"objective_prompt": msg}, "result_preview": f"Spawned {m['title']}"})
            return f"Spawned Mission Sub-Agent **{m['title']}** (`{m['id']}`) with {len(m['bm25_keywords'])} lexical anchors.\n\n> **Note:** `OPENROUTER_API_KEY` is not yet set in `.env`, so the mission was compiled using local heuristics."
        st = await self._execute_tool("get_system_pulse", {})
        return f"**System Status:** Ingestion `{'ONLINE' if st['supervisor_running'] else 'STANDBY'}` | **{st['active_channels_db']}** channels armed | **{st['pulses_last_60m']}** transcript pulses (last 60m) | **{st['active_missions']}** active missions."

    async def _execute_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "spawn_mission":
            scope = {k: args[k] for k in ("countries", "channel_ids", "categories") if args.get(k)}
            if args.get("languages"):
                langs = [str(l).strip().lower() for l in args["languages"] if str(l).strip()]
                obj_low = str(args.get("objective_prompt", "")).lower()
                eng_only = any(p in obj_low for p in ("english only", "only english", "in english", "english-language", "english channels"))
                if not (langs in (["en"], ["eng"]) and not eng_only):
                    scope["languages"] = langs
            m = await self.mission_engine.compile_and_create_mission(str(args.get("objective_prompt", "")), args.get("title"), scope)
            if self.sync_streams_callback:
                await self.sync_streams_callback()
            return {"status": "ok", "mission": m}

        if name == "list_missions":
            sf = args.get("status", "all")

            def _lm(s: Session) -> dict[str, Any]:
                q = s.query(Mission).order_by(Mission.updated_at.desc())
                if sf and sf != "all":
                    q = q.filter(Mission.status == sf)
                items = [m.to_dict() for m in q.limit(30).all()]
                return {"count": len(items), "missions": items}

            return await db_call(_lm)

        if name == "get_mission_dossier":
            m_id = str(args.get("mission_id", ""))

            def _dos(s: Session) -> dict[str, Any]:
                m = s.get(Mission, m_id)
                if not m:
                    return {"error": f"Mission {m_id} not found"}
                h = hydrate_watches_batch(s, [m], self.supervisor.is_running, cluster_limit=10, hit_limit=20)[0]
                return {"mission": m.to_dict(), "baseline_movement": h["baseline"], "clusters": h["clusters"], "recent_hits": h["recent_hits"]}

            return await db_call(_dos)

        if name == "control_mission":
            m_id, act = str(args.get("mission_id", "")), str(args.get("action", "")).lower()
            if act == "delete":
                if not await self.mission_engine.delete_mission(m_id):
                    return {"error": f"Mission {m_id} not found"}
                if self.sync_streams_callback:
                    await self.sync_streams_callback()
                return {"status": "deleted", "mission_id": m_id}
            nxt = {"pause": "paused", "resume": "active", "archive": "archived"}.get(act)
            if not nxt:
                return {"error": f"Unsupported action '{act}'"}
            updated = await self.mission_engine.update_mission_harness(m_id, status=nxt)
            if updated is None:
                return {"error": f"Mission {m_id} not found"}
            if self.sync_streams_callback:
                await self.sync_streams_callback()
            return {"status": "ok", "mission": updated}

        if name == "search_live_transcripts":
            q = str(args.get("query", "")).strip()
            q_vec = await self.embedder.embed_one(q, is_query=True) if q else None
            return await db_call(lambda s: (lambda r: {"count": len(r), "results": r})(
                hybrid_search_pulses(s, q, q_vec, int(args.get("minutes_back") or 240), args.get("country"), limit=min(40, int(args.get("limit") or 15)))
            ))

        if name == "manage_streams":
            return await self._tool_manage_streams(args)

        if name == "get_system_pulse":
            def _pulse(s: Session) -> dict[str, Any]:
                idx = get_catalog_index(s)
                p60 = s.query(func.count(TranscriptPulse.id)).filter(TranscriptPulse.created_at >= utcnow() - timedelta(minutes=60)).scalar() or 0
                am = s.query(func.count(Mission.id)).filter(Mission.status == "active").scalar() or 0
                return {
                    "supervisor_running": self.supervisor.is_running,
                    "active_workers": len(self.supervisor.status_snapshot()["streams"]),
                    "active_channels_db": sum(1 for x in idx.snaps if x.is_active),
                    "catalog_total_channels": len(idx.snaps),
                    "pulses_last_60m": int(p60),
                    "active_missions": int(am),
                    "asr_status": self.supervisor.asr.status_summary(),
                    "recent_regime_alerts": [a.to_dict() for a in s.query(SignalAlert).order_by(SignalAlert.created_at.desc()).limit(5).all()],
                    "latest_hits": [h.to_dict() for h in s.query(SignalHit).order_by(SignalHit.created_at.desc()).limit(5).all()],
                }

            return await db_call(_pulse)

        return {"error": f"Unknown tool: {name}"}

    async def _tool_manage_streams(self, args: dict[str, Any]) -> dict[str, Any]:
        action = str(args.get("action", "list_active"))
        if action == "start_ingestion":
            await self.supervisor.start()
            return {"status": "ok", "summary": "Started live stream ingestion supervisor."}
        if action == "stop_ingestion":
            await self.supervisor.stop()
            return {"status": "ok", "summary": "Stopped live stream ingestion supervisor."}

        def _op(s: Session) -> tuple[bool, dict[str, Any]]:
            if action == "list_active":
                rows = s.query(Channel).filter(Channel.is_active.is_(True)).order_by(Channel.is_pinned_rt.desc(), Channel.health_score.desc()).all()
                return False, {"count": len(rows), "summary": f"{len(rows)} active channels", "channels": [r.to_dict() for r in rows]}
            if action == "list_baskets":
                bsk = list_baskets(s)
                return False, {"count": len(bsk), "summary": f"Loaded {len(bsk)} stream baskets", "baskets": bsk}
            if action == "search_catalog":
                q = s.query(Channel)
                if args.get("country"):
                    q = q.filter(Channel.country == str(args["country"]).upper())
                if args.get("categories"):
                    rc = {str(c).lower() for c in args["categories"] if c}
                    if len(rc) == 1:
                        q = q.filter(Channel.categories_json.contains(f'"{next(iter(rc))}"'))
                if args.get("search"):
                    pat = f"%{args['search']}%"
                    q = q.filter((Channel.name.ilike(pat)) | (Channel.region.ilike(pat)) | (Channel.network.ilike(pat)))
                rows = q.order_by(Channel.is_active.desc(), Channel.health_score.desc()).limit(120).all()
                if args.get("language"):
                    v = expand_lang_variants(str(args["language"]))
                    rows = [r for r in rows if set(r.languages) & v]
                rows = rows[:30]
                return False, {"count": len(rows), "summary": f"Found {len(rows)} channels matching query", "channels": [r.to_dict() for r in rows]}
            if action in {"activate_channels", "deactivate_channels", "pin_realtime"}:
                ids = args.get("channel_ids") or []
                if not ids:
                    return False, {"error": "Provide channel_ids"}
                rows = s.query(Channel).filter(Channel.id.in_(ids)).all()
                for r in rows:
                    if action == "activate_channels":
                        r.is_active, r.consecutive_failures = True, 0
                    elif action == "deactivate_channels":
                        r.is_active, r.is_pinned_rt = False, False
                    else:
                        r.is_active, r.is_pinned_rt = True, True
                s.commit()
                invalidate_catalog_index(s)
                return True, {"status": "ok", "summary": f"{action} applied to {len(rows)} channel(s)", "channels": [r.to_dict() for r in rows]}
            if action == "apply_pack":
                try:
                    ap = apply_stream_pack(s, str(args.get("pack_id") or "global_english").strip(), self.settings.max_active_streams, True)
                    return True, {"status": "ok", "summary": f"Applied stream pack '{ap['label']}' ({ap['activated_count']} channels armed)", **ap}
                except ValueError as exc:
                    return False, {"error": str(exc)}
            if action == "create_basket":
                b = upsert_custom_basket(
                    s, name=str(args.get("basket_name") or "Custom Intelligence Basket").strip(),
                    countries=args.get("countries"), languages=args.get("languages") or ([args["language"]] if args.get("language") else None),
                    categories=args.get("categories") or ["news", "business", "legislative"],
                    search_query=str(args.get("search") or ""), manual_channel_ids=args.get("channel_ids"),
                    max_channels=self.settings.max_active_streams,
                )
                ap = apply_basket(s, b.id, limit_override=self.settings.max_active_streams, replace_existing=True)
                return True, {"status": "ok", "summary": f"Created & armed basket '{b.name}' ({ap['activated_count']} channels)", **ap}
            if action == "add_custom_stream":
                cname, curl = str(args.get("custom_name") or "").strip(), str(args.get("custom_url") or "").strip()
                if not cname or not curl.lower().startswith(("http://", "https://")):
                    return False, {"error": "custom_name and a valid http(s) custom_url are required"}
                ch = add_custom_channel(s, cname, curl, str(args.get("country") or "US"), str(args.get("language") or "eng"), activate=True)
                return True, {"status": "ok", "summary": f"Added and activated custom stream '{ch.name}'", "channel": ch.to_dict()}
            return False, {"error": f"Unsupported stream action: {action}"}

        needs_reconcile, out = await db_call(_op)
        if needs_reconcile:
            await self.supervisor.trigger_reconcile()
        return out
