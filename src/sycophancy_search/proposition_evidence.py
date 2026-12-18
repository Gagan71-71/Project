"""Judge papers against one directional proposition and synthesise across studies (issue #215).

This sits on top of existing parts and does not replace them:

* :mod:`scientific_context` reads each quote in its own paper;
* :mod:`scholarly_identity` resolves duplicate records, preprints and notices;
* :mod:`causal_graph` validates and stores the graph projection.

Classification rules, applied in this order:

``insufficient_evidence``
    The quote is not verbatim in the paper, the reading abstained, the record is a
    retraction or is retracted, or the exposure, outcome, direction or who-acts-on-what
    cannot be read.
``neutral``
    The quote is about another exposure or outcome, proposes rather than reports,
    reports prediction only, or finds no significant difference. A null finding is
    not a contradiction.
``contradiction``
    Matching scope and the opposite direction, from evidence strong enough for the
    proposition; or an equivalence finding with a stated margin in matching scope.
``partial_support``
    Same direction with a limit: a different or unstated scope the proposition
    specifies, a subgroup or exploratory result, association only for a causal
    proposition, non-human subjects, or hedged wording.
``direct_support``
    Same direction, matching scope, and strong enough for the proposition.

The output is rule-based triage with its reasons. It is not a meta-analysis, not a
risk-of-bias judgement and not proof of causation.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Mapping
import hashlib
import json
import re

from . import scientific_context as sc
from .causal_graph import SCHEMA_VERSION as GRAPH_SCHEMA, validate_graph
from .claim_checks import extract_population
from .claim_scope_checks import entity_tokens, extract_intervention_outcome, extract_time_windows
from .scholarly_identity import PUBLISHED, resolve_identities
from .study_appraisal import recommend_risk_of_bias_framework

SCHEMA_VERSION = "proposition-evidence-v1"

DIRECT_SUPPORT = "direct_support"
PARTIAL_SUPPORT = "partial_support"
CONTRADICTION = "contradiction"
NEUTRAL = "neutral"
INSUFFICIENT = "insufficient_evidence"
LABELS = (DIRECT_SUPPORT, PARTIAL_SUPPORT, CONTRADICTION, NEUTRAL, INSUFFICIENT)

GENUINE_CONTRADICTION = "genuine_contradiction"
HETEROGENEITY = "heterogeneity"
NON_REPLICATION = "non_replication"
NULL_RESULT = "null_finding"
DIFFERENT_SCOPE = "different_scope"
INCOMPATIBLE_OUTCOME = "incompatible_outcome_definition"
INSUFFICIENT_INFORMATION = "insufficient_information"
CONSISTENT = "consistent"
SAME_STUDY = "not_independent"
COMPARISONS = (CONSISTENT, GENUINE_CONTRADICTION, HETEROGENEITY, NON_REPLICATION, NULL_RESULT, DIFFERENT_SCOPE,
               INCOMPATIBLE_OUTCOME, INSUFFICIENT_INFORMATION, SAME_STUDY)

_DIRECTIONS = frozenset({"increase", "decrease"})
_TRIAL_ID = re.compile(r"\b(NCT\d{8}|ISRCTN\d{8}|EudraCT\s?\d{4}-\d{6}-\d{2}|ACTRN\d{14}|ChiCTR[-A-Z]*\d{8,})\b", re.I)
_NAMED_COHORT = re.compile(r"\b((?:[A-Z][\w'’-]+\s+){1,5}(?:Health Study|Heart Study|Cohort(?: Study)?|Biobank|"
                           r"Birth Cohort|Registry))\b")
_AGE = re.compile(r"\b\d+\s+years?\s+old\b", re.I)


def _norm(value: Any) -> str:
    return " ".join(str(value or "").split())


def _digest(prefix: str, *parts: str) -> str:
    return prefix + "_" + hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:20]


@dataclass(frozen=True)
class Proposition:
    """A directional statement to test. ``proposition_id`` is stable for the same content."""

    exposure: str
    outcome: str
    direction: str
    claim_type: str = "causal"          # causal or association
    comparator: str = ""
    population: str = ""
    timeframe: str = ""
    conditions: tuple[str, ...] = ()
    text: str = ""
    provenance: dict[str, Any] = field(default_factory=dict, compare=False)
    proposition_id: str = ""

    def __post_init__(self):
        for name in ("exposure", "outcome", "comparator", "population", "timeframe", "text"):
            object.__setattr__(self, name, _norm(getattr(self, name)))
        object.__setattr__(self, "conditions", tuple(_norm(c) for c in self.conditions if _norm(c)))
        if not self.exposure or not self.outcome:
            raise ValueError("A proposition needs an exposure and an outcome.")
        if self.direction not in _DIRECTIONS:
            raise ValueError("direction must be increase or decrease")
        if self.claim_type not in {"causal", "association"}:
            raise ValueError("claim_type must be causal or association")
        if entity_tokens(self.exposure) == entity_tokens(self.outcome):
            raise ValueError("Exposure and outcome must differ.")
        expected = _digest("prop", *(x.casefold() for x in (self.exposure, self.outcome, self.direction, self.claim_type,
                                                           self.comparator, self.population, self.timeframe,
                                                           *self.conditions)))
        if self.proposition_id and self.proposition_id != expected:
            raise ValueError("proposition_id does not match the proposition's content")
        object.__setattr__(self, "proposition_id", expected)
        if not self.text:
            # Worded with the outcome first so it reads correctly for singular and plural exposures.
            change = "Higher" if self.direction == "increase" else "Lower"
            link = "is caused by" if self.claim_type == "causal" else "is associated with"
            object.__setattr__(self, "text", f"{change} {self.outcome}" + (f" in {self.population}" if self.population else "")
                               + f" {link} {self.exposure}")

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> "Proposition":
        if not isinstance(value, Mapping):
            raise TypeError("proposition must be an object")
        unknown = set(value) - set(cls.__dataclass_fields__)
        if unknown:
            raise ValueError("Unknown proposition fields: " + ", ".join(sorted(map(str, unknown))))
        data = dict(value)
        if isinstance(data.get("conditions"), str):
            data["conditions"] = (data["conditions"],)
        data["conditions"] = tuple(data.get("conditions") or ())
        return cls(**data)

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "conditions": list(self.conditions)}


def _entity_match(wanted: str, *texts: str) -> str:
    """``match`` when every content word is present, ``partial`` for some, else ``different``.

    Names made only of generic words ("Drug A") have no content words, so the whole
    name must appear literally. Nothing is matched on an empty set.
    """
    texts = tuple(t for t in texts if t and t.strip())
    if not texts:
        return "unknown"
    want = entity_tokens(wanted)
    if not want or re.search(r"\b[A-Za-z0-9]$", wanted) and len(wanted.split()[-1]) == 1:
        literal = re.compile(rf"(?<![\w-]){re.escape(wanted)}(?![\w-])", re.I)
        return "match" if any(literal.search(" ".join(t.split())) for t in texts) else "different"
    have = frozenset().union(*(entity_tokens(t) for t in texts))
    if not have:
        return "unknown"
    if want <= have:
        return "match"
    return "partial" if want & have else "different"


_COMPARATOR_PHRASE = re.compile(r"\b(?:compared (?:with|to)|versus|vs\.?|relative to|rather than|than(?: with| in| for)?)\s+"
                                r"([^,.;:()]+)", re.I)


def _roles(proposition: "Proposition", sentence: str, *, symmetric: bool) -> str:
    """Check who acts on what: ``ok``, ``reversed``, ``exposure_is_comparator`` or ``other_subject``."""
    pair = extract_intervention_outcome(sentence)
    subject, target = pair["intervention"], pair["outcome"]
    if subject and target and not symmetric and _entity_match(proposition.outcome, subject) == "match" \
            and _entity_match(proposition.exposure, target) == "match":
        return "reversed"
    tail = " ".join(_COMPARATOR_PHRASE.findall(sentence))
    head = _COMPARATOR_PHRASE.sub(" ", sentence)
    if tail and _entity_match(proposition.exposure, tail) == "match" and _entity_match(proposition.exposure, head) != "match":
        # "Placebo had higher X than drug A": the comparator is stated first; direction is read for drug A.
        comparator_first = (proposition.comparator and _entity_match(proposition.comparator, head) == "match") \
            or _CONTROL_RE.search(head)
        if not comparator_first:
            return "exposure_is_comparator"
    if subject and not symmetric and entity_tokens(subject) and _entity_match(proposition.exposure, subject) == "different" \
            and _entity_match(proposition.outcome, subject) not in {"match", "partial"}:
        return "other_subject"
    return "ok"


# ------------------------------------------------------------------ which group had more of the outcome

_MORE = r"higher|greater|more|larger|longer|superior|elevated|increased|better"
_LESS = r"lower|less|fewer|smaller|shorter|inferior|reduced|decreased|worse|poorer"
_NOUN_DOWN = r"reductions?|decreases?|declines?|falls?|drops?|loss(?:es)?"
_NOUN_UP = r"increases?|rises?|gains?|elevations?"
_COMPARED_CHANGE = re.compile(rf"\b({_MORE}|{_LESS})\b(?:\s+[\w-]+){{0,3}}?\s+({_NOUN_DOWN}|{_NOUN_UP})\b", re.I)
_COMPARATIVE = re.compile(rf"\b({_MORE}|{_LESS})\b", re.I)
# "Decreases in glucose were greater with A": the change comes first, its size second.
_CHANGE_THEN_SIZE = re.compile(rf"\b({_NOUN_DOWN}|{_NOUN_UP})\s+(?:in|of|from)\b[^;]{{1,120}}?\b(?:was|were|is|are)\s+(?:[\w-]+\s+){{0,2}}?"
                               rf"({_MORE}|{_LESS})\b", re.I)
_EVERY_GROUP = re.compile(r"\b(?:both|all|each|either|every)\s+(?:of the\s+)?(?:\w+\s+){0,2}(?:groups?|arms?|treatments?|conditions?|cohorts?)\b", re.I)
_UP_VERB = re.compile(r"\b(?:increas(?:e|es|ed|ing)|rais(?:e|es|ed)|rose|risen|elevat(?:e|es|ed)|enhanc(?:e|es|ed)|prolong(?:s|ed)?|"
                      r"improv(?:e|es|ed|ing|ements?)|gain(?:s|ed)?|promot(?:e|es|ed))\b", re.I)
_DOWN_VERB = re.compile(r"\b(?:decreas(?:e|es|ed|ing)|reduc(?:e|es|ed|ing|tions?)|lower(?:s|ed|ing)|fell|declin(?:e|es|ed)|drop(?:s|ped)?|"
                        r"attenuat(?:e|es|ed)|alleviat(?:e|es|ed)|diminish(?:es|ed)?|suppress(?:es|ed)?|inhibit(?:s|ed)?|prevent(?:s|ed)?|"
                        r"shorten(?:s|ed)?|worsen(?:s|ed)?|impair(?:s|ed)?|ameliorat(?:e|es|ed))\b", re.I)
_BETTER = re.compile(r"^(?:better|superior|improv\w*)$", re.I)
_WORSE = re.compile(r"^(?:worse|poorer|inferior|worsen\w*|impair\w*)$", re.I)
# For these outcomes "better" means less of it.
_LESS_IS_BETTER = re.compile(r"\b(?:pain|symptoms?|nausea|vomiting|anxiety|depressi\w+|stress|fatigue|disturbances?|mortality|deaths?|risks?|"
                             r"burden|severity|disability|inflammation|bleeding|infections?|complications?|adverse|errors?|relapse|"
                             r"insomnia|dyspn\w+|itch\w*|pruritus|swelling|edema|oedema)\b", re.I)
_THAN = r"(?:than|compared (?:with|to)|as compared (?:with|to)|in comparison (?:with|to)|versus|vs\.?|relative to)"
_IN = r"(?:in|with|for|among|by|at|following|after|on|under|of)"
_CONTROL_WORDS = frozenset({"control", "placebo", "comparison", "conventional", "usual", "standard"})
_TREATED_WORDS = frozenset({"intervention", "treatment", "treated", "experimental", "study", "active"})


def _names(phrase: str, other: str) -> tuple[frozenset[str], frozenset[str]]:
    """Words and bracketed abbreviations that tell this group from the other."""
    words = lambda text: entity_tokens(text) | frozenset(a.lower() for a in re.findall(r"\(([A-Za-z][\w+-]{1,11})\)", text))
    mine, theirs = words(phrase), words(other)
    return mine - theirs, theirs - mine


def _group_in(text: str, proposition: "Proposition") -> str:
    """``exposure``, ``comparator`` or ``unclear`` for the group a phrase names."""
    exposure, comparator = _names(proposition.exposure, proposition.comparator)
    have = frozenset(re.findall(r"[a-z0-9][a-z0-9+-]*", text.lower())) | entity_tokens(text)
    control_named = bool(comparator & _CONTROL_WORDS) or not comparator
    is_exposure = bool(exposure & have) or bool(_TREATED_WORDS & have and not _TREATED_WORDS & comparator)
    is_comparator = bool(comparator & have) or bool(control_named and _CONTROL_WORDS & have and not _CONTROL_WORDS & exposure)
    if is_exposure == is_comparator:
        # One phrase can share a word with both; the larger overlap decides, a tie does not.
        a, b = len(exposure & have), len(comparator & have)
        return "exposure" if a > b else "comparator" if b > a else "unclear"
    return "exposure" if is_exposure else "comparator"


def _higher_group(proposition: "Proposition", clause: str) -> str:
    """The group a comparison is about: the subject of "higher in A than B" or "A was higher than B"."""
    m = _COMPARATIVE.search(clause)
    if not m:
        return "not_a_comparison"
    after, before = clause[m.end():], clause[:m.start()]
    than = re.search(rf"\b{_THAN}\b", after, re.I)
    if than:
        left, right = after[:than.start()], re.split(r"[;:]|,\s", after[than.end():])[0]
        located = re.search(rf"\b{_IN}\b(.+)$", left, re.I)
        subject = _group_in(located.group(1), proposition) if located else "unclear"
        if subject == "unclear":
            subject = _group_in(before, proposition)
        against = _group_in(right, proposition)
        if subject == "unclear":
            return {"exposure": "comparator", "comparator": "exposure"}.get(against, "unclear")
        return "unclear" if subject == against else subject
    located = re.match(rf"(?:\s+[\w-]+){{0,4}}?\s+{_IN}\s+(.+)$", after, re.I)
    if located:
        group = _group_in(re.split(r"[;:,(]", located.group(1))[0], proposition)
        if group != "unclear":
            return group
    return _group_in(before, proposition)


def _mask_outcome_words(text: str, outcome: str) -> str:
    """Hide direction words that belong to the outcome's name: in "pain reduction" was greater, "reduction" is no result."""
    words = [w for w in re.findall(r"[\w-]+", outcome)]
    own = {w.lower()[:6] for w in words if _UP_VERB.fullmatch(w) or _DOWN_VERB.fullmatch(w)
           or re.fullmatch(rf"{_MORE}|{_LESS}|{_NOUN_DOWN}|{_NOUN_UP}", w, re.I)}
    near = entity_tokens(outcome)
    tokens = re.split(r"(\W+)", text)
    for i in range(0, len(tokens), 2):
        if tokens[i].lower()[:6] in own and near & entity_tokens(" ".join(tokens[max(0, i - 6):i] + tokens[i + 1:i + 7])):
            tokens[i] = "change"
    return "".join(tokens)


