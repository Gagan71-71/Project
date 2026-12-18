"""Interpret a scientific claim inside the paper that states it (issue #214).

Sentence-level triage (:func:`causal_propositions.classify_relationship_text`,
:mod:`facet_semantics.causal_levels`) reads wording only. The same sentence means
different things in a randomised trial and in a cohort, as a prespecified primary
outcome and as a post hoc subgroup. This module adds that missing step:

1. :func:`build_context_packet` collects the claim, its surrounding passages, the
   study context and every reported effect from the paper. Each extracted field
   carries an exact quote and character offsets. A field the paper does not state
   is listed in ``missing_context`` and is never filled in.
2. :func:`interpret_claim` places the claim on one of nine classifications, gives
   the evidence for and against that reading, and abstains when the context that
   decides the reading is absent.

Everything is deterministic, lexical and offline. The output is an auditable
reading of what the paper reports. It is not expert adjudication, and it can miss
phrasing the patterns do not cover; in that case it abstains or leaves the field
missing rather than guessing.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping
import hashlib
import re

from .causal_propositions import classify_relationship_text
from .claim_checks import extract_population, instruction_like, locate_quote, polarity, sentences
from .claim_scope_checks import extract_denominators, extract_intervention_outcome, extract_time_windows

SCHEMA_VERSION = "scientific-context-v1"

DIRECT_CAUSAL_ASSERTION = "direct_causal_assertion"
CAUSAL_EVIDENCE = "causal_evidence"
TEMPORAL_ASSOCIATION = "temporal_association"
OBSERVATIONAL_ASSOCIATION = "observational_association"
PREDICTIVE_RELATIONSHIP = "predictive_relationship"
MECHANISTIC_HYPOTHESIS = "mechanistic_hypothesis"
NULL_FINDING = "null_finding"
EQUIVALENCE_FINDING = "equivalence_finding"
INSUFFICIENT_CONTEXT = "insufficient_context"
CLASSIFICATIONS = (DIRECT_CAUSAL_ASSERTION, CAUSAL_EVIDENCE, TEMPORAL_ASSOCIATION, OBSERVATIONAL_ASSOCIATION,
                   PREDICTIVE_RELATIONSHIP, MECHANISTIC_HYPOTHESIS, NULL_FINDING, EQUIVALENCE_FINDING,
                   INSUFFICIENT_CONTEXT)

CONTEXT_FIELDS = ("study_design", "population", "sample_size", "intervention", "comparator", "outcome",
                  "time_window", "effect_estimate", "uncertainty", "limitations")

RANDOMISED_DESIGNS = frozenset({"randomized_controlled_trial", "meta_analysis_of_rcts"})
QUASI_EXPERIMENTAL_DESIGNS = frozenset({"instrumental_variable", "regression_discontinuity",
                                        "difference_in_differences", "mendelian_randomization",
                                        "natural_experiment"})
CAUSAL_DESIGNS = RANDOMISED_DESIGNS | QUASI_EXPERIMENTAL_DESIGNS
OBSERVATIONAL_DESIGNS = frozenset({"cohort", "case_control", "cross_sectional", "ecological", "case_report",
                                   "observational", "registry"})

_DESIGN_ALIASES = {
    "rct": "randomized_controlled_trial", "randomised_controlled_trial": "randomized_controlled_trial",
    "randomized_trial": "randomized_controlled_trial", "randomised_trial": "randomized_controlled_trial",
    "mendelian_randomisation": "mendelian_randomization", "prospective_cohort": "cohort",
    "retrospective_cohort": "cohort", "cohort_study": "cohort", "case_control_study": "case_control",
    "cross_sectional_study": "cross_sectional", "survey": "cross_sectional", "correlational": "observational",
    "observational_study": "observational", "case_series": "case_report",
}
# Ordered: the first family whose word appears in a declared design wins.
_DESIGN_FAMILIES = (
    ("meta_analysis_of_rcts", ("meta_analysis_of_randomi", "meta_analysis_of_rct", "meta_analysis_of_trials")),
    ("systematic_review", ("meta_analys", "systematic_review", "umbrella_review", "pooled_analysis")),
    ("mendelian_randomization", ("mendelian",)),
    ("instrumental_variable", ("instrumental",)),
    ("regression_discontinuity", ("regression_discontinuity",)),
    ("difference_in_differences", ("difference_in_difference",)),
    ("natural_experiment", ("natural_experiment",)),
    ("randomized_controlled_trial", ("randomi", "rct", "crossover_trial", "cross_over_trial", "factorial_trial")),
    ("case_control", ("case_control",)),
    ("cross_sectional", ("cross_sectional", "survey")),
    ("ecological", ("ecological",)),
    ("cohort", ("cohort", "longitudinal", "follow_up_study")),
    ("case_report", ("case_report", "case_series")),
)
# Ordered: the first family that matches a sentence wins for that sentence.
_DESIGN_PATTERNS = (
    ("meta_analysis_of_rcts", r"meta-?analys[ie]s of (?:\w+ ){0,3}(?:randomi[sz]ed|RCTs?)"),
    ("systematic_review", r"systematic review|meta-?analys[ie]s"),
    ("mendelian_randomization", r"mendelian randomi[sz]ation"),
    ("instrumental_variable", r"instrumental[- ]variables?"),
    ("regression_discontinuity", r"regression[- ]discontinuity"),
    ("difference_in_differences", r"difference[- ]in[- ]differences?"),
    ("natural_experiment", r"natural experiment"),
    ("randomized_controlled_trial", r"randomi[sz]ed(?:[\w ,-]{0,40})\b(?:trial|study|controlled)|\bRCT\b|"
                                    r"\brandomly (?:assigned|allocated)\b|(?:were|was) randomi[sz]ed"),
    ("case_control", r"case[- ]control"),
    ("cross_sectional", r"cross[- ]sectional"),
    ("cohort", r"\bcohorts?\b"),
    ("case_report", r"case (?:report|series)"),
    ("ecological", r"ecological (?:study|analysis)"),
    ("registry", r"registry[- ](?:based|study|data)"),
    ("observational", r"observational (?:study|data|analysis)"),
)
_DESIGN_RE = tuple((name, re.compile(rf"(?:{p})", re.I)) for name, p in _DESIGN_PATTERNS)
# A design named about other work, or as a future need, is not this paper's design.
_OTHER_WORK = re.compile(r"\b(previous(?:ly)?|prior|earlier|other (?:studies|trials)|future|needed|warranted|required|"
                         r"should be|unlike|in contrast to|no randomi[sz]ed|not (?:a )?randomi[sz]ed|non-?randomi[sz]ed|"
                         r"lack of|et al)\b", re.I)

_HEADING = re.compile(r"(?:^|\n|(?<=[.!?]\s))\s*(?:\d+(?:\.\d+)*\.?\s+)?"
                      r"(abstract|background|introduction|objectives?|aims?|methods?|materials and methods|"
                      r"patients and methods|study design|results?|findings|discussion|interpretation|"
                      r"limitations?|strengths and limitations|conclusions?)\s*(?::|\n)", re.I)
_CANONICAL_SECTION = {
    "abstract": "abstract", "background": "introduction", "introduction": "introduction", "objective": "introduction",
    "objectives": "introduction", "aim": "introduction", "aims": "introduction", "method": "methods",
    "methods": "methods", "materials and methods": "methods", "patients and methods": "methods",
    "study design": "methods", "result": "results", "results": "results", "findings": "results",
    "discussion": "discussion", "interpretation": "discussion", "limitation": "limitations",
    "limitations": "limitations", "strengths and limitations": "limitations", "conclusion": "discussion",
    "conclusions": "discussion",
}

_NUM = r"[-−]?\d+(?:[.·]\d+)?"
_MEASURES = (
    # name, scale, relative/absolute, pattern
    ("hazard_ratio", "ratio", "relative", r"(?:adjusted )?hazard ratios?|\ba?HR\b"),
    ("odds_ratio", "ratio", "relative", r"(?:adjusted )?odds ratios?|\ba?OR\b"),
    ("relative_risk", "ratio", "relative", r"relative risks?|risk ratios?|rate ratios?|\ba?RR\b"),
    ("risk_difference", "difference", "absolute", r"(?:absolute )?risk differences?|absolute (?:risk )?"
                                                  r"(?:reductions?|increases?|differences?)|\bARR\b"),
    ("standardized_mean_difference", "difference", "standardised",
     r"standardi[sz]ed mean differences?|\bSMD\b|cohen(?:'|’)?s d|hedges(?:'|’)? g"),
    ("mean_difference", "difference", "absolute", r"(?:weighted )?mean differences?|\bMD\b"),
)
_CASE_SENSITIVE = {"hazard_ratio": r"\ba?HR\b", "odds_ratio": r"\ba?OR\b", "relative_risk": r"\ba?RR\b",
                   "risk_difference": r"\bARR\b", "standardized_mean_difference": r"\bSMD\b", "mean_difference": r"\bMD\b"}


def _measure_regex(name: str, pattern: str) -> re.Pattern[str]:
    words = "|".join(p for p in pattern.split("|") if not re.fullmatch(r"\\b(?:a\?)?[A-Z]+\\b", p))
    # Abbreviations are case-sensitive so the word "or" is never an odds ratio.
    label = rf"(?:(?i:{words})|{_CASE_SENSITIVE[name]})"
    return re.compile(rf"{label}(?:\s*\([A-Za-z]{{2,5}}\))?\s*(?:was|were|is|of|[:=,])?\s*(?:of\s+)?({_NUM})\s*"
                      r"(%|percentage points?|(?:mg|g|kg|mmol|mm|cm|ml|points?|kcal|units?)(?:/\w+)?(?:\s?Hg)?)?")


_MEASURE_RE = tuple((n, scale, kind, _measure_regex(n, p)) for n, scale, kind, p in _MEASURES)
_CI_AFTER = re.compile(rf"(\d{{2}}(?:\.\d+)?)\s*%\s*(?:CI|confidence intervals?)\s*[,:=]?\s*[\[(]?\s*({_NUM})\s*%?\s*"
                       rf"(?:to|–|—|-|,|;)\s*({_NUM})", re.I)
_P_VALUE = re.compile(r"\b[pP]\s*(?:-?value)?\s*(<=|>=|[<>=≤≥])\s*(0?[.·]\d+|1(?:\.0+)?)")
_PERCENT_CHANGE = re.compile(rf"\b(?:by|of)\s+({_NUM})\s*(%|percentage points?|percent)", re.I)
_ARM_RISK = re.compile(rf"({_NUM})\s*%\s*(?:of (?:the )?(?:patients|participants|people|those)\s*)?"
                       r"(?:\([^)]{0,30}\)\s*)?(?:in|with|for|on|among|receiving)\s+(?:the\s+)?"
                       r"((?:[a-z-]+\s+){0,2}(?:placebo|control|comparator|usual[- ]care|standard[- ]care))", re.I)
_SAMPLE = re.compile(r"\b[nN]\s*=\s*(\d{1,3}(?:[, ]\d{3})+|\d+)|\b(\d{1,3}(?:,\d{3})+|\d{2,})\s+"
                     r"(?:[a-z-]+\s+){0,3}(?:patients|participants|adults|children|women|men|people|individuals|"
                     r"subjects|volunteers|infants|adolescents|veterans|nurses|students)\b")
_COMPARATOR = re.compile(r"\b(?:compared (?:with|to)|versus|vs\.?|relative to|rather than)\s+(?:the\s+)?"
                         r"([a-z][a-z0-9 \-]{2,60}?)(?=[,.;:()]|\s+(?:in|at|over|for|after|during|and|was|were|had|on)\b|$)"
                         r"|\b(placebo|usual care|standard care|sham|no treatment)\b", re.I)
_LIMITATION = re.compile(r"\b(limitations?|limited by|residual confounding|unmeasured confound\w*|small sample|"
                         r"short follow-?up|self-?reported|single[- ]cent(?:re|er)|could not (?:exclude|rule out|adjust)|"
                         r"generali[sz]ab\w+|selection bias|loss to follow-?up|underpowered)\b", re.I)
_SUBGROUP = re.compile(r"\bsub-?groups?\b|\bstratified analys[ie]s\b|\bamong the subset\b", re.I)
_EXPLORATORY = re.compile(r"\bexploratory\b|\bpost[- ]?hoc\b|\bhypothesis[- ]generating\b|"
                          r"\bnot (?:pre-?specified|adjusted for multipl\w+)\b", re.I)
_PRIMARY = re.compile(r"\bprimary (?:\w+ )?(?:outcome|end ?points?|analysis)\b|\bco-?primary\b", re.I)
_SECONDARY = re.compile(r"\bsecondary (?:\w+ )?(?:outcomes?|end ?points?|analys[ie]s)\b", re.I)
_PRESPECIFIED = re.compile(r"(?<!not )\bpre-?specified\b|\bpre-?registered\b", re.I)
_UNDERPOWERED = re.compile(r"\bunder-?powered\b|\b(?:insufficient|inadequate|limited|low|lacked)\s+(?:statistical\s+)?power\b|"
                           r"\bnot (?:adequately )?powered\b", re.I)
_POWERED = re.compile(r"\b\d{2}\s*% power\b|\b(?:adequately|well|sufficiently) powered\b|\bpowered to (?:detect|exclude)\b", re.I)
_EQUIVALENCE = re.compile(r"\bequivalen(?:t|ce)\b|\bnon-?inferior(?:ity)?\b", re.I)
_MARGIN = re.compile(r"\b(?:equivalence|non-?inferiority|pre-?specified)\s+(?:margins?|bounds?|limits?)\b|"
                     r"\bmargins?\s+(?:of|was|were)\b", re.I)
_EQUIVALENCE_FAILED = re.compile(r"\b(?:not|failed to|did not|could not)\b[^.]{0,40}\b(?:equivalen\w+|non-?inferior\w*)", re.I)
_PREDICTION = re.compile(r"\bpredict(?:s|ed|ive|ion|or|ors|ing)?\b|\bprognostic\b|\brisk scores?\b|\bAUC\b|\bC-statistic\b|"
                         r"\bdiscriminat(?:es?|ed|ion)\b", re.I)
_HEDGE = re.compile(r"\b(may|might|could|possibly|potentially|suggests?|suggested|suggesting|appears? to|hypothesi[sz]\w*|"
                    r"speculat\w+|postulat\w+|plausibl[ey]|is thought to)\b", re.I)
_CONDITIONAL = re.compile(r"\b(?:if|provided that|only (?:in|when|among)|unless|depending on|conditional on)\b", re.I)
_MECHANISM = re.compile(r"\b(mechanisms?|pathways?|mediat\w+|via|signal(?:l)?ing|receptors?|phosphorylat\w*|"
                        r"upregulat\w*|downregulat\w*|express(?:ion|ed))\b", re.I)
_TEMPORAL = re.compile(r"\b(preceded|precedes|followed by|subsequent(?:ly)?|prior to|before|after(?! (?:adjust|controlling|"
                       r"accounting|correct|stratif|matching)))\b", re.I)
_EXPLICIT_CAUSE = re.compile(r"\b(caus(?:e|es|ed|ing)|led to|leads? to|result(?:s|ed)? in|due to|attributable to|"
                             r"responsible for|because of)\b", re.I)
_EFFECT_VERB = re.compile(r"\b(increase[sd]?|reduce[sd]?|decrease[sd]?|lower(?:s|ed)|raise[sd]?|improve[sd]?|"
                          r"worsen(?:s|ed)?|prevent(?:s|ed)?|inhibit(?:s|ed)?|induce[sd]?|shorten(?:s|ed)?|prolong(?:s|ed)?|"
                          r"fell|rose|declined)\b|\b(?:lower|higher|fewer|greater|less|more|longer|shorter|larger|smaller|better|worse)\b[^.]{0,60}\b(?:than|compared|versus|with)\b",
                          re.I)
_ARM_CONTRAST = re.compile(r"\b(placebo|control (?:group|arm)|usual care|standard care|sham|assigned|allocated|"
                           r"randomi[sz]ed to|treatment (?:group|arm)|intervention (?:group|arm)|compared with|versus|vs\.?)\b", re.I)
_NONSIGNIFICANT = re.compile(r"\b(?:no|not|non-?|without)\s*(?:a\s+)?(?:statistically\s+)?significant(?:ly)?\b|"
                             r"\bdid not (?:\w+ )?(?:differ|reduce|increase|improve|lower|change|affect|prevent)\b|"
                             r"\bno (?:evidence of (?:an? )?)?(?:difference|effect|association|benefit|reduction|increase|improvement)\b|"
                             r"\bno (?:statistical(?:ly)?|marked|clear) (?:significant )?differences?\b|"
                             r"\b(?:was|were|is|are) (?:not|no) (?:statistically )?(?:different|altered|changed|affected)\b|"
                             r"\bdid not reach (?:statistical )?significance\b|\bfailed to\b", re.I)
_CLINICAL = re.compile(r"\b(clinically (?:meaningful|important|relevant|significant)|minimal(?:ly)? (?:clinically )?important "
                       r"difference|MCID)\b", re.I)
_NOT_CLINICAL = re.compile(r"\b(?:not|below|unlikely to be|did not (?:reach|meet))\b[^.]{0,50}\b(?:clinically|MCID|"
                           r"minimal(?:ly)? (?:clinically )?important)", re.I)


def _float(raw: str) -> float:
    return float(raw.replace("−", "-").replace("·", "."))


def canonical_design(value: Any) -> str:
    """Map a declared design onto this module's vocabulary; unknown values are kept as written."""
    text = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
    if text in {"", "unknown", "not_reported", "none"}:
        return ""
    if text in _DESIGN_ALIASES or text in RANDOMISED_DESIGNS | QUASI_EXPERIMENTAL_DESIGNS | OBSERVATIONAL_DESIGNS:
        return _DESIGN_ALIASES.get(text, text)
    # Declared designs carry modifiers ("double-blind randomised placebo-controlled trial",
    # "prospective population-based cohort"). The family decides how the evidence is read.
    for family, words in _DESIGN_FAMILIES:
        if any(w in text for w in words):
            return family
    return text


