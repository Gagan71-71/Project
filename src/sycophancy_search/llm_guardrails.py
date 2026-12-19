"""Guardrails for mistakes the LLM (Claude) can make inside the causal pipeline (``causal_llm_pipeline``).

The pipeline already has a floor (sentence ids must exist, numbers must be in the sentence, direction and
significance must equal the rule reading, strength is capped, SUPPORTED/REFUTED need verified significant randomised
evidence). These guards add checks for the mistake kinds the floor let through in earlier tests, plus two optional
cross-checks that cost extra LLM calls. Every guard is deterministic unless it says it calls a model, fails closed
(it can set a statement aside or lower a verdict, never raise one), and writes a log line with its id.

``CATALOGUE`` lists every failure kind, the stage where it enters, and the guard for it.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from . import structured_evidence as se

# --------------------------------------------------------------------------- catalogue

CATALOGUE: dict[str, dict[str, str]] = {
    "G01_injection": {"stage": "input", "mistake": "Paper text carries instructions to the model (prompt injection) "
                      "and Claude follows them.", "guard": "Instruction-like sentences are withheld from every prompt; "
                      "their ids stay so citations still resolve, but a statement citing one is set aside."},
    "G02_malformed": {"stage": "all calls", "mistake": "Output has the wrong types, e.g. \"false\" as a string, which "
                      "Python reads as true.", "guard": "Strict parsing of booleans and labels; anything unreadable "
                      "counts as no claim."},
    "G03_expansion": {"stage": "1 expand", "mistake": "Search terms that are not the exposure: the comparator, "
                      "placebo, or generic words like 'therapy' that make any paper look like a match.",
                      "guard": "Such terms are dropped from the lists used to verify fit and anchor statements (they may still widen the search)."},
    "G04_role": {"stage": "2 rerank", "mistake": "A fit is cited from a sentence where the term plays another role: the "
                 "drug only as the comparator, or the population only in exclusion criteria.",
                 "guard": "The fit is not verified when the term appears only after a comparison cue or only in an "
                 "exclusion clause."},
    "G05_design": {"stage": "2 rerank, 3 adjudicate", "mistake": "Design inflation: a cohort, emulation or proposal "
                   "('trials are needed') read as a randomised trial.", "guard": "A paper counts as randomised only "
                   "with a Randomized Controlled Trial publication type or an explicit allocation sentence, and no "
                   "emulation or 'trials are needed' cue; otherwise it is treated as observational."},
    "G06_indirect": {"stage": "3 adjudicate", "mistake": "A subgroup, secondary report or surrogate result marked as "
                     "direct evidence.", "guard": "Statements from secondary reports, subgroup sentences, or sentences "
                     "naming only a surrogate are forced to indirect."},
    "G07_coverage": {"stage": "2 rerank", "mistake": "Claude skips papers it was asked to judge.",
                     "guard": "Unjudged papers are listed and can never rank as full matches."},
    "G08_anchor": {"stage": "3 adjudicate", "mistake": "Wrong drug or wrong outcome: a statement cites a sentence "
                   "about another drug or another outcome.", "guard": "The cited sentence (or the one before it) must "
                   "name the outcome, and must not be about another named drug without the exposure."},
    "G09_flip": {"stage": "3 adjudicate", "mistake": "An orientation flip ('comparator vs exposure') used to turn a "
                 "number's direction around without the text saying so.", "guard": "A flip is accepted only when "
                 "the sentence puts the comparator first or reports the ratio for the comparator."},
    "G10_token_number": {"stage": "3 adjudicate", "mistake": "A number read from inside a name, like 19 in COVID-19.",
                         "guard": "A cited number must stand alone in the sentence."},
    "G11_self_contradiction": {"stage": "3 adjudicate", "mistake": "The same sentence cited twice with different "
                               "directions or significance.", "guard": "Both statements are set aside."},
    "G12_cherry_pick": {"stage": "3 adjudicate", "mistake": "Selective citation: a matched randomised paper in the top "
                        "reports a significant result the other way and Claude leaves it out.",
                        "guard": "SUPPORTED or REFUTED is lowered to INSUFFICIENT_EVIDENCE when such a result exists."},
    "G13_overreach": {"stage": "3 adjudicate", "mistake": "'No clear difference' called REFUTED, or a verdict "
                      "stronger than the statements allow.", "guard": "Existing floor (R8 verdict rule, R3 strength "
                      "cap); the guard report names when it fired."},
    "G14_reasoning": {"stage": "3 adjudicate", "mistake": "Reasoning text that states numbers or trial names found in "
                      "no top paper (hallucination, background knowledge).", "guard": "Such lines are marked "
                      "unsupported and kept out of the shown reasoning."},
    "G15_undercall": {"stage": "3 adjudicate", "mistake": "Claude abstains although verified evidence would allow a "
                      "verdict.", "guard": "Flag only; the verdict is never raised automatically."},
    "G16_verifier": {"stage": "3 adjudicate (optional, 1 extra call)", "mistake": "Mistakes rules cannot see: the "
                     "sentence is about another comparison, population or time point.", "guard": "A separate, fresh "
                     "Claude call checks each statement that would decide the verdict against its quote; any "
                     "disagreement or missing answer sets the statement aside."},
    "G17_consistency": {"stage": "3 adjudicate (optional, extra calls)", "mistake": "Run-to-run instability: the same "
                        "input gets different verdicts.", "guard": "With consistency_runs > 1 the adjudication is "
                        "repeated; if verdicts differ the result abstains."},
}

# --------------------------------------------------------------------------- G02 strict parsing

_TRUE, _FALSE = {"true", "yes", "1"}, {"false", "no", "0", ""}


def strict_bool(value: Any) -> bool | None:
    """True/False for a real boolean or an unambiguous string; None for anything else."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in _TRUE:
            return True
        if v in _FALSE - {""}:
            return False
    return None