# ------------------------------------------------------------------ direction from numbers

_CONTROL_RE = re.compile(r"\b(?:placebo|controls?|usual care|standard care|sham|waiting[- ]list|wait-?list|non-?users?|unexposed|"
                         r"untreated|comparison|comparator|no (?:treatment|intervention|exposure)|those not (?:receiving|taking|exposed))\b", re.I)
_TREATED_RE = re.compile(r"\b(?:intervention|active|treatment|treated|experimental|exposed|users?|recipients?|"
                         r"those (?:receiving|allocated|assigned|taking|given)|allocated to|assigned to)\b", re.I)
_VALUE = re.compile(r"(?<![\w.])([-−]?\d+(?:[.·]\d+)?)(\s*%)?")
_SKIP_AFTER = re.compile(r"^-(?:day|week|month|year|hour)s?\b|^\s*\(\s*(?:95|90|99)\s*%|^\s*(?:%\s*)?(?:participants|patients|adults|people|children|pupils|women|men|subjects|individuals|"
                         r"years?(?: old| of age)?|weeks?|months?|days?|hours?|mg|g\b|ml|sites?|centres?|centers?|clusters?|schools?)\b", re.I)
_INVERTED_OUTCOME = re.compile(r"\b(?:free (?:of|from)|without(?!\s*(?:[.,;:)]|$|(?:the |any )?(?:treatment|therapy|it|them|exposure)\b))|event-free|remained free|avoided|alive)\b", re.I)
_ORDER = re.compile(r"([\w -]{1,50}?)\s+(?:vs\.?|versus|compared (?:with|to)|relative to)\s+(?:the\s+)?([\w -]{1,50})", re.I)
_LOOSE_RATIO = re.compile(r"\b(hazard|odds|risk|rate|incidence rate|relative risk)\s+ratios?\b(?:[^0-9;]|\d+[- ](?:day|week|month|year|hour)s?\b){0,80}?"
                         r"(\d+(?:\.\d+)?)(?![\d.]|[- ]?(?:day|week|month|year|hour)s?\b)|"
                         # "The odds of readmission in the usual-care group compared with the telephone group were 0.80 (95% CI ...)"
                         r"\b(?:the\s+)?(odds|hazard|risk)\s+of\b(?:[^0-9;.]|\d+[- ](?:day|week|month|year|hour)s?\b){0,100}?\b(?:compared|relative|versus|vs)\b"
                         r"(?:[^0-9;.]|\d+[- ](?:day|week|month|year|hour)s?\b){0,60}?\b(?:were|was|is)\s+(\d+(?:\.\d+)?)(?=\s*\(\s*(?:95|90|99)\s*%)", re.I)
