from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Optional

from fastmcp import FastMCP
from sqlalchemy.orm import Session

from ..agents.discovery import compute_global_discovery, hydrate_watches_batch
from ..analytics.compare import explore_and_compare_signals_sync
from ..analytics.exports import build_codebook_payload
from ..storage.catalog import list_baskets
from ..storage.models import Mission, SignalAlert, StreamBasket, TranscriptPulse, db_call
from ..storage.search import hybrid_search_pulses

if TYPE_CHECKING:
    from .routes import AppRuntime

MCP_SERVER_INSTRUCTIONS = (
    "Subcarrier Broadcast Intelligence Server (MCP v2 Streamable HTTP + MCP Apps). "
    "Tools: `compare_broadcast_trends`, `get_research_export_links`, `list_watches`, `get_watch_dossier`, "
    "`create_watch`, `toggle_watch`, `bind_watch_bucket`, `control_watch`, `search_live_tv`, "
    "`manage_channel_baskets`, `get_broadcast_pulse`, `ask_chief_analyst`."
)

MCP_APP_TRENDS_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8" /><title>Subcarrier Signal Explorer</title>
<style>body{margin:0;padding:24px;background:#ffffff;color:#1b2024;font:14px/1.5 "IBM Plex Sans",-apple-system,sans-serif}.card{border-top:1px solid #e3e8ec;padding-top:16px}.title{font-size:20px;font-weight:600;margin-bottom:4px;letter-spacing:-0.01em}.sub{color:#59636a;font-size:13px;margin-bottom:16px}.pills{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px}.pill{display:inline-flex;align-items:center;gap:8px;padding:4px 12px;border:1px solid #e3e8ec;border-radius:8px;background:#f6f8f9;font-size:13px;color:#1b2024}.dot{width:8px;height:8px;border-radius:50%}</style>
</head><body><div class="card"><div class="title">Subcarrier Live Signal Comparison</div><div class="sub" id="subtitle">Waiting for tool result…</div><div class="pills" id="legend"></div><svg id="chart" viewBox="0 0 600 180" style="width:100%;height:180px;overflow:visible"></svg></div>
<script>function render(d){if(!d||!d.series)return;document.getElementById("subtitle").textContent="Window: past "+d.hours_back+"h · Denominator: "+(d.total_segments_denominator||0)+" TV speech segments";const lg=document.getElementById("legend"),svg=document.getElementById("chart");lg.innerHTML="";svg.innerHTML='<line x1="10" y1="165" x2="590" y2="165" stroke="#e3e8ec" stroke-width="1"/>';d.series.forEach(s=>{const el=document.createElement("span");el.className="pill";el.innerHTML='<span class="dot" style="background:'+s.color+'"></span>'+s.label+" · "+s.average_share_pct+"% ("+s.total_hits+" hits)";lg.appendChild(el);const pts=s.timeline||[];if(!pts.length)return;const path=document.createElementNS("http://www.w3.org/2000/svg","path");path.setAttribute("d",pts.map((p,i)=>(i===0?"M":"L")+((i/Math.max(1,pts.length-1))*580+10).toFixed(1)+","+(165-(p.index_0_100/100)*145).toFixed(1)).join(" "));path.setAttribute("fill","none");path.setAttribute("stroke",s.color);path.setAttribute("stroke-width","2.4");svg.appendChild(path)})}window.addEventListener("message",ev=>{const m=ev.data;if(m&&m.params&&m.params.toolResult)render(m.params.toolResult);else if(m&&m.series)render(m)});</script></body></html>"""


def build_mcp_server(get_runtime: Callable[[], "AppRuntime"]) -> FastMCP:
    mcp = FastMCP(name="Subcarrier Broadcast Intelligence", instructions=MCP_SERVER_INSTRUCTIONS)

    @mcp.tool(name="get_broadcast_pulse", description="Return live Subcarrier system status, active bucket, alerts, and 'Spotted on Air' topics.")
    async def get_broadcast_pulse() -> dict[str, Any]:
        rt = get_runtime()

        def _q(s: Session) -> dict[str, Any]:
            sup = rt.supervisor.status_snapshot()
            ab = s.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
            alerts = s.query(SignalAlert).filter(SignalAlert.acknowledged.is_(False)).order_by(SignalAlert.created_at.desc()).limit(5).all()
            disc = compute_global_discovery(s, ingestion_running=sup["running"])
            return {
                "ingestion_running": sup["running"], "ambient_pinned": rt.ambient_pinned,
                "active_workers": sup["active_workers"], "active_bucket": ab.name if ab else None,
                "active_channels_count": disc["active_channels_count"], "asr": sup["asr"],
                "unacknowledged_alerts": [a.to_dict() for a in alerts], "spotted_on_air": disc["spotted_on_air"],
            }

        return await db_call(_q)

    @mcp.tool(
        name="compare_broadcast_trends",
        description="Google-Trends-style multi-series comparison across 1-5 Watch IDs, titles, or search terms.",
        meta={"ui": {"resourceUri": "ui://subcarrier/trends-chart"}},
    )
    async def compare_broadcast_trends(
        queries: list[str], hours_back: int = 24, basket_id: Optional[str] = None,
        countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        rt = get_runtime()
        q_vecs = {q: await rt.embedder.embed_one(q, is_query=True) for q in (queries or [])[:5] if q and not q.startswith("msn-")}
        return await db_call(lambda s: explore_and_compare_signals_sync(s, queries, hours_back=hours_back, basket_id=basket_id, countries=countries, languages=languages, query_vectors=q_vecs))

    @mcp.tool(name="get_research_export_links", description="Return Parquet, CSV, NDJSON, SSE URLs, codebook, and Python/R loaders.")
    async def get_research_export_links(queries: Optional[list[str]] = None, hours_back: int = 24) -> dict[str, Any]:
        base_url = f"http://localhost:{get_runtime().settings.api_port}"
        q_str = ",".join(queries) if queries else ""
        q_qs = f"&q={q_str}" if q_str else ""
        return {
            "panel_parquet_url": f"{base_url}/api/exports/panel?format=parquet&hours_back={hours_back}{q_qs}",
            "panel_csv_url": f"{base_url}/api/exports/panel?format=csv&hours_back={hours_back}{q_qs}",
            "utterances_parquet_url": f"{base_url}/api/exports/utterances?format=parquet&hours_back={hours_back}",
            "utterances_csv_url": f"{base_url}/api/exports/utterances?format=csv&hours_back={hours_back}",
            "utterances_ndjson_url": f"{base_url}/api/exports/utterances?format=ndjson&hours_back={hours_back}",
            "sse_stream_url": f"{base_url}/api/events/stream",
            "codebook": build_codebook_payload(base_url, sample_query=q_str),
        }

    @mcp.tool(name="list_watches", description="List Watches with 1-sentence takeaway, Net Stance Score, Bucket, and hit counts.")
    async def list_watches(status: str = "all") -> dict[str, Any]:
        rt = get_runtime()

        def _lw(s: Session) -> dict[str, Any]:
            q = s.query(Mission).order_by(Mission.updated_at.desc())
            if status and status != "all":
                q = q.filter(Mission.status == status)
            items = [
                {
                    "id": h["id"], "title": h["title"], "enabled": h["status"] == "active", "status": h["status"],
                    "bucket_id": h["coverage"]["basket_id"], "bucket_name": h["coverage"]["basket_name"],
                    "regime_state": h["baseline"]["regime_state"], "share_1h_pct": h["baseline"]["share_1h_pct"],
                    "fold_change": h["baseline"]["fold_change"], "net_stance_score": h["surface"]["net_stance_score"],
                    "headline_takeaway": h["surface"]["headline_takeaway"], "hit_count": h["hit_count"], "updated_at": h["updated_at"],
                }
                for h in hydrate_watches_batch(s, q.limit(30).all(), rt.supervisor.is_running, cluster_limit=4, hit_limit=5)
            ]
            return {"count": len(items), "watches": items}

        return await db_call(_lw)

    @mcp.tool(name="get_watch_dossier", description="Fetch complete dossier for a Watch (`mission_id`).")
    async def get_watch_dossier(mission_id: str) -> dict[str, Any]:
        rt = get_runtime()

        def _dos(s: Session) -> dict[str, Any]:
            m = s.get(Mission, mission_id)
            return hydrate_watches_batch(s, [m], rt.supervisor.is_running, cluster_limit=12, hit_limit=25)[0] if m else {"error": f"Watch '{mission_id}' not found"}

        return await db_call(_dos)

    @mcp.tool(name="create_watch", description="Compile and launch a persistent Watch Sub-Agent over live TV broadcasts.")
    async def create_watch(
        objective_prompt: str, title: Optional[str] = None, basket_id: Optional[str] = None,
        countries: Optional[list[str]] = None, languages: Optional[list[str]] = None, categories: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        rt = get_runtime()
        scope: dict[str, Any] = {}
        if basket_id:
            scope["basket_id"] = basket_id.strip()
        if countries:
            scope["countries"] = [c.strip().upper() for c in countries if c.strip()]
        if languages:
            scope["languages"] = [l.strip().lower() for l in languages if l.strip()]
        if categories:
            scope["categories"] = [c.strip().lower() for c in categories if c.strip()]
        created = await rt.mission_engine.compile_and_create_mission(objective_prompt, title, scope)
        await rt.sync_streams_to_watches()
        return {"status": "created", "watch": created}

    @mcp.tool(name="toggle_watch", description="Independently toggle a Watch ON (`enabled=True`) or OFF (`enabled=False`).")
    async def toggle_watch(mission_id: str, enabled: bool) -> dict[str, Any]:
        rt = get_runtime()
        nxt = "active" if enabled else "paused"
        updated = await rt.mission_engine.update_mission_harness(mission_id, status=nxt)
        return {"status": nxt, "watch": updated, "streams": await rt.sync_streams_to_watches()} if updated else {"error": f"Watch '{mission_id}' not found"}

    @mcp.tool(name="bind_watch_bucket", description="Bind a Channel Bucket (`basket_id`, or `None` for default) to a Watch.")
    async def bind_watch_bucket(mission_id: str, basket_id: Optional[str] = None) -> dict[str, Any]:
        rt = get_runtime()
        cur_scope = await db_call(lambda s: (lambda m: dict(m.channel_scope or {}) if m else None)(s.get(Mission, mission_id)))
        if cur_scope is None:
            return {"error": f"Watch '{mission_id}' not found"}
        if basket_id and basket_id.strip():
            cur_scope["basket_id"] = basket_id.strip()
        else:
            cur_scope.pop("basket_id", None)
        updated = await rt.mission_engine.update_mission_harness(mission_id, channel_scope=cur_scope)
        return {"status": "bound", "watch": updated, "streams": await rt.sync_streams_to_watches()}

    @mcp.tool(name="control_watch", description="Pause, resume, archive, delete, or `synthesize` an existing Watch.")
    async def control_watch(mission_id: str, action: str, rescan_minutes: int = 60) -> dict[str, Any]:
        rt = get_runtime()
        act = action.strip().lower()
        if act == "synthesize":
            u = await rt.mission_engine.synthesize_brief_now(mission_id, rescan_minutes=rescan_minutes)
            return {"status": "synthesized", "watch": u} if u else {"error": f"Watch '{mission_id}' not found"}
        res = await rt.chief._execute_tool("control_mission", {"mission_id": mission_id, "action": act})
        await rt.sync_streams_to_watches()
        return res

    @mcp.tool(name="search_live_tv", description="Run hybrid semantic + FTS5 BM25 search across captured live TV transcripts.")
    async def search_live_tv(query: str, minutes_back: int = 240, country: Optional[str] = None, channel_id: Optional[str] = None, limit: int = 15) -> dict[str, Any]:
        rt = get_runtime()
        q_clean = query.strip()
        q_vec = await rt.embedder.embed_one(q_clean, is_query=True) if q_clean else None
        lim = max(1, min(50, limit))

        def _srch(s: Session) -> dict[str, Any]:
            if q_clean:
                items = hybrid_search_pulses(s, q_clean, q_vec, max(5, min(10080, minutes_back)), country, channel_id, lim)
                return {"count": len(items), "results": items}
            rows = [r.to_dict() for r in s.query(TranscriptPulse).order_by(TranscriptPulse.id.desc()).limit(lim).all()]
            return {"count": len(rows), "results": rows}

        return await db_call(_srch)

    @mcp.tool(name="manage_channel_baskets", description="List, create, or apply Channel Buckets, search catalog, or start/stop ingestion.")
    async def manage_channel_baskets(
        action: str = "list_baskets", pack_id: Optional[str] = None, basket_name: Optional[str] = None,
        countries: Optional[list[str]] = None, languages: Optional[list[str]] = None,
        categories: Optional[list[str]] = None, search: Optional[str] = None,
    ) -> dict[str, Any]:
        args = {k: v for k, v in {"action": action, "pack_id": pack_id, "basket_name": basket_name, "countries": countries, "languages": languages, "categories": categories, "search": search}.items() if v is not None}
        return await get_runtime().chief._tool_manage_streams(args)

    @mcp.tool(name="ask_chief_analyst", description="Send an analytical question or broadcast directive to Subcarrier's Chief Analyst.")
    async def ask_chief_analyst(question: str, session_id: str = "mcp") -> dict[str, Any]:
        res = await get_runtime().chief.chat(question, session_id=session_id)
        return {"reply": res.get("reply", ""), "tool_events": res.get("tool_events", [])}

    @mcp.resource("subcarrier://status")
    async def resource_status() -> dict[str, Any]:
        return await get_broadcast_pulse()

    @mcp.resource("subcarrier://watches")
    async def resource_watches() -> dict[str, Any]:
        return await list_watches(status="all")

    @mcp.resource("subcarrier://watches/{mission_id}/brief")
    async def resource_watch_brief(mission_id: str) -> str:
        exp = await get_runtime().mission_engine.export_dossier_markdown(mission_id)
        return exp[1] if exp else f"# Watch `{mission_id}` not found"

    @mcp.resource("subcarrier://baskets")
    async def resource_baskets() -> dict[str, Any]:
        return await db_call(lambda s: {"baskets": list_baskets(s)})

    @mcp.resource("subcarrier://asr-scoreboard")
    async def resource_asr_scoreboard() -> dict[str, Any]:
        from datetime import timedelta
        from ..storage.models import utcnow

        rt = get_runtime()

        def _sb(s: Session) -> dict[str, Any]:
            since = utcnow() - timedelta(hours=24)
            hist_rows = (
                s.query(
                    TranscriptPulse.asr_provider,
                    TranscriptPulse.lang_src,
                    TranscriptPulse.lang_conf,
                    TranscriptPulse.asr_latency_ms,
                )
                .filter(TranscriptPulse.created_at >= since, TranscriptPulse.created_at < rt.asr_router.started_at)
                .all()
            )
            return {"generated_at_utc": utcnow().isoformat(), "hours_back": 24, **rt.asr_router.scoreboard_summary(db_rows=hist_rows)}

        return await db_call(_sb)

    @mcp.resource("ui://subcarrier/trends-chart", mime_type="text/html")
    def resource_mcp_app_trends_chart() -> str:
        return MCP_APP_TRENDS_HTML

    @mcp.prompt(name="executive_airwaves_brief", description="Generate a concise executive briefing across active Subcarrier Watches.")
    def prompt_executive_brief() -> str:
        return "Call `get_broadcast_pulse` and `list_watches`, then inspect `compare_broadcast_trends`. State baseline shifts, Net Stance splits, and verbatim quotes."

    @mcp.prompt(name="framing_divergence_audit", description="Compare how different TV networks and countries frame a topic right now.")
    def prompt_framing_audit(topic: str) -> str:
        return f"Use `compare_broadcast_trends` and `search_live_tv` on '{topic}'. Contrast first-mover lag (`pickup_lag_min`), Net Stance, and Bucket blind spots."

    return mcp


MCP_EXPOSED_CAPABILITIES: dict[str, Any] = {
    "protocol": "MCP v2 Streamable HTTP + MCP Apps + A2A v1.0",
    "endpoint_path": "/mcp",
    "a2a_card_path": "/.well-known/agent.json",
    "sse_stream_path": "/api/events/stream",
    "tools": [
        {"name": "compare_broadcast_trends", "summary": "Multi-series 0-100 index, % airtime, Net Stance & outlet comparison (MCP App enabled)"},
        {"name": "get_research_export_links", "summary": "Apache Parquet, Tidy CSV, NDJSON, codebook & 1-line Python/R loaders"},
        {"name": "toggle_watch", "summary": "Independently toggle any Watch ON/OFF with demand-driven stream activation"},
        {"name": "bind_watch_bucket", "summary": "Assign a custom Channel Bucket to a specific Watch"},
        {"name": "list_watches", "summary": "All Watches with 1-sentence takeaway, Net Stance Score & status"},
        {"name": "get_watch_dossier", "summary": "Complete Watch dossier, z-score math, clusters & quotes"},
        {"name": "create_watch", "summary": "Compile & launch a standing-query Watch sub-agent"},
        {"name": "control_watch", "summary": "Synthesize, pause, resume, archive, or delete a Watch"},
        {"name": "search_live_tv", "summary": "Hybrid semantic + BM25 search over live TV transcripts"},
        {"name": "manage_channel_baskets", "summary": "Create/switch Channel Buckets & search 6,300+ TV streams"},
        {"name": "get_broadcast_pulse", "summary": "System status, alerts & 'Spotted on Air' live topics"},
        {"name": "ask_chief_analyst", "summary": "Delegate multi-step broadcast synthesis to Chief Analyst"},
    ],
    "resources": ["subcarrier://status", "subcarrier://watches", "subcarrier://watches/{mission_id}/brief", "subcarrier://baskets", "subcarrier://asr-scoreboard", "ui://subcarrier/trends-chart"],
    "prompts": ["executive_airwaves_brief", "framing_divergence_audit"],
}
