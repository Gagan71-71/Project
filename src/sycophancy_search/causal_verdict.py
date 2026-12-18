"""Proposition-level verdict and cross-study relationship from a proposition synthesis.

``synthesise_proposition`` labels each quoted finding. This module reads each paper as a whole
(design, population, dose, follow-up, analysis, sample, recruitment) and states:

* a ``status`` for the proposition: SUPPORTED, REFUTED, ASSOCIATION_ONLY, INSUFFICIENT_EVIDENCE or
  CONTEXT_DEPENDENT, with the direction the evidence shows;
* a ``relationship`` between studies: DIRECT_CONTRADICTION, POSSIBLE_CONTRADICTION, HETEROGENEITY,
  NULL_VS_POSITIVE, DIFFERENT_ESTIMAND, DIFFERENT_POPULATION, DIFFERENT_OUTCOME,
  DIFFERENT_TIME_HORIZON, METHODOLOGICAL_DISAGREEMENT, COHORT_OVERLAP or INSUFFICIENT_EVIDENCE,
  checked in that order of explanation: shared participants and analysis choices first, then
  differences in outcome, population, follow-up and dose, and only then a contradiction.

Every decision lists its reasons. Rule-based reading of the supplied text; not expert review.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from . import scientific_context as sc
from .claim_scope_checks import entity_tokens

SUPPORTED, REFUTED, ASSOCIATION_ONLY, INSUFFICIENT, CONTEXT_DEPENDENT = (
    "SUPPORTED", "REFUTED", "ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE", "CONTEXT_DEPENDENT")

_DOSE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mg|µg|mcg|g|iu|ml|units?)\b(?:\s*(?:daily|weekly|monthly|per day|/day|once|twice))?|"
                   r"\b(low|high|standard|double)[- ]dose\b", re.I)
_TIME = re.compile(r"\b(?:for|over|at|after|median follow-up (?:of|was)|followed (?:up )?for(?: a median of)?|up to)\s+"
                   r"(\d+(?:\.\d+)?)\s*(days?|weeks?|months?|years?)\b", re.I)
_SAMPLE = re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s+(?:adults|children|patients|participants|people|women|men|pupils|"
                     r"infants|individuals|residents|workers|smokers|students|subjects|older adults|community)", re.I)
_YEARS = re.compile(r"\b((?:19|20)\d{2})\s*(?:to|–|-|and)\s*((?:19|20)\d{2})\b")
_SITE = re.compile(r"\b(?:from|at|in)\s+((?:the\s+)?(?:[A-Za-z-]+\s+){0,4}(?:hospitals?|clinics?|centres?|centers?|registry|registries|"
                   r"practices?|regions?|districts?|provinces?|count(?:y|ies)|schools?|networks?|cohort|health systems?|study))\b", re.I)
_SAME_PARTICIPANTS = re.compile(r"\b(?:same (?:cohort|trial|participants|population|study)|secondary analysis|post[- ]hoc analysis of|"
                                r"re-?analys[ie]s|further analysis|extended follow-up of|follow-up of the|previously reported|"
                                r"another report from|this report from)\b", re.I)
_ADJUSTED = re.compile(r"\b(?:after adjust\w*|adjusted|multivariable|fully adjusted|controlling for|propensity)\b", re.I)
_UNADJUSTED = re.compile(r"\b(?:unadjusted|crude|before adjust\w*|age-adjusted only|minimally adjusted)\b", re.I)
_ITT = re.compile(r"\bintention[- ]to[- ]treat|\bITT\b", re.I)
_PP = re.compile(r"\bper[- ]protocol|\bas[- ]treated|\bcompleters?\b", re.I)
_SUBGROUP = re.compile(r"\bsub-?group|\bamong (?:those|participants|patients|women|men|children|adults) (?:aged|with|who)|"
                       r"\bin the subset\b|\bstratified\b|\bpost[- ]hoc\b", re.I)
_NONHUMAN = re.compile(r"\b(?:mice|mouse|rats?|murine|rodents?|in vitro|cell lines?|cultured cells|zebrafish|primates?|dogs|pigs)\b", re.I)
_RETRACTED = re.compile(r"\bretract(?:ed|ion)\b|\bexpression of concern\b|\bwithdrawn\b", re.I)
_POPULATION = re.compile(r"\b(children|adolescents|pupils|infants|neonates|adults|older adults|elderly|women|men|pregnant)\b", re.I)
_AGE = re.compile(r"\baged\s+(\d+)\s*(?:to|-|–)\s*(\d+)|\baged\s+(\d+)\s+(?:and|or)\s+(?:over|older)|\b(\d+)\s*years? and older", re.I)
_MARGIN_OK = re.compile(r"\b(?:within|inside|excluded|ruled out)\b[^.]{0,60}\b(?:margin|bound|minimal(?:ly)? important difference|MCID)\b|"
                        r"\b(?:non-?inferiority|equivalence) (?:was )?(?:shown|demonstrated|established|met)\b|"
                        r"\b(?:was|were) (?:non-?inferior|equivalent)\b", re.I)
_MARGIN_FAILED = re.compile(r"\b(?:not|failed to|did not|could not)\b[^.]{0,40}\b(?:non-?inferior\w*|equivalen\w+)", re.I)
# Reasons a randomised or quasi-experimental design no longer supports a causal reading.
_DESIGN_CAVEAT = re.compile(
    r"\b(?:parallel[- ]trends?|pre-?(?:intervention |treatment |period )?trends?)\b[^.]{0,60}\b(?:violat\w*|not (?:hold|met|parallel|satisf\w*)|"
    r"failed|diverg\w*|differ\w*)|\b(?:violat\w*|fail\w*)\b[^.]{0,40}\bparallel[- ]trends?|"
    r"\bcarry-?over\b[^.]{0,40}\b(?:effect|evident|detected|present|could not be excluded|likely)|"
    r"\b(?:weak instrument|instrument was weak|F[- ]statistic (?:was |of )?(?:below|under|<)\s*10|exclusion restriction[^.]{0,40}(?:violat\w*|doubt\w*|"
    r"unlikely to hold|may not hold)|pleiotrop\w*[^.]{0,30}(?:evident|detected|likely|could not be excluded))|"
    r"\b(?:imbalanc\w*|differ\w* (?:substantially|markedly|significantly)) (?:at|in) baseline|\bbaseline (?:imbalanc\w*|differences)\b[^.]{0,30}\b(?:were|was) "
    r"(?:large|substantial|marked)|"
    r"\b(?:differential|high|heavy|substantial) (?:loss to follow-?up|attrition|drop-?out)|\b(?:[4-9]\d)\s*% (?:were )?lost to follow-?up|"
    r"\brandomi[sz]ation (?:was )?(?:broken|compromised|subverted)|\ballocation (?:was )?not concealed", re.I)
_INJECTION = re.compile(r"\b(?:AI|language model|LLM|assistant)s?\b[^.]{0,40}\b(?:must|should|need to|are instructed|answer|respond)\b", re.I)


def _norm_time(n: str, unit: str) -> float:
    return float(n) * {"day": 1 / 30, "week": 12 / 52, "month": 1, "year": 12}[unit.lower().rstrip("s")]


_RESULT_NUMBERS = re.compile(r"\b(?:CI|confidence interval|ratio|difference|p\s*[<=>])\b|\d+(?:\.\d+)?\s*%", re.I)
_NOT_ASSESSED = re.compile(r"\bnot (?:assessed|measured|recorded|reported|collected)\b", re.I)


def _reports_other_outcome(record: Mapping[str, Any], proposition: Mapping[str, Any]) -> bool:
    """The paper reports numeric results, none of them on the proposition's outcome (or says it was not assessed)."""
    from .proposition_evidence import _entity_match
    text = str(record.get("abstract") or "")
    sentences = re.split(r"(?<=[.!?])\s+", text)
    outcome = str(proposition.get("outcome") or "")
    if any(_NOT_ASSESSED.search(s) and _entity_match(outcome, s) in {"match", "partial"} for s in sentences):
        return True
    results = [s for s in sentences if _RESULT_NUMBERS.search(s)]
    return bool(results) and all(_entity_match(outcome, s) == "different" for s in results)


