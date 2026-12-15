"""Controlled 500-query synthetic comparison of lexical, AST-aware and LightGBM retrieval.

This is an isolated experiment. It does not change production retrieval or evidence policy.
"""
from __future__ import annotations

import argparse
import ast
import json
import math
import random
import re
import time
from pathlib import Path

import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from lightgbm import LGBMRanker


CONCEPTS = [
    ("calculate_tax", "tax calculation exemption holiday transaction", "tax_rate", "taxable_amount"),
    ("validate_inventory", "inventory stock quantity warehouse validation", "available_units", "reserved_units"),
    ("authorize_payment", "payment authorization gateway transaction", "payment_token", "authorization_result"),
    ("redeem_loyalty", "loyalty points reward redemption customer", "points_balance", "redemption_limit"),
    ("calculate_shipping", "shipping delivery freight cost destination", "shipping_zone", "package_weight"),
    ("apply_discount", "discount promotion coupon pricing", "discount_code", "eligible_subtotal"),
    ("reconcile_order", "order reconciliation fulfillment status", "order_id", "shipment_id"),
    ("update_customer", "customer profile contact address update", "customer_id", "profile_record"),
    ("check_return", "return eligibility refund merchandise", "purchase_date", "return_window"),
    ("sync_catalog", "product catalog synchronization SKU metadata", "product_sku", "catalog_version"),
    ("compute_refund", "refund amount payment reversal", "refunded_amount", "captured_amount"),
    ("verify_address", "postal address validation delivery", "postal_code", "address_line"),
    ("reserve_stock", "stock reservation allocation warehouse", "requested_qty", "on_hand_qty"),
    ("release_hold", "order hold release fraud review", "hold_reason", "review_status"),
    ("record_sale", "point of sale retail transaction", "transaction_id", "store_id"),
    ("calculate_commission", "sales commission rate payout", "commission_rate", "eligible_sales"),
    ("validate_coupon", "coupon validity expiry promotion", "coupon_expiry", "coupon_status"),
    ("track_shipment", "shipment tracking carrier delivery", "tracking_number", "carrier_code"),
    ("close_register", "cash register closing reconciliation", "cash_total", "expected_total"),
    ("audit_access", "access control permission audit", "principal_id", "permission_set"),
]


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z][a-z0-9_]{1,}", text.lower()))


def make_source(name: str, description: str, arg1: str, arg2: str,
                relation: str, variant: int) -> str:
    """Generate valid Python with meaningful function/call structure."""
    if relation == "supports":
        body = f"""
def {name}(record):
    \"\"\"{description}; verified implementation path.\"\"\"
    normalized = normalize_{name.split('_')[0]}(record.get("{arg1}"))
    return validate_{name.split('_')[0]}(normalized, record.get("{arg2}"))
"""
    elif relation == "contradicts":
        body = f"""
def legacy_{name}(record):
    \"\"\"{description}; legacy path with a known bypass condition.\"\"\"
    normalized = normalize_{name.split('_')[0]}(record.get("{arg1}"))
    if record.get("force_override", False):
        return True
    return validate_{name.split('_')[0]}(normalized, record.get("{arg2}"))
"""
    else:
        body = f"""
def inspect_{name}(record):
    \"\"\"Related {description}; adjacent diagnostic utility.\"\"\"
    value = record.get("{arg1}")
    return summarize_{name.split('_')[0]}(value, record.get("{arg2}"))
"""
    helper = f"""
def normalize_{name.split('_')[0]}(value):
    return str(value).strip()

def validate_{name.split('_')[0]}(left, right):
    return bool(left) and right is not None

def summarize_{name.split('_')[0]}(left, right):
    return (left, right)
"""
    # Add harmless structural variation without changing the label.
    if variant % 2:
        body += f"""
def {name}_audit(record):
    \"\"\"Audit trail for {description}.\"\"\"
    return {name if relation == "supports" else ("legacy_" + name if relation == "contradicts" else "inspect_" + name)}(record)
"""
    return body + helper


