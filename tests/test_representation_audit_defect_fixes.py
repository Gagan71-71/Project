"""Regression tests for DEFECT-8, DEFECT-9 and DEFECT-10 (representation audit).

ALL FIXTURES ARE SYNTHETIC ENGINEERING DATA; nothing here is evidence about any real corpus.
"""
from __future__ import annotations

import json
import random

import pytest

from sycophancy_search import representation_audit as ra
from sycophancy_search import systematic_review as sr
from sycophancy_search.representation_audit import (
    MULTIPLE, audit_representation, classify_finding_direction_phrase, classify_record,
    finding_direction_signal, find_duplicates, normalize_category,
)


def labels(result, name):
    return {g["label"]: g["count"] for g in result["dimensions"][name]["groups"]}


# =========================================================================== DEFECT-8
@pytest.mark.parametrize("value,expected", [
    ("NA", "Namibia"), ("na", "Namibia"), ("Na", "Namibia"), (" NA ", "Namibia"), ("NAM", "Namibia"),
    ("Namibia", "Namibia"), ("NR", "Nauru"), ("nru", "Nauru"), ("Nauru", "Nauru"),
])
def test_d8_geography_iso_codes_win_over_missing_tokens(value, expected):
    assert normalize_category("geography", value) == ("reported", expected.casefold(), expected)


@pytest.mark.parametrize("value", [None, "", "N/A", "n/a", "n.a.", "not reported", "Not Reported", "unknown",
                                   "none", "None", "nil", "nan", float("nan"), "-", "--", "?", "missing",
                                   "unspecified"])
def test_d8_genuine_missing_geography_stays_not_reported(value):
    assert normalize_category("geography", value)[0] == "not_reported"


@pytest.mark.parametrize("dimension", ["discipline", "age", "population", "venue", "study_design",
                                       "language", "finding_direction", "socioeconomic_context"])
@pytest.mark.parametrize("value", ["NA", "na", "NR"])
def test_d8_na_and_nr_stay_missing_outside_geography(dimension, value):
    assert normalize_category(dimension, value)[0] == "not_reported"


@pytest.mark.parametrize("value", ["no", "NO", "nb", "nn", "nor", "nob", "nno", "Norsk", "Norwegian"])
def test_d8_language_norwegian_code_is_a_language(value):
    assert normalize_category("language", value)[1:] == ("norwegian", "Norwegian")


@pytest.mark.parametrize("value", ["none", "None", "N/A", "unknown", "nan"])
def test_d8_language_missing_tokens_unchanged(value):
    assert normalize_category("language", value)[0] == "not_reported"


def test_d8_every_alias_missing_token_collision_is_documented():
    # A new alias that shadows a missing token must be a deliberate, documented decision.
    for dimension, table in ra._ALIASES.items():
        collisions = set(table) & ra._MISSING_TOKENS
        assert collisions == set(ra.MISSING_TOKEN_DECISIONS.get(dimension, {})), dimension


def test_d8_namibia_counted_not_missing_in_audit():
    rows = [{"country": "NA"}] * 3 + [{"country": "US"}] * 6 + [{"country": "N/A"}]
    geo = audit_representation(rows, ["geography"])["dimensions"]["geography"]
    assert geo["missing"] == 1 and geo["observed"] == 9
    assert labels(audit_representation(rows, ["geography"]), "geography") == {"United States": 6, "Namibia": 3}


def test_d8_namibia_in_country_list_is_multi_country():
    c = classify_record({"countries": ["NA", "ZA"]}, "geography")
    assert c["key"] == MULTIPLE and "namibia" in c["values"]


def test_d8_namibia_reference_share_is_valid_and_flags_absence():
    rows = [{"country": "US"}] * 25
    geo = audit_representation(rows, ["geography"],
                               reference_shares={"geography": {"NA": 0.1, "US": 0.9}})["dimensions"]["geography"]
    assert any(f["flag"] == "expected_category_absent" and f["label"] == "Namibia" for f in geo["flags"])


