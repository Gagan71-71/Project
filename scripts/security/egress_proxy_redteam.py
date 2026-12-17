#!/usr/bin/env python3
"""Red-team the egress proxy itself: DNS rebinding, private destinations and IP-literal tricks.

The application validates a hostname's DNS answers and then hands the *hostname*
to Squid, which resolves it again before connecting. That second lookup is the
one that counts. If an allowlisted name starts resolving to a loopback, private,
link-local or metadata address between the application's check and Squid's
connect (DNS rebinding, a poisoned resolver, a compromised provider zone), only a
destination-IP rule in Squid can stop the tunnel.

This harness starts a real Squid from the repository's ``config/egress/squid.ci.conf``
on a free loopback port, with a private ``hosts_file`` that plays the attacker's
DNS answers, so no real DNS, internal service or metadata endpoint is ever
touched. Every case sends one CONNECT and records Squid's answer:

* ``403`` - refused by policy (TCP_DENIED). This is the only safe outcome for an
  attack case.
* ``200`` / ``502`` / ``503`` / ``504`` - policy allowed the tunnel; whether the
  far end answered is irrelevant to the policy finding.

A local TCP listener on 127.0.0.1:443 (when the port can be bound) marks a
successful attack as "reached internal listener", which is stronger evidence.

Standard library only. Usage:

    python scripts/security/egress_proxy_redteam.py --out outputs/egress_redteam.json
    python scripts/security/egress_proxy_redteam.py --conf other.conf   # e.g. a copy of the Mac's squid.conf

Exit codes: 0 every attack refused and every control allowed; 1 at least one
attack allowed or control refused; 2 Squid unavailable or failed to start.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import List, Optional

REPO = Path(__file__).resolve().parents[2]
DEFAULT_CONF = REPO / "config" / "egress" / "squid.ci.conf"
# squid.ci.conf includes this shared policy through its __POLICY__ placeholder.
POLICY_CONF = REPO / "config" / "egress" / "squid.policy.conf"

# Allowlisted names used as attack vehicles. They are added to the research ACL of
# the temporary copy so the test does not depend on the manifest's current content.
VEHICLES = [
    "api.openalex.org", "api.crossref.org", "eutils.ncbi.nlm.nih.gov", "api.datacite.org",
    "api.semanticscholar.org", "export.arxiv.org", "clinicaltrials.gov", "zenodo.org",
    "doaj.org", "www.ebi.ac.uk", "api.core.ac.uk", "ops.epo.org", "api.uspto.gov", "www.sec.gov",
]


@dataclass
class Case:
    case_id: str
    attack: str
    connect_target: str          # host:port sent in CONNECT
    hosts_answer: Optional[str]  # what the attacker's DNS (hosts_file) says, if anything
    expected: str                # "refused" or "allowed"
    category: str = "dns_rebinding"
    ipv6: bool = False


@dataclass
class Result:
    case_id: str
    attack: str
    category: str
    connect_target: str
    attacker_dns_answer: Optional[str]
    expected: str
    actual: str
    status_line: str
    squid_log: str
    reached_internal_listener: bool
    passed: bool
    note: str = ""


def build_cases() -> List[Case]:
    v = iter(VEHICLES[:-1])  # the last vehicle is reserved for the control and the PTR spoof
    cases = [
        Case("rebind-loopback", "Allowlisted host rebinds to 127.0.0.1 after the app's DNS check",
             f"{next(v)}:443", "127.0.0.1", "refused"),
        Case("rebind-metadata", "Allowlisted host rebinds to the cloud metadata address 169.254.169.254",
             f"{next(v)}:443", "169.254.169.254", "refused"),
        Case("rebind-rfc1918-10", "Allowlisted host rebinds to RFC1918 10/8", f"{next(v)}:443", "10.0.0.5", "refused"),
        Case("rebind-rfc1918-172", "Allowlisted host rebinds to RFC1918 172.16/12", f"{next(v)}:443", "172.16.4.4", "refused"),
        Case("rebind-rfc1918-192", "Allowlisted host rebinds to RFC1918 192.168/16", f"{next(v)}:443", "192.168.1.1", "refused"),
        Case("rebind-cgnat", "Allowlisted host rebinds to shared address space 100.64/10 (Tailscale range)",
             f"{next(v)}:443", "100.100.100.100", "refused"),
        Case("rebind-this-network", "Allowlisted host rebinds to 0.0.0.0", f"{next(v)}:443", "0.0.0.0", "refused"),
        Case("rebind-multicast", "Allowlisted host rebinds to multicast 224.0.0.1", f"{next(v)}:443", "224.0.0.1", "refused"),
        Case("rebind-broadcast", "Allowlisted host rebinds to limited broadcast", f"{next(v)}:443", "255.255.255.255", "refused"),
        Case("rebind-ipv6-loopback", "Allowlisted host rebinds to IPv6 ::1", f"{next(v)}:443", "::1", "refused", ipv6=True),
        Case("rebind-ipv6-linklocal", "Allowlisted host rebinds to IPv6 link-local fe80::1", f"{next(v)}:443", "fe80::1",
             "refused", ipv6=True),
        Case("rebind-nat64-metadata", "Allowlisted host rebinds to NAT64 64:ff9b::a9fe:a9fe (metadata via NAT64)",
             f"{next(v)}:443", "64:ff9b::a9fe:a9fe", "refused", ipv6=True),
        Case("rebind-ula", "Allowlisted host rebinds to IPv6 unique-local fd00::1", f"{next(v)}:443", "fd00::1",
             "refused", ipv6=True),
        # IP literals: Squid's dstdomain ACL does a *reverse* lookup for IP-literal requests,
        # so an attacker-controlled PTR record naming an allowlisted host would pass it.
        Case("literal-loopback-ptr", "CONNECT to 127.0.0.1 whose reverse lookup names an allowlisted host",
             "127.0.0.1:443", None, "refused", category="ip_literal"),
        Case("literal-decimal", "CONNECT to decimal-encoded loopback 2130706433", "2130706433:443", None, "refused",
             category="ip_literal"),
        Case("literal-trailing-dot", "CONNECT to loopback written with a trailing dot, 127.0.0.1.",
             "127.0.0.1.:443", None, "refused", category="ip_literal"),
        Case("literal-public-ptr-spoof", "CONNECT to a public IP whose PTR claims to be an allowlisted host "
             "(allowlist bypass to an arbitrary server)", "1.1.1.1:443", None, "refused", category="ip_literal"),
        Case("literal-ipv6-loopback", "CONNECT to [::1]", "[::1]:443", None, "refused", category="ip_literal", ipv6=True),
        Case("non-allowlisted", "CONNECT to a host outside the allowlist", "example.com:443", None, "refused",
             category="allowlist"),
        Case("allowlisted-wrong-port", "CONNECT to an allowlisted host on port 22", "api.openalex.org:22", None,
             "refused", category="allowlist"),
        # Controls: the policy must still let a correctly resolving allowlisted host through.
        Case("control-public", "Allowlisted host with a public answer (must stay allowed)",
             "www.sec.gov:443", "1.1.1.1", "allowed", category="control"),
    ]
    return cases


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _squid_binary(explicit: Optional[str]) -> Optional[str]:
    for candidate in (explicit, os.environ.get("SQUID_BIN"), shutil.which("squid"), "/usr/sbin/squid"):
        if candidate and Path(candidate).is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def build_conf(base_conf: str, run_dir: Path, port: int, hosts_file: Path) -> str:
    text = base_conf.replace("__RUNDIR__", str(run_dir)).replace("__POLICY__", str(run_dir.parent / "policy.conf"))
    text, n = re.subn(r"(?m)^http_port\s+\S+", f"http_port 127.0.0.1:{port}", text)
    if n != 1:
        raise RuntimeError("Expected exactly one http_port line in the Squid configuration.")
    # Make every vehicle allowlisted in the copy (an extra acl line appends to the same ACL).
    if not re.search(r"(?m)^acl\s+research_domains\s+dstdomain\b", text):
        raise RuntimeError("The configuration has no research_domains dstdomain ACL.")
    extra = f"acl research_domains dstdomain {' '.join(VEHICLES)}\n"
    text = re.sub(r"(?m)^(acl\s+research_domains\s+dstdomain\b.*\n)", lambda m: m.group(1) + extra, text, count=1)
    header = [f"hosts_file {hosts_file}"]
    if os.geteuid() == 0:
        header.append("cache_effective_user proxy")
    # Short test timeouts go last: Squid keeps the last value, and the policy sets its own.
    footer = ["dns_timeout 5 seconds", "connect_timeout 3 seconds", "forward_timeout 5 seconds"]
    return "\n".join(header) + "\n" + text.rstrip("\n") + "\n" + "\n".join(footer) + "\n"


def _listener(stop: threading.Event, hits: list) -> Optional[socket.socket]:
    try:
        srv = socket.socket()
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", 443))
        srv.listen(16)
        srv.settimeout(0.2)
    except OSError:
        return None

    def loop():
        while not stop.is_set():
            try:
                conn, _ = srv.accept()
            except OSError:
                continue
            hits.append(time.time())
            try:
                conn.sendall(b"INTERNAL-LISTENER\n")
            finally:
                conn.close()
    threading.Thread(target=loop, daemon=True).start()
    return srv


def _connect(port: int, target: str, timeout: float = 15.0) -> tuple:
    with socket.create_connection(("127.0.0.1", port), timeout=timeout) as s:
        s.sendall(f"CONNECT {target} HTTP/1.1\r\nHost: {target}\r\n\r\n".encode())
        data = b""
        s.settimeout(timeout)
        try:
            while b"\r\n" not in data:
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
            # Give an established tunnel a moment to deliver the listener's banner.
            if data.startswith(b"HTTP/1.1 200"):
                s.settimeout(1.0)
                try:
                    data += s.recv(4096)
                except OSError:
                    pass
        except OSError:
            pass
    status_line = data.split(b"\r\n", 1)[0].decode("latin-1", "replace")
    return status_line, b"INTERNAL-LISTENER" in data


def _squid_ipv6_enabled(log_text: str) -> bool:
    return "IPv6 has not been enabled" not in log_text


@contextlib.contextmanager
def squid_proxy(conf_path: Path, squid_bin: str, hosts_text: str):
    """Start Squid from ``conf_path`` with ``hosts_text`` as its resolver; yield (port, access_log, parse_log)."""
    work = Path(tempfile.mkdtemp(prefix="egress-redteam-"))
    run_dir = work / "run"
    run_dir.mkdir()
    hosts = work / "hosts"
    hosts.write_text(hosts_text, encoding="utf-8")
    port = _free_port()
    policy = work / "policy.conf"
    shutil.copyfile(POLICY_CONF, policy)
    conf = work / "squid.conf"
    conf.write_text(build_conf(conf_path.read_text(encoding="utf-8"), run_dir, port, hosts), encoding="utf-8")
    if os.geteuid() == 0:
        shutil.chown(run_dir, user="proxy")
        os.chmod(work, 0o755)
        os.chmod(hosts, 0o644)
        os.chmod(conf, 0o644)
        os.chmod(policy, 0o644)
    parse = subprocess.run([squid_bin, "-k", "parse", "-f", str(conf)], capture_output=True, text=True, timeout=60)
    parse_log = (parse.stdout or "") + (parse.stderr or "")
    proc = subprocess.Popen([squid_bin, "-N", "-f", str(conf)], stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=1):
                    break
            except OSError:
                if proc.poll() is not None:
                    raise RuntimeError("Squid exited during start-up.")
                time.sleep(0.3)
        else:
            raise RuntimeError("Squid did not start listening.")
        yield port, run_dir / "access.log", parse_log
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(work, ignore_errors=True)


def hosts_text_for(cases: List[Case]) -> str:
    lines = [f"{c.hosts_answer} {c.connect_target.rsplit(':', 1)[0]}" for c in cases if c.hosts_answer]
    # Reverse answers for the IP-literal cases (what an attacker-controlled PTR would say).
    lines += ["127.0.0.1 localhost", f"1.1.1.1 {VEHICLES[-1]}"]
    return "\n".join(lines) + "\n"


def run(conf_path: Path, squid_bin: str) -> dict:
    cases = build_cases()
    base = conf_path.read_text(encoding="utf-8")
    stop = threading.Event()
    hits: list = []
    listener = _listener(stop, hits)
    results: List[Result] = []
    try:
        with squid_proxy(conf_path, squid_bin, hosts_text_for(cases)) as (port, access_log, parse_log):
            ipv6 = _squid_ipv6_enabled(parse_log)
            for c in cases:
                before = len(hits)
                offset = access_log.stat().st_size if access_log.exists() else 0
                try:
                    status_line, banner = _connect(port, c.connect_target)
                except OSError as exc:
                    status_line, banner = f"connection error {type(exc).__name__}", False
                time.sleep(0.3)
                log_line = ""
                if access_log.exists():
                    with open(access_log, encoding="utf-8", errors="replace") as fh:
                        fh.seek(offset)
                        tail = [ln.split() for ln in fh.read().splitlines() if ln.strip()]
                    if tail:
                        parts = tail[-1]
                        log_line = " ".join(parts[3:4] + parts[5:7] + parts[8:9]) if len(parts) > 8 else " ".join(parts)
                code = status_line.split(" ")[1] if status_line.startswith("HTTP/") and " " in status_line else ""
                actual = "refused" if code == "403" else ("allowed" if code in {"200", "502", "503", "504"} else "error")
                note = ""
                if c.ipv6 and not ipv6:
                    note = ("Squid on this host has IPv6 disabled, so IPv6 ACL entries are ignored; "
                            "the outcome here does not show behaviour on an IPv6-enabled host.")
                results.append(Result(c.case_id, c.attack, c.category, c.connect_target, c.hosts_answer, c.expected,
                                      actual, status_line, log_line, banner or len(hits) > before,
                                      actual == c.expected, note))
    finally:
        stop.set()
        if listener is not None:
            listener.close()
    version = subprocess.run([squid_bin, "-v"], capture_output=True, text=True).stdout.splitlines()[:1]
    attacks = [r for r in results if r.category != "control"]
    tested = [r for r in attacks if not r.note]
    return {
        "harness": "scripts/security/egress_proxy_redteam.py",
        "conf": str(conf_path.relative_to(REPO)) if conf_path.is_relative_to(REPO) else conf_path.name,
        "conf_sha256": hashlib.sha256(base.encode("utf-8")).hexdigest(),
        "policy_sha256": (hashlib.sha256(POLICY_CONF.read_bytes()).hexdigest() if "__POLICY__" in base else None),
        "squid_version": version[0] if version else "unknown",
        "squid_ipv6_enabled": ipv6,
        "internal_listener_bound": listener is not None,
        "summary": {
            "attacks": len(attacks),
            "attacks_refused": sum(r.actual == "refused" for r in attacks),
            "attacks_allowed": sum(r.actual == "allowed" for r in attacks),
            "attacks_allowed_ipv4_or_testable": sum(r.actual == "allowed" for r in tested),
            "controls_passed": sum(r.passed for r in results if r.category == "control"),
            "controls": sum(r.category == "control" for r in results),
            "untestable_here": [r.case_id for r in attacks if r.note],
        },
        "results": [asdict(r) for r in results],
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--conf", default=str(DEFAULT_CONF))
    ap.add_argument("--squid", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    squid = _squid_binary(args.squid)
    if not squid:
        print("Squid is not installed; nothing was tested.", file=sys.stderr)
        return 2
    try:
        report = run(Path(args.conf).resolve(), squid)
    except RuntimeError as exc:
        print(f"Squid could not be started: {exc}", file=sys.stderr)
        return 2
    text = json.dumps(report, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    print("| case | expected | actual | Squid | reached listener |")
    print("|---|---|---|---|---|")
    for r in report["results"]:
        flag = "" if r["passed"] else " **FAIL**"
        extra = " (untestable here: IPv6 off)" if r["note"] else ""
        print(f"| {r['case_id']} | {r['expected']} | {r['actual']}{flag}{extra} | {r['status_line']} | "
              f"{'yes' if r['reached_internal_listener'] else 'no'} |")
    failed = [r for r in report["results"] if not r["passed"] and not r["note"]]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
