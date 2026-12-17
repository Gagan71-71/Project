"""Additional patent and IP discovery: EPO OPS, Lens.org patents and OpenCorporates.

Each adapter keeps the same identity rules as the USPTO ODP adapter:

* the publication number with its kind code identifies a patent document; an
  application publication (A1, A2, ...) is never merged with a grant (B1, B2);
* a patent family identifier is kept only when the source states it, and is
  marked source-declared; no family is inferred;
* legal status is never assessed here. Where a source reports a status it is
  passed on as that source's statement, not as a legal-status finding;
* drawings are not fetched by these search adapters. Drawing access is a
  separate, separately reported capability (docs/PATENT_DATA_SOURCES.md).

OpenCorporates is a company register aggregator. It is listed in this facet to
resolve applicants and assignees to registered companies; it never asserts who
owns a patent.

Credentials are attached by the transport profiles ``epo_ops`` (OAuth client
credentials), ``lens`` and ``opencorporates``. This module never reads them.
"""
from __future__ import annotations

from typing import Any, Mapping
import re
import xml.etree.ElementTree as ET

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .schema import classify_access, classify_licence, normalize_patent_number, provenance, stable_record_id

EPO_PROVIDER = "EPO OPS"
LENS_PROVIDER = "Lens.org Patents"
OPENCORPORATES_PROVIDER = "OpenCorporates"

EPO_SEARCH_ENDPOINT = "https://ops.epo.org/3.2/rest-services/published-data/search/biblio"
LENS_PATENT_ENDPOINT = "https://api.lens.org/patent/search"
OPENCORPORATES_ENDPOINT = "https://api.opencorporates.com/v0.4/companies/search"

LEGAL_STATUS_NOT_ASSESSED = "unknown_not_assessed"
MAX_XML_BYTES = 4_000_000
_QUERY_SYNTAX = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/=<>]')
_NS = {"ops": "http://ops.epo.org", "ex": "http://www.epo.org/exchange"}


class MalformedProviderResponse(_transport.ProviderRequestError):
    """A 200 answer this adapter cannot interpret; reported as an error, never as zero results."""


def _text(value: Any) -> str:
    return "" if value is None or isinstance(value, (dict, list)) else " ".join(str(value).split())


def plain_terms(query: str) -> str:
    """Reduce a free-text question to plain terms so it cannot address fields or operators."""
    terms = " ".join(_QUERY_SYNTAX.sub(" ", str(query or "")).split())
    terms = " ".join(t for t in terms.split() if t.upper() not in {"AND", "OR", "NOT", "PROX", "TO", "ALL", "ANY"})
    if not terms:
        raise ValueError("Patent search needs a non-empty query.")
    return terms


def _ymd(value: Any) -> str | None:
    text = re.sub(r"\D", "", _text(value))
    return f"{text[:4]}-{text[4:6]}-{text[6:8]}" if len(text) >= 8 else None


def _kind_status(kind: str) -> str:
    if not kind:
        return "unknown_document_status"
    if kind[0] == "B" or kind in {"C1", "C2", "E", "S", "S1"}:
        return "granted_patent_per_kind_code"
    if kind[0] == "A":
        return "application_publication_per_kind_code"
    return "unknown_document_status"


