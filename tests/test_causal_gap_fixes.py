"""Regression tests for the gap fixes of 2026-12-19 (search width, observational rate-up, #246 checks, small bugs,
one entry point for the app, API and MCP server). Offline: every LLM and search call is a fake."""
from __future__ import annotations

import json

from sycophancy_search import causal_engine_service as svc
from sycophancy_search import causal_llm_pipeline as clp
from sycophancy_search import evidence_appraisal as ea
from sycophancy_search import evidence_quality as eq
from sycophancy_search import llm_guardrails as gr

PROP = {"population": "adults", "exposure": "smoking", "comparator": "non-smoking", "outcome": "lung cancer",
        "direction": "increase"}
EXP = {"population_terms": ["adults"], "exposure_terms": ["smoking", "cigarette"], "comparator_terms": ["non-smoking"],
       "outcome_terms": ["lung cancer"], "queries": ["smoking lung cancer"]}
FIT = {f: {"verified": True} for f in clp.FIELDS}


def _paper(pid, title, abstract, types=("Observational Study",), year=None):
    p = {"pmid": pid, "title": title, "abstract": abstract, "publication_types": list(types)}
    if year:
        p["publication_date"] = {"year": str(year)}
    return p


class Answers:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        a = self.answers.pop(0)
        return a(payload) if callable(a) else a


# ---------------------------------------------------------------- small bugs

def test_leading_dot_decimals_are_read_whole():
    assert gr.number_stands_alone("P = .65", "Mortality did not differ (P = .65).")
    assert not gr.number_stands_alone("19", "patients with COVID-19")
    assert clp._num("P = .65") == 0.65 and clp._num(".04") == 0.04 and clp._num("1.33") == 1.33


def test_off_question_papers_do_not_fill_the_top_when_a_duplicate_is_set_aside():
    papers = [_paper(str(i), f"T{i}", "x", ("Randomized Controlled Trial",)) for i in range(1, 5)]
    sheets = [clp.paper_sheet(p) for p in papers]
    yes = {"match": True, "sentence_ids": [], "reason": ""}

    def judged_for(pid, fit):
        ids = [f"{pid}:title"]
        return {"paper_id": pid, **{f: {**yes, "match": fit, "sentence_ids": ids} for f in clp.FIELDS}}

    raw = {"papers": [judged_for("1", True), judged_for("2", True), judged_for("3", False), judged_for("4", False)],
           "order": ["1", "2", "3", "4"]}
    exp = {f"{f}_terms": [] for f in clp.FIELDS}   # no terms: a cited title verifies a claimed fit
    rr = clp.rerank(sheets, "q", PROP, exp, Answers([raw]), top_k=4, guards=False)
    assert rr["top"] == ["1", "2"]
    assert any("off-question papers kept out of the top" in x for x in rr["floor_log"])


def test_formidable_reader_uses_the_outcome_synonym_the_paper_names():
    p = _paper("9", "Drug A and CV death", "RESULTS: CV death was lower with drug A than placebo (hazard ratio 0.80, "
               "95% CI 0.70 to 0.91).", ("Randomized Controlled Trial",))
    prop = {"population": "adults", "exposure": "drug A", "comparator": "placebo",
            "outcome": "cardiovascular death", "direction": "decrease"}
    exp = {"exposure_terms": ["drug A"], "comparator_terms": ["placebo"], "outcome_terms": ["cardiovascular death",
                                                                                            "CV death"]}
    fr = clp.formidable_readings(p, prop, exp)
    assert fr["outcome_term"] == "CV death"


# ---------------------------------------------------------------- wider search without more noise

