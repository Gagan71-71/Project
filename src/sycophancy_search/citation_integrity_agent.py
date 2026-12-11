from __future__ import annotations
import json, re, urllib.parse, urllib.request, urllib.error, socket, ipaddress
from dataclasses import dataclass, asdict
from typing import Any

ALLOWED_HOSTS = {
    "api.crossref.org", "api.openalex.org", "api.datacite.org", "export.arxiv.org",
    "doi.org", "www.doi.org", "arxiv.org", "www.arxiv.org",
}
MAX_REDIRECTS = 5
MAX_BYTES = 1_000_000
TIMEOUT = 15

@dataclass
class HttpResult:
    requested_url: str
    final_url: str | None
    status: int | None
    content_type: str | None
    endpoint_access: str
    browser_readability: str
    redirect_chain: list[str]
    error: str | None = None
    title_hint: str | None = None

def normalize_doi(value: str | None) -> str | None:
    if not value: return None
    s = value.strip()
    s = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", s, flags=re.I)
    s = urllib.parse.unquote(s).strip().rstrip(" .;,")
    return s.lower() if s else None

def normalize_arxiv(value: str | None) -> str | None:
    if not value: return None
    s = value.strip()
    s = re.sub(r"^(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)", "", s, flags=re.I)
    s = re.sub(r"\.pdf$", "", s, flags=re.I)
    s = re.sub(r"v\d+$", "", s)
    return s.strip()

def _safe_url(url: str) -> bool:
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username or p.password:
        return False
    host = p.hostname.lower().rstrip(".")
    if host not in ALLOWED_HOSTS:
        return False
    try:
        # Reject literal non-public IPs. Hostnames are restricted by allowlist.
        ip = ipaddress.ip_address(host)
        return ip.is_global
    except ValueError:
        return True

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def inspect_endpoint(url: str, *, follow_redirects: bool = True) -> HttpResult:
    """Check endpoint with bounded, allowlisted HTTPS redirects. Never treats HTTP 200 as proof of paper identity."""
    if not _safe_url(url):
        return HttpResult(url, None, None, None, "not_checked_unsafe_or_unapproved_url",
                          "not_assessed", [], "URL failed HTTPS/host allowlist validation")
    chain=[]; current=url; opener=urllib.request.build_opener(_NoRedirect)
    for _ in range(MAX_REDIRECTS + 1):
        if not _safe_url(current):
            return HttpResult(url, current, None, None, "blocked_redirect_target",
                              "not_assessed", chain, "Redirect target is not allowlisted HTTPS")
        req=urllib.request.Request(current, headers={
            "User-Agent":"CitationIntegrityAgent/1.0 (research link verification)",
            "Accept":"text/html,application/xhtml+xml,application/json,application/pdf;q=0.9,*/*;q=0.5"
        }, method="GET")
        try:
            try:
                resp=opener.open(req, timeout=TIMEOUT)
                status=resp.status; headers=resp.headers
                body=resp.read(MAX_BYTES+1)
                resp.close()
                location=None
            except urllib.error.HTTPError as e:
                status=e.code; headers=e.headers
                body=e.read(MAX_BYTES+1); location=e.headers.get("Location")
            ctype=(headers.get("Content-Type","").split(";")[0].strip().lower() or None)
            if status in (301,302,303,307,308) and location and follow_redirects:
                nxt=urllib.parse.urljoin(current, location)
                chain.append(nxt)
                current=nxt
                continue
            if status in (301,302,303,307,308):
                access="redirect"
            elif status == 200:
                access="reachable"
            elif status == 404 or status == 410:
                access="not_found"
            elif status in (401,403,407):
                access="access_restricted"
            elif status == 429:
                access="rate_limited"
            elif status >= 500:
                access="server_error"
            else:
                access="http_error"
            sample=body[:MAX_BYTES].decode("utf-8","replace").lstrip()
            if len(body)>MAX_BYTES:
                readability="response_too_large"
            elif ctype in ("application/json","application/ld+json") or sample.startswith(("{","[")):
                readability="machine_readable_json"
            elif ctype in ("text/html","application/xhtml+xml") or re.search(r"<(html|!doctype html)",sample[:500],re.I):
                readability="browser_readable_html"
            elif ctype=="application/pdf" or sample.startswith("%PDF"):
                readability="document_pdf"
            elif ctype and ctype.startswith("text/"):
                readability="plain_text"
            else:
                readability="unknown_or_binary"
            title=None
            m=re.search(r"<title[^>]*>(.*?)</title>",sample[:50000],re.I|re.S)
            if m: title=re.sub(r"\s+"," ",re.sub(r"<[^>]+>","",m.group(1))).strip()[:300]
            return HttpResult(url,current,status,ctype,access,readability,chain,None,title)
        except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as e:
            return HttpResult(url,current,None,None,"network_unreachable","not_assessed",chain,
                              f"{type(e).__name__}: {str(e)[:180]}")
    return HttpResult(url,current,None,None,"redirect_limit_exceeded","not_assessed",chain,
                      "More than the permitted redirect count")

