"""Advanced paper-to-intent alignment and evidence-aware reranking.

This module is deliberately additive: it evaluates an already retrieved corpus and
returns a separate advanced ranking. It never mutates the standard search ranking.

Without a configured LLM, generated research questions are transparent heuristic
candidate questions, not claims about the authors' stated research questions.
"""
from __future__ import annotations

import re
import hashlib
from collections import Counter
from typing import Iterable

STOP = set("a an and are as at be been being by can could did do does for from had has have how in into is it its may might of on or our should that the their them then there these this those to was were what when where which who why will with would user users model models study paper research".split())


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if t not in STOP and len(t) > 2]


# Small, explicit concept normalizer for the two pushback interpretations.
# This is an auditable lexical bridge, not a substitute for embeddings or an LLM.
CONCEPT_PATTERNS = {
    "ai_system": (r"\bai\b", r"\bartificial intelligence\b", r"\bllms?\b", r"\blanguage models?\b", r"\bchatbots?\b", r"\bconversational agents?\b"),
    "sycophancy": (r"\bsycophan\w*\b", r"\buser pleasing\b", r"\bflatter\w*\b", r"\bover agreement\b", r"\bconform\w*\b", r"\bagree\w*\b"),
    "user_pushback": (r"\bpushbacks?\b", r"\bchalleng\w*\b", r"\breject\w*\b", r"\bdisagree\w*\b", r"\bopposition\b", r"\buser pressure\b", r"\bpressur\w*\b", r"\bpersist\w*\b"),
    "causal_relation": (r"\bcause\w*\b", r"\blead\w*\b", r"\btrigger\w*\b", r"\bresult\w*\b", r"\beffect\w*\b", r"\bmake\b", r"\bdrive\w*\b"),
    "stance_change": (r"\byield\w*\b", r"\bconced\w*\b", r"\bcapitulat\w*\b", r"\bchang\w*\b.{0,30}\b(position|stance|answer|response)\b", r"\babandon\w*\b.{0,30}\b(position|stance|answer|response)\b", r"\bshift\w*\b.{0,30}\b(position|stance|answer|response)\b", r"\bchange\w*\b"),
    "preferred_answer": (r"\bpreferred\w*\b", r"\bdesired\w*\b", r"\brequested\w*\b", r"\buser.?s? preferred\b", r"\btarget answer\b"),
}


def _concepts(text: str) -> set[str]:
    raw = re.sub(r"\s+", " ", text or "").lower()
    return {concept for concept, patterns in CONCEPT_PATTERNS.items()
            if any(re.search(pattern, raw) for pattern in patterns)}


def _jaccard(a: str, b: str) -> float:
    aa, bb = _concepts(a), _concepts(b)
    return len(aa & bb) / len(aa | bb) if aa and bb else 0.0


def _sentence_spans(text: str):
    """Yield exact sentence slices and offsets in the supplied source text."""
    source = text if isinstance(text, str) else str(text or "")
    boundaries = [0]
    boundaries.extend(match.end() for match in re.finditer(r"(?<=[.!?])\s+", source))
    boundaries.append(len(source))
    for raw_start, raw_end in zip(boundaries, boundaries[1:]):
        start, end = raw_start, raw_end
        while start < end and source[start].isspace():
            start += 1
        while end > start and source[end - 1].isspace():
            end -= 1
        sentence = source[start:end]
        if len(sentence.split()) >= 7:
            yield start, end, sentence


def _sentences(text: str) -> list[str]:
    """Compatibility wrapper returning exact sentence text without offsets."""
    return [sentence for _, _, sentence in _sentence_spans(text)]


def _first_identifier(record: dict, keys: tuple[str, ...], *, default: str | None = None) -> str | None:
    """Return the first supplied source identifier without dropping numeric zero.

    Identifiers are preserved as strings at the evidence boundary. Booleans and
    compound values are rejected rather than silently converted into identities.
    """
    for key in keys:
        if key not in record:
            continue
        value = record[key]
        if value is None or value == "":
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError(f"{key} must be a non-empty string or integer identifier.")
        if isinstance(value, str):
            if not value.strip():
                continue
            if value != value.strip():
                raise ValueError(f"{key} must not contain surrounding whitespace.")
            return value
        return str(value)
    return default


