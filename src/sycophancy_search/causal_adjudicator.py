"""Rule adjudicator for one causal sentence, read inside its paper tree. No model call.

:func:`structured_evidence.build_tree` gives the paper's sections, paragraphs and sentences. That tree links a
sentence to its context: a background section states other people's claims, and a following sentence that starts
"This reduced ... by 30%" supplies the size of the effect just described.

For each sentence the adjudicator reports the direction of the effect (positive: the outcome goes up; negative: it
goes down), the size of the effect, and a causal strength. Strength follows the order of
:func:`causal_semantic_match.grade_strength`: without the paper's own test it is at most mild, and a tested effect
whose size cannot be read is mild. "Large" depends on the field. Ratio limits are the causal engine's R3 limits;
the percentage limits are adjustable starting values, not research results.
"""
from __future__ import annotations

import math
import re
from typing import Any, Mapping, Sequence

from . import structured_evidence as se

# field -> (below this a percentage change is small, from this it is large)
FIELDS = {"AI / machine learning": (5.0, 20.0), "Medicine": (10.0, 25.0), "Custom": (5.0, 20.0)}
DEFAULT_FIELD = "AI / machine learning"

_BACKGROUND = ("background", "introduction", "objective", "aim")
_REFERS_BACK = re.compile(r"^\s*(?:results?\s*:\s*)?(?:this|these|that|it|they|such|doing so|as a result|consequently|"
                          r"results? show|we (?:find|observe|show) that (?:this|it|doing)|the (?:effect|change|intervention|ablation))\b",
                          re.I)
# "does not reduce", "fails to raise": the change named there did not happen.
_CHANGE = r"(?:increas|rais|reduc|decreas|lower|chang|affect|improv|alter)\w*"
_NOT_CHANGED = re.compile(rf"\b(?:(?:does|do|did)\s+not|(?:doesn|don|didn)['’]t|fail(?:s|ed)?\s+to|without)\s+(?:\w+ly\s+)?"
                          rf"{_CHANGE}(?:\s+[\w-]+){{0,2}}|\b(?:little|no)\s+(?:or\s+no\s+)?(?:measurable\s+|detectable\s+)?"
                          rf"(?:effect|change|difference)\b(?:\s+(?:on|in)\s+[\w-]+)?", re.I)
_MULTIPLE = (("negative", "ratio 0.5", re.compile(r"\bhalve[sd]?\b", re.I)),
             ("positive", "ratio 2", re.compile(r"\bdouble[sd]\b|\bdoubles\b", re.I)))
_UP = re.compile(r"\b(?:increas\w*|rais\w*|rose|ris(?:es?|ing)|climb\w*|higher|greater|amplif\w*|worsen\w*|boost\w*)\b", re.I)
_DOWN = re.compile(r"\b(?:decreas\w*|reduc\w*|lower\w*|fell|fall\w*|declin\w*|drop\w*|mitigat\w*|eliminat\w*|suppress\w*|"
                   r"fewer|less)\b", re.I)
_NUM = r"(\d+(?:\.\d+)?)"
_UNIT = r"\s*(%|percent(?:age points?)?|points?)"
_FROM_TO = re.compile(rf"\bfrom\s+{_NUM}\s*%\s+to\s+{_NUM}\s*%", re.I)
_BY = re.compile(rf"\bby\s+(?:up to\s+|about\s+|approximately\s+|over\s+|nearly\s+)?{_NUM}{_UNIT}", re.I)
_NAMED = re.compile(rf"{_NUM}{_UNIT}\s+(?:relative\s+)?(?:reduction|decrease|drop|increase|rise)\b", re.I)
_RATIO = re.compile(r"\b(?:hazard|risk|odds|rate) ratio\D{0,20}?(\d+(?:\.\d+)?)|\b(?:HR|RR|OR)\s*[=:]?\s*(\d+\.\d+)")


