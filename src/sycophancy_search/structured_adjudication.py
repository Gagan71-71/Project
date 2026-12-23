"""Adjudication over structured readings: weigh several sources for one proposition, by fixed rules.

Each source is read with :mod:`structured_evidence` (paper tree, linked retrieval, effect parsing and
the gate). This module then decides what the set of readings shows. It never adds a reading: every
verdict that is not an abstention rests on quoted sentences that passed the gate, and every rule below
uses only what was read from the sources (their stated design, numbers, populations, doses, times).

The rules follow the methods a careful reviewer uses, written so each one can be checked:

* **Who got what.** A source is about the proposition only if its studied arm is the proposition's
  exposure ("dorvalimide" is not "corvalimide"), its outcome is the proposition's outcome (a source that
  says "hospitalisation was not reported" says nothing about hospitalisation), and its population, dose
  and time point do not conflict with the proposition's.
* **Design hierarchy.** Randomised evidence decides causal questions when there is any. Observational
  evidence alone can show an association, never an effect. Animal, single-arm and phase 1 work does
  not count as evidence on the clinical outcome. Post-hoc subgroups and per-protocol analyses are
  exploratory and never decide the verdict on their own.
* **Absence of evidence is not evidence of absence.** A null result refutes an effect only when the
  study was randomised and its confidence interval sits inside a prespecified margin (an equivalence
  margin, a minimal important difference, or the effect it was powered to detect). Otherwise a null
  is "no clear difference" and the question stays open.
* **Null versus positive.** A null whose interval includes the positive estimate does not contradict it;
  a null whose interval excludes it does.
* **Context before contradiction.** Results that differ between sources that differ in population,
  setting, dose or time point show a context-dependent effect, not a contradiction. Overlapping cohorts
  are one piece of evidence, not two. Crude against adjusted, or intention-to-treat against
  per-protocol, is a methodological disagreement.
* **Reverse causation.** An association whose source says the outcome came first, or that the timing
  is unknown, shows no direction of effect.

Nothing here calls a language model or the network.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from . import structured_evidence as se

SCHEMA_VERSION = "structured-adjudication-v3"

RANDOMISED = ("rct", "meta_rct", "prespecified_subgroup")
EXPLORATORY = ("posthoc_subgroup", "per_protocol")
NOT_CLINICAL = ("preclinical", "uncontrolled")

_PRECLINICAL = re.compile(r"\b(?:mouse|mice|murine|rats?|xenograft|in vitro|animal|cell lines?)\b", re.I)
_UNCONTROLLED = re.compile(r"\b(?:phase (?:1|i)\b|single[- ]arm|uncontrolled|dose[- ]escalation|case series)", re.I)
_POSTHOC = re.compile(r"\bpost[- ]?hoc\b|\bnot prespecified\b|\bnot pre-specified\b", re.I)
_PRESPEC_SUB = re.compile(r"\bpre-?specified subgroup\b", re.I)
_PRESPEC_ANALYSIS = re.compile(r"\bpre-?specified\s+(?:[\w-]+\s+){0,2}?(?:subgroups?|analys[ie]s)\b", re.I)
_PER_PROTOCOL = re.compile(r"\bper[- ]protocol\b", re.I)
_META = re.compile(r"\bmeta-analys[ie]s\b|\bpooled\b|\bsystematic review\b", re.I)
_RANDOM = re.compile(r"\brandomi[sz]\w*|\btrial\b", re.I)
_NONRANDOM = re.compile(r"\bnon-?randomi[sz]\w*", re.I)
_OBS = re.compile(r"\b(?:cohort|case-control|cross-sectional|survey|observational|registry|ecological)\b", re.I)
_ITT = re.compile(r"\bintention[- ]to[- ]treat\b|\bITT\b", re.I)
_UNADJ = re.compile(r"\bunadjusted\b|\bcrude\b", re.I)
_ADJ = re.compile(r"\b(?:multivariable|multivariate)?-?\s*adjusted\b|\bafter adjustment\b", re.I)

_REVERSE = re.compile(r"\breverse caus\w*|\bbecause of (?:existing|prior|their|pre-existing)\b|\bdue to (?:existing|prior|pre-existing)\b|"
                      r"\bpredicted (?:a )?later (?:increase|use|uptake)\b|\btiming\b[^.]{0,60}\bnot (?:recorded|known|measured)\b|"
                      r"\bpreceded\b[^.]{0,30}\b(?:use|exposure)\b|"
                      # confounding by indication: exposure given because the outcome was coming
                      r"\b(?:requested|given|started|offered|initiated|prescribed|ordered|referred)\b[^.]{0,30}\b(?:after|following|"
                      r"because of|in response to)\s+(?:a\s+|clinical\s+|the\s+)?(?:deterioration|worsening|decline|symptoms)\b|"
                      r"\bwhen death was (?:anticipated|expected|imminent)\b", re.I)
_BIAS = re.compile(r"\bhigh risk of bias\b|\bpublication bias\b|\bfunnel[- ]plot asymmetry\b|\bsmall[- ]study effects?\b", re.I)
_UNDERPOWERED = re.compile(r"\bpilot\b|\bnot (?:adequately |sufficiently )?powered\b|\bunderpowered\b|\bfeasibility\b", re.I)
_NO_MARGIN = re.compile(r"\bno (?:equivalence |non-inferiority )?margin\b", re.I)
_MARGIN = re.compile(r"(?:equivalence margin|non-inferiority margin|margin|minimal (?:clinically )?important difference|MCID|\bMID\b|"
                     r"smallest (?:clinically )?(?:important|worthwhile|meaningful) (?:difference|effect))[^.;]{0,40}?(?:of|was|is|=|±)\s*(?:plus or minus\s*|±\s*)?"
                     r"(?P<m>\d+(?:\.\d+)?)", re.I)
# "A difference of 1.0 day was prespecified as the smallest important effect": the number comes first.
_MARGIN_BEFORE = re.compile(r"(?:difference|change|effect|reduction)\s+of\s+(?P<m>\d+(?:\.\d+)?)[^.;]{0,40}?\bpre-?specified\s+as\s+"
                            r"the\s+(?:smallest|minimal|minimum)\s+(?:clinically\s+)?(?:important|worthwhile|meaningful)\s+"
                            r"(?:effect|difference)\b|"
                            r"\bpre-?specified\s+(?:a\s+)?(?:reduction|difference|change|increase)\s+of\s+(?P<m2>\d+(?:\.\d+)?)\s*(?!%)"
                            r"(?:percentage\s+points?|points?|days?|units?)?[^.;%]{0,30}?\bas\s+the\s+(?:smallest|minimal|minimum)\s+"
                            r"(?:clinically\s+)?(?:important|worthwhile|meaningful)\s+(?:effect|difference)\b", re.I)
# "a 15% relative reduction ... as the smallest clinically important effect": a margin on a ratio
_RATIO_MARGIN = re.compile(r"\b(?P<m>\d+(?:\.\d+)?)\s*%\s*(?:relative\s+)?(?:reduction|decrease|increase|lower risk)[^.;]{0,130}?"
                           r"\b(?:as\s+the\s+|as\s+a\s+)?(?:smallest|minimal|minimum)\s+(?:clinically\s+)?(?:important|worthwhile|meaningful)\s+"
                           r"(?:effect|difference)\b", re.I)
_POWER = re.compile(r"(?<!not )(?:power(?:ed)?|designed)\s+to\s+detect\s+(?:a |an )?(?:difference of\s+)?(?P<m>\d+(?:\.\d+)?)\s*"
                    r"(?P<pct>%|percent)?\s*(?:[a-zA-Z]+\s+)?(?P<kind>reduction|difference|increase|decrease|lower|fewer)?", re.I)
_INTERACTION = re.compile(r"\binteraction\b[^.;]{0,30}?p\s*(?P<op>[<=≤])\s*(?P<v>0?\.\d+)|"
                          r"\bp\s+for\s+interaction\s*(?P<op2>[<=≤])\s*(?P<v2>0?\.\d+)", re.I)
_SAME_STUDY = re.compile(r"\b(?:in|from|of|using data from) the same\b[^.]{0,40}\b(?:trial|study|cohort)\b", re.I)
_SAME_ARM = re.compile(r"\bthe same (?:home[- ]visit |training |exercise )?(?:programme|program|intervention|drug|treatment|regimen|device|"
                       r"course|supplement|therapy)\b", re.I)
_RCT_RISK = (("open-label or unblinded with a self-rated outcome",
              re.compile(r"(?=.*\b(?:open-label|without blinding|unblinded|not blinded)\b)(?=.*\b(?:self-rated|self-reported|patient-reported)\b)",
                         re.I | re.S)),
             ("only completers analysed", re.compile(r"\bonly completers\b|\bcompleters? only\b|\bcomplete-case\b", re.I)),
             ("large loss to follow-up", re.compile(r"\((?:[2-9]\d)%\)\s+dropped out|\b(?:[2-9]\d)% (?:dropped out|were lost|loss)", re.I)))
# Protections a randomised report has to state before its result is called causal. Wording only: a stated protection
# is not checked, and a protection the report does not mention counts as absent.
_PROTECTIONS = {
    "outcome assessment blinded or objective": re.compile(
        r"\b(?:double|triple|single|assessor|outcome[- ]assessor)[- ]?(?:blind|mask)\w*|\bblinded\b|\bmasked\b|\bplacebo\b|\bsham\b|"
        r"\bobjective(?:ly)?\b|\bunaware of (?:the )?(?:allocation|assignment|group|treatment)", re.I),
    "analysis by assigned group": re.compile(r"\bintention[- ]to[- ]treat\b|\bITT\b|\bas randomi[sz]ed\b|"
                                             r"\ball randomi[sz]ed\b|\bby (?:randomi[sz]ed|assigned) group\b", re.I),
    "concealed allocation": re.compile(r"\bconceal\w*|\bcentral(?:ly)?[- ]randomi[sz]\w*|\bsealed\b[^.]{0,30}\benvelopes?\b|"
                                       r"\bcomputer[- ]generated\b", re.I),
}
# Machine-learning papers have no allocation or blinding to state, so they have their own three safeguards. These
# are a chosen starting set, not an established standard.
_ML_PROTECTIONS = {
    "a control or baseline comparison": re.compile(
        r"\bcontrols?\b|\bcontrolled\b|\bbaselines?\b|\bsham\b|\brandom(?:ly (?:chosen|selected|ablated))?[- ]"
        r"(?:ablations?|heads?|directions?|vectors?|features?|neurons?)\b|\brandomly (?:chosen|selected|ablated)\b", re.I),
    "repeated runs or several models": re.compile(
        r"\bseeds?\b|\b(?:two|three|four|five|six|seven|eight|nine|ten|several|multiple|[2-9]|\d{2})\s+(?:[\w-]+\s+){0,2}?"
        r"(?:models|runs|datasets)\b|\bconfidence intervals?\b|\bstandard (?:deviations?|errors?)\b", re.I),
    "held-out or unseen evaluation data": re.compile(
        r"\bheld[- ]out\b|\btest (?:set|split)\b|\bout[- ]of[- ]distribution\b|\bunseen\b", re.I),
}
_ML_TEXT = re.compile(r"\blanguage models?\b|\bLLMs?\b|\bneural\b|\btransformer\b|\battention heads?\b|\bfine[- ]tun\w+|"
                      r"\bactivation (?:patching|steering)\b|\bmachine learning\b", re.I)
_CLINICAL_TEXT = re.compile(r"\bpatients?\b|\bparticipants?\b|\badults?\b|\bchildren\b|\bclinical\b|\bplacebo\b|"
                            r"\bhospital\w*|\bmg\b", re.I)
# A safeguard named inside a clause that denies or doubts it is not stated.
_DENIED = re.compile(r"\bno\b|\bnot\b|\bwithout\b|\black\w*|\binadequate\w*|\bunclear\b|\bbroken\b|\bneither\b|"
                     r"\bunblinded\b|\bopen[- ]label\b|\bfail\w*|\baware\b", re.I)


def _safeguards(texts_are_ml: bool) -> Mapping[str, "re.Pattern[str]"]:
    return _ML_PROTECTIONS if texts_are_ml else _PROTECTIONS


def is_machine_learning(text: str) -> bool:
    """Only clearly non-clinical model research counts; anything else is held to the clinical safeguards."""
    return bool(_ML_TEXT.search(text)) and not _CLINICAL_TEXT.search(text)


def stated_protections(text: str, *, machine_learning: bool = False) -> list[str]:
    """Which of the three safeguards a report states, clause by clause."""
    clauses = [c for c in re.split(r"(?<!\d)\.|\.(?!\d)|[;,]|\bbut\b|\n", text or "") if not _DENIED.search(c)]
    return [name for name, rx in _safeguards(machine_learning).items() if any(rx.search(c) for c in clauses)]


def missing_protections(texts: Sequence[str]) -> list[str]:
    """Safeguards not stated by the best-documented of ``texts``; empty when one report states all three.

    With no text to read, all are missing."""
    ml = bool(texts) and all(is_machine_learning(t) for t in texts)
    best = max((stated_protections(t, machine_learning=ml) for t in texts), key=len, default=[])
    return [name for name in _safeguards(ml) if name not in best]


_NEGATED_SENT = re.compile(r"\bexcluded\b|\bnot (?:studied|included|enrolled|eligible)\b|\bno [\w\s-]{0,30}(?:were|was) (?:included|enrolled)\b|"
                           r"\bineligible\b|\bexclusion\b", re.I)
_OUTCOME_ABSENT = re.compile(r"(?P<subj>[^.;]{2,80}?)\s+(?:was|were)\s+not\s+(?:reported|analy[sz]ed|assessed|recorded|measured|collected|"
                             r"studied|examined)\b", re.I)
_SAME_DATA = re.compile(r"\b(?:records|data|participants|patients|members)\s+(?:of|from|in)\s+the same\s+(?:[\w-]+\s+){0,4}?"
                        r"(?:registry|register|database|cohort|biobank|claims data)\b|\b(?:a\s+)?(?:subset|sub-?sample) of the\s+"
                        r"(?:[\w-]+\s+){0,4}?(?:registry|register|database|cohort|biobank)\b", re.I)
_LIMITED_ADJ = re.compile(r"\badjusted for (?:age|sex|age and sex) only\b|\b(?:were|was) not (?:adjusted|accounted) for\b|"
                          r"\bnot included in the model\b|\bdid not (?:adjust|account) for\b", re.I)
_COMPOSITE = re.compile(r"\bcomposite\b", re.I)
# Which way a scale runs, when the source says so, and whether the proposition's outcome is a harm or a good.
_HIGHER_BETTER = re.compile(r"\bhigher (?:scores?|values?|numbers?)\s+(?:\w+\s+){0,2}?(?:indicate|mean|reflect|represent)s?\s+(?:a\s+)?"
                            r"(?:better|less|fewer|improv\w*|greater (?:function|quality|wellbeing))|\blower (?:scores?|values?)\s+"
                            r"(?:\w+\s+){0,2}?(?:indicate|mean|reflect|represent)s?\s+(?:a\s+)?(?:worse|more|greater (?:symptom|burden|severity))", re.I)
_HIGHER_WORSE = re.compile(r"\bhigher (?:scores?|values?|numbers?)\s+(?:\w+\s+){0,2}?(?:indicate|mean|reflect|represent)s?\s+(?:a\s+)?"
                           r"(?:worse|more|greater (?:symptom|burden|severity|pain))|\blower (?:scores?|values?)\s+(?:\w+\s+){0,2}?"
                           r"(?:indicate|mean|reflect|represent)s?\s+(?:a\s+)?(?:better|fewer|less|improv\w*)", re.I)
_FAVOUR = re.compile(r"\bin favou?r of (?:the\s+)?(?P<g>[\w -]{2,40}?)(?=\s*[(,;.]|\s+(?:group|arm)\b|$)", re.I)
_HARM_OUTCOME = re.compile(r"\b(?:burden|symptoms?|pain|severity|disability|depress\w*|anxiety|fatigue|distress|itch\w*)\b", re.I)
_GOOD_OUTCOME = re.compile(r"\b(?:quality of life|quality-of-life|function\w*|well-?being|satisfaction|strength)\b", re.I)
_SPAN = re.compile(r"\b((?:19|20)\d\d)\s*(?:-|–|to|and)\s*((?:19|20)\d\d)\b")
_PLACE = re.compile(r"\b((?:[A-Z][a-z]+\s+)?(?:[a-z]+\s+)?(?:hospitals?|clinics|centres|centers|sites|practices|schools|districts?))\b")
_N = re.compile(r"\b(?P<n>\d{1,3}(?:,\d{3})+|\d+)\s+(?:[\w-]+\s+){0,2}?(?:adults|patients|participants|children|people|pupils|adolescents|"
                r"women|men|workers|villages|neighbourhoods|neighborhoods|nurses|individuals|subjects|infants)\b")
_N_WORDS = re.compile(r"\b(?P<w>sixty|fifty|forty|thirty|twenty|seventy|eighty|ninety|hundred)\s+(?:[\w-]+\s+){0,2}?(?:adults|patients|"
                      r"participants|children|people|villages|neighbourhoods)\b", re.I)
_DURATION = re.compile(r"\b(?P<n>\d+(?:\.\d+)?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|a)\s*[- ]?"
                       r"(?P<u>days?|weeks?|months?|years?|decade)\b", re.I)
_DOSE_AMOUNT = re.compile(r"\b(\d+(?:\.\d+)?)\s*(mg|g|µg|mcg|iu|ml)\b", re.I)
_DOSE_LEVEL = re.compile(r"\b(high|low|standard|single)[- ]dose\b", re.I)
_DOSE_FREQ = re.compile(r"\b(daily|weekly|monthly|bolus|once|twice)\b", re.I)

_AGE_WORDS = {"child": re.compile(r"\b(?:child(?:ren)?|paediatric|pediatric|infants?|toddlers?|under[- ]5s?|under (?:5|five))\b", re.I),
              "adolescent": re.compile(r"\b(?:adolescents?|teenagers?|teens|pupils|young people)\b", re.I),
              "adult": re.compile(r"\badults?\b", re.I)}
_AGED = re.compile(r"\baged\s+(?P<a>\d{1,2})\s*(?:-|–|to|and)\s*(?:over|older|\d{1,3})", re.I)
_SEX = {"women": re.compile(r"\b(?:women|female|females|girls|mothers|pregnant)\b", re.I),
        "men": re.compile(r"\b(?:men|male|males|boys|fathers)\b", re.I)}
_SETTING = {"hospitalised": re.compile(r"\b(?:hospitali[sz]ed|inpatients?|in hospital)\b", re.I),
            "ambulatory": re.compile(r"\b(?:ambulatory|outpatients?|community-dwelling)\b", re.I),
            "rural": re.compile(r"\brural\b", re.I),
            "urban": re.compile(r"\burban\b", re.I)}
_SETTING_GROUPS = (("hospitalised", "ambulatory"), ("rural", "urban"))
_GENERIC_ARM = {"active", "real", "true", "intervention", "treatment", "treated", "experimental", "study", "device", "drug", "programme",
                "program", "group", "arm", "the", "an", "a", "or", "and", "for", "to", "of", "with", "used", "use", "using"}


def _months(n: str, unit: str) -> float:
    v = 1.0 if n.lower() == "a" else float(se._NUMBER_WORDS.get(n.lower(), n)) if not n.replace(".", "").isdigit() else float(n)
    u = unit.lower()
    return v * (1 / 30 if u.startswith("day") else 12 / 52 if u.startswith("week") else 1 if u.startswith("month") else
                120 if u.startswith("decade") else 12)


_MIN_HORIZON = re.compile(r"(?:\bat least\s+|\b(?:more|longer) than\s+)(?P<n>\d+(?:\.\d+)?)\s*(?P<u>days?|weeks?|months?|years?)\b|"
                          r"\b(?P<n2>\d+(?:\.\d+)?)\s*(?:\+|or more|or longer)\s*(?P<u2>days?|weeks?|months?|years?)\b", re.I)


def _min_horizon(outcome: str) -> float | None:
    """'disease-specific mortality at 10 or more years' -> 120 months: a floor on follow-up, not a time point."""
    m = _MIN_HORIZON.search(outcome)
    if not m:
        return None
    return _months(m.group("n") or m.group("n2"), m.group("u") or m.group("u2"))


_TREATMENT_FOR = re.compile(r"\b(?:placebo|treatment|treated|received|receiving|given|took|taking|daily|nightly|twice|"
                            r"counselling|programme|program|therapy|supplement\w*)\b[^.;]{0,25}\bfor\s*$", re.I)


def _first_duration(text: str) -> float | None:
    """Follow-up length. 'for 12 weeks' right after the treatment ('placebo for 12 weeks') is how long it was given,
    so it counts only when no follow-up phrase names a time."""
    fallback = None
    for m in _DURATION.finditer(text):
        before = text[max(0, m.start() - 60): m.start()].lower()
        if m.group("u").lower().startswith("decade") or \
                re.search(r"\b(?:at|over|after|within|followed(?: up)? for|follow-up of|median of|up to|by)\s*(?:a\s+)?(?:median\s+of\s+)?$", before):
            return _months(m.group("n"), m.group("u"))
        if fallback is None and re.search(r"\bfor\s*(?:a\s+)?(?:median\s+of\s+)?$", before) and not _TREATMENT_FOR.search(before):
            fallback = _months(m.group("n"), m.group("u"))
    return fallback


def _age_groups(text: str) -> set[str]:
    out = {k for k, rx in _AGE_WORDS.items() if rx.search(text)}
    for m in _AGED.finditer(text):
        a = int(m.group("a"))
        out.discard("adult") if a < 12 and "adults" not in text.lower() else None
        out.add("child" if a < 12 else "adolescent" if a < 18 else "adult")
    if "child" in out and re.search(r"\bfamilies with (?:young )?children\b", text, re.I) and "adult" in out:
        out.discard("adult")
    return out


_AGE_RANGE = re.compile(r"\baged\s+(?P<a>\d{1,3})\s*(?:(?:-|–|to)\s*(?P<b>\d{1,3})|(?P<plus>and (?:over|older)|or (?:over|older)|\+))", re.I)
_AGE_UNDER = re.compile(r"\b(?:under|younger than|below)\s+(?P<b>\d{1,2})(?!\d|\.\d)(?:\s*years)?\b", re.I)


def _age_ranges(text: str) -> set[str]:
    out = set()
    for m in _AGE_RANGE.finditer(text):
        out.add(f"{int(m.group('a'))}-{int(m.group('b')) if m.group('b') else 120}")
    for m in _AGE_UNDER.finditer(text):
        if int(m.group("b")) > 0:
            out.add(f"0-{int(m.group('b')) - 1}")
    return out


def _ranges_disjoint(x: set[str], y: set[str]) -> bool:
    if not x or not y:
        return False
    iv = lambda r: tuple(int(v) for v in r.split("-"))
    return all(iv(a)[1] < iv(b)[0] or iv(b)[1] < iv(a)[0] for a in x for b in y)


# "areas with high rates of household food insecurity" vs "areas with low household food insecurity"
_LEVEL = re.compile(r"\b(?P<lv>high|low)\s+(?:rates?\s+of\s+|levels?\s+of\s+)?(?P<x>[a-z][\w-]+(?:\s+[a-z][\w-]+){0,2})", re.I)


def population_values(text: str) -> dict[str, set[str]]:
    """Age group, sex and setting named in the parts of ``text`` that are not about who was excluded."""
    # Who was enrolled is stated at the start of a report; later sentences compare with other settings.
    kept = " ".join(s for s in re.split(r"(?<=[.!?])\s+", text)[:2] if not _NEGATED_SENT.search(s))
    vals = {"age": _age_groups(kept), "age_range": _age_ranges(kept), "sex": {k for k, rx in _SEX.items() if rx.search(kept)},
            "setting": {k for k, rx in _SETTING.items() if rx.search(kept)}}
    vals["area_level"] = {f"{m.group('lv').lower()}:{' '.join(m.group('x').lower().split())}" for m in _LEVEL.finditer(kept)}
    if re.search(r"\bmen and women\b|\bwomen and men\b|\bboth sexes\b", kept, re.I):
        vals["sex"] = {"women", "men"}
    return vals


def dose_signature(text: str) -> dict[str, set[str]]:
    amount = {f"{float(a):g}{u.lower()}" for a, u in _DOSE_AMOUNT.findall(text)}
    level = {m.lower() for m in _DOSE_LEVEL.findall(text)}
    freq = {m.lower() for m in _DOSE_FREQ.findall(text)} & {"daily", "weekly", "monthly", "bolus"}
    if "bolus" in freq:
        freq.discard("bolus")
        level.add("bolus")
    return {"amount": amount, "level": level, "frequency": freq}


def _differs(a: Mapping[str, set[str]], b: Mapping[str, set[str]], groups: Mapping[str, Sequence[Sequence[str]]] | None = None) -> list[str]:
    """Axes on which both sides name a value and share none."""
    out = []
    for axis in a:
        x, y = set(a[axis]), set(b.get(axis, set()))
        if axis == "age_range":
            if _ranges_disjoint(x, y):
                out.append(f"age range ({'/'.join(sorted(x))} vs {'/'.join(sorted(y))})")
            continue
        if axis == "area_level":
            for vx in x:
                for vy in y:
                    lx, px = vx.split(":", 1)
                    ly, py = vy.split(":", 1)
                    if px == py and lx != ly:
                        out.append(f"{px} ({lx} vs {ly})")
            continue
        if axis == "setting":
            for g in _SETTING_GROUPS:
                gx, gy = x & set(g), y & set(g)
                if gx and gy and not gx & gy:
                    out.append(f"setting ({'/'.join(sorted(gx))} vs {'/'.join(sorted(gy))})")
            continue
        if x and y and not x & y:
            out.append(f"{axis} ({'/'.join(sorted(x))} vs {'/'.join(sorted(y))})")
    return out


@dataclass
class Reading:
    source_id: str
    design: str
    tier: str
    claim: se.Claim
    label: str                       # increase, decrease, none, abstain
    quote: str = ""
    effect: dict[str, Any] | None = None
    analysis: str = ""               # itt, per_protocol, adjusted, unadjusted
    population: dict[str, set[str]] = field(default_factory=dict)
    dose: dict[str, set[str]] = field(default_factory=dict)
    months: float | None = None
    n: int | None = None
    span: tuple[str, str] | None = None
    places: set[str] = field(default_factory=set)
    same_data: str = ""
    limited_adjustment: str = ""
    other_outcome_quote: str = ""
    time_split: list = field(default_factory=list)
    text_for_checks: str = ""
    margin_met: bool | None = None
    underpowered: bool = False
    bias_flags: list[str] = field(default_factory=list)
    reverse_cue: bool = False
    subgroups: list[dict[str, Any]] = field(default_factory=list)
    interaction_p: float | None = None
    exclusions: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def usable(self) -> bool:
        return not self.exclusions and self.label != "abstain"

    @property
    def significant(self) -> bool:
        return self.label in ("increase", "decrease")

    def as_dict(self) -> dict[str, Any]:
        return {"source_id": self.source_id, "design_tier": self.tier, "label": self.label, "quote": self.quote,
                "effect": self.effect, "analysis": self.analysis, "usable": self.usable, "exclusions": self.exclusions,
                "gate_reasons": self.claim.reasons,
                "population": {k: sorted(v) for k, v in self.population.items()}, "dose": {k: sorted(v) for k, v in self.dose.items()},
                "months": self.months, "n": self.n, "margin_met": self.margin_met, "underpowered": self.underpowered,
                "bias_flags": self.bias_flags, "reverse_causation_cue": self.reverse_cue, "subgroups": self.subgroups,
                "interaction_p": self.interaction_p, "same_data": self.same_data,
                "limited_adjustment": self.limited_adjustment, "other_outcome_quote": self.other_outcome_quote,
                "time_split": self.time_split, "notes": self.notes}


def design_tier(design: str, text: str) -> str:
    d = design or ""
    probe = d if d.strip() else text
    if _PRECLINICAL.search(probe):
        return "preclinical"
    if _UNCONTROLLED.search(probe):
        return "uncontrolled"
    if _POSTHOC.search(probe) or (not d and _POSTHOC.search(text)):
        return "posthoc_subgroup"
    if _PRESPEC_SUB.search(probe):
        return "prespecified_subgroup"
    if _PER_PROTOCOL.search(d):
        return "per_protocol"
    if _META.search(probe):
        return "meta_rct" if re.search(r"\b(?:RCTs?|randomi[sz]ed|trials)\b", probe, re.I) and not _OBS.search(probe) else "meta_obs"
    if _NONRANDOM.search(probe) or _OBS.search(probe):
        return "observational"
    if _RANDOM.search(probe):
        return "rct"
    return "unknown"


def _margin(text: str, effect: se.Effect | None) -> bool | None:
    """True when the interval lies inside a prespecified margin; None when no margin is given."""
    if effect is None or effect.low is None or effect.high is None or _NO_MARGIN.search(text):
        return None
    lo, hi = effect.low, effect.high
    ratio = effect.measure == "ratio"
    m = _MARGIN.search(text) or _MARGIN_BEFORE.search(text)
    if m and not ratio:
        v = float(m.group("m") or m.group("m2"))
        return -v < lo and hi < v
    rm = _RATIO_MARGIN.search(text)
    if rm and ratio:
        r = float(rm.group("m")) / 100
        return (1 - r) < lo and hi < 1 / (1 - r)
    p = _POWER.search(text)
    if p:
        v = float(p.group("m"))
        if ratio and (p.group("pct") or v < 100):
            r = v / 100 if p.group("pct") or v >= 1 else v
            return (1 - r) < lo and hi < 1 / (1 - r)
        if not ratio:
            return -v < lo and hi < v
    return None


def _sample_size(text: str) -> int | None:
    m = _N.search(text)
    if m:
        return int(m.group("n").replace(",", ""))
    m = _N_WORDS.search(text)
    return se._NUMBER_WORDS.get(m.group("w").lower()) if m else None


_EXPOSURE_QUALIFIERS = frozenset("""regular daily weekly nightly long-term short-term current added plus combined oral inhaled
nasal topical spray tablet tablets supplement supplements extract programme program intervention treatment therapy use users""".split())


def _exposure_generic_mismatch(arms: se.Arms) -> bool:
    """A 'mismatch' whose allocated arm text names nothing specific ("an active or sham device")."""
    words = set(re.findall(r"[a-z][a-z-]+", (arms.exposure_text or "").lower()))
    return bool(words) and words <= _GENERIC_ARM | {"sham", "placebo"}


_POP_PHRASE = re.compile(r"\b(?:adults|patients|people|participants|children|women|men|nurses|smokers)\s+(?:with|after|following)\s+"
                         r"[^,;()]{1,50}", re.I)
_CLINICAL_ABSENT = re.compile(r"\bclinical (?:events|outcomes|end ?points)\s+(?:were|was)\s+not\s+(?:an?\s+)?(?:outcomes?|measured|assessed|"
                              r"recorded|collected|analy[sz]ed)\b", re.I)
_CLINICAL_OUTCOME = re.compile(r"\b(?:death|mortality|hospitali[sz]\w*|admission|fracture|stroke|infarction|events?|"
                               r"exacerbation|readmission|relapse|dialysis)\b", re.I)


def _outcome_not_reported(text: str, outcome: str) -> bool:
    if _CLINICAL_ABSENT.search(text) and _CLINICAL_OUTCOME.search(outcome):
        return True
    terms = se.outcome_terms(outcome)
    # Only the head of the subject counts: "Hospitalisation was not reported", not "The timing of anxiety onset ...".
    heads = (re.split(r"\b(?:of|relative to|between|for|in|among|with)\b", m.group("subj"), maxsplit=1)[0]
             for m in _OUTCOME_ABSENT.finditer(text))
    return any(se.outcome_score(terms, h) >= 0.5 for h in heads)


def _effect_months(sentence: str) -> float | None:
    m = re.search(r"\b(?:at|after|over|by|within)\s+(?P<n>\d+(?:\.\d+)?|one|two|three|four|five|six|twelve)\s*(?P<u>days?|weeks?|months?|years?)\b",
                  sentence, re.I)
    if m:
        return _months(m.group("n"), m.group("u"))
    # "from week 9 to month 12": the end of the window
    m = re.search(r"\b(?:to|through|until)\s+(?P<u>day|week|month|year)\s+(?P<n>\d+)\b", sentence, re.I)
    return _months(m.group("n"), m.group("u")) if m else None


def _choose(rows: Sequence[se.Retrieved], population: str, want_months: float | None) -> tuple[se.Retrieved | None, se.Effect | None]:
    """The reading to put through the gate: outcome-linked, adjusted over crude, overall over subgroup, right time point."""
    cands = [(r, e) for r in rows for e in r.effects if r.outcome_link in ("named", "inherited") or r is rows[0]]
    if not cands:
        return None, None
    pop = se._stems(population) - {se.stem(w) for w in ("patients", "participants", "adults", "people", "with")}
    has_adj = any(e.analysis == "adjusted" for _, e in cands)

    def key(pair: tuple[se.Retrieved, se.Effect]) -> tuple:
        r, e = pair
        sub_match = bool(e.subgroup) and bool(se._stems(e.subgroup) & pop)
        t = _effect_months(r.sentence.text)
        time_bad = want_months is not None and t is not None and max(t, want_months) / max(min(t, want_months), 1e-9) > 1.75
        return (time_bad, has_adj and e.analysis == "unadjusted", bool(e.subgroup) and not sub_match, e.low is None,
                e.conflict, -r.score, r.sentence.sid)

    return sorted(cands, key=key)[0]


def read_source(source: Mapping[str, Any], prop: Mapping[str, Any], *,
                linked_arms: se.Arms | None = None) -> tuple[Reading, se.Arms]:
    text = source.get("text") or source.get("abstract") or ""
    design = source.get("design") or source.get("study_design") or ""
    exposure, comparator, outcome = prop.get("exposure", ""), prop.get("comparator", ""), prop.get("outcome", "")
    tree = se.build_tree(text, source.get("title", ""))
    arms = se.resolve_arms(tree, exposure, comparator)
    notes = []
    if arms.exposure_status == "mismatch" and _exposure_generic_mismatch(arms):
        arms.exposure_status = "unclear"
        notes.append("allocated arm named only generically; taken as the proposition's exposure")
    if arms.exposure_status == "mismatch" and linked_arms is not None and _SAME_ARM.search(arms.exposure_text or ""):
        arms = linked_arms
        notes.append("'the same' intervention as the linked source; arms taken from that source")
    if arms.exposure_status == "not_named" and linked_arms is not None and (_SAME_STUDY.search(text) or _SAME_DATA.search(text)):
        arms = linked_arms
        notes.append("exposure taken from the linked report of the same study")
    if arms.exposure_status == "not_named":
        # The report never repeats the drug's name ("In this independent trial ..."), but its title does.
        key = [t for t in se.key_terms(exposure, _GENERIC_ARM | _EXPOSURE_QUALIFIERS) if len(t) >= 5]
        title_stems = se._stems(source.get("title", ""))
        if key and any(se.stem(t) in title_stems for t in key):
            if linked_arms is not None:
                arms = linked_arms
            else:
                arms = se.Arms(sorted({se.stem(t) for t in key} | set(arms.exposure)), arms.comparator, exposure,
                               arms.comparator_text, arms.linked_sentence, "unclear", "title")
            notes.append("exposure named only in the source's title")
    mask = [exposure] if re.search(r"\b(?:more|less|fewer|greater|higher|lower) than\b", exposure, re.I) else []
    rows = se.retrieve(tree, arms, outcome, mask=mask)
    # "heart failure" in "hospitalisation for heart failure" may only name who was studied: a sentence linked to the
    # outcome must also carry a word of the outcome that is not a word of the population.
    terms = se.outcome_terms(outcome)
    rows = [rw for rw in rows if rw.outcome_link != "named" or
            se.outcome_score(terms, _POP_PHRASE.sub(" ", rw.sentence.text)) >= 0.5]
    floor = _min_horizon(outcome)
    want = None if floor else (_first_duration(outcome) if re.search(r"\b(?:at|over|within|after|by)\s+\d", outcome) else None)
    row, effect = _choose(rows, prop.get("population", ""), want)
    # "a difference of 0.7 points in favour of placebo": which arm did better, turned into a direction on the outcome
    if effect is not None and effect.direction in ("unclear", "") and effect.significant:
        fav = _FAVOUR.search(row.sentence.text)
        holder = se._which_arm(fav.group("g"), arms) if fav else ""
        harm, good = bool(_HARM_OUTCOME.search(outcome)), bool(_GOOD_OUTCOME.search(outcome))
        if holder in ("exposure", "comparator") and harm != good:
            better_with_exposure = holder == "exposure"
            effect.direction = ("decrease" if better_with_exposure else "increase") if harm else \
                ("increase" if better_with_exposure else "decrease")
            effect.direction_basis = f"favours:{holder}"
            notes.append(f"'in favour of' the {holder}; the outcome is a {'harm' if harm else 'good'}, so the exposure "
                         f"{effect.direction}s it")
    claim = se.check_claim(text, row, effect, arms)
    tier = design_tier(design, text)
    eff_d = effect.as_dict() if effect else None
    analysis = ("per_protocol" if _PER_PROTOCOL.search(design) else "itt" if _ITT.search(design) else
                "unadjusted" if _UNADJ.search(design) else "adjusted" if _ADJ.search(design) else
                (effect.analysis if effect else ""))
    r = Reading(source_id=str(source.get("source_id") or source.get("id") or ""), design=design, tier=tier, claim=claim,
                label=claim.label, quote=row.sentence.text if row and claim.label != "abstain" else "", effect=eff_d,
                analysis=analysis, notes=notes)
    # The scale runs against the outcome's wording: "higher scores mean better function" for "symptom burden".
    if r.label in ("increase", "decrease") and r.effect:
        harm, good = bool(_HARM_OUTCOME.search(outcome)), bool(_GOOD_OUTCOME.search(outcome))
        if harm != good and ((harm and _HIGHER_BETTER.search(text)) or (good and _HIGHER_WORSE.search(text))):
            flipped = "decrease" if r.label == "increase" else "increase"
            r.notes.append(f"scale runs the other way from the outcome's wording; a score {r.label} is a {flipped} in {outcome!r}")
            r.label = flipped
            r.effect = dict(r.effect, direction=flipped)
    r.text_for_checks = design + " " + text
    r.population = population_values(text)
    r.dose = dose_signature(text)
    r.months = (_effect_months(row.sentence.text) if row else None) or _first_duration(text)
    r.n = _sample_size(text)
    span = _SPAN.search(text)
    r.span = span.groups() if span else None
    la = _LIMITED_ADJ.search(text)
    r.limited_adjustment = la.group(0) if la else ""
    # a significant result on a composite outcome, reported beside the proposition's outcome
    for snt in tree["sentences"]:
        if _COMPOSITE.search(snt.text) and (row is None or snt.sid != row.sentence.sid) and \
                any(e.significant for e in se.parse_effects(snt, arms, mask)):
            r.other_outcome_quote = snt.text
            break
    sd = _SAME_DATA.search(text)
    r.same_data = sd.group(0) if sd else ""
    r.places = {re.sub(r"\bsame\s+", "", p.lower()).strip() for p in _PLACE.findall(text)}
    r.margin_met = _margin(text, effect) if claim.label == "none" else None
    r.underpowered = bool(_UNDERPOWERED.search(design + " " + text))
    r.bias_flags = sorted({m.group(0).lower() for m in _BIAS.finditer(text)})
    if tier == "rct":
        r.bias_flags += [name for name, rx in _RCT_RISK if rx.search(design + " " + text)]
        if r.n is not None and r.n < 100:
            r.bias_flags.append(f"small trial (n={r.n})")
    r.reverse_cue = bool(_REVERSE.search(text))
    r.protections = stated_protections(design + " " + text)
    # one source, several time points, different results ("greater at 6 months ... at 2 years -0.4 (CI -1.2 to 0.4)")
    if want is None and floor is None:
        timed = {}
        for rw in rows:
            t = _effect_months(rw.sentence.text)
            for e in rw.effects:
                if t is not None and not e.subgroup and e.low is not None:
                    timed.setdefault(t, (se.claim_label(e), rw.sentence.text))
        times = sorted(timed)
        if len(times) >= 2 and times[-1] / max(times[0], 1e-9) > 1.75 and timed[times[0]][0] != timed[times[-1]][0] and \
                "abstain" not in (timed[times[0]][0], timed[times[-1]][0]):
            r.time_split = [{"months": t, "label": timed[t][0], "quote": timed[t][1]} for t in (times[0], times[-1])]
    for rw in rows:
        for e in rw.effects:
            if e.subgroup:
                r.subgroups.append({"subgroup": e.subgroup, "label": se.claim_label(e), "quote": rw.sentence.text,
                                    "point": e.point, "low": e.low, "high": e.high})
    ip = _INTERACTION.search(text)
    r.interaction_p = float(ip.group("v") or ip.group("v2")) if ip else None
    # --- what makes a source not about this proposition
    if tier in NOT_CLINICAL:
        r.exclusions.append(f"{tier} study: not evidence on the clinical outcome in people")
    if arms.exposure_status == "mismatch":
        r.exclusions.append(f"studied arm is {arms.exposure_text!r}, not the proposition's exposure")
    if _outcome_not_reported(text, outcome):
        r.exclusions.append("the source says the proposition's outcome was not reported")
        r.label = "abstain"
        r.quote = ""
    pdiff = _differs(population_values(prop.get("population", "")), r.population)
    if pdiff:
        r.exclusions.append("population differs: " + "; ".join(pdiff))
    ddiff = _differs(dose_signature(exposure), r.dose)
    if ddiff:
        r.exclusions.append("dose differs: " + "; ".join(ddiff))
    if want is not None and r.months is not None and max(want, r.months) / max(min(want, r.months), 1e-9) > 1.75:
        r.exclusions.append(f"time point differs: about {r.months:g} months against {want:g} in the proposition")
    if floor is not None and r.months is not None and r.months < floor * 0.95:
        r.exclusions.append(f"time point differs: about {r.months:g} months of follow-up, shorter than the {floor:g} months "
                            "the proposition asks about")
    if tier in EXPLORATORY:
        r.exclusions.append(f"{tier.replace('_', ' ')} analysis is exploratory")
    if claim.label == "abstain":
        r.exclusions.append("no gated reading: " + "; ".join(claim.reasons))
    return r, arms


def _compatible(null: Reading, sig: Reading) -> bool | None:
    """Does the null result's interval include the positive result's estimate?"""
    a, b = null.effect or {}, sig.effect or {}
    if not a.get("ci") or b.get("point") is None or a.get("measure") != b.get("measure"):
        return None
    lo, hi = a["ci"]
    return lo <= b["point"] <= hi


def _spans_overlap(a: Reading, b: Reading) -> bool:
    if not (a.span and b.span):
        return True
    (a0, a1), (b0, b1) = (tuple(map(int, a.span)), tuple(map(int, b.span)))
    return a0 <= b1 and b0 <= a1


def _overlapping(a: Reading, b: Reading) -> bool:
    if a.span and b.span and a.span == b.span and (a.places & b.places):
        return True
    # "the northern-region records of the same national registry": one report draws on the other's data source.
    return bool((a.same_data or b.same_data) and a.tier not in RANDOMISED and b.tier not in RANDOMISED and _spans_overlap(a, b))


def _context_differences(a: Reading, b: Reading, prop: Mapping[str, Any]) -> list[tuple[str, str]]:
    out = []
    for d in _differs(a.population, b.population):
        out.append(("population", d))
    for d in _differs(a.dose, b.dose):
        out.append(("dose", d))
    if a.months and b.months and max(a.months, b.months) / min(a.months, b.months) > 1.75:
        out.append(("time", f"time point ({a.months:g} vs {b.months:g} months)"))
    return out


def adjudicate(proposition: Mapping[str, Any], sources: Sequence[Mapping[str, Any]], *,
               track: str = "causal", strict: bool = True) -> dict[str, Any]:
    """Status, direction and (for the contradiction track) the kind of disagreement, with the quotes it rests on."""
    prop = dict(proposition)
    want = prop.get("direction", "")
    readings: list[Reading] = []
    first_arms = None
    for s in sources:
        r, arms = read_source(s, prop, linked_arms=first_arms)
        if first_arms is None and arms.exposure_status in ("match", "unclear") and arms.exposure:
            first_arms = arms
        readings.append(r)
    reasons: list[str] = []
    classes: list[str] = []

    # overlapping cohorts count once
    overlap = [(a, b) for i, a in enumerate(readings) for b in readings[i + 1:] if _overlapping(a, b)]
    if overlap:
        classes.append("COHORT_OVERLAP")
        reasons.append("reports " + ", ".join(f"{a.source_id}/{b.source_id}" for a, b in overlap) + " draw on the same people: "
                       + "; ".join(repr(a.same_data or b.same_data) if (a.same_data or b.same_data) else "same years and sites"
                                   for a, b in overlap))
        for a, b in overlap:
            drop = a if (a.n or 0) < (b.n or 0) else b
            if drop.usable:
                drop.exclusions.append("same cohort as another source; counted once")
                drop.notes.append("overlap duplicate")

    readable = [r for r in readings if r.label != "abstain"]
    status, direction = None, None

    # methodological disagreement: crude vs adjusted, ITT vs per-protocol, with different readings
    pairs = {("unadjusted", "adjusted"), ("adjusted", "unadjusted"), ("itt", "per_protocol"), ("per_protocol", "itt")}
    for i, a in enumerate(readable):
        for b in readable[i + 1:]:
            if (a.analysis, b.analysis) in pairs and a.label != b.label:
                better = a if a.analysis in ("adjusted", "itt") else b
                classes.append("METHODOLOGICAL_DISAGREEMENT")
                reasons.append(f"{a.source_id} ({a.analysis}) and {b.source_id} ({b.analysis}) differ; the {better.analysis} analysis "
                               f"of {better.source_id} reads {better.label}")
                status, direction = "INSUFFICIENT_EVIDENCE", "no_clear_difference" if better.label == "none" else "unclear"

    # prespecified effect modification
    for r in readings:
        labels = {g["label"] for g in r.subgroups}
        prespec = r.tier == "prespecified_subgroup" or (r.tier in RANDOMISED and _PRESPEC_ANALYSIS.search(r.text_for_checks))
        if prespec and r.interaction_p is not None and r.interaction_p < 0.05 and len(labels) > 1 and status is None:
            classes.append("HETEROGENEITY")
            reasons.append(f"{r.source_id}: prespecified subgroups differ (interaction p<{r.interaction_p:g})")
            status, direction = "CONTEXT_DEPENDENT", "unclear"
            if not r.quote and r.subgroups:
                r.quote = r.subgroups[0]["quote"]

    for r in readings:
        if r.time_split and status is None and r.usable:
            a, b = r.time_split
            classes.append("DIFFERENT_TIME_HORIZON")
            reasons.append(f"{r.source_id} reads {a['label']} at about {a['months']:g} months but {b['label']} at about "
                           f"{b['months']:g} months, and the proposition names no time")
            status, direction = "CONTEXT_DEPENDENT", "unclear"
    for r in readings:
        if any(x.startswith("the source says the proposition's outcome") for x in r.exclusions):
            classes.append("DIFFERENT_OUTCOME")
            reasons.append(f"{r.source_id} did not report the proposition's outcome")
        if any(x.startswith("population differs") for x in r.exclusions):
            classes.append("DIFFERENT_POPULATION")
            reasons.append(f"{r.source_id}: " + next(x for x in r.exclusions if x.startswith("population")))
        if any(x.startswith("time point differs") for x in r.exclusions):
            classes.append("DIFFERENT_TIME_HORIZON")
            reasons.append(f"{r.source_id}: " + next(x for x in r.exclusions if x.startswith("time point")))
        if any(x.startswith("dose differs") for x in r.exclusions):
            classes.append("HETEROGENEITY")
            reasons.append(f"{r.source_id}: " + next(x for x in r.exclusions if x.startswith("dose")))

    # A source that is about the proposition but whose reading could not be trusted (the gate dropped it, or its
    # direction or numbers could not be read) is unread, not absent. Its result could overturn any verdict drawn
    # from the others, so the verdict is withheld.
    unread = [r for r in readings if r.label == "abstain" and r.claim.effect is not None and not
              any(x.startswith(("studied arm", "the source says", "population differs", "dose differs", "time point", "same cohort"))
                  or x.endswith("exploratory") or "clinical outcome" in x for x in r.exclusions)]
    if unread and status is None:
        status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
        reasons.append("verdict withheld: " + ", ".join(f"{r.source_id} ({'; '.join(r.claim.reasons)})" for r in unread))

    pool = [r for r in readings if r.usable]
    # A population the proposition names, addressed only by an exploratory subgroup.
    ppop = population_values(prop.get("population", ""))
    if status is None:
        for axis, vals in ppop.items():
            if not vals or axis == "age":
                continue
            if not any(r.population.get(axis, set()) & vals for r in pool):
                hits = [r for r in readings if r.tier in EXPLORATORY and any(se._stems(g["subgroup"]) & se._stems(" ".join(vals)) for g in r.subgroups)]
                if hits:
                    classes.append("DIFFERENT_POPULATION")
                    reasons.append(f"only {hits[0].source_id}, an exploratory subgroup, addresses {'/'.join(sorted(vals))}")
                    status, direction = "INSUFFICIENT_EVIDENCE", "unclear"

    for r in readings:
        if r.other_outcome_quote and r.label != "abstain":
            classes.append("DIFFERENT_OUTCOME")
            reasons.append(f"{r.source_id}'s significant result is on a composite outcome, not the proposition's outcome alone")

    rand = [r for r in pool if r.tier in RANDOMISED]
    obs = [r for r in pool if r.tier not in RANDOMISED]
    for o in obs:
        if o.limited_adjustment and o.label != "abstain" and any(x.label != o.label for x in rand):
            classes.append("METHODOLOGICAL_DISAGREEMENT")
            reasons.append(f"{o.source_id} is observational and says {o.limited_adjustment!r}; randomised evidence differs")
            break
    if rand and len(rand) < len(pool):
        reasons.append("randomised evidence used; observational sources set aside for the causal question")
    pool = rand or pool

    if status is None and not pool:
        status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
        reasons.append("no source gives a gated reading on this exposure, outcome and population")

    sig = [r for r in pool if r.significant]
    nulls = [r for r in pool if r.label == "none"]
    if status is None:
        # context differences between sources whose readings differ
        for i, a in enumerate(pool):
            for b in pool[i + 1:]:
                if a.label == b.label:
                    continue
                diffs = _context_differences(a, b, prop)
                if diffs:
                    kind = diffs[0][0]
                    classes.append({"population": "HETEROGENEITY", "dose": "HETEROGENEITY", "time": "DIFFERENT_TIME_HORIZON"}[kind])
                    reasons.append(f"{a.source_id} and {b.source_id} differ in {diffs[0][1]} and their results differ")
                    status, direction = "CONTEXT_DEPENDENT", "unclear"
    if status is None and {r.label for r in sig} == {"increase", "decrease"}:
        classes.append("DIRECT_CONTRADICTION")
        reasons.append("significant results in opposite directions with no difference in population, dose or time to explain them")
        status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
    if status is None and sig and nulls:
        d = sig[0].label
        ref = max(sig, key=lambda r: r.n or 0)
        conflicting = [n for n in nulls if _compatible(n, ref) is False]
        unknown = [n for n in nulls if _compatible(n, ref) is None]
        if unknown and not conflicting:
            # different measures (a ratio against a difference): whether the null contradicts cannot be read
            classes.append("POSSIBLE_CONTRADICTION")
            reasons.append(f"{unknown[0].source_id}'s null and {ref.source_id}'s result use different measures, so "
                           "whether they agree cannot be checked")
            status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
        elif conflicting:
            biased = [r for r in sig if r.bias_flags and r.tier.startswith("meta")]
            classes.append("POSSIBLE_CONTRADICTION" if biased else "HETEROGENEITY")
            bigger_null = max((n.n or 0) for n in conflicting) > max((s.n or 0) for s in sig)
            reasons.append(f"{conflicting[0].source_id}'s interval excludes the estimate of {sig[0].source_id}"
                           + (f"; {biased[0].source_id} reports {', '.join(biased[0].bias_flags)}" if biased else ""))
            status, direction = "INSUFFICIENT_EVIDENCE", ("no_clear_difference" if bigger_null else "unclear")
        else:
            classes.append("NULL_VS_POSITIVE")
            reasons.append("the null results' intervals include the positive estimate, so they do not contradict it")
            nulls = []
    if status is None and sig:
        d = sig[0].label
        randomised = all(r.tier in RANDOMISED for r in sig)
        high_risk = [r for r in sig if r.tier == "rct" and len(r.bias_flags) >= 2]
        if randomised and len(high_risk) == len(sig):
            status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
            reasons.append(f"the randomised result is at high risk of bias ({'; '.join(high_risk[0].bias_flags)}), "
                           "so it cannot establish the effect alone")
        elif strict and randomised and not any(len(r.protections) == len(_PROTECTIONS) for r in sig):
            status, direction = "INSUFFICIENT_EVIDENCE", "unclear"
            reasons.append("unconfirmed: no randomised report states all of " + ", ".join(_PROTECTIONS))
        elif randomised:
            status = "SUPPORTED" if d == want else "REFUTED"
            direction = d
            reasons.append(f"randomised evidence shows a {d}")
        else:
            status = "ASSOCIATION_ONLY"
            direction = "unclear" if any(r.reverse_cue for r in pool) else d
            reasons.append("observational evidence only: an association, not an effect" +
                           ("; the source points to reverse causation or unknown timing" if direction == "unclear" else ""))
    if status is None and nulls:
        if not all(r.tier in RANDOMISED for r in nulls) and any(r.reverse_cue for r in pool):
            status, direction = "ASSOCIATION_ONLY", "unclear"
            reasons.append("observational evidence with signs of reverse causation")
        elif all(r.tier in RANDOMISED for r in nulls) and any(r.margin_met and not r.underpowered for r in nulls):
            status, direction = "REFUTED", "no_clear_difference"
            reasons.append("an adequately powered randomised result excludes the prespecified important effect")
        else:
            status, direction = "INSUFFICIENT_EVIDENCE", "no_clear_difference"
            reasons.append("no clear difference, but the result does not rule out an important effect")
    if status is None:
        status, direction = "INSUFFICIENT_EVIDENCE", "unclear"

    klass = None
    if track == "contradiction":
        order = ["COHORT_OVERLAP", "METHODOLOGICAL_DISAGREEMENT", "DIFFERENT_OUTCOME", "DIFFERENT_POPULATION",
                 "DIFFERENT_TIME_HORIZON", "HETEROGENEITY", "DIRECT_CONTRADICTION", "POSSIBLE_CONTRADICTION", "NULL_VS_POSITIVE"]
        found = [c for c in order if c in classes]
        klass = found[0] if found else "INSUFFICIENT_EVIDENCE"

    quoted = [r for r in readings if r.quote]
    supporting = [{"source_id": r.source_id, "quote": r.quote} for r in quoted if r.label == want or
                  (r.label in ("increase", "decrease") and status == "SUPPORTED" and r.label == direction)]
    contradictory = [{"source_id": r.source_id, "quote": r.quote} for r in quoted if r.label != want and r.label != "abstain"]
    return {"schema_version": SCHEMA_VERSION, "causal_status": status, "direction": direction, "contradiction_class": klass,
            "abstained": status == "INSUFFICIENT_EVIDENCE" and direction == "unclear" and not quoted,
            "reasons": reasons, "supporting_evidence": supporting, "contradictory_evidence": contradictory,
            "readings": [r.as_dict() for r in readings]}
