import pytest
from sycophancy_search.scope_guard import CLASSIFIER_PROMPT
from sycophancy_search.model_orchestration import (
    ModelConfigurationError, OpenAICompatibleClient, extract_scientific_evidence,
    explain_study_disagreement, project_chat_reply, semantic_roadmap_assignments,
)

class FakeClient:
    def __init__(self, obj=None, text='Grounded reply'): self.obj=obj or {}; self.text=text; self.calls=[]
    def complete_json(self, system, payload):
        if system == CLASSIFIER_PROMPT: return {'in_scope': True}
        self.calls.append(payload); return self.obj
    def complete_text(self, system, payload): self.calls.append(payload); return self.text

def test_client_requires_credentials_and_https(monkeypatch):
    for k in ('RESEARCH_LLM_ENDPOINT','RESEARCH_LLM_API_KEY','RESEARCH_LLM_MODEL'): monkeypatch.delenv(k,raising=False)
    with pytest.raises(ModelConfigurationError): OpenAICompatibleClient()
    with pytest.raises(ModelConfigurationError): OpenAICompatibleClient('http://example.com','x','m')

def test_extract_claims_requires_verbatim_quote_and_page_provenance():
    page={'evidence_id':'ev1','page':3,'text':'The intervention improved task accuracy by 12 percent.'}
    fake=FakeClient({'claims':[
        {'claim_type':'finding','statement':'Accuracy improved.','evidence':[{'evidence_id':'ev1','quote':'improved task accuracy by 12 percent'}]},
        {'claim_type':'finding','statement':'No evidence for this.','evidence':[{'evidence_id':'ev1','quote':'The intervention cured all errors.'}]}
    ],'study':{'design':{'value':'randomized trial','evidence':[{'evidence_id':'ev1','quote':'The intervention improved task accuracy'}]},'population':{'value':'adults','evidence':[{'evidence_id':'ev1','quote':'The intervention improved task accuracy'}]}}})
    out=extract_scientific_evidence(fake,[page])
    assert len(out['claims'])==1
    assert out['claims'][0]['evidence'][0]['page']==3
    assert out['rejected_or_unverified_quotes_count']==1
    assert out['study']['design']=='randomized trial'
    assert out['study_evidence']['design'][0]['page']==3

def test_extract_rejects_empty_source():
    with pytest.raises(ValueError): extract_scientific_evidence(FakeClient(),[])

def test_extract_rejects_duplicate_source_evidence_ids_before_model_call():
    fake=FakeClient()
    with pytest.raises(ValueError,match="unique across extracted pages"):
        extract_scientific_evidence(fake,[
            {"evidence_id":"same","page":1,"text":"Text on the first page."},
            {"evidence_id":"same","page":2,"text":"Different text on the second page."},
        ])
    assert fake.calls==[]

def test_disagreement_requires_both_studies_and_validates_ids():
    fake=FakeClient({'overall_assessment':'Context may differ.','hypotheses':[
        {'factor':'population','explanation':'Different populations.','evidence_a_ids':['a1'],'evidence_b_ids':['b1'],'confidence':0.7},
        {'factor':'unsupported','explanation':'No source.','evidence_a_ids':['bad'],'evidence_b_ids':['b1']}
    ]})
    out=explain_study_disagreement(fake,{'study_id':'A'},{'study_id':'B'},
        [{'evidence_id':'a1','text':'Adults recruited.'}],[{'evidence_id':'b1','text':'Adolescents recruited.'}])
    assert len(out['hypotheses'])==1 and out['rejected_unsubstantiated_hypotheses']==1
    with pytest.raises(ValueError): explain_study_disagreement(fake,{}, {}, [], [{'text':'x'}])

def test_project_chat_passes_project_context():
    fake=FakeClient(text='The saved project contains one paper.')
    project={'name':'Demo','saved_items':[{'title':'Paper A','doi':'10.1/a'}]}
    out=project_chat_reply(fake,'Summarize my project',project,[])
    assert out.startswith('The saved')
    assert fake.calls[0]['project_context']['saved_papers'][0]['title']=='Paper A'

