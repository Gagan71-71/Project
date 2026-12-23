"""One entry point for the causal engine, used by the app, the REST API and the MCP server.

Before this module the tested pipeline (``causal_llm_pipeline``: wide search terms, LLM rerank and adjudication
inside Formidable's rules, guardrails, appraisal) ran only from the benchmark scripts, and the app, API and MCP
server used the older ``causal_ingestion`` extractor. ``answer_causal_question`` does the whole job for a question:

1. turn the question into a proposition (population, exposure, comparator, outcome, direction), unless one is given;
2. widen the search terms (``causal_llm_pipeline.expand_question``);
3. add drug synonyms from ChEMBL to the exposure terms (search only, never evidence);
4. build the candidate pool from every scholarly provider the app knows (PubMed, Europe PMC with its medRxiv and
   bioRxiv preprints, OpenAlex, Semantic Scholar, Crossref, arXiv): each widened query, plus one PubMed query
   limited to randomised trials that names the exposure and outcome terms, joined across providers by PMID, DOI or
   title (``build_pool``);
5. fetch the registered trials from ClinicalTrials.gov for the registry check, with a PubMed lookup by NCT number;
6. run the pipeline with the guardrails on and the separate verifier call (G16); the LLM adjudicates, and the rule
   reader does not take part in the verdict;
7. run the same engine on the main harm outcome, shown beside the benefit verdict and never mixed into it.

The LLM is any ``complete_json`` client; the default is Claude through Claude Code (``ClaudeCodeClient``). Network
calls happen only through the ``search`` function passed in (default ``providers.search_pubmed``), so tests can
run offline. Nothing here changes a verdict: the floor and the guardrails in the pipeline decide.
"""
from __future__ import annotations

import os
import re
from typing import Any, Callable, Mapping, Sequence

from . import causal_llm_pipeline as clp
from . import deep_reading
from .structured_adjudication import missing_protections

SCHEMA_VERSION = "causal-engine-service-v1"
DIRECTIONS = ("decrease", "increase")

PROPOSITION_SYSTEM = (
    "You restate a causal research question as a proposition for a literature check. Return JSON: "
    "{\"population\": str, \"exposure\": str, \"comparator\": str, \"outcome\": str, \"direction\": "
    "\"decrease\" or \"increase\", \"time_window\": str, \"dose\": str}. Use the question's own words; the "
    "comparator is placebo, usual care or no treatment when the question names none; direction is what the "
    "question asks the exposure does to the outcome; time_window and dose only when the question states them, "
    "else \"\". Add nothing the question does not say.")
# Two-stage extraction: the first prompt handles natural-language questions and classifies them.
EXTRACT_PROPOSITION_SYSTEM = (
    "You are a research question analyser. Given a research question, extract the causal proposition "
    "if one is present. Return JSON with these fields:\n"
    "- \"is_causal\": boolean — true if the question asks about a causal or effect relationship "
    "(does X cause/affect/increase/reduce/prevent Y), false if purely descriptive.\n"
    "- \"exposure\": str — the intervention, treatment, risk factor or independent variable. "
    "Empty string if not identifiable.\n"
    "- \"outcome\": str — the health outcome, dependent variable or effect. Empty string if not identifiable.\n"
    "- \"direction\": \"decrease\" or \"increase\" — what the question implies the exposure does to the outcome. "
    "Empty string if direction is genuinely ambiguous.\n"
    "- \"population\": str — the study population or patient group. Empty string if not stated.\n"
    "- \"comparator\": str — what the exposure is compared against. \"placebo\" or \"no treatment\" if not stated.\n"
    "- \"time_window\": str — only if the question states a timeframe, else empty string.\n"
    "- \"dose\": str — only if the question states a dose, else empty string.\n"
    "- \"confidence\": float 0.0-1.0 — your confidence that you correctly extracted the proposition.\n"
    "- \"supporting_text\": str — the part of the question that supports your extraction.\n"
    "- \"ambiguity_reason\": str — if any field could not be extracted, explain why. Empty string if all clear.\n\n"
    "Rules:\n"
    "- Use the question's own words. Add nothing the question does not say.\n"
    "- For indirect causal questions like 'What is the effect of X on Y', extract X as exposure and Y as outcome.\n"
    "- For questions using increase/decrease language, map to the correct direction.\n"
    "- For questions without explicit causal keywords but with an implied effect relationship, still extract.\n"
    "- Never invent an outcome. If the outcome truly cannot be determined, leave it empty.\n"
    "- A question like 'What are the effects of X' has an ambiguous outcome (many possible effects).")
