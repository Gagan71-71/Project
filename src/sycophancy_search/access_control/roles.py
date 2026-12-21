"""Roles, permissions and deny-by-default authorisation.

Four roles, ordered by trust: ``tester`` < ``researcher`` < ``operator`` <
``administrator``. A permission is granted only if it is listed for the role
below; an unknown role, an unknown permission, an unknown API route or an
unknown page is denied. Nothing is inherited implicitly except through the
explicit tables here, so adding a route or page without adding it to a table
leaves it closed.
"""
from __future__ import annotations

from typing import Iterable

from .errors import AccessDenied

ROLES = ("tester", "researcher", "operator", "administrator")

# --------------------------------------------------------------- permissions
# Research use (available to every authenticated role).
RESEARCH_PERMISSIONS = frozenset({
    "search.run",            # literature / facet search
    "project.read",          # list and read projects in own workspace
    "project.write",         # create projects, save items, searches, artefacts
    "chat.use",
    "upload.dataset",
    "upload.document",
    "evidence.run",          # claim verification, extraction, IASR/PRI, contradiction
    "map.use",
})
# Researcher adds: workspace export and engineering-adjacent research views
# whose output can include model identifiers (Evidence Lab, Scientific Assurance).
RESEARCHER_EXTRA = frozenset({
    "workspace.export",
    "view.model_details",    # model names inside research outputs (e.g. manifests)
})
# Operator adds engineering visibility, never account administration.
OPERATOR_EXTRA = frozenset({
    "view.diagnostics",      # provider/model diagnostics, capability status, raw errors
    "view.prompts",
    "view.gateway",          # gateway / verifier URLs and model configuration
    "engineering.actions",   # settings page, monitoring set-up, link audits
    "session.revoke_any",    # operator can cut off a session during an incident
    "audit.read",
})
ADMIN_EXTRA = frozenset({
    "admin.invite",
    "admin.users",           # disable users, change roles
    "admin.workspaces",      # create workspaces, assign legacy resources
    "workspace.delete",
    "workspace.backup",      # whole-store backup and restore (all workspaces)
    "retention.apply",
})

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "tester": RESEARCH_PERMISSIONS,
    "researcher": RESEARCH_PERMISSIONS | RESEARCHER_EXTRA,
    "operator": RESEARCH_PERMISSIONS | RESEARCHER_EXTRA | OPERATOR_EXTRA,
    "administrator": RESEARCH_PERMISSIONS | RESEARCHER_EXTRA | OPERATOR_EXTRA | ADMIN_EXTRA,
}
ALL_PERMISSIONS = frozenset().union(*ROLE_PERMISSIONS.values())


def validate_role(role: str) -> str:
    if role not in ROLES:
        raise ValueError(f"Unknown role. Choose one of: {', '.join(ROLES)}.")
    return role


def has_permission(role: str | None, permission: str) -> bool:
    """Deny by default: unknown role or unknown permission is False."""
    return permission in ROLE_PERMISSIONS.get(str(role), frozenset())


def require_permission(role: str | None, permission: str) -> None:
    if not has_permission(role, permission):
        raise AccessDenied(f"role {role!r} lacks {permission!r}")


