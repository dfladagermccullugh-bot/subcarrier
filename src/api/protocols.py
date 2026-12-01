from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from typing import TYPE_CHECKING, Any, AsyncIterator, Optional
import uuid

from ..analytics.compare import explore_and_compare_signals_sync
from ..storage.models import SignalAlert, SignalHit, get_engine, get_session, run_db

if TYPE_CHECKING:
    from .routes import AppRuntime

# Bounded in-memory A2A task store for JSON-RPC `tasks/get` lookups
_A2A_TASKS: dict[str, dict[str, Any]] = {}
_MAX_A2A_TASKS = 200


def build_a2a_agent_card(base_url: str) -> dict[str, Any]:
    """
    Standard Agent-to-Agent (A2A v1.0, Nov 2026 GA) discovery card served at
    `/.well-known/agent.json` and `/.well-known/agent-card.json`.
    """
    root = base_url.rstrip("/")
    return {
        "protocolVersion": "1.0",
        "name": "Subcarrier Broadcast Intelligence Agent",
        "description": (
            "Real-time global television intelligence, cross-lingual transcript search, "
            "standing-query Watch sub-agents, Google-Trends-style signal comparison, "
            "and econometric Parquet/CSV dataset exports."
        ),
        "url": f"{root}/a2a",
        "version": "2.1.0",
        "provider": {
            "organization": "Subcarrier",
            "url": root,
        },
        "capabilities": {
            "streaming": True,
            "pushNotifications": True,
            "stateTransitionHistory": True,
        },
        "defaultInputModes": ["text/plain", "application/json"],
        "defaultOutputModes": [
            "text/markdown",
            "application/json",
            "application/vnd.apache.parquet",
            "text/csv",
        ],
        "endpoints": {
            "a2a_jsonrpc": f"{root}/a2a",
            "mcp_streamable_http": f"{root}/mcp/",
            "sse_events": f"{root}/api/events/stream",
            "panel_export_parquet": f"{root}/api/exports/panel?format=parquet",
            "utterances_export_parquet": f"{root}/api/exports/utterances?format=parquet",
            "codebook": f"{root}/api/exports/codebook",
        },
        "skills": [
            {
                "id": "explore_broadcast_trends",
                "name": "Explore & Compare Broadcast Trends",
                "description": (
                    "Compare 1-5 Watches or search terms over live TV with denominator-controlled "
                    "airtime share %, 0-100 relative index, survey-style Net Stance Score, and outlet breakdown."
                ),
                "tags": ["trends", "econometrics", "sentiment", "television"],
                "examples": [
                    "Compare tariffs and semiconductors across US and international TV over the past 24 hours",
                ],
            },
            {
                "id": "manage_watches",
                "name": "Spawn & Toggle Broadcast Watches",
                "description": "Create, toggle ON/OFF, or bind custom Channel Buckets to persistent Watch sub-agents.",
                "tags": ["monitoring", "osint", "watches"],
                "examples": [
                    "Start a Watch tracking state housing zoning reform bills on US civic channels",
                ],
            },
            {
                "id": "ask_chief_analyst",
                "name": "Broadcast Synthesis & Verbatim Grounding",
                "description": "Answer analytical questions grounded strictly in verified on-air quotes.",
                "tags": ["analysis", "quotes", "framing"],
                "examples": [
                    "How do Al Arabiya and CBS differ in framing the latest tariff proposal?",
                ],
            },
        ],
    }


def _extract_a2a_user_text(params: dict[str, Any]) -> str:
    msg = params.get("message") or {}
    if isinstance(msg, str):
        return msg.strip()
    parts = msg.get("parts") or []
    texts: list[str] = []
    for p in parts:
        if isinstance(p, dict):
            if "text" in p and p["text"]:
                texts.append(str(p["text"]))
            elif p.get("type") == "text" and p.get("content"):
                texts.append(str(p["content"]))
    if texts:
        return "\n".join(texts).strip()
    if params.get("prompt"):
        return str(params["prompt"]).strip()
    return ""


