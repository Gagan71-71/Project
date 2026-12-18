"""The research source registry, the Squid egress manifest, the inventory doc and the
transport allowlist must agree. These tests are offline."""
from pathlib import Path
import json

import pytest

from sycophancy_search import providers, source_registry as sr
from sycophancy_search.facets.search import FACET_PROVIDERS

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "config" / "egress" / "research_providers_domains.txt"
INVENTORY = ROOT / "docs" / "RESEARCH_SOURCE_INVENTORY.md"

DIRECTIVE_SOURCES = {
    # A. scholarly
    "openalex", "crossref", "semantic_scholar", "arxiv", "europe_pmc", "pubmed", "core", "wikidata", "wikipedia",
    # B. patent / IP
    "uspto_odp", "lens", "patentsview", "epo_ops", "wipo_global_brand_db", "opencorporates", "google_patents",
    "uspto_trademark_search", "euipo_designview", "freepatentsonline", "internet_archive",
    # C. primary
    "courtlistener", "muckrock", "documentcloud", "govinfo", "chronicling_america", "cia_foia_reading_room",
    "fbi_vault", "national_security_archive", "sec_edgar", "black_vault",
    # restricted
    "google_scholar", "jstor", "scopus", "web_of_science", "consensus", "elicit",
}
RESTRICTED_HOST_FRAGMENTS = ("scholar.google", "jstor.org", "scopus.com", "elsevier.com", "webofscience",
                             "clarivate.com", "consensus.app", "elicit.com", "patents.google.com")


def test_registry_covers_every_source_in_the_directive():
    assert DIRECTIVE_SOURCES <= {s["id"] for s in sr.sources()}


def test_openalex_is_the_baseline_and_first_article_provider():
    assert sr.load_registry()["baseline_provider"] == "openalex"
    assert list(FACET_PROVIDERS["articles"])[0] == sr.source("openalex")["adapter"]["provider"]


@pytest.mark.parametrize("sid", ["google_scholar", "jstor", "scopus", "web_of_science", "consensus", "elicit"])
def test_restricted_sources_are_recorded_never_used(sid):
    row = sr.source(sid)
    assert row["live_acceptance_status"] == "POLICY_BLOCKED"
    assert row["egress_hosts"] == [] and row["adapter"] is None
    assert row["access_class"] == "restricted_unavailable"


def test_web_only_sources_are_policy_blocked_and_have_no_egress():
    for row in sr.sources():
        if row["access_class"] == "web_only_manual":
            assert row["live_acceptance_status"] == "POLICY_BLOCKED"
            assert not row["egress_hosts"] and not row["adapter"]


def test_wikipedia_is_excluded_by_policy_and_wikidata_only_resolves_entities():
    wp = sr.source("wikipedia")
    assert wp["access_class"] == "excluded_by_policy" and wp["live_acceptance_status"] == "POLICY_BLOCKED"
    assert wp["egress_hosts"] == [] and wp["adapter"] is None
    assert "en.wikipedia.org" not in MANIFEST.read_text()
    assert "en.wikipedia.org" not in sr.egress_hosts()
    assert "entity resolution" in sr.source("wikidata")["notes"].lower()


def test_registry_statuses_are_the_acceptance_taxonomy():
    from sycophancy_search import provider_acceptance_status as pas
    assert tuple(sr.load_registry()["statuses"]) == pas.STATUSES == sr.STATUSES
    assert {row["live_acceptance_status"] for row in sr.sources()} <= set(pas.STATUSES)


def test_policy_excluded_source_with_hosts_is_rejected():
    reg = json.loads(json.dumps(sr.load_registry()))
    row = next(r for r in reg["sources"] if r["id"] == "wikipedia")
    row["egress_hosts"] = ["en.wikipedia.org"]
    with pytest.raises(sr.RegistryError):
        sr.validate_registry(reg)


def test_every_registered_adapter_exists_and_every_adapter_is_registered():
    registered = {(s["adapter"]["facet"], s["adapter"]["provider"]) for s in sr.sources() if s["adapter"]}
    wired = {(f, p) for f, names in FACET_PROVIDERS.items() for p in names}
    journals_and_others = {("journals", "Crossref Journals"), ("journals", "OpenAlex Sources")}
    assert registered <= wired
    assert wired - registered <= journals_and_others


def test_manifest_file_is_generated_from_the_registry():
    assert MANIFEST.read_text() == sr.render_manifest()


def test_inventory_doc_is_generated_from_the_registry():
    assert INVENTORY.read_text() == sr.render_inventory()


def test_manifest_matches_transport_allowlist_exactly_except_the_paused_provider():
    manifest = set(sr.parse_manifest(MANIFEST.read_text()))
    transport = providers.ALLOWED_PROVIDER_HOSTS | providers.FACET_PROVIDER_HOSTS | providers.EXTENDED_SOURCE_HOSTS
    assert manifest <= transport
    assert transport - manifest == {"search.patentsview.org"}  # PatentsView is paused by USPTO


def test_manifest_has_no_wildcards_and_no_restricted_hosts():
    text = MANIFEST.read_text()
    for host in sr.parse_manifest(text):
        assert "*" not in host and not host.startswith(".")
        assert not any(frag in host for frag in RESTRICTED_HOST_FRAGMENTS)


@pytest.mark.parametrize("bad", ["*.example.org\n", ".example.org\n", "a.example.org\na.example.org\n",
                                 "https://a.example.org\n", "a.example.org extra\n"])
def test_manifest_parser_rejects_wildcards_duplicates_and_urls(bad):
    with pytest.raises(sr.RegistryError):
        sr.parse_manifest(bad)


def test_credential_names_match_the_transport_profiles():
    profile_envs = set()
    for p in providers._CREDENTIAL_PROFILES.values():
        profile_envs.add(p["env"])
        if p.get("secret_env"):
            profile_envs.add(p["secret_env"])
    registry_required = {n for s in sr.sources() for n in s["credential_env"]}
    assert registry_required <= profile_envs | {"PATENTSVIEW_API_KEY"}
    # Every transport profile is described in the registry.
    registry_all = registry_required | {n for s in sr.sources() for n in s["optional_credential_env"]}
    assert profile_envs <= registry_all


def test_registry_holds_names_only():
    text = json.dumps(sr.load_registry())
    assert "Bearer " not in text and "api_key=" not in text.replace("api_key query parameter", "")


def test_validation_rejects_a_restricted_source_with_egress():
    reg = json.loads(json.dumps(sr.load_registry()))
    row = next(s for s in reg["sources"] if s["id"] == "jstor")
    row["egress_hosts"] = ["www.jstor.org"]
    with pytest.raises(sr.RegistryError):
        sr.validate_registry(reg)