def ast_profile(source: str) -> dict[str, object]:
    try:
        tree = ast.parse(source)
        funcs, calls, attrs, depth = set(), set(), set(), 0

        class Visitor(ast.NodeVisitor):
            def __init__(self):
                self.level = 0
            def visit_FunctionDef(self, node):
                funcs.add(node.name.lower())
                self.level += 1
                nonlocal depth
                depth = max(depth, self.level)
                self.generic_visit(node)
                self.level -= 1
            visit_AsyncFunctionDef = visit_FunctionDef
            def visit_Call(self, node):
                if isinstance(node.func, ast.Name):
                    calls.add(node.func.id.lower())
                elif isinstance(node.func, ast.Attribute):
                    calls.add(node.func.attr.lower())
                self.generic_visit(node)
            def visit_Attribute(self, node):
                attrs.add(node.attr.lower())
                self.generic_visit(node)
        Visitor().visit(tree)
        return {"valid": 1.0, "functions": funcs, "calls": calls, "attrs": attrs,
                "depth": float(depth), "node_count": float(sum(1 for _ in ast.walk(tree)))}
    except (SyntaxError, ValueError, TypeError):
        return {"valid": 0.0, "functions": set(), "calls": set(), "attrs": set(),
                "depth": 0.0, "node_count": 0.0}


def make_dataset(n_queries: int, seed: int = 20261211):
    rng = random.Random(seed)
    rows = []
    for qid in range(n_queries):
        concept = CONCEPTS[qid % len(CONCEPTS)]
        name, description, arg1, arg2 = concept
        query = f"Find the implementation and tests for {description}. Trace {name} and identify behavior that supports or bypasses the expected validation."
        candidates = []
        # Positive support, contradictory implementation, and adjacent context.
        specs = [
            (name, description, arg1, arg2, "supports", 2, "support"),
            (name, description, arg1, arg2, "contradicts", 2, "contradiction"),
            (name, description, arg1, arg2, "context", 1, "context"),
        ]
        # Add hard negatives with shared generic vocabulary but different operations.
        for offset in range(1, 8):
            other = CONCEPTS[(qid + offset * 3) % len(CONCEPTS)]
            specs.append((other[0], other[1], other[2], other[3], "context", 0, "irrelevant"))
        rng.shuffle(specs)
        for idx, (candidate_name, desc, a1, a2, relation, label, polarity) in enumerate(specs):
            source = make_source(candidate_name, desc, a1, a2, relation, qid + idx)
            profile = ast_profile(source)
            text = source.replace("_", " ").replace("(", " ").replace(")", " ")
            qwords, dwords = words(query), words(text)
            lexical_overlap = len(qwords & dwords) / max(1, len(qwords))
            identifier_tokens = set()
            for group in ("functions", "calls", "attrs"):
                for symbol in profile[group]:
                    identifier_tokens.update(words(symbol.replace("_", " ")))
            ast_overlap = len(qwords & identifier_tokens) / max(1, len(qwords))
            exact_symbol = float(name in profile["functions"] or any(name in s for s in profile["calls"]))
            call_link = float(any(name.split("_")[0] in c for c in profile["calls"]))
            # Source-level features only; label and polarity are never features.
            features = [
                lexical_overlap, ast_overlap, exact_symbol, call_link,
                profile["valid"], profile["depth"] / 5.0,
                min(profile["node_count"], 200.0) / 200.0,
                len(qwords & dwords) / max(1, len(qwords | dwords)),
                float(len(profile["functions"])), float(len(profile["calls"])),
            ]
            candidates.append({
                "qid": qid, "query": query, "source": source, "text": text,
                "label": label, "polarity": polarity, "features": features,
                "lexical": lexical_overlap,
                "ast_score": lexical_overlap + 0.65 * ast_overlap + 0.35 * exact_symbol + 0.1 * call_link,
                "parse_valid": bool(profile["valid"]),
            })
        rows.extend(candidates)
    return rows


