"""Work out which facets a query asks for, from explicit cues only (issue #216).

The result is a suggestion with its reasons. It never changes a search by itself: with no
cue, every facet stays selected, and a suggestion is applied only when the person accepts it.
"""
from __future__ import annotations

from typing import Any
import re

from .schema import normalize_doi, normalize_issn

FACET_ORDER = ("articles", "datasets", "journals", "patents_ip", "primary_sources")

# Words that look like a cue but mean something else. They are masked before cues are read.
_NOT_CUES = re.compile(
    r"\bpatent (?:foramen ovale|ductus(?: arteriosus)?|airways?|arter(?:y|ies)|vessels?|lumen|graft|stents?|urachus|"
    r"processus vaginalis|omphalomesenteric duct)\b|"
    r"\b(?:coronary|vessel|graft|stent|airway|ductal|arterial) patency\b|"
    r"\bjournal clubs?\b|\b(?:gratitude|food|sleep|reflective|daily) journals?\b|\bjournal(?:l)?ing\b|"
    r"\b(?:gene|protein|emotion|appetite|immune|blood glucose|temperature|self) regulation\b|"
    r"\bregulation of (?:gene|protein|emotion|appetite|immune|transcription|blood|body|expression)\b|"
    r"\bpaper (?:mill|waste|industry|currency|towel|strips?)\b|\b(?:filter|tissue|ballot) papers?\b|"
    r"\b(?:court|docket) of public opinion\b|\bmedical records?\b|\b(?:vinyl|world|track) records?\b", re.I)

_CUES: tuple[tuple[str, str, str], ...] = (
    ("datasets", r"\bdata ?sets?\b|\bdata repositor(?:y|ies)\b|\bmicrodata\b|\braw data\b|\bopen data\b|\bdata (?:files?|download)\b",
     "asks for data"),
    ("patents_ip", r"\bpatents?\b|\bpatented\b|\bprior art\b|\binventors?\b|\bassignees?\b|\b(?:CPC|IPC) (?:class|code)\w*\b|"
                   r"\bintellectual property\b|\btrademarks?\b", "asks about patents or intellectual property"),
    ("journals", r"\bjournals?\b|\bISSN\b|\bimpact factor\b|\bwhere (?:to|should i|can i) publish\b|\bperiodicals?\b",
     "asks about journals"),
    ("primary_sources", r"\bclinical ?trials\.gov\b|\btrial registr(?:y|ation|ies)\b|\bregistered trials?\b|\bfederal register\b|"
                        r"\bcourt (?:cases?|records?|filings?|opinions?|rulings?)\b|\bdockets?\b|\bFOIA\b|\bregulations?\b|\blegislation\b|"
                        r"\bstatutes?\b|\bprimary sources?\b|\bgovernment (?:records?|documents?|reports?)\b|\b(?:SEC|10-K|10-Q) filings?\b|"
                        r"\barchiv(?:al|es?) (?:records?|documents?|newspapers?)\b|\bhistorical newspapers?\b",
     "asks for official or original records"),
    ("articles", r"\b(?:journal |research |review )?articles?\b|\bpapers?\b|\bstud(?:y|ies)\b|\bsystematic reviews?\b|\bmeta-?analys[ie]s\b|"
                 r"\bpreprints?\b|\bliterature\b|\bpublications?\b|\brandomi[sz]ed (?:controlled )?trials?\b", "asks for research articles"),
)
_CUE_RE = tuple((facet, re.compile(rx, re.I), reason) for facet, rx, reason in _CUES)

_IDENTIFIERS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("primary_sources", "nct", re.compile(r"\bNCT\d{8}\b", re.I)),
    ("patents_ip", "patent_number", re.compile(r"\b(?:US|EP|WO|GB|JP|CN|DE)\s?(?:\d{4}/?)?\d{6,11}\s?(?:[A-Z]\d?)?\b")),
    ("journals", "issn", re.compile(r"\b\d{4}-\d{3}[\dXx]\b")),
    ("articles", "pmid", re.compile(r"\bPMID:?\s*\d{4,9}\b", re.I)),
    ("articles", "arxiv_id", re.compile(r"\barXiv:\s*\d{4}\.\d{4,5}(?:v\d+)?\b", re.I)),
)
_DOI = re.compile(r"\b10\.\d{4,9}/\S+", re.I)
# DOI prefixes used only by data repositories (Zenodo also mints DOIs for papers, so it is not here).
_DATA_DOI_PREFIXES = ("10.5061/", "10.7910/dvn", "10.17632/", "10.3886/", "10.5255/", "10.1594/pangaea")

