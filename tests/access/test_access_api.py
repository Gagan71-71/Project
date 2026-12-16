"""The REST API in invitation mode, and that local single-user mode is unchanged."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from sycophancy_search.access_control import find_secret_leaks

from conftest import PASS

SECRETS = {
    "RESEARCH_LLM_API_KEY": "sk-test-abcdefghijklmnopqrstuvwxyz0123",
    "RESEARCH_LLM_ENDPOINT": "https://gateway.internal-lab.example/v1",
    "SYCO_PUBLIC_EGRESS_PROXY": "http://squid.internal-lab.example:3128",
    "SYCO_LOCAL_VERIFIER_URL": "http://127.0.0.1:11434/v1",
    "OLLAMA_GATEWAY_TOKEN": "ollama-gateway-secret-value-42",
    "RESEARCH_API_TOKEN": "shared-api-token-value-9876",
}
MODEL = "llama-3.1-70b-instruct-q4"


@pytest.fixture
def secret_env(monkeypatch):
    for name, value in SECRETS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("RESEARCH_LLM_MODEL", MODEL)
    return SECRETS


@pytest.fixture
def fake_models(api_module, monkeypatch):
    """Model-backed routes return engineering detail and echo secrets; nothing calls a model."""
    monkeypatch.setattr(api_module, "OpenAICompatibleClient", lambda: object())

    def fake_pri(_client, question, papers):
        if question == "explode":
            raise RuntimeError(f"upstream {SECRETS['RESEARCH_LLM_ENDPOINT']} via {SECRETS['SYCO_PUBLIC_EGRESS_PROXY']} failed")
        if question == "bad input":
            raise ValueError("papers must contain at least one record")
        return {"directions": [{"text": "Study X in setting Y", "paper_ids": ["p1"]}],
                "model": MODEL, "model_diagnostics": {"endpoint": SECRETS["RESEARCH_LLM_ENDPOINT"], "latency_ms": 12},
                "prompt": "SYSTEM: you are a research assistant", "gateway_url": SECRETS["SYCO_LOCAL_VERIFIER_URL"],
                "note": f"generated with key {SECRETS['RESEARCH_LLM_API_KEY']} by {MODEL}"}

    monkeypatch.setattr(api_module, "model_assisted_pri", fake_pri)


def test_health_is_public_and_everything_else_needs_a_session(api):
    assert api.call("GET", "/health")[0] == 200
    status, payload, headers = api.call("GET", "/v1/projects")
    assert status == 401 and headers.get("WWW-Authenticate") == "Bearer"
    assert api.call("GET", "/v1/projects", token="not-a-session")[0] == 401
    assert api.call("GET", "/v1/no-such-route")[0] == 404


def test_redeem_login_me_logout(api, access, world):
    token, _ = access.accounts.create_invite("new@alpha.example", "researcher", world["ws_a"], created_by="admin")
    status, payload, _ = api.call("POST", "/v1/auth/redeem", {"invite_token": token, "email": "new@alpha.example",
                                                              "passphrase": PASS})
    assert status == 201 and payload["role"] == "researcher"
    assert api.call("POST", "/v1/auth/redeem", {"invite_token": token, "email": "new@alpha.example",
                                                "passphrase": PASS})[0] == 401
    session = api.login("new@alpha.example")
    status, me, _ = api.call("GET", "/v1/me", token=session)
    assert status == 200 and me["role"] == "researcher" and me["workspace_id"] == world["ws_a"]
    assert api.call("POST", "/v1/auth/logout", {}, session)[0] == 200
    assert api.call("GET", "/v1/me", token=session)[0] == 401


def test_uninvited_and_wrong_passphrase_login_fail_identically(api, world):
    a = api.call("POST", "/v1/auth/login", {"email": "stranger@x.example", "passphrase": PASS})
    b = api.call("POST", "/v1/auth/login", {"email": "tester@alpha.example", "passphrase": "wrong passphrase!"})
    assert a[0] == b[0] == 401 and a[1] == b[1]


def test_expired_and_revoked_sessions_are_denied(api, world, access, clock):
    session = api.login("tester@alpha.example")
    clock.advance(minutes=61)
    assert api.call("GET", "/v1/me", token=session)[0] == 401
    session = api.login("tester@alpha.example")
    principal = access.accounts.authenticate(session)
    admin = api.login("administrator@alpha.example")
    status, payload, _ = api.call("POST", "/v1/admin/sessions/revoke", {"session_id": principal.session_id}, admin)
    assert status == 200 and payload["revoked"] == [principal.session_id]
    assert api.call("GET", "/v1/me", token=session)[0] == 401


def test_disabled_user_is_cut_off_immediately(api, world):
    session = api.login("tester@alpha.example")
    admin = api.login("administrator@alpha.example")
    status, _, _ = api.call("POST", "/v1/admin/users/disable", {"user_id": world["users"]["tester"]["id"]}, admin)
    assert status == 200
    assert api.call("GET", "/v1/projects", token=session)[0] == 401


@pytest.mark.parametrize("method,path,body", [
    ("GET", "/v1/diagnostics", None), ("GET", "/v1/admin/audit", None), ("POST", "/v1/workspace/export", {}),
    ("POST", "/v1/admin/invites", {"email": "x@y.example", "role": "administrator"}),
    ("POST", "/v1/admin/users/role", {"user_id": "user_x", "role": "administrator"}),
    ("POST", "/v1/admin/workspace/delete", {"workspace_id": "ws_x", "confirm_name": "x"}),
    ("POST", "/v1/admin/retention/apply", {}), ("POST", "/v1/admin/sessions/revoke", {"user_id": "user_x"}),
])
def test_tester_is_denied_engineering_and_admin_endpoints(api, world, access, method, path, body):
    session = api.login("tester@alpha.example")
    status, payload, _ = api.call(method, path, body, session)
    assert status == 403 and payload == {"error": "Access denied."}
    assert access.audit.query(events=["access.denied"])[-1]["detail"]["route"] == f"{method} {path}"


def test_operator_cannot_administer_accounts(api, world):
    session = api.login("operator@alpha.example")
    assert api.call("GET", "/v1/diagnostics", token=session)[0] == 200
    assert api.call("POST", "/v1/admin/invites", {"email": "x@y.example", "role": "tester"}, session)[0] == 403
    assert api.call("POST", "/v1/admin/users/role", {"user_id": "u", "role": "administrator"}, session)[0] == 403


def test_operator_session_revocation_is_limited_to_own_workspace(api, world, access):
    beta = api.login("tester@beta.example")
    operator = api.login("operator@alpha.example")
    status, _, _ = api.call("POST", "/v1/admin/sessions/revoke", {"user_id": world["users"]["tester_b"]["id"]}, operator)
    assert status == 404
    assert api.call("GET", "/v1/me", token=beta)[0] == 200


def test_admin_invite_via_api_returns_token_once(api, world, access):
    admin = api.login("administrator@alpha.example")
    status, payload, _ = api.call("POST", "/v1/admin/invites", {"email": "fresh@alpha.example", "role": "tester"}, admin)
    assert status == 201 and payload["invite"]["role"] == "tester"
    token = payload["invite_token"]
    assert token not in access.accounts.path.read_text() and token not in access.audit.path.read_text()
    assert access.accounts.redeem_invite(token, "fresh@alpha.example", PASS)["role"] == "tester"


def test_tester_sees_no_model_names_prompts_gateways_or_diagnostics(api, world, secret_env, fake_models):
    session = api.login("tester@alpha.example")
    status, raw, _ = api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session, raw=True)
    assert status == 200
    text = raw.decode()
    payload = json.loads(text)
    assert payload["directions"][0]["text"] == "Study X in setting Y"
    for key in ("model", "model_diagnostics", "prompt", "gateway_url"):
        assert key not in payload
    assert MODEL not in text and "SYSTEM:" not in text
    assert find_secret_leaks(text) == []


def test_operator_sees_model_name_but_never_secrets(api, world, secret_env, fake_models):
    session = api.login("operator@alpha.example")
    status, raw, _ = api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session, raw=True)
    payload = json.loads(raw)
    assert status == 200 and payload["model"] == MODEL and "model_diagnostics" in payload
    assert find_secret_leaks(raw) == []
    status, raw, _ = api.call("GET", "/v1/diagnostics", token=session, raw=True)
    diagnostics = json.loads(raw)
    assert diagnostics["model_name"] == MODEL and diagnostics["egress_proxy_configured"] is True
    assert find_secret_leaks(raw) == []


def test_errors_never_return_secrets_or_internals_to_testers(api, world, secret_env, fake_models):
    tester = api.login("tester@alpha.example")
    status, payload, _ = api.call("POST", "/v1/pri", {"question": "explode", "papers": []}, tester)
    assert status == 400 and payload == {"error": "The request could not be processed."}
    status, payload, _ = api.call("POST", "/v1/pri", {"question": "bad input", "papers": []}, tester)
    assert status == 400 and payload["error"] == "papers must contain at least one record"
    operator = api.login("operator@alpha.example")
    status, raw, _ = api.call("POST", "/v1/pri", {"question": "explode", "papers": []}, operator, raw=True)
    assert status == 400 and b"RuntimeError" in raw and find_secret_leaks(raw) == []


def test_every_response_is_free_of_configured_secret_values(api, world, access, store, secret_env, fake_models):
    """Plant every configured secret value in stored data, then call every route as every role."""
    store.add_artifact(world["project_a"]["id"], "note", "pasted config",
                       {"text": f"key={SECRETS['RESEARCH_LLM_API_KEY']} proxy {SECRETS['SYCO_PUBLIC_EGRESS_PROXY']}",
                        "endpoint_seen": SECRETS["RESEARCH_LLM_ENDPOINT"], "token": SECRETS["OLLAMA_GATEWAY_TOKEN"],
                        "plain": SECRETS["RESEARCH_API_TOKEN"]})
    project = {"project_id": world["project_a"]["id"]}
    calls = [("GET", "/v1/me", None), ("GET", "/v1/projects", None), ("GET", "/v1/tools", None),
             ("POST", "/v1/project/context", project), ("POST", "/v1/project/citation-map", project),
             ("POST", "/v1/project/roadmap", {**project, "mode": "nope"}),
             ("POST", "/v1/pri", {"question": "q", "papers": []}), ("POST", "/v1/pri", {"question": "explode", "papers": []}),
             ("GET", "/v1/diagnostics", None), ("GET", "/v1/admin/audit", None)]
    checked = 0
    for role in ("tester", "researcher", "operator", "administrator"):
        session = api.login(f"{role}@alpha.example")
        for method, path, body in calls:
            status, raw, _ = api.call(method, path, body, session, raw=True)
            assert find_secret_leaks(raw) == [], (role, path)
            checked += 1
        status, raw, _ = api.call("POST", "/v1/workspace/export", {}, session, raw=True)
        if status == 200:
            with zipfile.ZipFile(io.BytesIO(raw)) as archive:
                for name in archive.namelist():
                    assert find_secret_leaks(archive.read(name)) == [], (role, name)
    assert checked == 40
    # The stores legitimately hold client addresses, so check them against the planted secrets only.
    assert find_secret_leaks(access.audit.path.read_bytes(), env=SECRETS) == []
    assert find_secret_leaks(access.accounts.path.read_bytes(), env=SECRETS) == []


def test_rate_limit_returns_429_with_retry_after(api, world, access, clock):
    session = api.login("tester@alpha.example")
    limit = access.abuse.profile("tester").requests_per_minute
    for _ in range(limit):
        assert api.call("GET", "/v1/me", token=session)[0] == 200
    status, payload, headers = api.call("GET", "/v1/me", token=session)
    assert status == 429 and int(headers["Retry-After"]) >= 1
    assert access.audit.query(events=["limit.exceeded"])
    clock.advance(seconds=61)
    assert api.call("GET", "/v1/me", token=session)[0] == 200


def test_expensive_requests_have_a_tighter_limit(api, world, access, fake_models):
    session = api.login("tester@alpha.example")
    limit = access.abuse.profile("tester").expensive_per_minute
    for _ in range(limit):
        assert api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session)[0] == 200
    assert api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session)[0] == 429
    assert api.call("GET", "/v1/projects", token=session)[0] == 200  # cheap reads still work


def test_concurrency_budget_refuses_parallel_expensive_work(api, world, access, fake_models):
    session = api.login("tester@alpha.example")
    principal = access.accounts.authenticate(session)
    with access.abuse.expensive_slot(principal.user_id, principal.role):  # a long job is running
        status, payload, _ = api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session)
        assert status == 429 and "still running" in payload["error"]
    assert api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session)[0] == 200


def test_login_attempts_are_rate_limited_per_client(api, world):
    statuses = [api.call("POST", "/v1/auth/login", {"email": "tester@alpha.example", "passphrase": "nope nope nope"})[0]
                for _ in range(12)]
    assert statuses[:5] == [401] * 5 and 429 in statuses


def test_researcher_export_contains_only_own_workspace(api, world, store):
    store.add_artifact(world["project_b"]["id"], "note", "beta secret note", {"text": "beta-only-content"})
    session = api.login("researcher@alpha.example")
    status, raw, headers = api.call("POST", "/v1/workspace/export", {}, session, raw=True)
    assert status == 200 and headers["Content-Type"] == "application/zip"
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        assert f"projects/{world['project_a']['id']}.json" in names
        assert not any(world["project_b"]["id"] in n for n in names)
        assert b"beta-only-content" not in b"".join(archive.read(n) for n in names)


# ------------------------------------------------------------ local mode
def test_local_mode_keeps_shared_token_behaviour(local_api, store):
    project = store.create_project("Local project")
    assert local_api.call("GET", "/health")[0] == 200
    assert local_api.call("GET", "/v1/projects")[0] == 401
    status, payload, _ = local_api.call("GET", "/v1/projects", token="local-shared-token")
    assert status == 200 and [p["id"] for p in payload["projects"]] == [project["id"]]
    status, payload, _ = local_api.call("POST", "/v1/project/context", {"project_id": project["id"]}, "local-shared-token")
    assert status == 200 and payload["name"] == "Local project"
    # Local mode has no session or admin endpoints.
    assert local_api.call("POST", "/v1/auth/login", {"email": "a@b.example", "passphrase": PASS})[0] == 401


def test_local_mode_still_scrubs_configured_secrets(local_api, store, secret_env, fake_models):
    store.create_project("Local project")
    status, raw, _ = local_api.call("POST", "/v1/pri", {"question": "explode", "papers": []}, "local-shared-token", raw=True)
    assert status == 400 and b"RuntimeError" in raw  # local operator still sees error types
    assert find_secret_leaks(raw) == []
    status, raw, _ = local_api.call("POST", "/v1/pri", {"question": "q", "papers": []}, "local-shared-token", raw=True)
    assert status == 200 and MODEL.encode() in raw and find_secret_leaks(raw) == []


def test_invitation_mode_refuses_remote_bind_without_explicit_flag(api_module, access, monkeypatch):
    api_module.configure(access=access)
    monkeypatch.setenv("RESEARCH_API_HOST", "0.0.0.0")
    monkeypatch.delenv("RESEARCH_API_ALLOW_REMOTE_BIND", raising=False)
    with pytest.raises(SystemExit) as caught:
        api_module.main()
    assert "loopback only" in str(caught.value)
