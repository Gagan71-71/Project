"""Unit, integration and adversarial tests for evidence bundle export/import."""
from __future__ import annotations

import copy
import hashlib
import json
import random
import sys

import pytest

from sycophancy_search.evidence_bundle import (
    EvidenceBundleError, collect_project_evidence, export_evidence_bundle, export_project_evidence,
    import_evidence_bundle, read_evidence_bundle, write_evidence_bundle,
)
from sycophancy_search.evidence_intelligence import (
    EvidenceIntelligence, EvidenceItem, passage_sha256, retrieve_candidates,
)
from sycophancy_search.evidence_pipeline import EvidenceChunk, EvidenceRetriever


def _rows():
    return [
        {"evidence_id": "pdf-p3-1", "paper_id": "10.1234/trial", "title": "Aspirin trial",
         "text": "Aspirin reduced stroke incidence in adults over 50.",
         "doi": "https://doi.org/10.1234/Trial", "url": "https://journal.example/a?id=7&utm_source=feed",
         "document_sha256": "ab" * 32, "page": 3, "page_end": 3, "char_start": 120, "char_end": 171,
         "offset_unit": "unicode_code_points", "extraction_method": "pymupdf",
         "matched_terms": ["aspirin", "stroke"], "source": "pdf"},
        {"evidence_id": "abs-1", "paper_id": "10.1234/cohort", "title": "Cohort",
         "text": "No association between aspirin and stroke was observed.",
         "doi": "10.1234/cohort", "source": "abstract", "retrieval_mode": "semantic"},
        {"paper_id": "local", "text": "A passage supplied without an identifier."},
    ]


def _passage_verifier(claim, item):
    relation = "contradicts" if "No association" in item.text else "supports"
    return {"relation": relation, "confidence": 0.9, "rationale": "fixture", "evidence_ids": [item.evidence_id]}


# --- Round trip --------------------------------------------------------------

def test_round_trip_preserves_identity_provenance_and_digest():
    bundle = export_evidence_bundle(_rows(), context={"query": "aspirin stroke"})
    imported = import_evidence_bundle(json.loads(json.dumps(bundle)))
    again = export_evidence_bundle(imported["records"], context=imported["context"])
    assert again["content_sha256"] == bundle["content_sha256"] == imported["content_sha256"]
    assert again["records"] == bundle["records"]

    record = {r["evidence_id"]: r for r in bundle["records"]}["pdf-p3-1"]
    assert record["document"] == {
        "document_sha256": "ab" * 32, "doi": "https://doi.org/10.1234/Trial", "doi_canonical": "10.1234/trial",
        "url": "https://journal.example/a?id=7&utm_source=feed", "url_canonical": "https://journal.example/a?id=7",
    }
    assert record["location"] == {"page": 3, "page_end": 3, "char_start": 120, "char_end": 171,
                                  "offset_unit": "unicode_code_points"}
    assert record["passage_sha256"] == hashlib.sha256(record["text"].encode("utf-8")).hexdigest()
    assert record["provenance"] == {"matched_terms": ["aspirin", "stroke"]}
    assert record["extraction_method"] == "pymupdf"


def test_derived_ids_are_labelled_and_preserved_across_round_trip():
    bundle = export_evidence_bundle(_rows())
    derived = [r for r in bundle["records"] if r["evidence_id_origin"] == "derived_content_hash"]
    assert len(derived) == 1
    imported = import_evidence_bundle(bundle)
    assert [r for r in imported["records"] if r["evidence_id"] == derived[0]["evidence_id"]][0][
        "evidence_id_origin"] == "derived_content_hash"


def test_export_is_order_independent_and_repeatable():
    rows = _rows()
    digests = set()
    for seed in range(6):
        shuffled = copy.deepcopy(rows)
        random.Random(seed).shuffle(shuffled)
        digests.add(export_evidence_bundle(shuffled)["content_sha256"])
    assert len(digests) == 1


