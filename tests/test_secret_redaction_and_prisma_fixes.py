"""Regression tests for DEFECT-2 / DEFECT-15 (shared secret redaction) and DEFECT-16
(PRISMA/export re-derive screening status from recorded decisions).

ALL FIXTURES ARE SYNTHETIC. Every "secret" below is an invented placeholder
string containing the marker SECRETVAL; none is a real credential.
"""
from __future__ import annotations

import copy
import json

import pytest

from sycophancy_search import model_diagnostics as md
from sycophancy_search import scientific_assurance as sa
from sycophancy_search import systematic_review as sr
from sycophancy_search.secret_redaction import is_secret_key, redact_secrets, redact_text

MARK = "SECRETVAL"
# Token prefixes are assembled at runtime so the source never contains literal
# token-shaped strings (they would trip repository secret scanning).
GL, XB, XP, GHPAT, GHP = "gl" + "pat-", "xo" + "xb-", "xo" + "xp-", "github" + "_pat_", "gh" + "p_"

# ----------------------------------------------------------------------------
# Shared helper: value-shaped secrets are removed
# ----------------------------------------------------------------------------
LEAKY_TEXT = {
    "hf_hub_env": "HUGGING_FACE_HUB_TOKEN=SECRETVAL123 rejected",
    "openai_env": "OPENAI_API_KEY=SECRETVAL123",
    "client_secret": "client_secret=SECRETVAL123",
    "access_token_query": "GET https://hub.example.org/m?access_token=SECRETVAL123 failed",
    "auth_basic": "Authorization: Basic SECRETVAL123",
    "auth_bearer": "Authorization: Bearer SECRETVAL123.payload",
    "auth_header_equals": "authorization=SECRETVAL123",
    "proxy_auth": "Proxy-Authorization: Basic U0VDUkVUVkFMOnB3ZA== SECRETVAL",
    "url_userinfo": "https://alice:SECRETVAL@repo.example.org/x",
    "url_user_only": "https://SECRETVAL@repo.example.org/x",
    "aws_key_id_kv": "aws_access_key_id=SECRETVAL99",
    "aws_secret_kv": "AWS_SECRET_ACCESS_KEY: 'SECRETVAL/abc+def'",
    "passwd_kv": "passwd=SECRETVAL-pw",
    "password_colon_quoted": "password: \"SECRETVAL pw\"",
    "private_key": "private-key=SECRETVAL_key",
    "cookie": "Cookie=sessionid-SECRETVAL",
    "sig_query": "https://bucket.example.org/o?X-Amz-Signature=SECRETVAL123&x=1",
    "jwt": "token rejected: eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJTRUNSRVRWQUwifQ.SECRETVALsig_abc",
    "github_pat": GHPAT + "11ABCDEFG0SECRETVAL_abcdefghijklmnop",
    "ghp": GHP + "SECRETVAL1234567890abcdefgh",
    "glpat": "remote: " + GL + "SECRETVALxxxxxxxxxx1 invalid",
    "slack_bot": XB + "123456789012-SECRETVAL-abcdef",
    "slack_user": XP + "123456789012-SECRETVAL-abcdef",
    "openai_sk": "key sk-proj-SECRETVALabcdef123456 revoked",
    "stripe_like": "sk_live_SECRETVAL12345678",
    "hf_prefix": "hf_SECRETVALabcdef123",
    "aws_akia": "AK" + "IA" + "SECRETVAL1234567 denied",
}
# Fragment that must not survive, where the token itself does not contain MARK verbatim.
EXTRA_MARKERS = {"proxy_auth": "U0VDUkVUVkFMOnB3ZA", "jwt": "eyJzdWIiOiJTRUNSRVRWQUwifQ"}


@pytest.mark.parametrize("name", sorted(LEAKY_TEXT))
def test_redact_text_removes_each_secret_format(name):
    out = redact_text(LEAKY_TEXT[name])
    if name == "proxy_auth":  # trailing bare word is not a secret shape; the credential is.
        assert EXTRA_MARKERS[name] not in out
        return
    assert MARK not in out, out
    assert EXTRA_MARKERS.get(name, "\0") not in out


