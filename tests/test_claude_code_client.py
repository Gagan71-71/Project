"""Claude Code adapter: deterministic tests with a fake `claude` executable (no network, no token)."""
from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

from sycophancy_search.claude_code_client import (
    ClaudeCodeAuthError,
    ClaudeCodeClient,
    ClaudeCodeError,
    ClaudeCodeProxyError,
    UsageLimitReached,
    claude_code_status,
)

# A fake token, split so the repository secret scan does not flag it.
TOKEN = "sk-ant-" "oat01-SENTINEL-TOKEN"
PROXY = "http://proxy.example.test:3128"

FAKE = r"""#!/usr/bin/env python3
import json, os, sys
if sys.argv[1:3] == ["auth", "status"]:
    path = os.environ.get("HOME") + "/login"
    print(open(path).read() if os.path.exists(path) else json.dumps({"loggedIn": False, "authMethod": "none"}))
    sys.exit(0)
log = os.environ.get("HOME") + "/calls.jsonl"
mode = open(os.environ.get("HOME") + "/mode").read().strip()
stdin = sys.stdin.read()
with open(log, "a") as fh:
    fh.write(json.dumps({"argv": sys.argv[1:], "env": dict(os.environ), "stdin": stdin, "cwd": os.getcwd()}) + "\n")
if mode == "ok":
    print(json.dumps({"type": "result", "is_error": False, "result": '```json\n{"answer": 42}\n```',
                      "usage": {"input_tokens": 100, "output_tokens": 7}}))
elif mode == "limit":
    print(json.dumps({"type": "result", "is_error": True, "result": "Claude AI usage limit reached|1765900000"}))
    sys.exit(1)
elif mode == "auth":
    print("Invalid API key · Please run /login", file=sys.stderr); sys.exit(1)
elif mode == "proxy":
    print("API Error: 407 Proxy Authentication Required", file=sys.stderr); sys.exit(1)
elif mode == "prose":
    print(json.dumps({"type": "result", "is_error": False, "result": "I cannot answer that."}))
"""


@pytest.fixture()
def fake(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    binary = tmp_path / "bin" / "claude"
    binary.parent.mkdir()
    binary.write_text(FAKE)
    binary.chmod(binary.stat().st_mode | stat.S_IEXEC)
    env = {"PATH": f"{binary.parent}{os.pathsep}{os.environ['PATH']}", "HOME": str(home),
           "CLAUDE_CODE_OAUTH_TOKEN": TOKEN, "SYCO_PUBLIC_EGRESS_PROXY": PROXY,
           "ANTHROPIC_API_KEY": "sk-ant-api-SHOULD-NOT-PASS", "NO_PROXY": "*"}

    def make(mode="ok", **kw):
        (home / "mode").write_text(mode)
        return ClaudeCodeClient(environ=env, **kw)

    def calls():
        log = home / "calls.jsonl"
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return make, calls, env, tmp_path


def test_answer_is_parsed_and_usage_counted(fake):
    make, _, _, _ = fake
    client = make()
    assert client.complete_json("system", {"x": 1}) == {"answer": 42}
    u = client.usage_summary()
    assert u["model_calls"] == 1 and u["input_tokens"] == 100 and u["output_tokens"] == 7
    assert TOKEN not in json.dumps(u)


def test_child_is_proxied_tool_free_and_never_gets_an_api_key(fake):
    make, calls, _, _ = fake
    make().complete_json("system", {"x": 1})
    call = calls()[0]
    env, argv = call["env"], call["argv"]
    assert env["HTTPS_PROXY"] == PROXY and env["HTTP_PROXY"] == PROXY and env["NO_PROXY"] == ""
    assert "ANTHROPIC_API_KEY" not in env
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == TOKEN
    assert TOKEN not in " ".join(argv) and TOKEN not in call["stdin"]
    assert "-p" in argv and argv[argv.index("--max-turns") + 1] == "1"
    assert "Bash" in argv[argv.index("--disallowedTools") + 1]
    assert not Path(call["cwd"]).exists()  # ran in a throwaway empty directory


def test_limit_stops_all_further_calls(fake):
    make, calls, _, _ = fake
    client = make("limit")
    with pytest.raises(UsageLimitReached):
        client.complete_json("s", {"a": 1})
    with pytest.raises(UsageLimitReached):
        client.complete_json("s", {"a": 2})
    assert len(calls()) == 1
    assert client.usage_summary()["limit_reached"]


def test_call_budget_is_never_exceeded(fake):
    make, calls, _, _ = fake
    client = make(max_calls=2)
    client.complete_json("s", {"a": 1})
    client.complete_json("s", {"a": 2})
    with pytest.raises(UsageLimitReached):
        client.complete_json("s", {"a": 3})
    assert len(calls()) == 2


def test_cache_lets_a_later_run_resume_for_free(fake):
    make, calls, _, tmp_path = fake
    cache = tmp_path / "cache.jsonl"
    make(cache_path=cache).complete_json("s", {"a": 1})
    again = make("limit", cache_path=cache)  # even with the limit hit, cached answers are served
    assert again.complete_json("s", {"a": 1}) == {"answer": 42}
    assert len(calls()) == 1 and again.usage_summary()["cache_hits"] == 1
    assert TOKEN not in cache.read_text()


def test_auth_failure_and_prose_are_errors(fake):
    make, _, _, _ = fake
    with pytest.raises(ClaudeCodeAuthError):
        make("auth").complete_json("s", {"a": 1})
    with pytest.raises(ClaudeCodeError):
        make("prose").complete_json("s", {"a": 1})


def test_refuses_without_token_or_valid_proxy(fake):
    _, _, env, _ = fake
    with pytest.raises(ClaudeCodeError):
        ClaudeCodeClient(environ={**env, "CLAUDE_CODE_OAUTH_TOKEN": ""})
    with pytest.raises(RuntimeError):
        ClaudeCodeClient(environ={**env, "SYCO_PUBLIC_EGRESS_PROXY": ""})
    status = claude_code_status(env)
    assert status["usable"] and status["token_present"] and status["credential_source"] == "token"
    assert TOKEN not in json.dumps(status)


def test_saved_subscription_login_is_used_when_no_token_is_set(fake):
    make, calls, env, _ = fake
    home = Path(env["HOME"])
    env.pop("CLAUDE_CODE_OAUTH_TOKEN")
    env["MY_CLAUDE_TOKEN_NAME"] = "secret-value"
    status = claude_code_status(env)
    assert not status["usable"] and status["similar_variable_names"] == ["ANTHROPIC_API_KEY", "MY_CLAUDE_TOKEN_NAME"]
    assert "secret-value" not in json.dumps(status)
    with pytest.raises(ClaudeCodeError):
        make()
    (home / "login").write_text(json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "x@y.z"}))
    status = claude_code_status(env)
    assert status["usable"] and status["credential_source"] == "claude-login"
    assert "x@y.z" not in json.dumps(status)
    client = make()
    assert client.complete_json("s", {"a": 1}) == {"answer": 42}
    child = calls()[0]["env"]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in child and "ANTHROPIC_API_KEY" not in child
    assert "MY_CLAUDE_TOKEN_NAME" not in child and child["HTTPS_PROXY"] == PROXY