def split_sections(text: str) -> list[dict[str, Any]]:
    """Split on explicit headings. Text before the first heading has section ``unlabelled``."""
    text = text or ""
    marks = [(m.start(1), m.end(), _CANONICAL_SECTION[m.group(1).lower()]) for m in _HEADING.finditer(text)]
    out, cursor, name = [], 0, "unlabelled"
    for start, end, label in marks:
        if text[cursor:start].strip():
            out.append({"section": name, "char_start": cursor, "char_end": start, "text": text[cursor:start]})
        cursor, name = end, label
    if text[cursor:].strip():
        out.append({"section": name, "char_start": cursor, "char_end": len(text), "text": text[cursor:]})
    return out


def _sources(record: Mapping[str, Any], sections: Mapping[str, str] | None) -> list[dict[str, Any]]:
    """Every searchable text span as (field, section, offset, text); offsets are into the named field."""
    spans: list[dict[str, Any]] = []
    for name, text in (sections or {}).items():
        if isinstance(text, str) and text.strip():
            label = _CANONICAL_SECTION.get(str(name).strip().lower(), str(name).strip().lower())
            spans.append({"field": f"sections.{name}", "section": label, "offset": 0, "text": text})
    for field in ("title", "abstract", "summary", "full_text"):
        text = record.get(field)
        if not isinstance(text, str) or not text.strip() or (field == "summary" and text == record.get("abstract")):
            continue
        if field == "title":
            spans.append({"field": field, "section": "title", "offset": 0, "text": text})
            continue
        for part in split_sections(text):
            section = "abstract" if field in {"abstract", "summary"} and part["section"] == "unlabelled" else part["section"]
            spans.append({"field": field, "section": section, "offset": part["char_start"], "text": part["text"]})
    for index, chunk in enumerate(record.get("evidence_chunks") or []):
        if not isinstance(chunk, Mapping):
            continue
        text = chunk.get("text") or chunk.get("passage") or chunk.get("quote")
        if isinstance(text, str) and text.strip():
            raw = str(chunk.get("section") or "unlabelled").strip().lower()
            spans.append({"field": f"evidence_chunks[{index}]", "section": _CANONICAL_SECTION.get(raw, raw),
                          "offset": 0, "text": text, "page": chunk.get("page") or chunk.get("page_start")})
    return spans


