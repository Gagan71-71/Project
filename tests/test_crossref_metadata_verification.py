from sycophancy_search.integrity import compare_crossref_metadata, _crossref_year


def test_crossref_year_uses_first_available_registered_date():
    assert _crossref_year({"published-print": {"date-parts": [[2021, 4, 1]]}}) == 2021
    assert _crossref_year({"issued": {"date-parts": [[2019]]}}) == 2019
    assert _crossref_year({}) is None


def test_crossref_metadata_compares_title_year_and_authors():
    record = {
        "title": "A randomized trial of intervention A",
        "year": 2022,
        "authors": "Jane Smith; Robert Jones",
    }
    message = {
        "title": ["A randomized trial of intervention A"],
        "published-print": {"date-parts": [[2022, 6]]},
        "author": [
            {"given": "Jane", "family": "Smith"},
            {"given": "Robert", "family": "Jones"},
        ],
    }
    result = compare_crossref_metadata(record, message)
    assert result["doi_belongs_to_publication"] is True
    assert result["registered_title_match"] is True
    assert result["year_match"] is True
    assert result["authors_match"] is True
    assert result["consistency"] == "consistent"


def test_crossref_metadata_flags_year_and_author_conflicts():
    record = {
        "title": "A randomized trial of intervention A",
        "year": 2020,
        "authors": "Jane Smith; Robert Jones",
    }
    message = {
        "title": ["A randomized trial of intervention A"],
        "issued": {"date-parts": [[2022]]},
        "author": [{"given": "Alice", "family": "Brown"}],
    }
    result = compare_crossref_metadata(record, message)
    assert result["year_match"] is False
    assert result["authors_match"] is False
    assert result["consistency"] == "inconsistent"


def test_crossref_metadata_marks_missing_optional_fields_not_assessed():
    result = compare_crossref_metadata(
        {"title": "A randomized trial of intervention A"},
        {"title": ["A randomized trial of intervention A"]},
    )
    assert result["registered_title_match"] is True
    assert result["year_match"] is None
    assert result["authors_match"] is None
    assert result["consistency"] == "consistent"
