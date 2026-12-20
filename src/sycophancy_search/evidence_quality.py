"""How much a paper should count: design ladder, checkable quality signals, integrity tags, superseded claims,
contradiction weighting and a popularity guard.

Everything here is rule-based and works from what a record already carries (title, abstract, PubMed publication
types, PubMed CommentsCorrections relations, OpenAlex ``is_retracted``, year). Each judgement keeps the words or tag
it rests on, so a reader can check it. Nothing here makes a causal claim; it only decides how much a paper may
weigh and labels papers that should be read with care.

- **Design ladder.** A stated hierarchy: meta-analysis of trials, large randomised trial, smaller randomised trial,
  prespecified subgroup, observational designs, post hoc and per-protocol analyses, uncontrolled reports, preclinical
  work, and at the bottom surveys, opinion pieces and social-media or web-search data. Real research outranks
  opinion or online data whatever its wording.
- **Quality signals.** Randomisation, blinding or placebo control, trial registration, prespecified outcomes,
  intervals, a multicentre setting and sample size, each with the sentence that shows it (risk-of-bias style, from
  the abstract only).
- **Integrity.** Retracted (excluded), expression of concern, corrected, updated or republished: from PubMed
  publication types and relations, OpenAlex, or a title prefix.
- **Superseded.** Within one question, an older claim is labelled superseded when a newer paper at least as high on
  the ladder, and larger or higher, reports a conflicting result. The older paper stays visible with the label.
- **Contradiction weighting.** Each side of a disagreement is weighed by design, quality and size, so one large
  trial is not outvoted by three small ones.
- **Popularity guard.** Citation counts, altmetrics and trend scores never enter ranking or model input.
"""
from __future__ import annotations

import math
import re
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "evidence-quality-v1"

# (tier, ladder rank: lower is stronger, weight, plain label)
LADDER: dict[str, tuple[int, float, str]] = {
    "meta_rct": (1, 1.0, "meta-analysis or pooled analysis of randomised trials"),
    "rct_large": (2, 0.95, "randomised trial, 1000 or more participants"),
    "rct": (3, 0.85, "randomised trial"),
    "prespecified_subgroup": (4, 0.75, "prespecified subgroup of a randomised trial"),
    "meta_obs": (5, 0.55, "meta-analysis of observational studies"),
    "observational": (5, 0.5, "observational study (cohort, case-control, registry)"),
    "cross_sectional": (6, 0.4, "cross-sectional study"),
    "per_protocol": (6, 0.4, "per-protocol or on-treatment analysis"),
    "posthoc_subgroup": (6, 0.3, "post hoc or exploratory analysis"),
    "unknown": (6, 0.3, "design not stated"),
    "uncontrolled": (7, 0.15, "uncontrolled: case report, case series or single-arm study"),
    "preclinical": (8, 0.1, "animal or laboratory study"),
    "survey": (9, 0.05, "survey or questionnaire of opinions or self-reports"),
    "opinion": (9, 0.03, "editorial, commentary, letter or opinion"),
    "social_media": (9, 0.03, "social-media, web-search or other online user data"),
}
NON_RESEARCH = {"survey", "opinion", "social_media"}
RANDOMISED = {"meta_rct", "rct_large", "rct", "prespecified_subgroup"}

_TYPE_MAP = (  # PubMed publication types, checked in this order
    (re.compile(r"\bmeta-analysis\b", re.I), "meta"),
    (re.compile(r"\bsystematic review\b", re.I), "meta"),
    (re.compile(r"\brandomized controlled trial\b|\bpragmatic clinical trial\b|\bequivalence trial\b", re.I), "rct"),
    (re.compile(r"\bobservational study\b|\bcomparative study\b", re.I), "observational"),
    (re.compile(r"\bcase reports?\b", re.I), "uncontrolled"),
    (re.compile(r"\beditorial\b|\bcomment\b|\bletter\b|\bnews\b|\bnewspaper article\b|\binterview\b|\bpersonal narrative\b",
                re.I), "opinion"),
)
_SOCIAL = re.compile(r"\b(?:twitter|tweets?|x\.com|reddit|facebook|instagram|tiktok|youtube|weibo|social[- ]media "
                     r"(?:posts?|data|users|content|discussions?)|google trends|search[- ]engine (?:queries|data)|"
                     r"online (?:forums?|posts?|reviews?|discussions?)|crowd-?sourced (?:data|reports?)|"
                     r"user-generated)\b", re.I)
