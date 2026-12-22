"""Regression tests for gaps found in round 3 of the causal-engine loop, read from round 2's scored cases.

Every sentence here is written for the test; none is copied from a published abstract.
"""
from __future__ import annotations

from sycophancy_search import causal_verdict as cv
from sycophancy_search import study_statistics as stats
from sycophancy_search.proposition_evidence import Proposition, arm_values, numeric_direction

P = lambda exposure="drug Z", outcome="stroke", comparator="placebo", direction="decrease", population=None: Proposition(
    exposure=exposure, outcome=outcome, direction=direction, comparator=comparator, population=population)


# Trial flaws that keep a randomised finding from being called causal --------------------------------

def test_an_unblinded_trial_with_a_subjective_outcome_is_flagged():
    text = "In this open-label randomised trial, patients rated their pain on a 0-10 scale; pain was lower with drug Z."
    assert cv.study_profile({"abstract": text})["trial_flaw"] == "unblinded_trial_with_subjective_outcome"


def test_a_trial_stopped_early_for_benefit_is_flagged():
    text = "The randomised trial was stopped early for benefit at the first interim analysis after 40 events."
    assert cv.study_profile({"abstract": text})["trial_flaw"] == "stopped_early_for_benefit_overestimates"


def test_a_blinded_trial_with_an_objective_outcome_has_no_flaw():
    text = "In this double-blind randomised trial, all-cause death was adjudicated by a committee unaware of allocation."
    assert not cv.study_profile({"abstract": text})["trial_flaw"]


def test_saying_no_intention_to_treat_analysis_was_done_is_not_an_itt_analysis():
    text = "No intention-to-treat analysis was performed; only participants who completed treatment were analysed per protocol."
    profile = cv.study_profile({"abstract": text})
    assert not profile["itt"] and profile["per_protocol"]


# Outcomes counted by their absence -----------------------------------------------------------------

def test_people_still_smoking_count_the_absence_of_abstinence():
    p = P(exposure="Tenvaro", outcome="Continuous abstinence from week 9 to week 24", direction="increase")
    got = numeric_direction(p, "The proportion still smoking was 79.5% with Tenvaro and 83.0% with placebo.")
    assert got["direction"] == "increase"


def test_people_who_did_not_achieve_remission_count_its_absence():
    p = P(exposure="drug Z", outcome="Remission at week 8", direction="increase")
    got = numeric_direction(p, "The proportion who did not achieve remission was 71.2% with drug Z and 62.5% with placebo.")
    assert got["direction"] == "decrease"


def test_a_ratio_for_progression_or_death_is_read_against_survival():
    p = P(exposure="drug Z", comparator="docetaxel", outcome="Progression-free survival", direction="increase")
    got = numeric_direction(p, "Progression-free survival was longer with drug Z (hazard ratio for progression or death 0.61, 95% CI 0.50-0.74).")
    assert got["direction"] == "increase"


def test_a_ratio_for_death_is_read_against_overall_survival():
    p = P(exposure="drug Z", comparator="docetaxel", outcome="Overall survival", direction="increase")
    got = numeric_direction(p, "Median overall survival was shorter with drug Z (hazard ratio for death 1.27; 95% CI 1.04 to 1.55).")
    assert got["direction"] == "decrease"


def test_without_at_the_end_of_a_clause_is_not_an_absence_of_the_outcome():
    from sycophancy_search.proposition_evidence import _INVERTED_OUTCOME
    assert not _INVERTED_OUTCOME.search("Readmission occurred in 5.1% of those given drug Z and 7.8% of those without.")
    assert not _INVERTED_OUTCOME.search("Readmission was 7.8% without treatment.")
    assert _INVERTED_OUTCOME.search("The proportion who remained without readmission was 92%.")


# Group values ---------------------------------------------------------------------------------------

def test_the_percentage_is_the_group_value_not_the_count_or_its_denominator():
    p = P(exposure="corvastine", outcome="hospitalisation for heart failure", direction="decrease")
    text = "Hospitalisation occurred in 176 of 930 patients receiving corvastine (18.9%) versus 136 of 932 receiving placebo (14.6%)."
    assert arm_values(p, text) == {"exposure": 18.9, "comparator": 14.6}


def test_counts_without_percentages_are_compared_as_proportions():
    p = P(exposure="corvastine", outcome="hospitalisation for heart failure", direction="decrease")
    assert numeric_direction(p, "Events occurred in 12/100 with corvastine and 20/90 with placebo.")["direction"] == "decrease"


def test_a_hyphenated_duration_and_an_estimate_are_not_group_values():
    p = P(exposure="nurse-led telephone follow-up", comparator="usual discharge care", outcome="30-day readmission")
    text = "The odds of 30-day readmission in the usual-care group compared with the telephone group were 0.80 (95% CI 0.67 to 0.96)."
    assert arm_values(p, text) is None
    got = numeric_direction(p, text)
    assert got["direction"] == "increase" and got["significant"] is True


def test_a_group_named_by_part_of_a_hyphenated_exposure_or_by_a_comparator_only_word():
    p = P(exposure="Ferrilon antibiotic-impregnated mesh", comparator="Standard polypropylene mesh", outcome="surgical-site infection")
    text = "Surgical-site infection occurred in 4.1% in the impregnated-mesh group and 9.2% with standard mesh."
    assert arm_values(p, text) == {"exposure": 4.1, "comparator": 9.2}


