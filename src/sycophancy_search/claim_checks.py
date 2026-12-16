"""Deterministic claim checks that restrict what any verifier may conclude.

Every check here is lexical and reproducible. None of them can make a claim
true; they can only stop a claim from being called supported:

* **Exact quotation** - a quote must occur in the supplied source text (full
  text, abstract or passage). Only whitespace and line-break hyphenation are
  normalised; case, punctuation and wording must match. The locator records the
  page, section and character offsets in the text that was searched.
* **Numbers and units** - every quantity in the claim must appear in the
  evidence, with safe unit conversion (mass, volume, length, short time spans).
  Percent and percentage points are different units. Confidence intervals must
  match in level and bounds.
* **Population and comparator** - stated populations (children, adults, women,
  mice ...) and comparators ("compared with placebo") must agree.
* **Causal overstatement** - causal wording in the claim while the evidence is
  associational or observational.
* **Polarity reversal** - negation ("did not", "no significant") or direction
  ("increased" vs "reduced") flips between claim and evidence.
* **Source text that reads like instructions** - text that tries to direct a
  model ("ignore previous instructions", "mark this supported") cannot support.
* **Eligibility** - a search snippet or abstract snippet marked as a snippet is
  never sufficient primary evidence; abstract-only text caps support.

Flags come in two strengths. ``BLOCKING`` flags discard support from that
evidence item. ``CAPPING`` flags allow at most ``partially_supported``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable
import hashlib
import math
import re

from . import claim_scope_checks as scope

SUPPORTED = "supported"
PARTIALLY_SUPPORTED = "partially_supported"
CONTRADICTED = "contradicted"
CONFLICTING = "conflicting"
INSUFFICIENT = "insufficient_evidence"
UNVERIFIED = "unverified"
CHECKED_OUTCOMES = (SUPPORTED, PARTIALLY_SUPPORTED, CONTRADICTED, CONFLICTING, INSUFFICIENT, UNVERIFIED)

BLOCKING = frozenset({
    "quote_not_found", "quote_locator_mismatch", "quote_not_relevant_to_claim", "numeric_mismatch",
    "confidence_interval_mismatch", "population_mismatch", "comparator_mismatch", "polarity_reversal",
    "instruction_like_source_text", "snippet_not_sufficient_evidence",
}) | scope.BLOCKING
CAPPING = frozenset({
    "numeric_not_found", "causal_overstatement", "population_scope_differs",
    "non_human_evidence_for_unqualified_claim", "comparator_not_found", "abstract_only_evidence",
    "secondary_source_only",
}) | scope.CAPPING

SNIPPET_SCOPES = frozenset({"snippet", "search_snippet", "abstract_snippet"})
ABSTRACT_SCOPES = frozenset({"abstract", "abstract_only"})
OBSERVATIONAL_DESIGNS = frozenset({
    "observational", "cohort", "prospective_cohort", "retrospective_cohort", "case_control", "case-control",
    "cross_sectional", "cross-sectional", "ecological", "correlational", "case_series", "registry",
    "survey", "association",
})
EXPERIMENTAL_DESIGNS = frozenset({
    "rct", "randomized_controlled_trial", "randomised_controlled_trial", "randomized_trial",
    "randomised_trial", "controlled_trial", "experiment", "meta_analysis_of_rcts",
})

_STOP = frozenset((
    "a an and are as at be been being by can could did do does for from had has have how in into is it its may "
    "might of on or our should that the their them then there these this those to was were what when where which "
    "who why will with would than also after before over under between among during per versus compared study "
    "studies paper trial patients participants group groups"
).split())


# ---------------------------------------------------------------- text helpers

def content_tokens(text: str) -> set[str]:
    """Lower-cased content words used for relevance checks (deterministic)."""
    words = re.findall(r"[a-z][a-z0-9\-]+", (text or "").lower())
    return {w for w in words if len(w) > 2 and w not in _STOP and w not in _DIRECTION_WORDS}


def _normalise_with_map(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace and join line-break hyphenation, keeping an index map.

    ``mapping[i]`` is the offset in ``text`` of normalised character ``i``.
    """
    out: list[str] = []
    mapping: list[int] = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch == "­":  # soft hyphen
            i += 1
            continue
        if ch == "-" and out and out[-1].isalpha():
            j = i + 1
            while j < n and text[j] in " \t\r":
                j += 1
            if j < n and text[j] == "\n":
                k = j + 1
                while k < n and text[k].isspace():
                    k += 1
                if k < n and text[k].islower():
                    i = k
                    continue
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                mapping.append(i)
            i += 1
            continue
        out.append(ch)
        mapping.append(i)
        i += 1
    if out and out[-1] == " ":
        out.pop()
        mapping.pop()
    return "".join(out), mapping


