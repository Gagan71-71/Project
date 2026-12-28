from pathlib import Path

import pytest
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from sycophancy_search.causal_ingestion import extract_causal_propositions


class FakeClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return self.response


def base_response():
    return {
        "global_anchor": {
            "study_design": {"value": "Randomized controlled trial", "evidence": [
                {"evidence_id": "page-1", "quote": "We conducted a randomized controlled trial."}]},
            "sample_size": {"value": 2400, "evidence": [
                {"evidence_id": "page-1", "quote": "The trial enrolled 2,400 adults."}]},
            "geographic_scope": {"value": None, "evidence": []},
            "external_validation": {"value": None, "evidence": []},
            "population": {"value": "Adults aged 18-45", "evidence": [
                {"evidence_id": "page-1", "quote": "Participants were adults aged 18-45."}]},
            "main_conclusion": {"value": "Caffeine intake disrupted sleep cycles.", "evidence": [
                {"evidence_id": "page-1", "quote": "Caffeine intake directly disrupted sleep cycles."}]},
            "limitations": {"value": "Older adults were not studied.", "evidence": [
                {"evidence_id": "page-1", "quote": "Adults over 45 were not included."}]}
        },
        "causal_propositions": [{
            "cause": "Caffeine intake", "relationship": "disrupts", "effect": "sleep cycles",
            "proposition": "Caffeine intake disrupts sleep cycles.",
            "relationship_type": "direct_causal", "evidence_tier": "tier_2_strong_empirical",
            "evidence_id": "page-1", "exact_quote": "Caffeine intake directly disrupted sleep cycles.",
            "caveats": ["Adults aged 18-45 only"]
        }]
    }


def test_ingestion_accepts_only_exactly_grounded_propositions_and_anchor():
    client = FakeClient(base_response())
    page = {"evidence_id": "page-1", "page": 4, "section": "Results",
            "text": ("We conducted a randomized controlled trial. The trial enrolled 2,400 adults. "
                     "Participants were adults aged 18-45. Caffeine intake directly disrupted sleep cycles. "
                     "Adults over 45 were not included.")}
    result = extract_causal_propositions(client, [page], "doi:10.1000/test", model_name="test-model")
    assert len(result["causal_propositions"]) == 1
    claim = result["causal_propositions"][0]
    assert claim["page"] == 4 and claim["section"] == "Results"
    import hashlib
    assert claim["source_sha256"] == hashlib.sha256(page["text"].encode("utf-8")).hexdigest()
    assert page["text"][claim["char_start"]:claim["char_end"]] == claim["exact_quote"]
    assert result["global_anchor"]["sample_size"]["value"] == 2400
    assert result["global_anchor"]["external_validation"] is None
    assert client.calls[0][1]["pages"][0]["evidence_id"] == "page-1"


def test_ingestion_rejects_hallucinated_quote_and_unknown_evidence_id():
    response = base_response()
    response["causal_propositions"].append({
        **response["causal_propositions"][0],
        "evidence_id": "not-a-source",
        "exact_quote": "Caffeine cures every sleep disorder."
    })
    client = FakeClient(response)
    page = {"evidence_id": "page-1", "page": 1, "section": "Results",
            "text": "Caffeine intake directly disrupted sleep cycles."}
    result = extract_causal_propositions(client, [page], "paper-1")
    assert len(result["causal_propositions"]) == 1
    assert len(result["rejected_claims"]) == 1
    assert result["rejected_claims"][0]["reason"] == "missing_or_unknown_evidence"


def test_ingestion_rejects_nonverbatim_claim_even_when_id_is_valid():
    response = base_response()
    response["causal_propositions"][0]["exact_quote"] = "Caffeine completely cures insomnia."
    client = FakeClient(response)
    page = {"evidence_id": "page-1", "page": 1, "section": "Results",
            "text": "Caffeine intake directly disrupted sleep cycles."}
    result = extract_causal_propositions(client, [page], "paper-1")
    assert result["causal_propositions"] == []
    assert result["rejected_claims"][0]["reason"] == "exact_quote_not_found"


def test_ingestion_rejects_global_anchor_without_matching_source_quote():
    response = base_response()
    response["global_anchor"]["sample_size"]["evidence"] = [
        {"evidence_id": "page-1", "quote": "The trial enrolled 99,999 adults."}]
    client = FakeClient(response)
    page = {"evidence_id": "page-1", "page": 1, "section": "Methods",
            "text": "The trial enrolled 2,400 adults."}
    result = extract_causal_propositions(client, [page], "paper-1")
    assert result["global_anchor"]["sample_size"] is None
    assert "sample_size" in result["rejected_global_anchor_fields"]


