"""Real-link and bibliographic verification utilities.

A record is never called reachable solely because it has a DOI string. DOI
metadata is checked independently; landing-page reachability uses only an
explicitly configured public egress proxy. Network failures are unknown.
"""
from __future__ import annotations
import os, re, time, requests
from difflib import SequenceMatcher
from urllib.parse import quote, urlparse, urlsplit, urlunsplit, parse_qsl, urlencode

UA="SycophancyAIResearchEngine/2.1 (research metadata validation)"
EGRESS_SESSION=requests.Session()
EGRESS_SESSION.trust_env=False
EGRESS_SESSION.headers.update({"User-Agent":UA,"Accept":"application/json, text/html,*/*"})

def _metadata_json(url, timeout):
    from .secure_egress import managed_get
    hosts={"api.crossref.org","api.datacite.org","api.openalex.org"}
    response=managed_get(url,allowed_hosts=hosts,headers={"User-Agent":UA,"Accept":"application/json"},
                        timeout=timeout,max_response_bytes=8_000_000)
    try:
        if response.status_code==404:return response.status_code,{}
        response.raise_for_status()
        return response.status_code,response.json()
    finally:response.close()

def redact_url(url):
    """Remove credential-like query values before URLs enter diagnostics or reports."""
    try:
        parts=urlsplit(str(url))
        sensitive={"api_key","apikey","key","token","access_token","auth","authorization","signature","sig","credential","mailto","email"}
        query=[(k,"[REDACTED]" if k.casefold() in sensitive else v)
               for k,v in parse_qsl(parts.query,keep_blank_values=True)]
        return urlunsplit((parts.scheme,parts.netloc,parts.path,urlencode(query),parts.fragment))
    except Exception:
        return "[URL REDACTED]"

def _public_https_url(url):
    """Validate and canonicalize URLs before every initial request and redirect hop.

    The exact ASCII hostname used for DNS validation is also placed in the URL
    passed to Requests, avoiding differences between the stdlib IDNA codec and
    the HTTP client's hostname preparation.
    """
    from .secure_egress import SecureEgressError, canonicalize_public_https_url
    try:
        return canonicalize_public_https_url(str(url))
    except (SecureEgressError, ValueError, OSError, UnicodeError):
        return None
def clean_doi(value):
    s=str(value or "").strip()
    s=re.sub(r"^https?://(dx\.)?doi\.org/","",s,flags=re.I)
    s=re.sub(r"^doi:\s*","",s,flags=re.I)
    return s.rstrip(" .,/")

def norm_title(s):
    # Normalize punctuation, typographic quotes, Unicode and common separators.
    value=str(s or "").lower().replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", value).strip()

def title_similarity(a,b):
    """Compare titles while tolerating registry-shortened subtitles.

    The score combines character similarity with token containment. A shorter
    registry title that is a meaningful phrase within the supplied title is not
    treated as a mismatch solely because the subtitle is omitted.
    """
    aa,bb=norm_title(a),norm_title(b)
    if not aa or not bb:
        return 0.0
    if aa == bb:
        return 1.0
    ta,tb=set(aa.split()),set(bb.split())
    containment=len(ta & tb)/max(1,min(len(ta),len(tb)))
    shorter=min(len(aa),len(bb)); longer=max(len(aa),len(bb))
    phrase_contained = (aa in bb or bb in aa) and min(len(ta),len(tb)) >= 4
    ratio=SequenceMatcher(None,aa,bb).ratio()
    if phrase_contained:
        return max(ratio, 0.90)
    if containment >= 0.90 and min(len(ta),len(tb)) >= 5:
        return max(ratio, 0.89)
    return max(ratio, containment*0.88)

