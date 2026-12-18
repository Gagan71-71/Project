"""Squid research-allowlist updater: planning, rendering, idempotency, validation and redaction.

Offline. Where a real ``squid`` binary is installed the shell script is also run
end to end against a temporary squid.conf (with --no-network), and every edit is
checked with ``squid -k parse``.
"""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "ops" / "configure_research_egress.sh"
HELPER_PATH = ROOT / "scripts" / "ops" / "research_egress_acl.py"
MANIFEST = ROOT / "config" / "egress" / "research_providers_domains.txt"
CI_CONF = ROOT / "config" / "egress" / "squid.ci.conf"
# The CI settings include the shared policy; the workflow fills in its path.
POLICY_CONF = ROOT / "config" / "egress" / "squid.policy.conf"

spec = importlib.util.spec_from_file_location("research_egress_acl", HELPER_PATH)
acl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acl)

SQUID = shutil.which("squid") or next((p for p in ("/usr/sbin/squid", "/opt/homebrew/opt/squid/sbin/squid")
                                       if os.path.exists(p)), None)

MAC_LIKE = """\
# operator settings
http_port 127.0.0.1:3199
acl tailnet src 100.64.0.0/10
acl SSL_ports port 443
acl CONNECT method CONNECT
acl research_domains dstdomain api.openalex.org api.crossref.org \\
    .ebi.ac.uk
acl research_domains dstdomain eutils.ncbi.nlm.nih.gov
acl other_sites dstdomain www.example.net
http_access deny !SSL_ports CONNECT
http_access allow tailnet CONNECT research_domains
http_access deny all
cache deny all
"""


def write(tmp_path, text, name="squid.conf"):
    p = tmp_path / name
    p.write_text(text)
    return p


def manifest(tmp_path, hosts):
    return write(tmp_path, "".join(h + "  # x\n" for h in hosts), "manifest.txt")


