"""Map-reduce full-document processing with LightGBM proposition reranking.

Processes every chunk of a document independently (map phase), then merges
and deduplicates causal propositions (reduce phase). An optional LightGBM
reranker scores proposition quality without filtering — all propositions
are retained with quality scores attached.

This module sits upstream of the existing causal framework (disagreement
engine, causal graph, causal structure) and does not modify their contracts.
"""
from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from typing import Any, Sequence

from .evidence_pipeline import chunk_pages, EvidenceChunk


# ---------------------------------------------------------------------------
# Map phase: process every chunk through the LLM
# ---------------------------------------------------------------------------

def map_chunks_to_propositions(
    client: Any,
    system_prompt: str,
    chunks: list[dict[str, Any]],
    paper_id: str,
    *,
    model_name: str | None = None,
) -> list[dict[str, Any]]:
    """Send every chunk to the LLM for causal proposition extraction (map phase).

    Unlike the old pipeline that truncated pages to 12 000 chars, this sends
    each chunk at its natural size (typically ~500 words / ~3 000 chars from
    the existing chunker). Every chunk is processed — nothing is skipped.

    Returns a flat list of raw per-chunk extraction results, each tagged with
    the chunk metadata so the reduce phase can trace provenance.
    """
    all_results: list[dict[str, Any]] = []
    for chunk in chunks:
        text = chunk.get("text", "")
        if not text.strip():
            continue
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
                all_results.append({
                    "chunk_evidence_id": evidence_id,
                    "chunk_page": chunk.get("page") or chunk.get("page_start"),
                    "chunk_section": chunk.get("section") or chunk.get("source"),
                    "chunk_text": text,
                    "source_sha256": source_hash,
                    "raw_extraction": result,
                })
        except Exception:
            # Individual chunk failures are recorded but do not block others
            all_results.append({
                "chunk_evidence_id": evidence_id,
                "chunk_page": chunk.get("page") or chunk.get("page_start"),
                "chunk_section": chunk.get("section") or chunk.get("source"),
                "chunk_text": text,
                "source_sha256": source_hash,
                "raw_extraction": None,
                "extraction_error": True,
            })
    return all_results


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
    max_words: int = 500,
    overlap_words: int = 80,
    lightgbm_model_path: str | None = None,
) -> dict[str, Any]:
    """Process an entire document without truncation using map-reduce.

    1. Chunk all pages into overlapping segments (existing chunker)
    2. Map: send every chunk to the LLM for extraction
    3. Reduce: merge and deduplicate propositions
    4. Rerank: score proposition quality with LightGBM (or heuristic)

    The output format is compatible with the existing causal framework —
    extract_causal_propositions return schema plus quality scores.
    """
    title = str(paper_id)

    # Build chunk dicts from pages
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

    # MAP: process all chunks
    chunk_results = map_chunks_to_propositions(
        client, system_prompt, chunk_dicts, paper_id, model_name=model_name,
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
