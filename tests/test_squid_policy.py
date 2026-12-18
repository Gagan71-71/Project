"""Static and (where Squid is installed) live checks of the research-egress proxy settings,
the red-team script, the Mac fallback scripts, the fallback advisor and the acceptance workflow.

These guard the security contract in docs/RESEARCH_EGRESS_RUNBOOK.md: HTTPS CONNECT to
allowlisted hosts only, no private/loopback/link-local/metadata/NAT64 destination, no IP
literals, loopback-only on runners, Tailscale-or-loopback-only on the Mac, no secrets in
pull-request jobs, and the Mac used only when the owner asks for it.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
EGRESS = ROOT / "config" / "egress"
POLICY = (EGRESS / "squid.policy.conf").read_text()
CI_CONF = (EGRESS / "squid.ci.conf").read_text()
MAC_TEMPLATE = (EGRESS / "squid.mac.conf.template").read_text()
WORKFLOW_PATH = ROOT / ".github" / "workflows" / "research-source-acceptance.yml"
MAC_SCRIPTS = sorted((ROOT / "scripts" / "ops").glob("mac_squid_*.sh"))
SQUID = shutil.which("squid") or ("/usr/sbin/squid" if Path("/usr/sbin/squid").exists() else None)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _directives(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


# --- shared policy ---------------------------------------------------------------------------

@pytest.mark.parametrize("cidr", [
    "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16", "172.16.0.0/12",
    "192.168.0.0/16", "198.18.0.0/15", "224.0.0.0/4", "240.0.0.0/4",
    "::1/128", "64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "fc00::/7", "fe80::/10", "ff00::/8",
])
def test_policy_blocks_private_and_special_destinations(cidr):
    blocked = " ".join(line for line in _directives(POLICY) if line.startswith("acl formidable_blocked_dst dst"))
    assert cidr in blocked.split()


def test_policy_rule_order_refuses_unlisted_names_before_resolving_anything():
    rules = [line for line in _directives(POLICY) if line.startswith("http_access")]
    assert rules == [
        "http_access deny formidable_ip_literal",
        "http_access deny CONNECT !research_domains",
        "http_access deny formidable_blocked_dst",
    ]


@pytest.mark.parametrize("literal", [
    "127.0.0.1", "2130706433", "0x7f000001", "0x7f.0.0.1", "017700000001", "169.254.169.254",
    "[::1]", "::ffff:127.0.0.1", "[64:ff9b::7f00:1]", "fe80::1",
    "127.0.0.1.", "1.2.3.4.5", "1.2:3",  # refused by the rules the shared policy replaced
])
def test_ip_literal_patterns_catch_every_notation(literal):
    patterns = [line.split(None, 5)[5] for line in _directives(POLICY)
                if line.startswith("acl formidable_ip_literal dstdom_regex")]
    assert patterns, "the IP-literal ACL is missing"
    assert any(re.search(p, literal, re.I) for p in patterns), literal


@pytest.mark.parametrize("name", ["api.openalex.org", "eutils.ncbi.nlm.nih.gov", "www.ebi.ac.uk", "doaj.org"])
def test_ip_literal_patterns_do_not_catch_host_names(name):
    patterns = [line.split(None, 5)[5] for line in _directives(POLICY)
                if line.startswith("acl formidable_ip_literal dstdom_regex")]
    assert not any(re.search(p, name, re.I) for p in patterns)


@pytest.mark.parametrize("directive", [
    "connect_timeout", "request_timeout", "read_timeout", "client_lifetime", "client_ip_max_connections",
    "request_header_max_size", "forwarded_for delete", "httpd_suppress_version_string on",
    "strip_query_terms on", "logformat formidable_research",
])
def test_policy_sets_limits_and_sanitized_logging(directive):
    assert any(line.startswith(directive) for line in _directives(POLICY))


def test_log_format_has_no_headers_or_credentials():
    fmt = next(line for line in _directives(POLICY) if line.startswith("logformat formidable_research"))
    # Request/response header codes (%>h, %<h) could carry Authorization or API keys.
    assert "%>h" not in fmt and "%<h" not in fmt and "%un" not in fmt and "%ul" not in fmt


# --- runner settings ---------------------------------------------------------------------------

def test_ci_conf_listens_on_loopback_only():
    ports = [line for line in _directives(CI_CONF) if line.startswith("http_port")]
    assert ports == ["http_port 127.0.0.1:3128"]


def test_ci_conf_includes_the_policy_before_the_only_allow_rule():
    rules = [line for line in _directives(CI_CONF) if line.startswith(("http_access", "include"))]
    assert rules == [
        "http_access deny !localhost",
        "http_access deny !CONNECT",
        "http_access deny CONNECT !SSL_ports",
        "include __POLICY__",
        "http_access allow CONNECT research_domains",
        "http_access deny all",
    ]
    assert "acl SSL_ports port 443" in _directives(CI_CONF)
    assert any(line.endswith("formidable_research") for line in _directives(CI_CONF) if line.startswith("access_log"))


def test_mac_template_binds_tailscale_or_loopback_and_includes_the_policy():
    lines = _directives(MAC_TEMPLATE)
    assert [line for line in lines if line.startswith("http_port")] == ["http_port __TAILSCALE_ADDRESS__:3128"]
    assert "include __REPO__/config/egress/squid.policy.conf" in lines
    assert "acl formidable_clients src 127.0.0.1/32 __TAILSCALE_ADDRESS__/32" in lines
    rules = [line for line in lines if line.startswith("http_access")]
    assert rules[0] == "http_access deny !formidable_clients"
    assert rules[-1] == "http_access deny all"
    assert not any("0.0.0.0" in line for line in lines)


def _render(text: str, tmp_path: Path, **subs: str) -> Path:
    for key, value in subs.items():
        text = text.replace(key, value)
    path = tmp_path / "squid.conf"
    path.write_text(text)
    return path


def _parse_errors(conf: Path) -> list[str]:
    out = subprocess.run([SQUID, "-k", "parse", "-f", str(conf)], capture_output=True, text=True, timeout=60)
    return [line for line in (out.stdout + out.stderr).splitlines() if re.search(r"FATAL|ERROR|Bungled", line)]


@pytest.mark.skipif(SQUID is None, reason="Squid is not installed here")
def test_ci_conf_parses_with_the_policy(tmp_path):
    rundir = tmp_path / "run"
    rundir.mkdir()
    conf = _render(CI_CONF, tmp_path, __POLICY__=str(EGRESS / "squid.policy.conf"), __RUNDIR__=str(rundir))
    assert _parse_errors(conf) == []


@pytest.mark.skipif(SQUID is None, reason="Squid is not installed here")
def test_mac_template_parses_once_filled_in(tmp_path):
    conf = _render(MAC_TEMPLATE, tmp_path, __TAILSCALE_ADDRESS__="100.100.1.1", __REPO__=str(ROOT))
    assert _parse_errors(conf) == []


# --- red-team script -----------------------------------------------------------------------------

def test_redteam_probe_list_covers_the_attack_classes():
    red = _load("egress_redteam_under_test", ROOT / "scripts" / "ops" / "egress_redteam.py")
    probes = " ".join(red.DENIED_CONNECT)
    for needle in ("169.254.169.254", "2130706433", "0x7f000001", "[::1]", "[::ffff:127.0.0.1]",
                   "[64:ff9b::7f00:1]", "[fe80::1]", "example.com", "evil-api.openalex.org",
                   "api.openalex.org@127.0.0.1", "api.openalex.org:80", "api.openalex.org:8443"):
        assert needle in probes, needle
    assert set(red.REBIND_HOSTS.values()) >= {"127.0.0.1", "10.0.0.1", "169.254.169.254", "::1"}


def _rebind_names_resolve() -> bool:
    import socket
    try:
        return socket.gethostbyname("metadata.rebind.formidable.test") == "169.254.169.254"
    except OSError:
        return False


@pytest.mark.skipif(SQUID is None or not _rebind_names_resolve(),
                    reason="needs Squid and the rebind test names in /etc/hosts (the workflow sets both)")
def test_redteam_against_an_isolated_squid(tmp_path):
    out = tmp_path / "red.json"
    proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "ops" / "egress_redteam.py"),
                           "--isolated-squid", "--no-allowed-check", "--squid", SQUID, "--json", str(out)],
                          capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
    assert json.loads(out.read_text())["failed"] == 0


# --- Mac scripts -----------------------------------------------------------------------------

def test_mac_scripts_exist():
    assert {p.name for p in MAC_SCRIPTS} >= {
        "mac_squid_status.sh", "mac_squid_start.sh", "mac_squid_stop.sh", "mac_squid_health.sh", "mac_squid_lib.sh"}


@pytest.mark.parametrize("script", MAC_SCRIPTS, ids=lambda p: p.name)
def test_mac_scripts_are_bash_3_2_friendly(script):
    text = script.read_text()
    assert subprocess.run(["bash", "-n", str(script)]).returncode == 0
    # macOS ships bash 3.2: no associative arrays, mapfile, case-changing expansions or &>>.
    for bad in ("declare -A", "mapfile", "readarray", ",,}", "^^}", "&>>", "local -n"):
        assert bad not in text, f"{script.name} uses {bad}"
    for secret_word in ("API_KEY", "TOKEN", "SECRET", "PASSWORD"):
        assert secret_word not in text, f"{script.name} should not touch {secret_word}"


@pytest.mark.skipif(shutil.which("shellcheck") is None, reason="shellcheck is not installed")
def test_mac_scripts_pass_shellcheck():
    proc = subprocess.run(["shellcheck", "-x", "-S", "warning", *map(str, MAC_SCRIPTS)],
                          capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stdout


@pytest.mark.parametrize("endpoint,kind", [
    ("127.0.0.1:3128", "loopback"), ("[::1]:3128", "loopback"), ("100.100.1.1:3128", "tailscale"),
    ("100.64.0.1:3128", "tailscale"), ("100.127.255.1:3128", "tailscale"), ("100.128.0.1:3128", "other"),
    ("100.63.0.1:3128", "other"), ("0.0.0.0:3128", "wildcard"), ("[::]:3128", "wildcard"),
    ("3128", "wildcard"), ("192.168.1.5:3128", "other"),
])
def test_mac_bind_kind(endpoint, kind):
    lib = ROOT / "scripts" / "ops" / "mac_squid_lib.sh"
    out = subprocess.run(["bash", "-c", f'. "{lib}"; mac_squid_bind_kind "$1"', "_", endpoint],
                         capture_output=True, text=True)
    assert out.stdout.strip() == kind


def test_mac_start_refuses_a_public_or_wildcard_address():
    text = (ROOT / "scripts" / "ops" / "mac_squid_start.sh").read_text()
    assert "wildcard" in text and "exit 2" in text


# --- fallback advisor ---------------------------------------------------------------------------

def _row(source_id, status, rec, **extra):
    row = {"id": source_id, "name": source_id.title(), "capability": "search", "status": status,
           "tested_at": "2026-12-17T10:00:00Z", "environment": "cloud_trusted",
           "mac_fallback": {"recommendation": rec, "reason": "test"},
           "credentials": {}, "http_statuses": [503], "reasons": ["upstream 503"],
           "evidence": {"requests": [{"attempts": 4, "proxy_tunnel_status": 200,
                                      "response_headers": {"retry-after": "120"}}]}}
    row.update(extra)
    return row


def test_advisor_recommends_only_network_path_failures_and_never_for_quota_or_keys():
    adv_mod = _load("egress_fallback_advisor_under_test", ROOT / "scripts" / "providers" / "egress_fallback_advisor.py")
    report = {"baseline": {"status": "PASS"}, "sources": [
        _row("europe_pmc", "TEMPORARILY_UNAVAILABLE", "may_help"),
        _row("semantic_scholar", "RATE_LIMITED", "not_appropriate"),
        _row("core", "CREDENTIAL_REQUIRED", "not_appropriate", credentials={"CORE_API_KEY": "not set"}),
        _row("doaj", "ADAPTER_ERROR", "not_appropriate"),
    ]}
    adv = adv_mod.advise(report, {"failed": 0})
    assert [e["id"] for e in adv["entries"]] == ["europe_pmc"]
    assert adv["fallback_recommended"] is True and adv["only"] == "europe_pmc"
    assert adv["activate"] and adv["deactivate"]
    text = adv_mod.render(adv)
    assert "mac_fallback" in text and "europe_pmc" in text
    assert "https://github.com/Gagan71-71/Project/actions/workflows/research-source-acceptance.yml" in text


def test_advisor_does_not_recommend_the_mac_when_the_cloud_proxy_is_broken():
    adv_mod = _load("egress_fallback_advisor_under_test", ROOT / "scripts" / "providers" / "egress_fallback_advisor.py")
    report = {"baseline": {"status": "FAIL"}, "sources": [_row("europe_pmc", "TEMPORARILY_UNAVAILABLE", "may_help")]}
    adv = adv_mod.advise(report, {"failed": 2})
    assert adv["cloud_squid_healthy"] is False and adv["fallback_recommended"] is False
    assert "not healthy" in adv_mod.render(adv)


def test_advisor_main_writes_files_and_always_exits_zero(tmp_path):
    adv_mod = _load("egress_fallback_advisor_under_test", ROOT / "scripts" / "providers" / "egress_fallback_advisor.py")
    assert adv_mod.main(["--results-dir", str(tmp_path)]) == 0
    (tmp_path / "research_source_acceptance.json").write_text(json.dumps(
        {"baseline": {"status": "PASS"}, "sources": [_row("europe_pmc", "TEMPORARILY_UNAVAILABLE", "may_help")]}))
    assert adv_mod.main(["--results-dir", str(tmp_path)]) == 0
    assert json.loads((tmp_path / "egress_fallback_advisory.json").read_text())["only"] == "europe_pmc"
    assert (tmp_path / "egress_fallback_advisory.md").exists()


# --- workflow -------------------------------------------------------------------------------------

WORKFLOW = yaml.safe_load(WORKFLOW_PATH.read_text())
TRIGGERS = WORKFLOW.get(True) or WORKFLOW.get("on")


def _steps(job):
    return WORKFLOW["jobs"][job]["steps"]


def test_workflow_triggers_and_least_privilege():
    assert "pull_request_target" not in TRIGGERS
    assert set(TRIGGERS) == {"pull_request", "push", "schedule", "workflow_dispatch"}
    assert TRIGGERS["push"]["branches"] == ["main"]
    assert WORKFLOW["permissions"] == {"contents": "read"}
    for job in WORKFLOW["jobs"].values():
        assert "permissions" not in job or job["permissions"] in ({"contents": "read"}, {})


def test_every_action_is_pinned_to_a_full_sha():
    for job in WORKFLOW["jobs"].values():
        for step in job["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), step["uses"]


def test_checkout_never_keeps_credentials():
    for job in WORKFLOW["jobs"].values():
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["persist-credentials"] is False


def test_secrets_only_reach_trusted_main_steps():
    for job_name, job in WORKFLOW["jobs"].items():
        for step in job["steps"]:
            if "secrets." not in json.dumps(step):
                continue
            guard = (job.get("if", "") + " " + step.get("if", "")).replace('"', "'")
            assert "github.ref == 'refs/heads/main'" in guard, (job_name, step["name"])
            if job_name == "acceptance":
                assert "github.event_name != 'pull_request'" in guard, step["name"]


def test_pull_request_step_has_no_secrets_and_runs_as_the_isolated_user():
    step = next(s for s in _steps("acceptance") if s["name"].startswith("Run acceptance (no secrets)"))
    assert "secrets." not in json.dumps(step)
    assert "pull_request" in step["if"]
    assert 'sudo -H -u "$ACCEPTANCE_USER"' in step["run"]


def test_trusted_step_runs_as_the_isolated_user_through_squid():
    step = next(s for s in _steps("acceptance") if s["name"].startswith("Run acceptance (trusted main"))
    assert 'sudo -H -u "$ACCEPTANCE_USER"' in step["run"]
    assert step["env"]["SYCO_PUBLIC_EGRESS_PROXY"] == "http://127.0.0.1:3128"
    for name in ("CORE_API_KEY", "USPTO_ODP_API_KEY", "EPO_OPS_CONSUMER_KEY", "EPO_OPS_CONSUMER_SECRET",
                 "LENS_API_TOKEN", "OPENCORPORATES_API_TOKEN", "COURTLISTENER_API_TOKEN", "SEC_EDGAR_USER_AGENT",
                 "MUCKROCK_API_TOKEN", "SEMANTIC_SCHOLAR_API_KEY", "OPENALEX_API_KEY", "NCBI_API_KEY",
                 "NCBI_EMAIL", "GOVINFO_API_KEY"):
        assert step["env"][name] == "${{ secrets.%s }}" % name
        assert name in step["run"], f"{name} is not preserved into the harness user's environment"


def test_bypass_prevention_and_redteam_run_before_acceptance():
    names = [s["name"] for s in _steps("acceptance")]
    isolate = next(i for i, n in enumerate(names) if n.startswith("Isolate the harness user"))
    red = next(i for i, n in enumerate(names) if n.startswith("Egress red-team"))
    first_run = next(i for i, n in enumerate(names) if n.startswith("Run acceptance"))
    assert isolate < red < first_run
    run = _steps("acceptance")[isolate]["run"]
    assert "--uid-owner" in run and "-j REJECT" in run and "-o lo -j ACCEPT" in run and "ip6tables" in run
    assert "reached api.openalex.org directly" in run


def test_squid_is_checked_to_listen_on_loopback_only():
    start = next(s for s in _steps("acceptance") if s["name"].startswith("Start Squid"))
    assert "127.0.0.1:3128" in start["run"] and "ss -Hltn" in start["run"]


def test_cleanup_and_upload_always_run():
    for step in _steps("acceptance"):
        if step["name"].startswith(("Stop Squid", "Upload the report", "Job summary", "Mac fallback advisory")):
            assert step.get("if") == "always()", step["name"]


def test_cloud_job_never_uses_the_mac_and_mac_job_is_owner_activated_on_main_only():
    cloud = WORKFLOW["jobs"]["acceptance"]
    assert cloud["runs-on"] == "ubuntu-24.04"
    assert "mac_squid" not in json.dumps(cloud)
    mac = WORKFLOW["jobs"]["mac_fallback"]
    assert mac["runs-on"] == ["self-hosted", "macOS", "ARM64"]
    for needle in ("github.event_name == 'workflow_dispatch'", "inputs.egress_path == 'mac_fallback'",
                   "github.ref == 'refs/heads/main'"):
        assert needle in mac["if"]
    run = " ".join(s.get("run", "") for s in mac["steps"])
    assert "mac_squid_health.sh --github-env" in run
    assert "mac_squid_start.sh" not in run, "the workflow must never start the Mac Squid itself"
    inputs = TRIGGERS["workflow_dispatch"]["inputs"]
    assert inputs["egress_path"]["default"] == "cloud"


def test_repair_stays_disabled():
    for job in WORKFLOW["jobs"].values():
        assert job["env"]["ENABLE_CLAUDE_REPAIR"] == "false"
