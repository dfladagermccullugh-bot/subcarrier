from __future__ import annotations

from typing import TYPE_CHECKING, Any, Callable, Optional

from fastmcp import FastMCP

from ..agents.baseline import compute_mission_baseline_movement
from ..agents.discovery import (
    compute_global_discovery,
    compute_mission_coverage,
    compute_mission_suggestions,
    compute_watch_surface_summary,
)
from ..analytics.compare import explore_and_compare_signals_sync
from ..analytics.exports import build_codebook_payload
from ..storage.catalog import list_baskets, reconcile_watch_driven_channels
from ..storage.models import (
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
from ..storage.search import hybrid_search_pulses

if TYPE_CHECKING:
    from .routes import AppRuntime

MCP_SERVER_INSTRUCTIONS = """
Subcarrier Broadcast Intelligence Server (MCP v2 Streamable HTTP + MCP Apps).
Provides three layers of live television intelligence and research-grade statistical exports:
1. Explore & Econometric Trends: `compare_broadcast_trends` (0-100 Google-Trends index, denominator-controlled airtime %, Net Stance Score) and `get_research_export_links` (Apache Parquet, Tidy CSV, NDJSON, Python/R loaders).
2. Independent Watch Sub-Agents: `list_watches`, `get_watch_dossier`, `create_watch`, `toggle_watch` (per-Watch ON/OFF with demand-driven stream activation), and `bind_watch_bucket`.
3. Ambient Broadcast Context: `search_live_tv`, `get_broadcast_pulse`, and `manage_channel_baskets`.
""".strip()

MCP_APP_TRENDS_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>Subcarrier Signal Explorer</title>
<style>
  body { margin: 0; padding: 16px; background: #0d0d10; color: #f4f4f5; font: 13px/1.5 -apple-system, BlinkMacSystemFont, "Inter", sans-serif; }
  .card { border: 1px solid rgba(255,255,255,0.09); border-radius: 14px; padding: 16px; background: #141419; }
  .title { font-size: 15px; font-weight: 600; margin-bottom: 4px; }
  .sub { color: #a1a1aa; font-size: 12px; margin-bottom: 12px; }
  .pills { display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 12px; }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px; border-radius: 999px; background: rgba(255,255,255,0.05); font-size: 12px; }
  .dot { width: 8px; height: 8px; border-radius: 50%; }
</style>
</head>
<body>
  <div class="card">
    <div class="title">Subcarrier Live Signal Comparison</div>
    <div class="sub" id="subtitle">Waiting for tool result…</div>
    <div class="pills" id="legend"></div>
    <svg id="chart" viewBox="0 0 600 180" style="width:100%;height:180px;overflow:visible"></svg>
  </div>
  <script>
    function render(data) {
      if (!data || !data.series) return;
      document.getElementById("subtitle").textContent =
        "Window: past " + data.hours_back + "h · Denominator: " + (data.total_segments_denominator || 0) + " TV speech segments";
      const legend = document.getElementById("legend");
      legend.innerHTML = "";
      const svg = document.getElementById("chart");
      svg.innerHTML = "";
      data.series.forEach((s) => {
        const el = document.createElement("span");
        el.className = "pill";
        el.innerHTML = '<span class="dot" style="background:' + s.color + '"></span>' +
          s.label + " · " + s.average_share_pct + "% (" + s.total_hits + " hits)";
        legend.appendChild(el);
        const pts = s.timeline || [];
        if (!pts.length) return;
        const d = pts.map((p, i) => {
          const x = (i / Math.max(1, pts.length - 1)) * 580 + 10;
          const y = 165 - (p.index_0_100 / 100) * 145;
          return (i === 0 ? "M" : "L") + x.toFixed(1) + "," + y.toFixed(1);
        }).join(" ");
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("d", d);
        path.setAttribute("fill", "none");
        path.setAttribute("stroke", s.color);
        path.setAttribute("stroke-width", "2.4");
        svg.appendChild(path);
      });
    }
    window.addEventListener("message", (ev) => {
      const msg = ev.data;
      if (msg && msg.params && msg.params.toolResult) render(msg.params.toolResult);
      else if (msg && msg.series) render(msg);
    });
  </script>
</body>
</html>
"""


def build_mcp_server(get_runtime: Callable[[], "AppRuntime"]) -> FastMCP:
    mcp = FastMCP(
        name="Subcarrier Broadcast Intelligence",
        instructions=MCP_SERVER_INSTRUCTIONS,
    )

    @mcp.tool(
        name="get_broadcast_pulse",
        description=(
            "Return live Subcarrier system status: whether stream ingestion is running, active channel count, "
            "active Channel Bucket, unacknowledged regime-shift alerts, and 'Spotted on Air' topics."
        ),
    )
    async def get_broadcast_pulse() -> dict[str, Any]:
        rt = get_runtime()

        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                sup = rt.supervisor.status_snapshot()
                active_basket = (
                    session.query(StreamBasket).filter(StreamBasket.is_active_basket.is_(True)).first()
                )
                alerts = (
                    session.query(SignalAlert)
                    .filter(SignalAlert.acknowledged.is_(False))
                    .order_by(SignalAlert.created_at.desc())
                    .limit(5)
                    .all()
                )
                discovery = compute_global_discovery(session, ingestion_running=sup["running"])
                return {
                    "ingestion_running": sup["running"],
                    "ambient_pinned": rt.ambient_pinned,
                    "active_workers": sup["active_workers"],
                    "active_bucket": active_basket.name if active_basket else None,
                    "active_channels_count": discovery["active_channels_count"],
                    "asr": sup["asr"],
                    "unacknowledged_alerts": [a.to_dict() for a in alerts],
                    "spotted_on_air": discovery["spotted_on_air"],
                }
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.tool(
        name="compare_broadcast_trends",
        description=(
            "Google-Trends-style multi-series comparison across 1-5 Watch IDs, Watch titles, or ad-hoc search terms. "
            "Returns synchronized time-series buckets (`index_0_100` & denominator-controlled `airtime_share_pct`), "
            "survey-style `net_stance_score` [-100..+100], outlet breakdown, and rising angles with first-mover lag."
        ),
        meta={"ui": {"resourceUri": "ui://subcarrier/trends-chart"}},
    )
    async def compare_broadcast_trends(
        queries: list[str],
        hours_back: int = 24,
        basket_id: Optional[str] = None,
        countries: Optional[list[str]] = None,
        languages: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        rt = get_runtime()
        q_vecs: dict[str, Optional[bytes]] = {}
        for q in (queries or [])[:5]:
            if q and not q.startswith("msn-"):
                q_vecs[q] = await rt.embedder.embed_one(q, is_query=True)

        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                return explore_and_compare_signals_sync(
                    session,
                    queries=queries,
                    hours_back=hours_back,
                    basket_id=basket_id,
                    countries=countries,
                    languages=languages,
                    query_vectors=q_vecs,
                )
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.tool(
        name="get_research_export_links",
        description=(
            "Return direct Apache Parquet, Tidy CSV, NDJSON, SSE stream URLs, DDI-lite codebook, "
            "and 1-line Python (`polars`/`pandas`/`duckdb`) & R (`arrow`/`tidyverse`) loader snippets."
        ),
    )
    async def get_research_export_links(
        queries: Optional[list[str]] = None,
        hours_back: int = 24,
    ) -> dict[str, Any]:
        rt = get_runtime()
        base_url = f"http://localhost:{rt.settings.api_port}"
        q_str = ",".join(queries) if queries else ""
        codebook = build_codebook_payload(base_url, sample_query=q_str)
        q_qs = f"&q={q_str}" if q_str else ""
        return {
            "panel_parquet_url": f"{base_url}/api/exports/panel?format=parquet&hours_back={hours_back}{q_qs}",
            "panel_csv_url": f"{base_url}/api/exports/panel?format=csv&hours_back={hours_back}{q_qs}",
            "utterances_parquet_url": f"{base_url}/api/exports/utterances?format=parquet&hours_back={hours_back}",
            "utterances_csv_url": f"{base_url}/api/exports/utterances?format=csv&hours_back={hours_back}",
            "utterances_ndjson_url": f"{base_url}/api/exports/utterances?format=ndjson&hours_back={hours_back}",
            "sse_stream_url": f"{base_url}/api/events/stream",
            "codebook": codebook,
        }

    @mcp.tool(
        name="list_watches",
        description="List all Watches (both ON and OFF) with 1-sentence takeaway, Net Stance Score, assigned Bucket, and hit counts.",
    )
    async def list_watches(status: str = "all") -> dict[str, Any]:
        rt = get_runtime()

        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                q = session.query(Mission).order_by(Mission.updated_at.desc())
                if status and status != "all":
                    q = q.filter(Mission.status == status)
                rows = q.limit(30).all()
                items = []
                for m in rows:
                    clusters = (
                        session.query(SignalCluster)
                        .filter(SignalCluster.mission_id == m.id)
                        .order_by(SignalCluster.velocity_score.desc())
                        .limit(4)
                        .all()
                    )
                    hits = (
                        session.query(SignalHit)
                        .filter(SignalHit.mission_id == m.id)
                        .order_by(SignalHit.created_at.desc())
                        .limit(5)
                        .all()
                    )
                    base = compute_mission_baseline_movement(session, m)
                    cov = compute_mission_coverage(session, m, ingestion_running=rt.supervisor.is_running)
                    surf = compute_watch_surface_summary(m, base, clusters, hits)
                    items.append(
                        {
                            "id": m.id,
                            "title": m.title,
                            "enabled": m.status == "active",
                            "status": m.status,
                            "bucket_id": cov["basket_id"],
                            "bucket_name": cov["basket_name"],
                            "regime_state": base["regime_state"],
                            "share_1h_pct": base["share_1h_pct"],
                            "fold_change": base["fold_change"],
                            "net_stance_score": surf["net_stance_score"],
                            "headline_takeaway": surf["headline_takeaway"],
                            "hit_count": m.hit_count,
                            "updated_at": m.updated_at.isoformat() if m.updated_at else None,
                        }
                    )
                return {"count": len(items), "watches": items}
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.tool(
        name="get_watch_dossier",
        description="Fetch complete dossier for a Watch (`mission_id`): 1-sentence takeaway, full Living Brief, 24h baseline math, story clusters, and verified quotes.",
    )
    async def get_watch_dossier(mission_id: str) -> dict[str, Any]:
        rt = get_runtime()

        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                m = session.get(Mission, mission_id)
                if not m:
                    return {"error": f"Watch '{mission_id}' not found"}
                clusters = (
                    session.query(SignalCluster)
                    .filter(SignalCluster.mission_id == mission_id)
                    .order_by(SignalCluster.velocity_score.desc(), SignalCluster.last_seen_at.desc())
                    .limit(12)
                    .all()
                )
                hits = (
                    session.query(SignalHit)
                    .filter(SignalHit.mission_id == mission_id)
                    .order_by(SignalHit.created_at.desc())
                    .limit(25)
                    .all()
                )
                base = compute_mission_baseline_movement(session, m)
                cov = compute_mission_coverage(session, m, ingestion_running=rt.supervisor.is_running)
                sug = compute_mission_suggestions(session, m, base, clusters, hits, cov)
                surf = compute_watch_surface_summary(m, base, clusters, hits)
                d = m.to_dict()
                d["baseline"] = base
                d["coverage"] = cov
                d["surface"] = surf
                d["suggestions"] = sug
                d["clusters"] = [c.to_dict() for c in clusters]
                d["recent_hits"] = [h.to_dict() for h in hits]
                return d
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.tool(
        name="create_watch",
        description="Compile and launch a persistent Watch Sub-Agent over live TV broadcasts, optionally bound to a specific Channel Bucket (`basket_id`).",
    )
    async def create_watch(
        objective_prompt: str,
        title: Optional[str] = None,
        basket_id: Optional[str] = None,
        countries: Optional[list[str]] = None,
        languages: Optional[list[str]] = None,
        categories: Optional[list[str]] = None,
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
        created = await rt.mission_engine.compile_and_create_mission(
            objective_prompt=objective_prompt,
            title=title,
            channel_scope=scope,
        )
        await rt.sync_streams_to_watches()
        return {"status": "created", "watch": created}

    @mcp.tool(
        name="toggle_watch",
        description="Independently toggle a Watch ON (`enabled=True`) or OFF (`enabled=False`) with automatic demand-driven stream reconciliation.",
    )
    async def toggle_watch(mission_id: str, enabled: bool) -> dict[str, Any]:
        rt = get_runtime()
        next_status = "active" if enabled else "paused"
        updated = await rt.mission_engine.update_mission_harness(mission_id, status=next_status)
        if updated is None:
            return {"error": f"Watch '{mission_id}' not found"}
        stream_state = await rt.sync_streams_to_watches()
        return {"status": next_status, "watch": updated, "streams": stream_state}

    @mcp.tool(
        name="bind_watch_bucket",
        description="Bind a specific Channel Bucket (`basket_id`, or `None` for global default) to an individual Watch (`mission_id`).",
    )
    async def bind_watch_bucket(mission_id: str, basket_id: Optional[str] = None) -> dict[str, Any]:
        rt = get_runtime()

        def _read_scope() -> Optional[dict[str, Any]]:
            s = get_session(get_engine())
            try:
                m = s.get(Mission, mission_id)
                return dict(m.channel_scope or {}) if m else None
            finally:
                s.close()

        cur_scope = await run_db(_read_scope)
        if cur_scope is None:
            return {"error": f"Watch '{mission_id}' not found"}
        if basket_id and basket_id.strip():
            cur_scope["basket_id"] = basket_id.strip()
        else:
            cur_scope.pop("basket_id", None)
        updated = await rt.mission_engine.update_mission_harness(mission_id, channel_scope=cur_scope)
        stream_state = await rt.sync_streams_to_watches()
        return {"status": "bound", "watch": updated, "streams": stream_state}

    @mcp.tool(
        name="control_watch",
        description="Pause, resume, archive, delete, or re-synthesize (`synthesize`) an existing Watch (`mission_id`).",
    )
    async def control_watch(mission_id: str, action: str, rescan_minutes: int = 60) -> dict[str, Any]:
        rt = get_runtime()
        act = action.strip().lower()
        if act == "synthesize":
            updated = await rt.mission_engine.synthesize_brief_now(mission_id, rescan_minutes=rescan_minutes)
            if updated is None:
                return {"error": f"Watch '{mission_id}' not found"}
            return {"status": "synthesized", "watch": updated}
        res = await rt.chief._execute_tool("control_mission", {"mission_id": mission_id, "action": act})
        await rt.sync_streams_to_watches()
        return res

    @mcp.tool(
        name="search_live_tv",
        description="Run hybrid semantic vector + proximity FTS5 BM25 search across captured live TV transcripts.",
    )
    async def search_live_tv(
        query: str,
        minutes_back: int = 240,
        country: Optional[str] = None,
        channel_id: Optional[str] = None,
        limit: int = 15,
    ) -> dict[str, Any]:
        rt = get_runtime()
        q_clean = query.strip()
        q_vec = await rt.embedder.embed_one(q_clean, is_query=True) if q_clean else None

        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                if q_clean:
                    items = hybrid_search_pulses(
                        session,
                        query_text=q_clean,
                        query_vec_blob=q_vec,
                        minutes_back=max(5, min(10080, minutes_back)),
                        country=country,
                        channel_id=channel_id,
                        limit=max(1, min(50, limit)),
                    )
                    return {"count": len(items), "results": items}
                rows = (
                    session.query(TranscriptPulse)
                    .order_by(TranscriptPulse.id.desc())
                    .limit(max(1, min(50, limit)))
                    .all()
                )
                return {"count": len(rows), "results": [r.to_dict() for r in rows]}
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.tool(
        name="manage_channel_baskets",
        description=(
            "List, create, or apply Channel Buckets, search the 6,300+ channel catalog, or start/stop live stream ingestion. "
            "Supported actions: 'list_active', 'list_baskets', 'apply_pack', 'create_basket', 'search_catalog', 'start_ingestion', 'stop_ingestion'."
        ),
    )
    async def manage_channel_baskets(
        action: str = "list_baskets",
        pack_id: Optional[str] = None,
        basket_name: Optional[str] = None,
        countries: Optional[list[str]] = None,
        languages: Optional[list[str]] = None,
        categories: Optional[list[str]] = None,
        search: Optional[str] = None,
    ) -> dict[str, Any]:
        rt = get_runtime()
        args: dict[str, Any] = {"action": action}
        if pack_id:
            args["pack_id"] = pack_id
        if basket_name:
            args["basket_name"] = basket_name
        if countries:
            args["countries"] = countries
        if languages:
            args["languages"] = languages
        if categories:
            args["categories"] = categories
        if search:
            args["search"] = search
        return await rt.chief._tool_manage_streams(args)

    @mcp.tool(
        name="ask_chief_analyst",
        description="Send a natural-language analytical question or multi-step broadcast directive to Subcarrier's Chief Analyst.",
    )
    async def ask_chief_analyst(question: str, session_id: str = "mcp") -> dict[str, Any]:
        rt = get_runtime()
        res = await rt.chief.chat(question, session_id=session_id)
        return {
            "reply": res.get("reply", ""),
            "tool_events": res.get("tool_events", []),
        }

    @mcp.resource("subcarrier://status")
    async def resource_status() -> dict[str, Any]:
        return await get_broadcast_pulse()

    @mcp.resource("subcarrier://watches")
    async def resource_watches() -> dict[str, Any]:
        return await list_watches(status="all")

    @mcp.resource("subcarrier://watches/{mission_id}/brief")
    async def resource_watch_brief(mission_id: str) -> str:
        rt = get_runtime()
        exported = await rt.mission_engine.export_dossier_markdown(mission_id)
        if exported is None:
            return f"# Watch `{mission_id}` not found"
        return exported[1]

    @mcp.resource("subcarrier://baskets")
    async def resource_baskets() -> dict[str, Any]:
        def _sync() -> dict[str, Any]:
            session = get_session(get_engine())
            try:
                return {"baskets": list_baskets(session)}
            finally:
                session.close()

        return await run_db(_sync)

    @mcp.resource("ui://subcarrier/trends-chart", mime_type="text/html")
    def resource_mcp_app_trends_chart() -> str:
        return MCP_APP_TRENDS_HTML

    @mcp.prompt(
        name="executive_airwaves_brief",
        description="Generate a concise executive briefing across all active Subcarrier Watches and recent broadcasts.",
    )
    def prompt_executive_brief() -> str:
        return (
            "Call `get_broadcast_pulse` and `list_watches`, then inspect `compare_broadcast_trends` for top Watches. "
            "Deliver a calm, high-signal executive brief stating: (1) what shifted vs. baseline, (2) Net Stance splits across networks, "
            "and (3) the sharpest verbatim on-air quotes."
        )

    @mcp.prompt(
        name="framing_divergence_audit",
        description="Compare how different TV networks and countries are framing a topic right now.",
    )
    def prompt_framing_audit(topic: str) -> str:
        return (
            f"Use `compare_broadcast_trends` and `search_live_tv` to examine coverage of '{topic}'. "
            "Contrast which outlet broke key claims first (`pickup_lag_min`), how Net Stance differs across networks, "
            "and note any coverage blind spots in the active Channel Bucket."
        )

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
    "resources": [
        "subcarrier://status",
        "subcarrier://watches",
        "subcarrier://watches/{mission_id}/brief",
        "subcarrier://baskets",
        "ui://subcarrier/trends-chart",
    ],
    "prompts": [
        "executive_airwaves_brief",
        "framing_divergence_audit",
    ],
}
