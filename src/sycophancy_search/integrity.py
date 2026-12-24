"""Fail-closed scholarly identity and provenance gate.

Identifiers are verified against authoritative registries. HTTP reachability alone
never proves paper identity. Network/access failures are INCONCLUSIVE, not fake.
"""
from __future__ import annotations
import re
from urllib.parse import quote, urlparse
from .link_validation import clean_doi, title_similarity, request_status, redact_url
from .secure_egress import managed_get

REGISTRY_HOSTS={"api.crossref.org","api.datacite.org","api.openalex.org","api.semanticscholar.org",
                "export.arxiv.org","eutils.ncbi.nlm.nih.gov"}

ARXIV_RE=re.compile(r'^(?:\d{4}\.\d{4,5})(?:v\d+)?$',re.I)
PMID_RE=re.compile(r'^\d{1,9}$')
PMCID_RE=re.compile(r'^PMC\d+$',re.I)
OPENALEX_RE=re.compile(r'^(?:https://openalex\.org/)?W\d+$',re.I)
S2_RE=re.compile(r'^[0-9a-f]{40}$',re.I)

def classify_identifiers(record):
    raw={
      "doi":record.get("doi") or record.get("DOI"),
      "arxiv_id":record.get("arxiv_id") or record.get("arxiv") or record.get("eprint"),
      "pmid":record.get("pmid") or record.get("PMID"),
      "pmcid":record.get("pmcid") or record.get("PMCID"),
      "openalex_id":record.get("openalex_id"),
      "semantic_scholar_id":record.get("semantic_scholar_id") or record.get("corpus_id"),
    }
    out={}
    for k,v in raw.items():
        s=str(v or "").strip()
        if k=="doi": s=clean_doi(s)
        if k=="arxiv_id":
            s=re.sub(r'^https?://arxiv\.org/(abs|pdf)/','',s,flags=re.I).removesuffix(".pdf")
            s=re.sub(r'^arxiv:\s*','',s,flags=re.I)
        if k=="pmid": s=re.sub(r'^https?://pubmed\.ncbi\.nlm.nih.gov/|/$','',s,flags=re.I)
        if k=="pmcid": s=re.sub(r'^https?://www\.ncbi\.nlm.nih.gov/pmc/articles/|/$','',s,flags=re.I)
        if k=="openalex_id": s=s.rstrip("/").rsplit("/",1)[-1]
        out[k]={"value":s or None,"format_valid":(
          bool(re.match(r'^10\.\d{4,9}/\S+$',s,re.I)) if k=="doi" else
          bool(ARXIV_RE.match(s)) if k=="arxiv_id" else
          bool(PMID_RE.match(s)) if k=="pmid" else
          bool(PMCID_RE.match(s)) if k=="pmcid" else
          bool(OPENALEX_RE.match(s)) if k=="openalex_id" else
          bool(S2_RE.match(s)) if k=="semantic_scholar_id" else False)}
    return out

def _json_get(url, timeout):
    r=managed_get(url,allowed_hosts=REGISTRY_HOSTS,timeout=timeout,max_response_bytes=8_000_000)
    try:
        r.raise_for_status()
        return r.json()
    finally:r.close()

