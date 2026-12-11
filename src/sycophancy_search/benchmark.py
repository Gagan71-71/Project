import math, re
from collections import defaultdict
from .engine import load_csv
from .text import normalize


def key(row):
    doi = normalize(row.get("doi", "")).replace(" ", "")
    if doi: return "doi:" + doi
    return "title:" + re.sub(r"[^a-z0-9]", "", normalize(row.get("title", "")))


def dcg(rels):
    return sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(rels))


def evaluate(system_rows, gold_rows, ks=(10, 20, 50)):
    gold = {key(r): int(r.get("label", 0)) for r in gold_rows if r.get("title")}
    ranked = []
    seen = set()
    for row in system_rows:
        k = key(row)
        if k not in seen: ranked.append((k, row)); seen.add(k)
    out = {"returned_unique": len(ranked), "gold_pool_size": len(gold),
           "gold_relevant_count": sum(1 for v in gold.values() if v == 2),
           "adjacent_gold_count": sum(1 for v in gold.values() if v == 1), "metrics": {}}
    relevant_keys = {k for k, v in gold.items() if v == 2}
    for n in ks:
        top = ranked[:n]
        labels = [gold.get(k, 0) for k, _ in top]
        retrieved_relevant = sum(1 for v in labels if v == 2)
        precision = retrieved_relevant / n if n else 0
        recall = retrieved_relevant / len(relevant_keys) if relevant_keys else 0
        ideal = sorted(gold.values(), reverse=True)[:n]
        ndcg = dcg(labels) / dcg(ideal) if ideal and dcg(ideal) else 0
        out["metrics"][str(n)] = {"precision_at_k": round(precision, 4), "recall_at_k_within_labelled_pool": round(recall, 4),
                                  "ndcg_at_k": round(ndcg, 4), "adjacent_rate_at_k": round(sum(v == 1 for v in labels) / n, 4) if n else 0,
                                  "irrelevant_rate_at_k": round(sum(v == 0 for v in labels) / n, 4) if n else 0}
    out["unlabelled_returned"] = sum(1 for k, _ in ranked if k not in gold)
    out["unmatched_gold"] = sorted(relevant_keys - {k for k, _ in ranked})
    return out


def compare(ours_path, baseline_path, gold_path, ks=(10,20,50)):
    gold = load_csv(gold_path)
    ours = load_csv(ours_path); baseline = load_csv(baseline_path)
    return {"ours": evaluate(ours, gold, ks), "baseline": evaluate(baseline, gold, ks),
            "methodology": "Labels 2=directly relevant, 1=adjacent, 0=irrelevant. Precision@k counts only label 2. Recall is limited to the manually labelled pool, not the universe of all papers. Results not in the gold file are unjudged, not automatically irrelevant."}
