"""Synthetic validation suite for P1 citation-intelligence depth.

ALL FIXTURES IN THIS MODULE ARE SYNTHETIC ENGINEERING DATA. DOIs use the
10.5555 / 10.9999 test prefixes, names and titles are invented, and no result
here is evidence of real-world recall or precision. No network is used: the
provider fetchers are exercised against a patched ``providers._get``.
"""
from __future__ import annotations

import itertools
import json
import random

import pytest

from sycophancy_search.citation_graph import build_citation_graph
from sycophancy_search.citation_intelligence import (
    SciteAdapter, SciteUnavailable, build_coauthor_network, build_reconciled_citation_graph,
    compare_works, disambiguate_authors, expand_citation_frontier, expansion_observations,
    normalize_doi, normalize_orcid, parse_scite_statements, reconcile_citation_edges, resolve_identities,
)
from sycophancy_search.citation_intelligence import expansion as exp_mod
from sycophancy_search.citation_intelligence.identity import normalize_title, metadata_key

SYNTHETIC = "synthetic engineering data"
ORCID_A = "0000-0002-1825-0097"   # checksum-valid synthetic-format ORCIDs
ORCID_B = "0000-0001-5109-3700"
ORCID_C = "0000-0002-1694-233X"


def rec(provider="OpenAlex", **kw):
    base = {"source": provider, "fixture": SYNTHETIC}
    base.update(kw)
    return base


def canon(obj):
    return json.dumps(obj, sort_keys=True, default=str)


def cluster_signature(res):
    return sorted((c["cluster_id"], tuple(c["member_content_hashes"]), tuple(c["match_bases"]))
                  for c in res["clusters"])


def recon_signature(r):
    return canon({"nodes": r["nodes"], "edges": r["edges"], "amb": r["ambiguous_references"],
                  "ext": r["external_references"], "self": r["self_citations"],
                  "cov": {k: v for k, v in r["coverage"].items()}})


# ---------------------------------------------------------------- unit: DOI
DOI_CASES = [
    ("10.5555/ABC", "10.5555/abc"),
    ("https://doi.org/10.5555/abc", "10.5555/abc"),
    ("http://dx.doi.org/10.5555/abc", "10.5555/abc"),
    ("doi:10.5555/abc", "10.5555/abc"),
    ("DOI: 10.5555/ABC", "10.5555/abc"),
    ("doi.org/10.5555/abc", "10.5555/abc"),
    ("https://www.doi.org/10.5555/abc", "10.5555/abc"),
    ("10.5555/abc.", "10.5555/abc"),
    ("10.5555/abc;", "10.5555/abc"),
    ("  10.5555/abc  ", "10.5555/abc"),
    ("https://doi.org/10.5555%2Fabc", "10.5555/abc"),
    ("<10.5555/abc>", "10.5555/abc"),
    ("10.1000.10/xyz", "10.1000.10/xyz"),
    ("not a doi", ""),
    ("", ""),
    (None, ""),
    ("11.5555/abc", ""),
    ("10.5555", ""),
    ("https://example.org/10.5555/abc", ""),
    (True, ""),
]


@pytest.mark.parametrize("raw,expected", DOI_CASES)
def test_unit_doi_normalization(raw, expected):
    assert normalize_doi(raw) == expected


# ---------------------------------------------------------------- unit: ORCID
ORCID_CASES = [
    (ORCID_A, ORCID_A), ("https://orcid.org/" + ORCID_A, ORCID_A), ("0000000218250097", ORCID_A),
    (ORCID_C.lower(), ORCID_C), ("0000-0002-1825-0098", ""), ("0000-0002-1825", ""), ("", ""),
    ("orcid:" + ORCID_B, ORCID_B),
]


@pytest.mark.parametrize("raw,expected", ORCID_CASES)
def test_unit_orcid_checksum(raw, expected):
    assert normalize_orcid(raw) == expected


@pytest.mark.parametrize("raw,expected", [
    ("Deep <i>Learning</i> for Graphs!", "deep learning for graphs"),
    ("Élan Vital: A Study", "elan vital a study"),
    ("  Multiple   spaces\tand\nlines ", "multiple spaces and lines"),
    ("", ""),
])
def test_unit_title_normalization(raw, expected):
    assert normalize_title(raw) == expected


# ---------------------------------------------------------------- unit: pairwise identity
T = "A synthetic study of graph reconciliation"
COMPARE_CASES = [
    ("doi_case", rec(doi="10.5555/X1"), rec(doi="https://doi.org/10.5555/x1"), "same", "doi_exact"),
    ("doi_conflict_same_title", rec(doi="10.5555/a", title=T, year=2020, authors="Ann Lee"),
     rec(doi="10.5555/b", title=T, year=2020, authors="Ann Lee"), "different", "doi_conflict"),
    ("openalex_exact", rec(openalex_id="W11"), rec(openalex_id="https://openalex.org/W11"), "same", "provider_id_exact"),
    ("openalex_conflict", rec(openalex_id="W11", title=T), rec(openalex_id="W12", title=T), "different", "openalex_conflict"),
    ("s2_exact", rec(semantic_scholar_id="a" * 40), rec(paperId="A" * 40), "same", "provider_id_exact"),
    ("metadata_exact", rec(title=T, year=2020, authors="Ann Lee; Bo Chen"),
     rec(provider="Crossref", title=T.upper(), year="2020", authors=[{"given": "Ann", "family": "Lee"}]), "same",
     "title_year_first_author"),
    ("year_mismatch", rec(title=T, year=2020, authors="Ann Lee"), rec(title=T, year=2021, authors="Ann Lee"),
     "ambiguous", None),
    ("author_mismatch", rec(title=T, year=2020, authors="Ann Lee"), rec(title=T, year=2020, authors="Zed Park"),
     "ambiguous", None),
    ("missing_author", rec(title=T, year=2020), rec(title=T, year=2020, authors="Ann Lee"), "ambiguous", None),
    ("generic_title", rec(title="Editorial", year=2020, authors="Ann Lee"),
     rec(title="Editorial", year=2020, authors="Ann Lee"), "ambiguous", None),
    ("short_title", rec(title="Deep learning", year=2015, authors="Yan Lecun"),
     rec(title="Deep learning", year=2015, authors="Yan Lecun"), "ambiguous", None),
    ("retraction_notice_vs_original", rec(title="Retracted: " + T, year=2020, authors="Ann Lee"),
     rec(title=T, year=2020, authors="Ann Lee"), "different", None),
    ("nothing_shared", rec(title="Alpha beta gamma", year=2020), rec(title="Delta epsilon zeta", year=2020),
     "different", None),
    ("doi_match_openalex_conflict", rec(doi="10.5555/q", openalex_id="W1"), rec(doi="10.5555/q", openalex_id="W2"),
     "ambiguous", None),
]