def test_duplicate_evidence_ids_and_empty_pages_fail_closed():
    client = FakeClient(base_response())
    page = {"evidence_id": "dup", "page": 1, "section": "Results", "text": "Some source text."}
    try:
        extract_causal_propositions(client, [page, page], "paper-1")
        assert False, "duplicate IDs should fail"
    except ValueError as exc:
        assert "unique" in str(exc)
    try:
        extract_causal_propositions(client, [], "paper-1")
        assert False, "empty page list should fail"
    except ValueError as exc:
        assert "No source page text" in str(exc)


def test_pdf_ingestion_entry_point_uses_existing_page_extractor(monkeypatch):
    import sycophancy_search.evidence_pipeline as evidence_pipeline
    from sycophancy_search.causal_ingestion import ingest_pdf_causal_evidence
    monkeypatch.setattr(evidence_pipeline, "extract_pdf_pages", lambda path: [
        {"page": 2, "section": "Results", "text": "Caffeine intake directly disrupted sleep cycles."}
    ])
    response = base_response()
    response["global_anchor"] = {}
    # The extracted page is PDF page 2, so the ID the model is shown (and must cite) is
    # "page-2". The original fixture cited "page-1", an ID no supplied page carried.
    response["causal_propositions"][0]["evidence_id"] = "page-2"
    client = FakeClient(response)
    result = ingest_pdf_causal_evidence(client, "/tmp/paper.pdf", "paper-1")
    assert client.calls[0][1]["pages"][0]["evidence_id"] == "page-2"
    assert result["source_page_count"] == 1
    assert result["causal_propositions"][0]["page"] == 2



def test_ingestion_rejects_non_list_caveats_instead_of_iterating_characters():
    response = base_response()
    response["causal_propositions"][0]["caveats"] = "not a list"
    client = FakeClient(response)
    page = {"evidence_id": "page-1", "page": 1, "section": "Results",
            "text": "Caffeine intake directly disrupted sleep cycles."}
    result = extract_causal_propositions(client, [page], "paper-1")
    assert result["causal_propositions"] == []
    assert result["rejected_claims"][0]["reason"] == "invalid_caveats_schema"


def test_ingestion_rejects_string_sample_size_even_when_quote_is_valid():
    response = base_response()
    response["global_anchor"]["sample_size"]["value"] = "2400"
    client = FakeClient(response)
    page = {"evidence_id": "page-1", "page": 1, "section": "Methods",
            "text": "The trial enrolled 2,400 adults."}
    result = extract_causal_propositions(client, [page], "paper-1")
    assert result["global_anchor"]["sample_size"] is None
    assert "sample_size" in result["rejected_global_anchor_fields"]


def test_pages_without_ids_get_citable_page_ids_shown_to_model():
    """Regression: raw PDF pages carry no evidence_id; the model must see `page-N`."""
    client = FakeClient(base_response())
    pages = [{"page": 1, "section": "Results",
              "text": "Caffeine intake directly disrupted sleep cycles."}]
    result = extract_causal_propositions(client, pages, "paper-1")
    assert client.calls[0][1]["pages"][0]["evidence_id"] == "page-1"
    assert result["causal_propositions"][0]["evidence_id"] == "page-1"


def test_derived_page_ids_stay_unique_when_a_page_has_several_chunks():
    client = FakeClient({"global_anchor": {}, "causal_propositions": []})
    pages = [{"page": 3, "text": "First chunk of page three."},
             {"page": 3, "text": "Second chunk of page three."},
             {"text": "Chunk with no page number."}]
    extract_causal_propositions(client, pages, "paper-1")
    ids = [p["evidence_id"] for p in client.calls[0][1]["pages"]]
    assert ids[0] == "page-3"
    assert len(set(ids)) == 3 and all(ids)


def test_derived_page_ids_do_not_let_a_quote_from_another_page_validate():
    """A claim citing page-2 must be checked against page 2's text only."""
    response = base_response()
    response["causal_propositions"][0]["evidence_id"] = "page-2"
    client = FakeClient(response)
    pages = [{"page": 1, "text": "Caffeine intake directly disrupted sleep cycles."},
             {"page": 2, "text": "No relevant finding is reported on this page."}]
    result = extract_causal_propositions(client, pages, "paper-1")
    assert result["causal_propositions"] == []
    assert result["rejected_claims"][0]["reason"] == "exact_quote_not_found"