def test_d8_namibia_survives_reweighting_target():
    rows = [{"country": "NA"}] * 2 + [{"country": "US"}] * 8
    r = ra.request_reweighting(rows, "geography", target_population={"Namibia": 0.5, "United States": 0.5},
                               method="post_stratification")
    assert r["status"] == "computed_on_explicit_request" and r["weights"]["Namibia"] == pytest.approx(2.5)


def test_d8_limitation_documents_geography_code_choice():
    lim = audit_representation([], ["geography"])["limitations"]
    assert any("Namibia" in x and "Nauru" in x for x in lim)


# =========================================================================== DEFECT-9
NULL_PHRASES = ["null result", "Null results", "null finding", "null findings", "no association",
                "No significant association", "no significant effect", "no effect found", "no difference",
                "not statistically significant", "non-significant results", "statistically non-significant",
                "insignificant", "results were not significant", "no evidence of an effect",
                "no clear benefit", "did not differ", "failed to reach significance", "not associated",
                "no positive effect", "no negative effect", "no adverse effects", "lack of effect",
                "absence of association", "found no association", "no correlation", "unrelated"]
NEGATIVE_PHRASES = ["negative result", "Negative results", "negative finding", "negative findings",
                    "negative association", "negative effect", "inverse association", "adverse effect",
                    "significantly harmful", "detrimental", "harmful", "opposite direction",
                    "hypothesis rejected", "significant negative"]
POSITIVE_PHRASES = ["positive", "Positive result", "positive findings", "positive association",
                    "significant positive", "significantly positive", "beneficial", "beneficial effect",
                    "supported", "hypothesis supported", "confirmed", "significant improvement",
                    "significantly improved"]
MIXED_PHRASES = ["mixed", "mixed results", "conflicting findings", "inconsistent results", "inconclusive",
                 "partially supported", "partial support", "equivocal"]
AMBIGUOUS_PHRASES = ["significant", "statistically significant", "significant effect", "significant association",
                     "an association was found", "effect observed", "trend toward significance",
                     "marginally significant", "borderline significance", "non-inferior", "equivalence",
                     "not applicable"]


@pytest.mark.parametrize("phrase", NULL_PHRASES)
def test_d9_null_wording_is_null(phrase):
    assert normalize_category("finding_direction", phrase)[2] == "null"


@pytest.mark.parametrize("phrase", NEGATIVE_PHRASES)
def test_d9_negative_wording_is_negative(phrase):
    assert normalize_category("finding_direction", phrase)[2] == "negative"


@pytest.mark.parametrize("phrase", POSITIVE_PHRASES)
def test_d9_positive_wording_stays_positive(phrase):
    assert normalize_category("finding_direction", phrase)[2] == "positive"


@pytest.mark.parametrize("phrase", MIXED_PHRASES)
def test_d9_mixed_wording_is_mixed(phrase):
    assert normalize_category("finding_direction", phrase)[2] == "mixed"


@pytest.mark.parametrize("phrase", AMBIGUOUS_PHRASES)
def test_d9_directionless_wording_is_explicitly_ambiguous_never_positive(phrase):
    assert classify_finding_direction_phrase(phrase) == ra.AMBIGUOUS_DIRECTION
    assert normalize_category("finding_direction", phrase)[2] == "ambiguous"


@pytest.mark.parametrize("phrase", ["something else entirely", "see table 3", "dose dependent",
                                    "U-shaped", "positive in women, null in men"])
def test_d9_unrecognised_wording_keeps_its_own_category(phrase):
    assert classify_finding_direction_phrase(phrase) is None
    assert normalize_category("finding_direction", phrase)[2] not in ra.FINDING_DIRECTION_CANONICAL


@pytest.mark.parametrize("phrase", NULL_PHRASES[:8] + NEGATIVE_PHRASES[:6])
def test_d9_signal_not_fired_when_non_positive_wording_present(phrase):
    rows = [{"finding_direction": phrase}] * 10 + [{"finding_direction": "positive"}] * 30
    s = finding_direction_signal(rows)
    assert "no_null_or_negative_findings_reported" not in s["signals"]
    assert "unclassified_finding_directions_present" not in s["signals"]
    assert s["non_positive_records"] == 10 and s["counts"]["positive"] == 30


