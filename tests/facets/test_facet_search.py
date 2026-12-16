from sycophancy_search.facets.search import FACET_PROVIDERS, deduplicate, run_facet_search
from sycophancy_search.providers import MissingProviderCredential, ProviderRequestError
from sycophancy_search.secure_egress import SecureEgressError
from sycophancy_search.unified_research_item import FACETS, UnifiedResearchItem

import pytest


def item(title, facet="datasets", provider="P", **kw):
    native = {"title": title, "record_type": "dataset_search_result", "provider": provider}
    native.update(kw)
    return UnifiedResearchItem.from_native(native, facet=facet, provider=provider)


def raiser(exc):
    def run(q, n):
        raise exc
    return run


def test_registry_covers_every_facet():
    assert set(FACET_PROVIDERS) == set(FACETS)


def test_each_failure_mode_is_reported_distinctly_and_never_as_zero_results():
    registry = {"datasets": {
        "ok": lambda q, n: [item("Glucose dataset", doi="10.1000/a")],
        "empty": lambda q, n: [],
        "nokey": raiser(MissingProviderCredential("PATENTSVIEW_API_KEY is not configured")),
        "noproxy": raiser(SecureEgressError("blocked until SYCO_PUBLIC_EGRESS_PROXY is configured")),
        "limited": raiser(ProviderRequestError("Provider request failed (HTTPError HTTP 429); details redacted.")),
        "refused": raiser(ProviderRequestError("Provider request failed (HTTPError HTTP 403); details redacted.")),
        "broken": raiser(RuntimeError("boom")),
    }}
    out = run_facet_search("glucose", ["datasets"], registry=registry)
    status = {d["provider"]: d["status"] for d in out["provider_diagnostics"]}
    assert status == {"ok": "success", "empty": "zero_results", "nokey": "blocked_missing_credential",
                      "noproxy": "blocked_egress_not_configured", "limited": "rate_limited",
                      "refused": "blocked_provider_refused", "broken": "error"}
    assert out["facet_status"]["datasets"] == "partially_available"
    assert [r["item"].title for r in out["results"]] == ["Glucose dataset"]


def test_facet_with_no_working_provider_is_unavailable():
    registry = {"patents_ip": {"pv": raiser(MissingProviderCredential("PATENTSVIEW_API_KEY is not configured"))}}
    out = run_facet_search("sensor", registry=registry)
    assert out["facet_status"] == {"patents_ip": "unavailable"}
    assert out["results"] == []


def test_restricted_records_are_kept_out_of_main_results():
    registry = {"datasets": {"p": lambda q, n: [
        item("Open glucose data", doi="10.1000/open", access_status="lawful_open_full_text"),
        item("Restricted glucose data", doi="10.1000/closed", access_status="institution_or_login_restricted"),
    ]}}
    out = run_facet_search("glucose", registry=registry)
    assert [r["item"].title for r in out["results"]] == ["Open glucose data"]
    assert [r["item"].title for r in out["restricted_results"]] == ["Restricted glucose data"]


def test_dedup_only_on_exact_identifier_not_title():
    a = item("Same title", provider="A", doi="10.1000/X")
    b = item("Different title", provider="B", doi="https://doi.org/10.1000/x")
    c = item("Same title", provider="C")
    kept, merges = deduplicate([a, b, c])
    assert [k.provider for k in kept] == ["A", "C"]
    assert merges[0]["duplicate_provider"] == "B"


def test_unknown_facet_and_empty_query_rejected():
    with pytest.raises(ValueError):
        run_facet_search("x", ["vibes"])
    with pytest.raises(ValueError):
        run_facet_search("   ")


def test_ranking_explains_and_is_deterministic():
    registry = {"datasets": {"p": lambda q, n: [item("Unrelated thing", doi="10.1000/b"),
                                                 item("Glucose glucose sensor data", doi="10.1000/a")]}}
    first = run_facet_search("glucose sensor", registry=registry)
    second = run_facet_search("glucose sensor", registry=registry)
    assert [r["item"].record_id for r in first["results"]] == [r["item"].record_id for r in second["results"]]
    assert first["results"][0]["item"].title.startswith("Glucose")
    assert first["results"][0]["why_retrieved"].startswith("Matched 2 of 2")
    assert "relevance" in first["results"][0] and "credibility" in first["results"][0]


def test_invalid_doi_is_not_used_as_identity():
    kept, merges = deduplicate([item("A", doi="10.1/x", provider="A"), item("B", doi="10.1/x", provider="B")])
    assert len(kept) == 2 and merges == []


def test_squid_refusing_the_tunnel_is_reported_as_host_not_allowed():
    from sycophancy_search import providers as transport

    def refused(q, n):
        transport._REQUEST_EVENTS.append({"host": "api.datacite.org", "error": "ProxyTunnelRefused"})
        raise ProviderRequestError("Provider request failed (ProxyError); details redacted.")

    def broken(q, n):
        transport._REQUEST_EVENTS.append({"host": "zenodo.org", "error": "ConnectionError"})
        raise ProviderRequestError("Provider request failed (ConnectionError); details redacted.")

    out = run_facet_search("glucose", ["datasets"], registry={"datasets": {"refused": refused, "broken": broken}})
    status = {d["provider"]: d["status"] for d in out["provider_diagnostics"]}
    assert status == {"refused": "blocked_egress_host_not_allowed", "broken": "error"}
