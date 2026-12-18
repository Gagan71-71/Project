"""Deterministic scope checks for claims: denominators, time windows, intervention,
outcome and certainty.

These extend :mod:`claim_checks` (roadmap CV-03, CV-04, CV-05). Like every check
there, they are lexical, offline and reproducible, and they can only *restrict*
what a verifier may conclude; none of them can make a claim true.

* **Denominators and rate bases** - "12 of 100" vs "12 of 200", "n = 120" vs
  "n = 240", "per 1,000" vs "per 100,000", absolute vs relative risk.
* **Time windows** - follow-up durations ("at 12 weeks", "over 5 years",
  "12-week") and calendar windows ("in 2019", "between 2010 and 2015").
* **Intervention and outcome substitution** - the decisive quote is about a
  different exposure ("Drug Y" for "Drug X") or a different outcome
  ("hospitalisation" for "mortality", a surrogate for a clinical endpoint).
* **Certainty upgrade** - an unhedged causal claim resting on a quote that only
  says the effect "may" happen or is "suggested".

Flags come in the two strengths used by :mod:`claim_checks`: ``BLOCKING`` flags
discard support from that evidence item, ``CAPPING`` flags allow at most
``partially_supported``.
"""
from __future__ import annotations

from typing import Any
import re

BLOCKING = frozenset({
    "denominator_mismatch", "rate_base_mismatch", "sample_size_mismatch", "absolute_relative_mismatch",
    "time_window_mismatch", "intervention_mismatch", "outcome_mismatch",
})
CAPPING = frozenset({
    "denominator_not_found", "time_window_not_found", "intervention_not_found", "intervention_scope_differs",
    "outcome_not_found", "outcome_scope_differs", "certainty_upgrade",
})

_INT = r"\d{1,3}(?:,\d{3})+|\d+"


def _to_int(raw: str) -> int:
    return int(raw.replace(",", ""))


# ---------------------------------------------------------------- denominators

_FRACTION = re.compile(rf"\b({_INT})\s+(?:of|out of)\s+(?:the\s+)?({_INT})\b", re.I)
_SAMPLE = re.compile(rf"\b[nN]\s*=\s*({_INT})\b")
_RATE_BASE = re.compile(rf"\bper\s+({_INT})\b(?!\s*(?:mg|g|kg|ml|l|%))", re.I)
_ABSOLUTE = re.compile(r"\babsolute (?:risk|rate|difference|reduction|increase)\b|\brisk difference\b", re.I)
_RELATIVE = re.compile(r"\brelative (?:risk|rate|reduction|increase)\b|\b(?:risk|rate|odds|hazard) ratio\b", re.I)


def extract_denominators(text: str) -> dict[str, Any]:
    text = text or ""
    return {
        "fractions": [(_to_int(a), _to_int(b)) for a, b in _FRACTION.findall(text)],
        "sample_sizes": [_to_int(x) for x in _SAMPLE.findall(text)],
        "rate_bases": [_to_int(x) for x in _RATE_BASE.findall(text)],
        "absolute": bool(_ABSOLUTE.search(text)), "relative": bool(_RELATIVE.search(text)),
    }


_PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:%|percent|per cent)", re.I)


def _framing_before(text: str, start: int) -> str | None:
    """'absolute' or 'relative', whichever framing word comes last in the 80 characters before ``start``."""
    window = text[max(0, start - 80):start]
    last = None
    for kind, pattern in (("absolute", _ABSOLUTE), ("relative", _RELATIVE)):
        for m in pattern.finditer(window):
            if last is None or m.start() > last[0]:
                last = (m.start(), kind)
    return last[1] if last else None


def _number_framing_swapped(claim: str, evidence_segment: str) -> bool:
    """A percentage the claim frames as absolute that the evidence frames as relative, or the reverse.

    Evidence often states both framings ("relative risk fell by 50% (absolute 2% versus 1%)"),
    so presence of a framing word is not enough: the framing attached to the same number decides.
    """
    for m in _PERCENT.finditer(claim or ""):
        claimed = _framing_before(claim, m.start())
        if claimed is None:
            continue
        for e in _PERCENT.finditer(evidence_segment or ""):
            if float(e.group(1)) == float(m.group(1)):
                stated = _framing_before(evidence_segment, e.start())
                if stated is not None and stated != claimed:
                    return True
    return False


