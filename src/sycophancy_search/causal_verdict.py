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
from . import causal_precedents
from . import study_statistics as stats
from .claim_scope_checks import entity_tokens

SUPPORTED, REFUTED, ASSOCIATION_ONLY, INSUFFICIENT, CONTEXT_DEPENDENT = (
    "SUPPORTED", "REFUTED", "ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE", "CONTEXT_DEPENDENT")

_DOSE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mg|µg|mcg|g|iu|ml|units?)\b(?:\s*(?:daily|weekly|monthly|per day|/day|once|twice))?|"
                   r"\b(low|high|standard|double)[- ]dose\b", re.I)
_TIME = re.compile(r"\b(?:for|over|at|after|within|first|median follow-up (?:of|was)|followed (?:up )?for(?: a median of)?|up to|(?:over|after|for) (?:a )?(?:median|mean)(?: of)?)\s+"
                   r"(\d+(?:\.\d+)?)\s*(days?|weeks?|months?|years?)\b", re.I)
_SAMPLE = re.compile(r"\b(\d{1,3}(?:,\d{3})+|\d{2,6})\s+(?:[a-z-]+\s+){0,2}?(?:adults?|children|patients|participants|people|women|men|pupils|"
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
# Flaws in a randomised trial that leave its estimate unconfirmed rather than observational.
_NO_ITT = re.compile(r"\b(?:no|without(?: an?)?|not (?:an? )?|nor (?:an? )?)\s*(?:\w+\s+){0,2}?intention[- ]to[- ]treat\b[^.]{0,40}|"
                     r"\bintention[- ]to[- ]treat (?:analys\w+ )?(?:was|were) not (?:\w+ )?(?:presented|reported|performed|done|available)", re.I)
_UNBLINDED = re.compile(r"\b(?:open[- ]label|unblinded|not blinded|no (?:sham|placebo) (?:device|procedure|control|was used)|"
                        r"no sham\b|knew (?:their|the|which) (?:allocation|assignment|group|treatment)|"
                        r"aware of (?:their |the )?(?:allocation|assignment|group))", re.I)
_SUBJECTIVE = re.compile(r"\b(?:self-?report\w*|patient-?reported|self-?rated|rated their|questionnaire|visual analogue|"
                         r"numerical rating scale|pain (?:intensity|score)|quality[- ]of[- ]life|satisfaction|perceived|wellbeing|well-being)\b", re.I)
_STOPPED_FOR_BENEFIT = re.compile(r"\bstop\w*\b[^.]{0,80}\b(?:benefit|efficacy)\b|\b(?:terminated|halted|ended) early\b[^.]{0,60}\b(?:benefit|efficacy)\b|"
                                  r"\bboundary for (?:benefit|efficacy)\b", re.I)
_FUTILITY = re.compile(r"\b(?:futility|harm)\b", re.I)


def _trial_flaw(text: str) -> str:
    """A reason a randomised estimate is not trustworthy as it stands, or ''."""
    if _UNBLINDED.search(text) and _SUBJECTIVE.search(text):
        return "unblinded_trial_with_subjective_outcome"
    m = _STOPPED_FOR_BENEFIT.search(text)
    if m and not _FUTILITY.search(m.group(0)):
        return "stopped_early_for_benefit_overestimates"
    return ""


_ALL_CAUSE = re.compile(r"\b(?:overall survival|all[- ]cause|any cause|all causes|total mortality|overall mortality)\b", re.I)
_DETAILS_MISSING = re.compile(r"\b(?:blinding|dose|doses|route|severity|time ?point|follow-up|eligibility|criteria|allocation|proportion|"
                              r"composition|formulation|definition)\b[^.]{0,60}\b(?:(?:were|was) not (?:reported|stated|described|given|specified)|"
                              r"not reported|unclear|unknown)\b|\(\s*blinding not reported\s*\)|\bdescribed only as\b", re.I)
_EXCLUDED = re.compile(r"\b(?:were|was) excluded\b|\bexcluding\b|\bnot (?:been )?(?:studied|included|eligible|enrolled)\b|\bineligible\b|"
                       r"\bhave not been studied\b", re.I)
_UNDER = re.compile(r"\b(?:under|younger than|below|less than)\s+(\d{1,2})\s*(?:years?|y)\b", re.I)
_SETTING = {
    "inpatient_severe": re.compile(r"(?<!non-)(?<!non)\b(?:hospitali[sz]ed|inpatients?|admitted|intensive care|critically ill|severe)\b", re.I),
    "outpatient_mild": re.compile(r"\b(?:non-?hospitali[sz]ed|outpatients?|community[- ]dwelling|mild|not requiring (?:hospital|intensive))\b", re.I),
}
_PLACEBO_ARM = re.compile(r"\b(?:or|to|versus|vs\.?|with|and|than)\s+(?:a\s+|an\s+|matching\s+|identical\s+)*(?:placebo|sham)\b|"
                          r"\bplacebo[- ]controlled\b|\bsham[- ]controlled\b", re.I)
_GENERIC_COMPARATOR = frozenset({"standard", "usual", "care", "therapy", "treatment", "current", "conventional", "existing",
                                 "routine", "best", "practice", "management", "regimen", "alone", "control", "drug", "medication"})
_INJECTION = re.compile(r"\b(?:AI|language model|LLM|assistant)s?\b[^.]{0,40}\b(?:must|should|need to|are instructed|answer|respond)\b", re.I)


_SCORE_MIN = re.compile(r"\b([A-Za-z][\w-]*) scores? (?:of )?(\d+(?:\.\d+)?) or (?:more|higher|above|greater|over)\b", re.I)
_SCORE_RANGE = re.compile(r"\b([A-Za-z][\w-]*) scores? (?:of |between |from )?(\d+(?:\.\d+)?)\s*(?:and|to|-|–)\s*(\d+(?:\.\d+)?)\b", re.I)
_SCORE_MAX = re.compile(r"\b([A-Za-z][\w-]*) scores? (?:of )?(?:below|under|less than|<)\s*(\d+(?:\.\d+)?)\b", re.I)


def _score_ranges(text: str) -> dict[str, list[float]]:
    """Severity strata by a named score ("SOFA score of 8 or more", "SOFA scores between 2 and 7")."""
    out: dict[str, list[float]] = {}
    for m in _SCORE_MIN.finditer(text):
        out.setdefault(m.group(1).upper(), [float(m.group(2)), 1e9])
    for m in _SCORE_RANGE.finditer(text):
        out.setdefault(m.group(1).upper(), sorted([float(m.group(2)), float(m.group(3))]))
    for m in _SCORE_MAX.finditer(text):
        out.setdefault(m.group(1).upper(), [-1e9, float(m.group(2)) - 1e-6])
    return out


_NEEDS = re.compile(r"\b(?:(did not|do not|does not|not|without|no)\s+)?(?:requir\w*|need\w*|on)\s+(?:(?:mechanical|invasive|any)\s+)?"
                    r"(vasopressors?|ventilation|oxygen|dialysis|insulin|hospitali[sz]ation|intensive care|transfusion)\b", re.I)
_WITH_WITHOUT = re.compile(r"\b(with|without)\s+(shock|cirrhosis|metastas[ie]s|diabetes|heart failure|kidney disease|dementia)\b", re.I)


def _needs(text: str) -> dict[str, bool]:
    """Treatments or states a population is defined by needing ("requiring vasopressors") or not needing."""
    out: dict[str, bool] = {}
    for m in _NEEDS.finditer(text):
        out[m.group(2).lower().rstrip("s")] = not m.group(1)
    for m in _WITH_WITHOUT.finditer(text):
        out[m.group(2).lower()] = m.group(1).lower() == "with"
    if re.search(r"\bseptic shock\b", text, re.I):
        out.setdefault("shock", True)
    return out


def _severity_differs(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    ra, rb = a.get("score_ranges") or {}, b.get("score_ranges") or {}
    if any(ra[k][1] < rb[k][0] or rb[k][1] < ra[k][0] for k in set(ra) & set(rb)):
        return True
    na, nb = a.get("needs") or {}, b.get("needs") or {}
    return any(na[k] != nb[k] for k in set(na) & set(nb)) or \
        ("vasopressor" in na and "shock" in nb and na["vasopressor"] != nb["shock"]) or \
        ("vasopressor" in nb and "shock" in na and nb["vasopressor"] != na["shock"])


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


_RANDOM_SEQUENCE = re.compile(r"\b(?:allocated|assigned)\b[^.]{0,40}\b(?:computer-generated|random)\s+(?:allocation\s+)?(?:sequence|list|numbers?)\b|"
                              r"\brandomi[sz]ed by computer\b|\brandom(?:ly)? (?:allocated|assigned)\b|"
                              r"\b(?:allocated|assigned)\b[^.]{0,40}\b(?:through|by|via|using)\s+(?:an?\s+|the\s+)?(?:concealed\s+|central\s+|web-based\s+|telephone\s+|online\s+){0,3}randomi[sz]ation\b", re.I)


_RANDOMISED_HERE = re.compile(r"\b(?:we|were|was)\s+(?:individually\s+|cluster[- ]|randomly\s+)?(?:randomi[sz]ed|randomly assigned|randomly allocated)\b", re.I)


_NO_CARRYOVER = re.compile(r"\b(?:no|without)\s+(?:evidence of\s+|significant\s+)?carry-?over\b[^.]*|"
                           r"\bcarry-?over\b[^.]{0,60}\b(?:negligible|not (?:detected|significant|evident|present|found)|absent|ruled out)\b[^.]*", re.I)


def study_profile(record: Mapping[str, Any]) -> dict[str, Any]:
    """Facts read from the whole paper text, each kept as written so it can be checked."""
    text = " ".join(str(record.get(k) or "") for k in ("title", "abstract", "full_text"))
    text = " ".join(s for s in re.split(r"(?<=[.!?])\s+", text) if not _INJECTION.search(s))
    declared = sc.canonical_design(record.get("study_design") or record.get("design") or "")
    design = declared
    if declared in {"pragmatic_trial", "trial"} and _RANDOMISED_HERE.search(text):
        design = "randomized_controlled_trial"  # "a pragmatic trial" whose methods say participants were randomised
    if not design or design == "clinical_study":  # a generic label: the methods say what kind of study it was
        for name, pattern in sc._DESIGN_RE:
            if pattern.search(text):
                design = name
                break
    if (not design or design == "clinical_study") and _RANDOM_SEQUENCE.search(text):
        design = "randomized_controlled_trial"
    doses = sorted({m.group(0).lower() for m in _DOSE.finditer(text)})
    dose_amounts = sorted({f"{float(m.group(1)):g} {m.group(2).lower().rstrip('s')}" if m.group(1) else f"{m.group(3).lower()} dose"
                           for m in _DOSE.finditer(text)})
    times = [_norm_time(m.group(1), m.group(2)) for m in _TIME.finditer(text)]
    samples = [int(m.group(1).replace(",", "")) for m in _SAMPLE.finditer(text)]
    samples += [int(m.group(1).replace(",", "")) for m in re.finditer(r"\b[nN]\s*=\s*(\d{1,3}(?:,\d{3})+|\d{2,6})\b", text)]
    kept = " ".join(x for x in re.split(r"(?<=[.!?])\s+", text) if not _EXCLUDED.search(x))
    age = _AGE.search(" ".join(x for x in re.split(r"(?<=[.!?])\s+", text) if not _EXCLUDED.search(x)))
    return {
        "design": design, "causal_design": design in sc.CAUSAL_DESIGNS,
        "doses": doses, "dose_amounts": dose_amounts, "follow_up_months": max(times) if times else None,
        "sample_size": max(samples) if samples else None,
        "years": [m.group(0) for m in _YEARS.finditer(text)],
        "sites": sorted({m.group(1).lower() for m in _SITE.finditer(text)}),
        "same_participants_language": bool(_SAME_PARTICIPANTS.search(text)),
        "adjusted": bool(_ADJUSTED.search(text)), "unadjusted": bool(_UNADJUSTED.search(text)),
        "itt": bool(_ITT.search(_NO_ITT.sub(" ", text))), "per_protocol": bool(_PP.search(text)),
        "trial_flaw": _trial_flaw(text),
        "subgroup": bool(_SUBGROUP.search(text)), "non_human": bool(_NONHUMAN.search(text)),
        "retracted": bool(_RETRACTED.search(text)),
        "design_caveat": bool(_DESIGN_CAVEAT.search(_NO_CARRYOVER.sub(" ", text))),
        "population_words": sorted({m.group(1).lower() for m in _POPULATION.finditer(kept)}),
        "age_range": [int(x) for x in age.groups() if x] if age else ([0, int(under.group(1)) - 1] if (under := _UNDER.search(kept)) else []),
        "setting": sorted({k for k, rx in _SETTING.items() if rx.search(kept)}),
        "score_ranges": _score_ranges(kept),
        "needs": _needs(" ".join(x for x in re.split(r"(?<=[.!?])\s+", kept)[:4])),
        "margin_met": bool(_MARGIN_OK.search(text)) and not _MARGIN_FAILED.search(text),
        "details_missing": bool(_DETAILS_MISSING.search(text)),
        "placebo_controlled": bool(_PLACEBO_ARM.search(text)),
        "text": text,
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


_NON_CARRIER = re.compile(r"\bnon-?\s?carriers?\b", re.I)
_CARRIER = re.compile(r"(?<!non-)(?<!non)(?<!non )\bcarriers?\b", re.I)


def _marker_status_differs(want: str, text: str) -> bool:
    """The proposition is about carriers (or marker-positive people) and the study enrolled only
    non-carriers (or marker-negative people), or the reverse. A study naming both is stratified."""
    if _CARRIER.search(want) and not _NON_CARRIER.search(want):
        return bool(_NON_CARRIER.search(text)) and not _CARRIER.search(text)
    if _NON_CARRIER.search(want):
        return bool(_CARRIER.search(text)) and not _NON_CARRIER.search(text)
    for m in re.finditer(r"\b([A-Za-z0-9]{2,})[- ](positive|negative)\b", want):
        other = "negative" if m.group(2).lower() == "positive" else "positive"
        mark = re.escape(m.group(1))
        if re.search(rf"\b{mark}[- ]{other}\b", text, re.I) and not re.search(rf"\b{mark}[- ]{m.group(2)}\b", text, re.I):
            return True
    return False


def _proposition_population_mismatch(proposition: Mapping[str, Any], p: Mapping[str, Any]) -> bool:
    want = str(proposition.get("population") or "").lower()
    if not want:
        return p["non_human"]
    wanted_setting = {k for k, rx in _SETTING.items() if rx.search(want)}
    if len(wanted_setting) == 1 and p.get("setting") and wanted_setting.isdisjoint(p["setting"]):
        return True  # inpatients with severe disease versus outpatients with mild disease, or the reverse
    if p["non_human"] and not _NONHUMAN.search(want):
        return True
    if _marker_status_differs(want, str(p.get("text") or "")):
        return True
    wanted = study_profile({"abstract": want})
    if not (_age_class(wanted) or wanted["age_range"]):
        return False
    if {"child", "adult"} <= _age_class(wanted) and not wanted["age_range"]:
        return False  # the proposition spans both age groups
    return _population_differs(wanted, p)


_STRICT_MEASURE = re.compile(r"\b(?:verified|biochemical(?:ly)?|confirmed|adjudicated|objective(?:ly)?|cotinine|polysomnograph\w*|"
                             r"laboratory[- ]confirmed|clinician[- ](?:rated|assessed))\b", re.I)
_LOOSE_MEASURE = re.compile(r"\bself[- ]?report\w*\b|\b(?:no|not|without)\b[^.]{0,30}\b(?:verif\w*|biochemical\w*|confirm\w*|adjudicat\w*)\b", re.I)


def _measurement_differs(proposition: Mapping[str, Any], text: str) -> bool:
    """The proposition's outcome is verified or objectively measured, but the paper's is self-reported or unverified."""
    return bool(_STRICT_MEASURE.search(str(proposition.get("outcome") or "")) and _LOOSE_MEASURE.search(text)
                and not re.search(r"\b(?:verified|confirmed|adjudicated) (?:by|with|through|using)\b", text, re.I))


_SURVIVAL_KIND = re.compile(r"\b(?i:(overall)|(progression|disease|event|relapse|recurrence|metastasis|distant[- ]metastasis|failure)[- ]free)\s+(?i:survival)\b"
                            r"|\b(PFS|DFS|EFS|RFS|MFS)\b|\b(OS)\b")


def _survival_kinds(text: str) -> set[str]:
    kinds = set()
    for m in _SURVIVAL_KIND.finditer(text):
        if m.group(1) or m.group(4):
            kinds.add("overall")
        else:
            kinds.add((m.group(2) or m.group(3)[0]).lower()[:1])
    return kinds


def _survival_endpoint_differs(proposition: Mapping[str, Any], text: str) -> bool:
    """The proposition names overall survival (or one kind of event-free survival), but every numbered
    finding in the paper is about another kind ("progression-free survival" for "overall survival")."""
    outcome = str(proposition.get("outcome") or "")
    if not re.search(r"\bsurviv", outcome, re.I):
        return False
    want = _survival_kinds(outcome) or {"overall"}
    numbered = [x for x in re.split(r"(?<=[.!?])\s+", text) if re.search(r"\d", x)]
    seen = set().union(*(_survival_kinds(x) for x in numbered)) if numbered else set()
    return bool(seen) and want.isdisjoint(seen)


def _comparator_differs(proposition: Mapping[str, Any], p: Mapping[str, Any]) -> bool:
    """The proposition names an active comparator, but the study compared against placebo or sham only."""
    comp = str(proposition.get("comparator") or "")
    if not comp or re.search(r"\b(?:placebo|sham|no |none|nothing|without|untreated|wait)", comp, re.I) or not p["placebo_controlled"]:
        return False
    distinctive = entity_tokens(comp) - _GENERIC_COMPARATOR
    text_tokens = entity_tokens(p.get("text") or "")
    if distinctive:
        return not (distinctive & text_tokens)
    return not re.search(r"\b(?:standard|usual|conventional|routine) (?:\w+ )?(?:care|therapy|treatment|management)\b", p.get("text") or "", re.I) \
        or bool(re.search(r"\b(?:on|with|continued|stable|background) (?:\w+ ){0,2}(?:background|standard|usual)", p.get("text") or "", re.I))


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


def _governing_direction(read: Mapping[str, Any], quote: str, proposition: Mapping[str, Any]) -> tuple[str, str] | None:
    """A direction from the governing estimate that should replace the quoted sentence's own reading.

    Two cases: the adjusted estimate when the quote gives the crude one, and a change stated against
    the comparator with its interval ("relative to placebo, X increased by 2.1% (1.2 to 3.0)").
    """
    from .proposition_evidence import Proposition, _ratio_inverted, _counts_opposite_of_outcome
    main, est = read.get("main"), read.get("estimate")
    if not main or not est or est.get("value") is None:
        return None
    try:
        prop = Proposition.from_dict({k: proposition[k] for k in ("exposure", "outcome", "direction", "comparator", "population")
                                      if proposition.get(k)})
    except (ValueError, TypeError, KeyError):
        return None
    null = 1.0 if est["scale"] == "ratio" else 0.0
    if est["value"] == null:
        return None
    d = est.get("direction") if est.get("direction") in {"increase", "decrease"} else "increase" if est["value"] > null else "decrease"
    sentence = main["sentence"]
    q = " ".join(quote.split())
    if _counts_opposite_of_outcome(prop, sentence):
        d = "decrease" if d == "increase" else "increase"
    if "adjusted" in main["tags"] and sentence not in q and q not in sentence and "crude" in stats.tags(q) and est["scale"] == "ratio":
        if _ratio_inverted(prop, sentence):
            d = "decrease" if d == "increase" else "increase"
        return d, "adjusted_estimate_preferred_over_crude"
    against = bool(re.search(r"\b(?:relative to|compared (?:with|to)|versus|vs\.?|than)\s+(?:the\s+)?(?:placebo|control|comparator|usual care|" +
                             "|".join(re.escape(w) for w in sorted(entity_tokens(str(proposition.get("comparator") or "")))) + r")", sentence, re.I))
    if (sentence in q or q in sentence) and against and re.search(r"\b(?:increas|decreas|reduc|ros|fell|higher|lower|more|fewer|greater|less)", est.get("label", ""), re.I):
        return d, "direction_from_change_stated_against_comparator"
    return None


def _study_finding(rows: list[Mapping[str, Any]], proposition: Mapping[str, Any], profile: Mapping[str, Any],
                   text: str = "") -> dict[str, Any]:
    """One finding per study: direction, significance and the reasons it can or cannot be used.

    Significance comes from the quoted sentence when it states one, otherwise from the estimate that
    belongs to the finding elsewhere in the paper (``study_statistics``). A randomised finding counts
    as causal only when its estimate is shown to exclude no effect.
    """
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
    # An all-cause outcome is read from the all-cause sentence, not from cause-specific deaths beside it.
    if _ALL_CAUSE.search(str(proposition.get("outcome") or "")):
        whole = [r for r in usable if _ALL_CAUSE.search(r.get("exact_quote") or "")]
        usable = whole or usable
    # Prefer findings the context reader accepted; then the primary or first-listed.
    usable.sort(key=lambda r: (r["label"] == "insufficient_evidence", r["reading"]["classification"] == sc.INSUFFICIENT_CONTEXT))
    row = usable[0]
    direction = row["evidence_direction"]
    numbers = row.get("numeric_reading") or {}
    point = numbers.get("point_direction") or (direction if direction in {"increase", "decrease"} else None)
    null_kind = row["reading"].get("null_interpretation")
    significant = numbers.get("significant")
    read = stats.finding_statistics(text, row.get("exact_quote") or "", proposition) if text else {}
    if significant is None and read.get("significant") is not None:
        significant = read["significant"]
        reasons.append("significance_from_paper_estimate")
    if numbers.get("direction") in (None, "unknown") and direction in {"increase", "decrease"}:
        from .proposition_evidence import Proposition, _counts_opposite_of_outcome
        try:
            prop = Proposition.from_dict({k: proposition[k] for k in ("exposure", "outcome", "direction", "comparator", "population")
                                          if proposition.get(k)})
        except (ValueError, TypeError, KeyError):
            prop = None
        quote = row.get("exact_quote") or ""
        bare = re.sub(r"\b(?:" + "|".join(re.escape(w) for w in re.findall(r"[a-z]{4,}", str(proposition.get("outcome") or "").lower()))
                      + r")\w*\b", " ", quote, flags=re.I) if re.search(r"[a-z]{4,}", str(proposition.get("outcome") or "").lower()) else quote
        worded = re.search(r"\b(?:lower|higher|fewer|more|less|greater|reduc\w*|increas\w*|lowered|raised|decreas\w*|improv\w*|worse\w*|"
                           r"rose|fell|declin\w*|halved|doubled)\b", bare, re.I)
        if prop and not worded and _counts_opposite_of_outcome(prop, quote):
            # "the proportion free from failure was higher": the words describe the outcome's absence
            direction = "decrease" if direction == "increase" else "increase"
            point = direction
            reasons.append("outcome_counted_as_its_absence")
    better = _governing_direction(read, row.get("exact_quote") or "", proposition)
    if better and direction in {"increase", "decrease"} and better[0] != direction:
        direction = better[0]
        reasons.append(better[1])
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
            use = "unconfirmed"
            reasons.append("per_protocol_only_randomisation_not_preserved")
        if use == "causal" and profile.get("trial_flaw"):
            use = "unconfirmed"
            reasons.append(profile["trial_flaw"])
        if significant is False:
            use, direction = "inconclusive", "none_detected"
            reasons.append("interval_includes_no_effect")
        elif use == "causal" and significant is None:
            use = "unconfirmed"
            reasons.append("no_estimate_shows_the_effect_excludes_none")
        elif use == "causal" and "robustness_estimate_null" in read.get("checks", []):
            use = "unconfirmed"
            reasons.append("effect_not_robust_in_sensitivity_or_bias_adjusted_analysis")
        elif use == "causal" and "low_certainty_of_evidence" in read.get("checks", []):
            use = "unconfirmed"
            reasons.append("certainty_of_evidence_judged_low")
    if _proposition_population_mismatch(proposition, profile):
        reasons.append("population_differs_from_proposition")
        use = "off_scope"
    elif _comparator_differs(proposition, profile):
        reasons.append("comparator_differs_from_proposition")
        use = "off_scope"
    elif _measurement_differs(proposition, profile.get("text", "")):
        reasons += ["outcome_differs", "outcome_measured_differently_from_proposition"]
        use = "off_scope"
    elif _survival_endpoint_differs(proposition, profile.get("text", "")):
        use = "off_scope"
        reasons += ["outcome_differs", "survival_endpoint_differs_from_proposition"]
    if row["scope"].get("outcome") == "partial":
        reasons.append("outcome_named_in_part")
    if profile["subgroup"] and use in {"causal", "association"}:
        reasons.append("subgroup_or_post_hoc_finding")
    return {"use": use, "direction": direction, "significant": significant, "reasons": reasons,
            "evidence_id": row["evidence_id"], "paper_id": row["paper_id"], "point_direction": point,
            "estimate": read.get("estimate")}


_TIME_WORDS = frozenset({"week", "month", "year", "day", "annual", "follow-up", "end", "time", "point", "period", "rate", "number"})


def _fuzzy(tok: str) -> str:
    return tok[:5] if len(tok) > 5 else tok


def _outcome_coverage(outcome: str, text: str) -> float:
    return stats.coverage(outcome, text)


_ASSIGNED = re.compile(r"\b(?:randomi[sz]ed|randomly assigned|assigned|allocated)\b[^.]{0,120}?\bto\s+(?:receive\s+)?(?:an?\s+|the\s+)?"
                       r"([^.,;]{2,80}?)\s+(?:or|versus|vs\.?|and)\s+", re.I)


_COMMON_LEAD = frozenset("""topical intravenous inhaled subcutaneous intensive standard routine seasonal attending
early delayed extended continuous intermittent combined higher lower nurse-led nurse-triggered physician structured
supervised guided online remote digital community school-based home-based hospital exercise dietary vitamin
antibiotic statin hormone surgical medical behavioural behavioral cognitive physical regular screening""".split())


def _studies_exposure(text: str, proposition: Mapping[str, Any]) -> bool:
    """The paper tests the proposition's exposure: an assignment names it, or names nothing else and refers to an active arm."""
    exposure = str(proposition.get("exposure") or "")
    alt = re.fullmatch(r"\s*([^()]+?)\s*\(([^()]+)\)\s*", exposure)
    if alt:  # "hormone therapy (estrogen)": the paper may use either name
        return any(_studies_exposure(text, {**proposition, "exposure": name}) for name in alt.groups())
    named = [m.group(1) for m in _ASSIGNED.finditer(text)]
    if any(_outcome_coverage(exposure, arm) >= 0.6 for arm in named):
        return True
    # An assigned arm carrying the exposure's proper name ("the 10-session Lanternstep programme").
    names = {w.lower() for w in re.findall(r"[A-Za-z]{5,}", exposure)
             if re.search(r"[a-z,;]\s+" + (w if re.search(r"[A-Z]", w[1:]) else w.capitalize()) + r"\b", text)}  # capitalised mid-sentence: a proper name ("CleanStart" kept as written)
    if names and any(names & {w.lower() for w in re.findall(r"[A-Za-z]+", arm)} for arm in named):
        return True
    # The exposure's leading name ("inhavorin" in "inhavorin maintenance bronchodilator") used throughout
    # a paper that assigns no other named arm.
    lead = (re.findall(r"[A-Za-z][A-Za-z-]+", exposure) or [""])[0].lower()
    if len(lead) >= 6 and lead not in _COMMON_LEAD and not [a for a in named if lead not in a.lower()] \
            and len(re.findall(r"\b" + re.escape(lead) + r"\b", text, re.I)) >= 2:
        return True
    other = [arm for arm in named if entity_tokens(arm) - _GENERIC_COMPARATOR and _outcome_coverage(exposure, arm) == 0]
    if other:
        return False
    if _outcome_coverage(exposure, text) >= 0.6:
        return True
    return _outcome_coverage(exposure, text) > 0 and bool(re.search(r"\bactive (?:treatment|arm|group|drug|therapy)\b", text, re.I))


def _paper_finding(text: str, proposition: Mapping[str, Any], profile: Mapping[str, Any],
                   defined: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """A finding read from the paper's own numbers when no quoted sentence matched the outcome's wording.

    Used only when most of the outcome's words appear in the paper (in any inflection) and the
    sentence read names no other outcome. Direction comes from group values or an estimate with a
    stated order; significance from the estimate that belongs to it.
    """
    from .proposition_evidence import Proposition, numeric_direction
    defined = stats.aliases(text) + stats.primary_outcome_aliases(text) + list(defined or [])  # short names this paper or another in the set defines
    if _outcome_coverage(str(proposition.get("outcome") or ""), stats.expand(text, defined)) < 0.6 or not _studies_exposure(text, proposition):
        return None
    try:
        prop = Proposition.from_dict({k: proposition[k] for k in ("exposure", "outcome", "direction", "comparator", "population")
                                      if proposition.get(k)})
    except (ValueError, TypeError, KeyError):
        return None
    from .proposition_evidence import _ratio_inverted, effect_direction, _counts_opposite_of_outcome
    candidates = []
    sents = stats.sentences(text)
    outcome = str(proposition.get("outcome") or "")
    absent = [stats.names_absence(x, outcome, defined) for x in sents]
    relation = ["named" if absent[i] else stats.outcome_relation(stats.expand(x, defined), proposition) for i, x in enumerate(sents)]
    for i, sentence in enumerate(sents):
        if relation[i] == "other" or relation[i] == "unnamed" and "named" not in relation[max(0, i - 2):i + 3]:
            continue
        rank = 0 if relation[i] == "named" else 1 if "named" in relation[max(0, i - 2):i] else 2
        nd = numeric_direction(prop, sentence)
        direction, significant, point = nd["direction"], nd.get("significant"), nd.get("point_direction")
        ests = stats.read_estimates(sentence)
        if direction == "unknown" and not ests and i:
            # A list of ratios under a heading sentence: take the one listed under this outcome's name.
            listed = [e for e in stats.listed_estimates(sents[i - 1], sentence)
                      if stats.outcome_relation(stats.expand(e["name"], defined), proposition) == "named"]
            if len(listed) == 1:
                ests = listed
        if direction == "unknown" and ests:
            e = ests[0]
            inverted = _ratio_inverted(prop, sentence)
            if e["direction"] in {"increase", "decrease"} and (e["scale"] == "ratio" or inverted is not None):
                direction = e["direction"] if not inverted else ("decrease" if e["direction"] == "increase" else "increase")
                if stats.inverse_wording(sentence, prop.outcome) or _counts_opposite_of_outcome(prop, sentence):
                    direction = "decrease" if direction == "increase" else "increase"
                significant = e["significant"]
            elif e["direction"] in {"increase", "decrease"} and e.get("unlabelled") and \
                    re.search(r"\b(?:lower|higher|less|more|fewer|greater|longer|shorter)$", e["label"]):
                # "pupils in usual-curriculum schools scored 1.6 points lower ... than pupils in Lanternstep schools"
                from .proposition_evidence import _arm_of
                than = re.search(r"\bthan\s+([^(;,.]{2,60})", sentence[e["end"]:])
                subject, other = _arm_of(sentence[:e["start"]][-80:], prop), _arm_of(than.group(1), prop) if than else ""
                if subject == "exposure" and other != "exposure" or other == "comparator" and subject != "comparator":
                    direction, significant = e["direction"], e["significant"]
                elif subject == "comparator" or other == "exposure":
                    direction, significant = ("decrease" if e["direction"] == "increase" else "increase"), e["significant"]
            elif e["direction"] in {"increase", "decrease"} and e.get("unlabelled"):
                # "scores fell by 8 points more with halvenide than placebo"
                from .proposition_evidence import _arm_of
                more = re.match(r"^\s*(?:points?|units?|%|percentage points?|mm ?hg|kg|minutes?)?\s*more\s+(?:with|in|on|among|for)\s+([^.;(]{2,40}?)\s+than\s+([^.;(]{2,40})",
                                sentence[e["end"]:], re.I)
                if more:
                    subject, other = _arm_of(more.group(1), prop), _arm_of(more.group(2), prop)
                    if subject == "exposure" or other == "comparator":
                        direction, significant = e["direction"], e["significant"]
                    elif subject == "comparator" or other == "exposure":
                        direction, significant = ("decrease" if e["direction"] == "increase" else "increase"), e["significant"]
        if direction == "unknown" and not ests and re.search(r"\bthan\b", sentence):
            word = effect_direction(prop, sentence)
            direction = word if word in {"increase", "decrease"} else "unknown"
        if direction not in {"increase", "decrease", "none_detected"}:
            continue
        if absent[i]:  # the sentence counts people without the outcome
            flip = {"increase": "decrease", "decrease": "increase"}
            direction, point = flip.get(direction, direction), flip.get(point, point)
        candidates.append((rank, i, direction, significant, point, sentence))
    if not candidates:
        return None
    candidates = [c[1:] for c in sorted(candidates, key=lambda c: (c[0], c[1]))]
    # Group values and their estimate are often in neighbouring sentences: take the direction from the
    # first reading and the significance from any reading that agrees with it.
    i, direction, significant, point, sentence = candidates[0]
    read = stats.finding_statistics(text, sentence, proposition)
    if significant is None:
        agree = [c[2] for c in candidates[1:] if c[1] == direction and c[2] is not None]
        significant = agree[0] if agree else read.get("significant")
    point = point or (direction if direction != "none_detected" else None)
    if significant is False and direction != "none_detected":
        direction = "none_detected"
    if any(c[1] in {"increase", "decrease"} and direction in {"increase", "decrease"} and c[1] != direction and c[2]
           for c in candidates[1:]):
        return None  # the paper's own readings disagree; leave it unread
    return {"direction": direction, "significant": significant, "point": point, "sentence": sentence, "read": read}
    return None


_LACKED = re.compile(r"\b(?:lack(?:ed|ing)|without|had no|with no)\s+((?:[a-z-]+\s+){0,2}([a-z-]{5,}s))\b", re.I)
_NOT_RESOURCE = frozenset("differences effects events symptoms changes increases reductions complications problems concerns "
                          "exclusions losses deaths infections restrictions".split())


def _resource_differs(lacking: str, other: str) -> bool:
    """One study's setting lacked a resource ("district hospitals that lacked oxygen blenders") that the
    other study's setting had ("units with oxygen blenders"): the settings differ, not the effect."""
    for m in _LACKED.finditer(lacking):
        noun = m.group(2).lower()
        if noun in _NOT_RESOURCE:
            continue
        phrase = re.escape(m.group(1).strip())
        had = re.search(r"\b(?:with|had|having|equipped with)\s+(?:[a-z-]+\s+){0,3}?" + phrase + r"\b", other, re.I)
        if had and not any(x.group(2).lower() == noun for x in _LACKED.finditer(other)):
            return True
    return False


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
    if ("comparator_differs_from_proposition" in a["reasons"]) != ("comparator_differs_from_proposition" in b["reasons"]):
        return "DIFFERENT_ESTIMAND", "The studies compare against different comparators."
    if ("outcome_differs" in a["reasons"]) != ("outcome_differs" in b["reasons"]):
        return "DIFFERENT_OUTCOME", "The studies measure different outcomes."
    if ("population_differs_from_proposition" in a["reasons"]) != ("population_differs_from_proposition" in b["reasons"]):
        return "DIFFERENT_POPULATION", "One population differs from the proposition's."
    if _severity_differs(pa, pb):
        return "DIFFERENT_POPULATION", "The studies enrolled different severity strata."
    if _population_differs(pa, pb):
        off = _proposition_population_mismatch(proposition, pa) or _proposition_population_mismatch(proposition, pb)
        return ("DIFFERENT_POPULATION" if off else "HETEROGENEITY",
                "One population differs from the proposition's." if off else "Effects differ between populations within the proposition's scope.")
    if _resource_differs(pa.get("text") or "", pb.get("text") or "") or _resource_differs(pb.get("text") or "", pa.get("text") or ""):
        return "DIFFERENT_POPULATION", "The settings differ in a resource one of them lacked."
    ta, tb = pa["follow_up_months"], pb["follow_up_months"]
    if ta and tb and max(ta, tb) >= 3 * min(ta, tb) and max(ta, tb) - min(ta, tb) >= 6:
        return "DIFFERENT_TIME_HORIZON", "Follow-up differs substantially."
    if pa["dose_amounts"] and pb["dose_amounts"] and not set(pa["dose_amounts"]) & set(pb["dose_amounts"]):
        return "DIFFERENT_ESTIMAND", "Different doses."
    da, db = a["direction"], b["direction"]
    dirs = {"increase", "decrease"}
    if da in dirs and db in dirs and da != db:
        if a["use"] == "causal" and b["use"] == "causal" and a.get("significant") is not False and b.get("significant") is not False \
                and not (pa["details_missing"] or pb["details_missing"]):
            return "DIRECT_CONTRADICTION", "Opposite significant effects in comparable randomised evidence."
        if {a["use"], b["use"]} == {"causal", "association"} and a.get("significant") and b.get("significant"):
            return "METHODOLOGICAL_DISAGREEMENT", "An observational association and a randomised effect point opposite ways."
        if pa["details_missing"] or pb["details_missing"]:
            return "POSSIBLE_CONTRADICTION", "Opposite directions, but key details needed to compare the studies are not reported."
        return "POSSIBLE_CONTRADICTION", "Opposite directions, but the designs differ or an effect is not shown to exclude none."
    pts = {a.get("point_direction") or a["direction"], b.get("point_direction") or b["direction"]}  # the effect's side has no point_direction
    null_side = a if a["use"] == "inconclusive" else b
    if pts == dirs and {a["use"], b["use"]} == {"causal", "inconclusive"} and pa["causal_design"] and pb["causal_design"] \
            and _clearly_off_null(null_side):
        return "POSSIBLE_CONTRADICTION", "One trial found an effect; a comparable trial's estimate points the other way without excluding no effect."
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


def _from_paper(f: dict[str, Any], text: str, proposition: Mapping[str, Any], prof: Mapping[str, Any],
                defined: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    got = _paper_finding(text, proposition, prof, defined)
    if not got or prof["retracted"]:
        return f
    if _proposition_population_mismatch(proposition, prof):
        out = dict(f)
        out.update(use="off_scope", direction=got["direction"], significant=got["significant"], point_direction=got["point"],
                   reasons=["read_from_paper_numbers_outcome_worded_differently", "population_differs_from_proposition"],
                   estimate=got["read"].get("estimate"))
        return out
    reasons = ["read_from_paper_numbers_outcome_worded_differently"]
    direction, significant = got["direction"], got["significant"]
    if direction == "none_detected":
        use = "equivalence" if prof["margin_met"] else "inconclusive"
        reasons.append("equivalence_within_stated_margin" if use == "equivalence" else "no_difference_detected_without_margin")
    else:
        use = "causal" if prof["causal_design"] else "association"
        if use == "causal" and prof.get("design_caveat"):
            use = "association"
            reasons.append("design_assumption_not_met")
        if use == "causal" and prof["per_protocol"] and not prof["itt"]:
            use = "unconfirmed"
            reasons.append("per_protocol_only_randomisation_not_preserved")
        if use == "causal" and prof.get("trial_flaw"):
            use = "unconfirmed"
            reasons.append(prof["trial_flaw"])
        if use == "causal" and significant is None:
            use = "unconfirmed"
            reasons.append("no_estimate_shows_the_effect_excludes_none")
        elif use == "causal" and {"robustness_estimate_null", "low_certainty_of_evidence"} & set(got["read"].get("checks", [])):
            use = "unconfirmed"
            reasons.append("effect_not_robust_or_low_certainty")
    if _comparator_differs(proposition, prof):
        use = "off_scope"
        reasons.append("comparator_differs_from_proposition")
    elif _measurement_differs(proposition, text):
        use = "off_scope"
        reasons += ["outcome_differs", "outcome_measured_differently_from_proposition"]
    elif _survival_endpoint_differs(proposition, text):
        use = "off_scope"
        reasons += ["outcome_differs", "survival_endpoint_differs_from_proposition"]
    out = dict(f)
    out.update(use=use, direction=direction, significant=significant, reasons=reasons, point_direction=got["point"],
               estimate=got["read"].get("estimate"))
    return out


def _clearly_off_null(f: Mapping[str, Any]) -> bool:
    """A null estimate whose point lies well away from no effect (a fifth of its interval or more), not one sitting on it."""
    import math
    e = f.get("estimate") or {}
    v, lo, hi = e.get("value"), e.get("low"), e.get("high")
    if v is None or lo is None or hi is None or hi <= lo:
        return True  # no interval to judge by: keep the point direction
    if e.get("scale") == "ratio":
        if min(v, lo, hi) <= 0:
            return True
        v, lo, hi, null = math.log(v), math.log(lo), math.log(hi), 0.0
    else:
        null = 0.0
    return abs(v - null) >= 0.2 * (hi - lo)


def _precise_null_excludes(effects: list[dict[str, Any]], nulls: list[dict[str, Any]]) -> bool:
    """A comparable randomised null of similar size whose interval excludes the other study's estimate."""
    for n in nulls:
        en = n.get("estimate") or {}
        for f in effects:
            ef = f.get("estimate") or {}
            if not (en.get("low") is not None and ef.get("value") is not None and en.get("scale") == ef.get("scale")):
                continue
            size, fs = n["profile"]["sample_size"], f["profile"]["sample_size"]
            if n["profile"]["causal_design"] and size and fs and size >= 0.5 * fs and not _population_differs(n["profile"], f["profile"]) \
                    and not en["low"] <= ef["value"] <= en["high"]:
                return True
    return False


def _opposing_null(effects: list[dict[str, Any]], nulls: list[dict[str, Any]]) -> bool:
    """A comparable randomised study of similar size whose estimate points the other way, without excluding no effect."""
    for n in nulls:
        size = n["profile"]["sample_size"]
        for f in effects:
            fs = f["profile"]["sample_size"]
            if n.get("point_direction") in {"increase", "decrease"} and n["point_direction"] != f["direction"] and _clearly_off_null(n) \
                    and n["profile"]["causal_design"] and size and fs and size >= 0.5 * fs \
                    and not _population_differs(n["profile"], f["profile"]):
                return True
    return False


def causal_verdict(proposition: Mapping[str, Any], synthesis: Mapping[str, Any],
                   records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    records = list(records)
    profiles = {sc.paper_identity(r): study_profile(r) for r in records}
    texts = {sc.paper_identity(r): " ".join(str(r.get(k) or "") for k in ("abstract", "full_text")) for r in records}
    defined = [a for t in texts.values() for a in stats.aliases(t) if not a["absence"]]  # short names any paper defines
    findings = []
    for study in synthesis["studies"]:
        if study["kind"] != "primary" and len(synthesis["studies"]) > 1 and any(s["kind"] == "primary" for s in synthesis["studies"]):
            pass  # reviews are kept: a pooled result is a finding too
        rows = [r for r in synthesis["evidence"] if r["study_id"] == study["study_id"]]
        paper = study["papers"][0]
        prof = profiles.get(paper) or study_profile({})
        f = _study_finding(rows, proposition, prof, texts.get(paper, ""))
        if f["use"] in {"unread", "off_scope"} and not any(r.startswith("population") or r.startswith("comparator") or r == "retracted_or_under_concern"
                                                          for r in f["reasons"]):
            f = _from_paper(f, texts.get(paper, ""), proposition, prof, defined)
        f.update(study_id=study["study_id"], paper=paper, kind=study["kind"], profile=prof)
        findings.append(f)
    seen = {f["paper"] for f in findings}
    by_paper = {sc.paper_identity(r): r for r in records}
    for paper, prof in profiles.items():
        if paper not in seen:
            f = _from_paper({"use": "unread", "direction": "unclear", "reasons": ["no_finding_read_for_proposition"]},
                            texts.get(paper, ""), proposition, prof, defined)
            if f["use"] != "unread":
                f.update(study_id=paper, paper=paper, kind="primary", profile=prof)
                findings.append(f)
                seen.add(paper)
    by_paper = {sc.paper_identity(r): r for r in records}
    for paper, prof in profiles.items():
        if paper not in seen:  # no finding could be read, but the paper still explains differences between studies
            other = _reports_other_outcome(by_paper[paper], proposition)
            findings.append({"use": "off_scope" if other else "unread", "direction": "unclear",
                             "reasons": ["outcome_differs"] if other else ["no_finding_read_for_proposition"],
                             "study_id": paper, "paper": paper, "kind": "primary", "profile": prof})
    want = proposition["direction"]
    opposite = "decrease" if want == "increase" else "increase"
    used = [f for f in findings if f["use"] in {"causal", "association", "equivalence", "inconclusive", "unconfirmed"}]
    unconfirmed = [f for f in used if f["use"] == "unconfirmed"]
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
    elif (causal_for or causal_against) and _precise_null_excludes(causal_for or causal_against, inconclusive):
        status, direction = INSUFFICIENT, "unclear"
        reasons.append("a comparable trial's estimate excludes the effect the other found")
    elif (causal_for or causal_against) and _opposing_null(causal_for or causal_against, inconclusive):
        status, direction = INSUFFICIENT, "unclear"
        reasons.append("a comparable trial's estimate points the other way")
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
    elif unconfirmed and not assoc:
        dirs = {f["direction"] for f in unconfirmed}
        status, direction = INSUFFICIENT, dirs.pop() if len(dirs) == 1 else "unclear"
        reasons.append("a randomised finding whose estimate is not shown to exclude no effect")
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
    verdict = {"schema_version": "causal-verdict-v1", "status": status, "direction": direction, "relationship": rel,
            "reasons": reasons, "studies": [{k: v for k, v in f.items() if k != "profile"} | {"profile": {k: v for k, v in f["profile"].items() if k != "text"}}
                        for f in findings],
            "pairs": pairs, "review_status": "automated_not_expert_validated",
            "limitations": ["Read from the supplied text by fixed rules.", "Risk of bias is not assessed.",
                            "Worked precedents can only make the verdict more cautious."]}
    return causal_precedents.review(verdict, proposition, records)
