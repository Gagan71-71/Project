"""Unified research source registry: every source Formidable knows about, in one place.

``research_source_registry.v1.json`` lists each source with its category, access
class, credential variable names (never values), egress hosts, operations,
provenance fields and live acceptance status. Three things are derived from it
and checked against it in tests:

* ``config/egress/research_providers_domains.txt`` — the exact Squid host list
  (programmatic sources only; web-only and restricted sources never appear);
* ``docs/RESEARCH_SOURCE_INVENTORY.md`` — the human-readable inventory;
* the fail-closed transport allowlist in :mod:`sycophancy_search.providers`.

Restricted sources (Google Scholar, JSTOR, Scopus, Web of Science, Consensus,
Elicit), web-only sources and sources excluded by project policy (Wikipedia) are
recorded as ``POLICY_BLOCKED``: never called, never free providers and never
counted as failed ones. Statuses are those of
:mod:`sycophancy_search.provider_acceptance_status`.
"""
from __future__ import annotations

from functools import lru_cache
from importlib import resources
from typing import Any, Iterable
import json
import re

from . import provider_acceptance_status as _pas

REGISTRY_FILE = "research_source_registry.v1.json"
PROGRAMMATIC_ACCESS = frozenset({"official_public_api", "free_api_registration_key", "free_limited_research_use"})
NON_PROGRAMMATIC_ACCESS = frozenset({"web_only_manual", "restricted_unavailable", "bulk_download",
                                     "excluded_by_policy"})
STATUSES = _pas.STATUSES
_HOST = re.compile(r"^(?=.{1,253}$)(?!-)[a-z0-9-]{1,63}(?<!-)(\.(?!-)[a-z0-9-]{1,63}(?<!-))+$")
_ENV = re.compile(r"^[A-Z][A-Z0-9_]{2,63}$")
REQUIRED_FIELDS = ("id", "category", "official_name", "access_class", "auth_type", "endpoint", "access_method",
                   "credential_env", "credential_required", "optional_credential_env", "config_vars",
                   "rate_limit_policy", "egress_hosts", "search_operations", "retrieval_operations",
                   "document_types", "provenance_fields", "licensing", "adapter", "live_acceptance_status",
                   "last_acceptance_evidence", "documentation", "notes")


class RegistryError(ValueError):
    pass


@lru_cache(maxsize=1)
def load_registry() -> dict[str, Any]:
    text = resources.files("sycophancy_search").joinpath(REGISTRY_FILE).read_text(encoding="utf-8")
    registry = json.loads(text)
    validate_registry(registry)
    return registry


def sources() -> list[dict[str, Any]]:
    return list(load_registry()["sources"])


def source(source_id: str) -> dict[str, Any]:
    for row in load_registry()["sources"]:
        if row["id"] == source_id:
            return row
    raise KeyError(source_id)


def validate_registry(registry: dict[str, Any]) -> None:
    if registry.get("baseline_provider") != "openalex":
        raise RegistryError("OpenAlex must stay the baseline provider.")
    seen: set[str] = set()
    for row in registry.get("sources") or []:
        missing = [f for f in REQUIRED_FIELDS if f not in row]
        if missing:
            raise RegistryError(f"{row.get('id')}: missing fields {missing}")
        sid = row["id"]
        if sid in seen:
            raise RegistryError(f"duplicate source id {sid}")
        seen.add(sid)
        access = row["access_class"]
        if access not in PROGRAMMATIC_ACCESS | NON_PROGRAMMATIC_ACCESS:
            raise RegistryError(f"{sid}: unknown access class {access}")
        if row["live_acceptance_status"] not in STATUSES:
            raise RegistryError(f"{sid}: unknown status")
        for host in row["egress_hosts"]:
            if not _HOST.match(host) or host.startswith("."):
                raise RegistryError(f"{sid}: egress host must be an exact lower-case host name")
        for name in [*row["credential_env"], *row["optional_credential_env"], *row["config_vars"]]:
            if not _ENV.match(name):
                raise RegistryError(f"{sid}: bad variable name")
        if access in {"web_only_manual", "excluded_by_policy"} and (row["egress_hosts"] or row["adapter"]):
            raise RegistryError(f"{sid}: web-only and policy-excluded sources get no egress host and no adapter")
        if row["category"] == "restricted":
            if row["egress_hosts"] or row["adapter"] or row["live_acceptance_status"] != "POLICY_BLOCKED":
                raise RegistryError(f"{sid}: restricted sources are recorded only, as POLICY_BLOCKED")
        if access in {"web_only_manual", "excluded_by_policy"} and row["live_acceptance_status"] != "POLICY_BLOCKED":
            raise RegistryError(f"{sid}: web-only and policy-excluded sources are POLICY_BLOCKED")
        if access == "excluded_by_policy" and row["category"] != "restricted" and "polic" not in row["notes"].lower():
            raise RegistryError(f"{sid}: say which policy excludes the source")


def egress_sources() -> list[dict[str, Any]]:
    """Sources whose hosts go into the Squid allowlist: programmatic, with an adapter."""
    return [s for s in sources() if s["access_class"] in PROGRAMMATIC_ACCESS and s["adapter"] and s["egress_hosts"]]