def check_denominators(claim: str, evidence_segment: str) -> dict[str, Any]:
    """Denominators, sample sizes, rate bases and absolute/relative framing must agree."""
    c, e = extract_denominators(claim), extract_denominators(evidence_segment)
    flags, details = set(), []
    for num, den in c["fractions"]:
        if (num, den) in e["fractions"]:
            details.append({"claim": f"{num} of {den}", "status": "exact"})
        elif any(n == num and d != den for n, d in e["fractions"]):
            flags.add("denominator_mismatch")
            details.append({"claim": f"{num} of {den}", "status": "mismatch",
                            "evidence": [f"{n} of {d}" for n, d in e["fractions"] if n == num]})
        else:
            flags.add("denominator_not_found")
            details.append({"claim": f"{num} of {den}", "status": "not_found"})
    for size in c["sample_sizes"]:
        if size in e["sample_sizes"]:
            details.append({"claim": f"n = {size}", "status": "exact"})
        elif e["sample_sizes"]:
            flags.add("sample_size_mismatch")
            details.append({"claim": f"n = {size}", "status": "mismatch", "evidence": e["sample_sizes"]})
        else:
            flags.add("denominator_not_found")
            details.append({"claim": f"n = {size}", "status": "not_found"})
    for base in c["rate_bases"]:
        if base in e["rate_bases"]:
            details.append({"claim": f"per {base}", "status": "exact"})
        elif e["rate_bases"]:
            flags.add("rate_base_mismatch")
            details.append({"claim": f"per {base}", "status": "mismatch", "evidence": e["rate_bases"]})
        else:
            flags.add("denominator_not_found")
            details.append({"claim": f"per {base}", "status": "not_found"})
    framing_swapped = _number_framing_swapped(claim, evidence_segment)
    if framing_swapped or (c["absolute"] and e["relative"] and not e["absolute"]) \
            or (c["relative"] and e["absolute"] and not e["relative"]):
        flags.add("absolute_relative_mismatch")
        details.append({"claim": "absolute" if c["absolute"] else "relative", "status": "mismatch",
                        "evidence": "relative" if c["absolute"] else "absolute"})
    applicable = bool(c["fractions"] or c["sample_sizes"] or c["rate_bases"] or c["absolute"] or c["relative"])
    status = ("not_applicable" if not applicable else
              "mismatch" if flags & BLOCKING else "not_found" if flags else "consistent")
    return {"status": status, "flags": sorted(flags), "details": details}


# ---------------------------------------------------------------- time windows

_DURATION_UNITS = {"day": ("days", 1.0), "week": ("days", 7.0), "month": ("months", 1.0), "year": ("years", 1.0)}
# Approximate days per unit. Windows in different units are not converted for an exact
# match ("3 months" and "12 weeks" stay not-found, never equal); the conversion only
# catches windows that differ grossly, such as "30 days" against "5 years".
_DAYS_PER = {"days": 1.0, "months": 30.4375, "years": 365.25}
_GROSS_WINDOW_RATIO = 3.0
_DURATION = re.compile(
    r"\b(?:(?:at|after|over|within|during|for|by|through|up to)\s+(?:the\s+)?(?:first\s+)?)?"
    r"(\d+(?:\.\d+)?)(?:\s+|-)(day|week|month|year)s?\b(?!\s+old)", re.I)
_YEAR_RANGE = re.compile(r"\b(?:between|from)\s+((?:19|20)\d{2})\s+(?:and|to|through|until)\s+((?:19|20)\d{2})\b|"
                         r"\b((?:19|20)\d{2})\s*[-–]\s*((?:19|20)\d{2})\b", re.I)
_YEAR_SINGLE = re.compile(r"\b(?:in|during|since|by|throughout)\s+((?:19|20)\d{2})\b", re.I)


def extract_time_windows(text: str) -> dict[str, Any]:
    text = text or ""
    durations = []
    for value, unit in _DURATION.findall(text):
        dim, factor = _DURATION_UNITS[unit.lower()]
        durations.append({"text": f"{value} {unit.lower()}", "dimension": dim, "value": float(value) * factor})
    calendar = []
    for a, b, c, d in _YEAR_RANGE.findall(text):
        lo, hi = (a, b) if a else (c, d)
        calendar.append((int(lo), int(hi)))
    for y in _YEAR_SINGLE.findall(text):
        if not any(lo <= int(y) <= hi and (lo, hi) != (int(y), int(y)) for lo, hi in calendar):
            calendar.append((int(y), int(y)))
    return {"durations": durations, "calendar": sorted(set(calendar))}


