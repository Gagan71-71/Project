"""Static guard: the secure egress transport stays the only outbound HTTP path in the package.

A new module that calls ``requests.get`` or ``urlopen`` directly would bypass the
proxy requirement, the public-address checks, the redirect policy and the size
cap. This test fails until such code is routed through ``secure_egress``.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "src" / "sycophancy_search"
# Modules allowed to hold a requests.Session; each one enforces the egress policy itself.
APPROVED_TRANSPORTS = {"secure_egress.py", "providers.py", "link_validation.py", "browser_compatibility.py",
                       # Loopback-only local claim verifier: refuses every non-loopback host, ignores
                       # proxy settings and follows no redirects (tests/claims/test_local_claim_verifier.py).
                       "local_claim_verifier.py"}
NETWORK_CALLS = {
    ("requests", "get"), ("requests", "post"), ("requests", "put"), ("requests", "patch"),
    ("requests", "delete"), ("requests", "head"), ("requests", "request"), ("requests", "Session"),
    ("urllib.request", "urlopen"), ("request", "urlopen"), ("http.client", "HTTPSConnection"),
    ("http.client", "HTTPConnection"), ("socket", "create_connection"), ("urllib3", "PoolManager"),
    ("httpx", "Client"), ("httpx", "get"), ("httpx", "post"), ("aiohttp", "ClientSession"),
}
SESSION_NAMES = {"session", "EGRESS_SESSION"}


def _dotted(node) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


def _modules():
    for path in sorted(PACKAGE.rglob("*.py")):
        yield path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def test_no_direct_network_clients_outside_approved_transports():
    offenders = []
    for path, tree in _modules():
        if path.name in APPROVED_TRANSPORTS and path.parent == PACKAGE:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module in {"urllib.request", "http.client", "httpx", "aiohttp"}:
                offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} imports {node.module}")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                owner = _dotted(node.func.value)
                if (owner, node.func.attr) in NETWORK_CALLS:
                    offenders.append(f"{path.relative_to(ROOT)}:{node.lineno} calls {owner}.{node.func.attr}")
    assert offenders == []


def test_no_automatic_redirect_following_anywhere_in_the_package():
    offenders = []
    for path, tree in _modules():
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg == "allow_redirects":
                if not (isinstance(node.value, ast.Constant) and node.value.value is False):
                    offenders.append(f"{path.relative_to(ROOT)}:{node.value.lineno}")
    assert offenders == []


def test_approved_transports_disable_ambient_proxies_and_pass_the_managed_proxy():
    for name in sorted(APPROVED_TRANSPORTS):
        if not (PACKAGE / name).exists():  # local_claim_verifier.py arrives with the claim verification work
            continue
        source = (PACKAGE / name).read_text(encoding="utf-8")
        tree = ast.parse(source)
        assert source.count("requests.Session()") <= source.replace(" ", "").count("trust_env=False"), name
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in {"get", "post", "head", "request"}
                    and _dotted(node.func.value) in SESSION_NAMES):
                keywords = {kw.arg: kw.value for kw in node.keywords}
                assert "proxies" in keywords, f"{name}:{node.lineno} sends without the managed proxy"
                redirect = keywords.get("allow_redirects")
                assert isinstance(redirect, ast.Constant) and redirect.value is False, f"{name}:{node.lineno}"


def test_entry_points_that_read_dotenv_load_it_before_package_imports():
    """Audit row check: these entry points load the git-ignored .env (SYCO_PUBLIC_EGRESS_PROXY)."""
    for relative in ("app.py", "api_server.py", "mcp_server.py", "scripts/run_project_monitor.py"):
        source = (ROOT / relative).read_text(encoding="utf-8")
        load = source.find("load_dotenv(")
        first_package_import = source.find("from sycophancy_search")
        assert load != -1, relative
        assert load < first_package_import, f"{relative} loads .env after importing the package"
