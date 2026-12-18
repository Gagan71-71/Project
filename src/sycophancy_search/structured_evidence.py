"""Structure-aware evidence reading for the causal engine: paper tree, linked retrieval, effect parsing, gate.

The existing reader (:func:`collection_analysis.select_quotes`) only uses a sentence that names both the
exposure and the outcome. Trial reports rarely do that: the result says "the treatment group" and the
drug is named in Methods. This module reads a paper as a tree and keeps the links between its parts:

1. **Tree.** Sections, paragraphs and sentences, each sentence with its character offsets, so every
   quote it returns is an exact slice of the source text.
2. **Links.** The allocation sentence ("randomly assigned to X or placebo") ties "the X group",
   "the treatment group" and "the placebo group" to the arms. A results sentence that names no outcome
   ("the hazard ratio was 0.98") inherits the outcome of the sentence before it in the same paragraph.
3. **Retrieval.** Sentences are ranked by outcome match, arm mentions, effect statistics and section,
   and the best is returned with the linked sentences it depends on.
4. **Effects by rule.** Ratios (HR, RR, OR, rate ratio) and differences with their confidence intervals,
   p-values, percentages per arm, and comparative wording with arm order. Direction is computed, never
   guessed: a ratio below 1 or a negative difference of exposure minus comparator is a decrease, and a
   confidence interval that crosses the null value means no clear difference.
5. **Gate.** A claim leaves this module only if fixed checks pass (verbatim quote, the exposure is the
   studied arm, the outcome is linked, a direction and its significance were read) and, when the
   gradient-boosted gate model is available, its estimated probability that the reading is right is
   at or above the threshold. The gate scores evidence that was already extracted. It never writes
   or changes a claim; a low score only turns the claim into an abstention.

Nothing here calls a language model or the network.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = "structured-evidence-v1"

# --------------------------------------------------------------------------- words

_STOP = frozenset("""a an the of and or in on at to for with without by from per as is are was were be been being than then
that this these those its it their there which who whom whose into over under within after before between during among
any all each every both either more most less least very about vs versus via not no""".split())
# Words that describe how an exposure was given or measured, not what it is.
_GENERIC_EXPOSURE = frozenset("""use user users using regular regularly daily weekly monthly frequent frequently heavy low high
dose doses dosing compound supplement supplements supplementation consumption intake treatment therapy programme program
single pre-operative preoperative injection injections mg g kg ml mcg ug iu bolus hours hour time times day days week
weeks month months year years minutes current ever never non tablets tablet capsule capsules oral intravenous""".split())
_GENERIC_OUTCOME = frozenset("""incident incidence rate rates risk risks score scores scale number count level levels change
total overall new first mean median proportion percentage odds hazard event outcome outcomes measured assessed self-reported
higher lower better worse is was points point""".split())
_TIME_WORDS = frozenset("day days week weeks month months year years decade hours".split())
_NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
                 "ten": 10, "eleven": 11, "twelve": 12, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
                 "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100}
_TOKEN = re.compile(r"[a-z0-9]+(?:[-'][a-z0-9]+)*")


def _norm_word(w: str) -> str:
    w = w.lower()
    for a, b in (("isation", "ization"), ("ising", "izing"), ("ised", "ized"), ("ise", "ize"), ("tumour", "tumor"),
                 ("haem", "hem"), ("oedema", "edema"), ("paed", "ped"), ("programme", "program")):
        w = w.replace(a, b)
    return w


def stem(word: str) -> str:
    """A crude stem: British and American spellings, plurals and verb endings land on the same key."""
    w = _norm_word(word)
    if len(w) >= 7:
        return w[:6]
    for suffix in ("ies", "es", "s"):
        if w.endswith(suffix) and len(w) - len(suffix) >= 3 and not w.endswith("ss"):
            return w[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return w


def words(text: str) -> list[str]:
    """Lower-case words with hyphenated forms kept whole and also split into parts."""
    out = []
    for t in _TOKEN.findall((text or "").lower()):
        out.append(t)
        if "-" in t:
            out.extend(p for p in t.split("-") if p)
    return out


def _strip_parens(text: str) -> str:
    return re.sub(r"\([^)]*\)", " ", text or "")


def key_terms(phrase: str, generic: frozenset[str]) -> list[str]:
    """Content words of a phrase that identify it (not stop words, numbers, units or generic qualifiers)."""
    out = []
    for w in _TOKEN.findall(_strip_parens(phrase).lower()):
        if w in _STOP or w in generic or w in _TIME_WORDS or w.isdigit() or re.fullmatch(r"\d+(?:\.\d+)?[a-z]*", w):
            continue
        if len(w) < 3 and not re.search(r"\d", w):
            continue
        if w not in out:
            out.append(w)
    return out


def _stems(text: str) -> set[str]:
    return {stem(w) for w in words(text)}


# --------------------------------------------------------------------------- tree

@dataclass(frozen=True)
class Sentence:
    sid: int
    section: str
    paragraph: int
    start: int
    end: int
    text: str


_SECTION_LINE = re.compile(r"^\s*([A-Z][A-Z0-9 ._/&-]{2,80}):\s*$")
_ABBREV = re.compile(r"(?:\b(?:vs|e\.g|i\.e|et al|Fig|Figs|approx|No|no|Dr|Mr|Mrs|Ms|ca|cf|resp|min|max|Inc|Ltd|Co|St)\.|\b[A-Z]\.)$")


def _sentence_spans(text: str, offset: int) -> list[tuple[int, int]]:
    spans, start = [], 0
    for m in re.finditer(r"(?<=[.!?])[\"')\]]*\s+(?=[A-Z0-9(\[])", text):
        if _ABBREV.search(text[max(0, m.start() - 8): m.start() + 1].rstrip()):
            continue
        spans.append((start, m.start() + len(m.group(0).rstrip()) - len(m.group(0).rstrip().lstrip(".!?\"')]"))))
        start = m.end()
    if start < len(text.rstrip()):
        spans.append((start, len(text.rstrip())))
    out = []
    for a, b in spans:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a + offset, b + offset))
    return out


def _section_name(raw: str) -> str:
    low = raw.lower()
    for key in ("results", "findings", "outcomes", "methods", "discussion", "conclusion", "background", "introduction",
                "limitations", "abstract", "title"):
        if key in low:
            return ("abstract." if low.startswith("abstract") and key != "abstract" else "") + key
    return low.strip() or "body"


def build_tree(text: str, title: str = "") -> dict[str, Any]:
    """Sections, paragraphs and sentences of a source. Offsets index into ``text`` itself."""
    text = text or ""
    sentences: list[Sentence] = []
    section, paragraph = "body", -1
    pos = 0
    for block in re.split(r"(\n\s*\n)", text):
        start = pos
        pos += len(block)
        if not block.strip() or re.fullmatch(r"\n\s*\n", block):
            continue
        lines = block.split("\n")
        body_start = start
        # A block that opens with a section heading ("ABSTRACT.RESULTS:") switches section.
        heading = _SECTION_LINE.match(lines[0])
        if heading:
            section = _section_name(heading.group(1))
            if section == "title":
                body_start = start + len(lines[0]) + 1
            else:
                body_start = start + len(lines[0]) + 1
            if body_start >= pos:
                continue
        paragraph += 1
        for a, b in _sentence_spans(text[body_start:pos], body_start):
            sentences.append(Sentence(len(sentences), section, paragraph, a, b, text[a:b]))
    return {"schema": SCHEMA_VERSION, "title": title, "sentences": sentences,
            "sections": sorted({s.section for s in sentences})}


# --------------------------------------------------------------------------- effects

_NUM = r"[-−–]?\d+(?:[.·]\d+)?"
_CI = re.compile(rf"(?:9[05]\s*%\s*(?:CI|confidence interval)(?:\s*\[CI\])?|CI|confidence interval)\s*[:,=]?\s*\[?\(?\s*(?P<lo>{_NUM})\s*%?\s*"
                 rf"(?:to|–|—|-|,|;|\.\.)\s*(?P<hi>{_NUM})", re.I)
_P = re.compile(r"\bp\s*(?:value\s*)?(?P<op>[<>=≤≥]|&lt;|&gt;)\s*(?P<v>0?[.·]\d+|1(?:\.0+)?)", re.I)
_RATIO = re.compile(r"\b(?:(?i:hazard ratios?|risk ratios?|relative risks?|odds ratios?|rate ratios?|incidence rate ratios?|ratio)|"
                    r"a?HRs?|RRs?|a?ORs?|IRRs?)\b")
_DIFF = re.compile(r"\b(?:mean differences?|differences?|risk differences?|MDs?|SMDs?|changes?|beta|β|coefficients?)\b", re.I)
_CORR = re.compile(r"\br\s*=", re.I)
_UP_WORDS = r"higher|greater|more|larger|longer|faster|increased|increase[sd]?|elevated|raised|rose|worse|frequent|likelier"
_DOWN_WORDS = r"lower|less|fewer|smaller|shorter|slower|reduced|reduction|reduces|reduce|decreased|decrease[sd]?|fell|declined|lowered"
_COMPARATIVE = re.compile(rf"\b(?P<w>{_UP_WORDS}|{_DOWN_WORDS})\b", re.I)
_UP_RE = re.compile(rf"^(?:{_UP_WORDS})$", re.I)
_SIG_WORDS = re.compile(r"\bsignificant(?:ly)?\b", re.I)
_NULL_WORDS = re.compile(r"\b(?:no(?:t)? (?:statistically )?significant(?:ly)?|did not (?:\w+ )?(?:differ|change|affect|alter|reduce|"
                         r"increase|decrease|improve|influence)|not (?:statistically )?(?:significantly )?different|no (?:clear |"
                         r"statistically significant |significant )?(?:difference|differences|effect|change)|"
                         r"(?:were|was) similar|did not differ clearly|comparable|n\.?s\.?(?=\W)|no evidence of (?:a )?difference)\b", re.I)
_NULL_RATIO_HINT = re.compile(r"\b(?:ratio|HR|RR|OR|IRR)\b", re.I)
_ADJ = re.compile(r"\b(?:after adjustment|adjusted|multivariable|multivariate)\b", re.I)
_UNADJ = re.compile(r"\b(?:unadjusted|crude|before adjustment|no adjustment)\b", re.I)


@dataclass
class Effect:
    measure: str            # ratio, difference, correlation, percent_pair, verbal
    point: float | None
    low: float | None
    high: float | None
    p: tuple[str, float] | None
    significant: bool | None
    direction: str          # increase, decrease, none, unclear (exposure relative to comparator)
    direction_basis: str
    sentence: Sentence
    subgroup: str = ""
    analysis: str = ""      # adjusted, unadjusted or ""
    order: str = "exposure_first"
    conflict: bool = False
    inherited_outcome: bool = False
    notes: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {"measure": self.measure, "point": self.point, "ci": [self.low, self.high] if self.low is not None else None,
                "p": list(self.p) if self.p else None, "significant": self.significant, "direction": self.direction,
                "direction_basis": self.direction_basis, "subgroup": self.subgroup, "analysis": self.analysis,
                "quote": self.sentence.text, "char_start": self.sentence.start, "char_end": self.sentence.end,
                "section": self.sentence.section, "conflict": self.conflict, "notes": list(self.notes)}


def _f(s: str) -> float:
    return float(s.replace("−", "-").replace("–", "-").replace("·", "."))


@dataclass
class Arms:
    exposure: list[str]         # stems that refer to the exposure arm
    comparator: list[str]       # stems that refer to the comparator arm
    exposure_text: str = ""
    comparator_text: str = ""
    linked_sentence: int | None = None
    exposure_status: str = "unclear"   # match, mismatch, unclear
    resolved_by: str = ""


_ASSIGN = re.compile(
    r"\b(?:randomi[sz]ed|randomly (?:assigned|allocated)|allocated|assigned|received|receive|given)\b(?:[^.;]{0,160}?)"
    r"(?:\bto\s+(?:receive\s+|either\s+)?|\breceived\s+|\breceive\s+)(?P<a>[^;]{2,140}?)\s*,?\s+(?:or|versus|vs\.?)\s+"
    r"(?P<b>(?:a |an |matching |identical |the )?[\w -]{2,60}?)(?=\s+(?:for|in|over|during|at|on|added|every|groups?|arms?|"
    r"from|each|and|with|$)|[,.;()]|$)", re.I)
_ASSIGN_AND = re.compile(r"\breceived\s+(?P<a>[^;,]{2,80}?)\s+and\s+(?P<b>(?:a |matching )?(?:placebo|sham|vehicle|control)[\w -]{0,30}?)"
                         r"\s+in (?:a )?random(?:ised|ized)? order", re.I)
_ACTIVE_OR_SHAM = re.compile(r"\b(?:an?\s+)?(?P<a>active|real|true)\s+or\s+(?P<b>sham|placebo|inactive|dummy)\s+(?P<thing>[\w-]+(?:\s+[\w-]+)?)", re.I)
_COMPARATOR_GENERIC = ("placebo", "control", "controls", "sham", "usual", "standard", "waiting", "wait-list", "waitlist",
                       "vehicle", "non-users", "nonusers", "non-use", "non-drinkers", "untreated", "dummy", "matching")
_EXPOSURE_GENERIC = ("intervention", "treatment", "treated", "active", "experimental", "users", "user", "drinkers", "consumers",
                     "programme", "program", "course", "exposed")


def resolve_arms(tree: Mapping[str, Any], exposure: str, comparator: str = "") -> Arms:
    """Which words in this paper refer to the exposure arm and which to the comparator arm."""
    exp_stems = {stem(t) for t in key_terms(exposure, _GENERIC_EXPOSURE)}
    comp_own = {stem(t) for t in key_terms(comparator, _GENERIC_EXPOSURE)}
    # Arms described with shared words ("patients who did / did not receive a prompt sheet") are told apart
    # only by the words they do not share.
    if exp_stems - comp_own:
        exp_stems, comp_own = exp_stems - comp_own, comp_own - exp_stems
    comp_stems = comp_own | {stem(t) for t in _COMPARATOR_GENERIC}
    arms = Arms(exposure=sorted(exp_stems | {stem(t) for t in _EXPOSURE_GENERIC}), comparator=sorted(comp_stems))
    named_anywhere = False
    for s in tree["sentences"]:
        st = _stems(s.text)
        if exp_stems and exp_stems & st:
            named_anywhere = True
        m = _ACTIVE_OR_SHAM.search(s.text)
        pair = None
        if m:
            pair = (f"{m.group('a')} {m.group('thing')}", f"{m.group('b')} {m.group('thing')}")
        else:
            m = _ASSIGN.search(s.text) or _ASSIGN_AND.search(s.text)
            if m:
                pair = (m.group("a"), m.group("b"))
        if not pair:
            continue
        a, b = pair
        a_st, b_st = _stems(a), _stems(b)
        if (b_st & comp_stems) and not (a_st & comp_stems - exp_stems):
            pass
        elif (a_st & comp_stems) and (b_st & exp_stems):
            a, b, a_st, b_st = b, a, b_st, a_st
        else:
            continue
        arms.linked_sentence = s.sid
        arms.exposure_text, arms.comparator_text = a.strip(), b.strip()
        a_key = {stem(t) for t in key_terms(a, _GENERIC_EXPOSURE)} - comp_stems
        arms.exposure = sorted(set(arms.exposure) | a_key)
        arms.comparator = sorted(set(arms.comparator) | ({stem(t) for t in key_terms(b, frozenset())} - exp_stems))
        if not exp_stems:
            arms.exposure_status = "unclear"
        elif a_st & exp_stems:
            arms.exposure_status, arms.resolved_by = "match", "allocation_sentence"
        elif a_key:
            # The allocated arm is named with words the exposure does not share (a different compound).
            arms.exposure_status, arms.resolved_by = "mismatch", "allocation_sentence"
        break
    if arms.exposure_status == "unclear" and named_anywhere:
        arms.exposure_status, arms.resolved_by = "match", "named_in_paper"
    if arms.exposure_status == "unclear" and exp_stems and not named_anywhere:
        arms.exposure_status, arms.resolved_by = "not_named", ""
    return arms


def _mentions(stems_wanted: Iterable[str], text: str) -> list[int]:
    """Character positions where a stem of ``stems_wanted`` occurs in ``text``."""
    want = set(stems_wanted)
    return [m.start() for m in _TOKEN.finditer(text.lower()) if stem(m.group(0)) in want or
            any(stem(p) in want for p in m.group(0).split("-") if p)]


def _which_arm(text: str, arms: Arms) -> str:
    e = bool(_mentions(arms.exposure, text))
    c = bool(_mentions(arms.comparator, text))
    return "exposure" if e and not c else "comparator" if c and not e else "both" if e and c else ""


def _mask(text: str, phrases: Iterable[str]) -> str:
    for p in phrases:
        if p and len(p) > 3:
            text = re.sub(re.escape(p), lambda m: "x" * len(m.group(0)), text, flags=re.I)
    return text


_VERB_FORMS = frozenset("""increased increases increase raised rose reduced reduces reduce reduction decreased decreases decrease
fell declined lowered lowers""".split())
_QUANTITY_AFTER = re.compile(r"\s+than\s+(?:\d|a |an |one|two|three|four|five|six|seven|eight|nine|ten|half|twice|once)", re.I)


_CHANGE_BY = re.compile(rf"\b(?P<v>fell|dropped|declined|decreased|rose|increased|grew)\s+(?:by\s+)?(?:an average of\s+|on average\s+)?"
                        rf"{_NUM}\s*(?:[\w%-]+\s+){{0,3}}?(?P<c>more|less|further|fewer)\b(?P<rest>.{{0,90}})", re.I)


def verbal_direction(sentence: str, arms: Arms, mask: Sequence[str] = ()) -> tuple[str, str]:
    """Direction of the exposure arm relative to the comparator from comparative wording, with arm order.

    Returns (direction, basis). ``unclear`` when the arms or the wording cannot be placed.
    """
    text = _mask(sentence, mask)
    # "Scores fell by 8 points more with X than placebo": the change verb carries the direction, "more"/"less"
    # only says which arm changed further.
    cb = _CHANGE_BY.search(text)
    if cb:
        prep = re.match(r"\s*(?:with|in|among|for|on)\s+(?:the\s+)?(?P<g>[^,;()]{1,60}?)(?:\s+than\b|[,;().]|$)", cb.group("rest"))
        holder = _which_arm(prep.group("g"), arms) if prep else ""
        if holder in ("exposure", "comparator"):
            d = cb.group("v").lower() in ("rose", "increased", "grew")
            if cb.group("c").lower() in ("less", "fewer"):
                d = not d
            if holder == "comparator":
                d = not d
            return ("increase" if d else "decrease"), f"comparative:{cb.group('v').lower()}-{cb.group('c').lower()}:{holder}"
    for m in _COMPARATIVE.finditer(text):
        word = m.group("w").lower()
        up = bool(_UP_RE.match(word))
        if _QUANTITY_AFTER.match(text[m.end():]):
            continue   # "more than three hours" is a quantity, not a comparison
        after = text[m.end(): m.end() + 120]
        before = text[max(0, m.start() - 140): m.start()]
        than = re.search(r"\bthan\b", after)
        holder = ""
        verb = word in _VERB_FORMS and not re.search(r"\b(?:was|were|been|be|is|are)\s+(?:\w+\s+)?$", before)
        if not verb:
            # "... lower with X than Y", "fewer infections with perivaxin", "lower in the walking group"
            prep = re.match(r"\s*(?:[\w-]+\s+){0,4}?(?:with|in|among|for|on|after|following|from)\s+(?:the\s+)?(?P<g>[^,;()]{1,60})",
                            after[: than.start()] if than else after)
            if prep:
                holder = _which_arm(prep.group("g"), arms)
        if holder in ("", "both"):
            # Subject before the word: "Placebo recipients had fewer infections than ...", "X reduced Y"
            clause = re.split(r"[;,(]|\bwhereas\b|\bbut\b", before)[-1]
            holder = _which_arm(clause, arms)
        if holder in ("", "both") and than and not verb:
            ref = _which_arm(after[than.end(): than.end() + 60], arms)
            holder = {"exposure": "comparator", "comparator": "exposure"}.get(ref, "")
        if holder in ("exposure", "comparator"):
            outcome_down = bool(re.match(r"\s*(?:weight\s+)?(?:loss|losses|reduction)\b", after)) or \
                bool(re.search(r"\b(?:loss|lost)\b", before[-25:]))
            d = up if holder == "exposure" else not up
            if outcome_down and "weight" in (before + after).lower():
                d = not d
            return ("increase" if d else "decrease"), f"comparative:{word}:{holder}"
    return "unclear", ""


_PCT_PAIR = re.compile(rf"(?P<x>{_NUM})\s*(?:%|per (?:person-years?|100 person-years|1000))?\s*(?:of (?:the\s+)?|in (?:the\s+)?|with\s+)(?P<ga>[^,;()]{{1,50}}?)"
                       rf"\s+(?:and|vs\.?|versus|compared with)\s+(?P<y>{_NUM})\s*(?:%|per (?:person-years?|100 person-years|1000))?\s*"
                       rf"(?:of (?:the\s+)?|in (?:the\s+)?|with\s+)(?P<gb>[^,;()]{{1,50}})", re.I)


def _order_reversed(sentence: str, arms: Arms) -> bool:
    """True when the sentence says the ratio or difference is comparator relative to exposure."""
    m = re.search(r"\b(?:for|of)\s+(?P<a>[\w -]{1,40}?)\s+(?:versus|vs\.?|compared with|relative to)\s+(?P<b>[\w -]{1,40})", sentence, re.I)
    if m and _which_arm(m.group("a"), arms) == "comparator" and _which_arm(m.group("b"), arms) == "exposure":
        return True
    m = re.search(r"\b(?P<a>[\w-]+)\s+minus\s+(?P<b>[\w-]+)", sentence, re.I)
    return bool(m and _which_arm(m.group("a"), arms) == "comparator")


def parse_effects(sentence: Sentence, arms: Arms, mask: Sequence[str] = ()) -> list[Effect]:
    """Every effect statistic in a sentence, with direction relative to the exposure arm."""
    text = sentence.text
    out: list[Effect] = []
    verbal, vbasis = verbal_direction(text, arms, mask)
    reversed_order = _order_reversed(text, arms)
    p_all = [(m.group("op").replace("&lt;", "<").replace("&gt;", ">"), _f(m.group("v"))) for m in _P.finditer(text)]
    last_measure = ""
    cis = list(_CI.finditer(text))
    for i, m in enumerate(cis):
        lo, hi = sorted((_f(m.group("lo")), _f(m.group("hi"))))
        prev_end = cis[i - 1].end() if i else 0
        window = text[max(prev_end, m.start() - 170): m.start()]
        nums = list(re.finditer(rf"(?<![\w.])(?P<n>{_NUM})(?!\s*%\s*CI)(?![\d])", window))
        nums = [n for n in nums if not re.match(r"\s*(?:%|per cent)?\s*(?:of|in)\s+\d", window[n.end():])]
        point = _f(nums[-1].group("n")) if nums else None
        if point is not None and re.match(r"\s*(?:mg|g|ml|patients|participants|adults|children|years?|weeks?|months?|days?)\b",
                                          window[nums[-1].end():], re.I) and not (lo <= point <= hi):
            point = None
        # the measure named nearest before the interval: "(risk difference -0.7, 95% CI ...)" after "nausea or vomiting"
        last_r = max((x.end() for x in _RATIO.finditer(window)), default=-1)
        last_d = max((x.end() for x in _DIFF.finditer(window)), default=-1)
        kind = "ratio" if last_r > last_d else "difference" if last_d >= 0 else ""
        if not kind and re.search(r"\b(?:it|this) was\b", window) and last_measure:
            kind = last_measure
        if not kind:
            kind = "ratio" if lo > 0 and hi > 0 and point is not None and 0 < point < 10 and lo < 1.0 < hi * 1.0 and \
                   _NULL_RATIO_HINT.search(text) else "difference"
        last_measure = kind
        null = 1.0 if kind == "ratio" else 0.0
        if point is not None and not (lo - 1e-9 <= point <= hi + 1e-9):
            # "6 mmHg lower ... (95% CI -8 to -4)": the size is written unsigned and the interval carries the sign.
            point = -point if kind == "difference" and lo - 1e-9 <= -point <= hi + 1e-9 else None
        significant = not (lo <= null <= hi)
        signed = any(v < 0 for v in (lo, hi, point if point is not None else 0))
        est = point if point is not None else (lo + hi) / 2
        basis, direction = "", "unclear"
        if kind == "ratio":
            direction = "increase" if est > 1 else "decrease" if est < 1 else "none"
            basis = "ratio"
            if reversed_order:
                direction = {"increase": "decrease", "decrease": "increase"}.get(direction, direction)
                basis = "ratio:reversed_order"
        elif signed or (point is not None and point == 0):
            direction = "increase" if est > 0 else "decrease" if est < 0 else "none"
            basis = "signed_difference"
            if reversed_order:
                direction = {"increase": "decrease", "decrease": "increase"}.get(direction, direction)
                basis += ":reversed_order"
        else:
            direction, basis = verbal, "unsigned_difference+" + (vbasis or "no_wording")
        conflict = False
        if basis in ("ratio", "signed_difference") and verbal in ("increase", "decrease") and direction in ("increase", "decrease") \
                and verbal != direction and not reversed_order:
            # Wording and numbers disagree: the wording may describe another variable, but the claim is not safe.
            conflict = True
        # subgroup label: "In women (n=3,600), the hazard ratio was ..."; "in men it was ..."
        head = text[prev_end: m.start()]
        sub = re.search(r"(?:^|[;.]\s*)(?:in|among)\s+(?P<g>(?:[\w-]+\s+){0,3}?(?:women|men|girls|boys|children|adults|"
                        r"patients|participants|[\w-]+-(?:positive|negative)\s+patients|[\w-]+\s+subgroup))\b", head, re.I) or \
            re.search(r"(?:^|[;.]\s*)(?:in|among)\s+(?:the\s+)?(?:[\d,]+\s+)?(?:participants|patients|adults|people|women|men)\s+"
                      r"(?P<g>(?:with|without|who)\s+[^,;()]{2,50})", head, re.I)
        if not sub:
            # "0.55 (95% CI 0.45 to 0.67) in KX-positive and 1.04 (...) in KX-negative patients": the label follows
            sub = re.match(r"\s*\)?\s*(?:in|among)\s+(?:the\s+)?(?P<g>[\w-]+(?:-(?:positive|negative))?(?:\s+(?:patients|participants|"
                           r"women|men|adults|children))?)(?=\s+(?:and|patients|participants|tumou?rs|subgroup)\b|[,;.)]|$)",
                           text[m.end(): m.end() + 60], re.I)
            if sub and not re.search(r"-(?:positive|negative)|\b(?:women|men|girls|boys|children)\b", sub.group("g"), re.I):
                sub = None
        analysis = "unadjusted" if _UNADJ.search(head) else "adjusted" if _ADJ.search(head) else ""
        p_here = next(((op, v) for op, v in p_all if text.find("p", m.end()) >= 0), None) if p_all else None
        e = Effect(kind, point, lo, hi, p_here, significant, direction if significant else "none", basis, sentence,
                   subgroup=(sub.group("g").strip().lower() if sub else ""), analysis=analysis,
                   order="comparator_first" if reversed_order else "exposure_first", conflict=conflict)
        if not significant:
            e.notes.append(f"confidence interval includes {null:g}")
        out.append(e)
    if not cis:
        # p-values and words carry significance; percentages per arm or wording carry direction.
        pair = _PCT_PAIR.search(_mask(text, mask))
        pair_dir = "unclear"
        if pair:
            ga, gb = _which_arm(pair.group("ga"), arms), _which_arm(pair.group("gb"), arms)
            x, y = _f(pair.group("x")), _f(pair.group("y"))
            if ga == "comparator" and gb == "exposure":
                x, y, ga, gb = y, x, gb, ga
            if ga == "exposure" and gb == "comparator" and x != y:
                pair_dir = "increase" if x > y else "decrease"
        direction = pair_dir if pair_dir != "unclear" else verbal
        basis = "arm_values" if pair_dir != "unclear" else vbasis
        sig: bool | None = None
        p = p_all[0] if p_all else None
        if p:
            op, v = p
            if op in ("<", "≤"):
                sig = True if v <= 0.05 else None
            elif op == "=":
                sig = v < 0.05
            else:
                sig = False if v >= 0.05 else None
        if _NULL_WORDS.search(text):
            sig = False if sig is None or sig is False else sig
        elif sig is None and _SIG_WORDS.search(text) and not re.search(r"\bnot\b|\bno\b", text, re.I):
            sig = True
        if direction in ("increase", "decrease") or sig is False:
            measure = "percent_pair" if pair_dir != "unclear" else "verbal"
            out.append(Effect(measure, None, None, None, p, sig, (direction if sig else "none") if sig is not None else direction,
                              basis or ("null_wording" if sig is False else ""), sentence,
                              analysis="unadjusted" if _UNADJ.search(text) else "adjusted" if _ADJ.search(text) else ""))
    elif verbal in ("increase", "decrease"):
        for e in out:
            if e.direction_basis.startswith("unsigned") and e.direction == "unclear" and e.significant:
                e.direction = verbal
    return out


# --------------------------------------------------------------------------- outcome linking and retrieval

_OUTCOME_ABSENT = re.compile(r"\b(?:was|were)\s+not\s+(?:reported|analy[sz]ed|assessed|recorded|measured|collected|studied|examined|"
                             r"a (?:prespecified|pre-specified) outcome|included)\b", re.I)
_FILL = r"(?:[^.;()]|\([^)]*\))"
_STATS_ONLY = re.compile(rf"^(?:{_FILL}{{0,90}}?,\s*)?(?:the\s+)?(?:mean\s+|median\s+|adjusted\s+|pooled\s+|overall\s+)?(?:\w+\s+){{0,2}}"
                         rf"(?:hazard ratio|risk ratio|odds ratio|rate ratio|ratio|difference|change|(?-i:a?HR|RR|a?OR|IRR))\b{_FILL}{{0,90}}?\b(?:was|were|of)\b", re.I)
_QUESTION = re.compile(r"\b(?:we (?:aimed|sought|asked|investigated|examined|assessed|evaluated|tested)|aim(?:ed)? (?:of|to|was)|"
                       r"objective|purpose|to (?:determine|assess|evaluate|investigate|examine|test) (?:whether|if|the)|hypothes)", re.I)


def outcome_terms(outcome: str) -> list[str]:
    return key_terms(re.sub(r"\b(?:at|over|within|after|by)\s+\d+\s*\w+", " ", outcome), _GENERIC_OUTCOME)


def outcome_score(terms: Sequence[str], text: str) -> float:
    """Share of the outcome's key terms present in ``text``, the head noun optionally counted twice."""
    if not terms:
        return 0.0
    have = _stems(text)
    hit = [stem(t) in have or any(stem(p) in have for p in t.split("-") if len(p) >= 4) for t in terms]
    # The last term is usually the head noun ("recurrence" in "kidney stone recurrence"), so it may count double.
    headed = (sum(hit) + hit[-1]) / (len(terms) + 1)
    return round(max(sum(hit) / len(terms), headed), 4)


