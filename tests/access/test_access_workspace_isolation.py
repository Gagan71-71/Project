"""Workspace isolation: store wrapper and API layer (cross-workspace id substitution)."""
from __future__ import annotations

import pytest

from sycophancy_search.access_control import NotInWorkspace

from conftest import PASS


def test_scoped_store_lists_only_own_projects(world):
    names_a = [p["name"] for p in world["scoped_a"].list_projects()]
    names_b = [p["name"] for p in world["scoped_b"].list_projects()]
    assert names_a == ["Alpha project"] and names_b == ["Beta project"]


@pytest.mark.parametrize("call", [
    lambda s, pid: s.get_project(pid),
    lambda s, pid: s.add_artifact(pid, "note", "t", {"x": 1}),
    lambda s, pid: s.add_search(pid, "q", {"papers": []}),
    lambda s, pid: s.save_item(pid, {"title": "x"}),
    lambda s, pid: s.save_document(pid, "a.pdf", b"%PDF-1.4", {}),
    lambda s, pid: s.create_chat("c", pid),
    lambda s, pid: s.update_project({"id": pid, "name": "hijack"}),
    lambda s, pid: s.save_monitor_snapshot("project_" + pid, []),
])
def test_cross_workspace_project_id_is_not_found(world, store, call):
    victim = world["project_b"]["id"]
    before = store.get_project(victim)
    with pytest.raises(NotInWorkspace):
        call(world["scoped_a"], victim)
    assert store.get_project(victim) == before


def test_unassigned_legacy_project_is_invisible(world, store):
    legacy = store.create_project("Legacy local project")
    assert legacy["id"] not in {p["id"] for p in world["scoped_a"].list_projects()}
    with pytest.raises(NotInWorkspace):
        world["scoped_a"].get_project(legacy["id"])


def test_chats_are_isolated(world):
    chat = world["scoped_b"].create_chat("Beta chat")
    assert chat["id"] not in {c["id"] for c in world["scoped_a"].list_chats()}
    with pytest.raises(NotInWorkspace):
        world["scoped_a"].get_chat(chat["id"])
    with pytest.raises(NotInWorkspace):
        world["scoped_a"].add_message(chat["id"], "user", "injected")


def test_project_name_clash_does_not_reveal_other_workspace(world):
    with pytest.raises(ValueError) as caught:
        world["scoped_a"].create_project("Beta project")
    assert "Beta project" not in str(caught.value) and "already exists" not in str(caught.value)


def test_whole_store_operations_are_not_reachable_through_scope(world):
    for name in ("create_backup", "restore_backup", "list_all", "projects", "_store_not_there"):
        with pytest.raises(AttributeError):
            getattr(world["scoped_a"], name)


@pytest.mark.parametrize("path,extra", [("/v1/project/context", {}), ("/v1/project/roadmap", {"mode": "thesis"}),
                                        ("/v1/project/citation-map", {})])
def test_api_denies_cross_workspace_id_substitution(api, world, access, path, extra):
    token = api.login("tester@alpha.example")
    own = {"project_id": world["project_a"]["id"], **extra}
    status, _, _ = api.call("POST", path, own, token)
    assert status in (200, 400)  # own project reachable (roadmap mode validity aside)
    status, payload, _ = api.call("POST", path, {"project_id": world["project_b"]["id"], **extra}, token)
    assert status == 404 and payload == {"error": "Not found."}
    assert "Beta" not in str(payload)
    denied = access.audit.query(events=["access.denied"])
    assert denied[-1]["resource"]["id"] == world["project_b"]["id"] and denied[-1]["outcome"] == "denied"


def test_api_project_list_is_scoped(api, world):
    for email, expected in (("tester@alpha.example", "Alpha project"), ("tester@beta.example", "Beta project")):
        status, payload, _ = api.call("GET", "/v1/projects", token=api.login(email))
        assert status == 200 and [p["name"] for p in payload["projects"]] == [expected]


def test_api_traversal_ids_are_not_found(api, world):
    token = api.login("tester@alpha.example")
    for bad in ("../outside", "project_" + "0" * 12, "", "project_x:y"):
        status, _, _ = api.call("POST", "/v1/project/context", {"project_id": bad}, token)
        assert status == 404


def test_api_session_is_bound_to_its_workspace(api, world, access):
    token, _ = access.accounts.create_invite("tester@alpha.example", "tester", world["ws_b"], created_by="admin")
    access.accounts.redeem_invite(token, "tester@alpha.example", PASS)
    session_a = api.login("tester@alpha.example")  # defaults to first workspace
    status, payload, _ = api.call("POST", "/v1/project/context", {"project_id": world["project_b"]["id"]}, session_a)
    assert status == 404
    status, payload, _ = api.call("POST", "/v1/auth/login", {"email": "tester@alpha.example", "passphrase": PASS,
                                                             "workspace_id": world["ws_b"]})
    status, payload, _ = api.call("POST", "/v1/project/context", {"project_id": world["project_b"]["id"]},
                                  payload["session_token"])
    assert status == 200 and payload["name"] == "Beta project"
