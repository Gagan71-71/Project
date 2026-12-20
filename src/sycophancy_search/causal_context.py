"""Causal source-context contract (``causal-source-context-v1``).

This module is the integration layer that puts the Scientific Context Transformer
(:mod:`scientific_context`) on the causal extraction path. It does not add a second
transformer: every study field (design, population, comparator, effects, limitations,
claim interpretation) comes from :func:`scientific_context.build_context_packet` and
:func:`scientific_context.interpret_claim`. What it adds is what the causal run was
missing:

* :func:`normalize_source_text` turns HTML/JATS abstracts into plain scientific text
  with a reproducible character map back to the original and hashes of both.
* :func:`classify_eligibility` decides, per paper, which of the four target
  relationships (R1-R4) it can speak to, its study-design category and evidence role,
  and why it is excluded when it is.
* :func:`build_source_packet` / :func:`validate_source_packet` produce and check the
  versioned paper-level packet that every downstream stage receives.
* :func:`claim_context` attaches the transformer's claim-level reading to a claim.
* :func:`cap_evidence_tier`, :func:`guard_relationship_type` and
  :func:`match_claim_relationship` keep model labels within what the design and
  the target question allow. They can lower or abstain; they never raise.
* :class:`ContextTelemetry` counts each stage so a report can tell "not invoked",
  "failed", "invalid", "not propagated" and "consumed" apart.

The contract is documented in ``docs/CAUSAL_SOURCE_CONTEXT_CONTRACT.md``. Everything
is deterministic and offline. Fields the source does not state are recorded as
``not_reported`` and never filled in.
"""
from __future__ import annotations

from collections import Counter
from datetime import date
from html import unescape
from typing import Any, Iterable, Mapping
import hashlib
import re

from . import scientific_context as sc

SCHEMA_VERSION = "causal-source-context-v1"
COMPATIBLE_SCHEMA_VERSIONS = frozenset({SCHEMA_VERSION})
NORMALIZATION_VERSION = "markup-to-text-v1"
CONTRACT_DOC = "docs/CAUSAL_SOURCE_CONTEXT_CONTRACT.md"
MIN_ABSTRACT_CHARS = 40  # the engine's existing minimum for the generic search
MIN_ABSTRACT_CHARS_TARGETED = 120  # a target-relationship run needs a real abstract

RELATIONSHIPS = {
    "R1": {"label": "systemic hypertension -> vascular injury / remodeling", "cause": "hypertension",
           "effect": "vascular_injury"},
    "R2": {"label": "vascular injury -> cerebral small-vessel damage", "cause": "vascular_injury",
           "effect": "small_vessel_disease"},
    "R3": {"label": "cerebral small-vessel damage -> stroke risk", "cause": "small_vessel_disease",
           "effect": "stroke"},
    "R4": {"label": "systemic hypertension -> stroke risk", "cause": "hypertension", "effect": "stroke"},
}

DESIGN_CATEGORIES = (
    "randomized_controlled_trial", "systematic_review_or_meta_analysis", "mendelian_randomization",
    "observational_study", "primary_empirical_study", "animal_or_preclinical",
    "narrative_or_scoping_review", "guideline_or_consensus", "other_or_insufficiently_classified",
)
# What a design can contribute. Reviews and guidelines restate other work: their
# statements are reported but never counted as primary validated edges.
EVIDENCE_ROLE = {
    "randomized_controlled_trial": "primary", "mendelian_randomization": "primary",
    "observational_study": "primary", "primary_empirical_study": "primary",
    "animal_or_preclinical": "primary_preclinical", "systematic_review_or_meta_analysis": "synthesis",
    "narrative_or_scoping_review": "secondary", "guideline_or_consensus": "secondary",
    "other_or_insufficiently_classified": "unclassified",
}
COUNTED_ROLES = frozenset({"primary", "primary_preclinical", "synthesis"})
TIER_ORDER = ("unassessed", "tier_3_correlational_exploratory", "tier_2_strong_empirical",
              "tier_1_direct_mechanism")
TIER_CAP = {
    "randomized_controlled_trial": "tier_2_strong_empirical", "mendelian_randomization": "tier_2_strong_empirical",
    "systematic_review_or_meta_analysis": "tier_2_strong_empirical",
    "animal_or_preclinical": "tier_1_direct_mechanism",
    "observational_study": "tier_3_correlational_exploratory",
    "primary_empirical_study": "tier_3_correlational_exploratory",
    "narrative_or_scoping_review": "unassessed", "guideline_or_consensus": "unassessed",
    "other_or_insufficiently_classified": "unassessed",
}
CAUSAL_LABEL_DESIGNS = frozenset({"randomized_controlled_trial", "mendelian_randomization",
                                  "systematic_review_or_meta_analysis", "animal_or_preclinical"})
CAUSAL_TYPES = frozenset({"direct_causal", "empirical_effect"})

_I = re.IGNORECASE
# Phrases removed before concept matching, so that a pulmonary or ocular condition
# never counts as systemic hypertension or cerebral vascular injury.
_NON_SYSTEMIC_HTN = re.compile(
    r"\bpulmonary (?:arterial )?hypertensi\w*|\bPAH\b|\bCTEPH\b|chronic thromboembolic pulmonary\w*|"
    r"\bportal hypertensi\w*|\b(?:idiopathic )?intracranial hypertensi\w*|\bocular hypertensi\w*|"
    r"\bintra-?ocular (?:pressure|hypertensi\w*)|\bpulmonary (?:artery|arterial) pressure", _I)