def _request_json(url: str) -> tuple[int|None, dict[str,Any]|None, str|None]:
    if not _safe_url(url): return None,None,"unsafe URL"
    req=urllib.request.Request(url,headers={"User-Agent":"CitationIntegrityAgent/1.0","Accept":"application/json"})
    try:
        opener=urllib.request.build_opener(_NoRedirect)
        with opener.open(req,timeout=TIMEOUT) as r:
            raw=r.read(MAX_BYTES+1)
            if len(raw)>MAX_BYTES: return r.status,None,"response too large"
            return r.status,json.loads(raw.decode("utf-8")),None
    except urllib.error.HTTPError as e: return e.code,None,None
    except Exception as e: return None,None,f"{type(e).__name__}: {str(e)[:180]}"

def _crossref(doi: str):
    url="https://api.crossref.org/works/"+urllib.parse.quote(doi,safe="/:;()._-")
    st,d,err=_request_json(url)
    if st==200 and d:
        m=d.get("message",{})
        return {"status":"found","registry":"crossref","title":(m.get("title") or [None])[0],
                "authors":[a.get("family") for a in m.get("author",[]) if a.get("family")],
                "year":((m.get("issued") or {}).get("date-parts") or [[None]])[0][0],
                "type":m.get("type"),"url":m.get("URL")}
    return {"status":"not_found" if st==404 else "unavailable","registry":"crossref","http":st,"error":err}

def _datacite(doi: str):
    url="https://api.datacite.org/dois/"+urllib.parse.quote(doi,safe="/:;()._-")
    st,d,err=_request_json(url)
    if st==200 and d:
        a=d.get("data",{}).get("attributes",{})
        titles=a.get("titles") or []
        creators=a.get("creators") or []
        return {"status":"found","registry":"datacite","title":(titles[0].get("title") if titles else None),
                "authors":[c.get("name") for c in creators if c.get("name")],
                "year":a.get("publicationYear"),"url":a.get("url")}
    return {"status":"not_found" if st==404 else "unavailable","registry":"datacite","http":st,"error":err}

def _openalex(doi: str):
    url="https://api.openalex.org/works/https://doi.org/"+urllib.parse.quote(doi,safe="/:;()._-")
    st,d,err=_request_json(url)
    if st==200 and d:
        return {"status":"found","registry":"openalex","title":d.get("title"),
                "year":d.get("publication_year"),"doi":d.get("doi"),
                "authors":[((a.get("author") or {}).get("display_name")) for a in d.get("authorships",[]) if a.get("author")]}
    return {"status":"not_found" if st==404 else "unavailable","registry":"openalex","http":st,"error":err}

