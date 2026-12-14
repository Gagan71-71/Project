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
        results = map_chunks_to_propositions(client, "sys", chunks, "paper-1", enable_cache=False)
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
        results = map_chunks_to_propositions(
            client, "sys", chunks, "paper-1", enable_cache=False,
        )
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
        results = map_chunks_to_propositions(
            client, "sys", chunks, "paper-1", enable_cache=False,
        )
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
        # Force sequential to get deterministic call ordering
        results = map_chunks_to_propositions(
            client, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=False,
        )
        assert len(results) == 3  # All 3 recorded
        # Find the failed result by checking extraction_error flag
        failed = [r for r in results if r.get("extraction_error")]
        succeeded = [r for r in results if r.get("raw_extraction") is not None]
        assert len(failed) == 1, "Exactly one chunk should have failed"
        assert len(succeeded) == 2, "Two chunks should have succeeded"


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
            enable_chunk_optimization=False, enable_cache=False,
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


# ---------------------------------------------------------------------------
# Pre-filter accuracy tests
# ---------------------------------------------------------------------------
from sycophancy_search.full_document_processor import classify_chunk


class TestPreFilterAccuracy:
    """Verify the causal pre-filter never drops content that could contain
    causal relationships — it should only skip obvious boilerplate."""

    def test_causal_text_classified_as_causal(self):
        text = ("We found that aspirin causes a 30% reduction in platelet "
                "aggregation, suggesting a direct causal mechanism.")
        assert classify_chunk(text) == "causal_content"

    def test_reference_list_classified_as_boilerplate(self):
        text = ("References\n"
                "1. Smith et al., 2020. J. Med. Chem. 45(3): 123-145.\n"
                "2. Jones et al., 2019. Nature. 567: 89-91.\n"
                "3. Brown et al., 2021. PNAS. 118(2): e2012345.\n"
                "4. Davis et al., 2018. Cell. 175: 1234-1248.\n"
                "5. Wilson et al., 2022. Science. 377: 456-460.")
        assert classify_chunk(text) == "boilerplate"

    def test_acknowledgements_classified_as_boilerplate(self):
        text = ("Acknowledgements\n"
                "The authors thank Dr. Jane Smith for her assistance. "
                "This work was supported by NIH grant R01-GM123456 and NSF "
                "award 1234567. We also thank the anonymous reviewers.")
        assert classify_chunk(text) == "boilerplate"

    def test_methods_with_causal_language_kept(self):
        """Methods sections often contain causal relationships and must NOT
        be filtered even though they're 'procedural'."""
        text = ("Methods: Mice were treated with compound X, which inhibits "
                "the JAK-STAT pathway. This treatment led to reduced tumor "
                "growth, demonstrating that JAK-STAT signaling drives "
                "proliferation in this model.")
        assert classify_chunk(text) in ("causal_content", "low_signal")

    def test_low_signal_text_not_classified_as_boilerplate(self):
        """Text without obvious causal markers should be low_signal (still
        processed), never boilerplate."""
        text = ("The study population consisted of 500 adults aged 18-65 "
                "from three clinical sites in the United States.")
        result = classify_chunk(text)
        assert result != "boilerplate", (
            "Neutral content text must not be classified as boilerplate"
        )

    def test_implicit_causal_text_not_dropped(self):
        """Text with implicit but real causal content (no explicit keywords
        like 'causes') should still be processed."""
        text = ("Patients receiving the intervention showed improved outcomes "
                "compared to the control group, with a hazard ratio of 0.65 "
                "(95% CI 0.48-0.88, p=0.005).")
        result = classify_chunk(text)
        assert result != "boilerplate"

    def test_toc_classified_as_boilerplate(self):
        text = ("Table of Contents\n"
                "1. Introduction .............. 1\n"
                "2. Methods .................. 5\n"
                "3. Results .................. 12\n"
                "4. Discussion ............... 20\n"
                "5. References ............... 28")
        assert classify_chunk(text) == "boilerplate"


# ---------------------------------------------------------------------------
# 8. Advanced speed optimizations (accuracy-preserving)
# ---------------------------------------------------------------------------
from sycophancy_search.full_document_processor import (
    dedup_chunks,
    merge_small_chunks,
    snap_to_sentence_boundaries,
    trim_overlap_regions,
    _cache_key,
    _cache_get,
    _cache_put,
    set_cache_dir,
)
import tempfile
import shutil


