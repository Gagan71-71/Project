"""Synthetic validation of the P3 representation / skew audit.

ALL FIXTURES IN THIS MODULE ARE SYNTHETIC ENGINEERING DATA. They exercise code
paths and hand-computed statistics; they are not real-world evidence about any
literature, population or provider, and no result here is a scientific finding.
"""
from __future__ import annotations

import copy
import json
import math
import random

import pytest

from sycophancy_search.representation_audit import (
    CONFLICTING, INVALID, MULTIPLE, NOT_REPORTED, STANDARD_DIMENSION_KEYS,
    audit_representation, build_representation_audit, classify_record, concentration_indices,
    finding_direction_signal, find_duplicates, normalize_category, provider_coverage,
    representation_sensitivity, request_reweighting, wilson_interval,
)

SYNTHETIC = "synthetic engineering data"


# --------------------------------------------------------------------------- synthetic generator
_POOLS = {
    "geography": ["US", "usa", "United States", "UK", "México", "Mexico", "中国", "Côte d'Ivoire",
                  "cote d'ivoire", "Kenya", None, "", "N/A", "unknown", ["US", "UK"]],
    "language": ["en", "English", "ENGLISH", "es", "español", "中文", None, "not reported"],
    "study_design": ["RCT", "randomised controlled trial", "cohort", "Case Control", "survey", None],
    "year": [2019, "2021-03-04", 2023.0, "20xx", 1200, None, True],
    "finding_direction": ["positive", "null", "No effect", "negative", "mixed", None, "NR"],
    "access_status": [True, False, "gold", "closed", None],
    "sources": [["OpenAlex"], ["Crossref"], ["OpenAlex", "Crossref"], ["PubMed"], []],
    "discipline": ["Medicine", "medicine ", "Computer  Science", "computer science", None],
    "sex_gender_reporting": ["both", "sex", "Gender", "conflated", None, ""],
}


def synthetic_corpus(seed: int, n: int) -> list[dict]:
    """Deterministic synthetic corpus (engineering data, not evidence)."""
    rng = random.Random(seed)
    rows = []
    for i in range(n):
        row = {"record_id": f"syn-{seed}-{i}", "fixture": SYNTHETIC}
        for field, pool in _POOLS.items():
            if rng.random() < 0.85:
                row[field] = copy.deepcopy(rng.choice(pool))
        rows.append(row)
    return rows


def dim(result, name):
    return result["dimensions"][name]


def labels(result, name):
    return {g["label"]: g["count"] for g in dim(result, name)["groups"]}


# =========================================================================== UNIT (normalisation)
@pytest.mark.parametrize("dimension,value,expected", [
    ("geography", "US", "United States"),
    ("geography", "u.s.a.", "United States"),
    ("geography", "  United   States of America ", "United States"),
    ("geography", "UK", "United Kingdom"),
    ("geography", "Great Britain", "United Kingdom"),
    ("geography", "México", "Mexico"),
    ("geography", "MEXICO", "Mexico"),
    ("geography", "中国", "China"),
    ("geography", "cote d’ivoire", "Côte d'Ivoire"),
    ("geography", "Turkey", "Türkiye"),
    ("geography", "Korea, Republic of", "South Korea"),
    ("geography", "global", "multinational"),
    ("language", "eng", "English"),
    ("language", "Español", "Spanish"),
    ("language", "日本語", "Japanese"),
    ("access_status", True, "open"),
    ("access_status", False, "closed"),
    ("access_status", "Gold", "open"),
    ("access_status", "paywalled", "closed"),
    ("finding_direction", "null", "null"),
    ("finding_direction", "Non-significant", "null"),
    ("finding_direction", "supported", "positive"),
    ("finding_direction", "inconclusive", "mixed"),
    ("study_design", "RCT", "randomized controlled trial"),
    ("study_design", "Randomised Controlled Trial", "randomized controlled trial"),
    ("study_design", "meta analysis", "meta-analysis"),
    ("sex_gender_reporting", "both", "sex and gender reported"),
    ("sex_gender_reporting", "Sex", "sex only"),
    ("year", 2021, "2020-2024"),
    ("year", "2019-07-01", "2015-2019"),
    ("year", 2023.0, "2020-2024"),
    ("discipline", "  Computer\tScience ", "Computer Science"),
])
def test_unit_normalize_category_reported(dimension, value, expected):
    status, _, display = normalize_category(dimension, value)
    assert status == "reported"
    assert display == expected