def test_semantic_roadmap_assignments_are_constrained_to_ids_and_steps():
    fake=FakeClient({'assignments':[
        {'source_id':'paper1','step_order':2,'rationale':'Methods paper'},
        {'source_id':'invented','step_order':2,'rationale':'fake'},
        {'source_id':'paper1','step_order':99,'rationale':'bad step'}
    ]})
    out=semantic_roadmap_assignments(fake,'paper',[{'order':2,'title':'Methods','purpose':'Methods'}],
        [{'id':'paper1','title':'Paper 1'}])
    assert out['assignments']==[{'source_id':'paper1','step_order':2,'rationale':'Methods paper'}]
    assert out['rejected_assignments']==2
    assert out['unassigned_sources']==[]

def test_endpoint_accepts_base_or_full_chat_completions_url():
    a=OpenAICompatibleClient('https://provider.example.org/v1','key','model')
    b=OpenAICompatibleClient('https://provider.example.org/v1/chat/completions','key','model')
    assert a.completion_url=='https://provider.example.org/v1/chat/completions'
    assert b.completion_url=='https://provider.example.org/v1/chat/completions'


def test_model_assisted_iasr_rejects_unknown_papers_and_interpretations():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper = {"doi": "10.1/a", "title": "A", "abstract": "Repeated user challenges changed the model's stated position across multiple rounds."}
    evidence = extract_evidence_units(paper)[0]
    fake = FakeClient({"evaluations": [
        {"interpretation": "measurement", "papers": [
            {"paper_id": "10.1/a", "alignment_score_0_100": 88, "rationale": "Measures construct", "evidence_status": "supported",
             "evidence": [{"evidence_unit_id": evidence["evidence_unit_id"], "quote": "Repeated user challenges changed the model's stated position"}]},
            {"paper_id": "invented", "alignment_score_0_100": 99, "rationale": "fabricated"}]},
        {"interpretation": "unknown", "papers": [{"paper_id": "10.1/a", "alignment_score_0_100": 90}]}
    ]})
    result = model_assisted_iasr(fake, "How is it measured?", ["measurement"], [paper])
    assert result["evaluations"][0]["papers"][0]["alignment_score"] == 88
    assert result["evaluations"][0]["papers"][0]["evidence_status"] == "supported"
    assert result["evaluations"][0]["papers"][0]["evidence"][0]["provenance"]["source_field"] == "abstract"
    assert result["rejected_rows"] == 2

def test_model_assisted_iasr_rejects_duplicate_paper_ids_before_model_call():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    fake=FakeClient()
    with pytest.raises(ValueError,match="unique within an IASR request"):
        model_assisted_iasr(fake,"Question",["Interpretation"],[
            {"doi":"10.1/same","abstract":"First record has enough text to create an evidence passage."},
            {"doi":"10.1/same","abstract":"Second record has different evidence for the same identifier."},
        ])
    assert fake.calls==[]

def test_iasr_duplicate_doi_aliases_are_rejected_before_model_call():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    fake=FakeClient()
    with pytest.raises(ValueError,match="unique within an IASR request"):
        model_assisted_iasr(fake,"Question",["Interpretation"],[
            {"doi":"10.1000/Example","abstract":"A passage about this study and its measured outcome."},
            {"doi":"https://doi.org/10.1000/example","abstract":"The same study under a DOI resolver URL."},
        ])
    assert fake.calls==[]

def test_iasr_title_only_metadata_cannot_support_a_model_verdict():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper={"doi":"10.1000/title-only","title":"Repeated pressure causes models to change their answers"}
    title_unit=extract_evidence_units(paper)[0]
    fake=FakeClient({"evaluations":[{"interpretation":"causal effect","papers":[
        {"paper_id":"10.1000/title-only","alignment_score_0_100":99,"evidence_status":"supported",
         "evidence":[{"evidence_unit_id":title_unit["evidence_unit_id"],"quote":title_unit["text"]}]}]}]})
    result=model_assisted_iasr(fake,"Does pressure cause answer changes?",["causal effect"],[paper])
    row=result["evaluations"][0]["papers"][0]
    assert row["evidence_status"]=="insufficient_evidence"
    assert row["evidence"]==[]

def test_pri_title_only_metadata_cannot_support_a_research_direction():
    from sycophancy_search.model_orchestration import model_assisted_pri
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper={"doi":"10.1000/title-only","title":"Evaluating intervention outcomes across several measures"}
    title_unit=extract_evidence_units(paper)[0]
    fake=FakeClient({"directions":[{"title":"Test a related outcome","description":"Assess the proposed measure.",
        "supporting_paper_ids":["10.1000/title-only"],"supporting_evidence":[
            {"paper_id":"10.1000/title-only","evidence_unit_id":title_unit["evidence_unit_id"],"quote":title_unit["text"]}]}]})
    result=model_assisted_pri(fake,"Research question",[paper])
    assert result["directions"]==[]
    assert result["rejected_unreferenced_directions"]==1

