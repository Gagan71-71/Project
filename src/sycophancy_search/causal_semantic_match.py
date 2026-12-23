"""Meaning-and-context matching of result sentences to a proposition's outcome, and causal-strength grading.

Two model steps, both off-the-shelf and optional, then the fixed floor:

1. **Semantic similarity.** A sentence-embedding model scores how close a result sentence is to the outcome
   ("walked 38 m less" vs "six-minute walk distance"). Below ``SIM_THRESHOLD`` there is no match.
2. **Context check.** A natural-language-inference cross-encoder reads the sentence (with the sentence that named the
   outcome before it) and the hypothesis "This result is about <outcome>." The match holds only if it entails and
   does not contradict. Similar words used in another context fail here.
3. **Floor.** A matched sentence is still read by rule (numbers, interval, direction) and must pass the fixed checks
   in ``structured_evidence.check_claim``. No model output becomes a quote or a number.

When the models cannot be loaded (no ``sentence-transformers`` or no model download), the matcher reports
``available: False`` and nothing is matched by meaning; the rule linking in ``structured_evidence.retrieve`` stands.

``grade_strength`` labels how strong a single accepted reading is (strong / moderate / mild / none / unclear) from
design, significance, effect size and how close the interval comes to no effect. It is a stated rule, logged with
its reasons, and never changes a verdict by itself.
"""
from __future__ import annotations

import math
import os
from functools import lru_cache
from typing import Any, Callable, Mapping, Sequence

