import json

from sycophancy_search import causal_llm_pipeline as clp
from sycophancy_search import evidence_quality as eq

RCT = {"pmid": "1", "title": "Drugzumab and cardiovascular outcomes", "publication_types": ["Randomized Controlled Trial"],
       "abstract": "METHODS: In this double-blind trial (NCT01234567), 4200 patients at 300 sites were randomly assigned "
                   "to drugzumab or placebo. The primary outcome was major adverse cardiovascular events. RESULTS: The "
                   "primary outcome occurred less often with drugzumab (hazard ratio, 0.80; 95% CI, 0.70 to 0.91).",
       "year": 2021}


def test_design_ladder_places_research_above_opinion_survey_and_social_media():
    small = dict(RCT, pmid="2", abstract="120 patients were randomly assigned to drugzumab or placebo.")
    meta = {"pmid": "3", "title": "Drugzumab: a meta-analysis of randomised trials", "publication_types": ["Meta-Analysis"],
            "abstract": "We pooled five randomized trials."}
    cohort = {"pmid": "4", "title": "Drugzumab users in a national registry", "publication_types": ["Journal Article"],
              "abstract": "In this retrospective cohort of 50000 patients, drugzumab use was associated with fewer events."}
    social = {"pmid": "5", "title": "What people say about drugzumab", "publication_types": ["Journal Article"],
              "abstract": "We analysed 2 million tweets and Reddit posts mentioning drugzumab and heart attacks."}
    survey = {"pmid": "6", "title": "Patient beliefs about drugzumab", "publication_types": ["Journal Article"],
              "abstract": "An online survey of 800 respondents asked whether drugzumab prevents heart attacks."}
    opinion = {"pmid": "7", "title": "Viewpoint: drugzumab is the future", "publication_types": ["Journal Article"],
               "abstract": "Drugzumab will transform care."}
    editorial = {"pmid": "8", "title": "Drugzumab enters the clinic", "publication_types": ["Editorial"], "abstract": "Bold."}
    case = {"pmid": "9", "title": "Rash after drugzumab", "publication_types": ["Case Reports"], "abstract": "A 60-year-old man."}
    mice = {"pmid": "10", "title": "Drugzumab in mice", "publication_types": ["Journal Article"],
            "abstract": "Drugzumab reduced plaque in mice fed a high-fat diet."}
    tiers = {p["pmid"]: eq.classify_design(p)["tier"] for p in (RCT, small, meta, cohort, social, survey, opinion,
                                                               editorial, case, mice)}
    assert tiers == {"1": "rct_large", "2": "rct", "3": "meta_rct", "4": "observational", "5": "social_media",
                     "6": "survey", "7": "opinion", "8": "opinion", "9": "uncontrolled", "10": "preclinical"}
    ranks = {k: eq.LADDER[v][0] for k, v in tiers.items()}
    assert max(ranks[k] for k in ("1", "2", "3", "4")) < min(ranks[k] for k in ("5", "6", "7", "8"))
    assert eq.classify_design(social)["research"] is False


def test_mentioning_another_trial_does_not_make_a_paper_a_trial():
    review = {"pmid": "11", "title": "Steroids in hospital", "publication_types": ["Journal Article"],
              "abstract": "The RECOVERY (Randomised Trials in COVID-19 Therapy) trial provided data on mortality. "
                          "We describe real-world use in 4313 patients."}
    assert eq.classify_design(review)["tier"] == "observational"


def test_quality_signals_each_carry_the_sentence_that_shows_them():
    q = eq.quality_signals(RCT)
    s = q["signals"]
    assert all(s[k]["present"] for k in ("randomised", "blinded_or_placebo", "registered", "prespecified_outcome",
                                         "interval_reported", "multicentre"))
    assert "NCT01234567" in s["registered"]["quote"] and s["sample_size"]["value"] == 4200
    assert q["score"] == 1.0
    bare = eq.quality_signals({"abstract": "Drugzumab helped people a lot."})
    assert bare["score"] == 0.0 and bare["signals"]["randomised"]["quote"] is None


