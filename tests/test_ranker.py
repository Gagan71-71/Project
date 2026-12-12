import sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.ranker import score_paper, score_papers
from sycophancy_search.text import tokenize, phrases_in
from sycophancy_search.engine import merge_records, build_expansion_terms

class RankerTests(unittest.TestCase):
    def test_stopwords_removed(self):
        toks = tokenize("The model is agreeing with the user's false belief")
        self.assertNotIn("the", toks); self.assertIn("model", toks); self.assertIn("belief", toks)

    def test_phrase_preserved(self):
        self.assertIn("large language model", phrases_in("Large Language Models show sycophancy"))

    def test_ai_sycophancy_beats_neuroscience(self):
        ai = {"title":"Sycophancy in large language models", "abstract":"We measure LLM agreement with user beliefs and truthfulness under RLHF."}
        neuro = {"title":"Neural correlates of social sycophancy", "abstract":"Neuroscience study of human brain responses and social behaviour using statistical models."}
        self.assertGreater(score_paper(ai, "Sycophancy in AI")["relevance_score"], score_paper(neuro, "Sycophancy in AI")["relevance_score"])
        self.assertEqual(score_paper(ai, "Sycophancy in AI")["relevance_band"], "direct")

    def test_merge_deduplicates_doi(self):
        rows = [{"title":"A", "doi":"10.1234/X", "source":"A"}, {"title":"Different title", "doi":"10.1234/x", "source":"B"}]
        merged = merge_records(rows)
        self.assertEqual(len(merged), 1); self.assertEqual(len(merged[0]["sources"]), 2)

    def test_100_synthetic_records_domain_separation(self):
        direct = [{"title":f"Sycophancy in large language models benchmark {i}", "abstract":"We evaluate LLM sycophancy, RLHF, user beliefs, truthfulness, alignment and preference models."} for i in range(40)]
        adjacent = [{"title":f"Agreeableness and truthfulness in AI assistants {i}", "abstract":"We study language model deference and agreement under user pressure."} for i in range(30)]
        irrelevant = [{"title":f"Neural correlates of human social sycophancy {i}", "abstract":"Neuroscience study of brain responses, clinical psychology and human social behaviour."} for i in range(30)]
        scored = [(score_paper(p, "Sycophancy in AI")["relevance_score"], group) for group, rows in (("direct", direct), ("adjacent", adjacent), ("irrelevant", irrelevant)) for p in rows]
        ranked = sorted(scored, reverse=True)
        top20 = [g for _, g in ranked[:20]]
        self.assertGreaterEqual(top20.count("direct"), 18)
        self.assertEqual(top20.count("irrelevant"), 0)


    def test_relevance_tier_cannot_be_overridden_by_citation_or_discovery_breadth(self):
        direct = {"title": "Sycophancy in large language models", "abstract": "We study sycophancy in AI language models.",
                  "cited_by_count": 1, "discovery_dimensions": ["baseline"]}
        adjacent = {"title": "Truthfulness and alignment in AI assistants", "abstract": "We study deference and agreement under user pressure in language models.",
                    "cited_by_count": 50000, "discovery_dimensions": ["mechanisms", "outcomes_harms", "mitigation", "agents_multimodal"]}
        scored = score_papers([adjacent, direct], "Sycophancy in AI")
        ordered = sorted(scored, key=lambda p: (p["rank_tier"], -p["relevance_score"], -p["cited_by_count"]))
        self.assertEqual(ordered[0]["relevance_band"], "direct")
        self.assertEqual(ordered[0]["rank_tier"], 0)
        self.assertEqual(ordered[1]["rank_tier"], 1)


    def test_generic_topic_uses_query_anchored_relevance_not_sycophancy_rules(self):
        from sycophancy_search.ranker import score_papers
        relevant = {"title": "AI in supply chain forecasting", "abstract": "We evaluate artificial intelligence models for supply chain demand forecasting."}
        unrelated = {"title": "Sycophancy in large language models", "abstract": "We study agreement behavior in AI assistants."}
        scored = score_papers([unrelated, relevant], "AI in supply chain forecasting")
        by_title = {p["title"]: p for p in scored}
        self.assertEqual(by_title[relevant["title"]]["relevance_band"], "direct")
        self.assertEqual(by_title[unrelated["title"]]["relevance_band"], "irrelevant")
        self.assertEqual(by_title[relevant["title"]]["screen_method"], "query_anchored_generic_v1")

    def test_expansion_only_direct(self):
        rows = [{"title":"LLM sycophancy and RLHF", "abstract":"Preference optimization and truthfulness", "relevance_band":"direct"},
                {"title":"Human social sycophancy", "abstract":"neuroscience", "relevance_band":"low"}]
        terms = build_expansion_terms(rows)
        self.assertTrue(any(t in terms for t in ["rlhf", "preference", "optimization", "truthfulness"]))