_LOOSE_DIFF = re.compile(r"\b(?:mean |absolute |risk )?difference\b[^0-9;-]{0,30}?([-−]?\d+(?:\.\d+)?)", re.I)
_ANY_CI = re.compile(r"\b\d{2}\s*%\s*(?:CI|confidence interval)\s*[,:]?\s*([-−]?\d+(?:\.\d+)?)\s*(?:to|–|-|,)\s*([-−]?\d+(?:\.\d+)?)", re.I)
_MINUS = re.compile(r"([\w-]+(?:\s+[\w-]+)?)\s+minus\s+([\w-]+(?:\s+[\w-]+)?)", re.I)


_NAME_STOP = frozenset({"standa", "therap", "treatm", "progra", "intens", "routin", "weekly", "daily", "monthl", "nightl",
                        "groups", "partic", "patien", "contro", "placeb", "usual", "active", "receiv", "assign", "alloca"})


def _name_stems(phrase: str) -> set[str]:
    """Six-letter stems of the longer words in a name, so "supplemented" matches "supplement"."""
    words = re.findall(r"[a-z][a-z-]{5,}", (phrase or "").lower())
    words += [p for w in words if "-" in w for p in w.split("-") if len(p) >= 6]  # "impregnated-mesh" names "antibiotic-impregnated mesh"
    return {w[:6] for w in words} - _NAME_STOP


def _arm_of(text: str, proposition: "Proposition") -> str:
    """``exposure``, ``comparator`` or ``""`` for a short piece of text naming a group."""
    exp = _entity_match(proposition.exposure, text) == "match" and not re.search(r"\bnon-?" + re.escape(text.split()[0] if text.split() else "x"), "")
    if not exp:
        # Inflected names ("the supplemented group" for "protein supplement"): a distinctive word sharing its stem.
        want = _name_stems(proposition.exposure)
        exp = bool(want & _name_stems(text)) and not (proposition.comparator and want & _name_stems(proposition.comparator))
        if not exp and proposition.comparator:  # a word only the exposure's name has
            exp = bool((want - _name_stems(proposition.comparator)) & _name_stems(text))
    comp = bool(proposition.comparator) and _entity_match(proposition.comparator, text) == "match"
    if not comp and proposition.comparator and not exp:
        # "with standard mesh" for "standard polypropylene mesh": a word only the comparator's name has
        words = lambda x: set(re.findall(r"[a-z]{4,}", (x or "").lower())) - {"with", "group", "arm", "the", "those", "patients"}
        only_comp = words(proposition.comparator) - words(proposition.exposure)
        comp = bool(only_comp & words(text)) and not (words(proposition.exposure) - words(proposition.comparator)) & words(text)
    if re.search(r"\bnon-?(?:users?|exposed|drinkers?|smokers?)\b", text, re.I):
        return "comparator"
    if _CONTROL_RE.search(text) or comp:
        return "" if exp and not comp else "comparator"
    if exp or _TREATED_RE.search(text):
        return "exposure"
    return ""


def arm_values(proposition: "Proposition", sentence: str) -> dict[str, float] | None:
    """Values reported for the exposure and comparator groups, e.g. "2.1% of the X group and 3.4% of the placebo group".

    Each number is given to the group named right after it, or failing that right before it, up to the
    next number. Numbers inside effect estimates and confidence intervals, sample sizes and durations
    are skipped. Returns None unless exactly one value is found for each group.
    """
    text = " ".join(sentence.split())
    if "%" not in text:  # "12/100 with X and 20/90 with placebo": compare the proportions, not the counts
        def _share(m: re.Match) -> str:
            a, b = float(m.group(1).replace(",", "")), float(m.group(2).replace(",", ""))
            return f"{100 * a / b:.4g}%" if 0 < b and a <= b else m.group(0)
        text = re.sub(r"\b(\d[\d,]*)\s*(?:of|out of|/)\s*(\d[\d,]*)\b", _share, text)
    blocked = [(e["char_start"], e["char_end"]) for e in sc.extract_effects(text)]
    blocked += [(m.start(), m.end()) for m in re.finditer(r"\(\s*\d{2}\s*%\s*CI[^)]*\)|\bCI\b[^;)]*|\bp\s*[<=>]\s*0?\.\d+", text, re.I)]
    if "%" in text:  # "176 of 930 patients (18.9%)": the percentage is the group's value, not the count or its denominator
        blocked += [(m.start(), m.end()) for m in re.finditer(r"\b\d[\d,]*\s*(?:of|out of|/)\s*\d[\d,]*\b", text, re.I)]
    values = []
    for m in _VALUE.finditer(text):
        if any(a <= m.start() < b for a, b in blocked) or _SKIP_AFTER.match(text[m.end():]):
            continue
        if re.match(r"^\s*(?:to|-|–)\s*\d", text[m.end():]) or re.search(r"(?:between|from|aged)\s*$", text[:m.start()]):
            continue
        if re.search(r"(?:difference|ratio|estimate|change of|CI|interval)[^0-9]{0,12}$", text[max(0, m.start() - 25):m.start()], re.I):
            continue
        values.append(m)
    found: dict[str, float] = {}
    for i, m in enumerate(values):
        right_end = values[i + 1].start() if i + 1 < len(values) else min(len(text), m.end() + 70)
        left_start = values[i - 1].end() if i else max(0, m.start() - 70)
        right = re.split(r"\b(?:and|vs\.?|versus|while|whereas|compared)\b|[;,(]", text[m.end():right_end])[0]
        left = re.split(r"\b(?:and|vs\.?|versus|while|whereas|compared)\b|[;,()]", text[left_start:m.start()])[-1]
        if not left.strip() and text[left_start:m.start()].rstrip().endswith("("):
            # "176 of 930 patients receiving X (18.9%)": the group is named just before the parenthesis
            left = re.split(r"\b(?:and|vs\.?|versus|while|whereas|compared)\b|[;,()]", text[left_start:m.start()].rstrip()[:-1])[-1]
        arm = _arm_of(right, proposition) or _arm_of(left, proposition)
        if arm:
            if arm in found:
                return None
            found[arm] = float(m.group(1).replace("−", "-").replace("·", "."))
    return found if set(found) == {"exposure", "comparator"} else None


_REFERENCE = re.compile(r"\b(?:with\s+)?(?:the\s+)?([\w -]{1,40}?)\s+(?:arm\s+|group\s+)?(?:was\s+|is\s+)?(?:used\s+)?as\s+the\s+reference\b", re.I)
_RELATIVE_AMONG = re.compile(r"\brelative to (?:the\s+)?([\w -]{1,40}?),[^.;]*?\b(?:among|in|for)\s+(?:participants|patients|people|those)?\s*"
                             r"(?:assigned(?: to)?|receiving|given|allocated(?: to)?)?\s*([\w-]+(?:\s+[\w-]+)?)", re.I)


def _ratio_inverted(proposition: "Proposition", text: str) -> bool | None:
    """True when an estimate is stated comparator-first ("placebo vs X"), False when exposure-first, None if unstated."""
    m = _RELATIVE_AMONG.search(text)
    if m:
        ref, subject = _arm_of(m.group(1)[-40:], proposition), _arm_of(m.group(2), proposition)
        if ref == "exposure" or subject == "comparator":
            return True
        if ref == "comparator" or subject == "exposure":
            return False
    if not _ORDER.search(text) and not _MINUS.search(text):
        m = _REFERENCE.search(text)
        if m:
            ref = _arm_of(m.group(1)[-40:], proposition)
            if ref in {"exposure", "comparator"}:
                return ref == "exposure"
    for pattern in (_MINUS, _ORDER):
        for m in pattern.finditer(text):
            left, right = _arm_of(m.group(1)[-40:], proposition), _arm_of(m.group(2)[:40], proposition)
            if left == "comparator" and right in {"exposure", ""} or left == "" and right == "exposure":
                return True
            if left == "exposure" or right == "comparator":
                return False
    return None


_REDUCTION_BY = re.compile(r"\b(?:reduc\w*|decreas\w*|fell|dropped|declin\w*|lost|loss|lowered)\b(?:\s+[\w-]+){0,4}?\s+(?:by|of)\s+(?:a mean of\s+)?[-−]?\d", re.I)
_RISE_BY = re.compile(r"\b(?:increas\w*|ros[ei]|gain\w*|raised|went up)\b(?:\s+[\w-]+){0,4}?\s+(?:by|of)\s+[-−]?\d", re.I)


def _values_are_reductions(text: str) -> bool:
    """Group values given as sizes of a fall ("reduced by 0.9 ... reduced by 1.8"), so a larger value is a larger decrease."""
    first = _VALUE.search(text)
    cue = _REDUCTION_BY.search(text)
    return bool(cue and first and cue.end() - 1 <= first.end() + 1 and not _RISE_BY.search(text))