@pytest.mark.parametrize("name,a,b,verdict,basis", COMPARE_CASES, ids=[c[0] for c in COMPARE_CASES])
def test_unit_compare_works(name, a, b, verdict, basis):
    out = compare_works(a, b)
    assert out["verdict"] == verdict
    if basis:
        assert out["basis"] == basis
    assert compare_works(b, a)["verdict"] == verdict  # symmetric


# ---------------------------------------------------------------- adversarial: identity resolution
def test_adversarial_doi_variants_merge_to_one_cluster():
    rows = [rec(doi=v, title=T) for v in ("10.5555/MiXeD", "https://doi.org/10.5555/mixed",
                                          "doi:10.5555/MIXED", "http://dx.doi.org/10.5555/mixed.")]
    res = resolve_identities(rows)
    assert len(res["clusters"]) == 1 and res["clusters"][0]["cluster_id"] == "doi:10.5555/mixed"


def test_adversarial_transitive_conflict_is_not_merged():
    # A~B by DOI, B~C by OpenAlex, but A and C carry different DOIs.
    rows = [rec(doi="10.5555/a", openalex_id="W1"), rec(openalex_id="W1"), rec(doi="10.5555/c", openalex_id="W1")]
    res = resolve_identities(rows)
    assert len(res["clusters"]) == 3
    assert res["identifier_conflicts"]
    assert all("identifier_conflict_kept_separate" in c["flags"] for c in res["clusters"])


def test_adversarial_metadata_match_blocked_by_doi_conflict():
    rows = [rec(doi="10.5555/a", title=T, year=2020, authors="Ann Lee"),
            rec(title=T, year=2020, authors="Ann Lee"),
            rec(doi="10.5555/b", title=T, year=2020, authors="Ann Lee")]
    res = resolve_identities(rows)
    assert len(res["clusters"]) == 3
    assert any(a["reason"] == "metadata_match_blocked_by_identifier_conflict" for a in res["ambiguous"])


def test_adversarial_erratum_with_same_title_year_author_stays_separate_by_doi():
    rows = [rec(doi="10.5555/orig", title=T, year=2020, authors="Ann Lee"),
            rec(doi="10.5555/erratum", title=T, year=2020, authors="Ann Lee", publication_type="erratum")]
    assert len(resolve_identities(rows)["clusters"]) == 2


def test_adversarial_exact_duplicate_records_collapse():
    r = rec(doi="10.5555/dup", title=T)
    assert len(resolve_identities([r, dict(r), dict(r)])["clusters"]) == 1


def test_adversarial_title_only_duplicates_are_flagged_not_merged():
    rows = [rec(title=T), rec(title=T)]
    res = resolve_identities(rows)
    assert len(res["clusters"]) == 2
    assert {c["cluster_id"] for c in res["clusters"]} == {res["clusters"][0]["cluster_id"], res["clusters"][1]["cluster_id"]}
    assert all("possible_duplicate_unmerged" in c["flags"] for c in res["clusters"])


def test_adversarial_unidentifiable_records_are_counted():
    res = resolve_identities([rec(), rec(title=""), rec(doi="garbage")])
    assert len(res["unidentifiable_records"]) == 3 and res["clusters"] == []


@pytest.mark.parametrize("value", ["W123", "https://openalex.org/W123", "http://openalex.org/W123", "https://openalex.org/w123"])
def test_adversarial_openalex_id_forms(value):
    assert len(resolve_identities([rec(openalex_id="W123"), rec(openalex_id=value)])["clusters"]) == 1


# ---------------------------------------------------------------- reconciliation
def corpus():
    return [
        rec("OpenAlex", openalex_id="W1", doi="10.5555/a", title="Alpha synthetic graph work", year=2020,
            authors="Ann Lee", referenced_works=["https://openalex.org/W2", "W3", "W999"]),
        rec("Crossref", doi="10.5555/A", title="Alpha synthetic graph work", year=2020, authors="Ann Lee",
            reference=[{"DOI": "10.5555/b", "doi-asserted-by": "publisher"},
                       {"article-title": "Gamma synthetic graph work", "year": "2018", "author": "Kim"},
                       {"unstructured": "Somebody, 1999, an unlisted synthetic book"}]),
        rec("Semantic Scholar", semantic_scholar_id="b" * 40, doi="10.5555/b", title="Beta synthetic graph work",
            year=2019, authors="Bo Chen", references=[{"paperId": "c" * 40}]),
        rec("OpenAlex", openalex_id="W2", doi="10.5555/b", title="Beta synthetic graph work", year=2019,
            authors="Bo Chen", referenced_works=["W3"]),
        rec("OpenAlex", openalex_id="W3", title="Gamma synthetic graph work", year=2018, authors="Cy Kim",
            referenced_works=[]),
        rec("Semantic Scholar", semantic_scholar_id="c" * 40, title="Gamma synthetic graph work", year=2018,
            authors="Cy Kim"),
    ]


def test_reconcile_merges_cross_provider_records_and_corroborates_edges():
    r = reconcile_citation_edges(corpus())
    assert len(r["nodes"]) == 3
    e = {(x["source"], x["target"]): x for x in r["edges"]}
    ab = e[("doi:10.5555/a", "doi:10.5555/b")]
    assert ab["providers"] == ["crossref", "openalex"] and ab["corroboration"] == "2/2"
    assert any(p.get("doi_asserted_by") == "publisher" for p in ab["provenance"])
    assert r["coverage"]["accounting_balanced"]


def test_reconcile_metadata_only_edge_is_medium_confidence():
    r = reconcile_citation_edges(corpus())
    e = {(x["source"], x["target"]): x for x in r["edges"]}
    ac = e[("doi:10.5555/a", "openalex:W3")]
    assert "title_year_first_author" in ac["match_bases"] and "provider_id_exact" in ac["match_bases"]
    assert ac["confidence"] == 0.95


def test_reconcile_counts_external_and_unparseable_never_drops():
    r = reconcile_citation_edges(corpus())
    c = r["coverage"]
    total = (c["resolved_edge_entries"] + c["self_citation_entries"] + c["ambiguous_reference_entries"]
             + c["external_reference_entries"] + c["unparseable_reference_entries"])
    assert total == c["reference_entries_observed"]
    assert any(x["external_key"] == "openalex:W999" for x in r["external_references"])


