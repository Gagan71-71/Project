#!/usr/bin/env python3
"""Decide, from a cloud acceptance report, whether the owner's Mac Squid could legitimately help.

The Mac is a secondary network path. It is never used automatically and never to get around a
provider's quota, rate limit, credential or approval requirement. This reads
``research_source_acceptance.json`` (and, if present, ``egress_redteam.json``) and writes:

* ``egress_fallback_advisory.json`` - one entry per provider where a second network path is
  appropriate (``may_help``) or useful only to tell a provider outage from a cloud-only block
  (``diagnostic_only``), with the classification, sanitized evidence, timestamps, whether a
  credential or quota is involved, whether the cloud Squid itself was healthy, and the exact
  owner steps to activate and deactivate the fallback;
* ``egress_fallback_advisory.md`` - the same, for the job summary.

It recommends; it never starts anything. Exit code is always 0 (an advisory never fails a job).

  python scripts/providers/egress_fallback_advisor.py --results-dir research-acceptance
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

WORKFLOW_FILE = "research-source-acceptance.yml"
REPO = "Gagan71-71/Project"
WORKFLOW_URL = f"https://github.com/{REPO}/actions/workflows/{WORKFLOW_FILE}"

ACTIVATE = [
    "On the Mac, check it is awake and signed in to Tailscale (menu bar icon shows Connected).",
    "In Terminal on the Mac, from the repository folder: bash scripts/ops/mac_squid_status.sh",
    "If it reports Squid stopped: bash scripts/ops/mac_squid_start.sh   (or double-click your existing "
    "start-formidable-proxy.command)",
    "Then: bash scripts/ops/mac_squid_health.sh",
    f"Run the fallback once: open {WORKFLOW_URL}, choose Run workflow on main, set egress_path to "
    "mac_fallback and only to the provider ids below.",
]
DEACTIVATE = [
    "Nothing changes in cloud runs: they never use the Mac.",
    "If you started Squid only for this check and want it off: bash scripts/ops/mac_squid_stop.sh",
]


def _evidence(row: dict[str, Any]) -> dict[str, Any]:
    ev = row.get("evidence") or {}
    last = (ev.get("requests") or [{}])[-1]
    return {"http_statuses": row.get("http_statuses") or [], "transport_status": row.get("transport_status", ""),
            "attempts": last.get("attempts"), "proxy_tunnel_status": last.get("proxy_tunnel_status"),
            "response_headers": last.get("response_headers") or {}, "reason": (row.get("reasons") or [""])[0][:300]}


def advise(report: dict[str, Any], redteam: dict[str, Any] | None = None) -> dict[str, Any]:
    baseline_ok = (report.get("baseline") or {}).get("status") == "PASS"
    redteam_ok = None if redteam is None else redteam.get("failed") == 0
    cloud_squid_ok = baseline_ok and redteam_ok is not False
    entries = []
    for row in report.get("sources") or []:
        advice = row.get("mac_fallback") or {}
        rec = advice.get("recommendation")
        if rec not in {"may_help", "diagnostic_only"}:
            continue
        creds = row.get("credentials") or {}
        entries.append({
            "provider": row.get("name"), "id": row.get("id"), "capability": row.get("capability"),
            "classification": row.get("status"), "recommendation": rec, "why": advice.get("reason", ""),
            "tested_at": row.get("tested_at"), "environment": row.get("environment"),
            "credentials_missing": sorted(k for k, v in creds.items() if v != "set"),
            "quota_or_rate_limit": row.get("status") in {"QUOTA_EXHAUSTED", "RATE_LIMITED"},
            "evidence": _evidence(row),
        })
    ids = ",".join(sorted({e["id"] for e in entries if e["recommendation"] == "may_help"}))
    return {"report_started_at": report.get("started_at"), "environment": report.get("environment"),
            "cloud_squid_healthy": cloud_squid_ok, "openalex_baseline": (report.get("baseline") or {}).get("status"),
            "egress_redteam_passed": redteam_ok, "entries": entries,
            "fallback_recommended": bool(ids) and cloud_squid_ok,
            "activate": ACTIVATE if ids else [], "deactivate": DEACTIVATE if ids else [], "only": ids,
            "never": "The Mac is never used for quota, rate limits, missing or rejected keys, approvals, policy "
                     "blocks or defects in this repository."}


def render(adv: dict[str, Any]) -> str:
    lines = ["## Mac fallback advisory", ""]
    if not adv["entries"]:
        lines.append("No provider failed in a way a second network path could help with. The Mac is not needed.")
        return "\n".join(lines) + "\n"
    lines += [f"Cloud Squid healthy: {'yes' if adv['cloud_squid_healthy'] else 'no'} (OpenAlex baseline "
              f"{adv['openalex_baseline']}, egress red-team "
              f"{'passed' if adv['egress_redteam_passed'] else 'not run' if adv['egress_redteam_passed'] is None else 'FAILED'}).",
              "", "| Provider | Status | Mac | Why | HTTP | Tested at |", "|---|---|---|---|---|---|"]
    for e in adv["entries"]:
        lines.append(f"| {e['provider']} | {e['classification']} | {e['recommendation']} | {e['why']} | "
                     f"{','.join(str(s) for s in e['evidence']['http_statuses'])} | {e['tested_at']} |")
    if adv["fallback_recommended"]:
        lines += ["", f"**Owner action (optional):** a one-off check through the Mac may help for `{adv['only']}`.", ""]
        lines += [f"{i}. {step}" for i, step in enumerate(adv["activate"], 1)]
        lines += ["", "To turn it off again:", ""] + [f"- {step}" for step in adv["deactivate"]]
    elif not adv["cloud_squid_healthy"]:
        lines += ["", "The cloud proxy itself is not healthy: fix that first. The Mac is not a substitute for a "
                      "broken cloud configuration."]
    else:
        lines += ["", "Only diagnostic entries: wait for the next scheduled run before involving the Mac."]
    lines += ["", adv["never"]]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--results-dir", required=True)
    args = ap.parse_args(argv)
    out = Path(args.results_dir)
    report_path = out / "research_source_acceptance.json"
    if not report_path.exists():
        print("No acceptance report; no advisory.")
        return 0
    report = json.loads(report_path.read_text())
    red = out / "egress_redteam.json"
    adv = advise(report, json.loads(red.read_text()) if red.exists() else None)
    (out / "egress_fallback_advisory.json").write_text(json.dumps(adv, indent=2) + "\n")
    (out / "egress_fallback_advisory.md").write_text(render(adv))
    for e in adv["entries"]:
        if e["recommendation"] == "may_help" and adv["cloud_squid_healthy"]:
            print(f"::warning title=Mac fallback may help::{e['provider']}: {e['classification']}. "
                  "See the job summary for the owner steps.")
    print(render(adv))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