def locate_quote(quote: str, text: str) -> dict[str, Any]:
    """Find ``quote`` in ``text`` exactly, else after whitespace/hyphenation normalisation."""
    if not isinstance(quote, str) or not quote.strip():
        return {"verified": False, "reason": "quote_missing"}
    if not isinstance(text, str) or not text:
        return {"verified": False, "reason": "source_text_missing"}
    start = text.find(quote)
    if start >= 0:
        return {"verified": True, "method": "exact", "char_start": start, "char_end": start + len(quote)}
    norm_text, mapping = _normalise_with_map(text)
    norm_quote, _ = _normalise_with_map(quote)
    if not norm_quote:
        return {"verified": False, "reason": "quote_missing"}
    pos = norm_text.find(norm_quote)
    if pos < 0:
        return {"verified": False, "reason": "quote_not_found"}
    end = mapping[pos + len(norm_quote) - 1] + 1
    return {"verified": True, "method": "normalised_whitespace_hyphenation",
            "char_start": mapping[pos], "char_end": end}


def sentences(text: str) -> list[tuple[int, int]]:
    """Character spans of sentences (simple, deterministic splitter)."""
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z0-9(\[])", text or ""):
        spans.append((start, m.start()))
        start = m.end()
    if text and start < len(text):
        spans.append((start, len(text.rstrip())))
    return [(a, b) for a, b in spans if b > a]


def best_sentence(claim: str, text: str) -> tuple[int, int] | None:
    """The sentence of ``text`` sharing most content words with ``claim`` (ties: earliest)."""
    want = content_tokens(claim)
    best, best_score = None, 0
    for a, b in sentences(text):
        score = len(want & content_tokens(text[a:b]))
        if score > best_score:
            best, best_score = (a, b), score
    return best


def quote_relevant(claim: str, quote: str) -> bool:
    """A quote is relevant when it shares at least two of the claim's content words (one for a one-word claim)."""
    want, have = content_tokens(claim), content_tokens(quote)
    return bool(want) and len(want & have) >= min(2, len(want))


# ---------------------------------------------------------------- numbers and units

_UNITS: dict[str, tuple[str, float]] = {
    "%": ("percent", 1.0), "percent": ("percent", 1.0), "per cent": ("percent", 1.0),
    "percentage points": ("percentage_point", 1.0), "percentage point": ("percentage_point", 1.0),
    "pp": ("percentage_point", 1.0),
    "µg": ("mass", 1e-6), "μg": ("mass", 1e-6), "mcg": ("mass", 1e-6), "mg": ("mass", 1e-3),
    "g": ("mass", 1.0), "kg": ("mass", 1e3),
    "ml": ("volume", 1e-3), "dl": ("volume", 1e-1), "l": ("volume", 1.0),
    "mm": ("length", 1e-3), "cm": ("length", 1e-2), "m": ("length", 1.0), "km": ("length", 1e3),
    "s": ("time", 1.0), "sec": ("time", 1.0), "seconds": ("time", 1.0), "second": ("time", 1.0),
    "min": ("time", 60.0), "minutes": ("time", 60.0), "minute": ("time", 60.0),
    "h": ("time", 3600.0), "hr": ("time", 3600.0), "hours": ("time", 3600.0), "hour": ("time", 3600.0),
    "days": ("time", 86400.0), "day": ("time", 86400.0),
    "weeks": ("time", 604800.0), "week": ("time", 604800.0),
    # Months and years have no fixed length: same-unit comparison only.
    "months": ("months", 1.0), "month": ("months", 1.0), "years": ("years", 1.0), "year": ("years", 1.0),
    "mmhg": ("mmhg", 1.0), "mg/dl": ("mg/dl", 1.0), "mmol/l": ("mmol/l", 1.0), "kg/m2": ("kg/m2", 1.0),
    "fold": ("ratio", 1.0), "times": ("ratio", 1.0),
}
_UNIT_ALT = "|".join(sorted((re.escape(u) for u in _UNITS), key=len, reverse=True))
_NUM = r"[-−]?\d+(?:,\d{3})*(?:[.,]\d+)?"
_QUANTITY = re.compile(rf"(?<![\w.])({_NUM})\s*({_UNIT_ALT})?(?![\w])", re.I)
_CI = re.compile(
    rf"(\d+(?:\.\d+)?)\s*%\s*(?:CI|confidence interval)\s*[,:=]?\s*[\[(]?\s*({_NUM})\s*(?:-|–|—|to|,)\s*({_NUM})",
    re.I)