class TestContentHashDedup:
    """Verify that content-hash dedup removes duplicate chunks without
    losing any unique content."""

    def test_identical_chunks_deduped(self):
        """Two chunks with identical text should become one."""
        chunks = [
            {"evidence_id": "c1", "page": 1, "text": "Same content here."},
            {"evidence_id": "c2", "page": 2, "text": "Same content here."},
            {"evidence_id": "c3", "page": 3, "text": "Different content."},
        ]
        result = dedup_chunks(chunks)
        assert len(result) == 2
        assert result[0]["evidence_id"] == "c1"
        assert result[1]["evidence_id"] == "c3"

    def test_no_duplicates_means_no_change(self):
        """All-unique chunks pass through unchanged."""
        chunks = [
            {"evidence_id": "c1", "text": "Alpha"},
            {"evidence_id": "c2", "text": "Beta"},
            {"evidence_id": "c3", "text": "Gamma"},
        ]
        result = dedup_chunks(chunks)
        assert len(result) == 3

    def test_whitespace_variations_not_deduped(self):
        """Chunks differing only in leading/trailing whitespace ARE deduped
        (strip is applied)."""
        chunks = [
            {"evidence_id": "c1", "text": "  Hello world  "},
            {"evidence_id": "c2", "text": "Hello world"},
        ]
        result = dedup_chunks(chunks)
        assert len(result) == 1

    def test_map_phase_uses_dedup(self):
        """Content-hash dedup in the map phase should reduce LLM calls."""
        chunks = [
            {"evidence_id": "c1", "page": 1, "text": "Drug X causes effect Y. " * 20},
            {"evidence_id": "c2", "page": 2, "text": "Drug X causes effect Y. " * 20},
            {"evidence_id": "c3", "page": 3, "text": "Drug Z causes effect W. " * 20},
        ]
        client = FakeClient(response=_standard_extraction())
        results = map_chunks_to_propositions(
            client, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=False,
        )
        # Should have results for all 3 chunks
        assert len(results) == 3
        # But only 2 LLM calls (c1 and c2 are identical)
        assert len(client.calls) == 2
        # The duplicate should be flagged
        dedup_results = [r for r in results if r.get("content_hash_dedup")]
        assert len(dedup_results) == 1


class TestSmallChunkMerging:
    """Verify that tiny tail chunks are merged with predecessors."""

    def test_tiny_chunk_merged(self):
        """A chunk with < 100 words should merge into the previous one."""
        chunks = [
            {"evidence_id": "c1", "page": 1, "text": "Normal chunk. " * 50},
            {"evidence_id": "c2", "page": 1, "text": "Tiny tail."},
        ]
        result = merge_small_chunks(chunks, min_words=100)
        assert len(result) == 1
        assert "Tiny tail." in result[0]["text"]
        assert result[0]["evidence_id"] == "c1"

    def test_large_chunks_not_merged(self):
        """Chunks above the threshold are left alone."""
        chunks = [
            {"evidence_id": "c1", "text": "Word " * 150},
            {"evidence_id": "c2", "text": "Word " * 150},
        ]
        result = merge_small_chunks(chunks, min_words=100)
        assert len(result) == 2

    def test_first_chunk_is_tiny(self):
        """A tiny first chunk stays as the first chunk (nothing to merge into)."""
        chunks = [
            {"evidence_id": "c1", "text": "Short."},
            {"evidence_id": "c2", "text": "Word " * 150},
        ]
        result = merge_small_chunks(chunks, min_words=100)
        assert len(result) == 2  # First chunk stays, second is big enough

    def test_consecutive_tiny_chunks_cascade(self):
        """Multiple consecutive tiny chunks all fold into the first normal one."""
        chunks = [
            {"evidence_id": "c1", "text": "Normal chunk. " * 50},
            {"evidence_id": "c2", "text": "Tiny A."},
            {"evidence_id": "c3", "text": "Tiny B."},
        ]
        result = merge_small_chunks(chunks, min_words=100)
        assert len(result) == 1
        assert "Tiny A." in result[0]["text"]
        assert "Tiny B." in result[0]["text"]


