"""Two-stage causal ranking with an LLM inside Formidable's rules and verification floor.

Stages
1. **Wide search.** The question is widened by an LLM (or by the proposition's own words when no LLM is given):
   drug-class members, synonyms for the outcome and the population. The terms only widen the search and the
   candidate pool; they are never evidence. Candidates are primary studies, ranked by BM25 on the widened terms.
2. **Rerank.** The LLM reads every candidate sentence by sentence (ids like ``PMID:s4``) and judges fit to the
   proposition (population, exposure, comparator, outcome), study design and skew, under Formidable's rules
   (``RULES``). The floor checks each "match" claim: it must cite a sentence of that paper that names one of the
   widened terms for that field. Papers whose four fits are all verified come first, randomised before
   non-randomised (stated design hierarchy); then partial matches; then the rest.
3. **Adjudicate.** The LLM compares the top papers and gives statements and a verdict. The floor:
   - each statement must cite a real sentence id and the number it relies on; that number must be one the rule
     parser read from the sentence, and the claimed direction and significance must equal the rule reading
     (an explicit orientation flip is allowed and logged);
   - strength can be no higher than the rule grade (``causal_semantic_match.grade_strength``);
   - SUPPORTED or REFUTED needs a rule-verified, significant, randomised statement from a fully matched paper,
     with no verified significant result the other way; CONTEXT_DEPENDENT needs verified results that differ;
     ASSOCIATION_ONLY needs a verified significant result; otherwise the verdict falls to INSUFFICIENT_EVIDENCE.

**The LLM adjudicates by default.** The rule reader and its LightGBM gate do not take part in the verdict: every
sentence of the top papers goes to the LLM, labelled with its section, and the floor above checks what it says. The
rule reader still labels each candidate for the one-sidedness (skew) audit, which never sets a verdict.

``run(rule_reader=True)`` restores the earlier design: Formidable's own reading sits between rerank and verdict
(``causal_paper_ranking.paper_causal_profile``), with the LightGBM gate's probability for each reading, then
**common ground**: each LLM statement is compared with that reading of the same sentence, and a statement that
conflicts with a reading the gate scores at or above its own threshold is set aside.

Every step writes a log naming the rule applied. The LLM is any client with ``complete_json(system, payload)``,
for example ``claude_code_client.ClaudeCodeClient`` (Claude through the user's subscription) or
``ReplayClient`` (answers recorded earlier, keyed the same way as ``ClaudeCodeClient``'s cache).
Nothing here makes a network call itself.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

from . import causal_semantic_match as csm
from . import evidence_quality as eq
from . import llm_guardrails as gr
from . import structured_adjudication as sa
from . import structured_adjudication as sar
from . import structured_evidence as se
from .ranker import bm25_scores

SCHEMA_VERSION = "causal-llm-pipeline-v1"
FIELDS = ("population", "exposure", "comparator", "outcome")
STATUSES = {"SUPPORTED", "REFUTED", "ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE", "CONTEXT_DEPENDENT"}
DIRECTIONS = {"increase", "decrease", "no_clear_difference", "unclear"}
GRADES = ["none", "mild", "moderate", "strong"]
NON_PRIMARY = re.compile(r"\b(?:review|meta-analysis|systematic review|editorial|comment|letter|guideline|news|"
                         r"practice guideline|consensus)\b", re.I)

# Formidable's rules, given to the LLM and named in every log line that applies one.
RULES = {
    "R1_direction": "Direction is exposure versus comparator. A ratio below 1 means lower in the exposure group; "
                    "check which group the ratio is for and say so if it is the comparator's.",
    "R2_significance": "Significant only when the interval excludes no effect (1 for ratios, 0 for differences) or "
                       "p < 0.05. A non-significant result is no clear difference, not proof of no effect, unless "
                       "a prespecified margin is excluded.",
    "R3_strength": "Grade strength from the numbers: ratio |ln| < 0.11 small (mild), < 0.36 moderate, otherwise "
                   "large (strong); an interval bound within 5% of no effect is mild; non-randomised evidence is at "
                   "most mild as causal evidence; no clear difference is none.",
    "R4_fit": "Population, exposure, comparator and outcome must match the proposition in substance, not word for "
              "word. A named member of a drug class counts as the class. Placebo, no treatment, usual care or an "
              "untreated control counts as the control, also when both arms could take the same background therapy. "
              "A population with the proposition's condition counts even if it is a narrower or broader group of it "
              "(say how it differs). The proposition's outcome counts when reported alone or as the primary composite "
              "built around it. A different outcome, a component only, another condition, or another drug class is "
              "not a match; say which field differs.",
    "R5_indirect": "Indirect links do not establish the outcome: a surrogate or mediator (for example HbA1c or "
                   "blood pressure), a different outcome, a result conditional on another event (for example after "
                   "hypoglycaemia), or a subgroup. Report them as indirect and do not use them as the main reading.",
    "R6b_rate_up": "Observational evidence may carry SUPPORTED or REFUTED, at low certainty, only when no matching "
                   "randomised result exists and two or more independent observational studies show a large effect "
                   "(ratio <= 0.5 or >= 2) or a dose-response gradient in the same direction, with none against.",
    "R4b_scope": "When the proposition states a treatment window or dose, a paper that only enrols past that window "
                 "or only gives another dose does not match; say so in the fit reason.",
    "R14_null_weight": "A larger randomised trial with no clear difference whose interval rules out the effect the "
                       "supporting trials claim counts against SUPPORTED or REFUTED.",
    "R6_design": "Design ladder (each paper's evidence.design gives its rung and what it rests on): meta-analysis "
                 "of trials > large randomised trial > randomised trial > prespecified subgroup > observational > "
                 "post hoc > uncontrolled > animal or laboratory > survey, opinion and social-media or web data. "
                 "A lower rung never outranks a matching higher rung because its words fit better. Observational "
                 "evidence alone is ASSOCIATION_ONLY at most, except as R6b allows. Extended follow-up after a trial ended is weaker than "
                 "the trial itself. Surveys, opinion and online user data are not evidence of an effect.",
    "R7_skew": "Skew: use the audit flags and each paper's own skew (sub-population, post hoc analysis, "
               "single-centre, open-label, small size, duplicate reports of one trial) to rank lower. Skew is never "
               "evidence for or against an effect.",
    "R8_verdict": "SUPPORTED needs significant randomised evidence in the proposition's direction from matching "
                  "papers. REFUTED needs significant randomised evidence the other way or an excluded margin. "
                  "Results that differ go to CONTEXT_DEPENDENT only when a stated context difference explains them; "
                  "otherwise INSUFFICIENT_EVIDENCE. Do not abstain only because the best trials match closely rather "
                  "than exactly: when matching randomised trials agree and are significant, give the verdict and note "
                  "the differences.",
    "R9_quote": "Use only the sentences given. Cite sentence ids and the exact number a statement relies on. "
                "Add no facts, numbers or studies.",
    "R10_quality": "Use each paper's quality signals (randomised, blinded or placebo, registered, prespecified "
                   "outcome, interval reported, multicentre, sample size), each shown with its sentence, to weigh "
                   "papers on the same rung. Missing from an abstract is not proof of missing from the study.",
    "R11_integrity": "A paper flagged for an expression of concern or a newer version is read with caution and "
                     "named as such. A paper labelled superseded keeps its label in your reasoning: a newer paper "
                     "at least as strong reports a conflicting result.",
    "R12_contradiction": "Weigh disagreeing results by the weights given (design, quality, integrity, size), not "
                         "by how many papers fall on each side.",
    "R13_popularity": "Citation counts, attention and trends are not evidence and are not given to you.",
}


def rules_text() -> str:
    return "\n".join(f"{k}: {v}" for k, v in RULES.items())


EXPAND_SYSTEM = (
    "You widen a causal research question for a literature search. Return JSON: {\"exposure_terms\": [...], "
    "\"comparator_terms\": [...], \"population_terms\": [...], \"outcome_terms\": [...], \"queries\": [...]}. "
    "Terms are short words or phrases a paper would use: for a drug class list its named members and their "
    "abbreviations; for an outcome list synonyms and the usual abbreviations. At most 15 terms per field and 5 "
    "search queries. These terms only widen the search; they are not evidence.")

RERANK_SYSTEM = (
    "You rerank candidate papers for a causal question under these rules:\n" + rules_text() + "\n"
    "Each paper is given as numbered sentences (ids like PMID:s4; PMID:title is the title). For EVERY paper judge "
    "each field of the proposition. Return JSON: {\"papers\": [{\"paper_id\": str, \"population\": {\"match\": "
    "bool, \"sentence_ids\": [str], \"reason\": str}, \"exposure\": {...}, \"comparator\": {...}, \"outcome\": "
    "{...}, \"design\": str, \"skew\": [str], \"indirect\": [str], \"same_trial_as\": [paper ids reporting the "
    "same trial], \"rules_applied\": [rule ids]}], \"order\": "
    "[paper ids, best primary evidence first], \"log\": [str]}. A match must cite the sentence that shows it.")

ADJUDICATE_SYSTEM = (
    "You compare the top papers for a causal question and give the verdict under these rules:\n" + rules_text()
    + "\nReturn JSON: {\"statements\": [{\"paper_id\": str, \"sentence_id\": str, \"value\": str (the exact "
    "number the statement relies on, as written, or \"\" for a verbal statement), \"orientation\": "
    "\"exposure_vs_comparator\" or \"comparator_vs_exposure\", \"direction\": increase|decrease|"
    "no_clear_difference, \"significant\": bool, \"strength\": none|mild|moderate|strong, \"indirect\": bool, "
    "\"rules_applied\": [rule ids], \"reason\": str}], \"causal_status\": SUPPORTED|REFUTED|ASSOCIATION_ONLY|"
    "INSUFFICIENT_EVIDENCE|CONTEXT_DEPENDENT, \"direction\": increase|decrease|no_clear_difference|unclear, "
    "\"strength\": none|mild|moderate|strong, \"reasoning\": [{\"text\": str, \"sentence_ids\": [str], "
    "\"rules_applied\": [rule ids]}]}.")


# --------------------------------------------------------------------------- clients

class PendingLLMCall(RuntimeError):
    """The replay client has no recorded answer for this call; the prompt was written out."""

    def __init__(self, key: str, path: Path | None):
        super().__init__(f"no recorded answer for call {key[:12]}" + (f"; prompt written to {path}" if path else ""))
        self.key, self.path = key, path


def call_key(system: str, payload: Mapping[str, Any], model: str | None = None) -> str:
    """Same key as ``ClaudeCodeClient._key`` so recorded answers can be replayed by either client."""
    blob = json.dumps({"model": model, "system": system, "payload": payload}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


class ReplayClient:
    """Answers from a cache file in ``ClaudeCodeClient``'s format; writes unanswered prompts to ``pending_dir``."""

    def __init__(self, cache_path: str | Path, pending_dir: str | Path | None = None, model: str | None = None):
        self.cache_path, self.model = Path(cache_path), model
        self.pending_dir = Path(pending_dir) if pending_dir else None
        self.cache: dict[str, dict] = {}
        if self.cache_path.is_file():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                try:
                    row = json.loads(line)
                    self.cache[row["key"]] = row["response"]
                except (ValueError, KeyError, TypeError):
                    continue

    def complete_json(self, system: str, payload: dict[str, Any]) -> dict[str, Any]:
        key = call_key(system, payload, self.model)
        if key in self.cache:
            return dict(self.cache[key])
        path = None
        if self.pending_dir:
            self.pending_dir.mkdir(parents=True, exist_ok=True)
            path = self.pending_dir / f"{key[:16]}.json"
            path.write_text(json.dumps({"key": key, "system": system, "payload": payload}, ensure_ascii=False,
                                       indent=1), encoding="utf-8")
        raise PendingLLMCall(key, path)


