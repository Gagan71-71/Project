from sycophancy_search import causal_llm_pipeline as clp
from sycophancy_search import evidence_appraisal as ea

ABS = ("BACKGROUND: We tested drugzumab.\n\nMETHODS: Adults with heart failure aged 40 to 79 years were randomly "
       "assigned to drugzumab or placebo. The primary outcome was cardiovascular death or hospitalization for heart "
       "failure.\n\nRESULTS: The primary outcome occurred less often with drugzumab (hazard ratio, 0.74; 95% "
       "confidence interval [CI], 0.65 to 0.85; P<0.001). Death from any cause did not differ (hazard ratio, 0.97; "
       "95% CI, 0.85 to 1.10).\n\nCONCLUSIONS: Drugzumab reduced events. (Funded by Acme Pharma; ZEPHYR "
       "ClinicalTrials.gov number, NCT01234567.)")
PAPER = {"pmid": "1", "title": "Drugzumab in heart failure", "abstract": ABS, "design": "randomized controlled trial",
         "publication_types": ["Randomized Controlled Trial"], "publication_date": {"year": "2020"},
         "identifiers": {"doi": "10.1/x"}}
PROP = {"population": "heart failure", "exposure": "drug class X", "comparator": "placebo",
        "outcome": "cardiovascular death or hospitalization for heart failure", "direction": "decrease"}
EXP = {"population_terms": ["heart failure"], "exposure_terms": ["drug class X", "drugzumab"],
       "comparator_terms": ["placebo"], "outcome_terms": ["cardiovascular death", "primary outcome"], "queries": ["q"]}


class Fake:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return self.answers[len(self.calls) - 1]


def _reg(**kw):
    base = {"nct_id": "NCT01234567", "acronym": "ZEPHYR", "status": "COMPLETED", "enrollment": 1000,
            "primary_completion_date": "2019-01-01", "sponsor": "Acme Pharma Inc", "has_results": True,
            "minimum_age": "40 Years", "maximum_age": "79 Years", "sex": "ALL",
            "eligibility_criteria": "Inclusion Criteria:\n* eGFR >= 30 mL/min\nExclusion Criteria:\n* eGFR < 30",
            "references": []}
    base.update(kw)
    return base


# ---------------------------------------------------------------- 2. non-significant is not no effect

def test_null_reading_separates_inconclusive_from_no_important_difference_and_margins():
    assert ea.interpret_null({"measure": "ratio", "ci": [0.65, 0.85]})["reading"] == "not_null"
    assert ea.interpret_null({"measure": "ratio", "ci": [0.85, 1.10]})["reading"] == "no_important_difference"
    wide = ea.interpret_null({"measure": "ratio", "ci": [0.40, 1.60]})
    assert wide["reading"] == "inconclusive" and "not the same as no effect" in wide["reason"]
    ni = ea.interpret_null({"measure": "ratio", "ci": [0.90, 1.20]}, "with a non-inferiority margin of 1.3")
    assert ni["reading"] == "non_inferiority_shown" and ni["margin"] == 1.3
    assert ea.interpret_null({"measure": "ratio", "ci": [0.9, 1.4]}, "margin of 1.3")["reading"] == "inconclusive"
    assert ea.interpret_null({"measure": "difference", "ci": [-2, 3]})["reading"] == "inconclusive"
    assert ea.interpret_null({"measure": "ratio", "ci": None})["reading"] == "unreadable"


# ---------------------------------------------------------------- 4. registry vs publication

