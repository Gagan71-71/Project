#!/usr/bin/env python3
"""Pre-flight check of the GitHub OIDC -> Tailscale trust-credential contract.

Runs before ``tailscale/github-action`` so a failed token exchange can be
attributed to a specific, checkable cause instead of Tailscale's deliberately
opaque ``403 Unauthorized``.

It requests a GitHub Actions ID token with the *same* audience the Tailscale
action requests (``core.getIDToken(audience)``), decodes the claims locally
(no signature verification: this is a diagnostic, not an authorization
decision) and checks them against the trust-credential configuration the
repository expects. It does NOT contact Tailscale and grants nothing.

Never printed: the ID token, the client ID, the audience, or any secret.
Printed: issuer, subject, ref, event and environment claims, which are public
facts about this public repository's run and are exactly what the trust
credential's Subject must match.

Usage:  tailscale_oidc_preflight.py [out.json]
Env:    TS_OIDC_CLIENT_ID, TS_OIDC_AUDIENCE       (secrets, required)
        TS_EXPECTED_SUBJECT                      (trust credential Subject, required)
        TS_EXPECTED_ISSUER                       (default GitHub issuer)
        ACTIONS_ID_TOKEN_REQUEST_URL/_TOKEN      (set by GitHub with id-token: write)
Exit:   0 all checks pass, 1 any check fails.
"""
from __future__ import annotations

import base64
import binascii
import fnmatch
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass

GITHUB_ISSUER = "https://token.actions.githubusercontent.com"
# GitHub's immutable subject format (default for repositories created after
# mid-2026): repo:OWNER@OWNER_ID/REPO@REPO_ID:...
_IMMUTABLE_REPO = re.compile(r"^repo:([^@/:]+)@\d+/([^@/:]+)@\d+:")
# Tailscale generates the audience of a federated identity as
# "api.tailscale.com/<client ID>" (all issuers except Azure).
TAILSCALE_AUDIENCE_PREFIX = "api.tailscale.com/"
MIN_REMAINING_LIFETIME_S = 60
CLOCK_SKEW_S = 120


@dataclass
class Check:
    id: str
    status: str  # PASS | FAIL
    detail: str


def _ok(cond: bool) -> str:
    return "PASS" if cond else "FAIL"


def check_secret_shape(client_id: str, audience: str) -> list[Check]:
    """Validate the two secrets without revealing them."""
    checks: list[Check] = []
    checks.append(Check("client_id_present", _ok(bool(client_id)),
                        "" if client_id else "TAILSCALE_OIDC_CLIENT_ID is empty or not available to this event"))
    checks.append(Check("audience_present", _ok(bool(audience)),
                        "" if audience else "TAILSCALE_OIDC_AUDIENCE is empty or not available to this event"))
    if not (client_id and audience):
        return checks

    # The action trims inputs; interior whitespace would survive and break matching.
    ws_cid = any(c.isspace() for c in client_id.strip())
    ws_aud = any(c.isspace() for c in audience.strip())
    checks.append(Check("secrets_have_no_interior_whitespace", _ok(not (ws_cid or ws_aud)),
                        "whitespace inside: " + ",".join(n for n, b in (("client_id", ws_cid), ("audience", ws_aud)) if b)
                        if (ws_cid or ws_aud) else ""))
    # The action appends "?preauthorized=true&ephemeral=true"; a '?' already in
    # the secret corrupts the client ID that tailscale sends.
    checks.append(Check("client_id_has_no_query", _ok("?" not in client_id),
                        "client ID secret contains '?'" if "?" in client_id else ""))

    cid, aud = client_id.strip(), audience.strip()
    if aud == cid:
        detail = "audience secret equals the client ID; it must be the credential's Audience (api.tailscale.com/<client ID>)"
        status = "FAIL"
    elif not aud.startswith(TAILSCALE_AUDIENCE_PREFIX):
        detail = "audience secret does not start with api.tailscale.com/ (wrong value pasted, or secrets swapped)"
        status = "FAIL"
    elif aud[len(TAILSCALE_AUDIENCE_PREFIX):] != cid:
        detail = ("audience secret belongs to a different client ID than TAILSCALE_OIDC_CLIENT_ID "
                  "(credential regenerated/replaced and only one secret updated)")
        status = "FAIL"
    else:
        detail, status = "audience == api.tailscale.com/<client ID>", "PASS"
    checks.append(Check("audience_matches_client_id", status, detail))
    return checks


