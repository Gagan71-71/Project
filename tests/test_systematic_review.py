from sycophancy_search.systematic_review import validate_protocol, adjudicate_screening, prisma_flow

BASE = {"review_question":"Q", "databases":["A"], "search_date":"2026-01-01", "search_strategy":"S",
        "inclusion_criteria":["I"], "exclusion_criteria":["E"], "eligible_study_types":["RCT"],
        "primary_outcomes":["O"], "screening_plan":"dual", "extraction_plan":"structured"}

def test_complete_protocol_valid(): assert validate_protocol(BASE)["valid"]
def test_missing_protocol_fields_reported():
    r=validate_protocol({"review_question":"Q"}); assert not r["valid"] and "databases" in r["missing_fields"]
def test_protocol_not_claimed_frozen_without_timestamp(): assert not validate_protocol(BASE)["frozen"]
def test_frozen_protocol_detected(): assert validate_protocol({**BASE,"frozen_at":"2026-01-01"})["frozen"]
def test_dual_include(): assert adjudicate_screening([{"record_id":"1","reviewer_a":"include","reviewer_b":"include"}])["counts"]["include"]==1
def test_dual_exclude(): assert adjudicate_screening([{"record_id":"1","reviewer_a":"exclude","reviewer_b":"exclude"}])["counts"]["exclude"]==1
def test_conflict_not_silently_resolved():
    r=adjudicate_screening([{"record_id":"1","reviewer_a":"include","reviewer_b":"exclude"}]); assert not r["release_ready"] and r["counts"]["conflict"]==1
def test_missing_second_reviewer_blocks_release(): assert not adjudicate_screening([{"record_id":"1","reviewer_a":"include"}])["release_ready"]
def test_duplicate_ids_are_incomplete(): assert adjudicate_screening([{"record_id":"1","reviewer_a":"include","reviewer_b":"include"},{"record_id":"1"}])["counts"]["incomplete"]==1
def test_invalid_decision_is_incomplete(): assert adjudicate_screening([{"record_id":"1","reviewer_a":"yes","reviewer_b":"include"}])["counts"]["incomplete"]==1
def test_adjudicator_metadata_preserved():
    r=adjudicate_screening([{"record_id":"1","reviewer_a":"include","reviewer_b":"exclude","adjudicator":"R3","adjudication_reason":"full text"}]); assert r["records"][0]["adjudication_reason"]=="full text"
def test_prisma_valid_flow():
    r=prisma_flow(identified=100,duplicates_removed=10,records_screened=90,records_excluded=30,reports_sought=60,reports_not_retrieved=5,reports_assessed=55,reports_excluded=35,studies_included=20); assert r["valid"]
def test_prisma_bad_arithmetic_rejected():
    r=prisma_flow(identified=100,duplicates_removed=10,records_screened=80,records_excluded=30,reports_sought=60,reports_not_retrieved=5,reports_assessed=55,reports_excluded=35,studies_included=20); assert not r["valid"]
def test_prisma_negative_counts_rejected():
    r=prisma_flow(identified=-1,duplicates_removed=0,records_screened=-1,records_excluded=0,reports_sought=-1,reports_not_retrieved=0,reports_assessed=-1,reports_excluded=0,studies_included=-1); assert not r["valid"]
def test_prisma_reports_one_per_study_assumption_disclosed():
    r=prisma_flow(identified=1,duplicates_removed=0,records_screened=1,records_excluded=0,reports_sought=1,reports_not_retrieved=0,reports_assessed=1,reports_excluded=0,studies_included=1); assert "one assessed report" in r["assumption"]


def test_deduplicate_records_exact_doi_and_normalized_title_with_audit():
    from sycophancy_search.systematic_review import deduplicate_records
    result = deduplicate_records([
        {"title": "A Study of AI", "doi": "https://doi.org/10.1000/ABC", "abstract": "short"},
        {"title": "A Study of AI", "doi": "10.1000/abc", "abstract": "longer abstract", "year": 2024},
        {"title": "  Study of AI: Results! "},
        {"title": "study of ai results"},
    ])
    assert result["identified"] == 4
    assert result["unique_records"] == 2
    assert result["duplicates_removed"] == 2
    assert result["records"][0]["abstract"] == "longer abstract"
    assert len(result["duplicates"]) == 2


def test_screening_conflict_only_resolves_with_explicit_adjudicator_decision_and_reason():
    from sycophancy_search.systematic_review import adjudicate_screening
    unresolved = adjudicate_screening([{"record_id": "R1", "reviewer_a": "include", "reviewer_b": "exclude"}])
    assert unresolved["counts"]["conflict"] == 1
    resolved = adjudicate_screening([{"record_id": "R1", "reviewer_a": "include", "reviewer_b": "exclude",
        "adjudicator": "Reviewer C", "adjudicator_decision": "include", "adjudication_reason": "Meets prespecified population criterion."}])
    assert resolved["counts"]["include"] == 1
    assert resolved["records"][0]["status"] == "adjudicated_include"
    assert resolved["release_ready"]


def test_extraction_schema_requires_page_and_quote_provenance():
    from sycophancy_search.systematic_review import validate_extraction_rows
    result = validate_extraction_rows([
        {"record_id": "R1", "population": "Adults", "evidence": [{"page": 2, "quote": "adult participants"}]},
        {"record_id": "R2", "population": "Children", "evidence": [{"quote": "children"}]},
        {"record_id": "R3", "fabricated": "x", "evidence": [{"page": 1, "quote": "x"}]},
    ], ["population"])
    assert result["accepted_count"] == 1
    assert result["rejected_count"] == 2