def test_reconcile_ambiguous_reference_is_not_an_edge():
    rows = [rec(doi="10.5555/s", title="Source synthetic paper here", references=[{"article-title": T, "year": 2020}]),
            rec(doi="10.5555/t1", title=T, year=2020, authors="Ann Lee")]
    r = reconcile_citation_edges(rows)
    assert r["edges"] == [] and r["coverage"]["ambiguous_reference_entries"] == 1


def test_reconcile_reference_matching_two_homonymous_works_is_ambiguous():
    rows = [rec(doi="10.5555/s", title="Source synthetic paper here",
                references=[{"article-title": T, "year": 2020, "author": "Lee"}]),
            rec(openalex_id="W7", title=T, year=2020, authors="Ann Lee"),
            rec(openalex_id="W8", title=T, year=2020, authors="Al Lee")]
    r = reconcile_citation_edges(rows)
    assert r["edges"] == []
    assert r["ambiguous_references"][0]["reason"] == "metadata_matches_multiple_works"


def test_reconcile_self_citation_counted_not_edge():
    rows = [rec(openalex_id="W1", doi="10.5555/self", referenced_works=["W1"],
                references=None),
            rec("Crossref", doi="10.5555/SELF", reference=[{"DOI": "https://doi.org/10.5555/self"}])]
    r = reconcile_citation_edges(rows)
    assert r["edges"] == [] and r["coverage"]["self_citation_entries"] == 2


def test_reconcile_cycle_is_preserved():
    rows = [rec(openalex_id="W1", referenced_works=["W2"]), rec(openalex_id="W2", referenced_works=["W3"]),
            rec(openalex_id="W3", referenced_works=["W1"])]
    g = build_reconciled_citation_graph(rows)
    assert len(g["edges"]) == 3 and len(g["components"]) == 1


def test_reconcile_retracted_record_flagged_not_dropped():
    rows = [rec(openalex_id="W1", is_retracted=True, title="Retracted synthetic work"),
            rec("Crossref", openalex_id="W1", crossref_update_to=[{"type": "retraction"}]),
            rec(openalex_id="W2", referenced_works=["W1"])]
    r = reconcile_citation_edges(rows)
    node = next(n for n in r["nodes"] if n["cluster_id"] == "openalex:W1")
    assert node["is_retracted"] and node["retraction_signal_providers"] == ["crossref", "openalex"]
    assert len(r["edges"]) == 1 and r["coverage"]["retracted_nodes"] == 1


def test_reconcile_provider_disagreement_reported():
    rows = [rec("OpenAlex", openalex_id="W1", doi="10.5555/a", referenced_works=["W2"]),
            rec("Crossref", doi="10.5555/a", reference=[{"DOI": "10.5555/zzz"}]),
            rec(openalex_id="W2")]
    r = reconcile_citation_edges(rows)
    assert r["edges"][0]["corroboration"] == "1/2"
    assert r["coverage"]["edges_not_reported_by_some_reporting_provider"] == 1


@pytest.mark.parametrize("payload", [
    [], [rec()], [rec(openalex_id="W1", referenced_works=None)], [rec(openalex_id="W1", referenced_works="")],
    [rec(openalex_id="W1", referenced_works=[None, "", {}])], ["not a dict", rec(openalex_id="W1")],
])
def test_edge_empty_or_partial_provider_data(payload):
    r = reconcile_citation_edges(payload)
    c = r["coverage"]
    assert c["accounting_balanced"] and r["edges"] == []
    assert c["input_records"] == len(payload)
    assert c["invalid_records"] == sum(1 for p in payload if not isinstance(p, dict))


def test_failure_reconcile_rejects_non_list():
    with pytest.raises(TypeError):
        reconcile_citation_edges({"not": "a list"})


@pytest.mark.parametrize("bad", [-0.1, 1.5])
def test_failure_min_confidence_bounds(bad):
    with pytest.raises(ValueError):
        build_reconciled_citation_graph(corpus(), min_confidence=bad)


def test_min_confidence_excludes_but_counts_medium_edges():
    rows = [rec(doi="10.5555/s", title="Source synthetic paper here",
                references=[{"article-title": T, "year": 2020, "author": "Lee"}]),
            rec(openalex_id="W7", title=T, year=2020, authors="Ann Lee")]
    g = build_reconciled_citation_graph(rows, min_confidence=0.9)
    assert g["edges"] == [] and g["coverage"]["reconciliation"]["edges_excluded_below_min_confidence"] == 1


def test_unresolved_citing_observation_is_reported():
    r = reconcile_citation_edges([rec(openalex_id="W1")],
                                 observations=[{"citing": "W404", "cited": "W1", "provider": "openalex"}, "junk"])
    assert r["edges"] == [] and r["coverage"]["unresolved_citing_observations"] == 2


# ---------------------------------------------------------------- properties: order independence, idempotence
def random_corpus(seed, n=8):
    rnd = random.Random(seed)
    rows = []
    for i in range(n):
        doi = f"10.5555/r{i}"
        variants = rnd.sample(["oa", "cr", "s2", "meta"], k=rnd.randint(1, 3))
        refs = [f"W{j}" for j in rnd.sample(range(n + 3), k=rnd.randint(0, 4))]
        title = f"Random synthetic work number {i}"
        for v in variants:
            if v == "oa":
                rows.append(rec("OpenAlex", openalex_id=f"W{i}", doi=doi, title=title, year=2000 + i,
                                authors=f"Au{i} Family{i}", referenced_works=refs))
            elif v == "cr":
                rows.append(rec("Crossref", doi=doi.upper(), title=title, year=2000 + i, authors=f"Au{i} Family{i}",
                                reference=[{"DOI": f"10.5555/r{j}"} for j in rnd.sample(range(n + 2), k=2)]))
            elif v == "s2":
                rows.append(rec("Semantic Scholar", doi=f"https://doi.org/{doi}", title=title, year=2000 + i,
                                authors=f"Au{i} Family{i}", references=[{"title": f"Random synthetic work number {j}",
                                                                         "year": 2000 + j, "authors": [{"name": f"Au{j} Family{j}"}]}
                                                                        for j in rnd.sample(range(n), k=1)]))
            else:
                rows.append(rec("Europe PMC", title=title, year=2000 + i, authors=f"Au{i} Family{i}"))
    if rnd.random() < 0.5:
        rows.append(rec("OpenAlex", openalex_id="W0", doi="10.5555/conflict"))  # adversarial conflict
    return rows


