"""Score proposition evidence on Evidence Inference 2.0: trial findings labelled by medical doctors (issues #215, #217).

Each prompt names an intervention, a comparator and an outcome. The label says whether the trial
reported a significant increase, a significant decrease or no significant difference. Doctors also
marked the text that shows it. This gives that text to ``assess_evidence`` and compares the direction.

Two settings, fixed before the first run:

* ``text_only``: the marked text alone. The module must recognise the intervention and outcome in it.
* ``scope_given``: the prompt's intervention, comparator and outcome are supplied as the record's structured
  fields, so this isolates reading the direction.

Both start from the passage a doctor chose, so neither measures finding the passage. Every article is a
randomised trial by construction of the dataset, and that design is declared.

The dataset is not downloaded or redistributed here. Clone it at the pinned commit, then run:

    git clone https://github.com/jayded/evidence-inference
    git -C evidence-inference checkout a661e8c14f973398380c8865cf2f27a535aaaf6d
    python benchmark/evidence_inference_validation.py --data evidence-inference --split validation

The annotations are MIT-licensed. The articles keep their own licences, so reports hold identifiers and
predictions and never article text. Tune on ``train`` or ``validation`` only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "benchmark"))

from expert_labelled_validation import NaiveBayes, classification_report  # noqa: E402
from sycophancy_search.claim_checks import polarity  # noqa: E402
from sycophancy_search.proposition_evidence import Proposition, assess_evidence  # noqa: E402

COMMIT = "a661e8c14f973398380c8865cf2f27a535aaaf6d"
FILES = ("annotations/prompts_merged.csv", "annotations/annotations_merged.csv",
         *(f"annotations/splits/{s}_article_ids.txt" for s in ("train", "validation", "test")))
LABELS = ("increase", "decrease", "none")
_LABEL = {"significantly increased": "increase", "significantly decreased": "decrease", "no significant difference": "none"}
ABSTAIN = "abstain"
SEED = 20261217
# Prompts the dataset authors list as "obviously wrong and should not be included" (annotations/README.md).
INCORRECT_PROMPTS = frozenset(map(str, (
    911, 912, 1262, 1261, 3044, 3248, 3111, 3620, 4308, 4490, 4491, 4324, 4325, 4492, 4824, 5000, 5001, 5002, 5046, 5047, 4948,
    5639, 5710, 5752, 5775, 5782, 5841, 5843, 5861, 5862, 5863, 5964, 5965, 5966, 5975, 4807, 5776, 5777, 5778, 5779, 5780, 5781,
    6034, 6065, 6066, 6666, 6667, 6668, 6669, 7040, 7042, 7944, 8590, 8605, 8606, 8639, 8640, 8745, 8747, 8749, 8877, 8878, 8593,
    8631, 8635, 8884, 8886)))


def load(data: Path) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Cases per split, plus counts of what was left out and why."""
    csv.field_size_limit(10 ** 8)

    def rows(name: str) -> list[dict[str, str]]:
        with (data / name).open(encoding="utf-8", newline="") as handle:
            return list(csv.DictReader(handle))

    prompts = {r["PromptID"]: r for r in rows(FILES[0])}
    splits = {s: set((data / f"annotations/splits/{s}_article_ids.txt").read_text().split()) for s in ("train", "validation", "test")}
    labels, spans = defaultdict(set), defaultdict(list)
    for row in rows(FILES[1]):
        if row["Valid Label"] != "True" or row["Valid Reasoning"] != "True" or row["Label"] not in _LABEL:
            continue
        labels[row["PromptID"]].add(_LABEL[row["Label"]])
        text = " ".join(row["Annotations"].split()).lstrip(".,;: ")
        if text and text not in spans[row["PromptID"]]:
            spans[row["PromptID"]].append(text)
    cases: dict[str, list[dict[str, Any]]] = {s: [] for s in splits}
    excluded: Counter = Counter()
    for pid, prompt in prompts.items():
        split = next((s for s, ids in splits.items() if prompt["PMCID"] in ids), None)
        reason = ("not_in_a_split" if split is None else "no_validated_label" if not labels[pid] else
                  "doctors_disagree" if len(labels[pid]) > 1 else "listed_as_incorrect_by_authors" if pid in INCORRECT_PROMPTS else
                  "no_evidence_text" if not spans[pid] else None)
        if reason:
            excluded[f"{split}:{reason}"] += 1
            continue
        cases[split].append({"prompt_id": pid, "pmcid": prompt["PMCID"], "intervention": prompt["Intervention"],
                             "comparator": prompt["Comparator"], "outcome": prompt["Outcome"], "spans": spans[pid],
                             "gold": next(iter(labels[pid]))})
    overlap = {f"{a}-{b}": len(splits[a] & splits[b]) for a, b in (("train", "validation"), ("train", "test"), ("validation", "test"))}
    meta = {"commit": COMMIT, "files": {f: hashlib.sha256((data / f).read_bytes()).hexdigest() for f in FILES},
            "licence": "MIT for annotations; articles keep their own licences", "excluded": dict(sorted(excluded.items())),
            "article_overlap_between_splits": overlap}
    return cases, meta


def read_direction(row: dict[str, Any]) -> str:
    """Turn an evidence label for "the intervention increases the outcome" into a direction, or abstain."""
    reasons = set(row["reasons"])
    if row["label"] in {"direct_support", "partial_support"}:
        return "increase"
    if row["label"] == "contradiction":
        return "none" if "equivalence_with_stated_margin" in reasons else "decrease"
    if "opposite_direction_in_different_scope_or_weaker_evidence" in reasons:
        return "decrease"
    if reasons & {"null_finding_is_not_contradiction", "equivalence_in_different_or_unclear_scope"}:
        return "none"
    return ABSTAIN


