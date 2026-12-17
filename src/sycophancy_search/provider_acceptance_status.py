"""Provider acceptance status taxonomy, remediation advice and Mac-fallback decisions.

Every provider result in a live acceptance run gets exactly one of :data:`STATUSES`.
Nothing is collapsed into a generic FAIL, and nothing that was not called is ever
reported as passing. Each status carries:

* ``failure_kind`` - ``none`` (PASS), ``engineering`` (our code or configuration; fails
  the engineering QA gate), ``owner`` (needs a key, an approval or a decision from the
  owner), ``external`` (the provider is down or limiting us), ``policy`` (not called by
  design) or ``not_run``;
* ``retryable`` - whether retrying later, unchanged, can succeed;
* ``owner_action_required`` and a plain remediation line;
* ``mac_fallback`` - whether the Mac's Squid (a different network path) can genuinely
  help: ``may_help`` (a cloud network-path problem), ``diagnostic_only`` (a provider
  error that a second network path can tell apart from a cloud-only block) or
  ``not_appropriate`` (quota, rate limits, credentials, approvals, policy and our own
  defects: another IP address must never be used to get around a provider's limits).

The mapping from transport error classes (``providers._REQUEST_EVENTS[*]["error_class"]``)
to these statuses lives here so the acceptance harness, the fallback advisor and the
tests share one definition.
"""
from __future__ import annotations

from typing import Any, Iterable, Mapping

PASS = "PASS"
TEMPORARILY_UNAVAILABLE = "TEMPORARILY_UNAVAILABLE"
RATE_LIMITED = "RATE_LIMITED"
QUOTA_EXHAUSTED = "QUOTA_EXHAUSTED"
CREDENTIAL_REQUIRED = "CREDENTIAL_REQUIRED"
AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
ACCESS_APPROVAL_REQUIRED = "ACCESS_APPROVAL_REQUIRED"
EGRESS_BLOCKED = "EGRESS_BLOCKED"
DNS_FAILURE = "DNS_FAILURE"
TLS_FAILURE = "TLS_FAILURE"
ADAPTER_ERROR = "ADAPTER_ERROR"
POLICY_BLOCKED = "POLICY_BLOCKED"
NOT_TESTED = "NOT_TESTED"

STATUSES = (PASS, TEMPORARILY_UNAVAILABLE, RATE_LIMITED, QUOTA_EXHAUSTED, CREDENTIAL_REQUIRED,
            AUTHENTICATION_FAILED, ACCESS_APPROVAL_REQUIRED, EGRESS_BLOCKED, DNS_FAILURE, TLS_FAILURE,
            ADAPTER_ERROR, POLICY_BLOCKED, NOT_TESTED)

