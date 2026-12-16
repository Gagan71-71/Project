"""IASR atomic relationships: exact-identifier links, claim stances, abstention and guards."""
import json

import pytest

from sycophancy_search.facet_reasoning import (DEFAULT_ALTERNATIVE_EXPLANATIONS, AtomicRelationship, ClaimSpec,
                                               EvidenceRef, EvidenceStatement, Reason, SCOPE_DATASET_CONTENTS,
                                               assess_claim_relationship, build_cross_facet_relationships,
                                               causal_direction_from_statement, facet_reasoning_report)
from sycophancy_search.unified_research_item import UnifiedResearchItem


def rec(facet, title="Record", **fields):
    return UnifiedResearchItem.from_native({"title": title, **fields}, facet=facet, provider="fixture")


def links(items, relation=None):
    report = build_cross_facet_relationships(items)
    return [r for r in report.relationships if relation is None or r.relation == relation], report


ARTICLE = dict(doi="10.1000/art.1", publication_date="2021-06-01",
               abstract="In 120 adults, metformin reduces HbA1c compared with placebo.")


def test_cites_from_crossref_reference_with_temporal_check():
    cited = rec("articles", "Older", doi="10.1000/old", publication_date="2015-01-01")
    citing = rec("articles", "Newer", **ARTICLE, reference=[{"key": "r1", "DOI": "10.1000/OLD"}])
    (rel,), _ = links([cited, citing], "cites")
    assert (rel.source_record_id, rel.target_record_id) == (citing.record_id, cited.record_id)
    assert rel.basis == "source_declared" and rel.direction == "directed"
    assert rel.evidence[0].value == "10.1000/OLD"  # verbatim as the record states it
    assert rel.temporal.status == "consistent"


def test_cites_temporal_violation_is_flagged_not_hidden():
    future = rec("articles", "Future", doi="10.1000/future", publication_date="2030-01-01")
    citing = rec("articles", "Citing", **ARTICLE, reference=[{"DOI": "10.1000/future"}])
    (rel,), _ = links([future, citing], "cites")
    assert rel.temporal.status == "violation"
    assert "temporal_conflict" in {r.code for r in rel.reasons}


def test_uses_dataset_and_describes_same_work_by_exact_identifier():
    dataset = rec("datasets", "Cohort data", dataset_doi="10.5061/dryad.c1", provider="DataCite")
    zenodo_copy = UnifiedResearchItem.from_native({"title": "Cohort data (copy)", "dataset_doi": "10.5061/DRYAD.C1"},
                                                  facet="datasets", provider="Zenodo")
    article = rec("articles", "Analysis", **ARTICLE, extension={"dataset_identifiers": ["https://doi.org/10.5061/dryad.c1"]})
    rels, _ = links([dataset, zenodo_copy, article])
    uses = [r for r in rels if r.relation == "uses_dataset"]
    assert {(r.source_record_id, r.target_record_id) for r in uses} == {
        (article.record_id, dataset.record_id), (article.record_id, zenodo_copy.record_id)}
    same = [r for r in rels if r.relation == "describes_same_work"]
    assert len(same) == 1 and same[0].direction == "symmetric"
    assert same[0].confidence == "exact_identifier_match"


def test_published_in_only_by_valid_issn_never_by_venue_name():
    journal = rec("journals", "Nature", identifiers={"issn_print": "0028-0836"})
    by_issn = rec("articles", "A", doi="10.1000/n1", ISSN=["0028-0836"], venue="Nature")
    by_name = rec("articles", "B", doi="10.1000/n2", venue="Nature")
    rels, _ = links([journal, by_issn, by_name], "published_in")
    assert [(r.source_record_id, r.target_record_id) for r in rels] == [(by_issn.record_id, journal.record_id)]


def test_registers_trial_from_article_metadata_nct():
    registry = rec("primary_sources", "Registered trial", identifiers={"nct_id": "NCT01234567"},
                   record_type="clinical_trial_registry_record",
                   extension={"source_class": "clinical_trial_registry_record"})
    article = rec("articles", "Trial report", **ARTICLE,
                  **{"clinical-trial-number": [{"clinical-trial-number": "nct01234567", "registry": "10.18810/clinical-trials-gov"}]})
    (rel,), _ = links([registry, article], "registers_trial")
    assert (rel.source_record_id, rel.target_record_id) == (registry.record_id, article.record_id)
    assert rel.evidence[0].record_id == article.record_id