_SURVEY = re.compile(r"\b(?:online survey|web-based survey|cross-sectional survey|questionnaire (?:was|were) "
                     r"(?:distributed|administered|sent)|survey (?:of|among) \w+|respondents?)\b", re.I)
_OPINION_TITLE = re.compile(r"^\s*(?:editorial|commentary|viewpoint|perspective|opinion|letter|reply|response to|"
                            r"in reply|comment on)\b|:\s*(?:a )?(?:commentary|viewpoint|perspective|editorial)\s*\.?$",
                            re.I)
_CROSS_SECTIONAL = re.compile(r"\bcross-sectional\b", re.I)
_OBS_TEXT = re.compile(r"\b(?:cohort|case-control|registry|retrospective|prospective(?:ly)? (?:followed|enrolled)|"
                       r"observational|real-world|claims data(?:base)?|target trial emulation)\b", re.I)
# This study randomised (not a mention of someone else's trial, such as "the RECOVERY trial provided data").
_RANDOM_TEXT = re.compile(r"\b(?:were|was|been|being) (?:randomly (?:assigned|allocated)|randomi[sz]ed)\b|"
                          r"\brandomi[sz]ed,? (?:\w+[- ])?(?:blind\w*|controlled|placebo|open-label|multicent\w*|"
                          r"pragmatic|parallel|crossover|clinical|phase|double|trial)\b|\brandomly assigned\b|"
                          r"\b(?:underwent|after) randomi[sz]ation\b|\brandomi[sz]ed (?:to|in a 1:1|1:1)\b|"
                          r"\bwe randomi[sz]ed\b", re.I)
_META_TEXT = re.compile(r"\bmeta-analys[ie]s\b|\bpooled analys[ie]s\b|\bsystematic review\b", re.I)
_POSTHOC = re.compile(r"\bpost[- ]?hoc\b|\bexploratory analys[ie]s\b|\bsecondary analys[ie]s\b", re.I)
_PRESPEC_SUB = re.compile(r"\bpre-?specified (?:subgroup|analys[ie]s)\b", re.I)
_PER_PROTOCOL = re.compile(r"\bper[- ]protocol\b|\bon-treatment analys[ie]s\b", re.I)
_UNCONTROLLED = re.compile(r"\b(?:case report|case series|single[- ]arm|uncontrolled|open-label extension|"
                           r"phase (?:1|i)\b)", re.I)
_PRECLINICAL = re.compile(r"\b(?:mice|mouse|murine|rats?|rodents?|xenografts?|in vitro|cell lines?|zebrafish|"
                          r"porcine model|animal model)\b", re.I)
_HUMAN = re.compile(r"\b(?:patients|participants|adults|children|women|men|people|subjects|volunteers)\b", re.I)

_SIGNALS = {
    "randomised": re.compile(r"\brandomi[sz]ed\b|\brandomly assigned\b|\brandomi[sz]ation\b|\brandomly allocated\b", re.I),
    "blinded_or_placebo": re.compile(r"\bdouble[- ]blind\w*|\btriple[- ]blind\w*|\bblinded\b|\bmasked\b|"
                                     r"\bplacebo[- ]controlled\b|\bplacebo\b", re.I),
    "registered": re.compile(r"\bNCT\d{8}\b|\bISRCTN\d+\b|\bChiCTR[-\w]+|\bEudraCT\b|\bACTRN\d+|\bCTRI/|\bDRKS\d+|"
                             r"\bJPRN|\bUMIN\d+|\bPROSPERO\b|\bCRD\d{6,}\b|ClinicalTrials\.gov", re.I),
    "prespecified_outcome": re.compile(r"\bpre-?specified\b|\bprimary (?:end ?point|outcome|efficacy outcome)\b", re.I),
    "interval_reported": re.compile(r"\b9[05]\s*%\s*(?:CI|confidence interval)|\bconfidence interval\b", re.I),
    "multicentre": re.compile(r"\bmulti-?cent(?:er|re)\b|\bmultinational\b|\b\d+\s+(?:sites|centers|centres|"
                              r"countries|hospitals)\b", re.I),
}
_N = re.compile(r"(?<![\w-])(\d{1,3}(?:[ ,\u202f\u2009]\d{3})+|\d+)\s+(?:[A-Za-z.-]+\s+){0,3}?(?:patients|participants|"
                r"adults|persons|people|subjects|women|men|children|individuals|veterans|respondents|physicians|"
                r"doctors|nurses|volunteers|smokers|infants|neonates)\b", re.I)
