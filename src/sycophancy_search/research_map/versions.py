"""Version history: whole copies of a map that can be put back.

The event log on a map says what happened but cannot undo it, so each version
keeps the nodes and links themselves, in ``history/<map id>/``.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from .models import ResearchEdge, ResearchNode, now

MAX_VERSIONS = 50


def _folder(service: Any, map_id: str):
    service.store._path(map_id)  # rejects anything that is not a map id
    return service.store.directory / "history" / map_id


def list_versions(service: Any, map_id: str) -> list[dict[str, Any]]:
    """Newest first."""
    rows = []
    for path in _folder(service, map_id).glob("v*.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            rows.append({"number": int(data["number"]), "label": data["label"], "at": data["at"]})
        except (OSError, ValueError, KeyError):
            continue
    return sorted(rows, key=lambda row: row["number"], reverse=True)


def save_version(service: Any, map_id: str, label: str) -> int:
    with service._lock:
        current = service.store.get(map_id)
        folder = _folder(service, map_id)
        folder.mkdir(parents=True, exist_ok=True)
        rows = list_versions(service, map_id)
        number = rows[0]["number"] + 1 if rows else 1
        data = {"number": number, "label": label, "at": now(),
                "nodes": {k: asdict(v) for k, v in current.nodes.items()},
                "edges": [asdict(e) for e in current.edges]}
        temp = folder / ".writing"
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temp.replace(folder / f"v{number:06d}.json")
        for old in rows[MAX_VERSIONS - 1:]:
            (folder / f"v{old['number']:06d}.json").unlink(missing_ok=True)
        return number


def change(service: Any, map_id: str, label: str, action, *args, **kwargs):
    """Run one edit, keeping the map as it was before the first one."""
    with service._lock:
        if not list_versions(service, map_id):
            save_version(service, map_id, "Before changes")
        result = action(*args, **kwargs)
        save_version(service, map_id, label)
        return result


def restore_version(service: Any, map_id: str, number: int) -> None:
    with service._lock:
        data = json.loads((_folder(service, map_id) / f"v{int(number):06d}.json").read_text(encoding="utf-8"))
        current = service.store.get(map_id)
        current.nodes = {k: ResearchNode(**v) for k, v in data["nodes"].items()}
        current.edges = [ResearchEdge(**v) for v in data["edges"]]
        current.record("version_restored", None, {"number": number})
        service.store.save(current)
        save_version(service, map_id, f"Restored version {number}")