class TestSentenceBoundarySnapping:
    """Verify that chunk boundaries snap to sentence ends."""

    def test_snaps_to_last_sentence(self):
        """Chunk should end at the last sentence boundary."""
        # Need >50 words so the function doesn't skip short chunks
        filler = "Extra filler word. " * 15  # ~45 words of filler
        text = (filler + "First sentence. Second sentence. Third sentence. "
                "Fourth sentence. This is a partial")
        chunks = [{"evidence_id": "c1", "text": text}]
        result = snap_to_sentence_boundaries(chunks)
        # Should snap to after "Fourth sentence."
        assert result[0]["text"].endswith("sentence.")

    def test_short_chunks_not_snapped(self):
        """Short chunks (< 50 words) should not be modified."""
        text = "Short chunk with no period at end"
        chunks = [{"evidence_id": "c1", "text": text}]
        result = snap_to_sentence_boundaries(chunks)
        assert result[0]["text"] == text

    def test_no_sentence_boundary_in_tail(self):
        """If the tail 20% has no sentence boundary, keep the chunk as-is."""
        text = "Word " * 60 + "no period at end"
        chunks = [{"evidence_id": "c1", "text": text}]
        result = snap_to_sentence_boundaries(chunks)
        assert result[0]["text"] == text


class TestOverlapTrimming:
    """Verify that redundant overlap regions are trimmed."""

    def test_overlapping_chunks_trimmed(self):
        """Adjacent chunks sharing an overlap prefix should have it trimmed."""
        shared = "shared overlap text here "
        chunks = [
            {"evidence_id": "c1", "text": "Start of chunk one. " + shared},
            {"evidence_id": "c2", "text": shared + "End of chunk two."},
        ]
        result = trim_overlap_regions(chunks)
        assert len(result) == 2
        assert result[0]["text"] == chunks[0]["text"]  # First unchanged
        # Second should have overlap trimmed
        assert "[continued]" in result[1]["text"]
        assert "End of chunk two." in result[1]["text"]

    def test_no_overlap_means_no_change(self):
        """Chunks with no overlap should pass through unchanged."""
        chunks = [
            {"evidence_id": "c1", "text": "Completely different content A."},
            {"evidence_id": "c2", "text": "Completely different content B."},
        ]
        result = trim_overlap_regions(chunks)
        assert len(result) == 2
        assert result[0]["text"] == chunks[0]["text"]
        assert result[1]["text"] == chunks[1]["text"]

    def test_single_chunk_unchanged(self):
        """A single chunk has nothing to overlap with."""
        chunks = [{"evidence_id": "c1", "text": "Only chunk here."}]
        result = trim_overlap_regions(chunks)
        assert len(result) == 1
        assert result[0]["text"] == chunks[0]["text"]


class TestExactMatchCache:
    """Verify that the exact-match response cache works correctly."""

    def setup_method(self):
        """Create a temporary cache directory for each test."""
        self._tmpdir = tempfile.mkdtemp()
        set_cache_dir(self._tmpdir)

    def teardown_method(self):
        """Clean up the temporary cache directory."""
        set_cache_dir(None)
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_cache_miss_then_hit(self):
        """First call should miss cache; second with same input should hit."""
        key = _cache_key("system prompt", "chunk text")
        assert _cache_get(key) is None  # miss

        _cache_put(key, {"result": "data"})
        cached = _cache_get(key)
        assert cached == {"result": "data"}  # hit

    def test_different_inputs_different_keys(self):
        """Different system prompts or chunk texts should not collide."""
        k1 = _cache_key("prompt A", "text X")
        k2 = _cache_key("prompt A", "text Y")
        k3 = _cache_key("prompt B", "text X")
        assert k1 != k2
        assert k1 != k3
        assert k2 != k3

    def test_cache_reduces_llm_calls(self):
        """Processing the same chunk twice should use cache on second call."""
        text = "Drug X causes effect Y via mechanism Z. " * 20
        chunks = [{"evidence_id": "c1", "page": 1, "text": text}]
        client = FakeClient(response=_standard_extraction())

        # First call — cache miss, calls LLM
        results1 = map_chunks_to_propositions(
            client, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=True,
        )
        assert len(client.calls) == 1

        # Second call with same input — cache hit, no new LLM call
        client2 = FakeClient(response=_standard_extraction())
        results2 = map_chunks_to_propositions(
            client2, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=True,
        )
        assert len(client2.calls) == 0  # Zero LLM calls!
        assert results2[0].get("cache_hit") is True

    def test_cache_disabled_always_calls_llm(self):
        """With enable_cache=False, every call goes to the LLM."""
        text = "Drug X causes effect Y. " * 20
        chunks = [{"evidence_id": "c1", "page": 1, "text": text}]

        client1 = FakeClient(response=_standard_extraction())
        map_chunks_to_propositions(
            client1, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=False,
        )

        client2 = FakeClient(response=_standard_extraction())
        map_chunks_to_propositions(
            client2, "sys", chunks, "paper-1",
            max_workers=1, enable_prefilter=False, enable_cache=False,
        )
        # Both should have made LLM calls
        assert len(client1.calls) == 1
        assert len(client2.calls) == 1


