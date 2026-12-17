"""Verifiable primary sources: Federal Register, ClinicalTrials.gov and CourtListener.

Two separate questions are answered for every record:

* *source class* — what kind of document it is (official publication, registry
  record, court record, secondary reporting, ...), decided from the registry the
  record came from or from an explicit allowlist of authoritative hosts, never
  from what a page says about itself;
* *verification status* — how far its identity has been checked. A search
  snippet or a URL is never ``verified``; a record fetched from the issuing
  registry's own API with its document identifier is ``registry_record_retrieved``.
"""
from __future__ import annotations

from typing import Any, Mapping
from urllib.parse import urlsplit

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import classify_access, classify_licence, normalize_nct, provenance, stable_record_id

FEDERAL_REGISTER_ENDPOINT = "https://www.federalregister.gov/api/v1/documents.json"
CLINICALTRIALS_ENDPOINT = "https://clinicaltrials.gov/api/v2/studies"
COURTLISTENER_ENDPOINT = "https://www.courtlistener.com/api/rest/v4/search/"

SOURCE_CLASSES = (
    "official_government_publication", "regulatory_record", "clinical_trial_registry_record",
    "official_institutional_publication", "original_research", "court_record", "official_dataset",
    "patent_office_record", "company_disclosure", "secondary_reporting", "commentary_or_opinion",
    "historical_newspaper_page", "third_party_archive_copy", "foia_request_record",
    "unknown_source_class",
)
VERIFICATION_STATES = (
    "registry_record_retrieved",      # fetched from the issuing registry's API by identifier
    "mirror_record_retrieved",        # fetched from a reputable mirror, not the issuer
    "host_recognized_unverified",     # URL host is on the authoritative list; document not fetched
    "unverified",                     # nothing checked
)

# Hosts whose documents are authoritative for a class. The list is explicit and
# reviewed; a domain that merely claims authority is not on it.
_AUTHORITATIVE_HOSTS = {
    "www.federalregister.gov": "regulatory_record",
    "federalregister.gov": "regulatory_record",
    "www.govinfo.gov": "official_government_publication",
    "govinfo.gov": "official_government_publication",
    "www.regulations.gov": "regulatory_record",
    "clinicaltrials.gov": "clinical_trial_registry_record",
    "www.clinicaltrials.gov": "clinical_trial_registry_record",
    "www.sec.gov": "company_disclosure",
    "www.supremecourt.gov": "court_record",
    "www.uscourts.gov": "official_institutional_publication",
    "www.fda.gov": "official_government_publication",
    "www.cdc.gov": "official_government_publication",
    "www.nih.gov": "official_institutional_publication",
    "www.who.int": "official_institutional_publication",
    "patents.uspto.gov": "patent_office_record",
    "ppubs.uspto.gov": "patent_office_record",
    "data.gov": "official_dataset",
    "catalog.data.gov": "official_dataset",
}
_AUTHORITATIVE_HOSTS.update({
    "www.loc.gov": "official_institutional_publication",
    "chroniclingamerica.loc.gov": "historical_newspaper_page",
})
# Third-party hosts: they hold copies of records issued by someone else.
_MIRROR_HOSTS = {"www.courtlistener.com": "court_record", "europepmc.org": "original_research",
                 "pubmed.ncbi.nlm.nih.gov": "original_research",
                 "archive.org": "third_party_archive_copy", "www.documentcloud.org": "third_party_archive_copy",
                 "www.muckrock.com": "foia_request_record", "www.theblackvault.com": "third_party_archive_copy",
                 "nsarchive.gwu.edu": "third_party_archive_copy"}


def classify_source_url(url: str, *, declared_kind: str = "") -> dict[str, Any]:
    """Classify a URL by an explicit host list. Self-description is ignored.

    ``declared_kind`` (for example a page calling itself "official") is recorded
    as a claim and never changes the classification.
    """
    try:
        parts = urlsplit(str(url or ""))
        host = (parts.hostname or "").lower()
        scheme = parts.scheme.lower()
    except ValueError:
        host, scheme = "", ""
    result = {"url": str(url or ""), "host": host, "declared_kind_claim": declared_kind or None}
    if scheme != "https" or not host:
        return {**result, "source_class": "unknown_source_class", "verification": "unverified",
                "reason": "Only HTTPS URLs with a host can be classified."}
    if host in _AUTHORITATIVE_HOSTS:
        return {**result, "source_class": _AUTHORITATIVE_HOSTS[host], "verification": "host_recognized_unverified",
                "reason": "Host is on the reviewed authoritative list; the document itself has not been fetched."}
    if host in _MIRROR_HOSTS:
        return {**result, "source_class": _MIRROR_HOSTS[host], "verification": "host_recognized_unverified",
                "reason": "Host is a recognized mirror, not the issuing body."}
    return {**result, "source_class": "unknown_source_class", "verification": "unverified",
            "reason": "Host is not on the reviewed list; its authority is not assumed."}