@pytest.mark.parametrize("value", [None, "", "   ", "N/A", "na", "NR", "Not Reported", "unknown",
                                   "NULL", "-", float("nan"), "not stated"])
def test_unit_missing_tokens_are_not_reported(value):
    assert normalize_category("discipline", value)[0] == "not_reported"


@pytest.mark.parametrize("dimension,value", [
    ("year", "20xx"), ("year", 1200), ("year", 2500), ("year", True), ("year", 2021.5),
    ("year", float("inf")), ("discipline", {"nested": "dict"}), ("discipline", float("inf")),
])
def test_unit_invalid_values_are_invalid_not_missing(dimension, value):
    assert normalize_category(dimension, value)[0] == "invalid"


def test_unit_year_bin_width_one_keeps_raw_year():
    assert normalize_category("year", 2021, year_bin_width=1)[2] == "2021"


# =========================================================================== EDGE / BOUNDARY
def test_edge_empty_corpus_reports_zero_denominator():
    r = audit_representation([], ["geography"])
    d = dim(r, "geography")
    assert d["denominator"] == 0 and d["observed"] == 0 and d["missing"] == 0
    assert d["wilson_missing_rate"] is None and d["concentration"]["hhi"] is None
    assert d["flag_status"] == "insufficient_sample" and d["flags"] == []


def test_edge_single_record():
    d = dim(audit_representation([{"country": "US"}], ["geography"]), "geography")
    assert d["observed"] == 1 and d["groups"][0]["wilson_share_of_observed_records"][1] == 1.0
    assert d["flags"] == []  # too small to flag


def test_edge_all_missing_dimension():
    rows = [{"country": v} for v in (None, "", "N/A", "unknown")] * 6
    d = dim(audit_representation(rows, ["geography"]), "geography")
    assert d["missing"] == 24 and d["observed"] == 0 and d["groups"] == []
    assert any(f["flag"] == "high_missingness" for f in d["flags"])


def test_edge_one_stratum_is_flagged_single_stratum():
    rows = [{"language": "en"} for _ in range(25)]
    d = dim(audit_representation(rows, ["language"]), "language")
    assert d["concentration"]["hhi"] == 1.0 and d["concentration"]["normalized_hhi"] == 1.0
    assert [f["flag"] for f in d["flags"]] == ["single_stratum"]


def test_edge_flags_withheld_just_below_threshold():
    rows = [{"x": "a"}] * 18 + [{"x": "b"}]
    d = dim(audit_representation(rows, ["x"], min_n_for_flags=20), "x")
    assert d["flag_status"] == "insufficient_sample" and d["flags"] == []


def test_edge_flags_evaluated_at_threshold():
    rows = [{"x": "a"}] * 19 + [{"x": "b"}]
    d = dim(audit_representation(rows, ["x"], min_n_for_flags=20), "x")
    assert d["flag_status"] == "evaluated"


def test_edge_wilson_n_zero_is_none():
    assert wilson_interval(0, 0) is None


def test_edge_empty_list_value_is_not_reported():
    assert classify_record({"countries": []}, "geography")["status"] == "not_reported"


def test_edge_zero_dimensions_list():
    r = audit_representation([{"x": 1}], [])
    assert r["dimensions"] == {} and r["record_count"] == 1


def test_edge_default_dimensions_are_standard_set():
    r = audit_representation([{"country": "US"}])
    assert tuple(r["dimensions"]) == STANDARD_DIMENSION_KEYS and len(STANDARD_DIMENSION_KEYS) == 13


def test_edge_provider_coverage_empty():
    assert provider_coverage([])["providers"] == []


def test_edge_sensitivity_empty_corpus():
    s = representation_sensitivity([], "geography")
    assert s["runs"] == [] and s["robust"] is True and s["most_influential_group"] is None


# =========================================================================== ADVERSARIAL
def test_adversarial_mixed_case_and_alias_categories_merge():
    rows = [{"country": v} for v in ("US", "us", "USA", "U.S.", "united states", "United States of America")]
    assert labels(audit_representation(rows, ["geography"]), "geography") == {"United States": 6}


def test_adversarial_unicode_country_names_merge_with_ascii():
    rows = [{"country": v} for v in ("México", "Mexico", "MÉXICO", "Côte d'Ivoire", "Cote d'Ivoire")]
    assert labels(audit_representation(rows, ["geography"]), "geography") == {"Mexico": 3, "Côte d'Ivoire": 2}


