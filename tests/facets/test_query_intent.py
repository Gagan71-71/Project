"""Facet suggestions from explicit cues, medical and everyday traps, and provider contribution (issue #216)."""
import shutil
from pathlib import Path

import pytest

from sycophancy_search.facets.query_intent import FACET_ORDER, interpret_query, provider_contribution
from sycophancy_search.facets.search import run_facet_search
from sycophancy_search.unified_research_item import UnifiedResearchItem

ALL = list(FACET_ORDER)


@pytest.mark.parametrize("query,facets", [
    # one facet
    ("datasets on rainfall in Arizona", ["datasets"]), ("raw data for sleep trials", ["datasets"]),
    ("patents for glucose sensors", ["patents_ip"]), ("prior art for insulin pumps", ["patents_ip"]),
    ("US10123456B2", ["patents_ip"]), ("journals about cardiology", ["journals"]), ("ISSN 0140-6736", ["journals"]),
    ("where should I publish nursing research", ["journals"]), ("NCT01234567", ["primary_sources"]),
    ("court records about opioid litigation", ["primary_sources"]), ("FOIA documents on water safety", ["primary_sources"]),
    ("systematic reviews of statins", ["articles"]), ("PMID: 12345678", ["articles"]), ("10.1056/NEJMoa2034577", ["articles"]),
    ("10.5061/dryad.abc12", ["datasets"]),
    # several facets
    ("papers and patents on CRISPR delivery", ["articles", "patents_ip"]),
    ("datasets and journal articles about air quality", ["articles", "datasets"]),
    ("regulations and studies on PFAS", ["articles", "primary_sources"]),
    # no cue: nothing is narrowed
    ("vitamin D cardiovascular events", ALL), ("", ALL), ("GLP-1 receptor agonists type 2 diabetes cardiovascular outcomes", ALL),
])
def test_facets_follow_explicit_cues(query, facets):
    result = interpret_query(query)
    assert result["facets"] == facets
    assert result["explicit"] == (facets != ALL)
    assert all(s["cue"] and s["reason"] for s in result["signals"])


@pytest.mark.parametrize("query", ["patent ductus arteriosus closure", "patent foramen ovale stroke risk", "coronary patency after stenting",
                                   "regulation of gene expression", "emotion regulation in adolescents", "gratitude journaling and mood",
                                   "filter paper blood spots", "medical records privacy", "incidence 2010-2015"])
def test_lookalike_terms_do_not_narrow_the_search(query):
    result = interpret_query(query)
    assert result["facets"] == ALL and not result["explicit"] and result["search_text"] == query


def test_only_a_leading_request_phrase_is_removed():
    assert interpret_query("Find me datasets on rainfall")["search_text"] == "rainfall"
    assert interpret_query("patent ductus arteriosus datasets")["search_text"] == "patent ductus arteriosus datasets"
    assert interpret_query("studies on")["search_text"] == "studies on"
    assert interpret_query("effects of open data policies")["search_text"] == "effects of open data policies"


def _item(provider, doi):
    return UnifiedResearchItem.from_native({"title": "T " + doi, "dataset_doi": doi}, facet="datasets", provider=provider)


def test_contribution_separates_duplicates_zero_results_and_failures():
    def blocked(query, per_page):
        raise RuntimeError("HTTP 403")
    registry = {"datasets": {"A": lambda q, n: [_item("A", "10.1000/a"), _item("A", "10.1000/b")],
                             "B": lambda q, n: [_item("B", "10.1000/a"), _item("B", "10.1000/c")],
                             "Empty": lambda q, n: [], "Blocked": blocked}}
    rows = {r["provider"]: r for r in provider_contribution(run_facet_search("x", registry=registry))}
    assert (rows["A"]["returned"], rows["A"]["kept"], rows["A"]["duplicates_of_other_records"]) == (2, 2, 0)
    assert (rows["B"]["returned"], rows["B"]["kept"], rows["B"]["duplicates_of_other_records"]) == (2, 1, 1)
    assert rows["Empty"]["returned"] == 0 and rows["Blocked"]["returned"] is None


def test_app_applies_a_suggestion_only_when_asked(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    from streamlit.testing.v1 import AppTest
    root = Path(__file__).resolve().parents[2]
    shutil.copy2(root / "app.py", tmp_path / "app.py")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    app = AppTest.from_file(str(tmp_path / "app.py")).run(timeout=30)
    app.button(key="nav_Research Facets").click().run(timeout=30)
    app.text_input(key="facet_query").input("datasets on rainfall").run(timeout=30)
    assert not app.exception
    assert len(app.multiselect(key="facet_choice").value) == 5
    app.button(key="facet_apply_suggestion").click().run(timeout=30)
    assert not app.exception
    assert app.multiselect(key="facet_choice").value == ["datasets"]
    assert app.text_input(key="facet_query").value == "rainfall"
