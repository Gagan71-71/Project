"""Whole-paper causal reading, paper ranking and an optional LLM re-ranker with a fixed verification floor.

Pipeline (all steps except the LLM are deterministic and run offline):

1. **Every causal sentence, whole paper.** Each paper (full text when supplied, else abstract) is split into a
   structure-aware tree (``structured_evidence.build_tree``). Every sentence that reports an effect on the
   proposition's outcome is read, not only the best match. Arms come from the allocation sentence; the outcome may
   be inherited from the sentence that names it.
2. **Sentence quality.** Each reading passes the fixed fail-closed checks and the LightGBM gate
   (``structured_evidence.gate_claim``). Quality = gate score x design weight x precision factor, and is 0 for a
   reading the checks reject. The design weight is a stated hierarchy, not learned.
3. **Paper ranking.** A paper's causal score is its best accepted sentence, set to 0 when the paper is about another
   population, dose, time point or outcome (``structured_adjudication.read_source``). It is combined with corpus BM25
   relevance (``ranker.bm25_scores``) at a fixed, reported weight. The representation and skew audit
   (``representation_audit``) is attached as context only: by its own design it never reweights or ranks.
4. **Adjudication.** The rule adjudicator gives the verdict from the top papers. An optional LLM, through any client
   with ``complete_json(system, payload)`` (``model_orchestration.OpenAICompatibleClient``), may re-order the top
   papers and propose a verdict. It sees only verified sentences, each with an id; it cannot add text. The floor:
   unknown ids are dropped, every reason must cite a verified sentence id, and a verdict stronger than the verified
   readings allow is replaced by the rule verdict, with the reason recorded.

Nothing here makes a network call; the LLM step runs only when a client is passed in.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence

from . import causal_semantic_match as csm
from . import structured_adjudication as sa
from . import structured_evidence as se
from .ranker import bm25_scores

SCHEMA_VERSION = "causal-paper-ranking-v1"

# Stated design hierarchy (randomised evidence first). Used only to order evidence, never to make a claim.
DESIGN_WEIGHT = {"meta_rct": 1.0, "rct": 0.9, "prespecified_subgroup": 0.8, "meta_obs": 0.55, "observational": 0.5,
                 "per_protocol": 0.4, "posthoc_subgroup": 0.3, "unknown": 0.3, "uncontrolled": 0.15, "preclinical": 0.1}
RELEVANCE_WEIGHT = 0.35   # share of the final paper score that is lexical relevance; the rest is causal quality
STRONG = {"SUPPORTED", "REFUTED", "ASSOCIATION_ONLY", "CONTEXT_DEPENDENT"}
DIRECTIONS = {"increase", "decrease", "no_clear_difference", "unclear"}
_HARD_EXCLUSIONS = ("studied arm", "the source says", "population differs", "dose differs", "time point",
                    "preclinical", "uncontrolled")


def _paper_text(paper: Mapping[str, Any]) -> str:
    return str(paper.get("full_text") or paper.get("text") or paper.get("abstract") or "")


def _paper_id(paper: Mapping[str, Any], i: int) -> str:
    return str(paper.get("id") or paper.get("pmid") or paper.get("source_id") or paper.get("doi") or f"P{i + 1}")


def paper_causal_profile(paper: Mapping[str, Any], proposition: Mapping[str, Any], *, mode: str = "model",
                         threshold: float | None = None, max_sentences: int = 200,
                         matcher: csm.Matcher | None = None) -> dict[str, Any]:
    """Read every outcome-linked result sentence in one paper and score each one."""
    text = _paper_text(paper)
    design = str(paper.get("design") or paper.get("study_design") or "")
    exposure, comparator, outcome = (proposition.get(k, "") for k in ("exposure", "comparator", "outcome"))
    tree = se.build_tree(text, str(paper.get("title") or ""))
    arms = se.resolve_arms(tree, exposure, comparator)
    rows = se.retrieve(tree, arms, outcome, k=max_sentences)
    matched_by = {row.sentence.sid: "rule" for row in rows}
    log = [f"read {len(tree['sentences'])} sentences; {len(rows)} linked to the outcome by rule"]
    semantic_log = []
    if matcher is not None and matcher.available:
        seen = set(matched_by)
        sents = tree["sentences"]
        for i, snt in enumerate(sents):
            if snt.sid in seen:
                continue
            effects = se.parse_effects(snt, arms)
            if not any(e.low is not None or e.p is not None for e in effects):
                continue
            context = sents[i - 1].text if i else ""
            m = matcher.match(snt.text, outcome, context)
            semantic_log.append({"sentence_id": f"s{snt.sid}", "quote": snt.text, **m})
            if m["match"]:
                rows.append(se.Retrieved(snt, 0.0, 0.5, "inherited", effects, [sents[i - 1].sid] if i else []))
                matched_by[snt.sid] = "semantic"
        log.append(f"semantic matcher checked {len(semantic_log)} more result sentences, matched "
                   f"{sum(x['match'] for x in semantic_log)}")
    elif matcher is not None:
        log.append(f"semantic matcher not run: {matcher.unavailable_reason}")
    tier = sa.design_tier(design, text)
    weight = DESIGN_WEIGHT.get(tier, 0.3)
    sentences = []
    for j, row in enumerate(rows):
        for e in row.effects:
            # The fixed checks decide whether a reading may be used at all. The LightGBM score is a soft quality
            # signal here: a reading that passes every check but scores low ranks lower, it is not thrown away.
            claim = se.gate_claim(text, row, e, rows, arms, mode="rules")
            accepted = claim.label != "abstain"
            scored = se.gate_claim(text, row, e, rows, arms, mode="model", threshold=0.0) if accepted else None
            gate_p = scored.gate_probability if scored is not None else None
            gate = (0.5 + 0.5 * gate_p) if gate_p is not None else (1.0 if accepted else 0.0)
            precision = 1.0 if e.low is not None else 0.8 if e.p is not None else 0.6
            eff = {"measure": e.measure, "point": e.point, "ci": [e.low, e.high] if e.low is not None else None,
                   "p": list(e.p) if e.p else None, "direction": e.direction}
            strength = csm.grade_strength(eff, tier, claim.label)
            sentences.append({"matched_by": matched_by.get(row.sentence.sid, "rule"), "strength": strength,
                "sentence_id": f"s{row.sentence.sid}", "quote": row.sentence.text, "section": row.sentence.section,
                "char_start": row.sentence.start, "char_end": row.sentence.end,
                "label": claim.label, "subgroup": e.subgroup, "analysis": e.analysis,
                "effect": eff,
                "outcome_link": row.outcome_link, "gate_probability": gate_p, "checks": claim.checks,
                "reasons": claim.reasons, "quality": round(gate * weight * precision, 4) if accepted else 0.0})
    # Paper-level reading: population, dose, time, outcome-not-reported and design exclusions.
    reading, _ = sa.read_source({"source_id": str(paper.get("source_id") or ""), "design": design, "text": text,
                                 "title": paper.get("title", "")}, proposition, mode="rules")
    best = max((s["quality"] for s in sentences), default=0.0)
    # A paper about another population, dose, time point or outcome ranks no higher for its causal strength.
    causal = 0.0 if any(x.startswith(_HARD_EXCLUSIONS) for x in reading.exclusions) else best
    for s_ in sentences:
        log.append(f"{s_['sentence_id']} [{s_['matched_by']}] {s_['label']}"
                   + (f", {s_['strength']['grade']}" if s_['label'] != "abstain" else f": {'; '.join(s_['reasons'])}")
                   + f", quality {s_['quality']}")
    if reading.exclusions:
        log.append("paper-level: " + "; ".join(reading.exclusions))
    log.append(f"causal score {round(causal, 4)} (best accepted sentence x design {tier} {weight})")
    return {"design_tier": tier, "design_weight": weight, "sentences": sentences, "n_sentences_read": len(tree["sentences"]),
            "semantic_checks": semantic_log, "log": log,
            "n_result_sentences": len(sentences), "n_accepted": sum(s["label"] != "abstain" for s in sentences),
            "causal_score": round(causal, 4), "reading": reading.as_dict(), "exclusions": list(reading.exclusions)}


def rank_papers(papers: Sequence[Mapping[str, Any]], question: str, proposition: Mapping[str, Any], *,
                mode: str = "model", threshold: float | None = None, audit: bool = True,
                matcher: csm.Matcher | None = None) -> dict[str, Any]:
    """Rank papers by causal quality and relevance. Returns every paper with the parts of its score."""
    rel = bm25_scores(question, [dict(p, full_text=_paper_text(p)) for p in papers]) if papers else []
    top_rel = max(rel, default=0.0) or 1.0
    ranked = []
    for i, p in enumerate(papers):
        prof = paper_causal_profile(p, proposition, mode=mode, threshold=threshold, matcher=matcher)
        relevance = round(rel[i] / top_rel, 4)
        final = round(RELEVANCE_WEIGHT * relevance + (1 - RELEVANCE_WEIGHT) * prof["causal_score"], 4)
        ranked.append({"paper_id": _paper_id(p, i), "title": p.get("title", ""), "relevance": relevance,
                       "causal_score": prof["causal_score"], "score": final, "profile": prof})
    ranked.sort(key=lambda r: (-r["score"], -r["causal_score"], r["paper_id"]))
    for k, r in enumerate(ranked, 1):
        r["rank"] = k
    out = {"schema_version": SCHEMA_VERSION, "relevance_weight": RELEVANCE_WEIGHT, "design_weights": DESIGN_WEIGHT,
           "matcher": matcher.describe() if matcher is not None else {"available": False, "reason": "not requested"},
           "ranked": ranked}
    if audit:
        out["representation_audit"] = _audit(papers)
    return out


def _audit(papers: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Descriptive skew and missingness flags for the candidate set (never used to reweight)."""
    try:
        from .representation_audit import audit_representation
        records = [{"year": p.get("year"), "study_design": p.get("design") or p.get("study_design"),
                    "provider": p.get("provider") or p.get("source")} for p in papers]
        res = audit_representation(records, ["year", "study_design", "provider"], min_n_for_flags=max(5, len(records)))
        return {"flags": res.get("flags", []), "records": len(records),
                "note": "Context only. The audit describes the candidate set and never reweights or ranks it."}
    except Exception as exc:  # the audit is context; ranking must not depend on it
        return {"flags": [], "error": type(exc).__name__}