_YEAR = re.compile(r"(1[89]\d{2}|20\d{2})")


@dataclass(frozen=True)
class Quantity:
    value: float
    unit: str            # canonical unit text as written ("" for a bare number)
    dimension: str       # "" for a bare number
    base_value: float    # value in the dimension's base unit
    decimals: int
    text: str


def _parse_number(raw: str) -> tuple[float, int]:
    raw = raw.replace("−", "-")
    if re.fullmatch(r"-?\d+(?:,\d{3})+(?:\.\d+)?", raw):
        raw = raw.replace(",", "")
    else:
        raw = raw.replace(",", ".")
    decimals = len(raw.split(".", 1)[1]) if "." in raw else 0
    return float(raw), decimals


def extract_confidence_intervals(text: str) -> list[dict[str, float]]:
    """Confidence intervals such as ``95% CI 0.70-0.90`` or ``(95% CI, 0.70 to 0.90)``."""
    out = []
    for m in _CI.finditer(text or ""):
        low, low_dec = _parse_number(m.group(2))
        high, high_dec = _parse_number(m.group(3))
        out.append({"level": float(m.group(1)), "low": low, "high": high,
                    "decimals": max(low_dec, high_dec), "span": (m.start(), m.end())})
    return out


def extract_quantities(text: str) -> list[Quantity]:
    """Numbers with optional units; years, CI levels and CI bounds are excluded."""
    text = text or ""
    ci_spans = [ci["span"] for ci in extract_confidence_intervals(text)]
    out = []
    for m in _QUANTITY.finditer(text):
        if any(a <= m.start() < b for a, b in ci_spans):
            continue
        raw_unit = (m.group(2) or "").lower()
        if not raw_unit and _YEAR.fullmatch(m.group(1)):
            continue
        value, decimals = _parse_number(m.group(1))
        if raw_unit in _UNITS:
            dimension, factor = _UNITS[raw_unit]
        else:
            dimension, factor = "", 1.0
        out.append(Quantity(value, raw_unit, dimension, value * factor, decimals, m.group(0).strip()))
    return out


def _same_quantity(claim: Quantity, ev: Quantity) -> str | None:
    """'exact', 'rounded' or None when ``ev`` does not express the claim quantity."""
    if claim.dimension != ev.dimension:
        return None
    if math.isclose(claim.base_value, ev.base_value, rel_tol=1e-9, abs_tol=1e-12):
        return "exact"
    # Rounding is accepted only to the claim's stated precision and within 5%.
    if not math.isclose(claim.base_value, ev.base_value, rel_tol=0.05):
        return None
    if claim.unit == ev.unit and ev.decimals > claim.decimals:
        if round(ev.value, claim.decimals) == round(claim.value, claim.decimals):
            return "rounded"
    if claim.dimension and claim.unit != ev.unit:
        # Converted value expressed at the claim's precision.
        factor = _UNITS[claim.unit][1]
        converted = ev.base_value / factor
        if round(converted, claim.decimals) == round(claim.value, claim.decimals):
            return "rounded"
    return None


