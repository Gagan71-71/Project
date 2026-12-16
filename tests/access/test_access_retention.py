"""Per-workspace export, deletion and retention."""
from __future__ import annotations

import io
import json
import zipfile

import pytest

from sycophancy_search.access_control import (AuthenticationRequired, RetentionPolicy, apply_retention,
                                              delete_workspace_data, export_workspace)

from conftest import PASS


def test_export_manifest_and_checksums(world, store, access):
    scoped = world["scoped_a"]
    scoped.save_document(world["project_a"]["id"], "paper.pdf", b"%PDF-1.4 alpha", {"page_count": 1})
    scoped.create_chat("Alpha chat", world["project_a"]["id"])
    scoped.save_monitor_snapshot("project_" + world["project_a"]["id"], [{"doi": "10.1/x", "title": "x"}])
    data = export_workspace(store, access.registry, world["ws_a"])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        names = set(archive.namelist())
        import hashlib
        for member in manifest["members"]:
            assert hashlib.sha256(archive.read(member["path"])).hexdigest() == member["sha256"]
    kinds = {m["path"].split("/")[0] for m in manifest["members"]}
    assert kinds == {"projects", "documents", "chats", "monitors"}
    assert manifest["workspace"]["id"] == world["ws_a"]
    assert not any(world["project_b"]["id"] in n for n in names)
    assert "access.json" not in names and "audit.jsonl" not in names


def test_delete_requires_exact_confirmation(world, store, access):
    with pytest.raises(ValueError):
        delete_workspace_data(store, access.registry, world["ws_a"], confirm_name="alpha lab")
    assert store.get_project(world["project_a"]["id"])


def test_delete_removes_data_sessions_and_access_only_for_that_workspace(world, store, access):
    scoped = world["scoped_a"]
    pid = world["project_a"]["id"]
    scoped.save_document(pid, "paper.pdf", b"%PDF-1.4 alpha", {"page_count": 1})
    chat = scoped.create_chat("Alpha chat", pid)
    alpha_session, _ = access.accounts.login("researcher@alpha.example", PASS)
    beta_session, _ = access.accounts.login("tester@beta.example", PASS)
    removed = delete_workspace_data(store, access.registry, world["ws_a"], confirm_name="Alpha lab")
    assert removed["projects"] == 1 and removed["chats"] == 1 and removed["document_folders"] == 1
    assert not (store.projects / f"{pid}.json").exists() and not (store.chats / f"{chat['id']}.json").exists()
    assert not (store.documents / pid).exists()
    with pytest.raises(AuthenticationRequired):
        access.accounts.authenticate(alpha_session)
    with pytest.raises(AuthenticationRequired):
        access.accounts.login("researcher@alpha.example", PASS)  # no active workspace left
    assert access.accounts.authenticate(beta_session).workspace_id == world["ws_b"]
    assert store.get_project(world["project_b"]["id"])["name"] == "Beta project"
    assert access.accounts.get_workspace(world["ws_a"])["status"] == "deleted"
    assert access.registry.ids("project", world["ws_a"]) == set()


def test_api_delete_and_retention_are_administrator_only_and_audited(api, world, access):
    admin = api.login("administrator@alpha.example")
    researcher = api.login("researcher@alpha.example")
    body = {"workspace_id": world["ws_b"], "confirm_name": "Beta lab"}
    assert api.call("POST", "/v1/admin/workspace/delete", body, researcher)[0] == 403
    status, payload, _ = api.call("POST", "/v1/admin/workspace/delete", body, admin)
    assert status == 200 and payload["removed"]["projects"] == 1
    assert access.audit.query(events=["data.delete"])[-1]["detail"]["deleted_workspace"] == world["ws_b"]
    status, payload, _ = api.call("POST", "/v1/admin/retention/apply", {}, admin)
    assert status == 200 and set(payload) == {"sessions_removed", "invites_removed", "audit_entries_removed"}


def test_retention_drops_old_session_and_invite_records(access, world, clock):
    token, principal = access.accounts.login("tester@alpha.example", PASS)
    access.accounts.revoke_session(principal.session_id)
    access.accounts.create_invite("late@alpha.example", "tester", world["ws_a"], created_by="admin")
    sessions_before = len(access.accounts.list_sessions())
    assert apply_retention(access.accounts, access.audit)["sessions_removed"] == 0
    clock.advance(days=40)
    result = apply_retention(access.accounts, access.audit, policy=RetentionPolicy(audit_days=365))
    assert result["sessions_removed"] == sessions_before  # every earlier session has ended by now
    assert result["invites_removed"] == 6  # the five redeemed world invites + one expired, unused
    assert access.accounts.list_invites() == []
