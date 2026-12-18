"""Read every effect estimate in a paper and decide which one answers the proposition.

``proposition_evidence`` reads the one sentence a quote was taken from. Results are often split
across sentences ("Death occurred in 6.1% of the active arm and 6.0% of controls. The risk ratio
was 1.02 (95% CI 0.80 to 1.30)."), written in many number formats, and accompanied by crude,
adjusted, per-protocol, sensitivity or bias-corrected versions. This module reads all of them, so a
study's finding rests on its whole results section and not on one sentence.

Everything is read from the supplied text by fixed rules and kept as written, so each decision
can be checked against the source.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from .claim_scope_checks import entity_tokens

_NUM = r"[-−–+]?\d+(?:[.·]\d+)?"
_N = re.compile(_NUM)

# Measure labels. Abbreviations are case-sensitive so the word "or" is never an odds ratio.
_RATIO_LABEL = (r"(?i:(?:adjusted |crude |unadjusted |pooled |summary |sub-?distribution |cause-specific )?"
                r"(?:hazard|odds|risk|rate|incidence rate|relative risk|prevalence|ratio of means?|win)\s*ratios?|relative risks?|"
                r"relative hazards?|\brate ratio\b)|\ba?(?:HR|OR|RR|IRR|PR|sHR|csHR|RoM|RH)\b")
_DIFF_LABEL = (r"(?i:(?:adjusted |crude |mean |absolute |risk |standardi[sz]ed mean |between-group |net |weighted mean |"
               r"group |treatment )*differences?|absolute (?:risk )?(?:reductions?|increases?)|(?:regression )?coefficients?|"
               r"\bbeta\b|percentage[- ]point differences?)|\b(?:MD|SMD|ARD|ARR|ARI|RD|β)\b")
_LABEL = re.compile(rf"({_RATIO_LABEL})|({_DIFF_LABEL})")
# The value that belongs to a label: up to ~40 characters of words or punctuation, then a number.
_VALUE_AFTER = re.compile(rf"^(?:[^0-9−–+-]|(?<=[a-z])-(?=[a-z])){{0,80}}?(?:\d+-[a-z]+\s+[^0-9−–-]{{0,30}}?)?(?<![\w.])({_NUM})(?![\d.]\d|\d)(?!\s*(?:participants|patients|people|adults|children|years|weeks|days|months))(?![-‐][a-z])(?!\s*%\s*(?:CI|CrI|confidence|credible|uncertainty|UI)\b)")
# Interval forms: "95% CI 0.6 to 0.9", "95% confidence interval, 0.6 to 0.9", "(0.6-0.9)", "[0.6, 0.9]", "0.6–0.9".
_INTERVAL = re.compile(rf"(?:(?:\d{{2}}(?:\.\d)?\s*%\s*)?(?:CI|CrI|confidence interval|credible interval|uncertainty interval|UI)\s*"
                       rf"[,:=]?\s*(?:of\s+|from\s+)?)?[\[(]?\s*({_NUM})\s*%?\s*(?:to|–|—|-|,|;|and)\s*({_NUM})", re.I)
_P = re.compile(r"\b[pP]\s*(?:-?\s*values?)?\s*(?:for (?:trend|interaction)\s*)?(<=|>=|[<>=≤≥])\s*(0?[.·]\d+|1(?:\.0+)?)")
_P_INTERACTION = re.compile(r"\bp\s*[-_ ]?(?:for )?(?:interaction|int|heterogeneity|trend)\b", re.I)
_NOT_SIG = re.compile(r"\b(?:not (?:statistically )?significant(?:ly)?|non-?significant|did not (?:differ|reach (?:statistical )?significance)|"
                      r"no (?:statistically )?significant|was not significant|were not significant|no (?:clear |meaningful )?difference|"
                      r"similar (?:in|between|across) (?:the )?(?:two |both )?(?:groups|arms)|did not change significantly)\b", re.I)
_SIG = re.compile(r"\b(?:significantly (?:lower|higher|reduced|increased|fewer|more|less|greater|improved|worse|shorter|longer|decreased|raised)|"
                  r"statistically significant (?:reduction|increase|decrease|improvement|difference|benefit|harm))\b", re.I)
_POSTERIOR = re.compile(r"posterior probability[^.]{0,60}?(\d{1,3}(?:\.\d+)?)\s*%|probability of (?:benefit|harm)[^.]{0,30}?(\d{1,3}(?:\.\d+)?)\s*%", re.I)

# Kinds of estimate.
_TAGS = {
    "adjusted": re.compile(r"\b(?:after adjust\w*|adjusted|multivariable|fully adjusted|propensity|weighted|calendar[- ]time|"
                           r"accounting for clustering|cluster[- ]adjusted|mixed[- ]effects)\b", re.I),
    "crude": re.compile(r"\b(?:crude|unadjusted|before adjust\w*|naive|age-adjusted only|minimally adjusted|"
                        r"ignor\w* (?:the )?clustering|without accounting for)\b", re.I),
    "per_protocol": re.compile(r"\bper[- ]protocol|\bas[- ]treated|\bcompleters?\b|\bon[- ]treatment\b", re.I),
    "itt": re.compile(r"\bintention[- ]to[- ]treat|\bITT\b|\bas randomi[sz]ed\b|\bprimary analysis\b", re.I),
    "primary": re.compile(r"\bprimary (?:\w+ )?(?:outcome|end ?points?|analysis|estimate)\b", re.I),
    "secondary": re.compile(r"\bsecondary (?:\w+ )?(?:outcomes?|end ?points?|analys[ie]s)\b|\bexploratory\b", re.I),
    "subgroup": re.compile(r"\bsub-?groups?\b|\bamong (?:those|participants|patients|women|men|children|adults) (?:aged|with|who)|"
                           r"\bin the subset\b|\bstratified\b|\bpost[- ]?hoc\b", re.I),
    "robustness": re.compile(r"\b(?:sensitivity analys[ie]s|trim[- ]and[- ]fill|small[- ]study|publication bias|bias[- ]adjusted|"
                             r"after excluding|excluding (?:trials|studies)|restricted to (?:trials|studies)|low risk of bias|"
                             r"largest (?:trial|study)|high[- ]quality (?:trials|studies)|negative control)\b", re.I),
    "interim": re.compile(r"\binterim\b|\bstopped early\b", re.I),
}
_INVERSE = re.compile(r"\b(?:free (?:of|from)|without (?:a |any )?|event-free|\w+[- ]free\b|remained free|avoided|alive|"
                      r"survival|surviv\w+|failure to|not (?:achiev|reach|attain|maintain)\w*|non-?(?:response|adherence|remission|healing)|"
                      r"for not)\b", re.I)
_ADJUSTMENT_CLAUSE = re.compile(r"\b(?:after |with )?(?:adjust\w*|controlling|accounting|weighted|matched|stratified)\s+(?:for|by|on)\s+"
                                r"[^.;()]*?(?:,\s*(?=(?:the|an?|this|it|we|there)\b)|(?=[.;(])|$)", re.I)
# A change with its interval but no measure name: "increased by 2.1% (95% CI 1.2 to 3.0)", "2.4 more ventilator-free days (1.5 to 3.3)".
_BARE_CHANGE = re.compile(rf"\b(?:(increas\w*|ros[ei]n?|improv\w*|gain\w*|higher|greater|more)|(decreas\w*|reduc\w*|fell|fallen|declin\w*|lower|fewer|less))"
                          rf"\s+(?:\w+\s+){{0,2}}?by\s+({_NUM})|({_NUM})\s*%?\s*(?:\w+\s+)?(?:(more|higher|greater|longer)|(fewer|lower|less|shorter))\b", re.I)
_LOW_CERTAINTY = re.compile(r"\b(?:certainty|quality) of (?:the )?evidence (?:was )?(?:judged |rated |graded |assessed )?(?:as )?(?:low|very low)\b|"
                            r"\b(?:low|very low)[- ](?:certainty|quality) evidence\b|\bjudged the certainty[^.]{0,30}\b(?:low|very low)\b", re.I)
_STAT_WORDS = frozenset({"score", "scores", "scor", "value", "values", "valu", "points", "total", "median", "hazard", "odds", "risk", "rate", "ratio", "differ", "difference", "mean", "adjust", "adjusted", "crude",
                         "estimate", "ci", "confidence", "interval", "absolute", "relative", "pool", "pooled", "overall",
                         "primary", "secondary", "outcome", "analysi", "analysis", "model", "effect", "group", "arm", "control",
                         "placebo", "active", "treatment", "intervention", "participant", "patient", "year", "month", "week",
                         "day", "baseline", "follow", "follow-up", "end", "point", "endpoint", "per", "unadjust", "summary",
                         "incidence", "versus", "vs", "between", "all", "cause", "standard", "usual", "care", "exposed",
                         "unexposed", "user", "non-user", "allocated", "assigned", "receiving", "random", "trial", "study",
                         "corresponding", "associated", "association", "reduction", "increase", "decrease", "change",
                         "probability", "posterior", "significant", "statistically", "similar", "lower", "higher", "number",
                         "event", "events", "person-year", "per", "proportion", "percentage", "comparison", "comparator",
                         "trim", "fill", "adjustment", "gave", "funnel", "sensitivity", "largest", "excluding", "restricted",
                         "high-quality", "quality", "bias", "low", "certainty", "evidence", "result", "results", "finding",
                         "corresponding", "found", "rate", "rates", "risk", "absolute", "relative", "intention-to-treat",
                         "per-protocol", "protocol", "intention", "multivariable", "propensity", "weighted", "score",
                         "matched", "unweighted", "cluster", "clustering", "accounting", "fixed", "random-effects",
                         "pooled", "meta-analysis", "review", "trials", "studies", "included", "the", "this", "that",
                         "versu", "intervention", "active", "placebo", "control", "sham", "usual"})


def _f(raw: str) -> float:
    return float(raw.replace("−", "-").replace("–", "-").replace("·", "."))


def sentences(text: str) -> list[str]:
    text = " ".join(str(text or "").split())
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(\[])|(?<=:)\s+(?=[A-Z])", text)
    return [p for p in parts if p.strip()]


def read_estimates(sentence: str) -> list[dict[str, Any]]:
    """Effect estimates in one sentence, each with its scale, value, interval, p-value and significance."""
    text = " ".join(sentence.split())
    out = []
    for m in _LABEL.finditer(text):
        rest = text[m.end(): m.end() + 140]
        v = _VALUE_AFTER.search(rest)
        if not v:
            continue
        scale = "ratio" if m.group(1) else "difference"
        value = _f(v.group(1))
        after = rest[v.end():]
        after = re.split(rf"(?=;\s*(?:and\s+)?(?:the\s+)?(?:{_RATIO_LABEL}|{_DIFF_LABEL}))", after)[0][:110]
        ci = _INTERVAL.search(after)
        low = high = None
        if ci and ci.start() < 60:
            low, high = sorted((_f(ci.group(1)), _f(ci.group(2))))
            if not low <= value <= high:  # "0.6-0.9" that is a range of something else
                low = high = None
        p = _P.search(after[:80])
        null = 1.0 if scale == "ratio" else 0.0
        if scale == "ratio" and value <= 0:
            continue
        significant = None
        if low is not None:
            significant = not (low <= null <= high)
            if low == null or high == null:
                significant = False  # an interval touching no effect is not a clear effect
        elif p and not _P_INTERACTION.search(after[:p.start() + 10]):
            op, pv = p.group(1), _f(p.group(2))
            significant = pv < 0.05 if op in {"=", "<", "<=", "≤"} and not (op == "=" and pv >= 0.05) else False
            if op in {">", ">=", "≥"}:
                significant = False
        direction = "none" if value == null else "increase" if value > null else "decrease"
        if scale == "difference" and value > 0 and re.search(r"reduc|decreas", m.group(0), re.I):
            direction = "decrease"  # "absolute risk reduction of 2.8 points" is a fall
        out.append({"label": m.group(0), "scale": scale, "value": value, "low": low, "high": high,
                    "p": p.group(0) if p else None, "significant": significant, "direction": direction,
                    "start": m.start(), "end": m.end() + v.end()})
    if not out:
        for m in _BARE_CHANGE.finditer(text):
            after = text[m.end(): m.end() + 110]
            ci = re.match(rf"^[^()\[\]]{{0,70}}?[\[(]\s*(?:\d{{2}}\s*%\s*(?:CI|confidence interval)[,:]?\s*)?({_NUM})\s*%?\s*(?:to|–|-|,)\s*({_NUM})", after, re.I)
            if not ci:
                continue
            value = _f(m.group(3) or m.group(4))
            low, high = sorted((_f(ci.group(1)), _f(ci.group(2))))
            sign = 1 if (m.group(1) or m.group(5)) else -1
            out.append({"label": m.group(0), "scale": "difference", "value": sign * abs(value), "low": low * (1 if sign > 0 else -1) if False else low,
                        "high": high, "p": None, "significant": not (low <= 0.0 <= high), "direction": "increase" if sign > 0 else "decrease",
                        "start": m.start(), "end": m.end(), "unlabelled": True})
    return out


_LIST_HEAD = re.compile(rf"({_RATIO_LABEL})[^:]{{0,120}}:\s*$")
_LIST_ITEM = re.compile(rf"(?:^|;\s*|,\s*and\s+|;\s*and\s+)([A-Za-z][\w -]{{0,60}}?),\s*({_NUM})\s*[\[(]\s*({_NUM})\s*(?:to|–|—|-|,)\s*({_NUM})\s*[\])]")


def listed_estimates(head: str, sentence: str) -> list[dict[str, Any]]:
    """Ratios listed one outcome at a time after a heading sentence.

    "Estimated hazard ratios (95% CIs) were as follows:" then "CHD, 1.29 (1.02-1.63) with 286 cases;
    breast cancer, 1.26 (1.00-1.59) ...". Each item keeps the outcome name it was listed under.
    """
    head = " ".join(head.split())
    if not _LIST_HEAD.search(head):
        return []
    out = []
    for m in _LIST_ITEM.finditer(" ".join(sentence.split())):
        value, low, high = _f(m.group(2)), *sorted((_f(m.group(3)), _f(m.group(4))))
        if value <= 0 or not low <= value <= high:
            continue
        significant = not (low <= 1.0 <= high) and low != 1.0 and high != 1.0
        out.append({"name": m.group(1).strip(), "label": _LIST_HEAD.search(head).group(1), "scale": "ratio", "value": value,
                    "low": low, "high": high, "p": None, "significant": significant,
                    "direction": "none" if value == 1.0 else "increase" if value > 1.0 else "decrease"})
    return out


def sentence_significance(sentence: str) -> bool | None:
    """Significance from words alone ("did not differ significantly", "significantly lower")."""
    if _NOT_SIG.search(sentence):
        return False
    if _SIG.search(sentence):
        return True
    m = _POSTERIOR.search(sentence)
    if m:
        prob = float(m.group(1) or m.group(2))
        return True if prob >= 95 else None
    return None


def tags(sentence: str) -> list[str]:
    return sorted(k for k, rx in _TAGS.items() if rx.search(sentence))


def inverse_wording(sentence: str, outcome: str) -> bool:
    """The sentence counts the opposite of the outcome ("free of relapse", "survival", "failure to breastfeed")."""
    m = _INVERSE.search(sentence)
    if not m:
        return False
    if _INVERSE.search(outcome):
        return False
    word = m.group(0).lower()
    if "surviv" in word or word == "alive":
        return bool(entity_tokens(outcome) & {"death", "mortality", "die", "dy"})
    return True


_TIME_WORDS = frozenset({"week", "month", "year", "day", "annual", "follow-up", "end", "time", "point", "period", "rate", "number"})


def _fuzzy(tok: str) -> str:
    return tok[:5] if len(tok) > 5 else tok


def coverage(phrase: str, text: str) -> float:
    """Share of a phrase's content words found in the text, matching on the first five letters ("annualised" for "annual")."""
    words = lambda t: {_fuzzy(w) for w in re.findall(r"[a-z][a-z0-9-]*", t.lower()) if len(w) > 2} | {_fuzzy(w) for w in entity_tokens(t)}
    want = {_fuzzy(w) for w in entity_tokens(phrase) if w not in _TIME_WORDS}
    if not want:
        return 0.0
    return len(want & words(text)) / len(want)