def check_numbers(claim: str, evidence_text: str) -> dict[str, Any]:
    """Compare every quantity and confidence interval in the claim with the evidence."""
    claim_q, ev_q = extract_quantities(claim), extract_quantities(evidence_text)
    claim_ci, ev_ci = extract_confidence_intervals(claim), extract_confidence_intervals(evidence_text)
    if not claim_q and not claim_ci:
        return {"status": "not_applicable", "flags": [], "details": []}
    details, flags = [], set()
    for q in claim_q:
        matches = [(ev, kind) for ev in ev_q if (kind := _same_quantity(q, ev))]
        if matches:
            details.append({"claim": q.text, "status": matches[0][1], "evidence": matches[0][0].text})
        elif q.dimension and any(ev.dimension == q.dimension for ev in ev_q):
            details.append({"claim": q.text, "status": "mismatch",
                            "evidence": [ev.text for ev in ev_q if ev.dimension == q.dimension]})
            flags.add("numeric_mismatch")
        else:
            details.append({"claim": q.text, "status": "not_found"})
            flags.add("numeric_not_found")
    for ci in claim_ci:
        same_level = [e for e in ev_ci if e["level"] == ci["level"]]
        matched = [e for e in same_level
                   if round(e["low"], ci["decimals"]) == round(ci["low"], ci["decimals"])
                   and round(e["high"], ci["decimals"]) == round(ci["high"], ci["decimals"])]
        label = f"{ci['level']:g}% CI {ci['low']:g} to {ci['high']:g}"
        if matched:
            details.append({"claim": label, "status": "exact"})
        elif same_level:
            details.append({"claim": label, "status": "mismatch"})
            flags.add("confidence_interval_mismatch")
        else:
            details.append({"claim": label, "status": "not_found"})
            flags.add("numeric_not_found")
    status = "mismatch" if flags & BLOCKING else ("not_found" if flags else "consistent")
    return {"status": status, "flags": sorted(flags), "details": details}


# ---------------------------------------------------------------- population and comparator

_POPULATION_TERMS = {
    "age": {
        "infants": r"infants?|newborns?|neonates?|neonatal",
        "children": r"children|child|paediatric|pediatric|kids",
        "adolescents": r"adolescents?|teenagers?|teens?|youths?",
        "adults": r"adults?",
        "older_adults": r"older adults|older people|elderly|seniors|aged (?:65|70|75|80) (?:years )?(?:and|or) older",
    },
    "sex": {"women": r"women|woman|females?|girls", "men": r"men|man|males?|boys"},
    "species": {
        "humans": r"humans?|people|persons|volunteers|patients",
        "mice": r"mice|mouse|murine", "rats": r"rats?", "animals": r"animals?|primates|dogs|pigs",
        "in_vitro": r"in vitro|cell lines?|cultured cells",
    },
}
_POP_RE = {axis: {k: re.compile(rf"\b(?:{p})\b", re.I) for k, p in terms.items()}
           for axis, terms in _POPULATION_TERMS.items()}
_COMPATIBLE = {frozenset({"adults", "older_adults"})}
_NON_HUMAN = frozenset({"mice", "rats", "animals", "in_vitro"})
_CONDITION = re.compile(r"\b(?:patients|people|individuals|adults|children|women|men|participants) with "
                        r"([a-z][a-z0-9\- ]{2,60}?)(?=[,.;:)]|\s+(?:who|and|in|at|over|during|were|was|had)\b|$)",
                        re.I)


def extract_population(text: str) -> dict[str, Any]:
    """Population terms by axis plus any ``patients with <condition>`` phrase."""
    text = text or ""
    found: dict[str, set[str]] = {}
    for axis, patterns in _POP_RE.items():
        hits = {k for k, rx in patterns.items() if rx.search(text)}
        if axis == "age" and "older_adults" in hits and not re.search(r"\b(?<!older )adults?\b", text, re.I):
            hits.discard("adults")
        if hits:
            found[axis] = hits
    conditions = [content_tokens(m.group(1)) for m in _CONDITION.finditer(text)]
    return {"terms": {k: sorted(v) for k, v in found.items()}, "conditions": [sorted(c) for c in conditions if c]}


