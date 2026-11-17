from .catalog import add_custom_channel, seed_catalog_if_empty
from .models import (
    Base,
    Channel,
    ChatMessage,
    Mission,
    PrefilterAudit,
    SignalCluster,
    SignalHit,
    TranscriptPulse,
    get_engine,
    get_session,
)
from .search import (
    build_fts5_or_query,
    cosine_similarity_max,
    fts5_pulse_matches_terms,
    hybrid_search_pulses,
    local_hash_embedding,
    pack_vectors,
    unpack_vectors,
)

__all__ = [
    "Base",
    "Channel",
    "ChatMessage",
    "Mission",
    "PrefilterAudit",
    "SignalCluster",
    "SignalHit",
    "TranscriptPulse",
    "add_custom_channel",
    "build_fts5_or_query",
    "cosine_similarity_max",
    "fts5_pulse_matches_terms",
    "get_engine",
    "get_session",
    "hybrid_search_pulses",
    "local_hash_embedding",
    "pack_vectors",
    "seed_catalog_if_empty",
    "unpack_vectors",
]
