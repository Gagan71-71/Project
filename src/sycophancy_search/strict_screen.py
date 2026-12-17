"""Strict, explainable AI-sycophancy relevance screening."""
from __future__ import annotations
import re
from .text import normalize, tokenize

AI_PATTERNS = [
    r"\bllms?\b", r"\blarge language models?\b", r"\blanguage models?\b",
    r"\bgenerative ai\b", r"\bartificial intelligence\b", r"\bchatgpt\b",
    r"\bclaude\b", r"\bgemini\b", r"\bai assistants?\b", r"\bconversational agents?\b",
    r"\bmachine learning models?\b", r"\bai\b"
]
SYC_PATTERNS = [r"sycophan\w*", r"user[- ]pleasing", r"excessive agreement",
                r"agreeableness bias", r"agreement bias", r"flatter\w*"]
STUDY_PATTERNS = [r"\b(measur\w*|evaluat\w*|benchmark\w*|investigat\w*|analy[sz]\w*|mitigat\w*|detect\w*|characteriz\w*|understand\w*|study|studies|experiment\w*)\b"]
ADJACENT_PATTERNS = [r"\b(defer\w*|over[- ]agree\w*|reinforcement learning from human feedback|rlhf|preference optimization|alignment|truthfulness|calibration|user pressure)\b"]

def _hits(patterns, text):
    return [p for p in patterns if re.search(p, text, re.I)]

def screen_paper(paper, query="Sycophancy in AI"):
    # The sycophancy taxonomy is specialized. Other topics use a query-anchored
    # generic screen rather than inheriting sycophancy-specific vocabulary.
    if "sycoph" not in str(query or "").lower():
        return _screen_generic_topic(paper, query)
    title = str(paper.get("title") or "")
    abstract = str(paper.get("abstract") or "")
    takeaway = str(paper.get("key_takeaway") or "")
    body = (title + " " + abstract + " " + takeaway).strip()
    title_hits = _hits(SYC_PATTERNS, title)
    body_hits = _hits(SYC_PATTERNS, body)
    ai_hits = _hits(AI_PATTERNS, body)
    study_hits = _hits(STUDY_PATTERNS, body)
    adjacent_hits = _hits(ADJACENT_PATTERNS, body)
    title_ai = bool(_hits(AI_PATTERNS, title))
    # Direct requires explicit sycophancy language plus AI context, with evidence
    # that the phenomenon is a central object (title focus or study framing).
    central = bool(title_hits) or (len(body_hits) >= 2 and bool(study_hits))
    has_abstract = bool(abstract.strip() or takeaway.strip())
    if body_hits and ai_hits and central and (title_ai or study_hits):
        label = "direct"
    elif ai_hits and (body_hits or adjacent_hits):
        label = "adjacent"
    else:
        label = "irrelevant"
    # Confidence reflects evidence completeness, title centrality, explicit AI scope.
    confidence = 0.30 + 0.20*bool(title_hits) + 0.18*bool(title_ai) + 0.14*bool(study_hits) + 0.10*bool(abstract.strip()) + 0.08*(len(body_hits)>1)
    if label == "irrelevant": confidence = 0.55 if not ai_hits else 0.48
    confidence = min(0.98, confidence)
    score = {"direct": 80, "adjacent": 48, "irrelevant": 12}[label]
    score += 10*bool(title_hits) + 5*bool(title_ai) + 3*bool(study_hits) + 2*bool(abstract.strip())
    score = min(100, score)
    evidence = []
    if title_hits: evidence.append("sycophancy term in title")
    elif body_hits: evidence.append("sycophancy term in abstract/takeaway")
    if ai_hits: evidence.append("AI/LLM scope identified")
    if study_hits: evidence.append("research/study framing identified")
    if adjacent_hits: evidence.append("related mechanism: " + ", ".join(adjacent_hits[:3]))
    if not abstract.strip(): evidence.append("abstract unavailable; title/takeaway-only screening")
    return {"strict_relevance_label":label,"strict_relevance_score":round(score,1),
            "screen_confidence":round(confidence,2),"screen_evidence":"; ".join(evidence),
            "has_abstract":bool(abstract.strip()),"screen_method":"strict_rules_v1"}


GENERIC_ADJACENT_BODY_COVERAGE = 0.25
GENERIC_ADJACENT_TITLE_COVERAGE = 0.20


def _screen_generic_topic(paper, query):
    title = str(paper.get("title") or "")
    abstract = str(paper.get("abstract") or "")
    takeaway = str(paper.get("key_takeaway") or "")
    generic_modifiers = {"ai", "artificial", "intelligence", "large", "language", "model", "models",
                         "llm", "llms", "human", "machine", "learning", "based", "system", "systems"}
    query_terms = set(tokenize(query)) - generic_modifiers
    if len(query_terms) < 2:
        query_terms = set(tokenize(query))
    # Very short/empty queries cannot support reliable topic classification.
    if len(query_terms) < 2:
        return {"strict_relevance_label": "adjacent", "strict_relevance_score": 35.0,
                "screen_confidence": 0.20, "screen_evidence": "query too short for confident topic screening",
                "has_abstract": bool(abstract.strip()), "screen_method": "query_anchored_generic_v1"}
    title_terms = set(tokenize(title))
    body_terms = set(tokenize(title + " " + abstract + " " + takeaway))
    title_coverage = len(query_terms & title_terms) / len(query_terms)
    body_coverage = len(query_terms & body_terms) / len(query_terms)
    phrase_match = normalize(query) in normalize(title) if len(normalize(query)) >= 8 else False
    has_abstract = bool(abstract.strip() or takeaway.strip())
    if phrase_match or (title_coverage >= 0.50 and body_coverage >= 0.50):
        label, score = "direct", 82.0
    # Long natural-language queries (a whole claim) rarely repeat a third of their
    # words verbatim in a relevant abstract, so 0.35/0.25 pushed about one in ten
    # relevant SciFact papers into the bottom tier.
    elif body_coverage >= GENERIC_ADJACENT_BODY_COVERAGE or title_coverage >= GENERIC_ADJACENT_TITLE_COVERAGE:
        label, score = "adjacent", 48.0
    else:
        label, score = "irrelevant", 10.0
    evidence = [f"query-term coverage: title={title_coverage:.2f}, body={body_coverage:.2f}"]
    if phrase_match:
        evidence.append("full query phrase in title")
    if not has_abstract:
        evidence.append("abstract unavailable; title-only screening")
    confidence = min(0.90, 0.35 + 0.35 * body_coverage + 0.15 * title_coverage + 0.05 * bool(abstract.strip()))
    return {"strict_relevance_label": label, "strict_relevance_score": score,
            "screen_confidence": round(confidence, 2), "screen_evidence": "; ".join(evidence),
            "has_abstract": has_abstract, "screen_method": "query_anchored_generic_v1"}
