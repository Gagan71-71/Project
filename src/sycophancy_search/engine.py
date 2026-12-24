import csv, json, math, os, re, time
from pathlib import Path
from . import model_diagnostics as _md
from .providers import search_all, _get
from .ranker import score_papers, _load_semantic_model, _load_cross_encoder_model
from .causal_ingestion import adjudicate_causal_propositions, extract_causal_propositions
from .causal_graph import merge_causal_graphs
from .causal_structure import analyze_causal_structure
from .systematic_review import _dedup_doi
from .text import content_words, normalize, tokenize, CORE_TERMS, AI_TERMS
from .link_validation import verify_live_candidate, norm_title
from .research_dimensions import build_dimension_query_plan, dimension_coverage

def identity(p):
    # DOI identity must keep its punctuation: normalize() is a text tokenizer
    # that turned "/" and "." into spaces, so 10.1234/5678 and 10.12345/678
    # collided and one paper was silently merged away (DEFECT-1). Use the same
    # canonical DOI as the systematic-review dedup so both count records alike.
    doi = _dedup_doi(p.get("doi", ""))
    if doi: return "doi:" + doi
    for key in ("openalex_id", "semantic_scholar_id"):
        if p.get(key): return key + ":" + str(p[key])
    return "title:" + re.sub(r"[^a-z0-9]", "", normalize(p.get("title", "")))

def merge_records(records):
    merged = {}
    for p in records:
        if not p.get("title"): continue
        k = identity(p)
        if k not in merged:
            merged[k] = dict(p); merged[k]["sources"] = [p.get("source", "unknown")]
        else:
            old = merged[k]
            for field in ("abstract","doi","url","year","authors","openalex_id","semantic_scholar_id","venue","publication_type"):
                if not old.get(field) and p.get(field): old[field] = p[field]
            old["keywords"] = list(dict.fromkeys((old.get("keywords") or []) + (p.get("keywords") or [])))
            old["sources"] = list(dict.fromkeys(old["sources"] + [p.get("source", "unknown")]))
            for provenance_key in ("discovery_dimensions", "discovery_queries", "discovery_query_types"):
                old[provenance_key] = list(dict.fromkeys((old.get(provenance_key) or []) + (p.get(provenance_key) or [])))
            old["cited_by_count"] = max(int(old.get("cited_by_count") or 0), int(p.get("cited_by_count") or 0))
    # Collapse same-title publication/preprint versions, even when DOI differs.
    compact=[]
    for item in merged.values():
        title_key=norm_title(item.get("title",""))
        year=int(item.get("year") or 0)
        match=None
        for prior in compact:
            prior_key=norm_title(prior.get("title",""))
            prior_year=int(prior.get("year") or 0)
            if title_key and title_key==prior_key and (not year or not prior_year or abs(year-prior_year)<=1):
                match=prior; break
        if match is None:
            compact.append(item)
        else:
            match["sources"]=list(dict.fromkeys(match.get("sources",[])+item.get("sources",[])))
            for provenance_key in ("discovery_dimensions", "discovery_queries", "discovery_query_types"):
                match[provenance_key] = list(dict.fromkeys((match.get(provenance_key) or []) + (item.get(provenance_key) or [])))
            match["alternate_dois"]=list(dict.fromkeys(match.get("alternate_dois",[])+[x for x in [match.get("doi"),item.get("doi")] if x]))
            for field in ("abstract","url","venue","authors"):
                if not match.get(field) and item.get(field): match[field]=item[field]
            match["cited_by_count"]=max(int(match.get("cited_by_count") or 0),int(item.get("cited_by_count") or 0))
    return compact

def rank_merged_records(records, query, *, top_k, rescore=False, use_embeddings=False, use_reranker=False):
    """Order records merged after ``run_search`` the way ``run_search`` orders its own.

    ``rescore`` is for a list that mixes in records from other sources: their scores are on a different scale, so
    the whole list is scored again together. Returns ``(all records in order, diversified top ``top_k``)``.
    """
    from .universal_intelligence import add_universal_signals, diversify_rank
    ranked = list(records)
    if rescore and ranked:
        semantic = _semantic_scores_with_diagnostic(query, ranked)[0] if use_embeddings else None
        cross = None
        if use_reranker:
            first = score_papers(ranked, query, semantic_scores=semantic)
            shortlist = sorted(range(len(first)), key=lambda i: (first[i].get("rank_tier", 3), -first[i]["relevance_score"]))
            cross = _cross_encoder_scores_with_diagnostic(query, first, shortlist[:max(100, min(200, top_k))])[0]
        scored = score_papers(ranked, query, semantic_scores=semantic, rerank_scores=cross)
        from .licensing.paper_licensing import summarize_paper_licence
        for original, paper in zip(ranked, scored):
            # What a source said about access is kept; the scorer only knows whether text is present.
            for field in ("access_level", "access_status"):
                if original.get(field):
                    paper[field] = original[field]
            paper["licence_summary"] = original.get("licence_summary") or summarize_paper_licence(paper)
        ranked = scored
    ranked.sort(key=lambda x: (x.get("rank_tier", 3), -float(x.get("relevance_score") or 0),
                               -int(x.get("cited_by_count") or 0)))
    ranked = add_universal_signals(ranked)
    # diversify_rank returns copies; list the same objects as ``ranked`` so later steps can match them.
    top = []
    for row in diversify_rank([{**paper, "_position": i} for i, paper in enumerate(ranked)], top_k=top_k):
        paper = ranked[row.pop("_position")]
        paper.update(row)
        top.append(paper)
    return ranked, top

