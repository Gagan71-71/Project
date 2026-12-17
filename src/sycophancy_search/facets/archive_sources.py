"""More primary sources: GovInfo, Chronicling America (loc.gov), SEC EDGAR,
Internet Archive, DocumentCloud and MuckRock.

Official government records and third-party copies are kept apart:

* GovInfo (GPO), Chronicling America at the Library of Congress and SEC EDGAR
  are the issuing or official custodial body for the records they return, so
  their records are ``registry_record_retrieved``;
* Internet Archive, DocumentCloud and MuckRock host copies that someone else
  uploaded or requested. Their records are ``mirror_record_retrieved`` with the
  source class ``third_party_archive_copy`` (or ``foia_request_record``), and
  the copy is never presented as the official record. Who says the copy came
  from where is kept as that host's statement.

Each record keeps the official identifier the source states (GovInfo package
ID, LCCN and issue date, SEC accession number, archive item ID), its dates, a
permanent URL and a page reference where the source gives one.

Internet Archive file downloads are served from per-item data nodes whose host
names cannot be listed exactly, so only search and metadata are used here; the
download itself is reported as unavailable through the egress allowlist rather
than allowed through a wildcard.
"""
from __future__ import annotations

from typing import Any, Mapping
import re

from .. import providers as _transport
from ..unified_research_item import UnifiedResearchItem
from .primary_sources import _primary_item

GOVINFO_PROVIDER = "GovInfo"
CHRONAM_PROVIDER = "Chronicling America (Library of Congress)"
SEC_PROVIDER = "SEC EDGAR"
IA_PROVIDER = "Internet Archive"
DOCUMENTCLOUD_PROVIDER = "DocumentCloud"
MUCKROCK_PROVIDER = "MuckRock"

GOVINFO_SEARCH_ENDPOINT = "https://api.govinfo.gov/search"
CHRONAM_ENDPOINT = "https://www.loc.gov/collections/chronicling-america/"
SEC_TICKERS_ENDPOINT = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS_ENDPOINT = "https://data.sec.gov/submissions/"
IA_SEARCH_ENDPOINT = "https://archive.org/advancedsearch.php"
DOCUMENTCLOUD_ENDPOINT = "https://api.www.documentcloud.org/api/documents/search/"
MUCKROCK_ENDPOINT = "https://www.muckrock.com/api_v1/foia/"

_QUERY_SYNTAX = re.compile(r'[+\-&|!(){}\[\]^"~*?:\\/=<>]')
_THIRD_PARTY = "third_party_archive_copy"


class MalformedProviderResponse(_transport.ProviderRequestError):
    """A 200 answer this adapter cannot interpret; reported as an error, never as zero results."""


def _text(value: Any) -> str:
    if isinstance(value, list):
        value = value[0] if value and not isinstance(value[0], (dict, list)) else ""
    return "" if value is None or isinstance(value, dict) else " ".join(str(value).split())


def _plain(query: str) -> str:
    terms = " ".join(_QUERY_SYNTAX.sub(" ", str(query or "")).split())
    terms = " ".join(t for t in terms.split() if t.upper() not in {"AND", "OR", "NOT", "TO"})
    if not terms:
        raise ValueError("Search needs a non-empty query.")
    return terms


def _list(data: Any, *path: str, provider: str) -> list[Any]:
    node = data
    for key in path:
        if not isinstance(node, Mapping):
            raise MalformedProviderResponse(f"{provider} response is missing '{'.'.join(path)}'.")
        node = node.get(key)
    if not isinstance(node, list):
        raise MalformedProviderResponse(f"{provider} response has no '{'.'.join(path)}' list.")
    return node


# ---------------------------------------------------------------------------
# GovInfo (US Government Publishing Office)
# ---------------------------------------------------------------------------

