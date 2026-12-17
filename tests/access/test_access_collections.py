"""Saved collections follow workspace export, deletion and isolation rules (issue #213)."""
from __future__ import annotations

import io
import zipfile

from sycophancy_search.access_control import delete_workspace_data, export_workspace
from sycophancy_search.saved_collections import project_collections


def test_collections_are_exported_and_deleted_with_their_workspace(world, store, access):
    a, b = world["project_a"]["id"], world["project_b"]["id"]
    mine = project_collections(store.root, a).create("Alpha collection")["id"]
    other = project_collections(store.root, b).create("Beta collection")["id"]
    with zipfile.ZipFile(io.BytesIO(export_workspace(store, access.registry, world["ws_a"]))) as archive:
        names = archive.namelist()
    assert f"research_maps/{a}/collections/{mine}.json" in names
    assert not any(other in n for n in names)
    delete_workspace_data(store, access.registry, world["ws_a"], confirm_name="Alpha lab")
    assert not (store.root / "research_maps" / a).exists()
    assert project_collections(store.root, b).get(other)["name"] == "Beta collection"
