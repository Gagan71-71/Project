"""Audit log: coverage of security-relevant actions, no secrets, tamper evidence."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from conftest import PASS


def _timeline(access, actor):
    return [row["event"] for row in access.audit.query(actor=actor)]


def test_api_actions_are_reconstructable_per_user(api, access, world, store, monkeypatch, api_module):
    monkeypatch.setattr(api_module, "OpenAICompatibleClient", lambda: object())
    monkeypatch.setattr(api_module, "model_assisted_pri", lambda *_: {"directions": []})
    api.call("POST", "/v1/auth/login", {"email": "researcher@alpha.example", "passphrase": "wrong passphrase!"})
    session = api.login("researcher@alpha.example")
    api.call("GET", "/v1/projects", token=session)
    api.call("POST", "/v1/project/context", {"project_id": world["project_a"]["id"]}, session)
    api.call("POST", "/v1/project/context", {"project_id": world["project_b"]["id"]}, session)
    api.call("POST", "/v1/pri", {"question": "q", "papers": []}, session)
    api.call("POST", "/v1/workspace/export", {}, session, raw=True)
    api.call("GET", "/v1/diagnostics", token=session)
    api.call("POST", "/v1/auth/logout", {}, session)
    actor = world["users"]["researcher"]["id"]
    assert _timeline(access, actor) == ["auth.login", "data.access", "data.access", "access.denied",
                                        "investigation.action", "data.export", "access.denied", "auth.logout"]
    failed = access.audit.query(events=["auth.login_failed"])
    assert failed and failed[-1]["outcome"] == "failure" and failed[-1]["client"] == "127.0.0.1"
    rows = access.audit.query(actor=actor)
    assert rows[2]["resource"] == {"kind": "project", "id": world["project_a"]["id"]}
    assert all(r["workspace_id"] == world["ws_a"] for r in rows)
    assert len({r["session_ref"] for r in rows}) == 1


def test_admin_changes_and_invites_are_audited_without_tokens(api, access, world):
    admin = api.login("administrator@alpha.example")
    status, payload, _ = api.call("POST", "/v1/admin/invites", {"email": "n@alpha.example", "role": "tester"}, admin)
    invite_token = payload["invite_token"]
    api.call("POST", "/v1/admin/users/role", {"user_id": world["users"]["tester"]["id"], "role": "researcher"}, admin)
    api.call("POST", "/v1/admin/users/disable", {"user_id": world["users"]["tester"]["id"]}, admin)
    events = [r["event"] for r in access.audit.query(actor=world["users"]["administrator"]["id"])]
    assert events == ["auth.login", "auth.invite_created", "admin.change", "admin.change"]
    raw = access.audit.path.read_text()
    assert invite_token not in raw and admin not in raw and PASS not in raw
    assert "token_hash" not in raw and '"passphrase"' not in raw


def test_app_helpers_audit_uploads_and_actions(access, world):
    from sycophancy_search.access_control.app_support import action_violation, upload_violation

    class Upload:
        def __init__(self, file_id, size):
            self.file_id, self.size, self.name = file_id, size, "paper.pdf"

    _, tester = access.accounts.login("tester@alpha.example", PASS)
    state = {}
    assert upload_violation(access, tester, Upload("f1", 1000), state, label="Upload PDF") is None
    assert upload_violation(access, tester, Upload("f1", 1000), state, label="Upload PDF") is None  # rerun: once
    too_big = access.abuse.profile("tester").max_upload_bytes + 1
    assert "limit" in upload_violation(access, tester, [Upload("f2", too_big)], state, label="Upload PDF")
    assert action_violation(access, tester, "literature_search") is None
    events = [r["event"] for r in access.audit.query(actor=tester.user_id)]
    assert events == ["data.upload", "limit.exceeded", "investigation.action"]
    assert access.abuse.quota.used(f"upload:{tester.user_id}") == 1000
    assert upload_violation(None, tester, Upload("f3", 10 ** 12), {}) is None  # local mode: no-op


def test_hash_chain_detects_edits_deletions_and_reordering(access):
    for i in range(5):
        access.audit.record("data.access", actor=f"user_{i}", detail={"i": i})
    assert access.audit.verify() == {"ok": True, "entries": 5, "problem": None}
    lines = access.audit.path.read_text().splitlines()
    original = list(lines)
    edited = json.loads(lines[2]); edited["actor"] = "someone_else"; lines[2] = json.dumps(edited)
    access.audit.path.write_text("\n".join(lines) + "\n")
    assert not access.audit.verify()["ok"]
    access.audit.path.write_text("\n".join(original[:2] + original[3:]) + "\n")
    assert not access.audit.verify()["ok"]
    access.audit.path.write_text("\n".join([original[1], original[0]] + original[2:]) + "\n")
    assert not access.audit.verify()["ok"]


def test_detail_is_scrubbed_and_bounded(access, monkeypatch):
    monkeypatch.setenv("RESEARCH_LLM_API_KEY", "sk-live-should-never-appear-0123456789")
    row = access.audit.record("admin.change", detail={"token": "raw-token", "passphrase": "p", "note": "x" * 1000,
                                                      "echo": "sk-live-should-never-appear-0123456789"})
    raw = access.audit.path.read_text()
    assert "raw-token" not in raw and "sk-live-should-never-appear" not in raw
    assert "token" not in row["detail"] and len(row["detail"]["note"]) <= 301


def test_unknown_events_and_outcomes_are_rejected(access):
    with pytest.raises(ValueError):
        access.audit.record("made.up")
    with pytest.raises(ValueError):
        access.audit.record("data.access", outcome="maybe")


def test_purge_keeps_a_valid_chain_and_a_marker(access, clock):
    access.audit.record("data.access", actor="old")
    clock.advance(days=400)
    access.audit.record("data.access", actor="new")
    assert access.audit.purge_before(clock() - timedelta(days=365)) == 1
    rows = list(access.audit.entries())
    assert [r["event"] for r in rows] == ["retention.apply", "data.access"] and rows[1]["actor"] == "new"
    assert access.audit.verify()["ok"]
