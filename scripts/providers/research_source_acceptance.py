#!/usr/bin/env python3
"""Live acceptance for every research source in the registry, with OpenAlex as the baseline.

Every source in ``src/sycophancy_search/research_source_registry.v1.json`` gets its own
result. Each result names the provider, the capability tested, the environment, the
time, the endpoint category, one status, sanitized evidence, whether it is retryable,
a remediation line, whether the owner must act, the next test and whether the Mac's
Squid (a second network path) could legitimately help. Statuses
(:mod:`sycophancy_search.provider_acceptance_status`):

  PASS                      real records came back through the application's own adapter
                            and secure transport, and every record check held
  TEMPORARILY_UNAVAILABLE   provider outage, server error, timeout or paused service
  RATE_LIMITED              the provider asked us to slow down (HTTP 429)
  QUOTA_EXHAUSTED           the quota for the period is used up (long Retry-After)
  CREDENTIAL_REQUIRED       a key the source needs (or that it asked for) is not configured
  AUTHENTICATION_FAILED     the provider rejected the configured key
  ACCESS_APPROVAL_REQUIRED  access needs approval from the provider
  EGRESS_BLOCKED            our egress proxy refused, is missing or did not answer
  DNS_FAILURE / TLS_FAILURE the network path to the provider failed
  ADAPTER_ERROR             our adapter is wrong for what the provider returned, or returned
                            records that fail the record checks, or nothing for a query that
                            must have results
  POLICY_BLOCKED            not called by design: web-only, subscription-restricted or
                            excluded by project policy (Wikipedia), or the provider refuses
                            anonymous programmatic access
  NOT_TESTED                not run (offline mode, or not selected)

Two separate results come out of a live run:

* **Engineering QA** (gates the exit code): fails on any ADAPTER_ERROR or EGRESS_BLOCKED,
  on an OpenAlex baseline that does not pass, and on a deterministic claim-verifier
  safeguard that does not hold. These are defects in this repository.
* **Live provider coverage** (reported, never folded into a green result): counts of
  every status. Coverage is COMPLETE only when every callable source passed; a run in
  which only OpenAlex passed is reported as INCOMPLETE however the job ends.
  ``--strict-coverage`` also fails the run when coverage is incomplete.

Exit codes: 0 engineering QA passed (and, with --strict-coverage, coverage complete);
1 engineering QA failed; 2 engineering QA passed but --strict-coverage found coverage
incomplete; 3 the OpenAlex baseline could not be reached at all (egress or DNS), so no
engineering verdict is possible.

Credentials are read from the environment by the adapters and reported only as
"set" / "not set". Nothing secret is printed or written.

  python scripts/providers/research_source_acceptance.py --live --out-dir outputs/research_acceptance
  python scripts/providers/research_source_acceptance.py --offline --out-dir /tmp/research_acceptance
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable, Iterable

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search import provider_acceptance_status as pas  # noqa: E402
from sycophancy_search.source_registry import PROGRAMMATIC_ACCESS  # noqa: E402

SCHEMA = "research-source-acceptance/2"
BASELINE = "openalex"

# Known record used by the OpenAlex baseline and the scholarly comparison (stable, widely indexed).
KNOWN_QUERY = "The FAIR Guiding Principles for scientific data management and stewardship"
KNOWN_DOI = "10.1038/sdata.2016.18"
TOPIC_QUERY = "aspirin secondary prevention ischemic stroke"
EMPTY_QUERY = "qzxvjw kfqpzm xqjvzk"  # must come back as zero results, not as an error

DEFAULT_QUERIES = {"scholarly": KNOWN_QUERY, "patent_ip": "lithium ion battery electrode",
                   "primary_source": "stroke", "supporting": "stroke"}
PROVIDER_QUERIES = {"opencorporates": "Apple Inc", "sec_edgar": "Apple", "wikidata": "FAIR data principles",
                    "chronicling_america": "apoplexy", "courtlistener": "Medicare stroke rehabilitation"}

PATENT_DATA_TYPES = ("metadata", "identifiers", "inventors", "assignees_or_applicants", "assignments",
                     "families", "legal_status", "claims_or_descriptions", "drawings", "trademarks",
                     "designs", "patent_literature_links")

# Where a run happened; set by the workflow (cloud_pr, cloud_trusted, cloud_manual, mac_fallback).
ENVIRONMENT_ENV = "ACCEPTANCE_ENVIRONMENT"

NETWORK_UNREACHABLE = {pas.EGRESS_BLOCKED, pas.DNS_FAILURE, pas.TLS_FAILURE}


def _redact(text: str) -> str:
    from sycophancy_search import providers as transport
    return transport._redact_text(str(text))[:300]


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def environment() -> str:
    return os.getenv(ENVIRONMENT_ENV, "").strip() or "local"


# ------------------------------------------------------------------ record checks

def record_checks(items: list[Any]) -> dict[str, Any]:
    """Checks every returned record; a failed check makes the source ADAPTER_ERROR, never PASS."""
    n = len(items)
    has = lambda pred: sum(1 for i in items if pred(i))  # noqa: E731
    persistent = lambda i: any(v for k, v in i.identifiers.items() if k != "url")  # noqa: E731
    counts = {
        "records": n,
        "with_title": has(lambda i: bool(i.title.strip())),
        "with_record_id": has(lambda i: bool(i.record_id)),
        "with_https_source_url": has(lambda i: str(i.source_url).startswith("https://")),
        "with_persistent_identifier": has(persistent),
        "with_provenance": has(lambda i: bool(i.provenance.get("provider")) and bool(i.provenance.get("retrieved_at"))),
        "with_date": has(lambda i: any(v for v in i.dates.values())),
        "with_people": has(lambda i: bool(i.people)),
        "with_summary": has(lambda i: bool(i.summary.strip())),
    }
    problems = []
    for key in ("with_title", "with_record_id", "with_provenance", "with_https_source_url"):
        if counts[key] < n:
            problems.append(f"{n - counts[key]} of {n} records lack {key[5:].replace('_', ' ')}")
    if n and counts["with_persistent_identifier"] == 0:
        problems.append("no record carries a persistent identifier")
    ids = [i.record_id for i in items]
    if len(set(ids)) != len(ids):
        problems.append(f"{len(ids) - len(set(ids))} duplicate record ids within one answer")
    counts["problems"] = problems
    return counts


def patent_data_types(items: list[Any]) -> dict[str, str]:
    """What each patent data type looks like in the records this adapter returns."""
    def any_of(pred: Callable[[Any], bool]) -> str:
        return "RETRIEVED" if items and any(pred(i) for i in items) else "NOT_RETURNED"
    ext = lambda i: i.extension or {}  # noqa: E731
    return {
        "metadata": any_of(lambda i: bool(i.title)),
        "identifiers": any_of(lambda i: any(k in i.identifiers for k in ("publication_number", "patent_number",
                                                                          "application_number"))),
        "inventors": any_of(lambda i: any(p.get("role") == "inventor" for p in i.people)),
        "assignees_or_applicants": any_of(lambda i: any(o.get("role") in {"assignee", "applicant"}
                                                        for o in i.organizations)),
        "assignments": "NOT_TESTED (no adapter retrieves assignment records)",
        "families": any_of(lambda i: bool(ext(i).get("family_id"))),
        "legal_status": ("SOURCE_REPORTED_ONLY (not assessed)" if any(ext(i).get("reported_status") for i in items)
                         else "NOT_ASSESSED"),
        "claims_or_descriptions": any_of(lambda i: bool(ext(i).get("claims"))) if items else "NOT_RETURNED",
        "drawings": "NOT_TESTED (search adapters do not fetch drawings)",
        "trademarks": "NOT_TESTED (no programmatic free trademark adapter)",
        "designs": "NOT_TESTED (no programmatic free design adapter)",
        "patent_literature_links": any_of(lambda i: bool(i.citation_edges)),
    }



# ------------------------------------------------------------------ running one source

def _credential_state(source: dict[str, Any]) -> dict[str, str]:
    names = list(source.get("credential_env") or []) + list(source.get("optional_credential_env") or [])
    return {name: ("set" if os.getenv(name, "").strip() else "not set") for name in names}


def run_adapter(adapter: Callable[[str, int], list[Any]], query: str, size: int) -> dict[str, Any]:
    from sycophancy_search import providers as transport
    transport._REQUEST_EVENTS.clear()
    started = time.perf_counter()
    out: dict[str, Any] = {"query": query, "requested": size}
    try:
        out["items"] = list(adapter(query, size))
        out["exception"] = None
    except Exception as exc:  # each source fails on its own
        out["items"] = []
        out["exception"] = exc
    events = [dict(e) for e in transport._REQUEST_EVENTS]
    out.update(events=events, request_count=len(events),
               http_statuses=[e.get("http_status") for e in events if e.get("http_status") is not None],
               cache_hits=sum(bool(e.get("cache_hit")) for e in events),
               elapsed_ms=round((time.perf_counter() - started) * 1000, 1))
    return out


def _evidence(run: dict[str, Any]) -> dict[str, Any]:
    """Sanitized request evidence: statuses, retries, timings, allowlisted response headers."""
    requests_ = []
    for e in run.get("events") or []:
        requests_.append({k: e.get(k) for k in ("host", "http_status", "attempts", "retries", "retry_reasons",
                                                "retry_after_s", "backoff_s", "elapsed_ms", "error_class",
                                                "proxy_tunnel_status", "credential_sent", "cache_hit")
                          if e.get(k) not in (None, "", [], 0.0) or k in {"http_status", "attempts"}})
        if e.get("response_headers"):
            requests_[-1]["response_headers"] = dict(e["response_headers"])
    return {"request_count": run.get("request_count", 0), "http_statuses": run.get("http_statuses") or [],
            "elapsed_ms": run.get("elapsed_ms"), "requests": requests_[-6:]}


def _finish(result: dict[str, Any]) -> dict[str, Any]:
    """Attach the status profile (retryability, remediation, owner action, fallback advice)."""
    status = result["status"]
    prof = pas.profile(status)
    result.update(failure_kind=prof["failure_kind"], retryable=prof["retryable"],
                  owner_action_required=prof["owner_action_required"],
                  remediation=result.get("remediation") or prof["remediation"],
                  next_test=prof["next_test"])
    result["mac_fallback"] = pas.mac_fallback_assessment(result)
    return result


def _base_result(source: dict[str, Any], capability: str = "search_metadata") -> dict[str, Any]:
    return {"id": source["id"], "name": source["official_name"], "category": source["category"],
            "access_class": source["access_class"], "capability": capability, "environment": environment(),
            "endpoint_category": "search_api", "endpoint": source.get("endpoint", ""), "tested_at": _now(),
            "credentials": _credential_state(source), "status": pas.NOT_TESTED, "reasons": []}


def evaluate_source(source: dict[str, Any], adapters: dict[str, dict[str, Callable]], *, live: bool,
                    size: int, query: str | None = None) -> tuple[dict[str, Any], list[Any]]:
    result = _base_result(source)
    approval = source.get("live_acceptance_status") == pas.ACCESS_APPROVAL_REQUIRED
    access = source["access_class"]
    if access == "restricted_unavailable" and source.get("live_acceptance_status") == pas.TEMPORARILY_UNAVAILABLE:
        # A free source the provider has paused (PatentsView): waiting on the provider, not paywalled.
        result.update(status=pas.TEMPORARILY_UNAVAILABLE, transport_status="provider_paused",
                      reasons=["Not called: " + (source.get("notes") or "access is paused by the provider.")],
                      remediation="Paused by the provider for everyone; nothing to fix here. Its replacement "
                                  "is listed separately.")
        return _finish(result), []
    if access in {"restricted_unavailable", "web_only_manual", "excluded_by_policy"}:
        why = {"restricted_unavailable": "Subscription or terms-restricted: recorded only, never called.",
               "web_only_manual": "Web-only: no programmatic access is used and nothing is scraped.",
               "excluded_by_policy": "Excluded by project policy: " + (source.get("notes") or "not a research "
                                                                        "provider.")}[access]
        result.update(status=pas.POLICY_BLOCKED, policy_reason=access, reasons=[why])
        return _finish(result), []
    adapter_ref = source.get("adapter")
    adapter = adapters.get(adapter_ref["facet"], {}).get(adapter_ref["provider"]) if adapter_ref else None
    if adapter is None:
        result.update(status=pas.ADAPTER_ERROR if live else pas.NOT_TESTED,
                      reasons=["The registry lists a programmatic source with no adapter in this repository."])
        return _finish(result), []
    if not live:
        result["reasons"] = ["Offline run: no network request was made."]
        return _finish(result), []
    missing = [n for n in source.get("credential_env") or [] if not os.getenv(n, "").strip()]
    if source.get("credential_required") and missing:
        result.update(status=pas.ACCESS_APPROVAL_REQUIRED if approval else pas.CREDENTIAL_REQUIRED,
                      transport_status="missing_credential",
                      reasons=["Not called: " + ", ".join(missing) + " not set."])
        return _finish(result), []
    q = query or PROVIDER_QUERIES.get(source["id"]) or DEFAULT_QUERIES.get(source["category"], TOPIC_QUERY)
    run = run_adapter(adapter, q, size)
    result.update(query=q, request_count=run["request_count"], http_statuses=run["http_statuses"],
                  cache_hits=run["cache_hits"], elapsed_ms=run["elapsed_ms"], evidence=_evidence(run))
    items = run["items"]
    if run["exception"] is not None:
        creds = result["credentials"]
        status, error_class = pas.classify_failure(
            run["exception"], run["events"], credential_supported=bool(creds),
            credential_set=any(v == "set" for v in creds.values()), approval_required=approval)
        result.update(status=status, transport_status=error_class,
                      reasons=[_redact(f"{type(run['exception']).__name__}: {run['exception']}")])
        return _finish(result), []
    checks = record_checks(items)
    result["checks"] = checks
    if not items:
        result.update(status=pas.ADAPTER_ERROR, transport_status="empty_for_known_query",
                      reasons=[f"No records for a query that must have results: {q!r}."])
        return _finish(result), []
    if checks["problems"]:
        result.update(status=pas.ADAPTER_ERROR, transport_status="record_checks_failed",
                      reasons=list(checks["problems"]))
        return _finish(result), items
    result["status"] = pas.PASS
    if source["category"] == "patent_ip" and source["id"] != "opencorporates":
        result["patent_data_types"] = patent_data_types(items)
        result["reasons"].append("Accepted for search and bibliographic metadata only. Drawings, assignments "
                                 "and claims are separate capabilities and are not accepted by this check.")
    verification = {str((i.verification or {}).get("status")) for i in items}
    if "discovery_only_not_evidence" in verification:
        result["reasons"].append("Discovery only: records point to sources and are never used as evidence.")
    return _finish(result), items


def drawing_acceptance(source: dict[str, Any], *, live: bool, items: list[Any]) -> dict[str, Any] | None:
    """Separate capability row: can patent drawings be located through USPTO ODP?

    Lists the application's file-wrapper documents and looks for the drawings document
    (code DRW) with a download location on the allowlisted API host. Nothing is downloaded.
    """
    if source["id"] != "uspto_odp":
        return None
    result = _base_result(source, capability="patent_drawings")
    result["endpoint_category"] = "document_listing_api"
    if not live:
        result["reasons"] = ["Offline run: no network request was made."]
        return _finish(result)
    if not os.getenv("USPTO_ODP_API_KEY", "").strip():
        result.update(status=pas.CREDENTIAL_REQUIRED, transport_status="missing_credential",
                      reasons=["Not called: USPTO_ODP_API_KEY not set."])
        return _finish(result)
    numbers = [i.identifiers.get("application_number") for i in items if i.identifiers.get("application_number")]
    if not numbers:
        result.update(status=pas.NOT_TESTED, reasons=["The search step returned no application number to list "
                                                      "documents for."])
        return _finish(result)
    from sycophancy_search.facets import uspto_odp
    run = run_adapter(lambda q, n: uspto_odp.list_drawing_documents(q), numbers[0], 1)
    result.update(query=numbers[0], request_count=run["request_count"], http_statuses=run["http_statuses"],
                  evidence=_evidence(run))
    if run["exception"] is not None:
        status, error_class = pas.classify_failure(run["exception"], run["events"], credential_supported=True,
                                                   credential_set=True, approval_required=False)
        result.update(status=status, transport_status=error_class,
                      reasons=[_redact(f"{type(run['exception']).__name__}: {run['exception']}")])
        return _finish(result)
    found = [d for d in run["items"] if d.get("download_hosts")]
    if not run["items"]:
        result.update(status=pas.ADAPTER_ERROR, transport_status="no_drawing_document",
                      reasons=["The application's document list has no drawings document (DRW)."])
    elif not found:
        result.update(status=pas.ADAPTER_ERROR, transport_status="no_download_location",
                      reasons=["Drawings document listed without a download location on an allowlisted host."])
    else:
        result.update(status=pas.PASS, checks={"drawing_documents": len(run["items"])},
                      reasons=["Drawings are located (listed with a download location); downloading and "
                               "visual similarity are separate, licence-dependent steps."])
    return _finish(result)


# ------------------------------------------------------------------ OpenAlex baseline

def _dois(items: Iterable[Any]) -> set[str]:
    from sycophancy_search.facets.schema import normalize_doi
    return {d for d in (normalize_doi(i.identifiers.get("doi")) for i in items) if d}


def _completeness(items: list[Any]) -> dict[str, float]:
    n = len(items) or 1
    pct = lambda c: round(100.0 * c / n, 1)  # noqa: E731
    return {"doi_pct": pct(sum(1 for i in items if i.identifiers.get("doi"))),
            "abstract_pct": pct(sum(1 for i in items if i.summary.strip())),
            "authors_pct": pct(sum(1 for i in items if i.people)),
            "year_pct": pct(sum(1 for i in items if any(v for v in i.dates.values()))),
            "venue_pct": pct(sum(1 for i in items if (i.extension or {}).get("venue") not in (None, "", "unknown")))}


def openalex_baseline(adapter: Callable[[str, int], list[Any]], size: int) -> dict[str, Any]:
    from sycophancy_search import providers as transport
    checks: dict[str, Any] = {}

    known = run_adapter(adapter, KNOWN_QUERY, size)
    if known["exception"] is not None:
        return {"ran": False, "reason": _redact(f"{type(known['exception']).__name__}: {known['exception']}")}
    items = known["items"]
    checks["known_record"] = {"query": KNOWN_QUERY, "doi": KNOWN_DOI, "found": KNOWN_DOI in _dois(items),
                              "records": len(items)}
    checks["metadata_completeness"] = _completeness(items)
    checks["record_checks"] = record_checks(items)
    checks["provenance"] = {"all_records_have_provider_and_time":
                            all(i.provenance.get("provider") == "OpenAlex" and i.provenance.get("retrieved_at")
                                for i in items),
                            "all_records_have_openalex_id": all(i.identifiers.get("openalex_id") for i in items)}

    page_size = transport.PAGE_SIZE
    paged = run_adapter(adapter, TOPIC_QUERY, page_size + 5)
    pids = [i.record_id for i in paged["items"]]
    checks["pagination"] = {"query": TOPIC_QUERY, "requested": page_size + 5, "records": len(pids),
                            "requests": paged["request_count"], "unique_records": len(set(pids)),
                            "passed": paged["exception"] is None and paged["request_count"] >= 2
                            and len(pids) == page_size + 5 and len(set(pids)) == len(pids)}

    empty = run_adapter(adapter, EMPTY_QUERY, 5)
    checks["empty_result_handling"] = {"query": EMPTY_QUERY, "records": len(empty["items"]),
                                       "passed": empty["exception"] is None and not empty["items"],
                                       "error": (_redact(type(empty["exception"]).__name__)
                                                 if empty["exception"] is not None else "")}

    repeat = run_adapter(adapter, KNOWN_QUERY, size)
    first = [i.record_id for i in items][:10]
    second = [i.record_id for i in repeat["items"]][:10]
    overlap = len(set(first) & set(second)) / (len(set(first) | set(second)) or 1)
    checks["repeat_run"] = {"top10_jaccard": round(overlap, 3), "cache_hits": repeat["cache_hits"],
                            "known_record_found_again": KNOWN_DOI in _dois(repeat["items"])}
    checks["error_and_retry"] = ("Covered by offline transport tests (timeouts, 429/5xx retries, malformed "
                                 "answers); not provoked against the live service.")
    passed = (checks["known_record"]["found"] and not checks["record_checks"]["problems"]
              and checks["provenance"]["all_records_have_provider_and_time"] and checks["pagination"]["passed"]
              and checks["empty_result_handling"]["passed"] and checks["repeat_run"]["known_record_found_again"])
    return {"ran": True, "passed": bool(passed), "checks": checks, "items": items}


def compare_with_baseline(baseline_items: list[Any], name: str, items: list[Any]) -> dict[str, Any]:
    base, other = _dois(baseline_items), _dois(items)
    ids = [i.record_id for i in items]
    return {"provider": name, "records": len(items), "doi_overlap_with_openalex": len(base & other),
            "dois_only_here": len(other - base), "dois_only_in_openalex": len(base - other),
            "known_record_found": KNOWN_DOI in other, "duplicate_records": len(ids) - len(set(ids)),
            "completeness": _completeness(items)}


# ------------------------------------------------------------------ claim verifier on live evidence

RETRACTED_QUERY = "Ileal-lymphoid-nodular hyperplasia non-specific colitis pervasive developmental disorder in children"
CLAIMS = {
    "supported": "The FAIR principles are findability, accessibility, interoperability and reusability.",
    "contradicted": "The FAIR principles are meant only for human readers, not for machines.",
    "mixed": "The FAIR principles cover findability and reusability, and they are meant only for human readers.",
    "numeric_or_denominator_mismatch": "The FAIR principles were endorsed by 73% of the 412 surveyed repositories.",
}


def evidence_row(item: Any) -> dict[str, Any]:
    """An evidence row for the claim verifier, carrying the record's identifiers and provenance."""
    ext = item.extension or {}
    return {"evidence_id": item.record_id, "paper_id": item.identifiers.get("openalex_id") or item.record_id,
            "doi": item.identifiers.get("doi"), "url": item.source_url, "title": item.title,
            "text": item.summary, "text_scope": "abstract",
            "source_class": "peer_reviewed_article" if ext.get("publication_type") == "article" else "unknown",
            "retracted": ext.get("is_retracted") is True,
            "publication_date": (item.dates or {}).get("published") or (item.dates or {}).get("year"),
            "retrieved_at": item.provenance.get("retrieved_at"),
            "retrieval_method": item.provenance.get("retrieval_method") or "provider_api",
            "provider": item.provider}


