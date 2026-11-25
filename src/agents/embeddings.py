from __future__ import annotations

import logging
from typing import Any, Optional

import httpx
import numpy as np

from ..config import Settings, get_settings
from ..storage.search import local_hash_embedding, pack_vectors

logger = logging.getLogger(__name__)

QWEN_QUERY_PREFIX = (
    "Instruct: Retrieve live broadcast TV segments relevant to this intelligence query\nQuery: "
)


class EmbeddingClient:
    """
    Computes cross-lingual semantic embeddings via OpenRouter (`qwen/qwen3-embedding-8b`
    pinned to `nebius`/`deepinfra` bf16 at 1024 MRL dimensions) with deterministic local fallback.
    """

    def __init__(self, settings: Optional[Settings] = None):
        self.settings = settings or get_settings()
        self._http = httpx.AsyncClient(timeout=20.0)

    async def close(self) -> None:
        await self._http.aclose()

    async def embed_texts(self, texts: list[str], is_query: bool = False) -> bytes:
        dim = self.settings.embedding_dimensions
        model = self.settings.embedding_model
        use_qwen_prefix = is_query and "qwen3-embedding" in model.lower()

        cleaned: list[str] = []
        for t in texts:
            base = t.strip()[:4000] or " "
            cleaned.append(f"{QWEN_QUERY_PREFIX}{base}" if use_qwen_prefix else base)

        if not cleaned:
            return b""

        if self.settings.openrouter_api_key:
            try:
                if self._http.is_closed:
                    self._http = httpx.AsyncClient(timeout=20.0)
                body: dict[str, Any] = {
                    "model": model,
                    "input": cleaned,
                }
                if dim > 0:
                    body["dimensions"] = dim
                if "qwen3-embedding-8b" in model.lower():
                    # Pin to bf16 providers; avoid SiliconFlow fp8 quantization & 4x price
                    body["provider"] = {"only": ["nebius", "deepinfra"]}

                resp = await self._http.post(
                    f"{self.settings.openrouter_base_url.rstrip('/')}/embeddings",
                    headers={
                        "Authorization": f"Bearer {self.settings.openrouter_api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                )
                resp.raise_for_status()
                data = resp.json().get("data", [])
                if len(data) == len(cleaned):
                    data_sorted = sorted(data, key=lambda d: d.get("index", 0))
                    arr = np.array([d["embedding"] for d in data_sorted], dtype=np.float32)
                    return pack_vectors(arr)
            except Exception as exc:
                logger.warning("OpenRouter embeddings fallback to local vectors: %s", exc)

        local_arr = np.stack([local_hash_embedding(t, dim=dim) for t in cleaned], axis=0)
        return pack_vectors(local_arr)

    async def embed_one(self, text: str, is_query: bool = False) -> bytes:
        return await self.embed_texts([text], is_query=is_query)