def _section_weight(section: str) -> float:
    if "result" in section or "finding" in section:
        return 1.0
    if "conclusion" in section or "abstract" in section:
        return 0.7
    if section == "body":
        return 0.8
    if "discussion" in section:
        return 0.4
    if "method" in section or "background" in section or "introduction" in section:
        return 0.1
    return 0.5


@dataclass
class Retrieved:
    sentence: Sentence
    score: float
    outcome_score: float
    outcome_link: str           # named, inherited, unstated
    effects: list[Effect]
    linked: list[int]           # sentence ids this reading depends on (allocation, inherited outcome)


# A result sentence that refers back to the outcome without naming it: a generic subject ("Scores", "The
# difference", "Values") or a word of the outcome in another form or unit ("walked ... metres" for walk distance).
_GENERIC_SUBJECT = re.compile(r"^(?:(?:at|after|by|over) (?:\d+|one|two|three|six|twelve) (?:days?|weeks?|months?|years?),?\s*)?(?:the\s+)?(?P<mods>(?:[\w-]+\s+){0,2}?)(?:mean\s+|median\s+|average\s+)?"
                              r"(?:scores?|values?|results?|differences?)\b", re.I)
_ESTIMATE = re.compile(r"\b(?:95\s*%|confidence interval|CI)\b|\bp\s*[<=>≤]", re.I)
_MEASURE_WORDS = (
    (re.compile(r"\b(?:scale|score|questionnaire|index|inventory)\b", re.I), re.compile(r"\bscor(?:e|es|ed|ing)\b", re.I)),
    (re.compile(r"\bdistance\b", re.I), re.compile(r"\b(?:metres?|meters?|km|kilomet(?:re|er)s?|miles?)\b", re.I)),
    (re.compile(r"\b(?:weight|body mass)\b", re.I), re.compile(r"\b(?:kg|kilograms?|pounds?|lb)\b", re.I)),
)
_NAMED_OTHER = ("blood", "pressure", "marker", "biomarker", "level", "levels", "concentration", "score", "scores")
_OTHER_OUTCOME = re.compile(r"\b(?:secondary|other|another|safety|adverse)\b", re.I)


