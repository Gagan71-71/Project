from sycophancy_search.citation_demo import run_citation_demo_cases

def test_faculty_citation_demo_cases_all_match_expected():
    result = run_citation_demo_cases()
    assert result["total"] == 9
    assert result["passed"] == result["total"]
    assert result["failed"] == 0

def test_unknown_licence_fails_closed():
    result = run_citation_demo_cases()
    case = next(c for c in result["cases"] if c["id"] == "CIT-04E")
    assert case["result"] == "UNKNOWN_HOLD"

def test_noncommercial_and_no_derivatives_conditions_are_reported():
    result = run_citation_demo_cases()
    nc = next(c for c in result["cases"] if c["id"] == "CIT-04B")
    nd = next(c for c in result["cases"] if c["id"] == "CIT-04C")
    assert "NONCOMMERCIAL_ONLY" in nc["conditions"]
    assert "NO_SHARING_OF_ADAPTED_VERSIONS" in nd["conditions"]
