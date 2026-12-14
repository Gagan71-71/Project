"""Tests for scripts/ci/tailscale_oidc_preflight.py (no network)."""
from __future__ import annotations

import base64
import importlib.util
import json
import sys
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[1] / "scripts" / "ci" / "tailscale_oidc_preflight.py"
_spec = importlib.util.spec_from_file_location("tailscale_oidc_preflight", _PATH)
pf = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = pf
_spec.loader.exec_module(pf)

CID = "kExampleClientID123"
AUD = "api.tailscale.com/" + CID
SUB = "repo:Gagan71-71/Project:ref:refs/heads/main"
NOW = 1_800_000_000


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'RS256'})}.{enc(claims)}.c2ln"


def _claims(**over):
    c = {"iss": pf.GITHUB_ISSUER, "sub": SUB, "aud": AUD, "iat": NOW - 5, "exp": NOW + 300,
         "ref": "refs/heads/x", "event_name": "push"}
    c.update(over)
    return c


def _env(**over):
    e = {"TS_OIDC_CLIENT_ID": CID, "TS_OIDC_AUDIENCE": AUD, "TS_EXPECTED_SUBJECT": SUB}
    e.update(over)
    return e


def _status(checks):
    return {c.id: c.status for c in checks}


def test_all_pass(capsys):
    checks, ctx = pf.run(_env(), fetch=lambda a: _jwt(_claims()), now=NOW)
    assert all(c.status == "PASS" for c in checks), checks
    assert ctx["event_name"] == "push"


def test_fetch_uses_secret_audience():
    seen = []
    pf.run(_env(TS_OIDC_AUDIENCE=f"  {AUD}\n"), fetch=lambda a: seen.append(a) or _jwt(_claims()), now=NOW)
    assert seen == [AUD]


@pytest.mark.parametrize("aud_secret, reason", [
    (CID, "equals the client ID"),
    ("https://example.com", "does not start"),
    ("api.tailscale.com/kOtherClient", "different client ID"),
])
def test_audience_secret_mismatch_detected_without_leaking(aud_secret, reason):
    checks = pf.check_secret_shape(CID, aud_secret)
    bad = next(c for c in checks if c.id == "audience_matches_client_id")
    assert bad.status == "FAIL" and reason in bad.detail
    assert CID not in bad.detail and aud_secret not in bad.detail


def test_missing_secrets_stop_before_token_request():
    called = []
    checks, _ = pf.run(_env(TS_OIDC_CLIENT_ID=""), fetch=lambda a: called.append(a), now=NOW)
    assert _status(checks)["client_id_present"] == "FAIL" and not called


def test_query_in_client_id_rejected():
    assert _status(pf.check_secret_shape(CID + "?x=1", AUD + "?x=1"))["client_id_has_no_query"] == "FAIL"


@pytest.mark.parametrize("sub, hint", [
    ("repo:Gagan71-71/Project:ref:refs/heads/develop", ""),
    ("repo:Gagan71-71/Project:environment:prod", "environment"),
    ("repo:Gagan71-71/Project:pull_request", "pull_request"),
    ("repo_owner_id:1:repo:Gagan71-71/Project", "customised"),
    ("repo:gagan71-71/project:ref:refs/heads/main", ""),
])
def test_subject_mismatch_reported_with_cause(sub, hint):
    checks = pf.check_claims(_claims(sub=sub), expected_issuer=pf.GITHUB_ISSUER,
                             expected_subject=SUB, audience=AUD, now=NOW)
    c = next(c for c in checks if c.id == "subject_matches_trust_credential")
    assert c.status == "FAIL" and sub in c.detail and hint in c.detail


def test_subject_wildcard_semantics():
    assert pf.subject_matches("repo:o/r:ref:refs/heads/*", "repo:o/r:ref:refs/heads/a/b")
    assert not pf.subject_matches("repo:o/r:ref:refs/heads/a?", "repo:o/r:ref:refs/heads/ab")
    assert pf.subject_matches("repo:o/r:ref:refs/heads/a?", "repo:o/r:ref:refs/heads/a?")


@pytest.mark.parametrize("subject", ["*", "repo:*", "repo:Gagan71-71/Project:*"])
def test_broad_expected_subject_refused(subject):
    checks, _ = pf.run(_env(TS_EXPECTED_SUBJECT=subject), fetch=lambda a: _jwt(_claims()), now=NOW)
    assert _status(checks).get("expected_subject_not_broad") == "FAIL"


def test_issuer_audience_and_expiry_failures():
    checks = pf.check_claims(_claims(iss="https://evil", aud=["x"], exp=NOW + 10),
                             expected_issuer=pf.GITHUB_ISSUER, expected_subject=SUB, audience=AUD, now=NOW)
    s = _status(checks)
    assert s["issuer_matches"] == s["token_audience_matches_secret"] == s["token_time_valid"] == "FAIL"
    assert AUD not in json.dumps([c.detail for c in checks])


def test_token_request_error_reported():
    def boom(a):
        raise RuntimeError("ACTIONS_ID_TOKEN_REQUEST_URL/TOKEN not set")
    checks, _ = pf.run(_env(), fetch=boom, now=NOW)
    assert _status(checks)["github_id_token_issued"] == "FAIL"


