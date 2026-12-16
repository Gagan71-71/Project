"""Versioned, machine-readable contract matrix for the scholarly search providers (RS-01).

The matrix lives in ``provider_contracts.v1.json`` next to this module. For every
adapter in ``providers.PROVIDERS`` it records the endpoint(s), authentication,
rate limit, query fields, pagination, timeout, retry policy, terms / licence
metadata, licence/access evidence fields and the expected response schema.

``check_contracts()`` compares the matrix with the code (adapter names, hosts,
credential variables, retry settings, page size) and returns a list of problems;
the behavioural fields (timeouts, query parameters, credential placement,
response containers) are exercised against the real adapters in
``tests/providers/test_provider_contracts.py``.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

CONTRACT_FILE = Path(__file__).with_name("provider_contracts.v1.json")
CONTRACT_SCHEMA = "scholarly-provider-contracts"
REQUIRED_FIELDS = ("name", "adapter", "host", "endpoints", "auth", "rate_limit", "query_fields", "pagination",
                   "timeout_s", "retry_policy", "response", "terms", "licence_access_fields", "egress")
REQUIRED_AUTH = ("required", "credential_env", "contact_env", "credential_location", "contact_location")
REQUIRED_RESPONSE = ("format", "container", "item_identifiers", "empty_signal", "malformed_when")
REQUIRED_TERMS = ("metadata_licence", "terms_url", "attribution", "abstracts")
REQUIRED_PAGINATION = ("style", "page_size", "max_records")


@lru_cache(maxsize=1)
def _load_text() -> str:
    return CONTRACT_FILE.read_text(encoding="utf-8")


def load_contracts() -> dict[str, Any]:
    """The contract document (a fresh copy each call)."""
    return json.loads(_load_text())


def contracts_by_name() -> dict[str, dict[str, Any]]:
    return {entry["name"]: entry for entry in load_contracts()["providers"]}


def contract_version() -> str:
    return str(load_contracts().get("version", ""))


def validate_document(document: dict[str, Any]) -> list[str]:
    """Structural problems in a contract document (empty list when valid)."""
    problems: list[str] = []
    if document.get("schema") != CONTRACT_SCHEMA:
        problems.append("schema must be " + CONTRACT_SCHEMA)
    version = str(document.get("version") or "")
    if len(version.split(".")) != 3 or not all(part.isdigit() for part in version.split(".")):
        problems.append("version must be MAJOR.MINOR.PATCH")
    entries = document.get("providers")
    if not isinstance(entries, list) or not entries:
        return problems + ["providers must be a non-empty list"]
    names = [e.get("name") for e in entries if isinstance(e, dict)]
    if len(names) != len(set(names)):
        problems.append("provider names must be unique")
    for entry in entries:
        name = entry.get("name", "?") if isinstance(entry, dict) else "?"
        if not isinstance(entry, dict):
            problems.append("provider entry must be an object")
            continue
        for field in REQUIRED_FIELDS:
            if field not in entry:
                problems.append(f"{name}: missing {field}")
        for block, fields in (("auth", REQUIRED_AUTH), ("response", REQUIRED_RESPONSE),
                              ("terms", REQUIRED_TERMS), ("pagination", REQUIRED_PAGINATION)):
            for field in fields:
                if field not in (entry.get(block) or {}):
                    problems.append(f"{name}: {block}.{field} missing")
        endpoints = entry.get("endpoints") or []
        if not endpoints or any(not str(e.get("path", "")).startswith("/") or e.get("method") != "GET"
                                for e in endpoints):
            problems.append(f"{name}: endpoints must be GET paths starting with /")
        if not str((entry.get("terms") or {}).get("terms_url", "")).startswith("https://"):
            problems.append(f"{name}: terms.terms_url must be an https URL")
        if not str((entry.get("rate_limit") or {}).get("source", "")).startswith("https://"):
            problems.append(f"{name}: rate_limit.source must be an https URL")
        if not isinstance(entry.get("timeout_s"), (int, float)) or entry["timeout_s"] <= 0:
            problems.append(f"{name}: timeout_s must be a positive number")
    return problems


def check_contracts(document: dict[str, Any] | None = None) -> list[str]:
    """Problems between the matrix and the code; an empty list means they agree."""
    from . import providers
    from .provider_health import SECRET_ENV_VARS

    document = document or load_contracts()
    problems = validate_document(document)
    entries = {e.get("name"): e for e in document.get("providers") or [] if isinstance(e, dict)}
    for name in sorted(set(providers.PROVIDERS) - set(entries)):
        problems.append(f"{name}: adapter in providers.PROVIDERS has no contract entry")
    for name in sorted(set(entries) - set(providers.PROVIDERS)):
        problems.append(f"{name}: contract entry has no adapter in providers.PROVIDERS")
    for name, entry in entries.items():
        adapter = providers.PROVIDERS.get(name)
        if adapter is None:
            continue
        if entry.get("adapter") != adapter.__name__:
            problems.append(f"{name}: adapter is {adapter.__name__}, contract says {entry.get('adapter')}")
        if entry.get("host") != providers.PROVIDER_HOSTS.get(name):
            problems.append(f"{name}: host differs from providers.PROVIDER_HOSTS")
        if entry.get("host") not in providers.ALLOWED_PROVIDER_HOSTS:
            problems.append(f"{name}: host is not in providers.ALLOWED_PROVIDER_HOSTS")
        retry = entry.get("retry_policy") or {}
        if retry.get("max_attempts") != providers.MAX_ATTEMPTS:
            problems.append(f"{name}: retry_policy.max_attempts differs from providers.MAX_ATTEMPTS")
        if sorted(retry.get("retryable_http_statuses") or []) != sorted(providers.RETRYABLE):
            problems.append(f"{name}: retry_policy.retryable_http_statuses differs from providers.RETRYABLE")
        if (entry.get("pagination") or {}).get("page_size") != providers.PAGE_SIZE:
            problems.append(f"{name}: pagination.page_size differs from providers.PAGE_SIZE")
        for env in (entry.get("auth") or {}).get("credential_env") or []:
            if env not in SECRET_ENV_VARS:
                problems.append(f"{name}: credential {env} is not scrubbed by provider_health.SECRET_ENV_VARS")
    known = set(providers.STATUS_GROUPS) - set(providers.SUCCESS_STATUSES)
    if set(document.get("failure_statuses") or []) != known:
        problems.append("failure_statuses differs from the non-success statuses in providers.STATUS_GROUPS")
    return problems
