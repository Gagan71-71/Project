"""Helpers the Streamlit app calls; no Streamlit import, so they are unit-testable.

Every helper is a no-op in local single-user mode (``access is None``), which
keeps the app's behaviour unchanged when no access configuration exists.
"""
from __future__ import annotations

from typing import Any, Iterable, MutableMapping

from .accounts import Principal
from .errors import AccessError
from .gate import AccessControl

SEEN_UPLOADS_KEY = "_access_seen_upload_ids"


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def upload_violation(access: AccessControl | None, principal: Principal, uploaded: Any,
                     session_state: MutableMapping[str, Any], *, label: str = "") -> str | None:
    """Enforce role upload limits on Streamlit ``UploadedFile`` objects.

    Each file is checked and audited once per session (Streamlit re-runs the
    script on every interaction and would otherwise count a file many times).
    Returns a user-safe message when the upload must be refused.
    """
    if access is None:
        return None
    seen: set[str] = session_state.setdefault(SEEN_UPLOADS_KEY, set())
    for item in _as_list(uploaded):
        file_id = str(getattr(item, "file_id", "") or f"{getattr(item, 'name', '')}:{getattr(item, 'size', '')}")
        if file_id in seen:
            continue
        size = int(getattr(item, "size", 0) or 0)
        try:
            access.require(principal, "upload.document", label=label)
            access.abuse.check_upload(principal.user_id, principal.role, size)
        except AccessError as exc:
            access.log("limit.exceeded" if exc.status in (413, 429) else "access.denied", principal,
                       outcome="denied", detail={"upload": label, "bytes": size})
            return exc.public_message
        seen.add(file_id)
        access.log("data.upload", principal, resource_kind="document", resource_id=file_id[:120],
                   detail={"uploader": label, "bytes": size, "file_name": str(getattr(item, "name", ""))[:120]})
    return None


def action_violation(access: AccessControl | None, principal: Principal, action: str, *,
                     expensive: bool = True, permission: str = "search.run") -> str | None:
    """Rate limit, quota and permission check for a button that starts work."""
    if access is None:
        return None
    try:
        access.require(principal, permission, action=action)
        access.abuse.check_request(principal.user_id, principal.role, expensive=expensive)
    except AccessError as exc:
        if exc.status == 429:
            access.log("limit.exceeded", principal, outcome="denied", detail={"action": action})
        return exc.public_message
    access.log("investigation.action", principal, detail={"action": action})
    return None


def nav_for(access: AccessControl | None, role: str, pages: Iterable[str]) -> list[str]:
    from .roles import visible_pages

    pages = list(pages)
    if access is not None:
        pages.append("Access Admin")
    return visible_pages(role, pages)