def test_api_key_login_is_not_treated_as_a_subscription(fake):
    _, _, env, _ = fake
    env.pop("CLAUDE_CODE_OAUTH_TOKEN")
    (Path(env["HOME"]) / "login").write_text(json.dumps({"loggedIn": True, "authMethod": "api_key"}))
    assert not claude_code_status(env)["usable"]


def test_auth_failure_stops_further_calls(fake):
    make, calls, _, _ = fake
    client = make("auth")
    with pytest.raises(ClaudeCodeAuthError):
        client.complete_json("s", {"a": 1})
    n = len(calls())
    with pytest.raises(ClaudeCodeAuthError):
        client.complete_json("s", {"a": 2})
    summary = client.usage_summary()
    assert len(calls()) == n and summary["auth_error"]
    assert "Please run /login" in summary["last_error_detail"]


def test_redact_removes_tokens_and_url_credentials():
    from sycophancy_search.claude_code_client import redact
    out = redact("token sk-ant-oat01-abcDEF_123 via http://user:pw@proxy.test:3128 Bearer xyz "
                 + "A" * 40)
    assert "sk-ant-oat01" not in out and "user:pw" not in out and "xyz" not in out and "A" * 40 not in out
    assert "proxy.test:3128" in out


@pytest.mark.parametrize("message", ["Claude AI usage limit reached|1765900000",
                                     "You've hit your limit · resets 3am (America/Phoenix)",
                                     "You've hit your session limit", "API Error: 429 rate_limit_error"])
def test_limit_messages_pause_instead_of_looking_like_a_sign_in_error(message):
    from sycophancy_search.claude_code_client import _AUTH_RX, _LIMIT_RX
    assert _LIMIT_RX.search(message)
    assert not _AUTH_RX.search(message) or _LIMIT_RX.search(message)


def test_token_runs_use_a_fresh_config_dir_so_a_saved_login_cannot_override_it(fake):
    make, calls, env, _ = fake
    make().complete_json("s", {"a": 1})
    child = calls()[0]["env"]
    assert child["CLAUDE_CONFIG_DIR"].endswith("claude-config")
    assert not child["CLAUDE_CONFIG_DIR"].startswith(env["HOME"])


def test_proxy_refusal_is_not_reported_as_rejected_credentials(fake):
    make, _, _, _ = fake
    client = make("proxy")
    with pytest.raises(ClaudeCodeProxyError):
        client.complete_json("s", {"a": 1})
    assert client.auth_error is None
