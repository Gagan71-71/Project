"""Offline tests for benchmark/expert_labelled_validation.py (no downloads, no models)."""
import importlib.util
import io
import json
import math
import tarfile
import zipfile
from pathlib import Path

import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "benchmark" / "expert_labelled_validation.py"
SPEC = importlib.util.spec_from_file_location("expert_labelled_validation", SCRIPT)
mod = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = mod  # dataclasses need the module registered
SPEC.loader.exec_module(mod)


# ---------------------------------------------------------------- metrics

def test_ndcg_perfect_and_known_value():
    qrels = {"a": 2, "b": 1, "c": 0}
    assert mod.ndcg_at_k(["a", "b", "c"], qrels, 10) == pytest.approx(1.0)
    # b first, a second: (1/1 + 2/log2(3)) / (2/1 + 1/log2(3))
    expected = (1 + 2 / math.log2(3)) / (2 + 1 / math.log2(3))
    assert mod.ndcg_at_k(["b", "a"], qrels, 10) == pytest.approx(expected)


def test_ndcg_ideal_counts_judged_relevant_outside_the_ranking():
    # A relevant document never retrieved still lowers nDCG (trec_eval behaviour).
    assert mod.ndcg_at_k(["a"], {"a": 1, "z": 1}, 10) < 1.0
    assert mod.ndcg_at_k(["x"], {"a": 0}, 10) == 0.0


def test_recall_precision_mrr():
    qrels = {"a": 1, "b": 1, "c": 0}
    ranked = ["c", "a", "x", "b"]
    assert mod.recall_at_k(ranked, qrels, 2) == pytest.approx(0.5)
    assert mod.recall_at_k(ranked, qrels, 10) == pytest.approx(1.0)
    assert mod.precision_at_k(ranked, qrels, 4) == pytest.approx(0.5)
    assert mod.reciprocal_rank_at_k(ranked, qrels, 10) == pytest.approx(0.5)
    assert mod.reciprocal_rank_at_k(["x"], qrels, 10) == 0.0


def test_classification_report_macro_f1_and_confusion():
    gold = [0, 0, 1, 1]
    pred = [0, 1, 1, 1]
    report = mod.classification_report(gold, pred, [0, 1])
    assert report["accuracy"] == pytest.approx(0.75)
    assert report["per_class"]["0"]["recall"] == pytest.approx(0.5)
    assert report["per_class"]["1"]["precision"] == pytest.approx(0.6667, abs=1e-4)
    assert report["confusion"]["0"]["1"] == 1
    with pytest.raises(ValueError):
        mod.classification_report([0], [0, 1], [0, 1])


def test_paired_bootstrap_is_deterministic_and_brackets_mean():
    a, b = [0.5, 0.6, 0.7, 0.8], [0.4, 0.4, 0.4, 0.4]
    ci = mod.paired_bootstrap_ci(a, b)
    assert ci == mod.paired_bootstrap_ci(a, b)
    assert ci["ci_low"] <= ci["mean_difference"] <= ci["ci_high"]


# ---------------------------------------------------------------- parsers

def test_parse_yu2019_checks_published_counts():
    data = b"sentence,label\nSmoking causes cancer.,1\nX was associated with Y.,3\n"
    rows = mod.parse_yu2019(data, check_counts=False)
    assert [r["label"] for r in rows] == [1, 3]
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_yu2019(data)
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_yu2019(b"sentence,label\nx,7\n", check_counts=False)


def _tar(files: dict) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, text in files.items():
            payload = text.encode()
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return buffer.getvalue()


def test_parse_scifact_rejects_wrong_sizes():
    data = _tar({"data/corpus.jsonl": json.dumps({"doc_id": 1, "title": "t", "abstract": ["s"]}) + "\n",
                 "data/claims_dev.jsonl": json.dumps({"id": 1, "claim": "c", "evidence": {}}) + "\n"})
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_scifact(data)
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_scifact(_tar({"data/corpus.jsonl": ""}))