def test_adversarial_unknown_category_display_is_order_invariant():
    rows = [{"x": "Foo"}, {"x": "foo"}, {"x": "FOO"}, {"x": "foo"}]
    a = labels(audit_representation(rows, ["x"]), "x")
    b = labels(audit_representation(list(reversed(rows)), ["x"]), "x")
    assert a == b == {"foo": 4}


def test_adversarial_duplicates_counted_as_supplied_but_reported():
    rows = [{"doi": "10.1/A", "country": "US"}, {"doi": "https://doi.org/10.1/a", "country": "US"}]
    r = audit_representation(rows, ["geography"])
    assert r["record_count"] == 2 and r["duplicates"]["redundant_records"] == 1


def test_adversarial_duplicates_collapsed_when_requested():
    rows = [{"doi": "10.1/A", "country": "US"}, {"doi": "doi:10.1/a", "country": "usa"}, {"country": "UK"}]
    r = audit_representation(rows, ["geography"], deduplicate=True)
    assert r["record_count"] == 2 and labels(r, "geography") == {"United States": 1, "United Kingdom": 1}


def test_adversarial_duplicates_with_contradictory_values_become_conflicting():
    rows = [{"doi": "10.1/x", "country": "US"}, {"doi": "10.1/x", "country": "Kenya"}]
    r = audit_representation(rows, ["geography"], deduplicate=True)
    assert labels(r, "geography") == {CONFLICTING: 1}


def test_adversarial_duplicate_fills_missing_without_conflict():
    rows = [{"doi": "10.1/x", "country": None}, {"doi": "10.1/x", "country": "Kenya"}]
    assert labels(audit_representation(rows, ["geography"], deduplicate=True), "geography") == {"Kenya": 1}


def test_adversarial_contradictory_fields_within_record():
    c = classify_record({"country": "US", "geography": "UK"}, "geography")
    assert c["key"] == CONFLICTING


def test_adversarial_agreeing_alias_fields_are_not_conflicting():
    c = classify_record({"country": "US", "geography": "United States"}, "geography")
    assert c["display"] == "United States"


def test_adversarial_year_and_date_disagree_is_conflicting():
    assert classify_record({"year": 2001, "publication_date": "2021-01-01"}, "year")["key"] == CONFLICTING


def test_adversarial_multi_country_list_is_multiple():
    assert classify_record({"countries": ["US", "UK"]}, "geography")["key"] == MULTIPLE


def test_adversarial_multi_provider_union_is_multiple():
    c = classify_record({"source": "OpenAlex", "sources": ["OpenAlex", "Crossref"]}, "provider")
    assert c["key"] == MULTIPLE and set(c["values"]) == {"openalex", "crossref"}


def test_adversarial_extreme_concentration_flagged():
    rows = [{"venue": "Mega Journal"}] * 97 + [{"venue": f"J{i}"} for i in range(3)]
    d = dim(audit_representation(rows, ["venue"]), "venue")
    assert any(f["flag"] == "highly_concentrated" for f in d["flags"])
    assert d["concentration"]["top_share"] == pytest.approx(0.97)


def test_adversarial_non_mapping_record_is_invalid_not_crash():
    d = dim(audit_representation([{"x": "a"}, "garbage", None], ["x"]), "x")
    assert d["invalid"] == 2 and d["denominator_check"]["equals_denominator"]


def test_adversarial_null_finding_is_not_treated_as_missing():
    d = dim(audit_representation([{"finding_direction": "null"}], ["finding_direction"]), "finding_direction")
    assert d["observed"] == 1 and d["missing"] == 0


def test_adversarial_secretive_label_not_inferred():
    # A sensitive dimension absent from records is never inferred from other fields.
    d = dim(audit_representation([{"title": "Women in rural Kenya", "country": "Kenya"}], ["sex_gender_reporting"]),
            "sex_gender_reporting")
    assert d["missing"] == 1 and d["observed"] == 0


# =========================================================================== PROPERTY / INVARIANT
@pytest.mark.parametrize("seed", range(20))
def test_property_strata_plus_missing_plus_invalid_equal_denominator(seed):
    rows = synthetic_corpus(seed, 10 + seed * 3)
    r = audit_representation(rows, ["geography", "language", "study_design", "year", "finding_direction",
                                    "access_status", "provider", "discipline", "sex_gender_reporting"])
    for name, d in r["dimensions"].items():
        assert sum(g["count"] for g in d["groups"]) + d["missing"] + d["invalid"] == d["denominator"] == len(rows), name
        assert d["denominator_check"]["equals_denominator"]