def verify_identifier(kind, value, expected_title="", timeout=12):
    value=str(value or "").strip()
    if not value: return {"status":"missing","identifier":None}
    try:
        if kind=="doi":
            doi=clean_doi(value)
            try:
                data=_json_get("https://api.crossref.org/works/"+quote(doi,safe="/"),timeout)
                msg=data.get("message",{}); actual=(msg.get("title") or [""])[0]
                agency="Crossref"
            except Exception as ce:
                # DOI agency routing avoids treating a non-Crossref DOI as invalid.
                agency_data=_json_get("https://api.crossref.org/works/"+quote(doi,safe="/")+"/agency",timeout)
                agency=(agency_data.get("message",{}).get("agency") or {}).get("id","")
                if agency=="datacite":
                    data=_json_get("https://api.datacite.org/dois/"+quote(doi,safe="/"),timeout)
                    attrs=data.get("data",{}).get("attributes",{})
                    actual=((attrs.get("titles") or [{}])[0]).get("title","")
                elif agency and agency != "crossref":
                    # A real agency this build cannot query is "not checked", not "fake".
                    return {"status": "inconclusive_network_or_registry_error", "identifier": value,
                            "registry": agency, "error": "unsupported_doi_agency"}
                else: raise ce
        elif kind=="arxiv_id":
            aid=value.removesuffix(".pdf")
            from requests import Request
            url=Request("GET","https://export.arxiv.org/api/query",params={"id_list":aid}).prepare().url
            r=managed_get(url,allowed_hosts=REGISTRY_HOSTS,timeout=timeout,max_response_bytes=8_000_000)
            try:r.raise_for_status(); xml=r.text
            finally:r.close()
            entries=re.findall(r'<entry>(.*?)</entry>',xml,re.S)
            if not entries: return {"status":"not_found","identifier":aid,"registry":"arXiv"}
            m=re.search(r'<title>(.*?)</title>',entries[0],re.S)
            actual=re.sub(r'\\s+',' ',m.group(1)).strip() if m else ""
            agency="arXiv"
        elif kind in ("pmid","pmcid"):
            db="pubmed" if kind=="pmid" else "pmc"
            data=_json_get("https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?db="+db+"&id="+quote(value)+"&retmode=json",timeout)
            result=data.get("result",{}); uid=result.get("uids",[])
            if not uid: return {"status":"not_found","identifier":value,"registry":"NCBI"}
            actual=result.get(uid[0],{}).get("title",""); agency="NCBI"
        elif kind=="openalex_id":
            oid=value if value.startswith("W") else value
            data=_json_get("https://api.openalex.org/works/"+quote(oid),timeout)
            actual=data.get("title",""); agency="OpenAlex"
        elif kind=="semantic_scholar_id":
            data=_json_get("https://api.semanticscholar.org/graph/v1/paper/"+quote(value),timeout)
            actual=data.get("title",""); agency="Semantic Scholar"
        else: return {"status":"unsupported_identifier_type","identifier":value}
        sim=title_similarity(expected_title,actual) if expected_title else 1.0
        if expected_title and sim < .88:
            return {"status":"title_mismatch","identifier":value,"registry":agency,
                    "registry_title":actual,"title_similarity":round(sim,3)}
        return {"status":"verified","identifier":value,"registry":agency,
                "registry_title":actual,"title_similarity":round(sim,3)}
    except Exception as exc:
        code=getattr(getattr(exc,"response",None),"status_code",None)
        if code==404: status="not_found"
        elif code in (401,403,429): status="blocked_or_rate_limited"
        else: status="inconclusive_network_or_registry_error"
        return {"status":status,"identifier":value,"http_status":code,"error":type(exc).__name__}

def _crossref_year(message):
    for field in ("published-print", "published-online", "issued", "created"):
        parts=((message.get(field) or {}).get("date-parts") or [])
        if parts and parts[0] and isinstance(parts[0][0], int):
            return parts[0][0]
    return None


def _crossref_years(message):
    """Every publication year Crossref records: online and print dates often differ."""
    years=set()
    for field in ("published-print", "published-online", "published", "issued"):
        parts=((message.get(field) or {}).get("date-parts") or [])
        if parts and parts[0] and isinstance(parts[0][0], int):
            years.add(parts[0][0])
    if not years and _crossref_year(message):
        years.add(_crossref_year(message))
    return years


def _update_notices(message):
    """Retraction, correction and concern notices Crossref records against this paper."""
    return [{"type": str(u.get("type") or ""), "doi": u.get("DOI")}
            for u in (message.get("updated-by") or []) if isinstance(u, dict)]


