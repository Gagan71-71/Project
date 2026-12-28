"""Source check: does each sentence of a draft say what its cited source says?

No Streamlit here, so it can be tested directly. It reuses the deterministic claim
checks and, when one is configured, the local verifier. It flags sentences for a
person to read; it never confirms that a claim is true.
"""
from __future__ import annotations

import re
from typing import Any

from . import claim_checks as checks
from . import deliverables as dv
from . import manuscript_assistant as ma
from .claim_verification import verify_claim_checked

MISMATCH, REVIEW, UNCHECKED, NO_SOURCE, MATCH, CLEAR = (
    "mismatch", "review", "unchecked", "no_source", "match", "clear")
LABELS = {MISMATCH: "Doesn't match source", REVIEW: "Check against source", UNCHECKED: "Couldn't check",
          NO_SOURCE: "No source cited", MATCH: "Matches source", CLEAR: "No problem found by rules"}
NEEDS_ATTENTION = (MISMATCH, REVIEW, UNCHECKED, NO_SOURCE)
_RANK = (MATCH, CLEAR, REVIEW, UNCHECKED, MISMATCH)  # with several citations, the best one counts
_REASONS = {
    "numeric_mismatch": "A number differs from the source.",
    "numeric_not_found": "A number is not in the closest passage.",
    "confidence_interval_mismatch": "The confidence interval differs.",
    "population_mismatch": "It is about a different group of people or subjects.",
    "population_scope_differs": "It applies the finding to a wider or different group.",
    "non_human_evidence_for_unqualified_claim": "The source studied non-humans and the sentence does not say so.",
    "comparator_mismatch": "The comparison differs.",
    "comparator_not_found": "The comparison is not in the closest passage.",
    "polarity_reversal": "The direction or negation is reversed.",
    "causal_overstatement": "It states cause and effect more strongly than the source.",
    "certainty_upgrade": "It sounds more certain than the source.",
    "instruction_like_source_text": "The source contains text that reads like instructions.",
}
_TAG = re.compile(r"\[[^\[\]\n]{2,80}\]")
_QUOTED = re.compile(r'["“]([^"“”]{8,})["”]')
_ONES = "one two three four five six seven eight nine".split()
_WORDS = {w: i for i, w in enumerate(["zero", *_ONES, "ten", "eleven", "twelve", "thirteen", "fourteen",
                                      "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"])}
_TENS = {w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), 2)}


def spoken_numbers(text: str) -> str:
    """"sixty two percent" -> "62 percent", for narration scripts."""
    pair = re.compile(rf"\b({'|'.join(_TENS)})(?:[ -]({'|'.join(_ONES)}))?\b", re.I)
    text = pair.sub(lambda m: str(_TENS[m[1].lower()] + (_WORDS[m[2].lower()] if m[2] else 0)), text)
    # "one" alone is usually not a quantity, so it is left as written
    single = "|".join(w for w in _WORDS if w != "one")
    return re.sub(rf"\b({single})\b", lambda m: str(_WORDS[m[1].lower()]), text, flags=re.I)


def cited_sentences(draft: str) -> list[tuple[str, list[str]]]:
    """(sentence without its citation tags, tags). A tag after the full stop belongs to that sentence."""
    moved = re.sub(r"([.!?])((?:[ \t]*\[[^\[\]\n]{2,80}\])+)", r"\2\1", str(draft or ""))
    out = []
    for line in moved.splitlines():
        for start, end in checks.sentences(line):
            raw = line[start:end]
            text = " ".join(_TAG.sub("", raw).split()).replace(" .", ".")
            if len(text.split()) >= 4 or _TAG.search(raw):
                out.append((text, _TAG.findall(raw)))
    return out


def _check_one(claim: str, item: dict[str, Any], project: dict[str, Any], verifier: Any) -> dict[str, Any]:
    source = ma.source_for(item, project)
    result = {"paper": item.get("title") or "Untitled paper", "document": source["document"],
              "basis": source["basis"], "page": None, "passage": "", "reasons": []}
    text = source["text"]
    if not text:
        return {**result, "status": UNCHECKED, "reasons": ["No text of this paper is saved. Add its PDF."]}
    abstract_only = source["basis"] == "ABSTRACT_ONLY"
    view = checks.evidence_view({"evidence_id": "E1", "text": text, "source_class": "unknown",
                                 "study_design": item.get("study_design")})
    found = checks.run_checks(claim, view)
    reference = found["reference"]
    passage = reference["quote"] or ""
    start = reference["locator"]["char_start"]
    result.update(passage=passage, page=None if start is None else ma._page_of(start, source["page_starts"]))
    flags = set(found["flags"])
    reasons = [_REASONS.get(f, f.replace("_", " ").capitalize() + ".")
               for f in sorted(flags & (checks.BLOCKING | checks.CAPPING))
               if f not in ("quote_not_relevant_to_claim", "abstract_only_evidence")]
    missing = [q for q in _QUOTED.findall(claim) if not checks.locate_quote(q.rstrip(".,").casefold(), text.casefold())["verified"]]
    if missing:
        reasons.insert(0, "The quoted words are not in the source.")
    irrelevant = "quote_not_relevant_to_claim" in flags
    hard = missing or (flags & checks.BLOCKING) - {"quote_not_relevant_to_claim", "quote_not_found"}
    if hard and not abstract_only:
        status = MISMATCH
    elif reasons:
        status = REVIEW
    elif irrelevant:
        status, reasons = UNCHECKED, ["No passage in the source is close enough to compare."]
    else:
        status = CLEAR
    if verifier is not None and passage and not irrelevant:
        checked = verify_claim_checked(claim, [{"evidence_id": "E1", "text": passage,
                                                "source_class": "peer_reviewed_article"}], verifier=verifier)
        effects = {j["effect"] for part in checked["atomic_claims"] for j in part["judgments"]}
        if "contradiction" in effects:
            status, reasons = MISMATCH, reasons + ["The local model reads the passage as contradicting this."]
        elif checked["outcome"] == "supported" and status == CLEAR:
            status = MATCH
        elif checked["verifier"]["status"] == "available" and status == CLEAR:
            status, reasons = REVIEW, ["The local model could not confirm that the passage supports this."]
    if abstract_only:
        reasons.append("Only the abstract was available.")
    return {**result, "status": status, "reasons": reasons}


def check_draft(draft: str, items: list[dict[str, Any]], project: dict[str, Any], *, verifier: Any = None,
                spoken: bool = False, cache: dict | None = None) -> list[dict[str, Any]]:
    """One result per sentence of ``draft``."""
    by_tag: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        by_tag.setdefault(dv.paper_tag(item), []).append(item)
    cache = {} if cache is None else cache
    results = []
    for sentence, tags in cited_sentences(draft):
        claim = spoken_numbers(sentence) if spoken else sentence
        papers = [p for tag in tags for p in by_tag.get(tag, [])]
        if not papers:
            status, reason = ((UNCHECKED, "The citation does not match a saved paper.") if tags
                              else (NO_SOURCE, "Add a citation if this comes from a source."))
            results.append({"sentence": sentence, "status": status, "reasons": [reason], "paper": None,
                            "document": None, "basis": None, "page": None, "passage": ""})
            continue
        found = []
        for paper in papers:
            key = (claim, paper.get("id"), hash(ma.source_for(paper, project)["text"]), verifier is not None)
            if key not in cache:
                cache[key] = _check_one(claim, paper, project, verifier)
            found.append(cache[key])
        best = min(found, key=lambda r: _RANK.index(r["status"]))
        results.append({"sentence": sentence, **best})
    return results
