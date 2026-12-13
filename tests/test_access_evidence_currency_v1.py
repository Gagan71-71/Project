from pathlib import Path
from reportlab.pdfgen import canvas
import pytest
from sycophancy_search.access_resolver import normalize_doi, resolve_paper_access
from sycophancy_search.hierarchical_evidence import map_document, map_reduce_documents
from sycophancy_search.research_currency import check_paper_currency
from sycophancy_search.ranker import score_papers


class FakeResponse:
    def __init__(self, payload, status=200): self.payload, self.status_code, self.closed = payload, status, False
    def raise_for_status(self):
        if self.status_code >= 400: raise RuntimeError(f"HTTP {self.status_code}")
    def json(self): return self.payload
    def close(self): self.closed = True


class AccessSession:
    def get(self, url, **kwargs):
        if "api.openalex.org/works/https://doi.org/" in url:
            return FakeResponse({"id":"https://openalex.org/W1","doi":"https://doi.org/10.1234/abc","title":"Test paper","publication_year":2024,"abstract_inverted_index":{"Abstract":[0],"text":[1]},"best_oa_location":{"is_oa":True,"landing_page_url":"https://repo.example/paper","pdf_url":"https://repo.example/paper.pdf","version":"acceptedVersion","license":"cc-by","source":{"display_name":"University Repository","type":"repository"}},"locations":[],"is_retracted":False,"updated_date":"2026-01-01"})
        if "api.crossref.org/works/" in url: return FakeResponse({"message":{"title":["Test paper"],"publisher":"Test Publisher","update-to":[]}})
        if "europepmc" in url: return FakeResponse({"resultList":{"result":[]}})
        raise AssertionError(url)


class CurrencySession:
    def get(self, url, **kwargs):
        if "api.crossref.org" in url:
            return FakeResponse({"message":{"update-to":[{"DOI":"10.1234/correction","type":"correction","label":"Correction"}]}})
        if "api.openalex.org" in url:
            return FakeResponse({"is_retracted":False,"updated_date":"2026-11-01","title":"Test paper","locations":[]})
        raise AssertionError(url)


def make_pdf(path: Path, lines):
    c=canvas.Canvas(str(path))
    for i, line in enumerate(lines): c.drawString(60, 760-i*24, line)
    c.save()


def test_normalize_doi_accepts_common_forms_and_rejects_invalid():
    assert normalize_doi("https://doi.org/10.1234/ABC") == "10.1234/ABC"
    assert normalize_doi("doi:10.1234/abc") == "10.1234/abc"
    assert normalize_doi("not-a-doi") is None


def test_access_resolver_separates_location_from_actual_read_and_licence():
    result=resolve_paper_access({"doi":"10.1234/abc","title":"Test paper"},session=AccessSession())
    assert result["access_status"] == "FULL_TEXT_LOCATION_FOUND"
    assert result["analysis_policy"]["full_text_read"] is False
    assert result["analysis_policy"]["license_clearance"] == "NOT_ESTABLISHED"
    assert result["locations"][0]["is_oa"] is True


def test_access_resolver_requires_doi_or_title():
    with pytest.raises(ValueError): resolve_paper_access({},session=AccessSession())


def test_hierarchical_map_extracts_exact_page_linked_candidates(tmp_path):
    pdf=tmp_path/"paper.pdf"
    make_pdf(pdf,["The executive strategy changed the product launch timeline.","Other unrelated discussion."])
    result=map_document(pdf,"executive strategy product launch",ocr_if_needed=False)
    assert result["page_count"] == 1
    assert result["candidate_passages"]
    passage = result["candidate_passages"][0]
    page_text = result["pages"][0]["text"]
    assert passage["page"] == 1
    assert "product" in passage["matched_terms"]
    assert passage["page_text_sha256"] == result["pages"][0]["text_sha256"]
    assert page_text[passage["quote_start_char"]:passage["quote_end_char"]] == passage["quote"]
    assert passage["quote_offset_unit"] == "unicode_code_points"
    assert result["analysis_status"] == "CANDIDATES_EXTRACTED_REQUIRES_REVIEW"


def test_map_reduce_keeps_documents_separate_and_does_not_infer_claims(tmp_path):
    p1=tmp_path/"a.pdf"; p2=tmp_path/"b.pdf"
    make_pdf(p1,["The company supported Product Y in 2022."])
    make_pdf(p2,["The company discontinued Product Y in 2024."])
    result=map_reduce_documents([p1,p2],"company Product Y",ocr_if_needed=False)
    assert result["documents_processed"] == 2
    assert len(result["evidence_register"]) >= 2
    assert result["synthesis_policy"]["contradictions_inferred"] is False
    assert result["summary"]["overall_page_coverage"] == 1.0


