#!/usr/bin/env python3
"""Train and test the structured reader's gate on Evidence Inference 2.0 (doctor-labelled trial findings).

Each prompt names an intervention, a comparator and an outcome of one randomised trial, and doctors labelled
whether the trial found a significant increase, a significant decrease or no significant difference.

Three readers are compared on the same prompts, in two settings:

* ``full_text``: the whole article. The reader must find the passage itself (this is the retrieval test).
* ``passage_given``: only the passages the doctors marked (reading only, as in evidence_inference_validation.py).

Readers:

* ``current_engine``: today's causal engine path, ``collection_analysis.select_quotes`` then
  ``proposition_evidence.assess_evidence`` (sentences naming both the intervention and the outcome).
* ``structured_rules``: ``structured_evidence.read_paper`` with the fixed checks only.
* ``structured_lightgbm``: the same readings, kept only when the LightGBM gate's score clears the threshold.

The gate is trained on ``train`` articles only (with an article-grouped early-stopping split inside train), its
threshold is chosen on ``validation``, and ``test`` is scored once with everything frozen. Splits are the dataset
authors' article-level splits, so no article is in two of them. A wrong label on a decided prompt is counted as an
unsupported claim: the reader asserted a finding the trial does not report.

    git clone https://github.com/jayded/evidence-inference   # pinned commit in evidence_inference_validation.py
    python benchmark/structured_reader_evidence_inference.py --data evidence-inference --out work/ei --train-gate

Article text is never written to the outputs; only identifiers, labels and scores.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmark"))

import evidence_inference_validation as ev  # noqa: E402
from sycophancy_search import structured_evidence as se  # noqa: E402

SEED = 20261218
TARGET_PRECISION = 0.90   # fixed before any validation run: keep claims only where 9 in 10 are right


def _norm(t: str) -> str:
    return " ".join(t.split()).casefold()


def _article(data: Path, pmcid: str) -> str:
    path = data / "annotations" / "txt_files" / f"PMC{pmcid}.txt"
    return path.read_text(encoding="utf-8", errors="replace") if path.exists() else ""


def _hit(sentence: str, spans: list[str]) -> bool:
    """The retrieved sentence is (part of) a passage a doctor marked."""
    s = _norm(sentence)
    sw = set(s.split())
    for span in spans:
        t = _norm(span)
        if s and (s in t or t in s):
            return True
        tw = set(t.split())
        if sw and tw and len(sw & tw) / min(len(sw), len(tw)) >= 0.7:
            return True
    return False


def current_engine(case: dict[str, Any], text: str) -> str:
    """Today's path: quotes naming both, then assess_evidence; passages that disagree abstain."""
    from sycophancy_search.collection_analysis import select_quotes
    from sycophancy_search.proposition_evidence import Proposition, assess_evidence
    try:
        prop = Proposition(case["intervention"], case["outcome"], "increase", comparator=case["comparator"])
    except ValueError:
        return ev.ABSTAIN
    record = {"title": "", "abstract": text, "study_design": "randomized_controlled_trial", "doi": ""}
    found = set()
    for quote in select_quotes(record, prop):
        found.add(ev.read_direction(assess_evidence(prop, record, quote)))
    found.discard(ev.ABSTAIN)
    return found.pop() if len(found) == 1 else ev.ABSTAIN


def structured(case: dict[str, Any], text: str) -> dict[str, Any]:
    r = se.read_paper(text, case["intervention"], case["comparator"], case["outcome"], mode="rules")
    claim, rows = r["claim"], r["retrieved"]
    out = {"label": claim.label if claim.label in ev.LABELS else ev.ABSTAIN, "reasons": claim.reasons,
           "retrieved_hit": bool(rows) and _hit(rows[0].sentence.text, case["spans"]),
           "any_retrieved_hit": any(_hit(x.sentence.text, case["spans"]) for x in rows),
           "features": None}
    if claim.label in ev.LABELS and claim.effect is not None and claim.retrieved is not None:
        out["features"] = se.gate_features(claim.retrieved, claim.effect, rows, r["arms"])
    return out


def _work(args: tuple[str, list[dict[str, Any]], str]) -> list[dict[str, Any]]:
    data, cases, setting = args
    data = Path(data)
    text = _article(data, cases[0]["pmcid"]) if setting == "full_text" else None
    rows = []
    for c in cases:
        t = text if setting == "full_text" else "\n\n".join(c["spans"])
        if not t:
            rows.append({"prompt_id": c["prompt_id"], "pmcid": c["pmcid"], "gold": c["gold"], "missing_text": True})
            continue
        s = structured(c, t)
        rows.append({"prompt_id": c["prompt_id"], "pmcid": c["pmcid"], "gold": c["gold"], "current_engine": current_engine(c, t),
                     "structured_rules": s["label"], "rule_reasons": s["reasons"], "retrieved_hit": s["retrieved_hit"],
                     "any_retrieved_hit": s["any_retrieved_hit"], "features": s["features"]})
    return rows