_OUTCOME_NOUNS = re.compile(r"\b(?:mortality|death|deaths|stroke|strokes|infarction|fractures?|hospitali[sz]ations?|admissions?|"
                            r"readmissions?|falls?|dialysis|relapse|remission|survival|progression|hypotension|syncope|"
                            r"adverse|bleeding|infections?|exacerbations?)\b", re.I)
_OUTCOME_SYNONYMS = {"death": "mortal", "deaths": "mortal", "mortality": "mortal", "survival": "mortal",
                     "admission": "hospit", "admissions": "hospit", "hospitalization": "hospit",
                     "hospitalisation": "hospit", "hospitalizations": "hospit", "hospitalisations": "hospit"}


def _outcome_nouns(text: str) -> set[str]:
    return {_OUTCOME_SYNONYMS.get(w.lower(), stem(w)) for w in _OUTCOME_NOUNS.findall(text)}


_PRIMARY_REF = re.compile(r"\bthe primary (?:outcome|end ?point|composite)\b", re.I)
# "events were more frequent", "had a higher risk": a generic outcome word right after the sentence that named it
_GENERIC_REF = re.compile(r"\b(?:events?|risk|incidence|rates?|hazard|odds|(?-i:a?HR|RR|a?OR|IRR))\b", re.I)


