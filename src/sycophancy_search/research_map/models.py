from __future__ import annotations
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from typing import Any
import uuid

def now() -> str:
    return datetime.now(timezone.utc).isoformat()

def uid(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"

@dataclass
class ResearchNode:
    id: str
    node_type: str  # saved_paper | research_direction | exploration | question | note
    title: str
    description: str = ""
    source: str = "user"  # user | PRI | import | system
    status: str = "active"  # active | parked | completed | rejected
    paper: dict[str, Any] = field(default_factory=dict)
    pri_payload: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)
    order: int = 0
    tags: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(cls, node_type: str, title: str, **kwargs):
        return cls(id=uid("node"), node_type=node_type, title=title, **kwargs)

@dataclass
class ResearchEdge:
    id: str
    source_id: str
    target_id: str
    relation: str = "explores"  # derived_from | explores | supports | challenges | follows | sibling_of
    label: str = ""
    created_at: str = field(default_factory=now)
    order: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def create(cls, source_id: str, target_id: str, relation: str = "explores", **kwargs):
        return cls(id=uid("edge"), source_id=source_id, target_id=target_id,
                   relation=relation, **kwargs)

@dataclass
class ResearchMap:
    id: str
    title: str
    root_node_id: str
    nodes: dict[str, ResearchNode] = field(default_factory=dict)
    edges: list[ResearchEdge] = field(default_factory=list)
    events: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = field(default_factory=now)
    updated_at: str = field(default_factory=now)
    version: int = 1

    @classmethod
    def from_saved_paper(cls, paper: dict[str, Any], title: str | None = None):
        paper_title = paper.get("title") or paper.get("name") or "Untitled saved paper"
        root = ResearchNode.create("saved_paper", paper_title, source="user", paper=dict(paper), order=0)
        m = cls(id=uid("map"), title=title or f"Research map — {paper_title}",
                root_node_id=root.id, nodes={root.id: root})
        m.record("paper_saved_as_map", root.id, {"paper_title": paper_title})
        return m

    def record(self, action: str, node_id: str | None = None, details: dict[str, Any] | None = None):
        self.events.append({"at": now(), "action": action, "node_id": node_id, "details": details or {}})
        self.updated_at = now()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "title": self.title, "root_node_id": self.root_node_id,
            "nodes": {k: asdict(v) for k, v in self.nodes.items()},
            "edges": [asdict(e) for e in self.edges], "events": self.events,
            "created_at": self.created_at, "updated_at": self.updated_at, "version": self.version
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]):
        nodes = {k: ResearchNode(**v) for k, v in data.get("nodes", {}).items()}
        edges = [ResearchEdge(**v) for v in data.get("edges", [])]
        return cls(id=data["id"], title=data["title"], root_node_id=data["root_node_id"],
                   nodes=nodes, edges=edges, events=data.get("events", []),
                   created_at=data.get("created_at", now()), updated_at=data.get("updated_at", now()),
                   version=data.get("version", 1))

    def validate(self):
        if self.root_node_id not in self.nodes:
            raise ValueError("Research map root node is missing")
        for e in self.edges:
            if e.source_id not in self.nodes or e.target_id not in self.nodes:
                raise ValueError(f"Edge {e.id} points to a missing node")
            if e.source_id == e.target_id:
                raise ValueError("Self-referencing edges are not allowed")
        # Prevent cycles: a research journey is a directed acyclic graph.
        adjacency = {n: [] for n in self.nodes}
        for e in self.edges:
            adjacency[e.source_id].append(e.target_id)
        visiting, visited = set(), set()
        def walk(n):
            if n in visiting: raise ValueError("Cycle detected in research map")
            if n in visited: return
            visiting.add(n)
            for child in adjacency[n]: walk(child)
            visiting.remove(n); visited.add(n)
        for n in adjacency: walk(n)
        return True