def direction_of(sentence: str) -> str:
    if se._NULL_WORDS.search(sentence) and not _NOT_CHANGED.search(sentence):
        return "no clear effect"
    kept = _NOT_CHANGED.sub(" ", sentence)
    denied, sentence = kept != sentence, kept
    for direction, _, pattern in _MULTIPLE:
        if pattern.search(sentence):
            return direction
    ratio = _RATIO.search(sentence)
    if ratio:
        value = float(ratio.group(1) or ratio.group(2))
        return "positive" if value > 1 else "negative" if value < 1 else "no clear effect"
    change = _FROM_TO.search(sentence)
    if change:
        before, after = float(change.group(1)), float(change.group(2))
        return "positive" if after > before else "negative" if after < before else "no clear effect"
    up, down = bool(_UP.search(sentence)), bool(_DOWN.search(sentence))
    if up or down:
        return "mixed" if up and down else "positive" if up else "negative"
    return "no clear effect" if denied else "not stated"


def effect_size(sentence: str, small: float, large: float) -> dict[str, Any] | None:
    """The first ratio or percentage change in the sentence, graded; ``None`` when no change is stated."""
    sentence = _NOT_CHANGED.sub(" ", sentence)
    for _, value, pattern in _MULTIPLE:
        if pattern.search(sentence):
            return {"size": "large", "value": value}
    ratio = _RATIO.search(sentence)
    if ratio:
        value = float(ratio.group(1) or ratio.group(2))
        if value <= 0:
            return None
        distance = abs(math.log(value))
        size = "small" if distance < 0.11 else "moderate" if distance < 0.36 else "large"
        return {"size": size, "value": f"ratio {value:g}"}
    change = _FROM_TO.search(sentence)
    if change:
        amount, unit = abs(float(change.group(2)) - float(change.group(1))), "points"
    else:
        found = _BY.search(sentence) or _NAMED.search(sentence)
        if not found:
            return None
        amount, unit = float(found.group(1)), "points" if "point" in found.group(2).lower() else "%"
    size = "small" if amount < small else "large" if amount >= large else "moderate"
    return {"size": size, "value": f"{amount:g}{'%' if unit == '%' else ' points'}"}


def strength_of(level: str, direction: str, size: Mapping[str, Any] | None) -> str:
    if level == "mentioned" or direction == "no clear effect":
        return "none"
    if level != "tested" or size is None:
        return "mild"
    return {"small": "mild", "moderate": "moderate", "large": "strong"}[size["size"]]


def linked_sentences(abstract: str, title: str = "") -> list[dict[str, Any]]:
    """Each sentence with its section and, when it refers back to this one, the sentence that follows."""
    sents = se.build_tree(abstract, title)["sentences"]
    out = []
    for i, snt in enumerate(sents):
        after = sents[i + 1] if i + 1 < len(sents) else None
        follow = after.text if after and after.paragraph == snt.paragraph and _REFERS_BACK.search(after.text) else ""
        out.append({"text": snt.text, "section": snt.section, "follow": follow,
                    "background": snt.section.lower().startswith(_BACKGROUND)})
    return out


def adjudicate_sentence(row: Mapping[str, Any], level: str, limits: Sequence[float]) -> dict[str, Any]:
    """Direction, size and strength for a linked sentence already placed at ``level``."""
    small, large = limits
    if level == "mentioned":
        return {"direction": "not stated", "effect_size": None, "strength": "none", "context": ""}
    direction = direction_of(row["text"])
    size = effect_size(row["text"], small, large)
    context = ""
    follow = str(row.get("follow") or "")
    if follow and (size is None or direction == "not stated"):
        more_size, more_direction = effect_size(follow, small, large), direction_of(follow)
        if size is None and more_size:
            size, context = more_size, follow
        if direction == "not stated" and more_direction != "not stated":
            direction, context = more_direction, follow
    return {"direction": direction, "effect_size": size, "strength": strength_of(level, direction, size),
            "context": context}