def _refers_to_outcome(text: str, terms: Sequence[str], outcome: str, named: str = "") -> bool:
    """Does a result sentence refer back to the outcome named in ``named`` (the sentence that names it)?"""
    if _OTHER_OUTCOME.search(text):
        return False
    if _PRIMARY_REF.search(text) and re.search(r"\bprimary\b", named, re.I):
        return True
    # "All-cause mortality was also lower ..." names an outcome of its own: it does not refer back
    if _outcome_nouns(text) - _outcome_nouns(outcome) - _stems(outcome):
        return False
    if _GENERIC_REF.search(text) and not any(stem(w) in _stems(text) for w in _NAMED_OTHER) and \
            not re.search(r"\b(?:outcome|end ?point)\b", text, re.I):
        return True
    g = _GENERIC_SUBJECT.search(text.strip())
    if g:
        # "Vitality scores ..." only when "vitality" is in the sentence that named the outcome
        mods = [w for w in re.findall(r"[a-z][\w-]*", g.group("mods").lower()) if w not in _STOP]
        if all(stem(w) in _stems(named + " " + outcome) for w in mods):
            return True
    toks = re.findall(r"[a-z]+", text.lower())
    inflected = any(len(t) >= 4 and any(w != t and w.startswith(t) and len(w) - len(t) <= 3 for w in toks)
                    for term in terms for t in term.split("-"))
    unit = any(out_rx.search(outcome) and in_rx.search(text) for out_rx, in_rx in _MEASURE_WORDS)
    return inflected or unit