def test_generated_at_is_excluded_from_the_content_digest():
    bundle = export_evidence_bundle(_rows())
    bundle["generated_at"] = "1999-01-01T00:00:00+00:00"
    import_evidence_bundle(bundle)


# --- Retrieval method and score availability ---------------------------------

def test_missing_retrieval_score_is_not_reported_never_zero():
    record = {r["evidence_id"]: r for r in export_evidence_bundle(_rows())["records"]}["abs-1"]
    assert record["retrieval"] == {"method": "semantic", "score": None, "score_status": "not_reported", "rank": None}
    flat = {r["evidence_id"]: r for r in import_evidence_bundle(export_evidence_bundle(_rows()))["records"]}["abs-1"]
    assert "candidate_score" not in flat and flat["score_status"] == "not_reported"


def test_candidate_scores_methods_and_ranks_round_trip():
    items = [EvidenceItem.from_dict(r) for r in _rows()]
    candidates = retrieve_candidates("aspirin stroke adults", items, top_k=3)
    bundle = export_evidence_bundle(candidates)
    by_id = {r["evidence_id"]: r["retrieval"] for r in bundle["records"]}
    for candidate in candidates:
        assert by_id[candidate["evidence_id"]] == {"method": "lexical_fallback", "score": candidate["candidate_score"],
                                                   "score_status": "available", "rank": candidate["rank"]}
    again = export_evidence_bundle(import_evidence_bundle(bundle)["records"])
    assert again["content_sha256"] == bundle["content_sha256"]


def test_retriever_hits_round_trip_with_their_scores():
    chunks = [EvidenceChunk("c1", "p", "T", "aspirin lowers stroke risk", "pdf", 1, 1, 0, 26),
              EvidenceChunk("c2", "p", "T", "unrelated weather report", "pdf", 2, 2, 0, 24)]
    hits = EvidenceRetriever().fit(chunks, prefer_semantic=False).search("aspirin stroke", top_k=2)
    bundle = export_evidence_bundle(hits)
    retrieval = {r["evidence_id"]: r["retrieval"] for r in bundle["records"]}
    assert retrieval["c1"]["method"] == "tfidf_fallback"
    assert retrieval["c1"]["score"] == hits[0]["retrieval_score"]
    assert {r["evidence_id"]: r["location"]["page"] for r in bundle["records"]} == {"c1": 1, "c2": 2}


@pytest.mark.parametrize("score", [float("nan"), float("inf"), "0.5", True])
def test_invalid_scores_are_rejected_not_coerced(score):
    with pytest.raises(EvidenceBundleError, match="finite number"):
        export_evidence_bundle([{"evidence_id": "e", "text": "t", "candidate_score": score, "candidate_method": "m"}])


def test_declared_score_status_must_match_score_presence():
    with pytest.raises(EvidenceBundleError):
        export_evidence_bundle([{"evidence_id": "e", "text": "t", "candidate_method": "m", "score_status": "available"}])
    with pytest.raises(EvidenceBundleError):
        export_evidence_bundle([{"evidence_id": "e", "text": "t", "candidate_score": 0.3, "score_status": "not_reported"}])


# --- Duplicates and invalid identity ------------------------------------------

def test_identical_duplicates_collapse_and_conflicts_are_rejected():
    row = _rows()[0]
    bundle = export_evidence_bundle([row, copy.deepcopy(row)])
    assert bundle["record_count"] == 1 and bundle["duplicates_collapsed"] == 1
    conflicting = dict(row, text="A different passage reusing the same identifier.")
    with pytest.raises(EvidenceBundleError, match="Conflicting evidence records"):
        export_evidence_bundle([row, conflicting])