ADJUDICATE_PROPOSITION_SYSTEM = (
    "A previous extraction of a research question returned incomplete results. Given the original question "
    "and the partial extraction, determine whether the missing fields can be inferred from context.\n\n"
    "Return JSON:\n"
    "- \"can_infer\": boolean — true only if the missing fields can be reasonably inferred.\n"
    "- \"inferred_fields\": dict — the fields you can fill in, with the same names as the extraction.\n"
    "- \"reasoning\": str — why you believe the inference is valid, or why the question is genuinely ambiguous.\n"
    "- \"clarification_question\": str — if can_infer is false, a targeted question to ask the user. "
    "Empty string if can_infer is true.\n\n"
    "Rules:\n"
    "- Never invent an outcome that the question does not imply.\n"
    "- 'What are the effects of X' is genuinely ambiguous (outcome unknown) — ask the user.\n"
    "- 'Does X help with Y' implies outcome=Y, direction=decrease (improvement) — inferable.\n"
    "- 'Is X safe' implies outcome=adverse events, direction=decrease — inferable.\n"
    "- If direction is missing but exposure and outcome are clear, infer from context.")
HARMS_SYSTEM = (
    "Name the main harm outcomes that trials of this exposure, against this comparator, usually report as safety "
    "outcomes (for example major bleeding for an anticoagulant). Return JSON: {\"harm_outcomes\": [str]} with at "
    "most 2 short outcome names, or an empty list when none is usual. These names only point the search; the "
    "verdict on each comes from the papers.")
SCHOLARLY_PROVIDERS = ("PubMed", "Europe PMC", "OpenAlex", "Semantic Scholar", "Crossref", "arXiv")