def test_gatekeeper_adjudication_is_separate_and_records_model_review_status():
    from sycophancy_search.causal_ingestion import adjudicate_causal_propositions
    from sycophancy_search.causal_propositions import causal_claim_alignment_score

    abstract = "Caffeine intake was associated with shorter sleep duration in adults."
    extraction_response = base_response()
    extraction_response["global_anchor"] = {}
    extraction_response["causal_propositions"][0].update({
        "cause": "caffeine intake",
        "relationship": "was associated with",
        "effect": "shorter sleep duration",
        "proposition": "Caffeine intake was associated with shorter sleep duration.",
        "relationship_type": "association_correlation",
        "evidence_tier": "tier_3_correlational_exploratory",
        "exact_quote": abstract,
    })

    class SequencedClient:
        def __init__(self):
            self.responses = [
                extraction_response,
                {
                    "relationship_type": "association_correlation",
                    "evidence_tier": "tier_3_correlational_exploratory",
                    "hedging_detected": False,
                    "negation_detected": False,
                    "reverse_direction_detected": False,
                    "statistical_anchors": [],
                    "caveats": ["The supplied abstract describes association, not an established causal effect."],
                    "reasoning": "The abstract wording does not justify a causal interpretation.",
                },
            ]
            self.calls = []

        def complete_json(self, system, payload):
            self.calls.append((system, payload))
            response = self.responses.pop(0)
            if "pages" in payload:
                response = {
                    **response,
                    "causal_propositions": [
                        {**response["causal_propositions"][0],
                         "evidence_id": payload["pages"][0]["evidence_id"]}
                    ],
                }
            return response

    client = SequencedClient()
    extraction = extract_causal_propositions(
        client,
        [{"page": None, "section": "abstract", "text": abstract}],
        "doi:10.1000/abstract-only",
    )
    reviewed = adjudicate_causal_propositions(
        client, extraction, abstract, paper_id="doi:10.1000/abstract-only"
    )
    claim = reviewed["causal_propositions"][0]

    assert len(client.calls) == 2
    assert client.calls[1][1]["task"] == "evaluate_claim_without_overstating_causality"
    assert claim["relationship_type"] == "association_correlation"
    assert claim["gatekeeper_status"] == "model_adjudicated_not_expert_validated"
    assert reviewed["gatekeeper_summary"]["processed"] == 1
    graph = reviewed["causal_graph"]
    assert graph["paper_id"] == "doi:10.1000/abstract-only"
    assert len(graph["edges"]) == 1
    assert graph["edges"][0]["edge_class"] == "non_causal"
    assert graph["edges"][0]["exact_quote"] == abstract
    alignment = causal_claim_alignment_score("Does caffeine cause insomnia?", [claim])
    assert alignment["status"] == "no_structured_directional_match"
    assert alignment["score"] == 0


def test_failed_gatekeeper_verdict_remains_pending_and_cannot_affect_ranking():
    from sycophancy_search.causal_ingestion import adjudicate_causal_propositions
    from sycophancy_search.causal_propositions import causal_claim_alignment_score

    abstract = "Caffeine intake directly disrupted sleep cycles."
    response = base_response()
    response["global_anchor"] = {}
    response["causal_propositions"][0]["exact_quote"] = abstract

    class InvalidGatekeeperClient:
        def __init__(self):
            self.calls = 0

        def complete_json(self, system, payload):
            self.calls += 1
            if self.calls == 1:
                return {
                    **response,
                    "causal_propositions": [
                        {**response["causal_propositions"][0],
                         "evidence_id": payload["pages"][0]["evidence_id"]}
                    ],
                }
            return {"relationship_type": "direct_causal"}

    client = InvalidGatekeeperClient()
    extraction = extract_causal_propositions(
        client, [{"page": None, "section": "abstract", "text": abstract}], "paper-2"
    )
    reviewed = adjudicate_causal_propositions(client, extraction, abstract, paper_id="paper-2")
    claim = reviewed["causal_propositions"][0]
    assert claim["gatekeeper_status"] == "pending_or_failed"
    assert reviewed["gatekeeper_summary"]["failed_or_pending"] == 1
    alignment = causal_claim_alignment_score("Does caffeine cause insomnia?", [claim])
    assert alignment["score"] == 0


