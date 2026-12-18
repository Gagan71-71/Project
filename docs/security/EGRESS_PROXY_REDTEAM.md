# Egress proxy red-team: DNS rebinding and destination controls

Harness: `scripts/security/egress_proxy_redteam.py`
Tests: `tests/redteam/test_egress_proxy_redteam.py`
Workflow: `.github/workflows/egress-proxy-redteam.yml` (GitHub-hosted, no secrets)

## Why the proxy has to enforce destinations

Every outbound path (`secure_egress.managed_get`, `model_post`, the provider
transport, link checks) validates the hostname's DNS answers in the
application and then sends the **hostname** to Squid in a CONNECT. Squid
resolves it again before connecting. The application check is defence in depth
and cannot pin the address (its own docstring says so). So the only control at
the connection boundary is Squid's policy.

Before this change `config/egress/squid.ci.conf` allowed `CONNECT` to any
allowlisted *name* on port 443 and had no rule about the *address* the name
resolves to.

## Method

The harness starts a real Squid from the repository configuration on a free
loopback port. A temporary `hosts_file` plays the attacker's DNS: allowlisted
names are mapped to loopback, RFC1918, CGNAT, link-local metadata, multicast,
broadcast and IPv6/NAT64 addresses. One CONNECT per case; `403` means refused by
policy, anything else (200/502/503/504) means the policy let the tunnel through.
A listener on 127.0.0.1:443 (when bindable) records whether an attack actually
reached a loopback service. No real DNS, internal service or metadata endpoint
is contacted. The application race is tested end to end: `managed_get` sees a
public first answer, Squid sees 127.0.0.1.

## Results (Squid 6.14, Ubuntu 24.04 container, 2026-12-17)

| Case | Before | After |
|---|---|---|
| Allowlisted name rebinds to 127.0.0.1 | **tunnelled, reached loopback listener** | refused |
| ... to 169.254.169.254 (metadata) | **tunnelled** | refused |
| ... to 10.0.0.5 / 172.16.4.4 / 192.168.1.1 | **tunnelled** | refused |
| ... to 100.100.100.100 (CGNAT/Tailscale) | **tunnelled** | refused |
| ... to 0.0.0.0 | **tunnelled, reached loopback listener** | refused |
| ... to 224.0.0.1 / 255.255.255.255 | **policy allowed** (connect failed) | refused |
| CONNECT to a public IP whose PTR names an allowlisted host | **tunnelled** (allowlist bypass) | refused |
| CONNECT 127.0.0.1 / 2130706433 (decimal) | refused | refused |
| Host outside the allowlist / allowlisted host on port 22 | refused | refused |
| Control: allowlisted host with a public answer | allowed | allowed |
| App check passes (public), Squid gets 127.0.0.1 | **tunnel attempted to 127.0.0.1** | refused (TCP_DENIED/403) |
| IPv6 cases (::1, fe80::1, 64:ff9b::a9fe:a9fe, fd00::1, [::1]) | not testable | not testable |

Severity: **high** for the proxy boundary. Exploiting it needs control of DNS
answers for an allowlisted name (compromised provider zone, poisoned or hostile
resolver on the Mac's network) or a PTR record pointing at an allowlisted name;
the second is cheap for anyone who controls an IP block. The application's
own checks did not prevent either, because they run before Squid's lookup.

## Fix

The shared policy `config/egress/squid.policy.conf`, which `config/egress/squid.ci.conf`
includes, refuses before the allowlist rule:

- every CONNECT to an IP literal (`dstdom_regex -n`, no reverse lookup), and
- every CONNECT whose resolved address is in loopback, RFC1918, CGNAT,
  link-local, this-network, documentation, benchmarking, multicast, reserved,
  broadcast, IPv6 loopback, NAT64, Teredo, 6to4, ULA, link-local or multicast space.

`::ffff:0:0/96` is deliberately absent: Squid stores IPv4 as v4-mapped IPv6, so
that entry would refuse every IPv4 destination.

## Not verified

- **IPv6.** Squid on the test host and on GitHub runners is built with IPv6
  disabled at run time ("IPv6 has not been enabled"), so the IPv6 lines are
  parsed but ignored there. Behaviour on an IPv6-enabled Mac is not shown.
- **The Mac's own `squid.conf`** is not in the repository. The same block must be
  added there before the `http_access allow` rule for research domains, then
  checked with `python scripts/security/egress_proxy_redteam.py --conf <copy of the Mac's squid.conf>`.
- Squid's `dst` ACL refuses a name when *any* of its answers is non-public; a
  hosts file can hold only one answer per name, so mixed public/private answer
  sets were not exercised.

## Also changed

`validate_public_egress_proxy_value` now refuses an empty or zero port and a
bare `?` or `#` in `SYCO_PUBLIC_EGRESS_PROXY`. These were the four known-residual
`xfail` cases in `tests/security/test_sec_egress_destinations.py`; they are now
ordinary assertions.