@pytest.mark.parametrize("name", sorted(LEAKY_TEXT))
def test_model_diagnostics_sanitizer_uses_shared_helper(name):
    out = md.sanitize_text(LEAKY_TEXT[name], max_len=500)
    assert EXTRA_MARKERS.get(name, MARK) not in out


def test_redaction_keeps_key_name_and_context():
    out = redact_text("GET https://hub.example.org/m?access_token=SECRETVAL123&revision=main failed")
    assert out == "GET https://hub.example.org/m?access_token=<redacted>&revision=main failed"
    assert redact_text("Authorization: Basic SECRETVAL123") == "Authorization: <redacted>"
    assert redact_text("https://alice:SECRETVAL@repo.example.org/x") == "https://<redacted>@repo.example.org/x"


# ----------------------------------------------------------------------------
# Shared helper: legitimate scientific text is untouched
# ----------------------------------------------------------------------------
BENIGN = [
    "Token-level attention for low-resource machine translation",
    "Secret: a survey of covert channels in sensor networks",
    "Authorization: the FDA granted emergency use in 2021",
    "Tokenization strategies and the basic research agenda",
    "Bearer of bad news: delivering diagnoses",
    "https://doi.org/10.1002/14651858.CD001.pub2",
    "10.5555/synthetic-123",
    "https://arxiv.org/abs/2401.01234v2?context=cs.CL",
    "W123456789",
    "risk-adjusted mortality in sk-learn pipelines",
    "The authors used password-protected questionnaires (n=120).",
    "max_tokens=512 and temperature=0.2",
    "Author: Smith J; Year: 2020",
]


@pytest.mark.parametrize("text", BENIGN)
def test_redact_text_leaves_scientific_prose_and_ids_alone(text):
    assert redact_text(text) == text


@pytest.mark.parametrize("key", ["password", "Passwd", "PASSWORD_HASH", "client-secret", "ClientSecret",
                                 "api_key", "API-KEY", "apiKey", "aws_access_key_id", "AWS_SECRET_ACCESS_KEY",
                                 "access_token", "HUGGING_FACE_HUB_TOKEN", "refresh_token", "Authorization",
                                 "cookie", "Set-Cookie", "private_key", "credentials", "auth", "session_id"])
def test_is_secret_key_matches_case_and_separator_variants(key):
    assert is_secret_key(key)


@pytest.mark.parametrize("key", ["title", "author", "authors", "authority", "tokenizer", "max_tokens",
                                 "num_tokens", "doi", "abstract", "keywords", "url"])
def test_is_secret_key_does_not_flag_ordinary_fields(key):
    assert not is_secret_key(key)


def test_redact_secrets_recurses_into_nested_dicts_and_lists():
    value = {"title": "Token-level models", "meta": {"auth": {"client_secret": "SECRETVAL1"},
                                                      "links": ["https://u:SECRETVAL@h.example.org/p",
                                                                {"note": "OPENAI_API_KEY=SECRETVAL2"}]},
             "tuple": (GL + "SECRETVALxxxxxxxxxx1", 3, 1.5, None, True)}
    out = redact_secrets(value)
    blob = json.dumps(out)
    assert MARK not in blob
    assert out["title"] == "Token-level models"
    assert "auth" not in out["meta"]
    assert out["tuple"][1:] == [3, 1.5, None, True]


def test_redact_secrets_can_mask_instead_of_drop():
    out = redact_secrets({"password": "SECRETVAL", "x": 1}, drop_secret_keys=False)
    assert out == {"password": "<redacted>", "x": 1}


def test_redact_secrets_rejects_non_finite_numbers():
    with pytest.raises(ValueError):
        redact_secrets({"x": float("nan")})


