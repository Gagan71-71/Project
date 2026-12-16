"""Invitation-only accounts, passphrases and sessions, stored in one JSON file.

Design rules:

* **Invitation only.** An account exists only after an administrator-created
  invite is redeemed by the invited email address. Invite tokens are random
  (256 bits), shown once, stored only as SHA-256 hashes, single use and
  expiring. Revoked, used or expired invites are refused.
* **Passphrases** are stored with ``hashlib.scrypt`` and a per-user salt;
  failed logins lock the account for a while. Unknown and wrong-passphrase
  logins return the same error after the same amount of work.
* **Sessions** are random bearer tokens, stored only as SHA-256 hashes, with an
  absolute expiry and an idle expiry, and can be revoked one by one, per user,
  or all at once. Disabling a user revokes all their sessions.
* Nothing returned by the public methods contains a hash or a salt.

The file is guarded by an OS file lock (the same ``filelock`` the workspace
store uses) and written atomically. This is a single-host store for a small
closed test; it is not a multi-region identity provider, and MFA is not
implemented (see docs/TESTER_ACCESS_AND_SECURITY.md).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from filelock import FileLock

from .errors import AccessDenied, AuthenticationRequired, LimitExceeded
from .roles import validate_role

SCHEMA = "formidable-access-v1"
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,253}\.[^@\s]{2,63}$")
MIN_PASSPHRASE_CHARS = 12
MAX_PASSPHRASE_CHARS = 1024


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _parse(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def hash_token(token: str) -> str:
    """SHA-256 of a high-entropy random token (not used for passphrases)."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def normalize_email(email: str) -> str:
    value = str(email or "").strip().casefold()
    if not _EMAIL_RE.fullmatch(value):
        raise ValueError("A valid email address is required.")
    return value


@dataclass(frozen=True)
class AccessPolicy:
    invite_ttl: timedelta = timedelta(days=7)
    session_ttl: timedelta = timedelta(hours=12)
    session_idle_ttl: timedelta = timedelta(minutes=60)
    max_failed_logins: int = 5
    lockout: timedelta = timedelta(minutes=15)
    # scrypt cost; tests may lower n for speed, production keeps the default.
    kdf_n: int = 2 ** 14
    kdf_r: int = 8
    kdf_p: int = 1

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "AccessPolicy":
        env = os.environ if env is None else env

        def minutes(name: str, default: timedelta) -> timedelta:
            raw = str(env.get(name, "")).strip()
            if not raw:
                return default
            value = int(raw)
            if value <= 0:
                raise ValueError(f"{name} must be a positive number of minutes")
            return timedelta(minutes=value)

        return cls(invite_ttl=minutes("FORMIDABLE_INVITE_TTL_MINUTES", cls.invite_ttl),
                   session_ttl=minutes("FORMIDABLE_SESSION_TTL_MINUTES", cls.session_ttl),
                   session_idle_ttl=minutes("FORMIDABLE_SESSION_IDLE_MINUTES", cls.session_idle_ttl))


@dataclass(frozen=True)
class Principal:
    """Who is making a request. ``workspace_id`` is ``None`` only in local mode."""

    user_id: str
    email: str
    role: str
    workspace_id: str | None
    session_id: str | None = None
    local: bool = False
    workspaces: tuple[str, ...] = field(default_factory=tuple)

    def public(self) -> dict[str, Any]:
        return {"user_id": self.user_id, "email": self.email, "role": self.role,
                "workspace_id": self.workspace_id, "workspaces": list(self.workspaces),
                "local_mode": self.local}


LOCAL_PRINCIPAL = Principal(user_id="local", email="local@localhost", role="administrator",
                            workspace_id=None, local=True)


def _empty() -> dict[str, Any]:
    return {"schema": SCHEMA, "workspaces": {}, "users": {}, "invites": {}, "sessions": {}, "resources": {}}