def retrieve(tree: Mapping[str, Any], arms: Arms, outcome: str, *, k: int = 5, mask: Sequence[str] = ()) -> list[Retrieved]:
    """Sentences that report an effect on the outcome, best first, with the sentences they are linked to."""
    terms = outcome_terms(outcome)
    sents: list[Sentence] = tree["sentences"]
    rows: list[Retrieved] = []
    last_outcome: dict[int, tuple[int, float]] = {}
    primary = None
    by_sid = {s.sid: s for s in sents}
    for s in sents:
        if re.search(r"\bprimary (?:\w+ )?(?:outcome|end ?point|composite)\b", s.text, re.I) and (
                outcome_score(terms, s.text) >= 0.5 or (primary is None and re.search(r"\bprimary\b", outcome, re.I))):
            # the proposition asks about the primary outcome: the sentence that defines it is the outcome's name
            primary = (s.sid, max(outcome_score(terms, s.text), 0.5))
    for s in sents:
        osc = outcome_score(terms, s.text)
        absent = bool(_OUTCOME_ABSENT.search(s.text)) and osc >= 0.5
        if absent:
            last_outcome.pop(s.paragraph, None)
            continue
        link = "named" if osc >= 0.5 else ""
        linked = []
        own_outcome = _outcome_nouns(s.text) - _outcome_nouns(outcome) - _stems(outcome)
        if not link and own_outcome:
            pass  # names an outcome of its own ("The annual rates of death from any cause ..."): not inherited
        elif not link and _STATS_ONLY.search(s.text):
            prev = last_outcome.get(s.paragraph)
            if prev:
                link, linked, osc = "inherited", [prev[0]], prev[1]
            elif primary:
                link, linked, osc = "inherited", [primary[0]], primary[1]
            else:
                link, osc = "unstated", 0.25
        elif not link and (last_outcome.get(s.paragraph) or primary) and _ESTIMATE.search(s.text) and \
                _refers_to_outcome(s.text, terms, outcome, by_sid[(last_outcome.get(s.paragraph) or primary)[0]].text):
            # "Scores fell by 8 points ..." or "walked 38 metres less ..." after a sentence that names the outcome:
            # the result refers back to it. Linked only to a named outcome sentence, never left unstated.
            prev = last_outcome.get(s.paragraph) or primary
            if prev:
                link, linked, osc = "inherited", [prev[0]], prev[1]
        if osc >= 0.5 and link == "named":
            last_outcome[s.paragraph] = (s.sid, osc)
        if not link or _QUESTION.search(s.text):
            continue
        effects = parse_effects(s, arms, mask)
        if not effects:
            continue
        arm_hit = bool(_mentions(arms.exposure, s.text)) + bool(_mentions(arms.comparator, s.text))
        stat = max((2 if e.low is not None else 1 if e.p or e.significant is not None else 0.5) for e in effects)
        score = osc * 3 + arm_hit * 0.5 + stat + _section_weight(s.section) * 1.5
        if arms.linked_sentence is not None:
            linked = sorted(set(linked + [arms.linked_sentence]))
        rows.append(Retrieved(s, round(score, 4), osc, link, effects, linked))
        for e in effects:
            e.inherited_outcome = link != "named"
    rows.sort(key=lambda r: (-r.score, r.sentence.sid))
    return rows[:k]


