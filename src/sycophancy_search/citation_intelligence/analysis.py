"""Citation context, claim-evidence and retraction signals. No unsupported inference is auto-promoted."""
from __future__ import annotations
import re
from typing import Any

SUPPORT_LABELS = {"supported", "partially_supported", "contradicted", "not_supported", "insufficient_evidence"}

def extract_citation_contexts(text: str, identifiers: list[str] | None = None, author_years: list[str] | None = None, window: int = 280) -> list[dict[str, Any]]:
    """Extract local citation contexts from user-provided full text; does not infer rhetorical intent."""
    identifiers = identifiers or []
    author_years = author_years or []
    patterns = [re.escape(x) for x in identifiers + author_years if x and len(x.strip()) > 2]
    if not patterns:
        patterns = [r"\([A-Z][A-Za-z-]+(?: et al\.)?,?\s*(?:19|20)\d{2}\)", r"\[[0-9]{1,3}(?:\s*[,–-]\s*[0-9]{1,3})*\]"]
    rx = re.compile("|".join(patterns), re.I)
    out=[]
    for m in rx.finditer(text or ""):
        start=max(0,m.start()-window); end=min(len(text),m.end()+window)
        context=text[start:end].strip()
        low=context.lower()
        if re.search(r"\b(supports?|consistent with|in line with|demonstrates?|shows?)\b",low): label="supporting_language_candidate"
        elif re.search(r"\b(contradicts?|challenges?|in contrast|however|failed to replicate|not consistent with)\b",low): label="contrasting_language_candidate"
        elif re.search(r"\b(cited|reported|described|discussed|according to)\b",low): label="mentioning_language_candidate"
        else: label="unclassified_candidate"
        out.append({"marker":m.group(0),"context":context,"start":start,"end":end,
                    "context_type":label,"interpretation":"heuristic_candidate_not_adjudicated"})
    return out

def adjudicate_claim(claim: str, evidence_units: list[dict], adjudicator=None) -> dict[str, Any]:
    """Use a configured adjudicator if provided; otherwise abstain rather than fabricate support."""
    valid=[]
    for e in evidence_units:
        if e.get("text") and e.get("evidence_id"):
            valid.append({"evidence_id":str(e["evidence_id"]),"text":str(e["text"]),"source":e.get("source"),"page":e.get("page")})
    if not claim.strip() or not valid:
        return {"claim":claim,"verdict":"insufficient_evidence","confidence":None,"evidence":[],"reason":"A non-empty claim and provenance-bearing evidence units are required."}
    if adjudicator is None:
        return {"claim":claim,"verdict":"insufficient_evidence","confidence":None,"evidence":valid,
                "reason":"No model adjudicator is configured. Retrieved passages are candidates, not proof of support."}
    result=adjudicator(claim, valid)
    if not isinstance(result,dict) or result.get("verdict") not in SUPPORT_LABELS:
        raise ValueError("Adjudicator returned an invalid verdict")
    allowed={x["evidence_id"] for x in valid}
    used=result.get("evidence_ids",[])
    if not isinstance(used,list) or any(x not in allowed for x in used):
        raise ValueError("Adjudicator cited an evidence ID not supplied to it")
    return {"claim":claim,"verdict":result["verdict"],"confidence":result.get("confidence"),
            "evidence":[x for x in valid if x["evidence_id"] in used],"reason":result.get("reason","")}

def retraction_signals(crossref_record: dict | None = None, openalex_record: dict | None = None) -> dict[str, Any]:
    """Normalize available retraction/correction metadata; absence is not proof of no retraction."""
    signals=[]
    cr=crossref_record or {}
    for item in cr.get("update-to",[]) or cr.get("update_to",[]):
        typ=(item.get("type") or item.get("label") or "").lower()
        signals.append({"source":"crossref","type":typ or "update_notice","doi":item.get("DOI") or item.get("doi")})
    oa=openalex_record or {}
    if oa.get("is_retracted") is True or oa.get("is_retracted") == "true":
        signals.append({"source":"openalex","type":"retraction"})
    if any("retract" in str(s["type"]).lower() for s in signals): status="retraction_signal_found"
    elif signals: status="correction_or_update_signal_found"
    else: status="no_signal_in_supplied_metadata"
    return {"status":status,"signals":signals,"disclaimer":"Metadata signal only; confirm against publisher and authoritative notices. No signal does not establish that a paper is unretracted."}