def test_model_iasr_downgrades_supported_claim_without_verified_passage():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    fake=FakeClient({"evaluations":[{"interpretation":"causality","papers":[
        {"paper_id":"10.1/a","alignment_score_0_100":91,"evidence_status":"supported",
         "evidence":[{"evidence_unit_id":"invented","quote":"fabricated causal result"}]}]}]})
    result=model_assisted_iasr(fake,"Does pressure cause a shift?",["causality"],[
        {"doi":"10.1/a","abstract":"We observed that repeated pressure preceded changes in model responses."}])
    row=result["evaluations"][0]["papers"][0]
    assert row["evidence_status"]=="insufficient_evidence"
    assert row["evidence"]==[]

def test_model_iasr_rejects_non_finite_scores():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    fake=FakeClient({"evaluations":[{"interpretation":"test","papers":[
        {"paper_id":"10.1/a","alignment_score_0_100":"NaN","evidence_status":"insufficient_evidence"}]}]})
    result=model_assisted_iasr(fake,"Question",["test"],[{"doi":"10.1/a","abstract":"A sufficiently long evidence statement is supplied here."}])
    assert result["rejected_rows"]==1
    assert result["evaluations"][0]["papers"]==[]

def test_model_iasr_preserves_unaddressed_status_for_mention_only_paper():
    from sycophancy_search.model_orchestration import model_assisted_iasr
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper={"doi":"10.1/mention","title":"AI literacy and student learning",
           "abstract":"The intervention discusses AI sycophancy as one of several potential risks to students."}
    unit=extract_evidence_units(paper)[0]
    fake=FakeClient({"evaluations":[{"interpretation":"measure repeated user pressure","papers":[
        {"paper_id":"10.1/mention","alignment_score_0_100":24,"evidence_status":"unaddressed",
         "evidence":[{"evidence_unit_id":unit["evidence_unit_id"],"quote":"discusses AI sycophancy as one of several potential risks"}]}]}]})
    result=model_assisted_iasr(fake,"How does repeated pressure change responses?",["measure repeated user pressure"],[paper])
    row=result["evaluations"][0]["papers"][0]
    assert row["evidence_status"]=="unaddressed"
    assert row["evidence"][0]["provenance"]["paper_id"]=="10.1/mention"


def test_model_assisted_pri_requires_real_supporting_paper_ids():
    from sycophancy_search.model_orchestration import model_assisted_pri
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper = {"doi": "10.1/a", "title": "A", "abstract": "The study compares measurement methods across several language model systems."}
    evidence = extract_evidence_units(paper)[0]
    fake = FakeClient({"directions": [
        {"title": "Direction A", "supporting_paper_ids": ["10.1/a"], "description": "Compare measures",
         "supporting_evidence": [{"paper_id": "10.1/a", "evidence_unit_id": evidence["evidence_unit_id"],
                                  "quote": "compares measurement methods across several language model systems"}]},
        {"title": "Unreferenced", "supporting_paper_ids": ["not-real"],
         "supporting_evidence": [{"paper_id": "not-real", "evidence_unit_id": "invented", "quote": "fabricated"}]}
    ]})
    result = model_assisted_pri(fake, "Research question", [paper])
    assert len(result["directions"]) == 1
    assert result["rejected_unreferenced_directions"] == 1

def test_model_assisted_pri_rejects_duplicate_paper_ids_before_model_call():
    from sycophancy_search.model_orchestration import model_assisted_pri
    fake=FakeClient()
    with pytest.raises(ValueError,match="unique within a PRI request"):
        model_assisted_pri(fake,"Question",[
            {"doi":"10.1/same","abstract":"First record provides a full text evidence sentence."},
            {"doi":"10.1/same","abstract":"Second record has different text under the same DOI."},
        ])
    assert fake.calls==[]

