"""Regression tests for full-document map-reduce processing and truncation removal.

These tests verify:
1. No truncation anywhere in the pipeline — text passes through at full length
2. Map phase processes every chunk independently
3. Reduce phase merges and deduplicates correctly
4. LightGBM reranker scores propositions without filtering any out
5. Existing causal framework contracts are preserved
"""
from pathlib import Path
import hashlib
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search.full_document_processor import (
    map_chunks_to_propositions,
    reduce_propositions,
    score_propositions_lightgbm,
    process_full_document,
    _normalize_for_dedup,
    _proposition_signature,
    _extract_reranker_features,
    RERANKER_FEATURE_NAMES,
)
from sycophancy_search.causal_ingestion import extract_causal_propositions


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class FakeClient:
    """Mock LLM client that records calls and returns canned responses."""

    def __init__(self, response_fn=None, response=None):
        self.calls = []
        self._response_fn = response_fn
        self._response = response

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        if self._response_fn:
            return self._response_fn(system, payload)
        return self._response or {}


def _make_long_text(n_chars):
    """Generate text longer than old truncation limits."""
    base = "Caffeine intake directly disrupted sleep cycles in adults aged 18-45. "
    reps = (n_chars // len(base)) + 1
    return (base * reps)[:n_chars]


def _standard_extraction(text_snippet="Caffeine intake directly disrupted sleep cycles."):
    """Return a standard causal extraction result for testing."""
    return {
        "global_anchor": {
            "study_design": {
                "value": "RCT",
                "evidence": [{"evidence_id": "chunk-1", "quote": text_snippet[:40]}],
            },
        },
        "causal_propositions": [{
            "cause": "Caffeine intake",
            "relationship": "disrupts",
            "effect": "sleep cycles",
            "proposition": "Caffeine intake disrupts sleep cycles.",
            "relationship_type": "direct_causal",
            "evidence_tier": "tier_2_strong_empirical",
            "evidence_id": "chunk-1",
            "exact_quote": text_snippet,
            "caveats": ["Adults aged 18-45 only"],
        }],
    }


# ---------------------------------------------------------------------------
# 1. No truncation — text passes through at full length
# ---------------------------------------------------------------------------

class TestNoTruncation:
    """Verify that no truncation limits remain in the pipeline."""

    def test_causal_ingestion_sends_full_text_to_llm(self):
        """The old [:12000] truncation on page text must be gone."""
        long_text = _make_long_text(20000)  # Well over old 12K limit
        response = {
            "global_anchor": {},
            "causal_propositions": [],
        }
        client = FakeClient(response=response)
        page = {"evidence_id": "p1", "page": 1, "section": "Results", "text": long_text}
        extract_causal_propositions(client, [page], "test-paper")
        # The text sent to the LLM must be the FULL text, not truncated
        sent_text = client.calls[0][1]["pages"][0]["text"]
        assert len(sent_text) == 20000, f"Text was truncated to {len(sent_text)} chars"
        assert sent_text == long_text

    def test_map_chunks_sends_full_chunk_text(self):
        """map_chunks_to_propositions must not truncate chunk text."""
        long_text = _make_long_text(15000)
        client = FakeClient(response=_standard_extraction())
        chunks = [{"evidence_id": "c1", "page": 1, "text": long_text}]
        results = map_chunks_to_propositions(client, "sys", chunks, "paper-1")
        sent_text = client.calls[0][1]["pages"][0]["text"]
        assert len(sent_text) == 15000
        assert sent_text == long_text


# ---------------------------------------------------------------------------
# 2. Map phase processes every chunk
# ---------------------------------------------------------------------------

class TestMapPhase:
    """Verify that map phase processes ALL chunks, not just top-k."""

    def test_all_chunks_are_processed(self):
        """Every non-empty chunk must be sent to the LLM."""
        chunks = [
            {"evidence_id": f"c{i}", "page": i, "text": f"Content of chunk {i}. " * 20}
            for i in range(1, 11)
        ]
        client = FakeClient(response=_standard_extraction())
        results = map_chunks_to_propositions(client, "sys", chunks, "paper-1")
        assert len(client.calls) == 10, f"Expected 10 LLM calls, got {len(client.calls)}"
        assert len(results) == 10

    def test_empty_chunks_are_skipped(self):
        """Empty or whitespace-only chunks should not trigger LLM calls."""
        chunks = [
            {"evidence_id": "c1", "page": 1, "text": "Real content here."},
            {"evidence_id": "c2", "page": 2, "text": "   "},
            {"evidence_id": "c3", "page": 3, "text": ""},
            {"evidence_id": "c4", "page": 4, "text": "More content."},
        ]
        client = FakeClient(response=_standard_extraction())
        results = map_chunks_to_propositions(client, "sys", chunks, "paper-1")
        assert len(client.calls) == 2  # Only c1 and c4

    def test_chunk_failure_does_not_block_others(self):
        """A single chunk extraction failure must not stop the rest."""
        call_count = [0]

        def failing_on_second(system, payload):
            call_count[0] += 1
            if call_count[0] == 2:
                raise RuntimeError("LLM timeout")
            return _standard_extraction()

        chunks = [
            {"evidence_id": f"c{i}", "page": i, "text": f"Content {i}. " * 10}
            for i in range(1, 4)
        ]
        client = FakeClient(response_fn=failing_on_second)
        results = map_chunks_to_propositions(client, "sys", chunks, "paper-1")
        assert len(results) == 3  # All 3 recorded
        assert results[1].get("extraction_error") is True  # Second one failed
        assert results[0].get("raw_extraction") is not None  # Others succeeded
        assert results[2].get("raw_extraction") is not None


# ---------------------------------------------------------------------------
# 3. Reduce phase merges and deduplicates
# ---------------------------------------------------------------------------

class TestReducePhase:
    """Verify proposition merging and deduplication."""

    def test_duplicate_propositions_are_merged(self):
        """Same cause/relationship_type/effect from two chunks → one proposition."""
        chunk_results = [
            {
                "chunk_evidence_id": "c1",
                "chunk_page": 1,
                "chunk_section": "Results",
                "chunk_text": "Short quote.",
                "source_sha256": "abc",
                "raw_extraction": {
                    "global_anchor": {},
                    "causal_propositions": [{
                        "cause": "Caffeine", "relationship_type": "direct_causal",
                        "effect": "sleep disruption",
                        "exact_quote": "caffeine disrupts",
                    }],
                },
            },
            {
                "chunk_evidence_id": "c2",
                "chunk_page": 2,
                "chunk_section": "Discussion",
                "chunk_text": "Longer quote here.",
                "source_sha256": "def",
                "raw_extraction": {
                    "global_anchor": {},
                    "causal_propositions": [{
                        "cause": "Caffeine", "relationship_type": "direct_causal",
                        "effect": "sleep disruption",
                        "exact_quote": "caffeine intake directly disrupts sleep cycles",
                    }],
                },
            },
        ]
        merged = reduce_propositions(chunk_results, "paper-1")
        assert merged["total_unique_propositions"] == 1
        # The version with the longer quote should be kept
        kept = merged["propositions"][0]
        assert "directly disrupts" in kept["exact_quote"]

    def test_different_propositions_are_all_retained(self):
        """Distinct causal relationships must all survive the reduce step."""
        chunk_results = [
            {
                "chunk_evidence_id": "c1", "chunk_page": 1,
                "chunk_section": "Results", "chunk_text": "t1",
                "source_sha256": "a",
                "raw_extraction": {
                    "global_anchor": {},
                    "causal_propositions": [
                        {"cause": "A", "relationship_type": "direct_causal",
                         "effect": "B", "exact_quote": "A causes B"},
                        {"cause": "C", "relationship_type": "empirical_effect",
                         "effect": "D", "exact_quote": "C relates to D"},
                    ],
                },
            },
        ]
        merged = reduce_propositions(chunk_results, "paper-1")
        assert merged["total_unique_propositions"] == 2

    def test_failed_chunks_are_counted(self):
        """Chunks with extraction errors are counted but don't block merging."""
        chunk_results = [
            {
                "chunk_evidence_id": "c1", "chunk_page": 1,
                "chunk_section": "Results", "chunk_text": "t1",
                "source_sha256": "a",
                "raw_extraction": {
                    "global_anchor": {},
                    "causal_propositions": [
                        {"cause": "A", "effect": "B",
                         "relationship_type": "direct_causal",
                         "exact_quote": "A causes B"},
                    ],
                },
            },
            {
                "chunk_evidence_id": "c2", "chunk_page": 2,
                "chunk_section": "Methods", "chunk_text": "t2",
                "source_sha256": "b",
                "raw_extraction": None,
                "extraction_error": True,
            },
        ]
        merged = reduce_propositions(chunk_results, "paper-1")
        assert merged["chunks_processed"] == 1
        assert merged["chunks_failed"] == 1
        assert merged["total_unique_propositions"] == 1

    def test_global_anchor_merges_across_chunks(self):
        """Global anchor fields from different chunks should merge."""
        chunk_results = [
            {
                "chunk_evidence_id": "c1", "chunk_page": 1,
                "chunk_section": "Methods", "chunk_text": "t",
                "source_sha256": "a",
                "raw_extraction": {
                    "global_anchor": {
                        "study_design": {"value": "RCT"},
                        "sample_size": {"value": 500},
                    },
                    "causal_propositions": [],
                },
            },
            {
                "chunk_evidence_id": "c2", "chunk_page": 2,
                "chunk_section": "Results", "chunk_text": "t",
                "source_sha256": "b",
                "raw_extraction": {
                    "global_anchor": {
                        "population": {"value": "Adults 18-65"},
                        "study_design": {"value": "Cohort"},  # Should NOT overwrite c1
                    },
                    "causal_propositions": [],
                },
            },
        ]
        merged = reduce_propositions(chunk_results, "paper-1")
        # First chunk's study_design wins
        assert merged["global_anchor"]["study_design"]["value"] == "RCT"
        # Second chunk's population is added
        assert merged["global_anchor"]["population"]["value"] == "Adults 18-65"


# ---------------------------------------------------------------------------
# 4. LightGBM reranker scores but never filters
# ---------------------------------------------------------------------------

class TestReranker:
    """Verify reranker attaches scores without removing any propositions."""

    def test_all_propositions_survive_reranking(self):
        """Reranker must NEVER remove propositions — only score them."""
        props = [
            {"cause": "A", "effect": "B", "exact_quote": "A causes B",
             "evidence_tier": "tier_1_direct_mechanism",
             "relationship_type": "direct_causal", "caveats": []},
            {"cause": "C", "effect": "D", "exact_quote": "maybe C → D",
             "evidence_tier": "unassessed",
             "relationship_type": "hypothesis_speculation", "caveats": ["weak"]},
        ]
        scored = score_propositions_lightgbm(props)
        assert len(scored) == 2
        assert all("quality_score" in p for p in scored)

    def test_quality_scores_are_normalized_0_to_100(self):
        """Scores must be in the [0, 100] range."""
        props = [
            {"cause": "X", "effect": "Y", "exact_quote": "X causes Y " * 5,
             "evidence_tier": "tier_1_direct_mechanism",
             "relationship_type": "direct_causal",
             "caveats": ["one", "two"]},
            {"cause": "Z", "effect": "W", "exact_quote": "maybe",
             "evidence_tier": "unassessed",
             "relationship_type": "hypothesis_speculation",
             "caveats": []},
        ]
        scored = score_propositions_lightgbm(props)
        for p in scored:
            assert 0 <= p["quality_score"] <= 100

    def test_statistical_anchor_feature_detection(self):
        """Quotes with p-values, ORs, CIs should get has_statistical_anchor=1."""
        prop_with_stats = {
            "cause": "Drug", "effect": "Recovery",
            "exact_quote": "OR = 2.5 (95% CI 1.3-4.8, p < 0.01)",
            "evidence_tier": "tier_2_strong_empirical",
            "relationship_type": "empirical_effect", "caveats": [],
        }
        features = _extract_reranker_features(prop_with_stats)
        assert features[6] == 1.0  # has_statistical_anchor

        prop_without = {
            "cause": "Drug", "effect": "Recovery",
            "exact_quote": "Drug helped recovery",
            "evidence_tier": "tier_2_strong_empirical",
            "relationship_type": "empirical_effect", "caveats": [],
        }
        features2 = _extract_reranker_features(prop_without)
        assert features2[6] == 0.0

    def test_empty_propositions_returns_empty(self):
        """Empty input should produce empty output, no errors."""
        assert score_propositions_lightgbm([]) == []


# ---------------------------------------------------------------------------
# 5. Full pipeline integration
# ---------------------------------------------------------------------------

class TestFullPipeline:
    """End-to-end test of process_full_document."""

    def test_full_pipeline_processes_all_pages(self):
        """All pages should be chunked, mapped, reduced, and scored."""
        pages = [
            {"page": 1, "text": "Caffeine intake directly disrupted sleep cycles. " * 30},
            {"page": 2, "text": "Exercise improved recovery rates in controlled trials. " * 30},
            {"page": 3, "text": "Combined caffeine and exercise had interaction effects. " * 30},
        ]

        def response_fn(system, payload):
            text = payload.get("pages", [{}])[0].get("text", "")
            if "caffeine" in text.lower():
                return {
                    "global_anchor": {"study_design": {"value": "RCT"}},
                    "causal_propositions": [{
                        "cause": "Caffeine", "effect": "sleep disruption",
                        "relationship_type": "direct_causal",
                        "exact_quote": "Caffeine intake directly disrupted sleep cycles.",
                        "caveats": [],
                    }],
                }
            elif "exercise" in text.lower():
                return {
                    "global_anchor": {"population": {"value": "athletes"}},
                    "causal_propositions": [{
                        "cause": "Exercise", "effect": "recovery",
                        "relationship_type": "empirical_effect",
                        "exact_quote": "Exercise improved recovery rates.",
                        "caveats": [],
                    }],
                }
            return {"global_anchor": {}, "causal_propositions": []}

        client = FakeClient(response_fn=response_fn)
        result = process_full_document(
            client, "system", pages, "paper-1",
            max_words=50, overlap_words=10,
        )
        assert result["status"] == "full_document_map_reduce_extraction"
        assert result["chunks_total"] > 0
        assert result["chunks_processed"] > 0
        assert result["total_unique_propositions"] >= 2
        assert all("quality_score" in p for p in result["propositions"])
        assert result["reranker"] == "heuristic_fallback"

    def test_output_schema_compatible_with_causal_framework(self):
        """Output must have the keys the downstream causal framework expects."""
        pages = [{"page": 1, "text": "Drug A causes remission in 60% of cases. " * 20}]
        client = FakeClient(response={
            "global_anchor": {"study_design": {"value": "RCT"}},
            "causal_propositions": [{
                "cause": "Drug A", "effect": "remission",
                "relationship_type": "direct_causal",
                "evidence_tier": "tier_2_strong_empirical",
                "exact_quote": "Drug A causes remission in 60% of cases.",
                "caveats": [],
            }],
        })
        result = process_full_document(client, "sys", pages, "paper-1",
                                       max_words=50, overlap_words=10)
        # Must have these top-level keys for downstream compatibility
        assert "paper_id" in result
        assert "global_anchor" in result
        assert "propositions" in result
        # Each proposition must have the fields the causal framework uses
        for p in result["propositions"]:
            assert "cause" in p or "effect" in p  # At least one endpoint


# ---------------------------------------------------------------------------
# 6. Dedup helpers
# ---------------------------------------------------------------------------

class TestDedupHelpers:
    """Unit tests for internal dedup logic."""

    def test_normalize_for_dedup(self):
        assert _normalize_for_dedup("Caffeine Intake!") == "caffeine intake"
        assert _normalize_for_dedup("  A -> B  ") == "a  b"

    def test_same_signature_regardless_of_case(self):
        p1 = {"cause": "Drug A", "relationship_type": "direct_causal", "effect": "Recovery"}
        p2 = {"cause": "drug a", "relationship_type": "direct_causal", "effect": "recovery"}
        assert _proposition_signature(p1) == _proposition_signature(p2)

    def test_different_relationship_types_give_different_signatures(self):
        p1 = {"cause": "A", "relationship_type": "direct_causal", "effect": "B"}
        p2 = {"cause": "A", "relationship_type": "association_correlation", "effect": "B"}
        assert _proposition_signature(p1) != _proposition_signature(p2)


# ---------------------------------------------------------------------------
# 7. Regression: existing extract_causal_propositions still works
# ---------------------------------------------------------------------------

class TestExistingPipelineNotBroken:
    """Confirm that the original extract_causal_propositions still functions
    correctly after truncation removal — the contract is unchanged."""

    def test_original_extraction_still_validates_quotes(self):
        """Quote validation must still work (the core contract)."""
        response = {
            "global_anchor": {
                "study_design": {"value": "RCT", "evidence": [
                    {"evidence_id": "p1", "quote": "We conducted an RCT."}]},
            },
            "causal_propositions": [{
                "cause": "X", "relationship": "causes", "effect": "Y",
                "proposition": "X causes Y.",
                "relationship_type": "direct_causal",
                "evidence_tier": "tier_2_strong_empirical",
                "evidence_id": "p1",
                "exact_quote": "We conducted an RCT.",
                "caveats": [],
            }],
        }
        client = FakeClient(response=response)
        page = {"evidence_id": "p1", "page": 1, "section": "Methods",
                "text": "We conducted an RCT. The study enrolled 500 participants."}
        result = extract_causal_propositions(client, [page], "paper-test")
        assert len(result["causal_propositions"]) == 1

    def test_original_extraction_with_long_text_no_truncation(self):
        """Long text must pass through untruncated to the LLM."""
        long_text = _make_long_text(20000)
        response = {"global_anchor": {}, "causal_propositions": []}
        client = FakeClient(response=response)
        page = {"evidence_id": "p1", "page": 1, "section": "Full",
                "text": long_text}
        extract_causal_propositions(client, [page], "paper-long")
        sent = client.calls[0][1]["pages"][0]["text"]
        assert len(sent) == 20000, f"Original pipeline truncated to {len(sent)}"
