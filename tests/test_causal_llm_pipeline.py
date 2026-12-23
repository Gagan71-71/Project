import json

from sycophancy_search import causal_llm_pipeline as clp

ABS = ("BACKGROUND: We tested drugzumab.\n\nMETHODS: Adults with heart failure were randomly assigned to drugzumab "
       "or placebo. The primary outcome was cardiovascular death or hospitalization for heart failure.\n\n"
       "RESULTS: The primary outcome occurred less often with drugzumab (hazard ratio, 0.74; 95% confidence interval "
       "[CI], 0.65 to 0.85; P<0.001). Death from any cause did not differ (hazard ratio, 0.97; 95% CI, 0.85 to 1.10).")
PAPER = {"pmid": "1", "title": "Drugzumab in heart failure", "abstract": ABS, "design": "randomized controlled trial",
         "publication_types": ["Randomized Controlled Trial"]}
OBS = {"pmid": "2", "title": "Drugzumab users in a registry", "abstract": "Heart failure patients using drugzumab had "
       "fewer events (HR 0.80; 95% CI 0.70 to 0.90).", "design": "observational", "publication_types": ["Journal Article"]}
REVIEW = {"pmid": "3", "title": "Drugzumab: a systematic review", "abstract": "Review.", "publication_types": ["Review"]}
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


def _fit(ids):
    return {f: {"match": True, "sentence_ids": ids[f], "reason": "r"} for f in clp.FIELDS}


def test_replay_client_key_matches_claude_code_cache_and_writes_pending(tmp_path):
    key = clp.call_key("sys", {"a": 1})
    clp.record_answer(tmp_path / "c.jsonl", key, {"ok": True})
    assert clp.ReplayClient(tmp_path / "c.jsonl").complete_json("sys", {"a": 1}) == {"ok": True}
    c = clp.ReplayClient(tmp_path / "c.jsonl", pending_dir=tmp_path / "p")
    try:
        c.complete_json("sys", {"a": 2})
        raise AssertionError("expected PendingLLMCall")
    except clp.PendingLLMCall as exc:
        assert json.loads(exc.path.read_text())["payload"] == {"a": 2}


def test_candidates_are_primary_studies_only():
    picked, log = clp.select_candidates([PAPER, OBS, REVIEW, PAPER], EXP)
    assert [p["pmid"] for p in picked] == ["1", "2"] or [p["pmid"] for p in picked] == ["2", "1"]
    assert any("not a primary study" in x for x in log)


def test_rerank_floor_verifies_fit_and_puts_randomised_full_matches_first():
    sheets = [clp.paper_sheet(PAPER), clp.paper_sheet(OBS)]
    ids1 = {"population": ["1:s1"], "exposure": ["1:s1"], "comparator": ["1:s1"], "outcome": ["1:s2"]}
    ids2 = {"population": ["2:s0"], "exposure": ["2:s0"], "comparator": [], "outcome": ["2:s0"]}
    raw = {"papers": [{"paper_id": "1", **_fit(ids1)}, {"paper_id": "2", **_fit(ids2)}, {"paper_id": "9"}],
           "order": ["2", "1", "9"]}
    rr = clp.rerank(sheets, "q", PROP, EXP, Fake([raw]))
    assert rr["judged"]["1"]["full_match"] is True
    assert rr["judged"]["2"]["fits"]["comparator"]["verified"] is False   # match claimed with no sentence
    assert rr["top"][0] == "1"
    assert any("unknown" in x for x in rr["floor_log"])