def check_time_window(claim: str, evidence_segment: str) -> dict[str, Any]:
    """Follow-up durations and calendar windows stated in the claim must appear in the evidence."""
    c, e = extract_time_windows(claim), extract_time_windows(evidence_segment)
    flags, details = set(), []
    for dur in c["durations"]:
        same_dim = [x for x in e["durations"] if x["dimension"] == dur["dimension"]]
        days = dur["value"] * _DAYS_PER[dur["dimension"]]
        gross = [x for x in e["durations"] if x["dimension"] != dur["dimension"] and days > 0
                 and max(x["value"] * _DAYS_PER[x["dimension"]] / days,
                         days / max(x["value"] * _DAYS_PER[x["dimension"]], 1e-9)) >= _GROSS_WINDOW_RATIO]
        if any(abs(x["value"] - dur["value"]) < 1e-9 for x in same_dim):
            details.append({"claim": dur["text"], "status": "exact"})
        elif same_dim or (gross and len(gross) == len(e["durations"])):
            # Every window the evidence states differs from the claim's, in the same unit, or
            # grossly in another unit.
            flags.add("time_window_mismatch")
            details.append({"claim": dur["text"], "status": "mismatch",
                            "evidence": [x["text"] for x in (same_dim or gross)]})
        else:
            flags.add("time_window_not_found")
            details.append({"claim": dur["text"], "status": "not_found"})
    for lo, hi in c["calendar"]:
        label = str(lo) if lo == hi else f"{lo}-{hi}"
        if (lo, hi) in e["calendar"]:
            details.append({"claim": label, "status": "exact"})
        elif e["calendar"]:
            flags.add("time_window_mismatch")
            details.append({"claim": label, "status": "mismatch",
                            "evidence": [str(a) if a == b else f"{a}-{b}" for a, b in e["calendar"]]})
        else:
            flags.add("time_window_not_found")
            details.append({"claim": label, "status": "not_found"})
    applicable = bool(c["durations"] or c["calendar"])
    status = ("not_applicable" if not applicable else
              "mismatch" if flags & BLOCKING else "not_found" if flags else "consistent")
    return {"status": status, "flags": sorted(flags), "details": details}


# ---------------------------------------------------------------- intervention and outcome

_TRANSITIVE = (r"reduces?|reduced|lowers?|lowered|increases?|increased|improves?|improved|decreases?|decreased|"
               r"prevents?|prevented|causes?|caused|raises?|raised|worsens?|worsened|cuts?|halved|doubled|"
               r"shortens?|shortened|prolongs?|prolonged|delays?|delayed|reverses?|reversed|treats?|treated|"
               r"affects?|affected|leads? to|led to|results? in|resulted in|protects? against|"
               r"is associated with|are associated with|was associated with|were associated with")
_INTRANSITIVE = r"fell|falls?|rose|rises?|declined|declines?|dropped|drops?|grew|grows?"
_NEGATED = r"(?:(?:did|does|do|was|were|is|are)\s+not\s+|failed to\s+|didn't\s+|doesn't\s+|not\s+)?"
_BASE = {"reduce": "reduced", "lower": "lowered", "increase": "increased", "improve": "improved",
         "decrease": "decreased", "prevent": "prevented", "cause": "caused", "raise": "raised"}
_VERB = re.compile(rf"\b{_NEGATED}({_TRANSITIVE}|{_INTRANSITIVE}|reduce|lower|increase|improve|decrease|prevent|"
                   rf"cause|raise)\b", re.I)
_PASSIVE_BE = re.compile(r"\b(?:was|were|is|are|been|being)\s+$", re.I)
_BOUNDARY = re.compile(r"\s(?:by|in|among|at|over|during|compared|versus|vs\.?|relative|than|from|to|when|after|"
                       r"for|with|within|while|whereas|and then|but|which|who|that)\s|[,;:.()\[\]]", re.I)