def test_claims_priority_to_and_priority_date_violation():
    priority = rec("patents_ip", "Base", patent_number="US9000000B2", application_number="14/123,456",
                   dates={"filed": "2019-05-01"})
    later = rec("patents_ip", "Continuation", patent_number="US9500000B2", dates={"filed": "2018-01-01"},
                extension={"priority_claims": [{"application_number": "14123456"}]})
    (rel,), _ = links([priority, later], "claims_priority_to")
    assert (rel.source_record_id, rel.target_record_id) == (later.record_id, priority.record_id)
    assert rel.temporal.status == "violation"


def test_patent_kind_codes_are_never_merged():
    a1 = rec("patents_ip", "Sensor", patent_number="US20200012345A1", application_number="16/111,222")
    b2 = rec("patents_ip", "Sensor", patent_number="US11000000B2", application_number="16/111,222")
    rels, _ = links([a1, b2])
    assert rels == []  # a shared application number is not the same work


def test_regulates_from_declared_edge_and_facet_constraint_refusal():
    rule = rec("primary_sources", "Final rule", document_id="FR 2021-0001", record_type="regulatory_record",
               extension={"source_class": "regulatory_record"},
               entity_edges=[{"relation": "regulates", "identifier": "10.5061/dryad.c1", "identifier_type": "DOI"}])
    dataset = rec("datasets", "Data", dataset_doi="10.5061/dryad.c1")
    (rel,), _ = links([rule, dataset], "regulates")
    assert rel.source_record_id == rule.record_id
    article = rec("articles", "Paper", doi="10.1000/z",
                  entity_edges=[{"relation": "regulates", "identifier": "10.5061/dryad.c1"}])
    rels, report = links([article, dataset], "regulates")
    assert rels == [] and any("cannot start at a article" in r["reason"] for r in report.refused)


def test_datacite_related_identifiers_map_direction_and_refuse_unmapped():
    article = rec("articles", "Paper", doi="10.1000/p1", publication_date="2020-01-01")
    dataset = rec("datasets", "Data", dataset_doi="10.5061/d1", extension={"related_identifiers": [
        {"relation_type": "IsSupplementTo", "identifier": "10.1000/p1", "identifier_type": "DOI"},
        {"relation_type": "IsCitedBy", "identifier": "https://doi.org/10.1000/p1", "identifier_type": "URL"},
        {"relation_type": "IsDocumentedBy", "identifier": "10.1000/p1", "identifier_type": "DOI"}]})
    rels, report = links([article, dataset])
    got = {(r.relation, r.source_record_id, r.target_record_id) for r in rels}
    assert ("supplements", dataset.record_id, article.record_id) in got
    assert ("cites", article.record_id, dataset.record_id) in got
    assert any("IsDocumentedBy" in r["value"] for r in report.refused)


def test_unresolved_reference_abstains_with_missing_evidence():
    article = rec("articles", "Paper", **ARTICLE, reference=[{"DOI": "10.9999/not.here"}])
    rels, report = links([article])
    assert rels == []
    (gap,) = report.unresolved
    assert gap.abstained and gap.confidence == "abstained" and gap.target_record_id is None
    assert "10.9999/not.here" in gap.missing_evidence[0]


def test_supports_and_contradicts_require_verbatim_quote():
    article = rec("articles", "Trial", **ARTICLE)
    claim = ClaimSpec("c1", "Metformin reduces HbA1c", population="adults", intervention="metformin")
    sup = assess_claim_relationship(article, claim, EvidenceStatement(
        article.record_id, "metformin reduces HbA1c compared with placebo", "supports", population="120 adults"))
    assert sup.relation == "supports" and not sup.abstained and sup.target_claim_id == "c1"
    assert sup.population == "adults" and sup.intervention == "metformin"
    assert sup.evidence[0].field == "summary"
    con = assess_claim_relationship(article, claim, EvidenceStatement(
        article.record_id, "metformin reduces HbA1c", "contradicts"))
    assert con.relation == "contradicts" and not con.abstained