def _arxiv(aid: str):
    url="https://export.arxiv.org/api/query?id_list="+urllib.parse.quote(aid,safe=".")
    st=None
    # arXiv API is Atom XML; parse the XML response directly.
    try:
        import xml.etree.ElementTree as ET
        req=urllib.request.Request(url,headers={"User-Agent":"CitationIntegrityAgent/1.0"})
        with urllib.request.urlopen(req,timeout=TIMEOUT) as r: raw=r.read(MAX_BYTES+1)
        if len(raw)>MAX_BYTES: raise ValueError("response too large")
        root=ET.fromstring(raw)
        ns={"a":"http://www.w3.org/2005/Atom"}
        entry=root.find("a:entry",ns)
        if entry is None: return {"status":"not_found","registry":"arxiv","http":st}
        title=" ".join((entry.findtext("a:title",default="",namespaces=ns)).split())
        published=entry.findtext("a:published",default="",namespaces=ns)
        return {"status":"found","registry":"arxiv","title":title,"year":int(published[:4]) if published else None}
    except urllib.error.HTTPError as e:
        return {"status":"not_found" if e.code==404 else "unavailable","registry":"arxiv","http":e.code}
    except Exception as e:
        return {"status":"unavailable","registry":"arxiv","http":None,"error":f"{type(e).__name__}: {str(e)[:180]}"}

def _norm_title(s: str|None) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (s or "").lower()))

def _metadata_match(citation: dict, record: dict) -> dict:
    expected=_norm_title(citation.get("title")); actual=_norm_title(record.get("title"))
    # Conservative title check: exact normalized title only. Near matches are never auto-verified.
    title=("match" if expected and expected==actual else "mismatch" if expected and actual else "not_checked")
    year=citation.get("year"); ry=record.get("year")
    try: year=int(str(year)[:4]) if year is not None else None
    except ValueError: year=None
    try: ry=int(str(ry)[:4]) if ry is not None else None
    except ValueError: ry=None
    year_status="match" if year and ry and year==ry else ("mismatch" if year and ry else "not_checked")
    return {"title":title,"year":year_status}

def verify_citation(citation: dict) -> dict:
    """Fail-closed reference check. 'blocked' only when independent registries both say DOI absent."""
    doi=normalize_doi(citation.get("doi"))
    aid=normalize_arxiv(citation.get("arxiv"))
    registry=[]
    if doi and doi.startswith("10.48550/arxiv."):
        aid=doi.split("10.48550/arxiv.",1)[1]; doi=None
    if doi:
        registry=[_crossref(doi),_openalex(doi),_datacite(doi)]
        found=[r for r in registry if r["status"]=="found"]
        missing=[r for r in registry if r["status"]=="not_found"]
        if not found and len(missing)==len(registry):
            verdict="blocked_fake_or_unregistered"
        elif not found:
            verdict="unverified_registry_unavailable"
        else:
            record=found[0]
            match=_metadata_match(citation,record)
            if match["title"]=="mismatch": verdict="blocked_metadata_conflict"
            elif match["title"]=="match" and match["year"] in ("match","not_checked"): verdict="verified_reference"
            else: verdict="unverified_metadata_incomplete"
    elif aid:
        record=_arxiv(aid); registry=[record]
        if record["status"]=="not_found": verdict="blocked_fake_or_unregistered"
        elif record["status"]!="found": verdict="unverified_registry_unavailable"
        else:
            match=_metadata_match(citation,record)
            verdict="verified_reference" if match["title"]=="match" else ("blocked_metadata_conflict" if match["title"]=="mismatch" else "unverified_metadata_incomplete")
    else:
        return {"verdict":"unverified_no_stable_identifier","reason":"This build requires DOI or arXiv ID for automated verification; title-only matching is not used to block a citation.","registry_checks":[]}
    link_url=("https://doi.org/"+doi) if doi else ("https://arxiv.org/abs/"+aid if aid else None)
    endpoint=inspect_endpoint(link_url) if link_url else None
    return {"verdict":verdict,"normalized_identifier":{"doi":doi,"arxiv":aid},
            "registry_checks":registry,"metadata_comparison":match if registry and any(r.get("status")=="found" for r in registry) else None,
            "endpoint":asdict(endpoint) if endpoint else None,
            "policy":{"verified_reference_does_not_mean_claim_supported":True,
                      "endpoint_reachability_does_not_prove_destination_identity":True}}

def verify_batch(citations: list[dict]) -> list[dict]:
    return [{"input":c,"result":verify_citation(c)} for c in citations]