def _author_name(author):
    if isinstance(author, str):
        return " ".join(author.casefold().split())
    if not isinstance(author, dict):
        return ""
    return " ".join(" ".join(str(author.get(k) or "") for k in ("given", "family")).casefold().split())


def compare_crossref_metadata(record, message):
    """Compare available Crossref fields with retrieved publication metadata."""
    from .link_validation import title_similarity
    expected_title = str(record.get("title") or record.get("Paper") or "")
    titles = message.get("title") or []
    registered_title = str(titles[0] if titles else "")
    title_score = title_similarity(expected_title, registered_title) if expected_title and registered_title else None
    title_match = title_score >= 0.88 if title_score is not None else None
    expected_year = record.get("year") or record.get("publication_year")
    registered_year = _crossref_year(message)
    try:
        expected_year = int(expected_year) if expected_year not in (None, "") else None
    except (TypeError, ValueError):
        expected_year = None
    year_match = (expected_year in _crossref_years(message)) if expected_year and registered_year else None
    raw_authors = record.get("authors") or record.get("author") or []
    if isinstance(raw_authors, str):
        expected_authors = [x.strip() for x in re.split(r";|\\s+and\\s+", raw_authors) if x.strip()]
    elif isinstance(raw_authors, list):
        expected_authors = [str(x.get("name") or x.get("family") or x) if isinstance(x, dict) else str(x) for x in raw_authors]
    else:
        expected_authors = []
    registry_authors = [_author_name(x) for x in (message.get("author") or []) if _author_name(x)]
    supplied_names = [_author_name(x) for x in expected_authors if _author_name(x)]
    if supplied_names and registry_authors:
        # Compare surnames where the provider's display format differs.
        left = {x.split()[-1] for x in supplied_names if x.split()}
        right = {x.split()[-1] for x in registry_authors if x.split()}
        author_match = bool(left and right and (left == right or left.issubset(right) or right.issubset(left)))
    else:
        author_match = None
    available = [x for x in (title_match, year_match, author_match) if x is not None]
    consistency = "consistent" if available and all(available) else ("inconsistent" if any(x is False for x in available) else "not_assessed")
    return {
        "registry": "Crossref", "registered_title": registered_title,
        "title_similarity": round(title_score, 3) if title_score is not None else None,
        "registered_year": registered_year, "registered_years": sorted(_crossref_years(message)),
        "update_notices": _update_notices(message), "registered_authors": registry_authors,
        "doi_belongs_to_publication": title_match is True,
        "registered_title_match": title_match,
        "year_match": year_match, "authors_match": author_match,
        "consistency": consistency,
        "fields_not_compared": [name for name, value in (("year", year_match), ("authors", author_match)) if value is None],
    }


def verify_doi_metadata(record, timeout=12):
    """Always verify DOI registry identity against Crossref; unknown is not a pass."""
    from urllib.parse import quote
    doi = clean_doi(record.get("doi") or record.get("DOI"))
    if not doi:
        return {"status": "missing_doi", "doi_resolves": False, "consistency": "not_assessed"}
    try:
        data = _json_get("https://api.crossref.org/works/" + quote(doi, safe="/"), timeout)
        message = data.get("message") or {}
        comparison = compare_crossref_metadata(record, message)
        resolver_check = request_status("https://doi.org/" + doi, timeout)
        comparison.update({"status": "verified" if comparison["consistency"] == "consistent" else
                           ("mismatch" if comparison["consistency"] == "inconsistent" else "partially_assessed"),
                           "doi": doi, "doi_resolves": resolver_check.get("status") == "reachable",
                           "doi_resolver_check": resolver_check, "crossref_url": message.get("URL", "")})
        return comparison
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        resolver_check = request_status("https://doi.org/" + doi, timeout)
        return {"status": "not_registered_with_crossref" if code == 404 else "inconclusive",
                "doi": doi, "doi_resolves": resolver_check.get("status") == "reachable",
                "doi_resolver_check": resolver_check, "http_status": code,
                "error": type(exc).__name__, "consistency": "not_assessed"}