@pytest.mark.parametrize("seed", range(10))
def test_property_results_invariant_to_record_order(seed):
    rows = synthetic_corpus(100 + seed, 40)
    shuffled = rows[:]
    random.Random(seed).shuffle(shuffled)
    a = build_representation_audit(rows, min_n_for_flags=5)
    b = build_representation_audit(shuffled, min_n_for_flags=5)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


@pytest.mark.parametrize("seed", range(5))
def test_property_dedup_result_invariant_to_order(seed):
    rows = synthetic_corpus(200 + seed, 30)
    rows += [dict(rows[i], country="Kenya") for i in range(0, 30, 3)]  # contradictory duplicates
    shuffled = rows[:]
    random.Random(seed).shuffle(shuffled)
    a = audit_representation(rows, ["geography", "provider"], deduplicate=True)
    b = audit_representation(shuffled, ["geography", "provider"], deduplicate=True)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert a["record_count"] == 30


@pytest.mark.parametrize("target,method", [
    (None, None), (None, "post_stratification"), ({"US": 0.5, "UK": 0.5}, None),
    ({"US": 0.5, "UK": 0.5}, "raking_unapproved"), ({"US": 0.5, "UK": 0.5}, "auto"),
])
def test_property_no_reweighting_without_target_and_approved_method(target, method):
    rows = [{"country": "US"}] * 8 + [{"country": "UK"}] * 2
    before = copy.deepcopy(rows)
    r = request_reweighting(rows, "geography", target_population=target, method=method)
    assert r["status"] == "refused" and r["weights"] is None and r["explanation"]
    assert rows == before


@pytest.mark.parametrize("seed", range(5))
def test_property_audit_never_reweights(seed):
    r = build_representation_audit(synthetic_corpus(300 + seed, 25))
    assert r["reweighting"]["status"] == "not_performed"
    for d in r["dimensions"].values():
        assert all(g["count"] == int(g["count"]) for g in d["groups"])


@pytest.mark.parametrize("seed", range(5))
def test_property_audit_does_not_mutate_input(seed):
    rows = synthetic_corpus(400 + seed, 20)
    before = copy.deepcopy(rows)
    build_representation_audit(rows, deduplicate=True)
    assert rows == before


@pytest.mark.parametrize("k,n", [(0, 1), (1, 1), (3, 7), (50, 100), (99, 100), (1, 1000)])
def test_property_wilson_contains_point_estimate_and_is_bounded(k, n):
    lo, hi = wilson_interval(k, n)
    assert 0.0 <= lo <= k / n <= hi <= 1.0


@pytest.mark.parametrize("seed", range(5))
def test_property_shares_of_observed_sum_to_one(seed):
    r = audit_representation(synthetic_corpus(500 + seed, 30), ["geography", "language"])
    for d in r["dimensions"].values():
        if d["observed"]:
            assert sum(g["share_of_observed_records"] for g in d["groups"]) == pytest.approx(1.0)


# =========================================================================== STATISTICAL CORRECTNESS
@pytest.mark.parametrize("k,n,lo,hi", [
    (0, 10, 0.0, 0.277533),        # upper = z^2 / (n + z^2)
    (10, 10, 0.722467, 1.0),       # lower = n / (n + z^2)
    (5, 10, 0.236593, 0.763407),
    (1, 1, 0.206549, 1.0),
    (81, 263, 0.255289, 0.366210),
    (2, 20, 0.027866, 0.301034),
    (0, 1, 0.0, 0.793451),
    (1, 3, 0.061492, 0.792340),
])
def test_stat_wilson_matches_hand_computed(k, n, lo, hi):
    got = wilson_interval(k, n)
    assert got[0] == pytest.approx(lo, abs=1e-6) and got[1] == pytest.approx(hi, abs=1e-6)