def record_answer(cache_path: str | Path, key: str, response: Mapping[str, Any]) -> None:
    p = Path(cache_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"key": key, "response": dict(response)}, ensure_ascii=False) + "\n")


# --------------------------------------------------------------------------- stage 1: wide search

def _clean_terms(values: Any, limit: int) -> list[str]:
    out = []
    for v in values if isinstance(values, list) else []:
        if isinstance(v, str) and 1 < len(v.strip()) <= 80 and v.strip().lower() not in {x.lower() for x in out}:
            out.append(v.strip())
    return out[:limit]


def expand_question(question: str, proposition: Mapping[str, Any], client: Any = None) -> dict[str, Any]:
    base = {f"{f}_terms": [str(proposition.get(f, ""))] if proposition.get(f) else [] for f in FIELDS}
    out = {**base, "queries": [question], "source": "proposition words only", "log": []}
    if client is None:
        out["log"].append("no LLM: terms are the proposition's own words")
        return out
    try:
        raw = client.complete_json(EXPAND_SYSTEM, {"question": question, "proposition": dict(proposition)})
    except PendingLLMCall:
        raise
    except Exception as exc:
        out["log"].append(f"expansion call failed ({type(exc).__name__}); proposition words used")
        return out
    for f in FIELDS:
        terms = _clean_terms(raw.get(f"{f}_terms"), 15)
        out[f"{f}_terms"] = base[f"{f}_terms"] + [t for t in terms if t.lower() not in
                                                  {x.lower() for x in base[f"{f}_terms"]}]
    out["queries"] = _clean_terms(raw.get("queries"), 5) or [question]
    out["source"] = "llm expansion (search only, never evidence)"
    out["log"].append(f"expansion: {sum(len(out[f'{f}_terms']) for f in FIELDS)} terms, {len(out['queries'])} queries")
    return out


def is_retracted(paper: Mapping[str, Any]) -> bool:
    types = " ".join(paper.get("publication_types") or [])
    return bool(re.search(r"\bretracted publication\b|\bretraction of publication\b", types, re.I)
                or re.match(r"\s*(?:\[?retracted\]?|withdrawn)\b", str(paper.get("title") or ""), re.I))


def is_primary(paper: Mapping[str, Any]) -> bool:
    types = " ".join(paper.get("publication_types") or [])
    return not NON_PRIMARY.search(types) and not re.search(r"\b(?:meta-analysis|systematic review)\b",
                                                         str(paper.get("title") or ""), re.I)


def _names_any(text: str, terms: Sequence[str]) -> bool:
    return bool(terms) and _names_term(text, terms) is not None


_RCT_TYPE = re.compile(r"\brandomi[sz]ed controlled trial\b|\bpragmatic clinical trial\b|\bequivalence trial\b|"
                       r"\bclinical trial, phase (?:iii|iv)\b", re.I)


def select_candidates(papers: Sequence[Mapping[str, Any]], expansion: Mapping[str, Any],
                      limit: int = 60, rct_cap: int = 90) -> tuple[list[dict[str, Any]], list[str]]:
    """Primary studies only, deduplicated, then kept by relevance tier and BM25 on the widened terms.

    Wider without more noise: a paper that names both a widened exposure term and a widened outcome term (tier A)
    comes before one that names only one of them (tier B), and one that names neither (tier C) comes last. Within a
    tier, BM25 on the widened terms decides. ``limit`` papers are kept, and every tier-A paper PubMed tags as a
    randomised trial is kept even past the limit (up to ``rct_cap`` papers in all), so a large trial that uses
    different words is not cut by the word-match score alone (the TOGETHER case)."""
    log, seen, pool = [], set(), []
    for p in papers:
        pid = str(p.get("pmid") or p.get("id") or "")
        if not pid or pid in seen:
            continue
        seen.add(pid)
        integ = eq.integrity(p)
        if is_retracted(p) or integ["status"] == "excluded":
            log.append(f"{pid}: left out, retracted" + (" (retraction notice)" if "retraction_notice" in
                                                        integ["flags"] else ""))
            continue
        if not is_primary(p):
            log.append(f"{pid}: left out, not a primary study ({', '.join(p.get('publication_types') or [])})")
            continue
        pool.append(eq.strip_popularity(p))
    query = " ".join(t for f in FIELDS for t in expansion.get(f"{f}_terms", []))
    scores = bm25_scores(query, [dict(p, full_text=str(p.get("abstract") or p.get("text") or "")) for p in pool])
    exp_t, out_t = list(expansion.get("exposure_terms") or []), list(expansion.get("outcome_terms") or [])

    def tier(p: Mapping[str, Any]) -> int:
        text = f"{p.get('title') or ''} {p.get('abstract') or p.get('text') or ''}"
        e, o = _names_any(text, exp_t), _names_any(text, out_t)
        return 0 if (e and o) else 1 if (e or o) else 2

    tiers = [tier(p) for p in pool]
    order = sorted(range(len(pool)), key=lambda i: (tiers[i], -scores[i], str(pool[i].get("pmid"))))
    keep = order[:limit]
    extra = [i for i in order[limit:] if tiers[i] == 0
             and _RCT_TYPE.search(" ".join(pool[i].get("publication_types") or []))][:max(0, rct_cap - len(keep))]
    picked = [dict(pool[i], wide_score=round(scores[i], 4), relevance_tier="ABC"[tiers[i]]) for i in keep + extra]
    counts = {t: tiers.count(n) for n, t in enumerate("ABC")}
    log.append(f"{len(pool)} primary studies (tier A names exposure and outcome: {counts['A']}, B one of them: "
               f"{counts['B']}, C neither: {counts['C']}); kept the top {len(keep)} by tier then BM25"
               + (f", plus {len(extra)} more tier-A randomised trials" if extra else ""))
    return picked, log


# --------------------------------------------------------------------------- sentence sheets

def paper_sheet(paper: Mapping[str, Any]) -> dict[str, Any]:
    pid = str(paper.get("pmid") or paper.get("id"))
    text = str(paper.get("full_text") or paper.get("text") or paper.get("abstract") or "")
    tree = se.build_tree(text, str(paper.get("title") or ""))
    arms = se.Arms([], [])
    sentences = {f"{pid}:title": {"text": str(paper.get("title") or ""), "effects": []}}
    for s in tree["sentences"]:
        effs = [e for e in se.parse_effects(s, arms) if e.measure != "verbal"]
        rows = [{"measure": e.measure, "point": e.point, "ci": [e.low, e.high] if e.low is not None else None,
                 "p": list(e.p) if e.p else None, "significant": e.significant, "direction": e.direction} for e in effs]
        # Forms the rule reader misses (percent changes, unlabelled ratios), so the floor can check them.
        extra = gr.extra_effects(s.text, [r["point"] for r in rows if r["direction"] != "unclear"])
        cited = {e["cited_point"] for e in extra}
        rows = [r for r in rows if not (r["direction"] == "unclear" and r["point"] in cited)] + extra
        sentences[f"{pid}:s{s.sid}"] = {"text": s.text, "section": s.section, "start": s.start, "end": s.end,
                                        "effects": rows}
    design = str(paper.get("design") or "")
    # "unknown" metadata is no design: let the paper's own words decide (randomly assigned, post hoc, ...).
    probe = "" if design.strip().lower() in ("", "unknown", "not reported") else design
    # PubMed's own type wins over background words ("observational studies suggest ..." in a trial's CONTEXT).
    if not probe and re.search(r"\brandomi[sz]ed controlled trial\b", " ".join(paper.get("publication_types") or []), re.I):
        probe = "randomized controlled trial"
    return {"paper_id": pid, "title": paper.get("title", ""), "design": design, "withheld": gr.withheld_sentences(sentences),
            "publication_types": list(paper.get("publication_types") or []),
            "tier": sa.design_tier(probe, f"{paper.get('title') or ''} {text}"), "secondary_report": secondary_report(paper),
            "evidence": eq.profile(paper), "year": _year(paper), "sentences": sentences,
            "population_signature": eq.population_signature(paper)}


_SECONDARY = re.compile(r"\b(?:sub-?group|post[- ]hoc|secondary analys[ie]s|sub-?stud(?:y|ies)|pre-?specified analys[ie]s|"
                        r"exploratory analys[ie]s|pooled analys[ie]s|design and baseline|rationale and design|"
                        r"baseline characteristics|extended follow-up|follow-up of|long-term follow-up|"
                        r"according to|by (?:severity|baseline|age|sex)|across (?:the )?(?:\w+ )?(?:trials|subgroups))\b", re.I)


def secondary_report(paper: Mapping[str, Any]) -> str:
    """Why a paper reads as a secondary report of a trial (subgroup, post hoc, design paper, follow-up), else ''."""
    title = str(paper.get("title") or "")
    m = _SECONDARY.search(title)
    if m:
        return f"title: {m.group(0)}"
    head = " ".join(str(paper.get("abstract") or paper.get("text") or "").split()[:60])
    m = re.search(r"\b(?:post[- ]hoc|secondary analys[ie]s|sub-?group analys[ie]s|exploratory analys[ie]s)\b", head, re.I)
    return f"opening: {m.group(0)}" if m else ""