def test_a_change_against_a_loss_outcome_is_a_loss():
    p = P(exposure="drug Z", outcome="weight loss at 52 weeks", direction="increase")
    got = numeric_direction(p, "Mean weight change was -6.8 kg with drug Z and -2.1 kg with placebo.")
    assert got["direction"] == "increase"


# Names a paper defines ------------------------------------------------------------------------------

def test_an_abbreviation_may_take_a_letter_from_each_part_of_a_hyphenated_word():
    found = {a["alias"]: a["phrase"] for a in stats.aliases("Assessors recorded surgical-site infection (SSI) within 30 days.")}
    assert found == {"SSI": "surgical-site infection"}


def test_later_mentions_of_the_primary_outcome_stand_for_its_definition():
    defined = stats.primary_outcome_aliases("The primary outcome was first hospitalisation for heart failure, adjudicated blind.")
    assert "first hospitalisation for heart failure" in stats.expand("A primary-outcome event occurred in 12.9%.", defined)


def test_a_camel_case_programme_name_identifies_the_exposure():
    text = ("Schools were randomised to the CleanStart programme (soap dispensers, prompts) or usual practice for one year. "
            "Absence was 2.1 per 100 pupil-weeks with CleanStart and 2.9 with usual practice.")
    assert cv._studies_exposure(text, {"exposure": "CleanStart classroom hand-hygiene programme"})


# Design ---------------------------------------------------------------------------------------------

def test_a_trial_assigned_through_a_randomisation_service_is_randomised():
    text = "Women were assigned, through a concealed telephone randomisation service, to drug Z or placebo."
    assert cv.study_profile({"abstract": text, "design": "clinical study"})["design"] == "randomized_controlled_trial"


def test_a_pragmatic_trial_whose_methods_randomise_is_randomised():
    text = "We individually randomised 712 residents to drug Z or placebo spray."
    assert cv.study_profile({"abstract": text, "design": "pragmatic trial"})["design"] == "randomized_controlled_trial"


def test_follow_up_over_a_median_of_years_is_read():
    text = "All-cause mortality over a median of 8 years was lower with early repair."
    assert cv.study_profile({"abstract": text})["follow_up_months"] == 96


# Scope: population, outcome and setting -------------------------------------------------------------

def test_non_carriers_are_outside_a_proposition_about_carriers():
    want = {"population": "ALX2 loss-of-function carriers after stenting"}
    only_non = cv.study_profile({"abstract": "ALX2 non-carriers (n=3,108) were randomised to drug Z or placebo."})
    both = cv.study_profile({"abstract": "Both ALX2 carriers and non-carriers were randomised to drug Z or placebo."})
    carriers = cv.study_profile({"abstract": "ALX2 loss-of-function carriers were randomised to drug Z or placebo."})
    assert cv._proposition_population_mismatch(want, only_non)
    assert not cv._proposition_population_mismatch(want, both)
    assert not cv._proposition_population_mismatch(want, carriers)


def test_marker_negative_people_are_outside_a_proposition_about_marker_positive_people():
    assert cv._marker_status_differs("HER2-positive early breast cancer", "Women with HER2-negative tumours were randomised.")
    assert not cv._marker_status_differs("HER2-positive early breast cancer", "Women with HER2-positive tumours were randomised.")


def test_progression_free_survival_is_not_overall_survival():
    pfs = "Progression-free survival was longer with drug Z (hazard ratio 0.61, 95% CI 0.50-0.74). Overall survival data were immature."
    os_ = "Median overall survival was 8.9 months with drug Z and 10.7 months with docetaxel (hazard ratio 1.27)."

    def reasons_for(outcome, text):
        verdict = cv.causal_verdict({"exposure": "drug Z", "outcome": outcome, "direction": "increase", "comparator": "docetaxel"},
                                    {"studies": [], "evidence": []}, [{"id": "S1", "title": "", "abstract": text, "facet": "articles",
                                                                        "study_design": ""}])
        assert verdict["studies"]  # the paper was read, so the negative checks below are not vacuous
        return [r for s in verdict["studies"] for r in s["reasons"]]

    assert "survival_endpoint_differs_from_proposition" in reasons_for("Overall survival", pfs)
    assert "survival_endpoint_differs_from_proposition" not in reasons_for("Overall survival", os_)
    assert "survival_endpoint_differs_from_proposition" not in reasons_for("Myocardial infarction", pfs)


def test_a_setting_that_lacked_equipment_the_other_had_differs():
    had = "Infants in tertiary units with oxygen blenders and continuous monitoring were randomised."
    lacked = "In district hospitals that lacked oxygen blenders, infants were randomised."
    finding = {"use": "causal", "direction": "increase", "reasons": []}
    prop = {"exposure": "drug Z", "outcome": "stroke", "direction": "decrease", "comparator": "placebo"}
    resource = "The settings differ in a resource one of them lacked."

    def relation(x, y):
        return cv.relationship(finding, finding, cv.study_profile({"abstract": x}), cv.study_profile({"abstract": y}), prop)

    assert relation(lacked, had) == ("DIFFERENT_POPULATION", resource)
    assert relation(lacked, "In district hospitals that also lacked oxygen blenders, infants were randomised.")[1] != resource
    assert relation("Patients without adverse events were analysed.", "Patients with adverse events were analysed.")[1] != resource


def test_all_cause_mortality_prefers_the_all_cause_estimate():
    assert cv._ALL_CAUSE.search("All-cause mortality was 8.1% versus 9.4%.")
    assert not cv._ALL_CAUSE.search("Cardiovascular mortality was 3.1% versus 4.0%.")