# status -> (failure_kind, retryable, owner_action_required, mac_fallback, remediation, next_test)
_PROFILE: dict[str, tuple[str, bool, bool, str, str, str]] = {
    PASS: ("none", False, False, "not_appropriate", "None.", "Next scheduled acceptance run."),
    TEMPORARILY_UNAVAILABLE: (
        "external", True, False, "diagnostic_only",
        "Provider-side outage or server error: bounded retries were used; wait and retest. Do not change "
        "application code for an outage.",
        "Re-run this provider in the next scheduled or manual acceptance run."),
    RATE_LIMITED: (
        "external", True, False, "not_appropriate",
        "The provider asked us to slow down. Requests are paced and Retry-After is honoured; a free API key "
        "(where the provider offers one) raises the limit.",
        "Re-run later; add the provider's key if one is available."),
    QUOTA_EXHAUSTED: (
        "owner", False, True, "not_appropriate",
        "The quota for this period is used up. Wait for the reset or raise the quota with the provider. "
        "Another network path must not be used to get around it.",
        "Re-run after the provider's quota resets."),
    CREDENTIAL_REQUIRED: (
        "owner", False, True, "not_appropriate",
        "Add the named key as a GitHub Actions repository secret (names only are reported here).",
        "Run the manual acceptance workflow once the secret is added."),
    AUTHENTICATION_FAILED: (
        "owner", False, True, "not_appropriate",
        "The provider rejected the configured key: check that the secret holds a current, valid key for this "
        "provider (the value is never printed).",
        "Re-run after replacing the secret."),
    ACCESS_APPROVAL_REQUIRED: (
        "owner", False, True, "not_appropriate",
        "The provider grants access only after approval (or has paused the service). Apply through the "
        "provider's official process; the source stays blocked until then.",
        "Run the manual acceptance workflow once access is granted."),
    EGRESS_BLOCKED: (
        "engineering", False, False, "not_appropriate",
        "Our egress proxy refused or could not be reached for a host the manifest allows: fix the proxy "
        "configuration or the manifest. The application never falls back to direct networking.",
        "Re-run after the egress configuration is corrected."),
    DNS_FAILURE: (
        "external", True, False, "may_help",
        "The provider host failed public DNS validation from this network. If it persists only in the cloud, "
        "the Mac fallback can test an independent network path.",
        "Re-run; if it repeats, run the Mac fallback diagnostic."),
    TLS_FAILURE: (
        "external", True, False, "may_help",
        "The TLS handshake or certificate check with the provider failed. TLS verification is never disabled. "
        "If it persists only in the cloud, the Mac fallback can test an independent network path.",
        "Re-run; if it repeats, run the Mac fallback diagnostic."),
    ADAPTER_ERROR: (
        "engineering", False, False, "not_appropriate",
        "Our adapter or its parsing is wrong for what the provider returned (bad endpoint, parameters, "
        "headers, redirect or response shape, or records missing required fields). Fix the adapter.",
        "Re-run after the adapter fix, plus its unit tests."),
    POLICY_BLOCKED: (
        "policy", False, False, "not_appropriate",
        "Not called by design (web-only, subscription-restricted, excluded by project policy, or the provider "
        "refuses programmatic access).",
        "None unless the policy changes."),
    NOT_TESTED: ("not_run", False, False, "not_appropriate", "This source was not run in this mode.",
                 "Run the live acceptance workflow."),
}

ENGINEERING_FAILURES = frozenset(s for s, p in _PROFILE.items() if p[0] == "engineering")
OWNER_ACTION = frozenset(s for s, p in _PROFILE.items() if p[2])

# Transport error class -> acceptance status (see providers._request / classify_provider_failure).
_ERROR_CLASS: dict[str, str] = {
    "egress_not_configured": EGRESS_BLOCKED,
    "proxy_tunnel_refused": EGRESS_BLOCKED,
    "proxy_unreachable": EGRESS_BLOCKED,
    "origin_not_allowed": ADAPTER_ERROR,
    "credential_refused": ADAPTER_ERROR,
    "dns_validation_failed": DNS_FAILURE,
    "tls_error": TLS_FAILURE,
    "missing_credential": CREDENTIAL_REQUIRED,
    "invalid_credential": AUTHENTICATION_FAILED,
    "http_429": RATE_LIMITED,
    "quota_exhausted": QUOTA_EXHAUSTED,
    "http_5xx": TEMPORARILY_UNAVAILABLE,
    "connection_error": TEMPORARILY_UNAVAILABLE,
    "proxy_upstream_failed": TEMPORARILY_UNAVAILABLE,
    "timeout": TEMPORARILY_UNAVAILABLE,
    "provider_paused": TEMPORARILY_UNAVAILABLE,
    "provider_busy": TEMPORARILY_UNAVAILABLE,
    "malformed_response": ADAPTER_ERROR,
    "provider_error_entry": ADAPTER_ERROR,
    "redirect_blocked": ADAPTER_ERROR,
    "http_4xx": ADAPTER_ERROR,
    "unexpected_error": ADAPTER_ERROR,
}

# Network-path failures: the request never got an HTTP answer from the provider.
NETWORK_PATH_CLASSES = frozenset({"connection_error", "proxy_upstream_failed", "timeout"})