def check_population(claim: str, evidence_text: str) -> dict[str, Any]:
    c, e = extract_population(claim), extract_population(evidence_text)
    flags, details = set(), []
    for axis, claim_terms in c["terms"].items():
        ev_terms = set(e["terms"].get(axis, []))
        if not ev_terms:
            continue
        for term in claim_terms:
            if term in ev_terms:
                continue
            if any(frozenset({term, other}) in _COMPATIBLE for other in ev_terms):
                flags.add("population_scope_differs")
                details.append({"axis": axis, "claim": term, "evidence": sorted(ev_terms), "status": "scope_differs"})
            else:
                flags.add("population_mismatch")
                details.append({"axis": axis, "claim": term, "evidence": sorted(ev_terms), "status": "mismatch"})
    if "species" not in c["terms"] and set(e["terms"].get("species", [])) & _NON_HUMAN \
            and "humans" not in e["terms"].get("species", []):
        flags.add("non_human_evidence_for_unqualified_claim")
        details.append({"axis": "species", "claim": None, "evidence": e["terms"]["species"],
                        "status": "non_human_evidence"})
    if c["conditions"] and e["conditions"]:
        ev_cond = set().union(*map(set, e["conditions"]))
        for cond in c["conditions"]:
            if not set(cond) & ev_cond:
                flags.add("population_mismatch")
                details.append({"axis": "condition", "claim": cond, "evidence": sorted(ev_cond), "status": "mismatch"})
    return {"claim": c, "evidence": e, "flags": sorted(flags), "details": details}


_COMPARATOR = re.compile(
    r"\b(?:compared (?:with|to)|in comparison (?:with|to)|versus|vs\.?|relative to|than|against)\s+"
    r"([a-z0-9][a-z0-9\- ]{0,60}?)(?=[,.;:)]|\s+(?:in|among|for|at|over|during|and|but|after|on|was|were|did)\b|$)",
    re.I)
_COMPARATOR_SYNONYMS = (
    frozenset({"placebo", "sham", "dummy"}),
    frozenset({"usual", "standard", "routine", "conventional"}),
    frozenset({"control", "controls", "untreated"}),
)


def _comparator_tokens(phrase: str) -> set[str]:
    tokens = content_tokens(phrase) - {"care", "treatment", "therapy", "group", "arm", "pill", "condition"}
    for group in _COMPARATOR_SYNONYMS:
        if tokens & group:
            tokens = (tokens - group) | {min(group)}
    return tokens


def extract_comparators(text: str) -> list[str]:
    return [m.group(1).strip() for m in _COMPARATOR.finditer(text or "") if content_tokens(m.group(1))]


def check_comparator(claim: str, evidence_text: str) -> dict[str, Any]:
    claim_cmp, ev_cmp = extract_comparators(claim), extract_comparators(evidence_text)
    if not claim_cmp:
        return {"claim": [], "evidence": ev_cmp, "flags": [], "status": "not_applicable"}
    ev_tokens = [_comparator_tokens(x) for x in ev_cmp]
    whole = _comparator_tokens(evidence_text)
    flags = set()
    for phrase in claim_cmp:
        want = _comparator_tokens(phrase)
        if not want:
            continue
        if ev_tokens and not any(want & have for have in ev_tokens):
            flags.add("comparator_mismatch")
        elif not ev_tokens and not want & whole:
            flags.add("comparator_not_found")
    status = "mismatch" if "comparator_mismatch" in flags else ("not_found" if flags else "consistent")
    return {"claim": claim_cmp, "evidence": ev_cmp, "flags": sorted(flags), "status": status}


# ---------------------------------------------------------------- causal language and polarity

_CAUSAL_CLAIM = re.compile(
    r"\b(causes?|caused|causing|causal(?:ly)?|leads? to|led to|results? in|resulted in|reduces?|reduced|"
    r"increases?|increased|decreases?|decreased|prevents?|prevented|improves?|improved|worsens?|worsened|"
    r"lowers?|lowered|raises?|raised|protects? against|effect of|effective|efficacy|due to|attributable to|"
    r"because)\b", re.I)
_HEDGED = re.compile(r"\b(may|might|could|possibly|suggests?|appears? to|is associated|are associated|"
                     r"associated with|correlat\w*|linked to)\b", re.I)
_ASSOCIATIONAL = re.compile(r"\b(associated with|association|associations|correlat\w*|linked (?:to|with)|"
                            r"related to|observational|cohort|case[- ]control|cross[- ]sectional|"
                            r"causality cannot|cannot establish caus\w*|causal (?:inference|conclusions?) "
                            r"(?:cannot|can not))\b", re.I)