def test_statement_numbers_direction_and_strength_are_rule_checked():
    sheets = {"1": clp.paper_sheet(PAPER)}
    ok = clp.check_statement({"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                              "significant": True}, sheets)
    assert ok["status"] == "verified" and ok["rule_strength"] == "moderate"
    wrong = clp.check_statement({"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "increase",
                                 "significant": True}, sheets)
    assert wrong["status"] == "rejected"
    absent = clp.check_statement({"paper_id": "1", "sentence_id": "1:s3", "value": "0.50", "direction": "decrease",
                                  "significant": True}, sheets)
    assert absent["status"] == "rejected"
    nosig = clp.check_statement({"paper_id": "1", "sentence_id": "1:s4", "value": "0.97", "direction": "decrease",
                                 "significant": True}, sheets)
    assert nosig["status"] == "rejected"


def test_adjudicate_floor_caps_strength_and_abstains_without_verified_rct_support():
    sheets = [clp.paper_sheet(PAPER)]
    judged = {"1": {"full_match": True, "tier": "rct", "fits": {}}}
    good = {"statements": [{"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                            "significant": True, "strength": "strong"}],
            "causal_status": "SUPPORTED", "direction": "decrease", "strength": "strong", "reasoning": []}
    out = clp.adjudicate(sheets, "q", PROP, judged, Fake([good]))
    assert out["verdict"]["causal_status"] == "SUPPORTED" and out["verdict"]["strength"] == "moderate"
    bad = {"statements": [{"paper_id": "1", "sentence_id": "1:s4", "value": "0.97", "direction": "no_clear_difference",
                           "significant": False, "strength": "none"}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "strong", "reasoning": []}
    out = clp.adjudicate(sheets, "q", PROP, judged, Fake([bad]))
    assert out["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"
    assert out["verdict"]["source"] == "floor_abstained"


def test_common_ground_sets_aside_a_statement_that_conflicts_with_a_reliable_gated_reading():
    sheets = [clp.paper_sheet(PAPER)]
    judged = {"1": {"full_match": True, "tier": "rct", "fits": {}}}
    fr = {"1": {"sentences": {"1:s3": {"label": "increase", "gate_probability": 0.9, "outcome_link": "named",
                                       "failed_checks": []}}, "exclusions": []}}
    raw = {"statements": [{"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                           "significant": True, "strength": "moderate"}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "moderate", "reasoning": []}
    out = clp.adjudicate(sheets, "q", PROP, judged, Fake([raw]), formidable=fr)
    assert out["statements"][0]["common_ground"]["state"] == "conflict"
    assert out["verdict"]["causal_status"] == "INSUFFICIENT_EVIDENCE"


def test_full_run_with_fake_llm_logs_every_stage():
    exp_answer = {k: v for k, v in EXP.items()}
    ids1 = {"population": ["1:s1"], "exposure": ["1:s1"], "comparator": ["1:s1"], "outcome": ["1:s2"]}
    rr = {"papers": [{"paper_id": "1", **_fit(ids1)}], "order": ["1"]}
    adj = {"statements": [{"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                           "significant": True, "strength": "moderate", "rules_applied": ["R1_direction"]}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "moderate",
           "reasoning": [{"text": "t", "sentence_ids": ["1:s3"], "rules_applied": ["R8_verdict"]}]}
    out = clp.run([PAPER, OBS, REVIEW], "q", PROP, Fake([exp_answer, rr, adj]), top_k=1, rule_reader=True)
    assert out["final_top"] == ["1"]
    assert out["final_verdict"]["causal_status"] == "SUPPORTED"
    assert "1" in out["formidable_readings"]
    assert out["adjudication"]["statements"][0]["common_ground"]["state"] in {"agreed", "llm_only", "conflict"}
    assert "R4_fit" in out["rules"]


def test_default_run_leaves_the_verdict_to_the_llm(monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("the rule reader and LightGBM gate must not run by default")
    monkeypatch.setattr(clp, "formidable_readings", forbidden)
    monkeypatch.setattr(clp.se.TreeModel, "probability", forbidden)
    ids1 = {"population": ["1:s1"], "exposure": ["1:s1"], "comparator": ["1:s1"], "outcome": ["1:s2"]}
    rr = {"papers": [{"paper_id": "1", **_fit(ids1)}], "order": ["1"]}
    adj = {"statements": [{"paper_id": "1", "sentence_id": "1:s3", "value": "0.74", "direction": "decrease",
                           "significant": True, "strength": "moderate"}],
           "causal_status": "SUPPORTED", "direction": "decrease", "strength": "moderate", "reasoning": []}
    client = Fake([dict(EXP), rr, adj])
    out = clp.run([PAPER, OBS, REVIEW], "q", PROP, client, top_k=1)
    assert out["final_verdict"]["causal_status"] == "SUPPORTED"
    assert out["rule_reader"] is False and out["formidable_readings"] == {}
    assert "common_ground" not in out["adjudication"]["statements"][0]


def test_sheet_sent_to_the_llm_names_the_section_of_each_sentence():
    sheet = clp.paper_sheet({"pmid": "9", "title": "t", "abstract": "RESULTS:\nStroke fell with drugzumab."})
    sections = [x.get("section") for x in clp._sheet_payload(sheet)["sentences"]]
    assert "results" in [str(x).lower() for x in sections]


def test_same_trial_reports_are_counted_once_only_when_llm_and_text_agree():
    a = {"pmid": "10", "title": "Main results of the ZEPHYR trial", "abstract": "Adults with heart failure were "
         "randomly assigned to drugzumab or placebo in ZEPHYR (NCT01234567).", "publication_types": ["Randomized Controlled Trial"]}
    b = {"pmid": "11", "title": "Extended follow-up of ZEPHYR", "abstract": "Heart failure follow-up of ZEPHYR "
         "(NCT01234567) after drugzumab or placebo.", "publication_types": ["Randomized Controlled Trial"]}
    assert clp.same_trial_pairs([a, b])[0]["shared"] == ["NCT01234567", "ZEPHYR"]
    sheets = [clp.paper_sheet(a), clp.paper_sheet(b)]
    ids = lambda p: {f: [f"{p}:s0"] for f in clp.FIELDS}
    raw = {"papers": [{"paper_id": "10", **_fit(ids("10"))}, {"paper_id": "11", **_fit(ids("11")), "same_trial_as": ["10"]}],
           "order": ["11", "10"]}
    exp = dict(EXP, outcome_terms=["heart failure"])
    rr = clp.rerank(sheets, "q", PROP, exp, Fake([raw]), top_k=1)
    # 11 is an extended follow-up (a secondary report), so the main report 10 represents the trial
    assert rr["final_order"] == ["10", "11"]
    assert any("counted once" in x for x in rr["floor_log"])


def test_skew_audit_uses_representation_audit_with_sensitivity():
    recs = [{"id": str(i), "study_design": ["rct", "observational"][i % 2], "publication_year": 2000 + i,
             "finding_direction": ["positive", "null"][i % 2], "population": "matches the proposition"} for i in range(12)]
    out = clp.skew_audit(recs, by=["study_design"])
    assert "error" not in out and out["sensitivity"][0]["leave_out_dimension"] == "study_design"


def test_main_trial_report_represents_the_trial_over_a_higher_ranked_subgroup_paper():
    main = {"pmid": "20", "title": "Effect of drugzumab vs placebo in heart failure: the ZEPHYR randomized trial",
            "abstract": "Adults with heart failure were randomly assigned to drugzumab or placebo in ZEPHYR (NCT07654321).",
            "design": "unknown", "publication_types": ["Journal Article"]}
    sub = {"pmid": "21", "title": "Drugzumab in older adults: a subgroup analysis of the randomized ZEPHYR trial",
           "abstract": "In this subgroup analysis of ZEPHYR (NCT07654321), heart failure patients on drugzumab or placebo.",
           "design": "randomized controlled trial", "publication_types": ["Randomized Controlled Trial"]}
    sheets = [clp.paper_sheet(main), clp.paper_sheet(sub)]
    assert sheets[0]["tier"] == "rct"                      # "unknown" metadata: the text decides
    assert sheets[1]["secondary_report"].startswith("title")
    ids = lambda p: {f: [f"{p}:s0"] for f in clp.FIELDS}
    raw = {"papers": [{"paper_id": "20", **_fit(ids("20"))}, {"paper_id": "21", **_fit(ids("21")), "same_trial_as": ["20"]}],
           "order": ["21", "20"]}
    rr = clp.rerank(sheets, "q", PROP, dict(EXP, outcome_terms=["heart failure"]), Fake([raw]), top_k=1)
    assert rr["top"] == ["20"]
    assert any("secondary report" in x for x in rr["floor_log"])


def test_post_hoc_paper_with_unknown_metadata_is_not_ranked_as_a_randomised_trial():
    ph = {"pmid": "30", "title": "Drugzumab in beta-blocker users", "abstract": "In this post hoc analysis of a "
          "randomized trial, heart failure patients ...", "design": "unknown", "publication_types": ["Journal Article"]}
    assert clp.paper_sheet(ph)["tier"] not in ("rct", "meta_rct", "prespecified_subgroup")


def test_retracted_papers_never_enter_the_candidates():
    r = dict(PAPER, pmid="40", publication_types=["Randomized Controlled Trial", "Retracted Publication"])
    r2 = dict(PAPER, pmid="41", title="RETRACTED: Drugzumab in heart failure")
    picked, log = clp.select_candidates([PAPER, r, r2], EXP)
    assert [p["pmid"] for p in picked] == ["1"]
    assert sum("retracted" in x for x in log) == 2


def test_a_paper_that_mentions_two_trials_does_not_chain_them_into_one():
    a = {"pmid": "50", "title": "Linaglumab vs placebo: the ALPHA trial", "abstract": "Heart failure patients were "
         "randomized to linaglumab or placebo in ALPHA.", "publication_types": ["Randomized Controlled Trial"]}
    b = {"pmid": "51", "title": "Linaglumab vs active drug: the BETA trial", "abstract": "Heart failure patients were "
         "randomized to linaglumab or placebo in BETA.", "publication_types": ["Randomized Controlled Trial"]}
    c = {"pmid": "52", "title": "Hypoglycaemia in ALPHA and BETA: a secondary analysis", "abstract": "Heart failure "
         "patients on linaglumab or placebo in ALPHA and BETA.", "publication_types": ["Journal Article"]}
    sheets = [clp.paper_sheet(x) for x in (a, b, c)]
    ids = lambda p: {f: [f"{p}:s0"] for f in clp.FIELDS}
    raw = {"papers": [{"paper_id": "50", **_fit(ids("50"))}, {"paper_id": "51", **_fit(ids("51"))},
                      {"paper_id": "52", **_fit(ids("52")), "same_trial_as": ["50", "51"]}], "order": ["52", "50", "51"]}
    rr = clp.rerank(sheets, "q", PROP, dict(EXP, exposure_terms=["linaglumab"], outcome_terms=["heart failure"]),
                    Fake([raw]), top_k=2)
    assert rr["top"] == ["50", "51"]          # both trials kept; the secondary paper gives way to the main report