@pytest.mark.parametrize("statement_kwargs, code", [
    (None, "no_statement"),
    (dict(quote="metformin cures diabetes", stance="supports"), "quote_not_found"),
    (dict(quote="Metformin study", stance="supports"), "quote_not_found"),  # title text never counts
    (dict(quote="metformin reduces HbA1c", stance="supports", record_id="other"), "statement_record_mismatch"),
    (dict(quote="metformin reduces HbA1c", stance="supports", population="children"), "population_mismatch"),
])
def test_abstention_names_missing_evidence(statement_kwargs, code):
    article = rec("articles", "Metformin study", **ARTICLE)
    claim = ClaimSpec("c1", "Metformin reduces HbA1c", population="adults")
    statement = None
    if statement_kwargs is not None:
        kwargs = {"record_id": article.record_id, **statement_kwargs}
        statement = EvidenceStatement(**kwargs)
    out = assess_claim_relationship(article, claim, statement)
    assert out.abstained and out.missing_evidence and out.confidence == "abstained"
    assert code in {r.code for r in out.reasons}


def test_temporal_violation_source_cannot_support_later_events():
    article = rec("articles", "Trial", **ARTICLE)
    claim = ClaimSpec("c1", "Metformin reduced HbA1c in the 2024 cohort", event_date="2024-03")
    out = assess_claim_relationship(article, claim, EvidenceStatement(article.record_id, "metformin reduces HbA1c", "supports"))
    assert out.abstained and out.temporal.status == "violation"
    assert "temporal_violation" in {r.code for r in out.reasons}
    earlier = ClaimSpec("c2", "Metformin reduced HbA1c by 2020", event_date="2020")
    ok = assess_claim_relationship(article, earlier, EvidenceStatement(article.record_id, "metformin reduces HbA1c", "supports"))
    assert not ok.abstained and ok.temporal.status == "consistent"


def test_dataset_contents_claim_supported_but_scientific_claim_abstains():
    dataset = rec("datasets", "Cohort", dataset_doi="10.5061/c", summary="The file records HbA1c for 300 adults.")
    contents = ClaimSpec("c", "The dataset records HbA1c", scope=SCOPE_DATASET_CONTENTS)
    stmt = EvidenceStatement(dataset.record_id, "records HbA1c for 300 adults", "supports")
    assert not assess_claim_relationship(dataset, contents, stmt).abstained
    science = ClaimSpec("s", "HbA1c is high in adults")
    assert assess_claim_relationship(dataset, science, stmt).abstained


# ---- causal direction and the no-keyword-causality guard -------------------

def test_shared_keywords_and_titles_never_create_relationships():
    a = rec("articles", "Aspirin causes lower stroke risk", doi="10.1000/k1", keywords=["aspirin", "stroke"],
            abstract="Aspirin and stroke were studied.")
    b = rec("datasets", "Aspirin causes lower stroke risk", dataset_doi="10.5061/k2", keywords=["aspirin", "stroke"])
    c = rec("patents_ip", "Aspirin causes lower stroke risk", patent_number="US7000000B1")
    report = build_cross_facet_relationships([a, b, c])
    assert report.relationships == () and report.unresolved == ()


@pytest.mark.parametrize("basis", ["title_similarity", "keyword_overlap", "embedding_similarity", "shared_author"])
def test_similarity_bases_are_refused_by_the_relationship_type(basis):
    with pytest.raises(ValueError, match="not evidence of a relationship"):
        AtomicRelationship(relation="cites", source_record_id="a", target_record_id="b", basis=basis,
                           direction="directed", confidence="source_declared_relation",
                           evidence=(EvidenceRef("a", "title", "x"),))


def test_causal_direction_only_from_explicit_statement():
    article = rec("articles", "Aspirin and stroke", doi="10.1000/c1", publication_date="2020",
                  abstract="Low-dose aspirin reduces stroke incidence in older adults. Aspirin use was associated with bleeding.")
    claim = ClaimSpec("c", "Aspirin reduces stroke", cause="aspirin", effect="stroke incidence")
    ok = assess_claim_relationship(article, claim, EvidenceStatement(
        article.record_id, "Low-dose aspirin reduces stroke incidence", "supports", cause="aspirin", effect="stroke incidence"))
    assert not ok.abstained and ok.causal.direction == "cause_to_effect"
    assert ok.causal.alternative_explanations == DEFAULT_ALTERNATIVE_EXPLANATIONS
    assert "source_stated_direction" in {r.code for r in ok.reasons}
    # Statement without explicit cause/effect: no direction is inferred.
    bare = assess_claim_relationship(article, claim, EvidenceStatement(
        article.record_id, "Low-dose aspirin reduces stroke incidence", "supports"))
    assert bare.abstained and bare.causal is None
    # Associational language never becomes causal.
    assoc = ClaimSpec("b", "Aspirin causes bleeding", cause="aspirin use", effect="bleeding")
    out = assess_claim_relationship(article, assoc, EvidenceStatement(
        article.record_id, "Aspirin use was associated with bleeding", "supports", cause="aspirin use", effect="bleeding"))
    assert out.abstained and "no_explicit_causal_statement" in {r.code for r in out.reasons}


