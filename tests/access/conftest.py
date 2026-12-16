"""Fixtures for the tester-access suite. Everything is offline: the API tests
bind a server to 127.0.0.1 on an ephemeral port and nothing calls a provider
or a model (model-backed routes are monkeypatched)."""
from __future__ import annotations

import importlib
import json
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer

import pytest

from sycophancy_search.access_control import AbuseControls, AccessControl, AccessPolicy
from sycophancy_search.workspace_store import WorkspaceStore

PASS = "correct horse battery staple"


class Clock:
    """Deterministic wall clock and monotonic clock."""

    def __init__(self):
        self.now = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
        self.mono = 1000.0

    def __call__(self):
        return self.now

    def monotonic(self):
        return self.mono

    def advance(self, **delta):
        step = timedelta(**delta)
        self.now += step
        self.mono += step.total_seconds()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def access(tmp_path, clock):
    abuse = AbuseControls(monotonic=clock.monotonic, wallclock=clock)
    return AccessControl.from_directory(tmp_path / "access", policy=AccessPolicy(kdf_n=2 ** 10),
                                        abuse=abuse, clock=clock)


@pytest.fixture
def store(tmp_path):
    return WorkspaceStore(tmp_path / "workspace")


def make_user(access, workspace_id, email, role, passphrase=PASS):
    token, _ = access.accounts.create_invite(email, role, workspace_id, created_by="test-admin")
    return access.accounts.redeem_invite(token, email, passphrase)


@pytest.fixture
def world(access, store):
    """Two workspaces, one user per role in A, a tester in B, a project in each."""
    ws_a = access.accounts.create_workspace("Alpha lab")["id"]
    ws_b = access.accounts.create_workspace("Beta lab")["id"]
    users = {role: make_user(access, ws_a, f"{role}@alpha.example", role)
             for role in ("tester", "researcher", "operator", "administrator")}
    users["tester_b"] = make_user(access, ws_b, "tester@beta.example", "tester")
    scoped_a = access.scoped_store(store, access.accounts.login("tester@alpha.example", PASS)[1])
    scoped_b = access.scoped_store(store, access.accounts.login("tester@beta.example", PASS)[1])
    project_a = scoped_a.create_project("Alpha project")
    project_b = scoped_b.create_project("Beta project")
    return {"ws_a": ws_a, "ws_b": ws_b, "users": users, "project_a": project_a, "project_b": project_b,
            "scoped_a": scoped_a, "scoped_b": scoped_b}


class Api:
    def __init__(self, base):
        self.base = base

    def call(self, method, path, body=None, token=None, raw=False):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if token:
            headers["Authorization"] = "Bearer " + token
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                payload = response.read()
                return response.status, (payload if raw else json.loads(payload)), dict(response.headers)
        except urllib.error.HTTPError as exc:
            payload = exc.read()
            return exc.code, (payload if raw else json.loads(payload)), dict(exc.headers)

    def login(self, email, passphrase=PASS):
        status, payload, _ = self.call("POST", "/v1/auth/login", {"email": email, "passphrase": passphrase})
        assert status == 200, payload
        return payload["session_token"]


@pytest.fixture
def api_module(tmp_path, monkeypatch):
    monkeypatch.setenv("RESEARCH_WORKSPACE_DATA", str(tmp_path / "import-workspace"))
    module = importlib.import_module("api_server")
    saved = (module.STORE, module.ACCESS, module.TOKEN)
    yield module
    module.STORE, module.ACCESS, module.TOKEN = saved


def _serve(module):
    server = ThreadingHTTPServer(("127.0.0.1", 0), module.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


@pytest.fixture
def api(api_module, access, store):
    api_module.configure(store=store, access=access, token="")
    server = _serve(api_module)
    yield Api(f"http://127.0.0.1:{server.server_address[1]}")
    server.shutdown()
    server.server_close()


@pytest.fixture
def local_api(api_module, store):
    api_module.configure(store=store, access=None, token="local-shared-token")
    server = _serve(api_module)
    yield Api(f"http://127.0.0.1:{server.server_address[1]}")
    server.shutdown()
    server.server_close()