def _locator(span: Mapping[str, Any], start: int, end: int, paper_id: str) -> dict[str, Any]:
    out = {"paper_id": paper_id, "field": span["field"], "section": span["section"],
           "char_start": span["offset"] + start, "char_end": span["offset"] + end,
           "quote": span["text"][start:end]}
    if span.get("page") is not None:
        out["page"] = span["page"]
    return out


def verify_locator(locator: Mapping[str, Any], record: Mapping[str, Any],
                   sections: Mapping[str, str] | None = None) -> bool:
    """True when the locator's offsets in the named field hold exactly the quoted text."""
    field = str(locator.get("field") or "")
    if field.startswith("sections."):
        text = (sections or {}).get(field[len("sections."):])
    elif m := re.fullmatch(r"evidence_chunks\[(\d+)\]", field):
        chunks = record.get("evidence_chunks") or []
        chunk = chunks[int(m.group(1))] if int(m.group(1)) < len(chunks) else {}
        text = chunk.get("text") or chunk.get("passage") or chunk.get("quote")
    else:
        text = record.get(field)
    start, end, quote = locator.get("char_start"), locator.get("char_end"), locator.get("quote")
    return (isinstance(text, str) and isinstance(quote, str) and bool(quote) and isinstance(start, int)
            and isinstance(end, int) and text[start:end] == quote)