def test_currency_check_surfaces_crossref_update_without_overclaiming():
    result=check_paper_currency({"doi":"10.1234/abc"},session=CurrencySession())
    assert result["status"] == "UPDATE_SIGNAL_FOUND_REQUIRES_PUBLISHER_CONFIRMATION"
    assert result["signals"][0]["type"] == "correction"
    assert any("not proof" in x.lower() for x in result["limitations"])


def test_currency_check_rejects_missing_identifier():
    with pytest.raises(ValueError): check_paper_currency({},session=CurrencySession())


def test_discovery_ranking_does_not_conflate_access_with_quality():
    papers=[{"title":"AI sycophancy study","abstract":"This study examines sycophancy in large language models."},
            {"title":"AI sycophancy study full text","abstract":"This study examines sycophancy in large language models.","full_text":"Methods Results Limitations"}]
    scored=score_papers(papers,"AI sycophancy")
    by_title={x["title"]:x for x in scored}
    abstract_only=by_title["AI sycophancy study"]
    assert abstract_only["access_level"] == "ABSTRACT_AVAILABLE"
    assert abstract_only["methodological_assessment_status"] == "NOT_ASSESSED"
    assert "relevance_score" in abstract_only
    assert by_title["AI sycophancy study full text"]["access_level"] == "FULL_TEXT_SUPPLIED"


def test_model_synthesis_rejects_unknown_evidence_ids_and_nonverbatim_quotes():
    from sycophancy_search.hierarchical_evidence import synthesize_evidence_with_model
    class FakeClient:
        def complete_json(self, system, payload):
            return {"observations":[
                {"statement":"Supported observation","interpretation_type":"supporting","evidence":[{"evidence_id":"E1","quote":"Exact source passage."}]},
                {"statement":"Invented observation","interpretation_type":"supporting","evidence":[{"evidence_id":"NOPE","quote":"Exact source passage."}]},
                {"statement":"Altered quote","interpretation_type":"supporting","evidence":[{"evidence_id":"E1","quote":"The source says something else."}]}],"unresolved_questions":[]}
    mapped={"query":"test","evidence_register":[{"evidence_id":"E1","document":"paper.pdf","page":2,"quote":"Exact source passage."}]}
    result=synthesize_evidence_with_model(FakeClient(),mapped)
    assert len(result["observations"]) == 1
    assert len(result["rejected_observations"]) == 2
    assert result["observations"][0]["evidence"][0]["page"] == 2


def test_access_resolver_does_not_treat_metadata_only_as_full_text():
    class NoOA:
        def get(self, url, **kwargs):
            if "api.openalex.org" in url:
                return FakeResponse({"id":"https://openalex.org/W2","title":"Metadata only","abstract_inverted_index":{},"locations":[],"is_retracted":False})
            if "api.crossref.org" in url: return FakeResponse({"message":{"title":["Metadata only"],"update-to":[]}})
            if "europepmc" in url: return FakeResponse({"resultList":{"result":[]}})
            raise AssertionError(url)
    result=resolve_paper_access({"doi":"10.1234/xyz"},session=NoOA())
    assert result["access_status"] == "METADATA_ONLY"
    assert result["analysis_policy"]["methodological_assessment_requires"]


def test_access_resolver_uses_documented_unpaywall_doi_endpoint():
    class WithUnpaywall(AccessSession):
        def get(self, url, **kwargs):
            if "api.unpaywall.org" in url:
                assert url.endswith("/v2/10.1234/abc")
                assert kwargs["params"] == {"email":"researcher@example.org"}
                return FakeResponse({"best_oa_location":{"url":"https://repo.example/record","url_for_pdf":"https://repo.example/file.pdf","version":"acceptedVersion","license":"cc-by"}})
            return super().get(url, **kwargs)
    result=resolve_paper_access({"doi":"10.1234/abc"},email="researcher@example.org",session=WithUnpaywall())
    assert "Unpaywall" in result["metadata_sources"]
    assert any(x.get("pdf_url")=="https://repo.example/file.pdf" for x in result["locations"])


