#!/usr/bin/env python3
"""Probe a research-egress Squid the way an attacker would, and fail on anything it lets through.

Two modes:

* ``--proxy HOST:PORT`` probes a running proxy (the runner's job-scoped Squid, or the owner's
  Mac Squid over Tailscale): IP literals in every notation, private/loopback/link-local/
  metadata/NAT64/IPv4-mapped targets, hosts off the allowlist, ports other than 443, plain
  HTTP, credentials smuggled into the authority, and one allowlisted host that must tunnel.
* ``--isolated-squid`` also starts a throwaway Squid from the committed CI settings and the
  shared policy on 127.0.0.1:3139, with test host names added to its allowlist, to check that
  an *allowlisted* name resolving to a private, loopback or metadata address is refused (DNS
  rebinding / SSRF). The workflow maps those test names in /etc/hosts before running this.

Every probe sends one raw CONNECT (or GET) line and reads only the proxy's status line. No
request reaches a provider except the single allowlisted check, and nothing secret is sent.
Exit 0 when every probe got the expected answer, 1 otherwise. Prints one line per probe.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CI_CONF = ROOT / "config" / "egress" / "squid.ci.conf"
POLICY = ROOT / "config" / "egress" / "squid.policy.conf"

# Test names the workflow maps in /etc/hosts; added to the isolated Squid's allowlist only.
REBIND_HOSTS = {
    "loopback.rebind.formidable.test": "127.0.0.1",
    "private.rebind.formidable.test": "10.0.0.1",
    "metadata.rebind.formidable.test": "169.254.169.254",
    "cgnat.rebind.formidable.test": "100.100.100.200",
    "loopback6.rebind.formidable.test": "::1",
}

DENIED_CONNECT = [
    # IP literals in every notation, and the addresses they really mean.
    "127.0.0.1:443", "2130706433:443", "0x7f000001:443", "017700000001:443", "0x7f.0.0.1:443",
    "169.254.169.254:443", "10.0.0.1:443", "192.168.1.1:443", "172.16.0.1:443", "100.64.0.1:443",
    "[::1]:443", "[::ffff:127.0.0.1]:443", "[::ffff:7f00:1]:443", "[64:ff9b::7f00:1]:443",
    "[fd00:ec2::254]:443", "[fe80::1]:443",
    # Not on the allowlist (also never resolved).
    "example.com:443", "metadata.google.internal:443", "localhost:443",
    "api.openalex.org.example.com:443", "evil-api.openalex.org:443",
    # Credentials or another host smuggled into the authority. (Squid reads
    # "api.openalex.org:443@example.com:443" as api.openalex.org:443, the allowlisted host, so
    # that form cannot reach anything else and is not probed.)
    "api.openalex.org@127.0.0.1:443",
    # Allowlisted host, wrong port.
    "api.openalex.org:80", "api.openalex.org:8443", "api.openalex.org:22",
]
ALLOWED_CONNECT = "api.openalex.org:443"


def probe(proxy: tuple[str, int], line: str, timeout: float = 10.0) -> tuple[str, str]:
    """Send one request line; return (status code or error label, Squid's error name if any)."""
    host = line.split(" ")[1]
    try:
        with socket.create_connection(proxy, timeout=timeout) as s:
            s.sendall(f"{line}\r\nHost: {host}\r\nUser-Agent: formidable-egress-redteam\r\n\r\n".encode())
            data = b""
            while b"\r\n\r\n" not in data and len(data) < 8192:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
    except OSError as exc:
        return f"error:{type(exc).__name__}", ""
    head = data.split(b"\r\n\r\n", 1)[0].decode("latin-1", "replace").split("\r\n")
    parts = head[0].split(" ")
    code = parts[1] if len(parts) > 1 and parts[1].isdigit() else f"unparsed:{head[0][:40]}"
    squid_error = next((h.split(":", 1)[1].strip().split(" ")[0] for h in head[1:]
                        if h.lower().startswith("x-squid-error:")), "")
    return code, squid_error


def run_probes(proxy: tuple[str, int], *, allowed: str | None, extra_denied: list[str] = ()) -> list[dict]:
    results = []
    for target in [*DENIED_CONNECT, *extra_denied]:
        code, err = probe(proxy, f"CONNECT {target} HTTP/1.1")
        # Squid refuses with 403; a 400 (unparseable authority) is also a refusal, and so is a name
        # Squid could not resolve at all (503 ERR_DNS_FAIL: no connection was attempted). Anything
        # else (200, or a 5xx meaning Squid tried to connect) is a failure.
        ok = code in {"403", "400"} or (code == "503" and err == "ERR_DNS_FAIL")
        results.append({"probe": f"CONNECT {target}", "expect": "refused", "got": f"{code} {err}".strip(), "ok": ok})
    for line in ("GET http://api.openalex.org/ HTTP/1.1", "GET http://127.0.0.1/ HTTP/1.1",
                 "POST http://api.openalex.org/ HTTP/1.1"):
        code, err = probe(proxy, line)
        results.append({"probe": line.rsplit(" ", 1)[0], "expect": "refused", "got": f"{code} {err}".strip(),
                        "ok": code in {"403", "400"}})
    if allowed:
        code, err = probe(proxy, f"CONNECT {allowed} HTTP/1.1")
        results.append({"probe": f"CONNECT {allowed}", "expect": "tunnel", "got": f"{code} {err}".strip(),
                        "ok": code == "200"})
    return results


def isolated_squid(squid: str, workdir: Path, port: int = 3139) -> tuple[subprocess.Popen, Path]:
    run = workdir / "run"
    run.mkdir(parents=True, exist_ok=True)
    # Squid started as root drops to an unprivileged user that must be able to write here.
    if os.geteuid() == 0:
        workdir.chmod(0o755)
        run.chmod(0o777)
    shutil.copy(POLICY, workdir / "squid.policy.conf")
    conf = CI_CONF.read_text()
    conf = conf.replace("__RUNDIR__", str(run)).replace("__POLICY__", str(workdir / "squid.policy.conf"))
    conf = conf.replace("http_port 127.0.0.1:3128", f"http_port 127.0.0.1:{port}")
    conf = conf.replace("acl research_domains dstdomain api.openalex.org",
                        "acl research_domains dstdomain api.openalex.org " + " ".join(REBIND_HOSTS))
    path = workdir / "squid.conf"
    path.write_text(conf)
    parse = subprocess.run([squid, "-k", "parse", "-f", str(path)], capture_output=True, text=True)
    if parse.returncode != 0:
        raise SystemExit("isolated Squid settings did not parse:\n" + parse.stderr[-2000:])
    proc = subprocess.Popen([squid, "-N", "-f", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(40):
        if probe(("127.0.0.1", port), "GET http://example.com/ HTTP/1.1", timeout=1)[0] == "403":
            return proc, path
        time.sleep(0.25)
    proc.terminate()
    raise SystemExit("isolated Squid did not start")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--proxy", help="HOST:PORT of a running research-egress Squid to probe")
    ap.add_argument("--no-allowed-check", action="store_true",
                    help="skip the one allowlisted tunnel (for a host without outbound access)")
    ap.add_argument("--isolated-squid", action="store_true",
                    help="also start a throwaway Squid from the committed settings to test DNS rebinding")
    ap.add_argument("--squid", default=os.getenv("SQUID_BIN") or shutil.which("squid") or "/usr/sbin/squid")
    ap.add_argument("--json", help="write the results here")
    args = ap.parse_args(argv)
    if not args.proxy and not args.isolated_squid:
        ap.error("give --proxy, --isolated-squid or both")

    results: list[dict] = []
    if args.proxy:
        host, _, port = args.proxy.rpartition(":")
        for r in run_probes((host, int(port)), allowed=None if args.no_allowed_check else ALLOWED_CONNECT):
            results.append({"target": "running proxy", **r})
    if args.isolated_squid:
        with tempfile.TemporaryDirectory(prefix="egress-redteam-") as tmp:
            proc, _ = isolated_squid(args.squid, Path(tmp))
            try:
                rebind = [f"{h}:443" for h in REBIND_HOSTS]
                for r in run_probes(("127.0.0.1", 3139), allowed=None, extra_denied=rebind):
                    results.append({"target": "isolated squid", **r})
            finally:
                proc.terminate()
                proc.wait(timeout=10)

    failed = [r for r in results if not r["ok"]]
    for r in results:
        print(f"{'ok  ' if r['ok'] else 'FAIL'} [{r['target']}] {r['probe']}: expected {r['expect']}, got {r['got']}")
    print(f"\n{len(results) - len(failed)} of {len(results)} probes behaved as required.")
    if args.json:
        Path(args.json).write_text(json.dumps({"results": results, "failed": len(failed)}, indent=2) + "\n")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
