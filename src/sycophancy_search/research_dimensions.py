"""Structured, multi-dimensional query planning for scholarly discovery.

The primary query is always run unchanged first. Dimension queries are separate
branches so the engine can measure coverage and relevance per research angle.
"""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class ResearchDimension:
    key: str
    label: str
    focus: str
    terms: tuple[str, ...]


# Sycophancy-in-AI taxonomy v1. Terms are retrieval hypotheses, not claims that
# every paper using a term is relevant. Verification and relevance screening
# remain mandatory downstream.
SYCOPHANCY_DIMENSIONS: tuple[ResearchDimension, ...] = (
    ResearchDimension("definitions_taxonomy", "Definitions and taxonomy", "How AI sycophancy is defined, framed and distinguished from related constructs", (
        '"AI sycophancy"', '"LLM sycophancy"', '"sycophantic behavior" language models',
        '"agreeableness" "language models"', '"social sycophancy" AI')),
    ResearchDimension("mechanisms", "Mechanisms and causes", "Why models become sycophantic and how the behavior emerges", (
        '"sycophancy" "language models" mechanism', '"user belief" "language models" agreement',
        '"conformity" "large language models"', '"preference model" sycophancy')),
    ResearchDimension("elicitation_triggers", "Triggers and elicitation", "Prompts, user pressure, framing and conversational conditions that elicit sycophancy", (
        '"sycophancy" "user pressure" AI', '"leading questions" "language models" agreement',
        '"prompting" "LLM sycophancy"', '"user stance" "language model" agreement')),
    ResearchDimension("training_alignment", "Training and alignment", "Training objectives, RLHF, preference optimization and alignment incentives", (
        '"sycophancy" RLHF', '"sycophancy" "reinforcement learning from human feedback"',
        '"preference optimization" "language model" sycophancy',
        '"reward model" sycophancy language model')),
    ResearchDimension("measurement_benchmarks", "Measurement and benchmarks", "Operational definitions, evaluation methods, datasets and benchmark design", (
        '"sycophancy" benchmark large language models', '"measuring sycophancy" AI',
        '"evaluation" "LLM sycophancy"', '"sycophancy dataset" language models')),
    ResearchDimension("mitigation", "Mitigation and interventions", "Methods to detect, reduce or prevent sycophantic model behavior", (
        '"mitigating sycophancy" language models', '"reducing sycophancy" AI',
        '"sycophancy detection" LLM', '"truthfulness" "sycophancy" mitigation')),
    ResearchDimension("outcomes_harms", "Outcomes and harms", "Effects on factual accuracy, user beliefs, trust, decisions and safety", (
        '"sycophancy" "user beliefs" AI', '"sycophancy" truthfulness language models',
        '"sycophancy" "decision making" AI', '"sycophantic" "user trust" chatbot')),
    ResearchDimension("human_ai_interaction", "Human–AI interaction", "Social dynamics, personalization, persuasion and user-model interaction", (
        '"sycophancy" "human AI interaction"', '"social" "LLM sycophancy" users',
        '"personalization" sycophancy chatbot', '"persuasion" "language model" agreement')),
    ResearchDimension("agents_multimodal", "Agents and multimodal systems", "Sycophancy in tool-using agents, multimodal models and newer model settings", (
        '"sycophancy" AI agents', '"sycophancy" multimodal language models',
        '"vision language model" sycophancy', '"conversational agent" sycophancy')),
    ResearchDimension("related_constructs", "Related constructs and contrasts", "Connections and distinctions involving agreeableness, deception, flattery, conformity and truthfulness", (
        '"sycophancy" "deception" language models', '"flattery" "large language models"',
        '"agreeableness" "AI assistants" truthfulness', '"conformity" "AI alignment"')),
    ResearchDimension("research_gaps", "Limitations and open problems", "Known limitations, unresolved questions, generalization and future research", (
        '"sycophancy" language models limitations', '"sycophancy" LLM "future work"',
        '"open problems" sycophancy AI', '"generalization" "LLM sycophancy"')),
)


GENERIC_DIMENSIONS: tuple[tuple[str, str, tuple[str, str]], ...] = (
    ("definitions_taxonomy", "Definitions and taxonomy", ("definition taxonomy", "conceptual framework terminology")),
    ("mechanisms_causes", "Mechanisms and causes", ("mechanisms causes drivers", "underlying processes explanations")),
    ("methods_evidence", "Methods and evidence", ("methodology empirical evidence", "experimental design measurements")),
    ("measurement_benchmarks", "Measurement and benchmarks", ("measurement evaluation benchmarks", "datasets metrics validation")),
    ("findings_outcomes", "Findings and outcomes", ("findings outcomes effects", "impact consequences results")),
    ("interventions_mitigation", "Interventions and mitigation", ("interventions mitigation prevention", "solutions controls improvements")),
    ("populations_contexts", "Populations and contexts", ("populations settings contexts", "users domains environments")),
    ("comparisons_alternatives", "Comparisons and alternatives", ("comparative studies alternatives", "comparisons competing explanations")),
    ("applications", "Applications and use cases", ("applications practical use cases", "deployment real world applications")),
    ("limitations_gaps", "Limitations and research gaps", ("limitations weaknesses", "research gaps future directions")),
    ("foundational_and_recent", "Foundational and recent work", ("foundational seminal prior work", "recent advances state of the art")),
)


def _topic_anchor(query: str) -> str:
    q = re.sub(r"\s+", " ", (query or "").strip())
    if not q:
        raise ValueError("query must not be empty")
    return q


def build_dimension_query_plan(query: str, variants_per_dimension: int = 2) -> list[dict[str, str]]:
    """Create bounded, topic-anchored branches; each dimension remains auditable.

    Sycophancy has a domain-specific taxonomy. Other topics use a generic
    evidence-oriented taxonomy, preventing accidental reuse of sycophancy terms.
    """
    anchor = _topic_anchor(query)
    is_sycophancy = "sycoph" in anchor.lower() and any(
        x in anchor.lower() for x in ("ai", "llm", "language model")
    )
    plan: list[dict[str, str]] = []
    if is_sycophancy:
        dimensions = [(d.key, d.label, d.focus, d.terms) for d in SYCOPHANCY_DIMENSIONS]
        for key, label, focus, terms in dimensions:
            for term in terms[:max(1, variants_per_dimension)]:
                plan.append({"dimension": key, "dimension_label": label,
                    "dimension_focus": focus, "query": term,
                    "query_type": "dimension"})
    else:
        # Quoting the original title/topic keeps generic branches anchored.
        topic = f'"{anchor}"'
        for key, label, terms in GENERIC_DIMENSIONS:
            for term in terms[:max(1, variants_per_dimension)]:
                plan.append({"dimension": key, "dimension_label": label,
                    "dimension_focus": label,
                    "query": f"{topic} {term}", "query_type": "dimension"})
    return plan

def dimension_coverage(records: list[dict]) -> dict:
    found: dict[str, set[str]] = {d.key: set() for d in SYCOPHANCY_DIMENSIONS}
    for record in records:
        for key in record.get("discovery_dimensions", []) or []:
            if key in found:
                found[key].add(str(record.get("doi") or record.get("title") or "unknown"))
    return {
        "dimensions": [
            {"key": d.key, "label": d.label, "focus": d.focus,
             "unique_records": len(found[d.key])}
            for d in SYCOPHANCY_DIMENSIONS
        ],
        "dimensions_with_records": sum(bool(v) for v in found.values()),
        "dimensions_total": len(SYCOPHANCY_DIMENSIONS),
    }