def _patent_record(*, provider: str, endpoint: str, query: str, jurisdiction: str, number: str, kind: str,
                   title: str, abstract: str, published: str | None, application: Mapping[str, Any],
                   family_id: str, inventors: list[str], applicants: list[str], classifications: list[str],
                   url: str, native_id: str, reported_status: str | None = None,
                   extra: dict[str, Any] | None = None) -> UnifiedResearchItem | None:
    norm = normalize_patent_number(f"{jurisdiction}{number}{kind}")
    if not norm or not title:
        return None
    identifiers = {"publication_number": norm["normalized"]}
    if application.get("number"):
        identifiers["application_number"] = f"{application.get('jurisdiction') or jurisdiction}{application['number']}"
    status = _kind_status(norm["kind_code"])
    licence = classify_licence([], source=f"{provider} bibliographic record")
    record = {
        "record_id": stable_record_id("patents_ip", "patent_publication", {"publication_number": norm["normalized"]}, title),
        "record_type": status, "title": title, "summary": abstract, "identifiers": identifiers,
        "people": [{"name": n, "role": "inventor", "source": provider} for n in inventors],
        "organizations": [{"name": n, "role": "applicant", "source": provider} for n in applicants],
        "dates": {"published": published, "filed": application.get("date"), "granted": None, "priority": None},
        "classifications": classifications, "source_url": url,
        "access_status": classify_access(has_abstract=bool(abstract))["status"],
        "license_status": licence["status"], "license_evidence": licence,
        "provenance": provenance(provider, endpoint, native_id=native_id, query=query),
        "verification": {"status": "registry_record_retrieved" if provider == EPO_PROVIDER else "mirror_record_retrieved",
                         "identifier": "publication_number_with_kind_code"},
        "extension": {"kind": "patent", "jurisdiction": norm["jurisdiction"], "kind_code": norm["kind_code"],
                      "document_status": status,
                      "document_status_basis": "Derived from the kind code the source states; not a legal-status finding.",
                      "family_id": family_id or None,
                      "family_origin": "source_declared" if family_id else None,
                      "legal_status": LEGAL_STATUS_NOT_ASSESSED,
                      "reported_status": reported_status,
                      "legal_status_note": "Not assessed. Requires an authoritative register lookup and professional advice.",
                      "drawings": None, "drawings_note": "Drawings are not fetched by the search adapter.",
                      "claims": None, **(extra or {})},
    }
    return UnifiedResearchItem.from_native(record, facet="patents_ip", provider=provider)


# ---------------------------------------------------------------------------
# EPO Open Patent Services (XML)
# ---------------------------------------------------------------------------

def _safe_xml(xml_text: str) -> ET.Element:
    if not isinstance(xml_text, str) or len(xml_text) > MAX_XML_BYTES:
        raise MalformedProviderResponse("EPO OPS returned an unexpected or oversized body.")
    head = xml_text[:4096].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in xml_text.upper():
        raise MalformedProviderResponse("EPO OPS response declares a DTD or entities; refused.")
    try:
        return ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise MalformedProviderResponse("EPO OPS returned XML that could not be parsed.") from exc


def _docdb(parent: ET.Element | None) -> dict[str, str]:
    if parent is None:
        return {}
    for doc in parent.findall("ex:document-id", _NS):
        if doc.get("document-id-type") == "docdb":
            return {"jurisdiction": _text(doc.findtext("ex:country", "", _NS)),
                    "number": _text(doc.findtext("ex:doc-number", "", _NS)),
                    "kind": _text(doc.findtext("ex:kind", "", _NS)),
                    "date": _ymd(doc.findtext("ex:date", "", _NS)) or ""}
    return {}


def _names(parent: ET.Element | None, tag: str) -> list[str]:
    if parent is None:
        return []
    seen, out = set(), []
    # Prefer the "original" data format; fall back to epodoc if that is all there is.
    for fmt in ("original", "epodoc"):
        for node in parent.findall(f"ex:{tag}", _NS):
            if node.get("data-format") != fmt:
                continue
            name = _text(node.findtext(f"ex:{tag}-name/ex:name", "", _NS)).strip(" ,")
            if name and name.lower() not in seen:
                seen.add(name.lower())
                out.append(name)
        if out:
            break
    return out