@pytest.mark.parametrize("seed", range(10))
def test_property_identity_resolution_is_order_independent(seed):
    rows = random_corpus(seed)
    base = cluster_signature(resolve_identities(rows))
    rnd = random.Random(seed + 100)
    for _ in range(3):
        shuffled = rows[:]
        rnd.shuffle(shuffled)
        assert cluster_signature(resolve_identities(shuffled)) == base


@pytest.mark.parametrize("seed", range(10))
def test_property_reconciliation_is_order_independent(seed):
    rows = random_corpus(seed)
    base = recon_signature(reconcile_citation_edges(rows))
    rnd = random.Random(seed + 200)
    shuffled = rows[:]
    rnd.shuffle(shuffled)
    assert recon_signature(reconcile_citation_edges(shuffled)) == base


@pytest.mark.parametrize("seed", range(6))
def test_property_reconciliation_idempotent_under_duplication(seed):
    rows = random_corpus(seed)
    once = reconcile_citation_edges(rows)
    twice = reconcile_citation_edges(rows + [dict(r) for r in rows])
    assert canon(once["edges"]) == canon(twice["edges"])
    assert [n["cluster_id"] for n in once["nodes"]] == [n["cluster_id"] for n in twice["nodes"]]


@pytest.mark.parametrize("seed", range(6))
def test_property_accounting_always_balanced_and_no_uncertain_merge(seed):
    rows = random_corpus(seed, n=10)
    r = reconcile_citation_edges(rows)
    c = r["coverage"]
    assert c["accounting_balanced"]
    for e in r["edges"]:
        assert 0 < e["confidence"] <= 1 and e["source"] != e["target"]
    for node in r["nodes"]:  # no node ever holds two DOIs
        members_dois = {normalize_doi(x.get("doi")) for x in rows if normalize_doi(x.get("doi"))}
        assert node["doi"] is None or node["doi"] in members_dois


def test_property_resolution_of_reconciled_nodes_is_fixed_point():
    r = reconcile_citation_edges(corpus())
    again = resolve_identities([{"doi": n["doi"], "openalex_id": n["openalex_id"], "title": n["title"],
                                 "year": n["year"]} for n in r["nodes"]])
    assert len(again["clusters"]) == len(r["nodes"])


# ---------------------------------------------------------------- expansion
def graph_fetcher(adj, page_size=2, log=None, repeat_cursor_for=None, fail_for=None, malformed_for=None):
    """Synthetic paginated provider over an adjacency dict {W: [W, ...]}."""
    def fetch(work_id, direction, cursor):
        if log is not None:
            log.append((work_id, direction, cursor))
        if fail_for and work_id in fail_for:
            raise ConnectionError("synthetic outage with secret=abc123")
        if malformed_for and work_id in malformed_for:
            return {"items": []}
        if direction == "backward":
            targets = adj.get(work_id, [])
        else:
            targets = sorted(k for k, v in adj.items() if work_id in v)
        start = int(cursor or 0)
        chunk = targets[start:start + page_size]
        nxt = str(start + page_size) if start + page_size < len(targets) else None
        if repeat_cursor_for and work_id in repeat_cursor_for and nxt:
            nxt = cursor or "0"
        return {"results": [rec(openalex_id=t, title=f"Synthetic {t} work title") for t in chunk], "next_cursor": nxt}
    return fetch


ADJ = {"W1": ["W2", "W3", "W4"], "W2": ["W5"], "W3": ["W5", "W6"], "W4": [], "W5": ["W1"], "W6": ["W6", "W7"]}


def test_expansion_pagination_collects_all_pages():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ), provider="openalex", max_depth=1)
    assert {e["cited"] for e in out["edges"]} == {"openalex:W2", "openalex:W3", "openalex:W4"}
    assert out["coverage"]["requests_used"] == 2 and out["work_status"]["openalex:W1|backward"] == "complete"


def test_expansion_depth_two_handles_cycle_and_self_reference():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ), max_depth=3, max_requests=100)
    keys = {e["citing"] + ">" + e["cited"] for e in out["edges"]}
    assert "openalex:W5>openalex:W1" in keys  # cycle edge kept, node not re-expanded
    assert out["coverage"]["self_reference_results"] == 1  # W6 -> W6
    assert out["coverage"]["nodes"] == 7


def test_expansion_forward_direction_reverses_edges():
    out = expand_citation_frontier(["W5"], graph_fetcher(ADJ), direction="forward", max_depth=1)
    assert {(e["citing"], e["cited"]) for e in out["edges"]} == {("openalex:W2", "openalex:W5"), ("openalex:W3", "openalex:W5")}


@pytest.mark.parametrize("max_nodes", [1, 2, 3, 5])
def test_boundary_node_bound_never_exceeded(max_nodes):
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ), max_depth=3, max_nodes=max_nodes, max_requests=100)
    assert out["coverage"]["nodes"] <= max_nodes
    if max_nodes < 7:
        assert out["coverage"]["results_dropped_by_node_bound"] > 0 and not out["coverage"]["complete"]


@pytest.mark.parametrize("max_requests", [0, 1, 2, 3])
def test_boundary_request_budget_never_exceeded(max_requests):
    log = []
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, log=log), max_depth=3, max_requests=max_requests)
    assert len(log) <= max_requests and out["coverage"]["requests_used"] == len(log)
    assert out["stopped_reason"] == "request_budget_exhausted"


def test_boundary_depth_zero_makes_no_requests():
    log = []
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, log=log), max_depth=0)
    assert log == [] and out["stopped_reason"] == "depth_bound_reached" and out["coverage"]["nodes"] == 1


def test_boundary_page_bound_marks_incomplete():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, page_size=1), max_pages_per_work=2)
    assert out["work_status"]["openalex:W1|backward"] == "incomplete_page_bound"
    assert not out["coverage"]["complete"]


def test_adversarial_repeating_cursor_stops_without_loop():
    log = []
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, log=log, repeat_cursor_for={"W1"}), max_pages_per_work=50)
    assert out["coverage"]["cursor_repeats"] == 1 and len(log) <= 2
    assert out["work_status"]["openalex:W1|backward"] == "incomplete_cursor_repeat"


def test_adversarial_cursor_cycle_a_b_a_detected():
    seq = {None: "A", "A": "B", "B": "A"}

    def fetch(w, d, c):
        return {"results": [rec(openalex_id=f"W{100 + len(str(c))}")], "next_cursor": seq[c]}
    out = expand_citation_frontier(["W1"], fetch, max_pages_per_work=100, max_requests=100)
    assert out["coverage"]["cursor_repeats"] == 1 and out["coverage"]["requests_used"] == 3