def request_status(url, timeout=12, retries=2):
    """Check links only through a policy-enforcing egress proxy.

    The local DNS check is defense in depth; it is not connection pinning. The
    configured proxy must enforce public-address-only egress to prevent DNS
    rebinding between this process and the final TCP connection.
    """
    if not url:
        return {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
    from .secure_egress import configured_public_egress_proxy, SecureEgressError
    try:
        proxy=configured_public_egress_proxy()
    except SecureEgressError:
        proxy=""
    if not proxy:
        from urllib.parse import urlsplit
        try:
            parts=urlsplit(str(url))
            if parts.scheme.lower()!="https" or not parts.hostname or parts.username or parts.password or parts.port not in (None,443):
                return {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
        except ValueError:
            return {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
        return {"status":"blocked_egress_proxy_unconfigured","http_status":None,"final_url":"",
            "policy":"external-link checks require a policy-enforcing public egress proxy"}
    if not _public_https_url(url):
        return {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
    from urllib.parse import urljoin
    proxies={"https":proxy}
    last_error=None
    for attempt in range(retries + 1):
        try:
            current=str(url); r=None
            for hop in range(6):
                validated_current = _public_https_url(current)
                if not validated_current:
                    return {"status":"blocked_unsafe_redirect","http_status":None,"final_url":"","attempts":attempt+1}
                current = validated_current
                r=EGRESS_SESSION.head(current,allow_redirects=False,timeout=timeout,proxies=proxies)
                if r.status_code in (403,405,429) or r.status_code >= 500:
                    r.close()
                    r=EGRESS_SESSION.get(current,allow_redirects=False,timeout=timeout,stream=True,proxies=proxies)
                if r.is_redirect:
                    location=r.headers.get("Location",""); next_url=urljoin(current,location); r.close()
                    if not location or hop==5:
                        return {"status":"redirect_limit_exceeded","http_status":None,"final_url":"","attempts":attempt+1}
                    current=next_url; continue
                break
            code=r.status_code
            final=current
            r.close()
            if code in (429,) or code >= 500:
                if attempt < retries:
                    time.sleep(0.35 * (attempt + 1))
                    continue
            state="reachable" if 200 <= code < 400 else ("blocked_or_rate_limited" if code in (401,403,429) else "unreachable")
            return {"status":state,"http_status":code,"final_url":redact_url(final),"attempts":attempt+1}
        except requests.RequestException as e:
            last_error=type(e).__name__
            if attempt < retries:
                time.sleep(0.35 * (attempt + 1))
                continue
    return {"status":"unknown_network_error","http_status":None,"final_url":"","error":last_error,"attempts":retries+1}

def verify_doi(doi, expected_title="", timeout=12):
    doi=clean_doi(doi)
    if not doi:
        return {"doi_status":"missing","doi":""}
    url="https://api.crossref.org/works/"+quote(doi,safe="/")
    try:
        status,msg=_metadata_json(url,timeout)
        if status==404:
            # Crossref does not register every DOI; check DataCite before rejecting.
            dr_status,dr_obj=_metadata_json("https://api.datacite.org/dois/"+quote(doi,safe="/"),timeout)
            if dr_status==404:
                return {"doi_status":"not_found_crossref_or_datacite","doi":doi}
            attrs=dr_obj.get("data",{}).get("attributes",{})
            titles=attrs.get("titles") or []
            actual=titles[0].get("title","") if titles else ""
            sim=title_similarity(expected_title,actual) if expected_title else None
            matched=(sim is None or sim>=0.88)
            return {"doi_status":"verified_datacite" if matched else "title_mismatch",
                    "doi":doi,"registry_title":actual,"title_similarity":round(sim,3) if sim is not None else None,
                    "publisher":attrs.get("publisher","")}
        msg=msg.get("message",{})
        titles=msg.get("title") or []
        actual=titles[0] if titles else ""
        sim=title_similarity(expected_title,actual) if expected_title else None
        matched=(sim is None or sim >= 0.88)
        return {"doi_status":"verified" if matched else "title_mismatch",
                "doi":doi,"crossref_title":actual,"title_similarity":round(sim,3) if sim is not None else None,
                "crossref_url":msg.get("URL",""),"publisher":msg.get("publisher","")}
    except Exception as e:
        return {"doi_status":"unknown_network_error","doi":doi,"error":type(e).__name__}

def resolve_title_crossref(title, timeout=12):
    try:
        from requests import Request
        url=Request("GET","https://api.crossref.org/works",params={"query.title":title,"rows":3}).prepare().url
        _,obj=_metadata_json(url,timeout)
        items=obj.get("message",{}).get("items",[])
        if not items: return {"resolution_status":"not_found"}
        best=max(items,key=lambda x:title_similarity(title,(x.get("title") or [""])[0]))
        actual=(best.get("title") or [""])[0]
        sim=title_similarity(title,actual)
        return {"resolution_status":"resolved" if sim>=0.88 else "low_title_match",
                "resolved_doi":best.get("DOI",""),"resolved_title":actual,
                "title_similarity":round(sim,3),"crossref_url":best.get("URL","")}
    except Exception as e:
        return {"resolution_status":"unknown_network_error","error":type(e).__name__}

def validate_row(row, title_key="title", doi_key="doi", url_key="url", timeout=12):
    title=str(row.get(title_key) or "")
    doi=clean_doi(row.get(doi_key))
    url=str(row.get(url_key) or "")
    result={"title":title,"input_doi":doi,"input_url":redact_url(url)}
    if doi:
        meta=verify_doi(doi,title,timeout)
        result.update(meta)
        canonical="https://doi.org/"+doi
        # DOI resolver is the primary stable link; publisher URL is separately checked.
        result["doi_link_check"]=request_status(canonical,timeout)
        if url and url != canonical:
            result["provided_link_check"]=request_status(url,timeout)
        else:
            result["provided_link_check"]=result["doi_link_check"]
    else:
        resolved=resolve_title_crossref(title,timeout)
        result.update(resolved)
        if resolved.get("resolved_doi"):
            meta=verify_doi(resolved["resolved_doi"],title,timeout)
            result.update(meta)
            result["doi_link_check"]=request_status("https://doi.org/"+clean_doi(resolved["resolved_doi"]),timeout)
        else:
            result["doi_status"]="missing_or_unresolved"
            result["doi_link_check"]={"status":"not_tested","http_status":None,"final_url":""}
        result["provided_link_check"]=request_status(url,timeout) if url else {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
    return result

def verify_live_candidate(paper, timeout=12):
    """Check a search result's identity and attach the outcome to it.

    Returns None only when no identifier could be verified and the lookups did work
    (missing, unregistered or pointing at another title). A paper with clashing
    details or a retraction notice is kept and flagged; a paper whose lookup failed
    is kept as not checked, because an outage says nothing about the paper.
    A landing page that cannot be opened does not count against a paper.
    """
    from .integrity import audit_record
    from .paper_checks import apply_check
    audit=audit_record(paper,timeout=timeout,require_reachable=False)
    paper["integrity_audit"]=audit
    check=apply_check(paper,audit)
    if check["status"]=="unverified":
        paper["verification_status"]="rejected_unverified"
        return None
    reachable=audit.get("link_check",{}).get("status")=="reachable"
    paper["verification_status"]={
        "verified":"verified_identity_and_reachable_link" if reachable else "verified_identifier_link_not_checked",
        "warning":"flagged_for_review","not_checked":"not_checked"}[check["status"]]
    paper["verified_identifier_types"]=audit["verified_identifier_types"]
    return paper