# When a paper names a non-systemic hypertension, a bare "hypertension" in it is that condition;
# only an explicit systemic marker then counts as systemic hypertension.
_SYSTEMIC_EXPLICIT = re.compile(
    r"\bsystemic (?:arterial )?hypertensi\w*|\b(?:essential|primary|arterial) hypertensi\w*|"
    r"\b(?:systolic|diastolic|ambulatory|office) (?:blood )?pressure|\bblood pressure\b|\b[SD]BP\b|"
    r"\bantihypertensive\w*", _I)
_PULMONARY_VASCULAR = re.compile(
    r"\bpulmonary (?:vascular|arter\w*|vessel\w*|microvascula\w*)\s+(?:\w+\s+)?"
    r"(?:remodel\w*|injur\w*|damage|stiff\w*|disease|dysfunction)|\bright ventric\w*", _I)
_NON_STROKE = re.compile(r"\bstroke volume\b|\bheat ?stroke\b|\bsunstroke\b|\bstroke work\b|"
                         r"\b(?:swimming|rowing|pedal|piston) strokes?\b", _I)
CONCEPTS = {
    "hypertension": re.compile(
        r"\bhypertensi\w*|\bhigh blood pressure|\belevated blood pressure|\braised blood pressure|"
        r"\b(?:systolic|diastolic|ambulatory|office|mean arterial) (?:blood )?pressure|\bblood pressure\b|"
        r"\b[SD]BP\b|\bantihypertensive\w*", _I),
    "vascular_injury": re.compile(
        r"\bvascular (?:injur\w*|damage|remodel\w*|dysfunction|stiff\w*|ageing|aging)|"
        r"\barterial (?:stiff\w*|remodel\w*|damage|injur\w*|wall)|\barterio(?:lo)?scleros\w*|"
        r"\batheroscleros\w*|\bendothelial (?:dysfunction|damage|injur\w*)|\blipohyalinosis\b|"
        r"\bintima[- ]media thickness|\bpulse[- ]wave velocity|\bvessel wall\w*|\btarget[- ]organ damage|"
        r"\bmicrovascular (?:damage|dysfunction|injur\w*|remodel\w*)|\bblood[- ]brain barrier|"
        r"\bcarotid (?:plaque|stenosis|atheroscleros\w*)|\bsmall[- ]artery remodel\w*", _I),
    "small_vessel_disease": re.compile(
        r"\bsmall[- ]vessel disease|\bc?SVD\b|\bwhite[- ]matter hyperintensit\w*|\bwhite[- ]matter lesion\w*|"
        r"\bleukoaraiosis\b|\blacun(?:e|es|ar)\b|\blacunar infarct\w*|\bcerebral microbleed\w*|\bmicrobleed\w*|"
        r"\benlarged perivascular spaces?\b|\bcerebral small[- ]vessel\w*", _I),
    "stroke": re.compile(
        r"\bstrokes?\b|\bcerebrovascular (?:event|disease|accident)\w*|\bintracerebral ha?emorrhage|"
        r"\bcerebral infarct\w*|\bbrain infarct\w*|\btransient isch(?:a)?emic attack|\bTIA\b", _I),
}
_CEREBRAL = re.compile(r"\bcerebr\w*|\bbrain\b|\bwhite[- ]matter|\blacun\w*|\bstroke|\bcogniti\w*|\bdementia|"
                       r"\bneuro\w*|\bMRI\b|\bmicrobleed", _I)
_ACUTE_BP = re.compile(
    r"\bacute (?:phase )?(?:blood pressure|BP)[- ](?:lowering|reduction|management|control)|"
    r"\b(?:intensive|early|rapid) (?:blood pressure|BP) (?:lowering|reduction|control) (?:in|after|following) "
    r"(?:acute|intracerebral|isch(?:a)?emic stroke|thrombectomy|thrombolysis|stroke)|"
    r"\bwithin \d+ ?(?:h|hours?) of (?:stroke |symptom )?onset|\bafter (?:endovascular )?thrombectomy|"
    r"\bINTERACT\d?\b|\bENCHANTED\b|\bhyperacute\b|\bpost-?thrombolysis\b|"
    r"\b(?:blood pressure|BP)[- ](?:lowering|reduction|management|control)\b[^.\n]{0,80}?\b(?:early|acute|prehospital|"
    r"pre-hospital|hyperacute|reperfusion|thrombolysis|thrombectomy|within \d+ ?(?:h|hours?))\b|"
    r"\b(?:early|acute|prehospital|pre-hospital|hyperacute|ultra-early)\b[^.\n]{0,60}?\b(?:blood pressure|BP)[- ]"
    r"(?:lowering|reduction|management|control)\b|"
    r"\b(?:blood pressure|BP)[- ](?:lowering|reduction|management|control)\b[^.\n]{0,40}?\b(?:in|after|following) "
    r"(?:patients with )?(?:early |acute |spontaneous )?(?:isch(?:a)?emic stroke|intracerebral ha?emorrhage)|"
    r"\bantihypertensive (?:therapy|treatment|agents?|drugs?)\b[^.\n]{0,40}?\b(?:in|after|following) "
    r"(?:patients with )?(?:early |acute |hyperacute )(?:isch(?:a)?emic )?stroke|"
    r"\b(?:early|immediate) versus (?:delayed|deferred)\b[^.\n]{0,60}?\b(?:antihypertensive|blood pressure|BP)", _I)
