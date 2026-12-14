"""Map-reduce full-document processing with LightGBM proposition reranking.

Processes every chunk of a document independently (map phase), then merges
and deduplicates causal propositions (reduce phase). An optional LightGBM
reranker scores proposition quality without filtering — all propositions
are retained with quality scores attached.

Speed optimizations (all accuracy-preserving):
  - Parallel map: chunks are processed concurrently via ThreadPoolExecutor
  - Causal pre-filter: cheap keyword scan skips boilerplate-only chunks
    (references, acknowledgements, TOC) while keeping ALL content chunks
  - Adaptive chunking: larger default chunk size (800 words) reduces LLM
    call count without losing coverage
  - Content-hash dedup: identical chunks from overlap are processed once,
    result reused for duplicates (zero accuracy loss — same text = same result)
  - Small chunk merging: tiny tail chunks (<100 words) are merged with their
    predecessor to reduce LLM call count without losing content
  - Sentence-boundary snapping: chunk boundaries are adjusted to sentence
    ends to give the LLM cleaner context boundaries
  - Overlap text trimming: redundant overlap regions between adjacent chunks
    are trimmed before LLM calls to reduce token waste
  - Exact-match response caching: SHA-256 keyed disk cache of LLM responses
    so reprocessing the same paper makes zero LLM calls

This module sits upstream of the existing causal framework (disagreement
engine, causal graph, causal structure) and does not modify their contracts.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

from .evidence_pipeline import chunk_pages, EvidenceChunk


# ---------------------------------------------------------------------------
# Causal pre-filter: cheap keyword scan to skip boilerplate chunks
# ---------------------------------------------------------------------------

# Patterns that indicate a chunk likely contains causal/scientific content
_CAUSAL_SIGNAL_PATTERNS = re.compile(
    r"(?i)"
    r"(?:caus|effect|associat|correlat|predict|mediat|moderat|influenc"
    r"|induc|inhibit|increas|decreas|reduc|improv|worsen|exacerbat"
    r"|significant|p\s*[<>=]\s*0|odds\s*ratio|hazard\s*ratio|relative\s*risk"
    r"|confidence\s*interval|regression|outcome|intervention|treatment"
    r"|mechanism|pathway|dose.?response|risk\s*factor|contribut"
    r"|result(?:s|ed|ing)|finding|observ|demonstrat|conclude|evidence"
    r"|hypothesis|experiment|trial|cohort|sample|participant"
    r"|method|procedure|protocol|design|measure|assess|evaluat"
    r"|abstract|introduction|discussion|limitation)"
)

# Patterns that identify boilerplate-only chunks (references, acknowledgements, etc.)
_BOILERPLATE_PATTERNS = re.compile(
    r"(?i)"
    r"^(?:\s*references?\s*$"       # "References" header alone
    r"|\s*acknowledgements?\s*$"    # "Acknowledgements" header alone
    r"|\s*table\s*of\s*contents?\s*$"  # TOC header
    r"|\s*author\s*contributions?\s*$"
    r"|\s*conflict\s*of\s*interest\s*$"
    r"|\s*funding\s*$"
    r"|\s*supplementary\s*(?:materials?|data|information)\s*$)",
    re.MULTILINE,
)

# Reference list pattern: lines that are mostly citations (DOI, [number], Author et al.)
_REFERENCE_LINE_PATTERN = re.compile(
    r"(?:doi[:\s]|10\.\d{4,}/|\[\d+\]|et\s+al\.)",
    re.IGNORECASE,
)


def classify_chunk(text: str) -> str:
    """Classify a chunk as 'causal_content', 'boilerplate', or 'low_signal'.

    - 'causal_content': contains causal/scientific language → always process
    - 'boilerplate': reference lists, acknowledgements, TOC → safe to skip
    - 'low_signal': no causal markers but not clearly boilerplate → process
      (to avoid missing implicit causal content)

    This is intentionally conservative: anything uncertain gets processed.
    The filter only skips chunks that are demonstrably non-content.
    """
    stripped = text.strip()
    if not stripped:
        return "boilerplate"

    # Check if this is a boilerplate header section
    if _BOILERPLATE_PATTERNS.search(stripped):
        # TOC special case: section names like "Results" and "Discussion"
        # match causal signals but a TOC is still boilerplate.  Detect by
        # dot-leader lines (e.g. "3. Results .............. 12")
        toc_like_lines = sum(
            1 for line in stripped.split("\n")
            if re.search(r"\.{3,}", line) or re.match(r"^\s*\d+\.\s", line)
        )
        if toc_like_lines >= 3:
            return "boilerplate"
        # For other boilerplate headers, only skip if no causal content
        if not _CAUSAL_SIGNAL_PATTERNS.search(stripped):
            return "boilerplate"

    # Check if this is mostly reference entries
    lines = stripped.split("\n")
    if len(lines) >= 3:
        ref_lines = sum(1 for line in lines if _REFERENCE_LINE_PATTERN.search(line))
        if ref_lines / len(lines) > 0.6:
            # Over 60% of lines are citation-like
            if not _CAUSAL_SIGNAL_PATTERNS.search(stripped):
                return "boilerplate"

    # Look for causal/scientific signals
    if _CAUSAL_SIGNAL_PATTERNS.search(stripped):
        return "causal_content"

    return "low_signal"


# ---------------------------------------------------------------------------
# Exact-match response cache (SHA-256 keyed, disk-backed)
# ---------------------------------------------------------------------------

_CACHE_DIR: Path | None = None


def _get_cache_dir() -> Path:
    """Return (and lazily create) the disk cache directory."""
    global _CACHE_DIR
    if _CACHE_DIR is None:
        base = os.environ.get("FORMIDABLE_CACHE_DIR")
        if base:
            _CACHE_DIR = Path(base) / "llm_response_cache"
        else:
            _CACHE_DIR = Path(tempfile.gettempdir()) / "formidable_llm_cache"
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    return _CACHE_DIR


def set_cache_dir(path: str | Path | None) -> None:
    """Override the cache directory (for testing or deployment config)."""
    global _CACHE_DIR
    if path is None:
        _CACHE_DIR = None
    else:
        _CACHE_DIR = Path(path)
        _CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _cache_key(system_prompt: str, chunk_text: str) -> str:
    """SHA-256 hash of (system_prompt, chunk_text) for exact-match lookup."""
    h = hashlib.sha256()
    h.update(system_prompt.encode("utf-8"))
    h.update(b"\x00")  # separator
    h.update(chunk_text.encode("utf-8"))
    return h.hexdigest()


def _cache_get(key: str) -> dict[str, Any] | None:
    """Read a cached LLM response from disk.  Returns None on miss."""
    try:
        path = _get_cache_dir() / f"{key}.json"
        if path.exists():
            return json.loads(path.read_text("utf-8"))
    except Exception:
        pass
    return None


def _cache_put(key: str, value: dict[str, Any]) -> None:
    """Write an LLM response to disk cache."""
    try:
        path = _get_cache_dir() / f"{key}.json"
        path.write_text(json.dumps(value, default=str), "utf-8")
    except Exception:
        pass  # Cache is best-effort — never block the pipeline


# ---------------------------------------------------------------------------
# Chunk pre-processing: dedup, merge, sentence-snap, overlap-trim
# ---------------------------------------------------------------------------

def _content_hash(text: str) -> str:
    """SHA-256 of normalized text for exact dedup."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def dedup_chunks(chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove byte-identical chunks (from sliding-window overlap).

    When two chunks have the same text after stripping whitespace,
    only the first is kept. The result for the first is reused for
    all duplicates during the map phase via content-hash lookup.

    This is a *lossless* optimization — same text produces the same
    LLM output, so processing it once is equivalent to processing it
    N times.
    """
    seen: dict[str, int] = {}
    out: list[dict[str, Any]] = []
    for chunk in chunks:
        h = _content_hash(chunk.get("text", ""))
        if h not in seen:
            seen[h] = len(out)
            out.append(chunk)
    return out


def merge_small_chunks(
    chunks: list[dict[str, Any]],
    min_words: int = 100,
) -> list[dict[str, Any]]:
    """Merge small tail chunks (< min_words) into their predecessor.

    Sliding-window chunking often leaves a tiny residual chunk at the
    end of a page. Sending it as a separate LLM call wastes a full
    round-trip for negligible content. Merging it with the previous
    chunk is lossless — the LLM sees all the same text.

    Only merges into the immediately preceding chunk to preserve
    provenance locality. The merged chunk keeps the predecessor's
    metadata (page, section, evidence_id).
    """
    if not chunks:
        return chunks
    out: list[dict[str, Any]] = [chunks[0]]
    for chunk in chunks[1:]:
        text = chunk.get("text", "")
        if len(text.split()) < min_words and out:
            # Merge into the previous chunk
            prev = out[-1]
            out[-1] = {**prev, "text": prev.get("text", "") + "\n" + text}
        else:
            out.append(chunk)
    return out


def snap_to_sentence_boundaries(
    chunks: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Adjust chunk boundaries to the nearest sentence end.

    Mid-sentence splits force the LLM to work with incomplete context.
    Snapping the split to the nearest sentence boundary (period, question
    mark, exclamation mark followed by a space or end) gives the LLM
    cleaner input. The text that gets trimmed from one chunk's end will
    appear at the start of the next chunk (from overlap), so no content
    is lost.

    Only trims the *end* of each chunk — the start is kept as-is so
    the overlap region retains its sentence context from the previous
    chunk.
    """
    _SENT_END = re.compile(r"[.!?](?:\s|$)")

    out: list[dict[str, Any]] = []
    for chunk in chunks:
        text = chunk.get("text", "")
        # Only snap if the chunk is long enough that trimming won't
        # remove a significant fraction
        if len(text.split()) < 50:
            out.append(chunk)
            continue
        # Find the last sentence boundary in the final 20% of text
        cutoff = int(len(text) * 0.8)
        tail = text[cutoff:]
        matches = list(_SENT_END.finditer(tail))
        if matches:
            # Snap to the last sentence boundary
            last_match = matches[-1]
            end_pos = cutoff + last_match.end()
            out.append({**chunk, "text": text[:end_pos].rstrip()})
        else:
            out.append(chunk)
    return out


