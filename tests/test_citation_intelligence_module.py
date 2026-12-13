from sycophancy_search.citation_intelligence import extract_citation_contexts, adjudicate_claim, retraction_signals

def test_extract_citation_contexts_with_explicit_markers():
    text='Prior work supports this claim [12]. A separate point follows.'
    out=extract_citation_contexts(text, identifiers=['[12]'])
    assert len(out)==1 and 'supports this claim' in out[0]['context']

def test_extract_citation_contexts_auto_detects_author_year():
    out=extract_citation_contexts('This aligns with prior work (Smith et al., 2022) and other findings.')
    assert out and out[0]['marker']=='(Smith et al., 2022)'

def test_claim_adjudication_abstains_without_verifier():
    out=adjudicate_claim('Claim', [{'evidence_id':'E1','text':'Related topic only.'}])
    assert out['verdict']=='insufficient_evidence'
    assert 'No model adjudicator' in out['reason']

def test_retraction_signal_detects_crossref_update_to():
    out=retraction_signals({'update-to':[{'type':'retraction','DOI':'10.1234/retract'}]}, {})
    assert out['status']=='retraction_signal_found'

def test_no_retraction_signal_is_not_reported_as_clearance():
    out=retraction_signals({'title':['A paper']}, {'is_retracted':False})
    assert out['status']=='no_signal_in_supplied_metadata'
    assert 'No signal does not establish' in out['disclaimer']