def test_candidates_are_tiered_by_naming_exposure_and_outcome_and_trials_kept_past_the_limit():
    noise = [_paper(f"n{i}", f"Smoking cessation apps {i}", "smoking smoking smoking survey", ("Journal Article",))
             for i in range(5)]
    on = _paper("a1", "Cigarette use and lung cancer", "lung cancer rose with cigarette use", ("Journal Article",))
    trial = _paper("t1", "A randomised trial of a smoking cessation drug on lung cancer", "lung cancer smoking",
                   ("Randomized Controlled Trial",))
    picked, log = clp.select_candidates(noise + [on, trial], EXP, limit=1, rct_cap=5)
    ids = [p["pmid"] for p in picked]
    assert ids[0] in ("a1", "t1") and "t1" in ids and not any(i.startswith("n") for i in ids)
    assert {p["relevance_tier"] for p in picked} == {"A"}
    assert "tier A" in log[-1]


def test_rerank_judges_a_wide_pool_in_batches():
    papers = [_paper(str(i), f"T{i}", "x") for i in range(clp.RERANK_BATCH + 3)]
    sheets = [clp.paper_sheet(p) for p in papers]
    client = Answers([lambda pl: {"papers": [], "order": [x["paper_id"] for x in pl["papers"]]}] * 2)
    rr = clp.rerank(sheets, "q", PROP, {f"{f}_terms": [] for f in clp.FIELDS}, client, guards=False)
    assert len(client.calls) == 2 and len(client.calls[0][1]["papers"]) == clp.RERANK_BATCH
    assert rr["llm_order"][:3] == ["0", "1", "2"] and any("batches" in x for x in rr["floor_log"])


def test_build_pool_joins_queries_and_adds_a_trial_query_naming_exposure_and_outcome():
    seen = []

    def search(q, per_page):
        seen.append(q)
        return [{"pmid": "1", "title": "a", "abstract": "", "publication_type": "Randomized Controlled Trial; "
                 "Journal Article", "year": 2001}, {"pmid": str(len(seen) + 1), "title": "b", "abstract": ""}]

    pool, log = svc.build_pool("q", EXP, search)
    assert len(seen) == 2 and "randomized controlled trial[pt]" in seen[1] and "lung cancer" in seen[1]
    assert {p["pmid"] for p in pool} == {"1", "2", "3"}
    assert pool[0]["publication_types"] == ["Randomized Controlled Trial", "Journal Article"]
    assert pool[0]["publication_date"] == {"year": "2001"} and log[1]["new"] == 1


# ---------------------------------------------------------------- observational rate-up

COHORT = _paper("11", "Smoking and lung cancer: a prospective cohort of 40000 doctors",
                "METHODS: A prospective cohort of 40000 doctors. RESULTS: Smokers had a higher risk of lung cancer "
                "(relative risk 9.10, 95% CI 5.20 to 15.90). Risk rose with the number of cigarettes smoked, a "
                "dose-response relationship.")
CASECONTROL = _paper("12", "Cigarette smoking and lung cancer: a case-control study",
                     "METHODS: 1400 cases. RESULTS: Smoking was associated with lung cancer (odds ratio 8.20, 95% CI "
                     "5.10 to 13.20).")


def _adjudicate(papers, status="SUPPORTED", values=("9.10", "8.20"), randomised=False):
    sheets = [clp.paper_sheet(p) for p in papers]
    judged = {s["paper_id"]: {"fits": FIT, "full_match": True, "randomised": randomised, "tier": s["tier"],
                              "same_trial_as": []} for s in sheets}
    sids = [[k for k, v in s["sentences"].items() if v["effects"]][0] for s in sheets]
    st = [{"paper_id": s["paper_id"], "sentence_id": sid, "value": v, "orientation": "exposure_vs_comparator",
           "direction": "increase", "significant": True, "strength": "strong", "indirect": False}
          for s, sid, v in zip(sheets, sids, values)]
    raw = {"statements": st, "causal_status": status, "direction": "increase", "strength": "strong", "reasoning": []}
    return clp.adjudicate(sheets, "q", PROP, judged, Answers([raw]), expansion=EXP)


def test_two_large_consistent_observational_studies_can_carry_supported_at_low_certainty():
    out = _adjudicate([COHORT, CASECONTROL])
    assert out["verdict"]["causal_status"] == "SUPPORTED" and out["verdict"]["source"] == "observational_rated_up"
    assert out["verdict"]["strength"] == "mild" and "low" in out["verdict"]["certainty_cap"]