_GENERIC = frozenset((
    "a an the of this that these those its their his her with without use using receiving received taking "
    "treatment treatments therapy therapies intervention interventions drug drugs medication medications "
    "supplement supplementation regimen dose doses dosing administration exposure group arm patients "
    "participants people subjects individuals adults children women men risk risks rate rates incidence "
    "prevalence level levels odds hazard number numbers likelihood probability chance occurrence frequency "
    "overall total all any significantly significant statistically substantially markedly modestly slightly "
    "daily weekly oral high low higher lower dose-dependent was were is are been be has have had also both "
    "in on at by for to from as compared or and"
).split())
_SYNONYMS = (
    frozenset({"mortality", "death", "deaths", "died", "dying", "survival"}),
    frozenset({"mi", "myocardial-infarction", "heart-attack", "heart-attacks"}),
    frozenset({"bp", "blood-pressure"}),
    frozenset({"hospitalisation", "hospitalization", "hospitalisations", "hospitalizations", "admission",
               "admissions", "hospital-admission", "hospital-admissions"}),
)
_PHRASES = (("myocardial infarction", "myocardial-infarction"), ("heart attacks", "heart-attacks"),
            ("heart attack", "heart-attack"), ("blood pressure", "blood-pressure"),
            ("hospital admissions", "hospital-admissions"), ("hospital admission", "hospital-admission"))
_POPULATION_WORDS = re.compile(r"^\s*(?:in|among|for)\s+[^,]{1,60},\s*", re.I)


def _stem(word: str) -> str:
    for group in _SYNONYMS:
        if word in group:
            return min(group)
    for suffix in ("ies", "es", "s"):
        if len(word) > 4 and word.endswith(suffix) and not word.endswith("ss"):
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


# Qualifiers that describe how an outcome or exposure is measured rather than what it is. A paper
# reporting "stroke" reports "incident stroke over 3 years"; matching must not require these words.
_QUALIFIER_NOTES = re.compile(r"\([^)]*\)|\b(?:at|over|within|after|during|by|for)\s+(?:the\s+)?(?:first\s+)?"
                              r"\d+(?:\.\d+)?\s*(?:-\s*)?(?:days?|weeks?|months?|years?|hours?)\b", re.I)
QUALIFIER_NORMALISATION = True   # experiment E1 switch; see docs/LLM_JUDGE_CAUSAL_CONTRADICTION_BENCHMARK.md
_QUALIFIERS = frozenset("incident new new-onset first all-cause major score scores scale change changes mean "
                        "consumption intake programme program course compound agent product".split())


def entity_tokens(phrase: str) -> frozenset[str]:
    """Normalised content tokens of an intervention or outcome phrase (short names like 'X' kept)."""
    text = (phrase or "").lower()
    if QUALIFIER_NORMALISATION:
        stripped = _QUALIFIER_NOTES.sub(" ", text)
        core = [w for w in re.findall(r"[a-z0-9][a-z0-9\-]*", stripped) if w not in _QUALIFIERS]
        if core and any(w not in _GENERIC for w in core):
            text = " ".join(core)
    for raw, joined in _PHRASES:
        text = text.replace(raw, joined)
    words = re.findall(r"[a-z0-9][a-z0-9\-]*", text)
    return frozenset(_stem(w) for w in words if w not in _GENERIC and not re.fullmatch(r"\d+(?:\.\d+)?", w))


def _clause_subject(before: str) -> str:
    before = re.split(r"[;:]|\b(?:and|but|while|whereas|although)\b", before)[-1]
    before = _POPULATION_WORDS.sub("", before)
    if "," in before:
        before = before.rsplit(",", 1)[-1]
    return before.strip()


def _object_phrase(after: str) -> str:
    m = _BOUNDARY.search(" " + after + " ")
    return (" " + after)[: m.start()].strip() if m else after.strip()


def extract_intervention_outcome(text: str) -> dict[str, Any]:
    """Intervention and outcome phrases around the first effect verb (lexical, best-effort)."""
    text = " ".join((text or "").split())
    m = _VERB.search(text)
    if not m:
        return {"intervention": None, "outcome": None, "verb": None}
    verb = m.group(1).lower()
    before, after = text[: m.start()], text[m.end():]
    passive = bool(_PASSIVE_BE.search(before))
    intransitive = bool(re.fullmatch(_INTRANSITIVE, verb)) or bool(
        re.match(rf"\s*(?:by|from|to)\s+[-−]?\d", after))
    if passive:
        by = re.match(r"\s*by\s+(?!\d)(.+)", after)
        subject = _clause_subject(_PASSIVE_BE.sub("", before))
        return {"intervention": _object_phrase(by.group(1)) if by else None, "outcome": subject or None,
                "verb": verb}
    subject = _clause_subject(before)
    if intransitive:
        return {"intervention": None, "outcome": subject or None, "verb": verb}
    return {"intervention": subject or None, "outcome": _object_phrase(after) or None, "verb": verb}