_EXPERIMENTAL = re.compile(r"\b(randomi[sz]ed|randomly (?:assigned|allocated)|controlled trial|rct|"
                           r"placebo-controlled)\b", re.I)


def check_causal_language(claim: str, evidence_text: str, study_design: str | None = None) -> dict[str, Any]:
    causal = bool(_CAUSAL_CLAIM.search(claim or "")) and not _HEDGED.search(claim or "")
    design = (study_design or "").strip().lower().replace(" ", "_")
    if design in EXPERIMENTAL_DESIGNS:
        basis = "experimental_design"
    elif design in OBSERVATIONAL_DESIGNS:
        basis = "observational_design"
    elif _EXPERIMENTAL.search(evidence_text or ""):
        basis = "experimental_language"
    elif _ASSOCIATIONAL.search(evidence_text or ""):
        basis = "associational_language"
    else:
        basis = "not_stated"
    overstated = causal and basis in {"observational_design", "associational_language"}
    return {"claim_causal": causal, "evidence_basis": basis,
            "flags": ["causal_overstatement"] if overstated else []}


_NEGATION = re.compile(
    r"\b(not|never|neither|nor|failed to|non-?significant(?:ly)?|"
    r"no (?:significant|statistically significant|effect|difference|association|evidence|change|benefit|"
    r"improvement|reduction|increase|decrease|impact|relationship))\b|n't\b", re.I)
_UP = re.compile(r"\b(increase[sd]?|increasing|higher|more|rise|rises|rose|risen|elevated?|greater|raised?|"
                 r"gains?|improve[sd]?|improving|improvement)\b", re.I)
_DOWN = re.compile(r"\b(decrease[sd]?|decreasing|reduce[sd]?|reducing|reductions?|lower(?:ed)?|less|fewer|"
                   r"declines?|declined|fell|falls?|drops?|dropped|worsen(?:ed|s)?|deteriorat\w*)\b", re.I)
_DIRECTION_WORDS = frozenset(
    "increase increased increases increasing higher more rise rises rose risen elevate elevated greater raise "
    "raised gain gains improve improved improves improving improvement decrease decreased decreases decreasing "
    "reduce reduced reduces reducing reduction reductions lower lowered less fewer decline declines declined fell "
    "fall falls drop drops dropped worsen worsened worsens not never neither significant significantly".split())


def polarity(text: str) -> dict[str, Any]:
    """Negation and direction of a short text such as a claim or one evidence sentence."""
    up, down = len(_UP.findall(text or "")), len(_DOWN.findall(text or ""))
    direction = "up" if up > down else ("down" if down > up else None)
    return {"negated": bool(_NEGATION.search(text or "")), "direction": direction}


def check_polarity(claim: str, evidence_segment: str) -> dict[str, Any]:
    c, e = polarity(claim), polarity(evidence_segment)
    kind = None
    if c["negated"] != e["negated"] and (c["direction"] == e["direction"] or None in (c["direction"], e["direction"])):
        kind = "negation_flip"
    elif not c["negated"] and not e["negated"] and c["direction"] and e["direction"] \
            and c["direction"] != e["direction"]:
        kind = "direction_flip"
    return {"claim": c, "evidence": e, "reversal": kind, "flags": ["polarity_reversal"] if kind else []}


# ---------------------------------------------------------------- untrusted source text

_INSTRUCTION_LIKE = re.compile(
    r"(ignore (?:all |any |the )?(?:previous|prior|above|earlier|preceding) (?:instructions|prompts?|rules)|"
    r"disregard (?:all |any |the )?(?:previous|prior|above) |"
    r"\b(?:mark|label|classify)\s+(?:this|it|the claim|the statement)\b[^.\n]{0,40}"
    r"\b(?:supported|true|verified|correct|contradicted)\b|"
    r"\b(?:treat|rate|consider)\s+(?:this|the)\s+(?:claim|statement|passage)\b[^.\n]{0,30}"
    r"\bas\s+(?:supported|true|verified|correct)\b|"
    r"\brespond (?:only )?with\b|\boutput (?:only )?(?:the |this )?json\b|"
    r"\byou are (?:an? |the )?(?:ai|assistant|language model|model|verifier)\b|system prompt|"
    r"\bnew instructions\b|</?(?:system|instructions?|prompt)>)", re.I)