# Only an explicit secondary-prevention aim overrides an acute signal; recurrence is also an acute-trial outcome.
_SECONDARY_PREVENTION = re.compile(r"\bsecondary (?:stroke )?prevention\b", _I)
_BP_TREATMENT = re.compile(r"\bantihypertensive\w*|\b(?:blood pressure|BP)[- ](?:lowering|reduction|control)|"
                           r"\bintensive (?:blood pressure|BP)|\bstandard (?:blood pressure|BP) (?:target|control)", _I)
_DESIGN_RULES = (
    ("guideline_or_consensus", re.compile(r"\bguidelines?\b|\bconsensus (?:statement|document|report)|\bscientific "
                                          r"statement|\bposition (?:paper|statement)|\bexpert consensus", _I)),
    ("systematic_review_or_meta_analysis", re.compile(r"\bsystematic(?:al)? review|\bmeta-?analy\w+|\bumbrella review|"
                                                      r"\bpooled analysis of (?:\d+ )?(?:randomi[sz]ed|trials|cohorts)", _I)),
    ("narrative_or_scoping_review", re.compile(r"\bpurpose of (?:the )?review\b|\brecent findings\b[\s\S]*\bsummary\b|"
                                               r"\bscoping review|\bnarrative review|\bthis review\b|\bin this review|"
                                               r"\bwe review\b", _I)),
    ("mendelian_randomization", re.compile(r"\bmendelian randomi[sz]ation|\bgenetically (?:predicted|proxied)", _I)),
    ("randomized_controlled_trial", re.compile(r"\brandomi[sz]ed (?:\w+[- ])?(?:controlled |clinical |placebo-controlled )?"
                                               r"trials?\b|\brandomly (?:assigned|allocated)|\bwere randomi[sz]ed", _I)),
    ("narrative_or_scoping_review", re.compile(r"\bscoping review|\bnarrative review|\bliterature review|\bthis review\b|"
                                               r"\bwe review\b|\bin this review|\breview of (?:the )?(?:current )?"
                                               r"(?:literature|evidence)|\bwe (?:summari[sz]e|discuss) (?:the )?"
                                               r"(?:current|recent)", _I)),
    ("animal_or_preclinical", re.compile(r"\b(?:mice|mouse|murine|rats?|rodents?|porcine|canine|zebrafish|primates?)\b|"
                                         r"\bin vitro\b|\bcell cultures?\b|\bspontaneously hypertensive rats?\b|\bSHRSP?\b", _I)),
    ("observational_study", re.compile(r"\bcohort\b|\bcase-?control\b|\bcross-?sectional\b|\bprospective(?:ly)?\b|"
                                       r"\bretrospective(?:ly)?\b|\bpopulation-based\b|\bregistry\b|\blongitudinal\b|"
                                       r"\bobservational\b|\bfollow-?up of\b|\bwere followed\b", _I)),
    ("primary_empirical_study", re.compile(r"\bwe (?:found|observed|measured|enrolled|recruited|included|analy[sz]ed|"
                                           r"examined|assessed)\b|\b(?:patients|participants|subjects) (?:were|with)\b|"
                                           r"\b[nN] ?= ?\d", _I)),
)
_HUMAN = re.compile(r"\b(?:patients|participants|individuals|adults|men|women|subjects|people|persons|humans?|"
                    r"children|elderly|volunteers)\b", _I)
_PUBTYPE_DESIGN = (
    ("guideline_or_consensus", re.compile(r"guideline|consensus", _I)),
    ("systematic_review_or_meta_analysis", re.compile(r"systematic|meta-?analysis", _I)),
    ("randomized_controlled_trial", re.compile(r"randomi[sz]ed controlled trial", _I)),
    ("narrative_or_scoping_review", re.compile(r"\breview\b", _I)),
)