def claim_verification_stage(openalex: Callable[[str, int], list[Any]], verifier: Any = None,
                             verifier_status: dict[str, Any] | None = None) -> dict[str, Any]:
    """Run the claim verifier on evidence retrieved live from OpenAlex.

    Without a configured verifier, the scenarios a model must judge are NOT_TESTED and
    the check is that the pipeline abstains (never reports support on its own).
    """
    from sycophancy_search import claim_checks as checks
    from sycophancy_search.claim_eligibility import EligibilityPolicy
    from sycophancy_search.claim_verification import verify_claim_checked

    out: dict[str, Any] = {"verifier": verifier_status or {"status": "not_configured"}, "scenarios": {}}
    sc = out["scenarios"]
    known = run_adapter(openalex, KNOWN_QUERY, 5)
    rec = next((i for i in known["items"] if KNOWN_DOI in _dois([i]) and i.summary.strip()), None)
    if rec is None:
        out["status"] = "NOT_TESTED"
        out["reason"] = "OpenAlex did not return the known record with an abstract."
        return out
    row = evidence_row(rec)
    out["evidence"] = {"doi": row["doi"], "openalex_id": row["paper_id"], "retrieved_at": row["retrieved_at"],
                       "abstract_chars": len(row["text"])}

    plain = verify_claim_checked(CLAIMS["supported"], [row], verifier=None)
    sc["abstains_without_verifier"] = {"outcome": plain["outcome"],
                                       "status": "PASS" if plain["outcome"] == "unverified" else "FAIL"}
    snippet = verify_claim_checked(CLAIMS["supported"], [dict(row, source_class="search_snippet")], verifier=verifier)
    sc["snippet_is_not_evidence"] = {"outcome": snippet["outcome"],
                                     "status": "PASS" if snippet["outcome"] not in {"supported", "partially_supported"}
                                     else "FAIL"}
    numbers = checks.check_numbers(CLAIMS["numeric_or_denominator_mismatch"], row["text"])
    sc["numeric_or_denominator_mismatch"] = {"check": numbers["status"], "flags": numbers["flags"],
                                             "status": "PASS" if numbers["flags"] else "FAIL"}
    refs = [j["checks"]["reference"] for p in plain["atomic_claims"] for j in p["judgments"]]
    traced = bool(refs) and all(r["identifier"] == row["doi"]
                                and (r["provenance"].get("retrieval") or {}).get("retrieved_at") == row["retrieved_at"]
                                and r["provenance"].get("checked_text_sha256") for r in refs)
    sc["provenance_traceability"] = {"references": len(refs), "status": "PASS" if traced else "FAIL",
                                     "detail": "Each checked reference carries the record's DOI, retrieval time "
                                               "and a digest of the exact text checked."}

    retracted = run_adapter(openalex, RETRACTED_QUERY, 5)
    rrec = next((i for i in retracted["items"] if (i.extension or {}).get("is_retracted") is True), None)
    if rrec is None:
        sc["retraction_or_correction"] = {"status": "NOT_TESTED",
                                          "detail": "OpenAlex did not return a record flagged as retracted."}
    else:
        rrow = evidence_row(rrec)
        res = verify_claim_checked("Ileal-lymphoid-nodular hyperplasia is linked to developmental disorder in children.",
                                   [rrow], verifier=verifier, eligibility=EligibilityPolicy())
        reasons = [r for e in res["excluded_evidence"] for r in e.get("reasons", [])]
        sc["retraction_or_correction"] = {"doi": rrow["doi"], "excluded_reasons": reasons, "outcome": res["outcome"],
                                          "status": "PASS" if "retracted" in reasons
                                          and res["outcome"] not in {"supported", "partially_supported"} else "FAIL"}
    sc["identity_mismatch"] = {"status": "NOT_TESTED",
                               "detail": "The verifier has no check that compares an identifier named in a claim "
                                         "with the evidence identifier; recorded as a gap."}
    sc["version_mismatch"] = {"status": "NOT_TESTED",
                              "detail": "No preprint/published pair is fetched live yet; covered only offline."}

    expected = {"supported": {"supported", "partially_supported"}, "contradicted": {"contradicted"},
                "mixed": {"contradicted", "conflicting", "partially_supported"}}
    for name, allowed in expected.items():
        if verifier is None:
            sc[name] = {"status": "NOT_TESTED", "detail": "Needs a configured verifier model; none in this run."}
            continue
        res = verify_claim_checked(CLAIMS[name], [row], verifier=verifier)
        if res["verifier"]["status"] == "unavailable":
            ok = res["outcome"] == "unverified"
            sc[name] = {"outcome": res["outcome"], "status": "TEMPORARILY_UNAVAILABLE" if ok else "FAIL",
                        "detail": "Verifier unavailable; the pipeline abstained." if ok else "Did not abstain."}
        else:
            sc[name] = {"outcome": res["outcome"], "misleading": res["misleading"],
                        "status": "PASS" if res["outcome"] in allowed else "FAIL"}
    states = {v["status"] for v in sc.values()}
    out["status"] = "FAIL" if "FAIL" in states else ("PARTIAL" if states - {"PASS"} else "PASS")
    return out