def test_causal_terms_must_be_in_quote_and_in_stated_order():
    stmt = EvidenceStatement("r", "Low-dose aspirin reduces stroke incidence", "supports",
                             cause="stroke incidence", effect="aspirin")
    assessment, why = causal_direction_from_statement(stmt, "summary")
    assert assessment is None and "order" in why
    missing = EvidenceStatement("r", "Low-dose aspirin reduces stroke incidence", "supports",
                                cause="statins", effect="stroke incidence")
    assessment, why = causal_direction_from_statement(missing, "summary")
    assert assessment is None and "verbatim" in why
    passive = EvidenceStatement("r", "Stroke incidence was caused by hypertension", "supports",
                                cause="hypertension", effect="stroke incidence")
    assessment, _ = causal_direction_from_statement(passive, "summary")
    assert assessment is not None and assessment.cause == "hypertension"


def test_causal_direction_mismatch_with_claim_abstains():
    article = rec("articles", "A", doi="10.1000/m", abstract="Hypertension increases stroke risk.")
    claim = ClaimSpec("c", "Stroke risk increases hypertension", cause="stroke risk", effect="hypertension")
    out = assess_claim_relationship(article, claim, EvidenceStatement(
        article.record_id, "Hypertension increases stroke risk", "supports", cause="hypertension", effect="stroke risk"))
    assert out.abstained and "causal_direction_mismatch" in {r.code for r in out.reasons}


def test_relationship_invariants():
    with pytest.raises(ValueError, match="missing evidence"):
        AtomicRelationship(relation="cites", source_record_id="a", target_record_id=None, basis="source_declared",
                           direction="directed", abstained=True)
    with pytest.raises(ValueError, match="must target a claim"):
        AtomicRelationship(relation="supports", source_record_id="a", target_record_id=None,
                           basis="evidence_statement", direction="directed")
    with pytest.raises(ValueError, match="verified evidence statement"):
        AtomicRelationship(relation="supports", source_record_id="a", target_record_id=None, target_claim_id="c",
                           basis="source_declared", direction="directed", confidence="source_declared_relation",
                           evidence=(EvidenceRef("a", "x", "y"),))
    with pytest.raises(ValueError, match="itself"):
        AtomicRelationship(relation="cites", source_record_id="a", target_record_id="a", basis="identifier_match",
                           direction="directed", confidence="exact_identifier_match", evidence=(EvidenceRef("a", "x", "y"),),
                           reasons=(Reason("r", "d"),))


def test_declared_supports_edge_is_refused():
    a = rec("articles", "A", doi="10.1000/e1", entity_edges=[{"relation": "supports", "identifier": "10.1000/e2"}])
    b = rec("articles", "B", doi="10.1000/e2")
    rels, report = links([a, b])
    assert rels == [] and any("verified evidence statement" in r["reason"] for r in report.refused)


def test_report_is_json_serializable_and_complete():
    article = rec("articles", "Trial", **ARTICLE)
    journal = rec("journals", "J", identifiers={"issn_print": "0028-0836"})
    claim = ClaimSpec("c1", "Metformin reduces HbA1c")
    report = facet_reasoning_report([article, journal], [claim],
                                    [EvidenceStatement(article.record_id, "metformin reduces HbA1c", "supports")])
    data = json.loads(json.dumps(report))
    assert len(data["contracts"]) == 2 and data["status"] == "deterministic_facet_reasoning"
    by_source = {a["source_record_id"]: a for a in data["claim_assessments"]}
    assert by_source[article.record_id]["abstained"] is False
    assert by_source[journal.record_id]["abstained"] is True


def test_openalex_referenced_works_resolve_with_year_only_dates():
    cited = rec("articles", "Cited", openalex_id="https://openalex.org/W100", year=2018)
    citing = rec("articles", "Citing", openalex_id="https://openalex.org/W200", year=2021,
                 referenced_works=["https://openalex.org/W100", "https://openalex.org/W999"])
    (rel,), report = links([cited, citing], "cites")
    assert rel.source_record_id == citing.record_id and rel.temporal.status == "consistent"
    assert len(report.unresolved) == 1 and "W999" in report.unresolved[0].missing_evidence[0]