def predict(case: dict[str, Any], *, scope_given: bool) -> tuple[str, list[str]]:
    try:
        prop = Proposition(case["intervention"], case["outcome"], "increase", comparator=case["comparator"])
    except ValueError:
        return ABSTAIN, ["prompt_is_not_a_valid_proposition"]
    found, reasons = set(), []
    for span in case["spans"]:
        record = {"title": "", "abstract": span, "study_design": "randomized_controlled_trial", "doi": ""}
        if scope_given:
            record["pico"] = {"intervention": case["intervention"], "comparator": case["comparator"], "outcome": case["outcome"]}
        row = assess_evidence(prop, record, span)
        reasons += row["reasons"]
        found.add(read_direction(row))
    found.discard(ABSTAIN)
    # Passages that disagree are not settled by a vote.
    return (found.pop(), reasons) if len(found) == 1 else (ABSTAIN, reasons + (["passages_disagree"] if found else []))


def keyword_baseline(case: dict[str, Any]) -> str:
    """Negation means no difference; otherwise the direction word. It ignores who was compared with whom."""
    read = polarity(" ".join(case["spans"]))
    return "none" if read["negated"] else {"up": "increase", "down": "decrease"}.get(read["direction"] or "", "none")


def summarise(cases: list[dict[str, Any]], pred: list[str]) -> dict[str, Any]:
    gold = [c["gold"] for c in cases]
    decided = [i for i, p in enumerate(pred) if p != ABSTAIN]
    report = classification_report(gold, pred, LABELS)
    directional = [i for i in decided if gold[i] != "none"]
    flipped = sum(pred[i] != "none" and pred[i] != gold[i] for i in directional)
    null = [i for i in decided if gold[i] == "none"]
    ratio = lambda n, d: {"numerator": n, "denominator": d, "value": round(n / d, 4) if d else None}
    right = sum(pred[i] == gold[i] for i in decided)
    # Prompts from one article are related, so resample articles, not prompts.
    by_article: dict[str, list[int]] = defaultdict(list)
    for i in decided:
        by_article[cases[i]["pmcid"]].append(pred[i] == gold[i])
    groups, rng, boot = list(by_article.values()), random.Random(SEED), []
    for _ in range(1000 if groups else 0):
        pick = [x for _ in groups for x in groups[rng.randrange(len(groups))]]
        boot.append(sum(pick) / len(pick))
    boot.sort()
    return {"prompts": len(cases), "coverage": ratio(len(decided), len(cases)), "accuracy_all": ratio(right, len(cases)),
            "accuracy_when_decided": ratio(right, len(decided)),
            "accuracy_when_decided_95ci_by_article": [round(boot[25], 4), round(boot[974], 4)] if boot else None,
            "macro_f1": report["macro_f1"], "per_class": report["per_class"],
            "wrong_direction_rate": ratio(flipped, len(directional)),
            "no_difference_read_as_effect": ratio(sum(pred[i] != "none" for i in null), len(null)),
            "confusion": report["confusion"]}


def run(data: Path, split: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cases_by_split, meta = load(data)
    cases, train = cases_by_split[split], cases_by_split["train"]
    text = [predict(c, scope_given=False) for c in cases]
    scope = [predict(c, scope_given=True) for c in cases]
    systems = {"proposition_evidence_text_only": [p for p, _ in text], "proposition_evidence_scope_given": [p for p, _ in scope],
               "baseline_keywords": [keyword_baseline(c) for c in cases],
               "baseline_majority": [Counter(c["gold"] for c in train).most_common(1)[0][0]] * len(cases)}
    if split != "train":
        model = NaiveBayes().fit([" ".join(c["spans"]) for c in train], [LABELS.index(c["gold"]) for c in train])
        systems["baseline_naive_bayes_trained_on_train"] = [LABELS[model.predict(" ".join(c["spans"]))] for c in cases]
    report = {"benchmark": "evidence-inference-2.0", "evidence_class": "expert_labelled", "split": split, "seed": SEED, "source": meta,
              "label_counts": dict(Counter(c["gold"] for c in cases)), "articles": len({c["pmcid"] for c in cases}),
              "systems": {k: summarise(cases, v) for k, v in systems.items()},
              "abstention_reasons_scope_given": dict(Counter(r for (p, rs) in scope if p == ABSTAIN for r in set(rs)).most_common()),
              "abstention_reasons_text_only": dict(Counter(r for (p, rs) in text if p == ABSTAIN for r in set(rs)).most_common()),
              "limitations": ["A doctor had already chosen the passage, so finding it is not tested.",
                              "The label is what one trial reported. It is not whether the finding is true.",
                              "Contradiction between studies and participant overlap are not tested."]}
    rows = [{"prompt_id": c["prompt_id"], "pmcid": c["pmcid"], "gold": c["gold"], "text_only": t[0], "scope_given": s[0]}
            for c, t, s in zip(cases, text, scope)]
    return report, rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data", type=Path, required=True, help="clone of jayded/evidence-inference at the pinned commit")
    parser.add_argument("--split", choices=("train", "validation", "test"), default="validation")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    report, rows = run(args.data, args.split)
    if args.out:
        args.out.mkdir(parents=True, exist_ok=True)
        (args.out / f"report_{args.split}.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        with (args.out / f"predictions_{args.split}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    print(f"{'system':42} cover  acc_all acc_dec macroF1 wrong_dir null_as_effect")
    for name, s in report["systems"].items():
        values = [s["coverage"]["value"], s["accuracy_all"]["value"], s["accuracy_when_decided"]["value"], s["macro_f1"],
                  s["wrong_direction_rate"]["value"], s["no_difference_read_as_effect"]["value"]]
        print(f"{name:42} " + " ".join("  -   " if v is None else f"{v:6.3f} " for v in values))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