# --------------------------------------------------------------------------- gate

FEATURES = ("outcome_score", "outcome_link", "exposure_in_sentence", "comparator_in_sentence", "has_ci", "has_p",
            "measure_ratio", "measure_difference", "measure_words", "basis_numeric", "basis_wording", "direction_conflict",
            "significant", "n_effects_in_sentence", "results_section", "abstract_section", "retrieval_score",
            "retrieval_margin", "n_candidates", "sentence_words", "negations", "arms_from_allocation", "exposure_status",
            "label_increase", "label_decrease", "label_none", "subgroup", "adjusted", "unadjusted", "reversed_order")


def claim_label(effect: Effect) -> str:
    """increase, decrease or none from a parsed effect; abstain when direction or significance is missing."""
    if effect.significant is False:
        return "none"
    if effect.significant and effect.direction in ("increase", "decrease"):
        return effect.direction
    if effect.significant is None and effect.direction in ("increase", "decrease") and effect.direction_basis.startswith(("verb", "comparative")):
        return "abstain"
    return "abstain"


def gate_features(row: Retrieved, effect: Effect, rows: Sequence[Retrieved], arms: Arms) -> list[float]:
    text = row.sentence.text
    label = claim_label(effect)
    margin = row.score - (rows[1].score if len(rows) > 1 and rows[0] is row else rows[0].score if rows and rows[0] is not row else 0.0)
    return [row.outcome_score, {"named": 0, "inherited": 1, "unstated": 2}[row.outcome_link],
            float(bool(_mentions(arms.exposure, text))), float(bool(_mentions(arms.comparator, text))),
            float(effect.low is not None), float(effect.p is not None), float(effect.measure == "ratio"),
            float(effect.measure == "difference"), float(effect.measure in ("verbal", "percent_pair")),
            float(effect.direction_basis.startswith(("ratio", "signed"))),
            float("comparative" in effect.direction_basis or "verb" in effect.direction_basis),
            float(effect.conflict), float(bool(effect.significant)), float(len(row.effects)),
            float("result" in row.sentence.section), float(row.sentence.section.startswith("abstract")),
            row.score, margin, float(len(rows)), float(len(text.split())),
            float(len(re.findall(r"\b(?:not|no|neither|nor|without)\b", text, re.I))), float(arms.linked_sentence is not None),
            {"match": 1.0, "unclear": 0.0, "not_named": -1.0, "mismatch": -2.0}[arms.exposure_status],
            float(label == "increase"), float(label == "decrease"), float(label == "none"), float(bool(effect.subgroup)),
            float(effect.analysis == "adjusted"), float(effect.analysis == "unadjusted"), float(effect.order == "comparator_first")]


