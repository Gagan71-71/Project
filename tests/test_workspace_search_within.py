"""Scopus-style Search within, evidence actions on papers, a flat Saved Papers list, Plan & Write.

Pure-function tests first, then Streamlit AppTest runs of a copy of the app.
All records are synthetic.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from sycophancy_search import search_within as sw
from sycophancy_search.ui_panels import evidence_actions as ev

ROOT = Path(__file__).resolve().parents[1]

BP = {"title": "Blood pressure and stroke in older adults", "abstract": "Hypertension raised stroke risk.",
      "authors": ["Smith J", "Lee K"], "year": 2019, "venue": "Stroke", "doi": "10.1/bp", "keywords": ["stroke"]}
AVM = {"title": "AVM accuracy in Cook County", "abstract": "Automated valuation of property.",
       "authors": ["Ng P"], "year": 2024, "venue": "J Real Estate", "doi": "10.1/avm"}
NOYEAR = {"title": "A blood pressure trial", "abstract": "Blood pressure lowering.", "authors": ["Lee K"]}


# --------------------------------------------------------------------------- search within (pure)
def titles(rows):
    return [r["title"] for r in rows]


def test_rows_are_evaluated_left_to_right_with_and_or_not():
    rows = [{"field": "title_abs_key", "terms": "blood pressure"},
            {"op": "AND NOT", "field": "authors", "terms": "lee"}]
    kept, summary = sw.apply_search_within([BP, AVM, NOYEAR], rows)
    assert titles(kept) == []                       # both blood-pressure records have Lee as an author
    rows[1] = {"op": "OR", "field": "source_title", "terms": "real estate"}
    kept, _ = sw.apply_search_within([BP, AVM, NOYEAR], rows)
    assert titles(kept) == [BP["title"], AVM["title"], NOYEAR["title"]]
    assert summary["query"] == "TITLE-ABS-KEY(blood pressure) AND NOT AUTH(lee)"


def test_all_words_must_match_phrases_are_exact_and_stop_words_ignored():
    assert sw.row_matches(BP, {"field": "article_title", "terms": "pressure of the stroke"}) is True
    assert sw.row_matches(BP, {"field": "article_title", "terms": "pressure valuation"}) is False
    assert sw.row_matches(BP, {"field": "article_title", "terms": '"stroke in older"'}) is True
    assert sw.row_matches(BP, {"field": "article_title", "terms": '"older stroke"'}) is False
    assert sw.row_matches(BP, {"field": "first_author", "terms": "smith"}) is True
    assert sw.row_matches(BP, {"field": "first_author", "terms": "lee"}) is False


def test_missing_field_data_is_counted_not_guessed():
    kept, summary = sw.apply_search_within([BP, AVM], [{"field": "affiliation", "terms": "arizona"}])
    assert kept == [] and summary["rows_without_field_data"] == {"Affiliation": 2}


def test_year_range_drops_records_without_a_year_and_says_so():
    kept, summary = sw.apply_search_within([BP, AVM, NOYEAR], [], 2015, 2020)
    assert titles(kept) == [BP["title"]]
    assert summary["dropped_missing_year"] == 1 and summary["dropped_outside_years"] == 1
    assert summary["query"] == "PUBYEAR > 2014 AND PUBYEAR < 2021"


def test_advanced_query_round_trips_and_reports_errors():
    rows = [{"field": "title_abs_key", "terms": '"blood pressure" stroke'},
            {"op": "AND NOT", "field": "authors", "terms": "lee"}, {"op": "OR", "field": "doi", "terms": "10.1/avm"}]
    text = sw.to_advanced_query(rows, 2016, None)
    parsed = sw.parse_advanced_query(text)
    assert parsed["rows"] == sw.active_rows(rows) and parsed["year_from"] == 2016 and parsed["errors"] == []
    bad = sw.parse_advanced_query("FOO(x) AND")
    assert bad["rows"] == [] and "unknown field code: FOO" in bad["errors"]


def test_field_options_follow_the_source_types():
    assert sw.field_options(["articles"])[:2] == ["all", "title_abs_key"]
    both = sw.field_options(["articles", "patents"])
    assert "inventor" in both and "authors" in both
    datasets = sw.field_options(["datasets"])
    assert datasets[0] == "all" and "creator" in datasets and "authors" not in datasets


def test_provider_query_prefers_the_question_and_never_sends_excluded_terms():
    rows = [{"field": "title_abs_key", "terms": "blood pressure"}, {"op": "AND NOT", "field": "authors", "terms": "lee"}]
    assert sw.provider_query("Does hypertension cause stroke?", rows) == "Does hypertension cause stroke?"
    assert sw.provider_query("", rows) == "blood pressure"


# --------------------------------------------------------------------------- evidence actions (pure)
def test_focus_deduplicates_papers_and_rejects_unknown_steps():
    focus = ev.build_focus([BP, dict(BP), AVM], "Access & Evidence", "Search results")
    assert [p["title"] for p in focus["papers"]] == [BP["title"], AVM["title"]]
    with pytest.raises(ValueError):
        ev.build_focus([BP], "Settings", "x")
    assert ev.next_step("Access & Evidence") == "Systematic Review"
    assert ev.next_step("Systematic Review") is None


def test_prefill_and_review_rows_use_only_what_the_record_supplies():
    assert ev.access_prefill({"title": "T", "doi": "https://doi.org/10.1/x"}) == \
        {"access_title": "T", "access_doi": "10.1/x", "access_abstract": ""}
    rows = ev.review_records(ev.build_focus([BP, NOYEAR], "Systematic Review", "Saved Papers"))
    assert rows[0]["authors"] == "Smith J; Lee K" and rows[1]["doi"] == "" and rows[1]["year"] == ""
    assert ev.access_badge("paywalled") == "Purchase required"
    assert ev.access_badge("institution_or_login_restricted") == "License required"
    assert ev.access_badge("embargoed") == "Embargoed"
    assert ev.access_badge(None) == "Restricted access"


# --------------------------------------------------------------------------- app
def _app(tmp_path, monkeypatch):
    pytest.importorskip("streamlit.testing.v1")
    pytest.importorskip("filelock")
    from streamlit.testing.v1 import AppTest
    shutil.copy2(ROOT / "app.py", tmp_path / "app.py")
    shutil.copytree(ROOT / "src", tmp_path / "src")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DISABLE_EMBEDDINGS", "1")
    return AppTest.from_file(str(tmp_path / "app.py"))


RESTRICTED = {"title": "Causal inference for valuation models",
              "abstract": "A practical guide to causal inference for automated valuation models, covering design, "
                          "identification of treatment effects, confounding in property markets and validation of "
                          "model estimates against assessed values in large administrative datasets.",
              "year": 2025, "venue": "Journal of Housing Research", "doi": "10.1/restricted",
              "relevance_band": "direct", "relevance_score": 0.9, "access_status": "paywalled",
              "url": "https://example.org/paper"}
OPEN = {**AVM, "relevance_band": "direct", "relevance_score": 0.8, "sources": ["Crossref"]}
PRI = {"recommendations": [{"label": "Causal", "recommendation_id": "causal",
                            "suggested_queries": ["Effect of property characteristics on AVM accuracy"]}]}


def _seed_results(app):
    app.session_state["last_result"] = {"papers": [OPEN, RESTRICTED], "top_results": [OPEN, RESTRICTED],
                                        "restricted_papers": []}
    app.session_state["last_pri"] = PRI
    app.session_state["last_query"] = "AVM accuracy"


def test_new_research_shows_search_within_instead_of_research_facets(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    assert not app.exception
    assert any(m.value == "#### Narrow your results (optional)" for m in app.markdown)
    assert not any(m.value == "#### Source types" for m in app.markdown)
    assert not [p for p in app.get("button_group") if getattr(p, "key", None) == "sw_source_types"]  # no source-type chips
    assert app.selectbox(key="sw_field_0").value == "title_abs_key"
    app.button(key="sw_add_row").click().run(timeout=30)
    assert app.selectbox(key="sw_op_1").value == "AND"
    app.text_area(key="sw_advanced_text").set_value('TITLE-ABS-KEY("blood pressure") AND NOT AUTH(lee) AND PUBYEAR > 2015')
    app.button(key="sw_apply_advanced").click().run(timeout=30)
    assert not app.exception
    assert app.text_input(key="sw_terms_0").value == '"blood pressure"'
    assert app.selectbox(key="sw_op_1").value == "AND NOT" and app.selectbox(key="sw_field_1").value == "authors"
    assert app.number_input(key="sw_year_from").value == 2016
    assert any("Filter: TITLE-ABS-KEY(\"blood pressure\") AND NOT AUTH(lee) AND PUBYEAR > 2015" in c.value
               for c in app.caption)


def _saved_project(app, tmp_path):
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    pid = store.create_project("Valuation")["id"]
    store.save_item(pid, OPEN)
    store.save_item(pid, RESTRICTED)
    app.session_state["active_project"] = pid
    app.session_state["page"] = "Saved Papers"


def test_results_show_pri_suggestions_and_worth_looking_without_step_menus(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _seed_results(app)
    app.run(timeout=30)
    assert not app.exception
    subheaders = [s.value for s in app.subheader]
    assert "Suggested searches" in subheaders and "Worth looking" in subheaders
    assert any(m.value.startswith("### Search Results") and "2 results" in m.value for m in app.markdown)
    assert any("Purchase required" in m.value for m in app.markdown)
    assert not [b for b in app.button if str(b.key).startswith(("ev_", "bulk_results"))]


def test_saved_paper_menu_opens_find_and_collect_then_review(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _saved_project(app, tmp_path)
    app.run(timeout=30)
    # The per-paper menu opens Find & collect with this paper filled in.
    app.button(key=f"ev_Access & Evidence_saved_{ev.paper_key(RESTRICTED)}").click().run(timeout=30)
    assert not app.exception
    assert app.session_state["page"] == "Access & Evidence"
    assert app.text_input(key="access_title").value == RESTRICTED["title"]
    assert app.text_input(key="access_doi").value == "10.1/restricted"
    assert any("1 paper sent from Saved Papers" in m.value for m in app.markdown)
    app.button(key="focus_next_Access & Evidence").click().run(timeout=30)
    assert app.session_state["page"] == "Systematic Review"
    assert any("1 paper sent from Saved Papers" in m.value for m in app.markdown)


def test_selected_papers_go_to_a_systematic_review_and_are_deduplicated(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    _saved_project(app, tmp_path)
    app.run(timeout=30)
    app.checkbox(key=f"sel_saved_{ev.paper_key(OPEN)}").check().run(timeout=30)
    app.checkbox(key=f"sel_saved_{ev.paper_key(RESTRICTED)}").check().run(timeout=30)
    assert any(m.value == "**2 selected**" for m in app.markdown)
    app.button(key="bulk_saved_Systematic Review").click().run(timeout=30)
    assert not app.exception and app.session_state["page"] == "Systematic Review"
    app.button(key="sr_dedup_focus").click().run(timeout=30)
    assert not app.exception
    result = app.session_state["sr_dedup_result"]
    assert result["identified"] == 2 and result["unique_records"] == 2


def test_saved_papers_holds_deliverables_and_evidence_actions(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch)
    from sycophancy_search.workspace_store import WorkspaceStore
    store = WorkspaceStore(tmp_path / "data" / "workspace")
    pid = store.create_project("Cook County AVM")["id"]
    store.save_item(pid, {"title": "Paper A", "doi": "10.1/a", "year": 2024})
    store.save_item(pid, {"title": "Paper B", "doi": "10.1/b", "year": 2025})
    item_a = next(x for x in store.get_project(pid)["saved_items"] if x["title"] == "Paper A")
    store.assign_item_deliverable(pid, item_a["id"], "Article")
    app.run(timeout=30)
    # Sidebar: the project shows one Saved Papers entry, no deliverable tree.
    app.button(key=f"project_toggle_{pid}").click().run(timeout=30)
    sidebar_labels = [b.label for b in app.sidebar.button]
    assert "Saved Papers (2)" in sidebar_labels and not any(l.startswith("Article (") for l in sidebar_labels)
    app.button(key=f"project_saved_open_{pid}").click().run(timeout=30)
    assert not app.exception and app.session_state["page"] == "Saved Papers"
    # Deliverables are chosen in Plan & Write, so Saved Papers lists everything with no deliverable controls.
    assert not any(m.value == "#### By deliverable" for m in app.markdown)
    assert [m.value for m in app.markdown if m.value in ("**Paper A**", "**Paper B**")] == ["**Paper A**", "**Paper B**"]
    assert not any("Deliverables:" in c.value for c in app.caption)
    assert not any(b.label in ("Assign", "Assign selected") for b in app.button)
    app.button(key=f"ev_Access & Evidence_saved_{ev.paper_key(item_a)}")  # More menu on the paper
    # The assignment made earlier is kept in the project.
    assert store.get_project(pid)["saved_items"][0]["deliverables"] == ["Article"]


def test_plan_and_write_is_one_page_with_two_views(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    app.button(key="nav_Plan & Write").click().run(timeout=30)
    assert not app.exception
    assert [t.value for t in app.title] == ["Plan & Write"]
    assert app.session_state["plan_write_view"] == "Research Map"


def test_source_tools_open_from_new_research(tmp_path, monkeypatch):
    app = _app(tmp_path, monkeypatch).run(timeout=30)
    app.button(key="open_source_tools").click().run(timeout=30)
    assert not app.exception and app.session_state["page"] == "Research Facets"
    assert [t.value for t in app.title] == ["Source Tools"]