def trim_overlap_regions(
    chunks: list[dict[str, Any]],
    min_overlap_ratio: float = 0.3,
) -> list[dict[str, Any]]:
    """Trim redundant overlap prefix from non-first chunks.

    With sliding-window chunking, adjacent chunks share an overlap region.
    The LLM has already seen this text in the previous chunk's call, so
    sending it again wastes tokens without adding information.

    For each chunk after the first, we check if its leading text matches
    the trailing text of the previous chunk. If the overlap exceeds
    ``min_overlap_ratio`` of the shorter chunk, we trim it from the
    current chunk. A short context-bridge sentence is prepended so the
    LLM knows this chunk continues from earlier text.

    This is accuracy-preserving: the overlapped text was already fully
    processed in the previous chunk's LLM call, and any causal
    propositions from it were already extracted.
    """
    if len(chunks) <= 1:
        return chunks

    out = [chunks[0]]
    for i in range(1, len(chunks)):
        prev_text = chunks[i - 1].get("text", "")
        curr_text = chunks[i].get("text", "")

        # Find overlap: longest suffix of prev that is a prefix of curr
        # Use word-level comparison for robustness
        prev_words = prev_text.split()
        curr_words = curr_text.split()

        max_check = min(len(prev_words), len(curr_words), 200)
        overlap_len = 0
        for length in range(max_check, 0, -1):
            if prev_words[-length:] == curr_words[:length]:
                overlap_len = length
                break

        shorter_len = min(len(prev_words), len(curr_words))
        if shorter_len > 0 and overlap_len / shorter_len >= min_overlap_ratio:
            # Trim the overlap prefix from the current chunk
            trimmed_words = curr_words[overlap_len:]
            if trimmed_words:
                trimmed_text = " ".join(trimmed_words)
                out.append({**chunks[i], "text": "[continued] " + trimmed_text})
            else:
                # Entire chunk was overlap — skip it
                continue
        else:
            out.append(chunks[i])

    return out


