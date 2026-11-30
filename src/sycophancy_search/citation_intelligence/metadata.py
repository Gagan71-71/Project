from __future__ import annotations
import json, urllib.parse
from .analysis import retraction_signals
from ..secure_egress import managed_get

_ALLOWED={"api.crossref.org","api.openalex.org"}
def _get_json(url: str, timeout: int=12):
    from urllib.parse import urlsplit
    p=urlsplit(url)
    if p.scheme!="https" or p.hostname not in _ALLOWED: raise ValueError("Unapproved metadata endpoint")
    r=managed_get(url,allowed_hosts=_ALLOWED,headers={"User-Agent":"ResearchIntelligence/0.1 (scholarly metadata check)","Accept":"application/json"},
                  timeout=timeout,max_response_bytes=1_000_000)
    try:
        if r.status_code==404:return None
        r.raise_for_status()
        return json.loads(r.content.decode("utf-8"))
    finally:r.close()

def check_retraction_by_doi(doi: str) -> dict:
    doi=doi.strip()
    doi=doi.removeprefix("https://doi.org/").removeprefix("http://doi.org/").removeprefix("doi:").strip()
    if not doi or not doi.lower().startswith("10."): raise ValueError("A DOI is required")
    q=urllib.parse.quote(doi,safe="/():;._-")
    errors=[]; cr=None; oa=None
    try:
        raw=_get_json("https://api.crossref.org/works/"+q)
        cr=(raw or {}).get("message") if raw else None
    except Exception as e: errors.append("Crossref: "+str(e)[:180])
    try:
        raw=_get_json("https://api.openalex.org/works/https://doi.org/"+q)
        oa=raw if raw else None
    except Exception as e: errors.append("OpenAlex: "+str(e)[:180])
    report=retraction_signals(cr,oa)
    report.update({"doi":doi,"sources_checked":["Crossref","OpenAlex"],"errors":errors,
                   "metadata_found":bool(cr or oa),"coverage_note":"No signal is not proof of no retraction; consult publisher notices and Retraction Watch coverage where available."})
    if errors and not (cr or oa): report["status"]="verification_unavailable"
    return report