def test_integrity_reads_pubmed_types_relations_openalex_and_titles():
    assert eq.integrity(dict(RCT, publication_types=["Retracted Publication"]))["status"] == "excluded"
    assert eq.integrity(dict(RCT, relations=[{"relation": "RetractionIn", "pmid": "9"}]))["status"] == "excluded"
    assert eq.integrity(dict(RCT, is_retracted=True))["status"] == "excluded"
    assert eq.integrity(dict(RCT, title="RETRACTED: Drugzumab"))["status"] == "excluded"
    notice = eq.integrity({"title": "Retraction notice", "publication_types": ["Retraction of Publication"]})
    assert "retraction_notice" in notice["flags"] and notice["status"] == "excluded"
    assert eq.integrity(dict(RCT, relations=[{"relation": "ExpressionOfConcernIn"}]))["status"] == "caution"
    assert eq.integrity(dict(RCT, relations=[{"relation": "UpdateIn"}]))["status"] == "caution"
    assert eq.integrity(dict(RCT, relations=[{"relation": "ErratumIn"}]))["status"] == "corrected"
    assert eq.integrity(RCT)["status"] == "no_flag"
    assert eq.profile(dict(RCT, is_retracted=True))["evidence_weight"] == 0.0


def test_popularity_never_reaches_ranking_or_the_model():
    hot = dict(RCT, pmid="20", cited_by_count=90000, altmetric=5000, trending=True)
    cold = dict(RCT, pmid="21", cited_by_count=0)
    assert "cited_by_count" not in eq.strip_popularity(hot) and "altmetric" not in eq.strip_popularity(hot)
    assert eq.profile(hot)["evidence_weight"] == eq.profile(cold)["evidence_weight"]
    picked, _ = clp.select_candidates([hot, cold], {"exposure_terms": ["drugzumab"]})
    blob = json.dumps(picked)
    assert "cited_by_count" not in blob and "altmetric" not in blob and "trending" not in blob


def test_older_claim_is_labelled_superseded_by_a_newer_stronger_conflicting_paper_and_kept():
    items = [{"paper_id": "old", "year": 2010, "rank": 3, "sample_size": 300, "direction": "decrease", "significant": True},
             {"paper_id": "new", "year": 2022, "rank": 2, "sample_size": 9000, "direction": "no_clear_difference",
              "significant": False},
             {"paper_id": "agree", "year": 2015, "rank": 3, "sample_size": 400, "direction": "no_clear_difference",
              "significant": False}]
    out = eq.mark_superseded(items)
    assert out["old"]["superseded_by"] == "new" and "agree" not in out and "new" not in out
    # A newer but weaker paper never supersedes a stronger older one.
    weak = [{"paper_id": "trial", "year": 2015, "rank": 2, "sample_size": 9000, "direction": "no_clear_difference",
             "significant": False},
            {"paper_id": "blog", "year": 2024, "rank": 9, "sample_size": 50, "direction": "decrease", "significant": True}]
    assert eq.mark_superseded(weak) == {}


def test_one_large_trial_is_not_outvoted_by_three_small_ones():
    big = {"paper_id": "big", "direction": "no_clear_difference", "significant": False, "evidence_weight": 0.95,
           "sample_size": 20000}
    small = [{"paper_id": f"s{i}", "direction": "decrease", "significant": True, "evidence_weight": 0.3,
              "sample_size": 60} for i in range(3)]
    res = eq.weigh_contradiction([big] + small)
    assert res["paper_counts"] == {"no_clear_difference": 1, "decrease": 3}
    assert res["leading_direction"] == "no_clear_difference"


class Fake:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return self.answers[len(self.calls) - 1]


PROP = {"population": "adults", "exposure": "drugzumab", "comparator": "placebo",
        "outcome": "major adverse cardiovascular events", "direction": "decrease"}
EXP = {"population_terms": ["patients", "adults"], "exposure_terms": ["drugzumab"], "comparator_terms": ["placebo"],
       "outcome_terms": ["cardiovascular", "primary outcome"], "queries": ["q"]}


def _fit(pid, sid="s0"):
    return {f: {"match": True, "sentence_ids": [f"{pid}:{sid}"], "reason": "r"} for f in clp.FIELDS}


