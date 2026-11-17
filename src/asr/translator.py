from __future__ import annotations

import logging
from typing import Optional

import httpx

from ..agents.openrouter_utils import build_chat_payload
from ..config import Settings

logger = logging.getLogger(__name__)


async def translate_to_english(
    text_src: str,
    lang_src: str,
    channel_name: str,
    prior_context: list[str],
    settings: Settings,
    client: Optional[httpx.AsyncClient] = None,
) -> str:
    """
    Cascaded rolling-window translation (native ASR -> low-effort Flash LLM -> English)
    preserving geopolitical/proper-noun fidelity across non-English streams.
    """
    if not text_src.strip():
        return ""
    if lang_src.lower().startswith("en"):
        return text_src.strip()
    if not settings.openrouter_api_key:
        return text_src.strip()

    owns_client = client is None
    http = client or httpx.AsyncClient(timeout=20.0)
    try:
        ctx_block = "\n".join(prior_context[-2:]) if prior_context else "(none)"
        extra_headers, body = build_chat_payload(
            model=settings.translation_model,
            effort="low",
            temperature=0.1,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a precision broadcast OSINT translator. Translate the current live broadcast "
                        "transcript chunk faithfully into English. Preserve names, titles, legislation numbers, "
                        "locations, and tone. Output ONLY the English translation with no commentary."
                    ),
                },
                {
                    "role": "user",
                    "content": (
                        f"Channel: {channel_name} (source language: {lang_src})\n"
                        f"Prior 2 chunks for continuity (do NOT re-translate):\n{ctx_block}\n\n"
                        f"Current chunk to translate:\n{text_src}"
                    ),
                },
            ],
        )
        resp = await http.post(
            f"{settings.openrouter_base_url.rstrip('/')}/chat/completions",
            headers={
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                **extra_headers,
            },
            json=body,
        )
        resp.raise_for_status()
        translated = resp.json()["choices"][0]["message"]["content"].strip()
        return translated or text_src.strip()
    except Exception as exc:
        logger.warning("Translation cascade fallback to source text (%s): %s", lang_src, exc)
        return text_src.strip()
    finally:
        if owns_client:
            await http.aclose()
