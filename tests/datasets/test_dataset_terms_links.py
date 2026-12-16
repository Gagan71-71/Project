"""DS-06 confirmed vs inferred publication links; DS-07 licence/terms capture and restricted visibility."""
import pytest

from sycophancy_search import dataset_upload as du
from sycophancy_search.dataset_links import (CONFIRMED, INFERRED, confirmed_link_from_user,
                                             confirmed_links_from_metadata, describe_link, infer_links, link_label)
from sycophancy_search.dataset_terms import TermsError, capture_terms, redact_profile, visibility

SHA = "b" * 64
PROFILE = du.process_upload(b"id,secret\n1,alpha\n2,beta\n", "x.csv")


# ------------------------------------------------------------------ DS-06 links

def test_user_typed_identifier_is_confirmed():
    link = confirmed_link_from_user(SHA, "https://doi.org/10.1000/ABC")
    assert link_label(link) == CONFIRMED
    assert link["evidence"]["link_label"] == CONFIRMED and link["target_record_id"] == "doi:10.1000/abc"
    assert "not verified" in describe_link(link)["caution"]


def test_titles_never_become_confirmed_links():
    with pytest.raises(du.InvalidIdentifierError):
        confirmed_link_from_user(SHA, "Glucose response in adults")


def test_dataset_metadata_related_identifiers_give_confirmed_links_and_skip_others():
    links, skipped = confirmed_links_from_metadata(SHA, [
        {"relationType": "IsSupplementTo", "relatedIdentifier": "10.5555/paper1", "relatedIdentifierType": "DOI"},
        {"relationType": "IsCitedBy", "relatedIdentifier": "PMID: 12345678"},
        {"relationType": "IsVersionOf", "relatedIdentifier": "10.5555/v1"},
        {"relationType": "IsSupplementTo", "relatedIdentifier": "a paper title"},
    ])
    assert [link_label(link) for link in links] == [CONFIRMED, CONFIRMED]
    assert links[0]["relation"] == "dataset_supplements_article" and links[0]["origin"] == "source_declared"
    assert links[1]["relation"] == "article_uses_dataset" and links[1]["source_record_id"] == "pmid:12345678"
    assert [s["entry"] for s in skipped] == ["3", "4"]


def test_text_overlap_gives_inferred_suggestions_only():
    pubs = [{"title": "Glucose response to fasting in adults", "doi": "10.1/a"},
            {"title": "Unrelated astronomy survey", "doi": "10.1/b"}]
    links = infer_links(SHA, "Fasting glucose response adults", pubs)
    assert len(links) == 1
    link = links[0]
    assert link_label(link) == INFERRED and link["record_type"] == "link_suggestion"
    assert link["evidence"]["title_similarity_used"] is True and 0 < link["evidence"]["overlap"] <= 1
    row = describe_link(link)
    assert row["label"] == INFERRED and "not confirmed" in row["caution"] and row["score"] is not None


def test_a_link_that_only_claims_confirmed_is_read_as_inferred():
    forged = {"relation": "dataset_supplements_article", "origin": "user_asserted",
              "evidence": {"link_label": "confirmed", "match_rule": "title_token_overlap",
                           "title_similarity_used": True}}
    assert link_label(forged) == INFERRED
    suggestion = infer_links(SHA, "Glucose fasting adults", [{"title": "Glucose fasting adults", "doi": "10.1/a"}])[0]
    suggestion["evidence"].update(match_rule="exact_identifier", identifier="10.1/a", identifier_type="doi",
                                  title_similarity_used=False)
    assert link_label(suggestion) == INFERRED  # still a suggestion record


# ------------------------------------------------------------------ DS-07 terms

def test_blank_terms_stay_unknown():
    terms = capture_terms()
    assert terms["licence"] == "unknown" and terms["licence_basis"] == "not_stated"
    assert terms["access_level"] == "unknown" and terms["terms_url"] is None
    assert {"licence_not_stated", "access_level_not_stated"} <= set(terms["flags"])


def test_stated_terms_are_recorded_exactly_and_marked_unverified():
    terms = capture_terms(licence="cc-by-4.0", terms_url="https://example.org/terms", access_level="Open",
                          conditions="Cite the consortium.", attribution="Example Consortium")
    assert terms["licence"] == "cc-by-4.0" and terms["licence_spdx"] == "CC-BY-4.0"
    assert terms["licence_basis"] == "user_stated_unverified" and terms["access_level"] == "open"
    assert "not a legal determination" in terms["note"]


def test_restrictive_wording_is_flagged_not_interpreted():
    terms = capture_terms(licence="Custom", conditions="Data use agreement required; non-commercial only")
    assert "conditions_mention_restrictions" in terms["flags"]
    assert terms["licence_spdx"] is None


@pytest.mark.parametrize("kwargs", [{"terms_url": "http://example.org"}, {"terms_url": "https://u:p@x.org"},
                                    {"access_level": "public-ish"}, {"licence": "x\x07"}])
def test_bad_terms_refused(kwargs):
    with pytest.raises(TermsError):
        capture_terms(**kwargs)


def test_restricted_data_is_hidden_by_default_everywhere():
    terms = capture_terms(access_level="restricted")
    rules = visibility(terms)
    assert rules["restricted"] and rules["requires_reveal"] and not rules["listed_in_workspace_by_default"]
    for purpose in ("session", "saved", "export"):
        redacted = redact_profile(PROFILE, terms, purpose=purpose)
        assert redacted["preview"] == [] and redacted["values_redacted"]["reason"] == "restricted"
        assert "alpha" not in str(redacted)
    # Only an explicit reveal shows values, and only on screen in the session.
    assert redact_profile(PROFILE, terms, purpose="session", reveal=True)["preview"]
    assert redact_profile(PROFILE, terms, purpose="saved", reveal=True)["preview"] == []


def test_unknown_access_shows_preview_in_session_but_never_saves_or_exports_values():
    terms = capture_terms()
    assert redact_profile(PROFILE, terms, purpose="session")["preview"]
    assert redact_profile(PROFILE, terms, purpose="saved")["preview"] == []
    assert redact_profile(PROFILE, None, purpose="export")["preview"] == []


def test_open_data_keeps_preview_for_saved_records():
    terms = capture_terms(access_level="open", licence="CC0-1.0")
    assert redact_profile(PROFILE, terms, purpose="saved")["preview"] == PROFILE["preview"]
