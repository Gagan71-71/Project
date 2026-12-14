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

This module sits upstream of the existing causal framework (disagreement
engine, causal graph, causal structure) and does not modify their contracts.
"""
from __future__ import annotations

import hashlib
import math
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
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
# Map phase: process every chunk through the LLM (with parallel execution)
# ---------------------------------------------------------------------------

def _process_single_chunk(
    client: Any,
    system_prompt: str,
    chunk: dict[str, Any],
    paper_id: str,
) -> dict[str, Any]:
    """Process one chunk through the LLM. Used by both serial and parallel paths."""
    text = chunk.get("text", "")
    evidence_id = chunk.get("evidence_id") or chunk.get("chunk_id") or (
        hashlib.sha256(f"{paper_id}|{chunk.get('page')}|{text}".encode()).hexdigest()[:16]
    )
    source_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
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

    # Decide parallelism: default to min(8, chunk_count) workers
    n_workers = max_workers if max_workers is not None else min(8, len(processable))

    if n_workers <= 1:
        # Sequential path (for testing or single-chunk papers)
        return [
            _process_single_chunk(client, system_prompt, chunk, paper_id)
            for _, chunk in processable
        ]

    # Parallel path: ThreadPoolExecutor for concurrent LLM calls
    # Use index-keyed dict to preserve input order
    results_by_idx: dict[int, dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=n_workers) as executor:
        future_to_idx = {
            executor.submit(
                _process_single_chunk, client, system_prompt, chunk, paper_id
            ): idx
            for idx, chunk in processable
        }
        for future in as_completed(future_to_idx):
            idx = future_to_idx[future]
            try:
                results_by_idx[idx] = future.result()
            except Exception:
                # Should not happen (_process_single_chunk catches internally)
                # but guard against unexpected failures
                _, chunk = next((i, c) for i, c in processable if i == idx)
                results_by_idx[idx] = {
                    "chunk_evidence_id": chunk.get("evidence_id", f"err-{idx}"),
                    "chunk_page": chunk.get("page"),
                    "chunk_section": chunk.get("section"),
                    "chunk_text": chunk.get("text", ""),
                    "source_sha256": "",
                    "raw_extraction": None,
                    "extraction_error": True,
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
) -> dict[str, Any]:
    """Process an entire document without truncation using map-reduce.

    1. Chunk all pages into overlapping segments (existing chunker, 800-word
       adaptive default to reduce total LLM calls)
    2. Map: send every content chunk to the LLM concurrently for extraction
       (boilerplate-only chunks are skipped by the pre-filter)
    3. Reduce: merge and deduplicate propositions
    4. Rerank: score proposition quality with LightGBM (or heuristic)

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

    # MAP: process all chunks (parallel + pre-filter)
    chunk_results = map_chunks_to_propositions(
        client, system_prompt, chunk_dicts, paper_id,
        model_name=model_name,
        max_workers=max_workers,
        enable_prefilter=enable_prefilter,
    )

    # REDUCE: merge and deduplicate
    merged = reduce_propositions(chunk_results, paper_id)

    # RERANK: score quality (never filters)
    propositions = score_propositions_lightgbm(
        merged["propositions"],
        model_path=lightgbm_model_path,
    )

    return {
        "paper_id": paper_id,
        "global_anchor": merged["global_anchor"],
        "propositions": propositions,
        "chunks_total": len(chunk_dicts),
        "chunks_processed": merged["chunks_processed"],
        "chunks_failed": merged["chunks_failed"],
        "duplicates_merged": merged["duplicates_merged"],
        "total_unique_propositions": merged["total_unique_propositions"],
        "reranker": "lightgbm" if lightgbm_model_path else "heuristic_fallback",
        "model_name": model_name,
        "status": "full_document_map_reduce_extraction",
    }
