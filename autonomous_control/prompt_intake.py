"""Authenticated, validated intake of engineering prompts submitted from ChatGPT.

Transport: the ChatGPT "Send to Project" GPT Action calls the GitHub REST API
``POST /repos/{owner}/{repo}/issues`` with a fine-grained personal access token
that only has *Issues: read and write* on this one repository. GitHub authenticates
the call; this module then decides whether the submission is acceptable:

* the issue author must be an allowlisted login with an owner/collaborator association
  (anyone can open issues on a public repository, so the author check is mandatory);
* the body must carry exactly one ``project-submission`` JSON block that matches the
  ``project.prompt-submission/v1`` contract;
* ``submitted_at`` must be recent (replay window) and ``submission_id`` unique;
* credentials and private keys are rejected, never stored;
* text is normalised, control characters removed and every field size-bounded.

Nothing here reads ChatGPT history: only what the user explicitly sent arrives.
The module is stdlib-only and performs no network calls.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

SUBMISSION_SCHEMA = "project.prompt-submission/v1"
TITLE_PREFIX = "[project-task]"
INTAKE_LABEL = "project-task"
BLOCK_RE = re.compile(r"```project-submission[ \t]*\r?\n(.*?)\r?\n```", re.S)
SUBMISSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{7,63}$")
ALLOWED_ASSOCIATIONS = {"OWNER", "COLLABORATOR", "MEMBER"}
ALLOWED_SOURCES = {"chatgpt-action", "manual"}
ALLOWED_MODES = {"engineering", "synthetic_e2e"}
ALLOWED_BASE_BRANCHES = {"main"}
ALLOWED_KEYS = {"schema", "submission_id", "submitted_at", "source", "title", "prompt",
                "context", "acceptance_criteria", "base_branch", "mode"}
MAX_TITLE = 120
MAX_PROMPT = 20_000
MAX_CONTEXT_ITEMS = 5
MAX_CONTEXT_LABEL = 80
MAX_CONTEXT_TEXT = 8_000
MAX_CRITERIA = 20
MAX_CRITERION = 400
MAX_BODY = 65_000
REPLAY_WINDOW = timedelta(hours=24)
FUTURE_SKEW = timedelta(minutes=10)

# Patterns for credentials that must never enter a task record. Matching text is a
# hard rejection: the public issue is redacted and closed by the intake workflow.
CREDENTIAL_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("anthropic_key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{12,}")),
    ("openai_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}")),
    ("aws_access_key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("slack_token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("private_key", re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("tailscale_key", re.compile(r"\btskey-[A-Za-z0-9-]{10,}")),
    ("password_assignment", re.compile(
        r"(?i)\b(?:password|passwd|api[_-]?key|secret[_-]?key|access[_-]?token|client[_-]?secret)"
        r"\s*[:=]\s*['\"]?(?=[A-Za-z0-9_+/=-]*\d)(?=[A-Za-z0-9_+/=-]*[A-Za-z])[A-Za-z0-9_+/=-]{16,}")),
)


class IntakeRejected(ValueError):
    """The submission is not acceptable. ``code`` is stable for tests and logs."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _clean_text(value: Any, field: str, limit: int, *, multiline: bool = True) -> str:
    if not isinstance(value, str):
        raise IntakeRejected("invalid_field", f"{field} must be a string")
    text = unicodedata.normalize("NFC", value).replace("\r\n", "\n").replace("\r", "\n")
    allowed = {"\n", "\t"} if multiline else set()
    text = "".join(ch for ch in text if ch in allowed or unicodedata.category(ch)[0] != "C")
    text = text.strip()
    if not multiline:
        text = re.sub(r"\s+", " ", text)
    if not text:
        raise IntakeRejected("invalid_field", f"{field} must not be empty")
    if len(text) > limit:
        raise IntakeRejected("too_large", f"{field} exceeds {limit} characters")
    return text


def find_credentials(texts: Iterable[str]) -> list[str]:
    """Return the names (never the values) of credential patterns present."""
    found: list[str] = []
    for text in texts:
        for name, pattern in CREDENTIAL_PATTERNS:
            if pattern.search(text) and name not in found:
                found.append(name)
    return found


def redact_credentials(text: str) -> str:
    for name, pattern in CREDENTIAL_PATTERNS:
        text = pattern.sub(f"[REDACTED:{name}]", text)
    return text