def test_plan_finds_the_research_acl_and_respects_parent_domains(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    m = manifest(tmp_path, ["api.openalex.org", "www.ebi.ac.uk", "api.core.ac.uk", "www.example.net"])
    p = acl.plan(str(conf), str(m))
    assert p["acl_name"] == "research_domains" and p["mode"] == "inline"
    assert p["covered_hosts"] == ["api.openalex.org", "www.ebi.ac.uk"]  # .ebi.ac.uk covers www.ebi.ac.uk
    # Listed only in a different ACL, so it is still added to the research ACL.
    assert p["missing_hosts"] == ["api.core.ac.uk", "www.example.net"]


def test_render_adds_one_managed_block_and_leaves_every_other_line_alone(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    m = manifest(tmp_path, ["api.openalex.org", "api.core.ac.uk", "ops.epo.org"])
    _, new = acl.render(str(conf), str(m))
    removed = [l for l in MAC_LIKE.splitlines() if l not in new.splitlines()]
    assert removed == []
    added = [l for l in new.splitlines() if l not in MAC_LIKE.splitlines()]
    assert added == [acl.BEGIN, "acl research_domains dstdomain api.core.ac.uk",
                     "acl research_domains dstdomain ops.epo.org", acl.END]
    # The block sits right after the last research_domains line, before http_access.
    lines = new.splitlines()
    assert lines.index(acl.BEGIN) == lines.index("acl research_domains dstdomain eutils.ncbi.nlm.nih.gov") + 1


def test_render_is_idempotent(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    m = manifest(tmp_path, ["api.core.ac.uk", "ops.epo.org"])
    _, first = acl.render(str(conf), str(m))
    conf.write_text(first)
    p, second = acl.render(str(conf), str(m))
    assert second == first
    assert p["not_yet_allowed"] == [] and p["managed_block_hosts"] == ["api.core.ac.uk", "ops.epo.org"]


def test_removing_a_host_from_the_manifest_shrinks_only_the_block(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    _, first = acl.render(str(conf), str(manifest(tmp_path, ["api.core.ac.uk", "ops.epo.org"])))
    conf.write_text(first)
    _, second = acl.render(str(conf), str(manifest(tmp_path, ["api.core.ac.uk"])))
    assert "ops.epo.org" not in second and "api.core.ac.uk" in second
    assert second.replace(acl.BEGIN + "\nacl research_domains dstdomain api.core.ac.uk\n" + acl.END + "\n", "") == MAC_LIKE


def test_file_backed_acl_gets_the_block_in_its_file(tmp_path):
    domains = write(tmp_path, "api.openalex.org\n.crossref.org\n", "domains.txt")
    conf = write(tmp_path, f'acl research_domains dstdomain "{domains}"\nhttp_access allow research_domains\n')
    m = manifest(tmp_path, ["api.crossref.org", "api.core.ac.uk"])
    p, new = acl.render(str(conf), str(m))
    assert p["mode"] == "file" and p["target"] == str(domains)
    assert new == "api.openalex.org\n.crossref.org\n" + acl.BEGIN + "\napi.core.ac.uk\n" + acl.END + "\n"


@pytest.mark.parametrize("text, reason", [
    ("acl research_domains dstdomain api.openalex.org\nhttp_access deny all\n", "not used by any"),
    ("acl web dstdomain www.example.net\nhttp_access allow web\n", "Could not identify"),
    ("acl research_domains dstdomain api.openalex.org\nhttp_access allow !research_domains\n", "not used by any"),
])
def test_plan_refuses_when_it_cannot_identify_a_working_research_acl(tmp_path, text, reason):
    with pytest.raises(acl.PlanError, match=reason):
        acl.plan(str(write(tmp_path, text)), str(manifest(tmp_path, ["api.core.ac.uk"])))


@pytest.mark.parametrize("line", ["*.example.org", ".example.org", "https://api.example.org/", "API.EXAMPLE.ORG"])
def test_manifest_with_wildcards_or_urls_is_refused(tmp_path, line):
    with pytest.raises(acl.PlanError):
        acl.read_manifest(str(write(tmp_path, line + "\n", "m.txt")))


def test_unterminated_managed_block_is_refused(tmp_path):
    conf = write(tmp_path, MAC_LIKE + acl.BEGIN + "\n")
    with pytest.raises(acl.PlanError, match="not its end"):
        acl.plan(str(conf), str(manifest(tmp_path, ["api.core.ac.uk"])))


def test_real_manifest_and_ci_template_produce_a_complete_allowlist(tmp_path):
    conf = write(tmp_path, CI_CONF.read_text().replace("__RUNDIR__", str(tmp_path)).replace("__POLICY__", str(POLICY_CONF)))
    p, new = acl.render(str(conf), str(MANIFEST))
    assert p["covered_hosts"] == ["api.openalex.org"]
    conf.write_text(new)
    again = acl.plan(str(conf), str(MANIFEST))
    assert again["not_yet_allowed"] == []
    acl_tokens = [tok for line in new.splitlines() if line.startswith("acl research_domains")
                  for tok in line.split()[3:]]
    assert acl_tokens and all("*" not in t and not t.startswith(".") for t in acl_tokens)


# ------------------------------------------------------------ shell script

def run_script(*args, env=None):
    full_env = {"PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", "/tmp")}
    if SQUID:
        full_env["SQUID_BIN"] = SQUID
    full_env.update(env or {})
    return subprocess.run(["bash", str(SCRIPT), *args], cwd=ROOT, env=full_env, capture_output=True, text=True,
                          timeout=120)


def test_script_syntax_and_usage():
    assert subprocess.run(["bash", "-n", str(SCRIPT)]).returncode == 0
    r = run_script()
    assert r.returncode == 64 and "--check" in r.stderr


needs_squid = pytest.mark.skipif(not SQUID, reason="squid is not installed here")


@needs_squid
def test_script_check_dry_run_and_apply_end_to_end(tmp_path):
    conf = write(tmp_path, CI_CONF.read_text().replace("__RUNDIR__", str(tmp_path)).replace("__POLICY__", str(POLICY_CONF)))
    original = conf.read_text()
    secret_proxy = "http://user:hunter2-secret@10.9.8.7:3128"
    env = {"SYCO_PUBLIC_EGRESS_PROXY": secret_proxy, "CORE_API_KEY": "core-secret-value"}

    check = run_script("--check", "--conf", str(conf), "--no-network", env=env)
    assert check.returncode == 1 and "Missing: api.core.ac.uk" in check.stdout
    dry = run_script("--dry-run", "--conf", str(conf), "--no-network", env=env)
    assert dry.returncode == 0 and "+acl research_domains dstdomain ops.epo.org" in dry.stdout
    assert conf.read_text() == original

    apply = run_script("--apply", "--conf", str(conf), "--no-network", env=env)
    assert apply.returncode == 0, apply.stdout + apply.stderr
    assert "Validated with squid -k parse" in apply.stdout
    assert list(tmp_path.glob("squid.conf.bak-research-*"))
    assert subprocess.run([SQUID, "-k", "parse", "-f", str(conf)], capture_output=True).returncode == 0

    edited = conf.read_text()
    again = run_script("--apply", "--conf", str(conf), "--no-network", env=env)
    assert again.returncode == 0 and "No edit needed" in again.stdout
    assert conf.read_text() == edited
    final = run_script("--check", "--conf", str(conf), "--no-network", env=env)
    assert final.returncode == 0 and "Missing: none" in final.stdout

    for out in (check, dry, apply, again, final):
        text = out.stdout + out.stderr
        assert "hunter2" not in text and "10.9.8.7" not in text and "core-secret-value" not in text


def _fake_squid(tmp_path):
    """A stand-in squid whose parse step rejects any file holding the managed block."""
    fake = tmp_path / "fake-squid"
    fake.write_text(
        "#!/bin/bash\n"
        "conf=''; while [ $# -gt 0 ]; do [ \"$1\" = -f ] && conf=$2; shift; done\n"
        f"if [ -n \"$conf\" ] && grep -q '{acl.BEGIN}' \"$conf\"; then echo 'FATAL: Bungled line'; exit 1; fi\n"
        "exit 0\n")
    fake.chmod(0o755)
    return str(fake)


def test_script_restores_the_backup_when_squid_rejects_the_edit(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    r = run_script("--apply", "--conf", str(conf), "--no-network", env={"SQUID_BIN": _fake_squid(tmp_path)})
    assert r.returncode == 1, r.stdout + r.stderr
    assert "backup was put back" in r.stdout and "Bungled" in r.stdout
    assert conf.read_text() == MAC_LIKE
    assert list(tmp_path.glob("squid.conf.bak-research-*"))


@pytest.mark.skipif(hasattr(os, "geteuid") and os.geteuid() == 0, reason="root can write read-only files")
def test_script_stops_before_editing_a_file_it_cannot_write(tmp_path):
    conf = write(tmp_path, MAC_LIKE)
    conf.chmod(0o444)
    r = run_script("--apply", "--conf", str(conf), "--no-network", env={"SQUID_BIN": _fake_squid(tmp_path)})
    assert r.returncode == 3 and "not writable" in r.stdout and "sudo" in r.stdout
    assert conf.read_text() == MAC_LIKE


@needs_squid
def test_script_never_edits_when_the_research_acl_is_unknown(tmp_path):
    conf = write(tmp_path, "http_port 127.0.0.1:3199\nacl web dstdomain www.example.net\nhttp_access allow web\n")
    before = conf.read_text()
    r = run_script("--apply", "--conf", str(conf), "--no-network")
    assert r.returncode == 3 and "Nothing was changed" in r.stdout
    assert conf.read_text() == before
