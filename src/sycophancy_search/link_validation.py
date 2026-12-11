"""Real-link and bibliographic verification utilities.

A record is never called reachable solely because it has a DOI string. DOI
metadata is checked independently; landing-page reachability is checked via
HTTP. Network failures are recorded as unknown, never misreported as dead.
"""
from __future__ import annotations
import re, time, requests
from difflib import SequenceMatcher
from urllib.parse import quote, urlparse

UA="SycophancyAIResearchEngine/2.1 (research metadata validation)"
SESSION=requests.Session()
SESSION.headers.update({"User-Agent":UA,"Accept":"application/json, text/html,*/*"})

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
    """Check landing-page reachability with bounded retries for transient errors."""
    if not url or not str(url).startswith(("http://","https://")):
        return {"status":"missing_or_invalid_url","http_status":None,"final_url":""}
    last_error=None
    for attempt in range(retries + 1):
        try:
            r=SESSION.head(url,allow_redirects=True,timeout=timeout)
            if r.status_code in (403,405,429) or r.status_code >= 500:
                r.close()
                r=SESSION.get(url,allow_redirects=True,timeout=timeout,stream=True)
            code=r.status_code
            final=r.url
            r.close()
            if code in (429,) or code >= 500:
                if attempt < retries:
                    time.sleep(0.35 * (attempt + 1))
                    continue
            state="reachable" if 200 <= code < 400 else ("blocked_or_rate_limited" if code in (401,403,429) else "unreachable")
            return {"status":state,"http_status":code,"final_url":final,"attempts":attempt+1}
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
        r=SESSION.get(url,timeout=timeout)
        if r.status_code==404:
            # Crossref does not register every DOI; check DataCite before rejecting.
            dr=SESSION.get("https://api.datacite.org/dois/"+quote(doi,safe="/"),timeout=timeout)
            if dr.status_code==404:
                return {"doi_status":"not_found_crossref_or_datacite","doi":doi}
            dr.raise_for_status()
            attrs=dr.json().get("data",{}).get("attributes",{})
            titles=attrs.get("titles") or []
            actual=titles[0].get("title","") if titles else ""
            sim=title_similarity(expected_title,actual) if expected_title else None
            matched=(sim is None or sim>=0.88)
            return {"doi_status":"verified_datacite" if matched else "title_mismatch",
                    "doi":doi,"registry_title":actual,"title_similarity":round(sim,3) if sim is not None else None,
                    "publisher":attrs.get("publisher","")}
        r.raise_for_status()
        msg=r.json().get("message",{})
        titles=msg.get("title") or []
        actual=titles[0] if titles else ""
        sim=title_similarity(expected_title,actual) if expected_title else None
        matched=(sim is None or sim >= 0.88)
        return {"doi_status":"verified" if matched else "title_mismatch",
                "doi":doi,"crossref_title":actual,"title_similarity":round(sim,3) if sim is not None else None,
                "crossref_url":msg.get("URL",""),"publisher":msg.get("publisher","")}
    except requests.RequestException as e:
        return {"doi_status":"unknown_network_error","doi":doi,"error":type(e).__name__}

def resolve_title_crossref(title, timeout=12):
    try:
        r=SESSION.get("https://api.crossref.org/works",params={"query.title":title,"rows":3},timeout=timeout)
        r.raise_for_status()
        items=r.json().get("message",{}).get("items",[])
        if not items: return {"resolution_status":"not_found"}
        best=max(items,key=lambda x:title_similarity(title,(x.get("title") or [""])[0]))
        actual=(best.get("title") or [""])[0]
        sim=title_similarity(title,actual)
        return {"resolution_status":"resolved" if sim>=0.88 else "low_title_match",
                "resolved_doi":best.get("DOI",""),"resolved_title":actual,
                "title_similarity":round(sim,3),"crossref_url":best.get("URL","")}
    except requests.RequestException as e:
        return {"resolution_status":"unknown_network_error","error":type(e).__name__}