def test_currency_check_includes_pubmed_retraction_and_correction_relations():
    class PubMedSession(CurrencySession):
        def get(self, url, **kwargs):
            if "esearch.fcgi" in url:
                return FakeResponse({"esearchresult": {"idlist": ["12345"]}})
            if "efetch.fcgi" in url:
                class XMLResponse(FakeResponse):
                    text = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>12345</PMID><Article><PublicationTypeList><PublicationType>Journal Article</PublicationType></PublicationTypeList></Article></MedlineCitation><PubmedData><CommentsCorrectionsList><CommentsCorrections RefType="RetractionIn"><RefSource>Retraction notice PMID 67890</RefSource></CommentsCorrections></CommentsCorrectionsList></PubmedData></PubmedArticle></PubmedArticleSet>"""
                return XMLResponse({})
            return super().get(url, **kwargs)
    result = check_paper_currency({"doi": "10.1234/abc"}, session=PubMedSession())
    assert any(x["source"] == "PubMed" and x["type"] == "retraction_notice" for x in result["signals"])
    assert result["status"] == "UPDATE_SIGNAL_FOUND_REQUIRES_PUBLISHER_CONFIRMATION"


def test_hierarchical_map_retains_extracted_page_text_for_project_persistence(tmp_path):
    pdf=tmp_path/"persist.pdf"
    make_pdf(pdf,["The trial reported improved outcomes after the intervention."])
    result=map_document(pdf,"trial intervention outcomes",ocr_if_needed=False)
    assert result["pages"][0]["text"]
    assert result["pages"][0]["characters"] == len(result["pages"][0]["text"])


def test_workspace_persists_multi_document_report_and_source_pdf(tmp_path):
    from sycophancy_search.workspace_store import WorkspaceStore
    pdf=tmp_path/"source.pdf"
    make_pdf(pdf,["The trial reported improved outcomes after the intervention."])
    mapped=map_reduce_documents([pdf],"trial intervention outcomes",ocr_if_needed=False)
    store=WorkspaceStore(tmp_path/"workspace")
    project=store.create_project("Evidence persistence")
    page=mapped["documents"][0]["pages"]
    extraction={"page_count":mapped["documents"][0]["page_count"],"characters_extracted":mapped["documents"][0]["characters_extracted"],
        "pages":page,"full_text":"\n".join(x["text"] for x in page),"ocr_pages":[],"ocr_errors":[]}
    source=store.save_document(project["id"],pdf.name,pdf.read_bytes(),extraction,mapped["documents"][0]["evidence_chunks"])
    report=store.add_artifact(project["id"],"multi_document_evidence_report","trial intervention outcomes",
        {**mapped,"persisted_documents":[{"artifact_id":source["id"]}],"review_status":"not_reviewed"},source_refs=[mapped["documents"][0]["sha256"]])
    saved=store.get_project(project["id"])
    assert {x["id"] for x in saved["artifacts"]} == {source["id"],report["id"]}
    source_saved=next(x for x in saved["artifacts"] if x["id"]==source["id"])
    assert "improved outcomes" in source_saved["payload"]["full_text"]
    report_saved=next(x for x in saved["artifacts"] if x["id"]==report["id"])
    assert report_saved["payload"]["evidence_register"]


def test_default_access_resolver_uses_managed_egress(monkeypatch):
    from sycophancy_search import secure_egress
    response=FakeResponse({"results":[]})
    calls=[]
    def managed(url, **kwargs):
        calls.append((url,kwargs)); return response
    monkeypatch.setattr(secure_egress,"managed_get",managed)
    from sycophancy_search.access_resolver import _get_json
    assert _get_json("https://api.openalex.org/works") == {"results":[]}
    assert calls[0][1]["allowed_hosts"] == {"api.openalex.org","api.crossref.org","www.ebi.ac.uk","api.unpaywall.org"}
    assert response.closed


def test_default_currency_lookup_uses_managed_egress(monkeypatch):
    from sycophancy_search import secure_egress
    calls=[]; response=FakeResponse({"message":{}})
    def managed(url, **kwargs):
        calls.append((url,kwargs)); return response
    monkeypatch.setattr(secure_egress,"managed_get",managed)
    from sycophancy_search.research_currency import _get
    assert _get("https://api.crossref.org/works/10.1234/abc",timeout=7).json() == {"message":{}}
    assert calls[0][1]["allowed_hosts"] == {"api.crossref.org","api.openalex.org","eutils.ncbi.nlm.nih.gov"}
    assert calls[0][1]["timeout"] == 7


def test_access_error_does_not_echo_unpaywall_email():
    class FailingUnpaywall(AccessSession):
        def get(self,url,**kwargs):
            if "api.unpaywall.org" in url:
                raise RuntimeError("request URL contained researcher@example.org")
            return super().get(url,**kwargs)
    result=resolve_paper_access({"doi":"10.1234/abc"},email="researcher@example.org",session=FailingUnpaywall())
    assert "researcher@example.org" not in repr(result["errors"])


def test_map_document_marks_truncated_quote_with_exact_page_offsets(tmp_path):
    from hashlib import sha256

    pdf = tmp_path / "long-passage.pdf"
    long_passage = (
        "The intervention improved outcomes across the measured treatment groups "
        "and the prespecified follow-up period " * 4
    )
    from textwrap import wrap

    # ReportLab drawString does not wrap text; keep each rendered line inside
    # the page so the fixture tests passage truncation rather than PDF clipping.
    make_pdf(pdf, wrap(long_passage, width=70))
    result = map_document(
        pdf, "intervention outcomes", ocr_if_needed=False, context_chars=100
    )
    passage = result["candidate_passages"][0]
    page_text = result["pages"][0]["text"]

    assert len(page_text) > 100
    assert passage["quote_truncated"] is True
    assert len(passage["quote"]) == 100
    assert page_text[passage["quote_start_char"]:passage["quote_end_char"]] == passage["quote"]
    assert passage["page_text_sha256"] == sha256(page_text.encode("utf-8")).hexdigest()


def test_model_synthesis_preserves_verified_page_text_offsets():
    import hashlib
    from sycophancy_search.hierarchical_evidence import synthesize_evidence_with_model

    page_text = "The trial reported a supported finding after follow-up."
    document_sha256 = "a" * 64
    page_text_sha256 = hashlib.sha256(page_text.encode("utf-8")).hexdigest()

    class FakeClient:
        def complete_json(self, system, payload):
            return {
                "observations": [{
                    "statement": "The source reports a supported finding.",
                    "interpretation_type": "supporting",
                    "evidence": [{"evidence_id": "E1", "quote": "supported finding"}],
                }],
                "unresolved_questions": [],
            }

    mapped = {
        "query": "trial finding",
        "documents": [{
            "document": "paper.pdf",
            "sha256": document_sha256,
            "pages": [{
                "page": 2,
                "text": page_text,
                "text_sha256": page_text_sha256,
            }],
        }],
        "evidence_register": [{
            "evidence_id": "E1",
            "document": "paper.pdf",
            "document_sha256": document_sha256,
            "page": 2,
            "quote": page_text,
            "page_text_sha256": page_text_sha256,
            "quote_start_char": 0,
            "quote_end_char": len(page_text),
            "quote_offset_unit": "unicode_code_points",
            "quote_truncated": False,
        }],
    }

    result = synthesize_evidence_with_model(FakeClient(), mapped)
    reference = result["observations"][0]["evidence"][0]
    assert reference["passage_provenance_status"] == "verified_page_text_sha256_and_offsets"
    assert page_text[reference["quote_start_char"]:reference["quote_end_char"]] == reference["quote"]
    assert reference["quote"] == "supported finding"


def test_model_synthesis_rejects_mismatched_page_text_offsets_before_model_call():
    import hashlib
    from sycophancy_search.hierarchical_evidence import synthesize_evidence_with_model

    page_text = "The trial reported a supported finding."
    document_sha256 = "b" * 64
    page_text_sha256 = hashlib.sha256(page_text.encode("utf-8")).hexdigest()

    class NeverCalledClient:
        def complete_json(self, system, payload):
            raise AssertionError("Unverified evidence must not be sent to the model")

    mapped = {
        "query": "trial finding",
        "documents": [{
            "document": "paper.pdf",
            "sha256": document_sha256,
            "pages": [{
                "page": 1,
                "text": page_text,
                "text_sha256": page_text_sha256,
            }],
        }],
        "evidence_register": [{
            "evidence_id": "E1",
            "document": "paper.pdf",
            "document_sha256": document_sha256,
            "page": 1,
            "quote": page_text,
            "page_text_sha256": page_text_sha256,
            "quote_start_char": 1,
            "quote_end_char": len(page_text),
            "quote_offset_unit": "unicode_code_points",
        }],
    }

    with pytest.raises(ValueError, match="No candidate evidence with verifiable page provenance"):
        synthesize_evidence_with_model(NeverCalledClient(), mapped)