def decode_claims(token: str) -> dict:
    """Decode a JWT payload without verifying it. Raises ValueError."""
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("ID token is not a three-part JWT")
    payload = parts[1] + "=" * (-len(parts[1]) % 4)
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload))
    except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"ID token payload is not base64url JSON: {type(exc).__name__}") from None
    if not isinstance(claims, dict):
        raise ValueError("ID token payload is not a JSON object")
    return claims


def subject_matches(pattern: str, sub: str) -> bool:
    """Tailscale semantics: '*' matches any characters; everything else exact.

    fnmatchcase also treats '?' and '[...]' specially, so escape those first.
    """
    escaped = "".join("[" + c + "]" if c in "?[]" else c for c in pattern)
    return fnmatch.fnmatchcase(sub, escaped)


def check_claims(claims: dict, *, expected_issuer: str, expected_subject: str,
                 audience: str, now: float) -> list[Check]:
    checks: list[Check] = []
    iss = claims.get("iss", "")
    checks.append(Check("issuer_matches", _ok(iss == expected_issuer),
                        f"iss={iss or '<missing>'}"))

    sub = claims.get("sub", "")
    ok = bool(sub) and subject_matches(expected_subject, sub)
    detail = f"sub={sub or '<missing>'}"
    if not ok:
        detail += f" expected={expected_subject}"
        sub_named = _IMMUTABLE_REPO.sub(r"repo:\1/\2:", sub)
        exp_named = _IMMUTABLE_REPO.sub(r"repo:\1/\2:", expected_subject)
        if sub_named != sub and exp_named == expected_subject and subject_matches(expected_subject, sub_named):
            detail += (" (GitHub issues the immutable-ID subject format for this repository; "
                       "set the trust credential Subject to the sub shown, exactly)")
        elif sub_named == sub and exp_named != expected_subject and subject_matches(exp_named, sub):
            detail += " (token uses the name-only subject format; expected the immutable-ID format)"
        elif (":ref:" in sub and ":ref:" in expected_subject
              and sub.split(":ref:", 1)[0] == expected_subject.split(":ref:", 1)[0]):
            detail += (" (this run's ref is not the ref bound in the Tailscale trust credential;"
                       " do NOT edit TAILSCALE_TRUST_SUBJECT to this branch: that only makes this"
                       " check agree with itself and Tailscale still answers 403. Run from the"
                       " trusted ref, or have the tailnet owner bind this ref)")
        elif ":environment:" in sub:
            detail += " (job uses a GitHub environment, which replaces ref in sub)"
        elif sub.endswith(":pull_request"):
            detail += " (pull_request events do not carry the branch ref in sub)"
        elif not sub.startswith("repo:"):
            detail += " (repository OIDC subject template is customised)"
    checks.append(Check("subject_matches_trust_credential", _ok(ok), detail))

    aud = claims.get("aud")
    auds = aud if isinstance(aud, list) else [aud]
    checks.append(Check("token_audience_matches_secret", _ok(audience.strip() in auds),
                        "value withheld"))

    exp, iat = claims.get("exp"), claims.get("iat")
    valid_time = (isinstance(exp, (int, float)) and exp - now >= MIN_REMAINING_LIFETIME_S
                  and isinstance(iat, (int, float)) and iat <= now + CLOCK_SKEW_S)
    remaining = int(exp - now) if isinstance(exp, (int, float)) else None
    checks.append(Check("token_time_valid", _ok(valid_time), f"seconds_until_exp={remaining}"))
    return checks


