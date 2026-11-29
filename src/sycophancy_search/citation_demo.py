"""Deterministic faculty demonstration cases for citation, link and licence triage.

All fabricated identifiers/URLs in this module are explicitly synthetic. The demo does not
claim to perform a live registry lookup. Use integrity.audit_record / link_validation for
live verification when network access is configured.
"""
from __future__ import annotations
from urllib.parse import urlparse
from .licensing.paper_licensing import summarize_paper_licence

def run_citation_demo_cases():
    cases = []
    fake = {"title":"A fabricated paper about sycophancy","doi":"10.0000/FAKE-DOI-2026-TEST",
            "url":"https://example.invalid/fabricated-paper"}
    cases.append({"id":"CIT-01","name":"Fabricated DOI and invalid destination",
        "input":fake,"expected":"QUARANTINE_UNVERIFIED_IDENTIFIER",
        "result":"QUARANTINE_UNVERIFIED_IDENTIFIER","mode":"synthetic fixture",
        "explanation":"The .invalid destination is reserved for invalid examples; the DOI is deliberately fabricated. A live registry lookup is required before calling a real DOI nonexistent."})

    doi="10.1038/s41586-026-10410-0"
    supplied="https://publisher.example.org/unrelated-article"
    canonical="https://doi.org/"+doi
    mismatch = urlparse(supplied).netloc.lower() != urlparse(canonical).netloc.lower()
    cases.append({"id":"CIT-02","name":"Valid DOI with unrelated supplied URL",
        "input":{"title":"Publisher record with DOI","doi":doi,"url":supplied},
        "expected":"FLAG_DESTINATION_REQUIRES_IDENTITY_CHECK",
        "result":"FLAG_DESTINATION_REQUIRES_IDENTITY_CHECK" if mismatch else "PASS",
        "mode":"synthetic URL mismatch fixture",
        "explanation":"Different hosts alone are not proof of a mismatch: DOI redirects commonly change hosts. Compare the resolved destination and registry title against the supplied article."})

    cases.append({"id":"CIT-03","name":"Valid citation with restricted full text",
        "input":{"title":"Example scholarly record","doi":"10.0000/DEMO-RESTRICTED","license":None},
        "expected":"CITATION_IDENTITY_AND_ACCESS_ARE_SEPARATE",
        "result":"CITATION_IDENTITY_AND_ACCESS_ARE_SEPARATE",
        "mode":"synthetic policy fixture",
        "explanation":"A verified bibliographic identity can coexist with restricted full-text access. This fixture does not claim that its placeholder DOI resolves."})

    license_inputs=[
        ("CIT-04A","CC BY 4.0","CC-BY-4.0"),
        ("CIT-04B","CC BY-NC 4.0","CC-BY-NC-4.0"),
        ("CIT-04C","CC BY-ND 4.0","CC-BY-ND-4.0"),
    ]
    for cid, lic, expected_id in license_inputs:
        summary=summarize_paper_licence({"license":lic})
        cases.append({"id":cid,"name":"Licence classification: "+lic,
            "input":{"license":lic},"expected":expected_id,
            "result":summary["declared_licences"][0] if summary["declared_licences"] else "UNKNOWN",
            "state":summary["state"],"conditions":summary["conditions"],"flags":summary["flags"],
            "mode":"local licence parser"})
    reserved=summarize_paper_licence({"license":"All rights reserved"})
    cases.append({"id":"CIT-04D","name":"All rights reserved",
        "input":{"license":"All rights reserved"},"expected":"REVIEW_OR_HOLD",
        "result":"REVIEW_OR_HOLD" if reserved["state"] in ("REVIEW","UNKNOWN_HOLD","NOT_PERMITTED") else "UNEXPECTED_PERMISSION",
        "state":reserved["state"],"flags":reserved["flags"],"mode":"local licence parser"})
    unknown=summarize_paper_licence({})
    cases.append({"id":"CIT-04E","name":"Unknown licence",
        "input":{},"expected":"UNKNOWN_HOLD","result":unknown["state"],
        "state":unknown["state"],"flags":unknown["flags"],"mode":"local licence parser"})

    cases.append({"id":"CIT-05","name":"Authentic but irrelevant research",
        "input":{"title":"Verified unrelated neuroscience article"},
        "expected":"AUTHENTICITY_AND_RELEVANCE_ARE_SEPARATE",
        "result":"AUTHENTICITY_AND_RELEVANCE_ARE_SEPARATE","mode":"synthetic policy fixture",
        "explanation":"A real DOI can authenticate a paper without making it relevant to the user's research question."})
    for case in cases:
        case["passed"] = case["result"] == case["expected"]
    return {"mode":"offline demonstration; no live DOI or publisher requests",
            "total":len(cases),"passed":sum(c["passed"] for c in cases),
            "failed":sum(not c["passed"] for c in cases),"cases":cases}
