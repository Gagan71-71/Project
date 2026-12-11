import json
from sycophancy_search.citation_graph import build_citation_graph, CitationGraphStore


def sample():
    return [
        {"title":"A", "openalex_id":"https://openalex.org/W1", "doi":"10.1/a", "referenced_works":["https://openalex.org/W2","https://openalex.org/W3"]},
        {"title":"B", "openalex_id":"https://openalex.org/W2", "doi":"10.1/b", "referenced_works":["https://openalex.org/W4"]},
        {"title":"C", "openalex_id":"https://openalex.org/W3", "doi":"10.1/c", "referenced_works":["https://openalex.org/W4"]},
        {"title":"D", "openalex_id":"https://openalex.org/W4", "doi":"10.1/d", "referenced_works":[]},
    ]


def test_directed_citation_edges_are_citing_to_cited():
    g=build_citation_graph(sample())
    assert { (e['source'].rsplit('/',1)[-1],e['target'].rsplit('/',1)[-1]) for e in g['edges'] } == {('W1','W2'),('W1','W3'),('W2','W4'),('W3','W4')}


def test_cocitation_detects_shared_citer():
    g=build_citation_graph(sample())
    assert any(x['paper_a'].endswith('W2') and x['paper_b'].endswith('W3') and x['shared_citers']==1 for x in g['co_citation'])


def test_bibliographic_coupling_detects_shared_references():
    g=build_citation_graph(sample())
    assert any(x['paper_a'].endswith('W2') and x['paper_b'].endswith('W3') and x['shared_references']==1 for x in g['bibliographic_coupling'])


def test_unknown_external_reference_not_fabricated_as_node():
    rows=sample(); rows[0]['referenced_works'].append('https://openalex.org/W999')
    g=build_citation_graph(rows)
    assert len(g['nodes'])==4
    assert g['diagnostics']['external_references_not_in_graph']==1


def test_doi_fallback_links_reference_alias():
    rows=[{"title":"A","doi":"10.1/a","referenced_works":["https://openalex.org/W2"]},
          {"title":"B","openalex_id":"W2","doi":"10.1/b"}]
    g=build_citation_graph(rows)
    assert len(g['edges'])==1


def test_empty_graph_is_well_formed():
    g=build_citation_graph([])
    assert g['nodes']==[] and g['edges']==[]
    assert g['diagnostics']['reference_list_coverage']==0


def test_graph_snapshot_round_trip(tmp_path):
    store=CitationGraphStore(tmp_path/'graphs.sqlite3')
    graph=build_citation_graph(sample())
    store.save('test_snapshot',graph)
    assert store.load('test_snapshot')==graph
    assert store.list_snapshots()[0]['snapshot_id']=='test_snapshot'


def test_citation_metrics_do_not_modify_relevance_fields():
    rows=sample(); rows[0]['relevance_score']=0.93; rows[0]['relevance_band']='direct'
    before=json.dumps(rows,sort_keys=True)
    build_citation_graph(rows)
    assert json.dumps(rows,sort_keys=True)==before


def test_duplicate_records_collapse_to_one_node():
    rows=sample()+[dict(sample()[0])]
    g=build_citation_graph(rows)
    assert len(g['nodes'])==4
    assert g['diagnostics']['input_records']==5


def test_graph_reports_missing_reference_coverage():
    rows=sample(); rows[-1].pop('referenced_works')
    g=build_citation_graph(rows)
    assert g['diagnostics']['papers_with_reference_lists']==3
    assert g['diagnostics']['reference_list_coverage']==0.75


def test_duplicate_reference_entries_do_not_inflate_or_deflate_coverage():
    rows = sample()
    rows[0]["referenced_works"] = ["https://openalex.org/W2", "https://openalex.org/W2", "https://openalex.org/W3"]
    graph = build_citation_graph(rows)
    assert graph["diagnostics"]["total_reference_entries_observed"] == 4
    assert graph["diagnostics"]["citation_edges_in_corpus"] == 4
    assert graph["diagnostics"]["in_corpus_reference_coverage"] == 1.0


def test_duplicate_paper_records_do_not_inflate_reference_list_coverage():
    rows = sample() + [dict(sample()[0])]
    graph = build_citation_graph(rows)
    assert graph["diagnostics"]["unique_nodes"] == 4
    assert graph["diagnostics"]["papers_with_reference_lists"] == 3
    assert graph["diagnostics"]["reference_list_coverage"] == 0.75


def test_self_citation_is_not_misreported_as_external_reference():
    rows = [{"title":"A", "openalex_id":"W1", "referenced_works":["https://openalex.org/W1"]}]
    graph = build_citation_graph(rows)
    assert graph["edges"] == []
    assert graph["diagnostics"]["self_citation_entries"] == 1
    assert graph["diagnostics"]["unresolved_external_reference_entries"] == 0
    assert graph["diagnostics"]["in_corpus_reference_coverage"] == 1.0


def test_doi_alias_normalizes_http_and_https_forms():
    rows = [
        {"title":"A", "doi":"10.1234/a", "references":["http://dx.doi.org/10.1234/b"]},
        {"title":"B", "doi":"https://doi.org/10.1234/b"},
    ]
    graph = build_citation_graph(rows)
    assert len(graph["edges"]) == 1


def test_reference_objects_and_single_string_are_supported():
    rows = [
        {"title":"A", "openalex_id":"W1", "references":{"ids":[{"id":"W2"}]}},
        {"title":"B", "openalex_id":"W2"},
    ]
    assert len(build_citation_graph(rows)["edges"]) == 1
    rows[0]["references"] = "W2"
    assert len(build_citation_graph(rows)["edges"]) == 1


def test_arbitrary_identifier_is_not_fabricated_into_openalex_work_id():
    from sycophancy_search.citation_graph import paper_key
    assert paper_key({"id":"not-a-work-id"}) == ""
    assert paper_key({"id":"W123"}) == "https://openalex.org/W123"


def test_bibliographic_coupling_counts_multiple_shared_references_exactly():
    rows = [
        {"title":"A", "openalex_id":"W1", "referenced_works":["W3", "W4"]},
        {"title":"B", "openalex_id":"W2", "referenced_works":["W3", "W4"]},
        {"title":"C", "openalex_id":"W3"},
        {"title":"D", "openalex_id":"W4"},
    ]
    graph = build_citation_graph(rows)
    pair = next(x for x in graph["bibliographic_coupling"] if x["paper_a"].endswith("W1") and x["paper_b"].endswith("W2"))
    assert pair["shared_references"] == 2


def test_graph_schema_version_reflects_explicit_reference_diagnostics():
    graph = build_citation_graph(sample())
    assert graph["schema_version"] == "1.1"
    assert "unresolved_external_reference_entries" in graph["diagnostics"]
    assert "self_citation_entries" in graph["diagnostics"]