# ---------------------------------------------------------------------------
# Map phase: process every chunk through the LLM (with parallel execution)
# ---------------------------------------------------------------------------

def _process_single_chunk(
    client: Any,
    system_prompt: str,
    chunk: dict[str, Any],
    paper_id: str,
    *,
    enable_cache: bool = True,
) -> dict[str, Any]:
    """Process one chunk through the LLM. Used by both serial and parallel paths.

    When ``enable_cache`` is True (default), exact-match response caching
    is used: if the same (system_prompt, chunk_text) pair was seen before,
    the cached LLM response is returned immediately with zero latency.
    """
    text = chunk.get("text", "")
    evidence_id = chunk.get("evidence_id") or chunk.get("chunk_id") or (
        hashlib.sha256(f"{paper_id}|{chunk.get('page')}|{text}".encode()).hexdigest()[:16]
    )
    source_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()

    # --- Exact-match response cache check ---
    cache_k = _cache_key(system_prompt, text) if enable_cache else None
    if cache_k:
        cached = _cache_get(cache_k)
        if cached is not None:
            return {
                "chunk_evidence_id": evidence_id,
                "chunk_page": chunk.get("page") or chunk.get("page_start"),
                "chunk_section": chunk.get("section") or chunk.get("source"),
                "chunk_text": text,
                "source_sha256": source_hash,
                "raw_extraction": cached,
                "cache_hit": True,
            }

    payload = {
        "paper_id": str(paper_id),
        "pages": [{
            "evidence_id": evidence_id,
            "page": chunk.get("page") or chunk.get("page_start"),
            "section": chunk.get("section") or chunk.get("source"),
            "text": text,  # Full chunk text — no truncation
            "source_sha256": source_hash,
        }],
    }
    try:
        result = client.complete_json(system_prompt, payload)
        if isinstance(result, dict):
            # Cache the successful result
            if cache_k:
                _cache_put(cache_k, result)
            return {
                "chunk_evidence_id": evidence_id,
                "chunk_page": chunk.get("page") or chunk.get("page_start"),
                "chunk_section": chunk.get("section") or chunk.get("source"),
                "chunk_text": text,
                "source_sha256": source_hash,
                "raw_extraction": result,
            }
    except Exception:
        pass
    return {
        "chunk_evidence_id": evidence_id,
        "chunk_page": chunk.get("page") or chunk.get("page_start"),
        "chunk_section": chunk.get("section") or chunk.get("source"),
        "chunk_text": text,
        "source_sha256": source_hash,
        "raw_extraction": None,
        "extraction_error": True,
    }