def parse_govinfo(data: Any, query: str) -> list[UnifiedResearchItem]:
    out = []
    for row in _list(data, "results", provider=GOVINFO_PROVIDER):
        if not isinstance(row, Mapping):
            continue
        package = _text(row.get("packageId"))
        granule = _text(row.get("granuleId"))
        if not package:
            continue
        download = row.get("download") if isinstance(row.get("download"), Mapping) else {}
        authors = [a for a in (row.get("governmentAuthor") or []) if isinstance(a, str)]
        details = f"https://www.govinfo.gov/app/details/{package}" + (f"/{granule}" if granule else "")
        identifiers = {"document_id": f"GOVINFO {package}" + (f"/{granule}" if granule else "")}
        item = _primary_item(
            provider=GOVINFO_PROVIDER, endpoint=GOVINFO_SEARCH_ENDPOINT, query=query, native_id=granule or package,
            title=_text(row.get("title")), summary="", identifiers=identifiers,
            publisher="; ".join(authors) or "U.S. Government Publishing Office",
            dates={"issued": _text(row.get("dateIssued")) or None, "last_modified": _text(row.get("lastModified")) or None},
            url=details, source_class="official_government_publication", verification="registry_record_retrieved",
            locator={"package_id": package, "granule_id": granule or None,
                     "collection": _text(row.get("collectionCode")) or None,
                     "pdf_url": _text(download.get("pdfLink")) or None,
                     "text_url": _text(download.get("txtLink")) or None},
            extra={"custodian": "U.S. Government Publishing Office (official)"})
        if item:
            out.append(item)
    return out


