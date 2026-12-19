"""One entry point for the causal engine, used by the app, the REST API and the MCP server.

Before this module the tested pipeline (``causal_llm_pipeline``: wide search terms, LLM rerank and adjudication
inside Formidable's rules, guardrails, appraisal) ran only from the benchmark scripts, and the app, API and MCP
server used the older ``causal_ingestion`` extractor. ``answer_causal_question`` does the whole job for a question:

1. turn the question into a proposition (population, exposure, comparator, outcome, direction), unless one is given;
2. widen the search terms (``causal_llm_pipeline.expand_question``);
3. build the candidate pool from PubMed: each widened query, plus one query limited to randomised trials that
   names the exposure and outcome terms, joined and deduplicated (``build_pool``);
4. run the pipeline with the guardrails on and, by default, the separate verifier call (G16);
5. give the appraisal a PubMed lookup by NCT number, so the registry check can find trials the pool missed.

The LLM is any ``complete_json`` client; the default is Claude through Claude Code (``ClaudeCodeClient``). Network
calls happen only through the ``search`` function passed in (default ``providers.search_pubmed``), so tests can
run offline. Nothing here changes a verdict: the floor and the guardrails in the pipeline decide.
"""
from __future__ import annotations

import re
from typing import Any, Callable, Mapping, Sequence

from . import causal_llm_pipeline as clp

SCHEMA_VERSION = "causal-engine-service-v1"
DIRECTIONS = ("decrease", "increase")

PROPOSITION_SYSTEM = (
    "You restate a causal research question as a proposition for a literature check. Return JSON: "
    "{\"population\": str, \"exposure\": str, \"comparator\": str, \"outcome\": str, \"direction\": "
    "\"decrease\" or \"increase\"}. Use the question's own words; the comparator is placebo, usual care or "
    "no treatment when the question names none; direction is what the question asks the exposure does to the "
    "outcome. Add nothing the question does not say.")


def _clean(v: Any, limit: int = 200) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def proposition_from_question(question: str, client: Any) -> dict[str, Any]:
    """The question as a proposition. The LLM's answer is checked: every field must be text and direction one of
    decrease/increase; anything else fails closed with an error, never a guessed proposition."""
    raw = client.complete_json(PROPOSITION_SYSTEM, {"question": question})
    prop = {k: _clean(raw.get(k)) for k in ("population", "exposure", "comparator", "outcome")}
    prop["direction"] = str(raw.get("direction") or "").strip().lower()
    missing = [k for k in ("exposure", "outcome") if not prop[k]]
    if missing or prop["direction"] not in DIRECTIONS:
        raise ValueError(f"could not read the question as a causal proposition (missing: "
                         f"{', '.join(missing) or 'direction'}); give exposure, outcome and direction")
    return prop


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


def build_pool(question: str, expansion: Mapping[str, Any], search: Callable[..., Any] | None = None
               ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Run every query, join the records by PMID (first seen kept), return (pool, log)."""
    if search is None:
        from .providers import search_pubmed as search
    pool: dict[str, dict[str, Any]] = {}
    log = []
    for q in search_queries(question, expansion):
        try:
            got = search(q["query"], per_page=q["per_page"])
            rows = got.get("papers", []) if isinstance(got, Mapping) else list(got or [])
        except Exception as exc:  # one failed query is logged; the others still count
            log.append({**q, "error": f"{type(exc).__name__}: {str(exc)[:200]}", "records": 0})
            continue
        new = 0
        for r in rows:
            rec = normalize_record(r)
            if rec["pmid"] and rec["pmid"] not in pool:
                pool[rec["pmid"]] = rec
                new += 1
        log.append({**q, "records": len(rows), "new": new})
    return list(pool.values()), log


def pubmed_nct_lookup(search: Callable[..., Any] | None = None) -> Callable[[str], list[dict[str, Any]]]:
    """A lookup for the registry check: PubMed records that carry an NCT number in the [si] field or the text."""
    if search is None:
        from .providers import search_pubmed as search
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


def default_client(**kw: Any) -> Any:
    from .claude_code_client import ClaudeCodeClient
    return ClaudeCodeClient(**kw)


def summarize(result: Mapping[str, Any]) -> dict[str, Any]:
    """The part a person reads first: verdict, the papers behind it and the appraisal's headline."""
    v = result.get("final_verdict") or {}
    ap = result.get("appraisal") or {}
    cards = ap.get("cards") or []
    return {"verdict": v.get("causal_status"), "direction": v.get("direction"), "strength": v.get("strength"),
            "source": v.get("source"), "certainty": (ap.get("certainty") or {}).get("level"),
            "reasons": [r.get("text") for r in ap.get("reasons") or []][:6],
            "top_papers": list(result.get("final_top") or []),
            "evidence": [{"paper_id": c["paper_id"], "role": c["role"], "snippet": c["snippet"],
                          "url": (c.get("expand") or {}).get("url")} for c in cards[:8]],
            "note": "Automated reading of abstracts within stated rules; not an expert review."}


def answer_causal_question(question: str, *, proposition: Mapping[str, Any] | None = None, client: Any = None,
                           verify_client: Any = None, verify: bool = True, search: Callable[..., Any] | None = None,
                           papers: Sequence[Mapping[str, Any]] | None = None,
                           registry: Sequence[Mapping[str, Any]] | None = None,
                           patient: Mapping[str, Any] | None = None, top_k: int = 5,
                           as_of: str | None = None) -> dict[str, Any]:
    """Question in, causal verdict with appraisal out. ``papers`` skips the search (caller-supplied pool)."""
    question = _clean(question, 4000)
    if not question:
        raise ValueError("question is required")
    client = client or default_client()
    if verify and verify_client is None:
        verify_client = default_client()
    prop = dict(proposition) if proposition else proposition_from_question(question, client)
    expansion = clp.expand_question(question, prop, client)
    if papers is None:
        pool, search_log = build_pool(question, expansion, search)
    else:
        pool, search_log = [normalize_record(p) for p in papers], [{"kind": "caller-supplied", "records": len(papers)}]
    if not pool:
        return {"schema_version": SCHEMA_VERSION, "question": question, "proposition": prop,
                "search_log": search_log, "error": "no papers found for this question",
                "summary": {"verdict": "INSUFFICIENT_EVIDENCE", "reasons": ["no papers found"]}}
    lookup = pubmed_nct_lookup(search) if registry else None
    result = clp.run(pool, question, prop, client, top_k=top_k, expansion=expansion, guards=True,
                     verify_client=verify_client if verify else None, registry=registry, patient=patient,
                     as_of=as_of, nct_lookup=lookup)
    return {"schema_version": SCHEMA_VERSION, "question": question, "proposition": prop, "search_log": search_log,
            "pool_size": len(pool), "summary": summarize(result), "result": result}