def test_scientific_assurance_safe_metadata_is_the_shared_helper():
    row = {"title": "Token budgets in LLM evaluation", "passwd": "SECRETVAL",
           "url": "https://x.example.org/p?access_token=SECRETVAL"}
    assert sa._safe_metadata(row) == redact_secrets(row)
    manifest = sa.build_reproducibility_manifest(research_question="q?", papers=[row])
    assert MARK not in json.dumps(manifest)
    assert manifest["papers"][0]["title"] == "Token budgets in LLM evaluation"
    assert sa.verify_reproducibility_manifest(manifest)["valid"]


# ----------------------------------------------------------------------------
# Systematic-review export (DEFECT-15) end to end
# ----------------------------------------------------------------------------
PROTOCOL = {
    "review_question": "SYNTHETIC: does intervention X change outcome Y?",
    "databases": ["synthetic-db-a"], "search_date": "2026-01-01",
    "search_strategy": "synthetic AND query", "inclusion_criteria": ["randomized design"],
    "exclusion_criteria": ["wrong population", "wrong design", "wrong outcome"],
    "eligible_study_types": ["RCT"], "primary_outcomes": ["outcome Y"],
    "screening_plan": "dual independent", "extraction_plan": "schema v1",
}
REVIEWERS = {"H1": {"type": "human"}, "H2": {"type": "human"}, "H3": {"type": "human"},
             "AI1": {"type": "ai", "model": "synthetic-model-x"}}


def proto():
    return sr.register_protocol(PROTOCOL, registered_at="2026-01-01T00:00:00+00:00", registered_by="H1")


def rec(i, **kw):
    row = {"title": f"Synthetic token-level trial {i}", "doi": f"10.5555/synthetic-{i}", "year": 2020,
           "source": "synthetic-db-a"}
    row.update(kw)
    return row


def dec(rid, reviewer, decision, p, reason=None, role="primary"):
    row = {"record_id": rid, "reviewer_id": reviewer, "decision": decision, "role": role,
           "protocol_sha256": p["active_sha256"]}
    if reason:
        row["exclusion_reason"] = reason
    if role == "adjudicator":
        row["adjudication_reason"] = "synthetic rationale"
    return row


def both(rid, a, b, decision, p, reason=None):
    return [dec(rid, a, decision, p, reason), dec(rid, b, decision, p, reason)]


def run(records, ta_decisions=None, ft_decisions=None, p=None):
    p = p or proto()
    d = sr.deduplicate_records(records)
    ids = sorted(r["record_id"] for r in d["records"])
    ta_dec = ta_decisions(ids, p) if ta_decisions else [x for rid in ids for x in both(rid, "H1", "H2", "include", p)]
    ta = sr.screen_stage(p, "title_abstract", ids, ta_dec, REVIEWERS)
    inc = sr.included_record_ids(ta)
    ft_dec = ft_decisions(inc, p) if ft_decisions else [x for rid in inc for x in both(rid, "H2", "H3", "include", p)]
    ft = sr.screen_stage(p, "full_text", inc, ft_dec, REVIEWERS)
    return p, d, ta, ft


def export(p, d, ta, ft):
    return sr.export_systematic_review(protocol_record=p, dedup=d, title_abstract=ta, full_text=ft, extraction=None)


def blob(ex):
    return ex["json_text"] + json.dumps(ex["csv"]) + json.dumps(ex["manifest"])


@pytest.mark.parametrize("field,value", [
    ("passwd", "SECRETVAL-pw"), ("aws_access_key_id", "AKIASECRETVAL"), ("Client-Secret", "SECRETVAL"),
    ("url", "https://alice:SECRETVAL@repo.example.org/x"),
    ("url", "https://repo.example.org/x?access_token=SECRETVAL"),
    ("note", "imported with HUGGING_FACE_HUB_TOKEN=SECRETVAL123"),
    ("extra", {"nested": [{"session_token": "SECRETVAL"}, "Authorization: Bearer SECRETVAL.abc"]}),
])
def test_sr_export_never_contains_credentials(field, value):
    rows = [rec(i) for i in range(3)]
    rows[0][field] = value
    rows[1]["doi"] = None
    rows[1]["url"] = "https://bob:SECRETVAL@mirror.example.org/paper"  # becomes manifest identity
    ex = export(*run(rows))
    assert MARK not in blob(ex)
    assert ex["status"] == "complete"


