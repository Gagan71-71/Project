"""The MCP stdio server: workspace tools are refused in invitation mode; output is scrubbed."""
from __future__ import annotations

import importlib
import json

import pytest


@pytest.fixture
def mcp(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("RESEARCH_WORKSPACE_DATA", str(tmp_path / "ws"))
    module = importlib.import_module("mcp_server")

    def call(name, arguments):
        module.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}})
        return json.loads(capsys.readouterr().out.strip().splitlines()[-1])["result"]
    return module, call


def test_workspace_tools_are_refused_in_invitation_mode(mcp, monkeypatch, tmp_path):
    module, call = mcp
    monkeypatch.setenv("FORMIDABLE_ACCESS_DIR", str(tmp_path / "access"))
    for name in sorted(module.WORKSPACE_TOOLS):
        result = call(name, {"project_id": "project_000000000000", "mode": "thesis"})
        assert result["isError"] and "invitation mode" in result["content"][0]["text"]


def test_workspace_tools_still_work_in_local_mode(mcp, monkeypatch):
    module, call = mcp
    monkeypatch.delenv("FORMIDABLE_ACCESS_DIR", raising=False)
    result = call("list_projects", {})
    assert not result["isError"]


def test_tool_errors_are_scrubbed_of_configured_secrets(mcp, monkeypatch):
    module, call = mcp
    secret = "sk-test-mcp-secret-value-0123456789"
    monkeypatch.setenv("RESEARCH_LLM_API_KEY", secret)

    def boom(*_args, **_kwargs):
        raise RuntimeError(f"provider rejected key {secret}")
    monkeypatch.setattr(module, "investigate_study_pair", boom)
    result = call("investigate_study_pair", {"study_a": {}, "study_b": {}})
    assert result["isError"] and "RuntimeError" in result["content"][0]["text"]
    assert secret not in json.dumps(result)