def test_registry_audit_links_by_nct_then_registry_reference_then_acronym_and_counts_participants():
    papers = [PAPER, {"pmid": "5", "title": "The ALPHA trial", "abstract": "Results of ALPHA with drugzumab."}]
    reg = [_reg(),
           _reg(nct_id="NCT00000002", acronym="BETA", enrollment=300, references=[{"pmid": "77", "type": "RESULT"}]),
           _reg(nct_id="NCT00000003", acronym="ALPHA", enrollment=200),
           _reg(nct_id="NCT00000004", acronym=None, enrollment=500, has_results=False, sponsor="University of X"),
           _reg(nct_id="NCT00000005", acronym=None, enrollment=50, primary_completion_date="2026-06-01"),
           _reg(nct_id="NCT00000006", status="WITHDRAWN", enrollment=0)]
    # Without a PubMed search by NCT number the risk is not assessed (gaps-test fix 4); with it (here: nothing more
    # found) the counts below stand.
    assert ea.registry_audit(reg, papers, as_of="2026-12-19")["publication_bias_risk"] == "not assessed"
    out = ea.registry_audit(reg, papers, as_of="2026-12-19", nct_lookup={})
    states = {t["nct_id"]: t["state"] for t in out["trials"]}
    assert states == {"NCT01234567": "published_in_pool", "NCT00000002": "published_not_in_pool",
                      "NCT00000003": "published_in_pool", "NCT00000004": "no_publication_found",
                      "NCT00000005": "not_due", "NCT00000006": "not_due"}
    assert out["due"] == 4 and out["participants_without_publication"] == 500
    assert out["share_participants_without_publication"] == round(500 / 2000, 3)
    assert out["publication_bias_risk"] == "serious"
    assert out["published_not_in_pool"][0]["pmids"] == ["77"]
    weak = [l for t in out["trials"] for l in t["links"] if l["strength"] == "weak"]
    assert weak and weak[0]["pmid"] == "5"
    assert out["by_sponsor_class"]["NON_INDUSTRY"]["no_publication_found"] == 1
    assert "not proof" in out["note"]


def test_registry_audit_with_no_due_trials_is_unknown_not_low():
    out = ea.registry_audit([_reg(primary_completion_date="2026-10-01")], [PAPER], as_of="2026-12-19")
    assert out["publication_bias_risk"] == "unknown"


def test_api_v2_record_normalises_to_the_same_shape():
    v2 = {"protocolSection": {"identificationModule": {"nctId": "NCT01234567", "acronym": "ZEPHYR",
                                                       "briefTitle": "Z"},
                              "statusModule": {"overallStatus": "COMPLETED",
                                               "primaryCompletionDateStruct": {"date": "2019-01"}},
                              "designModule": {"studyType": "INTERVENTIONAL", "enrollmentInfo": {"count": 10}},
                              "sponsorCollaboratorsModule": {"leadSponsor": {"name": "Big U", "class": "OTHER"}},
                              "eligibilityModule": {"minimumAge": "18 Years", "sex": "FEMALE"},
                              "referencesModule": {"references": [{"pmid": "1", "type": "RESULT"}]}},
          "hasResults": True}
    r = ea.normalize_registry_record(v2)
    assert r["sponsor_class"]["class"] == "NON_INDUSTRY" and "registry class" in r["sponsor_class"]["source"]
    assert r["min_age_years"] == 18 and r["references"] == [{"pmid": "1", "type": "RESULT"}] and r["has_results"]


def test_sponsor_class_name_rules():
    assert ea.sponsor_class("Bayer")["class"] == "INDUSTRY"
    assert ea.sponsor_class("Novo Nordisk A/S")["class"] == "INDUSTRY"
    assert ea.sponsor_class("Population Health Research Institute")["class"] == "NON_INDUSTRY"
    assert ea.sponsor_class("National Heart, Lung, and Blood Institute (NHLBI)")["class"] == "NON_INDUSTRY"
    assert ea.sponsor_class("Zeta Group")["class"] == "UNKNOWN"


def test_paper_nct_ids_from_text_and_databank():
    assert ea.paper_nct_ids({"abstract": "NCT 01234567 and NCT07654321"}) == {"NCT01234567", "NCT07654321"}
    assert ea.paper_nct_ids({"databank": [{"accession": "NCT00000009"}]}) == {"NCT00000009"}


# ---------------------------------------------------------------- 5. applicability