_N_EQ = re.compile(r"(?<![\w-])[nN]\s*=\s*(\d{1,3}(?:[ ,\u202f\u2009]\d{3})+|\d+)\b")
POPULARITY_KEYS = frozenset({"cited_by_count", "citation_count", "citations", "influential_citation_count",
                             "citationcount", "altmetric", "altmetric_score", "attention_score", "trending",
                             "trend_score", "popularity", "views", "downloads", "social_mentions", "tweets"})


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-Z\[(])", text or "") if s.strip()]


def _types(record: Mapping[str, Any]) -> list[str]:
    raw = record.get("publication_types") or record.get("article_types") or record.get("publication_type") or []
    if isinstance(raw, str):
        raw = [x.strip() for x in raw.split(";")]
    return [str(x) for x in raw if str(x).strip()]


def _text(record: Mapping[str, Any]) -> str:
    return str(record.get("full_text") or record.get("abstract") or record.get("text") or "")


def sample_size(text: str) -> int | None:
    best = None
    for rx in (_N, _N_EQ):
        for m in rx.finditer(text or ""):
            try:
                v = int(re.sub(r"[ ,\u202f\u2009]", "", m.group(1)))
            except ValueError:
                continue
            if 1 <= v <= 10_000_000 and (best is None or v > best):
                best = v
    return best


def classify_design(record: Mapping[str, Any]) -> dict[str, Any]:
    """Place a paper on the ladder. Returns tier, rank, weight, label and what it rests on."""
    title = str(record.get("title") or "")
    text = _text(record)
    both = f"{title} {text}"
    types = _types(record)
    basis = []
    tier = None
    # Opinion and online data first: these never count as research, whatever else the text says.
    if _OPINION_TITLE.search(title):
        tier, basis = "opinion", [f"title: {title[:80]}"]
    social = _SOCIAL.search(both)
    if tier is None and social and not _RANDOM_TEXT.search(both):
        tier, basis = "social_media", [f"text: {social.group(0)}"]
    for rx, kind in _TYPE_MAP:
        if tier is not None:
            break
        hit = next((t for t in types if rx.search(t)), None)
        if hit:
            basis.append(f"PubMed type: {hit}")
            if kind == "meta":
                tier = "meta_rct" if _RANDOM_TEXT.search(both) or re.search(r"\btrials?\b", both, re.I) else "meta_obs"
            elif kind == "opinion":
                tier = "opinion"
            else:
                tier = kind
    if tier is None:
        if _PRECLINICAL.search(both) and not _HUMAN.search(text):
            tier, basis = "preclinical", basis + ["text: animal or laboratory terms, no human participants"]
        elif _META_TEXT.search(both):
            tier = "meta_rct" if _RANDOM_TEXT.search(both) else "meta_obs"
            basis.append("text: meta-analysis or pooled analysis")
        elif _RANDOM_TEXT.search(both):
            tier, basis = "rct", basis + ["text: randomised"]
        elif _SURVEY.search(both):
            tier, basis = "survey", basis + [f"text: {_SURVEY.search(both).group(0)}"]
        elif _CROSS_SECTIONAL.search(both):
            tier, basis = "cross_sectional", basis + ["text: cross-sectional"]
        elif _OBS_TEXT.search(both):
            tier, basis = "observational", basis + [f"text: {_OBS_TEXT.search(both).group(0)}"]
        elif _UNCONTROLLED.search(both):
            tier, basis = "uncontrolled", basis + [f"text: {_UNCONTROLLED.search(both).group(0)}"]
        else:
            tier = "unknown"
    # Refinements that lower a randomised report: post hoc, per-protocol, uncontrolled extension, preclinical.
    if tier in ("rct", "meta_rct"):
        if _POSTHOC.search(both) and tier == "rct":
            tier, basis = "posthoc_subgroup", basis + [f"text: {_POSTHOC.search(both).group(0)}"]
        elif _PRESPEC_SUB.search(both) and tier == "rct":
            tier, basis = "prespecified_subgroup", basis + ["text: prespecified subgroup or analysis"]
        elif _PER_PROTOCOL.search(title):
            tier, basis = "per_protocol", basis + ["title: per-protocol"]
    if tier == "rct" and _SURVEY.search(title):
        tier, basis = "survey", basis + ["title: survey"]
    n = sample_size(text)
    if tier == "rct" and n is not None and n >= 1000:
        tier, basis = "rct_large", basis + [f"text: {n} participants"]
    rank, weight, label = LADDER[tier]
    return {"tier": tier, "rank": rank, "weight": weight, "label": label, "basis": basis, "sample_size": n,
            "research": tier not in NON_RESEARCH}