def test_scifact_direction_instances_one_per_doc_and_rejects_mixed():
    claims = [{"id": 3, "claim": "c", "evidence": {"10": [{"sentences": [2, 5], "label": "SUPPORT"},
                                                          {"sentences": [7], "label": "SUPPORT"}],
                                                   "11": [{"sentences": [0], "label": "CONTRADICT"}]}},
              {"id": 4, "claim": "no evidence", "evidence": {}}]
    out = mod.scifact_direction_instances(claims)
    assert [(i["doc_id"], i["label"], i["rationale_sentences"]) for i in out] == [
        ("10", "SUPPORT", [2, 5, 7]), ("11", "CONTRADICT", [0])]
    bad = [{"id": 1, "claim": "c", "evidence": {"1": [{"sentences": [0], "label": "SUPPORT"},
                                                       {"sentences": [1], "label": "CONTRADICT"}]}}]
    with pytest.raises(mod.DataIntegrityError):
        mod.scifact_direction_instances(bad)


def test_parse_trec_qrels_keeps_max_relevance_and_rejects_bad_lines():
    data = b"1 0.5 docA 2\n1 1 docA 1\n1 2 docB 0\n2 1 docC -1\n"
    qrels = mod.parse_trec_qrels(data)
    assert qrels == {"1": {"docA": 2, "docB": 0}, "2": {"docC": -1}}
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_trec_qrels(b"1 docA 2\n")


def test_parse_beir_trec_covid_reads_corpus_and_requires_50_queries():
    def archive(n_queries: int) -> bytes:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as z:
            z.writestr("trec-covid/corpus.jsonl", json.dumps({"_id": "d1", "title": "T", "text": "A"}) + "\n")
            z.writestr("trec-covid/queries.jsonl",
                       "".join(json.dumps({"_id": str(i), "text": f"q{i}"}) + "\n" for i in range(1, n_queries + 1)))
        return buffer.getvalue()
    corpus, queries = mod.parse_beir_trec_covid(archive(50))
    assert corpus["d1"] == {"doc_id": "d1", "title": "T", "abstract": "A"}
    assert queries["7"] == "q7"
    with pytest.raises(mod.DataIntegrityError):
        mod.parse_beir_trec_covid(archive(3))


def test_fetch_rejects_checksum_mismatch_and_drops_cache(tmp_path):
    source = mod.Source("demo", "https://example.invalid/demo.csv", "sha256", "0" * 64, "l", "c")
    cached = tmp_path / "demo_demo.csv"
    cached.write_bytes(b"tampered")
    with pytest.raises(mod.DataIntegrityError):
        mod.fetch(source, tmp_path)
    assert not cached.exists()


def test_fetch_accepts_matching_cache_without_network(tmp_path):
    payload = b"sentence,label\n"
    import hashlib
    source = mod.Source("demo", "https://example.invalid/demo.csv", "sha256",
                        hashlib.sha256(payload).hexdigest(), "l", "c")
    (tmp_path / "demo_demo.csv").write_bytes(payload)
    data, meta = mod.fetch(source, tmp_path)
    assert data == payload and meta["checksum_verified"] is True


def test_published_sources_are_https_and_pinned():
    for source in mod.SOURCES.values():
        assert source.url.startswith("https://")
    assert mod.SOURCES["yu2019"].checksum_kind == "sha256"
    assert "84abecc88b201a5ce27e1622597f780a9800c498" in mod.SOURCES["yu2019"].url
    assert mod.SOURCES["scifact"].checksum_kind == "sha256"
    assert mod.SOURCES["trec_covid_beir"].checksum == "ce62140cb23feb9becf6270d0d1fe6d1"


# ---------------------------------------------------------------- systems

def test_yu_mapping_covers_every_formidable_relationship_type():
    from sycophancy_search.causal_propositions import RelationshipType
    assert {t.value for t in RelationshipType} == set(mod.FORMIDABLE_TO_YU)


def test_evaluate_yu2019_on_small_sample():
    rows = [{"row": i, "sentence": s, "label": l} for i, (s, l) in enumerate([
        ("Smoking causes lung cancer.", 1), ("Exercise reduces mortality.", 1),
        ("Coffee intake was associated with lower risk.", 3), ("Obesity was correlated with diabetes.", 3),
        ("Vitamin D may prevent fractures.", 2), ("Statins might reduce stroke.", 2),
        ("The cohort included 400 adults.", 0), ("Follow-up lasted five years.", 0),
        ("Diet causes weight gain.", 1), ("Sleep was linked to mood.", 3)])]
    report, predictions = mod.evaluate_yu2019(rows)
    triage = report["systems"]["formidable_lexical_triage"]
    assert triage["correlation_to_causation_rate"] == 0.0
    assert triage["direct_causal_recall"] == 1.0
    assert len(predictions) == len(rows)
    assert "sentence" not in predictions[0]  # dataset text stays out of outputs


