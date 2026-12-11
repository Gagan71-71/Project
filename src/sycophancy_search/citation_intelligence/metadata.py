from __future__ import annotations
import json, urllib.parse, urllib.request, urllib.error
from .analysis import retraction_signals

_ALLOWED={"api.crossref.org","api.openalex.org"}
def _get_json(url: str, timeout: int=12):
    from urllib.parse import urlsplit
    p=urlsplit(url)
    if p.scheme!="https" or p.hostname not in _ALLOWED: raise ValueError("Unapproved metadata endpoint")
    req=urllib.request.Request(url,headers={"User-Agent":"ResearchIntelligence/0.1 (scholarly metadata check)","Accept":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=timeout) as r:
            raw=r.read(1_000_001)
            if len(raw)>1_000_000: raise ValueError("Metadata response exceeded size limit")
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code==404:return None
        raise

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