def test_egfr_range_union_of_inclusion_arms_and_exclusion_floor():
    figaro = ("an estimated glomerular filtration rate (eGFR) of 25 to 90 ml per minute per 1.73 m2 or a urinary "
              "ratio of 300 to 5000 and an eGFR of at least 60 ml per minute")
    r = ea.egfr_range(figaro)
    assert r["min"] == 25 and r["max"] is None
    r2 = ea.egfr_range("Inclusion Criteria:\n* adults\nExclusion Criteria:\n* eGFR <25 mL/min/1.73 m²")
    assert r2["min"] == 25 and r2["max"] is None


def test_applicability_flags_patient_outside_registry_limits():
    reg = ea.normalize_registry_record(_reg())
    a = ea.applicability({"age": 85, "sex": "female", "egfr": 20}, [PAPER], {"1": reg})
    assert a["overall"] == "indirect"
    res = {c["field"]: c["result"] for c in a["papers"][0]["checks"]}
    assert res == {"age": "outside", "sex": "inside", "egfr": "outside"}
    ok = ea.applicability({"age": 60, "egfr": 45}, [PAPER], {"1": reg})
    assert ok["overall"] == "direct"
    assert ea.applicability(None, [PAPER], {})["assessed"] is False


# ---------------------------------------------------------------- 6. funding and spin

def test_funding_from_abstract_line_and_registry():
    f = ea.funding(PAPER, ea.normalize_registry_record(_reg()))
    assert f["stated"] == "Acme Pharma" and f["industry"] is True
    assert ea.funding({"abstract": "No funding line."})["industry"] is None


def test_spin_positive_conclusion_with_null_primary_and_trend_language():
    abs_ = ("METHODS: Adults were randomly assigned to drugzumab or placebo.\n\nRESULTS: The primary outcome did not "
            "differ between groups (hazard ratio, 0.92; 95% CI, 0.80 to 1.06; P=0.24). There was a trend toward "
            "fewer hospitalizations (P=0.08).\n\nCONCLUSIONS: Drugzumab improved outcomes and is a promising therapy.")
    sh = clp.paper_sheet({"pmid": "9", "title": "t", "abstract": abs_})
    s = ea.spin(sh)
    types = [f["type"] for f in s["flags"]]
    assert "positive_conclusion_null_primary" in types and "trend_language" in types
    clean = clp.paper_sheet(PAPER)
    assert ea.spin(clean)["flags"] == []          # primary was significant
    honest = abs_.replace("Drugzumab improved outcomes and is a promising therapy.",
                          "Drugzumab did not reduce the primary outcome.")
    assert "positive_conclusion_null_primary" not in [f["type"] for f in ea.spin(
        clp.paper_sheet({"pmid": "9", "title": "t", "abstract": honest}))["flags"]]


# ---------------------------------------------------------------- 7. cards and 3. timeline, full run

