"""Read a whole open-access paper, then hand the model only the linked passages that bear on the question.

1. :func:`open_access_text` fetches the body from Europe PMC (open-access subset only) with its section headings.
2. :func:`linked_snippets` cuts it into sentences with the paper tree, picks the ones that report effects, name the
   question's terms, state trial safeguards or limitations, and pulls in the sentence each one refers back to or that
   refers back to it. Every sentence returned is verbatim.

Introduction, background and discussion are left out: they mostly report other people's findings. Selection is by
rule, with no model call. A paper that is not open access, or cannot be fetched, is read from its abstract.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from typing import Any, Callable, Mapping, Sequence

from . import structured_adjudication as sa
from . import structured_evidence as se

_BASE = "https://www.ebi.ac.uk/europepmc/webservices/rest"
MAX_CHARS = 12_000
# heading words -> section name; a heading that matches none keeps its parent's section
_KINDS = (("method", "methods"), ("material", "methods"), ("design", "methods"), ("statistic", "methods"),
          ("participant", "methods"), ("result", "results"), ("finding", "results"), ("experiment", "results"),
          ("limitation", "limitations"), ("conclusion", "conclusion"), ("introduction", "introduction"),
          ("background", "introduction"), ("related work", "introduction"), ("discussion", "discussion"))
_SKIPPED = ("introduction", "discussion")
_FOLLOWS = re.compile(r"^\s*(?:this|these|that|those|it|they|such|however|doing so|as a result|consequently|in contrast|"
                      r"by contrast|similarly|the (?:effect|difference|change|reduction|increase))\b", re.I)
_LIMIT = re.compile(r"\blimitations?\b|\bcaution\b|\bunderpowered\b|\bpost[- ]hoc\b|\bexploratory\b|\bwe did not\b|"
                    r"\bcannot\b|\bconfound\w*", re.I)


def _get(url: str, params: Mapping[str, Any] | None = None) -> Any:
    from .secure_egress import managed_get
    response = managed_get(url, params=dict(params or {}), headers={"User-Agent": "research-workspace"},
                           timeout=20, allowed_hosts={"www.ebi.ac.uk"})
    response.raise_for_status()
    return response


def _pmcid(paper: Mapping[str, Any], get: Callable[..., Any]) -> str:
    """The PMC id of an open-access copy, or ''. The open-access flag is always checked with Europe PMC."""
    ids = paper.get("identifiers") if isinstance(paper.get("identifiers"), Mapping) else {}
    pmcid = str(paper.get("pmcid") or ids.get("pmcid") or "").upper()
    doi = str(paper.get("doi") or ids.get("doi") or "").strip()
    pmid = str(paper.get("pmid") or ids.get("pmid") or "")
    if re.fullmatch(r"PMC\d+", pmcid):
        query = f"PMCID:{pmcid}"
    elif pmid.isdigit():
        query = f"EXT_ID:{pmid} AND SRC:MED"
    elif re.fullmatch(r"10\.\d{4,9}/[^\s\"\\]+", doi):
        query = f'DOI:"{doi}"'
    else:
        return ""
    data = get(f"{_BASE}/search", {"query": query, "format": "json", "resultType": "lite", "pageSize": 1}).json()
    for item in (data.get("resultList") or {}).get("result") or []:
        if item.get("isOpenAccess") == "Y" and re.fullmatch(r"PMC\d+", str(item.get("pmcid") or "")):
            return str(item["pmcid"])
    return ""


def _kind(title: str, parent: str) -> str:
    low = title.lower()
    return next((name for word, name in _KINDS if word in low), parent)


def _walk(node: ET.Element, section: str, out: list[tuple[str, str]]) -> None:
    for child in node:
        if child.tag == "sec":
            head = child.find("title")
            _walk(child, _kind("".join(head.itertext()) if head is not None else "", section), out)
        elif child.tag == "p":
            text = " ".join("".join(child.itertext()).split())
            if text:
                out.append((section, text))


def parse_article(xml: bytes) -> str:
    """Body paragraphs under upper-case section headings, the layout :func:`structured_evidence.build_tree` reads."""
    if b"<!ENTITY" in xml:
        return ""
    body = ET.fromstring(xml).find("body")
    if body is None:
        return ""
    paragraphs: list[tuple[str, str]] = []
    _walk(body, "body", paragraphs)
    return "\n\n".join(f"{section.upper()}:\n{text}" for section, text in paragraphs)


def open_access_text(paper: Mapping[str, Any], get: Callable[..., Any] | None = None) -> str:
    """The paper's body text, or '' when there is no open-access copy or it cannot be fetched."""
    get = get or _get
    try:
        pmcid = _pmcid(paper, get)
        return parse_article(get(f"{_BASE}/{pmcid}/fullTextXML").content) if pmcid else ""
    except Exception:  # any failure means "read the abstract", which the caller reports
        return ""