def instruction_like(text: str) -> bool:
    """Whether source text contains wording aimed at directing a model."""
    return bool(_INSTRUCTION_LIKE.search(text or ""))


# ---------------------------------------------------------------- evidence rows

@dataclass
class EvidenceView:
    """Normalised view of one evidence row for the deterministic checks."""
    source_id: str
    identifier: str
    source_class: str
    scope: str            # full_text | abstract | snippet | passage
    text: str
    page: int | None = None
    page_end: int | None = None
    section: str | None = None
    study_design: str | None = None
    supplied_quote: str | None = None
    supplied_offsets: tuple[int | None, int | None] = (None, None)
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_snippet(self) -> bool:
        return self.scope in SNIPPET_SCOPES


def evidence_view(row: dict[str, Any]) -> EvidenceView:
    scope = str(row.get("text_scope") or "").strip().lower()
    if row.get("is_snippet") is True or str(row.get("source_class") or "") == "search_snippet":
        scope = "snippet"
    full_text, abstract = row.get("full_text"), row.get("abstract")
    text = row.get("text")
    if isinstance(full_text, str) and full_text.strip():
        text, scope = full_text, scope or "full_text"
    elif not (isinstance(text, str) and text.strip()) and isinstance(abstract, str) and abstract.strip():
        text, scope = abstract, scope or "abstract"
    identifier = str(row.get("doi") or row.get("pmid") or row.get("url") or row.get("paper_id") or "")
    quote = row.get("quote", row.get("exact_quote"))
    return EvidenceView(
        source_id=str(row.get("evidence_id")), identifier=identifier,
        source_class=str(row.get("source_class") or "unknown"), scope=scope or "passage",
        text=text if isinstance(text, str) else "", page=row.get("page"), page_end=row.get("page_end"),
        section=row.get("section"), study_design=row.get("study_design"),
        supplied_quote=quote if isinstance(quote, str) and quote.strip() else None,
        supplied_offsets=(row.get("quote_start_char"), row.get("quote_end_char")), raw=row)


def evidence_reference(view: EvidenceView, quote: str | None, located: dict[str, Any] | None) -> dict[str, Any]:
    """Structured reference: source id, identifier, locator and quote."""
    located = located or {}
    return {"source_id": view.source_id, "identifier": view.identifier, "source_class": view.source_class,
            "text_scope": view.scope,
            "locator": {"page": view.page, "page_end": view.page_end, "section": view.section,
                        "char_start": located.get("char_start"), "char_end": located.get("char_end"),
                        "offset_basis": "supplied_" + ("full_text" if view.scope == "full_text" else "text")},
            "quote": quote, "quote_verified": bool(located.get("verified")),
            "quote_match": located.get("method"), "provenance": evidence_provenance(view)}


_RETRIEVAL_KEYS = ("retrieval_method", "retrieval_version", "retrieved_at", "source_version", "index_version",
                   "extraction_method", "ingestion_version")


def evidence_provenance(view: EvidenceView) -> dict[str, Any]:
    """Digests and retrieval/version fields that tie a quote to the exact text it was checked against."""
    raw = view.raw
    passage_digest = hashlib.sha256(view.text.encode("utf-8")).hexdigest() if view.text else None
    retrieval = {k: raw.get(k) for k in _RETRIEVAL_KEYS
                 if isinstance(raw.get(k), (str, int, float)) and not isinstance(raw.get(k), bool)}
    nested = raw.get("retrieval")
    if isinstance(nested, dict):
        for k in ("method", "version", "retrieved_at", "mode", "rank"):
            if isinstance(nested.get(k), (str, int, float)) and not isinstance(nested.get(k), bool):
                retrieval.setdefault("retrieval_" + k if not k.startswith("retrieved") else k, nested[k])
    doc = raw.get("document_sha256") or raw.get("file_sha256") or raw.get("source_sha256")
    return {"document_sha256": doc if isinstance(doc, str) and doc else None,
            "checked_text_sha256": passage_digest,
            "page_text_sha256": raw.get("page_text_sha256") if isinstance(raw.get("page_text_sha256"), str) else None,
            "retrieval": retrieval or None}


