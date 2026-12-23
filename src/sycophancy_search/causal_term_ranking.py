"""Order search results by the causal wording the researcher typed, without any model call.

A paper that only mentions a term is not treated like one that reports doing the test. Each sentence that
contains a term gets one of three levels:

* ``tested``: the paper reports its own intervention or ablation, or :mod:`scientific_context` reads the
  sentence as causal evidence from a randomised or quasi-experimental design.
* ``claimed``: the sentence asserts a cause and shows no test.
* ``mentioned``: hedged, negated, proposed for later, attributed to other work, a survey, or an association.

Only ``tested`` and ``claimed`` papers move up, and only within their relevance band.
:mod:`causal_adjudicator` adds direction, effect size and causal strength from the sentence's place in the paper. The levels describe
wording; they do not show that the paper's causal conclusion is right. The patterns for a paper's own test are
lexical and have not been measured on a labelled set of papers.
"""
from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

from .causal_adjudicator import DEFAULT_FIELD, FIELDS, adjudicate_sentence, linked_sentences, strength_of
from .scientific_context import (CAUSAL_EVIDENCE, MECHANISTIC_HYPOTHESIS, NULL_FINDING,
                                 OBSERVATIONAL_ASSOCIATION, interpret_record_claim)
from .structured_adjudication import missing_protections

MAX_TERMS = 8
LEVELS = {"tested": 3, "claimed": 2, "mentioned": 1}
LABELS = {"tested": "Reports its own test", "claimed": "Claims a cause, no test seen",
          "mentioned": "Mentions the term only"}

_ACT = r"(?:ablat|interven|remov|patch|steer|suppress|zero|perturb|manipulat|randomi[sz]|mask|prun|knock)\w*"
_EFFECT = r"(?:reduc|increas|decreas|eliminat|chang|restor|mitigat|amplif|abolish|lower|rais)\w*"
_OWN_TEST = re.compile(
    rf"\bwe\s+(?:\w+ly\s+)?(?:{_ACT})"
    rf"|\bwe\s+(?:\w+ly\s+)?(?:perform|conduct|run|appl(?:y|ie)|carr(?:y|ied) out|use)\w*\s+(?:[\w-]+\s+){{0,3}}?"
    rf"(?:ablation|intervention|activation patching|steering)"
    rf"|\b(?:ablating|removing|patching|steering|suppressing|zeroing|perturbing|masking|pruning)\b[^.;]{{0,80}}\b{_EFFECT}"
    rf"|\b(?:our\s+)?(?:ablations?|interventions?|activation patching)(?:\s+(?:experiments?|studies|analys[ie]s))?\s+"
    rf"(?:show|reveal|demonstrat|confirm|indicat)\w*"
    rf"|\b{_EFFECT}\b[^.;]{{0,80}}\b(?:when|after)\s+(?:we\s+)?(?:ablating|ablate|removing|remove|patching|steering)", re.I)
_NOT_DONE = re.compile(
    r"\b(?:may|might|could|would|should|future work|we plan|propose to|hypothes\w+|potential(?:ly)?|possibly|remains? (?:unclear|unknown|to be))\b"
    r"|\b(?:no|not|never|without|lack of)\b[^.;]{0,40}\b(?:ablat|interven|causal|root cause)"
    r"|\b(?:prior|previous|earlier|existing) (?:work|studies|research)\b|\bpreviously\b|\bhas been (?:argued|suggested)\b"
    r"|\bwe (?:survey|review)\b|\bthis (?:survey|review)\b|\bliterature review\b", re.I)


def parse_terms(text: str) -> list[str]:
    """Terms separated by commas, semicolons or new lines; quotes and AND/OR between quoted terms are ignored."""
    raw = re.sub(r"[\"“”()]", ",", text or "")
    terms: list[str] = []
    for part in re.split(r"[,;\n]|\s+(?:AND|OR)\s+", raw):
        term = " ".join(part.split()).strip(" .")
        if term.upper() in {"", "AND", "OR"} or len(term) < 3:
            continue
        if term.casefold() not in {t.casefold() for t in terms}:
            terms.append(term)
    return terms[:MAX_TERMS]


def _pattern(term: str) -> re.Pattern[str]:
    words = term.split()
    if len(words) == 1 and len(term) >= 8 and term.casefold().endswith("tion"):
        words = [term[:-4]]  # "ablation" also finds "ablating"; "intervention" finds "intervene"
    return re.compile(r"\b" + r"[\s-]+".join(re.escape(w) for w in words) + r"\w*", re.I)


def _level(paper: Mapping[str, Any], sentence: str) -> str:
    if _NOT_DONE.search(sentence):
        return "mentioned"
    if _OWN_TEST.search(sentence):
        return "tested"
    reading = interpret_record_claim(dict(paper), sentence)
    label = reading.get("classification")
    if label == CAUSAL_EVIDENCE and not reading.get("abstained"):
        return "tested"
    if label in (MECHANISTIC_HYPOTHESIS, OBSERVATIONAL_ASSOCIATION, NULL_FINDING):
        return "mentioned"
    return "claimed"


