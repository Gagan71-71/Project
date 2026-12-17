"""RS-01: the versioned provider contract matrix matches the adapters, and every adapter has an entry."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from sycophancy_search import provider_contracts, providers

from provider_fakes import ScriptedResponse as R

FIXTURES = Path(__file__).resolve().parents[2] / "benchmark/fixtures/provider_scenarios"
SLUG = {"OpenAlex": "openalex", "Crossref": "crossref", "Semantic Scholar": "semantic_scholar", "arXiv": "arxiv",
        "Europe PMC": "europe_pmc", "PubMed": "pubmed"}
CONTRACTS = provider_contracts.contracts_by_name()


def _responses(name):
    document = json.loads((FIXTURES / f"{SLUG[name]}.json").read_text(encoding="utf-8"))
    return [R(r["body"], headers=r.get("headers")) for r in document["scenarios"]["P01"]["responses"]
            if r["status"] == 200]


def test_matrix_and_code_agree():
    assert provider_contracts.check_contracts() == []


def test_every_adapter_has_an_entry_and_every_entry_an_adapter():
    assert set(CONTRACTS) == set(providers.PROVIDERS)


def test_matrix_is_versioned_and_structurally_valid():
    document = provider_contracts.load_contracts()
    assert document["schema"] == "scholarly-provider-contracts"
    assert provider_contracts.contract_version() == "1.0.0"
    assert provider_contracts.validate_document(document) == []


def test_check_reports_a_missing_and_an_extra_entry(monkeypatch):
    document = provider_contracts.load_contracts()
    document["providers"] = [p for p in document["providers"] if p["name"] != "PubMed"]
    document["providers"].append(dict(CONTRACTS["arXiv"], name="Imaginary Index", adapter="search_imaginary"))
    problems = provider_contracts.check_contracts(document)
    assert "PubMed: adapter in providers.PROVIDERS has no contract entry" in problems
    assert "Imaginary Index: contract entry has no adapter in providers.PROVIDERS" in problems


def test_check_reports_drift_in_host_and_timeout_fields():
    document = provider_contracts.load_contracts()
    document["providers"][0]["host"] = "api.example.org"
    del document["providers"][1]["terms"]
    problems = provider_contracts.check_contracts(document)
    assert any("host differs" in p for p in problems) and any("missing terms" in p for p in problems)


def test_contract_file_ships_with_the_package():
    import tomllib
    text = (Path(__file__).resolve().parents[2] / "pyproject.toml").read_text(encoding="utf-8")
    package_data = tomllib.loads(text)["tool"]["setuptools"]["package-data"]["sycophancy_search"]
    assert "provider_contracts.v1.json" in package_data


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_adapter_requests_match_the_contract(transport, monkeypatch, name):
    for env in ("OPENALEX_API_KEY", "OPENALEX_MAILTO", "CROSSREF_MAILTO", "NCBI_API_KEY", "NCBI_EMAIL"):
        monkeypatch.delenv(env, raising=False)
    contract = CONTRACTS[name]
    transport.script += _responses(name)
    rows = providers.PROVIDERS[name]("contract probe", 20)
    assert rows
    paths = [e["path"] for e in contract["endpoints"]]
    assert len(transport.calls) == len(paths)
    query_fields = set(contract["query_fields"])
    for call, path in zip(transport.calls, paths):
        parts = urlsplit(call["url"])
        assert parts.scheme == "https" and parts.hostname == contract["host"] and parts.path == path
        expected_timeout = (contract.get("timeout_s_by_endpoint") or {}).get(path, contract["timeout_s"])
        assert call["timeout"] == expected_timeout
        sent = set(parse_qs(urlsplit(call["url"]).query))
        assert sent <= query_fields, f"{name} sent parameters missing from the contract: {sent - query_fields}"
    first_page = set(parse_qs(urlsplit(transport.calls[0]["url"]).query))
    documented_first_page = {k for k, v in contract["query_fields"].items() if "page 2 onward" not in v
                             and "only when paginating" not in v and "efetch" not in v}
    assert documented_first_page <= first_page | {"id"}


@pytest.mark.parametrize("name", sorted(CONTRACTS))
def test_response_container_is_the_one_the_adapter_reads(name):
    contract = CONTRACTS[name]
    body = _responses(name)[0]
    if contract["response"]["format"] == "atom_xml":
        assert "<feed" in body.text and "<entry>" in body.text
        return
    node = body.json()
    for key in contract["response"]["container"]:
        assert key in node, f"{name}: fixture lacks {key}"
        node = node[key]
    assert isinstance(node, list)


@pytest.mark.parametrize("name", [n for n in sorted(CONTRACTS) if CONTRACTS[n]["auth"]["credential_env"]])
def test_credentials_are_sent_where_the_contract_says(transport, monkeypatch, name):
    contract = CONTRACTS[name]
    env = contract["auth"]["credential_env"][0]
    monkeypatch.setenv(env, "contract-check-credential-0123")
    transport.script += _responses(name)
    providers.PROVIDERS[name]("contract probe", 20)
    kind, _, field = contract["auth"]["credential_location"].partition(":")
    call = transport.calls[0]
    if kind == "query":
        assert parse_qs(urlsplit(call["url"]).query)[field] == ["contract-check-credential-0123"]
    else:
        assert call["headers"][field] == "contract-check-credential-0123"
    assert transport.calls and all(urlsplit(c["url"]).hostname == contract["host"] for c in transport.calls)


def test_documented_failure_statuses_match_the_status_vocabulary():
    document = provider_contracts.load_contracts()
    assert set(document["failure_statuses"]) == set(providers.STATUS_GROUPS) - set(providers.SUCCESS_STATUSES)