class TreeModel:
    """Evaluates a LightGBM text model in pure Python (numerical splits only), so the app needs no lightgbm."""

    def __init__(self, model_text: str):
        self.trees: list[dict[str, list[float]]] = []
        self.feature_names: list[str] = []
        current: dict[str, list[float]] | None = None
        for line in model_text.splitlines():
            if line.startswith("feature_names="):
                self.feature_names = line.split("=", 1)[1].split()
            elif line.startswith("Tree="):
                current = {}
                self.trees.append(current)
            elif current is not None and "=" in line:
                key, value = line.split("=", 1)
                if key in ("split_feature", "threshold", "decision_type", "left_child", "right_child", "leaf_value", "num_leaves"):
                    current[key] = [float(v) for v in value.split()]
            elif line.startswith("end of trees"):
                current = None

    def raw(self, x: Sequence[float]) -> float:
        total = 0.0
        for t in self.trees:
            if int(t.get("num_leaves", [1])[0]) <= 1:
                total += t["leaf_value"][0]
                continue
            node = 0
            while node >= 0:
                f = int(t["split_feature"][node])
                v = x[f]
                dt = int(t["decision_type"][node])
                if dt & 1:
                    raise ValueError("categorical splits are not supported")
                missing_type = (dt >> 2) & 3
                default_left = bool(dt & 2)
                if (missing_type == 2 and (v is None or (isinstance(v, float) and math.isnan(v)))) or \
                        (missing_type == 1 and v == 0.0 and False):
                    go_left = default_left
                elif v is None or (isinstance(v, float) and math.isnan(v)):
                    go_left = default_left
                else:
                    go_left = v <= t["threshold"][node]
                node = int(t["left_child"][node] if go_left else t["right_child"][node])
            total += t["leaf_value"][~node]
        return total

    def probability(self, x: Sequence[float]) -> float:
        return 1.0 / (1.0 + math.exp(-self.raw(x)))