def fetch_github_id_token(audience: str) -> str:
    url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL", "")
    bearer = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
    if not url or not bearer:
        raise RuntimeError("ACTIONS_ID_TOKEN_REQUEST_URL/TOKEN not set: job lacks 'permissions: id-token: write'")
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}audience={urllib.parse.quote(audience, safe='')}",
                                 headers={"Authorization": f"bearer {bearer}"})
    with urllib.request.urlopen(req, timeout=20) as resp:  # noqa: S310 (GitHub-provided URL)
        value = json.load(resp).get("value", "")
    if not value:
        raise RuntimeError("GitHub returned an empty ID token")
    return value


def run(env: dict, fetch=fetch_github_id_token, now: float | None = None) -> tuple[list[Check], dict]:
    now = time.time() if now is None else now
    client_id = env.get("TS_OIDC_CLIENT_ID", "")
    audience = env.get("TS_OIDC_AUDIENCE", "")
    expected_subject = env.get("TS_EXPECTED_SUBJECT", "")
    expected_issuer = env.get("TS_EXPECTED_ISSUER") or GITHUB_ISSUER
    context: dict = {}

    checks = [Check("expected_subject_configured", _ok(bool(expected_subject)),
                    "" if expected_subject else "TS_EXPECTED_SUBJECT not set in the workflow")]
    if expected_subject in ("*", "repo:*") or (expected_subject.endswith(":*") and expected_subject.count(":") <= 2):
        checks.append(Check("expected_subject_not_broad", "FAIL",
                            "refusing a repository-wide or wildcard subject"))
    checks += check_secret_shape(client_id, audience)
    if any(c.status == "FAIL" for c in checks if c.id in ("client_id_present", "audience_present")):
        return checks, context

    try:
        token = fetch(audience.strip())
    except Exception as exc:  # report the class, never a body that might echo input
        checks.append(Check("github_id_token_issued", "FAIL", f"{type(exc).__name__}: {exc}"[:300]))
        return checks, context
    print(f"::add-mask::{token}")
    checks.append(Check("github_id_token_issued", "PASS", ""))

    try:
        claims = decode_claims(token)
    except ValueError as exc:
        checks.append(Check("id_token_decodes", "FAIL", str(exc)))
        return checks, context
    finally:
        del token
    context = {k: claims.get(k) for k in ("ref", "event_name", "environment", "job_workflow_ref",
                                          "repository", "repository_visibility", "run_attempt")}
    checks += check_claims(claims, expected_issuer=expected_issuer, expected_subject=expected_subject,
                           audience=audience, now=now)
    return checks, context


def main(argv: list[str], fetch=None, now: float | None = None) -> int:
    out = argv[1] if len(argv) > 1 else ""
    checks, context = run(dict(os.environ), fetch=fetch or fetch_github_id_token, now=now)
    failed = [c for c in checks if c.status == "FAIL"]
    for c in checks:
        print(f"{c.status:5} {c.id:36} {c.detail}")
    print("claims context: " + json.dumps(context, sort_keys=True))
    report = {"checks": [asdict(c) for c in checks], "claims_context": context,
              "token_printed": False, "secrets_printed": False}
    if out:
        os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Tailscale OIDC pre-flight\n\n| Status | Check | Detail |\n|---|---|---|\n")
            for c in checks:
                fh.write(f"| {c.status} | {c.id} | {c.detail} |\n")
            fh.write("\n")
    if failed:
        print(f"::error::Tailscale OIDC pre-flight failed: {', '.join(c.id for c in failed)}")
        return 1
    print("Tailscale OIDC pre-flight passed. If tailscale up still returns 403, the cause is on the "
          "Tailscale side: open the credential under Settings > Trust credentials > View for the stored error.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