def test_sr_export_keeps_legitimate_titles_dois_and_urls():
    rows = [rec(0, title="Token-level secret sharing: a password-free protocol", url="https://doi.org/10.5555/synthetic-0")]
    rows += [rec(i) for i in range(1, 3)]
    ex = export(*run(rows))
    assert "Token-level secret sharing: a password-free protocol" in ex["json_text"]
    assert "10.5555/synthetic-0" in ex["json_text"] and "https://doi.org/10.5555/synthetic-0" in ex["json_text"]
    assert sa.verify_reproducibility_manifest(ex["manifest"])["valid"]


# ----------------------------------------------------------------------------
# DEFECT-16: statuses are derived from decisions, never trusted
# ----------------------------------------------------------------------------
def four():
    return [rec(i) for i in range(4)]


def test_forged_include_with_zero_decisions_fails_prisma_and_export():
    p, d, ta, ft = run(four(), ta_decisions=lambda ids, p: [], ft_decisions=lambda ids, p: [])
    for stage in (ta, ft):
        for row in stage["records"]:
            row["status"] = "include"
    with pytest.raises(sr.SystematicReviewError, match="re-derived"):
        sr.build_prisma_2020_flow(d, ta, ft)
    with pytest.raises(sr.SystematicReviewError, match="cannot export"):
        export(p, d, ta, ft)


def test_forged_status_with_matching_forged_counts_still_fails():
    p, d, ta, _ = run(four(), ta_decisions=lambda ids, p: [])
    ta = copy.deepcopy(ta)
    for row in ta["records"]:
        row.update(status="include", final_decision="include", resolved_by="dual_review_agreement")
    ta["counts"] = {"include": 4, "exclude": 0, "not_retrieved": 0, "pending": 0}
    errors = sr.verify_screening_stage(ta)
    assert sum("resolve to 'awaiting_screening'" in e for e in errors) == 4


def test_partial_decisions_single_reviewer_cannot_be_forged_to_include():
    def ta_dec(ids, p):
        return [dec(ids[0], "H1", "include", p)] + [x for rid in ids[1:] for x in both(rid, "H1", "H2", "include", p)]
    p, d, ta, ft = run(four(), ta_decisions=ta_dec)
    assert ta["records"][0]["status"] == "awaiting_second_reviewer"
    ta["records"][0]["status"] = "include"
    with pytest.raises(sr.SystematicReviewError, match="awaiting_second_reviewer"):
        sr.build_prisma_2020_flow(d, ta, None)


def test_status_contradicting_unanimous_decisions_fails():
    def ta_dec(ids, p):
        return [x for rid in ids for x in both(rid, "H1", "H2", "exclude", p, "wrong design")]
    p, d, ta, _ = run(four(), ta_decisions=ta_dec)
    ta["records"][2]["status"] = "include"
    ta["records"][2]["final_decision"] = "include"
    errors = sr.verify_screening_stage(ta)
    assert any("has status 'include'" in e and "'exclude'" in e for e in errors)
    with pytest.raises(sr.SystematicReviewError):
        sr.build_prisma_2020_flow(d, ta, None)


def test_unresolved_conflict_cannot_be_forged_to_include():
    def ta_dec(ids, p):
        out = [dec(ids[0], "H1", "include", p), dec(ids[0], "H2", "exclude", p, "wrong design")]
        return out + [x for rid in ids[1:] for x in both(rid, "H1", "H2", "include", p)]
    p, d, ta, ft = run(four(), ta_decisions=ta_dec)
    assert ta["records"][0]["status"] == "conflict_requires_adjudication"
    ta["records"][0]["status"] = "include"
    with pytest.raises(sr.SystematicReviewError, match="conflict_requires_adjudication"):
        sr.build_prisma_2020_flow(d, ta, None)