def _sentence_spans(span: Mapping[str, Any]) -> Iterable[tuple[int, int, str]]:
    for start, end in ((s[0], s[1]) for s in sentences(span["text"])):
        yield start, end, span["text"][start:end]


def paper_identity(record: Mapping[str, Any]) -> str:
    ids = record.get("identifiers") if isinstance(record.get("identifiers"), Mapping) else {}
    from .facets.schema import normalize_doi
    doi = normalize_doi(record.get("doi") or ids.get("doi"))
    if doi:
        return "doi:" + doi
    pmid = str(record.get("pmid") or ids.get("pmid") or "").strip()
    if pmid:
        return "pmid:" + pmid
    native = str(record.get("record_id") or record.get("id") or "").strip()
    if native:
        return native
    return "sha256:" + hashlib.sha256(str(record.get("title") or "").encode("utf-8")).hexdigest()[:20]


def extract_effects(text: str) -> list[dict[str, Any]]:
    """Reported effect estimates with their own measure, interval and p-value.

    Relative and absolute measures stay separate. Implausible numbers (estimate outside
    its interval, reversed bounds, a non-positive ratio, a p-value that contradicts the
    interval) are kept as reported and flagged, never repaired.
    """
    found = []
    for name, scale, kind, rx in _MEASURE_RE:
        for m in rx.finditer(text or ""):
            found.append((m.start(), m.end(), name, scale, kind, m.group(1), (m.group(2) or "").strip()))
    found.sort()
    # "standardised mean difference 0.4" also matches "mean difference 0.4": keep the longer label.
    kept: list[tuple] = []
    for row in found:
        if kept and row[0] < kept[-1][1]:
            continue
        kept.append(row)
    out = []
    for index, (start, end, name, scale, kind, raw, unit) in enumerate(kept):
        limit = kept[index + 1][0] if index + 1 < len(kept) else len(text)
        sentence_end = re.search(r"[.!?](?=\s+[A-Z]|\s*$)", text[end:limit])
        window = text[end: end + sentence_end.start() if sentence_end else limit]
        estimate = _float(raw)
        ci_m, p_m = _CI_AFTER.search(window), _P_VALUE.search(window)
        ci = ({"level": float(ci_m.group(1)), "low": _float(ci_m.group(2)), "high": _float(ci_m.group(3))}
              if ci_m else None)
        p_value = {"operator": {"≤": "<=", "≥": ">="}.get(p_m.group(1), p_m.group(1)),
                   "value": _float(p_m.group(2))} if p_m else None
        null_value = 1.0 if scale == "ratio" else 0.0
        stop = end + max([x.end() for x in (ci_m, p_m) if x] or [0])
        row = {"measure": name, "scale": scale, "kind": kind, "estimate": estimate, "unit": unit or None,
               "confidence_interval": ci, "p_value": p_value, "null_value": null_value,
               "direction": "increase" if estimate > null_value else "decrease" if estimate < null_value else "none",
               "char_start": start, "char_end": stop, "quote": text[start:stop], "flags": []}
        if kind == "absolute" and not unit:
            row["flags"].append("unit_not_stated")
        if ci is None and p_value is None:
            row["flags"].append("uncertainty_not_reported")
        if scale == "ratio" and estimate <= 0:
            row["flags"].append("ratio_not_positive")
        row["interval_includes_null"] = None
        if ci:
            if ci["low"] > ci["high"]:
                row["flags"].append("interval_bounds_reversed")
            else:
                row["interval_includes_null"] = ci["low"] <= null_value <= ci["high"]
                if not ci["low"] <= estimate <= ci["high"]:
                    row["flags"].append("estimate_outside_interval")
                if p_value and ci["level"] == 95 and p_value["operator"] in {"<", "=", "<="}:
                    significant = p_value["value"] < 0.05 if p_value["operator"] == "=" else p_value["value"] <= 0.05
                    if significant and row["interval_includes_null"]:
                        row["flags"].append("p_value_conflicts_with_interval")
        row["precision"] = _precision(row)
        out.append(row)
    return out


def _precision(effect: Mapping[str, Any]) -> str:
    """Precision from the interval alone. The 0.75-1.25 band is the GRADE handbook's rule-of-thumb for ratios."""
    ci = effect.get("confidence_interval")
    if not ci or ci["low"] > ci["high"]:
        return "not_assessable"
    if effect["scale"] != "ratio":
        return "interval_includes_no_effect" if effect["interval_includes_null"] else "interval_excludes_no_effect"
    if not effect["interval_includes_null"]:
        return "interval_excludes_no_effect"
    if ci["low"] < 0.75 or ci["high"] > 1.25:
        return "imprecise_compatible_with_important_effect"
    return "narrow_around_no_effect"