GRADE_VALUE = {"strong": 1.0, "moderate": 0.7, "mild": 0.4, "none": 0.3, "unclear": 0.0}


def meta_evaluate(ranking: Mapping[str, Any]) -> dict[str, Any]:
    """Re-rank papers with weights chosen for the evidence at hand, and log why.

    Signals per paper: relevance, causal quality (best accepted sentence), causal strength grade, design weight,
    precision of the best reading, and agreement with the other papers' accepted readings. The weights shift with
    what the question's evidence contains:

    * randomised evidence present -> design and causal quality count more, word relevance less;
    * no randomised evidence -> agreement across papers counts more, since no single paper can establish an effect;
    * accepted readings disagree -> agreement counts for nothing, so a majority cannot outvote a better study;
    * the skew audit flags concentration -> word relevance counts less, since one source or design may dominate it.

    It never creates a reading: a paper with no accepted reading keeps a causal signal of 0.
    """
    ranked = list(ranking["ranked"])
    best = {}
    for r in ranked:
        acc = [x for x in r["profile"]["sentences"] if x["label"] != "abstain"]
        best[r["paper_id"]] = max(acc, key=lambda x: x["quality"]) if acc else None
    labels = [b["label"] for b in best.values() if b]
    randomised = any(b and r["profile"]["design_tier"] in sa.RANDOMISED for r in ranked for b in [best[r["paper_id"]]])
    conflict = len({lab for lab in labels if lab in ("increase", "decrease")}) > 1 or (
        "none" in labels and any(lab in ("increase", "decrease") for lab in labels))
    flags = (ranking.get("representation_audit") or {}).get("flags") or []
    w = {"relevance": 0.2, "causal": 0.35, "strength": 0.15, "design": 0.15, "agreement": 0.1, "precision": 0.05}
    why = []
    if randomised:
        w.update(relevance=0.1, causal=0.4, design=0.25, agreement=0.05)
        why.append("randomised evidence present: design and causal quality weighted up, word relevance down")
    else:
        w.update(agreement=0.25, design=0.1, strength=0.1)
        why.append("no randomised evidence: agreement across papers weighted up; no paper can establish an effect alone")
    if conflict:
        w["agreement"] = 0.0
        why.append("accepted readings disagree: agreement set to 0 so a majority cannot outvote a better study")
    if flags:
        w["relevance"] = round(w["relevance"] / 2, 3)
        why.append(f"skew audit flags ({len(flags)}): word relevance halved")
    total = sum(w.values())
    w = {k: round(v / total, 4) for k, v in w.items()}
    majority = max(set(labels), key=labels.count) if labels else None
    out = []
    for r in ranked:
        b = best[r["paper_id"]]
        sig = {"relevance": r["relevance"], "causal": r["causal_score"],
               "strength": GRADE_VALUE.get(b["strength"]["grade"], 0.0) if b else 0.0,
               "design": r["profile"]["design_weight"] if b else 0.0,
               "agreement": 1.0 if b and majority and b["label"] == majority else 0.0,
               "precision": 1.0 if b and b["effect"].get("ci") else 0.5 if b else 0.0}
        if r["causal_score"] == 0.0:
            sig.update(strength=0.0, design=0.0, agreement=0.0, precision=0.0)
        score = round(sum(w[k] * sig[k] for k in w), 4)
        out.append({"paper_id": r["paper_id"], "meta_score": score, "signals": sig,
                    "best_sentence": b["sentence_id"] if b else None})
    out.sort(key=lambda x: (-x["meta_score"], x["paper_id"]))
    for k, x in enumerate(out, 1):
        x["meta_rank"] = k
    return {"weights": w, "why": why, "conflict": conflict, "randomised_present": randomised, "order": out,
            "kind": "rule-based meta-evaluator: weights adapt to the evidence present; stated, not trained"}