def egress_hosts() -> dict[str, list[str]]:
    hosts: dict[str, list[str]] = {}
    for row in egress_sources():
        for host in row["egress_hosts"]:
            hosts.setdefault(host, []).append(row["id"])
    return dict(sorted(hosts.items()))


MANIFEST_HEADER = """\
# Research provider egress allowlist for Squid (generated from
# src/sycophancy_search/research_source_registry.v1.json; do not edit by hand).
#
# One exact host per line, followed by the registry ids that need it.
# No wildcards, no leading dots, no restricted or web-only sources.
# Regenerate: python -m sycophancy_search.source_registry manifest > config/egress/research_providers_domains.txt
# Apply:      bash scripts/ops/configure_research_egress.sh --check | --dry-run | --apply
"""


def render_manifest() -> str:
    lines = [MANIFEST_HEADER]
    width = max(len(h) for h in egress_hosts())
    for host, ids in egress_hosts().items():
        lines.append(f"{host.ljust(width)}  # {', '.join(ids)}\n")
    return "".join(lines)


def parse_manifest(text: str) -> list[str]:
    hosts = []
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        if not _HOST.match(line):
            raise RegistryError("Manifest lines must be one exact host name each.")
        hosts.append(line)
    if len(hosts) != len(set(hosts)):
        raise RegistryError("Manifest lists a host twice.")
    return hosts


_ACCESS_ORDER = ("official_public_api", "free_api_registration_key", "free_limited_research_use", "bulk_download",
                 "web_only_manual", "restricted_unavailable", "excluded_by_policy")
_CATEGORY_TITLES = {"scholarly": "A. Scholarly and article sources", "patent_ip": "B. Patent and IP sources",
                    "primary_source": "C. Primary sources", "restricted": "D. Restricted sources (recorded, never used as free providers)",
                    "supporting": "E. Supporting facet sources already in the product"}


def _cell(value: Any) -> str:
    if isinstance(value, list):
        value = ", ".join(f"`{v}`" if _ENV.match(str(v)) or _HOST.match(str(v)) else str(v) for v in value) or "none"
    return str(value if value not in (None, "") else "none").replace("|", "\\|").replace("\n", " ")


def render_inventory(results: Iterable[dict[str, Any]] | None = None) -> str:
    reg = load_registry()
    labels = reg["access_classes"]
    out = ["# Research source inventory", "",
           "Generated from `src/sycophancy_search/research_source_registry.v1.json` by",
           "`python -m sycophancy_search.source_registry inventory`. Do not edit by hand.", "",
           reg["source_note"], "",
           "OpenAlex is the primary validation baseline. Every other source is supplemental.",
           "Live acceptance status is the last result recorded in the registry; the acceptance",
           "workflow reports each run separately and never folds providers into one percentage.", ""]
    for category, title in _CATEGORY_TITLES.items():
        rows = [s for s in reg["sources"] if s["category"] == category]
        if not rows:
            continue
        out += [f"## {title}", "",
                "| Source | Access | Auth | Credentials (names only) | Egress hosts | Adapter | Live status | Notes |",
                "|---|---|---|---|---|---|---|---|"]
        for s in sorted(rows, key=lambda r: (_ACCESS_ORDER.index(r["access_class"]), r["official_name"])):
            creds = s["credential_env"] + [f"{n} (optional)" for n in s["optional_credential_env"]]
            adapter = f"{s['adapter']['facet']} / {s['adapter']['provider']}" if s["adapter"] else "none"
            link = f"[{s['official_name']}]({s['documentation']})" if s["documentation"] else s["official_name"]
            out.append(f"| {link} | {labels[s['access_class']]} | {_cell(s['auth_type'])} | {_cell(creds)} | "
                       f"{_cell(s['egress_hosts'])} | {_cell(adapter)} | {s['live_acceptance_status']} | {_cell(s['notes'])} |")
        out.append("")
    out += ["## Status vocabulary", "",
            "Each status, what it means for the owner, and whether the Mac's Squid (a second network",
            "path) can legitimately help. Quota, rate limits, credentials, approvals and policy are",
            "never worked around with another network path.", "",
            "| Status | Kind | Retryable | Owner action | Mac fallback | Remediation |", "|---|---|---|---|---|---|"]
    for status in STATUSES:
        p = _pas.profile(status)
        out.append(f"| `{status}` | {p['failure_kind']} | {'yes' if p['retryable'] else 'no'} | "
                   f"{'yes' if p['owner_action_required'] else 'no'} | {p['mac_fallback']} | {_cell(p['remediation'])} |")
    out.append("")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    import sys
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["manifest"]:
        sys.stdout.write(render_manifest())
    elif args == ["inventory"]:
        sys.stdout.write(render_inventory())
    elif args == ["hosts"]:
        sys.stdout.write("\n".join(egress_hosts()) + "\n")
    else:
        sys.stderr.write("usage: python -m sycophancy_search.source_registry manifest|inventory|hosts\n")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
