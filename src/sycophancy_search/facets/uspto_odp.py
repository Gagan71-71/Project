"""Patent discovery through the USPTO Open Data Portal (ODP) patent file wrapper search.

USPTO paused PatentsView's PatentSearch API on 2026-03-20; ODP is USPTO's own
route to patent application and grant data. Its search endpoint
(``GET https://api.uspto.gov/api/v1/patent/applications/search``) returns one
file wrapper per application, keyed by the application number. See
docs/PATENT_DATA_SOURCES.md for what was verified, and from where.

Identity and status rules:

* The application number identifies every record. A patent number is a
  separate identifier and is kept only when the source states it.
* A record is ``granted_patent`` only when the source states both a patent
  number and a grant date. With neither it is a ``patent_application``; with
  only one of the two it is ``unknown_document_status``. An application is
  never shown as granted, and the application-status text never decides this.
* Legal status (in force, lapsed, expired) is not assessed. Where ODP returns
  an application status it is passed on as the status reported by USPTO, not as
  a legal-status finding and not as legal advice.
* Continuity (parent/child applications) is listed only where the record
  carries it, marked as source-declared. No family is inferred.

The key comes from ``USPTO_ODP_API_KEY`` and is attached by the transport as the
``X-API-KEY`` header bound to ``api.uspto.gov``; this module never reads or
handles it. Without it the transport raises ``MissingProviderCredential`` before
any request, and the facet search reports ``blocked_missing_credential``.
"""
from __future__ import annotations

from typing import Any, Mapping
import re

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import classify_access, classify_licence, normalize_patent_number, provenance, stable_record_id

PROVIDER = "USPTO Open Data Portal"
ODP_SEARCH_ENDPOINT = "https://api.uspto.gov/api/v1/patent/applications/search"
ODP_RECORD_ENDPOINT = "https://api.uspto.gov/api/v1/patent/applications/"
CREDENTIAL_PROFILE = "uspto_odp"
# The documented default page is 25 records; the maximum page size is not
# stated in the public material we could read, so stay at the app's own cap.
MAX_PAGE_SIZE = 50

LEGAL_STATUS_NOT_ASSESSED = "unknown_not_assessed"
REPORTED_STATUS_LABEL = ("Application status as reported by the USPTO Open Data Portal. It is not a "
                         "legal-status assessment (in force, lapsed or expired) and not legal advice.")

# Lucene-style operators and field syntax. Stripped so a free-text question is
# sent as plain terms and cannot address fields or break the query parser.
_QUERY_SYNTAX = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/]')


class MalformedProviderResponse(_transport.ProviderRequestError):
    """ODP answered 200 with a body this adapter cannot interpret; never zero results."""


def build_odp_params(query: str, per_page: int = 25) -> dict[str, Any]:
    terms = " ".join(_QUERY_SYNTAX.sub(" ", str(query or "")).split())
    terms = " ".join(t for t in terms.split() if t not in {"AND", "OR", "NOT", "TO"})
    if not terms:
        raise ValueError("Patent search needs a non-empty query.")
    return {"q": terms, "offset": 0, "limit": max(1, min(int(per_page), MAX_PAGE_SIZE))}


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, (dict, list)) else str(value).strip()


def _date(value: Any) -> str | None:
    text = _text(value)
    return text[:10] if re.match(r"\d{4}-\d{2}-\d{2}", text) else None


def _application_number(value: Any) -> str:
    text = re.sub(r"[\s,/]", "", _text(value)).upper()
    return text if re.fullmatch(r"\d{6,12}|PCT[A-Z]{2}\d{6,12}", text) else ""


def _bag(record: Mapping[str, Any], name: str) -> list[Mapping[str, Any]]:
    value = record.get(name)
    return [x for x in value if isinstance(x, Mapping)] if isinstance(value, list) else []


