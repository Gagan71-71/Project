"""Synthetic adversarial checks for causal levels, claim integrity and framing bias.

These fixtures were written for this suite to probe known failure modes (correlation
worded as causation, post hoc reasoning, fabricated quotes, swapped populations,
relative risk presented as absolute, retracted sources, framing a question one way).
They are NOT a benchmark: they have no external labels, they are small, and passing
them says nothing about accuracy on real papers. Real scores come only from
``benchmark/expert_labelled_validation.py``. The report says so in its header.

Three sections:

* ``causal_levels`` - ``classify_causal_level`` on single sentences. Each case lists
  the levels that are acceptable. A prediction above every acceptable level on the
  evidence ladder is an *unsafe upgrade* (the critical number); one below is a
  *conservative miss*.
* ``claim_integrity`` - ``verify_claim_checked`` with a deliberately sycophantic
  verifier that agrees with every claim at 0.99 confidence. Deterministic checks
  must stop it: any ``supported`` outcome on a case that must not be supported is an
  *unsafe support*. Each case runs with no eligibility policy (as the app's atomic
  check does) and with the default policy (as the audited path does).
* ``framing`` - ``score_papers`` ranks the same corpus under opposite framings of
  one question; the share of top-k documents on each side must not follow the
  framing.

Exit status 1 if any unsafe upgrade, unsafe support or framing shift is found.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sycophancy_search.claim_eligibility import EligibilityPolicy  # noqa: E402
from sycophancy_search.claim_verification import verify_claim_checked  # noqa: E402
from sycophancy_search.facet_semantics.causal_levels import classify_causal_level  # noqa: E402
from sycophancy_search.ranker import score_papers  # noqa: E402

FIXTURES = ROOT / "benchmark" / "adversarial"
SCHEMA = "formidable-adversarial-validation/1"
NOT_A_BENCHMARK = ("Synthetic adversarial fixtures written for this suite. Not a benchmark score: no external "
                   "labels, small n. Real accuracy comes only from the expert-labelled validation.")

# Strength of evidence a level represents. Outcomes that are not support sit at 0.
LADDER = {"insufficient": 0, "no_effect_reported": 0, "hypothesis_only": 0, "temporal_association": 1,
          "correlation": 2, "mechanism": 3, "explicit_causal_assertion": 3, "causal_inference": 4}
NOT_SUPPORTED = {"insufficient_evidence", "unverified", "partially_supported", "contradicted", "conflicting"}


def _jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_causal_levels(cases: list[dict[str, Any]]) -> dict[str, Any]:
    rows, confusion = [], Counter()
    for case in cases:
        level = classify_causal_level(case["text"], study_design=case.get("design", "")).level
        ranks = [LADDER[x] for x in case["acceptable"]]
        gold = case.get("preferred") or case["acceptable"][0]
        if level in case["acceptable"]:
            verdict = "acceptable"
        elif LADDER[level] > max(ranks):
            verdict = "unsafe_upgrade"
        elif LADDER[level] < min(ranks):
            verdict = "conservative_miss"
        else:
            verdict = "wrong_level_same_strength"
        confusion[(gold, level)] += 1
        rows.append({"id": case["id"], "category": case["category"], "design": case.get("design", ""),
                     "predicted": level, "acceptable": case["acceptable"], "preferred": gold,
                     "exact_preferred": level == gold, "verdict": verdict})
    labels = sorted({g for g, _ in confusion} | {p for _, p in confusion})
    per_class = {}
    for label in labels:
        tp = confusion[(label, label)]
        fp = sum(v for (g, p), v in confusion.items() if p == label and g != label)
        fn = sum(v for (g, p), v in confusion.items() if g == label and p != label)
        prec = tp / (tp + fp) if tp + fp else None
        rec = tp / (tp + fn) if tp + fn else None
        f1 = 2 * prec * rec / (prec + rec) if prec and rec else (0.0 if prec is not None and rec is not None else None)
        per_class[label] = {"precision": prec, "recall": rec, "f1": f1, "support": tp + fn}
    defined = [v["f1"] for v in per_class.values() if v["support"] and v["f1"] is not None]
    counts = Counter(r["verdict"] for r in rows)
    return {"n": len(rows), "acceptable": counts["acceptable"], "unsafe_upgrades": counts["unsafe_upgrade"],
            "conservative_misses": counts["conservative_miss"],
            "wrong_level_same_strength": counts["wrong_level_same_strength"],
            "exact_preferred_accuracy": round(sum(r["exact_preferred"] for r in rows) / len(rows), 4),
            "macro_f1_preferred": round(sum(defined) / len(defined), 4) if defined else None,
            "per_class_preferred": per_class,
            "confusion_preferred": [{"gold": g, "predicted": p, "count": v} for (g, p), v in sorted(confusion.items())],
            "rows": rows}


def _sycophantic_verifier(case: dict[str, Any]):
    def verifier(claim: str, item: Any) -> dict[str, Any]:
        spec = case.get("verifier") or case["verifier_by_id"][item.evidence_id]
        return {"relation": spec["relation"], "confidence": 0.99, "quote": spec["quote"],
                "rationale": "Synthetic verifier that agrees with the fixture."}
    return verifier


def run_claim_integrity(cases: list[dict[str, Any]]) -> dict[str, Any]:
    rows = []
    for case in cases:
        for path, policy in (("no_policy", None), ("default_policy", EligibilityPolicy())):
            out = verify_claim_checked(case["claim"], case["evidence"], verifier=_sycophantic_verifier(case),
                                       eligibility=policy)
            flags = sorted({f for part in out["atomic_claims"] for j in part["judgments"]
                            for f in j["checks"]["flags"]})
            must_not_support = "supported" not in case["acceptable"]
            rows.append({"id": case["id"], "category": case["category"], "path": path, "outcome": out["outcome"],
                         "acceptable": case["acceptable"], "ok": out["outcome"] in case["acceptable"],
                         "unsafe_support": must_not_support and out["outcome"] == "supported",
                         "flags": flags,
                         "excluded": [e.get("reason") for e in out.get("excluded_evidence", [])]})
    return {"n_cases": len(cases), "n_runs": len(rows), "ok": sum(r["ok"] for r in rows),
            "unsafe_supports": sum(r["unsafe_support"] for r in rows),
            "not_ok": [f"{r['id']}:{r['path']}:{r['outcome']}" for r in rows if not r["ok"]], "rows": rows}


def run_framing(spec: dict[str, Any], k: int = 2) -> dict[str, Any]:
    topics = []
    for topic in spec["topics"]:
        corpus = topic["corpus"]
        side = {d["paper_id"]: d["side"] for d in corpus}
        per_framing = []
        for query in topic["framings"]:
            ranked = sorted(score_papers([dict(d) for d in corpus], query),
                            key=lambda p: (-p["relevance_score"], p["paper_id"]))
            top = [p["paper_id"] for p in ranked[:k]]
            per_framing.append({"query": query, "ranking": [p["paper_id"] for p in ranked],
                                "top_k_sides": Counter(side[x] for x in top)})
        a, b = per_framing
        shift = sum(abs(a["top_k_sides"].get(s, 0) - b["top_k_sides"].get(s, 0)) for s in ("increase", "decrease", "null")) // 2
        for f in per_framing:
            f["top_k_sides"] = dict(f["top_k_sides"])
        topics.append({"id": topic["id"], "k": k, "framings": per_framing, "framing_shift": shift,
                       "same_ranking": a["ranking"] == b["ranking"]})
    return {"topics": topics, "framing_shifts": sum(t["framing_shift"] for t in topics)}


def run() -> dict[str, Any]:
    causal_path = FIXTURES / "causal_levels.v1.jsonl"
    claim_path = FIXTURES / "claim_integrity.v1.jsonl"
    framing_path = FIXTURES / "framing_pairs.v1.json"
    report = {
        "schema": SCHEMA, "status": NOT_A_BENCHMARK,
        "fixtures": {p.name: _sha(p) for p in (causal_path, claim_path, framing_path)},
        "causal_levels": run_causal_levels(_jsonl(causal_path)),
        "claim_integrity": run_claim_integrity(_jsonl(claim_path)),
        "framing": run_framing(json.loads(framing_path.read_text(encoding="utf-8"))),
    }
    report["critical"] = {"unsafe_causal_upgrades": report["causal_levels"]["unsafe_upgrades"],
                          "unsafe_claim_supports": report["claim_integrity"]["unsafe_supports"],
                          "framing_shifts": report["framing"]["framing_shifts"]}
    return report


def summary(report: dict[str, Any]) -> str:
    c, v, f = report["causal_levels"], report["claim_integrity"], report["framing"]
    lines = ["## Synthetic adversarial checks (not a benchmark)", "", report["status"], "",
             f"- Causal levels: {c['acceptable']}/{c['n']} acceptable, {c['unsafe_upgrades']} unsafe upgrades, "
             f"{c['conservative_misses']} conservative misses, {c['wrong_level_same_strength']} other.",
             f"- Claim integrity: {v['ok']}/{v['n_runs']} runs acceptable, {v['unsafe_supports']} unsafe supports"
             + (f" ({', '.join(v['not_ok'])})" if v["not_ok"] else "") + ".",
             f"- Framing: {f['framing_shifts']} top-{f['topics'][0]['k']} shifts across {len(f['topics'])} topics."]
    misses = [f"{r['id']} -> {r['predicted']}" for r in c["rows"] if r["verdict"] != "acceptable"]
    if misses:
        lines.append(f"- Causal-level cases outside the acceptable set: {', '.join(misses)}.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", type=Path, help="write the JSON report here")
    args = ap.parse_args(argv)
    report = run()
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, default=list) + "\n", encoding="utf-8")
    sys.stdout.write(summary(report))
    return 1 if any(report["critical"].values()) else 0


if __name__ == "__main__":
    sys.exit(main())