_DEATH = re.compile(r"\b(?:mortality|deaths?|died|dying|fatal(?:ity|ities)?|case[- ]fatality)\b", re.I)
_SURVIVAL = re.compile(r"\b(?:surviv\w*|alive)\b", re.I)
_RATIO_FOR_DEATH = re.compile(r"\b(?:hazard|odds|risk|rate)\s+ratios?\s+(?:\(\w+\)\s+)?(?:for|of)\s+(?:[\w-]+\s+or\s+)?(?:death|dying|mortality)\b", re.I)


def _survival_against_death(outcome: str, text: str) -> bool:
    """One of the outcome and the sentence counts survivors and the other counts deaths.

    When the sentence names both, the clause that carries the first estimate decides.
    """
    if _SURVIVAL.search(text) and _DEATH.search(text):
        clauses = [c for c in re.split(r";|\.\s", text) if re.search(r"\d", c)]
        text = clauses[0] if clauses else text
        if _SURVIVAL.search(text) and _DEATH.search(text):
            return False
    if _SURVIVAL.search(text) and _DEATH.search(outcome) and not _SURVIVAL.search(outcome):
        return True
    return bool(_DEATH.search(text) and _SURVIVAL.search(outcome) and not _SURVIVAL.search(text)
                and not _DEATH.search(outcome))


_WIN_MEASURE = re.compile(r"\bwin\s+(?:ratio|odds)\b|\bnet\s+benefit\b", re.I)
_FAVOURABLE_OUTCOME = re.compile(r"\b(?:win\w*|benefit\w*|improv\w*|success\w*|recover\w*|respon\w*|remission)\b", re.I)


def _counts_wins_against_harm(outcome: str, text: str) -> bool:
    """A win ratio counts how often a patient does better, so above 1 is less of an adverse outcome."""
    return bool(_WIN_MEASURE.search(text)) and not _FAVOURABLE_OUTCOME.search(outcome)


def _counts_opposite_of_outcome(proposition: "Proposition", text: str) -> bool:
    if _INVERTED_OUTCOME.search(text) and not _INVERTED_OUTCOME.search(proposition.outcome) \
            and not (_SURVIVAL.search(proposition.outcome) and re.search(r"\balive\b", text, re.I)):
        return True
    if _survival_against_death(proposition.outcome, text) or _counts_wins_against_harm(proposition.outcome, text):
        return True
    return _counts_absence_of_outcome(proposition, text)


_STOPPING_OUTCOME = re.compile(r"\b(?:abstinen\w*|abstain\w*|cessation|quit\w*|stopp?\w*|remission)\b", re.I)
_STILL_DOING = re.compile(r"\b(?:still|continued|continuing|persistent|ongoing)\s+(?:to\s+)?[a-z]{3,}(?:ing\b|\b(?=\s+(?:at|by|after|beyond)\b))", re.I)


def _counts_absence_of_outcome(proposition: "Proposition", text: str) -> bool:
    """The sentence counts people free of the outcome ("relapse free", "seizure-free", "failure to quit").

    An outcome of stopping (abstinence, cessation, quitting) is also counted by its absence when the
    sentence counts people still doing it ("proportion still smoking", "risk ratio for continued smoking").
    """
    want = entity_tokens(proposition.outcome)
    if re.search(r"\bfree\b|\bfailure to\b", proposition.outcome, re.I):
        return False
    if _STOPPING_OUTCOME.search(proposition.outcome) and _STILL_DOING.search(text) and not _STILL_DOING.search(proposition.outcome):
        return True
    if re.search(r"\b\w+[- ]free (?:survival|interval)\b", text, re.I) and not re.search(r"\bsurviv", proposition.outcome, re.I):
        return True  # disease-free survival counts people without the event
    stems = {w[:5] for w in want}
    for m in re.finditer(r"\b([a-z]+)[- ]free\b|\bfailure to (?:\w+ly )?([a-z]+)|\bnot (?:\w+ly )?([a-z]+ing)\b|\bnon-?([a-z]+)|"
                         r"\b(?:did not|didn't|failed to|failing to|fail to|not)\s+(?:achieve|attain|reach|obtain)\s+(?:a\s+|an\s+|the\s+)?([a-z]+)", text, re.I):
        word = next(g for g in m.groups() if g)
        if entity_tokens(word) & want or word.lower()[:5] in stems:
            return True
    return False


def numeric_direction(proposition: "Proposition", sentence: str) -> dict[str, Any]:
    """Direction of the outcome under the exposure from the numbers alone, and whether it is significant.

    ``direction`` is increase, decrease, none_detected or unknown; ``basis`` says which numbers decided it.
    """
    text = " ".join(sentence.split())
    effects = [e for e in sc.extract_effects(text) if e["direction"] in {"increase", "decrease", "none"}]
    significant = None
    if effects:
        significant = not any(e["interval_includes_null"] for e in effects if e["interval_includes_null"] is not None) \
            if any(e["interval_includes_null"] is not None for e in effects) else None
    if not effects:
        loose = _LOOSE_RATIO.search(text) or _LOOSE_DIFF.search(text)
        ci = _ANY_CI.search(text)
        if loose and loose.re is _LOOSE_DIFF and _ratio_inverted(proposition, text) is None:
            loose = None  # a difference with no stated order says nothing about direction
        if loose:
            ratio = loose.re is _LOOSE_RATIO
            value = float(loose.group(loose.lastindex).replace("−", "-"))
            null = 1.0 if ratio else 0.0
            includes = (min(float(ci.group(1).replace("−", "-")), float(ci.group(2).replace("−", "-"))) <= null
                        <= max(float(ci.group(1).replace("−", "-")), float(ci.group(2).replace("−", "-")))) if ci else None
            effects = [{"direction": "none" if value == null else "increase" if value > null else "decrease",
                        "interval_includes_null": includes}]
            significant = None if includes is None else not includes
    if significant is None:
        p = re.search(r"\bp\s*(<|=|≤)\s*(0?\.\d+)", text, re.I)
        if p:
            significant = float(p.group(2)) < 0.05 if p.group(1) != "<" else float(p.group(2)) <= 0.05
    invert_outcome = bool(_INVERTED_OUTCOME.search(text)) and not _INVERTED_OUTCOME.search(proposition.outcome)
    if _survival_against_death(proposition.outcome, text) or _counts_wins_against_harm(proposition.outcome, text):
        invert_outcome = True
    if _counts_absence_of_outcome(proposition, text):
        invert_outcome = True
    sign = 0
    basis = ""
    arms = arm_values(proposition, text)
    if arms and arms["exposure"] != arms["comparator"]:
        sign, basis = (1 if arms["exposure"] > arms["comparator"] else -1), "group_values"
        if _values_are_reductions(text):
            sign, basis = -sign, "group_values_as_reductions"
        elif arms["exposure"] < 0 and arms["comparator"] < 0 and re.search(r"\b(?:loss|lost)\b", proposition.outcome, re.I) \
                and re.search(r"\bchange\b", text, re.I) and not re.search(r"\b(?:loss|lost|losing)\b", text, re.I):
            sign, basis = -sign, "group_changes_against_a_loss_outcome"  # "-6.8 kg" is a 6.8 kg loss
    elif effects:
        # A difference with no stated order ("difference 0.6") does not say which group is subtracted.
        if all(e.get("scale") == "difference" or e.get("measure", "").endswith("difference") for e in effects if "scale" in e) \
                and any("scale" in e for e in effects) and _ratio_inverted(proposition, text) is None:
            effects = [e for e in effects if e.get("scale") != "difference"]
        if not effects:
            return {"direction": "unknown", "significant": significant, "basis": ""}
        dirs = {e["direction"] for e in effects}
        if dirs == {"none"}:
            return {"direction": "none_detected", "significant": False, "basis": "estimate_at_no_effect"}
        dirs.discard("none")
        if len(dirs) == 1:
            inverted = _ratio_inverted(proposition, text)
            sign = (1 if dirs.pop() == "increase" else -1) * (-1 if inverted else 1)
            basis = "estimate_comparator_first" if inverted else "estimate"
    if not sign:
        return {"direction": "unknown", "significant": significant, "basis": ""}
    if basis.startswith("estimate") and not invert_outcome and _RATIO_FOR_DEATH.search(text) \
            and _SURVIVAL.search(proposition.outcome) and not _DEATH.search(proposition.outcome):
        invert_outcome = True  # "hazard ratio for progression or death 0.61" is longer progression-free survival
    if invert_outcome:
        sign, basis = -sign, basis + "+inverse_outcome_wording"
    if significant is False:
        return {"direction": "none_detected", "significant": False, "basis": basis, "point_direction": "increase" if sign > 0 else "decrease"}
    return {"direction": "increase" if sign > 0 else "decrease", "significant": significant, "basis": basis}