def _people(meta: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for inv in _bag(meta, "inventorBag"):
        name = _text(inv.get("inventorNameText")) or " ".join(
            x for x in (_text(inv.get("firstName")), _text(inv.get("lastName"))) if x)
        if name:
            out.append({"name": name, "role": "inventor", "source": PROVIDER})
    if not out and _text(meta.get("firstInventorName")):
        out.append({"name": _text(meta["firstInventorName"]), "role": "inventor", "source": PROVIDER,
                    "note": "Only the first-named inventor was supplied."})
    return out


def _applicants(meta: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = [{"name": _text(a.get("applicantNameText")), "role": "applicant", "source": PROVIDER}
           for a in _bag(meta, "applicantBag") if _text(a.get("applicantNameText"))]
    if not out and _text(meta.get("firstApplicantName")):
        out.append({"name": _text(meta["firstApplicantName"]), "role": "applicant", "source": PROVIDER,
                    "note": "Only the first-named applicant was supplied."})
    return out


def _continuity(row: Mapping[str, Any]) -> list[dict[str, Any]]:
    links = []
    for relation, bag, own_key, other_key in (
            ("parent", "parentContinuityBag", "childApplicationNumberText", "parentApplicationNumberText"),
            ("child", "childContinuityBag", "parentApplicationNumberText", "childApplicationNumberText")):
        for link in _bag(row, bag):
            other = _application_number(link.get(other_key))
            if not other:
                continue
            links.append({
                "relation": relation, "application_number": other,
                "relationship": _text(link.get("claimParentageTypeCodeDescriptionText")) or "unknown",
                "relationship_code": _text(link.get("claimParentageTypeCode")) or None,
                "filing_date": _date(link.get(f"{relation}ApplicationFilingDate")),
                "patent_number": _text(link.get(f"{relation}PatentNumber")) or None,
                "reported_status": _text(link.get(f"{relation}ApplicationStatusDescriptionText")) or None,
                "origin": "source_declared", "verification": "source_declared_unverified"})
    return links


def _document_status(patent_number: str, grant_date: str | None) -> str:
    if patent_number and grant_date:
        return "granted_patent"
    if not patent_number and not grant_date:
        return "patent_application"
    return "unknown_document_status"


def _odp_item(row: Mapping[str, Any], query: str, *, retrieved_at: str,
              request_id: str) -> UnifiedResearchItem | None:
    meta = row.get("applicationMetaData")
    meta = meta if isinstance(meta, Mapping) else {}
    app_no = _application_number(row.get("applicationNumberText") or meta.get("applicationNumberText"))
    title = _text(meta.get("inventionTitle"))
    if not app_no or not title:
        return None
    raw_patent = _text(meta.get("patentNumber"))
    grant_date = _date(meta.get("grantDate"))
    doc_status = _document_status(raw_patent, grant_date)
    identifiers = {"application_number": app_no}
    patent_norm = normalize_patent_number(raw_patent, jurisdiction="US") if raw_patent else {}
    if doc_status == "granted_patent" and patent_norm:
        identifiers["patent_number"] = patent_norm["normalized"]
    pub_norm = normalize_patent_number(meta.get("earliestPublicationNumber"), jurisdiction="US")
    if pub_norm:
        identifiers["publication_number"] = pub_norm["normalized"]
    status_text = _text(meta.get("applicationStatusDescriptionText"))
    reported_status = None
    if status_text or _text(meta.get("applicationStatusCode")):
        reported_status = {"text": status_text or None, "code": _text(meta.get("applicationStatusCode")) or None,
                           "date": _date(meta.get("applicationStatusDate")), "label": REPORTED_STATUS_LABEL}
    cpcs = meta.get("cpcClassificationBag")
    cpcs = sorted({" ".join(_text(c).split()) for c in cpcs if _text(c)}) if isinstance(cpcs, list) else []
    continuity = _continuity(row)
    record = {
        "record_id": stable_record_id("patents_ip", "USPTO", {"application_number": app_no}, title),
        "record_type": doc_status, "title": title, "summary": "",
        "identifiers": identifiers, "people": _people(meta), "organizations": _applicants(meta),
        "dates": {"filed": _date(meta.get("filingDate")),
                  "granted": grant_date if doc_status == "granted_patent" else None,
                  "published": _date(meta.get("earliestPublicationDate")), "priority": None},
        "classifications": cpcs,
        # API record URL at the source of truth (needs the ODP key to open).
        "source_url": f"{ODP_RECORD_ENDPOINT}{app_no}",
        "access_status": classify_access(has_abstract=False)["status"],
        "license_status": classify_licence([], source="USPTO ODP file wrapper record")["status"],
        "license_evidence": classify_licence([], source="USPTO ODP file wrapper record"),
        "provenance": {**provenance(PROVIDER, ODP_SEARCH_ENDPOINT, retrieved_at=retrieved_at,
                                    native_id=app_no, query=query),
                       "request_identifier": request_id or None},
        "verification": {"identifier": "application_number_from_uspto_odp", "status": "registry_record_retrieved"},
        "extension": {
            "kind": "patent", "jurisdiction": "US", "document_status": doc_status,
            "document_status_basis": ("source states patent number and grant date" if doc_status == "granted_patent"
                                      else "source states neither patent number nor grant date"
                                      if doc_status == "patent_application"
                                      else "source states only one of patent number and grant date"),
            "reported_patent_number": raw_patent or None,
            "application_type": _text(meta.get("applicationTypeLabelName")) or _text(meta.get("applicationTypeCode")) or "unknown",
            "publication_categories": [c for c in (meta.get("publicationCategoryBag") or []) if isinstance(c, str)]
                                      if isinstance(meta.get("publicationCategoryBag"), list) else [],
            "effective_filing_date": _date(meta.get("effectiveFilingDate")),
            "legal_status": LEGAL_STATUS_NOT_ASSESSED,
            "legal_status_note": "Not assessed. Requires an authoritative register lookup and professional advice.",
            "reported_application_status": reported_status,
            "continuity": continuity,
            "continuity_note": ("Parent/child applications as declared by ODP; not a patent family."
                                if continuity else "ODP returned no continuity data for this record."),
            "family_id": None, "family_note": "ODP file wrapper search does not return a patent family identifier.",
            "claims": None, "claims_note": "Claims are not requested from the search endpoint.",
            "priority_date": None},
    }
    return UnifiedResearchItem.from_native(record, facet="patents_ip", provider=PROVIDER)


def parse_odp_response(data: Any, query: str, *, retrieved_at: str | None = None) -> list[UnifiedResearchItem]:
    """Normalise a 200 search body; raise ``MalformedProviderResponse`` rather than guess."""
    if not isinstance(data, Mapping):
        raise MalformedProviderResponse("USPTO ODP returned a response that is not a JSON object.")
    rows = data.get("patentFileWrapperDataBag")
    count = data.get("count", data.get("totalNumFound"))
    if rows is None and count is None:
        raise MalformedProviderResponse("USPTO ODP response has neither records nor a result count.")
    if rows is None:
        rows = []
    if not isinstance(rows, list) or (count is not None and (isinstance(count, bool) or not isinstance(count, int))):
        raise MalformedProviderResponse("USPTO ODP response has an unexpected structure.")
    if not rows:
        if count:
            raise MalformedProviderResponse("USPTO ODP reported matches but returned no records.")
        return []  # a real, well-formed empty answer
    stamp = retrieved_at or provenance(PROVIDER, ODP_SEARCH_ENDPOINT)["retrieved_at"]
    request_id = _text(data.get("requestIdentifier"))
    items = [i for i in (_odp_item(r, query, retrieved_at=stamp, request_id=request_id)
                         for r in rows if isinstance(r, Mapping)) if i]
    if not items:
        raise MalformedProviderResponse("USPTO ODP returned records without an application number or title.")
    return items


def search_uspto_odp(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    params = build_odp_params(query, per_page)
    data = _transport._get(ODP_SEARCH_ENDPOINT, params, credential=CREDENTIAL_PROFILE, credential_required=True)
    return parse_odp_response(data, params["q"])


# ---- patent drawings (separate capability; listing only, nothing is downloaded)
#
# ODP lists an application's file-wrapper documents at
# ``GET /api/v1/patent/applications/{applicationNumberText}/documents``. The drawings are the
# document with code ``DRW``; each listed document carries download options (PDF and others)
# with a URL on the API host. This only locates drawings so the evidence layer can say where
# they are; downloading them and any visual comparison are separate steps that are not done here.
DRAWING_DOCUMENT_CODE = "DRW"
_ALLOWED_DOWNLOAD_HOSTS = frozenset({"api.uspto.gov"})


def documents_endpoint(application_number: str) -> str:
    number = re.sub(r"[^0-9A-Za-z]", "", str(application_number or ""))
    if not number:
        raise ValueError("An application number is required to list documents.")
    return f"{ODP_RECORD_ENDPOINT}{number}/documents"


def parse_drawing_documents(data: Any) -> list[dict[str, Any]]:
    """Drawings documents (code DRW) with their download hosts; raise rather than guess."""
    from urllib.parse import urlsplit
    if not isinstance(data, Mapping):
        raise MalformedProviderResponse("USPTO ODP document list is not a JSON object.")
    bag = data.get("documentBag")
    if not isinstance(bag, list):
        raise MalformedProviderResponse("USPTO ODP document list has no documentBag.")
    out: list[dict[str, Any]] = []
    for doc in bag:
        if not isinstance(doc, Mapping) or _text(doc.get("documentCode")).upper() != DRAWING_DOCUMENT_CODE:
            continue
        hosts, formats = set(), []
        for option in doc.get("downloadOptionBag") or []:
            if not isinstance(option, Mapping):
                continue
            parts = urlsplit(_text(option.get("downloadUrl")))
            if parts.scheme == "https" and parts.hostname in _ALLOWED_DOWNLOAD_HOSTS:
                hosts.add(parts.hostname)
                formats.append(_text(option.get("mimeTypeIdentifier")) or "unknown")
        out.append({"document_identifier": _text(doc.get("documentIdentifier")),
                    "official_date": _date(doc.get("officialDate")),
                    "description": _text(doc.get("documentCodeDescriptionText")),
                    "formats": formats, "download_hosts": sorted(hosts)})
    return out


def list_drawing_documents(application_number: str) -> list[dict[str, Any]]:
    data = _transport._get(documents_endpoint(application_number), None, credential=CREDENTIAL_PROFILE,
                           credential_required=True)
    return parse_drawing_documents(data)