def test_malformed_token():
    checks, _ = pf.run(_env(), fetch=lambda a: "not-a-jwt", now=NOW)
    assert _status(checks)["id_token_decodes"] == "FAIL"


def test_main_never_writes_token_or_secrets(tmp_path, monkeypatch, capsys):
    token = _jwt(_claims())
    for k, v in _env().items():
        monkeypatch.setenv(k, v)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    out = tmp_path / "pre.json"
    assert pf.main(["x", str(out)], fetch=lambda a: token, now=NOW) == 0
    printed = capsys.readouterr().out
    assert f"::add-mask::{token}" in printed  # masked before anything else could echo it
    printed = printed.replace(f"::add-mask::{token}", "")
    for blob in (printed, out.read_text(), summary.read_text()):
        assert token not in blob and CID not in blob and AUD not in blob


def test_main_fails_closed_on_subject_mismatch(monkeypatch, capsys):
    for k, v in _env().items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    bad = _jwt(_claims(sub="repo:Gagan71-71/Project:ref:refs/heads/develop"))
    assert pf.main(["x"], fetch=lambda a: bad, now=NOW) == 1
    assert "subject_matches_trust_credential" in capsys.readouterr().out


IMMUTABLE_SUB = "repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/main"


def test_immutable_subject_vs_name_based_credential_explained():
    # Run 48994209920: GitHub issued the immutable-ID sub, credential held the name-based one.
    checks = pf.check_claims(_claims(sub=IMMUTABLE_SUB), expected_issuer=pf.GITHUB_ISSUER,
                             expected_subject=SUB, audience=AUD, now=NOW)
    c = next(c for c in checks if c.id == "subject_matches_trust_credential")
    assert c.status == "FAIL" and "immutable-ID subject format" in c.detail and IMMUTABLE_SUB in c.detail


def test_immutable_subject_exact_match_passes():
    checks = pf.check_claims(_claims(sub=IMMUTABLE_SUB), expected_issuer=pf.GITHUB_ISSUER,
                             expected_subject=IMMUTABLE_SUB, audience=AUD, now=NOW)
    assert all(c.status == "PASS" for c in checks)


@pytest.mark.parametrize("sub", [
    "repo:Gagan71-71@999/Project@1475972552:ref:refs/heads/main",
    "repo:Gagan71-71@353003840/Project@1:ref:refs/heads/main",
    "repo:Gagan71-71@353003840/Project@1475972552:ref:refs/heads/develop",
])
def test_immutable_subject_wrong_ids_or_branch_rejected(sub):
    checks = pf.check_claims(_claims(sub=sub), expected_issuer=pf.GITHUB_ISSUER,
                             expected_subject=IMMUTABLE_SUB, audience=AUD, now=NOW)
    assert next(c for c in checks if c.id == "subject_matches_trust_credential").status == "FAIL"


def test_every_tailscale_oidc_workflow_is_pinned_to_main():
    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    action_ref = "tailscale/github-action@064b10558093f38325e838ddea35486bdc6b1d5c"
    workflows = [p for p in root.glob("*.yml") if action_ref in p.read_text()]
    assert workflows, "expected at least one Tailscale OIDC workflow"
    for path in workflows:
        text = path.read_text()
        assert IMMUTABLE_SUB in text, path.name
        assert 'TRUSTED_GITHUB_REF: refs/heads/main' in text, path.name
        assert 'if [[ "$GITHUB_REF" != "$TRUSTED_GITHUB_REF" ]]' in text, path.name
        assert "TS_OIDC_CLIENT_ID:" in text, path.name
        assert "TS_OIDC_AUDIENCE:" in text, path.name
        assert "TS_EXPECTED_SUBJECT:" in text, path.name
        assert "tags: tag:ci" in text, path.name
    for name in ("tailscale-infrastructure-smoke.yml", "large-corpus-retrieval-ablation.yml"):
        text = (root / name).read_text()
        assert f"TAILSCALE_TRUST_SUBJECT: {IMMUTABLE_SUB}\n" in text, name
        assert "IDENTITY_GATE: enforce" in text or "TAILNET_IDENTITY_GATE: enforce" in text


def test_other_branch_of_same_repo_gets_explicit_trusted_ref_diagnosis():
    # Runs 49004246771 / 49037832626: a stacked branch re-pointed the expected
    # subject at itself, so the pre-flight passed while Tailscale returned 403.
    other = IMMUTABLE_SUB.replace("refs/heads/main",
                                  "refs/heads/fix/some-feature-branch")
    checks = pf.check_claims(_claims(sub=other), expected_issuer=pf.GITHUB_ISSUER,
                             expected_subject=IMMUTABLE_SUB, audience=AUD, now=NOW)
    c = next(c for c in checks if c.id == "subject_matches_trust_credential")
    assert c.status == "FAIL"
    assert "not the ref bound in the Tailscale trust credential" in c.detail
    assert "do NOT edit TAILSCALE_TRUST_SUBJECT" in c.detail