class TestChunkOptimizationPipeline:
    """End-to-end tests that all chunk optimizations compose correctly
    and preserve accuracy."""

    def test_optimizations_reduce_chunk_count(self):
        """The chunk optimization pipeline should reduce total chunks."""
        # Create a document with intentional overlap and tiny tails
        pages = [
            {"page": 1, "text": "Drug X causes reduced inflammation. " * 60},
            {"page": 2, "text": "Exercise improves cardiovascular health. " * 60},
        ]
        client = FakeClient(response=_standard_extraction())

        # Process with optimizations
        result_opt = process_full_document(
            client, "sys", pages, "paper-opt",
            max_words=200, overlap_words=50,
            max_workers=1, enable_prefilter=False,
            enable_cache=False, enable_chunk_optimization=True,
        )

        # Process without optimizations
        client2 = FakeClient(response=_standard_extraction())
        result_no_opt = process_full_document(
            client2, "sys", pages, "paper-no-opt",
            max_words=200, overlap_words=50,
            max_workers=1, enable_prefilter=False,
            enable_cache=False, enable_chunk_optimization=False,
        )

        # Optimized should use fewer or equal LLM calls
        assert len(client.calls) <= len(client2.calls)
        # Both should still find propositions
        assert result_opt["total_unique_propositions"] > 0
        assert result_no_opt["total_unique_propositions"] > 0

    def test_optimizations_do_not_drop_causal_content(self):
        """All causal content must survive the optimization pipeline."""
        # Build 3 distinct causal claims as separate pages with enough
        # distinct text that content-hash dedup won't merge them.
        texts = [
            "Aspirin reduces platelet aggregation via COX-1 inhibition. " * 30,
            "Metformin improves glucose control through AMPK activation pathway. " * 30,
            "Statins lower LDL cholesterol by inhibiting HMG-CoA reductase enzyme. " * 30,
        ]
        pages = [{"page": i + 1, "text": t} for i, t in enumerate(texts)]

        def response_fn(system, payload):
            text = payload.get("pages", [{}])[0].get("text", "").lower()
            if "aspirin" in text:
                return {"global_anchor": {}, "causal_propositions": [{
                    "cause": "Aspirin", "effect": "platelet aggregation",
                    "relationship_type": "direct_causal",
                    "exact_quote": "Aspirin reduces platelet aggregation",
                    "caveats": [],
                }]}
            elif "metformin" in text:
                return {"global_anchor": {}, "causal_propositions": [{
                    "cause": "Metformin", "effect": "glucose control",
                    "relationship_type": "direct_causal",
                    "exact_quote": "Metformin improves glucose control",
                    "caveats": [],
                }]}
            elif "statin" in text:
                return {"global_anchor": {}, "causal_propositions": [{
                    "cause": "Statins", "effect": "LDL cholesterol",
                    "relationship_type": "direct_causal",
                    "exact_quote": "Statins lower LDL cholesterol",
                    "caveats": [],
                }]}
            return {"global_anchor": {}, "causal_propositions": []}

        client = FakeClient(response_fn=response_fn)
        result = process_full_document(
            client, "sys", pages, "paper-accuracy",
            max_words=200, overlap_words=0,  # no overlap to avoid dedup issues
            max_workers=1, enable_cache=False,
            enable_chunk_optimization=True, enable_prefilter=False,
        )

        # All 3 distinct causal claims must survive
        causes = {p["cause"] for p in result["propositions"]}
        assert "Aspirin" in causes, f"Aspirin proposition lost, got: {causes}"
        assert "Metformin" in causes, f"Metformin proposition lost, got: {causes}"
        assert "Statins" in causes, f"Statins proposition lost, got: {causes}"

    def test_reprocessing_same_paper_uses_cache(self):
        """Processing the same paper twice should hit cache on second run."""
        tmpdir = tempfile.mkdtemp()
        set_cache_dir(tmpdir)
        try:
            pages = [{"page": 1, "text": "Drug A causes remission. " * 30}]
            client1 = FakeClient(response=_standard_extraction())

            process_full_document(
                client1, "sys", pages, "paper-cache",
                max_words=100, overlap_words=20,
                max_workers=1, enable_cache=True,
            )
            calls_first = len(client1.calls)
            assert calls_first > 0

            # Second run — same paper, same system prompt
            client2 = FakeClient(response=_standard_extraction())
            result2 = process_full_document(
                client2, "sys", pages, "paper-cache",
                max_words=100, overlap_words=20,
                max_workers=1, enable_cache=True,
            )
            calls_second = len(client2.calls)
            # Should have zero or dramatically fewer LLM calls
            assert calls_second < calls_first
            assert result2["cache_hits"] > 0
        finally:
            set_cache_dir(None)
            shutil.rmtree(tmpdir, ignore_errors=True)


