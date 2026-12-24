"""On-demand scholarly currency checks using Crossref and OpenAlex metadata."""
from __future__ import annotations
from typing import Any
from urllib.parse import quote
import xml.etree.ElementTree as ET
import requests
from .access_resolver import normalize_doi

UA = "ResearchWorkspace/2.0 (scholarly update monitor)"


def _get(url: str, *, timeout: int, session=requests, params=None, headers=None):
    if session is requests:
        from .secure_egress import managed_get
        return managed_get(url,params=params,headers=headers or {},timeout=timeout,
            allowed_hosts={"api.crossref.org","api.openalex.org","eutils.ncbi.nlm.nih.gov"})
    # Explicit session injection is retained as a deterministic unit-test seam.
    return session.get(url,params=params,headers=headers,timeout=timeout)


def _check_pubmed_notice_links(doi: str, *, timeout: int, session=requests) -> dict[str, Any]:
    """Check PubMed publication types and linked correction/retraction notices for a DOI.

    This is an additional biomedical signal source, not a complete publisher-notice feed.
    """
    headers = {"User-Agent": UA, "Accept": "application/json, application/xml"}
    search = _get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi",session=session,timeout=timeout,
        params={"db": "pubmed", "term": f'"{doi}"[AID]', "retmode": "json", "retmax": 20},
        headers=headers)
    try:
        search.raise_for_status(); payload = search.json()
    finally:
        if session is requests: search.close()
    ids = payload.get("esearchresult", {}).get("idlist", [])
    if not ids:
        return {"status": "checked_no_pubmed_record", "records": [], "signals": []}
    fetch = _get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi",session=session,timeout=timeout,
        params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
        headers=headers)
    try:
        fetch.raise_for_status(); root = ET.fromstring(fetch.text if hasattr(fetch, "text") else fetch.content)
    finally:
        if session is requests: fetch.close()
    records, signals = [], []
    flagged_types = {"Retracted Publication": "retraction", "Published Erratum": "correction",
                     "Expression of Concern": "expression_of_concern", "Retraction of Publication": "retraction_notice"}
    relation_types = {"RetractionIn": "retraction_notice", "ErratumIn": "correction_notice",
                      "ExpressionOfConcernIn": "expression_of_concern_notice", "UpdateIn": "update_notice"}
    for article in root.findall(".//PubmedArticle"):
        pmid = article.findtext(".//PMID")
        pub_types = [x.text for x in article.findall(".//PublicationTypeList/PublicationType") if x.text]
        relations = []
        for item in article.findall(".//CommentsCorrections"):
            ref_type = item.attrib.get("RefType", "")
            ref_source = " ".join((item.findtext("RefSource") or "").split())
            relation = {"type": ref_type, "reference": ref_source}
            relations.append(relation)
            if ref_type in relation_types:
                signals.append({"source": "PubMed", "type": relation_types[ref_type],
                    "label": f"PubMed linked {relation_types[ref_type].replace('_', ' ')}",
                    "pmid": pmid, "reference": ref_source})
        for pub_type in pub_types:
            if pub_type in flagged_types:
                signals.append({"source": "PubMed", "type": flagged_types[pub_type],
                    "label": f"PubMed publication type: {pub_type}", "pmid": pmid})
        records.append({"pmid": pmid, "publication_types": pub_types, "relations": relations})
    return {"status": "checked", "records": records, "signals": signals}


def check_paper_currency(record: dict[str, Any], *, timeout: int = 15, session=requests) -> dict[str, Any]:
    doi = normalize_doi(record.get("doi"))
    if not doi and not record.get("openalex_id"):
        raise ValueError("A valid DOI or OpenAlex ID is required for a live status check")
    results, errors = {}, []
    headers = {"User-Agent": UA, "Accept": "application/json"}
    if doi:
        try:
            r = _get("https://api.crossref.org/works/" + quote(doi, safe="/"),session=session,timeout=timeout,headers=headers)
            try: r.raise_for_status(); msg = r.json().get("message", {})
            finally:
                if session is requests: r.close()
            results["crossref"] = {"status": "checked", "update_to": msg.get("update-to", []), "updated_by": msg.get("updated-by", []),
                "updated": msg.get("updated"), "created": msg.get("created"), "published": msg.get("published"),
                "publisher": msg.get("publisher"), "title": (msg.get("title") or [None])[0]}
        except Exception as exc: errors.append({"provider":"Crossref","error":type(exc).__name__})
        try:
            results["pubmed"] = _check_pubmed_notice_links(doi, timeout=timeout, session=session)
        except Exception as exc:
            errors.append({"provider":"PubMed","error":type(exc).__name__})
    oa_id = str(record.get("openalex_id") or "").rsplit("/", 1)[-1]
    if doi or oa_id:
        try:
            url = "https://api.openalex.org/works/" + ("https://doi.org/" + quote(doi, safe="/") if doi else quote(oa_id))
            r = _get(url,session=session,timeout=timeout,headers=headers)
            try: r.raise_for_status(); msg = r.json()
            finally:
                if session is requests: r.close()
            results["openalex"] = {"status":"checked", "is_retracted":msg.get("is_retracted"),
                "updated_date":msg.get("updated_date"), "publication_date":msg.get("publication_date"),
                "title":msg.get("title"), "doi":msg.get("doi"), "locations":msg.get("locations", [])}
        except Exception as exc: errors.append({"provider":"OpenAlex","error":type(exc).__name__})
    signals=[]
    for update in results.get("crossref", {}).get("update_to", []) or []:
        signals.append({"source":"Crossref","type":update.get("type"), "updated_by":update.get("DOI"),
            "label":update.get("label"), "record":update})
    for update in results.get("crossref", {}).get("updated_by", []) or []:
        signals.append({"source":"Crossref","type":update.get("type"), "updated_by":update.get("DOI"),
            "label":update.get("label"), "record":update})
    if results.get("openalex", {}).get("is_retracted") is True:
        signals.append({"source":"OpenAlex","type":"retraction","label":"OpenAlex marks this work as retracted"})
    signals.extend(results.get("pubmed", {}).get("signals", []) or [])
    if not results:
        status="UNAVAILABLE"
    elif signals:
        status="UPDATE_SIGNAL_FOUND_REQUIRES_PUBLISHER_CONFIRMATION"
    elif errors:
        status="PARTIALLY_CHECKED"
    else:
        status="NO_UPDATE_SIGNAL_FOUND_NOT_PROOF_OF_NO_UPDATE"
    return {"schema_version":"1.0", "doi":doi, "checked_at_utc":__import__('datetime').datetime.now(__import__('datetime').timezone.utc).isoformat(),
        "status":status, "provider_results":results, "signals":signals, "errors":errors,
        "limitations":["Crossref, OpenAlex and PubMed metadata are not exhaustive real-time publisher feeds.",
            "No signal is not proof that no correction, retraction, or expression of concern exists.",
            "Confirm every signal on the publisher's official notice before changing a research conclusion.",
            "This check does not automatically rewrite saved claims or conclusions."]}