def _compare_entity(axis: str, claim_phrase: str | None, segment_tokens: frozenset[str],
                    evidence_phrase: str | None) -> tuple[list[str], dict[str, Any] | None]:
    want = entity_tokens(claim_phrase or "")
    if not want:
        return [], None
    if want <= segment_tokens:
        return [], {"axis": axis, "claim": sorted(want), "status": "consistent"}
    have = entity_tokens(evidence_phrase or "")
    if have and not (want & have) and not (want & segment_tokens):
        return [f"{axis}_mismatch"], {"axis": axis, "claim": sorted(want), "evidence": sorted(have),
                                      "status": "mismatch"}
    if want & segment_tokens or want & have:
        return [f"{axis}_scope_differs"], {"axis": axis, "claim": sorted(want), "evidence": sorted(have),
                                           "status": "scope_differs"}
    return [f"{axis}_not_found"], {"axis": axis, "claim": sorted(want), "status": "not_found"}


def check_intervention_outcome(claim: str, evidence_segment: str,
                               structured: dict[str, Any] | None = None) -> dict[str, Any]:
    """The decisive quote must be about the claim's intervention and outcome.

    ``structured`` may carry reviewer- or extractor-supplied ``intervention`` and
    ``outcome`` strings for the evidence (for example a row's ``pico``); when
    present they are used instead of the lexical guess for the evidence side.
    """
    c = extract_intervention_outcome(claim)
    e = extract_intervention_outcome(evidence_segment)
    structured = structured if isinstance(structured, dict) else {}
    segment_tokens = entity_tokens(evidence_segment)
    flags, details = [], []
    for axis in ("intervention", "outcome"):
        ev_phrase = structured.get(axis) if isinstance(structured.get(axis), str) else e[axis]
        tokens = entity_tokens(ev_phrase) if isinstance(structured.get(axis), str) else segment_tokens
        f, d = _compare_entity(axis, c[axis], tokens, ev_phrase)
        flags += f
        if d:
            details.append(d)
    status = ("not_applicable" if not details else
              "mismatch" if set(flags) & BLOCKING else "differs" if flags else "consistent")
    return {"claim": c, "evidence": e, "flags": sorted(flags), "details": details, "status": status}


# ---------------------------------------------------------------- certainty upgrade

_TENTATIVE = re.compile(r"\b(may|might|could|possibly|potentially|suggests?|suggested|suggesting|appears? to|"
                        r"appeared to|preliminary|hypothes\w+|tentative\w*|uncertain)\b", re.I)


def check_certainty(claim: str, evidence_segment: str, *, claim_causal: bool) -> dict[str, Any]:
    """An unhedged causal claim must not rest on a quote that only says the effect may occur."""
    tentative = bool(_TENTATIVE.search(evidence_segment or ""))
    upgraded = claim_causal and tentative and not _TENTATIVE.search(claim or "")
    return {"evidence_tentative": tentative, "flags": ["certainty_upgrade"] if upgraded else []}


def run_scope_checks(claim: str, evidence_segment: str, *, claim_causal: bool,
                     structured: dict[str, Any] | None = None) -> dict[str, Any]:
    """All scope checks for one claim part against the decisive quote."""
    denominators = check_denominators(claim, evidence_segment)
    window = check_time_window(claim, evidence_segment)
    entities = check_intervention_outcome(claim, evidence_segment, structured)
    certainty = check_certainty(claim, evidence_segment, claim_causal=claim_causal)
    flags = sorted(set(denominators["flags"] + window["flags"] + entities["flags"] + certainty["flags"]))
    return {"flags": flags, "denominators": denominators, "time_window": window,
            "intervention_outcome": {k: entities[k] for k in ("flags", "details", "status")},
            "certainty": certainty}
