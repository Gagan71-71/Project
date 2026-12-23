"""Structured extraction and cross-paper synthesis for a saved collection (issue #213, sections 4.3 and 4.4).

Uses the shared parts instead of a second implementation: :mod:`scientific_context` for
extraction and :mod:`proposition_evidence` for labels, comparison and study counting.

Agreement and disagreement only mean something about a stated proposition, so they are
reported only when the researcher gives one. Without it, the analysis describes the papers
and how they differ. Records that are not studies (datasets, journals, patents) are listed
and never counted as evidence for a finding.
"""
from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping
import hashlib
import json
import re

from . import scientific_context as sc
from .claim_checks import extract_population, sentences
from .facets.schema import RESTRICTED_ACCESS_CLASSES
from .causal_verdict import causal_verdict
from .proposition_evidence import Proposition, _entity_match, group_studies, synthesise_proposition
from .study_appraisal import recommend_risk_of_bias_framework

SCHEMA_VERSION = "collection-analysis-v1"
EVIDENCE_FACETS = frozenset({"articles", "primary_sources", "unspecified"})
MAX_FINDINGS_PER_PAPER = 8
MAX_QUOTES_PER_PAPER = 3

_QUESTION = re.compile(r"\b(?:we (?:aimed|sought|asked|investigated|examined|assessed|evaluated|tested)|"
                       r"(?:aim|objective|purpose) (?:of this (?:study|trial|review) )?(?:was|is)|to (?:determine|assess|evaluate|"
                       r"investigate|examine|test) (?:whether|if|the)|research question)\b", re.I)
_PRIMARY = re.compile(r"\bprimary (?:\w+ )?(?:outcome|end ?point)s?\b", re.I)
_SECONDARY = re.compile(r"\bsecondary (?:\w+ )?(?:outcome|end ?point)s?\b", re.I)


def _rid(record: Mapping[str, Any]) -> str:
    return str(record.get("record_id") or record.get("id"))


def _facet(record: Mapping[str, Any]) -> str:
    return str(record.get("facet") or "unspecified")


def _has_text(record: Mapping[str, Any]) -> bool:
    return any(isinstance(record.get(k), str) and record[k].strip() for k in ("abstract", "summary", "full_text")) \
        or bool(record.get("evidence_chunks"))


def _rows(record: Mapping[str, Any]) -> Iterable[tuple[dict[str, Any], str]]:
    """(span, sentence) for every body sentence, results first, each distinct sentence once."""
    order = {"results": 0, "abstract": 1, "unlabelled": 2, "discussion": 3, "limitations": 4, "methods": 5}
    seen = set()
    for span in sorted(sc._sources(record, None), key=lambda s: order.get(s["section"], 6)):
        if span["section"] in {"title", "introduction"}:
            continue
        for start, end in sentences(span["text"]):
            text = span["text"][start:end].strip()
            key = " ".join(text.split()).casefold()
            if len(key) > 8 and key not in seen:
                seen.add(key)
                yield span, text