def audit_record(record, timeout=12, require_reachable=True):
    """Audit identity and source access as separate evidence dimensions.

    Conflicting identifiers trigger manual review instead of an automatic reject.
    A blocked URL is inconclusive; a DOI resolver URL may be used when no URL was
    supplied, but only after the identifier has been verified in a registry.
    """
    title=str(record.get("title") or record.get("Paper") or "")
    ids=classify_identifiers(record)
    checks={}
    doi_metadata = verify_doi_metadata(record, timeout) if ids.get("doi", {}).get("value") else None
    for kind,meta in ids.items():
        if meta["value"]:
            if not meta["format_valid"]:
                checks[kind]={"status":"invalid_format","identifier":meta["value"]}
            elif kind == "doi" and doi_metadata and doi_metadata.get("registered_title_match") is True:
                checks[kind] = {"status": "verified", "identifier": meta["value"], "registry": "Crossref",
                                "registry_title": doi_metadata.get("registered_title"),
                                "title_similarity": doi_metadata.get("title_similarity")}
            elif kind == "doi" and doi_metadata and doi_metadata.get("registered_title_match") is False:
                checks[kind] = {"status": "title_mismatch", "identifier": meta["value"], "registry": "Crossref",
                                "registry_title": doi_metadata.get("registered_title"),
                                "title_similarity": doi_metadata.get("title_similarity")}
            else:
                checks[kind]=verify_identifier(kind,meta["value"],title,timeout)

    verified=[k for k,v in checks.items() if v.get("status")=="verified"]
    mismatches=[k for k,v in checks.items() if v.get("status") in ("title_mismatch","not_found","invalid_format")]
    if doi_metadata and doi_metadata.get("consistency") == "inconsistent":
        mismatches.append("doi_metadata")
    transient=[k for k,v in checks.items() if v.get("status") in ("blocked_or_rate_limited","inconclusive_network_or_registry_error")]

    supplied_url=str(record.get("url") or record.get("publisher_url") or record.get("landing_page_url") or "").strip()
    doi=ids.get("doi",{}).get("value")
    candidate_urls=[]
    if supplied_url:
        candidate_urls.append(supplied_url)
    if doi and verified:
        candidate_urls.append("https://doi.org/"+doi)
    link_checks=[]
    for candidate in dict.fromkeys(candidate_urls):
        link_checks.append({"url":redact_url(candidate),**request_status(candidate,timeout)})
        if link_checks[-1].get("status")=="reachable":
            break
    link=next((x for x in link_checks if x.get("status")=="reachable"),
              link_checks[-1] if link_checks else {"status":"missing"})

    # A verified identifier can outweigh a conflicting secondary identifier,
    # but the record must be reviewed rather than silently accepted/rejected.
    if verified and mismatches:
        decision="manual_review"; reason="conflicting_identifier_evidence"
    elif mismatches and not verified and not transient:
        decision="reject"; reason="authoritative_identifier_failure_or_title_mismatch"
    elif verified and link.get("status")=="reachable":
        decision="publish"; reason="registry_identity_and_landing_link_verified"
    elif verified and not require_reachable:
        decision="publish"; reason="registry_identity_verified_link_not_checked"
    elif verified:
        decision="quarantine"; reason="landing_link_missing_blocked_or_inaccessible"
    else:
        decision="quarantine"; reason="no_conclusive_authoritative_identifier_evidence"

    return {"title":title,"identifiers":ids,"identifier_checks":checks,"doi_metadata":doi_metadata,
            "verified_identifier_types":verified,"mismatched_identifier_types":mismatches,
            "transient_identifier_types":transient,"link_check":link,
            "link_checks":link_checks,"publication_decision":decision,
            "decision_reason":reason,
            "integrity_status":"verified" if decision=="publish" else ("rejected" if decision=="reject" else ("manual_review" if decision=="manual_review" else "inconclusive"))}