def _evidence_payload(sheet: Mapping[str, Any]) -> dict[str, Any]:
    ev = sheet.get("evidence") or {}
    d, q, i = ev.get("design", {}), ev.get("quality", {}), ev.get("integrity", {})
    return {"design": {"rung": d.get("rank"), "label": d.get("label"), "basis": d.get("basis"),
                       "sample_size": d.get("sample_size")},
            "quality_signals": {k: v.get("quote") or v.get("value") for k, v in (q.get("signals") or {}).items()
                                if v.get("present")},
            "integrity": {"status": i.get("status"), "flags": i.get("flags")},
            "evidence_weight": ev.get("evidence_weight"), "year": sheet.get("year")}


def _sheet_payload(sheet: Mapping[str, Any]) -> dict[str, Any]:
    return {"paper_id": sheet["paper_id"], "publication_types": sheet["publication_types"],
            "design_tier_by_rule": sheet["tier"], "evidence": _evidence_payload(sheet),
            "sentences": [{"id": k, "text": gr.WITHHELD_TEXT if k in sheet.get("withheld", ()) else v["text"],
                           # Where the sentence sits in the paper, when the source says (results, methods, ...).
                           **({"section": v["section"]} if v.get("section") not in (None, "", "body") else {})}
                          for k, v in sheet["sentences"].items()]}


def _names_term(text: str, terms: Sequence[str]) -> str | None:
    low = text.lower()
    for t in terms:
        stems = [se.stem(w) for w in se.words(t)]
        if stems and all(any(se.stem(w) == st for w in se.words(low)) for st in stems):
            return t
    return None


# --------------------------------------------------------------------------- scope: time window and dose (R4b)

_UNIT_H = r"(?:h|hr|hrs|hours?)"
_UNIT_MIN = r"(?:min|minutes?)"


def _to_hours(v: str, unit: str) -> float:
    x = float(v)
    return x / 60 if re.match(r"min", unit, re.I) else x


def asked_window(text: str) -> tuple[float, float] | None:
    """The time window a question or proposition asks about, in hours: "within 4.5 hours" -> (0, 4.5);
    "3 to 4.5 hours" -> (3, 4.5)."""
    t = str(text or "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:to|-|–|and)\s*(\d+(?:\.\d+)?)\s*(" + _UNIT_H + "|" + _UNIT_MIN + r")\b", t, re.I)
    if m:
        return _to_hours(m.group(1), m.group(3)), _to_hours(m.group(2), m.group(3))
    m = re.search(r"\b(?:within|up to|less than|under|no later than|<=?|≤)\s*(\d+(?:\.\d+)?)\s*(" + _UNIT_H + "|"
                  + _UNIT_MIN + r")\b", t, re.I)
    if m:
        return 0.0, _to_hours(m.group(1), m.group(2))
    return None


_WINDOW_CONTEXT = re.compile(r"\b(?:onset|injury|injured|randomi[sz]|treat|enrol|given|administ|start|initiat|"
                             r"symptom|stroke|arrival|admission|time to|from|after|within|between)\w*", re.I)


_MEASURE_TIME = re.compile(r"\b(?:scan|CT|MRI|imaging|measured|measurement|follow-up|assessed|sample[sd]?)\b", re.I)


def paper_windows(text: str) -> list[tuple[float, float, str]]:
    """Treatment windows a paper states (for enrolment or for a result stratum), in hours, with the words used.

    Only windows with treatment-timing words nearby count ("within 3 hours of injury", "1 to 3 h after onset",
    "<=1 h"), so a scan time ("CT at 24-48 hours") is not read as an enrolment window."""
    out = []
    t = str(text or "").replace("≤", "<=").replace("·", ".")
    def ctx(m):
        # A measurement time ("a second scan 24-48 hours later", "CT at 24 h") is not a treatment window.
        if _MEASURE_TIME.search(t[max(0, m.start() - 50):m.start()]) or re.match(r"\s*(?:later|after (?:the )?"
                                                                                  r"(?:first|initial|baseline))",
                                                                                  t[m.end():m.end() + 30], re.I):
            return None
        return _WINDOW_CONTEXT.search(t[max(0, m.start() - 60):m.end() + 40])
    for m in re.finditer(r"(?:between\s*)?(\d+(?:\.\d+)?)\s*(?:to|-|–|and)\s*(\d+(?:\.\d+)?)\s*(" + _UNIT_H + "|"
                         + _UNIT_MIN + r")\b", t, re.I):
        if ctx(m):
            out.append((_to_hours(m.group(1), m.group(3)), _to_hours(m.group(2), m.group(3)), m.group(0)))
    for m in re.finditer(r"(?:\b(?:within|up to|less than|under|no later than)\s*|<=?\s*)(\d+(?:\.\d+)?)\s*("
                         + _UNIT_H + "|" + _UNIT_MIN + r")\b", t, re.I):
        if ctx(m):
            out.append((0.0, _to_hours(m.group(1), m.group(2)), m.group(0)))
    return out


_DOSE = re.compile(r"(\d+(?:\.\d+)?)\s*(mg/kg|µg/kg|mcg/kg|mg|µg|mcg|g|iu|units?)(?:\s*(?:per|/)\s*(day|d|week|wk))?\b", re.I)


def _doses(text: str) -> set[str]:
    return {f"{float(m.group(1)):g} {m.group(2).lower().replace('µg', 'mcg')}" + (f"/{m.group(3)[0].lower()}"
            if m.group(3) else "") for m in _DOSE.finditer(str(text or ""))}


def scope_problem(paper_text: str, proposition: Mapping[str, Any]) -> str:
    """R4b: the paper's treatment window or dose does not fit the one the proposition asks about.

    Time: a window the question states ("within 4.5 hours"); the paper is out of scope when every window it states
    reaches past the asked window (ECASS II, 0-6 h; ATLANTIS, 3-5 h) and no stated window lies inside it.
    Dose: a dose the proposition states; the paper is out of scope when it states doses of the same unit and none
    equals the asked dose. Both stay silent when the question or paper states nothing."""
    window = asked_window(" ".join(str(proposition.get(k) or "") for k in ("time_window", "population", "exposure")))
    if window:
        ws = paper_windows(paper_text)
        inside = [w for w in ws if w[0] >= window[0] - 1e-9 and w[1] <= window[1] + 1e-9]
        past = [w for w in ws if w[1] > window[1] + 1e-9]
        if past and not inside:
            return (f"R4b time window: the paper enrols {past[0][2]!r}, past the asked {window[0]:g} to {window[1]:g} "
                    "hours, and reports no result inside it")
    dose_q = _doses(str(proposition.get("dose") or proposition.get("exposure") or ""))
    if dose_q:
        unit = {d.split(" ", 1)[1] for d in dose_q}
        stated = {d for d in _doses(paper_text) if d.split(" ", 1)[1] in unit}
        if stated and not (stated & dose_q):
            return f"R4b dose: the paper states {sorted(stated)[:3]}, not the asked {sorted(dose_q)}"
    return ""


# --------------------------------------------------------------------------- R14: a big null trial counts

def _log_width(ci: Sequence[float] | None) -> float | None:
    import math
    if not ci or ci[0] is None or ci[1] is None or ci[0] <= 0 or ci[1] <= 0:
        return None
    return math.log(ci[1]) - math.log(ci[0])


def null_outweighs(support: Sequence[Mapping[str, Any]], nulls: Sequence[Mapping[str, Any]], direction: str,
                   sizes: Mapping[str, Any]) -> list[str]:
    """R14: randomised results with no clear difference that rule out the effect the supporting trials claim.

    A null result blocks SUPPORTED/REFUTED when its interval excludes every supporting point estimate (for a
    claimed decrease: its lower bound is above the largest supporting ratio) and it carries at least as much
    information: at least as many participants as all supporting trials together, or, when sizes are unknown, a
    narrower interval than the narrowest supporting one. ISIS-4 (RR 1.06, 0.99 to 1.13; 58,050 patients) against
    LIMIT-2 (RR 0.76; 2,316) is the classic case. Returns the blocking reasons."""
    pts = [(c, (c.get("rule_reading") or {})) for c in support]
    pts = [(c, r) for c, r in pts if r.get("measure") == "ratio" and r.get("point") is not None]
    if not pts:
        return []
    sup_n = [sizes.get(c["paper_id"]) for c, _ in pts]
    total = sum(n for n in sup_n if n) if all(sup_n) else None
    min_w = min((w for w in (_log_width(r.get("ci")) for _, r in pts) if w is not None), default=None)
    out = []
    for c in nulls:
        r = c.get("rule_reading") or {}
        ci = r.get("ci")
        if r.get("measure") != "ratio" or not ci or ci[0] is None or ci[1] is None:
            continue
        excludes = (ci[0] > max(x["point"] for _, x in pts)) if direction == "decrease" else \
            (ci[1] < min(x["point"] for _, x in pts)) if direction == "increase" else False
        if not excludes:
            continue
        n = sizes.get(c["paper_id"])
        heavier = (n and total and n >= total) or (not (n and total) and min_w is not None and
                                                   (_log_width(ci) or 9) < min_w)
        if heavier:
            out.append(f"{c['paper_id']} {c['sentence_id']}: no clear difference ({r.get('point')}, {ci[0]} to "
                       f"{ci[1]}{f', n={n}' if n else ''}) rules out the supporting estimates "
                       f"({', '.join(str(x['point']) for _, x in pts)}{f', n={total}' if total else ''})")
    return out


# --------------------------------------------------------------------------- systematic reviews as a cross-check

def select_reviews(papers: Sequence[Mapping[str, Any]], expansion: Mapping[str, Any], limit: int = 5) -> list[dict]:
    """Systematic reviews and meta-analyses in the pool that name an exposure and an outcome term (not retracted).
    They never enter adjudication (their trials would count twice); they check the verdict."""
    exp_t, out_t = list(expansion.get("exposure_terms") or []), list(expansion.get("outcome_terms") or [])
    out = []
    for p in papers:
        if is_retracted(p) or is_primary(p):
            continue
        types = " ".join(p.get("publication_types") or [])
        if not re.search(r"\bmeta-analysis\b|\bsystematic review\b", types + " " + str(p.get("title") or ""), re.I):
            continue
        text = f"{p.get('title') or ''} {p.get('abstract') or ''}"
        if _names_any(text, exp_t) and _names_any(text, out_t):
            out.append(dict(p))
    query = " ".join(t for f in FIELDS for t in expansion.get(f"{f}_terms", []))
    if not out:
        return []
    scores = bm25_scores(query, [dict(p, full_text=str(p.get("abstract") or "")) for p in out])
    order = sorted(range(len(out)), key=lambda i: -scores[i])
    return [out[i] for i in order[:limit]]