@pytest.mark.parametrize("counts,hhi,norm,eff,top,top3", [
    ({"a": 50, "b": 30, "c": 20}, 0.38, (0.38 - 1 / 3) / (2 / 3), 1 / 0.38, 0.5, 1.0),
    ({"a": 1, "b": 1}, 0.5, 0.0, 2.0, 0.5, 1.0),
    ({"a": 1, "b": 1, "c": 1, "d": 1}, 0.25, 0.0, 4.0, 0.25, 0.75),
    ({"a": 9, "b": 1}, 0.82, (0.82 - 0.5) / 0.5, 1 / 0.82, 0.9, 1.0),
    ({"a": 7}, 1.0, 1.0, 1.0, 1.0, 1.0),
])
def test_stat_concentration_hand_computed(counts, hhi, norm, eff, top, top3):
    c = concentration_indices(counts)
    assert c["hhi"] == pytest.approx(hhi) and c["normalized_hhi"] == pytest.approx(norm)
    assert c["effective_number_of_strata"] == pytest.approx(eff)
    assert c["top_share"] == pytest.approx(top) and c["top3_share"] == pytest.approx(top3)
    assert c["hhi_10000"] == pytest.approx(hhi * 10000)


def test_stat_post_stratification_weights_and_kish_hand_computed():
    rows = [{"country": "US"}] * 8 + [{"country": "UK"}] * 2 + [{"country": None}]
    r = request_reweighting(rows, "geography", target_population={"US": 0.5, "UK": 0.5},
                            method="post_stratification")
    assert r["status"] == "computed_on_explicit_request" and r["applied"] is False
    assert r["weights"] == {"United States": pytest.approx(0.625), "United Kingdom": pytest.approx(2.5)}
    # Kish: (8*.625 + 2*2.5)^2 / (8*.625^2 + 2*2.5^2) = 100 / 15.625 = 6.4
    assert r["kish_effective_sample_size"] == pytest.approx(6.4)
    assert r["unweighted_not_reported_or_invalid"] == 1


def test_stat_reference_comparison_flags_under_and_over():
    rows = [{"country": "US"}] * 90 + [{"country": "Kenya"}] * 10
    d = dim(audit_representation(rows, ["geography"], reference_shares={"geography": {"US": 0.5, "Kenya": 0.3, "India": 0.2}}),
            "geography")
    flags = {(f["flag"], f["label"]) for f in d["flags"]}
    assert ("overrepresented_vs_reference", "United States") in flags
    assert ("underrepresented_vs_reference", "Kenya") in flags  # Wilson upper 10/100 = 0.174 < 0.3
    assert ("expected_category_absent", "India") in flags


def test_stat_reference_not_flagged_when_interval_covers_reference():
    rows = [{"country": "US"}] * 12 + [{"country": "Kenya"}] * 8
    d = dim(audit_representation(rows, ["geography"], reference_shares={"geography": {"US": 0.5, "Kenya": 0.5}}),
            "geography")
    assert not [f for f in d["flags"] if "represented" in f["flag"]]


def test_stat_parity_heuristic_flag():
    rows = [{"x": "a"}] * 60 + [{"x": "b"}] * 38 + [{"x": "c"}] * 2  # c upper ~0.070 < 0.5/3
    d = dim(audit_representation(rows, ["x"]), "x")
    assert [f["label"] for f in d["flags"] if f["flag"] == "underrepresented_vs_parity_heuristic"] == ["c"]


def test_stat_missing_rate_and_wilson():
    rows = [{"x": "a"}] * 5 + [{"x": None}] * 5
    d = dim(audit_representation(rows, ["x"]), "x")
    assert d["missing_rate"] == 0.5 and d["wilson_missing_rate"][0] == pytest.approx(0.236593, abs=1e-6)


def test_stat_finding_direction_signal_hand_computed():
    rows = [{"finding_direction": "positive"}] * 95 + [{"finding_direction": "null"}] * 5
    s = finding_direction_signal(rows)
    assert s["positive_share_of_reported"] == 0.95
    assert s["wilson_positive_share"][0] > 0.8 and "positive_share_exceeds_threshold" in s["signals"]


def test_stat_finding_direction_all_positive_flags_absence():
    s = finding_direction_signal([{"finding_direction": "positive"}] * 20)
    assert "no_null_or_negative_findings_reported" in s["signals"]


def test_stat_finding_direction_balanced_no_signal():
    rows = [{"finding_direction": d} for d in ("positive", "null", "negative", "mixed")] * 10
    assert finding_direction_signal(rows)["signals"] == []


