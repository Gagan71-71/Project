import math, re
from collections import defaultdict
from urllib.parse import urlparse, unquote
from .engine import load_csv
from .text import normalize


def key(row):
    doi = unquote(str(row.get("doi", "") or "")).strip()
    doi = re.sub(r"^(?:https?://)?(?:dx\.)?doi\.org/|^doi:\s*", "", doi, flags=re.I).rstrip(".,;/").casefold()
    if re.fullmatch(r"10\.\d{4,9}/\S+",doi,re.I): return "doi:" + doi
    url = str(row.get("url", "") or "").strip()
    if url:
        try:
            parsed = urlparse(url)
            host = parsed.hostname.lower().removeprefix("www.") if parsed.hostname else ""
            path = re.sub(r"/+", "/", unquote(parsed.path)).rstrip("/")
            if parsed.scheme.lower() in {"http", "https"} and host:
                if host == "doi.org":
                    doi_path = path.lstrip("/")
                    doi_path=re.sub(r"\s+", "", doi_path).rstrip(".,;/").casefold()
                    if re.fullmatch(r"10\.\d{4,9}/\S+",doi_path,re.I): return "doi:" + doi_path
                return "url:" + host + path
        except ValueError:
            pass
    title_key = re.sub(r"[^a-z0-9]", "", normalize(row.get("title", "")))
    return "title:" + title_key if title_key else ""


def dcg(rels):
    return sum((2 ** r - 1) / math.log2(i + 2) for i, r in enumerate(rels))


def evaluate(system_rows, gold_rows, ks=(10, 20, 50)):
    # Reject malformed cutoffs rather than silently returning misleading slices
    # (negative k values, booleans and fractional values have surprising Python
    # slicing behavior and are not meaningful retrieval cutoffs).
    try:
        ks = tuple(ks)
    except TypeError:
        raise ValueError("ks must be a non-empty iterable of positive integers.") from None
    if not ks or any(isinstance(k, bool) or not isinstance(k, int) or k <= 0 for k in ks):
        raise ValueError("ks must contain only positive integers.")
    ks = tuple(dict.fromkeys(ks))
    # An omitted/invalid label is unjudged. Treating it as irrelevant inflates
    # precision and nDCG, so metrics are unavailable until at least one valid
    # explicit label exists.
    valid_labels = {0, 1, 2}
    gold = {}
    conflicting = set()
    invalid = 0
    for row in gold_rows:
        try:
            raw_label=row.get("label")
            if isinstance(raw_label,bool): raise ValueError
            numeric=float(raw_label)
            if not numeric.is_integer(): raise ValueError
            label=int(numeric)
        except (TypeError, ValueError):
            invalid += 1
            continue
        if label not in valid_labels:
            invalid += 1
            continue
        identity=key(row)
        if not identity:
            invalid+=1
            continue
        if identity in gold and gold[identity]!=label:
            if identity not in conflicting: invalid+=1
            conflicting.add(identity)
            invalid+=1
            continue
        gold[identity] = label
    for identity in conflicting:
        gold.pop(identity,None)
    ranked = []
    seen = set()
    unidentifiable = 0
    for row in system_rows:
        k = key(row)
        if not k:
            unidentifiable+=1
            continue
        if k not in seen: ranked.append((k, row)); seen.add(k)
    out = {"returned_unique": len(ranked), "gold_pool_size": len(gold), "invalid_or_unlabelled_gold_rows": invalid,
           "conflicting_duplicate_gold_identities": len(conflicting), "unidentifiable_returned_rows": unidentifiable,
           "gold_relevant_count": sum(1 for v in gold.values() if v == 2),
           "adjacent_gold_count": sum(1 for v in gold.values() if v == 1), "metrics": {},
           "metric_status": "available" if gold else "unavailable_no_validated_labels"}
    if not gold:
        out["metric_note"] = "Relevance metrics require explicit gold labels 0, 1, or 2; unlabelled rows are not treated as irrelevant."
        out["unlabelled_returned"] = len(ranked)
        out["unmatched_gold"] = []
        return out
    relevant_keys = {k for k, v in gold.items() if v == 2}
    for n in ks:
        top = ranked[:n]
        labels = [gold.get(k) for k, _ in top]
        judged = [v for v in labels if v is not None]
        judged_count=len(judged)
        retrieved_relevant = sum(1 for v in judged if v == 2)
        precision = retrieved_relevant / judged_count if judged_count else None
        recall = retrieved_relevant / len(relevant_keys) if relevant_keys else None
        ideal = sorted(gold.values(), reverse=True)[:n]
        ndcg_available=(bool(labels) and all(v is not None for v in labels) and bool(ideal) and bool(dcg(ideal)))
        ndcg = dcg(labels) / dcg(ideal) if ndcg_available else None
        out["metrics"][str(n)] = {"precision_at_k": round(precision, 4) if precision is not None else None,
                                  "precision_denominator": "judged_records_in_top_k",
                                  "recall_at_k_within_labelled_pool": round(recall, 4) if recall is not None else None,
                                  "ndcg_at_k": round(ndcg, 4) if ndcg is not None else None,
                                  "ndcg_status": "available" if ndcg_available else "unavailable_unjudged_or_empty_top_k_or_no_relevant_gold",
                                  "judged_count_at_k": judged_count,"unjudged_count_at_k":len(labels)-judged_count,
                                  "judged_coverage_at_k":round(judged_count/len(labels),4) if labels else None,
                                  "adjacent_rate_at_k_judged": round(sum(v == 1 for v in judged) / judged_count, 4) if judged_count else None,
                                  "irrelevant_rate_at_k_judged": round(sum(v == 0 for v in judged) / judged_count, 4) if judged_count else None}
    out["unlabelled_returned"] = sum(1 for k, _ in ranked if k not in gold)
    out["unmatched_gold"] = sorted(relevant_keys - {k for k, _ in ranked})
    return out


def compare(ours_path, baseline_path, gold_path, ks=(10,20,50)):
    gold = load_csv(gold_path)
    ours = load_csv(ours_path); baseline = load_csv(baseline_path)
    return {"ours": evaluate(ours, gold, ks), "baseline": evaluate(baseline, gold, ks),
            "methodology": "Labels 2=directly relevant, 1=adjacent, 0=irrelevant. Precision@k counts only label 2. Recall is limited to the manually labelled pool, not the universe of all papers. Results not in the gold file are unjudged, not automatically irrelevant."}