def test_failure_fetch_error_marks_incomplete_and_redacts_message():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, fail_for={"W1"}))
    assert out["work_status"]["openalex:W1|backward"] == "incomplete_fetch_error"
    assert "secret" not in canon(out) and not out["coverage"]["complete"]


def test_failure_circuit_breaker_halts_after_consecutive_errors():
    log = []
    out = expand_citation_frontier(["W1", "W2", "W3", "W4"], graph_fetcher(ADJ, log=log, fail_for={"W1", "W2", "W3", "W4"}),
                                   max_consecutive_errors=2)
    assert out["stopped_reason"] == "circuit_open_consecutive_errors" and len(log) == 2


def test_failure_malformed_page_is_not_treated_as_empty():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ, malformed_for={"W1"}))
    assert out["coverage"]["malformed_pages"] == 1
    assert out["work_status"]["openalex:W1|backward"] == "incomplete_malformed_page"


def test_failure_unidentifiable_results_counted():
    def fetch(w, d, c):
        return {"results": [{"title": "No identifier synthetic"}, "junk", rec(openalex_id="W9")], "next_cursor": None}
    out = expand_citation_frontier(["W1"], fetch)
    assert out["coverage"]["unidentifiable_results"] == 2 and out["coverage"]["nodes"] == 2
    assert not out["coverage"]["complete"]


@pytest.mark.parametrize("kwargs", [{"max_depth": -1}, {"max_nodes": 0}, {"max_requests": True},
                                    {"max_pages_per_work": 0}, {"direction": "sideways"}, {"max_depth": 1.5}])
def test_failure_invalid_bounds_rejected(kwargs):
    with pytest.raises(ValueError):
        expand_citation_frontier(["W1"], graph_fetcher(ADJ), **kwargs)


def test_edge_invalid_seeds_counted():
    out = expand_citation_frontier(["", "nonsense", None, "W1"], graph_fetcher(ADJ), max_depth=0)
    assert out["coverage"]["invalid_seeds"] == 3 and out["coverage"]["seeds_accepted"] == 1


def random_adj(seed, n=30):
    rnd = random.Random(seed)
    return {f"W{i}": [f"W{rnd.randrange(n)}" for _ in range(rnd.randint(0, 6))] for i in range(n)}


@pytest.mark.parametrize("seed", range(8))
def test_property_frontier_bounds_hold_on_random_graphs(seed):
    rnd = random.Random(seed)
    max_nodes, max_requests = rnd.randint(1, 20), rnd.randint(0, 25)
    log = []
    out = expand_citation_frontier([f"W{rnd.randrange(30)}" for _ in range(3)],
                                   graph_fetcher(random_adj(seed), page_size=rnd.randint(1, 3), log=log),
                                   direction=rnd.choice(["backward", "forward", "both"]), max_depth=rnd.randint(0, 4),
                                   max_nodes=max_nodes, max_requests=max_requests)
    assert out["coverage"]["nodes"] <= max_nodes and len(log) <= max_requests
    node_keys = {exp_mod.work_key(r) for r in out["records"]}
    assert all(e["citing"] in node_keys and e["cited"] in node_keys for e in out["edges"])


@pytest.mark.parametrize("seed", range(4))
def test_determinism_expansion_repeatable(seed):
    a = expand_citation_frontier(["W0", "W1"], graph_fetcher(random_adj(seed)), max_depth=2, max_requests=40)
    b = expand_citation_frontier(["W1", "W0"], graph_fetcher(random_adj(seed)), max_depth=2, max_requests=40)
    assert canon(a["edges"]) == canon(b["edges"]) and a["coverage"] == b["coverage"]


def test_determinism_reconciled_graph_repeatable():
    assert canon(build_reconciled_citation_graph(corpus())) == canon(build_reconciled_citation_graph(corpus()))


def test_determinism_coauthor_network_repeatable_under_shuffle():
    rows = coauthor_corpus()
    base = canon(build_coauthor_network(rows))
    for perm in itertools.islice(itertools.permutations(rows), 0, 24, 5):
        assert canon(build_coauthor_network(list(perm))) == base


# ---------------------------------------------------------------- integration
def test_integration_expansion_to_reconciled_graph():
    out = expand_citation_frontier(["W1"], graph_fetcher(ADJ), max_depth=2, max_requests=50)
    obs = expansion_observations(out)
    g = build_reconciled_citation_graph([dict(r) for r in out["records"]], observations=obs)
    assert len(g["edges"]) == len(out["edges"]) - 0
    assert all(e["confidence_label"] == "high" for e in g["edges"])
    assert "reconciliation" in g["coverage"] and g["coverage"]["reconciliation"]["accounting_balanced"]


def test_integration_reconciled_graph_keeps_standard_analytics():
    g = build_reconciled_citation_graph(corpus())
    assert g["schema_version"] == "1.1" and g["direction"] == "citing_work_to_cited_work"
    assert {"co_citation", "bibliographic_coupling", "diagnostics", "components"} <= set(g)
    assert g["diagnostics"]["unique_nodes"] == 3


def test_integration_conflict_singletons_not_remerged_by_graph_aliases():
    rows = [rec(doi="10.5555/x", openalex_id="W1"), rec(doi="10.5555/x", openalex_id="W2"),
            rec(openalex_id="W9", referenced_works=["W1", "W2"])]
    g = build_reconciled_citation_graph(rows)
    assert g["diagnostics"]["unique_nodes"] == 3
    assert g["coverage"]["reconciliation"]["ambiguous_reference_entries"] >= 0


def test_integration_every_graph_output_has_coverage_denominators():
    for g in (build_citation_graph(corpus()), build_reconciled_citation_graph(corpus())):
        assert g["coverage"]["reference_list_coverage"]["denominator"] >= 1
    assert "coverage" in expand_citation_frontier(["W1"], graph_fetcher(ADJ))
    assert "coverage" in build_coauthor_network(coauthor_corpus())


def test_integration_cocitation_cosine_normalization():
    rows = [{"title": "A", "openalex_id": "W1", "referenced_works": ["W3", "W4"]},
            {"title": "B", "openalex_id": "W2", "referenced_works": ["W3"]},
            {"title": "C", "openalex_id": "W3"}, {"title": "D", "openalex_id": "W4"}]
    g = build_citation_graph(rows)
    pair = g["co_citation"][0]
    assert pair["shared_citers"] == 1 and pair["salton_cosine"] == round(1 / (2 ** 0.5), 6)