async def handle_a2a_jsonrpc(
    payload: dict[str, Any],
    runtime: "AppRuntime",
) -> dict[str, Any]:
    """
    Handles A2A JSON-RPC 2.0 requests (`message/send`, `tasks/send`, `tasks/get`, `agent/card`).
    """
    req_id = payload.get("id")
    method = str(payload.get("method") or "").strip()
    params = payload.get("params") or {}

    if method in {"agent/card", "agent/authenticatedExtendedCard"}:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": build_a2a_agent_card(f"http://localhost:{runtime.settings.api_port}"),
        }

    if method == "tasks/get":
        task_id = str(params.get("id") or "")
        task = _A2A_TASKS.get(task_id)
        if not task:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32001, "message": f"Task '{task_id}' not found"},
            }
        return {"jsonrpc": "2.0", "id": req_id, "result": task}

    if method in {"message/send", "tasks/send"}:
        task_id = str(params.get("id") or f"task-{uuid.uuid4().hex[:10]}")
        # Support structured trend comparison if `queries` is passed directly in metadata/data
        data_spec = params.get("data") or (params.get("metadata") or {}).get("explore")
        now_iso = datetime.now(timezone.utc).isoformat()

        if isinstance(data_spec, dict) and data_spec.get("queries"):
            queries = [str(x) for x in data_spec["queries"]]
            hours = int(data_spec.get("hours_back") or 24)

            def _cmp_sync() -> dict[str, Any]:
                s = get_session(get_engine())
                try:
                    return explore_and_compare_signals_sync(s, queries, hours_back=hours)
                finally:
                    s.close()

            cmp_data = await run_db(_cmp_sync)
            task_obj = {
                "id": task_id,
                "kind": "task",
                "status": {"state": "completed", "timestamp": now_iso},
                "artifacts": [
                    {
                        "artifactId": f"art-{uuid.uuid4().hex[:8]}",
                        "name": "broadcast_trends_comparison",
                        "parts": [{"kind": "data", "data": cmp_data}],
                    }
                ],
            }
        else:
            user_text = _extract_a2a_user_text(params)
            if not user_text:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32602, "message": "Missing message text or data.queries"},
                }
            res = await runtime.chief.chat(user_text, session_id=f"a2a-{task_id}")
            task_obj = {
                "id": task_id,
                "kind": "task",
                "status": {"state": "completed", "timestamp": now_iso},
                "artifacts": [
                    {
                        "artifactId": f"art-{uuid.uuid4().hex[:8]}",
                        "name": "analyst_response",
                        "parts": [
                            {"kind": "text", "text": res.get("reply", "")},
                            {"kind": "data", "data": {"tool_events": res.get("tool_events", [])}},
                        ],
                    }
                ],
            }

        if len(_A2A_TASKS) >= _MAX_A2A_TASKS:
            oldest_key = next(iter(_A2A_TASKS))
            _A2A_TASKS.pop(oldest_key, None)
        _A2A_TASKS[task_id] = task_obj
        return {"jsonrpc": "2.0", "id": req_id, "result": task_obj}

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Unsupported A2A method '{method}'"},
    }


def _sse_frame(event: str, data: Any, event_id: Optional[str] = None) -> str:
    lines: list[str] = []
    if event_id:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event}")
    lines.append(f"data: {json.dumps(data, ensure_ascii=False)}")
    lines.append("")
    lines.append("")
    return "\n".join(lines)


async def stream_resumable_sse(
    runtime: "AppRuntime",
    watch_id: Optional[str] = None,
    last_event_id: Optional[str] = None,
    once_for_test: bool = False,
) -> AsyncIterator[str]:
    """
    Modern resumable Server-Sent Events (`text/event-stream`) feed replacing legacy RSS.
    Supports `Last-Event-ID: hit-<N>` cursor replay followed by live bus push.
    """
    last_hit_num = 0
    if last_event_id and last_event_id.startswith("hit-"):
        try:
            last_hit_num = int(last_event_id.split("-", 1)[1])
        except ValueError:
            last_hit_num = 0

    def _load_backlog_sync() -> list[dict[str, Any]]:
        session = get_session(get_engine())
        try:
            q = session.query(SignalHit)
            if watch_id:
                q = q.filter(SignalHit.mission_id == watch_id)
            if last_hit_num > 0:
                q = q.filter(SignalHit.id > last_hit_num).order_by(SignalHit.id.asc()).limit(100)
                return [r.to_dict() for r in q.all()]
            rows = q.order_by(SignalHit.id.desc()).limit(10).all()
            return [r.to_dict() for r in reversed(rows)]
        finally:
            session.close()

    backlog = await run_db(_load_backlog_sync)
    yield _sse_frame(
        "ready",
        {
            "protocol": "subcarrier.sse.v1",
            "watch_filter": watch_id,
            "replayed_count": len(backlog),
            "ts": datetime.now(timezone.utc).isoformat(),
        },
    )

    for hit in backlog:
        yield _sse_frame("signal_hit", hit, event_id=f"hit-{hit['id']}")

    if once_for_test:
        return

    q = runtime.bus.subscribe_queue()
    try:
        while True:
            try:
                envelope = await asyncio.wait_for(q.get(), timeout=15.0)
                ev_type = str(envelope.get("type") or "message")
                ev_data = envelope.get("data")
                if ev_type not in {"signal_hit", "signal_alert", "baseline_movement", "cluster_update"}:
                    continue
                if watch_id and isinstance(ev_data, dict):
                    m_id = ev_data.get("mission_id")
                    if m_id and m_id != watch_id:
                        continue
                ev_id = (
                    f"hit-{ev_data['id']}"
                    if ev_type == "signal_hit" and isinstance(ev_data, dict) and "id" in ev_data
                    else None
                )
                yield _sse_frame(ev_type, ev_data, event_id=ev_id)
            except asyncio.TimeoutError:
                yield f": heartbeat {datetime.now(timezone.utc).isoformat()}\n\n"
    finally:
        runtime.bus.unsubscribe_queue(q)