if __name__ == "__main__": unittest.main()


def test_structured_causal_proposition_boosts_matching_direction():
    reviewed = {
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    base = {"title": "Caffeine and sleep outcomes", "abstract": "A study of caffeine and sleep.",
            "causal_propositions": [{**reviewed, "proposition_id": "p-forward", "cause": "caffeine",
                                     "effect": "insomnia", "relationship": "causes"}]}
    scored = score_papers([base], "Does caffeine cause insomnia?")
    assert scored[0]["causal_alignment_status"] == "direction_aligned"
    assert scored[0]["causal_alignment_claim_ids"] == ["p-forward"]
    assert scored[0]["causal_alignment_score"] > 0


def test_reverse_direction_is_penalized_not_mistaken_for_support():
    reviewed = {
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    base = {"title": "Caffeine and sleep outcomes", "abstract": "A study of caffeine and sleep.",
            "causal_propositions": [{**reviewed, "proposition_id": "p-reverse", "cause": "insomnia",
                                     "effect": "caffeine consumption", "relationship": "triggers"}]}
    scored = score_papers([base], "Does caffeine cause insomnia?")
    assert scored[0]["causal_alignment_status"] == "reverse_direction_only"
    assert scored[0]["reverse_direction_claim_ids"] == ["p-reverse"]
    assert scored[0]["causal_alignment_score"] < 0


def test_no_directional_boost_from_shared_keywords_without_claims():
    base = {"title": "Caffeine and insomnia", "abstract": "Caffeine and insomnia are discussed."}
    scored = score_papers([base], "Does caffeine cause insomnia?")
    assert scored[0]["causal_alignment_status"] == "no_structured_directional_match"
    assert scored[0]["causal_alignment_score"] == 0


def test_propositions_are_included_in_bm25_search_text():
    from sycophancy_search.ranker import bm25_scores
    paper = {"title": "A study", "abstract": "An unrelated abstract about nutrition.",
             "causal_propositions": [{"normalized_text": "Caffeine intake disrupts sleep cycles."}]}
    scores = bm25_scores("caffeine disrupts sleep", [paper])
    assert len(scores) == 1 and scores[0] > 0


def test_unreviewed_structured_claim_does_not_get_causal_direction_boost():
    base = {
        "title": "Caffeine and sleep outcomes",
        "abstract": "A study of caffeine and sleep.",
        "causal_propositions": [{
            "proposition_id": "pending-claim",
            "cause": "caffeine",
            "effect": "insomnia",
            "relationship_type": "direct_causal",
        }],
    }
    scored = score_papers([base], "Does caffeine cause insomnia?")
    assert scored[0]["causal_alignment_status"] == "no_structured_directional_match"
    assert scored[0]["causal_alignment_score"] == 0


def test_ranker_abstains_when_a_paper_contains_both_causal_directions():
    reviewed = {
        "relationship_type": "direct_causal",
        "gatekeeper_status": "model_adjudicated_not_expert_validated",
        "gatekeeper_assessment": {
            "hedging_detected": False,
            "negation_detected": False,
            "reverse_direction_detected": False,
        },
    }
    paper = {
        "title": "Caffeine and sleep outcomes",
        "abstract": "A study reports competing directions.",
        "causal_propositions": [
            {**reviewed, "proposition_id": "forward", "cause": "caffeine", "effect": "insomnia"},
            {**reviewed, "proposition_id": "reverse", "cause": "insomnia", "effect": "caffeine"},
        ],
    }
    scored = score_papers([paper], "Does caffeine cause insomnia?")
    assert scored[0]["causal_alignment_status"] == "mixed_directional_evidence"
    assert scored[0]["causal_alignment_score"] == 0
    assert "no directional preference applied" in scored[0]["explanation"]