def test_integration_openalex_fetcher_uses_provider_get(monkeypatch):
    calls = []

    def fake_get(url, params=None, headers=None, timeout=25):
        calls.append((url, dict(params)))
        if params["cursor"] == "*":
            return {"results": [{"id": "https://openalex.org/W2", "title": "Synthetic"}], "meta": {"next_cursor": "c2"}}
        return {"results": [{"id": "https://openalex.org/W3", "title": "Synthetic"}], "meta": {"next_cursor": None}}
    monkeypatch.setattr("sycophancy_search.providers._get", fake_get)
    out = expand_citation_frontier(["W1"], exp_mod.openalex_fetch_page, provider="openalex")
    assert [c[1]["filter"] for c in calls] == ["cited_by:W1", "cited_by:W1"]
    assert [c[1]["cursor"] for c in calls] == ["*", "c2"] and out["coverage"]["edges"] == 2


def test_integration_semantic_scholar_fetcher_offset_paging(monkeypatch):
    def fake_get(url, params=None, headers=None, timeout=25):
        assert url.endswith("/references")
        if params["offset"] == 0:
            return {"data": [{"citedPaper": {"paperId": "d" * 40, "title": "S"}}], "next": 100}
        return {"data": [{"citedPaper": {"paperId": "e" * 40, "externalIds": {"DOI": "10.5555/E"}}}]}
    monkeypatch.setattr("sycophancy_search.providers._get", fake_get)
    out = expand_citation_frontier(["a" * 40], exp_mod.semantic_scholar_fetch_page, provider="semantic_scholar")
    assert out["coverage"]["edges"] == 2 and out["coverage"]["requests_used"] == 2


def test_integration_crossref_fetcher_keeps_doi_asserted_by(monkeypatch):
    monkeypatch.setattr("sycophancy_search.providers._get", lambda url, params=None, headers=None, timeout=25: {
        "message": {"reference": [{"DOI": "10.5555/R1", "doi-asserted-by": "crossref"}, {"unstructured": "free text"}]}})
    out = expand_citation_frontier(["10.5555/src"], exp_mod.crossref_fetch_page, provider="crossref")
    assert out["coverage"]["edges"] == 1 and out["coverage"]["unidentifiable_results"] == 1
    assert out["records"][1]["doi_asserted_by"] == "crossref"


@pytest.mark.parametrize("fetcher,bad_id", [(exp_mod.openalex_fetch_page, "10.5555/x"),
                                            (exp_mod.semantic_scholar_fetch_page, "../../etc"),
                                            (exp_mod.crossref_fetch_page, "W1")])
def test_failure_fetchers_reject_invalid_ids_without_network(monkeypatch, fetcher, bad_id):
    monkeypatch.setattr("sycophancy_search.providers._get", lambda *a, **k: pytest.fail("network attempted"))
    with pytest.raises(ValueError):
        fetcher(bad_id, "backward", None)


# ---------------------------------------------------------------- authors
def au(name, orcid=None, aff=None):
    d = {"display_name": name}
    if orcid:
        d["orcid"] = orcid
    if aff:
        d["affiliations"] = [aff]
    return d


def coauthor_corpus():
    return [
        rec(openalex_id="W1", authorships=[au("Wei Wang", ORCID_A, "Univ North"), au("Ana Silva", aff="Univ North")]),
        rec(openalex_id="W2", authorships=[au("Wei Wang", ORCID_B, "Univ South"), au("Tom Ross")]),
        rec(openalex_id="W3", authorships=[au("Wei Wang", aff="Univ North"), au("Ana Silva")]),
        rec(openalex_id="W4", authorships=[au("Wei Wang"), au("Kim Ode")]),
        rec("Crossref", openalex_id="W1", authors=[{"given": "Wei", "family": "Wang", "ORCID": "https://orcid.org/" + ORCID_A},
                                                   {"given": "Ana", "family": "Silva"}]),
    ]


def ents(result):
    return {e["entity_id"]: e for e in result["entities"]}


def test_authors_homonyms_with_distinct_orcids_never_merge():
    d = disambiguate_authors(coauthor_corpus())
    assert "orcid:" + ORCID_A in ents(d) and "orcid:" + ORCID_B in ents(d)


def test_authors_non_orcid_mention_linked_by_coauthor_and_affiliation():
    d = disambiguate_authors(coauthor_corpus())
    assert set(ents(d)["orcid:" + ORCID_A]["works"]) == {"openalex:W1", "openalex:W3"}


def test_authors_mention_without_evidence_stays_singleton():
    d = disambiguate_authors(coauthor_corpus())
    w4 = [e for e in d["entities"] if e["works"] == ["openalex:W4"] and e["display_name"] == "Wei Wang"]
    assert len(w4) == 1 and w4[0]["basis"] == "singleton"


def test_authors_cross_provider_duplicate_work_not_double_counted():
    # W1 is reported by OpenAlex and Crossref; the pair must count it once.
    net = build_coauthor_network(coauthor_corpus())
    pair = [e for e in net["edges"] if "orcid:" + ORCID_A in (e["author_a"], e["author_b"])
            and "openalex:W1" in e["works"]]
    assert len(pair) == 1 and pair[0]["works"] == ["openalex:W1"] and pair[0]["shared_works"] == 1


