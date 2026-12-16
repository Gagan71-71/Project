"""Exceptions shared by the access-control modules.

Every error carries a short, user-safe ``public_message``. Callers render that
message, never ``str(exc)`` of an arbitrary exception, so internal detail
(paths, hosts, secrets) does not reach a browser or API client.
"""
from __future__ import annotations


class AccessError(Exception):
    """Base class. ``status`` is the HTTP status an API layer should return."""

    status = 403
    public_message = "Access denied."

    def __init__(self, detail: str = "", *, public_message: str | None = None):
        super().__init__(detail or self.public_message)
        if public_message is not None:
            self.public_message = public_message


class AuthenticationRequired(AccessError):
    """No credentials, or credentials that are unknown, expired or revoked."""

    status = 401
    public_message = "Authentication required."


class AccessDenied(AccessError):
    """Authenticated, but the role does not hold the permission."""

    status = 403
    public_message = "Access denied."


class NotInWorkspace(AccessError):
    """A resource id from another workspace (or unknown). Rendered as 404 so
    the existence of other workspaces' resources is not disclosed."""

    status = 404
    public_message = "Not found."


class LimitExceeded(AccessError):
    """Rate limit, quota, upload limit or concurrency budget exhausted."""

    status = 429
    public_message = "Request limit reached. Try again later."

    def __init__(self, detail: str = "", *, retry_after: int | None = None, public_message: str | None = None):
        super().__init__(detail, public_message=public_message)
        self.retry_after = retry_after


class UploadTooLarge(LimitExceeded):
    status = 413
    public_message = "Upload exceeds the allowed size."