def quality_signals(record: Mapping[str, Any]) -> dict[str, Any]:
    """Risk-of-bias style signals from the abstract, each with the sentence that shows it."""
    sents = _sentences(_text(record))
    found = {}
    for name, rx in _SIGNALS.items():
        hit = next((s for s in sents if rx.search(s)), None)
        found[name] = {"present": hit is not None, "quote": hit[:300] if hit else None}
    n = sample_size(_text(record))
    found["sample_size"] = {"present": n is not None, "value": n}
    score = sum(v["present"] for k, v in found.items() if k != "sample_size") / len(_SIGNALS)
    return {"signals": found, "score": round(score, 3),
            "note": "Signals are read from the abstract; absence in an abstract is not proof of absence in the study."}


def integrity(record: Mapping[str, Any]) -> dict[str, Any]:
    """Retraction, concern, correction and update status from PubMed types and relations, OpenAlex and the title."""
    types = _types(record)
    rels = {str((r or {}).get("relation") or (r or {}).get("type") or "") for r in record.get("relations") or []
            if isinstance(r, Mapping)}
    title = str(record.get("title") or "")
    flags, basis = [], []
    if any(re.search(r"\bretracted publication\b", t, re.I) for t in types) or "RetractionIn" in rels \
            or record.get("is_retracted") is True or str(record.get("retraction_status") or "").lower() == "retracted" \
            or re.match(r"\s*\[?(?:retracted|withdrawn)\b", title, re.I):
        flags.append("retracted")
        basis.append("PubMed type or relation, OpenAlex flag, or title marks this paper as retracted or withdrawn")
    if any(re.search(r"\bretraction (?:of publication|notice)\b", t, re.I) for t in types) or "RetractionOf" in rels:
        flags.append("retraction_notice")
        basis.append("this record is the retraction notice, not research")
    if any(re.search(r"\bexpression of concern\b", t, re.I) for t in types) or "ExpressionOfConcernIn" in rels:
        flags.append("expression_of_concern")
        basis.append("an expression of concern is linked")
    if any(re.search(r"\bpublished erratum\b", t, re.I) for t in types) or "ErratumIn" in rels:
        flags.append("corrected")
        basis.append("a correction is linked; read the corrected version")
    if rels & {"UpdateIn", "RepublishedIn", "CorrectedandRepublishedIn", "RetractionAndRepublicationIn"}:
        flags.append("newer_version")
        basis.append("a newer or republished version is linked")
    if any(re.search(r"\bpreprint\b", t, re.I) for t in types) or record.get("is_preprint") is True:
        flags.append("preprint")
        basis.append("a preprint (for example medRxiv or bioRxiv): not peer reviewed")
    status = ("excluded" if {"retracted", "retraction_notice"} & set(flags) else
              "caution" if {"expression_of_concern", "newer_version", "preprint"} & set(flags) else
              "corrected" if "corrected" in flags else "no_flag")
    return {"status": status, "flags": flags, "basis": basis,
            "note": "No flag is not proof that no notice exists; it means none was found in the record."}