def _run(registry=None, patient=None):
    ids1 = {"population": ["1:s1"], "exposure": ["1:s1"], "comparator": ["1:s1"], "outcome": ["1:s2"]}
    rr = {"papers": [{"paper_id": "1", **{f: {"match": True, "sentence_ids": ids1[f], "reason": "r"}
                                           for f in clp.FIELDS}}], "order": ["1"]}
    adj = {"statements": [{"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                           "significant": True, "strength": "moderate", "rules_applied": ["R1_direction"]},
                          {"paper_id": "1", "sentence_id": "1:s4", "value": "0.97", "direction": "no_clear_difference",
                           "significant": False, "strength": "none", "indirect": True}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "moderate", "reasoning": []}
    return clp.run([PAPER], "q", PROP, Fake([dict(EXP), rr, adj]), top_k=1, registry=registry, patient=patient,
                   as_of="2026-12-19")


def test_full_run_adds_appraisal_without_changing_the_verdict_and_cards_trace_to_the_source():
    plain = _run()
    out = _run(registry=[_reg()], patient={"age": 85, "egfr": 20})
    assert out["final_verdict"] == plain["final_verdict"]
    ap = out["appraisal"]
    assert ap["card_check"]["failed"] == [] and ap["card_check"]["cards"] == 2
    card = ap["cards"][0]
    e = card["expand"]
    assert e["number"] == "0.74" and e["sentence"][e["number_span_in_sentence"][0]:e["number_span_in_sentence"][1]] == "0.74"
    s0, s1 = e["sentence_span_in_abstract"]
    assert ABS[s0:s1] == e["sentence"] and e["url"] == "https://pubmed.ncbi.nlm.nih.gov/1/"
    assert len(card["snippet"].split()) <= 26 and "0.74" in card["snippet"]
    # Roles are relative to the question's claim (2026-12-19 fix: "points the other way" read badly on a null verdict).
    assert card["role"] == "for the claim"
    flags = {f["type"] for f in card["flags"]}
    assert {"industry_funded", "patient_outside_eligibility"} <= flags
    null = ap["cards"][1]["expand"]["null_reading"]
    assert null["reading"] == "no_important_difference"
    assert ap["registry_audit"]["published_in_pool"] == 1
    assert ap["certainty"]["domains"]["indirectness"] == "serious"
    assert ap["certainty"]["level"] == "moderate"
    assert ap["industry_share_of_support"] == 1.0 and "Lundh" in ap["funding_note"]


def test_card_check_catches_a_tampered_sentence():
    out = _run()
    cards = out["appraisal"]["cards"]
    cards[0]["expand"]["sentence"] = cards[0]["expand"]["sentence"].replace("0.74", "0.47")
    bad = ea.verify_cards(cards, {"1": PAPER})
    assert bad["failed"] and "offsets" in bad["failed"][0]["problems"][0]


def test_timeline_calls_reversal_only_when_both_populations_match():
    sheets = {"a": {"year": 1995, "evidence": {"design": {"rank": 5, "label": "cohort", "sample_size": 50000}}},
              "b": {"year": 2002, "evidence": {"design": {"rank": 2, "label": "large randomised trial",
                                                          "sample_size": 16000}}}}
    st = [{"paper_id": "a", "sentence_id": "a:s1", "status": "verified",
           "claimed": {"direction": "decrease", "significant": True}},
          {"paper_id": "b", "sentence_id": "b:s1", "status": "verified",
           "claimed": {"direction": "no_clear_difference", "significant": False}}]
    judged = {"a": {"full_match": True, "fits": {"population": {"verified": True}}},
              "b": {"full_match": True, "fits": {"population": {"verified": True}}}}
    t = ea.evidence_timeline(st, sheets, judged)
    # Significant, then no clear difference in a stronger trial: "not confirmed", not a reversal (gaps-test fix 3).
    assert [x["year"] for x in t["standing"]] == [1995, 2002] and t["events"][0]["type"] == "not_confirmed"
    judged["a"]["fits"]["population"]["verified"] = False
    assert ea.evidence_timeline(st, sheets, judged)["events"][0]["type"] == "change_different_population"


def test_abstention_reasons_name_what_is_missing():
    adj = {"verdict": {"causal_status": "INSUFFICIENT_EVIDENCE", "source": "floor_abstained"},
           "raw_verdict": {"causal_status": "REFUTED", "direction": "no_clear_difference"},
           "statements": [{"paper_id": "1", "sentence_id": "1:s4", "status": "verified",
                           "claimed": {"direction": "no_clear_difference", "significant": False},
                           "null_reading": {"reading": "inconclusive", "reason": "wide"}}]}
    judged = {"1": {"full_match": True, "tier": "rct"}}
    sheets = {"1": {"evidence": {"design": {"sample_size": 120}}}}
    codes = [r["code"] for r in ea.abstention_reasons(adj, judged, ["1"], sheets)]
    assert {"CI_INCLUDES_NO_EFFECT", "FLOOR_HELD_BACK", "SMALL_INFORMATION"} <= set(codes)
    assert "NO_MATCHING_TRIAL" not in codes
