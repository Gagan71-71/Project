"""Research Studio collaboration, notes, planning and evidence helpers.

These helpers deliberately keep predictions heuristic and contributions explicit:
they are project records, not identity verification or productivity surveillance.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def save_scratchpad(store, project_id: str, text: str) -> None:
    project = store.get_project(project_id)
    existing = next((a for a in project.get("artifacts", [])
                     if a.get("type") == "research_scratchpad"), None)
    payload = {"content": text, "updated_at": utc_now()}
    if existing:
        store.update_artifact(project_id, existing["id"], payload,
                              event_type="research_scratchpad_updated")
    else:
        store.add_artifact(project_id, "research_scratchpad",
                           "Research scratchpad", payload)


def record_contribution(store, project_id: str, contributor: str,
                        action: str, detail: str = "") -> dict[str, Any]:
    contributor = contributor.strip()
    action = action.strip()
    if not contributor or not action:
        raise ValueError("Contributor and action are required.")
    return store.add_artifact(project_id, "research_contribution",
                              f"{contributor}: {action}",
                              {"contributor": contributor, "action": action,
                               "detail": detail.strip(), "recorded_at": utc_now()})


def progress_forecast(tasks: list[dict[str, Any]], today: date | None = None) -> dict[str, Any]:
    """Return transparent descriptive progress and due-date risk, never a promise."""
    today = today or date.today()
    total = len(tasks)
    done = sum((row.get("payload") or {}).get("status") == "done" for row in tasks)
    open_tasks = [row for row in tasks if (row.get("payload") or {}).get("status") != "done"]
    dated = []
    for row in open_tasks:
        raw = (row.get("payload") or {}).get("due_date")
        try:
            due = date.fromisoformat(str(raw))
        except (TypeError, ValueError):
            continue
        dated.append((row, due))
    overdue = [row for row, due in dated if due < today]
    upcoming = [row for row, due in dated if 0 <= (due - today).days <= 7]
    return {
        "total": total, "done": done, "open": total - done,
        "completion": (done / total) if total else 0.0,
        "overdue": len(overdue), "due_within_7_days": len(upcoming),
        "undated_open": len(open_tasks) - len(dated),
        "risk": "high" if overdue else ("watch" if upcoming else "no dated risk detected"),
        "basis": "Current task statuses and due dates only; no duration, dependency or capacity model is available.",
    }


def markdown_wrap(text: str, kind: str) -> str:
    value = text or "Selected text"
    if kind == "bold":
        return f"**{value}**"
    if kind == "italic":
        return f"*{value}*"
    if kind == "heading":
        return f"## {value}"
    if kind == "quote":
        return "\n".join("> " + line for line in value.splitlines())
    if kind == "bullet":
        return "\n".join("- " + line for line in value.splitlines())
    return value


def evidence_citation(document: dict[str, Any], chunk: dict[str, Any]) -> str:
    title = str(document.get("title") or "Source document")
    page = chunk.get("page") or chunk.get("page_start") or "page not recorded"
    evidence_id = chunk.get("evidence_id") or chunk.get("id") or "unassigned"
    quote = str(chunk.get("text") or chunk.get("quote") or "").strip()
    quote = " ".join(quote.split())
    return f"[{title}, p. {page}; evidence {evidence_id}] “{quote}”"
