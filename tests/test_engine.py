import sys, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from sycophancy_search.engine import run_search

class EngineTests(unittest.TestCase):
    @patch("sycophancy_search.engine.search_all")
    def test_iterative_expansion_and_deduplication(self, search_all):
        first = [{"title":"Sycophancy in large language models", "doi":"10.1/a", "abstract":"We study LLM sycophancy, RLHF, preference optimization, truthfulness and user beliefs.", "source":"OpenAlex"}]
        second = [{"title":"Sycophancy benchmark for language models", "doi":"10.1/b", "abstract":"We evaluate LLM sycophancy under user pressure and preference optimization.", "source":"OpenAlex"}]
        search_all.side_effect = [(first, []), (second, [])]
        result = run_search(iterations=2, providers=["OpenAlex"], verify_records=False, use_research_dimensions=False)
        self.assertEqual(len(result["papers"]), 2)
        self.assertEqual(result["iterations_completed"], 2)
        self.assertEqual(search_all.call_count, 2)
        self.assertIn("optimization", " ".join(result["expansion_history"][0]))

    @patch("sycophancy_search.engine.search_all")
    def test_exact_query_only_does_not_execute_expansions(self, search_all):
        rows = [{"title":"Sycophancy in AI systems", "doi":"10.1/exact", "abstract":"A study of sycophancy in AI models.", "source":"OpenAlex"}]
        search_all.return_value = (rows, [], [{"provider":"OpenAlex","status":"success","records_returned":1,"http_statuses":[200],"cache_hits":0,"elapsed_ms":10}])
        result = run_search(query="Sycophancy in AI", iterations=5, providers=["OpenAlex"],
                            verify_records=False, use_embeddings=False, use_reranker=False,
                            use_llm_verifier=False, exact_query_only=True)
        self.assertEqual(search_all.call_count, 1)
        self.assertEqual(result["query_controls"]["executed_queries"], ["Sycophancy in AI"])
        self.assertEqual(result["expansion_history"], [[]])
        self.assertEqual(result["provider_summary"][0]["records_returned"], 1)
        self.assertEqual(result["engine_version"], "2.6.4-dev")

if __name__ == "__main__": unittest.main()


def test_candidate_search_text_includes_validated_causal_propositions():
    from sycophancy_search.engine import _candidate_search_text
    text = _candidate_search_text({
        "title": "Paper title",
        "abstract": "Abstract about sleep.",
        "causal_propositions": [{"normalized_text": "Caffeine intake disrupts sleep cycles."}],
    })
    assert "Caffeine intake disrupts sleep cycles." in text


def test_query_time_causal_extraction_is_embedded_in_search_ranking():
    class FakeCausalClient:
        model = "deterministic-test-model"

        def complete_json(self, system, payload):
            if payload.get("task") == "evaluate_claim_without_overstating_causality":
                return {
                    "relationship_type": "direct_causal",
                    "evidence_tier": "tier_2_strong_empirical",
                    "hedging_detected": False,
                    "negation_detected": False,
                    "reverse_direction_detected": False,
                    "statistical_anchors": [],
                    "caveats": ["Gatekeeper reviewed abstract only."],
                    "reasoning": "The supplied quote and context support the proposed direction for this deterministic test.",
                }
            page = payload["pages"][0]
            return {
                "global_anchor": {},
                "causal_propositions": [{
                    "cause": "caffeine",
                    "relationship": "causes",
                    "effect": "insomnia",
                    "proposition": "Caffeine causes insomnia.",
                    "relationship_type": "direct_causal",
                    "evidence_tier": "tier_2_strong_empirical",
                    "evidence_id": page["evidence_id"],
                    "exact_quote": page["text"],
                    "caveats": ["Abstract-only extraction; methods and limitations not assessed."],
                }],
            }

    abstract = "In adults, caffeine exposure causes insomnia and disrupts normal sleep onset."
    rows = [{
        "title": "Caffeine exposure and insomnia",
        "doi": "10.1234/caffeine-insomnia",
        "abstract": abstract,
        "source": "OpenAlex",
    }]
    with patch("sycophancy_search.engine.search_all", return_value=(rows, [])):
        result = run_search(
            query="Does caffeine cause insomnia?",
            iterations=1,
            providers=["OpenAlex"],
            use_citations=False,
            use_embeddings=False,
            use_reranker=False,
            use_llm_verifier=False,
            verify_records=False,
            exact_query_only=True,
            use_research_dimensions=False,
            causal_extraction_client=FakeCausalClient(),
            causal_extraction_limit=1,
        )

    paper = result["papers"][0]
    assert paper["causal_extraction_context"] == "ABSTRACT_ONLY"
    assert paper["causal_scientific_validation_status"] == "NOT_INDEPENDENTLY_VALIDATED"
    assert paper["causal_propositions"][0]["exact_quote"] == abstract
    assert paper["causal_alignment_status"] == "direction_aligned"
    assert paper["causal_alignment_score"] > 0
    assert paper["causal_graph"]["edges"]
    assert result["causal_graph"]["edges"]
    assert result["causal_graph"]["edges"][0]["paper_id"] == paper["causal_graph"]["paper_id"]
    assert result["causal_graph"]["edges"][0]["paper_id"].startswith("doi:")
    assert result["capability_status"]["causal_extraction_processed"] == 1


def test_query_time_causal_extraction_penalizes_reverse_direction_only():
    class FakeCausalClient:
        def complete_json(self, system, payload):
            if payload.get("task") == "evaluate_claim_without_overstating_causality":
                return {
                    "relationship_type": "direct_causal",
                    "evidence_tier": "tier_2_strong_empirical",
                    "hedging_detected": False,
                    "negation_detected": False,
                    "reverse_direction_detected": False,
                    "statistical_anchors": [],
                    "caveats": ["Gatekeeper reviewed abstract only."],
                    "reasoning": "The supplied quote and context support the proposed direction for this deterministic test.",
                }
            page = payload["pages"][0]
            return {
                "global_anchor": {},
                "causal_propositions": [{
                    "cause": "insomnia",
                    "relationship": "causes",
                    "effect": "caffeine use",
                    "proposition": "Insomnia causes caffeine use.",
                    "relationship_type": "direct_causal",
                    "evidence_tier": "tier_2_strong_empirical",
                    "evidence_id": page["evidence_id"],
                    "exact_quote": page["text"],
                    "caveats": [],
                }],
            }

    rows = [{
        "title": "Sleep disruption and caffeine use",
        "doi": "10.1234/reverse-causal",
        "abstract": "Insomnia causes increased caffeine use among adults.",
        "source": "OpenAlex",
    }]
    with patch("sycophancy_search.engine.search_all", return_value=(rows, [])):
        result = run_search(
            query="Does caffeine cause insomnia?",
            iterations=1,
            providers=["OpenAlex"],
            use_citations=False,
            use_embeddings=False,
            use_reranker=False,
            use_llm_verifier=False,
            verify_records=False,
            exact_query_only=True,
            use_research_dimensions=False,
            causal_extraction_client=FakeCausalClient(),
            causal_extraction_limit=1,
        )

    paper = result["papers"][0]
    assert paper["causal_alignment_status"] == "reverse_direction_only"
    assert paper["causal_alignment_score"] < 0
    assert paper["reverse_direction_claim_ids"]
