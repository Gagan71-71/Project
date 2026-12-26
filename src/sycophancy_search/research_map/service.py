from __future__ import annotations
from typing import Any
from functools import wraps
from filelock import FileLock
from .models import ResearchMap, ResearchNode, ResearchEdge


def _map_locked(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapped
class ResearchMapService:
    def __init__(self, store):
        self.store=store
        self._lock=FileLock(str(self.store.directory/".research-map.lock"), timeout=30)

    @_map_locked
    def create_from_saved_paper(self, paper: dict[str,Any]) -> ResearchMap:
        m=ResearchMap.from_saved_paper(paper)
        self.store.save(m); return m

    @_map_locked
    def create_from_research_item(self, item: Any) -> ResearchMap:
        """Create a saved map from any normalized facet record."""
        payload = item.to_map_payload() if hasattr(item, "to_map_payload") else dict(item)
        m = ResearchMap.from_saved_paper(payload)
        root = m.nodes[m.root_node_id]
        root.node_type = "research_item"
        root.source = str(payload.get("provider") or "import")
        root.paper = payload
        facet = str(payload.get("facet") or payload.get("record_type") or "unknown")
        root.tags = [facet]
        root.metadata = {"facet": facet, "record_id": payload.get("record_id", "")}
        m.record("research_item_saved_as_map", root.id, {"facet": facet, "record_id": payload.get("record_id")})
        self.store.save(m)
        return m

    @_map_locked
    def attach_research_item(self, map_id: str, parent_id: str, item: Any,
                             relation: str = "references") -> ResearchNode:
        """Attach a typed record from any facet to an existing research graph."""
        m = self.store.get(map_id)
        if parent_id not in m.nodes:
            raise KeyError(parent_id)
        payload = item.to_map_payload() if hasattr(item, "to_map_payload") else dict(item)
        title = str(payload.get("title") or "Untitled research item")
        facet = str(payload.get("facet") or payload.get("record_type") or "unknown")
        siblings = [e for e in m.edges if e.source_id == parent_id]
        node = ResearchNode.create("research_item", title, source=str(payload.get("provider") or "import"),
                                   paper=payload, order=len(siblings), tags=[facet],
                                   metadata={"facet": facet, "record_id": payload.get("record_id", "")})
        m.nodes[node.id] = node
        m.edges.append(ResearchEdge.create(parent_id, node.id, relation=relation, order=len(siblings),
                                           metadata={"facet": facet, "record_id": payload.get("record_id", "")}))
        m.record("research_item_attached", node.id, {"parent_id": parent_id, "facet": facet})
        self.store.save(m)
        return node

    @_map_locked
    def add_direction(self, map_id: str, parent_id: str, title: str, description: str = "",
                      source: str = "user", pri_payload: dict | None = None,
                      relation: str = "explores", tags: list[str] | None = None) -> ResearchNode:
        m=self.store.get(map_id)
        if parent_id not in m.nodes: raise KeyError(parent_id)
        siblings=[e for e in m.edges if e.source_id==parent_id]
        node=ResearchNode.create("research_direction",title,description=description,source=source,
                                 pri_payload=pri_payload or {},order=len(siblings),tags=tags or [])
        m.nodes[node.id]=node
        m.edges.append(ResearchEdge.create(parent_id,node.id,relation=relation,order=len(siblings)))
        m.record("direction_added",node.id,{"parent_id":parent_id,"source":source,"relation":relation})
        self.store.save(m); return node

    @_map_locked
    def add_nested_exploration(self, map_id: str, parent_id: str, title: str,
                               description: str = "", source: str = "user",
                               pri_payload: dict | None = None) -> ResearchNode:
        m=self.store.get(map_id)
        if parent_id not in m.nodes: raise KeyError(parent_id)
        siblings=[e for e in m.edges if e.source_id==parent_id]
        node=ResearchNode.create("exploration",title,description=description,source=source,
                                 pri_payload=pri_payload or {},order=len(siblings))
        m.nodes[node.id]=node
        m.edges.append(ResearchEdge.create(parent_id,node.id,relation="contains",order=len(siblings)))
        m.record("nested_exploration_added",node.id,{"parent_id":parent_id,"source":source})
        self.store.save(m); return node

    @_map_locked
    def attach_saved_paper(self, map_id: str, parent_id: str, paper: dict[str,Any]) -> ResearchNode:
        m=self.store.get(map_id)
        if parent_id not in m.nodes: raise KeyError(parent_id)
        title=paper.get("title") or "Untitled saved paper"
        siblings=[e for e in m.edges if e.source_id==parent_id]
        node=ResearchNode.create("saved_paper",title,source="user",paper=dict(paper),order=len(siblings))
        m.nodes[node.id]=node
        m.edges.append(ResearchEdge.create(parent_id,node.id,relation="references",order=len(siblings)))
        m.record("saved_paper_attached",node.id,{"parent_id":parent_id})
        self.store.save(m); return node

    @_map_locked
    def add_pri_results(self, map_id: str, parent_id: str, pri_result: dict[str,Any]) -> list[ResearchNode]:
        """Persist PRI directions as child branches; each direction can later contain nested explorations."""
        created=[]
        directions=pri_result.get("directions") or pri_result.get("recommendations") or []
        for item in directions:
            if isinstance(item,str): item={"title":item}
            title=item.get("title") or item.get("label") or item.get("direction") or item.get("question") or "Untitled PRI direction"
            created.append(self.add_direction(map_id,parent_id,title,
                description=item.get("description",""),source="PRI",pri_payload=dict(item),
                relation="PRI_suggested"))
        return created

    @_map_locked
    def update_node(self, map_id: str, node_id: str, *, title: str | None = None,
                    description: str | None = None, status: str | None = None,
                    tags: list[str] | None = None):
        m=self.store.get(map_id); n=m.nodes[node_id]
        before={"title":n.title,"description":n.description,"status":n.status}
        if title is not None: n.title=title
        if description is not None: n.description=description
        if status is not None:
            if status not in {"active","parked","completed","rejected"}: raise ValueError("Invalid status")
            n.status=status
        if tags is not None: n.tags=tags
        from .models import now
        n.updated_at=now()
        m.record("node_updated",node_id,{"before":before,"after":{"title":n.title,"description":n.description,"status":n.status}})
        self.store.save(m); return n

    @_map_locked
    def move_node(self, map_id: str, node_id: str, new_parent_id: str, relation: str = "explores"):
        m=self.store.get(map_id)
        if node_id==m.root_node_id: raise ValueError("Cannot move the root paper")
        if node_id not in m.nodes or new_parent_id not in m.nodes: raise KeyError("Node not found")
        old=[e for e in m.edges if e.target_id==node_id]
        m.edges=[e for e in m.edges if e.target_id!=node_id]
        siblings=[e for e in m.edges if e.source_id==new_parent_id]
        m.edges.append(ResearchEdge.create(new_parent_id,node_id,relation=relation,order=len(siblings)))
        try: m.validate()
        except ValueError:
            m.edges=[e for e in m.edges if e.target_id!=node_id]+old
            raise
        m.record("node_reparented",node_id,{"new_parent_id":new_parent_id})
        self.store.save(m)

    @_map_locked
    def insert_above(self, map_id: str, node_id: str, title: str, description: str = "") -> ResearchNode:
        """Put a new topic between a node and its parent."""
        m = self.store.get(map_id)
        if node_id == m.root_node_id:
            raise ValueError("Nothing can be placed above the main paper")
        if node_id not in m.nodes:
            raise KeyError(node_id)
        position = next(i for i, e in enumerate(m.edges) if e.target_id == node_id)
        old = m.edges[position]
        node = ResearchNode.create("research_direction", title, description=description, order=old.order)
        m.nodes[node.id] = node
        m.edges[position] = ResearchEdge.create(old.source_id, node.id, relation="explores", order=old.order)
        m.edges.append(ResearchEdge.create(node.id, node_id, relation=old.relation, metadata=old.metadata))
        m.record("parent_inserted", node.id, {"child_id": node_id})
        self.store.save(m)
        return node

    @_map_locked
    def delete_branch(self, map_id: str, node_id: str) -> int:
        """Remove a node and everything under it. The main paper stays."""
        m = self.store.get(map_id)
        if node_id == m.root_node_id:
            raise ValueError("The main paper cannot be deleted")
        if node_id not in m.nodes:
            raise KeyError(node_id)
        gone = {node_id}
        while True:
            more = {e.target_id for e in m.edges if e.source_id in gone} - gone
            if not more:
                break
            gone |= more
        title = m.nodes[node_id].title
        for nid in gone:
            del m.nodes[nid]
        m.edges = [e for e in m.edges if e.source_id not in gone and e.target_id not in gone]
        m.record("branch_deleted", node_id, {"title": title, "removed": len(gone)})
        self.store.save(m)
        return len(gone)

    def export(self, map_id: str) -> dict:
        m=self.store.get(map_id); m.validate(); return m.to_dict()

    def to_mermaid(self, map_id: str) -> str:
        m=self.store.get(map_id)
        def safe(s): return s.replace('"',"'").replace("\\n"," ")[:90]
        lines=["flowchart TD"]
        for n in m.nodes.values():
            shape=f'{n.id}["{safe(n.title)}"]'
            if n.node_type=="saved_paper": shape=f'{n.id}(["{safe(n.title)}"])'
            elif n.node_type=="exploration": shape=f'{n.id}{{"{safe(n.title)}"}}'
            lines.append("  "+shape)
        for e in sorted(m.edges,key=lambda x:(x.source_id,x.order)):
            lines.append(f'  {e.source_id} -->|"{safe(e.relation)}"| {e.target_id}')
        return "\n".join(lines)
