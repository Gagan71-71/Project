import tempfile
import pytest
from sycophancy_search.citation_intelligence import extract_citation_contexts, adjudicate_claim, retraction_signals
from sycophancy_search.research_map import ResearchMapStore, ResearchMapService

def test_citation_context_extraction_and_candidate_classification():
    text="Prior work supports this conclusion (Smith et al., 2021). Other work, however, contradicts it [12]."
    rows=extract_citation_contexts(text)
    assert len(rows)==2
    assert rows[0]["context_type"] in {"supporting_language_candidate","contrasting_language_candidate","mentioning_language_candidate","unclassified_candidate"}
    assert rows[0]["interpretation"]=="heuristic_candidate_not_adjudicated"

def test_claim_adjudication_abstains_without_model():
    out=adjudicate_claim("The intervention works",[{"evidence_id":"E1","text":"The trial reported a positive result."}])
    assert out["verdict"]=="insufficient_evidence"
    assert out["evidence"][0]["evidence_id"]=="E1"

def test_claim_adjudication_rejects_unknown_evidence_ids():
    with pytest.raises(ValueError):
        adjudicate_claim("claim",[{"evidence_id":"E1","text":"evidence"}],lambda c,e:{"verdict":"supported","evidence_ids":["E2"]})

def test_retraction_signal_detection():
    out=retraction_signals({"update-to":[{"type":"retraction","DOI":"10.1234/x"}]},{})
    assert out["status"]=="retraction_signal_found"

def test_map_nested_PRI_import_and_reparent():
    with tempfile.TemporaryDirectory() as d:
        svc=ResearchMapService(ResearchMapStore(d))
        m=svc.create_from_saved_paper({"title":"Root paper","doi":"10.1/root"})
        a=svc.add_pri_results(m.id,m.root_node_id,{"recommendations":[{"label":"Mechanisms"}]})[0]
        b=svc.add_nested_exploration(m.id,a.id,"Repeated pushback")
        c=svc.add_pri_results(m.id,b.id,{"directions":[{"question":"What changes model stance?"}]})[0]
        assert svc.store.get(m.id).nodes[c.id].title=="What changes model stance?"
        with pytest.raises(ValueError): svc.move_node(m.id,a.id,c.id)
        assert svc.export(m.id)["root_node_id"]==m.root_node_id