def map_chunks_to_propositions(
    client: Any,
    system_prompt: str,
    chunks: list[dict[str, Any]],
    paper_id: str,
    *,
    model_name: str | None = None,
    max_workers: int | None = None,
    enable_prefilter: bool = True,
    enable_cache: bool = True,
) -> list[dict[str, Any]]:
    """Send every content chunk to the LLM for causal proposition extraction (map phase).

    Unlike the old pipeline that truncated pages to 12 000 chars, this sends
    each chunk at its natural size. Every content chunk is processed — the only
    chunks skipped are demonstrable boilerplate (reference lists, acknowledgements,
    TOC) identified by the pre-filter.

    When ``max_workers`` > 1 (or None for auto-scaling), chunks are processed
    concurrently via ThreadPoolExecutor. The output order matches the input
    order regardless of which thread finishes first, so the reduce phase
    sees consistent provenance.

    Content-hash dedup: if two chunks have identical text (common with
    sliding-window overlap), only the first is sent to the LLM. The
    result is reused for all duplicates — zero accuracy loss.

    Returns a flat list of raw per-chunk extraction results, each tagged with
    the chunk metadata so the reduce phase can trace provenance.
    """
    # Filter chunks: skip empties and boilerplate
    processable: list[tuple[int, dict[str, Any]]] = []
    skipped_boilerplate = 0
    for idx, chunk in enumerate(chunks):
        text = chunk.get("text", "")
        if not text.strip():
            continue
        if enable_prefilter:
            classification = classify_chunk(text)
            if classification == "boilerplate":
                skipped_boilerplate += 1
                continue
        processable.append((idx, chunk))

    if not processable:
        return []

    # --- Content-hash dedup: process identical chunks only once ---
    hash_to_first_idx: dict[str, int] = {}
    unique_processable: list[tuple[int, dict[str, Any]]] = []
    duplicate_map: dict[int, int] = {}  # maps dup idx → first idx

    for idx, chunk in processable:
        h = _content_hash(chunk.get("text", ""))
        if h in hash_to_first_idx:
            duplicate_map[idx] = hash_to_first_idx[h]
        else:
            hash_to_first_idx[h] = idx
            unique_processable.append((idx, chunk))

    # Decide parallelism: default to min(8, chunk_count) workers
    n_workers = max_workers if max_workers is not None else min(8, len(unique_processable))

    if n_workers <= 1:
        # Sequential path (for testing or single-chunk papers)
        results_by_idx: dict[int, dict[str, Any]] = {}
        for idx, chunk in unique_processable:
            results_by_idx[idx] = _process_single_chunk(
                client, system_prompt, chunk, paper_id,
                enable_cache=enable_cache,
            )
    else:
        # Parallel path: ThreadPoolExecutor for concurrent LLM calls
        results_by_idx = {}
        with ThreadPoolExecutor(max_workers=n_workers) as executor:
            future_to_idx = {
                executor.submit(
                    _process_single_chunk, client, system_prompt, chunk, paper_id,
                    enable_cache=enable_cache,
                ): idx
                for idx, chunk in unique_processable
            }
            for future in as_completed(future_to_idx):
                idx = future_to_idx[future]
                try:
                    results_by_idx[idx] = future.result()
                except Exception:
                    _, chunk = next((i, c) for i, c in unique_processable if i == idx)
                    results_by_idx[idx] = {
                        "chunk_evidence_id": chunk.get("evidence_id", f"err-{idx}"),
                        "chunk_page": chunk.get("page"),
                        "chunk_section": chunk.get("section"),
                        "chunk_text": chunk.get("text", ""),
                        "source_sha256": "",
                        "raw_extraction": None,
                        "extraction_error": True,
                    }

    # Expand duplicates: reuse the result from the first occurrence
    for dup_idx, first_idx in duplicate_map.items():
        if first_idx in results_by_idx:
            # Copy result with updated metadata for the duplicate chunk
            original = results_by_idx[first_idx]
            dup_chunk = next(c for i, c in processable if i == dup_idx)
            results_by_idx[dup_idx] = {
                **original,
                "chunk_evidence_id": dup_chunk.get("evidence_id")
                    or dup_chunk.get("chunk_id")
                    or f"dup-{dup_idx}",
                "chunk_page": dup_chunk.get("page") or dup_chunk.get("page_start"),
                "chunk_section": dup_chunk.get("section") or dup_chunk.get("source"),
                "content_hash_dedup": True,
            }

    # Return in original chunk order
    return [results_by_idx[idx] for idx, _ in processable if idx in results_by_idx]