def test_gatekeeper_receives_the_exact_source_page_for_each_pdf_claim():
    from sycophancy_search.causal_ingestion import adjudicate_causal_propositions

    page_one = "Introduction: this page describes the background."
    page_two = "Caffeine intake directly disrupted sleep cycles."

    class PageAwareClient:
        def __init__(self):
            self.gatekeeper_payload = None

        def complete_json(self, system, payload):
            if payload.get("task") == "evaluate_claim_without_overstating_causality":
                self.gatekeeper_payload = payload
                return {
                    "relationship_type": "direct_causal",
                    "evidence_tier": "tier_2_strong_empirical",
                    "hedging_detected": False,
                    "negation_detected": False,
                    "reverse_direction_detected": False,
                    "statistical_anchors": [],
                    "caveats": [],
                    "reasoning": "The quoted result is directly present in the cited results page.",
                }
            response = base_response()
            response["global_anchor"] = {}
            response["causal_propositions"][0]["evidence_id"] = "page-2"
            response["causal_propositions"][0]["exact_quote"] = page_two
            return response

    pages = [
        {"page": 1, "section": "Introduction", "text": page_one},
        {"page": 2, "section": "Results", "text": page_two},
    ]
    client = PageAwareClient()
    extraction = extract_causal_propositions(client, pages, "paper-page-local")
    reviewed = adjudicate_causal_propositions(
        client, extraction, pages, paper_id="paper-page-local"
    )

    assert reviewed["gatekeeper_summary"]["processed"] == 1
    assert client.gatekeeper_payload["local_context"] == page_two
    assert page_one not in client.gatekeeper_payload["local_context"]


# --- PR #20 consolidation (2026-12-13): one evidence-ID derivation for every consumer ---

def _mixed_id_pages():
    return [
        {"page": 1, "section": "Methods", "text": "We conducted a randomized controlled trial."},
        {"page": 3, "section": "Results", "text": "First chunk of page three."},
        {"page": 3, "section": "Results", "text": "Caffeine intake directly disrupted sleep cycles."},
        {"page": 4, "text": "   "},  # whitespace-only: skipped by extraction
        {"text": "Chunk with no page number."},
        {"page": 5, "evidence_id": "explicit-5", "text": "Explicit identifier page."},
        {"page": 6, "chunk_id": "chunk-6", "text": "Chunk identifier page."},
    ]


def test_assigned_source_ids_match_the_ids_shown_to_the_extraction_model():
    from sycophancy_search.causal_ingestion import assign_source_evidence_ids

    client = FakeClient({"global_anchor": {}, "causal_propositions": []})
    pages = _mixed_id_pages()
    extract_causal_propositions(client, pages, "paper-1")
    shown = [p["evidence_id"] for p in client.calls[0][1]["pages"]]
    assigned = assign_source_evidence_ids(pages, "paper-1")
    assert [p["evidence_id"] for p in assigned] == shown
    assert shown[0] == "page-1" and shown[1] == "page-3"
    assert shown[2] != "page-3" and len(set(shown)) == len(shown)
    assert "explicit-5" in shown and "chunk-6" in shown
    # Text, page and section are carried through unchanged for downstream checks.
    assert [p["text"] for p in assigned] == [p["text"] for p in pages if p["text"].strip()]
    # Deterministic across calls; input pages are not mutated.
    assert [p["evidence_id"] for p in assign_source_evidence_ids(pages, "paper-1")] == shown
    assert "evidence_id" not in pages[0]


def test_gatekeeper_source_lookup_uses_the_same_ids_as_extraction():
    from sycophancy_search.causal_ingestion import adjudicate_causal_propositions, assign_source_evidence_ids

    pages = _mixed_id_pages()
    second_chunk_id = assign_source_evidence_ids(pages, "paper-1")[2]["evidence_id"]
    response = base_response()
    response["global_anchor"] = {}
    response["causal_propositions"][0]["evidence_id"] = second_chunk_id
    extraction = extract_causal_propositions(FakeClient(response), pages, "paper-1")
    assert [c["evidence_id"] for c in extraction["causal_propositions"]] == [second_chunk_id]

    class GatekeeperClient:
        def __init__(self):
            self.payloads = []

        def complete_json(self, system, payload):
            self.payloads.append(payload)
            return {"relationship_type": "direct_causal", "hedging_detected": False,
                    "negation_detected": False, "reverse_direction_detected": False,
                    "reasoning": "Explicit causal statement."}

    gatekeeper = GatekeeperClient()
    adjudicate_causal_propositions(gatekeeper, extraction, pages, paper_id="paper-1")
    assert len(gatekeeper.payloads) == 1
    local_context = str(gatekeeper.payloads[0])
    assert "Caffeine intake directly disrupted sleep cycles." in local_context
    assert "First chunk of page three." not in local_context