@pytest.mark.parametrize("phrase", AMBIGUOUS_PHRASES[:4] + ["see table 3", "dose dependent"])
def test_d9_unclassified_or_ambiguous_blocks_no_null_signal(phrase):
    rows = [{"finding_direction": phrase}] * 5 + [{"finding_direction": "positive"}] * 30
    s = finding_direction_signal(rows)
    assert "no_null_or_negative_findings_reported" not in s["signals"]
    assert "unclassified_finding_directions_present" in s["signals"]
    assert s["counts"]["positive"] == 30 and sum(s["unclassified_categories"].values()) == 5


def test_d9_all_canonical_positive_still_fires_no_null_signal():
    rows = [{"finding_direction": "positive"}] * 20 + [{"finding_direction": "hypothesis supported"}] * 5
    s = finding_direction_signal(rows)
    assert "no_null_or_negative_findings_reported" in s["signals"]
    assert "unclassified_finding_directions_present" not in s["signals"]


def test_d9_mixed_only_non_positive_still_fires_no_null_signal():
    rows = [{"finding_direction": "positive"}] * 20 + [{"finding_direction": "mixed results"}] * 5
    assert "no_null_or_negative_findings_reported" in finding_direction_signal(rows)["signals"]


def test_d9_list_containing_null_counts_as_non_positive():
    rows = [{"finding_direction": ["positive", "null result"]}] + [{"finding_direction": "positive"}] * 25
    s = finding_direction_signal(rows)
    assert s["non_positive_records"] == 1 and "no_null_or_negative_findings_reported" not in s["signals"]


def test_d9_ambiguous_never_counted_in_positive_share():
    rows = [{"finding_direction": "significant"}] * 10 + [{"finding_direction": "positive"}] * 10
    s = finding_direction_signal(rows, min_n_for_flags=5)
    assert s["positive_share_of_reported"] == pytest.approx(0.5)


def test_d9_none_stays_missing_not_null():
    s = finding_direction_signal([{"finding_direction": "none"}, {"finding_direction": "None"},
                                  {"finding_direction": "null result"}])
    assert s["not_reported"] == 2 and s["counts"]["null"] == 1


# =========================================================================== DEFECT-10
BASE = {"title": "Synthetic shared title", "year": 2020, "source": "OpenAlex"}


def _parity(rows):
    sr_res = sr.deduplicate_records(json.loads(json.dumps(rows)))
    audit = audit_representation(rows, ["year"], deduplicate=True)
    return sr_res, audit


@pytest.mark.parametrize("a,b", [
    (dict(BASE, doi="10.5555/xyz."), dict(BASE, doi="https://doi.org/10.5555/XYZ")),
    (dict(BASE, doi="10.5555/a%2Fb"), dict(BASE, doi="10.5555/a/b")),
    (dict(BASE, doi="10.5555/q"), dict(BASE)),
    (dict(BASE), dict(BASE, year=2015)),
    (dict(BASE, doi="doi:10.5555/r"), dict(BASE, doi="https://www.doi.org/10.5555/R;")),
    (dict(BASE, doi="10.5555/s"), dict(BASE, doi="10.5555/t")),
    (dict(BASE, doi="10.5555/u"), dict(BASE, doi="10.5555/u", title="A completely different title")),
    (dict(BASE, title="Synthetic: shared TITLE!"), dict(BASE)),
    (dict(BASE, year=None), dict(BASE)),
    (dict(BASE, title=""), dict(BASE, title="")),
    ({"title": "Only a title"}, {"title": "only a title", "abstract": "more"}),
])
def test_d10_pairwise_parity_with_systematic_review(a, b):
    sr_res, audit = _parity([a, b])
    assert audit["record_count"] == sr_res["unique_records"]
    assert audit["duplicates"]["redundant_records"] == sr_res["duplicates_removed"]
    assert len(audit["duplicates"]["uncertain_duplicates"]) == len(sr_res["uncertain_duplicates"])


def test_d10_same_title_different_year_is_reported_uncertain_not_collapsed():
    rows = [dict(BASE), dict(BASE, year=2015)]
    audit = audit_representation(rows, ["year"], deduplicate=True)
    assert audit["record_count"] == 2
    u = audit["duplicates"]["uncertain_duplicates"]
    assert u == [{"input_indices": [[0], [1]], "reasons": ["same_title_different_year"],
                  "status": "reported_not_collapsed"}]


