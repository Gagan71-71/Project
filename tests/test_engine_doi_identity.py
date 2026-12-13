"""Regression for DEFECT-1: search-engine DOI identity (synthetic engineering data)."""
import pytest
from sycophancy_search.engine import identity, merge_records
from sycophancy_search import systematic_review as sr


@pytest.mark.parametrize("a,b", [
    ("10.1234/5678", "10.12345/678"), ("10.5555/a.bc", "10.5555/ab.c"),
    ("10.1002/14651858.CD001.pub2", "10.1002/14651858.CD001pub2"),
    ("10.1000/x-y", "10.1000/xy"), ("10.1000/a_b", "10.1000/ab"),
    ("10.1000/(1)", "10.1000/1"), ("10.1000/a/b", "10.1000/ab"),
])
def test_distinct_dois_stay_distinct(a, b):
    assert identity({"doi": a}) != identity({"doi": b})


@pytest.mark.parametrize("a,b", [
    ("10.1234/ABC", "10.1234/abc"), ("https://doi.org/10.1234/abc", "10.1234/abc"),
    ("doi:10.1234/abc", "10.1234/abc"), ("10.1234/abc.", "10.1234/abc"),
    ("https://dx.doi.org/10.1234/abc", "10.1234/abc"), ("10.1234%2Fabc", "10.1234/abc"),
    (" 10.1234/abc ", "10.1234/abc"),
])
def test_equivalent_doi_spellings_share_identity(a, b):
    assert identity({"doi": a}) == identity({"doi": b})


@pytest.mark.parametrize("pairs", [
    [("10.1234/5678", "Paper A"), ("10.12345/678", "Paper B")],
    [("10.5555/a.bc", "A"), ("10.5555/ab.c", "B"), ("10.5555/ABC", "C")],
])
def test_merge_records_count_matches_review_dedup(pairs):
    rows = [{"doi": d, "title": t, "year": 2020, "source": "s"} for d, t in pairs]
    assert len(merge_records(rows)) == sr.deduplicate_records(rows)["unique_records"]


def test_records_without_doi_fall_back_unchanged():
    assert identity({"openalex_id": "W1"}) == "openalex_id:W1"
    assert identity({"title": "A Title!"}) == "title:atitle"