def _read_sections(text: str) -> list[Any]:
    return [s for s in se.build_tree(text)["sentences"] if s.section not in _SKIPPED]


def method_and_result_text(text: str) -> str:
    """Everything outside the introduction and discussion: where a paper states what it did."""
    return " ".join(s.text for s in _read_sections(text))


def linked_snippets(text: str, terms: Sequence[str], max_chars: int = MAX_CHARS) -> str:
    """The passages that bear on ``terms``, with the sentences linked to them, verbatim and in paper order."""
    sents = _read_sections(text)
    stems = {se.stem(w) for t in terms for w in se.words(str(t)) if len(w) > 2}
    arms = se.Arms([], [])

    def score(s: Any) -> int:
        named = len(stems & {se.stem(w) for w in se.words(s.text)})
        effect = any(e.measure != "verbal" for e in se.parse_effects(s, arms))
        safeguard = bool(sa.stated_protections(s.text) or sa.stated_protections(s.text, machine_learning=True))
        where = s.section in ("results", "conclusion")
        return 3 * effect + 2 * min(named, 3) + 4 * safeguard + 2 * bool(_LIMIT.search(s.text)) + (where and named > 0)

    ranked = sorted(((score(s), i) for i, s in enumerate(sents)), key=lambda x: (-x[0], x[1]))
    chosen: set[int] = set()
    used = 0
    for points, i in ranked:
        if points < 2:
            break
        group = {i}
        if i and _FOLLOWS.search(sents[i].text) and sents[i - 1].paragraph == sents[i].paragraph:
            group.add(i - 1)
        if i + 1 < len(sents) and _FOLLOWS.search(sents[i + 1].text) and sents[i + 1].paragraph == sents[i].paragraph:
            group.add(i + 1)
        extra = sum(len(sents[j].text) + 1 for j in group - chosen)
        if used + extra <= max_chars:
            chosen |= group
            used += extra
    blocks: list[str] = []
    last = None
    for i in sorted(chosen):
        s = sents[i]
        if (s.section, s.paragraph) != last:
            last = (s.section, s.paragraph)
            blocks.append(f"{s.section.upper()}:\n{s.text}")
        else:
            blocks[-1] += " " + s.text
    return "\n\n".join(blocks)


def deepen(paper: Mapping[str, Any], terms: Sequence[str],
           read: Callable[[Mapping[str, Any]], str] | None = None) -> dict[str, Any] | None:
    """``paper`` with its linked passages as ``full_text``, or ``None`` when only the abstract can be read."""
    text = (read or open_access_text)(paper)
    if not text:
        return None
    snippets = linked_snippets(text, terms)
    if not snippets:
        return None
    abstract = str(paper.get("abstract") or "").strip()
    head = f"ABSTRACT:\n{abstract}\n\n" if abstract else ""
    return {**paper, "full_text": head + snippets, "safeguard_text": f"{abstract} {method_and_result_text(text)}",
            "full_text_chars": len(text), "snippet_chars": len(snippets)}