def test_rerank_puts_a_well_matched_social_media_study_after_every_research_paper():
    social = {"pmid": "30", "title": "Drugzumab and cardiovascular events in social media", "year": 2024,
              "abstract": "We analysed tweets from patients and adults on drugzumab or placebo about cardiovascular events.",
              "publication_types": ["Journal Article"]}
    trial = dict(RCT, pmid="31")
    sheets = [clp.paper_sheet(social), clp.paper_sheet(trial)]
    raw = {"papers": [{"paper_id": "30", **_fit("30")},
                      {"paper_id": "31", **{f: {"match": True, "sentence_ids": ["31:s0"], "reason": "r"}
                                            for f in ("population", "exposure", "comparator")},
                       "outcome": {"match": False, "sentence_ids": [], "reason": "partial"}}],
           "order": ["30", "31"]}
    fake = Fake([raw])
    rr = clp.rerank(sheets, "q", PROP, EXP, fake, top_k=2)
    assert rr["final_order"] == ["31", "30"]
    sent = fake.calls[0][1]
    ev = {p["paper_id"]: p["evidence"] for p in sent["papers"]}
    assert ev["30"]["design"]["rung"] == 9 and ev["31"]["design"]["rung"] == 2
    assert "registered" in ev["31"]["quality_signals"]


def test_superseded_paper_cannot_carry_a_supported_verdict_but_stays_visible():
    old = {"pmid": "40", "title": "Drugzumab pilot", "year": 2009, "publication_types": ["Randomized Controlled Trial"],
           "abstract": "Overall 300 patients were randomly assigned to drugzumab or placebo. Major adverse cardiovascular "
                       "events were fewer with drugzumab (hazard ratio, 0.60; 95% CI, 0.40 to 0.90)."}
    new = {"pmid": "41", "title": "Drugzumab outcomes trial", "year": 2023, "publication_types": ["Randomized Controlled Trial"],
           "abstract": "Overall 12000 patients were randomly assigned to drugzumab or placebo. Major adverse "
                       "cardiovascular events did not differ (hazard ratio, 0.98; 95% CI, 0.90 to 1.07)."}
    sheets = [clp.paper_sheet(old), clp.paper_sheet(new)]
    judged = {"40": {"full_match": True, "tier": "rct", "fits": {}}, "41": {"full_match": True, "tier": "rct", "fits": {}}}
    raw = {"statements": [{"paper_id": "40", "sentence_id": "40:s1", "value": "0.60", "direction": "decrease",
                           "significant": True, "strength": "strong"},
                          {"paper_id": "41", "sentence_id": "41:s1", "value": "0.98", "direction": "no_clear_difference",
                           "significant": False, "strength": "none"}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "strong", "reasoning": []}
    out = clp.adjudicate(sheets, "q", PROP, judged, Fake([raw]))
    assert out["superseded"]["40"]["superseded_by"] == "41"
    assert out["statements"][0]["superseded"]["superseded_by"] == "41"     # kept, labelled
    assert out["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"


def test_supported_verdict_survives_one_small_contrary_trial_when_weights_favour_it():
    big = {"pmid": "50", "title": "Drugzumab outcomes trial", "year": 2020, "publication_types": ["Randomized Controlled Trial"],
           "abstract": "In this double-blind trial (NCT07777777), 15000 patients at 400 sites were randomly assigned to "
                       "drugzumab or placebo. The primary outcome, major adverse cardiovascular events, was lower with "
                       "drugzumab (hazard ratio, 0.80; 95% CI, 0.72 to 0.89)."}
    small = {"pmid": "51", "title": "Drugzumab small trial", "year": 2021, "publication_types": ["Randomized Controlled Trial"],
             "abstract": "Overall 90 patients were randomly assigned to drugzumab or placebo. Major adverse cardiovascular "
                         "events were more frequent with drugzumab (hazard ratio, 1.90; 95% CI, 1.05 to 3.40)."}
    sheets = [clp.paper_sheet(big), clp.paper_sheet(small)]
    judged = {p: {"full_match": True, "tier": "rct", "fits": {}} for p in ("50", "51")}
    sid_big = next(k for k, v in sheets[0]["sentences"].items() if "0.80" in v["text"])
    sid_small = next(k for k, v in sheets[1]["sentences"].items() if "1.90" in v["text"])
    raw = {"statements": [{"paper_id": "50", "sentence_id": sid_big, "value": "0.80", "direction": "decrease",
                           "significant": True, "strength": "moderate"},
                          {"paper_id": "51", "sentence_id": sid_small, "value": "1.90", "direction": "increase",
                           "significant": True, "strength": "strong"}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "moderate", "reasoning": []}
    out = clp.adjudicate(sheets, "q", PROP, judged, Fake([raw]))
    assert out["verdict"]["causal_status"] == "SUPPORTED"
    assert any("weights (R12)" in x for x in out["floor_log"])