def build_expansion_terms(papers, max_terms=18):
    from collections import Counter
    counts = Counter()
    for p in papers:
        if p.get("relevance_band") not in ("direct", "adjacent"): continue
        for term in content_words(p.get("title","") + " " + p.get("abstract",""), 40):
            if term not in CORE_TERMS and term not in AI_TERMS and len(term) >= 4:
                counts[term] += 1
    return [w for w,n in counts.most_common(max_terms) if n >= 1]

def plan_queries(seed_query, papers, max_branches=4):
    """Deterministic multi-branch query planning from distinct high-signal concepts."""
    terms = build_expansion_terms(sorted(papers, key=lambda p:p.get("relevance_score",0), reverse=True)[:30], 24)
    if "sycoph" in str(seed_query or "").lower():
        anchors = ["sycophancy", "language model"]
    else:
        # Other topics stay anchored to the user's own question.
        anchors = list(dict.fromkeys(tokenize(seed_query)))[:6]
        terms = [term for term in terms if term not in anchors]
    branches = []
    # Separate concept combinations to avoid one over-broad all-terms query.
    for start in range(0, min(len(terms), max_branches * 2), 2):
        pair = terms[start:start+2]
        if pair:
            q = " ".join(anchors + pair)
            if q.lower() != seed_query.lower(): branches.append(q)
    return list(dict.fromkeys(branches))[:max_branches]

def openalex_citation_expand(openalex_ids, per_paper=20, forward=True):
    """Fetch backward references and forward citing works through OpenAlex filters."""
    works, seen = [], set()
    for oid in openalex_ids[:12]:
        short = oid.rsplit("/",1)[-1]
        try:
            meta = _get(f"https://api.openalex.org/works/{short}")
            refs = (meta.get("referenced_works") or [])[:per_paper]
            for ref in refs:
                if ref in seen: continue
                seen.add(ref)
                try:
                    ref_short=ref.rsplit("/",1)[-1]
                    x = _get("https://api.openalex.org/works/"+ref_short)
                    works.append(_openalex_record(x, "OpenAlex backward citation"))
                except Exception: pass
            if forward:
                try:
                    data = _get("https://api.openalex.org/works", params={
                        "filter": f"cites:{short}", "per-page": min(per_paper, 50),
                        "select": "id,doi,title,publication_year,abstract_inverted_index,authorships,keywords,cited_by_count,primary_location"
                    })
                    for x in data.get("results", []):
                        if x.get("id") not in seen:
                            seen.add(x.get("id")); works.append(_openalex_record(x, "OpenAlex forward citation"))
                except Exception: pass
        except Exception: pass
    return works

def _openalex_record(x, source):
    from .providers import _abstract_from_inverted
    return {"title":x.get("title") or "", "doi":(x.get("doi") or "").replace("https://doi.org/",""),
            "abstract":_abstract_from_inverted(x.get("abstract_inverted_index")),
            "year":x.get("publication_year"), "authors":"; ".join(a.get("author",{}).get("display_name","") for a in x.get("authorships",[])[:8]),
            "source":source, "url":(x.get("primary_location") or {}).get("landing_page_url") or x.get("doi") or "",
            "openalex_id":x.get("id"), "cited_by_count":x.get("cited_by_count",0),
            "referenced_works":x.get("referenced_works", []),
            "keywords":[k.get("display_name","") for k in x.get("keywords",[])]}

def _candidate_search_text(paper):
    """Include validated causal propositions alongside bibliographic text."""
    propositions = paper.get("causal_propositions") or []
    proposition_text = " ".join(
        str(item.get("normalized_text") or item.get("proposition") or "")
        for item in propositions if isinstance(item, dict)
    )
    return (str(paper.get("title") or "") + " " + str(paper.get("abstract") or "") +
            " " + proposition_text)


DEFAULT_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_RERANKER_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