def strip_popularity(record: Mapping[str, Any]) -> dict[str, Any]:
    """Drop citation counts, altmetrics and trend scores so they can never sway ranking or a model."""
    return {k: v for k, v in record.items() if str(k).lower() not in POPULARITY_KEYS}


def profile(record: Mapping[str, Any]) -> dict[str, Any]:
    d = classify_design(record)
    q = quality_signals(record)
    i = integrity(record)
    # Weight used to weigh evidence: design x quality x integrity. Size enters contradiction weighting below.
    integ = {"excluded": 0.0, "caution": 0.5, "corrected": 0.9, "no_flag": 1.0}[i["status"]]
    weight = round(d["weight"] * (0.6 + 0.4 * q["score"]) * integ, 4)
    return {"schema_version": SCHEMA_VERSION, "design": d, "quality": q, "integrity": i, "evidence_weight": weight}


def _year(record: Mapping[str, Any]) -> int | None:
    y = record.get("year")
    d = record.get("publication_date")
    if y is None and isinstance(d, Mapping):
        y = d.get("year")
    try:
        return int(str(y)[:4]) if y else None
    except ValueError:
        return None


def size_factor(n: int | None) -> float:
    if not n:
        return 0.5
    return round(min(1.0, max(0.25, math.log10(n) / 4)), 3)


_SETTING = {
    "inpatient": re.compile(r"\b(?:hospitali[sz]ed|inpatients?|admitted to hospital|in hospital|intensive care|icu|"
                            r"critically ill)\b", re.I),
    "outpatient": re.compile(r"\b(?:outpatients?|ambulatory|community[- ]dwelling|non-?hospitali[sz]ed|"
                             r"not hospitali[sz]ed|primary care)\b", re.I),
}
_AGE = re.compile(r"\baged? (\d{2})\s*(?:to|-|–)\s*(\d{2,3})\b|\b(\d{2})\s*(?:to|-|–)\s*(\d{2,3}) years? (?:of age|old)\b"
                  r"|\baged? (?:>=|≥|at least|over|older than) ?(\d{2})\b|\b(\d{2}) years (?:or|and) older\b", re.I)


def population_signature(paper: Mapping[str, Any]) -> dict[str, Any]:
    """What an abstract's eligibility words say about who was studied: age limits, kidney-function limits and care
    setting (inpatient or outpatient). Used to check that two papers studied comparable patients."""
    from .evidence_appraisal import egfr_range, eligibility_text
    text = eligibility_text(str(paper.get("abstract") or paper.get("text") or "")) + " " + str(paper.get("title") or "")
    age = None
    m = _AGE.search(text)
    if m:
        g = m.groups()
        if g[0] or g[2]:
            age = (float(g[0] or g[2]), float(g[1] or g[3]))
        elif g[4] or g[5]:
            age = (float(g[4] or g[5]), None)
    eg = egfr_range(text)
    return {"age": age, "egfr": (eg["min"], eg["max"]) if (eg["min"] or eg["max"]) else None,
            "setting": sorted(k for k, rx in _SETTING.items() if rx.search(text))}


def _overlap(a: tuple | None, b: tuple | None) -> bool:
    if not a or not b:
        return True
    lo = max(x for x in (a[0], b[0]) if x is not None) if any(x is not None for x in (a[0], b[0])) else None
    his = [x for x in (a[1], b[1]) if x is not None]
    hi = min(his) if his else None
    return lo is None or hi is None or lo < hi


