"""Offline unit tests for the retrieval baselines (no downloads, no models)."""
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load():
    name = "retrieval_baselines"
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, ROOT / "benchmark" / "retrieval_baselines.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


RB = _load()
DOCS = [("d1", "statins and incident diabetes in older adults"),
        ("d2", "coffee intake and blood pressure"),
        ("d3", "statin therapy raised diabetes risk in a large cohort of adults"),
        ("d4", "sleep and screen time in teenagers")]


def test_tokenize_drops_stopwords_and_punctuation():
    assert RB.tokenize("Do statins cause the Diabetes?") == ["statins", "cause", "diabetes"]


def test_bm25_ranks_matching_documents_first_and_keeps_every_document():
    ranking = RB.BM25(DOCS).rank_query("statins diabetes")
    assert ranking[0] == "d1" and set(ranking) == {d for d, _ in DOCS}


def test_bm25_ties_break_by_id_deterministically():
    assert RB.BM25(DOCS).rank_query("zzz") == ["d1", "d2", "d3", "d4"]


def test_rm3_expands_from_feedback_and_returns_every_document():
    bm25 = RB.BM25(DOCS)
    ranking = bm25.rm3("statins", fb_docs=1)
    assert set(ranking) == {d for d, _ in DOCS}
    # d3 shares only expansion terms (diabetes, adults) with the top feedback document d1
    assert ranking.index("d3") < ranking.index("d2")


def test_rrf_rewards_documents_both_rankings_like():
    assert RB.rrf(["a", "b", "c"], ["b", "a", "c"])[:2] in (["a", "b"], ["b", "a"])
    assert RB.rrf(["a", "b"], ["b", "c"])[0] == "b"


def test_summarise_gives_paired_intervals_against_the_product_and_bm25():
    per_query = {str(i): {"bm25": {"ndcg@10": 0.5}, RB.PRODUCT_BEST: {"ndcg@10": 0.6},
                          "dense_bge_small": {"ndcg@10": 0.7}} for i in range(5)}
    out = RB.summarise(per_query, ["ndcg@10"])
    ci = out["dense_bge_small"][f"ndcg@10_vs_{RB.PRODUCT_BEST}"]
    assert ci["mean_difference"] == 0.1 and ci["ci_low"] <= 0.1 <= ci["ci_high"]
    assert "ndcg@10_vs_bm25" in out[RB.PRODUCT_BEST]
    assert f"ndcg@10_vs_{RB.PRODUCT_BEST}" not in out[RB.PRODUCT_BEST]


def test_competitors_carry_no_scores():
    for row in RB.COMPETITORS:
        assert row["status"] == "not comparable"
        assert not any(isinstance(v, float) for v in row.values())


def test_markdown_reports_errors_without_numbers():
    report = {"datasets": {"scifact": {"error": "download failed: x"}}, "competitors": RB.COMPETITORS}
    text = RB.markdown(report)
    assert "Not scored: download failed" in text and "not comparable" in text


class _FakeEncoder:
    """Bag-of-letters vectors: deterministic, offline."""

    def encode(self, texts, **_):
        import numpy as np
        out = []
        for t in texts:
            v = np.zeros(26)
            for ch in t.lower():
                if "a" <= ch <= "z":
                    v[ord(ch) - 97] += 1
            n = np.linalg.norm(v) or 1.0
            out.append(v / n)
        return np.stack(out)


def test_dense_index_and_baseline_rankings_with_a_fake_encoder():
    papers = [{"paper_id": d, "title": t, "abstract": ""} for d, t in DOCS]
    dense = {"bge_small": RB.DenseIndex("bge_small", _FakeEncoder())}
    out = RB.baseline_rankings("statins diabetes", papers, RB.BM25(DOCS), dense, cross=None)
    assert set(out) == {"bm25", "bm25_rm3", "dense_bge_small", "hybrid_bm25_bge_rrf"}
    assert all(set(r) == {d for d, _ in DOCS} for r in out.values())
    assert len(dense["bge_small"].vectors) == 4