@pytest.mark.parametrize("override, message", [
    ({"doi": "not-a-doi"}, "not a valid DOI"),
    ({"url": "file:///etc/passwd"}, "not a valid HTTP"),
    ({"document_sha256": "1234"}, "64 lowercase hex"),
    ({"passage_sha256": "0" * 64}, "Passage hash does not match"),
    ({"char_start": 50, "char_end": 10}, "char_end must not precede"),
    ({"page": 0}, "positive integer page"),
    ({"evidence_id": True}, "non-empty trimmed"),
])
def test_export_fails_closed_on_invalid_identity_or_location(override, message):
    with pytest.raises(EvidenceBundleError, match=message):
        export_evidence_bundle([dict(_rows()[0], **override)])


# --- Tamper detection on import -----------------------------------------------

def _rec(bundle, evidence_id="pdf-p3-1"):
    return next(r for r in bundle["records"] if r["evidence_id"] == evidence_id)


def _tamper(mutator):
    bundle = json.loads(json.dumps(export_evidence_bundle(_rows(), context={"q": "x"})))
    mutator(bundle)
    return bundle


@pytest.mark.parametrize("mutator, message", [
    (lambda b: b["records"][0].__setitem__("text", b["records"][0]["text"] + "!"), "passage_sha256"),
    (lambda b: b["records"][0].__setitem__("paper_id", "changed"), "content_sha256"),
    (lambda b: b["context"].__setitem__("q", "y"), "content_sha256"),
    (lambda b: _rec(b)["document"].__setitem__("doi_canonical", "10.9999/other"), "canonical form"),
    (lambda b: _rec(b)["document"].__setitem__("url_canonical", "https://elsewhere.example/"), "canonical form"),
    (lambda b: b.__setitem__("record_count", 99), "record_count"),
    (lambda b: b["records"].reverse(), "canonical evidence-ID order"),
    (lambda b: b["records"].append(copy.deepcopy(b["records"][0])) or b.__setitem__("record_count", 4), "duplicate"),
    (lambda b: b["records"][0].__setitem__("injected", 1), "unknown fields"),
    (lambda b: b["records"][0].pop("provenance"), "missing fields"),
    (lambda b: b.__setitem__("schema_version", 2), "schema_version"),
    (lambda b: b.__setitem__("schema", "other"), "Not a research evidence bundle"),
    (lambda b: b["records"][0]["location"].__setitem__("page", -1), "positive integer"),
    (lambda b: _rec(b, "abs-1")["retrieval"].__setitem__("score", 0.0),
     "not_reported"),
])
def test_import_rejects_tampered_bundles(mutator, message):
    with pytest.raises(EvidenceBundleError, match=message):
        import_evidence_bundle(_tamper(mutator))


def test_file_round_trip_and_non_finite_json_rejected(tmp_path):
    bundle = export_evidence_bundle(_rows())
    path = tmp_path / "bundle.json"
    assert write_evidence_bundle(path, bundle) == bundle["content_sha256"]
    assert read_evidence_bundle(path)["content_sha256"] == bundle["content_sha256"]
    path.write_text(path.read_text(encoding="utf-8").replace('"char_start": 120', '"char_start": NaN'), encoding="utf-8")
    with pytest.raises(EvidenceBundleError, match="non-finite"):
        read_evidence_bundle(path)


# --- Integration: assessments are reproducible from an imported bundle --------

def test_claim_assessment_is_identical_before_and_after_round_trip():
    intelligence = EvidenceIntelligence(_passage_verifier)
    before = intelligence.assess_claim("Aspirin reduces stroke", _rows())
    after = intelligence.assess_claim("Aspirin reduces stroke",
                                      import_evidence_bundle(export_evidence_bundle(_rows()))["records"])
    for key in ("verdict", "evidence_ids", "support_evidence_ids", "contradiction_evidence_ids",
                "abstention_reasons", "relations"):
        assert before[key] == after[key]
    assert [c["evidence_id"] for c in before["candidates"]] == [c["evidence_id"] for c in after["candidates"]]
    assert before["verdict"] == "mixed" and before["conclusion_withheld"] is True