# =========================================================================== SENSITIVITY
def test_sensitivity_leave_one_source_out_detects_dominant_provider():
    rows = ([{"sources": ["OpenAlex"], "finding_direction": "positive"}] * 30
            + [{"sources": ["Crossref"], "finding_direction": "null"}] * 10
            + [{"sources": ["OpenAlex", "Crossref"], "finding_direction": "null"}] * 5)
    s = representation_sensitivity(rows, "finding_direction", leave_out_dimension="provider")
    run = {r["left_out"]: r for r in s["runs"]}
    assert run["OpenAlex"]["records_removed"] == 30  # shared records stay
    assert run["OpenAlex"]["modal_changed"] and s["most_influential_group"] == "OpenAlex"
    assert s["robust"] is False and s["method"] == "leave_one_source_out"


def test_sensitivity_balanced_corpus_is_robust():
    rows = [{"sources": [p], "finding_direction": d} for p in ("A", "B", "C", "D")
            for d in ("positive", "null")] * 10
    s = representation_sensitivity(rows, "finding_direction")
    assert s["robust"] is True and all(r["max_abs_share_shift"] == pytest.approx(0) for r in s["runs"])


def test_sensitivity_leave_one_stratum_out_includes_not_reported_stratum():
    rows = ([{"country": "US", "finding_direction": "positive"}] * 20
            + [{"country": None, "finding_direction": "null"}] * 20)
    s = representation_sensitivity(rows, "finding_direction", leave_out_dimension="geography")
    assert {r["left_out"] for r in s["runs"]} == {"United States", NOT_REPORTED}
    assert s["method"] == "leave_one_stratum_out"


def test_sensitivity_reports_flag_changes():
    rows = [{"country": "US", "venue": "J1"}] * 30 + [{"country": "Kenya", "venue": f"J{i}"} for i in range(2, 22)]
    s = representation_sensitivity(rows, "venue", leave_out_dimension="geography")
    us = next(r for r in s["runs"] if r["left_out"] == "United States")
    assert ["highly_concentrated", "J1"] in us["flags_removed"]


# =========================================================================== DETERMINISM
@pytest.mark.parametrize("seed", range(4))
def test_determinism_repeated_calls_identical_and_json_serialisable(seed):
    rows = synthetic_corpus(600 + seed, 35)
    a = json.dumps(build_representation_audit(rows), sort_keys=True, allow_nan=False)
    b = json.dumps(build_representation_audit(rows), sort_keys=True, allow_nan=False)
    assert a == b


def test_determinism_tied_groups_sorted_by_label():
    d = dim(audit_representation([{"x": "b"}, {"x": "a"}, {"x": "c"}], ["x"]), "x")
    assert [g["label"] for g in d["groups"]] == ["a", "b", "c"]


# =========================================================================== INTEGRATION
def test_integration_composite_audit_sections():
    rows = synthetic_corpus(700, 60)
    r = build_representation_audit(rows)
    assert {"dimensions", "provider_coverage", "publication_bias_signal", "sensitivity", "duplicates",
            "reweighting", "limitations"} <= set(r)
    assert r["sensitivity"][0]["target_dimension"] == "finding_direction"
    assert any("No automatic reweighting" in x for x in r["limitations"])


def test_integration_merge_records_output_feeds_provider_coverage():
    from sycophancy_search.engine import merge_records
    merged = merge_records([
        {"title": "Synthetic record one", "doi": "10.9/one", "source": "OpenAlex"},
        {"title": "Synthetic record one", "doi": "10.9/one", "source": "Crossref"},
        {"title": "Synthetic record two", "doi": "10.9/two", "source": "OpenAlex"},
    ])
    cov = provider_coverage(merged)
    by = {p["provider"]: p for p in cov["providers"]}
    assert by["OpenAlex"]["records"] == 2 and by["OpenAlex"]["unique_contribution"] == 1
    assert by["Crossref"]["unique_contribution"] == 0


def test_integration_workflow_representation_report_backward_compatible():
    from sycophancy_search.research_intelligence_workflows import representation_report
    r = representation_report([{"country": "US"}, {"country": None}], ["country"])
    assert r["dimensions"]["country"]["missing"] == 1


def test_integration_single_provider_dependence_flag():
    rows = [{"source": "OpenAlex"}] * 25 + [{"sources": ["OpenAlex", "PubMed"]}] * 5
    cov = provider_coverage(rows)
    assert cov["flags"][0]["flag"] == "single_provider_dependence"


def test_integration_find_duplicates_by_title_and_id():
    rows = [{"title": "A  Synthetic: Study"}, {"title": "a synthetic study"}, {"id": 7}, {"id": "7"}]
    assert find_duplicates(rows)["duplicate_groups"] == 2