def _clean(v: Any, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


class PropositionResult:
    """Structured result of causal proposition extraction.

    ``status`` is one of:
    - ``"ok"`` — a complete proposition was extracted.
    - ``"clarification_needed"`` — the question is causal but genuinely ambiguous;
      ``clarification_question`` has the question to ask the user.
    - ``"not_causal"`` — the question is descriptive, not causal; the standard
      scholarly search should run instead.

    ``proposition`` is the extracted dict (may be partial when status is not ``"ok"``).
    ``provenance`` records the original question and extraction metadata.
    """
    __slots__ = ("status", "proposition", "clarification_question", "provenance")

    def __init__(self, status: str, proposition: dict[str, Any],
                 clarification_question: str = "", provenance: dict[str, Any] | None = None):
        self.status = status
        self.proposition = proposition
        self.clarification_question = clarification_question
        self.provenance = provenance or {}


def _try_deterministic_parse(question: str) -> dict[str, Any] | None:
    """Fast deterministic parse for explicitly structured causal questions.

    Returns a proposition dict if the question matches a known pattern, None otherwise.
    """
    from .causal_propositions import parse_causal_query
    parsed = parse_causal_query(question)
    if not parsed:
        return None
    # Map the relationship verb to a direction.
    rel = parsed["relationship"].lower()
    if any(w in rel for w in ("reduce", "prevent", "decrease")):
        direction = "decrease"
    elif any(w in rel for w in ("increase", "induce", "trigger")):
        direction = "increase"
    else:
        # cause/lead to/result in — direction depends on context, cannot determine deterministically.
        return None
    return {"exposure": parsed["cause"], "outcome": parsed["effect"], "direction": direction,
            "population": "", "comparator": "placebo", "time_window": "", "dose": ""}


def _validate_extraction(raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Validate and clean the LLM extraction result. Returns (prop, missing_fields)."""
    prop = {k: _clean(raw.get(k)) for k in ("population", "exposure", "comparator", "outcome", "time_window", "dose")}
    prop = {k: v for k, v in prop.items() if v or k in ("population", "exposure", "comparator", "outcome")}
    prop["direction"] = str(raw.get("direction") or "").strip().lower()
    if prop["direction"] not in DIRECTIONS:
        prop["direction"] = ""
    missing = [k for k in ("exposure", "outcome") if not prop.get(k)]
    if not prop["direction"]:
        missing.append("direction")
    return prop, missing


def extract_proposition(question: str, client: Any) -> PropositionResult:
    """Extract a causal proposition from a natural-language research question.

    Three-stage extraction:
    1. Deterministic parse for explicitly structured questions.
    2. LLM extraction with the structured prompt.
    3. LLM adjudication/fallback when fields are missing.

    Never raises ValueError for user-facing questions. Returns a ``PropositionResult``
    with a status that callers can act on.
    """
    question = _clean(question, 4000)
    provenance = {"original_question": question, "extraction_version": "causal-proposition-extract-v2"}

    # Stage 1: deterministic parse
    det = _try_deterministic_parse(question)
    if det is not None:
        provenance["method"] = "deterministic"
        return PropositionResult("ok", det, provenance=provenance)

    # Stage 2: LLM extraction
    try:
        raw = client.complete_json(EXTRACT_PROPOSITION_SYSTEM, {"question": question})
    except clp.PendingLLMCall:
        raise
    except Exception as exc:
        provenance["method"] = "llm_extraction_failed"
        provenance["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
        return PropositionResult("not_causal", {"exposure": "", "outcome": "", "direction": ""},
                                 provenance=provenance)

    is_causal = raw.get("is_causal")
    if is_causal is False:
        provenance["method"] = "llm_classified_not_causal"
        return PropositionResult("not_causal", {"exposure": "", "outcome": "", "direction": ""},
                                 provenance=provenance)

    prop, missing = _validate_extraction(raw)
    prop_confidence = float(raw.get("confidence") or 0.0)
    provenance["method"] = "llm_extraction"
    provenance["confidence"] = prop_confidence
    provenance["supporting_text"] = _clean(raw.get("supporting_text"), 500)

    if not missing:
        return PropositionResult("ok", prop, provenance=provenance)

    # Stage 3: LLM adjudication for missing fields
    try:
        adj = client.complete_json(ADJUDICATE_PROPOSITION_SYSTEM, {
            "question": question, "partial_extraction": prop, "missing_fields": missing})
    except clp.PendingLLMCall:
        raise
    except Exception:
        # Adjudication failed; if only direction is missing and we have exposure+outcome,
        # default to "decrease" (most clinical questions ask about benefit).
        if missing == ["direction"] and prop.get("exposure") and prop.get("outcome"):
            prop["direction"] = "decrease"
            provenance["method"] = "llm_extraction_direction_defaulted"
            return PropositionResult("ok", prop, provenance=provenance)
        provenance["method"] = "adjudication_failed"
        clarification = (f"I found the exposure ({prop.get('exposure', '?')}) but could not determine the "
                         f"outcome. What outcome are you interested in?") if "outcome" in missing else ""
        return PropositionResult("clarification_needed", prop, clarification, provenance)

    if adj.get("can_infer"):
        inferred = adj.get("inferred_fields") or {}
        for field in missing:
            val = _clean(inferred.get(field))
            if val:
                prop[field] = val
                if field == "direction" and val not in DIRECTIONS:
                    prop[field] = ""
        # Re-check after inference
        _, still_missing = _validate_extraction(prop)
        if not still_missing:
            provenance["method"] = "llm_adjudicated"
            provenance["adjudication_reasoning"] = _clean(adj.get("reasoning"), 500)
            return PropositionResult("ok", prop, provenance=provenance)

    # Genuinely ambiguous — ask the user
    clarification = _clean(adj.get("clarification_question"), 500)
    if not clarification:
        if "outcome" in missing:
            clarification = (f"Your question mentions {prop.get('exposure', 'an exposure')} but the outcome "
                             f"is not clear. What specific outcome are you interested in?")
        elif "exposure" in missing:
            clarification = "What specific treatment, intervention or factor are you asking about?"
        else:
            clarification = ("Could you rephrase your question to specify what causes what? "
                             "For example: 'Does X reduce Y?'")
    provenance["method"] = "clarification_needed"
    provenance["ambiguity_reason"] = _clean(raw.get("ambiguity_reason") or adj.get("reasoning"), 500)
    return PropositionResult("clarification_needed", prop, clarification, provenance)


def proposition_from_question(question: str, client: Any) -> dict[str, Any]:
    """The question as a proposition, backward-compatible wrapper.

    Uses the new multi-stage ``extract_proposition`` and raises ``ValueError`` only
    for genuinely unextractable propositions, preserving the contract for callers that
    already handle the error.
    """
    result = extract_proposition(question, client)
    if result.status == "ok":
        return result.proposition
    if result.status == "not_causal":
        raise ValueError(f"the question is not causal: {question!r}")
    # clarification_needed
    raise ValueError(f"could not fully extract the causal proposition "
                     f"({result.clarification_question})")


def normalize_record(rec: Mapping[str, Any]) -> dict[str, Any]:
    """A provider record (PubMed, Europe PMC) in the shape the pipeline reads."""
    types = rec.get("publication_types")
    if not isinstance(types, list):
        types = [t.strip() for t in str(rec.get("publication_type") or "").split(";") if t.strip()]
    out = {"pmid": str(rec.get("pmid") or rec.get("id") or ""), "title": rec.get("title") or "",
           "abstract": rec.get("abstract") or "", "publication_types": types,
           "publication_date": {"year": str(rec.get("year"))} if rec.get("year") else rec.get("publication_date"),
           "design": rec.get("design") or "", "identifiers": {"doi": rec.get("doi")} if rec.get("doi") else {},
           "url": rec.get("url"), "source": rec.get("source")}
    if str(rec.get("europepmc_source") or "").upper() == "PPR" or any(re.search(r"preprint", t, re.I) for t in types):
        out["is_preprint"] = True
        if not any(re.search(r"preprint", t, re.I) for t in out["publication_types"]):
            out["publication_types"] = out["publication_types"] + ["Preprint"]
    if not out["pmid"]:
        doi = str(rec.get("doi") or "").lower()
        out["pmid"] = f"doi:{doi}" if doi else ""
    if rec.get("is_retracted"):
        out["is_retracted"] = True
        if "Retracted Publication" not in types:
            out["publication_types"] = types + ["Retracted Publication"]
    for k in ("comments_corrections", "relations", "mesh_terms"):
        if rec.get(k):
            out[k] = rec[k]
    return out


def _or(terms: Sequence[str], limit: int = 8) -> str:
    keep = [t for t in terms if t and len(t) <= 60][:limit]
    return " OR ".join(f'"{t}"' if " " in t else t for t in keep)


def search_queries(question: str, expansion: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The widened queries, plus one PubMed query limited to randomised trials that must name an exposure term and
    an outcome term (the noise control: a big trial in other words is found, an unrelated one is not)."""
    qs = [{"query": q, "kind": "widened", "per_page": 100} for q in (expansion.get("queries") or [question])]
    exp_t, out_t = list(expansion.get("exposure_terms") or []), list(expansion.get("outcome_terms") or [])
    if exp_t and out_t:
        qs.append({"query": f"({_or(exp_t)}) AND ({_or(out_t)}) AND randomized controlled trial[pt]",
                   "kind": "randomised trials naming exposure and outcome", "per_page": 200})
    return qs


def _title_key(title: Any) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(title or "").lower()).strip()[:160]


def merge_records(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Join the same paper found by several providers: by PMID, then DOI, then title. The longest abstract and
    every publication type are kept, with the providers that returned it."""
    out: list[dict[str, Any]] = []
    index: dict[str, int] = {}
    for r in rows:
        rec = normalize_record(r)
        keys = [k for k in (f"pmid:{rec['pmid']}" if rec["pmid"] and not rec["pmid"].startswith("doi:") else "",
                            f"doi:{str((rec.get('identifiers') or {}).get('doi') or '').lower()}"
                            if (rec.get("identifiers") or {}).get("doi") else "",
                            f"title:{_title_key(rec['title'])}" if len(_title_key(rec["title"])) > 20 else "") if k]
        hit = next((index[k] for k in keys if k in index), None)
        if hit is None:
            rec["providers"] = [rec.get("source")] if rec.get("source") else []
            out.append(rec)
            hit = len(out) - 1
        else:
            old = out[hit]
            if len(rec.get("abstract") or "") > len(old.get("abstract") or ""):
                old["abstract"] = rec["abstract"]
            if old["pmid"].startswith("doi:") and rec["pmid"] and not rec["pmid"].startswith("doi:"):
                old["pmid"] = rec["pmid"]
            old["publication_types"] = list(dict.fromkeys((old.get("publication_types") or []) +
                                                          (rec.get("publication_types") or [])))
            for k in ("is_retracted", "is_preprint"):
                if rec.get(k):
                    old[k] = True
            if not old.get("publication_date") and rec.get("publication_date"):
                old["publication_date"] = rec["publication_date"]
            if rec.get("source") and rec["source"] not in old["providers"]:
                old["providers"].append(rec["source"])
        for k in keys:
            index.setdefault(k, hit)
    return [r for r in out if r.get("pmid")]


def multi_provider_search(providers: Sequence[str] = SCHOLARLY_PROVIDERS, per_provider: int = 50
                          ) -> Callable[..., list[dict[str, Any]]]:
    """A search function over every scholarly provider, through the app's own provider layer (egress proxy,
    caching, retries, diagnostics). A provider that fails is recorded in ``search.diagnostics`` and skipped."""
    from . import providers as pv

    def search(query: str, per_page: int = per_provider) -> list[dict[str, Any]]:
        rows, errors, diag = pv.search_all(query, per_provider=min(per_page, 100), providers=list(providers),
                                           return_diagnostics=True)
        search.diagnostics.extend({k: d.get(k) for k in ("provider", "query", "status", "records_returned", "error")}
                                  for d in diag)
        return rows
    search.diagnostics = []  # type: ignore[attr-defined]
    return search


def pubmed_only_search() -> Callable[..., list[dict[str, Any]]]:
    from .providers import search_pubmed
    return lambda query, per_page=100: search_pubmed(query, per_page=per_page)


def build_pool(question: str, expansion: Mapping[str, Any], search: Callable[..., Any] | None = None,
               trial_search: Callable[..., Any] | None = None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run every query on every provider, plus the randomised-trial query on PubMed, and join the records."""
    search = search or multi_provider_search()
    trial_search = trial_search or (search if getattr(search, "diagnostics", None) is None else pubmed_only_search())
    rows: list[Mapping[str, Any]] = []
    log = []
    for q in search_queries(question, expansion):
        fn = trial_search if q["kind"].startswith("randomised") else search
        try:
            got = fn(q["query"], per_page=q["per_page"])
            got = got.get("papers", []) if isinstance(got, Mapping) else list(got or [])
        except Exception as exc:  # one failed query is logged; the others still count
            log.append({**q, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "records": 0})
            continue
        before = len(merge_records(rows))
        rows.extend(got)
        log.append({**q, "records": len(got), "new": len(merge_records(rows)) - before})
    diag = getattr(search, "diagnostics", None)
    if diag:
        log.append({"kind": "provider status", "providers": diag})
    return merge_records(rows), log


def pubmed_nct_lookup(search: Callable[..., Any] | None = None) -> Callable[[str], list[dict[str, Any]]]:
    """A lookup for the registry check: PubMed records that carry an NCT number in the [si] field or the text."""
    search = search or pubmed_only_search()
    cache: dict[str, list[dict[str, Any]]] = {}

    def lookup(nct: str) -> list[dict[str, Any]]:
        nct = str(nct or "").upper()
        if not re.fullmatch(r"NCT\d{8}", nct):
            return []
        if nct not in cache:
            rows = search(f"{nct}[si] OR {nct}[tiab]", per_page=20)
            rows = rows.get("papers", []) if isinstance(rows, Mapping) else list(rows or [])
            cache[nct] = [{"pmid": str(r.get("pmid")), "year": r.get("year"),
                           "retracted": bool(r.get("is_retracted"))} for r in rows if r.get("pmid")]
        return cache[nct]
    return lookup


CLINICALTRIALS_API = "https://clinicaltrials.gov/api/v2/studies"
CHEMBL_SEARCH = "https://www.ebi.ac.uk/chembl/api/data/molecule/search.json"


def fetch_registry(expansion: Mapping[str, Any], get: Callable[..., Any] | None = None, page_size: int = 100
                   ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Registered interventional trials from ClinicalTrials.gov API v2 that name an exposure term and a population
    or outcome term. Any status is kept (platform trials report arms while running); the registry check decides
    which trials were due. Returns (studies in API v2 shape, log)."""
    if get is None:
        from .providers import _get as get
    exp_t = [t for t in expansion.get("exposure_terms") or [] if t][:6]
    cond_t = [t for t in (expansion.get("population_terms") or []) + (expansion.get("outcome_terms") or []) if t][:6]
    if not exp_t:
        return [], {"error": "no exposure terms"}
    params = {"query.intr": " OR ".join(exp_t), "pageSize": page_size, "format": "json",
              "filter.advanced": "AREA[StudyType]INTERVENTIONAL"}
    if cond_t:
        params["query.term"] = " OR ".join(cond_t)
    try:
        data = get(CLINICALTRIALS_API, params)
    except Exception as exc:
        return [], {"error": f"{type(exc).__name__}: {str(exc)[:200]}"}
    studies = [x for x in (data.get("studies") or []) if isinstance(x, Mapping)] if isinstance(data, Mapping) else []
    return studies, {"query": params, "studies": len(studies)}


def chembl_synonyms(terms: Sequence[str], get: Callable[..., Any] | None = None, per_term: int = 5
                    ) -> tuple[list[str], list[str]]:
    """Drug names ChEMBL lists for each exposure term (preferred name and synonyms), to widen the search only."""
    if get is None:
        from .providers import _get as get
    out, log = [], []
    for t in list(terms)[:4]:
        if not t or len(t) > 40:
            continue
        try:
            data = get(CHEMBL_SEARCH, {"q": t, "limit": 2})
        except Exception as exc:
            log.append(f"ChEMBL {t!r}: {type(exc).__name__}")
            continue
        for m in (data.get("molecules") or [])[:2] if isinstance(data, Mapping) else []:
            names = [m.get("pref_name")] + [x.get("molecule_synonym") for x in m.get("molecule_synonyms") or []]
            for n in names:
                n = _clean(n, 60)
                if n and n.lower() not in {x.lower() for x in list(terms) + out} and not re.search(r"\d{3,}", n):
                    out.append(n)
                if len(out) >= per_term * len(terms):
                    break
        log.append(f"ChEMBL {t!r}: {len(out)} names so far")
    return out[:15], log


def default_client(**kw: Any) -> Any:
    """NeuroSync runs on a lighter Claude model; ``NEUROSYNC_CLAUDE_MODEL`` selects another."""
    from .claude_code_client import ClaudeCodeClient
    kw.setdefault("model", (os.environ.get("NEUROSYNC_CLAUDE_MODEL") or "").strip() or "haiku")
    return ClaudeCodeClient(**kw)


def summarize(result: Mapping[str, Any]) -> dict[str, Any]:
    """The part a person reads first: verdict, the papers behind it and the appraisal's headline."""
    v = result.get("final_verdict") or {}
    ap = result.get("appraisal") or {}
    cards = ap.get("cards") or []
    return {"verdict": v.get("causal_status"), "direction": v.get("direction"), "strength": v.get("strength"),
            "source": v.get("source"), "certainty": (ap.get("certainty") or {}).get("level"),
            "reasons": [r.get("text") for r in ap.get("reasons") or []][:6],
            "absolute": [{k: a.get(k) for k in ("paper_id", "risk_exposure_pct", "risk_comparator_pct",
                                                 "difference_per_100", "per_year", "number_needed")}
                         for a in ap.get("absolute_effects") or []][:4],
            "risk_of_bias": {pid: b.get("overall") for pid, b in (ap.get("risk_of_bias") or {}).items()},
            "review_check": [{k: r.get(k) for k in ("paper_id", "title", "reading")}
                             for r in (result.get("review_check") or {}).get("reviews") or []],
            "top_papers": list(result.get("final_top") or []),
            "evidence": [{"paper_id": c["paper_id"], "role": c["role"], "snippet": c["snippet"],
                          "url": (c.get("expand") or {}).get("url")} for c in cards[:8]],
            "note": "Automated reading of abstracts within stated rules; not an expert review."}


def with_full_text(pool: Sequence[Mapping[str, Any]], deepened: Mapping[str, Mapping[str, Any]]) -> list[Any]:
    return [deepened.get(str(p.get("pmid") or p.get("id")), p) for p in pool]


def unconfirmed_safeguards(result: Mapping[str, Any], pool: Sequence[Mapping[str, Any]]) -> list[str]:
    """For a causal verdict, the safeguards that no paper behind it states.

    A verdict carried by rated-up observational studies is exempt: trial safeguards do not apply to them, and the
    answer already says it rests on observation with low certainty."""
    verdict = result.get("final_verdict") or {}
    if verdict.get("causal_status") not in ("SUPPORTED", "REFUTED") or verdict.get("source") == "observational_rated_up":
        return []
    deciding = {str(s.get("paper_id")) for s in (result.get("adjudication") or {}).get("statements") or []
                if s.get("status") == "verified" and (s.get("claimed") or {}).get("direction") == verdict.get("direction")}
    return missing_protections([str(p.get("safeguard_text") or p.get("full_text") or p.get("text") or p.get("abstract") or "")
                                for p in pool if str(p.get("pmid") or p.get("id")) in deciding])


def strict_summary(result: Mapping[str, Any], pool: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """:func:`summarize`, with a causal verdict withheld when its papers do not state the safeguards."""
    summary = summarize(result)
    missing = unconfirmed_safeguards(result, pool)
    summary["unconfirmed"] = missing
    if missing:
        summary["unconfirmed_verdict"] = {"verdict": summary["verdict"], "direction": summary["direction"],
                                          "strength": summary["strength"]}
        summary.update(verdict="INSUFFICIENT_EVIDENCE", direction="unclear", strength="none")
        # Every panel that shows a verdict also shows its reasons.
        summary["reasons"] = [f"unconfirmed {summary['unconfirmed_verdict']['verdict']}: safeguards not stated: "
                              + ", ".join(missing)] + list(summary["reasons"])
    return summary


def harm_outcomes(prop: Mapping[str, Any], client: Any) -> list[str]:
    try:
        raw = client.complete_json(HARMS_SYSTEM, {"exposure": prop.get("exposure"), "comparator": prop.get("comparator"),
                                                  "population": prop.get("population")})
    except clp.PendingLLMCall:
        raise
    except Exception:  # no harm outcome named is no harm pass, never a failed answer
        return []
    return [_clean(x, 80) for x in raw.get("harm_outcomes") or [] if isinstance(x, str) and _clean(x)][:2]


def answer_causal_question(question: str, *, proposition: Mapping[str, Any] | None = None, client: Any = None,
                           verify_client: Any = None, verify: bool = True, search: Callable[..., Any] | None = None,
                           trial_search: Callable[..., Any] | None = None, http_get: Callable[..., Any] | None = None,
                           papers: Sequence[Mapping[str, Any]] | None = None,
                           registry: Sequence[Mapping[str, Any]] | None = None, use_registry: bool = True,
                           use_chembl: bool = True, harms: int = 1, matcher: Any = "auto", full_text: Any = "auto",
                           patient: Mapping[str, Any] | None = None, top_k: int = 5,
                           as_of: str | None = None,
                           extra_papers: Sequence[Mapping[str, Any]] | None = None) -> dict[str, Any]:
    """Question in, causal verdict with appraisal (and the main harm beside it) out.

    ``papers`` skips the literature search (caller-supplied pool); ``registry`` skips the ClinicalTrials.gov fetch.
    ``extra_papers`` are judged together with the engine's own search, and the return then carries
    ``candidate_records`` (the papers the engine read).
    ``search``/``trial_search``/``http_get`` are injectable for tests; defaults use the app's provider layer."""
    question = _clean(question, 4000)
    if not question:
        raise ValueError("question is required")
    client = client or default_client()
    if verify and verify_client is None:
        verify_client = default_client()
    if matcher == "auto":
        try:
            from .causal_semantic_match import best_available_matcher
            matcher = best_available_matcher()
            matcher = matcher if getattr(matcher, "available", False) else None
        except Exception:
            matcher = None
    if proposition:
        prop = dict(proposition)
    else:
        extraction = extract_proposition(question, client)
        if extraction.status == "not_causal":
            return {"schema_version": SCHEMA_VERSION, "question": question,
                    "proposition": extraction.proposition,
                    "provenance": extraction.provenance,
                    "search_log": [], "pool_size": 0,
                    "error": "the question does not appear to be causal",
                    "summary": {"verdict": "NOT_CAUSAL",
                                "reasons": ["the question is not a causal research question"]}}
        if extraction.status == "clarification_needed":
            return {"schema_version": SCHEMA_VERSION, "question": question,
                    "proposition": extraction.proposition,
                    "provenance": extraction.provenance,
                    "search_log": [], "pool_size": 0,
                    "clarification_needed": True,
                    "clarification_question": extraction.clarification_question,
                    "summary": {"verdict": "CLARIFICATION_NEEDED",
                                "reasons": [extraction.clarification_question]}}
        prop = extraction.proposition
    expansion = dict(clp.expand_question(question, prop, client))
    log: dict[str, Any] = {}
    if use_chembl and papers is None:
        extra, clog = chembl_synonyms(expansion.get("exposure_terms") or [], http_get)
        expansion["exposure_terms"] = list(expansion.get("exposure_terms") or []) + extra
        log["chembl"] = clog
    if papers is None:
        pool, search_log = build_pool(question, expansion, search, trial_search)
    else:
        pool, search_log = merge_records(papers), [{"kind": "caller-supplied", "records": len(papers)}]
    if extra_papers:
        # Engine records first: they carry PMIDs and publication types the app's records may lack.
        pool = merge_records(list(pool) + list(extra_papers))
        search_log = list(search_log) + [{"kind": "workspace search", "records": len(extra_papers)}]
    if registry is None and use_registry:
        registry, log["registry"] = fetch_registry(expansion, http_get)
    if not pool:
        return {"schema_version": SCHEMA_VERSION, "question": question, "proposition": prop,
                "search_log": search_log, "error": "no papers found for this question",
                "summary": {"verdict": "INSUFFICIENT_EVIDENCE", "reasons": ["no papers found"]}}
    lookup = pubmed_nct_lookup(trial_search) if registry else None
    # Full text is read for the top papers only, after they are chosen. "auto" leaves it off when a test or caller
    # supplies its own search.
    read = (deep_reading.open_access_text if search is None else None) if full_text == "auto" else full_text
    deepened: dict[str, dict[str, Any]] = {}

    def deepener(outcome_terms: Sequence[str]) -> Any:
        if read is None:
            return None
        terms = [*(expansion.get("exposure_terms") or []), *outcome_terms]

        def one(paper: Mapping[str, Any]) -> Any:
            key = str(paper.get("pmid") or paper.get("id"))
            fuller = deep_reading.deepen(paper, terms, read)
            if fuller:
                deepened[key] = fuller
            return fuller
        return one

    result = clp.run(pool, question, prop, client, top_k=top_k, expansion=expansion, guards=True,
                     deepen=deepener(list(expansion.get("outcome_terms") or [prop.get("outcome", "")])),
                     verify_client=verify_client if verify else None, registry=registry or None, patient=patient,
                     as_of=as_of, nct_lookup=lookup, matcher=matcher)
    harm_results = []
    for h in (harm_outcomes(prop, client) if harms else [])[:harms]:
        hprop = {**prop, "outcome": h, "direction": "increase"}
        hq = f"Does {prop.get('exposure')} compared with {prop.get('comparator') or 'control'} increase {h}" + \
             (f" in {prop['population']}" if prop.get("population") else "") + "?"
        try:
            hres = clp.run(pool, hq, hprop, client, top_k=top_k, guards=True,
                           verify_client=verify_client if verify else None, matcher=matcher, deepen=deepener([h]))
            harm_results.append({"outcome": h, "question": hq, "summary": strict_summary(hres, with_full_text(pool, deepened)), "result": hres})
        except clp.PendingLLMCall:
            raise
        except Exception as exc:  # a failed harm pass never hides the benefit verdict
            harm_results.append({"outcome": h, "question": hq, "error": f"{type(exc).__name__}: {str(exc)[:200]}"})
    summary = strict_summary(result, with_full_text(pool, deepened))
    top = [str(i) for i in result.get("final_top") or []]
    summary["read_in_full"] = {"full_text": sum(i in deepened for i in top), "top_papers": len(top)}
    summary["harms"] = [{"outcome": h["outcome"], **{k: (h.get("summary") or {}).get(k) for k in
                                                     ("verdict", "direction", "certainty", "absolute")},
                         **({"error": h["error"]} if h.get("error") else {})} for h in harm_results]
    out = {"schema_version": SCHEMA_VERSION, "question": question, "proposition": prop, "search_log": search_log,
            "source_log": log, "pool_size": len(pool), "providers": sorted({p for r in pool for p in r.get("providers") or []}),
            "summary": summary, "result": result, "harms": harm_results}
    if extra_papers is not None:
        read = set(result.get("candidates") or [])
        out["candidate_records"] = [r for r in pool if str(r.get("pmid")) in read]
    return out