# ------------------------------------------------------------- API routes
# (method, path) -> permission. ``None`` means "authenticated, no further
# permission"; a route missing from this table is denied.
API_ROUTE_PERMISSIONS: dict[tuple[str, str], str | None] = {
    ("GET", "/v1/me"): None,
    ("POST", "/v1/auth/logout"): None,
    ("GET", "/v1/projects"): "project.read",
    ("GET", "/v1/tools"): "search.run",
    ("POST", "/v1/search"): "search.run",
    ("POST", "/v1/project/context"): "project.read",
    ("POST", "/v1/project/roadmap"): "project.read",
    ("POST", "/v1/project/citation-map"): "project.read",
    ("POST", "/v1/evidence/verify"): "evidence.run",
    ("POST", "/v1/evidence/context"): "evidence.run",
    ("POST", "/v1/project/collections"): "project.read",
    ("POST", "/v1/project/collections/get"): "project.read",
    ("POST", "/v1/project/collections/analyse"): "project.read",
    ("POST", "/v1/project/collections/export"): "project.read",
    ("POST", "/v1/project/collections/create"): "project.write",
    ("POST", "/v1/project/collections/update"): "project.write",
    ("POST", "/v1/project/collections/add"): "project.write",
    ("POST", "/v1/project/collections/remove"): "project.write",
    ("POST", "/v1/project/collections/recover"): "project.write",
    ("POST", "/v1/project/collections/delete"): "project.write",
    ("POST", "/v1/evidence/extract"): "evidence.run",
    ("POST", "/v1/evidence/contradiction"): "evidence.run",
    ("POST", "/v1/iasr"): "evidence.run",
    ("POST", "/v1/pri"): "evidence.run",
    ("POST", "/v1/causal/answer"): "evidence.run",
    ("POST", "/v1/workspace/export"): "workspace.export",
    ("GET", "/v1/diagnostics"): "view.diagnostics",
    ("GET", "/v1/admin/audit"): "audit.read",
    ("POST", "/v1/admin/sessions/revoke"): "session.revoke_any",
    ("POST", "/v1/admin/invites"): "admin.invite",
    ("POST", "/v1/admin/users/disable"): "admin.users",
    ("POST", "/v1/admin/users/role"): "admin.users",
    ("POST", "/v1/admin/workspace/delete"): "workspace.delete",
    ("POST", "/v1/admin/retention/apply"): "retention.apply",
}
# Routes that need no session at all (still rate limited per client address).
PUBLIC_API_ROUTES = frozenset({("GET", "/health"), ("POST", "/v1/auth/login"), ("POST", "/v1/auth/redeem")})

_UNKNOWN = object()


def route_permission(method: str, path: str):
    """Return the permission for a route, or raise AccessDenied when unlisted."""
    value = API_ROUTE_PERMISSIONS.get((method.upper(), path), _UNKNOWN)
    if value is _UNKNOWN:
        raise AccessDenied(f"route {method} {path} is not in the permission table")
    return value


def authorize_route(role: str | None, method: str, path: str) -> None:
    permission = route_permission(method, path)
    if role not in ROLES:
        raise AccessDenied("unknown role")
    if permission is not None:
        require_permission(role, permission)


# -------------------------------------------------------------- app pages
# Streamlit page -> permission needed to open it. A page not listed is closed.
APP_PAGE_PERMISSIONS: dict[str, str] = {
    "New Research": "search.run",
    "Research Facets": "search.run",  # "Source Tools", opened from New Research
    "Access & Evidence": "evidence.run",
    "Systematic Review": "project.write",
    "Projects": "project.read",
    "Chats": "chat.use",
    "Saved Papers": "project.read",
    "Plugins": "search.run",
    "Trash": "project.write",
    "Research Map": "map.use",
    # "Plan & Write" shows Research Map and the Manuscript Workspace together.
    "Plan & Write": "map.use",
    # The Manuscript Workspace holds the output roadmap formerly under Research Map,
    # so it keeps the same permission.
    "Write": "map.use",
    # Evidence Lab shows local-verifier configuration; Scientific Assurance
    # manifests embed prompts and model identifiers.
    "Evidence Lab": "view.model_details",
    "Scientific Assurance": "view.model_details",
    "Settings": "engineering.actions",
    "Access Admin": "audit.read",
}


def can_view_page(role: str | None, page: str) -> bool:
    permission = APP_PAGE_PERMISSIONS.get(page)
    return permission is not None and has_permission(role, permission)


def visible_pages(role: str | None, pages: Iterable[str]) -> list[str]:
    return [page for page in pages if can_view_page(role, page)]
