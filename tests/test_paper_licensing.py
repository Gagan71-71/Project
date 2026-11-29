from sycophancy_search.licensing.paper_licensing import summarize_paper_licence

def test_missing_licence_holds_and_requests_author_contact():
    x = summarize_paper_licence({"title":"A paper", "authors":"A Author; B Author", "url":"https://example.org/paper"})
    assert x["state"] == "UNKNOWN_HOLD"
    assert x["reuse_decision"].startswith("HOLD")
    assert x["author_contact"]["author_names"] == "A Author; B Author"
    assert x["author_contact"]["contact_url"] == "https://example.org/paper"
    assert "not legal advice" in x["disclaimer"]

def test_explicit_cc_by_is_not_auto_clearance():
    x = summarize_paper_licence({"license":"CC-BY-4.0"})
    assert x["state"] == "NO_KNOWN_BLOCKER"
    assert "ATTRIBUTION_REQUIRED" in x["conditions"]
    assert x["disclaimer"]

def test_nc_restricted_for_commercial():
    from sycophancy_search.licensing.trident_licence_core import triage
    x=triage({"declarations":[{"where":"registry_field","text":"CC-BY-NC-4.0"}]}, ("inspect","train","commercial"))
    assert x["state"] == "NOT_PERMITTED"

def test_software_licence_scope_requires_review():
    x=summarize_paper_licence({"license":"MIT"})
    assert x["state"] == "REVIEW"