def parse_epo_search(xml_text: str, query: str) -> list[UnifiedResearchItem]:
    root = _safe_xml(xml_text)
    search = root.find("ops:biblio-search", _NS)
    if search is None:
        raise MalformedProviderResponse("EPO OPS response has no biblio-search element.")
    total = search.get("total-result-count")
    docs = search.findall("ops:search-result/ex:exchange-documents/ex:exchange-document", _NS)
    if not docs:
        if total not in (None, "0"):
            raise MalformedProviderResponse("EPO OPS reported matches but returned no documents.")
        return []
    out = []
    for doc in docs:
        biblio = doc.find("ex:bibliographic-data", _NS)
        if biblio is None:
            continue
        pub = _docdb(biblio.find("ex:publication-reference", _NS))
        app = _docdb(biblio.find("ex:application-reference", _NS))
        titles = {t.get("lang", ""): _text("".join(t.itertext())) for t in biblio.findall("ex:invention-title", _NS)}
        title = titles.get("en") or next(iter(titles.values()), "")
        abstracts = {a.get("lang", ""): _text(" ".join(a.itertext())) for a in doc.findall("ex:abstract", _NS)}
        parties = biblio.find("ex:parties", _NS)
        cpcs = sorted({_text("".join(c.itertext())) for c in biblio.findall(
            "ex:patent-classifications/ex:patent-classification/ex:classification-scheme", _NS)} - {""})
        jurisdiction = pub.get("jurisdiction") or _text(doc.get("country"))
        number = pub.get("number") or _text(doc.get("doc-number"))
        kind = pub.get("kind") or _text(doc.get("kind"))
        item = _patent_record(
            provider=EPO_PROVIDER, endpoint=EPO_SEARCH_ENDPOINT, query=query, jurisdiction=jurisdiction,
            number=number, kind=kind, title=title, abstract=abstracts.get("en") or next(iter(abstracts.values()), ""),
            published=pub.get("date") or None,
            application={"jurisdiction": app.get("jurisdiction"), "number": app.get("number"), "date": app.get("date") or None},
            family_id=_text(doc.get("family-id")),
            inventors=_names(parties.find("ex:inventors", _NS) if parties is not None else None, "inventor"),
            applicants=_names(parties.find("ex:applicants", _NS) if parties is not None else None, "applicant"),
            classifications=cpcs,
            url=f"https://worldwide.espacenet.com/patent/search?q=pn%3D{jurisdiction}{number}{kind}",
            native_id=f"{jurisdiction}.{number}.{kind}", extra={"title_languages": sorted(k for k in titles if k)})
        if item:
            out.append(item)
    return out