def review_check(reviews: Sequence[Mapping[str, Any]], expansion: Mapping[str, Any],
                 verdict: Mapping[str, Any], want: str) -> dict[str, Any]:
    """Each review's pooled ratio on the outcome (rule parser), compared with the verdict.

    disagrees: a significant pooled result the other way, or, under SUPPORTED/REFUTED, a pooled no-clear-difference
    whose interval excludes an appreciable effect (0.75 to 1.25). agrees: a significant pooled result in the
    verdict's direction. Reviews never change the verdict; a disagreeing review lowers certainty in the appraisal."""
    out_t = list(expansion.get("outcome_terms") or [])
    rows = []
    vdir = verdict.get("direction")
    for p in reviews:
        sheet = paper_sheet(p)
        best = None
        exp_t = list(expansion.get("exposure_terms") or [])
        for sid, s in sheet["sentences"].items():
            # The pooled sentence itself must name the outcome and the exposure (a review of several drugs or a
            # USPSTF review of several vitamins reports each separately).
            if (out_t and not _names_any(s["text"], out_t)) or (exp_t and not _names_any(s["text"], exp_t)):
                continue
            for e in s["effects"]:
                if e["measure"] == "ratio" and e.get("ci") and e["direction"] in ("increase", "decrease", "none"):
                    best = best or (sid, s["text"], e)
        if best is None:
            rows.append({"paper_id": sheet["paper_id"], "title": p.get("title"), "reading": "no pooled ratio read"})
            continue
        sid, text, e = best
        d = {"none": "no_clear_difference"}.get(e["direction"], e["direction"])
        # A survival ratio on a death or mortality question points the other way.
        if re.search(r"\bsurviv", text, re.I) and any(re.search(r"death|mortality|died", t, re.I) for t in out_t) \
                and d in ("increase", "decrease"):
            d = "decrease" if d == "increase" else "increase"
        if e["significant"] and d in ("increase", "decrease"):
            state = "agrees" if d == vdir else "disagrees" if vdir in ("increase", "decrease") else "points " + d
        elif vdir in ("increase", "decrease") and verdict.get("causal_status") in ("SUPPORTED", "REFUTED") \
                and e["ci"][0] >= 0.75 and e["ci"][1] <= 1.25:
            state = "disagrees"
        else:
            state = "no clear difference"
        rows.append({"paper_id": sheet["paper_id"], "title": p.get("title"), "sentence_id": sid, "quote": text,
                     "pooled": {"point": e["point"], "ci": e["ci"], "direction": d, "significant": e["significant"]},
                     "reading": state})
    dis = [r for r in rows if r["reading"] == "disagrees"]
    return {"reviews": rows, "disagreeing": [r["paper_id"] for r in dis],
            "note": "Systematic reviews are read as a cross-check only; their trials are not counted again."}


# --------------------------------------------------------------------------- stage 2: rerank

RERANK_BATCH = 40
MAX_TOP = 8   # the top grows past top_k only to hold more fully matched randomised trials, never more than this