@pytest.mark.parametrize("seed", range(6))
def test_d10_property_random_corpora_match_sr(seed):
    rng = random.Random(seed)
    dois = ["10.5555/a", "10.5555/A.", "https://doi.org/10.5555/a", "10.5555/b%2Fc", "10.5555/b/c", None, ""]
    titles = ["Alpha study", "alpha  STUDY", "Beta trial", "Gamma cohort", None]
    rows = [{"doi": rng.choice(dois), "title": rng.choice(titles), "year": rng.choice([2019, 2020, None]),
             "country": rng.choice(["US", "NA", "Kenya"]), "i": i} for i in range(40)]
    rows = [{k: v for k, v in r.items() if v is not None} for r in rows]
    rows = [r for r in rows if r.get("doi") or r.get("title")]  # SR-identifiable records only
    sr_res, audit = _parity(rows)
    assert audit["record_count"] == sr_res["unique_records"]
    shuffled = rows[:]
    rng.shuffle(shuffled)
    again = audit_representation(shuffled, ["geography", "year"], deduplicate=True)
    base = audit_representation(rows, ["geography", "year"], deduplicate=True)
    assert again["record_count"] == base["record_count"]
    assert again["dimensions"] == base["dimensions"]


def test_d10_find_duplicates_groups_match_sr_clusters():
    rows = [dict(BASE, doi="10.5555/x."), dict(BASE, doi="10.5555/X"), dict(BASE, title="Other"),
            dict(BASE, title="Other", year=2001)]
    d = find_duplicates(rows)
    sr_res = sr.deduplicate_records(rows)
    assert d["duplicate_groups"] == 1 and d["redundant_records"] == sr_res["duplicates_removed"] == 1
    assert d["method"].startswith("systematic_review.deduplicate_records")


def test_d10_nan_and_set_values_do_not_break_shared_dedup():
    rows = [dict(BASE, doi="10.5555/n", score=float("nan"), tags={"b", "a"}),
            dict(BASE, doi="10.5555/N.", score=float("nan"), tags={"a", "b"})]
    audit = audit_representation(rows, ["year"], deduplicate=True)
    assert audit["record_count"] == 1


def test_d10_nan_doi_is_not_an_identity():
    rows = [{"doi": float("nan"), "country": "US"}, {"doi": float("nan"), "country": "UK"}]
    assert audit_representation(rows, ["geography"], deduplicate=True)["record_count"] == 2


def test_d10_non_mapping_records_are_singletons():
    rows = [dict(BASE), "not a record", "not a record", 7]
    audit = audit_representation(rows, ["year"], deduplicate=True)
    assert audit["record_count"] == 4 and audit["duplicates"]["redundant_records"] == 0


def test_d10_id_fallback_only_for_records_without_doi_or_title():
    unidentified = [{"record_id": "r1", "country": "US"}, {"record_id": "r1", "country": "US", "x": 1}]
    assert audit_representation(unidentified, ["geography"], deduplicate=True)["record_count"] == 1
    titled = [{"record_id": "r1", "title": "First title"}, {"record_id": "r1", "title": "Second title"}]
    assert audit_representation(titled, ["geography"], deduplicate=True)["record_count"] == 2


def test_d10_id_does_not_override_sr_year_disagreement():
    rows = [dict(BASE, record_id="same"), dict(BASE, record_id="same", year=2015)]
    assert audit_representation(rows, ["year"], deduplicate=True)["record_count"] == 2


def test_d10_systematic_review_not_mutated_and_input_unchanged():
    rows = [dict(BASE, doi="10.5555/z."), dict(BASE, doi="10.5555/Z")]
    before = json.dumps(rows, sort_keys=True)
    audit_representation(rows, ["year"], deduplicate=True)
    assert json.dumps(rows, sort_keys=True) == before


def test_d10_limitation_names_shared_dedup():
    assert any("systematic_review.deduplicate_records" in x
               for x in audit_representation([], ["year"])["limitations"])