def _model_failure(component, model_name, exc=None, stage="load", error_type=None, message=None):
    diag = _md.failure_diagnostic(component, model_name, exc, stage=stage,
                                  error_type=error_type, message=message)
    _md.warn_once(diag)
    return diag


def _semantic_scores_with_diagnostic(query, papers):
    """Semantic scores plus a structured status: loaded, disabled, not_run or failed.

    A failure never raises (a user search must still return results) but it is
    recorded and returned instead of silently masquerading as a zero signal.
    Scores are all-or-nothing: a partial/garbled model output yields all zeros
    and a ``failed`` diagnostic rather than a half-scored candidate set.
    """
    papers = list(papers or [])
    model_name = os.getenv("EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
    zeros = [0.0] * len(papers)
    if _md.env_flag("DISABLE_EMBEDDINGS"):
        return zeros, _md.status_diagnostic(_md.SEMANTIC, model_name, _md.DISABLED, "DISABLE_EMBEDDINGS")
    if not papers:
        return [], _md.status_diagnostic(_md.SEMANTIC, model_name, _md.NOT_RUN, "no candidates")
    try:
        # Process-lifetime cache keyed by model name: switching EMBEDDING_MODEL
        # loads a new model; load failures are not cached and are retried.
        model = _load_semantic_model(model_name)
    except Exception as exc:  # incl. ImportError, OSError, MemoryError, RuntimeError
        return zeros, _model_failure(_md.SEMANTIC, model_name, exc, stage="load")
    try:
        import numpy as np
        texts = [_candidate_search_text(p) for p in papers]
        qv = np.asarray(model.encode([query], normalize_embeddings=True), dtype=float)[0]
        dv = np.asarray(model.encode(texts, normalize_embeddings=True), dtype=float)
        if dv.ndim != 2 or dv.shape[0] != len(papers):
            return zeros, _model_failure(_md.SEMANTIC, model_name, stage="inference",
                error_type="EmbeddingShapeMismatch",
                message=f"expected {len(papers)} document vectors, got {dv.shape[0] if dv.ndim else 0}")
        raw = [float(np.dot(qv, v)) for v in dv]
        if not all(math.isfinite(x) for x in raw):
            return zeros, _model_failure(_md.SEMANTIC, model_name, stage="inference",
                error_type="NonFiniteScores", message="model returned NaN or infinite similarity")
        return [max(0.0, x) for x in raw], _md.status_diagnostic(_md.SEMANTIC, model_name, _md.LOADED)
    except Exception as exc:
        return zeros, _model_failure(_md.SEMANTIC, model_name, exc, stage="inference")


def _semantic_scores(query, papers):
    """Optional local sentence-transformers semantic retrieval; graceful fallback.

    Backward-compatible list-only API; use _semantic_scores_with_diagnostic to
    learn whether the signal was actually available.
    """
    return _semantic_scores_with_diagnostic(query, papers)[0]


def _cross_encoder_scores_with_diagnostic(query, papers, top_indices=None):
    """Cross-encoder shortlist scores plus a structured status (see semantic variant)."""
    papers = list(papers or [])
    model_name = os.getenv("RERANKER_MODEL", DEFAULT_RERANKER_MODEL)
    scores = [0.0] * len(papers)
    if _md.env_flag("DISABLE_RERANKER"):
        return scores, _md.status_diagnostic(_md.RERANKER, model_name, _md.DISABLED, "DISABLE_RERANKER")
    indices = list(top_indices) if top_indices is not None else list(range(min(30, len(papers))))
    if not papers or not indices:
        return scores, _md.status_diagnostic(_md.RERANKER, model_name, _md.NOT_RUN, "no candidates")
    try:
        model = _load_cross_encoder_model(model_name)
    except Exception as exc:
        return scores, _model_failure(_md.RERANKER, model_name, exc, stage="load")
    try:
        pairs = [(query, _candidate_search_text(papers[i])) for i in indices]
        vals = [float(v) for v in list(model.predict(pairs))]
        if len(vals) != len(pairs):
            return [0.0] * len(papers), _model_failure(_md.RERANKER, model_name, stage="inference",
                error_type="RerankerShapeMismatch",
                message=f"expected {len(pairs)} scores, got {len(vals)}")
        if not all(math.isfinite(v) for v in vals):
            return [0.0] * len(papers), _model_failure(_md.RERANKER, model_name, stage="inference",
                error_type="NonFiniteScores", message="model returned NaN or infinite logits")
        for i, v in zip(indices, vals):
            # Stable logistic normalization into [0,1].
            scores[i] = 1/(1+math.exp(-max(-20,min(20,v))))
        return scores, _md.status_diagnostic(_md.RERANKER, model_name, _md.LOADED)
    except Exception as exc:
        return [0.0] * len(papers), _model_failure(_md.RERANKER, model_name, exc, stage="inference")


def _cross_encoder_scores(query, papers, top_indices=None):
    """Optional local cross-encoder scores for a shortlist; 0 for non-shortlisted docs."""
    return _cross_encoder_scores_with_diagnostic(query, papers, top_indices)[0]


def _model_ranking_status(diagnostics, use_embeddings, use_reranker):
    semantic = _md.summarize_component(_md.SEMANTIC, diagnostics, use_embeddings)
    reranker = _md.summarize_component(_md.RERANKER, diagnostics, use_reranker)
    if not use_embeddings: semantic["reason"] = "use_embeddings=False"
    if not use_reranker: reranker["reason"] = "use_reranker=False"
    warnings = []
    if semantic["status"] == _md.FAILED:
        warnings.append("Semantic ranking unavailable: the embedding model failed; results use lexical/rule signals only.")
    if reranker["status"] == _md.FAILED:
        warnings.append("Reranking unavailable: the cross-encoder model failed; results are not reranked.")
    return {"semantic": semantic, "reranker": reranker, "warnings": warnings,
            "degraded": bool(warnings)}

def run_search(query="Sycophancy in AI", iterations=8, per_provider=50, use_citations=True,
               providers=None, output_dir=None, max_queries_per_iteration=4,
               use_embeddings=True, use_reranker=True, use_llm_verifier=True, verify_records=True,
               exact_query_only=False, use_research_dimensions=True, top_k=100,
               causal_extraction_client=None, causal_extraction_limit=0,
               causal_question="", causal_skip_ids=None, causal_relationships=None, causal_stop_reason=None,
               extra_queries=()):
    all_records, ledger, errors, seen_queries = [], [], [], set()
    from .causal_context import ContextTelemetry
    causal_telemetry = ContextTelemetry()
    causal_selection = []  # one row per candidate considered: decision and exact reasons
    # A run already stopped (usage limit, sign-in) still assesses eligibility, with no model calls.
    causal_stop_reason = causal_stop_reason or None
    causal_skip_ids = causal_skip_ids if causal_skip_ids is not None else set()
    causal_extraction_processed = 0
    causal_gatekeeper_processed = 0
    causal_gatekeeper_failed = 0
    causal_extraction_requested = causal_extraction_client is not None and int(causal_extraction_limit or 0) > 0
    causal_extraction_remaining = max(0, int(causal_extraction_limit or 0))
    verification_audit=[]; provider_diagnostics=[]; retrieval_diagnostics=[]; merged_unique_total=0
    model_call_diagnostics=[]
    frontier = [query]; expansion_history=[]; iteration_counts=[]
    # Caller-supplied searches (the causal terms) run beside the question in the first round.
    frontier += [{"query": q, "dimension": "causal_terms", "query_type": "causal_terms"}
                 for q in list(extra_queries)[:max(0, max_queries_per_iteration - 1)]]
    dimension_plan = build_dimension_query_plan(query) if use_research_dimensions and not exact_query_only else []
    dimension_cursor = 0
    for iteration in range(1, iterations+1):
        current = [(q.get("query") if isinstance(q, dict) else q) for q in frontier
                   if (q.get("query") if isinstance(q, dict) else q) not in seen_queries][:max_queries_per_iteration]
        if not current: break
        candidates=[]
        current_details = []
        for q in current:
            detail = next((x for x in frontier if (x.get("query") if isinstance(x, dict) else x) == q), None)
            if isinstance(detail, dict):
                query_dimension = detail.get("dimension", "unclassified")
                query_type = detail.get("query_type", "expansion")
            else:
                query_dimension = "baseline" if iteration == 1 and q == query else "lexical_expansion"
                query_type = "exact" if query_dimension == "baseline" else "expansion"
            current_details.append({"query": q, "dimension": query_dimension, "query_type": query_type})
            seen_queries.add(q)
            response = search_all(q, per_provider=per_provider, providers=providers, return_diagnostics=True)
            if len(response) == 3:
                found, errs, provider_stats = response
            else:  # Backward-compatible with patched/custom search_all implementations.
                found, errs = response; provider_stats = []
            for candidate in found:
                candidate = candidate
                candidate.setdefault("discovery_dimensions", []).append(query_dimension)
                candidate.setdefault("discovery_queries", []).append(q)
                candidate.setdefault("discovery_query_types", []).append(query_type)
                candidates.append(candidate)
            errors.extend(errs); provider_diagnostics.extend(provider_stats)
            retrieval_diagnostics.append({"iteration": iteration, "query": q,
                "dimension": query_dimension, "query_type": query_type,
                "provider_records_before_merge": len(found), "provider_errors": len(errs),
                "merged_unique_records": 0, "verification_passed": 0})
        if use_citations and iteration > 1:
            ids=[p.get("openalex_id") for p in all_records if p.get("relevance_band") in ("direct","adjacent") and p.get("openalex_id")]
            citation_candidates = openalex_citation_expand(ids[:8], per_paper=12, forward=True)
            for candidate in citation_candidates:
                candidate.setdefault("discovery_dimensions", []).append("citation_graph")
                candidate.setdefault("discovery_queries", []).append("OpenAlex backward/forward citation expansion")
                candidate.setdefault("discovery_query_types", []).append("citation")
            candidates.extend(citation_candidates)
        existing={identity(p) for p in all_records}
        new=[p for p in merge_records(candidates) if identity(p) not in existing]
        merged_unique_total += len(new)
        merged_count_this_iteration = len(new)
        verification_passed_this_iteration = len(new)
        if verify_records and new:
            verified=[]
            for candidate in new:
                attempt=dict(candidate)
                accepted=verify_live_candidate(attempt)
                verification_audit.append({"title":candidate.get("title"),"doi":candidate.get("doi"),
                    "status":attempt.get("verification_status","unknown"),
                    "url":attempt.get("url",""),
                    "reason":((attempt.get("paper_check") or {}).get("dropped_reason") or "")})
                if accepted is not None: verified.append(accepted)
            new=verified
            verification_passed_this_iteration = len(new)
            rejected=[x for x in verification_audit if str(x.get("status","")).startswith("rejected")]
            if rejected:
                errors.append(f"Live verification rejected {len(rejected)} record(s) that could not be verified by any identifier.")
        if retrieval_diagnostics:
            retrieval_diagnostics[-1]["merged_unique_records"] = merged_count_this_iteration
            retrieval_diagnostics[-1]["verification_passed"] = verification_passed_this_iteration
        if not new:
            iteration_counts.append(0)
            # An empty/failed baseline branch must not suppress the remaining
            # independent research dimensions. Continue within the fixed budget.
            if exact_query_only:
                break
            elif dimension_cursor < len(dimension_plan):
                batch = dimension_plan[dimension_cursor:dimension_cursor + max_queries_per_iteration]
                dimension_cursor += len(batch)
                frontier = batch
            else:
                frontier = [{"query": q, "dimension": "lexical_expansion", "query_type": "expansion"}
                            for q in plan_queries(query, all_records, max_branches=max_queries_per_iteration)]
            expansion_history.append([x.get("query") if isinstance(x, dict) else x for x in frontier])
            if not frontier:
                break
            continue
        # Optional query-time causal extraction is bounded across the entire search run.
        # Abstract-only evidence is labelled explicitly; missing methods/limitations remain unknown.
        if causal_extraction_requested and (causal_extraction_remaining > 0 or causal_stop_reason):
            causal_extraction_remaining, causal_extraction_processed, causal_gatekeeper_processed, \
                causal_gatekeeper_failed, causal_stop_reason = _run_causal_extraction(
                    new, query, causal_extraction_client, causal_extraction_remaining, causal_telemetry,
                    causal_selection, errors, causal_skip_ids, causal_question, causal_relationships,
                    (causal_extraction_processed, causal_gatekeeper_processed, causal_gatekeeper_failed),
                    causal_stop_reason)
        if use_embeddings:
            semantic, diag = _semantic_scores_with_diagnostic(query, new)
            model_call_diagnostics.append(diag)
        else:
            semantic = [0.0]*len(new)
        # First-pass ranking; cross-encoder focuses on the top 30 candidates.
        scored=score_papers(new, query, semantic_scores=semantic)
        top_idx=sorted(range(len(scored)), key=lambda i:scored[i]["relevance_score"], reverse=True)[:30]
        if use_reranker:
            cross, diag = _cross_encoder_scores_with_diagnostic(query, scored, top_idx)
            model_call_diagnostics.append(diag)
        else:
            cross = [0.0]*len(scored)
        scored=score_papers(new, query, semantic_scores=semantic, rerank_scores=cross)
        for p in scored:
            p["iteration"]=iteration; p["query_used"]=" | ".join(current)
            ledger.append({"iteration":iteration,"query":p["query_used"],"title":p.get("title"),
                "doi":p.get("doi"),"source":";".join(p.get("sources",[])),"score":p["relevance_score"],
                "band":p["relevance_band"],"decision":"retain" if p["relevance_band"] in ("direct","adjacent") else "screen_out",
                "explanation":p["explanation"]})
        all_records.extend(scored); iteration_counts.append(len(scored))
        if exact_query_only:
            frontier = []
        elif dimension_cursor < len(dimension_plan):
            batch = dimension_plan[dimension_cursor:dimension_cursor + max_queries_per_iteration]
            dimension_cursor += len(batch)
            frontier = batch
        else:
            frontier = [{"query": q, "dimension": "lexical_expansion", "query_type": "expansion"}
                        for q in plan_queries(query, all_records, max_branches=max_queries_per_iteration)]
        expansion_history.append([x.get("query") if isinstance(x, dict) else x for x in frontier])
        if not frontier: break
        time.sleep(0.15)
    # Final corpus-wide rank to keep BM25 IDF and document length normalization consistent.
    if use_embeddings and all_records:
        semantic, diag = _semantic_scores_with_diagnostic(query, all_records)
        model_call_diagnostics.append(diag)
    else:
        semantic = [0.0]*len(all_records)
    initial=score_papers(all_records, query, semantic_scores=semantic)
    top_idx=sorted(range(len(initial)),key=lambda i:(initial[i].get("rank_tier", 3), -initial[i]["relevance_score"]))[:max(100, min(200, top_k))]
    if use_reranker and initial:
        cross, diag = _cross_encoder_scores_with_diagnostic(query, initial, top_idx)
        model_call_diagnostics.append(diag)
    else:
        cross = [0.0]*len(initial)
    model_ranking = _model_ranking_status(model_call_diagnostics, use_embeddings, use_reranker)
    deduped=score_papers(all_records,query,semantic_scores=semantic,rerank_scores=cross)
    verifier_status={"enabled":False,"reason":"disabled by configuration"}
    if use_llm_verifier and deduped:
        from .verifier import verify_relevance
        deduped, verifier_status=verify_relevance(deduped,query,limit=min(50, max(20, top_k // 2)))
    from .licensing.paper_licensing import summarize_paper_licence
    for paper in deduped:
        paper["licence_summary"] = summarize_paper_licence(paper)
    # Relevance tier is the primary sort key. Citations only break ties within
    # a tier; discovery dimension/query count never changes relevance score.
    deduped.sort(key=lambda x:(x.get("rank_tier", 3), -x["relevance_score"],
                               -int(x.get("cited_by_count") or 0)))
    from .universal_intelligence import add_universal_signals, diversify_rank
    deduped = add_universal_signals(deduped)
    top_results = diversify_rank(deduped, top_k=top_k)
    core_results = [p for p in top_results if p.get("relevance_band") == "direct"]
    supporting_results = [p for p in top_results if p.get("relevance_band") == "adjacent"]
    screened_out_results = [p for p in top_results if p.get("relevance_band") == "irrelevant"]
    # Add post-merge / verification totals without conflating source hits with unique papers.
    merged_total = sum(x.get("provider_records_before_merge", 0) for x in retrieval_diagnostics)
    unique_total = merged_unique_total
    provider_summary=[]
    for name in (providers or ["OpenAlex", "Crossref", "Semantic Scholar", "arXiv", "Europe PMC", "PubMed"]):
        rows=[x for x in provider_diagnostics if x.get("provider")==name]
        provider_summary.append({"provider":name,"calls":len(rows),
            "records_returned":sum(x.get("records_returned",0) for x in rows),
            "statuses":[x.get("status") for x in rows],
            "http_statuses":[v for x in rows for v in x.get("http_statuses",[])],
            "cache_hits":sum(x.get("cache_hits",0) for x in rows),
            "elapsed_ms":sum(x.get("elapsed_ms",0) for x in rows),
            "errors":[x.get("error") for x in rows if x.get("error")]})
    paper_graphs = [p.get("causal_graph") for p in deduped if isinstance(p.get("causal_graph"), dict)]
    merged_causal_graph = merge_causal_graphs(paper_graphs) if paper_graphs else None
    # Cross-paper feedback loops and reverse-direction pairs only appear after merge.
    causal_structure = analyze_causal_structure(merged_causal_graph) if merged_causal_graph else None
    result={"engine_version":"2.6.4-dev","query":query,"iterations_completed":len(iteration_counts),
        "causal_graph":merged_causal_graph,
        "causal_selection":causal_selection,
        "causal_context_telemetry":causal_telemetry.summary() if causal_extraction_requested else None,
        "causal_stop_reason":causal_stop_reason,
        "causal_structure":causal_structure,
        "papers":deduped,"top_results":top_results,"top_k":top_k,"ranked_core_results":core_results,
        "ranked_supporting_results":supporting_results,
        "screened_out_results":screened_out_results,
        "ranking_policy":{"primary_order":"direct_then_adjacent_then_irrelevant",
          "within_tier":"relevance_score_then_citation_count",
          "discovery_dimensions_affect_relevance_score":False,
          "citation_count_can_override_relevance_tier":False},
        "ledger":ledger,"errors":errors,"verification_audit":verification_audit,"expansion_history":expansion_history,
        "provider_diagnostics":provider_diagnostics,"provider_summary":provider_summary,
        "retrieval_diagnostics":retrieval_diagnostics,"retrieval_counts":{"provider_records_before_merge":merged_total,"unique_records_after_merge":unique_total,"verification_checked":len(verification_audit),"verification_passed":sum(1 for x in verification_audit if str(x.get("status","")).startswith("verified")),"verification_rejected":sum(1 for x in verification_audit if str(x.get("status","")).startswith("rejected")),"final_records":len(deduped)},
        "query_controls":{"exact_query_only":exact_query_only,"research_dimensions_enabled":use_research_dimensions,
            "dimension_variants_per_dimension":2,
            "dimension_plan_total":len(dimension_plan),"dimension_queries_executed":sum(1 for x in retrieval_diagnostics if x.get("query_type")=="dimension"),
            "executed_queries":sorted(seen_queries),"generated_expansion_queries":expansion_history},
        "research_dimension_coverage":dimension_coverage(deduped),
        "iteration_new_records":iteration_counts,
        "capability_status":{"embeddings_requested":use_embeddings,"reranker_requested":use_reranker,
          "causal_extraction_requested":causal_extraction_requested,
          "causal_extraction_processed":causal_extraction_processed,
          "causal_gatekeeper_processed":causal_gatekeeper_processed,
          "causal_gatekeeper_failed_or_pending":causal_gatekeeper_failed,
          "causal_extraction_remaining_budget":causal_extraction_remaining,
          "causal_extraction_source_basis":"ABSTRACT_ONLY" if causal_extraction_requested else "NOT_REQUESTED",
          "semantic_model_loaded":any(p.get("semantic_score",0)>0 for p in deduped),
          "cross_encoder_loaded":any(p.get("reranker_score",0)>0 for p in deduped),
          "semantic_ranking_status":model_ranking["semantic"]["status"],
          "reranker_status":model_ranking["reranker"]["status"],
          "semantic_ranking_available":model_ranking["semantic"]["signal_available"],
          "reranker_available":model_ranking["reranker"]["signal_available"],
          "model_ranking_degraded":model_ranking["degraded"],
          "research_dimensions_enabled":use_research_dimensions,"citation_expansion_requested":use_citations,"llm_verifier":verifier_status,"live_record_verification":verify_records,
          "verified_record_count":sum(1 for x in verification_audit if x.get("status","").startswith("verified")),
          "rejected_record_count":sum(1 for x in verification_audit if x.get("status","").startswith("rejected"))},
        "model_diagnostics":model_ranking,
        "convergence_note":"Stopped when no new records or query branches remained, or the configured iteration budget was reached. This is bounded convergence, not proof of exhaustive coverage."}
    if output_dir: save_run(result,output_dir)
    return result

def save_run(result, output_dir):
    path=Path(output_dir); path.mkdir(parents=True,exist_ok=True)
    (path/"run.json").write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding="utf-8")
    for name,rows in (("results.csv",result["papers"]),("top_results.csv",result.get("top_results", [])),("search_ledger.csv",result["ledger"])):
        if not rows: continue
        keys=list(dict.fromkeys(k for r in rows for k in r.keys()))
        with (path/name).open("w",newline="",encoding="utf-8-sig") as f:
            w=csv.DictWriter(f,fieldnames=keys,extrasaction="ignore"); w.writeheader()
            for row in rows:
                w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items()})

def load_csv(path):
    with open(path,newline="",encoding="utf-8-sig") as f: return list(csv.DictReader(f))


def _run_causal_extraction(new, query, client, remaining, telemetry, selection, errors, skip_ids, question,
                           relationships, totals, stop=None):
    """Select eligible papers, build their context packets, extract and adjudicate.

    Eligibility (target relationships R1-R4, usable abstract, valid date, design) is
    decided before any model call, so ineligible papers never consume the budget.
    Each paper's ``causal-source-context-v1`` packet is what extraction, the
    Gatekeeper, ranking and relationship matching receive. A usage-limit or sign-in
    failure stops the run instead of failing every remaining paper.
    """
    from . import causal_context as cc
    processed, gk_processed, gk_failed = totals
    first_pass = score_papers(new, query)
    rows = []
    for index, paper in enumerate(new):
        pid = identity(paper)
        try:
            telemetry.add("entered_transformation")
            normalized = cc.normalize_source_text(str(paper.get("abstract") or ""))
            eligibility = cc.classify_eligibility(paper, normalized, relationships=relationships)
        except Exception as exc:
            telemetry.record_error(pid, exc)
            selection.append({"paper": pid, "title": paper.get("title"), "decision": "skipped",
                              "reasons": [f"transformation_error:{type(exc).__name__}"]})
            continue
        paper["causal_eligibility"] = eligibility
        rows.append((cc.selection_priority(eligibility, first_pass[index].get("relevance_score", 0.0)),
                     index, normalized, eligibility))
    rows.sort(key=lambda r: r[0])
    for _, index, normalized, eligibility in rows:
        paper, pid = new[index], identity(new[index])
        entry = {"paper": pid, "title": paper.get("title"), "year": paper.get("year"),
                 "design_category": eligibility["design_category"], "evidence_role": eligibility["evidence_role"],
                 "eligible_relationships": eligibility["eligible_relationships"]}
        selection.append(entry)
        if not eligibility["eligible"]:
            entry.update(decision="excluded", reasons=eligibility["exclusion_reasons"])
            continue
        if pid in skip_ids:
            entry.update(decision="skipped", reasons=["already_processed_in_this_run"])
            continue
        if stop or remaining <= 0:
            entry.update(decision="eligible_not_processed",
                         reasons=[f"stopped:{stop}" if stop else "extraction_budget_exhausted"])
            continue
        try:
            packet = cc.build_source_packet(paper, eligibility=eligibility, normalized=normalized, question=question)
        except Exception as exc:
            telemetry.record_error(pid, exc)
            entry.update(decision="skipped", reasons=[f"context_packet_error:{type(exc).__name__}"])
            continue
        telemetry.record_packet(packet)
        telemetry.add("passed_to_ranking")  # selection order above used the packet's design and eligibility
        paper["causal_context_packet"] = packet
        if packet["validation"]["status"] != "valid":
            entry.update(decision="skipped", reasons=["context_packet_" + packet["validation"]["status"]]
                         + packet["validation"]["errors"] + packet["validation"]["provenance_failures"])
            continue
        record_src = cc.source_record(paper, normalized)
        try:
            telemetry.add("passed_to_extraction")
            extraction = extract_causal_propositions(
                client, [{"evidence_id": packet["text"]["evidence_id"], "page": None, "section": "abstract",
                          "text": normalized["text"]}],
                pid, model_name=getattr(client, "model", None), context=cc.extraction_context(packet))
            adjudicated = adjudicate_causal_propositions(
                client, extraction, {packet["text"]["evidence_id"]: normalized["text"]}, paper_id=pid,
                context_packet=packet, record_src=record_src)
        except Exception as exc:
            reason = _causal_failure_reason(exc)
            errors.append(f"Causal extraction failed for {str(paper.get('title') or pid)[:120]}: "
                          f"{reason} ({type(exc).__name__})")
            paper["causal_extraction_status"] = f"failed:{reason}"
            entry.update(decision="failed", reasons=[reason])
            remaining -= 1
            skip_ids.add(pid)
            if reason in {"usage_limit_reached", "model_auth_failure"}:
                stop = reason
            continue
        summary = adjudicated.get("gatekeeper_summary", {})
        # Counted only when the stage actually used the packet, not when it was merely called.
        if summary.get("context_packets_consumed"):
            telemetry.add("passed_to_gatekeeper")
        if any(isinstance(c, dict) and c.get("relationship_match") for c in adjudicated.get("causal_propositions", [])):
            telemetry.add("passed_to_relationship_matching")
        paper["causal_propositions"] = adjudicated.get("causal_propositions", [])
        paper["causal_global_anchor"] = adjudicated.get("global_anchor", {})
        paper["causal_extraction_status"] = adjudicated.get("status", "unknown")
        paper["causal_extraction_context"] = "ABSTRACT_ONLY"
        paper["causal_extraction_rejected_count"] = len(adjudicated.get("rejected_claims", []))
        paper["causal_extraction_rejected_claims"] = adjudicated.get("rejected_claims", [])
        paper["causal_gatekeeper_summary"] = summary
        paper["causal_graph"] = adjudicated.get("causal_graph", {})
        paper["causal_scientific_validation_status"] = "NOT_INDEPENDENTLY_VALIDATED"
        gk_processed += int(summary.get("processed", 0))
        gk_failed += int(summary.get("failed_or_pending", 0))
        processed += 1
        remaining -= 1
        skip_ids.add(pid)
        entry.update(decision="processed", reasons=[],
                     claims_extracted=len(extraction.get("causal_propositions", [])),
                     claims_rejected_at_extraction=len(extraction.get("rejected_claims", [])))
        if summary.get("stop_reason"):
            stop = summary["stop_reason"]
    return remaining, processed, gk_processed, gk_failed, stop


def _causal_failure_reason(exc):
    from .causal_ingestion import _model_failure_reason
    if isinstance(exc, ValueError) and "No source page text" in str(exc):
        return "no_source_text"
    if isinstance(exc, ValueError) and "model response must be a JSON object" in str(exc):
        return "invalid_structured_response"
    return _model_failure_reason(exc)