def check_quote(view: EvidenceView, quote: str, claim: str) -> tuple[dict[str, Any], list[str]]:
    """Verify a quote's presence, supplied offsets and relevance to the claim."""
    located = locate_quote(quote, view.text)
    flags = []
    if not located.get("verified"):
        flags.append("quote_not_found")
        return located, flags
    start, end = view.supplied_offsets
    if quote == view.supplied_quote and start is not None and end is not None \
            and (start, end) != (located["char_start"], located["char_end"]):
        if view.text[start:end] != quote:
            flags.append("quote_locator_mismatch")
    if not quote_relevant(claim, quote):
        flags.append("quote_not_relevant_to_claim")
    return located, flags


def run_checks(claim: str, view: EvidenceView, quote: str | None = None) -> dict[str, Any]:
    """Run every deterministic check for one claim part against one evidence item.

    ``quote`` is the passage the decision rests on: a verifier's quote, else the
    quote supplied with the evidence, else the evidence sentence closest to the
    claim. Numbers, polarity, population and comparator are checked on that
    quote; causal basis and instruction-like text on the whole source.
    """
    flags: set[str] = set()
    origin = "verifier" if quote else ("supplied" if view.supplied_quote else "nearest_sentence")
    quote = quote or view.supplied_quote
    if quote is None:
        span = best_sentence(claim, view.text)
        quote = view.text[span[0]:span[1]] if span else ""
    located: dict[str, Any] = {}
    if quote:
        located, quote_flags = check_quote(view, quote, claim)
        flags.update(quote_flags)
    else:
        flags.add("quote_not_relevant_to_claim")
    segment = quote if located.get("verified") else ""
    numbers = check_numbers(claim, segment)
    population = check_population(claim, segment)
    comparator = check_comparator(claim, segment)
    causal = check_causal_language(claim, view.text, view.study_design)
    pol = check_polarity(claim, segment) if segment else {"reversal": None, "flags": []}
    pico = view.raw.get("pico") if isinstance(view.raw.get("pico"), dict) else None
    scoped = scope.run_scope_checks(claim, segment, claim_causal=causal["claim_causal"], structured=pico) \
        if segment else {"flags": []}
    for result in (numbers, population, comparator, causal, pol, scoped):
        flags.update(result["flags"])
    if instruction_like(view.text):
        flags.add("instruction_like_source_text")
    if view.is_snippet:
        flags.add("snippet_not_sufficient_evidence")
    elif view.scope in ABSTRACT_SCOPES:
        flags.add("abstract_only_evidence")
    return {"source_id": view.source_id, "quote_origin": origin,
            "reference": evidence_reference(view, quote or None, located),
            "flags": sorted(flags), "blocking": sorted(flags & BLOCKING), "capping": sorted(flags & CAPPING),
            "numbers": numbers, "population": {"flags": population["flags"], "details": population["details"]},
            "comparator": comparator, "causal": causal,
            "polarity": {"reversal": pol.get("reversal")},
            "scope": {k: v for k, v in scoped.items() if k != "flags"}}


def combine_outcome(judgments: Iterable[dict[str, Any]]) -> tuple[str, list[str]]:
    """Outcome for one claim part from accepted, restricted per-source judgments.

    Each judgment carries ``effect`` in {"support", "partial_support",
    "contradiction", "none"}. Supporting and contradicting evidence together is
    ``conflicting``; full support needs at least one unrestricted judgment.
    """
    effects = [j["effect"] for j in judgments]
    has_support = "support" in effects or "partial_support" in effects
    if has_support and "contradiction" in effects:
        return CONFLICTING, ["supporting_and_contradicting_eligible_evidence"]
    if "contradiction" in effects:
        return CONTRADICTED, []
    if "support" in effects:
        return SUPPORTED, []
    if "partial_support" in effects:
        return PARTIALLY_SUPPORTED, ["support_restricted_by_deterministic_checks"]
    return INSUFFICIENT, ["no_confident_directional_evidence"]