def extract_study(record: Mapping[str, Any]) -> dict[str, Any]:
    """Structured study fields for one saved record. Each value has exact locators; absent ones are listed."""
    paper = sc.paper_identity(record)
    out: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "record_id": _rid(record), "paper_id": paper,
                           "facet": _facet(record), "title": record.get("title"), "fields": {}, "findings": [], "effects": [],
                           "missing": []}
    if not _has_text(record):
        out["status"] = "no_text_available"
        out["missing"] = ["text"]
        return out
    rows = list(_rows(record))
    if not rows:
        out["status"] = "no_text_available"
        out["missing"] = ["text"]
        return out
    out["status"] = "extracted"
    anchor = sc.build_context_packet(record, rows[0][1])
    fields = {k: v for k, v in anchor["fields"].items() if k not in {"intervention", "outcome", "effect_estimate"}
              or v["origin"] == "structured_record"}
    for span, sentence in rows:
        begin = span["text"].find(sentence)
        locator = sc._locator(span, begin, begin + len(sentence), paper)
        for name, rx in (("research_question", _QUESTION), ("primary_outcome", _PRIMARY), ("secondary_outcomes", _SECONDARY)):
            if rx.search(sentence) and name not in fields:
                fields[name] = {"value": sentence, "origin": "stated_in_text", "locators": [locator]}
        if span["section"] in {"methods", "limitations"} or _QUESTION.search(sentence) or len(out["findings"]) >= MAX_FINDINGS_PER_PAPER:
            continue
        reading = sc.interpret_claim(sc.build_context_packet(record, sentence))
        if reading["classification"] == sc.INSUFFICIENT_CONTEXT and not sc.extract_effects(sentence):
            continue
        out["findings"].append({"quote": sentence, "locator": locator,
                                **{k: reading[k] for k in ("classification", "direction", "abstained", "flags",
                                                           "supports_causal_inference", "null_interpretation")}})
    out["effects"] = anchor["effects"]
    out["baseline_risks"] = anchor["baseline_risks"]
    out["power"] = anchor["power"]
    design = (fields.get("study_design") or {}).get("value")
    out["bias"] = {"status": "not_assessed", "stated_limitations": (fields.get("limitations") or {}).get("value") or [],
                   "suggested_tool": recommend_risk_of_bias_framework(
                       {"randomized_controlled_trial": "randomized trial", "case_control": "case-control"}.get(design, design))}
    out["fields"] = fields
    expected = ("research_question", "study_design", "population", "sample_size", "comparator", "primary_outcome",
                "time_window", "limitations")
    out["missing"] = [f for f in expected if f not in fields or not fields[f].get("value")]
    if not out["effects"]:
        out["missing"].append("effect_estimates")
    return out


def _population_terms(study: Mapping[str, Any]) -> list[str]:
    value = (study["fields"].get("population") or {}).get("value")
    if isinstance(value, str):
        value = extract_population(value)
    if not value:
        return []
    return sorted({t for terms in value["terms"].values() for t in terms} | {" ".join(c) for c in value["conditions"]})


# Experiment E2 switch. Results sentences usually say "the treatment group" rather than the drug's name.
# When no sentence names both, a sentence naming the outcome with a number is accepted if the same paper
# names the exposure elsewhere; the exposure is then recorded as resolved from the paper, not the quote.
RECORD_EXPOSURE_FALLBACK = True
_HAS_NUMBER = re.compile(r"\d")


_STUDIED = re.compile(r"\b(?:randomi[sz]\w*|assigned|allocated|received|receiving|given|taking|treated|exposed|exposure|users?|"
                      r"consum\w*|intake|offered|enrolled in|participat\w+|attend\w*|use of|programme|program|course|visits?)\b", re.I)
_MERELY_MENTIONED = re.compile(r"\b(?:related|similar|analogue|analog|unlike|differs? from|different from|same (?:chemical |drug )?class|"
                               r"in contrast to|compared (?:with|to) (?:the )?(?:related|similar))\b", re.I)


def _paper_names_exposure(record: Mapping[str, Any], proposition: Proposition) -> bool:
    """The paper studies the exposure: it is named where participants are assigned, given or exposed to it (or in the
    title), possibly across those sentences. A paper that only mentions it as a related compound does not count."""
    studied = [s for _, s in _rows(record) if _STUDIED.search(s) and not _MERELY_MENTIONED.search(s)]
    text = " ".join(studied) + " " + str(record.get("title") or "")
    return _entity_match(proposition.exposure, text) == "match"


def _names_outcome_head(sentence: str, proposition: Proposition) -> bool:
    """The sentence contains the outcome's head noun ("weight" in "body weight")."""
    from .claim_scope_checks import entity_tokens
    words = [w for w in re.findall(r"[a-z0-9][a-z0-9-]*", proposition.outcome.lower()) if entity_tokens(w)]
    return bool(words) and bool(entity_tokens(words[-1]) & entity_tokens(sentence))