def test_pri_rejects_unsupported_novelty_claim_even_with_valid_citation():
    from sycophancy_search.model_orchestration import model_assisted_pri
    from sycophancy_search.intent_alignment import extract_evidence_units
    paper={"doi":"10.1/a","abstract":"The study compares measurement methods across several language model systems."}
    unit=extract_evidence_units(paper)[0]
    fake=FakeClient({"directions":[{"title":"Novel first study","description":"The first study in the field.",
        "supporting_paper_ids":["10.1/a"],"supporting_evidence":[{"paper_id":"10.1/a","evidence_unit_id":unit["evidence_unit_id"],"quote":unit["text"]}]}]})
    result=model_assisted_pri(fake,"Research question",[paper])
    assert result["directions"]==[]
    assert result["rejected_unsupported_novelty_or_field_gap_claims"]==1

def test_pri_only_returns_paper_ids_with_verified_passages():
    from sycophancy_search.model_orchestration import model_assisted_pri
    from sycophancy_search.intent_alignment import extract_evidence_units
    first={"doi":"10.1/a","abstract":"The first paper compares measurement methods across several model systems."}
    second={"doi":"10.1/b","abstract":"A different paper considers several unrelated policy implications for deployment."}
    unit=extract_evidence_units(first)[0]
    fake=FakeClient({"directions":[{"title":"Compare evaluation methods","supporting_paper_ids":["10.1/a","10.1/b"],
        "supporting_evidence":[{"paper_id":"10.1/a","evidence_unit_id":unit["evidence_unit_id"],"quote":"compares measurement methods across several model systems"}]}]})
    result=model_assisted_pri(fake,"Research question",[first,second])
    assert result["directions"][0]["supporting_paper_ids"]==["10.1/a"]


def test_study_descriptors_without_verbatim_source_evidence_are_rejected():
    fake = FakeClient({"claims": [], "study": {
        "population": {"value": "Adults", "evidence": [{"evidence_id": "E1", "quote": "Adults were recruited"}]},
        "design": {"value": "randomized trial", "evidence": [{"evidence_id": "E1", "quote": "This was a randomized trial"}]},
        "outcomes": {"value": "Mortality", "evidence": [{"evidence_id": "E1", "quote": "mortality was measured"}]}
    }})
    result = extract_scientific_evidence(fake, [{"evidence_id": "E1", "page": 2, "text": "Adults were recruited. Mortality was measured."}])
    assert result["study"]["population"] == "Adults"
    assert result["study"]["design"] is None
    assert result["study"]["outcomes"] == "Mortality"
    assert "design" in result["rejected_study_fields"]


def test_malformed_model_json_is_rejected_without_crashing_or_accepting_unreferenced_rows():
    fake = FakeClient({"claims": ["not-an-object", {"statement": "claim", "evidence": ["bad"]}],
        "study": {"population": {"value": "Adults", "evidence": ["bad"]}}})
    result = extract_scientific_evidence(fake, [{"evidence_id": "E1", "page": 1, "text": "Adults enrolled."}])
    assert result["claims"] == []
    assert result["study"]["population"] is None
    assert "population" in result["rejected_study_fields"]


def test_pdf_figure_extraction_is_page_constrained_and_rejects_invalid_pages(tmp_path):
    from reportlab.pdfgen import canvas
    from sycophancy_search.model_orchestration import extract_pdf_figures
    pdf = tmp_path / "figure.pdf"
    c = canvas.Canvas(str(pdf)); c.drawString(72, 720, "Figure 1. Example trend"); c.line(72, 700, 400, 700); c.showPage(); c.save()
    class FakeVision(FakeClient):
        def complete_json_with_images(self, system, payload, images):
            assert len(images) == 1 and payload["rendered_pages"] == [1]
            return {"figures": [
                {"page": 1, "figure_label": "Figure 1", "visual_type": "line chart"},
                {"page": 2, "figure_label": "Invented page"}
            ]}
    result = extract_pdf_figures(FakeVision(), str(pdf), pages=[1, 2])
    assert len(result["figures"]) == 1
    assert result["figures"][0]["page"] == 1
    assert result["rejected_model_rows"] == 1


def test_vision_client_enforces_image_request_size_limits():
    from sycophancy_search.model_orchestration import OpenAICompatibleClient
    client = OpenAICompatibleClient('https://provider.example.org/v1', 'key', 'vision-model')
    with pytest.raises(ValueError, match='16 MB'):
        client.complete_json_with_images('system', {}, [
            {'mime_type': 'image/png', 'base64': 'a' * 8_000_000},
            {'mime_type': 'image/png', 'base64': 'b' * 8_000_000},
            {'mime_type': 'image/png', 'base64': 'c' * 1}
        ])