def _rule_verdict(ranked: Sequence[Mapping[str, Any]], papers_by_id: Mapping[str, Mapping[str, Any]],
                  proposition: Mapping[str, Any], *, mode: str, threshold: float | None, track: str) -> dict[str, Any]:
    sources = []
    for r in ranked:
        p = papers_by_id[r["paper_id"]]
        sources.append({"source_id": r["paper_id"], "design": p.get("design") or p.get("study_design") or "",
                        "text": _paper_text(p), "title": p.get("title", "")})
    return sa.adjudicate(proposition, sources, mode=mode, threshold=threshold, track=track)


LLM_SYSTEM = (
    "You re-rank papers for a causal question and judge what they show. Use ONLY the verified sentences given; "
    "each has an id like P1:s4. Do not add facts, numbers, studies or explanations that are not in a cited sentence. "
    "A non-significant result is not proof of no effect unless a prespecified margin is excluded. Observational "
    "evidence alone is ASSOCIATION_ONLY at most. Return JSON: {\"order\": [paper ids, best first], "
    "\"causal_status\": SUPPORTED|REFUTED|ASSOCIATION_ONLY|INSUFFICIENT_EVIDENCE|CONTEXT_DEPENDENT, "
    "\"direction\": increase|decrease|no_clear_difference|unclear, \"reasons\": [{\"paper_id\": str, "
    "\"sentence_ids\": [str], \"strength\": strong|moderate|mild|none|unclear, \"reason\": str}]}. "
    "Grade strength from the cited numbers: a small effect, or an interval that nearly reaches no effect, is mild; "
    "observational evidence is at most mild as causal evidence. Use the audit flags only as context about the set "
    "of papers, never as evidence about one paper.")


