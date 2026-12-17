#!/usr/bin/env python3
"""Live acceptance for every research source in the registry, with OpenAlex as the baseline.

Every source in ``src/sycophancy_search/research_source_registry.v1.json`` gets its
own status; nothing is rolled up into a single percentage:

  PASS                     real records came back through the application's own adapter
                           and secure transport, and every record check held
  PARTIAL                  records came back but a check did not hold, or (patents) only
                           some data types are retrievable; the reasons are listed
  BLOCKED_CREDENTIAL       the source needs a key or declared identity that is not set, or
                           rejected the one that is set
  BLOCKED_NETWORK          the egress proxy is missing, refused the host, or DNS failed
  BLOCKED_ACCESS_APPROVAL  access needs approval from the provider (or it paused the service)
  MANUAL_ONLY              web-only source: recorded, never scraped
  RESTRICTED               subscription or terms-restricted source: recorded, never called
  FAIL                     the provider answered wrongly, timed out, was unavailable, rate
                           limited, or returned nothing for a query that must have results
  NOT_TESTED               not run (offline mode, or not selected)

OpenAlex runs first and gets the full validation suite: a known record, metadata and
identifier completeness, provenance, pagination, an empty-result query, and a repeat run.
Every other scholarly source that returns records is compared with OpenAlex on the same
query: DOI overlap, metadata completeness, duplicates and abstract availability.

The claim verifier is then run on evidence retrieved live from OpenAlex (skip with
--no-claims): it must abstain without a verifier model, treat snippets as pointers,
flag numbers the evidence does not contain, exclude a record OpenAlex flags as
retracted, and keep the DOI and retrieval time on every reference. Scenarios that need
a model's judgment (supported, contradicted, mixed) run only when the local verifier
is configured (SYCO_LOCAL_VERIFIER_*); otherwise they are NOT_TESTED, never guessed.

Exit code: 0 when the OpenAlex baseline is PASS (or --offline); 3 when the baseline is
blocked by the network or a credential; 1 when the baseline fails. Other sources never
change the exit code: they are reported one by one.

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

SCHEMA = "research-source-acceptance/1"
BASELINE = "openalex"

# Known record used by the OpenAlex baseline and the scholarly comparison (stable, widely indexed).
KNOWN_QUERY = "The FAIR Guiding Principles for scientific data management and stewardship"
KNOWN_DOI = "10.1038/sdata.2016.18"
TOPIC_QUERY = "aspirin secondary prevention ischemic stroke"
EMPTY_QUERY = "qzxvjw kfqpzm xqjvzk"  # must come back as zero results, not as an error

DEFAULT_QUERIES = {"scholarly": KNOWN_QUERY, "patent_ip": "lithium ion battery electrode",
                   "primary_source": "stroke", "supporting": "stroke"}
PROVIDER_QUERIES = {"opencorporates": "Apple Inc", "sec_edgar": "Apple", "wikidata": "FAIR data principles",
                    "wikipedia": "FAIR data", "chronicling_america": "apoplexy",
                    "courtlistener": "Medicare stroke rehabilitation"}

PATENT_DATA_TYPES = ("metadata", "identifiers", "inventors", "assignees_or_applicants", "assignments",
                     "families", "legal_status", "claims_or_descriptions", "drawings", "trademarks",
                     "designs", "patent_literature_links")

BLOCKED = {"BLOCKED_CREDENTIAL", "BLOCKED_NETWORK", "BLOCKED_ACCESS_APPROVAL"}


def _redact(text: str) -> str:
    from sycophancy_search import providers as transport
    return transport._redact_text(str(text))[:300]


# ------------------------------------------------------------------ status mapping

def status_for_failure(exc: Exception, events: list[dict[str, Any]], *, credential_set: bool,
                       registry_status: str) -> tuple[str, str]:
    """Map an adapter failure to (acceptance status, transport status)."""
    from sycophancy_search import providers as transport
    from sycophancy_search.facets import patents
    if isinstance(exc, patents.ProviderPaused):
        return "BLOCKED_ACCESS_APPROVAL", "provider_paused"
    if isinstance(exc, transport.MissingProviderCredential):
        return ("BLOCKED_ACCESS_APPROVAL" if registry_status == "BLOCKED_ACCESS_APPROVAL"
                else "BLOCKED_CREDENTIAL"), "blocked_missing_credential"
    status, _ = transport.classify_provider_failure(exc, events)
    if any(e.get("error") == "ProxyTunnelRefused" for e in events):
        status = "blocked_egress_host_not_allowed"
    if status.startswith("blocked_egress"):
        return "BLOCKED_NETWORK", status
    if status in {"blocked_invalid_credential", "blocked_missing_credential"}:
        return "BLOCKED_CREDENTIAL", status
    if not credential_set and any(e.get("http_status") == 401 for e in events):
        # The provider asked for authentication and no token was configured:
        # that is a missing credential, not a broken free source.
        return "BLOCKED_CREDENTIAL", "blocked_missing_credential"
    if status == "blocked_provider_refused":
        if credential_set:
            return "BLOCKED_CREDENTIAL", status
        return ("BLOCKED_ACCESS_APPROVAL" if registry_status == "BLOCKED_ACCESS_APPROVAL" else "FAIL"), status
    return "FAIL", status


# ------------------------------------------------------------------ record checks

def record_checks(items: list[Any]) -> dict[str, Any]:
    """Checks every returned record; a failed check makes the source PARTIAL, never PASS."""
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


def evaluate_source(source: dict[str, Any], adapters: dict[str, dict[str, Callable]], *, live: bool,
                    size: int, query: str | None = None) -> tuple[dict[str, Any], list[Any]]:
    result: dict[str, Any] = {"id": source["id"], "name": source["official_name"], "category": source["category"],
                              "access_class": source["access_class"], "credentials": _credential_state(source),
                              "status": "NOT_TESTED", "reasons": []}
    if source["access_class"] == "restricted_unavailable" and source.get("live_acceptance_status") == \
            "BLOCKED_ACCESS_APPROVAL":
        # A free source the provider has paused (PatentsView): waiting on the provider, not paywalled.
        result.update(status="BLOCKED_ACCESS_APPROVAL",
                      reasons=["Not called: " + (source.get("notes") or "access is paused by the provider.")])
        return result, []
    if source["access_class"] == "restricted_unavailable":
        result.update(status="RESTRICTED", reasons=["Subscription or terms-restricted: recorded only, never called."])
        return result, []
    if source["access_class"] == "web_only_manual":
        result.update(status="MANUAL_ONLY", reasons=["Web-only: no programmatic access is used and nothing is scraped."])
        return result, []
    adapter_ref = source.get("adapter")
    adapter = adapters.get(adapter_ref["facet"], {}).get(adapter_ref["provider"]) if adapter_ref else None
    if adapter is None:
        result["reasons"] = ["No adapter in this repository yet."]
        return result, []
    if not live:
        result["reasons"] = ["Offline run: no network request was made."]
        return result, []
    missing = [n for n in source.get("credential_env") or [] if not os.getenv(n, "").strip()]
    if source.get("credential_required") and missing:
        status = ("BLOCKED_ACCESS_APPROVAL" if source.get("live_acceptance_status") == "BLOCKED_ACCESS_APPROVAL"
                  else "BLOCKED_CREDENTIAL")
        result.update(status=status, reasons=["Not called: " + ", ".join(missing) + " not set."])
        return result, []
    q = query or PROVIDER_QUERIES.get(source["id"]) or DEFAULT_QUERIES.get(source["category"], TOPIC_QUERY)
    run = run_adapter(adapter, q, size)
    result.update({k: run[k] for k in ("query", "request_count", "http_statuses", "cache_hits", "elapsed_ms")})
    items = run["items"]
    if run["exception"] is not None:
        status, transport_status = status_for_failure(
            run["exception"], run["events"], credential_set=any(v == "set" for v in result["credentials"].values()),
            registry_status=source.get("live_acceptance_status", "NOT_TESTED"))
        result.update(status=status, transport_status=transport_status,
                      reasons=[_redact(f"{type(run['exception']).__name__}: {run['exception']}")])
        return result, []
    checks = record_checks(items)
    result["checks"] = checks
    if not items:
        result.update(status="FAIL", reasons=[f"No records for a query that must have results: {q!r}."])
        return result, []
    result["status"] = "PARTIAL" if checks["problems"] else "PASS"
    result["reasons"] = list(checks["problems"])
    if source["category"] == "patent_ip" and source["id"] != "opencorporates":
        types = patent_data_types(items)
        result["patent_data_types"] = types
        result["status"] = "PARTIAL"
        result["reasons"].append("Patent metadata only: drawings, assignments and claims are not retrieved, "
                                 "so the source is not accepted for those data types.")
    verification = {str((i.verification or {}).get("status")) for i in items}
    if "discovery_only_not_evidence" in verification:
        result["reasons"].append("Discovery only: records point to sources and are never used as evidence.")
    return result, items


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
            sc[name] = {"outcome": res["outcome"], "status": "BLOCKED_NETWORK" if ok else "FAIL",
                        "detail": "Verifier unavailable; the pipeline abstained." if ok else "Did not abstain."}
        else:
            sc[name] = {"outcome": res["outcome"], "misleading": res["misleading"],
                        "status": "PASS" if res["outcome"] in allowed else "FAIL"}
    states = {v["status"] for v in sc.values()}
    out["status"] = "FAIL" if "FAIL" in states else ("PARTIAL" if states - {"PASS"} else "PASS")
    return out


# ------------------------------------------------------------------ report

def render_markdown(report: dict[str, Any]) -> str:
    lines = ["# Research source acceptance", "",
             f"Mode: {report['mode']}. Started {report['started_at']}. Baseline: OpenAlex "
             f"({report['baseline']['status']}).", "",
             "Each source is listed on its own; there is no overall percentage.", "",
             "| Source | Category | Status | Records | HTTP | Reasons |", "|---|---|---|---|---|---|"]
    for r in report["sources"]:
        records = (r.get("checks") or {}).get("records", "")
        reasons = "; ".join(r.get("reasons") or []).replace("|", "/")
        lines.append(f"| {r['name']} | {r['category']} | {r['status']} | {records} | "
                     f"{','.join(str(s) for s in r.get('http_statuses') or [])} | {reasons} |")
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
    sources = [s for s in registry["sources"] if not only or s["id"] in only or s["id"] == BASELINE]
    sources.sort(key=lambda s: s["id"] != BASELINE)  # OpenAlex first

    report: dict[str, Any] = {"schema": SCHEMA, "mode": "live" if args.live else "offline",
                              "started_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                              "egress_proxy_configured": bool(os.getenv("SYCO_PUBLIC_EGRESS_PROXY", "").strip()),
                              "sources": [], "comparisons": []}
    collected: dict[str, list[Any]] = {}
    for source in sources:
        result, items = evaluate_source(source, FACET_PROVIDERS, live=args.live, size=size)
        report["sources"].append(result)
        collected[source["id"]] = items
        print(f"{result['status']:<24} {source['official_name']}", flush=True)
        if result["status"] not in {"PASS", "RESTRICTED", "MANUAL_ONLY"}:
            # The step log is the one place a reviewer can always read, so say why (already redacted).
            codes = ",".join(str(c) for c in result.get("http_statuses") or [])
            if codes:
                print(f"{'':<24}   HTTP: {codes}", flush=True)
            for reason in result.get("reasons") or []:
                print(f"{'':<24}   {str(reason)[:300]}", flush=True)

    baseline_result = report["sources"][0]
    baseline: dict[str, Any] = {"status": baseline_result["status"]}
    if args.live and baseline_result["status"] in {"PASS", "PARTIAL"}:
        suite = openalex_baseline(FACET_PROVIDERS["articles"]["OpenAlex"], size)
        baseline["checks"] = suite.get("checks")
        if not suite.get("ran"):
            baseline["status"] = "FAIL"
            baseline["reason"] = suite.get("reason")
        elif not suite["passed"]:
            baseline["status"] = "FAIL"
            baseline["reason"] = "One or more baseline checks did not hold (see checks)."
        else:
            baseline["status"] = "PASS"
        baseline_result["status"] = baseline["status"] if baseline["status"] == "FAIL" else baseline_result["status"]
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
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    (out_dir / "research_source_acceptance.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (out_dir / "research_source_acceptance.md").write_text(render_markdown(report))
    print(f"\nOpenAlex baseline: {baseline['status']}")
    if not args.live:
        return 0
    if baseline["status"] == "PASS":
        return 0
    return 3 if baseline["status"] in BLOCKED else 1


if __name__ == "__main__":
    raise SystemExit(main())
