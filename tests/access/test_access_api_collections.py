"""Saved-collection REST routes: permissions, workspace isolation, errors and exports (issue #213)."""
from __future__ import annotations

import base64
import hashlib

import pytest

from conftest import PASS
from sycophancy_search.access_control.roles import API_ROUTE_PERMISSIONS
from sycophancy_search.saved_collections import project_collections

ROOT = "/v1/project/collections"
PAPER = {"record_id": "r1", "facet": "articles", "title": "Trial", "doi": "10.5555/api1", "provider": "OpenAlex",
         "abstract": "We randomly assigned 900 adults to statins or placebo. Statins reduced stroke compared with placebo."}
PROP = {"exposure": "statins", "outcome": "stroke", "direction": "decrease"}


def _lifecycle(call, pid):
    status, made, _ = call(ROOT + "/create", {"name": "Via API", "request_id": "once"})
    assert status == 201
    cid = made["id"]
    assert call(ROOT + "/create", {"name": "Via API", "request_id": "once"})[1]["id"] == cid
    assert call(ROOT + "/add", {"collection_id": cid, "records": [PAPER]})[1]["added"] == ["r1"]
    assert call(ROOT + "/update", {"collection_id": cid, "name": "Renamed", "tags": ["x"]})[1]["name"] == "Renamed"
    assert call(ROOT, {})[1]["collections"][0]["record_count"] == 1
    analysis = call(ROOT + "/analyse", {"collection_id": cid, "proposition": PROP})[1]
    assert analysis["synthesis"]["conclusion"] == "evidence_for"
    for kind in ("slides", "study_guide"):
        status, made, _ = call(ROOT + "/export", {"collection_id": cid, "format": kind, "proposition": PROP})
        data = base64.b64decode(made["data_base64"])
        assert status == 200 and hashlib.sha256(data).hexdigest() == made["sha256"]
    assert data.startswith(b"# Study guide")
    assert call(ROOT + "/export", {"collection_id": cid, "format": "exe"})[0] == 400
    assert call(ROOT + "/remove", {"collection_id": cid, "record_id": "r1"})[1]["removed"] is True
    assert call(ROOT + "/delete", {"collection_id": cid})[1] == {"deleted": True}
    assert call(ROOT + "/get", {"collection_id": cid})[0] == 404


def test_lifecycle_in_local_mode(local_api, store):
    pid = store.create_project("Local")["id"]
    _lifecycle(lambda path, body: local_api.call("POST", path, {"project_id": pid, **body}, token="local-shared-token"), pid)
    assert local_api.call("POST", ROOT, {"project_id": pid})[0] == 401


def test_lifecycle_in_invitation_mode(api, world):
    token = api.login("tester@alpha.example")
    _lifecycle(lambda path, body: api.call("POST", path, {"project_id": world["project_a"]["id"], **body}, token=token), None)


def test_another_workspace_cannot_reach_a_collection(api, world, store):
    cid = project_collections(store.root, world["project_a"]["id"]).create("Private")["id"]
    token = api.login("tester@beta.example")
    routes = [p for _, p in API_ROUTE_PERMISSIONS if p.startswith(ROOT)]
    assert len(routes) == 10
    extra = {"collection_id": cid, "name": "x", "records": [PAPER], "record_id": "r1", "format": "slides"}
    for path in routes:
        status, payload, _ = api.call("POST", path, {"project_id": world["project_a"]["id"], **extra}, token=token)
        assert status == 404, path
        assert "Private" not in str(payload)
        # Naming their own project does not reach the other project's collection either.
        if path not in (ROOT, ROOT + "/create"):
            status, payload, _ = api.call("POST", path, {"project_id": world["project_b"]["id"], **extra}, token=token)
            assert status == 404 or payload == {"deleted": False}, path
    assert project_collections(store.root, world["project_a"]["id"]).get(cid)["records"] == []


@pytest.mark.parametrize("path", [ROOT, ROOT + "/get", ROOT + "/delete"])
def test_project_id_is_always_required(api, world, path):
    token = api.login("tester@alpha.example")
    assert api.call("POST", path, {"collection_id": "collection_000000000000"}, token=token)[0] == 400
    assert api.call("POST", path, {"project_id": "../../etc"}, token=token)[0] in (400, 404)
    assert api.call("POST", path, {"project_id": world["project_a"]["id"]})[0] == 401


def test_damaged_collection_returns_conflict_without_details(api, world, store):
    collections = project_collections(store.root, world["project_a"]["id"])
    cid = collections.create("x")["id"]
    (collections.directory / f"{cid}.json").write_text("{secret-content", encoding="utf-8")
    status, payload, _ = api.call("POST", ROOT + "/get", {"project_id": world["project_a"]["id"], "collection_id": cid},
                                  token=api.login("tester@alpha.example"))
    assert status == 409 and "secret-content" not in str(payload) and str(store.root) not in str(payload)


def test_claim_context_route(local_api):
    call = lambda body: local_api.call("POST", "/v1/evidence/context", body, token="local-shared-token")
    status, reading, _ = call({"record": PAPER, "claim": "Statins reduced stroke compared with placebo."})
    assert status == 200 and reading["classification"] == "causal_evidence"
    assert call({"record": [], "claim": "x"})[0] == 400 and call({"record": PAPER})[0] == 400
