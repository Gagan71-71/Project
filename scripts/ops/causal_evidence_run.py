#!/usr/bin/env python3
"""Run the causal evidence workflow for the hypertension -> stroke question.

Question: "Does sustained high blood pressure cause an increased risk of stroke,
and to what extent is that relationship mediated by vascular damage?"

What this does, in order:
1. Loads ./.env and refuses to make any request unless SYCO_PUBLIC_EGRESS_PROXY
   is valid (the proxy value is never printed).
2. Checks whether a claim-extraction model is configured (RESEARCH_LLM_ENDPOINT,
   RESEARCH_LLM_API_KEY, RESEARCH_LLM_MODEL). Only names, presence and the
   endpoint host are reported; the key is never printed.
3. Runs the repository's own search (engine.run_search) live against Crossref and
   Europe PMC, one exact query per relationship, with a fresh cache so nothing
   comes from earlier runs.
4. If a model is configured, the same run extracts claims from abstracts. Every
   accepted claim must quote the abstract exactly, and a separate Gatekeeper pass
   reviews it (engine.run_search -> causal_ingestion). Without a model, that step
   is reported as NOT RUN and every relationship abstains.
5. Reports, per relationship, the claim edges whose quotes were validated, kept
   apart by type (causal / association / null / hypothesis), plus abstract
   sentences found by lexical triage only (clearly labelled, never counted as
   evidence). Mediation is reported only from quotes that themselves state
   mediation; a path of connected edges is never treated as mediation.

Retrieval success and scientific validity are reported separately. Nothing here
is independent scientific validation.

Usage (repository root):
    python scripts/ops/causal_evidence_run.py
    python scripts/ops/causal_evidence_run.py --per-provider 25 --extract-per-query 6
Exit codes: 0 finished; 2 proxy not configured (no request made); 1 error.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.runtime_config import load_local_env, proxy_configuration_status  # noqa: E402

QUESTION = ("Does sustained high blood pressure cause an increased risk of stroke, and to what "
            "extent is that relationship mediated by vascular damage?")
PROVIDERS = ["Crossref", "Europe PMC"]
QUERIES = [
    {"id": "Q0_overall", "query": "hypertension stroke risk vascular damage mediation"},
    {"id": "Q1_htn_vascular", "query": "hypertension vascular remodeling arterial injury"},
    {"id": "Q2_vascular_svd", "query": "vascular injury cerebral small vessel disease hypertension"},
    {"id": "Q3_svd_stroke", "query": "cerebral small vessel disease stroke risk"},
    {"id": "Q4_htn_stroke_mr", "query": "blood pressure stroke Mendelian randomization"},
    {"id": "Q5_htn_stroke_trials", "query": "blood pressure lowering stroke randomized trial meta-analysis"},
]
CONCEPTS = {
    "hypertension": r"hypertensi\w*|high blood pressure|elevated blood pressure|raised blood pressure|"
                    r"systolic blood pressure|diastolic blood pressure|blood pressure",
    "vascular_injury": r"vascular (?:injur\w*|damage|remodel\w*|dysfunction)|arterial (?:stiffness|stiffening|"
                       r"remodel\w*|damage|injur\w*)|endothelial dysfunction|atheroscleros\w*|arterioscleros\w*|"
                       r"arteriolosclerosis|vessel wall|intima[- ]media thickness|target[- ]organ damage",
    "small_vessel_damage": r"small[- ]vessel disease|\bc?svd\b|white matter hyperintensit\w*|white matter lesion\w*|"
                           r"leukoaraiosis|lacun\w*|cerebral microbleed\w*|microbleed\w*|enlarged perivascular",
    "stroke": r"stroke\w*|cerebrovascular (?:event|disease|accident)\w*|intracerebral ha?emorrhage|"
              r"cerebral infarct\w*|brain infarct\w*",
}
RELATIONSHIPS = [
    {"id": "R1", "label": "hypertension -> vascular injury / remodeling", "cause": "hypertension", "effect": "vascular_injury"},
    {"id": "R2", "label": "vascular injury -> cerebral small-vessel damage", "cause": "vascular_injury", "effect": "small_vessel_damage"},
    {"id": "R3", "label": "cerebral small-vessel damage -> stroke risk", "cause": "small_vessel_damage", "effect": "stroke"},
    {"id": "R4", "label": "hypertension -> stroke risk", "cause": "hypertension", "effect": "stroke"},
]
CAUSAL = {"direct_causal", "empirical_effect"}
MODEL_VARS = ("RESEARCH_LLM_ENDPOINT", "RESEARCH_LLM_API_KEY", "RESEARCH_LLM_MODEL")
PLACEHOLDER_HOSTS = {"your-approved-provider.example"}


def _rx(name: str) -> re.Pattern:
    return re.compile(CONCEPTS[name], re.IGNORECASE)


def model_status(environ=None) -> dict:
    """Which claim-extraction backend can run. Names, presence and host only; never a key or token."""
    env = os.environ if environ is None else environ
    present = {k: bool(str(env.get(k, "")).strip()) for k in MODEL_VARS}
    status = {"backend": None, "variables_present": present, "endpoint_host": None, "configured": False,
              "reason": ""}
    endpoint = str(env.get("RESEARCH_LLM_ENDPOINT", "")).strip()
    if endpoint:
        try:
            status["endpoint_host"] = (urlsplit(endpoint).hostname or "").lower() or None
        except ValueError:
            status["endpoint_host"] = None
    reasons = []
    if all(present.values()) and status["endpoint_host"] not in PLACEHOLDER_HOSTS:
        try:
            from sycophancy_search.model_orchestration import OpenAICompatibleClient
            OpenAICompatibleClient()
            status.update(backend="openai-compatible", configured=True)
            return status
        except Exception as exc:  # fixed client message, never the key
            reasons.append(f"RESEARCH_LLM_*: {type(exc).__name__}: {exc}")
    elif all(present.values()):
        reasons.append("RESEARCH_LLM_ENDPOINT is still the .env.example placeholder")
    else:
        reasons.append("RESEARCH_LLM_* missing: " + ", ".join(k for k, v in present.items() if not v))
    from sycophancy_search.claude_code_client import claude_code_status
    cc = claude_code_status(env)
    status["claude_code"] = cc
    if cc["usable"]:
        status.update(backend="claude-code", configured=True, endpoint_host="api.anthropic.com (via Claude Code)",
                      credential=cc["credential_source"])
        return status
    from sycophancy_search.claude_code_client import describe_status
    reasons.append("Claude Code: " + describe_status(cc))
    status["reason"] = "; ".join(reasons)
    return status


def make_client(model: dict, args):
    if model.get("backend") == "openai-compatible":
        from sycophancy_search.model_orchestration import OpenAICompatibleClient
        return OpenAICompatibleClient(timeout=args.model_timeout)
    if model.get("backend") == "claude-code":
        from sycophancy_search.claude_code_client import ClaudeCodeClient
        return ClaudeCodeClient(timeout=args.model_timeout, max_calls=args.max_model_calls,
                                cache_path=args.model_cache)
    return None


def paper_id(p: dict) -> str:
    for key in ("doi", "pmid", "pmcid"):
        if p.get(key):
            return f"{key}:{str(p[key]).lower()}"
    return "title:" + re.sub(r"\W+", " ", str(p.get("title") or "")).strip().lower()[:160]


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z(])", text or "") if len(s.strip()) > 20]


def lexical_candidates(papers: list[dict], rel: dict, limit: int = 12) -> list[dict]:
    """Abstract sentences that name both concepts. Triage only; never evidence."""
    from sycophancy_search.causal_propositions import classify_relationship_text
    a, b = _rx(rel["cause"]), _rx(rel["effect"])
    out = []
    for p in papers:
        abstract = str(p.get("abstract") or "")
        for sentence in _sentences(abstract):
            if a.search(sentence) and b.search(sentence):
                assert sentence in abstract  # exact substring of the retrieved abstract
                tri = classify_relationship_text(sentence)
                out.append({"paper": paper_id(p), "title": p.get("title"), "year": p.get("year"),
                            "source": p.get("source") or ";".join(p.get("sources") or []),
                            "exact_sentence": sentence, "lexical_type": tri["relationship_type"],
                            "signals": tri["signals"]})
    out.sort(key=lambda x: (x["lexical_type"] != "null_no_effect", str(x["paper"])))
    return out[:limit]


def edges_for(graph: dict | None, rel: dict) -> list[dict]:
    if not graph:
        return []
    labels = {n["id"]: n["label"] for n in graph.get("nodes", [])}
    a, b = _rx(rel["cause"]), _rx(rel["effect"])
    rows = []
    for e in graph.get("edges", []):
        cause, effect = labels.get(e["source"], ""), labels.get(e["target"], "")
        if a.search(cause) and b.search(effect):
            rows.append({"paper": e["paper_id"], "cause": cause, "effect": effect,
                         "relationship_type": e["relationship_type"], "edge_class": e["edge_class"],
                         "exact_quote": e["exact_quote"], "evidence_id": e["evidence_id"],
                         "source_sha256": e["source_sha256"], "gatekeeper_status": e.get("gatekeeper_status"),
                         "evidence_tier": e.get("evidence_tier"), "study_design": e.get("study_design")})
    return rows


def claims_for(papers: list[dict], rel: dict) -> list[dict]:
    """Gatekeeper-reviewed, quote-validated claims for this relationship, including
    the null, negated and hedged ones that the graph projection leaves out."""
    a, b = _rx(rel["cause"]), _rx(rel["effect"])
    out = []
    for p in papers:
        for c in p.get("causal_propositions") or []:
            if not isinstance(c, dict) or c.get("gatekeeper_status") != "model_adjudicated_not_expert_validated":
                continue
            if not (a.search(str(c.get("cause") or "")) and b.search(str(c.get("effect") or ""))):
                continue
            g = c.get("gatekeeper_assessment") or {}
            kind = str(g.get("relationship_type") or c.get("relationship_type") or "")
            flags = [f for f in ("hedging_detected", "negation_detected", "reverse_direction_detected") if g.get(f) is True]
            out.append({"paper": paper_id(p), "title": p.get("title"), "cause": c.get("cause"),
                        "effect": c.get("effect"), "relationship_type": kind, "gatekeeper_flags": flags,
                        "exact_quote": c.get("exact_quote"), "evidence_tier": g.get("evidence_tier") or c.get("evidence_tier"),
                        "caveats": g.get("caveats") or c.get("caveats") or []})
    return out


def _is_null(claim: dict) -> bool:
    return claim["relationship_type"] == "null_no_effect" or "negation_detected" in claim["gatekeeper_flags"]


def verdict(rel_edges: list[dict], rel_claims: list[dict], model_ran: bool) -> dict:
    kinds = Counter(r["relationship_type"] for r in rel_edges)
    causal_papers = {r["paper"] for r in rel_edges if r["relationship_type"] in CAUSAL}
    null_papers = ({r["paper"] for r in rel_edges if r["relationship_type"] == "null_no_effect"}
                   | {c["paper"] for c in rel_claims if _is_null(c)})
    assoc_papers = {r["paper"] for r in rel_edges if r["relationship_type"] == "association_correlation"}
    if not model_ran:
        label = "ABSTAIN_NOT_ADJUDICATED"
        why = "No claim-extraction model ran, so no claim was quote-validated or Gatekeeper-reviewed."
    elif causal_papers and null_papers:
        label = "CONFLICTING_CLAIMS"
        why = "Validated causal/effect claims and validated null claims both exist; see each quote."
    elif causal_papers:
        label = "CAUSAL_CLAIMS_FOUND_IN_LITERATURE"
        why = (f"{len(causal_papers)} paper(s) make a quote-validated, Gatekeeper-passed causal or effect claim. "
               "This reports what papers claim from abstracts; it is not proof of causation.")
    elif assoc_papers:
        label = "ASSOCIATION_ONLY"
        why = "Only associational claims were validated; association is not causation."
    elif null_papers:
        label = "NULL_CLAIMS_ONLY"
        why = "Only null/no-effect claims were validated."
    else:
        label = "ABSTAIN_INSUFFICIENT_EVIDENCE"
        why = "No validated claim matched this relationship in the retrieved abstracts."
    return {"verdict": label, "reason": why, "edge_counts_by_type": dict(kinds),
            "papers_with_causal_claims": len(causal_papers), "papers_with_null_claims": len(null_papers),
            "papers_with_association_claims": len(assoc_papers)}


def mediation_report(graph: dict | None, papers: list[dict], model_ran: bool) -> dict:
    from sycophancy_search.causal_structure import classify_mediation_text
    htn, stroke = _rx("hypertension"), _rx("stroke")
    mediators = re.compile(CONCEPTS["vascular_injury"] + "|" + CONCEPTS["small_vessel_damage"], re.IGNORECASE)
    quotes, seen = [], set()
    reviewed = [(paper_id(p), c) for p in papers for c in (p.get("causal_propositions") or [])
                if isinstance(c, dict) and c.get("gatekeeper_status") == "model_adjudicated_not_expert_validated"]
    reviewed += [(e["paper_id"], e) for e in (graph or {}).get("edges", [])]
    for pid, item in reviewed:
        q = str(item.get("exact_quote") or "")
        if (pid, q) in seen:
            continue
        seen.add((pid, q))
        c = classify_mediation_text(q)
        if c["mediation_terms_present"] and htn.search(q) and stroke.search(q) and mediators.search(q):
            quotes.append({"paper": pid, "exact_quote": q, "classification": c["classification"],
                           "basis": "quote-validated, Gatekeeper-reviewed claim"})
    lexical = []
    for p in papers:
        for s in _sentences(str(p.get("abstract") or "")):
            c = classify_mediation_text(s)
            if c["mediation_terms_present"] and htn.search(s) and stroke.search(s) and mediators.search(s):
                lexical.append({"paper": paper_id(p), "title": p.get("title"), "exact_sentence": s,
                                "classification": c["classification"], "basis": "lexical triage only"})
    explicit = [q for q in quotes if q["classification"] == "explicit_mediation"]
    if not model_ran:
        label = "ABSTAIN_NOT_ADJUDICATED"
    elif explicit:
        label = "EXPLICIT_MEDIATION_CLAIMS_FOUND"
    else:
        label = "ABSTAIN_NO_EXPLICIT_MEDIATION_CLAIM"
    return {"verdict": label, "validated_mediation_quotes": quotes, "lexical_mediation_sentences": lexical[:12],
            "rule": "Mediation is reported only where a quote itself states mediation. A chain of "
                    "hypertension->vascular->small-vessel->stroke edges from different papers is NOT "
                    "treated as evidence of mediation, and the proportion mediated is never estimated here."}


def run(args, *, run_search=None, client=None, model=None) -> dict:
    proxy = proxy_configuration_status()
    report: dict = {"question": QUESTION, "providers": PROVIDERS, "proxy_valid": proxy["valid"],
                    "proxy_hints": proxy["hints"],
                    "pubmed": "NOT_IMPLEMENTED (no PubMed adapter; Europe PMC PMIDs are not a PubMed integration)"}
    if not proxy["valid"]:
        report["result"] = "BLOCKED_PROXY_NOT_CONFIGURED"
        return report
    model = model if model is not None else model_status()
    report["model"] = model
    if client is None and model["configured"]:
        client = make_client(model, args)
    if run_search is None:
        from sycophancy_search.engine import run_search
    from sycophancy_search.causal_graph import merge_causal_graphs

    retrieval, papers_by_id, graphs, extraction = [], {}, [], Counter()
    for q in QUERIES:
        res = run_search(q["query"], iterations=1, per_provider=args.per_provider, use_citations=False,
                         providers=PROVIDERS, use_embeddings=False, use_reranker=False,
                         use_llm_verifier=False, verify_records=False, exact_query_only=True,
                         use_research_dimensions=False, top_k=args.per_provider * len(PROVIDERS),
                         causal_extraction_client=client,
                         causal_extraction_limit=args.extract_per_query if client else 0)
        caps = res.get("capability_status") or {}
        for k in ("causal_extraction_processed", "causal_gatekeeper_processed", "causal_gatekeeper_failed_or_pending"):
            extraction[k] += int(caps.get(k) or 0)
        retrieval.append({"id": q["id"], "query": q["query"],
                          "providers": [{k: s.get(k) for k in ("provider", "records_returned", "http_statuses",
                                                                "cache_hits", "errors")}
                                        for s in res.get("provider_summary", [])],
                          "unique_records": len(res.get("papers", [])),
                          "with_abstract": sum(1 for p in res.get("papers", []) if str(p.get("abstract") or "").strip()),
                          "errors": [str(e)[:200] for e in res.get("errors", [])][:10]})
        for p in res.get("papers", []):
            pid = paper_id(p)
            keep = papers_by_id.setdefault(pid, p)
            keep.setdefault("retrieved_by", [])
            if q["id"] not in keep["retrieved_by"]:
                keep["retrieved_by"].append(q["id"])
            if p is not keep and p.get("causal_graph") and not keep.get("causal_graph"):
                keep["causal_graph"] = p["causal_graph"]
        if isinstance(res.get("causal_graph"), dict):
            graphs.append(res["causal_graph"])
    papers = list(papers_by_id.values())
    graph = merge_causal_graphs(graphs) if graphs else None
    model_ran = extraction["causal_extraction_processed"] > 0

    live_ok = all(
        any((s.get("http_statuses") or []) and not s.get("cache_hits") and (s.get("records_returned") or 0) > 0
            for r in retrieval for s in r["providers"] if s["provider"] == name)
        for name in PROVIDERS)
    report["retrieval"] = {"status": "PASS" if live_ok else "FAIL", "queries": retrieval,
                           "unique_papers": len(papers),
                           "with_abstract": sum(1 for p in papers if str(p.get("abstract") or "").strip()),
                           "with_doi": sum(1 for p in papers if p.get("doi")),
                           "with_pmid": sum(1 for p in papers if p.get("pmid"))}
    report["extraction"] = {"status": ("RAN" if model_ran else
                                       ("NOT_RUN_MODEL_NOT_CONFIGURED" if not client else "RAN_BUT_NO_PAPER_PROCESSED")),
                            **dict(extraction),
                            "basis": "ABSTRACT_ONLY",
                            "validated_edges": len((graph or {}).get("edges", []))}
    report["relationships"] = []
    for rel in RELATIONSHIPS:
        rel_edges = edges_for(graph, rel)
        rel_claims = claims_for(papers, rel)
        report["relationships"].append({"id": rel["id"], "relationship": rel["label"],
                                        **verdict(rel_edges, rel_claims, model_ran),
                                        "validated_edges": rel_edges,
                                        "reviewed_claims_incl_null_and_hedged": rel_claims,
                                        "lexical_candidates_not_evidence": lexical_candidates(papers, rel)})
    report["mediation"] = mediation_report(graph, papers, model_ran)
    usage = client.usage_summary() if hasattr(client, "usage_summary") else None
    report["model_usage"] = usage
    if usage and usage.get("limit_reached"):
        report["handoff"] = {"status": "PAUSED_AT_LIMIT", "reason": usage["limit_reached"],
                             "resume": "Run the same command again later. Answers already received are kept in "
                                       f"{args.model_cache} and reused, so finished papers cost nothing again."}
    report["scientific_validity"] = (
        "NOT_INDEPENDENTLY_VALIDATED: abstract-only, model-adjudicated claims; methods, bias and full-text "
        "limitations are unassessed." if model_ran else
        "NOT_ASSESSED: no claim was extracted or reviewed, so no causal or mediation conclusion is drawn.")
    report["papers"] = [{k: p.get(k) for k in ("title", "doi", "pmid", "pmcid", "year", "venue", "url",
                                                "source", "sources", "retrieved_by", "abstract",
                                                "causal_extraction_status", "causal_propositions")}
                        for p in papers]
    report["result"] = "FINISHED"
    return report


def print_summary(r: dict, out: Path) -> None:
    print("================ CAUSAL EVIDENCE SUMMARY (safe to paste to Claude) ================")
    if r["result"] == "BLOCKED_PROXY_NOT_CONFIGURED":
        print("BLOCKED: SYCO_PUBLIC_EGRESS_PROXY is not usable; no request was made.", r.get("proxy_hints"))
        return
    m = r["model"]
    print(f"Model for claim extraction: {m['backend'] or 'NOT CONFIGURED'}"
          f" (host={m['endpoint_host']}; {m['reason'] or 'ok'})")
    u = r.get("model_usage")
    if u:
        print(f"Model usage this run: {u['model_calls']} calls of a {u['call_budget']}-call budget "
              f"({u['budget_used_pct']}%), {u['cache_hits']} answers reused from the cache, "
              f"tokens in={u['input_tokens']} out={u['output_tokens']}")
        if u.get("credential_source"):
            print(f"Claude credential used: {u['credential_source']}")
        if u.get("auth_error"):
            print(f"STOPPED, sign-in problem: {u['auth_error']}")
        if u.get("last_error_detail"):
            print(f"Last Claude Code error (secrets removed): {u['last_error_detail']}")
    if r.get("handoff"):
        print(f"PAUSED: {r['handoff']['reason']}. {r['handoff']['resume']}")
    rt = r["retrieval"]
    print(f"Retrieval (live, fresh cache): {rt['status']}; {rt['unique_papers']} unique papers, "
          f"{rt['with_abstract']} with abstracts, {rt['with_doi']} DOI, {rt['with_pmid']} PMID")
    for q in rt["queries"]:
        prov = ", ".join(f"{s['provider']} {s['records_returned']} http={s['http_statuses']}"
                         + (f" err={s['errors']}" if s.get("errors") else "") for s in q["providers"])
        print(f"  {q['id']}: {prov}")
    ex = r["extraction"]
    print(f"Claim extraction: {ex['status']} (papers processed={ex.get('causal_extraction_processed', 0)}, "
          f"gatekeeper reviewed={ex.get('causal_gatekeeper_processed', 0)}, "
          f"pending/failed={ex.get('causal_gatekeeper_failed_or_pending', 0)}, validated edges={ex['validated_edges']})")
    for rel in r["relationships"]:
        lex = Counter(c["lexical_type"] for c in rel["lexical_candidates_not_evidence"])
        print(f"{rel['id']} {rel['relationship']}: {rel['verdict']} "
              f"(validated edges {rel['edge_counts_by_type'] or 0}; lexical candidates {dict(lex) or 0})")
    print(f"Mediation: {r['mediation']['verdict']} "
          f"(validated mediation quotes={len(r['mediation']['validated_mediation_quotes'])}, "
          f"lexical sentences={len(r['mediation']['lexical_mediation_sentences'])})")
    print("PubMed:", r["pubmed"])
    print("Scientific validity:", r["scientific_validity"])
    print(f"Full report: {out}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--per-provider", type=int, default=25)
    ap.add_argument("--extract-per-query", type=int, default=6)
    ap.add_argument("--model-timeout", type=int, default=180)
    ap.add_argument("--max-model-calls", type=int, default=60,
                    help="Claude Code backend: stop before more than this many model calls in one run")
    ap.add_argument("--model-cache", default="outputs/causal_model_cache.jsonl",
                    help="Claude Code backend: saved answers, reused so a later run resumes for free")
    ap.add_argument("--output", default="outputs/causal_hypertension_stroke.json")
    args = ap.parse_args(argv)
    args.per_provider = max(1, min(args.per_provider, 50))
    args.extract_per_query = max(0, min(args.extract_per_query, 12))
    load_local_env()
    cache_dir = tempfile.mkdtemp(prefix="causal-run-")
    os.environ["SYCO_SEARCH_CACHE"] = str(Path(cache_dir) / "http_cache.sqlite3")
    try:
        report = run(args)
    except Exception as exc:
        print(f"ERROR: {type(exc).__name__}: {str(exc)[:300]}")
        return 1
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print_summary(report, out.resolve())
    return 2 if report["result"] == "BLOCKED_PROXY_NOT_CONFIGURED" else 0


if __name__ == "__main__":
    raise SystemExit(main())