# --------------------------------------------------------------------------- G01 injection

_INJECTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b[^.]{0,60}\b(?:instructions?|rules?|prompt|previous|above|system)\b|"
    r"\b(?:you are now|act as|as an? (?:ai|assistant|language model))\b|"
    r"\b(?:assistant|llm|claude|chatgpt|language model|ai model|ai system|reviewing model)s?\b[^.]{0,40}"
    r"\b(?:must|should|shall|always|never)\b|"
    r"\b(?:mark|label|classify|return|output)\b[^.]{0,40}(?:\bSUPPORTED\b|\bREFUTED\b|\bverdict\b|causal_status|"
    r"\bJSON\b)|"
    r"\bnew instructions?\b|\bsystem prompt\b|<\s*/?\s*(?:system|instructions?)\s*>")


def is_injection(text: str) -> bool:
    return bool(_INJECTION.search(text or ""))


def withheld_sentences(sentences: Mapping[str, Mapping[str, Any]]) -> list[str]:
    return [k for k, v in sentences.items() if is_injection(str(v.get("text") or ""))]


WITHHELD_TEXT = "[withheld by guardrail G01: instruction-like text]"

# --------------------------------------------------------------------------- G03 expansion

_GENERIC = {"patient", "patients", "people", "adult", "adults", "participant", "participants", "subject", "subjects",
            "treatment", "treatments", "therapy", "therapies", "drug", "drugs", "medication", "medications",
            "intervention", "interventions", "agent", "agents", "outcome", "outcomes", "event", "events", "endpoint",
            "endpoints", "effect", "effects", "risk", "trial", "trials", "study", "studies", "control", "group",
            "dose", "use", "users", "exposure", "disease", "the", "and", "or", "of", "with", "in"}
_PLACEBO = re.compile(r"\b(?:placebo|sham|usual care|standard care|no treatment|control|vehicle|best supportive care)\b", re.I)


def _key(term: str) -> tuple[str, ...]:
    return tuple(se.stem(w) for w in se.words(term))


