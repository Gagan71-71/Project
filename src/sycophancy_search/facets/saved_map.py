"""Move facet search results into a Saved Map, only on an explicit user choice.

Nothing is imported automatically. The caller passes the records the user
ticked; each one keeps its facet, identifiers, provenance, access and licence
state on the map node. Re-importing a record that is already on the map is
skipped and reported, so a second click never duplicates nodes.
"""
from __future__ import annotations

from typing import Any, Iterable

from ..unified_research_item import UnifiedResearchItem


def _record_ids_on_map(research_map: Any) -> set[str]:
    ids = set()
    for node in research_map.nodes.values():
        rid = (node.metadata or {}).get("record_id")
        if rid:
            ids.add(str(rid))
    return ids


def import_items_to_map(service: Any, store: Any, items: Iterable[UnifiedResearchItem], *,
                        map_id: str | None = None, relation: str = "references") -> dict[str, Any]:
    """Add the chosen items to an existing map, or create a new map from the first one.

    Returns the map id and, for every item, whether it was added or skipped and why.
    """
    chosen = list(items)
    if not chosen:
        raise ValueError("Select at least one result to add to the map.")
    outcome: list[dict[str, Any]] = []
    if map_id is None:
        first, rest = chosen[0], chosen[1:]
        created = service.create_from_research_item(first)
        map_id = created.id
        outcome.append({"record_id": first.record_id, "title": first.title, "status": "added_as_map_root"})
    else:
        rest = chosen
    research_map = store.get(map_id)
    existing = _record_ids_on_map(research_map)
    for item in rest:
        if item.record_id in existing:
            outcome.append({"record_id": item.record_id, "title": item.title, "status": "skipped_already_on_map"})
            continue
        service.attach_research_item(map_id, research_map.root_node_id, item, relation=relation)
        existing.add(item.record_id)
        outcome.append({"record_id": item.record_id, "title": item.title, "status": "added"})
    return {"map_id": map_id, "items": outcome,
            "added": sum(o["status"] in {"added", "added_as_map_root"} for o in outcome),
            "skipped": sum(o["status"].startswith("skipped") for o in outcome)}


def result_row(ranked: dict[str, Any]) -> dict[str, Any]:
    """Flatten one ranked result for display without inventing values."""
    item: UnifiedResearchItem = ranked["item"]
    ids = ", ".join(f"{k}: {v}" for k, v in sorted(item.identifiers.items()) if k != "url") or "none from source"
    return {"rank": ranked.get("rank"), "facet": item.facet, "title": item.title, "provider": item.provider,
            "record_type": item.record_type, "identifiers": ids, "access": item.access_status,
            "licence": item.license_status,
            "verification": (item.verification or {}).get("status", "unverified"),
            "relevance": ranked["relevance"]["relevance"], "why": ranked.get("why_retrieved", ""),
            "record_id": item.record_id}