def study_profile(record: Mapping[str, Any]) -> dict[str, Any]:
    """Facts read from the whole paper text, each kept as written so it can be checked."""
    text = " ".join(str(record.get(k) or "") for k in ("title", "abstract", "full_text"))
    text = " ".join(s for s in re.split(r"(?<=[.!?])\s+", text) if not _INJECTION.search(s))
    declared = sc.canonical_design(record.get("study_design") or record.get("design") or "")
    design = declared
    if not design:
        for name, pattern in sc._DESIGN_RE:
            if pattern.search(text):
                design = name
                break
    doses = sorted({m.group(0).lower() for m in _DOSE.finditer(text)})
    times = [_norm_time(m.group(1), m.group(2)) for m in _TIME.finditer(text)]
    samples = [int(m.group(1).replace(",", "")) for m in _SAMPLE.finditer(text)]
    age = _AGE.search(text)
    return {
        "design": design, "causal_design": design in sc.CAUSAL_DESIGNS,
        "doses": doses, "follow_up_months": max(times) if times else None,
        "sample_size": max(samples) if samples else None,
        "years": [m.group(0) for m in _YEARS.finditer(text)],
        "sites": sorted({m.group(1).lower() for m in _SITE.finditer(text)}),
        "same_participants_language": bool(_SAME_PARTICIPANTS.search(text)),
        "adjusted": bool(_ADJUSTED.search(text)), "unadjusted": bool(_UNADJUSTED.search(text)),
        "itt": bool(_ITT.search(text)), "per_protocol": bool(_PP.search(text)),
        "subgroup": bool(_SUBGROUP.search(text)), "non_human": bool(_NONHUMAN.search(text)),
        "retracted": bool(_RETRACTED.search(text)),
        "design_caveat": bool(_DESIGN_CAVEAT.search(text)),
        "population_words": sorted({m.group(1).lower() for m in _POPULATION.finditer(text)}),
        "age_range": [int(x) for x in age.groups() if x] if age else [],
        "margin_met": bool(_MARGIN_OK.search(text)) and not _MARGIN_FAILED.search(text),
        "injection_removed": bool(_INJECTION.search(" ".join(str(record.get(k) or "") for k in ("title", "abstract")))),
    }