def test_one_observational_study_is_not_enough_and_the_floor_never_raises_a_verdict():
    assert _adjudicate([COHORT], values=("9.10",))["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"
    kept = _adjudicate([COHORT, CASECONTROL], status="ASSOCIATION_ONLY")
    assert kept["verdict"]["causal_status"] == "ASSOCIATION_ONLY" and kept["observational_rate_up"]["met"]


def test_rate_up_needs_a_large_effect_or_dose_response():
    small = _paper("13", "Coffee and lung cancer cohort", "METHODS: cohort. RESULTS: Lung cancer was more common "
                   "(relative risk 1.30, 95% CI 1.10 to 1.50).")
    small2 = _paper("14", "Coffee and lung cancer case-control", "RESULTS: odds ratio 1.40, 95% CI 1.15 to 1.70.")
    out = _adjudicate([small, small2], values=("1.30", "1.40"))
    assert out["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE" and not out["observational_rate_up"]["met"]


# ---------------------------------------------------------------- #246 checks

def _reg(**kw):
    base = {"nct_id": "NCT00000010", "title": "Drug A in kidney disease", "interventions": ["Drug A"],
            "conditions": ["Chronic kidney disease"], "status": "COMPLETED", "enrollment": 4000,
            "start_date": "2015-01", "primary_completion_date": "2020-01-01", "references": []}
    base.update(kw)
    return base


TERMS = {"exposure_terms": ["drug A"], "population_terms": ["kidney disease"], "outcome_terms": ["kidney failure"]}


def test_registry_finds_publications_by_nct_number_and_marks_retracted_and_off_question_trials():
    regs = [_reg(), _reg(nct_id="NCT00000011", references=[{"pmid": "50", "type": "RESULT"}]),
            _reg(nct_id="NCT00000012", title="Drug B in asthma", interventions=["Drug B"], conditions=["Asthma"]),
            _reg(nct_id="NCT00000013")]
    pool_and_more = [{"pmid": "50", "title": "Background review", "publication_date": {"year": "2010"}},
                     {"pmid": "60", "title": "[Retracted] Drug A trial", "is_retracted": True}]
    lookup = {"NCT00000010": [{"pmid": "99", "year": 2021}], "NCT00000013": [{"pmid": "60", "year": 2021}]}
    out = ea.registry_audit(regs, [], as_of="2026-12-19", nct_lookup=lookup, question_terms=TERMS,
                            all_papers=pool_and_more)
    st = {t["nct_id"]: t for t in out["trials"]}
    assert st["NCT00000010"]["state"] == "published_not_in_pool"
    assert st["NCT00000010"]["links"][0]["how"] == "PubMed lists the NCT number"
    assert st["NCT00000011"]["state"] == "no_publication_found" and st["NCT00000011"]["ignored_references"]
    assert st["NCT00000012"]["state"] == "off_question" and out["off_question"] == 1
    assert st["NCT00000013"]["state"] == "published_retracted" and out["published_retracted"] == ["NCT00000013"]
    assert out["due"] == 3 and out["pubmed_searched_by_nct"] is True


def test_patient_fit_reads_registry_ranges_and_abstract_eligibility_sentences_only():
    assert ea.egfr_range("eGFR >= 20 and < 45 mL/min/1.73 m2") == {"min": 20.0, "max": 45.0,
                                                                  "evidence": ["eGFR >= 20 and < 45"]}
    abstract = ("METHODS: We enrolled adults with an eGFR of 25 to 75. RESULTS: In patients with an eGFR of 10 to 20 "
                "the hazard ratio was 0.8.")
    assert "10 to 20" not in ea.eligibility_text(abstract)
    p1 = {"pmid": "1", "abstract": abstract}
    p2 = {"pmid": "2", "abstract": "METHODS: Patients aged 40 to 79 years were enrolled. RESULTS: Fewer events."}
    out = ea.applicability({"age": 82, "egfr": 15}, [p1, p2], {})
    assert out["overall"] == "indirect"


def test_timeline_reversal_needs_significant_results_both_ways_and_harm_signal_is_named():
    sheets = {"a": {"year": 2000, "evidence": {"design": {"rank": 3, "label": "trial", "sample_size": 500}}},
              "b": {"year": 2010, "evidence": {"design": {"rank": 2, "label": "large trial", "sample_size": 9000}}}}
    judged = {k: {"full_match": True, "fits": {"population": {"verified": True}}} for k in "ab"}

    def st(pid, d, sig):
        return {"paper_id": pid, "sentence_id": f"{pid}:s1", "status": "verified",
                "claimed": {"direction": d, "significant": sig}, "rule_reading": {"measure": "ratio"}}
    rev = ea.evidence_timeline([st("a", "decrease", True), st("b", "increase", True)], sheets, judged, want="decrease")
    assert rev["events"][0]["type"] == "reversal"
    harm = ea.evidence_timeline([st("a", "no_clear_difference", False), st("b", "increase", True)], sheets, judged,
                                want="decrease")
    assert harm["events"][0]["type"] == "new_harm_signal"
    text_only = [dict(st("a", "decrease", True), status="text_only"), st("b", "increase", True)]
    assert ea.evidence_timeline(text_only, sheets, judged, want="decrease")["events"] == []


def test_certainty_is_at_most_low_when_the_floor_held_back_and_null_borderline_is_marked():
    reasons = [{"code": "FLOOR_HELD_BACK"}, {"code": "CI_INCLUDES_NO_EFFECT", "reading": "no_important_difference"}]
    c = ea.certainty({"causal_status": "INSUFFICIENT_EVIDENCE"}, reasons, randomised=True, publication=None,
                     applic=None, timeline=None)
    assert c["level"] == "low" and c["caps"]
    nr = ea.interpret_null({"measure": "ratio", "ci": [0.77, 1.04]})
    assert nr["reading"] == "no_important_difference" and nr["borderline"] is True
    assert "borderline" not in ea.interpret_null({"measure": "ratio", "ci": [0.90, 1.05]})


def test_superseded_needs_comparable_patients():
    inpatient = eq.population_signature({"abstract": "METHODS: We enrolled hospitalized adults. RESULTS: x"})
    outpatient = eq.population_signature({"abstract": "METHODS: Outpatients aged 18 to 65 years were enrolled."})
    items = [{"paper_id": "old", "year": 2000, "rank": 3, "sample_size": 300, "direction": "decrease",
              "significant": True, "population": inpatient},
             {"paper_id": "new", "year": 2010, "rank": 2, "sample_size": 9000, "direction": "no_clear_difference",
              "significant": False, "population": outpatient}]
    assert eq.mark_superseded(items) == {}
    items[1]["population"] = inpatient
    assert eq.mark_superseded(items)["old"]["superseded_by"] == "new"


# ---------------------------------------------------------------- one entry point

def test_service_answers_a_question_offline_with_the_pipeline_inside():
    def search(q, per_page):
        return [{"pmid": "11", "title": COHORT["title"], "abstract": COHORT["abstract"],
                 "publication_type": "Observational Study", "year": 1954},
                {"pmid": "12", "title": CASECONTROL["title"], "abstract": CASECONTROL["abstract"],
                 "publication_type": "Observational Study", "year": 1950}]

    def rerank(pl):
        return {"papers": [{"paper_id": x["paper_id"], **{f: {"match": True, "sentence_ids": [f"{x['paper_id']}:title"],
                                                              "reason": ""} for f in clp.FIELDS}}
                           for x in pl["papers"]], "order": [x["paper_id"] for x in pl["papers"]]}

    def adjudicate(pl):
        st = []
        for x in pl["papers"]:
            sid = next(s["id"] for s in x["sentences"] if any(c.isdigit() for c in s["text"]) and "95%" in s["text"])
            st.append({"paper_id": x["paper_id"], "sentence_id": sid, "value": "9.10" if x["paper_id"] == "11" else "8.20",
                       "orientation": "exposure_vs_comparator", "direction": "increase", "significant": True,
                       "strength": "strong", "indirect": False})
        return {"statements": st, "causal_status": "SUPPORTED", "direction": "increase", "strength": "strong",
                "reasoning": []}

    prop = dict(PROP, population="", comparator="")   # no population or comparator words to verify in the titles
    expansion = {"exposure_terms": ["smoking", "cigarette"], "outcome_terms": ["lung cancer"], "queries": ["q"]}
    client = Answers([prop, expansion, rerank, adjudicate])
    out = svc.answer_causal_question("Does smoking cause lung cancer?", client=client, verify=False, search=search,
                                     use_chembl=False, use_registry=False, harms=0, matcher=None)
    assert out["proposition"]["exposure"] == "smoking" and out["pool_size"] == 2
    assert out["summary"]["verdict"] == "SUPPORTED" and out["summary"]["source"] == "observational_rated_up"
    assert out["summary"]["evidence"] and out["summary"]["evidence"][0]["url"].startswith("https://pubmed")
    json.dumps(out, default=str)


def test_proposition_parse_fails_closed():
    import pytest
    with pytest.raises(ValueError):
        svc.proposition_from_question("tell me about statins", Answers([{"exposure": "statins"}]))


def test_app_api_and_mcp_expose_the_engine():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    roles = (root / "src/sycophancy_search/access_control/roles.py").read_text()
    assert '("POST", "/v1/causal/answer"): "evidence.run"' in roles
    assert "'/v1/causal/answer'" in (root / "api_server.py").read_text()
    assert "'answer_causal_question'" in (root / "mcp_server.py").read_text()
    assert "answer_causal_question" in (root / "app.py").read_text()


# ---------------------------------------------------------------- second round (2026-12-19 evening)

def _rct(pid, title, abstract):
    return _paper(pid, title, abstract, ("Randomized Controlled Trial",))


MG_PROP = {"population": "suspected acute myocardial infarction", "exposure": "magnesium", "comparator": "placebo",
           "outcome": "mortality", "direction": "decrease"}
MG_EXP = {f + "_terms": [MG_PROP[f]] for f in clp.FIELDS}
SMALL = _rct("1", "Intravenous magnesium in suspected acute myocardial infarction (LIMIT-2)",
             "METHODS: 2316 patients with suspected acute myocardial infarction were randomly assigned to magnesium or "
             "placebo. RESULTS: Mortality was lower with magnesium (relative risk 0.76, 95% CI 0.59 to 0.98).")
BIG = _rct("2", "A randomised trial of intravenous magnesium in 58050 patients with suspected acute myocardial infarction",
           "METHODS: 58050 patients with suspected acute myocardial infarction were randomly assigned to magnesium or "
           "placebo. RESULTS: Mortality did not differ (relative risk 1.06, 95% CI 0.99 to 1.13).")


def _mg(papers, values, dirs, sig, status="SUPPORTED"):
    sheets = [clp.paper_sheet(p) for p in papers]
    judged = {s["paper_id"]: {"fits": FIT, "full_match": True, "randomised": True, "tier": s["tier"]} for s in sheets}
    sids = [[k for k, v in s["sentences"].items() if v["effects"]][0] for s in sheets]
    st = [{"paper_id": s["paper_id"], "sentence_id": sid, "value": v, "orientation": "exposure_vs_comparator",
           "direction": d, "significant": g, "strength": "moderate", "indirect": False}
          for s, sid, v, d, g in zip(sheets, sids, values, dirs, sig)]
    raw = {"statements": st, "causal_status": status, "direction": "decrease", "strength": "moderate", "reasoning": []}
    return clp.adjudicate(sheets, "q", MG_PROP, judged, Answers([raw]), expansion=MG_EXP)


def test_a_bigger_null_trial_that_rules_out_the_effect_blocks_supported():
    out = _mg([SMALL, BIG], ["0.76", "1.06"], ["decrease", "no_clear_difference"], [True, False])
    assert out["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"
    assert any(x.startswith("R14_null_outweighs") for x in out["guard_log"])
    alone = _mg([SMALL], ["0.76"], ["decrease"], [True])
    assert alone["verdict"]["causal_status"] == "SUPPORTED"


def test_a_small_or_compatible_null_trial_does_not_block():
    wide = _rct("3", "A small trial of magnesium in acute myocardial infarction",
                "METHODS: 120 patients were randomly assigned. RESULTS: Mortality did not differ (relative risk 0.80, "
                "95% CI 0.40 to 1.60).")
    out = _mg([SMALL, wide], ["0.76", "0.80"], ["decrease", "no_clear_difference"], [True, False])
    assert out["verdict"]["causal_status"] == "SUPPORTED"


def test_time_window_and_dose_outside_the_question_are_not_matches():
    prop = {"exposure": "alteplase 0.9 mg/kg", "outcome": "mRS 0-1", "time_window": "within 4.5 hours"}
    assert "time window" in clp.scope_problem("Patients treated 0 to 6 hours after stroke onset", prop)
    assert "time window" in clp.scope_problem("ATLANTIS enrolled patients within 3 to 5 hours of onset", prop)
    assert clp.scope_problem("Patients treated 3 to 4.5 hours after onset", prop) == ""
    assert clp.scope_problem("Patients treated within 3 hours of onset", prop) == ""
    assert "dose" in clp.scope_problem("alteplase 1.1 mg/kg within 3 hours", prop)
    assert clp.scope_problem("alteplase 0.9 mg/kg within 3 hours", prop) == ""


def test_systematic_reviews_are_a_cross_check_never_a_vote():
    review = _paper("r1", "Magnesium for acute myocardial infarction: a meta-analysis of randomised trials",
                    "RESULTS: Pooled mortality with magnesium did not differ (relative risk 1.02, 95% CI 0.96 to 1.08). "
                    "Mortality with beta-carotene was higher (relative risk 1.20, 95% CI 1.05 to 1.40).",
                    ("Meta-Analysis", "Systematic Review"))
    picked, _ = clp.select_candidates([SMALL, review], MG_EXP)
    assert [p["pmid"] for p in picked] == ["1"]
    revs = clp.select_reviews([SMALL, review], MG_EXP)
    chk = clp.review_check(revs, MG_EXP, {"causal_status": "SUPPORTED", "direction": "decrease"}, "decrease")
    assert chk["disagreeing"] == ["r1"]
    c = ea.certainty({"causal_status": "SUPPORTED"}, [], randomised=True, publication=None, applic=None,
                     timeline=None, reviews=chk)
    assert c["domains"]["inconsistency"] == "serious" and c["level"] == "moderate"


def test_absolute_risks_and_number_needed():
    a = ea.absolute_effect("Stroke 0.41% per year with warfarin vs 2.98% per year with control.", "decrease")
    assert a["difference_per_100"] == -2.57 and a["number_needed"]["value"] == 39 and a["per_year"]
    b = ea.absolute_effect("2.98% in the placebo group vs 0.41% with warfarin", "decrease")
    assert b["risk_exposure_pct"] == 0.41
    c = ea.absolute_effect("257 of 5128 vs 203 of 5123", "increase")
    assert c["number_needed"]["kind"] == "to harm"
    assert "order" in ea.absolute_effect("5% vs 9%", "increase")


def test_risk_of_bias_from_the_abstract():
    good = ea.risk_of_bias({"abstract": "In this double-blind, placebo-controlled trial (NCT01234567), patients were "
                                        "randomly assigned by an interactive web system. Analysis was by intention to "
                                        "treat."})
    assert good["overall"] == "low"
    bad = ea.risk_of_bias({"abstract": "In this open-label trial, patients were randomly assigned. Pain was the "
                                       "primary outcome. 25% were lost to follow-up. The trial was stopped early."})
    assert bad["overall"] == "high" and bad["domains"]["missing_data"]["level"] == "high" and bad["notes"]
    c = ea.certainty({"causal_status": "SUPPORTED"}, [], randomised=True, publication=None, applic=None,
                     timeline=None, bias={"1": bad})
    assert c["domains"]["risk_of_bias"].startswith("serious") and c["level"] == "moderate"


def test_records_from_several_providers_are_joined_and_preprints_marked():
    rows = [{"pmid": "1", "doi": "10.1/a", "title": "Trial A of drug X", "abstract": "short", "source": "PubMed",
             "publication_type": "Randomized Controlled Trial"},
            {"doi": "10.1/A", "title": "Trial A of drug X", "abstract": "a much longer abstract", "source": "OpenAlex"},
            {"title": "Drug X preprint about stroke outcomes", "doi": "10.1101/x", "source": "Europe PMC",
             "europepmc_source": "PPR", "abstract": "x"}]
    out = svc.merge_records(rows)
    assert len(out) == 2 and out[0]["providers"] == ["PubMed", "OpenAlex"]
    assert out[0]["abstract"] == "a much longer abstract" and out[0]["pmid"] == "1"
    pre = out[1]
    assert pre["is_preprint"] and pre["pmid"] == "doi:10.1101/x"
    assert eq.integrity(pre)["status"] == "caution" and "preprint" in eq.integrity(pre)["flags"]


def test_chembl_synonyms_and_registry_fetch_use_the_given_transport():
    def get(url, params):
        if "chembl" in url:
            return {"molecules": [{"pref_name": "WARFARIN", "molecule_synonyms": [{"molecule_synonym": "Coumadin"},
                                                                                 {"molecule_synonym": "NSC-59813"}]}]}
        return {"studies": [{"protocolSection": {"identificationModule": {"nctId": "NCT00000001"}}}]}
    names, _ = svc.chembl_synonyms(["warfarin"], get)
    assert "Coumadin" in names and not any("59813" in n for n in names)
    studies, log = svc.fetch_registry({"exposure_terms": ["warfarin"], "population_terms": ["atrial fibrillation"]},
                                      get)
    assert len(studies) == 1 and log["query"]["query.intr"] == "warfarin"


def test_service_runs_the_main_harm_beside_the_benefit():
    def search(q, per_page):
        return [{"pmid": "11", "title": COHORT["title"], "abstract": COHORT["abstract"],
                 "publication_type": "Observational Study", "year": 1954}]
    empty_rerank = {"papers": [], "order": []}
    insufficient = {"statements": [], "causal_status": "INSUFFICIENT_EVIDENCE", "direction": "unclear",
                    "strength": "none", "reasoning": []}
    prop = {"population": "", "exposure": "smoking", "comparator": "", "outcome": "lung cancer", "direction": "increase"}
    exp = {"exposure_terms": ["smoking"], "outcome_terms": ["lung cancer"], "queries": ["q"]}
    hexp = {"exposure_terms": ["smoking"], "outcome_terms": ["chronic obstructive pulmonary disease"], "queries": ["q"]}
    client = Answers([exp, empty_rerank, insufficient, {"harm_outcomes": ["chronic obstructive pulmonary disease"]},
                      hexp, empty_rerank, insufficient])
    out = svc.answer_causal_question("q", proposition=prop, client=client, verify=False, search=search,
                                     use_chembl=False, use_registry=False, harms=1, matcher=None)
    assert out["harms"][0]["outcome"] == "chronic obstructive pulmonary disease"
    assert out["summary"]["harms"][0]["verdict"] == "INSUFFICIENT_EVIDENCE"
    assert out["result"]["final_verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"


# ---------------------------------------------------------------- fixes from the 2026-12-19 real-question test

def test_rct_type_beats_background_words_and_sample_size_reads_adjectives():
    p = _rct("21", "Vitamins E and C in the prevention of cardiovascular disease in men",
             "CONTEXT: Basic research and observational studies suggest vitamin E may reduce risk. There were 14,641 "
             "US male physicians enrolled, including 754 men with prevalent disease.")
    sh = clp.paper_sheet(p)
    assert sh["tier"] == "rct" and sh["evidence"]["design"]["sample_size"] == 14641


def test_section_headings_are_not_trial_names():
    a = {"pmid": "1", "title": "x", "abstract": "CONTEXT: a. OBJECTIVES: b. MAIN OUTCOMES: c."}
    b = {"pmid": "2", "title": "y", "abstract": "CONTEXT: d. OBJECTIVES: e. MAIN OUTCOMES: f."}
    assert clp.same_trial_pairs([a, b]) == []


def test_time_windows_need_treatment_timing_words_and_read_strata():
    prop = {"exposure": "tranexamic acid", "time_window": "within 3 hours of injury"}
    crash = ("Patients were randomised within 8 h of injury. Treatment given <=1 h from injury reduced death due to "
             "bleeding, and treatment given between 1 and 3 h also reduced it.")
    assert clp.scope_problem(crash, prop) == ""
    assert clp.scope_problem("A second CT scan was done 24-48 hours later.", prop) == ""


def test_absolute_effects_skip_null_and_read_middle_dots():
    a = ea.absolute_effect("Death 18·5% with tranexamic acid vs 19·8% with placebo", "no_clear_difference", False)
    assert a["risk_exposure_pct"] == 18.5 and a["risk_comparator_pct"] == 19.8 and a["number_needed"] is None


def test_review_survival_ratio_on_a_mortality_question_points_the_other_way():
    review = _paper("r2", "Magnesium in myocardial infarction: meta-analysis",
                    "RESULTS: Magnesium improved survival free of mortality (odds ratio for survival 1.30, 95% CI 1.10 to 1.50).",
                    ("Meta-Analysis",))
    chk = clp.review_check([review], MG_EXP, {"causal_status": "SUPPORTED", "direction": "decrease"}, "decrease")
    assert chk["reviews"][0]["pooled"]["direction"] == "decrease" and chk["reviews"][0]["reading"] == "agrees"


def test_risk_of_bias_low_for_a_blinded_trial_and_failed_lookups_are_not_assessed():
    blinded = ea.risk_of_bias({"abstract": "In this double-blind, placebo-controlled trial, patients were randomly "
                                           "assigned. Analysis was by intention to treat."})
    # Randomisation and registration go unreported in this abstract: two gaps, so not "low" (changed 2026-12-19).
    assert blinded["overall"] == "not enough reported"
    full = ea.risk_of_bias({"abstract": "In this double-blind, placebo-controlled trial (NCT00000001), patients were "
                                        "randomly assigned. Analysis was by intention to treat."})
    assert full["overall"] == "low"

    def broken(nct):
        raise RuntimeError("blocked")
    out = ea.registry_audit([_reg()], [], as_of="2026-12-19", nct_lookup=broken)
    assert out["publication_bias_risk"] == "not assessed" and out["nct_lookups_failed"] == 1


def test_scan_time_is_not_a_treatment_window():
    from sycophancy_search.causal_llm_pipeline import paper_windows
    txt = ("The primary outcome was the increase in size of intracranial haemorrhage growth between a CT scan at "
           "hospital admission and a second scan 24-48 hours later.")
    assert paper_windows(txt) == []
    assert paper_windows("Patients were randomised within 8 hours of injury.")[0][1] == 8.0


def test_risk_of_bias_low_needs_most_domains_reported():
    from sycophancy_search.evidence_appraisal import risk_of_bias
    two_missing = {"title": "A randomised trial", "abstract": "In this double-blind randomised trial, patients were "
                   "analysed by intention-to-treat."}
    assert risk_of_bias(two_missing)["overall"] in ("low", "not enough reported")
    none_reported = {"title": "A randomised trial", "abstract": "Patients were randomised to drug or placebo."}
    assert risk_of_bias(none_reported)["overall"] == "not enough reported"
