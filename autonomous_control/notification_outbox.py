"""Durable notification outbox: three kinds, deduplicated, retried with backoff.

Only three notifications exist:

* ``pr_ready`` - a draft PR is ready for the owner (URL, objective, summary, exact
  source SHA, tests, security, RCA, limits, merge recommendation);
* ``human_intervention`` - what is blocked, why, the exact need, whether other
  work can continue, and what happens after the owner acts;
* ``terminal_failure`` - the task ended without a result.

Items are written to the outbox before any delivery is attempted, so a crash
between "decide to notify" and "notify" loses nothing. An item is marked
``delivered`` only when the transport confirms delivery with a receipt; an
exception, an unconfirmed result or an empty receipt is a failed attempt that is
retried with exponential backoff and, after the attempt budget, parked as
``dead`` (never silently dropped, never reported as delivered).

Delivery uses the existing mechanism in ``notifications``: GitHub comments
carrying a hidden dedup marker, so a retry after an unconfirmed post never
notifies twice. An item may carry the ``delivery_key`` of a notice the pipeline
already renders itself (``engineering_pipeline notify``); its marker is then that
key, so an outbox retry and the pipeline's own delivery dedupe against each other.

One state transition is one item: the dedup key is (task, kind, anchor), and the
pipeline uses the transition's own notification key as the anchor.

CLI (supervisor backstop): ``dispatch --outbox FILE --repository R [--sync]``
retries due items through the GitHub comment transport.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from . import notifications
from .prompt_intake import redact_credentials

OUTBOX_SCHEMA = "project.notification-outbox/v1"
KINDS = ("pr_ready", "human_intervention", "terminal_failure")
REQUIRED = {
    "pr_ready": ("pr_url", "objective", "summary", "source_sha", "tests", "security", "rca", "limits",
                 "merge_recommendation"),
    "human_intervention": ("what", "why", "exact_need", "can_continue", "after"),
    "terminal_failure": ("what", "error", "attempted", "final_state"),
}
MERGE_RECOMMENDATIONS = ("human_review_recommended", "do_not_merge")
PR_URL = re.compile(r"^https://github\.com/[\w.-]+/[\w.-]+/pull/[1-9][0-9]*$")
SHA40 = re.compile(r"^[0-9a-f]{40}$")
SHA64 = re.compile(r"^[0-9a-f]{64}$")
MAX_FIELD = 3_000
MAX_ITEMS = 500
DEFAULT_MAX_ATTEMPTS = 6
BASE_DELAY = 60
MAX_DELAY = 3_600

Transport = Callable[[dict[str, Any], str], Any]


class OutboxError(ValueError):
    """The notification is not one of the three allowed, or is incomplete."""


def new_outbox() -> dict[str, Any]:
    return {"schema": OUTBOX_SCHEMA, "items": []}


def load(path: Path) -> dict[str, Any]:
    path = Path(path)
    if not path.exists():
        return new_outbox()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != OUTBOX_SCHEMA or not isinstance(data.get("items"), list):
        raise OutboxError("not a notification outbox")
    return data


def save(path: Path, outbox: dict[str, Any]) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".outbox-")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(json.dumps(outbox, indent=2, sort_keys=True) + "\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(temp, path)


def dedup_key(task_id: str, kind: str, anchor: str) -> str:
    if kind not in KINDS:
        raise OutboxError(f"only {KINDS} notifications exist")
    return hashlib.sha256(f"{task_id}\n{kind}\n{anchor}".encode("utf-8")).hexdigest()


def _clean(value: Any, field: str) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        if not value.strip():
            raise OutboxError(f"{field} must not be empty")
        return redact_credentials(value)[:MAX_FIELD]
    if isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value):
        return [redact_credentials(v)[:500] for v in value[:20]]
    raise OutboxError(f"{field} must be a non-empty string or list of strings")


def validate_payload(kind: str, payload: Any) -> dict[str, Any]:
    if kind not in KINDS:
        raise OutboxError(f"only {KINDS} notifications exist")
    if not isinstance(payload, dict) or set(payload) != set(REQUIRED[kind]):
        raise OutboxError(f"{kind} needs exactly: {', '.join(REQUIRED[kind])}")
    clean = {k: _clean(v, k) for k, v in payload.items()}
    if kind == "pr_ready":
        if not isinstance(clean["pr_url"], str) or not PR_URL.fullmatch(clean["pr_url"]):
            raise OutboxError("pr_url must be a GitHub pull request URL")
        if not isinstance(clean["source_sha"], str) or not SHA40.fullmatch(clean["source_sha"]):
            raise OutboxError("source_sha must be the exact 40-character commit SHA")
        if clean["merge_recommendation"] not in MERGE_RECOMMENDATIONS:
            raise OutboxError("merge_recommendation can only recommend human review or not merging")
    if kind == "human_intervention" and not isinstance(clean["can_continue"], bool):
        raise OutboxError("can_continue must be true or false")
    return clean


def enqueue(outbox: dict[str, Any], kind: str, *, task_id: str, payload: dict[str, Any],
            targets: list[int], anchor: str, now: int, delivery_key: str | None = None) -> dict[str, Any]:
    """Durably record one notification. Same (task, kind, anchor) is a duplicate."""
    clean = validate_payload(kind, payload)
    if delivery_key is not None and not (isinstance(delivery_key, str) and SHA64.fullmatch(delivery_key)):
        raise OutboxError("delivery_key must be a SHA-256 hex notification key")
    if not isinstance(task_id, str) or not task_id:
        raise OutboxError("task_id is required")
    numbers = [t for t in dict.fromkeys(targets) if isinstance(t, int) and not isinstance(t, bool) and t > 0]
    if not numbers:
        raise OutboxError("a notification needs at least one issue or PR target")
    key = dedup_key(task_id, kind, anchor)
    for item in outbox["items"]:
        if item["dedup_key"] == key:
            return {"duplicate": True, "dedup_key": key, "status": item["status"]}
    active = sum(1 for item in outbox["items"] if item["status"] == "pending")
    if active >= MAX_ITEMS:
        raise OutboxError("notification outbox is full")
    item = {"dedup_key": key, "kind": kind, "task_id": task_id, "payload": clean,
            "targets": numbers, "status": "pending", "attempts": 0, "created_at": now,
            "next_attempt_at": now, "last_error": None, "delivered_at": None, "receipt": None}
    if delivery_key is not None:
        item["delivery_key"] = delivery_key
    outbox["items"].append(item)
    return {"duplicate": False, "dedup_key": key, "status": "pending"}


def marker_key(item: dict[str, Any]) -> str:
    """The key in the hidden comment marker (shared with the pipeline's own notice if set)."""
    return item.get("delivery_key") or item["dedup_key"]


def _lines(value: Any) -> str:
    items = value if isinstance(value, list) else [value]
    return "".join(f"- {v}\n" for v in items)


def render(item: dict[str, Any]) -> str:
    p, kind = item["payload"], item["kind"]
    head = notifications.MARKER.format(key=marker_key(item)) + "\n"
    if kind == "pr_ready":
        body = (f"## DRAFT PR READY FOR REVIEW: {p['objective']}\n\n"
                f"**PR:** {p['pr_url']}  \n**Exact source SHA:** `{p['source_sha']}`\n\n"
                f"**Summary:** {p['summary']}\n\n**Tests:**\n{_lines(p['tests'])}\n"
                f"**Security:** {p['security']}\n\n**Root cause analysis:** {p['rca']}\n\n"
                f"**Known limits:**\n{_lines(p['limits'])}\n"
                f"**Merge recommendation:** {p['merge_recommendation'].replace('_', ' ')}. "
                "Nothing was merged or deployed; the PR stays a draft.\n")
    elif kind == "human_intervention":
        body = (f"## HUMAN INTERVENTION REQUIRED\n\n**What:** {p['what']}\n\n**Why:** {p['why']}\n\n"
                f"**Exactly what is needed from you:** {p['exact_need']}\n\n"
                f"**Other work:** {'continues' if p['can_continue'] else 'is paused at this step'}.\n\n"
                f"**After you act:** {p['after']}\n")
    else:
        body = (f"## TERMINAL FAILURE\n\n**What:** {p['what']}\n\n**Final state:** {p['final_state']}\n\n"
                f"**Attempted:**\n{_lines(p['attempted'])}\n```\n{p['error']}\n```\n")
    return redact_credentials(head + body + f"\nTask `{item['task_id']}`.\n")[:notifications.MAX_BODY]


def _backoff(attempts: int, base: int, cap: int) -> int:
    return min(cap, base * (2 ** max(0, attempts - 1)))


def _settle(item: dict[str, Any], result: Any, error: str | None, *, now: int, max_attempts: int,
            base_delay: int, max_delay: int) -> None:
    confirmed = error is None and isinstance(result, dict) and result.get("confirmed") is True \
        and isinstance(result.get("receipt"), str) and bool(result["receipt"].strip())
    if confirmed:
        item.update(status="delivered", delivered_at=now, receipt=result["receipt"][:500], last_error=None)
        return
    item["last_error"] = redact_credentials(error or "delivery was not confirmed by the transport")[:300]
    if item["attempts"] >= max_attempts:
        item["status"] = "dead"
    else:
        item["next_attempt_at"] = now + _backoff(item["attempts"], base_delay, max_delay)


def _report(item: dict[str, Any]) -> dict[str, Any]:
    return {"dedup_key": item["dedup_key"], "kind": item["kind"], "status": item["status"],
            "attempts": item["attempts"], "error": item["last_error"]}


def dispatch(outbox: dict[str, Any], transport: Transport, *, now: int, limit: int = 10,
             max_attempts: int = DEFAULT_MAX_ATTEMPTS, base_delay: int = BASE_DELAY,
             max_delay: int = MAX_DELAY) -> list[dict[str, Any]]:
    """Attempt every due pending item once. Delivered only on a confirmed receipt."""
    report = []
    due = [i for i in outbox["items"] if i["status"] == "pending" and i["next_attempt_at"] <= now][:limit]
    for item in due:
        item["attempts"] += 1
        try:
            result, error = transport(item, render(item)), None
        except Exception as exc:  # noqa: BLE001 - any transport failure is a failed attempt
            result, error = None, f"{type(exc).__name__}: {str(exc)[:200]}"
        _settle(item, result, error, now=now, max_attempts=max_attempts, base_delay=base_delay,
                max_delay=max_delay)
        report.append(_report(item))
    return report


def record_delivery(outbox: dict[str, Any], dedup: str, result: Any, *, now: int, error: str | None = None,
                    max_attempts: int = DEFAULT_MAX_ATTEMPTS, base_delay: int = BASE_DELAY,
                    max_delay: int = MAX_DELAY) -> dict[str, Any]:
    """Record one delivery attempt made outside ``dispatch`` (the pipeline's own notify).

    Same rules as ``dispatch``: delivered only with a confirmed, non-empty receipt.
    An item that is already delivered stays delivered (a later duplicate post is
    impossible because the marker deduplicates it).
    """
    item = next((i for i in outbox["items"] if i["dedup_key"] == dedup), None)
    if item is None:
        raise OutboxError("no such outbox item")
    if item["status"] != "pending":
        return _report(item)
    item["attempts"] += 1
    _settle(item, result, error, now=now, max_attempts=max_attempts, base_delay=base_delay, max_delay=max_delay)
    return _report(item)


def receipt_from_delivery(result: dict[str, Any]) -> dict[str, Any]:
    """Map ``notifications.deliver`` output to a transport result (confirmed only if ok)."""
    receipts = list(result.get("delivered") or []) + [f"already:#{n}" for n in result.get("already") or []]
    return {"confirmed": bool(result.get("ok")) and bool(receipts), "receipt": ", ".join(receipts)}


def github_transport(client: notifications.GitHubComments) -> Transport:
    """Deliver through the existing deduplicated GitHub comment mechanism."""
    def transport(item: dict[str, Any], body: str) -> dict[str, Any]:
        return receipt_from_delivery(notifications.deliver(client, item["targets"], body, marker_key(item)))
    return transport


def update_file(path: Path, operation: Callable[[dict[str, Any]], Any], *, sync: bool, message: str) -> Any:
    """Apply ``operation`` to the outbox file; with ``sync`` through the state branch (retrying)."""
    if sync:
        from .state_sync import mutate_file
        return mutate_file(Path(path), operation, message=message, load=load, save=save)
    outbox = load(path)
    result = operation(outbox)
    save(path, outbox)
    return result


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Retry due notifications from the durable outbox.")
    sub = p.add_subparsers(dest="command", required=True)
    s = sub.add_parser("dispatch")
    s.add_argument("--outbox", type=Path, required=True)
    s.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    s.add_argument("--sync", action="store_true")
    s.add_argument("--limit", type=int, default=10)
    s = sub.add_parser("summary")
    s.add_argument("--outbox", type=Path, required=True)
    a = p.parse_args(argv)
    if a.command == "summary":
        items = load(a.outbox)["items"]
        print(json.dumps({s: sum(1 for i in items if i["status"] == s) for s in ("pending", "delivered", "dead")}))
        return 0
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not token or not a.repository:
        print("::error::GITHUB_TOKEN and --repository are required to dispatch", file=sys.stderr)
        return 2
    transport = github_transport(notifications.GitHubComments(a.repository, token))
    report = update_file(a.outbox, lambda ob: dispatch(ob, transport, now=int(time.time()), limit=a.limit),
                         sync=a.sync, message="autonomy: notification outbox dispatch")
    print(json.dumps(report))
    return 0 if all(r["status"] != "pending" or r["error"] is None for r in report) else 3


if __name__ == "__main__":
    raise SystemExit(main())