_MODEL: TreeModel | None = None
_MODEL_META: dict[str, Any] = {}


def load_gate() -> tuple[TreeModel | None, dict[str, Any]]:
    """The trained gate model shipped with the package, or (None, {}) if none is installed."""
    global _MODEL, _MODEL_META
    if _MODEL is None:
        try:
            from . import structured_gate_model as gm
        except ImportError:
            return None, {}
        _MODEL, _MODEL_META = TreeModel(gm.MODEL_TEXT), dict(gm.METADATA)
    return _MODEL, _MODEL_META


@dataclass
class Claim:
    """One reading of one source, after the gate. ``label`` is abstain unless every check passed."""
    label: str
    effect: Effect | None
    retrieved: Retrieved | None
    gate_probability: float | None
    gate: str
    checks: dict[str, bool]
    reasons: list[str]

    def as_dict(self) -> dict[str, Any]:
        return {"label": self.label, "gate": self.gate, "gate_probability": self.gate_probability, "checks": self.checks,
                "reasons": self.reasons, "effect": self.effect.as_dict() if self.effect else None,
                "outcome_link": self.retrieved.outcome_link if self.retrieved else None,
                "linked_sentences": self.retrieved.linked if self.retrieved else []}


def gate_claim(text: str, row: Retrieved | None, effect: Effect | None, rows: Sequence[Retrieved], arms: Arms, *,
               mode: str = "model", threshold: float | None = None) -> Claim:
    """Fixed checks first (fail closed), then the model's score. Never changes the reading, only keeps or drops it."""
    if row is None or effect is None:
        return Claim("abstain", None, None, None, "rules", {"evidence_found": False}, ["no sentence reports an effect on the outcome"])
    label = claim_label(effect)
    checks = {"evidence_found": True,
              "quote_verbatim": text[row.sentence.start: row.sentence.end] == row.sentence.text,
              "exposure_is_studied_arm": arms.exposure_status in ("match", "unclear"),
              "outcome_linked": row.outcome_link in ("named", "inherited", "unstated"),
              "direction_and_significance_read": label != "abstain",
              "no_wording_number_conflict": not effect.conflict}
    reasons = [k for k, ok in checks.items() if not ok]
    if reasons:
        return Claim("abstain", effect, row, None, "rules", checks, reasons)
    model, meta = load_gate()
    if mode == "rules" or model is None:
        return Claim(label, effect, row, None, "rules" if mode == "rules" else "rules_only_model_missing", checks, [])
    p = round(model.probability(gate_features(row, effect, rows, arms)), 4)
    bar = meta.get("threshold", 0.5) if threshold is None else threshold
    if p < bar:
        return Claim("abstain", effect, row, p, "model", checks, [f"gate probability {p} below {bar}"])
    return Claim(label, effect, row, p, "model", checks, [])


def read_paper(text: str, exposure: str, comparator: str, outcome: str, *, title: str = "", mode: str = "model",
               threshold: float | None = None) -> dict[str, Any]:
    """Tree, arms, retrieval and the gated claim for one paper and one intervention-comparator-outcome question."""
    tree = build_tree(text, title)
    arms = resolve_arms(tree, exposure, comparator)
    mask = [exposure] if re.search(r"\b(?:more|less|fewer|greater|higher|lower) than\b", exposure, re.I) else []
    rows = retrieve(tree, arms, outcome, mask=mask)
    row = rows[0] if rows else None
    effect = _primary_effect(row.effects) if row else None
    claim = gate_claim(text, row, effect, rows, arms, mode=mode, threshold=threshold)
    return {"tree": tree, "arms": arms, "retrieved": rows, "claim": claim}


def _primary_effect(effects: Sequence[Effect], population: str = "") -> Effect | None:
    if not effects:
        return None
    pool = list(effects)
    if any(e.analysis == "adjusted" for e in pool) and any(e.analysis == "unadjusted" for e in pool):
        pool = [e for e in pool if e.analysis != "unadjusted"]
    if population:
        pop = _stems(population)
        hit = [e for e in pool if e.subgroup and _stems(e.subgroup) & pop - {stem("patients"), stem("participants"), stem("adults")}]
        if hit:
            return hit[0]
    overall = [e for e in pool if not e.subgroup]
    pool = overall or pool
    return sorted(pool, key=lambda e: (e.low is None, e.conflict))[0]