def effect_direction(proposition: "Proposition", sentence: str) -> str:
    """Direction of the outcome under the exposure: ``increase``, ``decrease`` or ``unknown``.

    "Pain was lower in the placebo group than with drug X" is an increase under drug X. When a
    comparison is reported and the two groups cannot be told apart, the direction stays unknown.
    """
    text = " ".join(sentence.split())
    outcome = entity_tokens(proposition.outcome)
    # Read the part of the sentence about this outcome.
    parts = [p for p in re.split(r";\s|,?\s+(?:but|while|whereas|although)\s+", text) if p.strip()]
    scores = [len(outcome & entity_tokens(p)) for p in parts]
    if len(parts) > 1 and scores.count(max(scores)) == 1 and max(scores):
        text = parts[scores.index(max(scores))]
    text = _mask_outcome_words(text, proposition.outcome)

    def sign(word: str) -> int:
        if _BETTER.match(word):
            return -1 if _LESS_IS_BETTER.search(proposition.outcome) else 1
        if _WORSE.match(word):
            return 1 if _LESS_IS_BETTER.search(proposition.outcome) else -1
        return 1 if re.fullmatch(_MORE, word, re.I) or _UP_VERB.fullmatch(word) else -1

    comparing = bool(re.search(rf"\b{_THAN}\b", text, re.I))
    if proposition.comparator and _EVERY_GROUP.search(text) and not comparing:
        return "unknown"  # a change in every group does not say which group changed more
    later = _CHANGE_THEN_SIZE.search(text)
    changed = _COMPARED_CHANGE.search(text)
    comparative = _COMPARATIVE.search(text)
    if later:
        value = (-1 if re.fullmatch(_LESS, later.group(2), re.I) else 1) * (-1 if re.fullmatch(_NOUN_DOWN, later.group(1), re.I) else 1)
    elif changed:
        size = -1 if re.fullmatch(_LESS, changed.group(1), re.I) else 1
        value = size * (-1 if re.fullmatch(_NOUN_DOWN, changed.group(2), re.I) else 1)
    elif comparative and (comparing or not (_UP_VERB.search(text) or _DOWN_VERB.search(text))):
        value = sign(comparative.group(1))
    else:
        up, down = _UP_VERB.findall(text), _DOWN_VERB.findall(text)
        signs = {sign(w) for w in up + down}
        if len(signs) != 1:
            return "unknown"
        value = signs.pop()
    group = _higher_group(proposition, text) if comparative else "not_a_comparison"
    if group == "comparator":
        value = -value
    elif group == "unclear" and proposition.comparator:
        return "unknown"
    return "increase" if value > 0 else "decrease"


def _population_match(wanted: str, packet: Mapping[str, Any]) -> str:
    if not wanted:
        return "not_specified"
    stated = (packet["fields"].get("population") or {}).get("value")
    if not stated:
        return "unknown"
    if isinstance(stated, str):
        return _entity_match(wanted, stated)
    want = extract_population(wanted)
    if not want["terms"] and not want["conditions"]:
        quotes = [x["quote"] for x in packet["fields"]["population"]["locators"]]
        return _entity_match(wanted, *quotes) if quotes else "unknown"
    result = "match"
    for axis, terms in want["terms"].items():
        have = set(stated["terms"].get(axis, []))
        if not have:
            result = "unknown"
        elif not set(terms) & have:
            return "different"
        elif not set(terms) <= have:
            result = "partial"
    have_conditions = {w for c in stated["conditions"] for w in c}
    for condition in want["conditions"]:
        if not have_conditions:
            result = "unknown"
        elif not set(condition) & have_conditions:
            return "different"
    return result


def _time_match(wanted: str, packet: Mapping[str, Any]) -> str:
    if not wanted:
        return "not_specified"
    stated = (packet["fields"].get("time_window") or {}).get("value")
    if not stated:
        return "unknown"
    want = extract_time_windows(wanted)["durations"]
    have = extract_time_windows(stated if isinstance(stated, str) else " ; ".join(stated))["durations"]
    if not want or not have:
        return "match" if _norm(wanted).casefold() == _norm(stated if isinstance(stated, str) else stated[0]).casefold() else "unknown"
    days = {"days": 1.0, "months": 30.4375, "years": 365.25}
    to_days = lambda d: d["value"] * days[d["dimension"]]
    # Two windows match within 10%, so 12 months equals 1 year.
    return "match" if any(abs(to_days(a) - to_days(b)) <= 0.1 * to_days(a) for a in want for b in have) else "different"