def test_workspace_project_evidence_exports_with_stored_document_identity(tmp_path):
    from sycophancy_search.fast_pdf_extraction import to_evidence_chunks
    from sycophancy_search.workspace_store import WorkspaceStore

    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("Provenance")
    content = b"%PDF-1.4 synthetic bytes"
    digest = hashlib.sha256(content).hexdigest()
    extraction = {"file_sha256": digest, "file_name": "trial.pdf",
                  "pages": [{"page": 1, "text": "Aspirin reduced stroke. " * 20, "method": "pymupdf"}]}
    chunks = to_evidence_chunks(extraction, chunk_chars=200, overlap=20)
    store.save_document(project["id"], "trial.pdf", content, extraction, chunks)
    # The same document ingested twice yields identical chunks that collapse.
    store.save_document(project["id"], "trial.pdf", content, extraction, chunks)

    stored = store.get_project(project["id"])
    bundle = export_project_evidence(stored)
    assert bundle["record_count"] == len(chunks)
    artifact_ids = [a["id"] for a in stored["artifacts"] if a["type"] == "source_document"]
    assert all(r["provenance"]["source_artifact_ids"] == artifact_ids for r in bundle["records"])
    assert all(r["provenance"]["project_id"] == project["id"] for r in bundle["records"])
    assert {r["document"]["document_sha256"] for r in bundle["records"]} == {digest}
    assert {r["location"]["page"] for r in bundle["records"]} == {1}
    assert all(r["location"]["char_start"] is not None for r in bundle["records"])
    assert all(r["location"]["char_end"] > r["location"]["char_start"] for r in bundle["records"])
    assert {r["location"]["offset_unit"] for r in bundle["records"]} == {"unicode_code_points"}
    assert import_evidence_bundle(bundle)["content_sha256"] == bundle["content_sha256"]


def test_project_chunk_naming_a_different_document_is_rejected():
    project = {"id": "project_x", "artifacts": [{"id": "artifact_1", "type": "source_document", "payload": {
        "sha256": "aa" * 32,
        "evidence_chunks": [{"evidence_id": "e", "text": "t", "document_sha256": "bb" * 32}]}}]}
    with pytest.raises(EvidenceBundleError, match="different document"):
        collect_project_evidence(project)


# --- CLI -----------------------------------------------------------------------

def test_cli_verify_evidence_bundle_reports_valid_and_tampered(tmp_path, monkeypatch, capsys):
    from sycophancy_search import cli
    path = tmp_path / "bundle.json"
    write_evidence_bundle(path, export_evidence_bundle(_rows()))
    monkeypatch.setattr(sys, "argv", ["sycophancy-search", "verify-evidence-bundle", str(path)])
    cli.main()
    assert json.loads(capsys.readouterr().out)["valid"] is True

    data = json.loads(path.read_text(encoding="utf-8"))
    data["records"][0]["text"] += " tampered"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(SystemExit) as exit_info:
        cli.main()
    assert exit_info.value.code == 1
    assert json.loads(capsys.readouterr().out)["valid"] is False


def test_cli_export_evidence_writes_verifiable_bundle(tmp_path, monkeypatch, capsys):
    from sycophancy_search import cli
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(tmp_path / "ws")
    project = store.create_project("CLI export")
    store.save_document(project["id"], "a.pdf", b"bytes", {"pages": []},
                        [{"evidence_id": "e1", "paper_id": "p", "text": "passage text", "page": 2}])
    out = tmp_path / "evidence.json"
    monkeypatch.setattr(sys, "argv", ["sycophancy-search", "export-evidence", "--workspace", str(tmp_path / "ws"),
                                      "--project", project["id"], "--output", str(out)])
    cli.main()
    summary = json.loads(capsys.readouterr().out)
    assert summary["record_count"] == 1
    assert read_evidence_bundle(out)["content_sha256"] == summary["content_sha256"]