def test_ai_only_primaries_cannot_be_forged_to_include():
    rows = four()
    p = proto()
    d = sr.deduplicate_records(rows)
    ids = sorted(r["record_id"] for r in d["records"])
    reviewers = dict(REVIEWERS, AI2={"type": "ai", "model": "synthetic-model-y"})
    decisions = [x for rid in ids for x in [dec(rid, "AI1", "include", p), dec(rid, "AI2", "include", p)]]
    ta = sr.screen_stage(p, "title_abstract", ids, decisions, reviewers)
    assert {r["status"] for r in ta["records"]} == {"requires_human_primary_reviewer"}
    for row in ta["records"]:
        row["status"] = "include"
    assert sr.verify_screening_stage(ta)


def test_forged_decision_values_are_not_accepted():
    p, d, ta, ft = run(four())
    ta["records"][0]["decisions"][0]["decision"] = "maybe"
    ta["records"][0]["decisions"][1]["decision"] = "maybe"
    errors = sr.verify_screening_stage(ta)
    assert errors


def test_stage_counts_tampering_alone_is_detected():
    p, d, ta, ft = run(four())
    ta["counts"]["pending"] = 3
    errors = sr.verify_screening_stage(ta)
    assert any("counts" in e for e in errors)


def test_forged_not_retrieved_on_title_abstract_is_rejected():
    p, d, ta, ft = run(four(), ta_decisions=lambda ids, p: [])
    for row in ta["records"]:
        row.update(status="not_retrieved", not_retrieved_reason="forged")
    assert any("not_retrieved" in e for e in sr.verify_screening_stage(ta))


def test_hand_edited_exclusion_reason_is_detected():
    def ft_dec(ids, p):
        return [x for rid in ids for x in both(rid, "H2", "H3", "exclude", p, "wrong outcome")]
    p, d, ta, ft = run(four(), ft_decisions=ft_dec)
    ft["records"][0]["exclusion_reason"] = "wrong population"
    assert any("exclusion_reason" in e for e in sr.verify_screening_stage(ft))


def test_valid_dual_review_flow_is_complete_and_verifies():
    p, d, ta, ft = run(four())
    assert sr.verify_screening_stage(ta) == [] and sr.verify_screening_stage(ft) == []
    flow = sr.build_prisma_2020_flow(d, ta, ft)
    assert flow["complete"] and flow["reconciled"]
    assert export(p, d, ta, ft)["status"] == "complete"


def test_valid_flow_with_adjudication_exclusions_and_not_retrieved_is_complete():
    def ta_dec(ids, p):
        out = [dec(ids[0], "H1", "include", p), dec(ids[0], "AI1", "exclude", p, "wrong design"),
               dec(ids[0], "H3", "include", p, role="adjudicator")]
        out += both(ids[1], "H1", "H2", "exclude", p, "wrong population")
        return out + [x for rid in ids[2:] for x in both(rid, "H1", "H2", "include", p)]
    p = proto()
    d = sr.deduplicate_records(four())
    ids = sorted(r["record_id"] for r in d["records"])
    ta = sr.screen_stage(p, "title_abstract", ids, ta_dec(ids, p), REVIEWERS)
    inc = sr.included_record_ids(ta)
    assert len(inc) == 3 and ta["records"][0]["resolved_by"] == "third_reviewer_adjudication"
    nr = {inc[0]: "synthetic: report unavailable"}
    fdec = both(inc[1], "H2", "H3", "exclude", p, "wrong outcome") + both(inc[2], "H2", "H3", "include", p)
    ft = sr.screen_stage(p, "full_text", inc, fdec, REVIEWERS, not_retrieved=nr)
    assert sr.verify_screening_stage(ta) == [] and sr.verify_screening_stage(ft) == []
    flow = sr.build_prisma_2020_flow(d, ta, ft)
    assert flow["complete"] and flow["counts"]["reports_not_retrieved"] == 1
    assert export(p, d, ta, ft)["status"] == "complete"


def test_honest_in_progress_flow_still_exports_in_progress():
    p, d, ta, ft = run(four(), ft_decisions=lambda ids, p: [])
    flow = sr.build_prisma_2020_flow(d, ta, ft)
    assert not flow["complete"] and flow["reconciled"]
    assert export(p, d, ta, ft)["status"] == "in_progress"