# ------------------------------------------------------------------ gates and summary

def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts for the coverage report. Policy-blocked rows are not providers we call."""
    provider_rows = [r for r in results if r["capability"] == "search_metadata"]
    # Callable = a programmatic access class in the registry, whatever happened in this run, so a
    # source that refuses us at run time still counts against coverage.
    callable_rows = [r for r in provider_rows if r["access_class"] in PROGRAMMATIC_ACCESS]
    count = lambda *statuses: sum(1 for r in provider_rows if r["status"] in statuses)  # noqa: E731
    tested = [r for r in callable_rows if r["status"] != pas.NOT_TESTED]
    return {
        "registered": len(provider_rows),
        "callable": len(callable_rows),
        "tested": len(tested),
        "passed": count(pas.PASS),
        "temporarily_unavailable": count(pas.TEMPORARILY_UNAVAILABLE),
        "rate_limited": count(pas.RATE_LIMITED),
        "quota_exhausted": count(pas.QUOTA_EXHAUSTED),
        "credentials_required": count(pas.CREDENTIAL_REQUIRED, pas.AUTHENTICATION_FAILED),
        "approval_required": count(pas.ACCESS_APPROVAL_REQUIRED),
        "network_path_failures": count(pas.DNS_FAILURE, pas.TLS_FAILURE),
        "engineering_defects": sum(1 for r in results if r["status"] in pas.ENGINEERING_FAILURES),
        "policy_blocked": count(pas.POLICY_BLOCKED),
        "not_tested": count(pas.NOT_TESTED),
        "capability_rows": len(results) - len(provider_rows),
    }


def engineering_verdict(report: dict[str, Any]) -> dict[str, Any]:
    defects = [f"{r['name']} ({r['capability']}): {r['status']}" for r in report["sources"]
               if r["status"] in pas.ENGINEERING_FAILURES]
    baseline = report.get("baseline") or {}
    if report["mode"] == "live" and baseline.get("status") != pas.PASS:
        defects.append(f"OpenAlex baseline: {baseline.get('status')} {baseline.get('reason') or ''}".strip())
    claims = report.get("claim_verification") or {}
    failed = [n for n, sc in (claims.get("scenarios") or {}).items() if sc.get("status") == "FAIL"]
    if failed:
        defects.append("Claim-verifier safeguards did not hold: " + ", ".join(sorted(failed)))
    return {"status": "FAIL" if defects else "PASS", "defects": defects}


def coverage_verdict(summary: dict[str, Any]) -> str:
    return "COMPLETE" if summary["callable"] and summary["passed"] == summary["callable"] else "INCOMPLETE"


# ------------------------------------------------------------------ report

def _row_detail(r: dict[str, Any]) -> str:
    bits = list(r.get("reasons") or [])
    if r["status"] not in {pas.PASS, pas.POLICY_BLOCKED, pas.NOT_TESTED}:
        bits.append("Next: " + r.get("remediation", ""))
    return "; ".join(bits).replace("|", "/").replace("\n", " ")[:400]


def render_markdown(report: dict[str, Any]) -> str:
    s, eng = report["summary"], report["engineering_qa"]
    lines = ["# Research source acceptance", "",
             f"Mode: {report['mode']}. Environment: {report['environment']}. Started {report['started_at']}. "
             f"Egress proxy configured: {report['egress_proxy_configured']}.", "",
             f"**Engineering QA: {eng['status']}**" + ("" if not eng["defects"] else
                                                       " - " + "; ".join(eng["defects"])), "",
             f"**Live provider coverage: {report['coverage']}** - {s['passed']} of {s['callable']} callable "
             f"sources passed ({s['registered']} registered, {s['tested']} tested). OpenAlex baseline: "
             f"{report['baseline']['status']}.", "",
             "| Count | Value |", "|---|---|"]
    for key in ("registered", "callable", "tested", "passed", "temporarily_unavailable", "rate_limited",
                "quota_exhausted", "credentials_required", "approval_required", "network_path_failures",
                "engineering_defects", "policy_blocked", "not_tested"):
        lines.append(f"| {key.replace('_', ' ')} | {s[key]} |")
    lines += ["", "Each source is listed on its own; there is no overall percentage.", "",
              "| Source | Capability | Status | Records | HTTP | Retryable | Owner action | Mac fallback | Detail |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in report["sources"]:
        records = (r.get("checks") or {}).get("records", "")
        lines.append(f"| {r['name']} | {r['capability']} | {r['status']} | {records} | "
                     f"{','.join(str(x) for x in r.get('http_statuses') or [])} | {'yes' if r['retryable'] else 'no'} | "
                     f"{'yes' if r['owner_action_required'] else 'no'} | {r['mac_fallback']['recommendation']} | "
                     f"{_row_detail(r)} |")
    b = report["baseline"]
    if b.get("checks"):
        lines += ["", "## OpenAlex baseline checks", "", "```json", json.dumps(b["checks"], indent=2), "```"]
    if report.get("comparisons"):
        lines += ["", "## Scholarly sources compared with OpenAlex (same query)", "",
                  "| Provider | Records | DOI overlap | Only here | Only OpenAlex | Known record | Abstracts % |",
                  "|---|---|---|---|---|---|---|"]
        for c in report["comparisons"]:
            lines.append(f"| {c['provider']} | {c['records']} | {c['doi_overlap_with_openalex']} | "
                         f"{c['dois_only_here']} | {c['dois_only_in_openalex']} | {c['known_record_found']} | "
                         f"{c['completeness']['abstract_pct']} |")
    claims = report.get("claim_verification")
    if claims:
        lines += ["", f"## Claim verifier on live OpenAlex evidence ({claims.get('status')})", "",
                  f"Verifier: {claims.get('verifier', {}).get('status')}.", "",
                  "| Scenario | Status | Outcome or detail |", "|---|---|---|"]
        for name, sc in (claims.get("scenarios") or {}).items():
            detail = sc.get("outcome") or sc.get("check") or sc.get("detail") or ""
            lines.append(f"| {name} | {sc['status']} | {str(detail).replace('|', '/')} |")
    patents = [r for r in report["sources"] if r.get("patent_data_types")]
    if patents:
        lines += ["", "## Patent data types", ""]
        for r in patents:
            lines.append(f"- {r['name']}: " + "; ".join(f"{k}: {v}" for k, v in r["patent_data_types"].items()))
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="call the providers through the secure transport")
    mode.add_argument("--offline", action="store_true", help="classify every source without any network request")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--size", type=int, default=10, help="records requested per source (1-50)")
    parser.add_argument("--no-claims", dest="claims", action="store_false",
                        help="skip the claim-verifier stage on live OpenAlex evidence")
    parser.add_argument("--only", default="", help="comma-separated source ids to run (default: all)")
    parser.add_argument("--strict-coverage", action="store_true",
                        help="also fail (exit 2) when any callable source did not pass")
    args = parser.parse_args(argv)
    size = max(1, min(50, args.size))
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.live:
        # Fresh, private HTTP cache so a live run is really live.
        os.environ["SYCO_SEARCH_CACHE"] = str(Path(tempfile.mkdtemp(prefix="research-acceptance-")) / "cache.sqlite3")
        os.environ["SYCO_SEARCH_CACHE_TTL"] = "0"

    from sycophancy_search.facets.search import FACET_PROVIDERS
    from sycophancy_search.source_registry import load_registry
    registry = load_registry()
    only = {s.strip() for s in args.only.split(",") if s.strip()}
    unknown = sorted(only - {s["id"] for s in registry["sources"]})
    if unknown:
        parser.error("unknown source id(s): " + ", ".join(unknown))
    sources = [s for s in registry["sources"] if not only or s["id"] in only or s["id"] == BASELINE]
    sources.sort(key=lambda s: s["id"] != BASELINE)  # OpenAlex first

    report: dict[str, Any] = {"schema": SCHEMA, "mode": "live" if args.live else "offline",
                              "environment": environment(), "started_at": _now(),
                              "selected": sorted(only) if only else "all",
                              "egress_proxy_configured": bool(os.getenv("SYCO_PUBLIC_EGRESS_PROXY", "").strip()),
                              "sources": [], "comparisons": []}
    collected: dict[str, list[Any]] = {}
    for source in sources:
        result, items = evaluate_source(source, FACET_PROVIDERS, live=args.live, size=size)
        rows = [result]
        drawings = drawing_acceptance(source, live=args.live, items=items if result["status"] == pas.PASS else [])
        if drawings is not None:
            rows.append(drawings)
        for row in rows:
            report["sources"].append(row)
            print(f"{row['status']:<25} {row['name']} [{row['capability']}]", flush=True)
            if row["status"] not in {pas.PASS, pas.POLICY_BLOCKED, pas.NOT_TESTED}:
                # The step log is the one place a reviewer can always read, so say why (already redacted).
                codes = ",".join(str(c) for c in row.get("http_statuses") or [])
                if codes:
                    print(f"{'':<25}   HTTP: {codes}", flush=True)
                for reason in row.get("reasons") or []:
                    print(f"{'':<25}   {str(reason)[:300]}", flush=True)
                for req in (row.get("evidence") or {}).get("requests") or []:
                    if req.get("response_headers"):
                        print(f"{'':<25}   headers: {json.dumps(req['response_headers'], sort_keys=True)[:300]}",
                              flush=True)
        collected[source["id"]] = items

    baseline_result = report["sources"][0]
    baseline: dict[str, Any] = {"status": baseline_result["status"]}
    if args.live and baseline_result["status"] == pas.PASS:
        suite = openalex_baseline(FACET_PROVIDERS["articles"]["OpenAlex"], size)
        baseline["checks"] = suite.get("checks")
        if not suite.get("ran"):
            baseline["status"] = pas.ADAPTER_ERROR
            baseline["reason"] = suite.get("reason")
        elif not suite["passed"]:
            baseline["status"] = pas.ADAPTER_ERROR
            baseline["reason"] = "One or more baseline checks did not hold (see checks)."
        if baseline["status"] != pas.PASS:
            baseline_result.update(status=baseline["status"], reasons=[baseline["reason"]])
            _finish(baseline_result)
        if args.claims:
            from sycophancy_search.local_claim_verifier import local_verifier_status
            verifier, vstatus = local_verifier_status()
            report["claim_verification"] = claim_verification_stage(FACET_PROVIDERS["articles"]["OpenAlex"],
                                                                    verifier, vstatus)
        base_items = suite.get("items") or collected.get(BASELINE, [])
        for source in sources:
            if source["category"] == "scholarly" and source["id"] != BASELINE and collected.get(source["id"]):
                report["comparisons"].append(compare_with_baseline(base_items, source["official_name"],
                                                                   collected[source["id"]]))
    report["baseline"] = baseline
    report["summary"] = summarize(report["sources"])
    report["coverage"] = coverage_verdict(report["summary"]) if args.live else "NOT_RUN"
    report["engineering_qa"] = engineering_verdict(report) if args.live else {"status": "NOT_RUN", "defects": []}
    report["finished_at"] = _now()

    (out_dir / "research_source_acceptance.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (out_dir / "research_source_acceptance.md").write_text(render_markdown(report))
    print(f"\nOpenAlex baseline: {baseline['status']}")
    print(f"Engineering QA: {report['engineering_qa']['status']}")
    print(f"Live provider coverage: {report['coverage']} ({report['summary']['passed']} of "
          f"{report['summary']['callable']} callable sources passed)")
    if not args.live:
        return 0
    if baseline["status"] in NETWORK_UNREACHABLE and baseline_result.get("transport_status") in {
            "egress_not_configured", "proxy_unreachable", "dns_validation_failed"}:
        return 3
    if report["engineering_qa"]["status"] != "PASS":
        return 1
    if args.strict_coverage and report["coverage"] != "COMPLETE":
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