def search_govinfo(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    body = {"query": terms, "pageSize": max(1, min(int(per_page), 100)), "offsetMark": "*",
            "sorts": [{"field": "score", "sortOrder": "DESC"}]}
    return parse_govinfo(_transport._post_json(GOVINFO_SEARCH_ENDPOINT, body, credential="govinfo",
                                               credential_required=False), terms)


# ---------------------------------------------------------------------------
# Chronicling America through the loc.gov API (the legacy chroniclingamerica API was retired)
# ---------------------------------------------------------------------------

def parse_chronam(data: Any, query: str) -> list[UnifiedResearchItem]:
    out = []
    for row in _list(data, "results", provider=CHRONAM_PROVIDER):
        if not isinstance(row, Mapping):
            continue
        rid = _text(row.get("id"))
        url = _text(row.get("url")) or rid
        if url.startswith("http://"):
            url = "https://" + url[len("http://"):]
        lccn = _text(row.get("number_lccn"))
        if not rid:
            continue
        page = _text(row.get("page")) or None
        item = _primary_item(
            provider=CHRONAM_PROVIDER, endpoint=CHRONAM_ENDPOINT, query=query, native_id=rid,
            title=_text(row.get("title")), summary=_text(row.get("description")),
            identifiers={"document_id": rid} | ({"lccn": lccn} if lccn else {}),
            publisher="Library of Congress (Chronicling America)",
            dates={"issued": _text(row.get("date")) or None}, url=url,
            source_class="historical_newspaper_page", verification="registry_record_retrieved",
            locator={"resource_id": rid, "lccn": lccn or None, "page": page,
                     "location": [x for x in row.get("location") or [] if isinstance(x, str)][:5]},
            extra={"custodian": "Library of Congress",
                   "content_note": "Newspaper text is OCR from page images; check the page image before quoting."})
        if item:
            out.append(item)
    return out


def search_chronicling_america(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    params = {"q": terms, "fo": "json", "c": max(1, min(int(per_page), 100)), "dl": "page",
              "at": "results,pagination"}
    # loc.gov search answers slowly; one cloud run timed out at the default 25 s.
    return parse_chronam(_transport._get(CHRONAM_ENDPOINT, params, timeout=45), terms)


# ---------------------------------------------------------------------------
# SEC EDGAR (company lookup, then the company's recent filings)
# ---------------------------------------------------------------------------

def match_sec_companies(tickers: Any, query: str, limit: int = 3) -> list[dict[str, Any]]:
    if not isinstance(tickers, Mapping):
        raise MalformedProviderResponse("SEC company list is not a JSON object.")
    q = query.strip().lower()
    exact, partial = [], []
    for row in tickers.values():
        if not isinstance(row, Mapping):
            continue
        cik, name, ticker = row.get("cik_str"), _text(row.get("title")), _text(row.get("ticker"))
        if not isinstance(cik, int) or not name:
            continue
        entry = {"cik": cik, "name": name, "ticker": ticker}
        if q in {name.lower(), ticker.lower()}:
            exact.append(entry)
        elif all(word in name.lower() for word in q.split()):
            partial.append(entry)
    return (exact + partial)[:limit]


def parse_sec_submissions(data: Any, query: str, *, limit: int) -> list[UnifiedResearchItem]:
    recent = _list(data, "filings", "recent", "accessionNumber", provider=SEC_PROVIDER)
    filings = data["filings"]["recent"]
    cik = data.get("cik")
    name = _text(data.get("name"))
    try:
        cik_int = int(str(cik))
    except (TypeError, ValueError) as exc:
        raise MalformedProviderResponse("SEC submissions response has no CIK.") from exc

    def col(key: str, i: int) -> str:
        values = filings.get(key)
        return _text(values[i]) if isinstance(values, list) and i < len(values) else ""

    out = []
    for i, accession in enumerate(recent[:limit]):
        accession = _text(accession)
        if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
            continue
        form, primary = col("form", i), col("primaryDocument", i)
        folder = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession.replace('-', '')}/"
        item = _primary_item(
            provider=SEC_PROVIDER, endpoint=SEC_SUBMISSIONS_ENDPOINT, query=query, native_id=accession,
            title=f"{name} {form} filed {col('filingDate', i)}".strip(), summary=col("primaryDocDescription", i),
            identifiers={"document_id": f"SEC {accession}", "cik": str(cik_int)}, publisher=name,
            dates={"filed": col("filingDate", i) or None, "report_period": col("reportDate", i) or None},
            url=folder + primary if primary else folder, source_class="company_disclosure",
            verification="registry_record_retrieved",
            locator={"accession_number": accession, "form": form, "primary_document": primary or None,
                     "filing_index": folder},
            extra={"custodian": "U.S. Securities and Exchange Commission (official)",
                   "disclosure_note": "Filed by the company; the SEC does not verify its content."})
        if item:
            out.append(item)
    return out


def search_sec_edgar(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    tickers = _transport._get(SEC_TICKERS_ENDPOINT, credential="sec_edgar", credential_required=True)
    companies = match_sec_companies(tickers, terms)
    out: list[UnifiedResearchItem] = []
    per_company = max(1, int(per_page) // max(1, len(companies))) if companies else 0
    for company in companies:
        data = _transport._get(f"{SEC_SUBMISSIONS_ENDPOINT}CIK{company['cik']:010d}.json",
                               credential="sec_edgar", credential_required=True)
        out.extend(parse_sec_submissions(data, terms, limit=per_company))
    return out


# ---------------------------------------------------------------------------
# Third-party archives: Internet Archive, DocumentCloud, MuckRock
# ---------------------------------------------------------------------------

def parse_internet_archive(data: Any, query: str) -> list[UnifiedResearchItem]:
    out = []
    for row in _list(data, "response", "docs", provider=IA_PROVIDER):
        if not isinstance(row, Mapping):
            continue
        ident = _text(row.get("identifier"))
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", ident):
            continue
        licence = _text(row.get("licenseurl"))
        item = _primary_item(
            provider=IA_PROVIDER, endpoint=IA_SEARCH_ENDPOINT, query=query, native_id=ident,
            title=_text(row.get("title")), summary=_text(row.get("description"))[:2000],
            identifiers={"document_id": f"IA {ident}"}, publisher=_text(row.get("creator")),
            dates={"issued": _text(row.get("date")) or None}, url=f"https://archive.org/details/{ident}",
            source_class=_THIRD_PARTY, verification="mirror_record_retrieved",
            locator={"item_identifier": ident, "mediatype": _text(row.get("mediatype")) or None,
                     "metadata_url": f"https://archive.org/metadata/{ident}"},
            extra={"mirror_note": "Internet Archive holds a copy uploaded by a third party; it is not the issuing body.",
                   "download_note": "File downloads are served from archive data nodes that are not on the egress allowlist."},
            licence_entries=[{"uri": licence}] if licence else [])
        if item:
            out.append(item)
    return out


def search_internet_archive(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    params = {"q": terms, "fl[]": ["identifier", "title", "description", "date", "mediatype", "creator", "licenseurl"],
              "rows": max(1, min(int(per_page), 100)), "page": 1, "output": "json"}
    return parse_internet_archive(_transport._get(IA_SEARCH_ENDPOINT, params), terms)


def parse_documentcloud(data: Any, query: str) -> list[UnifiedResearchItem]:
    out = []
    for row in _list(data, "results", provider=DOCUMENTCLOUD_PROVIDER):
        if not isinstance(row, Mapping) or _text(row.get("access")) not in {"", "public"}:
            continue
        doc_id, slug = _text(row.get("id")), _text(row.get("slug"))
        if not doc_id.isdigit():
            continue
        url = _text(row.get("canonical_url")) or f"https://www.documentcloud.org/documents/{doc_id}-{slug}"
        item = _primary_item(
            provider=DOCUMENTCLOUD_PROVIDER, endpoint=DOCUMENTCLOUD_ENDPOINT, query=query, native_id=doc_id,
            title=_text(row.get("title")), summary=_text(row.get("description")),
            identifiers={"document_id": f"DC {doc_id}"},
            publisher=_text(row.get("source")) or "unknown (uploader did not state a source)",
            dates={"uploaded": _text(row.get("created_at")) or None, "published": _text(row.get("publish_at")) or None},
            url=url, source_class=_THIRD_PARTY, verification="mirror_record_retrieved",
            locator={"document_id": doc_id, "page_count": row.get("page_count") if isinstance(row.get("page_count"), int) else None},
            extra={"mirror_note": "DocumentCloud hosts documents uploaded by newsrooms and researchers; the stated source is the uploader's statement.",
                   "uploader_stated_source": _text(row.get("source")) or None})
        if item:
            out.append(item)
    return out


def search_documentcloud(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    params = {"q": terms, "per_page": max(1, min(int(per_page), 25)), "format": "json"}
    return parse_documentcloud(_transport._get(DOCUMENTCLOUD_ENDPOINT, params), terms)


def parse_muckrock(data: Any, query: str) -> list[UnifiedResearchItem]:
    out = []
    for row in _list(data, "results", provider=MUCKROCK_PROVIDER):
        if not isinstance(row, Mapping):
            continue
        rid = _text(row.get("id"))
        if not rid.isdigit():
            continue
        path = _text(row.get("absolute_url"))
        url = f"https://www.muckrock.com{path}" if path.startswith("/") else f"https://www.muckrock.com/foi/view/{rid}/"
        item = _primary_item(
            provider=MUCKROCK_PROVIDER, endpoint=MUCKROCK_ENDPOINT, query=query, native_id=rid,
            title=_text(row.get("title")), summary="", identifiers={"foia_id": f"MUCKROCK {rid}"},
            publisher=f"agency id {_text(row.get('agency'))}" if _text(row.get("agency")) else "",
            dates={"submitted": _text(row.get("date_submitted")) or None, "done": _text(row.get("date_done")) or None},
            url=url, source_class="foia_request_record", verification="mirror_record_retrieved",
            locator={"request_id": rid, "status": _text(row.get("status")) or None,
                     "tracking_id": _text(row.get("tracking_id")) or None},
            extra={"mirror_note": "MuckRock tracks a public records request and the files an agency released; the agency is the issuer."})
        if item:
            out.append(item)
    return out


def search_muckrock(query: str, per_page: int = 20) -> list[UnifiedResearchItem]:
    terms = _plain(query)
    params = {"format": "json", "title": terms, "page_size": max(1, min(int(per_page), 50))}
    return parse_muckrock(_transport._get(MUCKROCK_ENDPOINT, params, credential="muckrock",
                                          credential_required=False), terms)
