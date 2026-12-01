from __future__ import annotations
import json, os, tempfile, re
from pathlib import Path
from typing import Any
from .models import ResearchMap, ResearchNode, ResearchEdge, now

class ResearchMapStore:
    """JSON-backed local store. Each map is an atomic, independently persisted document."""
    def __init__(self, directory: str | os.PathLike = "data/workspace/research_maps"):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, map_id: str) -> Path:
        if not re.fullmatch(r"map_[0-9a-f]{12}", str(map_id or "")):
            raise ValueError("Invalid map id")
        target = self.directory / f"{map_id}.json"
        if target.is_symlink():
            raise ValueError("Research map files cannot be symlinks")
        return target

    def save(self, research_map: ResearchMap) -> None:
        research_map.validate()
        research_map.updated_at = now()
        target = self._path(research_map.id)
        fd, temp = tempfile.mkstemp(prefix=".map-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(research_map.to_dict(), f, ensure_ascii=False, indent=2)
                f.flush(); os.fsync(f.fileno())
            os.replace(temp, target)
        finally:
            if os.path.exists(temp): os.unlink(temp)

    def get(self, map_id: str) -> ResearchMap:
        with self._path(map_id).open(encoding="utf-8") as f:
            return ResearchMap.from_dict(json.load(f))

    def list_maps(self) -> list[dict[str, Any]]:
        rows=[]
        for p in self.directory.glob("*.json"):
            if p.is_symlink():
                continue
            try:
                with p.open(encoding="utf-8") as f: d=json.load(f)
                rows.append({"id":d["id"],"title":d["title"],"updated_at":d.get("updated_at"),
                             "node_count":len(d.get("nodes",{})),"edge_count":len(d.get("edges",[]))})
            except (OSError, ValueError, KeyError): continue
        return sorted(rows,key=lambda x:x.get("updated_at") or "",reverse=True)

    def delete(self, map_id: str) -> None:
        p=self._path(map_id)
        if p.exists(): p.unlink()