def _paper_names_outcome(record: Mapping[str, Any], proposition: Proposition) -> bool:
    text = " ".join(s for _, s in _rows(record)) + " " + str(record.get("title") or "")
    return _entity_match(proposition.outcome, text) == "match"


def select_quotes_with_basis(record: Mapping[str, Any], proposition: Proposition) -> tuple[list[str], str]:
    """Quotes and how they were chosen: ``both_named`` or ``exposure_from_paper``."""
    quotes = select_quotes(record, proposition)
    if quotes or not RECORD_EXPOSURE_FALLBACK or not _paper_names_exposure(record, proposition):
        return quotes, "both_named"
    out = _fallback_quotes(record, proposition)
    if out:
        return out, "exposure_from_paper"
    # The paper states its primary outcome, then reports it without repeating the name:
    # "The primary outcome was HbA1c at 26 weeks. ... Mean change was -1.8 with X and -0.9 with placebo."
    rows = list(_rows(record))
    anchor = next((i for i, (_, s) in enumerate(rows) if _PRIMARY_OUTCOME.search(s)
                   and _entity_match(proposition.outcome, s) in {"match", "partial"}), None)
    if anchor is not None:
        for span, sentence in rows[anchor + 1:]:
            if _HAS_NUMBER.search(sentence) and _result_like(sentence) and not _SECONDARY.search(sentence):
                return [sentence], "primary_outcome_result"
    return [], "both_named"


_PRIMARY_OUTCOME = re.compile(r"\bprimary (?:\w+ )?(?:outcome|end ?point)\b", re.I)
_SECONDARY = re.compile(r"\bsecondary\b|\badverse (?:events?|effects?)\b|\bside effects?\b", re.I)


def _fallback_quotes(record: Mapping[str, Any], proposition: Proposition) -> list[str]:
    out = []
    for span, sentence in _rows(record):
        if span["section"] in {"methods", "limitations"} or _QUESTION.search(sentence):
            continue
        outcome = _entity_match(proposition.outcome, sentence)
        # A results sentence may shorten the outcome ("systolic pressure" for "systolic blood pressure");
        # partial naming is accepted only when the paper names the full outcome elsewhere.
        if (outcome == "match" or outcome == "partial" and (_paper_names_outcome(record, proposition)
                                                             or _names_outcome_head(sentence, proposition))) \
                and _HAS_NUMBER.search(sentence) and _result_like(sentence):
            out.append(sentence)
        if len(out) == MAX_QUOTES_PER_PAPER:
            break
    return out


_METHODS_CUE = re.compile(r"\b(?:we (?:randomi[sz]ed|recruited|enrolled|included|followed|identified|defined|measured)|"
                         r"were (?:randomly )?(?:assigned|allocated|randomi[sz]ed|recruited|enrolled|eligible)|"
                         r"(?:primary|secondary) (?:outcome|end ?point) was|was defined as|were defined as|"
                         r"was (?:assessed|measured|recorded)|were (?:assessed|measured|recorded))\b", re.I)
_RESULT_CUE = re.compile(r"\b(?:CI|confidence interval|ratio|difference|p\s*[<=>]|versus|vs\.?|compared with|than|"
                         r"reduced|increased|lower|higher|fewer|more|did not differ|no significant)\b|%", re.I)


def _result_like(sentence: str) -> bool:
    return bool(_RESULT_CUE.search(sentence)) and not (_METHODS_CUE.search(sentence) and not sc.reports_numeric_contrast(sentence))


def select_quotes(record: Mapping[str, Any], proposition: Proposition) -> list[str]:
    """Sentences that name both the exposure and the outcome. Results come before methods and design statements."""
    found = []
    for span, sentence in _rows(record):
        if span["section"] in {"methods", "limitations"} or _QUESTION.search(sentence):
            continue
        if _entity_match(proposition.exposure, sentence) == "match" and _entity_match(proposition.outcome, sentence) == "match":
            found.append(sentence)
    results = [s for s in found if _result_like(s)]
    return (results or found)[:MAX_QUOTES_PER_PAPER] if results else []


