"""Append-only, hash-chained audit log (JSON Lines).

Each line records who did what, in which workspace, to which resource, and
with what outcome. Lines are chained with SHA-256 (``prev`` + canonical
record), so an edited, removed or reordered line is detected by
:meth:`AuditLog.verify`. The log never stores credentials: ``detail`` is
passed through the secret scrubber, keys such as ``token`` or ``passphrase``
are dropped, strings are bounded, and invite/session *ids* (not tokens) are
used to refer to credentials.

The chain proves internal consistency of the file only; someone who can
rewrite the whole file can rebuild the chain. Shipping the log to storage the
application cannot rewrite is a deployment decision (not made here).
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from filelock import FileLock

from .response_guard import scrub_payload

AUDIT_EVENTS = frozenset({
    "auth.login", "auth.login_failed", "auth.logout", "auth.invite_created", "auth.invite_redeemed",
    "auth.invite_revoked", "auth.session_revoked", "auth.session_rejected",
    "data.access", "data.upload", "data.export", "data.delete",
    "admin.change", "investigation.action", "access.denied", "limit.exceeded", "retention.apply",
})
OUTCOMES = frozenset({"success", "failure", "denied"})
GENESIS = "0" * 64
_MAX_STRING = 300


def _canonical(record: dict[str, Any]) -> str:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _bound(value: Any, depth: int = 0) -> Any:
    if depth > 4:
        return "<truncated>"
    if isinstance(value, dict):
        return {str(k)[:80]: _bound(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, (list, tuple)):
        return [_bound(v, depth + 1) for v in list(value)[:40]]
    if isinstance(value, str):
        return value if len(value) <= _MAX_STRING else value[:_MAX_STRING] + "…"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:_MAX_STRING]


class AuditLog:
    def __init__(self, path: str | os.PathLike[str], *,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.path = Path(path).absolute()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self._lock = FileLock(str(self.path) + ".lock", timeout=30)

    def _last(self) -> tuple[int, str]:
        if not self.path.exists():
            return 0, GENESIS
        last = None
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    last = line
        if last is None:
            return 0, GENESIS
        row = json.loads(last)
        return int(row["seq"]), row["hash"]

    def record(self, event: str, *, outcome: str = "success", actor: str | None = None,
               role: str | None = None, workspace_id: str | None = None, session_id: str | None = None,
               resource_kind: str | None = None, resource_id: str | None = None,
               detail: dict[str, Any] | None = None, client: str | None = None) -> dict[str, Any]:
        if event not in AUDIT_EVENTS:
            raise ValueError(f"Unknown audit event {event!r}")
        if outcome not in OUTCOMES:
            raise ValueError(f"Unknown audit outcome {outcome!r}")
        body = {
            "at": self.clock().astimezone(timezone.utc).isoformat(), "event": event, "outcome": outcome,
            "actor": actor, "role": role, "workspace_id": workspace_id, "session_ref": session_id,
            "resource": {"kind": resource_kind, "id": resource_id} if resource_kind else None,
            "client": client, "detail": _bound(scrub_payload(detail or {})),
        }
        with self._lock:
            seq, prev = self._last()
            body["seq"] = seq + 1
            body["prev"] = prev
            body["hash"] = hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(_canonical(body) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.chmod(self.path, 0o600)
            except OSError:
                pass
        return body

    def entries(self) -> Iterator[dict[str, Any]]:
        if not self.path.exists():
            return
        with self.path.open(encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    yield json.loads(line)

    def verify(self) -> dict[str, Any]:
        """Check the hash chain. Returns ``{"ok": bool, "entries": n, "problem": ...}``."""
        prev, expected_seq, count = GENESIS, 1, 0
        for row in self.entries():
            count += 1
            claimed = row.get("hash")
            body = {k: v for k, v in row.items() if k != "hash"}
            if row.get("prev") != prev or row.get("seq") != expected_seq:
                return {"ok": False, "entries": count, "problem": f"chain break at seq {row.get('seq')}"}
            actual = hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()
            if actual != claimed:
                return {"ok": False, "entries": count, "problem": f"hash mismatch at seq {row.get('seq')}"}
            prev, expected_seq = claimed, expected_seq + 1
        return {"ok": True, "entries": count, "problem": None}

    def query(self, *, workspace_id: str | None = None, actor: str | None = None,
              events: Iterable[str] | None = None, limit: int = 500) -> list[dict[str, Any]]:
        wanted = set(events or ())
        rows = [row for row in self.entries()
                if (workspace_id is None or row.get("workspace_id") == workspace_id)
                and (actor is None or row.get("actor") == actor)
                and (not wanted or row.get("event") in wanted)]
        return rows[-max(1, min(limit, 5000)):]

    def purge_before(self, cutoff: datetime) -> int:
        """Retention: drop entries older than ``cutoff`` and re-chain the rest.

        The first kept entry records how many were dropped, so the purge itself
        stays visible.
        """
        with self._lock:
            rows = list(self.entries())
            keep = [r for r in rows if datetime.fromisoformat(r["at"]) >= cutoff]
            dropped = len(rows) - len(keep)
            if not dropped:
                return 0
            prev = GENESIS
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as handle:
                marker = {"at": self.clock().astimezone(timezone.utc).isoformat(), "event": "retention.apply",
                          "outcome": "success", "actor": "system", "role": None, "workspace_id": None,
                          "session_ref": None, "resource": None, "client": None,
                          "detail": {"audit_entries_purged": dropped, "cutoff": cutoff.isoformat()}}
                for seq, body in enumerate([marker] + [{k: v for k, v in r.items() if k not in {"hash", "prev", "seq"}} for r in keep], 1):
                    body["seq"], body["prev"] = seq, prev
                    body["hash"] = hashlib.sha256((prev + _canonical(body)).encode("utf-8")).hexdigest()
                    prev = body["hash"]
                    handle.write(_canonical(body) + "\n")
            os.replace(tmp, self.path)
            return dropped