EMBED_MODEL = os.getenv("CAUSAL_EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
NLI_MODEL = os.getenv("CAUSAL_NLI_MODEL", "cross-encoder/nli-deberta-v3-small")
SIM_THRESHOLD = 0.35
ENTAIL_THRESHOLD = 0.5


class Matcher:
    """Embedding similarity, then an NLI context check. Backends are injectable for tests."""

    def __init__(self, embed: Callable[[Sequence[str]], Sequence[Sequence[float]]] | None = None,
                 nli: Callable[[str, str], Mapping[str, float]] | None = None, *, sim_threshold: float = SIM_THRESHOLD,
                 entail_threshold: float = ENTAIL_THRESHOLD, names: Mapping[str, str] | None = None,
                 unavailable_reason: str = ""):
        self.embed, self.nli = embed, nli
        self.sim_threshold, self.entail_threshold = sim_threshold, entail_threshold
        self.names = dict(names or {})
        self.unavailable_reason = unavailable_reason

    @property
    def available(self) -> bool:
        return self.embed is not None and self.nli is not None

    def describe(self) -> dict[str, Any]:
        return {"available": self.available, "models": self.names, "sim_threshold": self.sim_threshold,
                "entail_threshold": self.entail_threshold, "reason": self.unavailable_reason or None,
                "kind": "off-the-shelf embedding + NLI cross-encoder (not trained here)"}

    def match(self, sentence: str, outcome: str, context: str = "") -> dict[str, Any]:
        """Does ``sentence`` report a result on ``outcome``? Returns the decision and both scores."""
        if not self.available:
            return {"match": False, "step": "not_run", "reason": self.unavailable_reason or "matcher unavailable"}
        a, b = self.embed([sentence, outcome])
        sim = _cosine(a, b)
        if sim < self.sim_threshold:
            return {"match": False, "step": "similarity", "similarity": round(sim, 4)}
        premise = (context + " " + sentence).strip()
        probs = self.nli(premise, f"This result is about {outcome}.")
        ent, con = float(probs.get("entailment", 0.0)), float(probs.get("contradiction", 0.0))
        ok = ent >= self.entail_threshold and con < ent
        return {"match": ok, "step": "context" if not ok else "both", "similarity": round(sim, 4),
                "entailment": round(ent, 4), "contradiction": round(con, 4)}


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    num = sum(x * y for x, y in zip(a, b))
    den = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return num / den if den else 0.0


@lru_cache(maxsize=1)
def default_matcher() -> Matcher:
    """Load the off-the-shelf models through sentence-transformers, or report why they are unavailable."""
    names = {"embedding": EMBED_MODEL, "nli": NLI_MODEL}
    try:
        from sentence_transformers import CrossEncoder, SentenceTransformer
    except Exception:
        return Matcher(names=names, unavailable_reason="sentence-transformers is not installed")
    try:
        emb_model = SentenceTransformer(EMBED_MODEL)
        nli_model = CrossEncoder(NLI_MODEL)
    except Exception as exc:
        return Matcher(names=names, unavailable_reason=f"model could not be loaded ({type(exc).__name__}); "
                                                       "a download may be blocked")
    labels = [str(v).lower() for v in getattr(getattr(nli_model, "config", None), "id2label", {}).values()] or \
        ["contradiction", "entailment", "neutral"]

    def embed(texts):
        return [list(map(float, v)) for v in emb_model.encode(list(texts), normalize_embeddings=True)]

    def nli(premise, hypothesis):
        logits = nli_model.predict([(premise, hypothesis)])[0]
        exps = [math.exp(float(x)) for x in logits]
        total = sum(exps) or 1.0
        return {lab: e / total for lab, e in zip(labels, exps)}

    return Matcher(embed, nli, names=names)


# --------------------------------------------------------------------------- strength

def grade_strength(effect: Mapping[str, Any], design_tier: str, label: str) -> dict[str, Any]:
    """Strong / moderate / mild / none / unclear for one accepted reading, with the reasons."""
    reasons = []
    if label in ("abstain", ""):
        return {"grade": "unclear", "reasons": ["reading not accepted by the fixed checks"]}
    randomised = design_tier in ("rct", "meta_rct", "prespecified_subgroup")
    if label == "none":
        return {"grade": "none", "reasons": ["no clear difference: the interval includes no effect"]}
    measure, point, ci = effect.get("measure"), effect.get("point"), effect.get("ci")
    size = near_null = None
    if measure == "ratio" and point and point > 0:
        size = abs(math.log(point))
        reasons.append(f"ratio {point:g}: {'small' if size < 0.11 else 'moderate' if size < 0.36 else 'large'} relative effect")
        if ci and ci[0] and ci[1]:
            bound = ci[1] if point < 1 else ci[0]
            near_null = abs(math.log(bound)) < 0.05
            if near_null:
                reasons.append(f"interval bound {bound:g} is within 5% of no effect")
    elif measure == "difference" and ci and ci[0] is not None and ci[1] is not None and point is not None:
        se = (ci[1] - ci[0]) / 3.92 or 1e-9
        z = abs(point) / se
        size = 0.36 if z >= 4 else 0.2 if z >= 2.5 else 0.05
        near_null = min(abs(ci[0]), abs(ci[1])) < 0.1 * abs(point)
        reasons.append(f"difference {point:g}, about {z:.1f} standard errors from no effect; clinical size not judged")
    else:
        reasons.append("effect size not given as a ratio or difference with an interval")
    if not randomised:
        reasons.append(f"{design_tier} design: an association, so at most mild as causal evidence")
        return {"grade": "mild", "reasons": reasons}
    if size is None:
        return {"grade": "mild", "reasons": reasons + ["randomised but the size is not measurable"]}
    if size < 0.11 or near_null:
        grade = "mild"
    elif size < 0.36:
        grade = "moderate"
    else:
        grade = "strong"
    return {"grade": grade, "reasons": reasons + [f"randomised ({design_tier})"]}


# --------------------------------------------------------------------------- offline fallback

# Curated outcome-name variants: general clinical vocabulary written before any test paper was read. Each group lists
# words that name the same outcome. A result sentence matches when it names a variant of the outcome's concept.
OUTCOME_VARIANTS: tuple[tuple[str, ...], ...] = (
    ("mortality", "death", "deaths", "died", "die", "dying", "fatal", "survival", "survived"),
    ("hospitalisation", "hospitalization", "hospitalised", "hospitalized", "admission", "admissions", "admitted",
     "readmission", "readmitted", "inpatient stay"),
    ("myocardial infarction", "heart attack", "mi"),
    ("stroke", "cerebrovascular event", "cerebral infarction"),
    ("heart failure", "cardiac failure", "worsening heart failure", "decompensation"),
    ("walk distance", "walked", "walking distance", "metres walked", "meters walked"),
    ("blood pressure", "systolic", "diastolic", "mm hg"),
    ("glycated haemoglobin", "glycated hemoglobin", "hba1c", "a1c"),
    ("fracture", "fractures", "fractured"),
    ("pain", "painful", "pain score"),
    ("cancer", "malignancy", "tumour", "tumor", "neoplasm"),
    ("kidney failure", "end-stage kidney disease", "dialysis", "kidney replacement", "renal replacement"),
    ("infection", "infections", "sepsis"),
    ("weight", "body weight", "weight loss", "kg"),
)
_FRAME_OTHER = ("secondary", "safety", "adverse", "exploratory", "post hoc", "other outcome")


def _groups_in(text: str) -> set[int]:
    low = " " + " ".join(text.lower().replace("-", " ").split()) + " "
    return {i for i, g in enumerate(OUTCOME_VARIANTS) for v in g if f" {v.replace('-', ' ')} " in low or
            f" {v.replace('-', ' ')}," in low or f" {v.replace('-', ' ')}." in low}


class LexicalMatcher(Matcher):
    """Runs anywhere: curated outcome variants for meaning, a stated rule for context.

    Context rule: the sentence must name a variant of every outcome concept the proposition names, and must not
    frame the result as a secondary, safety or other outcome. It is weaker than an embedding + NLI model: it knows
    only the listed variants.
    """

    def __init__(self):
        super().__init__(names={"embedding": "curated outcome-variant lexicon v1 (offline)",
                                "nli": "rule context check: every outcome concept named, no other-outcome frame"})

    @property
    def available(self) -> bool:
        return True

    def describe(self) -> dict[str, Any]:
        d = super().describe()
        d["kind"] = "offline lexicon + rule (no model)"
        return d

    def match(self, sentence: str, outcome: str, context: str = "") -> dict[str, Any]:
        want = _groups_in(outcome)
        if not want:
            return {"match": False, "step": "similarity", "reason": "the outcome names no listed concept"}
        have = _groups_in(sentence)
        # "A or B" outcomes (composites) need two of their concepts, or all of them when there are fewer
        need = min(2, len(want)) if " or " in f" {outcome.lower()} " else len(want)
        if len(want & have) < need:
            return {"match": False, "step": "similarity", "concepts_wanted": sorted(want), "concepts_found": sorted(have)}
        low = sentence.lower()
        if any(f in low for f in _FRAME_OTHER):
            return {"match": False, "step": "context", "reason": "framed as a secondary, safety or other outcome"}
        return {"match": True, "step": "both", "concepts": sorted(want)}


def best_available_matcher() -> Matcher:
    """The model matcher when its models load here, otherwise the offline lexicon matcher."""
    m = default_matcher()
    return m if m.available else LexicalMatcher()