def _parse_time(value: Any) -> datetime:
    if not isinstance(value, str):
        raise IntakeRejected("invalid_field", "submitted_at must be an ISO-8601 UTC string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise IntakeRejected("invalid_field", "submitted_at is not ISO-8601") from exc
    if parsed.tzinfo is None:
        raise IntakeRejected("invalid_field", "submitted_at must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def content_sha256(submission: dict[str, Any]) -> str:
    """Stable hash of what the engineer is asked to do (prompt, context, criteria)."""
    material = {k: submission.get(k) for k in ("prompt", "context", "acceptance_criteria",
                                               "base_branch", "mode")}
    encoded = json.dumps(material, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def authorize_author(issue: dict[str, Any], allowed_logins: set[str]) -> str:
    user = issue.get("user") or {}
    login = user.get("login")
    if not isinstance(login, str) or login.lower() not in {x.lower() for x in allowed_logins}:
        raise IntakeRejected("unauthorized", "issue author is not an allowlisted submitter")
    if user.get("type") not in (None, "User"):
        raise IntakeRejected("unauthorized", "submissions must come from a user account")
    if issue.get("author_association") not in ALLOWED_ASSOCIATIONS:
        raise IntakeRejected("unauthorized", "issue author has no repository association")
    return login


def parse_issue(issue: dict[str, Any], *, allowed_logins: set[str],
                repository: str, now: datetime | None = None) -> dict[str, Any]:
    """Validate an issue payload and return a sanitised submission record."""
    if not isinstance(issue, dict):
        raise IntakeRejected("invalid_event", "issue payload missing")
    if issue.get("pull_request"):
        raise IntakeRejected("invalid_event", "pull requests are not submissions")
    title = issue.get("title") or ""
    if not isinstance(title, str) or not title.startswith(TITLE_PREFIX):
        raise IntakeRejected("not_a_submission", "issue title lacks the project-task prefix")
    login = authorize_author(issue, allowed_logins)
    body = issue.get("body") or ""
    if not isinstance(body, str) or len(body) > MAX_BODY:
        raise IntakeRejected("too_large", "issue body is missing or too large")
    credentials = find_credentials([title, body])
    if credentials:
        raise IntakeRejected("credential_detected",
                             "submission contains credential-like material: " + ", ".join(credentials))
    blocks = BLOCK_RE.findall(body)
    if len(blocks) != 1:
        raise IntakeRejected("invalid_body", "body must contain exactly one project-submission block")
    try:
        raw = json.loads(blocks[0])
    except json.JSONDecodeError as exc:
        raise IntakeRejected("invalid_body", "project-submission block is not valid JSON") from exc
    if not isinstance(raw, dict):
        raise IntakeRejected("invalid_body", "submission must be a JSON object")
    extra = set(raw) - ALLOWED_KEYS
    if extra:
        raise IntakeRejected("invalid_body", "unexpected submission keys: " + ", ".join(sorted(extra)))
    if raw.get("schema") != SUBMISSION_SCHEMA:
        raise IntakeRejected("invalid_body", f"schema must be {SUBMISSION_SCHEMA}")
    submission_id = raw.get("submission_id")
    if not isinstance(submission_id, str) or not SUBMISSION_ID_RE.fullmatch(submission_id):
        raise IntakeRejected("invalid_field", "submission_id must be 8-64 chars of [A-Za-z0-9_-]")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    created = issue.get("created_at")
    anchor = _parse_time(created) if isinstance(created, str) else now
    # submitted_at is optional: a chat client may not know the exact time. GitHub's own
    # creation timestamp of the intake issue is then the authoritative submission time.
    submitted_at = _parse_time(raw["submitted_at"]) if raw.get("submitted_at") is not None else anchor
    if submitted_at > max(now, anchor) + FUTURE_SKEW:
        raise IntakeRejected("replay_window", "submitted_at is in the future")
    if anchor - submitted_at > REPLAY_WINDOW or now - submitted_at > REPLAY_WINDOW + timedelta(hours=6):
        raise IntakeRejected("replay_window", "submission is older than the 24 hour replay window")
    source = raw.get("source", "chatgpt-action")
    if source not in ALLOWED_SOURCES:
        raise IntakeRejected("invalid_field", "source is not recognised")
    mode = raw.get("mode", "engineering")
    if mode not in ALLOWED_MODES:
        raise IntakeRejected("invalid_field", "mode is not recognised")
    base_branch = raw.get("base_branch", "main")
    if base_branch not in ALLOWED_BASE_BRANCHES:
        raise IntakeRejected("invalid_field", "base_branch must be main")
    context_items = raw.get("context", [])
    if not isinstance(context_items, list) or len(context_items) > MAX_CONTEXT_ITEMS:
        raise IntakeRejected("invalid_field", f"context must be a list of at most {MAX_CONTEXT_ITEMS} items")
    context = []
    for item in context_items:
        if not isinstance(item, dict) or set(item) - {"label", "content"}:
            raise IntakeRejected("invalid_field", "each context item needs only label and content")
        context.append({"label": _clean_text(item.get("label"), "context.label", MAX_CONTEXT_LABEL, multiline=False),
                        "content": _clean_text(item.get("content"), "context.content", MAX_CONTEXT_TEXT)})
    criteria_raw = raw.get("acceptance_criteria", [])
    if not isinstance(criteria_raw, list) or len(criteria_raw) > MAX_CRITERIA:
        raise IntakeRejected("invalid_field", f"acceptance_criteria must be a list of at most {MAX_CRITERIA}")
    criteria = [_clean_text(c, "acceptance_criteria", MAX_CRITERION, multiline=False) for c in criteria_raw]
    submission = {
        "schema": SUBMISSION_SCHEMA,
        "submission_id": submission_id,
        "submitted_at": submitted_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "mode": mode,
        "title": _clean_text(raw.get("title", title[len(TITLE_PREFIX):]), "title", MAX_TITLE, multiline=False),
        "prompt": _clean_text(raw.get("prompt"), "prompt", MAX_PROMPT),
        "context": context,
        "acceptance_criteria": criteria,
        "base_branch": base_branch,
    }
    # Re-scan after normalisation (e.g. NFC folding) so nothing slips through.
    strings = [submission["title"], submission["prompt"], *submission["acceptance_criteria"],
               *[c["label"] for c in context], *[c["content"] for c in context]]
    if find_credentials(strings):
        raise IntakeRejected("credential_detected", "normalised submission contains credential-like material")
    issue_number = issue.get("number")
    if not isinstance(issue_number, int) or issue_number <= 0:
        raise IntakeRejected("invalid_event", "issue number missing")
    submission["content_sha256"] = content_sha256(submission)
    submission["idempotency_key"] = hashlib.sha256(
        f"{repository}\n{submission_id}".encode("utf-8")).hexdigest()
    submission["intake"] = {"issue_number": issue_number, "issue_url": issue.get("html_url"),
                            "submitted_by": login, "repository": repository}
    return submission


def classify(submission: dict[str, Any]) -> dict[str, str]:
    """Deterministic task classification and risk level (advisory input to the judge)."""
    text = " ".join([submission["title"], submission["prompt"],
                     *[c["content"] for c in submission["context"]]]).lower()
    if submission["mode"] == "synthetic_e2e":
        return {"classification": "synthetic_e2e", "risk": "low"}
    def has(words: tuple[str, ...]) -> bool:
        return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text) for w in words)

    high = ("secret", "secrets", "credential", "credentials", "token", "tokens", "oauth", "permission",
            "permissions", "auth", "authentication", "authorization", "tailscale", "acl", "deploy",
            "deployment", "workflow", "workflows", ".github", "delete", "drop table", "migration",
            "payment", "encrypt", "encryption", "security", "firewall", "network policy",
            "autonomous_control", "ollama")
    medium = ("refactor", "api", "database", "schema", "dependency", "dependencies", "upgrade",
              "performance")
    docs = ("readme", "documentation", "docs", "typo", "comment", "comments")
    if has(high):
        risk = "high"
    elif has(medium):
        risk = "medium"
    else:
        risk = "low"
    kind = "documentation" if has(docs) and risk == "low" else "code_change"
    return {"classification": kind, "risk": risk}


def derive_acceptance_criteria(submission: dict[str, Any]) -> list[str]:
    """Explicit criteria: the submitter's, plus non-negotiable repository gates."""
    criteria = list(submission["acceptance_criteria"])
    if not criteria:
        criteria.append("The requested behaviour described in the prompt is implemented as stated.")
    criteria += [
        "No change to .github/, autonomous_control/, agent instructions or dependency metadata.",
        "Static checks (compileall, git diff --check) pass on the exact patch.",
        "The full pytest regression suite passes on the exact patch.",
        "Required CI workflows pass on the exact PR head SHA.",
        "No secrets, credentials or unrelated personal data are added.",
    ]
    return criteria


def submission_body(submission: dict[str, Any]) -> str:
    """Render a body in the exact format parse_issue accepts (used by docs and tests)."""
    payload = {k: submission[k] for k in submission if k in ALLOWED_KEYS}
    return ("Submitted to Project from ChatGPT. This issue is the durable intake record.\n\n"
            "```project-submission\n" + json.dumps(payload, indent=2, ensure_ascii=False) + "\n```\n")
