"""One plain reuse verdict per paper, from recorded licences only.

A verdict is definite when a provider recorded a licence, and it always names
where that licence came from. "Ask first" is kept for papers with no recorded
licence: open access or a free PDF never counts as one. This is a display layer;
it does not change the licence screen in ``paper_licensing``.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from .source_access import normalise_licence

ASK_FIRST, YES, LIMITED, READ_TERMS, MIXED = "ASK_FIRST", "YES", "LIMITED", "READ_TERMS", "MIXED"
# Publisher-wide licence statements, each checked against the publisher's own page.
PUBLISHER_POLICIES = {
    "10.5121/": ("AIRCC publisher policy", "cc-by", "https://airccse.org/journal/paper.html"),
}
_ARXIV_DEFAULT = "arxiv.org/licenses/nonexclusive-distrib"
# Words that say nothing about reuse: they are treated as no licence at all.
_NOT_A_LICENCE = {"implied-oa", "unknown", "none", "n/a", "na", "not specified", "unspecified", "no license",
                  "no licence", "open access", "open", "free to read", "publicly available"}
_PUBLIC_DOMAIN_MARK = re.compile(r"^(?:https?://)?(?:www\.)?creativecommons\.org/publicdomain/mark/1\.0/?$", re.I)
_RESERVED = re.compile(r"all rights reserved|^(?:©|\(c\)|copyright\b)", re.I)
_NAMES_CC = re.compile(r"creative\s*commons|\bcc[\s-]?(?:by|0)", re.I)
AM_ONLY = "(accepted manuscript)"
_COLOURS = {YES: "green", LIMITED: "blue", READ_TERMS: "orange", MIXED: "orange", ASK_FIRST: "red"}
_FIELDS = ("license", "licence", "license_id", "licence_id", "license_name", "license_url", "licence_url")


def classify(licence: str) -> tuple[str, str] | None:
    """(code, label) for one recorded licence string or URL; None if it states no licence."""
    raw = str(licence or "").strip()
    if not raw or raw.casefold() in _NOT_A_LICENCE:
        return None
    if _ARXIV_DEFAULT in raw.casefold():
        return ASK_FIRST, "Ask first: arXiv's default licence grants no reuse"
    if raw.casefold() in {"public-domain", "public domain", "pd"} or _PUBLIC_DOMAIN_MARK.match(raw):
        return YES, "Yes (public domain)"
    if _RESERVED.search(raw) and not _NAMES_CC.search(raw):
        return ASK_FIRST, "Ask first: the record says rights are reserved"
    found = normalise_licence(raw)
    # Only a recognised name grants anything. "cc-by, but no commercial use" is not CC BY.
    if found["kind"] not in ("spdx", "versionless"):
        return READ_TERMS, "Licence recorded: read its terms"
    term = found["term"].upper()
    if term.startswith(("CC0", "CC-PDDC")):
        return YES, "Yes (CC0)"
    if term.startswith("CC-BY"):
        parts = set(term.split("-"))
        name = "CC BY" + "".join(f"-{p}" for p in ("NC", "SA", "ND") if p in parts)
        limits = [text for part, text in (("NC", "non-commercial only"), ("ND", "no sharing of adaptations"),
                                          ("SA", "share adaptations under the same licence")) if part in parts]
        if limits:
            return LIMITED, f"Limited: credit required, {', '.join(limits)} ({name})"
        return YES, f"Yes, with credit ({name})"
    return READ_TERMS, "Licence recorded: read its terms"


def _recorded(paper: Mapping[str, Any]):
    """(source, licence, url) for every licence the record carries."""
    doi = str(paper.get("doi") or paper.get("found_doi") or "").removeprefix("https://doi.org/").casefold()
    for prefix, (source, licence, url) in PUBLISHER_POLICIES.items():
        if doi.startswith(prefix):
            yield source, licence, url
    for row in [*(paper.get("licence_records") or []), *(paper.get("reuse_evidence") or [])]:
        yield row.get("source"), row.get("licence"), row.get("url")
    for provider, access in (paper.get("source_access") or {}).items():
        for term in ((access.get("licence") or {}).get("terms") or []):
            yield provider, term.get("raw") or term.get("term"), None
    for field in _FIELDS:
        value = paper.get(field)
        for text in value if isinstance(value, list) else [value]:
            if isinstance(text, str):
                yield paper.get("source") or "Paper record", text, None


def reuse_verdict(paper: Mapping[str, Any]) -> dict[str, Any]:
    """{code, label, colour, rows}; each row is one source's licence and what it allows."""
    rows, seen = [], set()
    for source, licence, url in _recorded(paper):
        verdict = classify(licence)
        if verdict is None:
            continue
        source = str(source or "Paper record")
        if (source, verdict) in seen:
            continue
        seen.add((source, verdict))
        link = url or (licence if str(licence).startswith(("https://", "http://")) else None)
        rows.append({"source": source, "licence": str(licence), "url": link,
                     "code": verdict[0], "label": verdict[1]})
    # arXiv's default licence covers only the arXiv copy; it does not limit a licensed copy elsewhere.
    granting = [r for r in rows if _ARXIV_DEFAULT not in r["licence"].casefold()]
    verdicts = {(r["code"], r["label"]) for r in granting or rows}
    if not verdicts and paper.get("lookup_failed"):
        code, label = ASK_FIRST, "Ask first: could not check " + ", ".join(paper["lookup_failed"])
    elif not verdicts and paper.get("licence_checked") is False:
        code, label = ASK_FIRST, "Ask first: licence not checked yet"
    elif not verdicts:
        code, label = ASK_FIRST, "Ask first: no recorded licence found"
    elif len(verdicts) == 1:
        code, label = next(iter(verdicts))
        if granting and len(granting) < len(rows):
            label += ", for the publisher copy, not the arXiv one"
        if granting and code in (YES, LIMITED) and all(r["source"].endswith(AM_ONLY) for r in granting):
            label += ", for the accepted manuscript only"
    else:
        code, label = MIXED, "Licences differ between sources: check the copy you use"
    return {"code": code, "label": label, "colour": _COLOURS[code], "rows": rows}


def render(st, paper: Mapping[str, Any], *, details: bool = True) -> dict[str, Any]:
    """The verdict as a coloured line, followed by where each licence came from."""
    verdict = reuse_verdict(paper)
    sources = ", ".join(dict.fromkeys(r["source"] for r in verdict["rows"]))
    st.markdown(f":{verdict['colour']}[**Reuse: {verdict['label']}**]")
    if sources:
        st.caption("Recorded by: " + sources)
    if details:
        for row in verdict["rows"]:
            link = f" · [licence]({row['url']})" if row["url"] and " " not in row["url"] and ")" not in row["url"] else ""
            st.caption(f"{row['source']}: {row['label']}{link}")
    return verdict