def effects_comparable(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    """Two estimates are comparable only on the same measure and unit; nothing is converted."""
    if a.get("measure") != b.get("measure"):
        return {"comparable": False, "reason": f"{a.get('measure')} and {b.get('measure')} are different effect measures."}
    if a.get("kind") == "absolute" and (not a.get("unit") or a.get("unit") != b.get("unit")):
        return {"comparable": False, "reason": "Absolute effects need the same stated unit."}
    return {"comparable": True, "reason": "Same measure" + (f" in {a['unit']}." if a.get("unit") else ".")}


def check_claimed_effect(claim: str, reported: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Compare effect numbers in a claim with the estimates the paper reports.

    A percentage in a claim can be a relative or an absolute change. When the claim does not
    say which, that is flagged; it is never resolved by assumption.
    """
    reported = list(reported)
    problems: list[dict[str, Any]] = []
    for effect in extract_effects(claim):
        same = [r for r in reported if r["measure"] == effect["measure"]]
        if any(abs(r["estimate"] - effect["estimate"]) < 1e-9 for r in same):
            continue
        hit = next((r for r in reported if abs(r["estimate"] - effect["estimate"]) < 1e-9), None)
        if hit:
            code = "absolute_relative_mismatch" if hit["kind"] != effect["kind"] else "measure_mismatch"
            problems.append({"code": code, "claim": effect["quote"], "reported": hit["quote"]})
        elif same:
            code = "direction_mismatch" if all(r["direction"] != effect["direction"] for r in same) else "estimate_mismatch"
            problems.append({"code": code, "claim": effect["quote"], "reported": same[0]["quote"]})
        else:
            problems.append({"code": "estimate_not_reported", "claim": effect["quote"], "reported": None})
    for m in _PERCENT_CHANGE.finditer(claim or ""):
        value, points = abs(_float(m.group(1))), "point" in m.group(2).lower()
        absolute = [r for r in reported if r["kind"] == "absolute" and abs(abs(r["estimate"]) - value) < 1e-9]
        relative = [r for r in reported if r["scale"] == "ratio" and abs(abs(1 - r["estimate"]) * 100 - value) < 0.5]
        says_absolute = points or bool(re.search(r"\babsolute\b", claim, re.I))
        says_relative = bool(re.search(r"\brelative(?:ly)?\b", claim, re.I))
        if says_relative and absolute and not relative or says_absolute and relative and not absolute:
            problems.append({"code": "absolute_relative_mismatch", "claim": m.group(0),
                             "reported": (absolute or relative)[0]["quote"]})
        elif relative and not (says_relative or says_absolute):
            problems.append({"code": "relative_effect_stated_without_label", "claim": m.group(0),
                             "reported": relative[0]["quote"]})
    return {"consistent": not problems, "problems": problems}


def _first(spans: list[dict[str, Any]], order: tuple[str, ...], finder) -> tuple[Any, dict[str, Any], re.Match] | None:
    ranked = sorted(spans, key=lambda s: order.index(s["section"]) if s["section"] in order else len(order))
    for span in ranked:
        hit = finder(span)
        if hit:
            return hit
    return None


def _find_design(spans: list[dict[str, Any]], paper_id: str, declared: str) -> dict[str, Any]:
    hits: list[dict[str, Any]] = []
    for span in spans:
        if span["section"] in {"introduction", "discussion"}:
            continue
        for start, end, sentence in _sentence_spans(span):
            if _OTHER_WORK.search(sentence):
                continue
            for name, rx in _DESIGN_RE:
                m = rx.search(sentence)
                if m:
                    hits.append({"value": name, "locator": _locator(span, start + m.start(), start + m.end(), paper_id)})
                    break
    names = list(dict.fromkeys(h["value"] for h in hits))
    if declared:
        conflicts = [h for h in hits if h["value"] != declared]
        families = [n for n in names if (n in CAUSAL_DESIGNS) != (declared in CAUSAL_DESIGNS)]
        return {"value": declared, "origin": "declared_by_record",
                "locators": [h["locator"] for h in hits if h["value"] == declared],
                "conflicts": conflicts if families else []}
    if not names:
        return {}
    # A generic label next to a specific one ("observational cohort study") is not a conflict.
    specific = [n for n in names if n not in {"observational", "registry"}] or names
    if "systematic_review" in specific and "meta_analysis_of_rcts" in specific:
        specific.remove("systematic_review")
    if len(specific) > 1:
        return {"value": "", "origin": "conflicting_statements", "locators": [], "conflicts": hits}
    return {"value": specific[0], "origin": "stated_in_text",
            "locators": [h["locator"] for h in hits if h["value"] == specific[0]], "conflicts": []}


def _analysis_status(claim_context: str) -> dict[str, Any]:
    return {
        "subgroup": bool(_SUBGROUP.search(claim_context)), "exploratory": bool(_EXPLORATORY.search(claim_context)),
        "outcome_role": ("primary" if _PRIMARY.search(claim_context) else
                         "secondary" if _SECONDARY.search(claim_context) else "not_stated"),
        "prespecified": True if _PRESPECIFIED.search(claim_context) else None,
    }


def build_context_packet(record: Mapping[str, Any], claim: str, *, sections: Mapping[str, str] | None = None,
                         window: int = 1) -> dict[str, Any]:
    """Collect what the paper says around ``claim``. Absent fields are listed, never filled in."""
    if not isinstance(record, Mapping):
        raise TypeError("record must be a mapping")
    claim = " ".join(str(claim or "").split())
    if not claim:
        raise ValueError("A target claim is required.")
    paper_id = paper_identity(record)
    spans = _sources(record, sections)
    extension = record.get("extension") if isinstance(record.get("extension"), Mapping) else {}
    pico = record.get("pico") if isinstance(record.get("pico"), Mapping) else {}
    declared = canonical_design(record.get("study_design") or extension.get("study_design"))

    target, surrounding, claim_sentence = None, [], claim
    for span in spans:
        hit = locate_quote(claim, span["text"])
        if not hit["verified"]:
            continue
        start, end = hit["char_start"], hit["char_end"]
        target = _locator(span, start, end, paper_id)
        rows = list(_sentence_spans(span))
        inside = [i for i, (a, b, _) in enumerate(rows) if a < end and b > start]
        if inside:
            claim_sentence = span["text"][rows[inside[0]][0]:rows[inside[-1]][1]]
            for i in range(max(0, inside[0] - window), min(len(rows), inside[-1] + window + 1)):
                if i not in inside:
                    surrounding.append(_locator(span, rows[i][0], rows[i][1], paper_id))
        break

    fields: dict[str, Any] = {}
    design = _find_design(spans, paper_id, declared)
    if design.get("value") or design.get("conflicts"):
        fields["study_design"] = design

    def pattern_field(name: str, rx: re.Pattern[str], order: tuple[str, ...], value=lambda m: m.group(0), keep=lambda m, s: True):
        def finder(span):
            for m in rx.finditer(span["text"]):
                if keep(m, span["text"]):
                    return value(m), span, m
            return None
        hit = _first([s for s in spans if s["section"] != "introduction"], order, finder)
        if hit:
            fields[name] = {"value": hit[0], "origin": "stated_in_text",
                            "locators": [_locator(hit[1], hit[2].start(), hit[2].end(), paper_id)]}

    front = ("methods", "abstract", "results", "title")
    sample_hits = []
    for span in spans:
        if span["section"] in {"introduction", "discussion"}:
            continue
        for m in _SAMPLE.finditer(span["text"]):
            number = int(re.sub(r"[, ]", "", m.group(1) or m.group(2)))
            sample_hits.append((number, _locator(span, m.start(), m.end(), paper_id)))
    if sample_hits:
        # Arm sizes and analysis sets differ from the enrolled total; all are kept.
        top = max(sample_hits, key=lambda x: x[0])
        fields["sample_size"] = {"value": top[0], "origin": "stated_in_text", "locators": [top[1]],
                                 "all_reported": sorted({n for n, _ in sample_hits}),
                                 "note": "Largest stated count; arm sizes and analysis sets are in all_reported."}
    pattern_field("comparator", _COMPARATOR, ("abstract", "results", "methods", "title"),
                  value=lambda m: " ".join((m.group(1) or m.group(2)).split()).lower())
    for span in sorted(spans, key=lambda s: front.index(s["section"]) if s["section"] in front else 9):
        pop = extract_population(span["text"])
        if pop["terms"] or pop["conditions"]:
            fields["population"] = {"value": pop, "origin": "stated_in_text",
                                    "locators": [_locator(span, 0, len(span["text"]), paper_id)]
                                    if len(span["text"]) < 400 else
                                    [next(_locator(span, a, b, paper_id) for a, b, s in _sentence_spans(span)
                                          if extract_population(s)["terms"] or extract_population(s)["conditions"])]}
            break
    pair = extract_intervention_outcome(claim_sentence)
    for name in ("intervention", "outcome"):
        if pair[name]:
            fields[name] = {"value": pair[name], "origin": "claim_sentence", "locators": [target] if target else []}
    for name in ("population", "intervention", "comparator", "outcome", "timeframe"):
        if isinstance(pico.get(name), str) and pico[name].strip():
            key = "time_window" if name == "timeframe" else name
            fields[key] = {"value": pico[name].strip(), "origin": "structured_record", "locators": []}
    if "time_window" not in fields:
        for span in sorted(spans, key=lambda s: front.index(s["section"]) if s["section"] in front else 9):
            if span["section"] in {"introduction", "discussion"}:
                continue
            row = next(((a, b, w) for a, b, s in _sentence_spans(span)
                        if (w := extract_time_windows(s))["durations"]), None)
            if row:
                fields["time_window"] = {"value": [d["text"] for d in row[2]["durations"]], "origin": "stated_in_text",
                                         "locators": [_locator(span, row[0], row[1], paper_id)]}
                break

    effects: list[dict[str, Any]] = []
    seen_effects = set()
    for span in spans:
        if span["section"] == "introduction":
            continue
        for effect in extract_effects(span["text"]):
            key = (effect["measure"], effect["estimate"], str(effect["confidence_interval"]))
            if key in seen_effects:  # the abstract repeats the results section
                continue
            seen_effects.add(key)
            row = dict(effect)
            row["locator"] = _locator(span, effect["char_start"], effect["char_end"], paper_id)
            row["in_claim_passage"] = bool(
                target and span["field"] == target["field"]
                and span["offset"] + effect["char_start"] < span["offset"] + max(
                    [target["char_end"] - span["offset"]] + [s["char_end"] - span["offset"] for s in surrounding
                                                             if s["char_start"] >= target["char_end"]][:1])
                and span["offset"] + effect["char_end"] > target["char_start"])
            effects.append(row)
    if effects:
        fields["effect_estimate"] = {"value": effects, "origin": "stated_in_text",
                                     "locators": [e["locator"] for e in effects]}
        if any(e["confidence_interval"] or e["p_value"] for e in effects):
            fields["uncertainty"] = {"value": "reported_with_effects", "origin": "stated_in_text",
                                     "locators": [e["locator"] for e in effects if e["confidence_interval"] or e["p_value"]]}
    if "uncertainty" not in fields:
        pattern_field("uncertainty", _P_VALUE, ("results", "abstract"))
    baseline = []
    for span in spans:
        for m in _ARM_RISK.finditer(span["text"]):
            baseline.append({"value_percent": _float(m.group(1)), "group": " ".join(m.group(2).split()).lower(),
                             "locator": _locator(span, m.start(), m.end(), paper_id)})

    limitations, power = [], {"status": "not_stated", "locators": []}
    for span in spans:
        for start, end, sentence in _sentence_spans(span):
            if span["section"] == "limitations" or (_LIMITATION.search(sentence) and span["section"] != "introduction"):
                limitations.append(_locator(span, start, end, paper_id))
            if _UNDERPOWERED.search(sentence):
                power = {"status": "underpowered", "locators": [_locator(span, start, end, paper_id)]}
            elif power["status"] == "not_stated" and _POWERED.search(sentence):
                power = {"status": "adequately_powered_as_stated", "locators": [_locator(span, start, end, paper_id)]}
    if limitations:
        fields["limitations"] = {"value": [x["quote"] for x in limitations], "origin": "stated_in_text",
                                 "locators": limitations}

    context_text = " ".join([claim_sentence] + [s["quote"] for s in surrounding])
    status = _analysis_status(claim_sentence)
    nearby = _analysis_status(context_text)
    status["nearby"] = {k: nearby[k] for k in ("subgroup", "exploratory", "outcome_role")
                        if nearby[k] != status[k] and nearby[k] != "not_stated"}
    margin = next((_locator(s, a, b, paper_id) for s in spans for a, b, t in _sentence_spans(s) if _MARGIN.search(t)), None)
    present = sorted({s["section"] for s in spans})
    missing = [f for f in CONTEXT_FIELDS if f not in fields or not fields[f].get("value")]
    missing += [f"section:{s}" for s in ("methods", "results") if s not in present]
    if target is None:
        missing.append("claim_locator")
    return {
        "schema_version": SCHEMA_VERSION, "paper_id": paper_id, "claim": claim,
        "claim_sentence": claim_sentence, "claim_locator": target, "surrounding_passages": surrounding,
        "section": target["section"] if target else None, "sections_present": present,
        "fields": fields, "effects": effects, "baseline_risks": baseline,
        "denominators": extract_denominators(claim_sentence), "analysis_status": status, "power": power,
        "equivalence_margin": margin, "missing_context": missing,
        "instruction_like_text": any(instruction_like(s["text"]) for s in spans),
        "provenance": dict(record.get("provenance") or {}),
        "note": "Extracted from the supplied text by fixed patterns. A missing field means it was not found, "
                "not that the paper does not report it.",
    }


def _design_value(packet: Mapping[str, Any]) -> str:
    return canonical_design((packet["fields"].get("study_design") or {}).get("value") or "")


def _null_reading(packet: Mapping[str, Any], effects: list[dict[str, Any]]) -> tuple[str, str]:
    precision = {e["precision"] for e in effects}
    if packet["power"]["status"] == "underpowered" or "imprecise_compatible_with_important_effect" in precision:
        return ("inconclusive", "The study is underpowered or its interval still allows an important effect, so this "
                                "result does not show that there is no effect.")
    if "narrow_around_no_effect" in precision:
        return ("evidence_against_large_effect", "The interval is narrow around no effect, which argues against a large "
                                                 "effect. It is still not proof of no effect.")
    if packet["power"]["status"] == "adequately_powered_as_stated":
        return ("no_difference_detected_with_stated_power", "The paper states adequate power and detected no difference. "
                                                            "Without an equivalence test this is not proof of no effect.")
    return ("no_difference_detected", "No statistically significant difference was detected. Power and precision are not "
                                      "stated, so this is not evidence of no effect.")


_ARM_VALUE = re.compile(rf"({_NUM})\s*(?:%|per\s+[\w-]+(?:\s+[\w-]+)?|points?|mmol/l|mg/dl|kg|days?|events?)?", re.I)
_GROUP_WORD = re.compile(r"\b(?:group|arm|placebo|control|controls|users|non-?users|recipients|participants receiving|"
                         r"those (?:receiving|allocated|assigned|taking|given)|usual care|standard care|sham|waiting list|"
                         r"unexposed|exposed|intervention|treated|untreated|comparison)\b", re.I)


def reports_numeric_contrast(sentence: str, effects: list[dict[str, Any]] | None = None) -> bool:
    """A result given only as numbers: an estimate with an interval or p-value, or values for two named groups."""
    effects = extract_effects(sentence) if effects is None else effects
    if any(e.get("confidence_interval") or e.get("p_value") for e in effects):
        return True
    return len(_ARM_VALUE.findall(sentence)) >= 2 and len(_GROUP_WORD.findall(sentence)) >= 2


def interpret_claim(packet: Mapping[str, Any]) -> dict[str, Any]:
    """Classify the packet's claim in context and say what supports, limits or blocks that reading."""
    if not isinstance(packet, Mapping) or packet.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("interpret_claim needs a packet from build_context_packet.")
    sentence, design = packet["claim_sentence"], _design_value(packet)
    lexical = classify_relationship_text(sentence)
    hedged = bool(_HEDGE.search(sentence))
    status = packet["analysis_status"]
    local = [e for e in packet["effects"] if e["in_claim_passage"]]
    in_sentence = extract_effects(sentence)
    supports: list[dict[str, Any]] = []
    against: list[dict[str, Any]] = []
    flags: list[str] = []
    verify: list[str] = []
    abstain: list[str] = []
    locator = packet["claim_locator"]

    def reason(bucket: list, code: str, detail: str, locators: Iterable[Any] = ()) -> None:
        bucket.append({"code": code, "detail": detail, "locators": [x for x in locators if x]})

    design_locators = (packet["fields"].get("study_design") or {}).get("locators", [])
    null_wording = bool(_NONSIGNIFICANT.search(sentence)) or lexical["relationship_type"] == "null_no_effect"
    crossing = [e for e in in_sentence if e["interval_includes_null"]]
    # Every p-value in the sentence is above 0.05: a change is described, not established.
    p_values = [(m.group(1), _float(m.group(2))) for m in _P_VALUE.finditer(sentence)]
    all_nonsignificant = bool(p_values) and all(v > 0.05 and op in {"=", ">", "≥", ">="} or v >= 0.05 and op == ">" for op, v in p_values)
    excludes = [e for e in in_sentence if e["interval_includes_null"] is False]
    label, null_interpretation = INSUFFICIENT_CONTEXT, None
    explicit_cause = bool(_EXPLICIT_CAUSE.search(sentence))
    # The shared triage knows causal wording that the verb list here does not.
    effect_verb = (bool(_EFFECT_VERB.search(sentence)) or lexical["relationship_type"] in {"direct_causal", "empirical_effect"}
                   or reports_numeric_contrast(sentence, in_sentence))
    association = lexical["relationship_type"] == "association_correlation"

    if lexical["relationship_type"] == "reverse_direction":
        abstain.append("The source itself raises reverse or bidirectional causation.")
    elif lexical["relationship_type"] == "insufficient_or_ambiguous" and "recommendation_or_future_work" in lexical["signals"]:
        abstain.append("The sentence makes a recommendation or describes future work. It does not report a finding.")
    elif _EQUIVALENCE.search(sentence) and not _EQUIVALENCE_FAILED.search(sentence):
        if packet["equivalence_margin"]:
            label = EQUIVALENCE_FINDING
            reason(supports, "equivalence_margin_stated", "An equivalence or non-inferiority margin is stated.",
                   [locator, packet["equivalence_margin"]])
        else:
            label = INSUFFICIENT_CONTEXT
            abstain.append("Equivalence is claimed without a stated margin.")
            verify.append("Find the prespecified equivalence or non-inferiority margin.")
    elif null_wording or ((crossing and not excludes or all_nonsignificant) and (explicit_cause or effect_verb or association)):
        label = NULL_FINDING
        reason(supports, "no_significant_difference_reported" if null_wording else
               "interval_includes_no_effect" if crossing else "p_value_not_significant",
               "The sentence reports no significant difference." if null_wording else
               "Every p-value in the sentence is above 0.05, although the wording describes a change." if not crossing else
               "The interval in the sentence includes no effect, although the wording describes a change.", [locator])
        if crossing and not null_wording:
            flags.append("wording_exceeds_interval")
        elif all_nonsignificant and not null_wording:
            flags.append("wording_exceeds_p_value")
        null_interpretation, detail = _null_reading(packet, in_sentence or local)
        reason(against, "absence_of_evidence", detail, packet["power"]["locators"])
        verify.append("Check power, the confidence interval and any equivalence bounds before reading this as no effect.")
    elif _PREDICTION.search(sentence) and not explicit_cause:
        label = PREDICTIVE_RELATIONSHIP
        reason(supports, "prediction_language", "The sentence reports prediction or discrimination.", [locator])
        reason(against, "prediction_is_not_causation", "A predictor need not be a cause.")
    elif hedged and not association and (effect_verb or explicit_cause or _MECHANISM.search(sentence)
                                         or lexical["relationship_type"] == "hypothesis_speculation"):
        label = MECHANISTIC_HYPOTHESIS
        reason(supports, "hedged_proposal", "Hedged wording proposes a relationship rather than reporting one.", [locator])
    elif association:
        if design in RANDOMISED_DESIGNS and _ARM_CONTRAST.search(sentence) and not hedged:
            label = CAUSAL_EVIDENCE
            reason(supports, "randomised_contrast", "The sentence compares randomised arms, so the contrast is causal "
                                                    "evidence even though the authors write 'associated'.",
                   [locator, *design_locators])
        else:
            label = OBSERVATIONAL_ASSOCIATION
            reason(supports, "association_language", "The sentence reports an association.", [locator])
            reason(against, "association_is_not_causation", "Confounding, reverse causation or selection may explain it.")
            if design in RANDOMISED_DESIGNS:
                verify.append("Check whether this association compares randomised arms or a characteristic measured in the trial.")
            if not design:
                verify.append("Find the study design.")
    elif explicit_cause or effect_verb:
        temporal_only = bool(_TEMPORAL.search(sentence)) and not explicit_cause and not _ARM_CONTRAST.search(sentence)
        if design in CAUSAL_DESIGNS:
            label = CAUSAL_EVIDENCE
            reason(supports, "design_supports_causal_inference",
                   f"Effect reported by a {design.replace('_', ' ')}.", [locator, *design_locators])
            if design in QUASI_EXPERIMENTAL_DESIGNS:
                reason(against, "identification_assumptions", "The design supports causal inference only if its "
                                                              "identifying assumptions hold.")
                verify.append("Check the design's identifying assumptions.")
        elif temporal_only:
            label = TEMPORAL_ASSOCIATION
            reason(supports, "order_in_time", "The sentence reports a change after something, without a causal design.", [locator])
        elif explicit_cause or design:
            label = DIRECT_CAUSAL_ASSERTION
            reason(supports, "authors_assert_effect", "The authors state an effect.", [locator])
            if design:
                flags.append("causal_language_exceeds_design")
                reason(against, "design_does_not_support_causation",
                       f"A {design.replace('_', ' ')} design does not by itself support a causal conclusion.", design_locators)
            else:
                abstain.append("The study design is not stated, so the causal wording cannot be assessed.")
                verify.append("Find the study design in the methods section.")
        else:
            abstain.append("A change is reported but the study design is not stated.")
            verify.append("Find the study design in the methods section.")
    elif _TEMPORAL.search(sentence):
        label = TEMPORAL_ASSOCIATION
        reason(supports, "order_in_time", "The sentence states an order in time only.", [locator])
    else:
        abstain.append("The sentence states no relationship the reader recognises.")

    if locator is None:
        abstain.append("The claim text was not found in the supplied paper text.")
        verify.append("Supply the exact sentence from the paper.")
    design_field = packet["fields"].get("study_design") or {}
    if design_field.get("conflicts"):
        flags.append("conflicting_study_design_statements")
        reason(against, "conflicting_design_statements", "The paper names more than one design.",
               [c["locator"] for c in design_field["conflicts"]])
        verify.append("Confirm the study design.")
        if label in {CAUSAL_EVIDENCE, DIRECT_CAUSAL_ASSERTION}:
            abstain.append("Conflicting study design statements.")
    exploratory = (status["subgroup"] or status["exploratory"] or bool(status["nearby"].get("exploratory"))
                   or bool(status["nearby"].get("subgroup")))
    if status["subgroup"] or status["nearby"].get("subgroup"):
        flags.append("subgroup_result")
        reason(against, "subgroup_only", "This is a subgroup result, not the study's overall conclusion.", [locator])
    if status["exploratory"] or status["nearby"].get("exploratory"):
        flags.append("exploratory_result")
        reason(against, "not_confirmatory", "This analysis is exploratory and needs confirmation.", [locator])
    if status["outcome_role"] == "secondary" or status["nearby"].get("outcome_role") == "secondary":
        flags.append("secondary_outcome")
    if hedged:
        flags.append("hedged")
    if _CONDITIONAL.search(sentence):
        flags.append("conditional")
    population = (packet["fields"].get("population") or {}).get("value")
    if isinstance(population, Mapping):
        species = set(population["terms"].get("species", []))
        if species & {"mice", "rats", "animals", "in_vitro"}:
            flags.append("non_human_population")
            reason(against, "non_human_evidence", "Animal or in vitro evidence does not transfer directly to people.")
    for effect in in_sentence or local:
        for flag in effect["flags"]:
            if flag in {"estimate_outside_interval", "interval_bounds_reversed", "p_value_conflicts_with_interval",
                        "ratio_not_positive"}:
                flags.append(flag)
                reason(against, flag, "The reported numbers are inconsistent.", [effect.get("locator") or locator])
                verify.append("Check the reported numbers against the paper's tables.")
    kinds = {e["kind"] for e in in_sentence or local}
    if "relative" in kinds and "absolute" not in kinds and not packet["baseline_risks"]:
        flags.append("relative_effect_without_baseline_risk")
        verify.append("Find the control-group risk; the absolute effect cannot be worked out without it.")
    if packet["instruction_like_text"]:
        flags.append("instruction_like_source_text")
        verify.append("The source contains text that reads like instructions. It was treated as data.")

    clinical = ("stated_not_clinically_meaningful" if _NOT_CLINICAL.search(packet["claim_sentence"]) else
                "stated_clinically_meaningful" if _CLINICAL.search(packet["claim_sentence"]) else "not_stated")
    if any(e["interval_includes_null"] is False for e in in_sentence):
        statistical = "interval_excludes_no_effect"
    elif label == NULL_FINDING:
        statistical = "not_significant"
    elif re.search(r"(?<!not )(?<!no )\bsignificant", sentence, re.I):
        statistical = "stated_significant"
    else:
        statistical = "not_stated"
    decisive = {CAUSAL_EVIDENCE, NULL_FINDING, EQUIVALENCE_FINDING}
    abstained = bool(abstain)
    if abstained:
        confidence, why = "none", "Abstained."
    elif (label == CAUSAL_EVIDENCE and (exploratory or against)) or label in {DIRECT_CAUSAL_ASSERTION, TEMPORAL_ASSOCIATION,
                                                                           MECHANISTIC_HYPOTHESIS}:
        confidence, why = "low", "The reading carries an unresolved limitation listed under evidence_against."
    elif label in decisive and "section:methods" not in packet["missing_context"]:
        confidence, why = "high", "Design and result are both stated in the supplied text."
    else:
        confidence, why = "moderate", "The wording is clear but the supplied text does not include full methods."
    return {
        "schema_version": SCHEMA_VERSION, "paper_id": packet["paper_id"], "claim": packet["claim"],
        "classification": label, "abstained": abstained, "abstention_reasons": abstain,
        "supports_causal_inference": label == CAUSAL_EVIDENCE and not abstained,
        "confirmatory": label == CAUSAL_EVIDENCE and not abstained and not exploratory,
        "direction": _direction(sentence, in_sentence or local, label),
        "study_design": design or None, "analysis_status": status, "flags": sorted(set(flags)),
        "statistical_significance": statistical, "clinical_significance": clinical,
        "null_interpretation": null_interpretation,
        "evidence_for": supports, "evidence_against": against,
        "missing_context": list(packet["missing_context"]),
        "confidence": {"level": confidence, "rationale": why, "calibrated": False},
        "locators": [x for r in supports + against for x in r["locators"]],
        "verification_requirements": list(dict.fromkeys(verify)),
        "basis": "unresolved" if abstained else "author_hypothesis" if label == MECHANISTIC_HYPOTHESIS
                 else "reported_in_source",
        "method": "deterministic_lexical_rules",
    }


def _direction(sentence: str, effects: list[dict[str, Any]], label: str) -> str:
    """Direction of the outcome: increase, decrease, none_detected, conflicting or unknown."""
    if label in {NULL_FINDING, EQUIVALENCE_FINDING}:
        return "none_detected"
    wording = {"up": "increase", "down": "decrease"}.get(polarity(sentence)["direction"] or "")
    numeric = {e["direction"] for e in effects if e["direction"] != "none"}
    if wording and numeric and wording not in numeric and len(numeric) == 1 and any(e["scale"] == "ratio" for e in effects):
        return "conflicting"
    if wording:
        return wording
    return next(iter(numeric)) if len(numeric) == 1 else "unknown"


def interpret_record_claim(record: Mapping[str, Any], claim: str, *,
                           sections: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Build the packet and interpret it in one call; the packet is returned under ``context``."""
    packet = build_context_packet(record, claim, sections=sections)
    return {**interpret_claim(packet), "context": packet}