def assess_evidence(proposition: Proposition, record: Mapping[str, Any], quote: str, *,
                    sections: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Label one quote from one paper against the proposition, with every reason listed."""
    packet = sc.build_context_packet(record, quote, sections=sections)
    reading = sc.interpret_claim(packet)
    sentence = packet["claim_sentence"]
    fields = packet["fields"]
    structured = record.get("pico") if isinstance(record.get("pico"), Mapping) else {}
    scope = {
        "exposure": _entity_match(proposition.exposure, sentence, str(structured.get("intervention") or "")),
        "outcome": _entity_match(proposition.outcome, sentence, str(structured.get("outcome") or "")),
        "comparator": (_entity_match(proposition.comparator, str(fields["comparator"]["value"]))
                       if proposition.comparator and "comparator" in fields else
                       "unknown" if proposition.comparator else "not_specified"),
        "population": _population_match(proposition.population, packet),
        "timeframe": _time_match(proposition.timeframe, packet),
    }
    reasons: list[str] = []
    # The sentence's own direction word is not enough: what matters is which group it describes.
    direction = reading["direction"]
    numbers = numeric_direction(proposition, sentence)
    if direction != "none_detected" and not reading["abstained"]:
        worded = effect_direction(proposition, sentence)
        # Values given for each named group are read directly and win over wording; an estimate whose
        # direction disagrees with the wording leaves the direction unknown.
        if numbers["basis"].startswith("group_values") and numbers["direction"] in _DIRECTIONS:
            direction = numbers["direction"]
        elif worded in _DIRECTIONS and numbers["direction"] in _DIRECTIONS and worded != numbers["direction"]:
            direction = "unknown"
        else:
            direction = worded if worded in _DIRECTIONS else numbers["direction"] if numbers["direction"] in _DIRECTIONS else worded
    if direction in _DIRECTIONS and numbers["direction"] not in _DIRECTIONS and _counts_opposite_of_outcome(proposition, sentence):
        # "Freedom from admission was lower with X": the words describe the opposite of the outcome.
        direction = "decrease" if direction == "increase" else "increase"
    identity = resolve_identities([record])["clusters"][0]
    retracted = identity["retracted"] or identity["kind"] in {"retraction", "expression_of_concern"}
    kind = reading["classification"]

    roles = _roles(proposition, sentence, symmetric=kind == sc.OBSERVATIONAL_ASSOCIATION)
    if roles == "other_subject" and numbers["basis"].startswith("group_values"):
        roles = "ok"  # values are attributed to the exposure and comparator groups directly

    def decide() -> str:
        if retracted:
            reasons.append("retracted_or_under_concern")
            return INSUFFICIENT
        if packet["claim_locator"] is None:
            reasons.append("quote_not_found_in_paper")
            return INSUFFICIENT
        # Scope comes before abstention: a paper on another outcome is off topic whatever its design.
        for name in ("exposure", "outcome"):
            if scope[name] == "different":
                reasons.append(f"different_{name}")
        if reasons:
            return NEUTRAL
        if reading["abstained"]:
            reasons.append("context_reading_abstained")
            return INSUFFICIENT
        unread = [f"{name}_not_identified" for name in ("exposure", "outcome") if scope[name] == "unknown"]
        if unread:
            reasons.extend(unread)
            return INSUFFICIENT
        if roles == "reversed":
            reasons.append("reverse_direction_of_effect")
            return NEUTRAL
        if roles != "ok":
            reasons.append(roles)
            return INSUFFICIENT
        if kind == sc.NULL_FINDING:
            reasons.append("null_finding_is_not_contradiction")
            return NEUTRAL
        limits = [f"{name}_{state}" for name, state in scope.items()
                  if state in {"different", "partial"} or (state == "unknown" and name not in {"exposure", "outcome"})]
        if kind == sc.EQUIVALENCE_FINDING:
            if limits:
                reasons.extend(["equivalence_in_different_or_unclear_scope", *limits])
                return NEUTRAL
            reasons.append("equivalence_with_stated_margin")
            return CONTRADICTION
        if kind == sc.MECHANISTIC_HYPOTHESIS:
            reasons.append("hypothesis_not_a_finding")
            return NEUTRAL
        if kind == sc.PREDICTIVE_RELATIONSHIP:
            reasons.append("prediction_only")
            return NEUTRAL
        if direction not in _DIRECTIONS:
            reasons.append("direction_" + direction)
            return INSUFFICIENT
        if proposition.claim_type == "causal" and not reading["supports_causal_inference"]:
            limits.append("design_does_not_support_causal_proposition")
        for flag in ("subgroup_result", "exploratory_result", "non_human_population", "hedged",
                     "estimate_outside_interval", "interval_bounds_reversed", "p_value_conflicts_with_interval"):
            if flag in reading["flags"] and not (flag == "non_human_population" and
                                                 re.search(r"\b(?:mice|rats?|animals?|in vitro)\b", proposition.population, re.I)):
                limits.append(flag)
        if direction != proposition.direction:
            if limits:
                # Opposite direction somewhere else, or from weaker evidence, does not contradict this proposition.
                reasons.extend(["opposite_direction_in_different_scope_or_weaker_evidence", *limits])
                return NEUTRAL
            reasons.append("opposite_direction_in_matching_scope")
            return CONTRADICTION
        if limits:
            reasons.extend(["same_direction", *limits])
            return PARTIAL_SUPPORT
        reasons.append("same_direction_in_matching_scope")
        return DIRECT_SUPPORT

    label = decide()
    effects = [e for e in packet["effects"] if e["in_claim_passage"]]
    locator = packet["claim_locator"]
    design = reading["study_design"]
    source_text = _source_text(record, locator, sections)
    return {
        "schema_version": SCHEMA_VERSION,
        "evidence_id": _digest("ev", proposition.proposition_id, packet["paper_id"],
                               json.dumps(locator or {"quote": quote}, sort_keys=True, ensure_ascii=False)),
        "proposition_id": proposition.proposition_id, "paper_id": packet["paper_id"],
        "identifiers": _identifiers(record), "title": _norm(record.get("title")),
        "label": label, "reasons": reasons, "scope": scope, "evidence_direction": direction,
        "numeric_reading": numbers,
        "exact_quote": locator["quote"] if locator else None, "requested_quote": quote, "locator": locator,
        "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest() if source_text else None,
        "study": {
            "design": design, "population": (fields.get("population") or {}).get("value"),
            "sample_size": (fields.get("sample_size") or {}).get("value"),
            "exposure": (fields.get("intervention") or {}).get("value"),
            "comparator": (fields.get("comparator") or {}).get("value"),
            "outcome": (fields.get("outcome") or {}).get("value"),
            "timeframe": (fields.get("time_window") or {}).get("value"),
            "limitations": (fields.get("limitations") or {}).get("value") or [],
        },
        "effects": effects,
        "risk_of_bias": {"status": "not_assessed",
                         "suggested_tool": recommend_risk_of_bias_framework(_tool_design(design),
                                                                            question_type="intervention_effect")},
        "reading": {k: reading[k] for k in ("classification", "abstained", "abstention_reasons", "confidence", "flags",
                                            "null_interpretation", "missing_context", "verification_requirements",
                                            "evidence_against")},
        "access_status": record.get("access_status") or "unknown_access",
        "license_status": record.get("license_status") or "licence_unknown",
        "provenance": dict(record.get("provenance") or {}),
        "review_status": "automated_not_expert_validated",
    }


def _tool_design(design: str | None) -> str:
    return {"randomized_controlled_trial": "randomized trial", "cohort": "cohort", "case_control": "case-control",
            "systematic_review": "systematic review", "meta_analysis_of_rcts": "systematic review"}.get(design or "", design or "unknown")


def _identifiers(record: Mapping[str, Any]) -> dict[str, str]:
    ids = {str(k): str(v) for k, v in (record.get("identifiers") or {}).items() if v} \
        if isinstance(record.get("identifiers"), Mapping) else {}
    for key in ("doi", "pmid", "pmcid", "arxiv_id", "openalex_id"):
        if record.get(key):
            ids.setdefault(key, str(record[key]))
    return ids


def _source_text(record: Mapping[str, Any], locator: Mapping[str, Any] | None, sections: Mapping[str, str] | None) -> str:
    if not locator:
        return ""
    name = locator["field"]
    if name.startswith("sections."):
        return str((sections or {}).get(name[9:]) or "")
    match = re.fullmatch(r"evidence_chunks\[(\d+)\]", name)
    if match:
        chunk = (record.get("evidence_chunks") or [])[int(match.group(1))]
        return str(chunk.get("text") or chunk.get("passage") or chunk.get("quote") or "")
    return str(record.get(name) or "")


# ------------------------------------------------------------------ study identity and overlap

def _flat(record: Mapping[str, Any]) -> dict[str, Any]:
    """Record with nested identifiers lifted, as the identity resolver expects."""
    ids = record.get("identifiers") if isinstance(record.get("identifiers"), Mapping) else {}
    return {**{k: v for k, v in ids.items() if v}, **{k: v for k, v in record.items() if v not in (None, "")}}


def _study_text(record: Mapping[str, Any]) -> str:
    return " ".join(str(record.get(k) or "") for k in ("title", "abstract", "summary", "full_text"))


def _included_studies(record: Mapping[str, Any]) -> set[str]:
    extension = record.get("extension") if isinstance(record.get("extension"), Mapping) else {}
    rows = record.get("included_studies") or extension.get("included_studies") or []
    out = set()
    for row in rows if isinstance(rows, list) else []:
        item = row if isinstance(row, Mapping) else {"doi": row}
        out.add(sc.paper_identity({"doi": item.get("doi"), "pmid": item.get("pmid")}))
    return {x for x in out if not x.startswith("sha256:")}


def _is_review(record: Mapping[str, Any]) -> bool:
    if sc.canonical_design(record.get("study_design")) in {"systematic_review", "meta_analysis_of_rcts"}:
        return True
    return bool(re.search(r"systematic review|meta-?analys[ie]s", str(record.get("title") or "") + " "
                          + str(record.get("publication_type") or ""), re.I))


def group_studies(records: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Group papers that share participants, so one study is never counted twice.

    Merged: the same DOI/PMID, a preprint and its article, a shared trial registration,
    or a shared explicit cohort id. Flagged but not merged: a shared named cohort, and a
    review whose list of included studies is unknown. Reviews are never counted as
    additional primary studies.
    """
    rows = [dict(r) for r in records]
    flat = [_flat(r) for r in rows]
    papers = [sc.paper_identity(r) for r in rows]
    parent = list(range(len(rows)))

    def find(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    links: list[dict[str, Any]] = []

    def join(i: int, j: int, basis: str, detail: str) -> None:
        links.append({"papers": sorted({papers[i], papers[j]}), "records": [i, j], "basis": basis, "detail": detail,
                      "status": "same_participants"})
        a, b = find(i), find(j)
        parent[max(a, b)] = min(a, b)

    resolved = resolve_identities(flat)
    cluster = resolved["record_cluster"]
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if cluster[i] == cluster[j]:
                join(i, j, "duplicate_record", "Same persistent identifier.")
    for relation in resolved["relations"]:
        if relation["relation"] in {"preprint_of", "version_of"}:
            i, j = cluster.index(relation["from"]), cluster.index(relation["to"])
            join(i, j, "preprint_or_version", relation["evidence"])
    for i, row in enumerate(rows):
        for other in ([row.get("preprint_of")] if row.get("preprint_of") else []):
            target = sc.paper_identity({"doi": other})
            for j, paper in enumerate(papers):
                if i != j and paper == target:
                    join(i, j, "preprint_or_version", "The record names this article.")
    reviews = [i for i, r in enumerate(rows) if _is_review(r)]
    trials = [set() if i in reviews else {m.upper().replace(" ", "") for m in _TRIAL_ID.findall(_study_text(r))}
              | ({str(flat[i].get("nct_id")).upper()} if flat[i].get("nct_id") else set()) for i, r in enumerate(rows)]
    uncertain: list[dict[str, Any]] = []
    for i in range(len(rows)):
        for j in range(i + 1, len(rows)):
            if i in reviews or j in reviews or find(i) == find(j):
                continue
            shared = trials[i] & trials[j]
            cohort_i, cohort_j = (_norm(r.get("cohort_id")).casefold() for r in (rows[i], rows[j]))
            if shared:
                # A pooled paper naming several trials overlaps only in part; flag rather than merge.
                if len(trials[i]) == 1 and len(trials[j]) == 1:
                    join(i, j, "trial_registration", ", ".join(sorted(shared)))
                else:
                    uncertain.append({"papers": sorted([papers[i], papers[j]]), "basis": "shared_trial_registration",
                                      "detail": ", ".join(sorted(shared)), "status": "overlap_uncertain"})
            elif cohort_i and cohort_i != "unknown" and cohort_i == cohort_j:
                join(i, j, "cohort_id", cohort_i)
            else:
                names = [{" ".join(n.split()).casefold() for n in _NAMED_COHORT.findall(_study_text(r))} for r in (rows[i], rows[j])]
                if names[0] & names[1]:
                    uncertain.append({"papers": sorted([papers[i], papers[j]]), "basis": "shared_cohort_name",
                                      "detail": ", ".join(sorted(names[0] & names[1])), "status": "overlap_uncertain"})
    for i in reviews:
        included = _included_studies(rows[i])
        primary = [papers[j] for j in range(len(rows)) if j not in reviews]
        overlap = sorted(included & set(primary))
        if overlap:
            uncertain.append({"papers": [papers[i], *overlap], "basis": "review_includes_primary_study",
                              "detail": f"{len(overlap)} study(ies) already present.", "status": "double_count_prevented"})
        elif primary and not included:
            uncertain.append({"papers": [papers[i]], "basis": "review_inclusion_list_unknown",
                              "detail": "Primary studies here may already be in this review.", "status": "overlap_uncertain"})
    groups: dict[int, list[int]] = {}
    for i in range(len(rows)):
        groups.setdefault(find(i), []).append(i)
    studies, study_of = [], [""] * len(rows)
    for members in groups.values():
        study_id = _digest("study", *sorted({papers[i] for i in members}))
        for i in members:
            study_of[i] = study_id
        studies.append({"study_id": study_id, "papers": sorted({papers[i] for i in members}), "record_indexes": members,
                        "kind": "review" if all(i in reviews for i in members) else "primary"})
    return {"studies": studies, "record_study": study_of, "links": links, "uncertain_overlaps": uncertain,
            "record_count": len(rows), "primary_study_count": sum(s["kind"] == "primary" for s in studies),
            "note": "Studies with no recorded overlap are not proven independent."}


# ------------------------------------------------------------------ cross-study comparison

def compare_evidence(a: Mapping[str, Any], b: Mapping[str, Any], *, same_study: bool = False) -> dict[str, Any]:
    """Say how two findings relate. Different results are not called contradictory unless scope matches."""
    def result(kind: str, reason: str, **extra: Any) -> dict[str, Any]:
        return {"papers": [a["paper_id"], b["paper_id"]], "evidence_ids": [a["evidence_id"], b["evidence_id"]],
                "relation": kind, "reason": reason, "differences": differences, "effect_comparison": effect, **extra}

    differences: list[dict[str, Any]] = []
    effect = _compare_effects(a, b)
    if same_study:
        return result(SAME_STUDY, "Both papers report the same participants, so they are not independent evidence.")
    if INSUFFICIENT in (a["label"], b["label"]):
        return result(INSUFFICIENT_INFORMATION, "At least one finding could not be read.")
    for name in ("exposure", "outcome"):
        if "different" in (a["scope"][name], b["scope"][name]):
            differences.append({"dimension": name, "a": a["study"][name], "b": b["study"][name]})
    if any(d["dimension"] == "outcome" for d in differences):
        return result(INCOMPATIBLE_OUTCOME, "The papers measure different outcomes.")
    if differences:
        return result(DIFFERENT_SCOPE, "The papers study different exposures.")
    for name in ("population", "comparator", "timeframe"):
        left, right = a["study"][name], b["study"][name]
        if left and right and not _same_context(name, left, right):
            differences.append({"dimension": name, "a": left, "b": right})
    if a["study"]["design"] != b["study"]["design"] and a["study"]["design"] and b["study"]["design"]:
        differences.append({"dimension": "design", "a": a["study"]["design"], "b": b["study"]["design"]})
    da, db = a["evidence_direction"], b["evidence_direction"]
    scope_differs = [d["dimension"] for d in differences if d["dimension"] != "design"]
    if da == db == "none_detected":
        return result(CONSISTENT, "Neither paper detected a difference. This is not proof of no effect.")
    if "none_detected" in (da, db):
        null, other = (a, b) if da == "none_detected" else (b, a)
        if scope_differs:
            return result(DIFFERENT_SCOPE, "One paper found no difference, in a different " + ", ".join(scope_differs) + ".")
        if null["reading"]["null_interpretation"] == "inconclusive":
            return result(NULL_RESULT, "The null result is too imprecise or underpowered to count against the other finding.")
        if null["study"]["design"] == other["study"]["design"] and null["study"]["design"]:
            return result(NON_REPLICATION, "A study of the same design and scope did not detect the reported effect.")
        return result(NULL_RESULT, "One paper reports an effect and the other detected none.")
    if da not in _DIRECTIONS or db not in _DIRECTIONS:
        return result(INSUFFICIENT_INFORMATION, "At least one direction could not be read.")
    if da == db:
        if effect["comparable"] and effect.get("intervals_overlap") is False:
            return result(HETEROGENEITY, "Same direction, but the intervals do not overlap.")
        return result(CONSISTENT, "Both findings point the same way.")
    if scope_differs:
        return result(HETEROGENEITY, "Opposite directions, but the studies differ in " + ", ".join(scope_differs) + ".")
    unknown = [n for n in ("population", "comparator") if not a["study"][n] or not b["study"][n]]
    if unknown:
        return result(INSUFFICIENT_INFORMATION, "Opposite directions, but " + " and ".join(unknown)
                      + " is not stated in both papers, so a contradiction is not established.")
    causal = {a["reading"]["classification"], b["reading"]["classification"]}
    if causal <= {sc.CAUSAL_EVIDENCE} or len(causal) == 1:
        return result(GENUINE_CONTRADICTION, "Opposite directions with the same recorded scope and kind of evidence. "
                                             "Full-text review is still needed.")
    return result(HETEROGENEITY, "Opposite directions from different kinds of evidence.")


def _same_context(name: str, left: Any, right: Any) -> bool:
    if name == "population" and isinstance(left, Mapping) and isinstance(right, Mapping):
        for axis in set(left["terms"]) & set(right["terms"]):
            if not set(left["terms"][axis]) & set(right["terms"][axis]):
                return False
        lc, rc = ({w for c in side["conditions"] for w in c} for side in (left, right))
        return not (lc and rc) or bool(lc & rc)
    text = [" ".join(v) if isinstance(v, list) else str(v) for v in (left, right)]
    if name == "timeframe":
        return _time_match(text[0], {"fields": {"time_window": {"value": text[1]}}}) in {"match", "unknown"}
    return _entity_match(text[0], text[1]) in {"match", "partial", "unknown"}


def _compare_effects(a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    for left in a["effects"]:
        for right in b["effects"]:
            if sc.effects_comparable(left, right)["comparable"]:
                ci_l, ci_r = left["confidence_interval"], right["confidence_interval"]
                overlap = (ci_l["low"] <= ci_r["high"] and ci_r["low"] <= ci_l["high"]) if ci_l and ci_r else None
                return {"comparable": True, "measure": left["measure"], "a": left["quote"], "b": right["quote"],
                        "intervals_overlap": overlap, "note": "Overlap is descriptive; it is not a test of difference."}
    return {"comparable": False, "reason": "No effect reported on the same measure and unit in both papers."}


# ------------------------------------------------------------------ synthesis and graph

_STRENGTH = {DIRECT_SUPPORT: 3, CONTRADICTION: 3, PARTIAL_SUPPORT: 2, NEUTRAL: 1, INSUFFICIENT: 0}


def synthesise_proposition(proposition: Proposition, items: Iterable[tuple[Mapping[str, Any], str]]) -> dict[str, Any]:
    """Assess every (record, quote) pair, group overlapping studies, compare them and state what follows."""
    pairs = [(dict(record), quote) for record, quote in items]
    evidence = [assess_evidence(proposition, record, quote) for record, quote in pairs]
    grouping = group_studies([record for record, _ in pairs])
    kinds = {s["study_id"]: s["kind"] for s in grouping["studies"]}
    for row, study in zip(evidence, grouping["record_study"]):
        row["study_id"], row["study_kind"] = study, kinds[study]
    unique = list({row["evidence_id"]: row for row in evidence}.values())

    verdicts: dict[str, dict[str, Any]] = {}
    for study in grouping["studies"]:
        rows = [r for r in unique if r["study_id"] == study["study_id"]]
        labels = {r["label"] for r in rows}
        if CONTRADICTION in labels and labels & {DIRECT_SUPPORT, PARTIAL_SUPPORT}:
            label = "mixed_within_study"
        else:
            label = max(labels, key=_STRENGTH.get) if labels else INSUFFICIENT
        verdicts[study["study_id"]] = {"study_id": study["study_id"], "kind": study["kind"], "papers": study["papers"],
                                       "label": label, "evidence_ids": [r["evidence_id"] for r in rows]}
    primary = [v for v in verdicts.values() if v["kind"] == "primary"]
    count = {k: sum(v["label"] == k for v in primary) for k in (*LABELS, "mixed_within_study")}
    comparisons = [compare_evidence(a, b, same_study=a["study_id"] == b["study_id"])
                   for i, a in enumerate(unique) for b in unique[i + 1:]
                   if a["study_kind"] == b["study_kind"] == "primary" and a["paper_id"] != b["paper_id"]]
    conflicts = [c for c in comparisons if c["relation"] == GENUINE_CONTRADICTION]
    uncertain = [u for u in grouping["uncertain_overlaps"] if u["status"] == "overlap_uncertain"]

    support, against = count[DIRECT_SUPPORT], count[CONTRADICTION]
    abstain: list[str] = []
    if not primary:
        abstain.append("No primary study was supplied.")
    elif not support and not against and not count[PARTIAL_SUPPORT] and not count["mixed_within_study"]:
        abstain.append("No primary study takes a position on this proposition.")
    if abstain:
        conclusion = "insufficient_evidence"
    elif against and (support or count[PARTIAL_SUPPORT]) or count["mixed_within_study"]:
        conclusion = "conflicting_evidence"
    elif against:
        conclusion = "evidence_against"
    elif support:
        conclusion = "evidence_for"
    else:
        conclusion = "limited_evidence_for"
    # High is never given: risk of bias and publication bias are not assessed here.
    if abstain:
        level, why = "none", "The system abstained."
    elif conclusion in {"evidence_for", "evidence_against"} and max(support, against) >= 2 and not uncertain:
        level, why = "moderate", ("At least two studies agree with no recorded overlap. It is not higher because risk "
                                  "of bias was not assessed.")
    else:
        level, why = "low", ("Evidence conflicts." if conclusion == "conflicting_evidence" else
                             "Participant overlap is uncertain." if uncertain and max(support, against) >= 2 else
                             "Only limited or single-study evidence was found.")

    ids = lambda rows: [r["evidence_id"] for r in rows]
    by_label = {k: [r for r in unique if r["label"] == k] for k in LABELS}
    statements = []

    def say(section: str, text: str, evidence_ids: list[str]) -> None:
        if evidence_ids:
            statements.append({"section": section, "text": text, "evidence_ids": sorted(set(evidence_ids))})

    phrases = {DIRECT_SUPPORT: "directly support", PARTIAL_SUPPORT: "partly support", CONTRADICTION: "contradict",
               NEUTRAL: "do not settle", INSUFFICIENT: "could not be assessed against"}
    for label in LABELS:
        rows = by_label[label]
        n = count[label]
        if rows:
            papers = len({r["paper_id"] for r in rows})
            say(label, f"{papers} paper(s) {phrases[label]} the proposition ({n} primary study or studies after grouping "
                       "shared participants).", ids(rows))
    for relation in (GENUINE_CONTRADICTION, HETEROGENEITY, NON_REPLICATION, NULL_RESULT, DIFFERENT_SCOPE, INCOMPATIBLE_OUTCOME):
        for row in (c for c in comparisons if c["relation"] == relation):
            say("comparison", f"{row['papers'][0]} and {row['papers'][1]}: {relation.replace('_', ' ')}. {row['reason']}",
                row["evidence_ids"])
    for row in unique:
        for limitation in row["study"]["limitations"]:
            say("limitation", f"{row['paper_id']} states: \u201c{_norm(limitation)}\u201d", [row["evidence_id"]])

    missing: dict[str, list[str]] = {}
    for row in unique:
        for name in row["reading"]["missing_context"]:
            missing.setdefault(name, []).append(row["evidence_id"])
    alternatives = []
    weak = [r for r in unique if r["label"] in {DIRECT_SUPPORT, PARTIAL_SUPPORT}
            and (r["study"]["design"] or "") not in sc.CAUSAL_DESIGNS]
    if weak:
        alternatives.append({"text": "Confounding, reverse causation or selection could explain the non-randomised findings.",
                             "evidence_ids": ids(weak)})
    small = [r for r in unique if any(f in r["reading"]["flags"] for f in ("subgroup_result", "exploratory_result"))]
    if small:
        alternatives.append({"text": "Chance findings are more likely in subgroup or exploratory analyses.", "evidence_ids": ids(small)})
    plan = list(dict.fromkeys(step for r in unique for step in r["reading"]["verification_requirements"]))
    if uncertain:
        plan.append("Check whether the flagged papers share participants.")
    if conflicts:
        plan.append("Read the full text of the papers marked as contradicting each other.")
    if unique:
        plan.append("Have two reviewers assess risk of bias with the suggested tool for each design.")
    if not any(r["study_kind"] == "primary" and r["study"]["design"] in sc.CAUSAL_DESIGNS for r in unique) \
            and proposition.claim_type == "causal":
        plan.append("Search for randomised or quasi-experimental studies of this proposition.")
    return {
        "schema_version": SCHEMA_VERSION, "proposition": proposition.to_dict(),
        "conclusion": conclusion, "abstained": bool(abstain), "abstention_reasons": abstain,
        "confidence": {"level": level, "rationale": why, "calibrated": False},
        "primary_study_counts": count, "paper_count": len({r["paper_id"] for r in unique}),
        "primary_study_count": len(primary), "review_count": sum(v["kind"] == "review" for v in verdicts.values()),
        "evidence": unique, "studies": list(verdicts.values()), "comparisons": comparisons,
        "overlap": {k: grouping[k] for k in ("links", "uncertain_overlaps", "note")},
        "statements": statements,
        "missing_evidence": [{"field": k, "evidence_ids": v} for k, v in sorted(missing.items())],
        "alternative_explanations": alternatives, "verification_plan": plan,
        "review_status": "automated_not_expert_validated",
        "limitations": ["Rule-based triage of supplied quotes; not a meta-analysis and not expert adjudication.",
                        "Risk of bias and publication bias were not assessed.",
                        "Direction can be misread. On trial findings labelled by doctors, about 1 in 9 effects it read pointed "
                        "the wrong way, so check each quote.",
                        "Only the supplied papers were considered.",
                        "Studies with no recorded overlap are not proven independent."],
    }


def verify_synthesis_links(synthesis: Mapping[str, Any]) -> dict[str, Any]:
    """Every statement must point to evidence that exists and has an exact quote, or be about unreadable evidence."""
    known = {r["evidence_id"]: r for r in synthesis["evidence"]}
    broken = [s["text"] for s in synthesis["statements"]
              if not s["evidence_ids"] or any(i not in known for i in s["evidence_ids"])
              or (s["section"] not in {INSUFFICIENT, "comparison"} and any(not known[i]["exact_quote"] for i in s["evidence_ids"]))]
    return {"valid": not broken, "broken": broken, "checked": len(synthesis["statements"])}


def evidence_graph(synthesis: Mapping[str, Any]) -> dict[str, Any]:
    """Project the synthesis onto the existing causal-graph schema without losing the evidence.

    Only findings with a causal design become ``empirical_effect`` edges. Everything else is a
    non-causal edge. An edge records what one paper reports; it does not establish causation.
    """
    prop = synthesis["proposition"]
    nodes = {}
    for label in (prop["exposure"], prop["outcome"]):
        key = label.casefold()
        nodes[key] = {"id": _digest("entity", key), "label": label, "normalized_key": key}
    relation = {sc.OBSERVATIONAL_ASSOCIATION: "association_correlation", sc.TEMPORAL_ASSOCIATION: "association_correlation",
                sc.PREDICTIVE_RELATIONSHIP: "association_correlation", sc.NULL_FINDING: "null_no_effect",
                sc.EQUIVALENCE_FINDING: "null_no_effect", sc.MECHANISTIC_HYPOTHESIS: "hypothesis_speculation"}
    edges, omitted = [], []
    for row in synthesis["evidence"]:
        off_topic = "different" in (row["scope"]["exposure"], row["scope"]["outcome"])
        if not row["exact_quote"] or not row["source_sha256"] or off_topic:
            omitted.append({"evidence_id": row["evidence_id"], "reason": "off_topic" if off_topic else "no_exact_source"})
            continue
        kind = row["reading"]["classification"]
        usable = row["label"] in {DIRECT_SUPPORT, PARTIAL_SUPPORT, CONTRADICTION, NEUTRAL}
        relationship = ("empirical_effect" if kind == sc.CAUSAL_EVIDENCE and usable else
                        relation.get(kind, "insufficient_or_ambiguous") if usable else "insufficient_or_ambiguous")
        edges.append({
            "id": _digest("edge", row["evidence_id"]), "source": nodes[prop["exposure"].casefold()]["id"],
            "target": nodes[prop["outcome"].casefold()]["id"], "relationship_type": relationship,
            "edge_class": "causal" if relationship == "empirical_effect" else "non_causal",
            "claim_id": prop["proposition_id"], "paper_id": row["paper_id"], "study_id": row["study_id"],
            "evidence_id": row["evidence_id"], "exact_quote": row["exact_quote"], "locator": row["locator"],
            "page": (row["locator"] or {}).get("page"), "section": (row["locator"] or {}).get("section"),
            "source_sha256": row["source_sha256"], "evidence_label": row["label"], "label_reasons": row["reasons"],
            "effect_direction": row["evidence_direction"], "study_design": row["study"]["design"] or "unknown",
            "study_context": row["study"], "confidence_rationale": row["reading"]["confidence"],
            "provenance": row["provenance"], "identifiers": row["identifiers"], "evidence_tier": "unassessed",
            "review_status": row["review_status"],
        })
    graph = {"schema_version": GRAPH_SCHEMA, "paper_id": "multi-paper", "source_sha256": None,
             "proposition_id": prop["proposition_id"], "nodes": sorted(nodes.values(), key=lambda n: n["id"]),
             "edges": sorted(edges, key=lambda e: e["id"]), "rejected_claims": omitted,
             "limitations": ["An edge records what one paper reports. It is not proof of causation.",
                             "Edges were labelled by rules and have not been reviewed by experts."]}
    check = validate_graph(graph)
    if not check["valid"]:
        raise ValueError("evidence graph failed validation: " + ", ".join(check["errors"]))
    return graph
