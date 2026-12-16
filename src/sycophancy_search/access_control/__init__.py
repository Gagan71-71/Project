"""Access control for external testers: accounts, roles, workspace isolation,
response scrubbing, abuse limits, audit and retention.

Local single-user mode stays the default: with no ``FORMIDABLE_ACCESS_DIR``
configured nothing here is enforced except the response secret scrub. See
docs/TESTER_ACCESS_AND_SECURITY.md.
"""
from .abuse import AbuseControls, LimitProfile
from .accounts import LOCAL_PRINCIPAL, AccessPolicy, AccessStore, Principal
from .audit import AuditLog
from .errors import (AccessDenied, AccessError, AuthenticationRequired, LimitExceeded, NotInWorkspace,
                     UploadTooLarge)
from .gate import ACCESS_DIR_ENV, AccessControl, access_mode
from .response_guard import find_secret_leaks, present_for_role, scrub_payload
from .retention import RetentionPolicy, apply_retention, delete_workspace_data, export_workspace
from .roles import (ROLES, authorize_route, can_view_page, has_permission, require_permission,
                    visible_pages)
from .workspace_scope import ResourceRegistry, ScopedWorkspaceStore

__all__ = [
    "ACCESS_DIR_ENV", "AbuseControls", "AccessControl", "AccessDenied", "AccessError", "AccessPolicy",
    "AccessStore", "AuditLog", "AuthenticationRequired", "LOCAL_PRINCIPAL", "LimitExceeded", "LimitProfile",
    "NotInWorkspace", "Principal", "ROLES", "ResourceRegistry", "RetentionPolicy", "ScopedWorkspaceStore",
    "UploadTooLarge", "access_mode", "apply_retention", "authorize_route", "can_view_page",
    "delete_workspace_data", "export_workspace", "find_secret_leaks", "has_permission", "present_for_role",
    "require_permission", "scrub_payload", "visible_pages",
]