# =========================================================================== FAILURE MODES
@pytest.mark.parametrize("kwargs,exc", [
    ({"min_group_n": 0}, ValueError),
    ({"min_n_for_flags": 0}, ValueError),
    ({"min_group_n": True}, TypeError),
    ({"z": 0}, ValueError),
    ({"z": float("nan")}, ValueError),
    ({"year_bin_width": 0}, ValueError),
    ({"high_missing_threshold": 0}, ValueError),
    ({"reference_shares": {"geography": {"US": 1.5}}}, ValueError),
    ({"reference_shares": {"geography": {"US": 0.7, "usa": 0.3}}}, ValueError),
    ({"reference_shares": {"geography": {"US": 0.7, "UK": 0.7}}}, ValueError),
    ({"reference_shares": {"language": {"en": 1.0}}}, ValueError),
    ({"reference_shares": {"geography": {"N/A": 1.0}}}, ValueError),
])
def test_failure_invalid_audit_parameters(kwargs, exc):
    with pytest.raises(exc):
        audit_representation([{"country": "US"}], ["geography"], **kwargs)


@pytest.mark.parametrize("k,n", [(-1, 5), (6, 5), (1, -1)])
def test_failure_wilson_invalid_counts(k, n):
    with pytest.raises(ValueError):
        wilson_interval(k, n)


def test_failure_records_not_list():
    with pytest.raises(TypeError):
        audit_representation({"a": 1}, ["x"])


def test_failure_sensitivity_same_dimension():
    with pytest.raises(ValueError):
        representation_sensitivity([], "geography", leave_out_dimension="geography")


@pytest.mark.parametrize("target,reason", [
    ({"US": 0.6, "UK": 0.3}, "target_population_shares_must_sum_to_1"),
    ({"US": 0.5, "India": 0.5}, "target_categories_with_no_sample"),
    ({"US": 1.0}, "sample_categories_not_in_target"),
    ({"US": -0.1, "UK": 1.1}, "target_population_invalid"),
])
def test_failure_reweighting_refuses_unsafe_targets(target, reason):
    rows = [{"country": "US"}] * 5 + [{"country": "UK"}] * 5
    r = request_reweighting(rows, "geography", target_population=target, method="post_stratification")
    assert r["status"] == "refused" and any(x.startswith(reason) for x in r["reasons"])


# =========================================================================== GAP REGRESSIONS
def test_gap1_null_finding_direction_not_swallowed_by_missing_tokens():
    s = finding_direction_signal([{"finding_direction": "null"}, {"finding_direction": "NULL"},
                                  {"finding_direction": None}])
    assert s["counts"]["null"] == 2 and s["not_reported"] == 1


def test_gap2_numpy_scalars_are_valid_values():
    np = pytest.importorskip("numpy")
    assert normalize_category("year", np.int64(2021))[0] == "reported"
    assert normalize_category("access_status", np.bool_(False))[2] == "closed"
    assert wilson_interval(np.int64(5), np.int64(10))[0] == pytest.approx(0.236593, abs=1e-6)


def test_gap3_zero_width_characters_do_not_split_categories():
    rows = [{"country": "US"}, {"country": "US​"}, {"country": "﻿USA"}, {"discipline": None}]
    assert labels(audit_representation(rows, ["geography"]), "geography") == {"United States": 3}


def test_gap4_integral_float_and_int_are_one_category():
    rows = [{"age": 65}, {"age": 65.0}, {"age": "65"}]
    assert labels(audit_representation(rows, ["age"]), "age") == {"65": 3}


def test_gap5_scalar_contained_in_list_field_is_multiple_not_conflicting():
    assert classify_record({"country": "US", "countries": ["US", "UK"]}, "geography")["key"] == MULTIPLE
    assert classify_record({"country": "Kenya", "countries": ["US", "UK"]}, "geography")["key"] == CONFLICTING


def test_gap6_year_bin_labels_accepted_as_reference_categories():
    rows = [{"year": 2021}] * 30 + [{"year": 2012}] * 2
    d = dim(audit_representation(rows, ["year"], reference_shares={"year": {"2020-2024": 0.5, "2010–2014": 0.5}}), "year")
    assert ("underrepresented_vs_reference", "2010-2014") in {(f["flag"], f["label"]) for f in d["flags"]}
    assert normalize_category("year", "2021-2023")[0] == "invalid"  # misaligned bin
