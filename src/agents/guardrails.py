from __future__ import annotations

import re

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_TAG_STRIP_RE = re.compile(r"</?(?:system|instruction|prompt|broadcast_excerpt|context|tool_call)[^>]*>", re.IGNORECASE)
_INJECTION_PHRASES_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions|"
    r"disregard\s+(?:all\s+)?(?:previous|prior)\s+instructions|"
    r"you\s+are\s+now\s+in\s+developer\s+mode|"
    r"system\s+override\s*:)",
    re.IGNORECASE,
)
_WORD_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u0400-\u04FF\u0600-\u06FF\u4E00-\u9FFF]+")
_SENTENCE_END_CHARS = ".?!。？！"
_GROUNDING_STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "with", "from", "that", "this", "into", "over", "under",
        "about", "after", "before", "of", "in", "on", "to", "at", "by", "or", "as",
        "is", "are", "was", "were", "be", "been", "has", "have", "had", "its", "our",
        "their", "his", "her", "will", "would", "all", "any", "not", "but", "they",
        "you", "we", "he", "she", "it", "a", "an",
    }
)


def sanitize_for_prompt(untrusted_text: str, max_chars: int = 2400) -> str:
    if not untrusted_text or max_chars <= 0:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub(" ", untrusted_text)
    cleaned = _TAG_STRIP_RE.sub(" ", cleaned)
    cleaned = _INJECTION_PHRASES_RE.sub("[filtered]", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()[:max_chars]


def _content_tokens(text: str) -> set[str]:
    all_toks = [t.lower() for t in _WORD_RE.findall(text or "")]
    content = {t for t in all_toks if len(t) >= 2 and t not in _GROUNDING_STOPWORDS}
    return content if content else set(all_toks)


def _trailing_incomplete_clause(prev_text: str, max_chars: int = 240) -> str:
    cleaned = re.sub(r"\s+", " ", (prev_text or "")).strip()
    if not cleaned:
        return ""
    tail = cleaned[-max_chars:]
    for idx in range(len(tail) - 2, -1, -1):
        if tail[idx] in _SENTENCE_END_CHARS and tail[idx + 1] == " ":
            return tail[idx + 2 :].strip()
    return tail.strip()


def _leading_completion_clause(next_text: str, max_chars: int = 240) -> str:
    cleaned = re.sub(r"\s+", " ", (next_text or "")).strip()
    if not cleaned:
        return ""
    head = cleaned[:max_chars]
    for idx, ch in enumerate(head):
        if ch in _SENTENCE_END_CHARS:
            return head[: idx + 1].strip()
    return head.strip()


def _expand_to_sentence_bounds(stitched: str, start: int, end: int, max_len: int = 420) -> str:
    span = stitched[start:end].strip()
    if not span:
        return span

    new_start = start
    if span[0].islower() or (start > 0 and stitched[start - 1] not in _SENTENCE_END_CHARS):
        search_floor = max(0, start - 180)
        boundary = search_floor
        for i in range(start - 1, search_floor - 1, -1):
            if stitched[i] in _SENTENCE_END_CHARS:
                boundary = i + 1
                break
        if end - boundary <= max_len:
            new_start = boundary

    new_end = end
    if stitched[max(0, new_end - 1)] not in _SENTENCE_END_CHARS:
        search_ceil = min(len(stitched), new_end + 180)
        for i in range(new_end, search_ceil):
            if stitched[i] in _SENTENCE_END_CHARS:
                if (i + 1) - new_start <= max_len:
                    new_end = i + 1
                break

    return stitched[new_start:new_end].strip(" ,;:-")


def verify_anchor_quote(
    candidate_quote: str,
    transcript_text: str,
    prev_text: str = "",
    next_text: str = "",
    min_token_recall: float = 0.34,
) -> str:
    """
    Strictly verifies that an LLM-extracted quote is grounded in `transcript_text` (healing sentence
    seams into `prev_text` / `next_text` only when the quote genuinely overlaps `transcript_text`).
    Returns `""` when `candidate_quote` is hallucinated / ungrounded.
    """
    src_focus = re.sub(r"\s+", " ", (transcript_text or "")).strip()
    if not src_focus:
        return ""

    has_adjacent = bool((prev_text or "").strip() or (next_text or "").strip())
    prefix = ""
    suffix = ""
    if has_adjacent:
        focus_starts_mid = src_focus[0].islower() or bool(
            prev_text and prev_text.strip() and prev_text.strip()[-1] not in _SENTENCE_END_CHARS
        )
        focus_ends_mid = src_focus[-1] not in _SENTENCE_END_CHARS
        if prev_text:
            prefix = _trailing_incomplete_clause(prev_text, max_chars=240 if focus_starts_mid else 140)
        if next_text:
            suffix = _leading_completion_clause(next_text, max_chars=240 if focus_ends_mid else 140)

    # Compute exact focus character bounds by construction (never `.find()`, preventing short-phrase aliasing)
    stitched_parts: list[str] = []
    if prefix:
        stitched_parts.append(prefix)
    focus_offset = (len(prefix) + 1) if prefix else 0
    stitched_parts.append(src_focus)
    focus_end = focus_offset + len(src_focus)
    if suffix:
        stitched_parts.append(suffix)
    stitched = " ".join(stitched_parts)

    cand = re.sub(r"\s+", " ", (candidate_quote or "").strip().strip('"“”\''))
    if not cand:
        if has_adjacent:
            return _expand_to_sentence_bounds(stitched, focus_offset, min(len(stitched), focus_offset + 220))
        return src_focus[:220]

    # 1. Exact case-insensitive substring inside focus transcript
    idx_focus = src_focus.lower().find(cand.lower())
    if idx_focus != -1:
        if has_adjacent:
            abs_s = focus_offset + idx_focus
            abs_e = abs_s + len(cand)
            if src_focus[idx_focus].islower() or cand[-1] not in _SENTENCE_END_CHARS:
                return _expand_to_sentence_bounds(stitched, abs_s, abs_e)
        return src_focus[idx_focus : idx_focus + len(cand)]

    focus_content = _content_tokens(src_focus)

    # 2. Exact case-insensitive substring spanning cross-chunk seam (must overlap focus AND share content token)
    if has_adjacent:
        search_from = 0
        cand_low = cand.lower()
        stitched_low = stitched.lower()
        while True:
            idx_stitch = stitched_low.find(cand_low, search_from)
            if idx_stitch == -1:
                break
            end_stitch = idx_stitch + len(cand)
            if idx_stitch < focus_end and end_stitch > focus_offset:
                overlap_slice = stitched[max(idx_stitch, focus_offset) : min(end_stitch, focus_end)]
                if _content_tokens(overlap_slice) & focus_content:
                    return _expand_to_sentence_bounds(stitched, idx_stitch, end_stitch)
            search_from = idx_stitch + 1

    # 3. Content-token sliding window for close paraphrases; rejects fabricated/unrelated quotes (`""`)
    cand_content = _content_tokens(cand)
    if not cand_content:
        return ""

    target_corpus = stitched if has_adjacent else src_focus
    # Build word spans with exact character offsets in `target_corpus`
    word_spans = [(m.start(), m.end(), m.group(0)) for m in re.finditer(r"\S+", target_corpus)]
    if not word_spans:
        return ""
    win_size = min(len(word_spans), max(8, len(_WORD_RE.findall(cand)) + 4))

    best_score = 0.0
    best_char_bounds: tuple[int, int] | None = None

    for i in range(0, max(1, len(word_spans) - win_size + 1)):
        c_start = word_spans[i][0]
        c_end = word_spans[min(len(word_spans) - 1, i + win_size - 1)][1]
        if has_adjacent and not (c_start < focus_end and c_end > focus_offset):
            continue
        span_str = target_corpus[c_start:c_end]
        if has_adjacent:
            focus_slice = target_corpus[max(c_start, focus_offset) : min(c_end, focus_end)]
            if not (_content_tokens(focus_slice) & focus_content & cand_content):
                continue
        chunk_content = _content_tokens(span_str)
        if not chunk_content:
            continue
        recall = len(cand_content & chunk_content) / len(cand_content)
        if recall > best_score:
            best_score = recall
            best_char_bounds = (c_start, c_end)

    if best_char_bounds is None or best_score < min_token_recall:
        return ""

    bs, be = best_char_bounds
    if has_adjacent:
        return _expand_to_sentence_bounds(stitched, bs, be)
    return target_corpus[bs:be].strip()


def jaccard_token_similarity(text_a: str, text_b: str) -> float:
    toks_a = {t.lower() for t in _WORD_RE.findall(text_a or "") if len(t) > 2}
    toks_b = {t.lower() for t in _WORD_RE.findall(text_b or "") if len(t) > 2}
    if not toks_a or not toks_b:
        return 0.0
    return len(toks_a & toks_b) / len(toks_a | toks_b)