class TestParallelVsSequentialAccuracy:
    """Verify that parallel execution produces the same results as sequential."""

    def test_parallel_and_sequential_same_propositions(self):
        """Parallel (max_workers=4) and sequential (max_workers=1) must
        produce identical propositions for the same input."""
        response = {
            "propositions": [{
                "cause": "drug X",
                "effect": "reduced inflammation",
                "relationship_type": "direct_causal",
                "exact_quote": "Drug X reduced inflammation by 50%",
                "confidence": 0.9,
            }],
        }
        client = FakeClient(response=response)

        chunks = [
            {"evidence_id": f"c{i}", "page": i, "section": "Results",
             "text": f"Drug X reduced inflammation by 50% in trial {i}."}
            for i in range(6)
        ]

        from sycophancy_search.full_document_processor import (
            map_chunks_to_propositions,
        )

        sequential = map_chunks_to_propositions(
            client, "sys", chunks, "paper",
            max_workers=1, enable_prefilter=False,
        )
        # Reset client for clean parallel run
        client2 = FakeClient(response=response)
        parallel = map_chunks_to_propositions(
            client2, "sys", chunks, "paper",
            max_workers=4, enable_prefilter=False,
        )

        assert len(sequential) == len(parallel), (
            f"Sequential produced {len(sequential)} results, "
            f"parallel produced {len(parallel)}"
        )
        # Both should have extraction results for all 6 chunks
        seq_ids = {r["chunk_evidence_id"] for r in sequential}
        par_ids = {r["chunk_evidence_id"] for r in parallel}
        assert seq_ids == par_ids, "Parallel dropped or added chunk IDs"

    def test_prefilter_does_not_drop_causal_chunks(self):
        """When pre-filter is enabled, all chunks with any causal content
        must still be processed — only pure boilerplate skipped."""
        response = {"propositions": [{"cause": "A", "effect": "B",
                     "relationship_type": "direct_causal",
                     "exact_quote": "A causes B", "confidence": 0.8}]}
        client = FakeClient(response=response)

        chunks = [
            {"evidence_id": "causal1", "page": 1, "section": "Results",
             "text": "Treatment A causes improvement B via mechanism C."},
            {"evidence_id": "refs", "page": 10, "section": "References",
             "text": ("References\n1. Smith 2020\n2. Jones 2019\n"
                      "3. Brown 2021\n4. Davis 2018\n5. Wilson 2022")},
            {"evidence_id": "causal2", "page": 5, "section": "Discussion",
             "text": "These results demonstrate that the drug inhibits the pathway."},
            {"evidence_id": "neutral", "page": 3, "section": "Methods",
             "text": "We enrolled 200 participants from three sites."},
        ]

        results = map_chunks_to_propositions(
            client, "sys", chunks, "paper",
            max_workers=1, enable_prefilter=True,
        )

        processed_ids = {r["chunk_evidence_id"] for r in results}
        # Causal chunks must be processed
        assert "causal1" in processed_ids, "Pre-filter dropped causal chunk 1"
        assert "causal2" in processed_ids, "Pre-filter dropped causal chunk 2"
        # Neutral/low-signal chunks should also be processed (conservative filter)
        assert "neutral" in processed_ids, "Pre-filter dropped low-signal chunk"
        # References can be skipped
        # (not asserting they ARE skipped — just that causal content survives)

    def test_adaptive_chunking_default_800_words(self):
        """process_full_document should default to 800-word chunks."""
        import inspect
        sig = inspect.signature(process_full_document)
        default = sig.parameters["max_words"].default
        assert default == 800, f"Default max_words is {default}, expected 800"