class AccessStore:
    """JSON-file account, invite, session and resource-ownership registry."""

    def __init__(self, directory: str | os.PathLike[str], *, policy: AccessPolicy | None = None,
                 clock: Callable[[], datetime] = utcnow):
        self.root = Path(directory).absolute()
        self.root.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.root, 0o700)
        except OSError:
            pass
        self.path = self.root / "access.json"
        self.policy = policy or AccessPolicy()
        self.clock = clock
        self._lock = FileLock(str(self.root / ".access.lock"), timeout=30)

    # ------------------------------------------------------------ persistence
    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return _empty()
        with self.path.open(encoding="utf-8") as handle:
            data = json.load(handle)
        if data.get("schema") != SCHEMA:
            raise ValueError("Unsupported access store schema")
        for key, value in _empty().items():
            data.setdefault(key, value)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        fd, tmp = tempfile.mkstemp(prefix=".access-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def read(self) -> dict[str, Any]:
        with self._lock:
            return self._load()

    def transaction(self):
        store = self

        class _Txn:
            def __enter__(self_inner):
                store._lock.acquire()
                self_inner.data = store._load()
                return self_inner.data

            def __exit__(self_inner, exc_type, exc, tb):
                try:
                    if exc_type is None:
                        store._save(self_inner.data)
                finally:
                    store._lock.release()
                return False

        return _Txn()

    # ------------------------------------------------------------- workspaces
    def create_workspace(self, name: str, *, created_by: str = "local") -> dict[str, Any]:
        name = str(name or "").strip()
        if not name or len(name) > 120:
            raise ValueError("Workspace name must be 1 to 120 characters.")
        with self.transaction() as data:
            if any(w["name"].casefold() == name.casefold() and w["status"] == "active" for w in data["workspaces"].values()):
                raise ValueError("A workspace with this name already exists.")
            row = {"id": "ws_" + uuid.uuid4().hex[:12], "name": name, "status": "active",
                   "created_at": _iso(self.clock()), "created_by": created_by}
            data["workspaces"][row["id"]] = row
            return dict(row)

    def get_workspace(self, workspace_id: str) -> dict[str, Any]:
        row = self.read()["workspaces"].get(str(workspace_id))
        if not row:
            raise KeyError("Unknown workspace")
        return dict(row)

    def list_workspaces(self) -> list[dict[str, Any]]:
        return [dict(w) for w in self.read()["workspaces"].values()]

    # ---------------------------------------------------------------- invites
    def create_invite(self, email: str, role: str, workspace_id: str, *, created_by: str,
                      ttl: timedelta | None = None) -> tuple[str, dict[str, Any]]:
        """Return ``(raw_token, invite_record)``. The raw token is never stored."""
        email = normalize_email(email)
        validate_role(role)
        token = secrets.token_urlsafe(32)
        now = self.clock()
        with self.transaction() as data:
            workspace = data["workspaces"].get(workspace_id)
            if not workspace or workspace["status"] != "active":
                raise ValueError("Invites must name an active workspace.")
            row = {"id": "inv_" + uuid.uuid4().hex[:12], "token_hash": hash_token(token), "email": email,
                   "role": role, "workspace_id": workspace_id, "created_by": created_by,
                   "created_at": _iso(now), "expires_at": _iso(now + (ttl or self.policy.invite_ttl)),
                   "used_at": None, "used_by": None, "revoked_at": None}
            data["invites"][row["id"]] = row
            return token, _public_invite(row)

    def revoke_invite(self, invite_id: str) -> None:
        with self.transaction() as data:
            row = data["invites"].get(invite_id)
            if not row:
                raise KeyError("Unknown invite")
            row["revoked_at"] = row["revoked_at"] or _iso(self.clock())

    def list_invites(self) -> list[dict[str, Any]]:
        return [_public_invite(row) for row in self.read()["invites"].values()]

    def redeem_invite(self, token: str, email: str, passphrase: str) -> dict[str, Any]:
        """Create the invited account. Single use; the email must match the invite."""
        email = normalize_email(email)
        _check_passphrase(passphrase)
        digest = hash_token(str(token or ""))
        now = self.clock()
        password = self._hash_passphrase(passphrase)
        with self.transaction() as data:
            invite = next((row for row in data["invites"].values()
                           if hmac.compare_digest(row["token_hash"], digest)), None)
            if (invite is None or invite["used_at"] or invite["revoked_at"]
                    or _parse(invite["expires_at"]) <= now or invite["email"] != email):
                raise AuthenticationRequired("invite invalid, used, revoked, expired or for another email",
                                             public_message="This invitation is not valid.")
            workspace = data["workspaces"].get(invite["workspace_id"])
            if not workspace or workspace["status"] != "active":
                raise AuthenticationRequired("workspace no longer active",
                                             public_message="This invitation is not valid.")
            existing = next((u for u in data["users"].values() if u["email"] == email), None)
            if existing:
                # A second invite for an existing user adds a workspace membership.
                if existing["status"] != "active":
                    raise AuthenticationRequired("user disabled", public_message="This invitation is not valid.")
                if invite["workspace_id"] not in existing["workspaces"]:
                    existing["workspaces"].append(invite["workspace_id"])
                user = existing
            else:
                user = {"id": "user_" + uuid.uuid4().hex[:12], "email": email, "role": invite["role"],
                        "workspaces": [invite["workspace_id"]], "status": "active",
                        "created_at": _iso(now), "invite_id": invite["id"], "password": password,
                        "failed_logins": 0, "locked_until": None}
                data["users"][user["id"]] = user
            invite["used_at"] = _iso(now)
            invite["used_by"] = user["id"]
            return _public_user(user)

    # ----------------------------------------------------------- passphrases
    def _hash_passphrase(self, passphrase: str, salt: bytes | None = None, *, n: int | None = None,
                         r: int | None = None, p: int | None = None) -> dict[str, Any]:
        salt = salt or secrets.token_bytes(16)
        n, r, p = n or self.policy.kdf_n, r or self.policy.kdf_r, p or self.policy.kdf_p
        digest = hashlib.scrypt(passphrase.encode("utf-8"), salt=salt, n=n, r=r, p=p,
                                maxmem=256 * 1024 * 1024, dklen=32)
        return {"alg": "scrypt", "n": n, "r": r, "p": p, "salt": salt.hex(), "hash": digest.hex()}

    def _verify_passphrase(self, passphrase: str, record: dict[str, Any]) -> bool:
        candidate = self._hash_passphrase(passphrase, bytes.fromhex(record["salt"]),
                                          n=record["n"], r=record["r"], p=record["p"])
        return hmac.compare_digest(candidate["hash"], record["hash"])

    # ---------------------------------------------------------------- sessions
    def login(self, email: str, passphrase: str, *, workspace_id: str | None = None) -> tuple[str, Principal]:
        """Return ``(raw_session_token, principal)`` or raise AuthenticationRequired."""
        generic = "Email or passphrase is not correct, or the account is not active."
        try:
            email = normalize_email(email)
        except ValueError:
            raise AuthenticationRequired("bad email", public_message=generic) from None
        now = self.clock()
        with self.transaction() as data:
            user = next((u for u in data["users"].values() if u["email"] == email), None)
            if user is None:
                # Same work as a real check, so timing does not reveal accounts.
                self._hash_passphrase(str(passphrase or ""), b"\0" * 16)
                raise AuthenticationRequired("unknown or uninvited user", public_message=generic)
            locked_until = _parse(user.get("locked_until"))
            if locked_until and locked_until > now:
                raise LimitExceeded("account temporarily locked", retry_after=int((locked_until - now).total_seconds()),
                                    public_message="Too many failed sign-in attempts. Try again later.")
            if user["status"] != "active":
                self._hash_passphrase(str(passphrase or ""), b"\0" * 16)
                raise AuthenticationRequired("disabled user", public_message=generic)
            if not self._verify_passphrase(str(passphrase or ""), user["password"]):
                user["failed_logins"] = int(user.get("failed_logins", 0)) + 1
                if user["failed_logins"] >= self.policy.max_failed_logins:
                    user["locked_until"] = _iso(now + self.policy.lockout)
                    user["failed_logins"] = 0
                # Persist the failure count, then refuse.
                self._save(data)
                raise AuthenticationRequired("wrong passphrase", public_message=generic)
            user["failed_logins"] = 0
            user["locked_until"] = None
            active = [w for w in user["workspaces"]
                      if data["workspaces"].get(w, {}).get("status") == "active"]
            if not active:
                raise AuthenticationRequired("no active workspace", public_message=generic)
            chosen = workspace_id or active[0]
            if chosen not in active:
                raise AccessDenied("workspace not assigned to user")
            token = secrets.token_urlsafe(32)
            session = {"id": "sess_" + uuid.uuid4().hex[:12], "token_hash": hash_token(token),
                       "user_id": user["id"], "workspace_id": chosen, "created_at": _iso(now),
                       "expires_at": _iso(now + self.policy.session_ttl),
                       "last_seen_at": _iso(now), "revoked_at": None, "revoked_reason": None}
            data["sessions"][session["id"]] = session
            return token, _principal(user, session)

    def authenticate(self, token: str | None) -> Principal:
        """Resolve a bearer session token; expired, idle, revoked or disabled -> 401."""
        if not token:
            raise AuthenticationRequired("no session token")
        digest = hash_token(token)
        now = self.clock()
        with self.transaction() as data:
            session = next((s for s in data["sessions"].values()
                            if hmac.compare_digest(s["token_hash"], digest)), None)
            if session is None:
                raise AuthenticationRequired("unknown session")
            if session["revoked_at"]:
                raise AuthenticationRequired("revoked session", public_message="Your session has ended. Sign in again.")
            last_seen = _parse(session["last_seen_at"])
            if _parse(session["expires_at"]) <= now or last_seen + self.policy.session_idle_ttl <= now:
                raise AuthenticationRequired("expired session", public_message="Your session has expired. Sign in again.")
            user = data["users"].get(session["user_id"])
            workspace = data["workspaces"].get(session["workspace_id"], {})
            if (not user or user["status"] != "active" or session["workspace_id"] not in user["workspaces"]
                    or workspace.get("status") != "active"):
                session["revoked_at"] = _iso(now)
                session["revoked_reason"] = "account_or_workspace_inactive"
                raise AuthenticationRequired("inactive user or workspace")
            session["last_seen_at"] = _iso(now)
            return _principal(user, session)

    def revoke_session(self, session_id: str, *, reason: str = "revoked") -> bool:
        with self.transaction() as data:
            session = data["sessions"].get(session_id)
            if not session or session["revoked_at"]:
                return False
            session["revoked_at"] = _iso(self.clock())
            session["revoked_reason"] = reason
            return True

    def revoke_user_sessions(self, user_id: str, *, reason: str = "revoked") -> int:
        count = 0
        with self.transaction() as data:
            for session in data["sessions"].values():
                if session["user_id"] == user_id and not session["revoked_at"]:
                    session["revoked_at"] = _iso(self.clock())
                    session["revoked_reason"] = reason
                    count += 1
        return count

    def list_sessions(self, user_id: str | None = None) -> list[dict[str, Any]]:
        rows = self.read()["sessions"].values()
        return [{k: v for k, v in row.items() if k != "token_hash"} for row in rows
                if user_id is None or row["user_id"] == user_id]

    # ------------------------------------------------------------------- users
    def get_user(self, user_id: str) -> dict[str, Any]:
        user = self.read()["users"].get(user_id)
        if not user:
            raise KeyError("Unknown user")
        return _public_user(user)

    def list_users(self) -> list[dict[str, Any]]:
        return [_public_user(u) for u in self.read()["users"].values()]

    def set_user_status(self, user_id: str, status: str) -> dict[str, Any]:
        if status not in {"active", "disabled"}:
            raise ValueError("status must be active or disabled")
        with self.transaction() as data:
            user = data["users"].get(user_id)
            if not user:
                raise KeyError("Unknown user")
            user["status"] = status
            if status == "disabled":
                for session in data["sessions"].values():
                    if session["user_id"] == user_id and not session["revoked_at"]:
                        session["revoked_at"] = _iso(self.clock())
                        session["revoked_reason"] = "user_disabled"
            return _public_user(user)

    def set_user_role(self, user_id: str, role: str) -> dict[str, Any]:
        validate_role(role)
        with self.transaction() as data:
            user = data["users"].get(user_id)
            if not user:
                raise KeyError("Unknown user")
            user["role"] = role
            # Existing sessions carry the old role in clients' minds; end them.
            for session in data["sessions"].values():
                if session["user_id"] == user_id and not session["revoked_at"]:
                    session["revoked_at"] = _iso(self.clock())
                    session["revoked_reason"] = "role_changed"
            return _public_user(user)


def _check_passphrase(passphrase: str) -> None:
    value = str(passphrase or "")
    if not MIN_PASSPHRASE_CHARS <= len(value) <= MAX_PASSPHRASE_CHARS:
        raise ValueError(f"Passphrase must be {MIN_PASSPHRASE_CHARS} to {MAX_PASSPHRASE_CHARS} characters.")


def _public_user(user: dict[str, Any]) -> dict[str, Any]:
    return {k: (list(v) if isinstance(v, list) else v) for k, v in user.items() if k not in {"password"}}


def _public_invite(row: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in row.items() if k != "token_hash"}


def _principal(user: dict[str, Any], session: dict[str, Any]) -> Principal:
    return Principal(user_id=user["id"], email=user["email"], role=user["role"],
                     workspace_id=session["workspace_id"], session_id=session["id"],
                     workspaces=tuple(user["workspaces"]))
