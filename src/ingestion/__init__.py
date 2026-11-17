from .supervisor import StreamSupervisor, build_ffmpeg_cmd
from .vad_chunker import (
    SpeechChunk,
    StreamVADChunker,
    compute_speech_metrics,
    dedupe_boundary_overlap,
    is_hallucinated_or_junk,
    pcm_to_wav_bytes,
    save_proof_clip,
)

__all__ = [
    "SpeechChunk",
    "StreamSupervisor",
    "StreamVADChunker",
    "build_ffmpeg_cmd",
    "compute_speech_metrics",
    "dedupe_boundary_overlap",
    "is_hallucinated_or_junk",
    "pcm_to_wav_bytes",
    "save_proof_clip",
]