def test_naive_bayes_and_folds_are_deterministic():
    labels = [0, 1] * 10
    assert mod.stratified_folds(labels) == mod.stratified_folds(labels)
    assert sorted(set(mod.stratified_folds(labels))) == [0, 1, 2, 3, 4]
    model = mod.NaiveBayes().fit(["cause effect", "associated with"] * 5, [1, 3] * 5)
    assert model.predict("this cause") == 1


def _papers():
    return [
        {"paper_id": "p1", "title": "Vitamin D supplementation and fracture risk", "abstract": "Vitamin D reduced fractures in older adults."},
        {"paper_id": "p2", "title": "Coffee and sleep", "abstract": "Coffee intake was associated with poorer sleep."},
        {"paper_id": "p3", "title": "Fracture prevention trial", "abstract": "A randomized trial of vitamin D and calcium."},
        {"paper_id": "p4", "title": "Unrelated", "abstract": "Bird migration patterns across Europe."},
    ]


def test_bm25_and_lexical_rank_put_relevant_first():
    assert mod.bm25_rank("vitamin D fracture", _papers())[0] in {"p1", "p3"}
    assert mod.evidence_lexical_rank("vitamin fracture risk", _papers())[0] == "p1"


def test_product_rank_matches_the_ablation_bm25_strict_system():
    spec = importlib.util.spec_from_file_location(
        "ablation", ROOT / "benchmark" / "run_large_corpus_retrieval_ablation.py")
    ablation = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ablation)
    query = "vitamin D fracture"
    expected = [row["paper_id"] for row in ablation.ranked_variant(_papers(), query, top_k=4)]
    assert mod.product_rank(query, _papers(), top_k=4) == expected


def test_rank_systems_without_models_skips_model_systems():
    models = mod.OptionalModels(False)
    ranked = mod.rank_systems("vitamin D fracture", _papers(), shortlist_size=3, top_k=3,
                              models=models, embed_cache={})
    assert set(ranked) == {"formidable_bm25", "formidable_evidence_lexical", "formidable_product_bm25_strict"}
    assert len(ranked["formidable_product_bm25_strict"]) == 3
    assert all(v["status"] == "skipped" for v in models.status.values())


def test_random_expectation_is_seeded():
    qrels = {"a": 1}
    metric = {"r@1": lambda order: mod.recall_at_k(order, qrels, 1)}
    first = mod.random_rank_expectation(["a", "b", "c", "d"], qrels, metric)
    assert first == mod.random_rank_expectation(["a", "b", "c", "d"], qrels, metric)
    assert 0.0 <= first["r@1"] <= 1.0


class _FakeNLI:
    """Stands in for a sentence-transformers CrossEncoder."""

    def __init__(self, logits):
        self._logits = logits

        class _Config:
            id2label = {0: "CONTRADICTION", 1: "ENTAILMENT", 2: "NEUTRAL"}

        class _Inner:
            config = _Config()

        self.model = _Inner()

    def predict(self, pairs, show_progress_bar=False):
        return [self._logits for _ in pairs]


def test_nli_verifier_follows_formidable_verifier_contract():
    verify = mod.nli_verifier(_FakeNLI([0.0, 5.0, 0.0]))
    out = verify("claim", mod._Passage("d1:0", "passage"))
    assert out["relation"] == "supports" and out["evidence_ids"] == ["d1:0"]
    assert 0.9 < out["confidence"] <= 1.0 and out["rationale"]


def test_nli_verifier_rejects_unknown_labels():
    fake = _FakeNLI([1.0, 0.0])
    fake.model.config.id2label = {0: "yes", 1: "no"}
    with pytest.raises(RuntimeError):
        mod.nli_verifier(fake)


def test_scifact_direction_offline_abstains_and_nli_path_decides():
    corpus = {"10": {"doc_id": "10", "title": "Trial", "sentences": ["Vitamin D reduced fractures by 20%.",
                                                                    "The trial enrolled 2,000 adults."]}}
    claims = [{"id": 1, "claim": "Vitamin D reduces fractures.",
               "evidence": {"10": [{"sentences": [0], "label": "SUPPORT"}]}}]

    class Models(mod.OptionalModels):
        def nli(self):
            return _FakeNLI([0.0, 6.0, 0.0])

    block = mod.evaluate_scifact_direction(corpus, claims, Models(True))
    systems = block["systems"]
    assert systems["formidable_verify_claim_offline"]["coverage"] == 0.0
    assert systems["formidable_verify_claim_with_open_nli"]["accuracy_all"] == 1.0
    assert systems["open_nli_model_alone"]["accuracy_all"] == 1.0
    assert systems["baseline_majority_label"]["accuracy_all"] == 1.0


