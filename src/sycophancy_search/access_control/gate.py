"""One facade that entry points (api_server.py, app.py) call.

Mode selection
--------------
* **Local single-user mode (default).** ``FORMIDABLE_ACCESS_DIR`` is unset:
  :meth:`AccessControl.from_env` returns ``None`` and the entry points behave
  exactly as before (the API keeps its shared ``RESEARCH_API_TOKEN``; the app
  has no sign-in). Responses are still scrubbed of configured secret values.
* **Invitation mode.** ``FORMIDABLE_ACCESS_DIR`` names a private directory
  holding ``access.json`` and ``audit.jsonl``. Every request needs a session;
  roles, workspace scoping, abuse limits and the audit log apply.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .abuse import AbuseControls, profiles_from_env
from .accounts import LOCAL_PRINCIPAL, AccessPolicy, AccessStore, Principal
from .audit import AuditLog
from .errors import AccessDenied
from .roles import require_permission
from .workspace_scope import ResourceRegistry, ScopedWorkspaceStore

ACCESS_DIR_ENV = "FORMIDABLE_ACCESS_DIR"


def access_mode(env: Mapping[str, str] | None = None) -> str:
    env = os.environ if env is None else env
    return "invitation" if str(env.get(ACCESS_DIR_ENV, "")).strip() else "local"


@dataclass
class AccessControl:
    accounts: AccessStore
    audit: AuditLog
    abuse: AbuseControls = field(default_factory=AbuseControls)

    def __post_init__(self) -> None:
        self.registry = ResourceRegistry(self.accounts)

    @classmethod
    def from_directory(cls, directory: str | os.PathLike[str], *, policy: AccessPolicy | None = None,
                       abuse: AbuseControls | None = None, **kwargs: Any) -> "AccessControl":
        accounts = AccessStore(directory, policy=policy, **kwargs)
        audit = AuditLog(Path(directory) / "audit.jsonl", **({"clock": kwargs["clock"]} if "clock" in kwargs else {}))
        return cls(accounts=accounts, audit=audit, abuse=abuse or AbuseControls())

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "AccessControl | None":
        env = os.environ if env is None else env
        directory = str(env.get(ACCESS_DIR_ENV, "")).strip()
        if not directory:
            return None
        return cls.from_directory(directory, policy=AccessPolicy.from_env(dict(env)),
                                  abuse=AbuseControls(profiles_from_env(env)))

    # ----------------------------------------------------------------- use
    def scoped_store(self, store: Any, principal: Principal) -> ScopedWorkspaceStore:
        if principal.local or not principal.workspace_id:
            raise AccessDenied("no workspace in session")
        return ScopedWorkspaceStore(store, self.registry, principal.workspace_id)

    def require(self, principal: Principal, permission: str, **audit_fields: Any) -> None:
        try:
            require_permission(principal.role, permission)
        except AccessDenied:
            self.audit.record("access.denied", outcome="denied", actor=principal.user_id, role=principal.role,
                              workspace_id=principal.workspace_id, session_id=principal.session_id,
                              detail={"permission": permission, **audit_fields})
            raise

    def log(self, event: str, principal: Principal, **kwargs: Any) -> dict[str, Any]:
        return self.audit.record(event, actor=principal.user_id, role=principal.role,
                                 workspace_id=principal.workspace_id, session_id=principal.session_id, **kwargs)


__all__ = ["ACCESS_DIR_ENV", "AccessControl", "LOCAL_PRINCIPAL", "access_mode"]