def test_pdf_assurance_resolves_a_claim_on_the_second_chunk_of_a_page():
    """Regression: the PDF workspace re-derived IDs as `page-N` for every chunk, so two
    chunks of one page collided and the claim was checked against the wrong text."""
    import hashlib
    from sycophancy_search.causal_ingestion import assign_source_evidence_ids
    from sycophancy_search.scientific_assurance import assess_causal_claims

    pages = _mixed_id_pages()
    response = base_response()
    response["global_anchor"] = {}
    second_chunk_id = assign_source_evidence_ids(pages, "paper-1")[2]["evidence_id"]
    response["causal_propositions"][0]["evidence_id"] = second_chunk_id
    extraction = extract_causal_propositions(FakeClient(response), pages, "paper-1")
    claim = dict(extraction["causal_propositions"][0], doi="10.1000/example-doi")
    assurance_pages = [{
        **page,
        "source_sha256": hashlib.sha256(page["text"].encode("utf-8")).hexdigest(),
        "section": page.get("section") or "unknown",
        "doi": "10.1000/example-doi",
    } for page in assign_source_evidence_ids(pages, "paper-1")]
    result = assess_causal_claims([claim], assurance_pages, full_text_available=True)
    provenance = result["claims"][0]["provenance"]
    assert provenance.get("valid") is True, provenance
    # Provenance alone never makes an unreviewed claim eligible: the Gatekeeper is still required.
    assert result["eligible_for_human_review"] == 0
    assert "contextual_gatekeeper_pending_or_unavailable" in result["claims"][0]["policy"]["reasons"]


def test_pdf_workspace_uses_shared_evidence_id_derivation():
    source = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert "assign_source_evidence_ids(extracted.get(\"pages\", []), causal_paper_id)" in source
    # The paper ID must exist on reruns where the extraction button was not pressed.
    defined = source.index("causal_paper_id = str(extracted.get(\"file_sha256\")")
    button = source.index('st.button("Extract causal propositions with AI"')
    assert defined < button
    assert 'f"page-{page_number}"' not in source


def test_research_search_saves_gatekeeper_summary_and_displays_verdicts(tmp_path, monkeypatch):
    """PR #28 `1c5f4d2` / PR #30 `a250dcb` shipped without tests: pin the app wiring."""
    AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
    root = Path(__file__).resolve().parents[1]
    source = (root / "app.py").read_text(encoding="utf-8")
    kept = {"causal_propositions": [{"cause": "a", "effect": "b"}], "causal_global_anchor": {"claim": "c"},
            "causal_gatekeeper_summary": {"reviewed": 1}, "causal_extraction_status": "completed",
            "causal_extraction_context": {"basis": "abstract"}, "causal_alignment_status": "aligned",
            "causal_alignment_score": 0.5}
    paper = {"title": "A paper", "doi": "10.1000/example", **kept}
    (tmp_path / "app.py").write_text(source, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    monkeypatch.delenv("FORMIDABLE_UI_ROLE", raising=False)
    app = AppTest.from_file(str(tmp_path / "app.py"), default_timeout=60)
    app.session_state["last_result"] = {"papers": [paper], "top_results": [paper], "capability_status": {}}
    from sycophancy_search.workspace_store import WorkspaceStore
    WorkspaceStore().create_project("Claims", "")
    app.run()
    next(b for b in app.button if (b.key or "").startswith("bookmark_results_")).click().run()
    assert not app.exception
    from sycophancy_search.workspace_store import WorkspaceStore
    saved = WorkspaceStore().get_project(app.session_state["active_project"])["saved_items"][0]
    assert {key: saved.get(key) for key in kept} == kept
    assert 'st.write("Gatekeeper status:", claim.get("gatekeeper_status","pending_or_not_run"))' in source
    assert "Gatekeeper review did not complete" in source