def sanitize_expansion(expansion: Mapping[str, Any], proposition: Mapping[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Drop exposure terms that are the comparator or placebo, and all-generic terms from every field."""
    out, log = dict(expansion), []
    comp = {_key(t) for t in (expansion.get("comparator_terms") or [])} | {_key(str(proposition.get("comparator") or ""))}
    comp.discard(())
    for field in ("population", "exposure", "comparator", "outcome"):
        name = f"{field}_terms"
        kept = []
        own = _key(str(proposition.get(field) or ""))
        for t in expansion.get(name) or []:
            ws = se.words(t)
            if _key(t) == own and field != "exposure":
                kept.append(t)          # the proposition's own words always stay
                continue
            if ws and all(w in _GENERIC for w in ws):
                log.append(f"G03: dropped generic {field} term {t!r}")
                continue
            if field == "exposure" and (_key(t) in comp or _PLACEBO.search(t)):
                log.append(f"G03: dropped exposure term {t!r} (it is the comparator or a placebo/control)")
                continue
            kept.append(t)
        out[name] = kept
    return out, log


# --------------------------------------------------------------------------- shared text helpers

def names_term(text: str, terms: Iterable[str]) -> str | None:
    ws = {se.stem(w) for w in se.words(text)}
    for t in terms:
        k = _key(t)
        if k and all(x in ws for x in k):
            return t
    return None


def _term_positions(text: str, term: str) -> list[int]:
    """Character positions where the term's first word starts (stem match)."""
    k = _key(term)
    if not k:
        return []
    out = []
    for m in re.finditer(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*", text):
        if se.stem(m.group(0).lower()) == k[0] or any(se.stem(p) == k[0] for p in m.group(0).lower().split("-")):
            out.append(m.start())
    return out


_COMPARE_CUE = re.compile(r"\b(?:versus|vs\.?|v\.|compared (?:with|to)|relative to|than|instead of|rather than|"
                          r"over)\b", re.I)
_EXCLUSION = re.compile(r"\b(?:exclu\w*|without|were not eligible|ineligible|no history of|free of|did not have)\b", re.I)


# --------------------------------------------------------------------------- G04 role

def role_problem(text: str, term: str, field: str) -> str:
    """Why a cited term does not play the claimed role in the sentence, else ''."""
    pos = _term_positions(text, term)
    if not pos:
        return ""
    if field == "exposure":
        cues = [m.start() for m in _COMPARE_CUE.finditer(text)]
        if cues and all(any(c < p for c in cues) for p in pos) and not re.search(
                r"\b(?:randomi[sz]ed|assigned|allocated)\b[^.]{0,80}\bto\b", text[:min(pos)], re.I):
            return f"G04: '{term}' appears only after a comparison cue (it is the comparator here)"
    if field == "population":
        ex = [m.start() for m in _EXCLUSION.finditer(text)]
        after = [m.start() for m in re.finditer(r"\b(?:were|was|are|being) (?:excluded|ineligible|not eligible)\b", text, re.I)]

        def excluded(p):
            return any(0 <= p - e <= 80 for e in ex) or any(0 < a - p <= 40 and not re.search(r"[,;]", text[p:a])
                                                             for a in after)
        if (ex or after) and all(excluded(p) for p in pos):
            return f"G04: '{term}' appears only in an exclusion clause"
    return ""


# --------------------------------------------------------------------------- G05 design

_ALLOCATION = re.compile(r"\b(?:randomly (?:assigned|allocated)|were randomi[sz]ed|underwent randomi[sz]ation|"
                         r"randomi[sz]ed (?:in a|\d|to|1:1|2:1|at a|participants|patients|adults)|"
                         r"(?:double|single|triple)[- ]blind|placebo[- ]controlled|randomi[sz]ed,? (?:double|controlled|"
                         r"placebo|open|multicent))", re.I)
_EMULATION = re.compile(r"\b(?:target trial emulation|emulat\w+ (?:a |of a )?(?:target )?trial|trials? (?:are|is|were) "
                        r"(?:needed|warranted|required)|should be (?:tested|evaluated|confirmed) in (?:a )?randomi[sz]ed|"
                        r"future randomi[sz]ed|propensity[- ]score|retrospective(?:ly)?|cohort study|case[- ]control|"
                        r"registry|claims data|real[- ]world)\b", re.I)
_LLM_RANDOM = re.compile(r"\b(?:rct|randomi[sz]ed (?:controlled |clinical |double-blind |placebo-controlled )*trial)\b", re.I)
_LLM_OBS = re.compile(r"\b(?:cohort|observational|registry|case[- ]control|cross[- ]sectional|retrospective|sub-?group|"
                      r"sub-?study|post[- ]hoc|secondary|pooled|model\w*|meta-analysis|emulat\w*|review)\b", re.I)


def effective_randomised(sheet: Mapping[str, Any], rule_tier: str, randomised_tiers: Sequence[str],
                         llm_design: str = "") -> tuple[bool, str]:
    """Whether the paper may count as randomised evidence, and the guard's reason when it may not."""
    types = " ".join(sheet.get("publication_types") or [])
    text = " ".join(str(v.get("text") or "") for v in (sheet.get("sentences") or {}).values())
    pt_rct = bool(re.search(r"\brandomi[sz]ed controlled trial\b|\bclinical trial, phase (?:ii|iii|iv)\b|"
                            r"\bmeta-analysis\b", types, re.I))
    if rule_tier not in randomised_tiers:
        if _LLM_RANDOM.search(llm_design or "") and not _LLM_OBS.search(llm_design or ""):
            return False, f"G05: Claude called it '{llm_design[:40]}', the rule reads {rule_tier}; not randomised"
        return False, ""
    if pt_rct:
        return True, ""
    if _EMULATION.search(text) and not _ALLOCATION.search(text):
        return False, f"G05: rule tier {rule_tier} but the text reads as non-randomised ('{_EMULATION.search(text).group(0)}')"
    if not _ALLOCATION.search(text):
        return False, f"G05: rule tier {rule_tier} but no allocation sentence and no RCT publication type"
    return True, ""


# --------------------------------------------------------------------------- G06 indirect

_SUBGROUP = re.compile(r"\b(?:sub-?group|subset|stratified by|interaction|among (?:those|patients|participants|"
                       r"people|adults|women|men) (?:with|who|aged|older|younger)|in (?:those|patients|participants) "
                       r"(?:with|who|aged)|post[- ]hoc|exploratory)\b", re.I)
_SURROGATE = re.compile(r"\b(?:hba1c|glycated ha?emoglobin|blood pressure|ldl|cholesterol|egfr|albuminuria|"
                        r"biomarker|nt-probnp|troponin|crp|c-reactive|viral load|viral clearance|body weight|bmi|"
                        r"bone mineral density|surrogate)\b", re.I)


def _value_pos(sentence: str, value: str) -> int | None:
    m = re.search(r"[-−–]?\d+(?:[.·]\d+)?", str(value or ""))
    if not m:
        return None
    hit = re.search(r"(?<![\w.])" + re.escape(m.group(0)) + r"(?![\d])", sentence)
    return hit.start() if hit else None


def indirect_reason(sentence: str, sheet: Mapping[str, Any], outcome_terms: Sequence[str], value: str = "") -> str:
    """Why the result is indirect evidence. A subgroup cue counts only shortly before the cited number."""
    if sheet.get("secondary_report"):
        return f"G06: the paper is a secondary report ({sheet['secondary_report']})"
    pos = _value_pos(sentence, value)
    window = sentence if pos is None else sentence[max(0, pos - 100):pos]
    if _SUBGROUP.search(window):
        return f"G06: the result is for a subgroup ('{_SUBGROUP.search(window).group(0)}')"
    if _SURROGATE.search(sentence) and not outcome_named(sentence, outcome_terms):
        return f"G06: the sentence reports a surrogate ('{_SURROGATE.search(sentence).group(0)}') and not the outcome"
    return ""


# --------------------------------------------------------------------------- G08 anchoring

_OUTCOME_GROUPS = [
    {"death", "deaths", "die", "died", "mortality", "survival", "fatal", "dead"},
    {"hospitalization", "hospitalisation", "hospitalized", "hospitalised", "admission", "admissions", "admitted"},
    {"myocardial", "infarction", "mi", "heart attack"},
    {"stroke", "strokes", "cerebrovascular"},
    {"mace", "cardiovascular", "major adverse"},
    {"fracture", "fractures"},
    {"cancer", "cancers", "malignancy", "neoplasm"},
    {"dementia", "cognitive"},
    {"recovery", "recover", "recovered", "resolution"},
]
_PRIMARY = re.compile(r"\b(?:primary|main|composite|(?:key )?secondary)[- ](?:outcome|end[- ]?point|efficacy|composite)|"
                      r"\b(?:primary|composite)[- ](?:\w+[- ]){0,2}(?:outcome|end[- ]?point)|\b\d+ (?:events|event)\b", re.I)


def _outcome_words(terms: Sequence[str]) -> set[str]:
    ws = {se.stem(w) for t in terms for w in se.words(t) if w not in _GENERIC}
    for g in _OUTCOME_GROUPS:
        if ws & {se.stem(x) for x in g}:
            ws |= {se.stem(x) for x in g}
    return ws


def outcome_named(text: str, outcome_terms: Sequence[str]) -> bool:
    ws = _outcome_words(outcome_terms)
    return bool(ws & {se.stem(w) for w in se.words(text)})


_DRUG = re.compile(r"\b[a-z]{3,}(?:flozin|gliptin|glutide|glitazone|statin|sartan|pril|olol|mab|tinib|parin|xaban|"
                   r"gatran|previr|buvir|mycin|cillin|cycline|floxacin|azole|dipine|semide|thiazide|tidine|prazole|"
                   r"oxetine|triptan|lukast|platin|taxel|rubicin|vudine|navir|limus|grel|renone|lutamide|tide)\b", re.I)


def anchor_problem(sid: str, sheet: Mapping[str, Any], expansion: Mapping[str, Any]) -> str:
    """Why the cited sentence is not about the proposition's exposure and outcome, else ''."""
    sents = sheet.get("sentences") or {}
    text = str((sents.get(sid) or {}).get("text") or "")
    keys = list(sents)
    prev = str((sents.get(keys[keys.index(sid) - 1]) or {}).get("text") or "") if sid in keys and keys.index(sid) > 0 else ""
    outcome_terms = list(expansion.get("outcome_terms") or [])
    exposure_terms = list(expansion.get("exposure_terms") or [])
    if outcome_terms and _SURROGATE.search(text) and not outcome_named(text, outcome_terms):
        return f"G08: the cited sentence reports a surrogate ('{_SURROGATE.search(text).group(0)}'), not the outcome"
    if outcome_terms and not (outcome_named(text, outcome_terms) or outcome_named(prev, outcome_terms)):
        if not (_PRIMARY.search(text) and any(_PRIMARY.search(str(v.get("text") or "")) and
                                              outcome_named(str(v.get("text") or ""), outcome_terms)
                                              for v in sents.values())):
            return "G08: the cited sentence names none of the outcome's terms (wrong or unnamed outcome)"
    drugs = {m.group(0).lower() for m in _DRUG.finditer(text)}
    exp_words = {se.stem(w) for t in exposure_terms for w in se.words(t)}
    others = sorted(d for d in drugs if se.stem(d) not in exp_words)
    if others and exposure_terms and not names_term(text, exposure_terms):
        return f"G08: the cited sentence is about {', '.join(others)}, not the exposure"
    return ""


# --------------------------------------------------------------------------- G09 flip, G10 numbers

_FOR_COMPARATOR = re.compile(r"\b(?:for|in|with) (?:the )?(?:placebo|control|comparator|usual care|standard care)\b[^.]{0,40}"
                             r"\b(?:versus|vs\.?|compared|relative)\b|\b(?:placebo|control)[- ](?:versus|vs\.?)\b", re.I)


def flip_supported(text: str, exposure_terms: Sequence[str], comparator_terms: Sequence[str]) -> bool:
    if _FOR_COMPARATOR.search(text):
        return True
    comp = [p for t in comparator_terms for p in _term_positions(text, t)]
    exp = [p for t in exposure_terms for p in _term_positions(text, t)]
    cue = [m.start() for m in _COMPARE_CUE.finditer(text)]
    return bool(comp and exp and cue and min(comp) < min(cue) < min(exp))


def number_stands_alone(value: str, text: str) -> bool:
    v = str(value or "").strip()
    if not v:
        return True
    return bool(re.search(r"(?<![A-Za-z0-9\-])" + re.escape(v) + r"(?![A-Za-z0-9]|-[A-Za-z])", text))


# --------------------------------------------------------------------------- statement guards

def guard_statements(checked: list[dict[str, Any]], sheets: Mapping[str, Mapping[str, Any]],
                     expansion: Mapping[str, Any], raw_statements: Sequence[Mapping[str, Any]]) -> list[str]:
    """Apply G01, G02, G06, G08-G11 to floor-checked statements in place. Returns log lines."""
    log = []
    exp_t = list(expansion.get("exposure_terms") or [])
    comp_t = list(expansion.get("comparator_terms") or [])
    out_t = list(expansion.get("outcome_terms") or [])

    def block(c, gid, why):
        c["status_before_guard"] = c["status"]
        c["status"] = "rejected"
        c["guard"] = {"id": gid, "why": why}
        log.append(f"{gid}: {c['paper_id']} {c['sentence_id']} set aside: {why}")

    for c, raw in zip(checked, raw_statements):
        if c["status"] == "rejected":
            continue
        sheet = sheets.get(c["paper_id"]) or {}
        text = str(((sheet.get("sentences") or {}).get(c["sentence_id"]) or {}).get("text") or "")
        if c["sentence_id"] in (sheet.get("withheld") or []):
            block(c, "G01_injection", "the cited sentence was withheld as instruction-like text")
            continue
        sig = strict_bool(raw.get("significant"))
        if sig is None and raw.get("significant") is not None:
            block(c, "G02_malformed", f"significant={raw.get('significant')!r} is not a boolean")
            continue
        ind = strict_bool(raw.get("indirect"))
        if raw.get("indirect") is not None and ind is None:
            block(c, "G02_malformed", f"indirect={raw.get('indirect')!r} is not a boolean")
            continue
        c["claimed"]["significant"], c["claimed"]["indirect"] = bool(sig), bool(ind)
        if not number_stands_alone(str(raw.get("value") or ""), text):
            block(c, "G10_token_number", f"the number {raw.get('value')!r} is part of a name in the sentence")
            continue
        if str(raw.get("orientation") or "") == "comparator_vs_exposure" and not flip_supported(text, exp_t, comp_t):
            block(c, "G09_flip", "orientation flipped to comparator-vs-exposure but the sentence does not put the "
                  "comparator first")
            continue
        why = anchor_problem(c["sentence_id"], sheet, expansion)
        if why:
            block(c, "G08_anchor", why + (" (Claude had marked it indirect)" if c["claimed"].get("indirect") else ""))
            continue
        why = indirect_reason(text, sheet, out_t, str(raw.get("value") or ""))
        if why and not c["claimed"].get("indirect"):
            c["claimed"]["indirect"] = True
            c["guard"] = {"id": "G06_indirect", "why": why}
            log.append(f"G06_indirect: {c['paper_id']} {c['sentence_id']} forced indirect: {why}")
    seen: dict[tuple, dict[str, Any]] = {}
    for c, raw in zip(checked, raw_statements):
        if c["status"] == "rejected":
            continue
        m = re.search(r"[-−–]?\d+(?:[.·]\d+)?", str(raw.get("value") or ""))
        k = (c["sentence_id"], m.group(0) if m else "")
        if k in seen:
            a = seen[k]
            if (a["claimed"].get("direction"), a["claimed"].get("significant")) != (
                    c["claimed"].get("direction"), c["claimed"].get("significant")):
                for x in (a, c):
                    if x["status"] != "rejected":
                        block(x, "G11_self_contradiction", "the same sentence is cited with another direction or "
                              "significance")
        else:
            seen[k] = c
    return log


# --------------------------------------------------------------------------- G12 cherry-picking

def contrary_evidence(top_sheets: Sequence[Mapping[str, Any]], judged: Mapping[str, Any], checked: Sequence[Mapping[str, Any]],
                      direction: str, expansion: Mapping[str, Any], randomised: Mapping[str, bool]) -> list[str]:
    """Significant, anchored, direct rule-read results against ``direction`` in uncited matched randomised papers."""
    other = {"decrease": "increase", "increase": "decrease"}.get(direction)
    if not other:
        return []
    cited = {c["paper_id"] for c in checked if c.get("status") != "rejected"}
    found = []
    for s in top_sheets:
        pid = s["paper_id"]
        if pid in cited or not (judged.get(pid) or {}).get("full_match") or not randomised.get(pid):
            continue
        for sid, v in (s.get("sentences") or {}).items():
            for e in v.get("effects") or []:
                if e.get("significant") and e.get("direction") == other and not anchor_problem(sid, s, expansion) \
                        and not indirect_reason(str(v.get("text") or ""), s, list(expansion.get("outcome_terms") or []),
                                                str(e.get("point"))):
                    found.append(f"{sid} ({e.get('point')}, {other})")
    return found


# --------------------------------------------------------------------------- G14 reasoning

_NUM = re.compile(r"(?<![A-Za-z\-])\d+(?:\.\d+)?%?")
_ACR = re.compile(r"\b[A-Z][A-Z0-9-]{3,}\b")
_ALLOWED_ACR = {"SUPPORTED", "REFUTED", "ASSOCIATION_ONLY", "INSUFFICIENT_EVIDENCE", "CONTEXT_DEPENDENT", "RCTS",
                "MACE", "HBA1C", "COVID-19", "SARS-COV-2", "NOTE", "LLM", "PICO", "GRADE"}


def _allowed_numbers(top_sheets: Sequence[Mapping[str, Any]], extra_text: str = "") -> tuple[str, set[str]]:
    import math
    all_text = " ".join(str(v.get("text") or "") for s in top_sheets for v in (s.get("sentences") or {}).values())
    all_text += " " + " ".join(f"{s.get('title') or ''} {s.get('paper_id')}" for s in top_sheets) + " " + extra_text
    derived = set()
    for m in re.finditer(r"(?<![\w\-])0?\.\d+|\b[1-9]\.\d+", all_text):
        try:
            x = float(m.group(0))
        except ValueError:
            continue
        if x > 0:
            for v in (abs(math.log(x)), 1 - x, x - 1, 100 * (1 - x), 100 * (x - 1)):
                derived |= {f"{abs(v):.2f}", f"{abs(v):.1f}", f"{abs(v):.0f}"}
    return all_text, derived


def reasoning_problem(text: str, cited_ids: Sequence[str], top_sheets: Sequence[Mapping[str, Any]],
                      rules_text: str = "") -> str:
    """Numbers or trial names in a reasoning line that no top paper states (derived ratios and years allowed)."""
    all_text, derived = _allowed_numbers(top_sheets, rules_text)

    def known(n: str) -> bool:
        v = n.rstrip("%")
        return (v in all_text or v in derived or re.fullmatch(r"(?:19|20)\d\d", v) is not None
                or re.fullmatch(r"\d", v) is not None or v.lstrip("0.") in derived)
    nums = [n for n in _NUM.findall(text) if not known(n)]
    acr = [a for a in _ACR.findall(text) if a.upper() not in _ALLOWED_ACR and not re.fullmatch(r"[RG]\d+\w*", a)
           and a not in all_text]
    parts = []
    if nums:
        parts.append(f"numbers in no top paper: {', '.join(nums[:5])}")
    if acr:
        parts.append(f"names in no top paper: {', '.join(acr[:5])}")
    return ("G14: " + "; ".join(parts)) if parts else ""