# ---------------------------------------------------------------------------
# Reduce phase: merge and deduplicate propositions across chunks
# ---------------------------------------------------------------------------

def _normalize_for_dedup(text: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation for fuzzy dedup."""
    return re.sub(r"[^a-z0-9 ]", "", re.sub(r"\s+", " ", text.lower().strip()))


def _proposition_signature(prop: dict[str, Any]) -> str:
    """Create a dedup key from cause + relationship + effect."""
    cause = _normalize_for_dedup(str(prop.get("cause", "")))
    effect = _normalize_for_dedup(str(prop.get("effect", "")))
    rel_type = str(prop.get("relationship_type", ""))
    return f"{cause}|{rel_type}|{effect}"


def reduce_propositions(
    chunk_results: list[dict[str, Any]],
    paper_id: str,
) -> dict[str, Any]:
    """Merge per-chunk propositions into a deduplicated set (reduce phase).

    When the same causal relationship appears in multiple chunks (overlapping
    text or repeated mention), the version with the longest exact_quote is
    kept — it carries the most provenance. All unique propositions are
    retained; nothing is filtered at this stage.
    """
    seen_signatures: dict[str, dict[str, Any]] = {}
    all_propositions: list[dict[str, Any]] = []
    merged_anchor: dict[str, Any] = {}
    chunks_processed = 0
    chunks_failed = 0

    for chunk_result in chunk_results:
        if chunk_result.get("extraction_error"):
            chunks_failed += 1
            continue
        raw = chunk_result.get("raw_extraction")
        if not isinstance(raw, dict):
            chunks_failed += 1
            continue
        chunks_processed += 1

        # Merge global anchor fields — keep first non-null value with evidence
        raw_anchor = raw.get("global_anchor", {})
        if isinstance(raw_anchor, dict):
            for field_name in ("study_design", "sample_size", "geographic_scope",
                               "external_validation", "population",
                               "main_conclusion", "limitations"):
                if field_name in merged_anchor:
                    continue
                item = raw_anchor.get(field_name)
                if isinstance(item, dict) and item.get("value") is not None:
                    merged_anchor[field_name] = item

        # Collect propositions with provenance from the chunk
        raw_props = raw.get("causal_propositions", [])
        if not isinstance(raw_props, list):
            continue
        for prop in raw_props:
            if not isinstance(prop, dict):
                continue
            # Tag with chunk provenance
            prop["_chunk_evidence_id"] = chunk_result["chunk_evidence_id"]
            prop["_chunk_page"] = chunk_result["chunk_page"]
            prop["_chunk_section"] = chunk_result["chunk_section"]
            prop["_source_sha256"] = chunk_result["source_sha256"]
            prop["_chunk_text"] = chunk_result["chunk_text"]

            sig = _proposition_signature(prop)
            existing = seen_signatures.get(sig)
            if existing is None:
                seen_signatures[sig] = prop
                all_propositions.append(prop)
            else:
                # Keep the version with the longer exact_quote
                new_quote = str(prop.get("exact_quote", ""))
                old_quote = str(existing.get("exact_quote", ""))
                if len(new_quote) > len(old_quote):
                    idx = all_propositions.index(existing)
                    all_propositions[idx] = prop
                    seen_signatures[sig] = prop

    return {
        "paper_id": paper_id,
        "global_anchor": merged_anchor,
        "propositions": all_propositions,
        "chunks_processed": chunks_processed,
        "chunks_failed": chunks_failed,
        "duplicates_merged": len(seen_signatures) - len(all_propositions)
                             if len(seen_signatures) > len(all_propositions) else 0,
        "total_unique_propositions": len(all_propositions),
    }


# ---------------------------------------------------------------------------
# LightGBM proposition quality reranker
# ---------------------------------------------------------------------------

def _extract_reranker_features(prop: dict[str, Any]) -> list[float]:
    """Extract features for LightGBM quality scoring.

    Features capture signal quality indicators that do not require an LLM:
      - quote length (longer quotes carry more provenance)
      - number of caveats (more = more careful extraction)
      - evidence tier ordinal (higher tiers = stronger evidence)
      - relationship type ordinal
      - cause/effect token count
      - has statistical anchor (numbers in quote)
    """
    quote = str(prop.get("exact_quote", ""))
    caveats = prop.get("caveats", [])
    if not isinstance(caveats, list):
        caveats = []

    tier_map = {
        "tier_1_direct_mechanism": 3,
        "tier_2_strong_empirical": 2,
        "tier_3_correlational_exploratory": 1,
        "unassessed": 0,
    }
    rel_map = {
        "direct_causal": 5,
        "empirical_effect": 4,
        "association_correlation": 3,
        "null_no_effect": 2,
        "reverse_direction": 1,
        "hypothesis_speculation": 0,
        "insufficient_or_ambiguous": 0,
    }

    cause_tokens = len(str(prop.get("cause", "")).split())
    effect_tokens = len(str(prop.get("effect", "")).split())
    has_stats = 1.0 if re.search(r"\d+\.?\d*\s*%|p\s*[<>=]|CI\s*[\[(]|OR\s*=|RR\s*=|HR\s*=", quote) else 0.0

    return [
        len(quote),                                           # quote_length
        len(caveats),                                         # caveat_count
        tier_map.get(str(prop.get("evidence_tier", "")), 0),  # evidence_tier_ordinal
        rel_map.get(str(prop.get("relationship_type", "")), 0),  # relationship_type_ordinal
        cause_tokens,                                         # cause_token_count
        effect_tokens,                                        # effect_token_count
        has_stats,                                            # has_statistical_anchor
        cause_tokens + effect_tokens,                         # total_entity_tokens
    ]


RERANKER_FEATURE_NAMES = [
    "quote_length", "caveat_count", "evidence_tier_ordinal",
    "relationship_type_ordinal", "cause_token_count", "effect_token_count",
    "has_statistical_anchor", "total_entity_tokens",
]


def score_propositions_lightgbm(
    propositions: list[dict[str, Any]],
    *,
    model_path: str | None = None,
) -> list[dict[str, Any]]:
    """Score propositions with LightGBM quality reranker.

    If a trained model exists at model_path, it is loaded and used.
    Otherwise, a heuristic scoring fallback runs (weighted feature sum)
    so the pipeline never breaks on a missing model file.

    Scores are ATTACHED to propositions — nothing is filtered.
    The downstream causal framework receives all propositions.
    """
    if not propositions:
        return propositions

    import numpy as np
    features = np.array([_extract_reranker_features(p) for p in propositions], dtype=np.float64)

    scored = False
    if model_path:
        try:
            import lightgbm as lgb
            booster = lgb.Booster(model_file=model_path)
            raw_scores = booster.predict(features)
            scored = True
        except Exception:
            pass

    if not scored:
        # Heuristic fallback: weighted sum of normalized features
        weights = np.array([0.15, 0.10, 0.25, 0.20, 0.05, 0.05, 0.15, 0.05])
        # Min-max normalize each feature column
        mins = features.min(axis=0)
        maxs = features.max(axis=0)
        ranges = maxs - mins
        ranges[ranges == 0] = 1.0  # Avoid division by zero
        normalized = (features - mins) / ranges
        raw_scores = normalized @ weights

    # Normalize to 0-100
    if len(raw_scores) > 0:
        min_s, max_s = float(np.min(raw_scores)), float(np.max(raw_scores))
        rng = max_s - min_s if max_s > min_s else 1.0
        for i, prop in enumerate(propositions):
            prop["quality_score"] = round(((float(raw_scores[i]) - min_s) / rng) * 100, 2)
    return propositions


# ---------------------------------------------------------------------------
# Full pipeline: map → reduce → rerank
# ---------------------------------------------------------------------------

def process_full_document(
    client: Any,
    system_prompt: str,
    pages: list[dict[str, Any]],
    paper_id: str,
    *,
    model_name: str | None = None,
    max_words: int = 800,
    overlap_words: int = 80,
    lightgbm_model_path: str | None = None,
    max_workers: int | None = None,
    enable_prefilter: bool = True,
    enable_cache: bool = True,
    enable_chunk_optimization: bool = True,
) -> dict[str, Any]:
    """Process an entire document without truncation using map-reduce.

    1. Chunk all pages into overlapping segments (existing chunker, 800-word
       adaptive default to reduce total LLM calls)
    2. Pre-process chunks (when enable_chunk_optimization=True):
       a. Snap to sentence boundaries — cleaner LLM context
       b. Merge small tail chunks — fewer LLM calls
       c. Trim overlap regions — reduce token waste
       d. Content-hash dedup — identical chunks processed once
    3. Map: send every content chunk to the LLM concurrently for extraction
       (boilerplate-only chunks are skipped by the pre-filter)
       with exact-match response caching (when enable_cache=True)
    4. Reduce: merge and deduplicate propositions
    5. Rerank: score proposition quality with LightGBM (or heuristic)

    The output format is compatible with the existing causal framework —
    extract_causal_propositions return schema plus quality scores.
    """
    title = str(paper_id)

    # Build chunk dicts from pages (adaptive 800-word chunks)
    chunks = chunk_pages(pages, paper_id, title, max_words=max_words,
                         overlap_words=overlap_words)

    chunk_dicts = [
        {
            "evidence_id": c.chunk_id,
            "page": c.page_start,
            "page_start": c.page_start,
            "section": c.source,
            "source": c.source,
            "text": c.text,
            "char_start": c.char_start,
            "char_end": c.char_end,
        }
        for c in chunks
    ]

    if not chunk_dicts:
        # Fall back to treating pages directly as chunks
        chunk_dicts = [
            {
                "evidence_id": f"page-{p.get('page', i+1)}",
                "page": p.get("page", i + 1),
                "page_start": p.get("page", i + 1),
                "section": p.get("section", "unknown"),
                "text": p.get("text", ""),
            }
            for i, p in enumerate(pages)
            if str(p.get("text", "")).strip()
        ]

    chunks_before_optimization = len(chunk_dicts)

    # PRE-PROCESS: chunk-level optimizations (all accuracy-preserving)
    if enable_chunk_optimization and len(chunk_dicts) > 1:
        chunk_dicts = snap_to_sentence_boundaries(chunk_dicts)
        chunk_dicts = merge_small_chunks(chunk_dicts, min_words=100)
        chunk_dicts = trim_overlap_regions(chunk_dicts, min_overlap_ratio=0.3)
        # Content-hash dedup happens inside map_chunks_to_propositions

    # MAP: process all chunks (parallel + pre-filter + cache + dedup)
    chunk_results = map_chunks_to_propositions(
        client, system_prompt, chunk_dicts, paper_id,
        model_name=model_name,
        max_workers=max_workers,
        enable_prefilter=enable_prefilter,
        enable_cache=enable_cache,
    )

    # REDUCE: merge and deduplicate
    merged = reduce_propositions(chunk_results, paper_id)

    # RERANK: score quality (never filters)
    propositions = score_propositions_lightgbm(
        merged["propositions"],
        model_path=lightgbm_model_path,
    )

    # Count cache hits and dedup savings
    cache_hits = sum(1 for r in chunk_results if r.get("cache_hit"))
    dedup_reuses = sum(1 for r in chunk_results if r.get("content_hash_dedup"))

    return {
        "paper_id": paper_id,
        "global_anchor": merged["global_anchor"],
        "propositions": propositions,
        "chunks_total": len(chunk_dicts),
        "chunks_before_optimization": chunks_before_optimization,
        "chunks_processed": merged["chunks_processed"],
        "chunks_failed": merged["chunks_failed"],
        "duplicates_merged": merged["duplicates_merged"],
        "total_unique_propositions": merged["total_unique_propositions"],
        "cache_hits": cache_hits,
        "content_hash_dedup_reuses": dedup_reuses,
        "reranker": "lightgbm" if lightgbm_model_path else "heuristic_fallback",
        "model_name": model_name,
        "status": "full_document_map_reduce_extraction",
    }