def _primary_item(*, provider: str, endpoint: str, query: str, native_id: str, title: str, summary: str,
                  identifiers: dict[str, str], publisher: str, dates: dict[str, Any], url: str,
                  source_class: str, verification: str, locator: dict[str, Any],
                  people: list[dict[str, Any]] | None = None, classifications: list[str] | None = None,
                  extra: dict[str, Any] | None = None, licence_entries: list[Any] | None = None) -> UnifiedResearchItem | None:
    if not title.strip():
        return None
    licence = classify_licence(licence_entries or [], source=f"{provider} record")
    record = {
        "record_id": stable_record_id("primary_sources", provider, identifiers or {"native_id": native_id}, title),
        "record_type": source_class, "title": title.strip(), "summary": summary.strip(),
        "identifiers": identifiers, "people": people or [],
        "organizations": [{"name": publisher, "role": "issuer"}] if publisher else [],
        "dates": dates, "classifications": classifications or [], "source_url": url,
        "access_status": classify_access(has_abstract=bool(summary.strip()))["status"],
        "license_status": licence["status"], "license_evidence": licence,
        "provenance": provenance(provider, endpoint, native_id=native_id, query=query),
        "verification": {"status": verification, "identifier": "registry_document_identifier",
                         "is_original_source": verification == "registry_record_retrieved"},
        "extension": {"kind": "primary_source", "source_class": source_class, "publisher_identity": publisher or "unknown",
                      "exact_locator": locator, "amendment_history": (extra or {}).pop("amendment_history", None),
                      "conflicting_sources": [], **(extra or {})},
    }
    return UnifiedResearchItem.from_native(record, facet="primary_sources", provider=provider)


def search_federal_register(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"conditions[term]": query, "per_page": min(int(per_page), 100), "order": "relevance",
              "fields[]": ["document_number", "title", "type", "abstract", "html_url", "pdf_url",
                           "publication_date", "agencies", "citation", "docket_ids", "effective_on"]}
    data = _transport._get(FEDERAL_REGISTER_ENDPOINT, params)
    out = []
    for row in (data.get("results") or []) if isinstance(data, Mapping) else []:
        doc = str(row.get("document_number") or "")
        agencies = [a.get("name", "") for a in row.get("agencies") or [] if isinstance(a, Mapping) and a.get("name")]
        doc_type = str(row.get("type") or "")
        source_class = "regulatory_record" if doc_type in {"Rule", "Proposed Rule"} else "official_government_publication"
        item = _primary_item(
            provider="Federal Register", endpoint=FEDERAL_REGISTER_ENDPOINT, query=query, native_id=doc,
            title=str(row.get("title") or ""), summary=str(row.get("abstract") or ""),
            identifiers={"document_id": f"FR {doc}"} | ({"citation": row["citation"]} if row.get("citation") else {}),
            publisher="; ".join(agencies) or "Office of the Federal Register",
            dates={"published": row.get("publication_date"), "effective": row.get("effective_on")},
            url=str(row.get("html_url") or ""), source_class=source_class,
            verification="registry_record_retrieved",
            locator={"document_number": doc, "citation": row.get("citation"), "pdf_url": row.get("pdf_url")},
            extra={"document_type": doc_type or "unknown", "docket_ids": list(row.get("docket_ids") or [])},
            # Federal Register documents are US government works; the API does not
            # attach a licence field, so this is left as declared-by-nobody.
            licence_entries=[])
        if item:
            out.append(item)
    return out


def search_clinicaltrials(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"query.term": query, "pageSize": min(int(per_page), 100), "format": "json"}
    data = _transport._get(CLINICALTRIALS_ENDPOINT, params)
    out = []
    for study in (data.get("studies") or []) if isinstance(data, Mapping) else []:
        proto = study.get("protocolSection") or {}
        ident = proto.get("identificationModule") or {}
        status = proto.get("statusModule") or {}
        desc = proto.get("descriptionModule") or {}
        sponsor = (proto.get("sponsorCollaboratorsModule") or {}).get("leadSponsor") or {}
        conditions = (proto.get("conditionsModule") or {}).get("conditions") or []
        nct = normalize_nct(ident.get("nctId"))
        if not nct:
            continue
        item = _primary_item(
            provider="ClinicalTrials.gov", endpoint=CLINICALTRIALS_ENDPOINT, query=query, native_id=nct,
            title=str(ident.get("officialTitle") or ident.get("briefTitle") or ""),
            summary=str(desc.get("briefSummary") or ""),
            identifiers={"nct_id": nct}, publisher=str(sponsor.get("name") or ""),
            dates={"start": (status.get("startDateStruct") or {}).get("date"),
                   "last_update_posted": (status.get("lastUpdatePostDateStruct") or {}).get("date"),
                   "first_posted": (status.get("studyFirstPostDateStruct") or {}).get("date")},
            url=f"https://clinicaltrials.gov/study/{nct}", source_class="clinical_trial_registry_record",
            verification="registry_record_retrieved", locator={"nct_id": nct, "module": "protocolSection"},
            classifications=[str(c) for c in conditions],
            extra={"overall_status": status.get("overallStatus") or "unknown",
                   "has_results": bool(study.get("hasResults")),
                   "registry_caveat": "Registry entries are submitted by sponsors; ClinicalTrials.gov does not verify their scientific content."})
        if item:
            out.append(item)
    return out


def search_courtlistener(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    params = {"q": query, "type": "o"}
    data = _transport._get(COURTLISTENER_ENDPOINT, params, credential="courtlistener", credential_required=False)
    out = []
    for row in ((data.get("results") or []) if isinstance(data, Mapping) else [])[:max(1, int(per_page))]:
        cluster = str(row.get("cluster_id") or "")
        path = str(row.get("absolute_url") or "")
        url = f"https://www.courtlistener.com{path}" if path.startswith("/") else ""
        item = _primary_item(
            provider="CourtListener", endpoint=COURTLISTENER_ENDPOINT, query=query, native_id=cluster,
            title=str(row.get("caseName") or ""), summary="",
            identifiers={"docket_id": str(row.get("docketNumber") or "")} if row.get("docketNumber") else {"courtlistener_cluster": cluster},
            publisher=str(row.get("court") or ""), dates={"decided": row.get("dateFiled")}, url=url,
            source_class="court_record", verification="mirror_record_retrieved",
            locator={"cluster_id": cluster, "citations": list(row.get("citation") or [])},
            extra={"mirror_note": "CourtListener is a Free Law Project archive, not the issuing court."})
        if item:
            out.append(item)
    return out