def run_split(data: Path, cases: list[dict[str, Any]], setting: str, workers: int) -> list[dict[str, Any]]:
    by_article: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for c in cases:
        by_article[c["pmcid"]].append(c)
    jobs = [(str(data), v, setting) for _, v in sorted(by_article.items())]
    out: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for rows in pool.map(_work, jobs, chunksize=8):
            out.extend(rows)
    return out


def metrics(rows: list[dict[str, Any]], key: str) -> dict[str, Any]:
    n = len(rows)
    decided = [r for r in rows if r.get(key, ev.ABSTAIN) != ev.ABSTAIN]
    right = sum(r[key] == r["gold"] for r in decided)
    wrong_dir = sum(r[key] in ("increase", "decrease") and r["gold"] in ("increase", "decrease") and r[key] != r["gold"] for r in decided)
    null_as_effect = sum(r[key] != "none" and r["gold"] == "none" for r in decided)
    by_article: dict[str, list[bool]] = defaultdict(list)
    for r in decided:
        by_article[r["pmcid"]].append(r[key] == r["gold"])
    groups, rng, boot = list(by_article.values()), random.Random(SEED), []
    for _ in range(1000 if groups else 0):
        pick = [x for _ in groups for x in groups[rng.randrange(len(groups))]]
        boot.append(sum(pick) / len(pick))
    boot.sort()
    r4 = lambda a, b: round(a / b, 4) if b else None
    return {"prompts": n, "decided": len(decided), "coverage": r4(len(decided), n), "accuracy_all": r4(right, n),
            "accuracy_when_decided": r4(right, len(decided)),
            "accuracy_when_decided_95ci_by_article": [round(boot[25], 4), round(boot[974], 4)] if boot else None,
            "unsupported_claims": len(decided) - right, "unsupported_claim_rate_of_decided": r4(len(decided) - right, len(decided)),
            "unsupported_claim_rate_of_all": r4(len(decided) - right, n),
            "wrong_direction": wrong_dir, "no_difference_read_as_effect": null_as_effect}


def _target(r: dict[str, Any]) -> int:
    return int(r["structured_rules"] == r["gold"])


