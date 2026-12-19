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
    out = svc.answer_causal_question("Does smoking cause lung cancer?", client=client, verify=False, search=search)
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
