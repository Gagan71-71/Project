"""Runs scripts/ci/verify_tailscale_egress.sh against stubbed tailscale/curl/timeout.

No network: TCP reachability, the tailnet and Squid are simulated with small
stub programs placed first on PATH. The production script is copied unchanged;
only the 443 gateway-edge verifier beside it is replaced by a stub whose result
the test controls.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ci" / "verify_tailscale_egress.sh"
MAC_IP = "100.115.174.34"
MAC_DNS = "gateway-mac.tail0000.ts.net"
PROXY = f"http://{MAC_IP}:3128"

pytestmark = pytest.mark.skipif(shutil.which("jq") is None or shutil.which("bash") is None,
                                reason="needs bash and jq")

TAILSCALE_STUB = f"""#!/usr/bin/env bash
case "$1" in
  status) cat <<'JSON'
{{"BackendState":"Running","Self":{{"Tags":["tag:ci"],"Online":true}},
 "Peer":{{"k1":{{"DNSName":"{MAC_DNS}.","TailscaleIPs":["{MAC_IP}","fd7a::1"]}}}}}}
JSON
  ;;
  ping) echo "pong from mac via DERP(sea)"; exit 0 ;;
  *) exit 0 ;;
esac
"""

# timeout 6 bash -c "</dev/tcp/<ip>/<port>"  -> open iff port listed in OPEN_PORTS.
TIMEOUT_STUB = """#!/usr/bin/env bash
last="${@: -1}"
port="${last##*/}"
for p in $OPEN_PORTS; do [[ "$p" == "$port" ]] && exit 0; done
exit 1
"""

# Emulates Squid: allowlisted hosts tunnel, everything else is an ACL denial.
CURL_STUB = r"""#!/usr/bin/env bash
hdr=""; url="${@: -1}"
while (( $# )); do
  case "$1" in --dump-header) hdr="$2"; shift ;; esac
  shift
done
host="$(sed -E 's#^[a-z]+://(\[[^]]*\]|[^/:]+).*#\1#' <<<"$url")"
port="$(sed -nE 's#^[a-z]+://[^/]*:([0-9]+).*#\1#p' <<<"$url")"
allowed="api.openalex.org api.crossref.org api.semanticscholar.org huggingface.co $ROUTE_ALLOW"
deny() {
  [[ -n "$hdr" ]] && printf 'HTTP/1.1 403 Forbidden\r\nX-Squid-Error: ERR_ACCESS_DENIED 0\r\n\r\n' > "$hdr"
  if [[ "$url" == http://* ]]; then printf '000 403'; else printf '403 000'; fi
  exit 0
}
for a in $allowed; do
  if [[ "$host" == "$a" && ( -z "$port" ) ]]; then
    [[ -n "$hdr" ]] && : > "$hdr"
    printf '200 200'; exit 0
  fi
done
deny
"""


def _write(path: Path, text: str):
    path.write_text(text)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def run(tmp_path, open_ports, edge_status="PASS", route_allow="export.arxiv.org www.ebi.ac.uk",
        gateway_url=None):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write(bin_dir / "tailscale", TAILSCALE_STUB)
    _write(bin_dir / "timeout", TIMEOUT_STUB)
    _write(bin_dir / "curl", CURL_STUB)
    ci = tmp_path / "ci"
    ci.mkdir()
    shutil.copy(SCRIPT, ci / SCRIPT.name)
    edge_log = tmp_path / "edge-calls.txt"
    _write(ci / "verify_gateway_edge.py",
           "import json, os, sys\n"
           f"open({str(edge_log)!r}, 'a').write(os.environ.get('GATEWAY_URL','') + ' ' + ' '.join(sys.argv[1:]) + '\\n')\n"
           f"print(json.dumps({{'status': {edge_status!r}, 'detail': 'stub edge {edge_status}'}}))\n"
           f"sys.exit(0 if {edge_status!r} == 'PASS' else 1)\n")
    out = tmp_path / "out.json"
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "SYCO_PUBLIC_EGRESS_PROXY": PROXY,
        "OPEN_PORTS": " ".join(str(p) for p in open_ports),
        "ROUTE_ALLOW": route_allow,
        "HOME": str(tmp_path),
    }
    if gateway_url is not None:
        env["GATEWAY_URL"] = gateway_url
    proc = subprocess.run(["bash", str(ci / SCRIPT.name), MAC_IP, "3128", str(out)],
                          env=env, capture_output=True, text=True, timeout=120)
    data = json.loads(out.read_text())
    checks = {c["id"]: c for c in data["checks"]}
    calls = edge_log.read_text().splitlines() if edge_log.exists() else []
    return proc, checks, calls


def test_only_proxy_open_passes_and_443_is_not_tested(tmp_path):
    proc, checks, calls = run(tmp_path, [3128])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert checks["acl_least_privilege"]["status"] == "PASS"
    assert checks["gateway_https_edge"]["status"] == "NOT_TESTED"
    assert calls == []


def test_open_443_verified_as_gateway_edge_passes(tmp_path):
    proc, checks, calls = run(tmp_path, [3128, 443], edge_status="PASS")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert checks["gateway_https_edge"]["status"] == "PASS"
    assert checks["acl_least_privilege"]["status"] == "PASS"
    assert "attributed to the gateway edge" in checks["acl_least_privilege"]["detail"]
    # The verifier is pointed at the Mac peer's MagicDNS name, directly at its IP.
    assert calls == [f"https://{MAC_DNS}/v1/triage {MAC_IP} 443"]


def test_open_443_not_attributable_fails_the_gate(tmp_path):
    proc, checks, _ = run(tmp_path, [3128, 443], edge_status="FAIL")
    assert proc.returncode == 1
    assert checks["gateway_https_edge"]["status"] == "FAIL"
    assert checks["acl_least_privilege"]["status"] == "FAIL"
    assert "443" in checks["acl_least_privilege"]["detail"]


@pytest.mark.parametrize("port", [22, 80, 445, 548, 3129, 5000, 5900, 7000, 8080, 8766, 11434])
def test_any_other_open_port_fails_even_with_a_valid_gateway_edge(tmp_path, port):
    proc, checks, _ = run(tmp_path, [3128, 443, port], edge_status="PASS")
    assert proc.returncode == 1
    assert checks["acl_least_privilege"]["status"] == "FAIL"
    assert str(port) in checks["acl_least_privilege"]["detail"]
    assert "443" not in checks["acl_least_privilege"]["detail"].split(":", 1)[1].split()


def test_explicit_gateway_url_overrides_derived_name(tmp_path):
    url = "https://other.tail0000.ts.net/v1/triage"
    _, _, calls = run(tmp_path, [3128, 443], gateway_url=url)
    assert calls == [f"{url} {MAC_IP} 443"]


def test_refused_provider_route_is_reported_but_not_a_security_failure(tmp_path):
    proc, checks, _ = run(tmp_path, [3128], route_allow="")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert checks["arxiv"]["layer"] == "provider_route"
    assert checks["arxiv"]["status"] == "FAIL" and "SKIPPED" in checks["arxiv"]["detail"]
    assert checks["europepmc"]["status"] == "FAIL"
    assert "Research provider route(s) refused" in proc.stdout


def test_allowed_provider_routes_pass(tmp_path):
    _, checks, _ = run(tmp_path, [3128])
    assert checks["arxiv"]["status"] == "PASS" and checks["europepmc"]["status"] == "PASS"


FACET_HOSTS = ("api.datacite.org zenodo.org doaj.org api.uspto.gov www.federalregister.gov "
               "clinicaltrials.gov www.courtlistener.com")
FACET_IDS = ("facet_datacite", "facet_zenodo", "facet_doaj", "facet_uspto_odp", "facet_federalregister",
             "facet_clinicaltrials", "facet_courtlistener")


def test_facet_provider_routes_refused_are_reported_not_gating(tmp_path):
    proc, checks, _ = run(tmp_path, [3128])
    assert proc.returncode == 0, proc.stdout + proc.stderr
    for cid in FACET_IDS:
        assert checks[cid]["layer"] == "provider_route"
        assert checks[cid]["status"] == "FAIL"
        assert "facet search will report this provider as blocked" in checks[cid]["detail"]
    assert "SKIPPED" in checks["arxiv"]["detail"] or checks["arxiv"]["status"] == "PASS"


def test_facet_provider_routes_pass_when_squid_allows_them(tmp_path):
    proc, checks, _ = run(tmp_path, [3128], route_allow="export.arxiv.org www.ebi.ac.uk " + FACET_HOSTS)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert all(checks[cid]["status"] == "PASS" for cid in FACET_IDS)


def test_paused_patentsview_is_not_tested_never_pass(tmp_path):
    for n, allow in enumerate(("", "export.arxiv.org www.ebi.ac.uk " + FACET_HOSTS)):
        (tmp_path / str(n)).mkdir()
        proc, checks, _ = run(tmp_path / str(n), [3128], route_allow=allow)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        pv = checks["facet_patentsview"]
        assert pv["layer"] == "provider_route" and pv["status"] == "NOT_TESTED"
        assert "paused" in pv["detail"] and "2026-03-20" in pv["detail"]


def test_deny_suite_and_host_side_checks_are_unchanged(tmp_path):
    _, checks, _ = run(tmp_path, [3128])
    denies = [c for c in checks.values() if c["layer"] == "deny"]
    assert len(denies) == 17 and all(c["status"] == "PASS" for c in denies)
    assert checks["public_open_proxy_exposure"]["status"] == "NOT_TESTED"
    assert checks["dns_rebinding_allowlisted_name"]["status"] == "NOT_TESTED"


def test_logs_never_print_the_mac_hostname_or_proxy(tmp_path):
    proc, _, _ = run(tmp_path, [3128, 443])
    text = proc.stdout + proc.stderr
    assert MAC_DNS not in text and "tail0000" not in text and PROXY not in text
