"""Design-aware risk-of-bias tool routing; this module does not issue appraisal judgments.

Tool selection is intentionally narrow. It routes intervention-effect questions
to established frameworks where the study design is explicit and abstains for
designs/question types that are not covered by this routing layer.
"""
from __future__ import annotations

from typing import Any


ROB2_URL = "https://www.cochrane.org/learn/courses-and-resources/cochrane-methodology/risk-bias/about-risk-bias-2-rob-2"
ROBINS_I_URL = "https://www.cochrane.org/authors/handbooks-and-manuals/handbook/current/chapter-25"


def recommend_risk_of_bias_framework(
    design: str | None, *, question_type: str = "intervention_effect"
) -> dict[str, Any]:
    """Recommend a framework, not a risk judgement, from explicit design metadata."""
    raw = str(design or "").strip()
    normalized = " ".join(raw.casefold().replace("-", " ").replace("_", " ").split())
    question = str(question_type or "").strip().casefold()
    if not raw or normalized in {"unknown", "not reported", "unclear"}:
        return {
            "status": "insufficient_design_information",
            "framework": None,
            "reason": "The extracted study design is missing or unclear; do not infer an appraisal tool.",
            "human_review_required": True,
        }
    if question not in {"intervention_effect", "intervention effectiveness"}:
        return {
            "status": "framework_not_routed",
            "framework": None,
            "reason": "This routing rule covers intervention-effect questions only.",
            "human_review_required": True,
        }
    is_nonrandomized = any(term in normalized for term in (
        "non randomized", "non randomised", "observational", "cohort",
        "case control", "controlled before after", "interrupted time series",
    ))
    if not is_nonrandomized and ("randomized" in normalized or "randomised" in normalized or normalized == "rct"):
        variant = "cluster" if "cluster" in normalized else "crossover" if "cross over" in normalized or "crossover" in normalized else "standard"
        return {
            "status": "framework_recommended",
            "framework": "RoB 2",
            "variant": variant,
            "assessment_unit": "specific result/outcome, not a single whole-trial label",
            "reason": "Cochrane recommends RoB 2 for randomized trials; cluster and crossover trials have tailored variants.",
            "guidance_url": ROB2_URL,
            "human_review_required": True,
        }
    nonrandomized_intervention_terms = (
        "non randomized", "non randomised", "observational", "cohort",
        "case control", "controlled before after", "interrupted time series",
    )
    if any(term in normalized for term in nonrandomized_intervention_terms):
        return {
            "status": "framework_recommended",
            "framework": "ROBINS-I",
            "variant": "comparative non-randomized intervention study",
            "assessment_unit": "specified intervention effect against a target-trial framework",
            "reason": "Cochrane recommends ROBINS-I for non-randomized studies of interventions; reviewers must define the target trial and important confounding domains.",
            "guidance_url": ROBINS_I_URL,
            "human_review_required": True,
        }
    return {
        "status": "framework_not_routed",
        "framework": None,
        "reason": "This design is outside the supported RoB 2 / ROBINS-I routing rules. Select a design-appropriate instrument and protocol before appraisal.",
        "human_review_required": True,
    }