def test_direction_metrics_counts_abstention_as_not_correct():
    out = mod.direction_metrics(["SUPPORT", "CONTRADICT", "SUPPORT"], ["SUPPORT", "SUPPORT", "ABSTAIN"])
    assert out["coverage"] == pytest.approx(2 / 3, abs=1e-4)
    assert out["accuracy_all"] == pytest.approx(1 / 3, abs=1e-4)
    assert out["accuracy_when_decided"] == pytest.approx(0.5)
    assert out["wrong_direction_rate"] == pytest.approx(1 / 3, abs=1e-4)


def test_trec_covid_evaluation_on_tiny_pool():
    corpus = {p["paper_id"]: {"doc_id": p["paper_id"], "title": p["title"], "abstract": p["abstract"]} for p in _papers()}
    queries = {"1": "vitamin D fracture prevention"}
    qrels = {"1": {"p1": 2, "p3": 1, "p2": 0, "p4": 0, "missing": 1}}
    block = mod.evaluate_trec_covid(corpus, queries, qrels, mod.OptionalModels(False))
    assert block["judged_docs_missing_from_corpus"] == 1
    assert block["mean_pool_size"] == 4
    assert block["systems"]["formidable_bm25"]["ndcg@10"] > block["systems"]["baseline_random_order"]["ndcg@10"] - 1e-9


def test_main_rejects_unknown_dataset():
    with pytest.raises(SystemExit):
        mod.main(["--datasets", "nope"])


def test_main_records_download_failure_without_crashing(tmp_path, monkeypatch):
    def boom(source, cache_dir, timeout=300):
        raise OSError("network unreachable")
    monkeypatch.setattr(mod, "fetch", boom)
    assert mod.main(["--datasets", "yu2019", "--out", str(tmp_path), "--cache-dir", str(tmp_path / "c")]) == 0
    report = json.loads((tmp_path / "report.json").read_text())
    assert report["datasets"]["yu2019"]["error"].startswith("download failed")
    assert "yu2019: not run" in (tmp_path / "summary.md").read_text()


def test_main_returns_2_on_integrity_failure(tmp_path, monkeypatch):
    def tampered(source, cache_dir, timeout=300):
        raise mod.DataIntegrityError("checksum mismatch")
    monkeypatch.setattr(mod, "fetch", tampered)
    assert mod.main(["--datasets", "yu2019", "--out", str(tmp_path), "--cache-dir", str(tmp_path / "c")]) == 2


def test_yu2019_held_out_split_is_stratified_and_deterministic():
    rows = [{"row": i, "label": i % 4, "sentence": "x"} for i in range(400)]
    held = mod.yu2019_held_out_rows(rows)
    assert len(held) == 160
    assert held == mod.yu2019_held_out_rows(rows)
    for label in range(4):
        assert sum(1 for r in rows if r["label"] == label and r["row"] in held) == 40


def test_contextual_mapping_covers_every_classification():
    from sycophancy_search.scientific_context import CLASSIFICATIONS
    assert set(mod.CONTEXTUAL_TO_YU) == set(CLASSIFICATIONS)


def test_contextual_reading_is_scored_without_leaking_text():
    rows = [{"row": i, "sentence": s, "label": l} for i, (s, l) in enumerate([
        ("Smoking causes lung cancer.", 1), ("Exercise reduced mortality.", 1), ("Diet causes weight gain.", 1),
        ("Coffee intake was associated with lower risk.", 3), ("Obesity was correlated with diabetes.", 3),
        ("Vitamin D may prevent fractures.", 2), ("Statins might reduce stroke.", 2),
        ("The cohort included 400 adults.", 0), ("Follow-up lasted five years.", 0), ("We thank the staff.", 0)])]
    report, predictions = mod.evaluate_yu2019(rows)
    block = report["systems"]["formidable_contextual_reading"]
    assert block["causal_inference_accepted_on_non_causal"] == {"numerator": 0, "denominator": 5, "rate": 0.0}
    assert block["correlation_to_causation_rate"] == 0.0 and 0 < block["coverage"] < 1
    cohort = report["held_out_with_hypothetical_design"]["cohort"]
    assert all(v["accepted_as_causal_evidence"] == 0 for v in cohort.values())
    assert "sentence" not in predictions[0]
