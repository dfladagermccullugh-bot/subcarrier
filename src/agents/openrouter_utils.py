from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from ..config import Settings

logger = logging.getLogger(__name__)


def strict_json_schema(name: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": name,
        "strict": True,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": list(properties.keys()),
            "additionalProperties": False,
        },
    }


def provider_routing_for_model(model: str, require_parameters: bool = False) -> Optional[dict[str, Any]]:
    m = model.lower().strip()
    prov: dict[str, Any] = {}
    if any(k in m for k in ("claude-haiku-5", "claude-sonnet-5", "claude-opus-5")):
        prov["only"] = ["anthropic", "google-vertex", "azure"]
    elif "gpt-6.1-sol" in m:
        prov["only"] = ["openai"]
    elif "gpt-6" in m:
        prov["only"] = ["openai", "azure"]
    if require_parameters:
        prov["require_parameters"] = True
    return prov or None


def model_accepts_temperature(model: str) -> bool:
    m = model.lower()
    return not any(k in m for k in ("claude-haiku-5", "claude-sonnet-5", "claude-opus-5", "gpt-6"))


def build_chat_payload(
    model: str,
    messages: list[dict[str, Any]],
    effort: str = "low",
    strict_schema: Optional[dict[str, Any]] = None,
    tools: Optional[list[dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
    temperature: Optional[float] = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if tools and "claude-" in model.lower():
        headers["x-anthropic-beta"] = "structured-outputs-2025-11-13"

    body: dict[str, Any] = {"model": model, "messages": messages, "reasoning": {"effort": effort}}
    if temperature is not None and model_accepts_temperature(model):
        body["temperature"] = temperature
    prov = provider_routing_for_model(model, require_parameters=bool(strict_schema))
    if prov:
        body["provider"] = prov
    if strict_schema is not None:
        body["response_format"] = {"type": "json_schema", "json_schema": strict_schema}
        body["plugins"] = [{"id": "response-healing"}]
    if tools is not None:
        body["tools"] = tools
        if tool_choice is not None:
            body["tool_choice"] = tool_choice
    return headers, body


async def jev_decide_candidate(
    mission_title: str,
    mission_objective: str,
    channel_label: str,
    prior_context: str,
    current_transcript: str,
    settings: Settings,
    client: httpx.AsyncClient,
    following_context: str = "",
) -> Optional[dict[str, Any]]:
    if not settings.openrouter_api_key or not settings.enable_jev_gate:
        return None
    decisions_url = settings.openrouter_base_url.replace("/api/v1", "").rstrip("/") + "/api/alpha/decisions"
    try:
        resp = await client.post(
            decisions_url,
            headers={"Authorization": f"Bearer {settings.openrouter_api_key}", "Content-Type": "application/json"},
            json={
                "model": settings.decision_model,
                "state": {
                    "mission_title": mission_title,
                    "mission_objective": mission_objective,
                    "channel": channel_label,
                    "wider_preceding_context": prior_context,
                    "focus_clip": current_transcript,
                    "following_completion": following_context,
                },
                "questions": {
                    "relevant": {
                        "type": "noul",
                        "instructions": "Does `focus_clip` genuinely discuss the topic, policy, entity, or theme in `mission_objective`?",
                        "criteria": {
                            "true": "Substantive mention, reporting, reaction, or commentary matching the mission intent.",
                            "false": "Unrelated chatter, homonym overlap, commercials, sports, or topic only in prior context.",
                        },
                    },
                    "severity": {
                        "type": "choice",
                        "instructions": "How urgent or significant is this mention?",
                        "criteria": {"low": "Minor mention.", "medium": "Standard reporting.", "high": "Major development.", "critical": "Breaking alert or shock."},
                    },
                    "sentiment": {
                        "type": "choice",
                        "instructions": "Emotional tone toward the subject?",
                        "criteria": {"positive": "Favorable.", "negative": "Critical/hostile.", "neutral": "Objective.", "mixed": "Competing views.", "alarmed": "Urgent/crisis."},
                    },
                    "stance": {
                        "type": "choice",
                        "instructions": "Editorial stance expressed?",
                        "criteria": {"supportive": "Defends/advocates.", "critical": "Criticizes.", "skeptical": "Questions.", "neutral_reporting": "Factual read."},
                    },
                },
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        ans = resp.json().get("answers") or {}
        return {
            "relevance_prob": round(float((ans.get("relevant") or {}).get("noul", 0.0)), 4),
            "severity": (ans.get("severity") or {}).get("choice", "medium"),
            "sentiment": (ans.get("sentiment") or {}).get("choice", "neutral"),
            "stance": (ans.get("stance") or {}).get("choice", "neutral_reporting"),
        }
    except Exception as exc:
        logger.debug("Jev decision gate fallback: %s", exc)
        return None