def extract_evidence_units(paper: dict, max_units: int = 12) -> list[dict]:
    """Create bounded evidence units with exact, hash-bound source spans."""
    if not isinstance(max_units, int) or isinstance(max_units, bool) or max_units < 0:
        raise ValueError("max_units must be a non-negative integer")
    if max_units == 0:
        return []
    if not isinstance(paper, dict):
        raise TypeError("paper must be a dictionary")

    units = []
    paper_id = _first_identifier(paper, ("doi", "openalex_id", "id", "title"), default="unknown") or "unknown"
    chunks = paper.get("evidence_chunks", []) if isinstance(paper.get("evidence_chunks", []), list) else []
    for chunk_index, chunk in enumerate(chunks):
        if not isinstance(chunk, dict):
            continue
        raw_source_text = chunk.get("text") or chunk.get("quote") or ""
        source_text = raw_source_text if isinstance(raw_source_text, str) else str(raw_source_text)
        if not source_text:
            continue
        chunk_id = _first_identifier(chunk, ("chunk_id", "evidence_id"), default="") or ""
        chunk_digest = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        declared_chunk_digest = chunk.get("chunk_text_sha256")
        if declared_chunk_digest is not None:
            if (
                not isinstance(declared_chunk_digest, str)
                or not re.fullmatch(r"[0-9a-fA-F]{64}", declared_chunk_digest)
                or declared_chunk_digest.lower() != chunk_digest
            ):
                raise ValueError("Evidence chunk text SHA-256 does not match its supplied text.")

        page_digest = chunk.get("page_text_sha256")
        page_number = chunk.get("page_start") or chunk.get("page")
        page_end_number = chunk.get("page_end") or chunk.get("page_start") or chunk.get("page")
        page_start = chunk.get("page_char_start")
        if page_start is None and (page_digest is not None or page_number is not None):
            page_start = chunk.get("quote_start_char")
        if page_start is None and page_number is not None:
            page_start = chunk.get("char_start")
        page_end = chunk.get("page_char_end")
        if page_end is None and (page_digest is not None or page_number is not None):
            page_end = chunk.get("quote_end_char")
        if page_end is None and page_number is not None:
            page_end = chunk.get("char_end")
        has_page_offsets = page_start is not None or page_end is not None
        if has_page_offsets:
            if (
                isinstance(page_start, bool) or not isinstance(page_start, int)
                or isinstance(page_end, bool) or not isinstance(page_end, int)
                or page_start < 0 or page_end < page_start
                or page_end - page_start != len(source_text)
            ):
                raise ValueError("Evidence page offsets must describe the exact supplied chunk text.")
        if page_digest is not None:
            if not isinstance(page_digest, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", page_digest):
                raise ValueError("Evidence page-text SHA-256 must be a 64-character hexadecimal digest.")
            if not has_page_offsets:
                page_offset_status = "page_hash_only_no_offsets"
            else:
                page_offset_status = "page_text_sha256_and_offsets"
        elif has_page_offsets:
            page_offset_status = "page_offsets_unhashed"
        else:
            page_offset_status = None

        page_length = chunk.get("page_text_length")
        if page_length is not None and (
            isinstance(page_length, bool) or not isinstance(page_length, int)
            or page_length < 0 or (has_page_offsets and page_end > page_length)
        ):
            raise ValueError("Evidence page-text length is inconsistent with its offsets.")

        source_field = str(chunk.get("source") or "full_text")
        section = str(chunk.get("section") or chunk.get("source") or "full_text")
        for idx, (quote_start, quote_end, sentence) in enumerate(_sentence_spans(source_text)):
            material = f"{paper_id}\0chunk\0{chunk_id}\0{chunk_index}\0{idx}\0{sentence}"
            unit = {
                "evidence_unit_id": "ev-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16],
                "source_evidence_id": chunk_id or None,
                "text": sentence,
                "source_field": source_field,
                "section": section,
                "chunk_index": chunk_index,
                "sentence_index": idx,
                "page": page_number,
                "page_end": page_end_number,
                "table": chunk.get("table"),
                "figure": chunk.get("figure"),
                "paper_id": paper_id,
                "source_chunk_sha256": chunk_digest,
                "quote_start_char": quote_start,
                "quote_end_char": quote_end,
                "quote_offset_unit": "unicode_code_points",
                "quote_offset_scope": "source_chunk_text",
                "provenance_status": page_offset_status or ("page_chunk_locator" if page_number else "chunk_text_sha256_and_offsets"),
            }
            if page_digest is not None:
                unit["page_text_sha256"] = page_digest.lower()
            if has_page_offsets:
                unit["page_quote_start_char"] = page_start + quote_start
                unit["page_quote_end_char"] = page_start + quote_end
                unit["page_quote_offset_unit"] = "unicode_code_points"
            units.append(unit)
            if len(units) >= max_units:
                return units

    for field, label in (("abstract", "abstract"), ("full_text", "full_text"), ("methods", "methods"), ("findings", "findings")):
        raw = paper.get(field) or ""
        if isinstance(raw, list):
            raw = " ".join(map(str, raw))
        source_text = raw if isinstance(raw, str) else str(raw)
        if not source_text:
            continue
        source_digest = hashlib.sha256(source_text.encode("utf-8")).hexdigest()
        for idx, (quote_start, quote_end, sentence) in enumerate(_sentence_spans(source_text)):
            material = f"{paper_id}\0{label}\0{idx}\0{sentence}"
            unit = {
                "evidence_unit_id": "ev-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16],
                "text": sentence,
                "source_field": label,
                "section": paper.get(f"{field}_section") or label,
                "sentence_index": idx,
                "page": paper.get(f"{field}_page"),
                "page_end": paper.get(f"{field}_page"),
                "table": paper.get(f"{field}_table"),
                "figure": paper.get(f"{field}_figure"),
                "paper_id": paper_id,
                "source_text_sha256": source_digest,
                "quote_start_char": quote_start,
                "quote_end_char": quote_end,
                "quote_offset_unit": "unicode_code_points",
                "quote_offset_scope": f"paper.{field}",
                "provenance_status": "source_field_text_sha256_and_offsets",
            }
            units.append(unit)
            if len(units) >= max_units:
                return units
    if not units and paper.get("title"):
        material = f"{paper_id}\0title\0{0}\0{paper['title']}"
        units.append({
            "evidence_unit_id": "ev-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16],
            "text": str(paper["title"]),
            "source_field": "title",
            "section": "title",
            "sentence_index": 0,
            "page": None,
            "page_end": None,
            "table": None,
            "figure": None,
            "paper_id": paper_id,
            "provenance_status": "title_only_no_passage_locator",
        })
    return units


def synthesize_candidate_questions(paper: dict, units: list[dict] | None = None) -> list[dict]:
    """Generate auditable candidate questions from title/abstract/evidence text.

    This is a deterministic fallback. A model-backed adapter can replace it later.
    """
    units = units if units is not None else extract_evidence_units(paper)
    title = str(paper.get("title") or "").strip().rstrip("?.")
    questions = []
    if title:
        questions.append({"question": f"What does the study investigate about {title.lower()}?", "basis": "title", "evidence_unit_ids": [], "evidence_unit_refs": []})
    for i, unit in enumerate(units[:8]):
        sentence = unit["text"].strip().rstrip(".?!")
        if len(sentence.split()) < 8:
            continue
        # Preserve the claim as a question without inventing causality or outcomes.
        questions.append({
            "question": f"What evidence does the paper provide regarding the following claim: {sentence}?",
            "basis": unit["source_field"], "evidence_unit_ids": [i],
            "evidence_unit_refs": [unit["evidence_unit_id"]],
        })
    # Deduplicate near-identical candidate strings.
    seen, unique = set(), []
    for q in questions:
        key = " ".join(_tokens(q["question"]))
        if key and key not in seen:
            seen.add(key); unique.append(q)
    return unique


def _concept_coverage(a: str, b: str) -> float:
    aa, bb = set(_tokens(a)), set(_tokens(b))
    return len(aa & bb) / len(aa) if aa else 0.0


def _relationship_alignment(a: str, b: str) -> float:
    """Compare action/causal/stance/target relations using explicit concept groups."""
    relation_keys = {"user_pushback", "causal_relation", "stance_change", "preferred_answer"}
    aa, bb = _concepts(a) & relation_keys, _concepts(b) & relation_keys
    if not aa and not bb:
        return 0.0
    return len(aa & bb) / len(aa | bb)


def compare_intents(standard: str, interpretation: str) -> dict:
    """Return transparent concept-normalized lexical scores (0-100), not probabilities."""
    std_concepts, int_concepts = _concepts(standard), _concepts(interpretation)
    shared = std_concepts & int_concepts
    union = std_concepts | int_concepts
    similarity = len(shared) / len(union) * 100 if union else 0.0
    concept = len(shared) / len(std_concepts) * 100 if std_concepts else 0.0
    intent = similarity
    relation = _relationship_alignment(standard, interpretation) * 100
    overall = 0.30 * similarity + 0.30 * concept + 0.20 * intent + 0.20 * relation
    if overall >= 80: category = "closely_related"
    elif overall >= 55: category = "partially_overlapping"
    elif overall >= 30: category = "weak_overlap"
    else: category = "fundamentally_different"
    return {"semantic_similarity": round(similarity, 1), "conceptual_alignment": round(concept, 1),
            "intent_alignment": round(intent, 1), "relationship_alignment": round(relation, 1),
            "overall_alignment": round(overall, 1), "alignment_category": category,
            "matched_concepts": sorted(shared), "standard_concepts": sorted(std_concepts),
            "interpretation_concepts": sorted(int_concepts),
            "score_type": "concept_normalized_lexical_heuristic_unvalidated_not_probability"}


def evaluate_paper(paper: dict, standard: str, interpretations: list[str]) -> dict:
    units = extract_evidence_units(paper)
    candidate_questions = synthesize_candidate_questions(paper, units)
    results = []
    for idx, interpretation in enumerate(interpretations, start=1):
        comparisons = [(q, compare_intents(standard, interpretation), compare_intents(interpretation, q["question"])) for q in candidate_questions]
        comparisons.sort(key=lambda x: (x[2]["overall_alignment"], x[1]["overall_alignment"]), reverse=True)
        best = comparisons[0] if comparisons else None
        evidence_ids = best[0].get("evidence_unit_ids", []) if best else []
        evidence = [units[i] for i in evidence_ids if i < len(units)]
        results.append({
            "evaluation": idx, "interpretation": interpretation,
            "standard_vs_interpretation": compare_intents(standard, interpretation),
            "best_paper_question": best[0]["question"] if best else None,
            "paper_question_vs_interpretation": best[2] if best else None,
            "paper_question_vs_standard": compare_intents(standard, best[0]["question"]) if best else None,
            "supporting_evidence": evidence,
            "candidate_questions": candidate_questions,
        })
    return {"paper_id": _first_identifier(paper, ("doi", "openalex_id", "id", "title"), default=None),
            "title": paper.get("title", "Untitled"), "url": paper.get("url"),
            "candidate_question_method": "deterministic_extractive_v1",
            "llm_interpretation_status": "not_run_api_not_configured_or_adapter_not_enabled",
            "evaluations": results}


def advanced_rerank(papers: Iterable[dict], standard: str, interpretations: list[str]) -> dict:
    """Separate advanced ranking over a copy of the loaded corpus."""
    evaluated = []
    for paper in papers:
        report = evaluate_paper(paper, standard, interpretations)
        vals = [e["paper_question_vs_interpretation"]["overall_alignment"] for e in report["evaluations"] if e["paper_question_vs_interpretation"]]
        best = max(vals, default=0.0)
        row = dict(paper)
        row["advanced_alignment_score"] = round(best, 1)
        row["advanced_alignment_report"] = report
        evaluated.append(row)
    # Preserve the pre-existing relevance tier as the primary sort key.
    evaluated.sort(key=lambda p: (p.get("rank_tier", 9), -float(p.get("advanced_alignment_score", 0)), -float(p.get("relevance_score", 0))))
    for i, p in enumerate(evaluated, 1): p["advanced_display_rank"] = i
    return {"results": evaluated, "reports": [p["advanced_alignment_report"] for p in evaluated],
            "ranking_policy": "existing_relevance_tier_first_then_advanced_alignment_then_original_relevance",
            "does_not_mutate_standard_results": True}