def validate_row(row, title_key="title", doi_key="doi", url_key="url", timeout=12):
    title=str(row.get(title_key) or "")
    doi=clean_doi(row.get(doi_key))
    url=str(row.get(url_key) or "")
    result={"title":title,"input_doi":doi,"input_url":url}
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
    """Fail-closed publication gate: verified identity AND reachable source URL."""
    from .integrity import audit_record
    audit=audit_record(paper,timeout=timeout,require_reachable=True)
    paper["integrity_audit"]=audit
    if audit["publication_decision"] != "publish":
        paper["verification_status"]="quarantined_"+audit["integrity_status"]
        return None
    paper["verification_status"]="verified_identity_and_reachable_link"
    paper["verified_identifier_types"]=audit["verified_identifier_types"]
    return paper
    title=str(paper.get("title") or "")
    doi=clean_doi(paper.get("doi"))
    candidate_urls=[]
    if doi:
        check=verify_doi(doi,title,timeout)
        if check.get("doi_status") not in ("verified","verified_datacite"):
            paper["verification_status"]="rejected_"+str(check.get("doi_status"))
            return None
        candidate_urls.append("https://doi.org/"+doi)
        if paper.get("url"): candidate_urls.append(str(paper["url"]))
        # Crossref's deposited full-text or resource URLs can be useful fallbacks.
        try:
            rr=SESSION.get("https://api.crossref.org/works/"+quote(doi,safe="/"),timeout=timeout)
            if rr.ok:
                for item in rr.json().get("message",{}).get("link",[])[:3]:
                    if item.get("URL"): candidate_urls.append(item["URL"])
        except requests.RequestException:
            pass
        checked=[]
        for url in list(dict.fromkeys(candidate_urls)):
            status=request_status(url,timeout)
            checked.append((url,status))
            if status.get("status")=="reachable":
                paper.update(verification_status="verified_doi_and_reachable_link",
                             verification_title_similarity=check.get("title_similarity"),
                             url=url,link_http_status=status.get("http_status"),
                             link_final_url=status.get("final_url"))
                return paper
        paper["verification_status"]="rejected_no_reachable_landing_link"
        paper["link_check_attempts"]=[{"url":u,"status":v.get("status"),"http_status":v.get("http_status")} for u,v in checked]
        return None
    oid=str(paper.get("openalex_id") or "")
    if oid:
        try:
            oid_short=oid.rstrip("/").rsplit("/",1)[-1]
            api_url="https://api.openalex.org/works/"+oid_short
            r=SESSION.get(api_url,timeout=timeout); r.raise_for_status()
            actual=r.json().get("title","")
            sim=title_similarity(title,actual)
            if sim<0.88:
                paper.update(verification_status="rejected_openalex_title_mismatch",verification_title_similarity=round(sim,3))
                return None
            candidate_urls=[str(paper.get("url") or "")]
            locs=r.json().get("locations") or []
            candidate_urls.extend(str((x.get("landing_page_url") or "")) for x in locs)
            for url in list(dict.fromkeys(x for x in candidate_urls if x)):
                status=request_status(url,timeout)
                if status.get("status")=="reachable":
                    paper.update(verification_status="verified_openalex_and_reachable_link",
                                 verification_title_similarity=round(sim,3),url=url,
                                 link_http_status=status.get("http_status"),link_final_url=status.get("final_url"))
                    return paper
            paper["verification_status"]="rejected_no_reachable_landing_link"
            return None
        except requests.RequestException as e:
            paper["verification_status"]="unverified_network_"+type(e).__name__
            return None
    resolved=resolve_title_crossref(title,timeout)
    if resolved.get("resolution_status")=="resolved" and resolved.get("resolved_doi"):
        paper["doi"]=resolved["resolved_doi"]
        return verify_live_candidate(paper,timeout)
    paper["verification_status"]="rejected_unverified_title"
    return None
