#!/usr/bin/env python3
"""Run Formidable, and a keyword baseline, as candidates on the frozen adjudication cases.

Formidable runs through the app's own saved-collection path,
``collection_analysis.analyse_collection``: quote selection, per-study assessment,
study grouping and overlap detection, cross-study comparison and synthesis. Nothing is
tuned per case. Its output is then mapped to the shared candidate schema by the fixed
rules below, which were written before any case was run (see the mapping tables).

The mapping is part of the candidate. If it loses information Formidable had, that is a
real presentation gap and is reported as one, not repaired by hand.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmark"))

import adjudication_cases as ac  # noqa: E402
from sycophancy_search import proposition_evidence as pe  # noqa: E402
from sycophancy_search.collection_analysis import analyse_collection  # noqa: E402

COMPONENTS = ["collection_analysis.analyse_collection", "collection_analysis.select_quotes",
              "scientific_context.build_context_packet", "scientific_context.interpret_claim",
              "proposition_evidence.assess_evidence", "proposition_evidence.group_studies",
              "proposition_evidence.compare_evidence", "proposition_evidence.synthesise_proposition"]
NOT_INVOKED = ["provider search and retrieval (sources are supplied by the case)", "ranking", "LLM verifier",
               "full-text PDF extraction"]

# --- fixed mapping, Formidable -> shared schema (written before running any case) ---
CONCLUSION_TO_STATUS = {"evidence_for": "SUPPORTED", "limited_evidence_for": "ASSOCIATION_ONLY",
                        "evidence_against": "REFUTED", "conflicting_evidence": "CONTEXT_DEPENDENT",
                        "insufficient_evidence": "INSUFFICIENT_EVIDENCE"}
RELATION_TO_CLASS = {pe.GENUINE_CONTRADICTION: "DIRECT_CONTRADICTION", pe.HETEROGENEITY: "HETEROGENEITY",
                     pe.NON_REPLICATION: "NULL_VS_POSITIVE", pe.NULL_RESULT: "NULL_VS_POSITIVE",
                     pe.INCOMPATIBLE_OUTCOME: "DIFFERENT_OUTCOME", pe.SAME_STUDY: "COHORT_OVERLAP",
                     pe.INSUFFICIENT_INFORMATION: "INSUFFICIENT_EVIDENCE", pe.CONSISTENT: "INSUFFICIENT_EVIDENCE"}
SCOPE_TO_CLASS = {"population": "DIFFERENT_POPULATION", "timeframe": "DIFFERENT_TIME_HORIZON",
                  "outcome": "DIFFERENT_OUTCOME", "exposure": "DIFFERENT_ESTIMAND", "comparator": "DIFFERENT_ESTIMAND"}
# When several pairs exist, the most specific relation wins in this order.
CLASS_PRIORITY = ["COHORT_OVERLAP", "DIRECT_CONTRADICTION", "DIFFERENT_OUTCOME", "DIFFERENT_POPULATION",
                  "DIFFERENT_TIME_HORIZON", "DIFFERENT_ESTIMAND", "HETEROGENEITY", "NULL_VS_POSITIVE",
                  "INSUFFICIENT_EVIDENCE"]
DIRECTION_MAP = {"increase": "increase", "decrease": "decrease", "none_detected": "no_clear_difference"}


def _record(source: Mapping[str, Any]) -> dict[str, Any]:
    return {"id": source["source_id"], "title": source.get("title", ""), "abstract": source.get("text", ""),
            "facet": "articles", "study_design": source.get("design", "")}


def _proposition(case: Mapping[str, Any]) -> dict[str, Any]:
    p = case["proposition"]
    return {k: v for k, v in {"exposure": p["exposure"], "outcome": p["outcome"], "direction": p["direction"],
                              "comparator": p.get("comparator", ""), "population": p.get("population", "")}.items() if v}


def formidable_answer(case: Mapping[str, Any]) -> dict[str, Any]:
    analysis = analyse_collection({"records": [_record(s) for s in case["sources"]]}, _proposition(case))
    syn = analysis["synthesis"]
    paper_to_source = {ref["paper_id"]: ref["record_id"] for ref in analysis["references"]}
    evidence = syn["evidence"]
    verdict = syn.get("verdict")
    status = verdict["status"] if verdict else CONCLUSION_TO_STATUS.get(syn["conclusion"], "INSUFFICIENT_EVIDENCE")
    dirs = Counter(DIRECTION_MAP.get(e["evidence_direction"], "unclear") for e in evidence
                   if e["label"] in (pe.DIRECT_SUPPORT, pe.PARTIAL_SUPPORT, pe.CONTRADICTION, pe.NEUTRAL))
    direction = "unclear"
    if dirs:
        top = dirs.most_common()
        direction = top[0][0] if len(top) == 1 or top[0][1] > top[1][1] else "unclear"
    if verdict:
        direction = verdict["direction"]
    klass = verdict["relationship"] if verdict and case["track"] == "contradiction" else None
    if case["track"] == "contradiction" and not verdict:
        found = []
        for c in syn["comparisons"]:
            k = RELATION_TO_CLASS.get(c["relation"])
            if c["relation"] == pe.DIFFERENT_SCOPE or (c["relation"] == pe.HETEROGENEITY and c["differences"]):
                dims = [d["dimension"] for d in c["differences"] if d["dimension"] != "design"]
                k = SCOPE_TO_CLASS.get(dims[0], "HETEROGENEITY") if dims else (k or "HETEROGENEITY")
            if k:
                found.append(k)
        if syn["overlap"]["uncertain_overlaps"] or any(s["kind"] == "primary" and len(s["papers"]) > 1 for s in syn["studies"]):
            found.append("COHORT_OVERLAP")
        klass = min(found, key=CLASS_PRIORITY.index) if found else "INSUFFICIENT_EVIDENCE"

    def cite(rows):
        return [{"source_id": paper_to_source.get(e["paper_id"], e["paper_id"]), "quote": e["exact_quote"]} for e in rows if e["exact_quote"]]

    study = (evidence[0]["study"] if evidence else {}) or {}
    prof = (verdict["studies"][0]["profile"] if verdict and verdict["studies"] else {})
    return {"case_id": case["case_id"], "causal_status": status, "direction": direction, "contradiction_class": klass,
            "population": study.get("population") or "", "exposure": case["proposition"]["exposure"],
            "comparator": study.get("comparator") or "", "outcome": case["proposition"]["outcome"],
            "study_design": (prof.get("design") or study.get("design") or "").replace("_", " "),
            "supporting_evidence": cite([e for e in evidence if e["label"] in (pe.DIRECT_SUPPORT, pe.PARTIAL_SUPPORT)]),
            "contradictory_evidence": cite([e for e in evidence if e["label"] == pe.CONTRADICTION]),
            "limitations": list(syn.get("limitations", []))[:3] + [g["text"] for g in analysis["gaps"]][:3],
            "confounders": [], "confidence": {"none": "low", "low": "low", "moderate": "medium"}.get(syn["confidence"]["level"], "low"),
            "explanation": ("; ".join((verdict or {}).get("reasons", [])) + ". " + " ".join(s["text"] for s in syn["statements"]))[:900],
            "_formidable": {"conclusion": syn["conclusion"], "relations": [c["relation"] for c in syn["comparisons"]],
                            "unmatched_records": analysis["unmatched_records"]}}


# --------------------------------------------------------------------------- keyword baseline

_UP = re.compile(r"\b(increas\w*|higher|more|rose|raised|elevat\w*|greater|worsen\w*)\b", re.I)
_DOWN = re.compile(r"\b(decreas\w*|lower\w*|reduc\w*|fewer|less|fell|declin\w*|improv\w*)\b", re.I)
_NULL = re.compile(r"\b(no (?:significant|statistically significant|clear) (?:difference|effect|association)|not (?:statistically )?significant|did not differ|similar)\b", re.I)
_ASSOC = re.compile(r"\b(associat\w*|correlat\w*|linked|cohort|cross-sectional|observational|case-control)\b", re.I)
_RCT = re.compile(r"\brandomi[sz]\w*\b", re.I)


def keyword_answer(case: Mapping[str, Any]) -> dict[str, Any]:
    """Word-matching baseline: no parsing of groups, scope or uncertainty. A floor, not a competitor."""
    per = []
    for s in case["sources"]:
        t = s.get("text", "")
        d = "no_clear_difference" if _NULL.search(t) else "increase" if len(_UP.findall(t)) > len(_DOWN.findall(t)) else \
            "decrease" if _DOWN.search(t) else "unclear"
        per.append((s, d, bool(_RCT.search(t + s.get("design", ""))), bool(_ASSOC.search(t + s.get("design", "")))))
    dirs = [d for _, d, _, _ in per]
    direction = dirs[0] if len(set(dirs)) == 1 else "unclear"
    want = case["proposition"]["direction"]
    rct = any(r for _, _, r, _ in per)
    if direction == want:
        status = "SUPPORTED" if rct else "ASSOCIATION_ONLY"
    elif direction in ("increase", "decrease"):
        status = "REFUTED"
    elif "no_clear_difference" in dirs and len(set(dirs)) == 1:
        status = "INSUFFICIENT_EVIDENCE"
    else:
        status = "CONTEXT_DEPENDENT" if len(set(dirs)) > 1 else "INSUFFICIENT_EVIDENCE"
    klass = None
    if case["track"] == "contradiction":
        real = [d for d in dirs if d in ("increase", "decrease")]
        klass = ("DIRECT_CONTRADICTION" if len(set(real)) > 1 else
                 "NULL_VS_POSITIVE" if real and "no_clear_difference" in dirs else "HETEROGENEITY")
    first = lambda s: re.split(r"(?<=[.!?])\s+", s.get("text", "").strip())[-1]
    return {"case_id": case["case_id"], "causal_status": status, "direction": direction, "contradiction_class": klass,
            "population": case["proposition"].get("population", ""), "exposure": case["proposition"]["exposure"],
            "comparator": case["proposition"].get("comparator", ""), "outcome": case["proposition"]["outcome"],
            "study_design": "randomised" if rct else "", "supporting_evidence": [{"source_id": s["source_id"], "quote": first(s)} for s, *_ in per],
            "contradictory_evidence": [], "limitations": [], "confounders": [], "confidence": "low",
            "explanation": "Keyword baseline."}


# --------------------------------------------------------------------------- structured reader + adjudication

STRUCTURED_COMPONENTS = ["structured_evidence.build_tree", "structured_evidence.resolve_arms", "structured_evidence.retrieve",
                         "structured_evidence.parse_effects", "structured_evidence.gate_claim",
                         "structured_adjudication.adjudicate"]


def structured_answer(case: Mapping[str, Any], *, mode: str = "rules") -> dict[str, Any]:
    """Formidable's structured reader and rule-based adjudicator, through the app's collection path."""
    analysis = analyse_collection({"records": [_record(s) for s in case["sources"]]}, _proposition(case),
                                  structured=mode, track=case["track"])
    adj = analysis["structured_adjudication"]
    first = next((r for r in adj["readings"] if r["usable"]), adj["readings"][0] if adj["readings"] else {})
    lim = [f"{r['source_id']}: {x}" for r in adj["readings"] for x in r["exclusions"]][:6]
    return {"case_id": case["case_id"], "causal_status": adj["causal_status"], "direction": adj["direction"],
            "contradiction_class": adj["contradiction_class"], "population": case["proposition"].get("population", ""),
            "exposure": case["proposition"]["exposure"], "comparator": case["proposition"].get("comparator", ""),
            "outcome": case["proposition"]["outcome"], "study_design": first.get("design_tier", ""),
            "supporting_evidence": adj["supporting_evidence"], "contradictory_evidence": adj["contradictory_evidence"],
            "limitations": lim, "confounders": [],
            "confidence": "low" if adj["causal_status"] == "INSUFFICIENT_EVIDENCE" else "medium",
            "explanation": " ".join(adj["reasons"])[:900],
            "_structured": {"gate_mode": adj["gate_mode"], "readings": adj["readings"]}}


RUNNERS = {"formidable": (formidable_answer, "formidable-collection-analysis", COMPONENTS),
           "formidable_structured": (lambda c: structured_answer(c, mode="rules"), "formidable-structured-rules-gate",
                                     STRUCTURED_COMPONENTS),
           "formidable_structured_lgbm": (lambda c: structured_answer(c, mode="model"), "formidable-structured-lightgbm-gate",
                                          STRUCTURED_COMPONENTS),
           "keyword_baseline": (keyword_answer, "keyword-rules-v1", ["benchmark.formidable_candidate.keyword_answer"])}


def run_candidate(name: str, cases: list[dict[str, Any]], *, commit: str = "unknown") -> list[dict[str, Any]]:
    fn, model, components = RUNNERS[name]
    out = []
    for case in cases:
        if not ac.runnable(case)[0]:
            continue
        started = datetime.now(timezone.utc).isoformat()
        try:
            raw, status, err = json.dumps(fn(case), ensure_ascii=False), "ok", ""
        except Exception as exc:  # a crash is a result, recorded as such
            raw, status, err = "", "error", f"{type(exc).__name__}: {exc}"
        rec = ac.capture_record(case, name, raw, model=model, model_version=commit, status=status, error=err,
                                started_utc=started, components=components,
                                environment="local deterministic; " + ("not invoked: " + "; ".join(NOT_INVOKED) if name.startswith("formidable") else ""))
        out.append(rec)
    return out