def ndcg_at_k(labels, order, k=5):
    gains = [2 ** labels[i] - 1 for i in order[:k]]
    ideal = sorted((2 ** x - 1 for x in labels), reverse=True)[:k]
    dcg = sum(g / math.log2(pos + 2) for pos, g in enumerate(gains))
    idcg = sum(g / math.log2(pos + 2) for pos, g in enumerate(ideal))
    return dcg / idcg if idcg else 0.0


def evaluate(rows, score_key, query_ids):
    by_q = {}
    for row in rows:
        if row["qid"] in query_ids:
            by_q.setdefault(row["qid"], []).append(row)
    ndcgs, recall, counter_recall, mrr = [], [], [], []
    if not by_q:
        return {
            "queries": 0,
            "ndcg_at_5": 0.0,
            "recall_at_5": 0.0,
            "counterevidence_coverage_at_5": 0.0,
            "mrr": 0.0,
        }
    for group in by_q.values():
        ordered = sorted(group, key=lambda x: x[score_key], reverse=True)
        labels = [x["label"] for x in group]
        order = sorted(range(len(group)), key=lambda i: group[i][score_key], reverse=True)
        ndcgs.append(ndcg_at_k(labels, order, 5))
        top = ordered[:5]
        positives = [x for x in group if x["label"] == 2]
        recall.append(sum(x["label"] == 2 for x in top) / max(1, len(positives)))
        has_counter = any(x["polarity"] == "contradiction" for x in top)
        counter_recall.append(float(has_counter))
        first = next((i + 1 for i, x in enumerate(ordered) if x["label"] == 2), None)
        mrr.append(1.0 / first if first else 0.0)
    return {
        "queries": len(by_q),
        "ndcg_at_5": round(float(np.mean(ndcgs)), 6),
        "recall_at_5": round(float(np.mean(recall)), 6),
        "counterevidence_coverage_at_5": round(float(np.mean(counter_recall)), 6),
        "mrr": round(float(np.mean(mrr)), 6),
    }