def rerank(sheets: Sequence[Mapping[str, Any]], question: str, proposition: Mapping[str, Any],
           expansion: Mapping[str, Any], client: Any, *, audit: Mapping[str, Any] | None = None,
           top_k: int = 5, guards: bool = True, verify_terms: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """``verify_terms``: the term lists used to verify fit (guard G03's cleaned expansion); default ``expansion``."""
    by_id = {s["paper_id"]: s for s in sheets}
    sheets_by_id = by_id
    vt = verify_terms if (guards and verify_terms is not None) else expansion
    # Up to RERANK_BATCH papers per call (the size every earlier test used); a wider pool is judged in batches in
    # BM25-tier order and the orders are joined batch by batch, so the best-scoring batch leads.
    raw: dict[str, Any] = {"papers": [], "order": [], "log": []}
    batches = [list(sheets[i:i + RERANK_BATCH]) for i in range(0, len(sheets), RERANK_BATCH)] or [[]]
    for batch in batches:
        payload = {"question": question, "proposition": dict(proposition),
                   "audit": dict(audit or {}), "papers": [_sheet_payload(s) for s in batch]}
        part = client.complete_json(RERANK_SYSTEM, payload)
        if len(batches) == 1:
            raw = part
            break
        raw["papers"] += part.get("papers") if isinstance(part.get("papers"), list) else []
        raw["order"] += part.get("order") if isinstance(part.get("order"), list) else []
        raw["log"] += part.get("log") if isinstance(part.get("log"), list) else []
    log, judged = [], {}
    if len(batches) > 1:
        log.append(f"rerank: {len(sheets)} papers judged in {len(batches)} batches of up to {RERANK_BATCH}")
    if not isinstance(raw.get("papers"), list):
        if guards:
            log.append("G02_malformed: rerank answer has no list of papers")
        raw = {**raw, "papers": []}
    for item in raw.get("papers") or []:
        pid = str(item.get("paper_id"))
        if pid not in by_id:
            log.append(f"floor: dropped judgement for unknown paper {pid!r}")
            continue
        sheet, fits = by_id[pid], {}
        for f in FIELDS:
            j = item.get(f) if isinstance(item.get(f), Mapping) else {}
            if guards:
                sb = gr.strict_bool(j.get("match"))
                if sb is None and j.get("match") is not None:
                    log.append(f"G02_malformed: {pid} {f} match={j.get('match')!r} is not a boolean; no claim")
                claimed = sb is True
            else:
                claimed = bool(j.get("match"))
            ids = [x for x in (j.get("sentence_ids") or []) if isinstance(x, str) and x in sheet["sentences"]]
            verified, why = False, ""
            if claimed:
                if not ids:
                    why = "R9: match claimed with no valid sentence id"
                else:
                    terms = vt.get(f"{f}_terms") or []
                    hits = [(x, t) for x in ids if (t := _names_term(sheet["sentences"][x]["text"], terms))]
                    if guards:
                        if any(x in sheet.get("withheld", ()) for x in ids):
                            log.append(f"G01_injection: {pid} {f} cites a withheld sentence")
                        hits = [(x, t) for x, t in hits if x not in sheet.get("withheld", ())]
                        roles = [(x, t, gr.role_problem(sheet["sentences"][x]["text"], t, f, sheet, terms)) for x, t in hits]
                        good = [(x, t) for x, t, r in roles if not r]
                        if hits and not good:
                            log.append(f"floor: {pid} {f} {roles[0][2]}")
                            why = roles[0][2]
                        hits = good
                    hit = hits[0][1] if hits else None
                    verified = bool(hit) or not terms
                    why = f"cited sentence names '{hit}'" if hit else (why or "R4: cited sentences name none of the widened terms")
            fits[f] = {"claimed": claimed, "verified": verified, "sentence_ids": ids,
                       "reason": str(j.get("reason") or "")[:300], "floor": why}
            if claimed and not verified:
                log.append(f"floor: {pid} {f} match not verified ({why})")
        rnd, dwhy = (gr.effective_randomised(sheet, sheet["tier"], sa.RANDOMISED, str(item.get("design") or ""))
                     if guards else (sheet["tier"] in sa.RANDOMISED, ""))
        if dwhy:
            log.append(f"{dwhy.split(':')[0]}_design: {pid}{dwhy[3:]}")
        scope = scope_problem(" ".join([str(sheet.get("title") or "")] + [v["text"] for v in sheet["sentences"].values()]),
                              proposition)
        if scope:
            log.append(f"floor: {pid} {scope}")
        judged[pid] = {"fits": fits, "full_match": all(v["verified"] for v in fits.values()) and not scope,
                       "scope_problem": scope,
                       "design_llm": str(item.get("design") or ""), "tier": sheet["tier"], "randomised": rnd,
                       "design_guard": dwhy,
                       "skew": [str(x)[:200] for x in item.get("skew") or []],
                       "indirect": [str(x)[:200] for x in item.get("indirect") or []],
                       "same_trial_as": [str(x) for x in item.get("same_trial_as") or [] if str(x) in by_id],
                       "rules_applied": [str(x) for x in item.get("rules_applied") or [] if str(x) in RULES]}
    if guards:
        missing = [p for p in by_id if p not in judged]
        if missing:
            log.append(f"G07_coverage: Claude did not judge {len(missing)} of {len(by_id)} papers: {missing[:10]}")
    llm_order = [str(x) for x in (raw.get("order") if isinstance(raw.get("order"), list) else []) if str(x) in by_id]
    unknown = [x for x in (raw.get("order") if isinstance(raw.get("order"), list) else []) if str(x) not in by_id]
    if unknown:
        log.append(f"floor: dropped unknown ids from the order: {unknown}")
    rest = [p for p in by_id if p not in llm_order]
    order = llm_order + rest
    pos = {p: i for i, p in enumerate(order)}

    rung = {s["paper_id"]: (s.get("evidence") or {}).get("design", {}).get("rank", 6) for s in sheets}

    def band(pid: str) -> float:
        # Design ladder bands: randomised (rungs 1-4), observational and weaker analyses (5-6), uncontrolled and
        # laboratory (7-8). Within a band the LLM's order stands.
        r = rung.get(pid, 6)
        return 0 if r <= 4 else 0.3 if r <= 6 else 0.6

    def group(pid: str) -> float:
        # R6: surveys, opinion and online user data (rung 9) come after every research paper, whatever their fit.
        if rung.get(pid, 6) >= 9:
            return 3
        j = judged.get(pid)
        if not j or not j["full_match"]:
            return (2 if not j or not any(v["verified"] for v in j["fits"].values()) else 1) + band(pid) / 10
        return band(pid)

    final = sorted(order, key=lambda p: (group(p), pos[p]))
    for p in final[:top_k]:
        if rung.get(p, 6) >= 9:
            log.append(f"floor: R6 {p} is {(sheets_by_id[p].get('evidence') or {}).get('design', {}).get('label')}; "
                       "it is in the top only because too few research papers matched")
    # R7: one trial counted once. A later report of a trial already ranked higher drops out of the top when the
    # LLM says it is the same trial AND the two texts share a registration number or trial acronym.
    shared = {frozenset(x["papers"]): x["shared"] for x in same_trial_pairs(
        [{"pmid": s["paper_id"], "title": s["title"], "abstract": " ".join(v["text"] for v in s["sentences"].values())}
         for s in sheets])}
    # Reports of one trial are merged pairwise (no chains through a paper that mentions two trials). A pair needs
    # both signals: the LLM says they are the same trial and the texts share a registration number or acronym.
    # The main report represents the trial at the best
    # position either had; a subgroup, post hoc, design or follow-up paper never displaces it.
    secondary = {s["paper_id"]: s.get("secondary_report", "") for s in sheets}

    def same(a, b):
        keys = shared.get(frozenset((a, b)))
        if not keys or not (b in judged.get(a, {}).get("same_trial_as", []) or a in judged.get(b, {}).get("same_trial_as", [])):
            return False
        return True

    kept, dup = [], []
    for p in final:
        i = next((n for n, q in enumerate(kept) if same(p, q)), None)
        if i is None:
            kept.append(p)
            continue
        q = kept[i]
        if secondary.get(q) and not secondary.get(p):
            kept[i], loser, winner = p, q, p
            log.append(f"floor: R7 {q} is a secondary report ({secondary[q]}); the trial is counted once, by its main "
                       f"report {p}, moved up to the trial's best position")
        else:
            loser, winner = p, q
            log.append(f"floor: R7 {p} is " + (f"a secondary report ({secondary[p]})" if secondary.get(p) else
                       "another report of the same trial") + f"; the trial is counted once, by {q}")
        dup.append(loser)
    final = kept + dup
    # A paper with no verified fit on any field never fills a top place while a report of a matched trial was set
    # aside as a duplicate: the duplicate is still about the question, the off-question paper is not. When some
    # paper has a verified fit, the top holds only papers with at least one verified fit (it may be shorter).
    def off_question(pid: str) -> bool:
        j = judged.get(pid)
        return not j or not any(v["verified"] for v in j["fits"].values())
    if any(not off_question(p) for p in final):
        on = [p for p in final if not off_question(p)]
        off = [p for p in final if off_question(p)]
        dropped = [p for p in final[:top_k] if off_question(p)]
        if dropped:
            log.append(f"floor: R4 off-question papers kept out of the top (no verified fit on any field): {dropped}")
        final = on + off
        top = [p for p in final if not off_question(p)]
    else:
        top = list(final)
    # Adaptive top: when more than top_k distinct trials are full randomised matches, adjudicate up to MAX_TOP of
    # them, so a sixth large trial is not left unread because the list was cut at five.
    n_best = sum(1 for p in kept if group(p) == 0)
    k = max(top_k, min(MAX_TOP, n_best))
    if k > top_k:
        log.append(f"floor: top widened from {top_k} to {k}: {n_best} distinct fully matched randomised trials")
    top = top[:k]
    if top != llm_order[:top_k]:
        log.append(f"floor: top {top_k} changed from the LLM order {llm_order[:top_k]} to {top} "
                   "(verified full matches first, randomised before non-randomised: R4, R6)")
    return {"llm_order": llm_order, "final_order": final, "top": top, "judged": judged,
            "llm_log": [str(x)[:400] for x in raw.get("log") or []], "floor_log": log}


# --------------------------------------------------------------------------- stage 3: adjudicate

def _num(s: str) -> float | None:
    # Leading-dot decimals (".65") are read whole; "P = .65" is 0.65, not 65.
    m = re.search(r"[-−–]?(?:\d+(?:[.·]\d+)?|[.·]\d+)", str(s or ""))
    return float(m.group(0).replace("−", "-").replace("–", "-").replace("·", ".")) if m else None


def _rule_dir(e: Mapping[str, Any]) -> str:
    return {"decrease": "decrease", "increase": "increase", "none": "no_clear_difference"}.get(e["direction"], "unclear")


def check_statement(st: Mapping[str, Any], sheets: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    pid, sid = str(st.get("paper_id")), str(st.get("sentence_id"))
    out = {"paper_id": pid, "sentence_id": sid, "claimed": {k: st.get(k) for k in
           ("value", "orientation", "direction", "significant", "strength", "indirect")},
           "rules_applied": [str(x) for x in st.get("rules_applied") or [] if str(x) in RULES],
           "reason": str(st.get("reason") or "")[:400]}
    sheet = sheets.get(pid)
    if not sheet or sid not in sheet["sentences"]:
        return {**out, "status": "rejected", "floor": "R9: unknown paper or sentence id"}
    sent = sheet["sentences"][sid]
    out["quote"] = sent["text"]
    direction, sig = str(st.get("direction") or ""), st.get("significant")
    value = _num(st.get("value"))
    flip = str(st.get("orientation") or "") == "comparator_vs_exposure"
    if value is None:
        if sent["effects"] and direction != "no_clear_difference":
            return {**out, "status": "rejected", "floor": "R9: no number cited for a sentence that reports numbers"}
        return {**out, "status": "text_only", "floor": "verbal statement: quote verified, numbers not rule-checked",
                "rule_strength": "mild" if direction in ("increase", "decrease") else "none"}
    match = next((e for e in sent["effects"] if e["point"] is not None and abs(e["point"] - value) < 1e-9), None) or next(
        (e for e in sent["effects"] if e.get("cited_point") is not None and abs(abs(e["cited_point"]) - abs(value)) < 1e-9), None)
    if match is None:
        if str(st.get("value")).strip() and str(st.get("value")).strip() in sent["text"]:
            return {**out, "status": "text_only", "floor": "number is in the sentence but the rule parser did not "
                    "read it as an effect; direction and significance not rule-checked",
                    "rule_strength": "mild" if direction in ("increase", "decrease") else "none"}
        return {**out, "status": "rejected", "floor": f"R9: the number {st.get('value')!r} is not in the sentence"}
    rd = _rule_dir(match)
    if flip and rd in ("increase", "decrease"):
        rd = "decrease" if rd == "increase" else "increase"
    rule_sig = bool(match["significant"])
    out["rule_reading"] = {**match, "direction_read": rd, "orientation_flipped": flip}
    if rd == "unclear":
        return {**out, "status": "text_only", "floor": "R1: the rule could not tell the direction from the numbers",
                "rule_strength": "mild"}
    if direction != rd or bool(sig) != rule_sig:
        return {**out, "status": "rejected", "floor": f"R1/R2: claimed {direction}, significant={sig}; the numbers "
                f"read {rd}, significant={rule_sig}"}
    label = {"decrease": "decrease", "increase": "increase"}.get(rd, "none")
    grade = csm.grade_strength({"measure": match["measure"], "point": match["point"], "ci": match["ci"]},
                               sheet["tier"], label)["grade"]
    return {**out, "status": "verified", "floor": "R1-R3: number, direction and significance agree with the rule "
            "reading", "rule_strength": grade}


def _cap(claimed: str, rule: str) -> str:
    c = GRADES.index(claimed) if claimed in GRADES else 0
    r = GRADES.index(rule) if rule in GRADES else 0
    return GRADES[min(c, r)]


VERIFY_SYSTEM = (
    "You check statements another reader made about clinical papers. You see the causal proposition and, for each "
    "statement, the exact sentence it cites (with the sentence before it and the paper title) and what the reader "
    "claimed. Judge ONLY from the given text. For each statement say whether the sentence reports the proposition's "
    "exposure against its comparator, in its population, on its outcome, and whether the claimed direction and "
    "significance are what the sentence says. Match in substance, not word for word, the same way the reader must. "
    "Same exposure: the proposition's exposure or a named member of its drug class; another drug class is not. "
    "Same comparator: placebo, no treatment, usual care or an untreated control counts as the control, also when "
    "both arms could take the same background therapy. Same population: a population with the proposition's "
    "condition counts even if it is a narrower or broader group of it, or a stratum or time window inside it (say how "
    "it differs in problem); a population with another condition does not. Same outcome: the proposition's outcome "
    "reported alone, or the primary composite built around it, named in the sentence, the sentence before it or the "
    "title, at the trial's stated follow-up; do not fail it only because the sentence does not repeat a time point "
    "the paper states elsewhere. A component of the outcome only, a surrogate or mediator, or a different outcome is "
    "not the same outcome. Return JSON: {\"checks\": [{\"id\": str, \"same_exposure\": bool, "
    "\"same_comparator\": bool, \"same_population\": bool, \"same_outcome\": bool, \"direction_correct\": bool, "
    "\"significance_correct\": bool, \"problem\": str}]}. Answer false when the text shows that a field differs, "
    "or gives no way to tell, and say which field and why; do not answer false only because the match is close "
    "rather than exact.")
VERIFY_FIELDS = ("same_exposure", "same_comparator", "same_population", "same_outcome", "direction_correct",
                 "significance_correct")


def verify_statements(cands: Sequence[dict[str, Any]], sheets: Mapping[str, Mapping[str, Any]],
                      proposition: Mapping[str, Any], client: Any) -> list[str]:
    """Guard G16: a separate LLM call checks each deciding statement against its quote. Fails closed."""
    log, items = [], []
    for i, c in enumerate(cands):
        sents = sheets[c["paper_id"]]["sentences"]
        keys = list(sents)
        k = keys.index(c["sentence_id"])
        items.append({"id": f"st{i}", "paper_title": sheets[c["paper_id"]]["title"],
                      "previous_sentence": sents[keys[k - 1]]["text"] if k > 0 else "",
                      "sentence": sents[c["sentence_id"]]["text"],
                      "claimed": {x: c["claimed"].get(x) for x in ("value", "orientation", "direction", "significant")}})
    if not items:
        return log
    try:
        raw = client.complete_json(VERIFY_SYSTEM, {"proposition": dict(proposition), "statements": items})
    except PendingLLMCall:
        raise
    except Exception as exc:
        raw = {}
        log.append(f"G16_verifier: call failed ({type(exc).__name__}); deciding statements set aside")
    got = {str(x.get("id")): x for x in (raw.get("checks") if isinstance(raw.get("checks"), list) else [])
           if isinstance(x, Mapping)}
    for i, c in enumerate(cands):
        chk = got.get(f"st{i}")
        bad = ["no answer"] if chk is None else [f for f in VERIFY_FIELDS if gr.strict_bool(chk.get(f)) is not True]
        c["verifier"] = {"agrees": not bad, "failed": bad, "problem": str((chk or {}).get("problem") or "")[:300]}
        if bad:
            c["status_before_guard"], c["status"] = c["status"], "rejected"
            c["guard"] = {"id": "G16_verifier", "why": f"verifier disagreed ({', '.join(bad)}): "
                          f"{c['verifier']['problem']}"}
            log.append(f"G16_verifier: {c['paper_id']} {c['sentence_id']} set aside ({', '.join(bad)})")
    return log


_DOSE_RESPONSE = re.compile(r"\bdose[- ](?:response|dependent|related)\b|\bp\s*(?:for|-)\s*trend\s*[<=]\s*0?\.0[0-4]\d*|"
                            r"\b(?:graded|monotonic) (?:association|relation(?:ship)?|increase|decrease)\b|"
                            r"\b(?:increased|decreased|rose|fell) (?:progressively|steadily) with\b|"
                            r"\bper (?:pack-year|additional|each|1[- ]?(?:unit|sd|standard deviation))\b", re.I)
LARGE_RATIO = 2.0   # GRADE: rate up one level for RR about > 2 or < 0.5 from at least two studies


def observational_rate_up(checked: Sequence[Mapping[str, Any]], judged: Mapping[str, Any],
                          sheets: Mapping[str, Mapping[str, Any]], usable: Any, randomised: Any,
                          direction: str) -> dict[str, Any]:
    """GRADE's domains for rating up non-randomised evidence (GRADE 9): a large effect, a dose-response gradient.

    Needs two or more distinct non-randomised papers with verified, direct, significant results in one direction,
    none the other way, and for each of them a large ratio (<= 0.5 or >= 2, interval on the same side of 1) or a
    dose-response sentence in the same paper. Plausible confounding against the effect is not judged by rule."""
    if direction not in ("increase", "decrease"):
        return {"met": False, "why": "no direction to rate up", "papers": {}}
    obs = [c for c in checked if usable(c) and not randomised(c["paper_id"]) and c["claimed"].get("significant")]
    against = [c for c in obs if c["claimed"]["direction"] != direction]
    papers: dict[str, list[str]] = {}
    for c in obs:
        if c["claimed"]["direction"] != direction:
            continue
        rr = c.get("rule_reading") or {}
        ci = rr.get("ci") or [None, None]
        large = rr.get("measure") == "ratio" and rr.get("point") is not None and (
            (rr["point"] <= 1 / LARGE_RATIO and (ci[1] is None or ci[1] < 1)) or
            (rr["point"] >= LARGE_RATIO and (ci[0] is None or ci[0] > 1)))
        text = " ".join(v["text"] for v in ((sheets.get(c["paper_id"]) or {}).get("sentences") or {}).values())
        dose = bool(_DOSE_RESPONSE.search(text))
        why = [w for w, f in (("large effect", large), ("dose-response", dose)) if f]
        if why:
            papers[c["paper_id"]] = sorted(set(papers.get(c["paper_id"], [])) | set(why))
    # One study counted once: papers the rerank tied to the same trial or cohort count as one.
    distinct, seen = [], set()
    for pid in papers:
        group = {pid, *((judged.get(pid) or {}).get("same_trial_as") or [])}
        if not group & seen:
            distinct.append(pid)
        seen |= group
    met = len(distinct) >= 2 and not against
    why = (f"{len(distinct)} independent observational studies: " +
           "; ".join(f"{p} ({', '.join(papers[p])})" for p in distinct)) if distinct else "no qualifying study"
    if against:
        why += f"; {len(against)} verified significant result(s) the other way"
    return {"met": met, "why": why, "papers": {p: papers[p] for p in distinct}}


def adjudicate(top_sheets: Sequence[Mapping[str, Any]], question: str, proposition: Mapping[str, Any],
               judged: Mapping[str, Any], client: Any,
               formidable: Mapping[str, Mapping[str, Any]] | None = None,
               audit: Mapping[str, Any] | None = None, *, expansion: Mapping[str, Any] | None = None,
               guards: bool = True, verify_client: Any = None, consistency_runs: int = 1) -> dict[str, Any]:
    """With ``guards`` the ``llm_guardrails`` checks run (G01-G15); ``verify_client`` adds G16, and
    ``consistency_runs`` > 1 adds G17. With ``guards=False`` the result equals the floor alone."""
    sheets = {s["paper_id"]: s for s in top_sheets}
    formidable = formidable or {}
    payload = {"question": question, "proposition": dict(proposition), "skew_audit": dict(audit or {}),
               "papers": [{**_sheet_payload(s), "fit": {f: judged.get(s["paper_id"], {}).get("fits", {}).get(f, {})
                                                         .get("verified", False) for f in FIELDS},
                           "skew": judged.get(s["paper_id"], {}).get("skew", []),
                           "indirect": judged.get(s["paper_id"], {}).get("indirect", []),
                           **({"formidable_reading": {k: {x: v[x] for x in ("label", "gate_probability", "outcome_link")}
                                                      for k, v in formidable[s["paper_id"]].get("sentences", {}).items()},
                               "formidable_exclusions": formidable[s["paper_id"]].get("exclusions", [])}
                              if s["paper_id"] in formidable else {})}
                          for s in top_sheets]}
    raw = client.complete_json(ADJUDICATE_SYSTEM, payload)
    glog: list[str] = []
    if guards and consistency_runs > 1:
        verdicts = [(raw.get("causal_status"), raw.get("direction"))]
        for i in range(1, consistency_runs):
            again = client.complete_json(ADJUDICATE_SYSTEM, {**payload, "repeat_run": i})
            verdicts.append((again.get("causal_status"), again.get("direction")))
        if len(set(verdicts)) > 1:
            glog.append(f"G17_consistency: {consistency_runs} runs gave {sorted(set(map(str, verdicts)))}; abstains")
    raw_statements = [st for st in (raw.get("statements") if isinstance(raw.get("statements"), list) else [])
                      if isinstance(st, Mapping)] if guards else (raw.get("statements") or [])
    checked = [check_statement(st, sheets) for st in raw_statements]
    for c in checked:
        if formidable:
            c["common_ground"] = common_ground(c, formidable.get(c["paper_id"]))
    log = [f"floor: {c['paper_id']} {c['sentence_id']} {c['status']}: {c['floor']}" for c in checked]
    exp = expansion or {}
    if guards:
        glog += gr.guard_statements(checked, sheets, exp, raw_statements, proposition)
    for c in checked:
        if c["status"] != "rejected" and c["claimed"].get("strength") in GRADES:
            capped = _cap(str(c["claimed"]["strength"]), c.get("rule_strength", "none"))
            c["strength"] = capped
            if capped != c["claimed"]["strength"]:
                log.append(f"floor: R3 {c['sentence_id']} strength {c['claimed']['strength']} capped to {capped}")
    want = str(proposition.get("direction") or "decrease")
    status, direction = str(raw.get("causal_status") or ""), str(raw.get("direction") or "")
    if status not in STATUSES or direction not in DIRECTIONS:
        log.append(f"floor: invalid status or direction {status!r}/{direction!r}")
        status, direction = "INSUFFICIENT_EVIDENCE", "unclear"

    # R11: superseded claims. Each paper's main reading is its first verified, direct statement; an older one that a
    # newer, at-least-as-strong paper contradicts is labelled and kept visible, but cannot carry the verdict.
    ev = {pid: (sh.get("evidence") or {}) for pid, sh in sheets.items()}
    main: dict[str, Mapping[str, Any]] = {}
    for c in checked:
        if c["status"] == "verified" and not c["claimed"].get("indirect") and judged.get(c["paper_id"], {}).get("full_match"):
            main.setdefault(c["paper_id"], c)
    superseded = eq.mark_superseded([
        {"paper_id": pid, "year": sheets[pid].get("year"), "rank": ev[pid].get("design", {}).get("rank", 6),
         "sample_size": ev[pid].get("design", {}).get("sample_size"), "direction": c["claimed"]["direction"],
         "significant": bool(c["claimed"].get("significant")),
         "population": sheets[pid].get("population_signature")} for pid, c in main.items()])
    for pid, info in superseded.items():
        log.append(f"floor: R11 {pid} is labelled superseded by {info['superseded_by']} ({info['reason']}); kept "
                   "visible, not used to carry the verdict")
    for c in checked:
        if c["paper_id"] in superseded:
            c["superseded"] = superseded[c["paper_id"]]
        e = ev.get(c["paper_id"], {})
        c["evidence_weight"] = e.get("evidence_weight")
        c["design_rung"] = e.get("design", {}).get("label")

    def usable(c):
        j = judged.get(c["paper_id"], {})
        cg = c.get("common_ground", {})
        # A reading that conflicts with a reading Formidable's gate scores as reliable is set aside (logged).
        return (c["status"] == "verified" and not c["claimed"].get("indirect") and j.get("full_match")
                and not cg.get("gate_says_formidable_reliable") and c["paper_id"] not in superseded)

    def randomised(pid):
        j = judged.get(pid, {})
        return j["randomised"] if (guards and "randomised" in j) else j.get("tier") in sa.RANDOMISED

    for c in checked:
        if c.get("common_ground", {}).get("gate_says_formidable_reliable"):
            log.append(f"floor: {c['sentence_id']} conflicts with Formidable's gated reading "
                       f"({c['common_ground']['formidable_label']}, gate {c['common_ground']['gate_probability']}); set aside")

    if guards and verify_client is not None:
        deciding = [c for c in checked if usable(c) and randomised(c["paper_id"]) and c["claimed"].get("significant")]
        glog += verify_statements(deciding, sheets, proposition, verify_client)

    strong_rct = [c for c in checked if usable(c) and randomised(c["paper_id"])
                  and c["claimed"].get("significant")]
    dirs = {c["claimed"]["direction"] for c in strong_rct}
    null_rct = [c for c in checked if usable(c) and randomised(c["paper_id"])
                and c["claimed"].get("direction") == "no_clear_difference"]
    sizes = {pid: (sh.get("evidence") or {}).get("design", {}).get("sample_size") for pid, sh in sheets.items()}
    # R12: weigh disagreement by design, quality, integrity and size, not by count of papers.
    balance = eq.weigh_contradiction([{"paper_id": c["paper_id"], "direction": c["claimed"]["direction"],
                                       "significant": c["claimed"].get("significant"),
                                       "evidence_weight": c.get("evidence_weight"),
                                       "sample_size": ev.get(c["paper_id"], {}).get("design", {}).get("sample_size")}
                                      for c in checked if usable(c)])
    rct_balance = eq.weigh_contradiction([{"paper_id": c["paper_id"], "direction": c["claimed"]["direction"],
                                           "significant": True, "evidence_weight": c.get("evidence_weight"),
                                           "sample_size": ev.get(c["paper_id"], {}).get("design", {}).get("sample_size")}
                                          for c in strong_rct])
    other = {"decrease": "increase", "increase": "decrease"}.get(want)
    w_want = rct_balance["weights"].get(want, 0.0)
    w_other = rct_balance["weights"].get(other, 0.0)
    log.append(f"weights (R12): all usable statements {balance['shares']}; significant randomised "
               f"{want} {w_want} vs {other} {w_other}")
    ok, why = True, "allowed"
    if status == "SUPPORTED":
        ok = direction == want and want in dirs and (other not in dirs or w_want >= 2 * w_other)
        why = ("R8/R12: needs verified significant randomised evidence in the proposition's direction, with any "
               "evidence the other way weighing less than half as much")
    elif status == "REFUTED":
        ok = other in dirs and (want not in dirs or w_other >= 2 * w_want)
        why = "R8/R12: needs verified significant randomised evidence the other way that clearly outweighs any for it"
    elif status == "CONTEXT_DEPENDENT":
        ok = len({c["claimed"]["direction"] for c in checked if usable(c)}) > 1
        why = "R8: needs verified results that differ"
    elif status == "ASSOCIATION_ONLY":
        ok = any(c["status"] == "verified" and c["claimed"].get("significant") for c in checked)
        why = "R6: needs a verified significant result"
    # R14: a big randomised trial with no clear difference counts against SUPPORTED/REFUTED when its interval rules
    # out the supporting estimates and it carries at least as much information (gap 1 of the 2026-12-19 review).
    if ok and status in ("SUPPORTED", "REFUTED") and direction in ("increase", "decrease"):
        blocks = null_outweighs([c for c in checked if usable(c) and c["claimed"].get("significant")
                                 and c["claimed"]["direction"] == direction], null_rct, direction, sizes)
        if blocks:
            ok, why = False, "R14: a larger randomised result with no clear difference rules out the claimed effect: " \
                + "; ".join(blocks[:3])
            glog.append("R14_null_outweighs: " + "; ".join(blocks[:3]))
    # GRADE rate-up (R6b): with no usable randomised evidence at all, consistent large effects or a dose-response
    # gradient in two or more independent observational studies may carry SUPPORTED or REFUTED at low certainty.
    # The floor never raises a verdict: this only allows a SUPPORTED/REFUTED that Claude itself proposed.
    rate_up = observational_rate_up(checked, judged, sheets, usable, randomised, direction)
    if not ok and status in ("SUPPORTED", "REFUTED") and rate_up["met"]:
        wanted = direction == want if status == "SUPPORTED" else direction == other
        if wanted and not any(usable(c) and randomised(c["paper_id"]) for c in checked):
            blocks = null_outweighs([c for c in checked if usable(c) and c["claimed"].get("significant")
                                     and c["claimed"]["direction"] == direction], null_rct, direction, sizes)
            if blocks:
                log.append("floor: R14 blocks the rate-up: " + "; ".join(blocks[:3]))
            else:
                ok, why = True, "R6b: observational evidence rated up (" + rate_up["why"] + ")"
                log.append(f"floor: {status}/{direction} allowed on observational evidence rated up: {rate_up['why']}")
    raw_verdict = {"causal_status": raw.get("causal_status"), "direction": raw.get("direction"),
                   "strength": raw.get("strength")}
    if not ok and guards:
        glog.append(f"G13_overreach: Claude said {status}/{direction}; the floor did not allow it")
    if ok and guards and status in ("SUPPORTED", "REFUTED"):
        rnd_map = {s["paper_id"]: randomised(s["paper_id"]) for s in top_sheets}
        contra = gr.contrary_evidence(top_sheets, judged, checked, direction, exp, rnd_map)
        if contra:
            ok, why = False, f"G12: uncited significant results the other way in matched randomised papers: {contra[:4]}"
            glog.append(f"G12_cherry_pick: {why[5:]}; abstains")
    if ok and guards and any(x.startswith("G17") for x in glog):
        ok, why = False, "G17: verdicts differ between runs"
    if not ok:
        log.append(f"floor: LLM verdict {status}/{direction} not allowed ({why}); abstained to INSUFFICIENT_EVIDENCE")
        nulls = any(usable(c) and c["claimed"]["direction"] == "no_clear_difference" for c in checked)
        status, direction = "INSUFFICIENT_EVIDENCE", "no_clear_difference" if nulls else "unclear"
    support = [c for c in checked if usable(c) and c["claimed"]["direction"] == direction]
    best = max((GRADES.index(c.get("strength", "none")) for c in support), default=0)
    strength = _cap(str(raw.get("strength") or "none"), GRADES[best]) if status != "INSUFFICIENT_EVIDENCE" else "none"
    reasoning = []
    for r in (raw.get("reasoning") if isinstance(raw.get("reasoning"), list) else []):
        if not isinstance(r, Mapping):
            continue
        ids = [x for x in r.get("sentence_ids") or [] if any(x in s["sentences"] for s in top_sheets)]
        item = {"text": str(r.get("text") or "")[:600], "sentence_ids": ids,
                "rules_applied": [str(x) for x in r.get("rules_applied") or [] if str(x) in RULES],
                "cited": bool(ids)}
        if guards:
            prob = gr.reasoning_problem(item["text"], ids, top_sheets, rules_text())
            if prob:
                item["unsupported"] = prob
                glog.append(f"G14_reasoning: line hidden ({prob[5:]})")
        reasoning.append(item)
    if guards and status == "INSUFFICIENT_EVIDENCE":
        dirs_v = {c["claimed"]["direction"] for c in checked if usable(c) and randomised(c["paper_id"])
                  and c["claimed"].get("significant")}
        if dirs_v == {want} and not any(x.startswith("R14") for x in glog):
            glog.append(f"G15_undercall: verified significant randomised results all point {want}, but the verdict "
                        "abstains (not raised; flagged for a person)")
    rated_up = ok and why.startswith("R6b")
    if rated_up:
        strength = _cap(strength, "mild")
    out = {"raw_verdict": raw_verdict, "statements": checked, "reasoning": reasoning, "floor_log": log,
           "superseded": superseded, "weighted_balance": balance, "observational_rate_up": rate_up,
           "verdict": {"causal_status": status, "direction": direction, "strength": strength,
                       "source": ("observational_rated_up" if rated_up else "llm_within_floor") if ok
                       else "floor_abstained",
                       **({"certainty_cap": "low (observational evidence rated up; residual confounding cannot be "
                                            "ruled out)"} if rated_up else {})}}
    if guards:
        out["guard_log"] = glog
        out["shown_reasoning"] = [r for r in reasoning if not r.get("unsupported")]
    return out




# --------------------------------------------------------------------------- skew (representation_audit as built)

_NCT = re.compile(r"\bNCT\d{8}\b")
_ACRONYM = re.compile(r"\b[A-Z][A-Z0-9-]{3,}\b")
_NOT_TRIAL = frozenset("""BACKGROUND METHODS RESULTS CONCLUSIONS CONCLUSION INTERPRETATION FINDINGS OBJECTIVE DESIGN
SETTING PARTICIPANTS FUNDING HBA1C MACE KCCQ LVEF NYHA BMI ECG EGFR TAVI COVID-19 SARS-COV-2 HFREF HFPEF RESEARCH
CLINICAL TRIAL REGISTRATION CONTEXT OBJECTIVE OBJECTIVES AIMS INTRODUCTION MAIN OUTCOME OUTCOMES MEASURES MEASUREMENTS
EXPOSURE EXPOSURES INTERVENTION INTERVENTIONS IMPORTANCE PURPOSE SUMMARY RELEVANCE SIGNIFICANCE TRIAL REGISTRATION NIHR
ARDS SARS SARS- COVID STEMI NSTEMI RCTS DESIGN, SETTING, VCAM-1 ICAM-1 HOSPITAL LIMITATIONS PATIENTS""".split())


def trial_keys(paper: Mapping[str, Any]) -> set[str]:
    text = " ".join([str(paper.get("title") or ""), str(paper.get("abstract") or paper.get("text") or "")])
    return set(_NCT.findall(text)) | {a for a in _ACRONYM.findall(text) if a.upper() not in _NOT_TRIAL
                                      and not a.isdigit()}


def same_trial_pairs(papers: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reports that share a registration number or trial acronym: one trial counted twice is skew."""
    keys = {str(p.get("pmid") or p.get("id")): trial_keys(p) for p in papers}
    ids, out = list(keys), []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            shared = sorted(keys[a] & keys[b])
            if shared:
                out.append({"papers": [a, b], "shared": shared})
    return out


def _year(paper: Mapping[str, Any]) -> Any:
    d = paper.get("publication_date") or paper.get("year")
    return d.get("year") if isinstance(d, Mapping) else d


def skew_records(papers: Sequence[Mapping[str, Any]], proposition: Mapping[str, Any],
                 readings: Mapping[str, Mapping[str, Any]], judged: Mapping[str, Any] | None = None) -> list[dict]:
    """One record per paper for ``representation_audit``. finding_direction is relative to the proposition."""
    want = str(proposition.get("direction") or "decrease")
    recs = []
    for p in papers:
        pid = str(p.get("pmid") or p.get("id"))
        lab = (readings.get(pid) or {}).get("paper_label")
        fd = {want: "positive", "none": "null"}.get(lab, "negative" if lab in ("increase", "decrease") else None)
        rec = {"id": pid, "title": p.get("title"), "study_design": eq.classify_design(p)["label"],
               "publication_year": _year(p), "finding_direction": fd}
        if judged is not None:
            f = (judged.get(pid) or {}).get("fits", {}).get("population")
            rec["population"] = ("matches the proposition" if f and f["verified"] else
                                 "differs" if f and not f["claimed"] else "not verified")
        recs.append(rec)
    return recs


def skew_audit(records: list[dict], *, by: Sequence[str]) -> dict[str, Any]:
    from .representation_audit import build_representation_audit
    dims = ["study_design", "year", "finding_direction"] + (["population"] if "population" in by else [])
    try:
        res = build_representation_audit(records, dims, sensitivity_targets=("finding_direction",),
                                         leave_out_dimensions=tuple(by), min_n_for_flags=10)
    except Exception as exc:   # context only; never blocks the pipeline
        return {"error": type(exc).__name__}
    keep = {"flags": [], "sensitivity": [], "publication_bias_signal": res.get("publication_bias_signal", {})}
    for dim in res.get("dimensions", []) if isinstance(res.get("dimensions"), list) else []:
        for fl in dim.get("flags", []) or []:
            keep["flags"].append(f"{dim.get('dimension')}: {fl}")
    if isinstance(res.get("dimensions"), Mapping):
        for name, dim in res["dimensions"].items():
            for fl in (dim or {}).get("flags", []) or []:
                keep["flags"].append(f"{name}: {fl.get('flag')} ({fl.get('label')}, {fl.get('count')} of "
                                     f"{fl.get('observed')})" if isinstance(fl, Mapping) else f"{name}: {fl}")
    for run in res.get("sensitivity", []):
        keep["sensitivity"].append({k: run.get(k) for k in ("target_dimension", "leave_out_dimension", "robust",
                                                            "most_influential_group") if k in run}
                                   | {"conclusion_shifts": [r.get("left_out") for r in run.get("runs", [])
                                                            if r.get("conclusion_shift")]})
    keep["note"] = ("representation_audit: describes the set; never evidence for or against an effect. "
                    "Sensitivity asks whether the share of findings in the proposition's direction changes when "
                    "one design or population stratum is left out.")
    return keep

# --------------------------------------------------------------------------- Formidable's own reading (RAG-AST + gate)

def _paper_terms(paper: Mapping[str, Any], proposition: Mapping[str, Any],
                 expansion: Mapping[str, Any]) -> tuple[str, str, str]:
    """Exposure, outcome and comparator in the words this paper actually uses, from the widened terms."""
    text = " ".join([str(paper.get("title") or ""), str(paper.get("abstract") or paper.get("text") or "")])
    term, out_term, comp_term = (_names_term(text, expansion.get(f"{k}_terms") or []) or str(proposition.get(k) or "")
                                 for k in ("exposure", "outcome", "comparator"))
    return term, out_term, comp_term


def rule_paper_labels(paper: Mapping[str, Any], proposition: Mapping[str, Any],
                      expansion: Mapping[str, Any]) -> dict[str, Any]:
    """Rule-only paper label for the skew audit. No sentence readings and no LightGBM."""
    term, out_term, comp_term = _paper_terms(paper, proposition, expansion)
    text = str(paper.get("full_text") or paper.get("text") or paper.get("abstract") or "")
    reading, _ = sar.read_source({"source_id": str(paper.get("source_id") or ""),
                                  "design": str(paper.get("design") or paper.get("study_design") or ""),
                                  "text": text, "title": paper.get("title", "")},
                                 dict(proposition, exposure=term, outcome=out_term, comparator=comp_term), mode="rules")
    return {"paper_label": reading.as_dict().get("label")}


def formidable_readings(paper: Mapping[str, Any], proposition: Mapping[str, Any],
                        expansion: Mapping[str, Any], matcher: Any = None) -> dict[str, Any]:
    """Formidable's rule reader (structure-aware tree, arms, outcome links) and LightGBM gate for one paper.

    The exposure is the first widened exposure term the paper names, so a drug-class question is read against
    the drug the paper actually studied. Returns sentence id -> reading, plus the paper-level exclusions."""
    from .causal_paper_ranking import paper_causal_profile
    pid = str(paper.get("pmid") or paper.get("id"))
    # Synonyms: read the paper against the words it actually uses ("CV death" for "cardiovascular death"),
    # not only the proposition's own wording.
    term, out_term, comp_term = _paper_terms(paper, proposition, expansion)
    prof = paper_causal_profile(paper, dict(proposition, exposure=term, outcome=out_term, comparator=comp_term),
                                mode="model", matcher=matcher)
    out = {}
    for s in prof["sentences"]:
        key = f"{pid}:{s['sentence_id']}"
        if key not in out or (out[key]["label"] == "abstain" and s["label"] != "abstain"):
            out[key] = {"label": s["label"], "gate_probability": s["gate_probability"],
                        "outcome_link": s["outcome_link"], "point": s["effect"]["point"],
                        "failed_checks": [k for k, v in (s.get("checks") or {}).items() if v is False]}
    return {"exposure_term": term, "outcome_term": out_term, "comparator_term": comp_term, "sentences": out,
            "exclusions": prof["exclusions"], "tier": prof["design_tier"],
            "paper_label": (prof.get("reading") or {}).get("label")}


GATE_THRESHOLD = 0.77   # the LightGBM gate's own threshold (structured_evidence)


def common_ground(statement: Mapping[str, Any], fr: Mapping[str, Any] | None) -> dict[str, Any]:
    """Bring the LLM's statement and Formidable's own reading of the same sentence to common ground."""
    if statement.get("status") == "rejected":
        return {"state": "rejected_by_floor"}
    r = (fr or {}).get("sentences", {}).get(statement["sentence_id"])
    want = {"decrease": "decrease", "increase": "increase", "no_clear_difference": "none"}.get(
        str(statement["claimed"].get("direction")), "")
    if r is None or r["label"] == "abstain":
        return {"state": "llm_only", "note": "Formidable's reader did not accept a reading of this sentence"
                + (f" (failed: {', '.join(r['failed_checks'])})" if r and r["failed_checks"] else "")}
    gp = r["gate_probability"]
    if r["label"] == want:
        return {"state": "agreed", "gate_probability": gp}
    return {"state": "conflict", "formidable_label": r["label"], "gate_probability": gp,
            "gate_says_formidable_reliable": gp is not None and gp >= GATE_THRESHOLD}

# --------------------------------------------------------------------------- pipeline

def run(papers: Sequence[Mapping[str, Any]], question: str, proposition: Mapping[str, Any], client: Any, *,
        top_k: int = 5, limit: int = 60, expansion: Mapping[str, Any] | None = None, guards: bool = True,
        verify_client: Any = None, consistency_runs: int = 1,
        registry: Sequence[Mapping[str, Any]] | None = None, patient: Mapping[str, Any] | None = None,
        as_of: str | None = None, nct_lookup: Any = None, matcher: Any = None,
        rule_reader: bool = False) -> dict[str, Any]:
    """Wide search over the supplied pool, LLM rerank within the floor, LLM adjudication within the floor, then the
    deterministic appraisal (``evidence_appraisal``): reasons, null readings, timeline, registry audit, patient
    applicability, funding and spin, certainty and evidence cards. The appraisal never changes the verdict.

    ``guards`` turns on ``llm_guardrails`` (G01-G15); ``verify_client`` (a separate fresh LLM client) adds G16.
    ``rule_reader`` restores the earlier design, in which the rule reader and LightGBM gate can set aside an LLM
    statement; ``matcher`` is only used then."""
    exp = dict(expansion) if expansion is not None else expand_question(question, proposition, client)
    vexp, exp_log = gr.sanitize_expansion(exp, proposition) if guards else (exp, [])
    cands, sel_log = select_candidates(papers, exp, limit=limit)
    sheets = [paper_sheet(p) for p in cands]
    by_pid = {str(c["pmid"]): c for c in cands}
    # Earlier design only: the rule reader's sentence readings and LightGBM gate for every candidate.
    # ``matcher``: the embedding + NLI transformer (causal_semantic_match.best_available_matcher) when installed; it
    # adds result sentences the rule reader did not link to the outcome.
    fr = ({pid: formidable_readings(by_pid[pid], proposition, exp, matcher=matcher) for pid in by_pid}
          if rule_reader else {})
    labels = fr or {pid: rule_paper_labels(by_pid[pid], proposition, exp) for pid in by_pid}
    pre = skew_audit(skew_records(cands, proposition, labels), by=["study_design"])
    pre["same_trial"] = same_trial_pairs(cands)
    rr = rerank(sheets, question, proposition, exp, client, audit=pre, top_k=top_k, guards=guards, verify_terms=vexp)
    post = skew_audit(skew_records(cands, proposition, labels, rr["judged"]), by=["study_design", "population"])
    top = [s for pid in rr["top"] for s in sheets if s["paper_id"] == pid]
    adj = adjudicate(top, question, proposition, rr["judged"], client, formidable=fr, audit=post, expansion=vexp,
                     guards=guards, verify_client=verify_client, consistency_runs=consistency_runs)
    guard_report = None
    if guards:
        entries = exp_log + [x for x in rr["floor_log"] if re.match(r"(?:floor: \S+ \S+ )?G\d\d", x)] + adj.get("guard_log", [])
        fired = sorted({m.group(0) for x in entries for m in [re.search(r"G\d\d_?[a-z_]*", x)] if m})
        guard_report = {"catalogue": gr.CATALOGUE, "fired": fired, "log": entries,
                        "verdict_lowered": adj["verdict"]["source"] == "floor_abstained"
                        and adj["raw_verdict"].get("causal_status") not in (None, "INSUFFICIENT_EVIDENCE")}
    out = {"guardrails": guard_report, "schema_version": SCHEMA_VERSION, "question": question, "proposition": dict(proposition),
            "rules": RULES, "expansion": exp, "candidates": [c["pmid"] for c in cands], "selection_log": sel_log,
            "skew_before_rerank": pre, "skew_after_rerank": post, "rerank": rr, "formidable_readings": fr, "adjudication": adj, "final_top": rr["top"], "final_verdict": adj["verdict"]}
    out["review_check"] = review_check(select_reviews(papers, exp), exp, adj["verdict"],
                                       str(proposition.get("direction") or "decrease"))
    out["rule_reader"] = rule_reader
    out["semantic_matcher"] = (matcher.describe()
                               if rule_reader and matcher is not None and hasattr(matcher, "describe") else None)
    from . import evidence_appraisal as ea
    out["appraisal"] = ea.appraise(out, cands, registry=registry, patient=patient, as_of=as_of,
                                   sheets={s["paper_id"]: s for s in sheets}, nct_lookup=nct_lookup,
                                   question_terms=vexp, all_papers=papers)
    return out
