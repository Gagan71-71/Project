"""Deny-by-default authorisation for roles, API routes and app pages."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from sycophancy_search.access_control import AccessDenied, authorize_route, can_view_page, has_permission
from sycophancy_search.access_control.roles import (API_ROUTE_PERMISSIONS, APP_PAGE_PERMISSIONS, PUBLIC_API_ROUTES,
                                                    ROLES, route_permission)

ROOT = Path(__file__).resolve().parents[2]


def test_unknown_role_permission_route_and_page_are_denied():
    assert not has_permission("superuser", "search.run")
    assert not has_permission(None, "search.run")
    assert not has_permission("administrator", "made.up.permission")
    with pytest.raises(AccessDenied):
        route_permission("GET", "/v1/not-a-route")
    with pytest.raises(AccessDenied):
        authorize_route("ghost", "GET", "/v1/projects")
    assert not can_view_page("administrator", "Secret Page")


@pytest.mark.parametrize("permission", ["view.diagnostics", "view.model_details", "view.prompts", "view.gateway",
                                        "engineering.actions", "audit.read", "admin.invite", "admin.users",
                                        "workspace.backup", "workspace.delete", "workspace.export"])
def test_tester_cannot_see_engineering_or_admin(permission):
    assert not has_permission("tester", permission)


def test_role_ladder():
    assert has_permission("researcher", "workspace.export") and not has_permission("researcher", "view.diagnostics")
    assert has_permission("operator", "view.diagnostics") and not has_permission("operator", "admin.invite")
    assert has_permission("administrator", "admin.invite")
    for role in ROLES:  # every role can do research
        assert has_permission(role, "search.run") and has_permission(role, "project.read")


@pytest.mark.parametrize("path", ["/v1/diagnostics", "/v1/admin/audit", "/v1/admin/invites", "/v1/admin/users/role",
                                  "/v1/workspace/export", "/v1/admin/workspace/delete"])
def test_tester_is_denied_engineering_and_admin_routes(path):
    method = "GET" if ("GET", path) in API_ROUTE_PERMISSIONS else "POST"
    with pytest.raises(AccessDenied):
        authorize_route("tester", method, path)


def test_every_api_server_route_is_in_the_permission_table():
    source = (ROOT / "api_server.py").read_text(encoding="utf-8")
    paths = set(re.findall(r"'(/v1/[a-z0-9/_-]*[a-z0-9])'", source))
    tabled = {p for _, p in API_ROUTE_PERMISSIONS} | {p for _, p in PUBLIC_API_ROUTES}
    assert paths and paths <= tabled, sorted(paths - tabled)


def test_every_app_page_has_a_permission():
    tree = ast.parse((ROOT / "app.py").read_text(encoding="utf-8"))
    pages = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Compare) and isinstance(node.left, ast.Name) and node.left.id == "page"
                and isinstance(node.comparators[0], ast.Constant)):
            pages.add(node.comparators[0].value)
    assert "Settings" in pages and "Access Admin" in pages
    assert pages <= set(APP_PAGE_PERMISSIONS), sorted(pages - set(APP_PAGE_PERMISSIONS))
    for hidden in ("Settings", "Access Admin", "Evidence Lab", "Scientific Assurance"):
        assert not can_view_page("tester", hidden)