def profile(status: str) -> dict[str, Any]:
    kind, retryable, owner, fallback, remediation, next_test = _PROFILE[status]
    return {"failure_kind": kind, "retryable": retryable, "owner_action_required": owner,
            "mac_fallback": fallback, "remediation": remediation, "next_test": next_test}


def _last_error_class(events: Iterable[Mapping[str, Any]]) -> str:
    failed = [e for e in events if e.get("error_class")]
    return str(failed[-1]["error_class"]) if failed else ""


def classify(error_class: str, *, http_status: int | None = None, credential_supported: bool = False,
             credential_set: bool = False, approval_required: bool = False) -> str:
    """Map one transport failure to an acceptance status.

    ``credential_supported``: the source takes a key (required or optional).
    ``approval_required``: the registry says access needs approval from the provider.
    """
    if error_class == "missing_credential":
        return ACCESS_APPROVAL_REQUIRED if approval_required else CREDENTIAL_REQUIRED
    if error_class in {"http_401", "http_403"}:
        if credential_set:
            return AUTHENTICATION_FAILED
        if approval_required:
            return ACCESS_APPROVAL_REQUIRED
        if credential_supported:
            return CREDENTIAL_REQUIRED
        # A free source that refuses anonymous programmatic access from this network:
        # the provider's own policy. Never worked around with another network path.
        return POLICY_BLOCKED
    if error_class == "invalid_credential" and not credential_set:
        return CREDENTIAL_REQUIRED
    return _ERROR_CLASS.get(error_class, ADAPTER_ERROR)


def classify_failure(exc: BaseException, events: Iterable[Mapping[str, Any]], *, credential_supported: bool,
                     credential_set: bool, approval_required: bool) -> tuple[str, str]:
    """(acceptance status, transport error class) for an adapter exception."""
    from . import providers as transport
    events = list(events)
    if type(exc).__name__ == "ProviderPaused":
        return TEMPORARILY_UNAVAILABLE, "provider_paused"
    if isinstance(exc, transport.MissingProviderCredential):
        error_class = "missing_credential"
    else:
        _, error_class = transport.classify_provider_failure(exc, events)
        if any(e.get("error") == "ProxyTunnelRefused" for e in events):
            error_class = "proxy_tunnel_refused"
    status_codes = [e.get("http_status") for e in events if isinstance(e.get("http_status"), int)]
    status = classify(error_class, http_status=status_codes[-1] if status_codes else None,
                      credential_supported=credential_supported, credential_set=credential_set,
                      approval_required=approval_required)
    return status, error_class


def mac_fallback_assessment(result: Mapping[str, Any]) -> dict[str, Any]:
    """Whether the Mac's Squid (another network path) can legitimately help with this result.

    Never for quota, rate limits, credentials, approvals, policy or our own defects.
    """
    status = str(result.get("status") or NOT_TESTED)
    base = profile(status)["mac_fallback"] if status in _PROFILE else "not_appropriate"
    error_class = str(result.get("transport_status") or "")
    reason = {
        "may_help": "The failure is in the network path (DNS or TLS) between the cloud runner and the provider.",
        "diagnostic_only": "The provider answered with a server error. A second network path can tell a "
                           "provider-wide outage from a block that affects only the cloud runner.",
        "not_appropriate": "A different network path cannot fix this and must not be used to get around it.",
    }[base]
    if status == TEMPORARILY_UNAVAILABLE and error_class in NETWORK_PATH_CLASSES:
        base = "may_help"
        reason = ("The provider never answered over the cloud runner's network path (connection failure, "
                  "timeout or the proxy could not reach it).")
    if status == TEMPORARILY_UNAVAILABLE and error_class == "provider_paused":
        base, reason = "not_appropriate", "The provider has paused the service for everyone."
    if status == TEMPORARILY_UNAVAILABLE and error_class == "provider_busy":
        base, reason = "not_appropriate", "The provider said it is busy for everyone (for example replication lag)."
    return {"recommendation": base, "reason": reason}