def train_gate(train: list[dict[str, Any]], out_dir: Path) -> tuple[str, dict[str, Any]]:
    import lightgbm as lgb
    import numpy as np
    rows = [r for r in train if r.get("features")]
    articles = sorted({r["pmcid"] for r in rows})
    rng = random.Random(SEED)
    rng.shuffle(articles)
    stop = set(articles[: max(1, len(articles) // 10)])
    fit = [r for r in rows if r["pmcid"] not in stop]
    es = [r for r in rows if r["pmcid"] in stop]
    X = lambda rs: np.array([r["features"] for r in rs], dtype=float)
    y = lambda rs: np.array([_target(r) for r in rs], dtype=int)
    params = {"objective": "binary", "learning_rate": 0.05, "num_leaves": 15, "min_data_in_leaf": 30, "feature_fraction": 0.9,
              "bagging_fraction": 0.9, "bagging_freq": 1, "lambda_l2": 1.0, "seed": SEED, "deterministic": True,
              "force_row_wise": True, "verbose": -1, "num_threads": 1}
    dfit = lgb.Dataset(X(fit), y(fit), feature_name=list(se.FEATURES))
    des = lgb.Dataset(X(es), y(es), reference=dfit)
    booster = lgb.train(params, dfit, num_boost_round=400, valid_sets=[des], callbacks=[lgb.early_stopping(30, verbose=False)])
    text = booster.model_to_string(num_iteration=booster.best_iteration)
    # The shipped evaluator must agree with LightGBM itself.
    tm = se.TreeModel(text)
    ref = booster.predict(X(es), num_iteration=booster.best_iteration)
    worst = max(abs(tm.probability(list(x)) - p) for x, p in zip(X(es), ref))
    meta = {"trained_on": "evidence-inference-2.0 train split, article-grouped 90/10 fit/early-stop", "rows_fit": len(fit),
            "rows_early_stop": len(es), "positive_rate_fit": round(float(y(fit).mean()), 4), "best_iteration": booster.best_iteration,
            "params": params, "features": list(se.FEATURES), "pure_python_max_abs_diff": worst,
            "importance_gain": dict(zip(se.FEATURES, [round(float(v), 2) for v in booster.feature_importance("gain")]))}
    return text, meta


def choose_threshold(val: list[dict[str, Any]], model: se.TreeModel) -> dict[str, Any]:
    scored = [(model.probability(r["features"]), _target(r)) for r in val if r.get("features")]
    best = None
    for t in [i / 100 for i in range(0, 100)]:
        kept = [y for p, y in scored if p >= t]
        if not kept:
            break
        prec = sum(kept) / len(kept)
        if prec >= TARGET_PRECISION:
            best = {"threshold": t, "validation_precision": round(prec, 4), "validation_kept": len(kept)}
            break
    return best or {"threshold": 0.99, "validation_precision": None, "validation_kept": 0, "note": "target precision not reached"}


def apply_gate(rows: list[dict[str, Any]], model: se.TreeModel, threshold: float) -> None:
    for r in rows:
        if r.get("missing_text"):
            continue
        p = model.probability(r["features"]) if r.get("features") else None
        r["gate_probability"] = None if p is None else round(p, 4)
        r["structured_lightgbm"] = r["structured_rules"] if p is not None and p >= threshold else ev.ABSTAIN


def write_model_module(path: Path, text: str, meta: dict[str, Any]) -> None:
    body = ('"""Trained gate for structured_evidence: a LightGBM model saved as text and evaluated in pure Python.\n\n'
            "Generated by benchmark/structured_reader_evidence_inference.py --train-gate. Do not edit by hand.\n"
            'It scores how likely a rule-based reading is right. It never produces or changes a reading.\n"""\n\n'
            f"METADATA = {json.dumps(meta, indent=1, sort_keys=True)}\n\nMODEL_TEXT = {json.dumps(text)}\n")
    body = body.replace(": true", ": True").replace(": false", ": False").replace(": null", ": None")
    path.write_text(body, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--train-gate", action="store_true", help="train on train, pick threshold on validation, write the model module")
    ap.add_argument("--score-test", action="store_true", help="score the test split once with the frozen gate")
    args = ap.parse_args()
    cases, meta = ev.load(args.data)
    args.out.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {"benchmark": "evidence-inference-2.0", "evidence_class": "expert_labelled", "source": meta,
                              "target_precision": TARGET_PRECISION, "settings": {}}
    splits = ["train", "validation"] + (["test"] if args.score_test else [])
    rows = {(s, setting): run_split(args.data, cases[s], setting, args.workers)
            for s in splits for setting in ("full_text", "passage_given")}
    model_path = ROOT / "src" / "sycophancy_search" / "structured_gate_model.py"
    if args.train_gate:
        text, gate_meta = train_gate(rows[("train", "full_text")] + rows[("train", "passage_given")], args.out)
        model = se.TreeModel(text)
        pick = choose_threshold(rows[("validation", "full_text")] + rows[("validation", "passage_given")], model)
        gate_meta.update(pick)
        gate_meta["dataset_commit"] = ev.COMMIT
        gate_meta["model_sha256"] = hashlib.sha256(text.encode()).hexdigest()
        write_model_module(model_path, text, gate_meta)
        report["gate"] = gate_meta
    model, gmeta = se.load_gate() if not args.train_gate else (model, gate_meta)
    if model is None:
        raise SystemExit("no gate model; run with --train-gate first")
    report["gate"] = gmeta
    for (split, setting), rs in rows.items():
        apply_gate(rs, model, gmeta["threshold"])
        report["settings"].setdefault(setting, {})[split] = {
            "label_counts": dict(Counter(r["gold"] for r in rs)),
            "missing_article_text": sum(bool(r.get("missing_text")) for r in rs),
            "retrieval_top1_is_doctor_passage": round(sum(bool(r.get("retrieved_hit")) for r in rs) / len(rs), 4),
            "retrieval_top5_contains_doctor_passage": round(sum(bool(r.get("any_retrieved_hit")) for r in rs) / len(rs), 4),
            "rule_abstention_reasons": dict(Counter(x for r in rs if r.get("structured_rules") == ev.ABSTAIN
                                                    for x in r.get("rule_reasons") or ["missing_text"]).most_common()),
            "systems": {k: metrics([r for r in rs if not r.get("missing_text")], k)
                        for k in ("current_engine", "structured_rules", "structured_lightgbm")}}
        with (args.out / f"predictions_{split}_{setting}.jsonl").open("w", encoding="utf-8") as fh:
            for r in rs:
                fh.write(json.dumps({k: v for k, v in r.items() if k != "features"}, sort_keys=True) + "\n")
    (args.out / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    for setting, by in report["settings"].items():
        for split, rep in by.items():
            print(f"\n{setting} / {split}: top1 retrieval {rep['retrieval_top1_is_doctor_passage']}")
            print(f"  {'system':22} cover  acc_dec  acc_all  unsupported/decided")
            for k, m in rep["systems"].items():
                print(f"  {k:22} {m['coverage']!s:6} {m['accuracy_when_decided']!s:7} {m['accuracy_all']!s:7} {m['unsupported_claim_rate_of_decided']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
