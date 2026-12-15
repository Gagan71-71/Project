import base64
import json
from contextlib import contextmanager

import pytest

from autonomous_control.github_ledger import (
    GitHubContentsLedger,
    GitHubLedgerConflict,
)


EVENT = {
    "schema_version": 1,
    "event_id": "Gagan71-71/Project:123456:1",
    "source_event": "workflow_run",
    "repository": "Gagan71-71/Project",
    "workflow_name": "Research Workspace CI",
    "workflow_path": ".github/workflows/research-workspace-ci.yml",
    "run_id": 123456,
    "run_attempt": 1,
    "status": "completed",
    "conclusion": "failure",
    "head_branch": "feature/example",
    "head_sha": "a" * 40,
    "html_url": "https://github.com/Gagan71-71/Project/actions/runs/123456",
    "completed_at": "2026-12-13T12:00:00Z",
}


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


class FakeGitHub:
    def __init__(self):
        self.files = {}
        self.calls = []

    def __call__(self, request, timeout=20):
        self.calls.append((request.method, request.full_url))
        path = request.full_url.split("/contents/", 1)[1].split("?", 1)[0]
        if request.method == "GET":
            if path not in self.files:
                from urllib.error import HTTPError
                raise HTTPError(request.full_url, 404, "Not Found", {}, None)
            body = json.dumps(self.files[path]).encode()
            return FakeResponse(200, body)
        payload = json.loads(request.data)
        content = base64.b64decode(payload["content"])
        self.files[path] = {
            "content": base64.b64encode(content).decode(),
            "sha": "blob-sha",
        }
        return FakeResponse(201, json.dumps({"commit": {"sha": "commit-sha"}}).encode())


def test_ledger_creates_one_immutable_record_then_deduplicates():
    fake = FakeGitHub()
    ledger = GitHubContentsLedger(
        "Gagan71-71/Project", "test-token", opener=fake
    )
    first = ledger.record(EVENT)
    second = ledger.record(EVENT)
    assert first["created"] is True
    assert second["duplicate"] is True
    assert len(fake.files) == 1


def test_ledger_rejects_same_identity_with_different_content():
    fake = FakeGitHub()
    ledger = GitHubContentsLedger(
        "Gagan71-71/Project", "test-token", opener=fake
    )
    ledger.record(EVENT)
    changed = dict(EVENT, conclusion="success")
    with pytest.raises(GitHubLedgerConflict):
        ledger.record(changed)


class ConflictOnceGitHub(FakeGitHub):
    def __init__(self):
        super().__init__()
        self.put_attempts = 0

    def __call__(self, request, timeout=20):
        if request.method == "PUT":
            self.put_attempts += 1
            if self.put_attempts == 1:
                self.calls.append((request.method, request.full_url))
                return FakeResponse(409, b'{"message":"branch advanced concurrently"}')
        return super().__call__(request, timeout)


def test_ledger_retries_concurrent_branch_head_conflict():
    fake = ConflictOnceGitHub()
    ledger = GitHubContentsLedger(
        "Gagan71-71/Project", "test-token", opener=fake
    )
    result = ledger.record(EVENT)
    assert result["created"] is True
    assert fake.put_attempts == 2
    assert len(fake.files) == 1
