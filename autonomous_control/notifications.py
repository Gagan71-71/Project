"""The two final notifications: READY FOR MERGE and HUMAN INTERVENTION REQUIRED.

Delivery is a GitHub comment on the intake issue (which the submitter is subscribed
to, so GitHub sends its normal email/mobile notification) and on the task PR when
one exists. Every notification carries a hidden marker derived from a deterministic
key; before posting, existing comments are searched for that marker, so retries and
re-runs never notify twice. Routine progress is never posted. All text passes
through credential redaction before it leaves the runner.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .prompt_intake import redact_credentials

MARKER = "<!-- project-notification:{key} -->"
READY = "ready_for_merge"
INTERVENTION = "human_intervention_required"
MAX_BODY = 60_000


def notification_key(task_id: str, outcome: str, anchor: str) -> str:
    """One key per (task, outcome, exact head SHA or blocker identity)."""
    if outcome not in (READY, INTERVENTION):
        raise ValueError("only the two final outcomes are ever notified")
    return hashlib.sha256(f"{task_id}\n{outcome}\n{anchor}".encode("utf-8")).hexdigest()


def blocker_anchor(blocker: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps({k: blocker.get(k) for k in ("what", "error", "minimum_action")},
                                     sort_keys=True).encode("utf-8")).hexdigest()


def _lines(items: Any, limit: int = 12) -> str:
    if not items:
        return "- none recorded\n"
    if isinstance(items, str):
        items = [items]
    return "".join(f"- {str(x)[:500]}\n" for x in list(items)[:limit])


def render_ready(task: dict[str, Any], pr: dict[str, Any], readiness: dict[str, Any],
                 ci_runs: list[dict[str, Any]], key: str) -> str:
    judge = task.get("judge") or {}
    criteria = task.get("acceptance_criteria") or []
    evidence = task.get("evidence") or {}
    ci = "".join(f"- {r.get('name')}: {r.get('conclusion')} ({r.get('html_url', '')})\n" for r in ci_runs) \
        or "- none recorded\n"
    body = (
        f"{MARKER.format(key=key)}\n"
        f"## READY FOR MERGE: {pr.get('title', task.get('title'))}\n\n"
        f"**PR:** {pr.get('html_url')}  \n"
        f"**Exact head SHA evaluated:** `{readiness.get('head_sha')}`\n\n"
        f"**What changed:** {str(evidence.get('change_summary') or task.get('title'))[:1200]}\n\n"
        f"**Acceptance criteria satisfied (judge, evidence-checked):**\n{_lines(criteria, 25)}\n"
        f"**CI and regression on this SHA:**\n{ci}"
        f"- Engineering run regression: {evidence.get('regression_summary', 'see run evidence')}\n\n"
        f"**Independent judge:** {judge.get('accepted_verdict')} "
        f"(confidence {judge.get('confidence')}). {str(judge.get('reasons', ''))[:800]}\n\n"
        f"**Known limitations:**\n{_lines(evidence.get('limitations'))}\n"
        "No merge or deployment occurred. The PR waits for your review.\n"
        f"Task `{task.get('id')}` audit trail: branch `autonomous-state`, "
        "`autonomous_control/runtime/queue.json`.\n"
    )
    return redact_credentials(body)[:MAX_BODY]


def render_intervention(task: dict[str, Any], blocker: dict[str, Any], key: str) -> str:
    body = (
        f"{MARKER.format(key=key)}\n"
        f"## HUMAN INTERVENTION REQUIRED: {task.get('title')}\n\n"
        f"**1. What is blocked:** {str(blocker.get('what'))[:800]}\n\n"
        f"**2. What the agent attempted:**\n{_lines(blocker.get('attempted'))}\n"
        f"**3. Evidence and exact error:**\n{_lines(blocker.get('evidence'))}"
        f"```\n{str(blocker.get('error'))[:3000]}\n```\n\n"
        f"**4. Why it cannot proceed safely:** {str(blocker.get('why_unsafe'))[:800]}\n\n"
        f"**5. Minimum action needed from you:** {str(blocker.get('minimum_action'))[:800]}\n\n"
        f"**6. Other work:** {'Other queued tasks continue.' if blocker.get('other_work_continues', True) else 'Other engineering tasks will stop at this same step until it is resolved; nothing else is affected.'}\n\n"
        f"Task `{task.get('id')}`. Nothing was merged or deployed.\n"
    )
    return redact_credentials(body)[:MAX_BODY]


class GitHubComments:
    """Minimal REST client for issue/PR comments with bounded retries."""

    def __init__(self, repository: str, token: str, *, api_url: str = "https://api.github.com",
                 opener: Callable[..., Any] | None = None, sleep: Callable[[float], None] = time.sleep):
        if "/" not in repository or not token:
            raise ValueError("repository and token are required")
        self.repository, self.token, self.api_url = repository, token, api_url.rstrip("/")
        self.opener, self.sleep = opener or urlopen, sleep

    def _request(self, method: str, path: str, payload: dict[str, Any] | None = None, *, attempts: int = 3):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        request = Request(f"{self.api_url}/repos/{self.repository}{path}", data=data, method=method,
                          headers={"Accept": "application/vnd.github+json",
                                   "Authorization": f"Bearer {self.token}",
                                   "X-GitHub-Api-Version": "2022-11-28",
                                   "Content-Type": "application/json",
                                   "User-Agent": "project-notifier/1"})
        for attempt in range(attempts):
            try:
                with self.opener(request, timeout=20) as response:
                    return response.status, json.loads(response.read() or b"null")
            except HTTPError as exc:
                if exc.code < 500 and exc.code != 429:
                    return exc.code, None
            except (URLError, TimeoutError):
                pass
            self.sleep(1.5 * (attempt + 1))
        return 0, None

    def has_marker(self, number: int, key: str) -> bool:
        marker = MARKER.format(key=key)
        for page in range(1, 11):
            status, comments = self._request("GET", f"/issues/{number}/comments?per_page=100&page={page}")
            if status != 200 or not isinstance(comments, list):
                raise RuntimeError(f"could not list comments on #{number} (HTTP {status})")
            if any(marker in (c.get("body") or "") for c in comments):
                return True
            if len(comments) < 100:
                return False
        raise RuntimeError("comment history too long to verify deduplication")

    def post(self, number: int, body: str) -> str:
        # One attempt only: a POST that failed after the server stored it must not be
        # repeated blindly. The caller retries through deliver(), which re-checks the marker.
        status, comment = self._request("POST", f"/issues/{number}/comments", {"body": body}, attempts=1)
        if status != 201 or not isinstance(comment, dict):
            raise RuntimeError(f"comment on #{number} failed (HTTP {status})")
        return str(comment.get("html_url"))


def deliver(client: GitHubComments, targets: list[int], body: str, key: str) -> dict[str, Any]:
    """Post once per target. Safe to call again after a partial failure."""
    result: dict[str, Any] = {"key": key, "delivered": [], "already": [], "failed": []}
    for number in dict.fromkeys(t for t in targets if isinstance(t, int) and t > 0):
        try:
            if client.has_marker(number, key):
                result["already"].append(number)
                continue
            result["delivered"].append(client.post(number, body))
        except RuntimeError as exc:
            result["failed"].append({"target": number, "error": str(exc)[:300]})
    result["ok"] = not result["failed"] and bool(result["delivered"] or result["already"])
    return result