def _spread(studies: list[dict[str, Any]], name: str, value) -> dict[str, Any] | None:
    rows: dict[str, list[str]] = {}
    unknown = []
    for study in studies:
        found = value(study)
        for item in found:
            rows.setdefault(item, []).append(study["record_id"])
        if not found:
            unknown.append(study["record_id"])
    if not rows:
        return None
    return {"dimension": name, "values": [{"value": k, "record_ids": v} for k, v in sorted(rows.items())],
            "not_stated": unknown, "differs": len(rows) > 1}


def collection_digest(collection: Mapping[str, Any]) -> str:
    """Digest of the records analysed, so an analysis can be recognised as out of date."""
    payload = json.dumps(collection.get("records", []), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def analyse_collection(collection: Mapping[str, Any], proposition: Proposition | Mapping[str, Any] | None = None, *,
                       structured: str | None = None, track: str = "causal") -> dict[str, Any]:
    """Extract every record, describe how the studies differ and, given a proposition, synthesise the evidence.

    ``structured`` ("rules" or "lenient") also runs the structure-aware reader and rule-based adjudicator
    (:mod:`structured_adjudication`) and adds its verdict as ``structured_adjudication``. It is opt-in and
    changes nothing else in the result. "rules" calls a randomised result causal only when a report states blinding
    or an objective outcome, analysis by assigned group and concealed allocation; "lenient" does not ask for these.
    """
    if proposition is not None and not isinstance(proposition, Proposition):
        proposition = Proposition.from_dict(proposition)
    records = [dict(r) for r in collection.get("records", [])]
    references = [{"number": i + 1, "record_id": _rid(r), "paper_id": sc.paper_identity(r), "title": r.get("title") or "Untitled record",
                   "facet": _facet(r), "people": r.get("people") or r.get("authors") or [],
                   "published": (r.get("dates") or {}).get("published") if isinstance(r.get("dates"), Mapping) and r["dates"].get("published")
                   else r.get("year"),
                   "venue": (r.get("extension") or {}).get("venue") if isinstance(r.get("extension"), Mapping) else None,
                   "identifiers": dict(r.get("identifiers") or {k: r[k] for k in ("doi", "pmid") if r.get(k)}),
                   "source_url": r.get("source_url") or r.get("url") or "", "provider": r.get("provider") or r.get("source") or "unknown",
                   "access_status": r.get("access_status") or "unknown", "license_status": r.get("license_status") or "unknown",
                   "license_evidence": r.get("license_evidence") or {}, "provenance": r.get("provenance") or {},
                   "quotes_allowed": r.get("access_status") not in RESTRICTED_ACCESS_CLASSES}
                  for i, r in enumerate(records)]
    papers = [r for r in records if _facet(r) in EVIDENCE_FACETS]
    studies = [extract_study(r) for r in papers]
    readable = [s for s in studies if s["status"] == "extracted"]
    field = lambda name: lambda s: [str((s["fields"].get(name) or {}).get("value"))] if (s["fields"].get(name) or {}).get("value") else []
    windows = lambda s: [w for w in ((s["fields"].get("time_window") or {}).get("value") or [])] \
        if isinstance((s["fields"].get("time_window") or {}).get("value"), list) else field("time_window")(s)
    differences = [d for d in (
        _spread(readable, "study design", field("study_design")), _spread(readable, "population", _population_terms),
        _spread(readable, "comparator", field("comparator")), _spread(readable, "follow-up", windows)) if d]
    overlap = group_studies(papers)
    gaps = []
    if not readable and papers:
        gaps.append({"text": "No saved paper has text that can be read, so no finding could be extracted.",
                     "record_ids": [s["record_id"] for s in studies]})
    elif len(readable) < len(studies):
        gaps.append({"text": "Some papers have no abstract or full text saved.",
                     "record_ids": [s["record_id"] for s in studies if s["status"] != "extracted"]})
    for name, label in (("study_design", "study design"), ("sample_size", "sample size"), ("comparator", "comparator"),
                        ("effect_estimates", "effect estimate"), ("limitations", "limitations")):
        rows = [s["record_id"] for s in readable if name in s["missing"]]
        if rows:
            gaps.append({"text": f"The saved text does not state the {label}.", "record_ids": rows})
    if readable and not any((s["fields"].get("study_design") or {}).get("value") in sc.RANDOMISED_DESIGNS for s in readable):
        gaps.append({"text": "No saved paper states a randomised design.", "record_ids": [s["record_id"] for s in readable]})

    synthesis, unmatched = None, []
    if proposition is not None:
        items = []
        for record in papers:
            quotes, basis = select_quotes_with_basis(record, proposition)
            if basis in {"exposure_from_paper", "primary_outcome_result"} and quotes:
                pico = dict(record.get("pico") or {})
                pico.setdefault("intervention", proposition.exposure)
                if _paper_names_outcome(record, proposition):
                    pico.setdefault("outcome", proposition.outcome)
                if basis == "primary_outcome_result":
                    pico["outcome"] = proposition.outcome
                record = {**record, "pico": pico, "exposure_resolution": "named elsewhere in the paper, not in the quoted sentence",
                          "quote_basis": basis}
            items += [(record, q) for q in quotes]
            if not quotes:
                unmatched.append(_rid(record))
        synthesis = synthesise_proposition(proposition, items)
        by_paper: dict[str, list[str]] = {}
        for ref in references:
            by_paper.setdefault(ref["paper_id"], []).append(ref["record_id"])
        for row in synthesis["evidence"]:
            row["record_ids"] = by_paper.get(row["paper_id"], [])
        synthesis["verdict"] = causal_verdict(proposition.to_dict(), synthesis, papers)
        if unmatched:
            gaps.append({"text": "No sentence names both the exposure and the outcome, so these papers were not assessed against the proposition.",
                         "record_ids": unmatched})
    structured_result = None
    if structured and proposition is not None:
        from . import structured_adjudication as sadj
        sources = [{"source_id": _rid(r), "title": r.get("title") or "", "design": r.get("study_design") or "",
                    "text": next((r[k] for k in ("full_text", "abstract", "summary") if isinstance(r.get(k), str) and r[k].strip()), "")}
                   for r in papers]
        structured_result = sadj.adjudicate({"exposure": proposition.exposure, "outcome": proposition.outcome,
                                             "comparator": proposition.comparator or "", "population": proposition.population or "",
                                             "direction": proposition.direction}, sources, track=track, strict=structured != "lenient")
    result = {
        "schema_version": SCHEMA_VERSION, "collection_id": collection.get("id"), "collection_name": collection.get("name"),
        "collection_digest": collection_digest(collection), "references": references, "studies": studies,
        "context_only_records": [_rid(r) for r in records if _facet(r) not in EVIDENCE_FACETS],
        "differences": differences, "overlap": {k: overlap[k] for k in ("links", "uncertain_overlaps", "primary_study_count", "note")},
        "gaps": gaps, "synthesis": synthesis, "unmatched_records": unmatched,
        "counts": {"records": len(records), "facets": dict(Counter(_facet(r) for r in records)),
                   "papers": len(papers), "papers_with_text": len(readable)},
        "review_status": "automated_not_expert_validated",
        "limitations": ["Extracted from saved text by fixed rules. It can miss or misread a passage.",
                        "It is not a meta-analysis, a risk-of-bias assessment or expert review.",
                        "A result saved as metadata or an abstract has not been checked against the full paper."]
        + ([] if proposition is not None else ["No proposition was given, so agreement and disagreement were not judged."]),
    }
    if structured_result is not None:
        result["structured_adjudication"] = structured_result
    return result