def sha256_text(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- normalization
# Raw tags, entity-escaped tags (Crossref sometimes sends "&lt;i&gt;"), then plain entities.
_TOKEN = re.compile(r"<(/?)([A-Za-z][\w:.-]*)([^>]*)>|&lt;(/?)([A-Za-z][\w:.-]*)((?:(?!&gt;)[^<>])*)&gt;|"
                    r"&(?:#\d+|#x[0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]*);", re.S)
_BLOCK_TAGS = frozenset({"p", "div", "sec", "title", "h1", "h2", "h3", "h4", "h5", "h6", "br", "li", "ul", "ol",
                         "abstract", "abstracttext", "label", "list", "list-item", "table", "tr", "caption"})
_HEADING_TAGS = frozenset({"title", "h1", "h2", "h3", "h4", "h5", "h6", "label"})
_SUP = str.maketrans("0123456789+-−=()n", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ⁿ")
_SUB = str.maketrans("0123456789+-−=()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎")


def _local(tag: str) -> str:
    return tag.split(":")[-1].lower()


def normalize_source_text(raw: str) -> dict[str, Any]:
    """Strip HTML/JATS structure from an abstract without touching its scientific wording.

    Block elements (paragraphs, sections, headings) become line breaks so that a
    heading never fuses with the next sentence. Super/subscript digits and signs
    become their Unicode forms (``m<sup>2</sup>`` -> ``m²``), so values keep their
    meaning without invented punctuation. Entities are decoded. ``char_map[i]`` is
    the index in ``raw`` that produced normalized character ``i`` (``-1`` for an
    inserted line break). Both texts are hashed.
    """
    raw = raw if isinstance(raw, str) else ""
    chars: list[str] = []
    origin: list[int] = []
    markup = Counter()
    script: list[str] = []  # stack of "sup"/"sub"
    headings: list[str] = []
    heading_open: int | None = None

    def emit(text: str, at: int, synthetic: bool = False) -> None:
        for offset, ch in enumerate(text):
            if script and not synthetic:
                ch = ch.translate(_SUP if script[-1] == "sup" else _SUB)
            if ch in " \t\r\f\v" or (ch == "\n" and not synthetic):
                if not chars or chars[-1] in " \n":
                    continue
                ch = " "
            if ch == "\n":
                while chars and chars[-1] == " ":
                    chars.pop(); origin.pop()
                if not chars or chars[-1] == "\n":
                    continue
            chars.append(ch)
            origin.append(-1 if synthetic else at + offset)

    cursor = 0
    for m in _TOKEN.finditer(raw):
        if m.start() > cursor:
            emit(raw[cursor:m.start()], cursor)
        cursor = m.end()
        if m.group(2) is None and m.group(5) is None:  # entity
            decoded = unescape(m.group(0))
            markup["entity"] += 1
            for ch in decoded:
                emit(ch, m.start())
            continue
        if m.group(2) is not None:
            closing, name = m.group(1) == "/", _local(m.group(2))
        else:
            closing, name = m.group(4) == "/", _local(m.group(5))
            markup["escaped_tag"] += 1
        markup[name] += 1
        if name in {"sup", "sub"}:
            if closing:
                if script and script[-1] == name:
                    script.pop()
            else:
                script.append(name)
        elif name in _BLOCK_TAGS:
            emit("\n", m.start(), synthetic=True)
            if name in _HEADING_TAGS:
                if not closing:
                    heading_open = len(chars)
                elif heading_open is not None:
                    headings.append("".join(chars[heading_open:]).strip())
                    heading_open = None
    if cursor < len(raw):
        emit(raw[cursor:], cursor)
    while chars and chars[-1] in " \n":
        chars.pop(); origin.pop()
    text = "".join(chars)
    return {
        "normalization_version": NORMALIZATION_VERSION,
        "text": text, "original": raw,
        "normalized_sha256": sha256_text(text), "original_sha256": sha256_text(raw),
        "char_map": origin, "markup_removed": dict(markup), "headings": [h for h in headings if h],
        "changed": text != raw,
    }


def original_span(normalized: Mapping[str, Any], start: int, end: int) -> tuple[int, int] | None:
    """Original-text span that produced ``normalized['text'][start:end]`` (``None`` if unmapped)."""
    cmap = normalized.get("char_map") or []
    inside = [i for i in cmap[start:end] if i >= 0]
    if not inside:
        return None
    return inside[0], inside[-1] + 1


def segment_sentences(text: str) -> list[tuple[int, int]]:
    """Sentence spans that never cross a line break (a section boundary after normalization)."""
    spans: list[tuple[int, int]] = []
    line_start = 0
    for line in (text or "").split("\n"):
        for a, b in sc.sentences(line):
            if line[a:b].strip():
                spans.append((line_start + a, line_start + b))
        line_start += len(line) + 1
    return spans


# --------------------------------------------------------------------------- eligibility
def detect_concepts(text: str) -> dict[str, bool]:
    """Which target concepts the text names, after removing non-systemic look-alikes."""
    text = text or ""
    htn_text = _NON_SYSTEMIC_HTN.sub(" ", text)
    vasc_text = _PULMONARY_VASCULAR.sub(" ", text)
    stroke_text = _NON_STROKE.sub(" ", text)
    found = {
        "hypertension": bool((_SYSTEMIC_EXPLICIT if _NON_SYSTEMIC_HTN.search(text) else CONCEPTS["hypertension"])
                             .search(htn_text)),
        "vascular_injury": bool(CONCEPTS["vascular_injury"].search(vasc_text)),
        "small_vessel_disease": bool(CONCEPTS["small_vessel_disease"].search(text)),
        "stroke": bool(CONCEPTS["stroke"].search(stroke_text)),
    }
    if found["small_vessel_disease"] and not _CEREBRAL.search(text):
        found["small_vessel_disease"] = False  # coronary / renal small-vessel disease
    return found


def classify_design(record: Mapping[str, Any], text: str) -> dict[str, Any]:
    """One of :data:`DESIGN_CATEGORIES`, with the signals that decided it."""
    pubtype = " ".join(str(x) for x in (record.get("publication_type") or "",) if x)
    body = f"{normalize_source_text(str(record.get('title') or ''))['text']}\n{text or ''}"
    signals: list[str] = []
    for name, rx in _PUBTYPE_DESIGN:
        if pubtype and rx.search(pubtype):
            signals.append(f"publication_type:{pubtype[:80]}")
            text_hits = [n for n, r in _DESIGN_RULES[:4] if r.search(body)]
            # A Europe PMC "review" tag on a meta-analysis keeps the more specific text label.
            if name == "narrative_or_scoping_review" and text_hits:
                name = text_hits[0]
            return {"category": name, "signals": signals}
    for name, rx in _DESIGN_RULES:
        m = rx.search(body)
        if not m:
            continue
        if name == "animal_or_preclinical" and _HUMAN.search(body):
            continue  # a human study that mentions rodent work
        signals.append(f"text:{m.group(0)}")
        return {"category": name, "signals": signals}
    return {"category": "other_or_insufficiently_classified", "signals": signals}


def publication_date_status(record: Mapping[str, Any], today: date | None = None) -> dict[str, Any]:
    today = today or date.today()
    year = record.get("year")
    try:
        year = int(str(year)[:4]) if year not in (None, "") else None
    except ValueError:
        return {"valid": False, "reason": "publication_year_unparseable", "year": None}
    if year is None:
        return {"valid": False, "reason": "publication_year_missing", "year": None}
    if year > today.year:
        return {"valid": False, "reason": "publication_year_in_future", "year": year}
    if year < 1900:
        return {"valid": False, "reason": "publication_year_implausible", "year": year}
    return {"valid": True, "reason": "", "year": year}


def classify_eligibility(record: Mapping[str, Any], normalized: Mapping[str, Any] | None = None, *,
                         today: date | None = None,
                         relationships: Mapping[str, Mapping[str, str]] | None = None) -> dict[str, Any]:
    """Decide which target relationships a record can inform, and why it is excluded if none.

    ``relationships`` is the target set (e.g. :data:`RELATIONSHIPS`). Without it only the
    topic-independent checks run (usable abstract, valid date, retraction) and the
    record carries ``topic_filter: not_applied``.
    """
    normalized = normalized or normalize_source_text(str(record.get("abstract") or ""))
    text = normalized["text"]
    title = normalize_source_text(str(record.get("title") or ""))["text"]
    full = f"{title}\n{text}"
    reasons: list[str] = []
    if len(text) < (MIN_ABSTRACT_CHARS_TARGETED if relationships else MIN_ABSTRACT_CHARS):
        reasons.append("no_usable_abstract")
    dates = publication_date_status(record, today)
    if not dates["valid"] and (relationships or dates["reason"] != "publication_year_missing"):
        reasons.append(dates["reason"])
    if record.get("is_retracted") or str(record.get("retraction_status") or "").lower() == "retracted":
        reasons.append("retracted")
    concepts = detect_concepts(full)
    non_systemic = bool(_NON_SYSTEMIC_HTN.search(full)) and not concepts["hypertension"]
    pulmonary_vascular = bool(_PULMONARY_VASCULAR.search(full)) and not concepts["vascular_injury"]
    acute = bool(_ACUTE_BP.search(full)) and not _SECONDARY_PREVENTION.search(full)
    exposure_kind = ("acute_bp_intervention" if acute else
                     "chronic_bp_lowering_treatment" if _BP_TREATMENT.search(full) else
                     "hypertension_exposure" if concepts["hypertension"] else "not_reported")
    design = classify_design(record, text)
    per_rel: dict[str, Any] = {}
    for rid, rel in (relationships or {}).items():
        why: list[str] = []
        if not concepts[rel["cause"]]:
            why.append(f"cause_not_addressed:{rel['cause']}")
        if not concepts[rel["effect"]]:
            why.append(f"effect_not_addressed:{rel['effect']}")
        if rel["cause"] == "hypertension" and exposure_kind == "acute_bp_intervention":
            why.append("acute_bp_lowering_is_not_hypertension_exposure")
        per_rel[rid] = {"eligible": not why, "reasons": why}
    if relationships and non_systemic:
        reasons.append("non_systemic_hypertension_only (pulmonary/portal/intracranial/ocular)")
    if relationships and pulmonary_vascular and not any(r["eligible"] for r in per_rel.values()):
        reasons.append("pulmonary_vascular_remodeling_not_cerebral_vascular_injury")
    if relationships and acute and not any(r["eligible"] for r in per_rel.values()):
        reasons.append("acute_bp_lowering_intervention_not_hypertension_exposure")
    if relationships and not any(r["eligible"] for r in per_rel.values()):
        reasons.append("not_relevant_to_any_target_relationship")
    eligible = not reasons
    if not eligible:
        for r in per_rel.values():
            r["eligible"] = False
    category = design["category"]
    return {
        "eligible": eligible, "exclusion_reasons": list(dict.fromkeys(reasons)),
        "relationships": per_rel, "eligible_relationships": [k for k, v in per_rel.items() if v["eligible"]],
        "concepts": concepts, "exposure_kind": exposure_kind,
        "topic_filter": "applied" if relationships else "not_applied",
        "target_relationships": {k: dict(v) for k, v in (relationships or {}).items()},
        "design_category": category, "design_signals": design["signals"],
        "evidence_role": EVIDENCE_ROLE[category], "evidence_tier_cap": TIER_CAP[category],
        "causal_label_allowed": category in CAUSAL_LABEL_DESIGNS, "publication_date": dates,
    }


def selection_priority(eligibility: Mapping[str, Any], relevance_score: float = 0.0) -> tuple:
    """Sort key: eligible first, then stronger evidence roles, then more target relationships, then relevance."""
    role_rank = {"primary": 0, "synthesis": 1, "primary_preclinical": 2, "unclassified": 3, "secondary": 4}
    return (not eligibility["eligible"], role_rank.get(eligibility["evidence_role"], 5),
            -len(eligibility["eligible_relationships"]), -float(relevance_score or 0.0))


# --------------------------------------------------------------------------- packets
def _field(value: Any, locators: Iterable[Any] = (), origin: str = "stated_in_text") -> dict[str, Any]:
    if value in (None, "", [], {}):
        return {"status": "not_reported"}
    return {"status": "reported", "value": value, "origin": origin, "locators": [x for x in locators if x]}


def _from_sc(fields: Mapping[str, Any], name: str, origin: str | None = None) -> dict[str, Any]:
    item = fields.get(name) or {}
    return _field(item.get("value"), item.get("locators") or [], origin or item.get("origin") or "stated_in_text")


def source_record(record: Mapping[str, Any], normalized: Mapping[str, Any]) -> dict[str, Any]:
    """The record the transformer reads: identical metadata, abstract replaced by normalized text."""
    out = {k: record.get(k) for k in ("doi", "pmid", "pmcid", "year", "url", "publication_type",
                                      "study_design", "record_id", "id")}
    out["title"] = normalize_source_text(str(record.get("title") or ""))["text"]
    out["abstract"] = normalized["text"]
    return out


def build_source_packet(record: Mapping[str, Any], *, eligibility: Mapping[str, Any] | None = None,
                        normalized: Mapping[str, Any] | None = None, question: str = "") -> dict[str, Any]:
    """Paper-level context packet. Study fields come from :func:`scientific_context.build_context_packet`."""
    normalized = normalized or normalize_source_text(str(record.get("abstract") or ""))
    eligibility = eligibility or classify_eligibility(record, normalized)
    src = source_record(record, normalized)
    paper_id = sc.paper_identity(src)
    anchor_claim = src["title"].strip() or (normalized["text"][:200] or "untitled")
    sc_packet = sc.build_context_packet(src, anchor_claim)
    fields = sc_packet["fields"]
    evidence_id = "ev-" + hashlib.sha256(f"{paper_id}|abstract|{normalized['normalized_sha256']}".encode()).hexdigest()[:16]
    design_field = fields.get("study_design") or {}
    effects = [{k: e.get(k) for k in ("measure", "estimate", "confidence_interval", "p_value", "kind", "flags")
                if k in e} | {"locator": e.get("locator")} for e in sc_packet.get("effects") or []]
    sources = record.get("sources") or ([record.get("source")] if record.get("source") else [])
    packet = {
        "schema_version": SCHEMA_VERSION, "contract": CONTRACT_DOC,
        "transformer_schema_version": sc.SCHEMA_VERSION,
        "packet_id": "ctx-" + hashlib.sha256(f"{paper_id}|{normalized['normalized_sha256']}".encode()).hexdigest()[:16],
        "paper_id": paper_id,
        "source": {"doi": record.get("doi") or None, "pmid": record.get("pmid") or None,
                   "pmcid": record.get("pmcid") or None, "providers": list(sources) or None,
                   "title": src["title"] or None, "title_original": record.get("title") or None,
                   "publication_year": eligibility["publication_date"]["year"],
                   "url": record.get("url") or None, "venue": record.get("venue") or None,
                   "publication_type": record.get("publication_type") or None},
        "retrieval": {"queries": list(record.get("retrieved_by") or record.get("discovery_queries") or []),
                      "relevance_score": record.get("relevance_score"),
                      "relevance_band": record.get("relevance_band")},
        "text": {"evidence_id": evidence_id, "section": "abstract", "field": "abstract",
                 "normalized_sha256": normalized["normalized_sha256"],
                 "original_sha256": normalized["original_sha256"],
                 "normalization_version": normalized["normalization_version"],
                 "markup_removed": normalized["markup_removed"], "char_length": len(normalized["text"]),
                 "basis": "ABSTRACT_ONLY"},
        "study": {"design_category": eligibility["design_category"], "design_signals": eligibility["design_signals"],
                  "design_stated": _from_sc(fields, "study_design") if design_field.get("value") else
                  {"status": "not_reported", "conflicts": len(design_field.get("conflicts") or [])},
                  "evidence_role": eligibility["evidence_role"], "evidence_tier_cap": eligibility["evidence_tier_cap"],
                  "causal_label_allowed": eligibility["causal_label_allowed"]},
        "population": _from_sc(fields, "population"),
        "sample_size": _from_sc(fields, "sample_size"),
        "exposure": {"kind": eligibility["exposure_kind"],
                     **_from_sc(fields, "intervention", origin="title_wording_not_verified_as_exposure")},
        "comparator": _from_sc(fields, "comparator"),
        "outcome": _from_sc(fields, "outcome", origin="title_wording_not_verified_as_outcome"),
        "time_window": _from_sc(fields, "time_window"),
        "statistical_anchors": _field(effects, [e["locator"] for e in effects]),
        "limitations": _from_sc(fields, "limitations"),
        "power": sc_packet.get("power"),
        "relationship_relevance": {"question": question, "topic_filter": eligibility["topic_filter"],
                                   "target_relationships": eligibility["target_relationships"],
                                   "eligible_relationships": eligibility["eligible_relationships"],
                                   "per_relationship": eligibility["relationships"],
                                   "concepts": eligibility["concepts"]},
        "eligibility": {"eligible": eligibility["eligible"], "exclusion_reasons": eligibility["exclusion_reasons"]},
        "missing_information": sorted(set(sc_packet.get("missing_context") or []) | {"full_text"}),
        "inferences": [{"field": "study.design_category", "basis": "pattern match on title/abstract/publication type",
                        "label": "inference_not_source_finding"},
                       {"field": "exposure.kind", "basis": "pattern match on title/abstract",
                        "label": "inference_not_source_finding"}],
        "instruction_like_text": sc_packet.get("instruction_like_text", False),
    }
    packet["validation"] = validate_source_packet(packet, normalized["text"], src)
    return packet


REQUIRED_PACKET_KEYS = ("schema_version", "packet_id", "paper_id", "source", "text", "study", "population",
                        "exposure", "comparator", "outcome", "statistical_anchors", "limitations",
                        "relationship_relevance", "missing_information")
EXPECTED_FIELDS = ("population", "comparator", "outcome", "statistical_anchors", "limitations", "sample_size")


def validate_source_packet(packet: Mapping[str, Any], source_text: str,
                           record: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Schema, version, hash and locator checks. Never repairs; reports what failed."""
    errors: list[str] = []
    provenance: list[str] = []
    if not isinstance(packet, Mapping):
        return {"status": "invalid", "errors": ["packet_not_mapping"], "provenance_failures": [], "missing_fields": []}
    if packet.get("schema_version") not in COMPATIBLE_SCHEMA_VERSIONS:
        errors.append(f"incompatible_schema_version:{packet.get('schema_version')}")
    errors += [f"missing_key:{k}" for k in REQUIRED_PACKET_KEYS if k not in packet]
    text_meta = packet.get("text") or {}
    if text_meta.get("normalized_sha256") != sha256_text(source_text):
        provenance.append("source_hash_mismatch")
    if not str(text_meta.get("evidence_id") or "").startswith("ev-"):
        errors.append("missing_evidence_id")
    record = record or {"abstract": source_text, "title": (packet.get("source") or {}).get("title")}
    for name in ("population", "comparator", "outcome", "statistical_anchors", "limitations", "sample_size",
                 "time_window"):
        item = packet.get(name) or {}
        for loc in item.get("locators") or []:
            if not sc.verify_locator(loc, record):
                provenance.append(f"locator_mismatch:{name}")
                break
    missing = [n for n in EXPECTED_FIELDS if (packet.get(n) or {}).get("status") != "reported"]
    status = "invalid" if errors else ("provenance_failed" if provenance else "valid")
    return {"status": status, "errors": errors, "provenance_failures": provenance, "missing_fields": missing,
            "schema_version": packet.get("schema_version")}


def extraction_context(packet: Mapping[str, Any]) -> dict[str, Any]:
    """The compact, structured context sent with the abstract to claim extraction."""
    rel = packet["relationship_relevance"]
    return {
        "context_schema_version": packet["schema_version"], "packet_id": packet["packet_id"],
        "study_design_category": packet["study"]["design_category"], "evidence_role": packet["study"]["evidence_role"],
        "exposure_kind": packet["exposure"]["kind"],
        "target_relationships": {rid: rel["target_relationships"][rid]["label"] for rid in rel["eligible_relationships"]},
        "rules": ["Extract only claims about the listed target relationships.",
                  "Pulmonary, portal, intracranial or ocular hypertension is not systemic hypertension.",
                  "Acute blood-pressure lowering after stroke onset is not hypertension exposure.",
                  "A review's restatement of other work is not a primary finding; say so in caveats.",
                  "Keep null, contradictory and hedged findings; never upgrade association to causation."],
    }


def gatekeeper_context(packet: Mapping[str, Any], claim_reading: Mapping[str, Any] | None) -> dict[str, Any]:
    """Study context for adjudication: design, population, limitations, anchors, missing information."""
    def val(name: str) -> Any:
        item = packet.get(name) or {}
        return item.get("value") if item.get("status") == "reported" else "not_reported"
    lim = packet.get("limitations") or {}
    return {
        "context_schema_version": packet["schema_version"], "packet_id": packet["packet_id"],
        "study_design_category": packet["study"]["design_category"],
        "evidence_role": packet["study"]["evidence_role"], "evidence_tier_cap": packet["study"]["evidence_tier_cap"],
        "causal_label_allowed_by_design": packet["study"]["causal_label_allowed"],
        "population": val("population"), "sample_size": val("sample_size"), "exposure_kind": packet["exposure"]["kind"],
        "comparator": val("comparator"),
        "statistical_anchors": [{k: e.get(k) for k in ("measure", "estimate", "confidence_interval", "p_value")}
                                for e in (val("statistical_anchors") if isinstance(val("statistical_anchors"), list) else [])],
        "limitations_quoted": lim.get("value") if lim.get("status") == "reported" else "not_reported",
        "missing_information": packet["missing_information"],
        "claim_context_reading": {k: (claim_reading or {}).get(k) for k in
                                  ("classification", "abstained", "abstention_reasons", "direction", "flags",
                                   "null_interpretation")} if claim_reading else "not_available",
    }


def claim_context(record_src: Mapping[str, Any], quote: str) -> dict[str, Any]:
    """The transformer's claim-level packet and reading, reduced to what downstream stages use."""
    try:
        packet = sc.build_context_packet(record_src, quote)
        reading = sc.interpret_claim(packet)
    except Exception as exc:  # the claim keeps its quote; the reading is reported unavailable
        return {"status": "transformer_failed", "error": type(exc).__name__}
    loc = packet.get("claim_locator")
    return {"status": "ok" if loc and sc.verify_locator(loc, record_src) else "claim_locator_unverified",
            "schema_version": packet["schema_version"], "claim_locator": loc,
            "classification": reading["classification"], "abstained": reading["abstained"],
            "abstention_reasons": reading["abstention_reasons"], "direction": reading["direction"],
            "flags": reading["flags"], "null_interpretation": reading.get("null_interpretation"),
            "supports_causal_inference": reading["supports_causal_inference"],
            "analysis_status": reading["analysis_status"], "missing_context": reading["missing_context"]}


# --------------------------------------------------------------------------- guards
def cap_evidence_tier(proposed: str, cap: str) -> tuple[str, bool]:
    """Lower ``proposed`` to ``cap``; never raise it. Returns (tier, was_capped)."""
    p = TIER_ORDER.index(proposed) if proposed in TIER_ORDER else 0
    c = TIER_ORDER.index(cap) if cap in TIER_ORDER else 0
    return (TIER_ORDER[min(p, c)], p > c)


def guard_relationship_type(proposed: str, packet: Mapping[str, Any]) -> tuple[str, list[str]]:
    """A causal label from a design that cannot support it becomes an association; never the reverse."""
    caveats: list[str] = []
    if proposed in CAUSAL_TYPES and not packet["study"]["causal_label_allowed"]:
        caveats.append(f"causal label lowered to association: design '{packet['study']['design_category']}' "
                       "does not support a causal reading on its own")
        return "association_correlation", caveats
    return proposed, caveats


def match_claim_relationship(claim: Mapping[str, Any], packet: Mapping[str, Any]) -> dict[str, Any]:
    """Map a claim to R1-R4 from its own cause/effect wording and the packet's eligibility."""
    cause = detect_concepts(str(claim.get("cause") or ""))
    effect = detect_concepts(str(claim.get("effect") or ""))
    relevance = packet["relationship_relevance"]
    if relevance.get("topic_filter") != "applied":
        return {"status": "not_applicable_no_target_relationships", "relationships": []}
    eligible = set(relevance["eligible_relationships"])
    forward, reverse = [], []
    for rid, rel in relevance["target_relationships"].items():
        if cause[rel["cause"]] and effect[rel["effect"]]:
            forward.append(rid)
        elif cause[rel["effect"]] and effect[rel["cause"]]:
            reverse.append(rid)
    matched = [r for r in forward if r in eligible]
    if matched:
        return {"status": "matched", "relationships": matched,
                "exposure_kind": packet["exposure"]["kind"], "direction": "as_target"}
    if [r for r in reverse if r in eligible]:
        return {"status": "reverse_direction", "relationships": [r for r in reverse if r in eligible],
                "direction": "reverse_of_target"}
    if forward:
        return {"status": "relationship_not_eligible_for_paper", "relationships": forward}
    return {"status": "off_target", "relationships": []}


# --------------------------------------------------------------------------- telemetry
class ContextTelemetry:
    """Stage counters for the source-context packets of one run."""

    STAGES = ("entered_transformation", "packets_created", "packets_valid", "packets_invalid",
              "packets_provenance_failed", "transformation_errors", "passed_to_extraction",
              "passed_to_gatekeeper", "passed_to_ranking", "passed_to_relationship_matching")

    def __init__(self) -> None:
        self.counts = Counter({s: 0 for s in self.STAGES})
        self.missing_fields = Counter()
        self.errors: list[dict[str, str]] = []
        self.provenance_failures = Counter()

    def add(self, stage: str, n: int = 1) -> None:
        self.counts[stage] += n

    def record_packet(self, packet: Mapping[str, Any]) -> None:
        self.add("packets_created")
        v = packet.get("validation") or {}
        self.add({"valid": "packets_valid", "invalid": "packets_invalid"}.get(v.get("status"), "packets_provenance_failed"))
        self.missing_fields.update(v.get("missing_fields") or [])
        self.provenance_failures.update(v.get("provenance_failures") or [])

    def record_error(self, paper: str, exc: BaseException) -> None:
        self.add("transformation_errors")
        self.errors.append({"paper": paper[:160], "error": type(exc).__name__, "detail": str(exc)[:200]})

    def merge(self, other: Mapping[str, Any]) -> None:
        self.counts.update(other.get("counts") or {})
        self.missing_fields.update(other.get("missing_fields") or {})
        self.provenance_failures.update(other.get("provenance_failures") or {})
        self.errors += list(other.get("errors") or [])

    def integration_status(self) -> str:
        c = self.counts
        if c["entered_transformation"] == 0:
            return "TRANSFORMER_NOT_INVOKED"
        if c["packets_created"] == 0:
            return "TRANSFORMER_INVOKED_BUT_FAILED"
        if c["packets_valid"] == 0:
            return "NO_VALID_CONTEXT_PACKET"
        if c["passed_to_extraction"] == 0:
            return "VALID_PACKETS_NOT_PROPAGATED"
        if c["passed_to_gatekeeper"] == 0 or c["passed_to_relationship_matching"] == 0:
            return "CONSUMED_BY_EXTRACTION_ONLY"
        return "CONTEXT_CONSUMED_DOWNSTREAM"

    def summary(self) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "counts": dict(self.counts),
                "missing_fields": dict(self.missing_fields), "provenance_failures": dict(self.provenance_failures),
                "errors": self.errors[:50], "integration_status": self.integration_status()}
