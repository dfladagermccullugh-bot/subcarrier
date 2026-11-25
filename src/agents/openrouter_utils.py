from __future__ import annotations

import logging
from typing import Any, Optional

import httpx

from ..config import Settings

logger = logging.getLogger(__name__)


def provider_routing_for_model(model: str, require_parameters: bool = False) -> Optional[dict[str, Any]]:
    """
    Applies verified Nov 2026 OpenRouter provider pinning rules:
    - Anthropic Haiku 5.5 / Sonnet 5.5: exclude AWS Bedrock endpoints lacking `structured_outputs`
    - OpenAI GPT-6.1 Sol / GPT-6 Luna: pin to OpenAI / Azure (exclude Bedrock schema gap)
    """
    m = model.lower().strip()
    prov: dict[str, Any] = {}
    if "claude-haiku-5" in m or "claude-sonnet-5" in m or "claude-opus-5" in m:
        prov["only"] = ["anthropic", "google-vertex", "azure"]
    elif "gpt-6.1-sol" in m:
        prov["only"] = ["openai"]
    elif "gpt-6" in m:
        prov["only"] = ["openai", "azure"]

    if require_parameters:
        prov["require_parameters"] = True

    return prov if prov else None


def model_accepts_temperature(model: str) -> bool:
    """Claude Haiku 5.5 and several reasoning models reject `temperature` on OpenRouter."""
    m = model.lower()
    if "claude-haiku-5" in m or "claude-sonnet-5" in m or "claude-opus-5" in m or "gpt-6" in m:
        return False
    return True


def build_chat_payload(
    model: str,
    messages: list[dict[str, Any]],
    effort: str = "low",
    strict_schema: Optional[dict[str, Any]] = None,
    tools: Optional[list[dict[str, Any]]] = None,
    tool_choice: Optional[Any] = None,
    temperature: Optional[float] = None,
) -> tuple[dict[str, str], dict[str, Any]]:
    """
    Builds headers + JSON body for OpenRouter `/chat/completions` with explicit `reasoning.effort`
    caps, provider pinning, Response Healing, and Anthropic strict-tool beta header.
    """
    headers: dict[str, str] = {"Content-Type": "application/json"}
    if tools and "claude-" in model.lower():
        headers["x-anthropic-beta"] = "structured-outputs-2025-11-13"

    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "reasoning": {"effort": effort},
    }

    if temperature is not None and model_accepts_temperature(model):
        body["temperature"] = temperature

    prov = provider_routing_for_model(model, require_parameters=bool(strict_schema))
    if prov:
        body["provider"] = prov

    if strict_schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": strict_schema,
        }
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
    """
    Gate 1.5 Decision Model (`typesafe/jev-1.13` via OpenRouter `/api/alpha/decisions`):
    ~$0.025 per 1,000 checks, ~1.2s median latency, returns calibrated `noul` probability +
    fixed-enum choices with zero JSON syntax failure modes.
    """
    if not settings.openrouter_api_key or not settings.enable_jev_gate:
        return None

    decisions_url = settings.openrouter_base_url.replace("/api/v1", "").rstrip("/") + "/api/alpha/decisions"
    try:
        resp = await client.post(
            decisions_url,
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            },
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
                        "instructions": (
                            "Situate `focus_clip` within `wider_preceding_context` (~60s prior segment) and "
                            "`following_completion` (sentence continuation). Does `focus_clip` genuinely discuss "
                            "the topic, policy, entity, or theme in `mission_objective`?"
                        ),
                        "criteria": {
                            "true": "Substantive mention, reporting, reaction, or commentary in `focus_clip` matching the mission intent in context.",
                            "false": "Unrelated broadcast chatter, coincidental homonym/word overlap, commercials, sports, or topic only mentioned long ago in prior context.",
                        },
                    },
                    "severity": {
                        "type": "choice",
                        "instructions": "How urgent or significant is this broadcast mention for the mission?",
                        "criteria": {
                            "low": "Passing reference or minor background mention.",
                            "medium": "Standard news reporting or panel discussion.",
                            "high": "Major development, strong policy reaction, or notable framing shift.",
                            "critical": "Breaking alert, crisis, major vote, or urgent market/geopolitical shock.",
                        },
                    },
                    "sentiment": {
                        "type": "choice",
                        "instructions": "What is the emotional tone of the segment toward the subject?",
                        "criteria": {
                            "positive": "Optimistic, favorable, or constructive tone.",
                            "negative": "Critical, unfavorable, or hostile tone.",
                            "neutral": "Matter-of-fact objective reporting.",
                            "mixed": "Debate with competing viewpoints in the same clip.",
                            "alarmed": "Urgent, fearful, or crisis-laden tone.",
                        },
                    },
                    "stance": {
                        "type": "choice",
                        "instructions": "What editorial stance is expressed?",
                        "criteria": {
                            "supportive": "Defends or advocates for the subject/policy.",
                            "critical": "Pushes back against or criticizes the subject/policy.",
                            "skeptical": "Questions feasibility, motives, or consequences.",
                            "neutral_reporting": "Straight factual anchor read without taking sides.",
                        },
                    },
                },
            },
            timeout=15.0,
        )
        resp.raise_for_status()
        answers = resp.json().get("answers") or {}
        rel_noul = float((answers.get("relevant") or {}).get("noul", 0.0))
        return {
            "relevance_prob": round(rel_noul, 4),
            "severity": (answers.get("severity") or {}).get("choice", "medium"),
            "sentiment": (answers.get("sentiment") or {}).get("choice", "neutral"),
            "stance": (answers.get("stance") or {}).get("choice", "neutral_reporting"),
        }
    except Exception as exc:
        logger.debug("Jev decision gate fallback to direct Gate 2 schema triage: %s", exc)
        return None