def outcome_relation(sentence: str, proposition: Mapping[str, Any]) -> str:
    """``named`` when the sentence names the outcome, ``other`` when it names a different one, else ``unnamed``."""
    from .proposition_evidence import _entity_match
    outcome = str(proposition.get("outcome") or "")
    rel = _entity_match(outcome, sentence)
    if rel in {"match", "partial"} or coverage(outcome, sentence) >= 0.5:
        return "named"
    want = entity_tokens(outcome)
    roles = " ".join(str(proposition.get(k) or "") for k in ("exposure", "comparator", "population"))
    skip = entity_tokens(roles) | {w for w in re.findall(r"[a-z][a-z0-9-]*", roles.lower())}
    skip_fuzzy = {_fuzzy(w) for w in skip}
    # The phrase the estimate is "for" or "of", or the subject before the verb.
    sentence = _ADJUSTMENT_CLAUSE.sub(" ", sentence)
    phrases = re.findall(r"\b(?:for|of|on)\s+((?:[a-z][\w-]*\s+){0,4}[a-z][\w-]*)\s+(?:was|were|is|are|had|showed|did|in|with|\(|,)", sentence, re.I)
    phrases += re.findall(r"\b(?:outcome|end ?point|measure)s? (?:was|were|is|are) (?:the |a )?([^,.;(]+)", sentence, re.I)
    split = re.split(r"\b(?:was|were|did|occurred|had|showed|differed|fell|rose|increased|decreased)\b", sentence, maxsplit=1)
    if len(split) == 2:
        phrases.append(split[0])
    for ph in phrases:
        toks = {t for t in entity_tokens(ph) if t not in _STAT_WORDS and not re.fullmatch(r"[\d.%-]+", t)
                and _fuzzy(t) not in skip_fuzzy} - skip
        if toks and not toks & want:
            return "other"
    return "unnamed"