def comparable_populations(a: Mapping[str, Any] | None, b: Mapping[str, Any] | None) -> tuple[bool, str]:
    """False when stated limits cannot overlap or one paper is inpatient-only and the other outpatient-only."""
    if not a or not b:
        return True, "no population signature"
    if not _overlap(a.get("age"), b.get("age")):
        return False, f"age limits do not overlap ({a.get('age')} vs {b.get('age')})"
    if not _overlap(a.get("egfr"), b.get("egfr")):
        return False, f"kidney-function limits do not overlap ({a.get('egfr')} vs {b.get('egfr')})"
    sa_, sb = set(a.get("setting") or []), set(b.get("setting") or [])
    if len(sa_) == 1 and len(sb) == 1 and sa_ != sb:
        return False, f"different care settings ({next(iter(sa_))} vs {next(iter(sb))})"
    return True, "stated limits overlap"


def mark_superseded(items: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Label older claims that a newer, at-least-as-strong paper contradicts. Nothing is removed.

    ``items``: {paper_id, year, rank, sample_size, direction (increase/decrease/no_clear_difference), significant,
    population (optional, from ``population_signature``)}.
    A is superseded by B when B is newer, B's ladder rank is at least as strong, B is larger or strictly higher on
    the ladder, and their results conflict (opposite significant directions, or one significant and one not)."""
    out: dict[str, dict[str, Any]] = {}
    for a in items:
        for b in items:
            if a is b or not a.get("year") or not b.get("year") or b["year"] <= a["year"]:
                continue
            if b["rank"] > a["rank"]:
                continue
            bigger = (b.get("sample_size") or 0) >= 2 * (a.get("sample_size") or 1)
            if not (b["rank"] < a["rank"] or bigger):
                continue
            da, db = a.get("direction"), b.get("direction")
            sa_, sb = bool(a.get("significant")), bool(b.get("significant"))
            conflict = (sa_ and sb and da != db) or (sa_ != sb and da != db)
            if not conflict:
                continue
            # Same patients: a newer paper in another population (other ages, kidney function or care setting)
            # conflicts with the older one but does not supersede it.
            same, why_pop = comparable_populations(a.get("population"), b.get("population"))
            if not same:
                continue
            prev = out.get(a["paper_id"])
            if prev is None or b["rank"] < prev["by_rank"]:
                out[a["paper_id"]] = {"superseded_by": b["paper_id"], "by_rank": b["rank"],
                                      "reason": f"newer ({b['year']} vs {a['year']}), "
                                                f"{'higher on the design ladder' if b['rank'] < a['rank'] else 'larger'}"
                                                f", and its result ({db}{', significant' if sb else ''}) conflicts "
                                                f"with this one ({da}{', significant' if sa_ else ''})"}
    return out


def weigh_contradiction(statements: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Weigh each side of a disagreement by design, quality, integrity and size, not by count.

    ``statements``: {paper_id, direction, significant, evidence_weight, sample_size}. One weight per paper and
    direction, so a paper with many sentences does not count many times."""
    per: dict[tuple[str, str], float] = {}
    for s in statements:
        d = str(s.get("direction") or "")
        if d not in ("increase", "decrease", "no_clear_difference"):
            continue
        w = float(s.get("evidence_weight") or 0) * size_factor(s.get("sample_size"))
        if not s.get("significant") and d != "no_clear_difference":
            w *= 0.5
        key = (str(s.get("paper_id")), d)
        per[key] = max(per.get(key, 0.0), w)
    totals: dict[str, float] = {}
    counts: dict[str, int] = {}
    for (_, d), w in per.items():
        totals[d] = totals.get(d, 0.0) + w
        counts[d] = counts.get(d, 0) + 1
    total = sum(totals.values()) or 1.0
    shares = {d: round(w / total, 3) for d, w in totals.items()}
    lead = max(shares, key=shares.get) if shares else None
    return {"weights": {d: round(w, 4) for d, w in totals.items()}, "shares": shares, "paper_counts": counts,
            "leading_direction": lead, "leading_share": shares.get(lead) if lead else None,
            "note": "Each side is weighed by design rank, quality signals, integrity and sample size, not by the "
                    "number of papers."}
