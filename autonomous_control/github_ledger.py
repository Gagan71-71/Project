"""Idempotent durable event ledger backed by a dedicated GitHub branch."""

from __future__ import annotations

import re
import time

import base64
import hashlib
import json
from datetime import datetime
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .event_contract import validate_event


class GitHubLedgerError(RuntimeError):
    """Raised when the durable GitHub event ledger cannot be updated."""


class GitHubLedgerConflict(GitHubLedgerError):
    """Raised when an existing event identity has different normalized content."""


LEDGER_BRANCH_PATTERN = re.compile(r"autonomous-ledger")


class GitHubContentsLedger:
    """Write one immutable JSON event file per repository/run/attempt identity."""

    def __init__(
        self,
        repository: str,
        token: str,
        *,
        branch: str = "autonomous-ledger",
        api_url: str = "https://api.github.com",
        opener: Callable[..., Any] | None = None,
    ) -> None:
        if not repository or "/" not in repository:
            raise ValueError("repository must be owner/name")
        if not token:
            raise ValueError("a GitHub token is required")
        if not branch:
            raise ValueError("ledger branch is required")
        # Owner decision 2026-12-13: the ledger may write ONLY to its own branch.
        # A GitHub Actions token cannot be scoped to one branch, so enforce it here.
        if not LEDGER_BRANCH_PATTERN.fullmatch(branch):
            raise ValueError("ledger writes are restricted to the 'autonomous-ledger' branch")
        self.repository = repository
        self.token = token
        self.branch = branch
        self.api_url = api_url.rstrip("/")
        self.opener = opener or urlopen

    def record(self, raw_event: Any) -> dict[str, Any]:
        event = validate_event(raw_event, expected_repository=self.repository)
        completed = datetime.fromisoformat(event["completed_at"].replace("Z", "+00:00"))
        path = (
            "autonomous_control/ledger/"
            f"{completed:%Y/%m}/{event['run_id']}-{event['run_attempt']}.json"
        )
        encoded = (json.dumps(event, sort_keys=True, indent=2) + "\n").encode("utf-8")

        payload = {
            "message": f"autonomy ledger: record {event['event_id']}",
            "content": base64.b64encode(encoded).decode("ascii"),
            "branch": self.branch,
        }
        # Distinct QA runs may complete together and update the same ledger branch.
        # Retry optimistic branch-head conflicts; never overwrite a different event.
        for attempt in range(4):
            status, body = self._request("GET", path)
            if status == 200:
                return self._compare_existing(path, body, encoded, event["event_id"])
            if status != 404:
                raise GitHubLedgerError(f"ledger read failed with HTTP {status}")
            status, body = self._request("PUT", path, payload)
            if status in (200, 201):
                result = json.loads(body)
                return {
                    "created": True,
                    "duplicate": False,
                    "event_id": event["event_id"],
                    "path": path,
                    "commit_sha": result.get("commit", {}).get("sha"),
                    # SHA-256 of the exact stored bytes: the event record hash that
                    # diagnoses bind to (event_ledger.event_record_sha256).
                    "content_sha256": hashlib.sha256(encoded).hexdigest(),
                }
            if status in (409, 422):
                check_status, check_body = self._request("GET", path)
                if check_status == 200:
                    return self._compare_existing(path, check_body, encoded, event["event_id"])
                if check_status == 404 and attempt < 3:
                    time.sleep(0.1 * (attempt + 1))
                    continue
            raise GitHubLedgerError(f"ledger write failed with HTTP {status}")
        raise GitHubLedgerError("ledger branch remained contended after four write attempts")

    def _compare_existing(
        self, path: str, response_body: bytes, expected: bytes, event_id: str
    ) -> dict[str, Any]:
        try:
            response = json.loads(response_body)
            existing = base64.b64decode(
                response["content"].replace("\n", ""), validate=False
            )
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise GitHubLedgerError("existing ledger record is unreadable") from exc
        if existing != expected:
            raise GitHubLedgerConflict(
                f"immutable event identity {event_id} already exists with different content"
            )
        return {
            "created": False,
            "duplicate": True,
            "event_id": event_id,
            "path": path,
            "blob_sha": response.get("sha"),
            "content_sha256": hashlib.sha256(existing).hexdigest(),
        }

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None):
        encoded_path = quote(path, safe="/")
        url = f"{self.api_url}/repos/{self.repository}/contents/{encoded_path}"
        if method == "GET":
            url += f"?ref={quote(self.branch, safe='/')}"
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(
            url,
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "X-GitHub-Api-Version": "2022-11-28",
                "Content-Type": "application/json",
                "User-Agent": "project-autonomy-ledger/1",
            },
        )
        try:
            with self.opener(request, timeout=20) as response:
                return response.status, response.read()
        except HTTPError as exc:
            return exc.code, exc.read()