def _allowed(status: str, direction: str, cited: list[Mapping[str, Any]], rule: Mapping[str, Any]) -> tuple[bool, str]:
    """Does what the LLM cited support its verdict? Never stronger than the verified readings."""
    if status == rule.get("causal_status") and direction == rule.get("direction"):
        return True, "matches the rule verdict"
    if status not in STRONG:
        return True, "more cautious than or equal to the rule verdict"
    if status == "SUPPORTED":
        ok = any(c["tier"] in sa.RANDOMISED and c["label"] == direction and not c["excluded"] for c in cited)
        return ok, "needs a cited, accepted randomised reading in that direction"
    if status == "REFUTED":
        ok = any(c["tier"] in sa.RANDOMISED and not c["excluded"] and
                 (c["label"] in ("increase", "decrease") and c["label"] != direction or c["margin_met"]) for c in cited)
        return ok, "needs a cited randomised reading in the opposite direction or one that excludes a stated margin"
    if status == "ASSOCIATION_ONLY":
        ok = any(c["label"] in ("increase", "decrease") and not c["excluded"] for c in cited)
        return ok, "needs a cited, accepted significant reading"
    if status == "CONTEXT_DEPENDENT":
        labels = {c["label"] for c in cited if c["label"] != "abstain"}
        return len(labels) > 1, "needs cited readings that differ"
    return False, "unknown status"