STRENGTHS = {"strong": 3, "moderate": 2, "mild": 1, "none": 0}


def match_paper(paper: Mapping[str, Any], terms: Sequence[str],
                limits: Sequence[float] = FIELDS[DEFAULT_FIELD]) -> dict[str, Any] | None:
    """The strongest sentence in the title or abstract that contains one of the terms, or ``None``."""
    patterns = [(t, _pattern(t)) for t in terms]
    best: dict[str, Any] | None = None
    stated: list[dict[str, Any]] = []
    rows = linked_sentences(str(paper.get("abstract") or ""), str(paper.get("title") or ""))
    rows.append({"text": str(paper.get("title") or ""), "section": "title", "follow": "", "background": False})
    for row in rows:
        sentence = row["text"].strip()
        term = next((t for t, p in patterns if p.search(sentence)), None)
        if term is None:
            continue
        # A claim in the background section is someone else's, not this paper's.
        level = "mentioned" if row["background"] else _level(paper, sentence)
        reading = {"term": term, "level": level, "label": LABELS[level], "sentence": sentence,
                   **adjudicate_sentence(row, level, limits)}
        if best is None or _rank(reading) > _rank(best):
            best = reading
        if level != "mentioned" and (reading["effect_size"] or reading["direction"] != "not stated"):
            stated.append(reading)
    if best and best["level"] != "mentioned" and best["effect_size"] is None and best["direction"] == "not stated" and stated:
        # The test is described in one sentence and its result in another that names the same terms.
        found = max(stated, key=lambda r: r["effect_size"] is not None)
        best.update(direction=found["direction"], effect_size=found["effect_size"], context=found["sentence"],
                    strength=strength_of(best["level"], found["direction"], found["effect_size"]))
    if best:
        text = f"{paper.get('title') or ''}. {paper.get('abstract') or ''}"
        best["unconfirmed"] = best["strength"] != "none" and bool(missing_protections([text]))
    return best


def _rank(match: Mapping[str, Any]) -> tuple[int, int]:
    return LEVELS[match["level"]], STRENGTHS[match["strength"]]


def describe(match: Mapping[str, Any]) -> str:
    """One line for the result's title, e.g. "Reports its own test: ablation · negative · large (40%)"."""
    parts = [f"{match['label']}: {match['term']}"]
    if match.get("direction") not in (None, "not stated"):
        parts.append(match["direction"])
    if match.get("effect_size"):
        parts.append(f"{match['effect_size']['size']} ({match['effect_size']['value']})")
    if match.get("strength") not in (None, "none"):
        parts.append(f"{match['strength']} causal" + (" (unconfirmed)" if match.get("unconfirmed") else ""))
    return " · ".join(parts)


def _band(paper: Mapping[str, Any]) -> int:
    return {"direct": 0, "adjacent": 1}.get(str(paper.get("relevance_band")), 2)


def order_by_causal_terms(result: dict[str, Any], terms: Sequence[str], *, top_k: int,
                          limits: Sequence[float] = FIELDS[DEFAULT_FIELD]) -> dict[str, Any]:
    """Reorder ``result["top_results"]``; a matching paper outside the top list can enter it."""
    if not terms:
        return result
    papers = list(result.get("papers") or [])
    top = list(result.get("top_results") or [])
    listed = {id(p) for p in top}
    ordered_all = top + [p for p in papers if id(p) not in listed]
    for position, paper in enumerate(ordered_all, 1):
        paper.pop("causal_match", None)
        paper["relevance_position"] = position
        match = match_paper(paper, terms, limits)
        if match:
            paper["causal_match"] = match
    pool = top + [p for p in ordered_all[len(top):] if (p.get("causal_match") or {}).get("level") in ("tested", "claimed")]
    def order(paper: Mapping[str, Any]) -> tuple[int, int, int, int]:
        match = paper.get("causal_match") or {}
        moves = match.get("level") in ("tested", "claimed")
        return (_band(paper), -LEVELS[match["level"]] if moves else -1,
                -STRENGTHS[match["strength"]] if moves else 0, paper["relevance_position"])

    pool.sort(key=order)
    result["top_results"] = pool[:max(len(top), top_k)][:top_k]
    result["causal_terms"] = list(terms)
    result["relevance_list_size"] = len(top)
    return result


def relevance_only(result: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The list as it was before the causal ordering; papers added later (by NeuroSync) stay at the end."""
    size = int(result.get("relevance_list_size") or 0)
    top = list(result.get("top_results") or [])
    everything = list(result.get("papers") or [])
    original = sorted((p for p in everything if 0 < int(p.get("relevance_position") or 0) <= size),
                      key=lambda p: p["relevance_position"])
    return original + [p for p in top if not p.get("relevance_position")]