def paper_estimates(text: str, proposition: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Every estimate in the paper, with its sentence index, outcome relation, kind and significance."""
    rows = []
    sents = sentences(text)
    for i, s in enumerate(sents):
        ests = read_estimates(s)
        word_sig = sentence_significance(s)
        if not ests and word_sig is None:
            continue
        rows.append({"index": i, "sentence": s, "estimates": ests, "word_significance": word_sig,
                     "outcome": outcome_relation(s, proposition), "tags": tags(s),
                     "inverse_wording": inverse_wording(s, str(proposition.get("outcome") or ""))})
    return rows


def _significance(row: Mapping[str, Any]) -> bool | None:
    sigs = [e["significant"] for e in row["estimates"] if e["significant"] is not None]
    if sigs:
        return sigs[0]
    return row["word_significance"]


def finding_statistics(text: str, quote: str, proposition: Mapping[str, Any]) -> dict[str, Any]:
    """The estimate that belongs to a quoted finding, and checks from the rest of the paper.

    The governing estimate is taken, in order, from the quoted sentence, then the next two sentences
    unless they name another outcome, then any sentence naming the outcome. Among candidates, an
    intention-to-treat or primary estimate is preferred to a per-protocol one, an adjusted one to a
    crude one, and a main one to a subgroup, secondary or sensitivity one.
    """
    sents = sentences(text)
    qnorm = " ".join(str(quote or "").split())
    qi = next((i for i, s in enumerate(sents) if qnorm and (qnorm in s or s in qnorm)), None)
    rows = paper_estimates(text, proposition)
    if qi is None:
        cands = [r for r in rows if r["outcome"] == "named"]
    else:
        cands = [r for r in rows if r["index"] == qi or (qi < r["index"] <= qi + 2 and r["outcome"] != "other")
                 or r["outcome"] == "named"]
    cands = [r for r in cands if _significance(r) is not None or r["estimates"]]

    def rank(r):
        t = set(r["tags"])
        return (("robustness" in t) or ("subgroup" in t) or ("secondary" in t and "primary" not in t),
                "per_protocol" in t and "itt" not in t, "crude" in t and "adjusted" not in t,
                r["outcome"] != "named" and r["index"] != qi, abs(r["index"] - (qi or 0)))
    cands.sort(key=rank)
    main = cands[0] if cands else None
    out: dict[str, Any] = {"main": None, "significant": None, "estimate_direction": None, "checks": []}
    if not main:
        return out
    out["main"] = {k: main[k] for k in ("index", "sentence", "tags", "outcome")}
    out["significant"] = _significance(main)
    ests = [e for e in main["estimates"] if e["direction"] in {"increase", "decrease", "none"}]
    if ests:
        e = ests[0]
        out["estimate"] = {k: e[k] for k in ("label", "scale", "value", "low", "high", "p", "significant", "direction")}
        if e.get("unlabelled"):
            out["estimate"]["unlabelled"] = True
        out["estimate_direction"] = e["direction"]
        out["inverse_wording"] = main["inverse_wording"]
    # Checks from other estimates of the same outcome: a crude estimate reversed by adjustment, a null
    # sensitivity or bias-corrected estimate, a null intention-to-treat estimate behind a per-protocol one.
    if _LOW_CERTAINTY.search(" ".join(sents)):
        out["checks"].append("low_certainty_of_evidence")
    for r in rows:
        if r is main or r["outcome"] == "other":
            continue
        t = set(r["tags"])
        sig = _significance(r)
        if "robustness" in t and sig is False and out["significant"]:
            out["checks"].append("robustness_estimate_null")
        if "itt" in t and sig is False and "per_protocol" in main["tags"]:
            out["checks"].append("itt_estimate_null")
    return out


_ABBREVIATION = re.compile(r"\(([A-Z][A-Za-z0-9]{1,7})[;,)]")
_ABSENCE_ALIAS = re.compile(r"\b(?:not|no|without|failure to (?:achieve|reach)|failing to (?:achieve|reach))\s+(?:in\s+|achieving\s+|reaching\s+)?"
                            r"([A-Za-z][\w -]{2,60}?)\s*\((?:i\.e\.,?\s*)?([a-z][a-z -]{2,40}?)\)", re.I)


def aliases(text: str) -> list[dict[str, Any]]:
    """Short names a paper defines for longer phrases.

    ``coronary heart disease (CHD)`` gives CHD for the phrase; ``patients NOT in clinical remission
    (treatment failure)`` gives "treatment failure" for the absence of clinical remission.
    """
    out: list[dict[str, Any]] = []
    for m in _ABBREVIATION.finditer(text):
        abbr = m.group(1)
        letters = [c.lower() for c in abbr if c.isupper()]
        before = re.findall(r"[A-Za-z][\w-]*", text[max(0, m.start() - 120):m.start()])
        stop = {"of", "and", "the", "on", "in", "for", "with", "to"}
        for n in range(1, min(len(before), len(letters) + 3) + 1):
            words = before[-n:]
            initials = [w[0].lower() for w in words if w.lower() not in stop]
            # "surgical-site infection (SSI)": each part of a hyphenated word may give a letter
            parts = [p[0].lower() for w in words if w.lower() not in stop for p in w.split("-") if p]
            if n >= len(letters) and initials == letters or parts == letters:
                out.append({"alias": abbr, "phrase": " ".join(words), "absence": False})
                break
    for m in _ABSENCE_ALIAS.finditer(text):
        out.append({"alias": m.group(2).strip(), "phrase": m.group(1).strip(), "absence": True})
    return out


def primary_outcome_aliases(text: str) -> list[dict[str, Any]]:
    """"The primary outcome was first hospitalisation for heart failure ... A primary-outcome event occurred in ...":
    later mentions of the primary outcome stand for the phrase that defined it."""
    defined = _PRIMARY_DEFINED.search(text)
    if not defined:
        return []
    return [{"alias": alias, "phrase": defined.group(2).strip(), "absence": False}
            for alias in ("primary-outcome", "primary outcome", "primary endpoint", "primary end point", "primary end-point")]


_PRIMARY_DEFINED = re.compile(r"\b(?:the\s+)?(primary\s+(?:efficacy\s+)?(?:outcome|end[- ]?point))\s+(?:was|were|is)\s+(?:the\s+|an?\s+)?"
                              r"([a-z][^.;:]{3,120}?)(?=,\s|\.\s|\.$|;|\s+\(|$)", re.I)


def expand(sentence: str, defined: list[dict[str, Any]]) -> str:
    """The sentence with each defined short name replaced by its phrase (for matching only, never for quoting)."""
    for a in defined:
        if a["absence"]:
            continue
        sentence = re.sub(r"\b" + re.escape(a["alias"]) + r"\b", a["phrase"], sentence)
    return sentence


def names_absence(sentence: str, outcome: str, defined: list[dict[str, Any]]) -> bool:
    """The sentence uses a short name the paper defined as the absence of the outcome."""
    return any(a["absence"] and re.search(r"\b" + re.escape(a["alias"]) + r"\b", sentence, re.I) and coverage(outcome, a["phrase"]) >= 0.6
               for a in defined)