def adjudicate_ranked(papers: Sequence[Mapping[str, Any]], question: str, proposition: Mapping[str, Any], *,
                      top_k: int = 5, client: Any = None, mode: str = "model", threshold: float | None = None,
                      track: str = "causal", matcher: csm.Matcher | None = None) -> dict[str, Any]:
    """Rank, then give a verdict from the top papers; an LLM may re-order and judge within the floor."""
    ranking = rank_papers(papers, question, proposition, mode=mode, threshold=threshold, matcher=matcher)
    by_id = {_paper_id(p, i): p for i, p in enumerate(papers)}
    meta = meta_evaluate(ranking)
    by_rank = {r["paper_id"]: r for r in ranking["ranked"]}
    top = [by_rank[x["paper_id"]] for x in meta["order"][:top_k]]
    rule = _rule_verdict(top, by_id, proposition, mode="rules", threshold=None, track=track)
    result = {"schema_version": SCHEMA_VERSION, "question": question, "proposition": dict(proposition),
              "ranking": ranking, "meta": meta, "rule_top": [r["paper_id"] for r in top], "rule_verdict": {
                  k: rule[k] for k in ("causal_status", "direction", "contradiction_class", "reasons")},
              "rule_readings": rule["readings"], "llm": {"run": False}}
    result["final_top"] = list(result["rule_top"])
    result["final_verdict"] = dict(result["rule_verdict"])
    if client is None:
        result["llm"]["reason"] = "no LLM client supplied; rule ranking and rule verdict are final"
        return result

    # Only verified material goes to the model: accepted sentences, parsed numbers, ids, exclusions, the full source context packet, and quote-matched claim-level transformer readings.
    readings = {r["source_id"]: r for r in rule["readings"]}
    catalogue: dict[str, dict[str, Any]] = {}
    payload_papers = []
    for r in [by_rank[x["paper_id"]] for x in meta["order"][:max(top_k * 2, top_k)]]:
        prof = r["profile"]
        sents = []
        for s in prof["sentences"]:
            sid = f"{r['paper_id']}:{s['sentence_id']}"
            rd = readings.get(r["paper_id"], {})
            catalogue[sid] = {"paper_id": r["paper_id"], "label": s["label"], "tier": prof["design_tier"],
                              "excluded": bool(prof["exclusions"]), "margin_met": bool(rd.get("margin_met"))}
            sents.append({"id": sid, "quote": s["quote"], "label": s["label"], "effect": s["effect"],
                          "subgroup": s["subgroup"], "accepted": s["label"] != "abstain",
                          "rule_strength": s["strength"]["grade"]})
        source_paper = by_id.get(r["paper_id"], {})
        context_packet = source_paper.get("causal_context_packet")
        claim_readings = []
        verified_quotes = {s["quote"] for s in sents}
        for claim in source_paper.get("causal_propositions") or []:
            if not isinstance(claim, Mapping) or str(claim.get("exact_quote") or "") not in verified_quotes:
                continue
            reading = (claim.get("claim_context_reading") or claim.get("claim_context")
                       or claim.get("scientific_context_reading"))
            if isinstance(reading, Mapping):
                claim_readings.append({"evidence_quote": claim["exact_quote"], "reading": dict(reading)})
        payload_papers.append({"paper_id": r["paper_id"], "title": r["title"], "design_tier": prof["design_tier"],
                               "exclusions": prof["exclusions"], "rule_rank": r["rank"], "sentences": sents,
                               "causal_context_packet": dict(context_packet) if isinstance(context_packet, Mapping) else None,
                               "claim_transformer_readings": claim_readings})
    payload = {"question": question, "proposition": dict(proposition), "papers": payload_papers,
               "rule_verdict": result["rule_verdict"], "audit": ranking.get("representation_audit", {}),
               "meta_weights": meta["weights"], "meta_why": meta["why"]}
    try:
        raw = client.complete_json(LLM_SYSTEM, payload)
    except Exception as exc:
        result["llm"] = {"run": False, "reason": f"model call failed: {type(exc).__name__}"}
        return result

    floor_notes = []
    known = {p["paper_id"] for p in payload_papers}
    order = [x for x in (raw.get("order") or []) if isinstance(x, str) and x in known]
    dropped = [x for x in (raw.get("order") or []) if not (isinstance(x, str) and x in known)]
    if dropped:
        floor_notes.append(f"dropped unknown paper ids: {dropped}")
    reasons = []
    for item in raw.get("reasons") or []:
        ids = [x for x in (item.get("sentence_ids") or []) if x in catalogue]
        if not ids:
            floor_notes.append(f"dropped a reason with no verified sentence id ({item.get('paper_id')!r})")
            continue
        reasons.append({"paper_id": item.get("paper_id"), "sentence_ids": ids, "strength": str(item.get("strength", "")),
                        "reason": str(item.get("reason", ""))[:600]})
    cited = [catalogue[x] for it in reasons for x in it["sentence_ids"]]
    status, direction = str(raw.get("causal_status") or ""), str(raw.get("direction") or "")
    if status not in STRONG | {"INSUFFICIENT_EVIDENCE"} or direction not in DIRECTIONS:
        floor_notes.append(f"invalid status {status!r}; rule verdict kept")
        status, direction = result["rule_verdict"]["causal_status"], result["rule_verdict"]["direction"]
    ok, why = _allowed(status, direction, cited, result["rule_verdict"])
    if not ok:
        floor_notes.append(f"LLM verdict {status}/{direction} not backed by its cited verified sentences ({why}); "
                           "rule verdict kept")
        status, direction = result["rule_verdict"]["causal_status"], result["rule_verdict"]["direction"]
    result["llm"] = {"run": True, "raw_order": raw.get("order"), "raw_status": raw.get("causal_status"),
                     "raw_direction": raw.get("direction"), "reasons": reasons, "floor_notes": floor_notes}
    if order:
        result["final_top"] = (order + [x for x in result["rule_top"] if x not in order])[:top_k]
    result["final_verdict"] = {"causal_status": status, "direction": direction,
                               "contradiction_class": result["rule_verdict"]["contradiction_class"],
                               "reasons": [r["reason"] for r in reasons] or result["rule_verdict"]["reasons"],
                               "source": "llm_within_floor" if ok else "rule_floor"}
    return result