def search_epo_ops(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    terms = plain_terms(query)
    size = max(1, min(int(per_page), 100))
    params = {"q": f'txt all "{terms}"', "Range": f"1-{size}"}
    text = _transport._get_text(EPO_SEARCH_ENDPOINT, params, credential="epo_ops", credential_required=True)
    return parse_epo_search(text, terms)


# ---------------------------------------------------------------------------
# Lens.org patent API
# ---------------------------------------------------------------------------

def _lens_text(entries: Any) -> str:
    if isinstance(entries, list):
        english = [e for e in entries if isinstance(e, Mapping) and str(e.get("lang", "")).lower() == "en"]
        for e in english or entries:
            if isinstance(e, Mapping) and _text(e.get("text")):
                return _text(e["text"])
    return ""


def _lens_names(parties: Mapping[str, Any], key: str) -> list[str]:
    out = []
    for p in parties.get(key) or []:
        if isinstance(p, Mapping):
            name = _text((p.get("extracted_name") or {}).get("value") if isinstance(p.get("extracted_name"), Mapping) else "")
            if name:
                out.append(name)
    return out


def parse_lens_patents(data: Any, query: str) -> list[UnifiedResearchItem]:
    if not isinstance(data, Mapping) or not isinstance(data.get("data"), list):
        raise MalformedProviderResponse("Lens response has no 'data' list.")
    out = []
    for row in data["data"]:
        if not isinstance(row, Mapping):
            continue
        biblio = row.get("biblio") if isinstance(row.get("biblio"), Mapping) else {}
        parties = biblio.get("parties") if isinstance(biblio.get("parties"), Mapping) else {}
        app_ref = biblio.get("application_reference") if isinstance(biblio.get("application_reference"), Mapping) else {}
        families = row.get("families") if isinstance(row.get("families"), Mapping) else {}
        simple = families.get("simple_family") if isinstance(families.get("simple_family"), Mapping) else {}
        legal = row.get("legal_status") if isinstance(row.get("legal_status"), Mapping) else {}
        lens_id = _text(row.get("lens_id"))
        item = _patent_record(
            provider=LENS_PROVIDER, endpoint=LENS_PATENT_ENDPOINT, query=query,
            jurisdiction=_text(row.get("jurisdiction")), number=_text(row.get("doc_number")), kind=_text(row.get("kind")),
            title=_lens_text(biblio.get("invention_title")), abstract=_lens_text(row.get("abstract")),
            published=_text(row.get("date_published"))[:10] or None,
            application={"jurisdiction": _text(app_ref.get("jurisdiction")), "number": _text(app_ref.get("doc_number")),
                         "date": _text(app_ref.get("date"))[:10] or None},
            family_id=_text(simple.get("id")), inventors=_lens_names(parties, "inventors"),
            applicants=_lens_names(parties, "applicants"), classifications=[],
            url=f"https://www.lens.org/lens/patent/{lens_id}" if lens_id else "", native_id=lens_id,
            reported_status=_text(legal.get("patent_status")) or None,
            extra={"lens_id": lens_id or None,
                   "mirror_note": "Lens.org aggregates patent office data; it is not the issuing office."})
        if item:
            out.append(item)
    return out


def search_lens_patents(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    terms = plain_terms(query)
    params = {"query": terms, "size": max(1, min(int(per_page), 100))}
    return parse_lens_patents(_transport._get(LENS_PATENT_ENDPOINT, params, credential="lens",
                                              credential_required=True), terms)


# ---------------------------------------------------------------------------
# OpenCorporates (company register aggregation, for applicant/assignee resolution)
# ---------------------------------------------------------------------------

def parse_opencorporates(data: Any, query: str) -> list[UnifiedResearchItem]:
    results = data.get("results") if isinstance(data, Mapping) else None
    if not isinstance(results, Mapping) or not isinstance(results.get("companies"), list):
        raise MalformedProviderResponse("OpenCorporates response has no results.companies list.")
    out = []
    for wrapper in results["companies"]:
        company = wrapper.get("company") if isinstance(wrapper, Mapping) else None
        if not isinstance(company, Mapping):
            continue
        name, number, juris = (_text(company.get(k)) for k in ("name", "company_number", "jurisdiction_code"))
        if not name or not number or not juris:
            continue
        licence = classify_licence([], source="OpenCorporates company record")
        record = {
            "record_id": stable_record_id("patents_ip", OPENCORPORATES_PROVIDER, {"company": f"{juris}/{number}"}, name),
            "record_type": "company_registry_record", "title": name, "summary": "",
            "identifiers": {"company_number": number, "jurisdiction_code": juris},
            "dates": {"incorporated": _text(company.get("incorporation_date")) or None,
                      "dissolved": _text(company.get("dissolution_date")) or None},
            "source_url": _text(company.get("opencorporates_url")),
            "access_status": classify_access()["status"],
            "license_status": licence["status"], "license_evidence": licence,
            "provenance": provenance(OPENCORPORATES_PROVIDER, OPENCORPORATES_ENDPOINT, native_id=f"{juris}/{number}", query=query),
            "verification": {"status": "mirror_record_retrieved", "identifier": "company_number_and_jurisdiction"},
            "extension": {"kind": "company", "company_type": _text(company.get("company_type")) or "unknown",
                          "reported_status": _text(company.get("current_status")) or None,
                          "official_register_url": _text(company.get("registry_url")) or None,
                          "ownership_note": "A company record identifies a registered entity. It does not show that the entity owns any patent."},
        }
        out.append(UnifiedResearchItem.from_native(record, facet="patents_ip", provider=OPENCORPORATES_PROVIDER))
    return out


def search_opencorporates(query: str, per_page: int = 25) -> list[UnifiedResearchItem]:
    terms = plain_terms(query)
    params = {"q": terms, "per_page": max(1, min(int(per_page), 100))}
    return parse_opencorporates(_transport._get(OPENCORPORATES_ENDPOINT, params, credential="opencorporates",
                                                credential_required=True), terms)