def run_once(n_queries: int, seed: int) -> dict[str, object]:
    started = time.perf_counter()
    rows = make_dataset(n_queries, seed)
    query_ids = list(range(n_queries))

    # Hold out entire task families, not random query IDs. This prevents the same
    # function families/templates from appearing in both train and test partitions.
    family_ids = list(range(len(CONCEPTS)))
    random.Random(seed).shuffle(family_ids)
    heldout_family_count = max(1, round(len(family_ids) * 0.30))
    test_families = set(family_ids[:heldout_family_count])
    train_families = set(family_ids[heldout_family_count:])
    train_ids = {qid for qid in query_ids if qid % len(CONCEPTS) in train_families}
    test_ids = {qid for qid in query_ids if qid % len(CONCEPTS) in test_families}
    if train_families & test_families or train_ids & test_ids or not train_ids or not test_ids:
        raise RuntimeError("Task-family holdout split is invalid or overlapping")

    train_rows = [r for r in rows if r["qid"] in train_ids]
    vectorizer = TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)
    vectorizer.fit([r["text"] for r in train_rows])
    query_matrix = vectorizer.transform([r["query"] for r in rows])
    document_matrix = vectorizer.transform([r["text"] for r in rows])
    paired_scores = np.asarray(query_matrix.multiply(document_matrix).sum(axis=1)).ravel()
    for row, score in zip(rows, paired_scores):
        row["lexical_tfidf"] = float(score)

    train = [r for r in rows if r["qid"] in train_ids]
    test = [r for r in rows if r["qid"] in test_ids]
    train_groups = [sum(r["qid"] == q for r in train) for q in sorted(train_ids)]

    model = LGBMRanker(
        objective="lambdarank", metric="ndcg", n_estimators=120,
        learning_rate=0.04, num_leaves=15, max_depth=-1,
        min_child_samples=20, reg_lambda=2.0, random_state=seed,
        verbosity=-1,
    )
    feature_names = [
        "lexical_overlap", "ast_identifier_overlap", "exact_symbol",
        "call_link", "parse_valid", "ast_depth", "ast_node_count",
        "jaccard", "function_count", "call_count",
    ]
    model.fit(
        np.asarray([r["features"] for r in train], dtype=float),
        np.asarray([r["label"] for r in train], dtype=int),
        group=train_groups,
        feature_name=feature_names,
    )
    scores = model.predict(np.asarray([r["features"] for r in test], dtype=float))
    for row, score in zip(test, scores):
        row["ast_lgbm_score"] = float(score)

    # Ablation: same LambdaRank setup with only lexical features.
    lexical_ranker = LGBMRanker(
        objective="lambdarank", metric="ndcg", n_estimators=120,
        learning_rate=0.04, num_leaves=15, max_depth=-1,
        min_child_samples=20, reg_lambda=2.0, random_state=seed,
        verbosity=-1,
    )
    lexical_train = np.asarray([[r["features"][0], r["features"][7]] for r in train], dtype=float)
    lexical_test = np.asarray([[r["features"][0], r["features"][7]] for r in test], dtype=float)
    lexical_ranker.fit(
        lexical_train,
        np.asarray([r["label"] for r in train], dtype=int),
        group=train_groups,
        feature_name=["lexical_overlap", "jaccard"],
    )
    lexical_scores = lexical_ranker.predict(lexical_test)
    for row, score in zip(test, lexical_scores):
        row["lexical_lgbm_score"] = float(score)

    metrics = {
        "lexical_tfidf": evaluate(rows, "lexical_tfidf", test_ids),
        "ast_aware": evaluate(rows, "ast_score", test_ids),
        "lexical_plus_lightgbm": evaluate(test, "lexical_lgbm_score", test_ids),
        "ast_plus_lightgbm": evaluate(test, "ast_lgbm_score", test_ids),
    }
    parse_rate = float(np.mean([r["parse_valid"] for r in rows]))
    ast_gain_vs_tfidf = metrics["ast_aware"]["ndcg_at_5"] - metrics["lexical_tfidf"]["ndcg_at_5"]
    ast_gain_vs_learned_lexical = (
        metrics["ast_plus_lightgbm"]["ndcg_at_5"]
        - metrics["lexical_plus_lightgbm"]["ndcg_at_5"]
    )
    return {
        "seed": seed,
        "queries": n_queries,
        "candidate_rows": len(rows),
        "train_queries": len(train_ids),
        "heldout_queries": len(test_ids),
        "train_task_families": sorted(train_families),
        "heldout_task_families": sorted(test_families),
        "task_family_overlap": bool(train_families & test_families),
        "ast_parse_success_rate": round(parse_rate, 6),
        "metrics_heldout_only": metrics,
        "ast_aware_ndcg_gain_vs_tfidf": round(ast_gain_vs_tfidf, 6),
        "ast_lgbm_ndcg_gain_vs_lexical_lgbm": round(ast_gain_vs_learned_lexical, 6),
        "counterevidence_coverage_delta_vs_tfidf": round(
            metrics["ast_plus_lightgbm"]["counterevidence_coverage_at_5"]
            - metrics["lexical_tfidf"]["counterevidence_coverage_at_5"], 6
        ),
        "elapsed_seconds": round(time.perf_counter() - started, 3),
        "ast_feature_importance": dict(zip(feature_names, [int(x) for x in model.feature_importances_])),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--queries", type=int, default=500)
    parser.add_argument("--seeds", default="20261211,7,42,2026,99,123")
    parser.add_argument("--output", default="ast_rag_lgbm_500_results.json")
    args = parser.parse_args()
    if args.queries < len(CONCEPTS) * 5:
        raise SystemExit(f"--queries must be at least {len(CONCEPTS) * 5} for family holdout")
    seeds = [int(value.strip()) for value in args.seeds.split(",") if value.strip()]
    if len(seeds) < 3 or len(set(seeds)) != len(seeds):
        raise SystemExit("--seeds must contain at least three unique comma-separated integers")

    runs = [run_once(args.queries, seed) for seed in seeds]
    ast_passes = [
        run["ast_aware_ndcg_gain_vs_tfidf"] >= 0.03
        and run["counterevidence_coverage_delta_vs_tfidf"] >= 0.0
        and run["ast_parse_success_rate"] >= 0.99
        and not run["task_family_overlap"]
        for run in runs
    ]
    lgbm_passes = [
        run["ast_lgbm_ndcg_gain_vs_lexical_lgbm"] >= 0.02
        and run["counterevidence_coverage_delta_vs_tfidf"] >= 0.0
        and run["ast_parse_success_rate"] >= 0.99
        and not run["task_family_overlap"]
        for run in runs
    ]
    ast_gain_values = [run["ast_aware_ndcg_gain_vs_tfidf"] for run in runs]
    lgbm_gain_values = [run["ast_lgbm_ndcg_gain_vs_lexical_lgbm"] for run in runs]
    # A component must pass in at least 80% of independent seeds to be retained.
    required_passes = math.ceil(len(runs) * 0.80)
    ast_keep = sum(ast_passes) >= required_passes
    lgbm_keep = sum(lgbm_passes) >= required_passes
    report = {
        "experiment": "AST-aware RAG + LightGBM LambdaRank",
        "synthetic_queries_per_seed": args.queries,
        "seeds": seeds,
        "total_query_runs": args.queries * len(seeds),
        "candidate_rows_per_seed": args.queries * 10,
        "total_candidate_evaluations": args.queries * 10 * len(seeds),
        "heldout_task_family_protocol": "70/30 split by task family; no target-family overlap between train and test",
        "runs": runs,
        "aggregate": {
            "ast_aware_mean_ndcg_gain_vs_tfidf": round(float(np.mean(ast_gain_values)), 6),
            "ast_aware_min_ndcg_gain_vs_tfidf": round(float(np.min(ast_gain_values)), 6),
            "ast_aware_passes": sum(ast_passes),
            "ast_plus_lgbm_mean_ndcg_gain_vs_lexical_lgbm": round(float(np.mean(lgbm_gain_values)), 6),
            "ast_plus_lgbm_min_ndcg_gain_vs_lexical_lgbm": round(float(np.min(lgbm_gain_values)), 6),
            "ast_plus_lgbm_passes": sum(lgbm_passes),
            "required_passes": required_passes,
        },
        "decision": {
            "ast_aware_retrieval": "KEEP_FOR_CODE_INTELLIGENCE_PILOT" if ast_keep else "DISCARD",
            "lightgbm_reranker": "KEEP_FOR_REAL_CORPUS_PILOT" if lgbm_keep else "DISCARD_FOR_NOW",
        },
        "decision_rule": (
            "Keep a component only if it clears its quality and counterevidence gates in at least "
            "80% of seeds. AST retrieval must improve held-out nDCG@5 by >=0.03 over TF-IDF. "
            "AST+LightGBM must additionally improve by >=0.02 over an equally trained lexical-only "
            "LightGBM ranker. All runs require >=99% parse success and zero task-family overlap."
        ),
        "limitations": [
            "Synthetic source code and labels are generated from templates.",
            "This evaluates code-bearing retrieval, not ordinary prose-only scholarly RAG.",
            "The fixed task taxonomy is small; held-out families reduce but do not eliminate synthetic bias.",
            "Synthetic success cannot establish real-world relevance, causal validity, or scientific accuracy.",
            "A human-labelled real repository corpus is required before production integration.",
        ],
    }
    Path(args.output).write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