def test_authors_mention_linking_to_two_orcids_is_ambiguous():
    rows = [rec(openalex_id="W1", authorships=[au("Lin Chen", ORCID_A, "Inst Z"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Lin Chen", ORCID_B, "Inst Z"), au("Ana Silva")]),
            rec(openalex_id="W3", authorships=[au("Lin Chen", aff="Inst Z"), au("Ana Silva")])]
    d = disambiguate_authors(rows)
    e = ents(d)
    assert e["orcid:" + ORCID_A]["works"] == ["openalex:W1"] and e["orcid:" + ORCID_B]["works"] == ["openalex:W2"]
    assert d["coverage"]["ambiguous_mentions_kept_separate"] >= 1


def test_authors_mention_evidenced_for_two_orcids_stays_separate():
    # W2's Lin Chen shares a co-author with both ORCID holders -> ambiguous singleton.
    # W3's Lin Chen shares a co-author only with the ORCID_B holder -> linked to B by rule.
    rows = [rec(openalex_id="W1", authorships=[au("Lin Chen", ORCID_A, "Inst Z"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Lin Chen", aff="Inst Z"), au("Ana Silva"), au("Bo Yu")]),
            rec(openalex_id="W3", authorships=[au("Lin Chen", aff="Inst Z"), au("Bo Yu")]),
            rec(openalex_id="W4", authorships=[au("Lin Chen", ORCID_B, "Inst Z"), au("Bo Yu")])]
    d = disambiguate_authors(rows)
    e = ents(d)
    assert e["orcid:" + ORCID_A]["works"] == ["openalex:W1"]
    assert e["orcid:" + ORCID_B]["works"] == ["openalex:W3", "openalex:W4"]
    w2 = [x for x in d["entities"] if x["display_name"] == "Lin Chen" and x["works"] == ["openalex:W2"]]
    assert len(w2) == 1 and "ambiguous_not_merged" in w2[0]["flags"]


def test_authors_chain_bridging_two_orcids_fails_closed():
    # Each non-ORCID mention has a single ORCID candidate, but the chain W2-W3
    # would bridge ORCID_A and ORCID_B into one component: must split back.
    rows = [rec(openalex_id="W1", authorships=[au("Lin Chen", ORCID_A, "Inst Z"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Lin Chen", aff="Inst Z"), au("Ana Silva"), au("Cy Dee")]),
            rec(openalex_id="W3", authorships=[au("Lin Chen", aff="Inst Z"), au("Cy Dee"), au("Bo Yu")]),
            rec(openalex_id="W4", authorships=[au("Lin Chen", ORCID_B, "Inst Z"), au("Bo Yu")])]
    d = disambiguate_authors(rows)
    e = ents(d)
    assert e["orcid:" + ORCID_A]["works"] == ["openalex:W1"] and e["orcid:" + ORCID_B]["works"] == ["openalex:W4"]
    assert sum(1 for x in d["entities"] if x["display_name"] == "Lin Chen") == 4


def test_authors_initials_never_link():
    rows = [rec(openalex_id="W1", authorships=[au("J. Smith"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("J. Smith"), au("Ana Silva")])]
    d = disambiguate_authors(rows)
    assert sum(1 for e in d["entities"] if e["display_name"] == "J. Smith") == 2


def test_authors_disjoint_affiliations_block_link():
    rows = [rec(openalex_id="W1", authorships=[au("Maria Garcia", aff="Inst A"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Maria Garcia", aff="Inst B"), au("Ana Silva")])]
    assert sum(1 for e in disambiguate_authors(rows)["entities"] if e["display_name"] == "Maria Garcia") == 2


def test_authors_affiliation_alone_is_insufficient():
    rows = [rec(openalex_id="W1", authorships=[au("Maria Garcia", aff="Inst A"), au("Pat Doe")]),
            rec(openalex_id="W2", authorships=[au("Maria Garcia", aff="Inst A"), au("Lee Roe")])]
    assert sum(1 for e in disambiguate_authors(rows)["entities"] if e["display_name"] == "Maria Garcia") == 2


def test_authors_same_name_twice_on_one_paper_stays_two_people():
    rows = [rec(openalex_id="W1", authorships=[au("Wei Zhang"), au("Wei Zhang"), au("Ana Silva")]),
            rec("Crossref", openalex_id="W1", authors="Wei Zhang; Wei Zhang; Ana Silva")]
    d = disambiguate_authors(rows)
    assert sum(1 for e in d["entities"] if e["display_name"] == "Wei Zhang") >= 2


def test_authors_middle_initial_conflict_blocks_link():
    rows = [rec(openalex_id="W1", authorships=[au("John A. Smith"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("John B. Smith"), au("Ana Silva")])]
    assert sum(1 for e in disambiguate_authors(rows)["entities"] if "Smith" in e["display_name"]) == 2


def test_authors_invalid_orcid_ignored_and_counted():
    rows = [rec(openalex_id="W1", authorships=[au("Ana Silva", "0000-0002-1825-0098")])]
    d = disambiguate_authors(rows)
    assert d["coverage"]["invalid_orcids"] == 1 and d["entities"][0]["orcid"] is None


def test_authors_accent_and_comma_forms_link_with_evidence():
    rows = [rec(openalex_id="W1", authorships=[au("José Núñez", aff="Inst A"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Nunez, Jose", aff="Inst A"), au("Silva, Ana")])]
    assert sum(1 for e in disambiguate_authors(rows)["entities"] if "N" in e["display_name"]) == 1


def test_authors_records_without_author_lists_counted():
    d = disambiguate_authors([rec(openalex_id="W1"), rec(openalex_id="W2", authorships=[])])
    assert d["coverage"]["records_without_author_list"] == 2 and d["entities"] == []


def test_coauthor_network_marks_disambiguation_and_limitations():
    net = build_coauthor_network(coauthor_corpus())
    assert net["disambiguation_performed"] and net["limitations"]
    assert all(e["author_a"] < e["author_b"] for e in net["edges"])


# ---------------------------------------------------------------- Scite
@pytest.mark.parametrize("kwargs", [{}, {"api_key": "k"}, {"api_key": "k", "permitted_use_confirmed": "yes"},
                                    {"api_key": "", "permitted_use_confirmed": True, "transport": lambda *a: {}},
                                    {"api_key": "k", "permitted_use_confirmed": True}])
def test_scite_refuses_without_key_flag_and_transport(kwargs):
    with pytest.raises(SciteUnavailable):
        SciteAdapter(**kwargs)


def test_scite_parses_only_complete_statements():
    payload = {"citations": [
        {"source": "10.5555/s1", "target": "10.5555/t", "snippet": "Consistent with prior work [3].", "type": "supporting"},
        {"source": "10.5555/s2", "target": "10.5555/t", "snippet": "", "type": "contrasting"},
        {"source": "", "target": "10.5555/t", "snippet": "x"},
        {"source": "10.5555/s3", "target": "10.5555/other", "snippet": "y"},
        {"source": "10.5555/s4", "target": "10.5555/T", "snippet": "z", "type": "made-up-class"},
        "junk"]}
    out = parse_scite_statements(payload, "10.5555/t")
    assert out["coverage"]["received"] == 6 and out["coverage"]["accepted"] == 2
    assert sum(out["coverage"]["rejected"].values()) == 4
    assert {s["classification"] for s in out["statements"]} == {"supporting", "unclassified"}


def test_scite_transport_error_returns_unavailable_not_fabricated():
    def boom(*a):
        raise TimeoutError("token=SECRET")
    a = SciteAdapter("KEY123", permitted_use_confirmed=True, transport=boom)
    out = a.citation_statements("10.5555/t")
    assert out["status"] == "unavailable" and out["statements"] == [] and "SECRET" not in canon(out)
    assert "KEY123" not in repr(a)


def test_scite_malformed_response():
    out = parse_scite_statements({"unexpected": 1}, "10.5555/t")
    assert out["status"] == "malformed_response" and out["statements"] == []


# ---------------------------------------------------------------- gap-hunting regressions
@pytest.mark.parametrize("ref", ["DOI:10.5555/B", "doi.org/10.5555/b", "https://doi.org/10.5555%2Fb", "doi: 10.5555/b"])
def test_regression_base_graph_resolves_doi_prefix_variants(ref):
    rows = [{"title": "A", "doi": "10.5555/a", "references": [ref]}, {"title": "B", "doi": "10.5555/B"}]
    assert len(build_citation_graph(rows)["edges"]) == 1


def test_regression_expansion_merges_identifier_variants_of_same_work():
    # Seed is known by OpenAlex ID; a later page returns the same work with a DOI too.
    def fetch(w, d, c):
        if w == "W1":
            return {"results": [rec(openalex_id="W2", doi="10.5555/two")], "next_cursor": None}
        return {"results": [rec(openalex_id="W1", doi="10.5555/one")], "next_cursor": None}
    out = expand_citation_frontier(["W1"], fetch, provider="openalex", max_depth=3)
    assert out["coverage"]["nodes"] == 2 and out["coverage"]["requests_used"] == 2
    assert {(e["citing"], e["cited"]) for e in out["edges"]} == {("openalex:W1", "doi:10.5555/two"),
                                                                 ("doi:10.5555/two", "openalex:W1")}


def test_regression_expansion_uses_provider_specific_identifier():
    seen = []

    def fetch(w, d, c):
        seen.append(w)
        return {"results": [rec(doi="10.5555/only-doi", title="Doi only synthetic")], "next_cursor": None}
    out = expand_citation_frontier([rec(openalex_id="W1", doi="10.5555/one")], fetch, provider="openalex", max_depth=2)
    assert seen == ["W1"]  # never the DOI to an OpenAlex-ID-only fetcher
    assert out["work_status"]["doi:10.5555/only-doi|backward"] == "incomplete_no_fetchable_identifier"
    assert out["coverage"]["work_directions_incomplete"] == 1


def test_regression_semantic_scholar_falls_back_to_prefixed_doi():
    seen = []

    def fetch(w, d, c):
        seen.append(w)
        return {"results": [], "next_cursor": None}
    expand_citation_frontier([rec(doi="10.5555/X")], fetch, provider="semantic_scholar")
    assert seen == ["DOI:10.5555/x"]


def test_regression_duplicate_seeds_counted():
    out = expand_citation_frontier(["W1", "https://openalex.org/W1", "W1"], graph_fetcher(ADJ), max_depth=0)
    assert out["coverage"]["duplicate_seeds"] == 2 and out["coverage"]["seeds_accepted"] == 1


def test_regression_inputs_not_mutated():
    rows = corpus()
    before = canon(rows)
    build_reconciled_citation_graph(rows)
    disambiguate_authors(coauthor_corpus())
    expand_citation_frontier([rows[0]], graph_fetcher(ADJ))
    assert canon(rows) == before


def test_regression_metadata_merged_citing_work_caps_edge_confidence():
    rows = [rec("OpenAlex", openalex_id="W1", title=T, year=2020, authors="Ann Lee", referenced_works=["W2"]),
            rec("Europe PMC", title=T, year=2020, authors="Ann Lee"),
            rec(openalex_id="W2")]
    r = reconcile_citation_edges(rows)
    assert len(r["nodes"]) == 2 and r["edges"][0]["confidence"] == 0.7
    assert r["edges"][0]["confidence_label"] == "medium"


def test_regression_explicit_empty_reference_list_is_not_coverage():
    r = reconcile_citation_edges([rec(openalex_id="W1", referenced_works=[])])
    assert r["coverage"]["nodes_with_any_reference_list"] == 0


@pytest.mark.parametrize("raw,expected", [("10.５５５５/abc", ""), ("１０.5555/abc", ""), ("10.5555/ab c", "")])
def test_regression_doi_prefix_must_be_ascii_digits(raw, expected):
    assert normalize_doi(raw) == expected


def test_regression_fullwidth_orcid_normalized_to_ascii():
    assert normalize_orcid("０000-0002-1825-0097") == ORCID_A


def test_regression_homonym_pair_sharing_only_a_homonym_coauthor_not_merged():
    # Two unrelated "Wei Wang"s, each with an unrelated "Ana Silva" co-author:
    # a single shared co-author *name* is not evidence of the same person.
    rows = [rec(openalex_id="W1", authorships=[au("Wei Wang"), au("Ana Silva")]),
            rec(openalex_id="W2", authorships=[au("Wei Wang"), au("Ana Silva")])]
    d = disambiguate_authors(rows)
    assert len(d["entities"]) == 4


def test_regression_two_shared_coauthors_link_without_affiliation():
    rows = [rec(openalex_id="W1", authorships=[au("Wei Wang"), au("Ana Silva"), au("Tom Ross")]),
            rec(openalex_id="W2", authorships=[au("Wei Wang"), au("Ana Silva"), au("Tom Ross")])]
    d = disambiguate_authors(rows)
    assert len(d["entities"]) == 3 and all(e["basis"] == "name_coauthor_rule" for e in d["entities"])


def test_regression_conflict_singleton_references_resolve_precisely():
    rows = [rec(doi="10.5555/x", openalex_id="W1"), rec(doi="10.5555/x", openalex_id="W2"),
            rec(openalex_id="W9", referenced_works=["W1", "W2", "10.5555/x"])]
    r = reconcile_citation_edges(rows)
    assert len({e["target"] for e in r["edges"]}) == 2
    assert [a["reason"] for a in r["ambiguous_references"]] == ["identifiers_point_to_multiple_works"]


def test_boundary_large_inputs_complete_quickly():
    import time
    rows = [rec(openalex_id=f"W{i}", title=f"Shared synthetic title number {i % 400}", year=2000 + i % 3,
                authors="Ann Lee", referenced_works=[f"W{(i * 7) % 2000}"]) for i in range(2000)]
    auth = [rec(openalex_id=f"W{i}", authorships=[au("Wei Wang"), au(f"Co Author{i % 40}"), au(f"Co Other{i % 40}")])
            for i in range(3000)]
    t = time.perf_counter()
    assert reconcile_citation_edges(rows)["coverage"]["accounting_balanced"]
    assert disambiguate_authors(auth)["coverage"]["mentions_after_within_work_collapse"] == 9000
    assert time.perf_counter() - t < 20