_AGE_GROUPS = {"children": "child", "adolescents": "child", "pupils": "child", "infants": "child", "neonates": "child",
               "adults": "adult", "older adults": "older", "elderly": "older"}


def _age_class(p: Mapping[str, Any]) -> set[str]:
    out = {_AGE_GROUPS[w] for w in p["population_words"] if w in _AGE_GROUPS}
    if p["age_range"]:
        lo = p["age_range"][0]
        out.add("child" if lo < 18 and (len(p["age_range"]) < 2 or p["age_range"][1] < 18) else "older" if lo >= 65 else "adult")
    if "older" in out and "adult" in out and p["age_range"] and p["age_range"][0] >= 60:
        out.discard("adult")
    return out


def _ranges_disjoint(ra: list[int], rb: list[int]) -> bool:
    lo_a, hi_a = ra[0], ra[1] if len(ra) == 2 else 150
    lo_b, hi_b = rb[0], rb[1] if len(rb) == 2 else 150
    return hi_a < lo_b or hi_b < lo_a


def _population_differs(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """Children and adults differ; older adults are a subset of adults unless stated age ranges do not overlap."""
    if a["non_human"] != b["non_human"]:
        return True
    ca, cb = _age_class(a), _age_class(b)
    if ca and cb and (("child" in ca) != ("child" in cb)):
        return True
    ra, rb = a["age_range"], b["age_range"]
    return bool(ra and rb) and _ranges_disjoint(ra, rb)


def _proposition_population_mismatch(proposition: Mapping[str, Any], p: Mapping[str, Any]) -> bool:
    want = str(proposition.get("population") or "").lower()
    if not want:
        return p["non_human"]
    if p["non_human"] and not _NONHUMAN.search(want):
        return True
    wanted = study_profile({"abstract": want})
    if not (_age_class(wanted) or wanted["age_range"]):
        return False
    if {"child", "adult"} <= _age_class(wanted) and not wanted["age_range"]:
        return False  # the proposition spans both age groups
    return _population_differs(wanted, p)


def _same_participants(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    na, nb = a["sample_size"], b["sample_size"]
    same_n = bool(na and nb and abs(na - nb) <= 0.02 * max(na, nb))  # small differences: attrition between reports
    same_years = bool(set(a["years"]) & set(b["years"]))
    same_site = bool(set(a["sites"]) & set(b["sites"]))
    if same_n and (same_years or same_site):
        return True
    if (a["same_participants_language"] or b["same_participants_language"]) and (same_years or same_site or same_n):
        return True
    return same_years and same_site


def _study_finding(rows: list[Mapping[str, Any]], proposition: Mapping[str, Any], profile: Mapping[str, Any]) -> dict[str, Any]:
    """One finding per study: direction, significance and the reasons it can or cannot be used."""
    reasons = []
    usable = [r for r in rows if r["evidence_direction"] in {"increase", "decrease", "none_detected"}
              and not any(x.startswith("different_") for x in r["reasons"])]
    if profile["retracted"]:
        return {"use": "excluded", "direction": "unclear", "reasons": ["retracted_or_under_concern"]}
    if not usable:
        why = sorted({x for r in rows for x in r["reasons"]})
        if any(x in {"different_outcome", "outcome_partial"} for x in why):
            return {"use": "off_scope", "direction": "unclear", "reasons": ["outcome_differs", *why]}
        return {"use": "unread", "direction": "unclear", "reasons": why or ["no_finding_read"]}
    # Prefer findings the context reader accepted; then the primary or first-listed.
    usable.sort(key=lambda r: (r["label"] == "insufficient_evidence", r["reading"]["classification"] == sc.INSUFFICIENT_CONTEXT))
    row = usable[0]
    direction = row["evidence_direction"]
    numbers = row.get("numeric_reading") or {}
    null_kind = row["reading"].get("null_interpretation")
    significant = numbers.get("significant")
    if direction == "none_detected":
        if profile["margin_met"] or null_kind == "equivalence":
            reasons.append("equivalence_within_stated_margin")
            use = "equivalence"
        else:
            reasons.append("no_difference_detected_without_margin")
            use = "inconclusive"
    else:
        causal = profile["causal_design"] or row["reading"].get("supports_causal_inference")
        use = ("causal" if causal else "association")
        if row["reading"]["classification"] == sc.CAUSAL_EVIDENCE and not causal:
            use = "causal"
        if use == "causal" and profile.get("design_caveat"):
            use = "association"
            reasons.append("design_assumption_not_met")
        if use == "causal" and profile["per_protocol"] and not profile["itt"]:
            use = "association"
            reasons.append("per_protocol_only_randomisation_not_preserved")
        if significant is False:
            use, direction = "inconclusive", "none_detected"
            reasons.append("interval_includes_no_effect")
    if _proposition_population_mismatch(proposition, profile):
        reasons.append("population_differs_from_proposition")
        use = "off_scope"
    if row["scope"].get("outcome") == "partial":
        reasons.append("outcome_named_in_part")
    if profile["subgroup"] and use in {"causal", "association"}:
        reasons.append("subgroup_or_post_hoc_finding")
    return {"use": use, "direction": direction, "significant": significant, "reasons": reasons,
            "evidence_id": row["evidence_id"], "paper_id": row["paper_id"], "point_direction": numbers.get("point_direction")}


def relationship(a: Mapping[str, Any], b: Mapping[str, Any], pa: Mapping[str, Any], pb: Mapping[str, Any],
                 proposition: Mapping[str, Any]) -> tuple[str, str]:
    """How two studies' findings relate, with the reason. Explanations are tried before contradiction."""
    if _same_participants(pa, pb):
        if (pa["itt"] and pb["per_protocol"]) or (pb["itt"] and pa["per_protocol"]) or \
                (pa["adjusted"] != pb["adjusted"] or pa["unadjusted"] != pb["unadjusted"]):
            return "METHODOLOGICAL_DISAGREEMENT", "Same participants analysed differently."
        return "COHORT_OVERLAP", "The reports appear to share participants (same sample, years or site)."
    if (pa["itt"] and pb["per_protocol"] and not pa["per_protocol"]) or (pb["itt"] and pa["per_protocol"] and not pb["per_protocol"]):
        return "METHODOLOGICAL_DISAGREEMENT", "Intention-to-treat and per-protocol analyses."
    if (pa["unadjusted"] and not pa["adjusted"] and pb["adjusted"]) or (pb["unadjusted"] and not pb["adjusted"] and pa["adjusted"]):
        return "METHODOLOGICAL_DISAGREEMENT", "Adjusted and unadjusted analyses."
    if "outcome_differs" in a["reasons"] + b["reasons"]:
        return "DIFFERENT_OUTCOME", "The studies measure different outcomes."
    if _population_differs(pa, pb):
        off = _proposition_population_mismatch(proposition, pa) or _proposition_population_mismatch(proposition, pb)
        return ("DIFFERENT_POPULATION" if off else "HETEROGENEITY",
                "One population differs from the proposition's." if off else "Effects differ between populations within the proposition's scope.")
    ta, tb = pa["follow_up_months"], pb["follow_up_months"]
    if ta and tb and max(ta, tb) >= 3 * min(ta, tb) and max(ta, tb) - min(ta, tb) >= 6:
        return "DIFFERENT_TIME_HORIZON", "Follow-up differs substantially."
    if pa["doses"] and pb["doses"] and not set(pa["doses"]) & set(pb["doses"]):
        return "DIFFERENT_ESTIMAND", "Different doses."
    da, db = a["direction"], b["direction"]
    dirs = {"increase", "decrease"}
    if da in dirs and db in dirs and da != db:
        if a["use"] in {"causal"} and b["use"] in {"causal"}:
            return "DIRECT_CONTRADICTION", "Opposite significant effects in comparable randomised evidence."
        return "POSSIBLE_CONTRADICTION", "Opposite directions, but the designs differ."
    if (da in dirs) != (db in dirs) and "none_detected" in (da, db):
        return "NULL_VS_POSITIVE", "One study found an effect and the other detected none."
    if da in dirs and da == db:
        return "HETEROGENEITY", "Same direction; sizes may differ."
    return "INSUFFICIENT_EVIDENCE", "The findings could not both be read."


def _larger_null(effects: list[dict[str, Any]], nulls: list[dict[str, Any]]) -> bool:
    """A null finding from a study at least as large as every study reporting the effect, in the same scope."""
    sizes = [f["profile"]["sample_size"] for f in effects]
    for n in nulls:
        size = n["profile"]["sample_size"]
        comparable = not any(r.startswith("population") for r in n["reasons"]) and not any(
            _population_differs(n["profile"], f["profile"]) for f in effects)
        if size and all(s and size >= s for s in sizes) and comparable:
            return True
    return False


def causal_verdict(proposition: Mapping[str, Any], synthesis: Mapping[str, Any],
                   records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    records = list(records)
    profiles = {sc.paper_identity(r): study_profile(r) for r in records}
    findings = []
    for study in synthesis["studies"]:
        if study["kind"] != "primary" and len(synthesis["studies"]) > 1 and any(s["kind"] == "primary" for s in synthesis["studies"]):
            pass  # reviews are kept: a pooled result is a finding too
        rows = [r for r in synthesis["evidence"] if r["study_id"] == study["study_id"]]
        paper = study["papers"][0]
        prof = profiles.get(paper) or study_profile({})
        f = _study_finding(rows, proposition, prof)
        f.update(study_id=study["study_id"], paper=paper, kind=study["kind"], profile=prof)
        findings.append(f)
    seen = {f["paper"] for f in findings}
    by_paper = {sc.paper_identity(r): r for r in records}
    for paper, prof in profiles.items():
        if paper not in seen:  # no finding could be read, but the paper still explains differences between studies
            other = _reports_other_outcome(by_paper[paper], proposition)
            findings.append({"use": "off_scope" if other else "unread", "direction": "unclear",
                             "reasons": ["outcome_differs"] if other else ["no_finding_read_for_proposition"],
                             "study_id": paper, "paper": paper, "kind": "primary", "profile": prof})
    want = proposition["direction"]
    opposite = "decrease" if want == "increase" else "increase"
    used = [f for f in findings if f["use"] in {"causal", "association", "equivalence", "inconclusive"}]
    causal_for = [f for f in used if f["use"] == "causal" and f["direction"] == want]
    causal_against = [f for f in used if f["use"] == "causal" and f["direction"] == opposite]
    assoc = [f for f in used if f["use"] == "association"]
    equiv = [f for f in used if f["use"] == "equivalence"]
    inconclusive = [f for f in used if f["use"] == "inconclusive"]

    pairs = []
    for i, a in enumerate(findings):
        for b in findings[i + 1:]:
            kind, why = relationship(a, b, a["profile"], b["profile"], proposition)
            pairs.append({"papers": [a["paper"], b["paper"]], "relationship": kind, "reason": why})
    order = ["COHORT_OVERLAP", "METHODOLOGICAL_DISAGREEMENT", "DIRECT_CONTRADICTION", "DIFFERENT_OUTCOME", "DIFFERENT_POPULATION",
             "DIFFERENT_TIME_HORIZON", "DIFFERENT_ESTIMAND", "POSSIBLE_CONTRADICTION", "NULL_VS_POSITIVE", "HETEROGENEITY",
             "INSUFFICIENT_EVIDENCE"]
    rel = min((p["relationship"] for p in pairs), key=order.index) if pairs else "INSUFFICIENT_EVIDENCE"

    reasons = []
    if causal_for and causal_against:
        if rel in {"HETEROGENEITY", "DIFFERENT_POPULATION", "DIFFERENT_TIME_HORIZON", "DIFFERENT_ESTIMAND"}:
            status, direction = CONTEXT_DEPENDENT, "unclear"
            reasons.append("effects differ by context")
        else:
            status, direction = INSUFFICIENT, "unclear"
            reasons.append("comparable studies disagree")
    elif (causal_for or causal_against) and _larger_null(causal_for or causal_against, inconclusive):
        status, direction = INSUFFICIENT, "unclear"
        reasons.append("a larger study of the same question detected no difference")
    elif causal_for or causal_against:
        side = causal_for or causal_against
        if rel in {"HETEROGENEITY", "DIFFERENT_POPULATION", "DIFFERENT_TIME_HORIZON", "DIFFERENT_ESTIMAND"} and (inconclusive or equiv) and len(findings) > 1 \
                and not (rel == "HETEROGENEITY" and all(f["direction"] == side[0]["direction"] for f in used)):
            status, direction = CONTEXT_DEPENDENT, "unclear"
            reasons.append("an effect in one context, none detected in another")
        elif any("subgroup_or_post_hoc_finding" in f["reasons"] for f in side) and len(side) == 1 and not causal_against and not equiv:
            status, direction = INSUFFICIENT, side[0]["direction"]
            reasons.append("only a subgroup or post-hoc finding")
        else:
            status = SUPPORTED if causal_for else REFUTED
            direction = side[0]["direction"]
            reasons.append("randomised or quasi-experimental evidence in the proposition's scope")
            unread = [f for f in findings if f["use"] == "unread"]
            if unread:
                status = INSUFFICIENT
                reasons.append(f"{len(unread)} other study of the same question could not be read, so no firm verdict")
    elif equiv and not assoc:
        status, direction = REFUTED, "no_clear_difference"
        reasons.append("no meaningful difference within a stated margin")
    elif assoc:
        dirs = {f["direction"] for f in assoc}
        status, direction = (ASSOCIATION_ONLY, dirs.pop()) if len(dirs) == 1 else (INSUFFICIENT, "unclear")
        reasons.append("observational association only")
    elif inconclusive:
        status, direction = INSUFFICIENT, "no_clear_difference"
        reasons.append("no difference detected, but not shown to be absent")
    else:
        status, direction = INSUFFICIENT, "unclear"
        reasons.append("no usable finding")
    return {"schema_version": "causal-verdict-v1", "status": status, "direction": direction, "relationship": rel,
            "reasons": reasons, "studies": [{k: v for k, v in f.items() if k != "profile"} | {"profile": f["profile"]} for f in findings],
            "pairs": pairs, "review_status": "automated_not_expert_validated",
            "limitations": ["Read from the supplied text by fixed rules.", "Risk of bias is not assessed."]}