_REQUEST = re.compile(
    r"^\s*(?:(?:please |can you |could you )?(?:find|show|get|search(?: for)?|look for|list|give)(?: me)?\s+)?(?:the |any |some |all )?"
    r"(?:open |public |raw |research |journal |review |granted |us )*"
    r"(?:data ?sets?|patents?|journals?|articles?|papers?|studies|publications|court (?:cases|records)|regulations|primary sources|"
    r"registered trials)\s+(?:on|about|for|regarding|related to|covering|that cover|in)\s+(?=\S)", re.I)


def interpret_query(query: str) -> dict[str, Any]:
    """Suggest facets for a query and say why.

    ``explicit`` is False when nothing in the query points at a facet; ``facets`` is then all of
    them. ``search_text`` drops a leading request phrase ("datasets on"), and nothing else.
    """
    text = " ".join(str(query or "").split())
    signals: list[dict[str, str]] = []
    identifiers: list[dict[str, str]] = []
    for match in _DOI.finditer(text):
        doi = normalize_doi(match.group(0))
        if doi:
            facet = "datasets" if doi.startswith(_DATA_DOI_PREFIXES) else "articles"
            identifiers.append({"type": "doi", "value": doi, "facet": facet})
    remaining = _DOI.sub(" ", text)
    for facet, kind, rx in _IDENTIFIERS:
        for match in rx.finditer(remaining):
            value = match.group(0)
            if kind == "issn" and not normalize_issn(value):
                continue  # a year range or phone number, not an ISSN
            identifiers.append({"type": kind, "value": value, "facet": facet})
    signals += [{"facet": i["facet"], "cue": i["value"], "reason": f"contains a {i['type'].replace('_', ' ')}"} for i in identifiers]
    masked = _NOT_CUES.sub(lambda m: " " * len(m.group(0)), text)
    # "journal article" asks for an article; "patent study" asks about patents.
    masked_for = {"journals": re.sub(r"\bjournal (?=articles?|papers?)", " " * 8, masked, flags=re.I)}
    for facet, rx, reason in _CUE_RE:
        match = rx.search(masked_for.get(facet, masked))
        if match:
            signals.append({"facet": facet, "cue": match.group(0), "reason": reason})
    wanted = {s["facet"] for s in signals}
    facets = [f for f in FACET_ORDER if f in wanted] or list(FACET_ORDER)
    search_text = _REQUEST.sub("", text).strip()
    if _NOT_CUES.match(text) or not search_text:
        search_text = text
    return {"query": text, "facets": facets, "explicit": bool(wanted), "signals": signals, "identifiers": identifiers,
            "search_text": search_text}


def provider_contribution(result: dict[str, Any]) -> list[dict[str, Any]]:
    """What each provider added: records returned, records kept, and duplicates of another provider's record.

    A provider that could not be searched has ``None`` counts. It is not the same as zero results.
    """
    kept: dict[tuple[str, str], int] = {}
    for ranked in [*result["results"], *result["restricted_results"]]:
        key = (ranked["item"].facet, ranked["item"].provider)
        kept[key] = kept.get(key, 0) + 1
    rows = []
    for d in result["provider_diagnostics"]:
        searched = d["status"] in {"success", "zero_results"}
        count = kept.get((d["facet"], d["provider"]), 0)
        rows.append({"facet": d["facet"], "provider": d["provider"], "status": d["status"],
                     "returned": d["records_returned"] if searched else None, "kept": count if searched else None,
                     "duplicates_of_other_records": d["records_returned"] - count if searched else None})
    return rows
